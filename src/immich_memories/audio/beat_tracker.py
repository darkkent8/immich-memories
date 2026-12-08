"""Find the beats and bars of a track, so cuts can land on them.

Matching cuts to music needs more than a tempo: it needs to know where each beat
falls, and which beats open a bar. This is Ellis's dynamic-programming beat
tracker (2007) in plain numpy over an ffmpeg decode.

librosa has the same thing in one call, but it is not a dependency of this
project (it arrives transitively with the torch extras), so importing it would
fail `make dep-check` and break a plain install that has music but no GPU stack.

The method: an onset-strength envelope (log-compressed spectral flux), a tempo
from its autocorrelation, then a dynamic program that picks the beat sequence
with the strongest onsets that stays closest to that tempo. Downbeats are the
beat phase whose beats carry the most low-frequency attack.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

from immich_memories.audio.audio_decode import decode_mono_float
from immich_memories.cache.file_facts import remembered_fact

logger = logging.getLogger(__name__)

_SAMPLE_RATE = 22050
_N_FFT = 1024
_HOP = 256
_BLOCK_FRAMES = 2048  # bounds the FFT working set on long tracks
_MIN_SECONDS = 5.0
_MIN_BPM = 60.0
_MAX_BPM = 180.0
_PRIOR_BPM = 120.0
# Above this a reading whose half lands in the slow band is taken at half time.
_HALF_TIME_ABOVE = 140.0
_SLOW_LOW = 70.0
_SLOW_HIGH = 110.0
# Tightness of the DP: how hard a beat is pulled back onto the tempo.
_TIGHTNESS = 100.0
_LOCAL_MEAN_SECONDS = 0.5
_LOW_BAND_HZ = 200.0
# A beat quieter than this share of the median beat onset is intro or outro silence.
_TRIM_RATIO = 0.25
_MIN_BEATS = 4
# Seconds before and after a beat that its loudness is measured over.
_ENERGY_BEFORE = 0.05
_ENERGY_AFTER = 0.15
# Where cymbals and hats start: the band whose level marks a chorus.
_BRIGHT_HZ = 2700.0
# The flux peaks this many frames before the click it answers: a click enters a
# frame's window ahead of that frame's centre, which is where the frame is stamped.
# Measured on synthetic clicks (sine and noise bursts, 80-174 BPM): a steady -9.3 ms.
_LEAD_FRAMES = 0.8
# A half-length period is the beat when its own peak is at least this share of the
# winner's: the prior leans slow, so a fast pulse would otherwise read as half time.
_DOUBLE_TIME_RATIO = 0.8

_WINDOW = np.hanning(_N_FFT).astype(np.float32)
_FPS = _SAMPLE_RATE / _HOP


@dataclass(frozen=True)
class BeatGrid:
    """Where the beats and bars of a track fall, in seconds from its start."""

    bpm: float
    beats: tuple[float, ...]
    downbeats: tuple[float, ...]
    beats_per_bar: int
    energy: tuple[float, ...]
    duration: float

    def shifted(self, offset: float) -> BeatGrid:
        """The grid of the track as heard from `offset` seconds in.

        Beats before the new start are dropped, and the energy list stays aligned
        with the beats that remain.
        """
        kept = [(b, e) for b, e in zip(self.beats, self.energy, strict=True) if b - offset >= 0]
        return BeatGrid(
            bpm=self.bpm,
            beats=tuple(b - offset for b, _ in kept),
            downbeats=tuple(d - offset for d in self.downbeats if d - offset >= 0),
            beats_per_bar=self.beats_per_bar,
            energy=tuple(e for _, e in kept),
            duration=max(self.duration - offset, 0.0),
        )

    def to_dict(self) -> dict[str, Any]:
        """A JSON-serialisable form, for the per-file fact cache."""
        return {
            "bpm": self.bpm,
            "beats": list(self.beats),
            "downbeats": list(self.downbeats),
            "beats_per_bar": self.beats_per_bar,
            "energy": list(self.energy),
            "duration": self.duration,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> BeatGrid:
        """Rebuild a grid from `to_dict` output."""
        return cls(
            bpm=float(data["bpm"]),
            beats=tuple(float(b) for b in data["beats"]),
            downbeats=tuple(float(d) for d in data["downbeats"]),
            beats_per_bar=int(data["beats_per_bar"]),
            energy=tuple(float(e) for e in data["energy"]),
            duration=float(data["duration"]),
        )


def _log_spectrogram(samples: np.ndarray) -> np.ndarray:
    """Log-compressed magnitude STFT, one row per hop, frame centred on its index."""
    padded = np.pad(samples.astype(np.float32), (_N_FFT // 2, _N_FFT // 2), mode="reflect")
    windows = sliding_window_view(padded, _N_FFT)[::_HOP]
    out = np.empty((windows.shape[0], _N_FFT // 2 + 1), dtype=np.float32)
    for start in range(0, windows.shape[0], _BLOCK_FRAMES):
        block = windows[start : start + _BLOCK_FRAMES] * _WINDOW
        out[start : start + _BLOCK_FRAMES] = np.log1p(100.0 * np.abs(np.fft.rfft(block, axis=1)))
    return out


def _flux(spec: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Spectral flux over all bins and over the low band only."""
    # WHY only rises: a beat is where energy arrives, not where it decays.
    rise = np.diff(spec, axis=0, prepend=spec[:1]).clip(min=0)
    low_bins = int(_LOW_BAND_HZ * _N_FFT / _SAMPLE_RATE) + 1
    return rise.sum(axis=1), rise[:, :low_bins].sum(axis=1)


