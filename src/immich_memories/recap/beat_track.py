"""The track a beat-cut film is cut to, prepared before anything is rendered.

The stock pipeline cuts first and looks for music that fits afterwards. A beat
cut runs the other way, so the track has to be fixed before assembly: chosen
from `--music`, or from your music folder (`audio.local_music_dir`) by the
film's mood, its beat grid read, and the run told to play exactly that file. An explicit track is never
mastered, looped or swapped by the music phase, so the beats the cuts were
snapped to are the beats that play.

The prepared copy starts on the track's first downbeat, so the film's first
frame is a bar line, and when the track is shorter than the film it repeats
whole bars, so the grid stays periodic across the seam.
"""

from __future__ import annotations

import logging
import math
import subprocess  # nosec B404 - fixed ffmpeg argv, no shell
from typing import TYPE_CHECKING

from immich_memories.audio.beat_tracker import BeatGrid, detect_beat_grid

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from immich_memories.generate import GenerationParams
    from immich_memories.processing.assembly_config import AssemblyClip

logger = logging.getLogger(__name__)

_RATE = 48000
# Title, ending and the final bar all need music under them past the content budget.
_TAIL_SECONDS = 12.0
# Fewer bars than this is not a rhythm worth cutting to.
_MIN_BARS = 4


def beat_track_for(
    params: GenerationParams, clips: Sequence[AssemblyClip]
) -> tuple[Path, BeatGrid] | None:
    """The prepared track and its grid this film is cut to, or None to cut as usual.

    Called once the film's clips are known, because with no `--music` the track
    comes from the music folder by the film's mood, the same mood the music
    phase reads. None when beat sync is off, music is off, no track is found
    or the track has no steady beat.
    """
    if not params.config.audio.beat_sync or params.no_music:
        return None
    track = params.music_path or _track_for_mood(params, clips)
    if track is None or not track.is_file():
        logger.warning("Beat sync is on but there is no track to cut to; cutting as usual")
        return None
    grid = detect_beat_grid(track)
    if grid is None or len(grid.downbeats) < _MIN_BARS + 1:
        logger.warning("Beat sync: no steady beat in %s; cutting as usual", track.name)
        return None

    needed = (params.target_duration_seconds or grid.duration) + _TAIL_SECONDS
    work = params.output_path.parent / ".beat-sync"
    work.mkdir(parents=True, exist_ok=True)
    prepared, prepared_grid = render_beat_track(track, grid, needed, work / f"{track.stem}.wav")
    logger.info(
        "Beat sync: cutting to %s at %.1f BPM (%d bars)",
        track.name,
        prepared_grid.bpm,
        len(prepared_grid.downbeats),
    )
    return prepared, prepared_grid


def _track_for_mood(params: GenerationParams, clips: Sequence[AssemblyClip]) -> Path | None:
    from immich_memories.audio.bundled_music import bundled_track_for_mood
    from immich_memories.generate_music import film_music_library, music_evidence

    config = params.config
    _clips, mood, _detail = music_evidence(
        config, list(clips), params.editorial_attempt_dir, params.memory_type
    )
    logger.info("Beat sync: the film reads as %s", mood)
    return bundled_track_for_mood(
        mood,
        library=film_music_library(config, mood, None),
        styles=tuple(config.audio.music_styles),
    )


def render_beat_track(
    track: Path, grid: BeatGrid, seconds: float, destination: Path
) -> tuple[Path, BeatGrid]:
    """Write the track from its first downbeat, repeating whole bars to last ``seconds``.

    Returns the written file and the grid in its own clock. Cut points are
    sample positions at 48 kHz, so the repeated grid has no drift at the seams.
    """
    first = grid.downbeats[0]
    # The last bar line with a full bar after it: looping from there repeats cleanly.
    last = grid.downbeats[-1] if grid.downbeats[-1] < grid.duration else grid.downbeats[-2]
    start_sample = round(first * _RATE)
    period_samples = round(last * _RATE) - start_sample
    period = period_samples / _RATE
    loops = max(0, math.ceil(seconds / period) - 1)
    filters = (
        f"aresample={_RATE},"
        f"atrim=start_sample={start_sample}:end_sample={start_sample + period_samples},"
        "asetpts=N/SR/TB"
    )
    if loops:
        filters += f",aloop=loop={loops}:size={period_samples}"
    command = [
        "ffmpeg",
        "-nostdin",
        "-y",
        "-v",
        "error",
        "-i",
        str(track),
        "-af",
        filters,
        "-ar",
        str(_RATE),
        "-c:a",
        "pcm_s16le",
        str(destination),
    ]
    subprocess.run(command, capture_output=True, check=True, timeout=300)  # nosec B603
    return destination, repeated_grid(grid, first, last, loops + 1)


def repeated_grid(grid: BeatGrid, start: float, end: float, copies: int) -> BeatGrid:
    """The part of ``grid`` in [start, end), shifted to zero and laid end to end ``copies`` times."""
    period = end - start
    kept = [i for i, beat in enumerate(grid.beats) if start - 1e-6 <= beat < end - 1e-6]
    beats = [grid.beats[i] - start for i in kept]
    energy = [grid.energy[i] for i in kept]
    downbeats = [d - start for d in grid.downbeats if start - 1e-6 <= d < end - 1e-6]
    return BeatGrid(
        bpm=grid.bpm,
        beats=tuple(b + n * period for n in range(copies) for b in beats),
        downbeats=tuple(d + n * period for n in range(copies) for d in downbeats),
        beats_per_bar=grid.beats_per_bar,
        energy=tuple(energy * copies),
        duration=period * copies,
    )
