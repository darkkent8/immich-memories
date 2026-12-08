"""Beat tracking, checked against click tracks whose true beats are known."""

from __future__ import annotations

import wave
from pathlib import Path

import numpy as np
import pytest

from immich_memories.audio import beat_tracker
from immich_memories.audio.beat_tracker import BeatGrid, detect_beat_grid, track_beats

SR = 22050
SECONDS = 30
BEAT_TOLERANCE = 0.010
TEMPOS = [80, 100, 120, 128, 150, 174]


def click_track(
    bpm: float, *, offset: float = 0.0, noise: float = 0.005, kind: str = "sine"
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """A click track plus the true click times and the times of the accented ones."""
    rng = np.random.default_rng(7)
    samples = rng.normal(0, noise, SR * SECONDS)
    period = 60.0 / bpm
    times = np.arange(offset, SECONDS - 0.2, period)
    n = int(0.02 * SR)
    t = np.arange(n) / SR
    decay = np.exp(-t / 0.005)
    burst = np.sin(2 * np.pi * 1000 * t) * decay
    if kind == "noise":
        burst = rng.normal(0, 1, n) * decay
    thump = np.sin(2 * np.pi * 60 * np.arange(int(0.08 * SR)) / SR) * np.exp(
        -np.arange(int(0.08 * SR)) / SR / 0.03
    )
    for i, when in enumerate(times):
        start = int(round(when * SR))
        accent = i % 4 == 0
        samples[start : start + n] += burst * (0.9 if accent else 0.45)
        if accent:
            samples[start : start + thump.size] += thump * 0.6
    return samples.astype(np.float32), times, times[::4]


def heard_bpm(bpm: float) -> float:
    """The tempo the tracker reports: a fast double of a 70-110 pulse reads at half time."""
    return bpm / 2 if bpm > 140 and 70 <= bpm / 2 <= 110 else bpm


def nearest_error(detected: tuple[float, ...], truth: np.ndarray) -> np.ndarray:
    return np.array([np.abs(truth - d).min() for d in detected])


@pytest.mark.parametrize("bpm", TEMPOS)
def test_tempo_and_beat_positions_match_the_clicks(bpm: int) -> None:
    samples, truth, _ = click_track(bpm, offset=0.37)

    grid = track_beats(samples, SR)

    assert grid is not None
    expected = heard_bpm(bpm)
    assert abs(grid.bpm - expected) / expected < 0.015
    assert nearest_error(grid.beats, truth).max() < BEAT_TOLERANCE
    counted = truth[:: round(bpm / expected)]
    matched = sum(np.abs(np.array(grid.beats) - t).min() < BEAT_TOLERANCE for t in counted)
    assert matched / len(counted) >= 0.9


@pytest.mark.parametrize("bpm", [100, 128])
def test_noise_bursts_are_timed_like_sines(bpm: int) -> None:
    samples, truth, _ = click_track(bpm, offset=0.2, kind="noise")

    grid = track_beats(samples, SR)

    assert grid is not None
    assert abs(grid.bpm - bpm) / bpm < 0.015
    assert nearest_error(grid.beats, truth).max() < BEAT_TOLERANCE


@pytest.mark.parametrize("bpm", TEMPOS)
def test_downbeats_land_on_the_accented_clicks(bpm: int) -> None:
    samples, _, accented = click_track(bpm, offset=0.37)

    grid = track_beats(samples, SR)

    assert grid is not None
    assert len(grid.downbeats) >= 5
    assert nearest_error(grid.downbeats, accented).max() < BEAT_TOLERANCE
    assert set(grid.downbeats) <= set(grid.beats)


def test_energy_has_one_value_per_beat_and_peaks_on_downbeats() -> None:
    samples, _, _ = click_track(120, offset=0.37)

    grid = track_beats(samples, SR)

    assert grid is not None
    assert len(grid.energy) == len(grid.beats)
    assert all(0.0 <= e <= 1.0 for e in grid.energy)
    assert max(grid.energy) == pytest.approx(1.0)
    accent = [e for b, e in zip(grid.beats, grid.energy, strict=True) if b in grid.downbeats]
    plain = [e for b, e in zip(grid.beats, grid.energy, strict=True) if b not in grid.downbeats]
    assert min(accent) > max(plain)


def test_silence_and_short_audio_have_no_grid() -> None:
    assert track_beats(np.zeros(SR * 20, dtype=np.float32), SR) is None
    samples, _, _ = click_track(120)
    assert track_beats(samples[: SR * 3], SR) is None


def test_a_silent_intro_is_not_reported_as_beats() -> None:
    samples, _, _ = click_track(120, noise=0.0)
    samples[: SR * 8] = 0

    grid = track_beats(samples, SR)

    assert grid is not None
    assert grid.beats[0] > 7.9


def test_shifted_drops_earlier_beats_and_keeps_energy_aligned() -> None:
    grid = BeatGrid(
        bpm=120.0,
        beats=(0.5, 1.0, 1.5, 2.0, 2.5),
        downbeats=(0.5, 2.5),
        beats_per_bar=4,
        energy=(1.0, 0.2, 0.3, 0.4, 0.9),
        duration=10.0,
    )

    moved = grid.shifted(1.5)

    assert moved.beats == (0.0, 0.5, 1.0)
    assert moved.energy == (0.3, 0.4, 0.9)
    assert moved.downbeats == (1.0,)
    assert moved.duration == pytest.approx(8.5)


def test_grid_survives_a_json_round_trip() -> None:
    import json

    samples, _, _ = click_track(120, offset=0.37)
    grid = track_beats(samples, SR)
    assert grid is not None

    assert BeatGrid.from_dict(json.loads(json.dumps(grid.to_dict()))) == grid


def test_detect_beat_grid_reads_a_wav_through_ffmpeg(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    samples, truth, _ = click_track(120, offset=0.37)
    wav = tmp_path / "clicks.wav"
    with wave.open(str(wav), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(SR)
        out.writeframes((samples / np.abs(samples).max() * 32000).astype("<i2").tobytes())
    # WHY: the per-file fact cache is a store boundary; compute directly so the test
    # neither reads nor writes the cache.
    monkeypatch.setattr(beat_tracker, "remembered_fact", lambda _kind, path, compute: compute(path))

    grid = detect_beat_grid(wav)

    assert grid is not None
    assert abs(grid.bpm - 120) / 120 < 0.015
    assert nearest_error(grid.beats, truth).max() < BEAT_TOLERANCE