def _onset_envelope(flux: np.ndarray) -> np.ndarray | None:
    """Flux minus its local mean, clipped at zero and scaled to unit spread."""
    width = max(int(_LOCAL_MEAN_SECONDS * _FPS), 1)
    box = np.ones(width)
    # WHY divide by the window's coverage: a zero-padded mean sags at both ends and
    # would turn the track's edges into phantom onsets.
    local_mean = np.convolve(flux, box, mode="same") / np.convolve(
        np.ones(flux.size), box, mode="same"
    )
    onset = (flux - local_mean).clip(min=0)
    # WHY: the first frames are differenced against the reflected padding, not audio.
    onset[:2] = 0
    spread = float(onset.std())
    return onset / spread if spread > 0 else None


def _parabolic_offset(left: float, mid: float, right: float) -> float:
    """Fractional position of the peak through three equally spaced samples."""
    denominator = left - 2 * mid + right
    if denominator >= 0:
        return 0.0
    return float(np.clip(0.5 * (left - right) / denominator, -1.0, 1.0))


def _estimate_period(onset: np.ndarray) -> float | None:
    """Beat period in frames: the autocorrelation peak under a tempo prior."""
    size = onset.size
    spectrum = np.fft.rfft(onset, 2 * size)
    corr = np.fft.irfft(spectrum * np.conj(spectrum))[:size]
    lo = int(_FPS * 60 / _MAX_BPM)
    hi = min(int(np.ceil(_FPS * 60 / _MIN_BPM)), size - 2)
    if hi <= lo:
        return None
    lags = np.arange(lo, hi + 1)
    octaves = np.log2(60 * _FPS / lags / _PRIOR_BPM)
    # WHY a prior: a pulse at P also repeats at 2P and P/2, and only taste picks one.
    weighted = corr[lags] * np.exp(-0.5 * octaves**2)
    best = int(lags[int(np.argmax(weighted))])
    if corr[best] <= 0:
        return None
    half = _double_time_lag(corr, best, lo)
    period = _refined_lag(corr, half if half is not None else best)
    return _half_time(period)


def _half_time(period: float) -> float:
    """Twice ``period`` when the reading is a fast double of a 70-110 BPM pulse.

    WHY: downtempo and lo-fi hats read as 150-175 BPM, and cutting at that level
    puts bar lines on half-bars and a shot unit on half a real bar.
    """
    bpm = 60 * _FPS / period
    if bpm > _HALF_TIME_ABOVE and _SLOW_LOW <= bpm / 2 <= _SLOW_HIGH:
        return 2 * period
    return period


def _refined_lag(corr: np.ndarray, lag: int) -> float:
    return lag + _parabolic_offset(corr[lag - 1], corr[lag], corr[lag + 1])


def _double_time_lag(corr: np.ndarray, lag: int, lo: int) -> int | None:
    """The half-length lag when it is nearly as strong a repeat as `lag`, else None."""
    centre = lag // 2
    if centre - 1 < lo:
        return None
    window = corr[centre - 1 : centre + 2]
    half = centre - 1 + int(np.argmax(window))
    return half if corr[half] >= _DOUBLE_TIME_RATIO * corr[lag] else None


def _track_frames(onset: np.ndarray, period: float) -> list[int]:
    """Beat frames chosen by dynamic programming over the onset envelope."""
    d_min = max(int(round(period / 2)), 1)
    d_max = int(round(2 * period))
    gaps = np.arange(d_min, d_max + 1)
    cost = _TIGHTNESS * np.log(gaps / period) ** 2
    score = onset.astype(np.float64).copy()
    back = np.full(onset.size, -1, dtype=np.int64)
    for t in range(d_min, onset.size):
        first = max(t - d_max, 0)
        # WHY reversed: cost is indexed by gap, and the gap falls as the predecessor rises.
        window = score[first : t - d_min + 1] - cost[: t - first - d_min + 1][::-1]
        pick = int(np.argmax(window))
        if window[pick] > 0:
            score[t] += window[pick]
            back[t] = first + pick
    return _backtrace(score, back, period)


def _backtrace(score: np.ndarray, back: np.ndarray, period: float) -> list[int]:
    tail_start = max(score.size - int(np.ceil(period)), 0)
    frame = tail_start + int(np.argmax(score[tail_start:]))
    frames = [frame]
    while back[frame] >= 0:
        frame = int(back[frame])
        frames.append(frame)
    return frames[::-1]


def _trim_silent_ends(frames: list[int], onset: np.ndarray) -> list[int]:
    if len(frames) < _MIN_BEATS:
        return frames
    strength = onset[frames]
    keep = np.flatnonzero(strength >= _TRIM_RATIO * np.median(strength))
    return frames[int(keep[0]) : int(keep[-1]) + 1] if keep.size else []


def _peak_time(onset: np.ndarray, frame: int) -> float:
    """Seconds of the onset peak near `frame`, resolved finer than one hop."""
    lo = max(frame - 2, 0)
    hi = min(frame + 3, onset.size)
    peak = lo + int(np.argmax(onset[lo:hi]))
    shift = 0.0
    if 0 < peak < onset.size - 1:
        shift = _parabolic_offset(onset[peak - 1], onset[peak], onset[peak + 1])
    return (peak + shift + _LEAD_FRAMES) * _HOP / _SAMPLE_RATE


def _pick_downbeats(
    frames: list[int], onset: np.ndarray, low: np.ndarray, beats_per_bar: int
) -> list[int]:
    """Indices of the beats opening each bar: the phase with the heaviest attack."""
    strength = np.array([onset[max(f - 2, 0) : f + 3].max() for f in frames])
    bass = np.array([low[max(f - 2, 0) : f + 3].max() for f in frames])
    spread = float(bass.std()) or 1.0
    combined = strength + bass / spread
    phase_scores = [combined[m::beats_per_bar].mean() for m in range(beats_per_bar)]
    best = int(np.argmax(phase_scores))
    return list(range(best, len(frames), beats_per_bar))


def _beat_energy(samples: np.ndarray, beats: np.ndarray, spec: np.ndarray) -> np.ndarray:
    """How hard each beat hits: its loudness and brightness, scaled so the strongest is 1.

    WHY brightness too: a mastered track holds one loudness from verse to chorus,
    but the chorus still brings in cymbals and hats.
    """
    cumulative = np.concatenate(([0.0], np.cumsum(samples.astype(np.float64) ** 2)))
    start = np.clip(((beats - _ENERGY_BEFORE) * _SAMPLE_RATE).astype(int), 0, samples.size - 1)
    end = np.clip(((beats + _ENERGY_AFTER) * _SAMPLE_RATE).astype(int), start + 1, samples.size)
    rms = np.sqrt((cumulative[end] - cumulative[start]) / (end - start))
    combined = _relative(rms) + _relative(_beat_brightness(spec, beats))
    peak = combined.max()
    return combined / peak if peak > 0 else np.zeros_like(combined)


def _beat_brightness(spec: np.ndarray, beats: np.ndarray) -> np.ndarray:
    """Mean magnitude above the bright band's edge, from each beat to the next."""
    high = np.expm1(spec[:, int(_BRIGHT_HZ * _N_FFT / _SAMPLE_RATE) :]).mean(axis=1)
    cumulative = np.concatenate(([0.0], np.cumsum(high.astype(np.float64))))
    frames = np.clip(np.round(beats * _FPS).astype(int), 0, high.size - 1)
    ends = np.append(frames[1:], high.size).clip(min=frames + 1)
    return (cumulative[ends] - cumulative[frames]) / (ends - frames)


def _relative(values: np.ndarray) -> np.ndarray:
    middle = float(np.median(values))
    return values / middle if middle > 0 else np.zeros_like(values)


def _beat_frames(onset: np.ndarray) -> list[int] | None:
    period = _estimate_period(onset)
    if period is None:
        return None
    frames = _track_frames(onset, period)
    if len(frames) > 2:
        # WHY again: the DP can settle on the hats even when the prior read a slower pulse.
        followed = float(np.median(np.diff(frames)))
        slower = _half_time(followed)
        if slower != followed:
            frames = _track_frames(onset, slower)
    frames = _trim_silent_ends(frames, onset)
    return frames if len(frames) >= _MIN_BEATS else None


def track_beats(samples: np.ndarray, sample_rate: int, beats_per_bar: int = 4) -> BeatGrid | None:
    """Beats, downbeats and per-beat loudness of mono `samples`, or None.

    None means the audio is silent, shorter than five seconds, or has no pulse to
    follow. `sample_rate` must be 22050: the analysis constants are tuned to it.
    """
    if sample_rate != _SAMPLE_RATE:
        raise ValueError(f"track_beats needs {_SAMPLE_RATE} Hz audio, got {sample_rate}")
    if samples.size < _MIN_SECONDS * sample_rate:
        return None
    peak = float(np.abs(samples).max())
    if peak == 0:
        return None
    normalised = samples.astype(np.float32) / peak

    spec = _log_spectrogram(normalised)
    flux, low_flux = _flux(spec)
    onset = _onset_envelope(flux)
    if onset is None:
        return None
    frames = _beat_frames(onset)
    if frames is None:
        return None

    times = np.array([_peak_time(onset, f) for f in frames])
    intervals = np.diff(times)
    if not np.median(intervals) > 0:
        return None
    downbeat_idx = _pick_downbeats(frames, onset, low_flux, beats_per_bar)
    return BeatGrid(
        bpm=float(60.0 / np.median(intervals)),
        beats=tuple(float(t) for t in times),
        downbeats=tuple(float(times[i]) for i in downbeat_idx),
        beats_per_bar=beats_per_bar,
        energy=tuple(float(e) for e in _beat_energy(normalised, times, spec)),
        duration=samples.size / sample_rate,
    )


def _compute_grid(path: Path) -> str | None:
    samples = decode_mono_float(path, _SAMPLE_RATE)
    if samples is None:
        return None
    grid = track_beats(samples, _SAMPLE_RATE)
    return json.dumps(grid.to_dict()) if grid else None


def detect_beat_grid(path: Path) -> BeatGrid | None:
    """The beat grid of an audio file, or None when it cannot be read or has no pulse."""
    # A track's beats never change, and reading them is a full ffmpeg decode.
    # WHY -2: energy became loudness plus brightness, so older grids are stale.
    cached = remembered_fact("beat-grid-2", path, _compute_grid)
    # WHY a string: the fact store keeps only strings and floats.
    return BeatGrid.from_dict(json.loads(cached)) if cached else None
