"""Snap a film's shot boundaries to the beats of its track.

Runs on the final sequence (title, dividers, content, ending) with its
transitions and output frame rate already decided, because only then is every
cut's frame known. It changes frame counts and nothing else:

- a content shot becomes a whole number of beats, preferring the shot unit
  (2 or 4 beats, by tempo) counted from the bar line;
- where the music is at its loudest (a chorus, a drop) shots run shorter and
  the unit halves, so the cutting quickens with the track and eases after;
- a title or divider card ends on a bar line;
- the last clip ends on a downbeat, so the mixer's fade-out ends with a bar;
- a clip is never lengthened past its own file, and a certified Live interval
  is never retimed: those cut where they cut.

A hard cut lands on the beat; a crossfade is centred on it.
"""

from __future__ import annotations

import bisect
import logging
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from collections.abc import Callable

    from immich_memories.audio.beat_tracker import BeatGrid
    from immich_memories.processing.assembly_config import AssemblyClip

logger = logging.getLogger(__name__)

# The shortest shot worth a beat, and the length a shot unit aims for.
_MIN_SHOT_SECONDS = 0.4
_UNIT_TARGET_SECONDS = 1.2
# A card may give up this much of its length to reach a bar line.
_CARD_MIN_SHARE = 0.55
# Seconds a shot may drift from its planned length to land on the shot unit.
_OFF_UNIT_COST = 0.5
# Beats of music a section's energy is read over (four bars of 4/4): shorter
# windows follow drum fills, not verses and choruses.
_SECTION_BEATS = 16
# The share of the track counted as its loud sections, and how long a shot runs there.
_LOUD_SHARE = 1 / 3
_LOUD_PACE = 0.6
# Sections closer than this (spread over level) make an even track with no chorus.
_EVEN_SPREAD = 0.04


@dataclass(frozen=True)
class _Boundary:
    """How the change out of one clip is placed: overlap and where in it the change reads."""

    overlap: int
    centre: int


def shot_unit_beats(bpm: float) -> int:
    """Beats per shot unit: the fewest of 1, 2 or 4 that last about a second or more."""
    beat = 60.0 / bpm
    for unit in (1, 2, 4):
        if unit * beat >= _UNIT_TARGET_SECONDS:
            return unit
    return 4


def snap_to_beats(
    clips: list[AssemblyClip],
    transitions: list[str],
    *,
    grid: BeatGrid,
    fps: int,
    fade_seconds: float,
    playable_seconds: Callable[[AssemblyClip], float | None],
    certified: frozenset[str] = frozenset(),
) -> list[AssemblyClip]:
    """The clips, retimed so every change between them falls on a beat of ``grid``.

    ``playable_seconds`` is how much of a clip's file can play (None: unknown,
    so the clip only shrinks). Changes that cannot reach a beat inside those
    limits stay where they were and are counted in the log.
    """
    if len(clips) < 2 or len(grid.beats) < 2:
        return clips
    fade = int(fade_seconds * fps)
    boundaries = [
        _Boundary(fade, fade // 2) if kind == "fade" else _Boundary(0, 0) for kind in transitions
    ]
    snapper = _Snapper(grid, fps)
    start = 0
    retimed: list[AssemblyClip] = []
    missed = 0
    for index, clip in enumerate(clips):
        last = index == len(clips) - 1
        boundary = _Boundary(0, 0) if last else boundaries[index]
        frames = int(clip.duration * fps)
        limit = _frame_limit(clip, frames, fps, playable_seconds)
        shortest = max(int(_MIN_SHOT_SECONDS * fps), 2 * fade + 2, 1)
        if clip.asset_id in certified:
            chosen = None
        elif last:
            # The closing card may give up most of its length: ending on the bar matters more.
            chosen = snapper.end_on_bar(start, frames, max(shortest, fps), limit)
        elif clip.is_title_screen:
            card_min = max(shortest, int(frames * _CARD_MIN_SHARE))
            chosen = snapper.change_on_bar(start, frames, card_min, limit, boundary)
        else:
            chosen = snapper.change_on_unit(start, frames, shortest, limit, boundary)
        if chosen is None:
            missed += 1
            chosen = frames
        retimed.append(replace(clip, duration=chosen / fps + 1e-6) if chosen != frames else clip)
        start += chosen - boundary.overlap
    logger.info(
        "Beat sync: %d of %d changes on the beat at %.1f BPM; film ends at %.2fs",
        len(clips) - missed,
        len(clips),
        grid.bpm,
        start / fps,
    )
    return retimed


def _frame_limit(
    clip: AssemblyClip,
    frames: int,
    fps: int,
    playable_seconds: Callable[[AssemblyClip], float | None],
) -> int:
    playable = playable_seconds(clip)
    if playable is None:
        return frames
    return max(frames, int((playable - clip.input_seek) * fps))


class _Snapper:
    """Beat positions in frames, and the choice of where one clip's change lands."""

    def __init__(self, grid: BeatGrid, fps: int) -> None:
        self._beats = [round(beat * fps) for beat in grid.beats]
        downbeats = {round(beat * fps) for beat in grid.downbeats}
        self._bar = [frame in downbeats for frame in self._beats]
        self._unit = shot_unit_beats(grid.bpm)
        first_bar = next((i for i, bar in enumerate(self._bar) if bar), 0)
        self._phase = first_bar % self._unit
        self._loud = loud_beats(grid.energy)
        self._fps = fps

    def change_on_unit(
        self, start: int, frames: int, shortest: int, limit: int, boundary: _Boundary
    ) -> int | None:
        """Frames for a shot whose change lands nearest its planned length, unit beats first.

        A shot that starts in a loud section aims shorter, on a halved unit.
        """
        unit = self._unit
        here = min(bisect.bisect_left(self._beats, start), len(self._beats) - 1)
        if self._loud[here]:
            unit = max(1, unit // 2)
            frames = max(shortest, round(frames * _LOUD_PACE))
        phase = self._phase % unit
        return self._best(
            start,
            frames,
            shortest,
            limit,
            boundary,
            lambda i: 0.0 if i % unit == phase else _OFF_UNIT_COST,
        )

    def change_on_bar(
        self, start: int, frames: int, shortest: int, limit: int, boundary: _Boundary
    ) -> int | None:
        """Frames for a card whose change lands on a bar line, else on any beat."""
        on_bar = self._best(start, frames, shortest, limit, boundary, self._bar_only)
        return (
            on_bar
            if on_bar is not None
            else self.change_on_unit(start, frames, shortest, limit, boundary)
        )

    def end_on_bar(self, start: int, frames: int, shortest: int, limit: int) -> int | None:
        """Frames for the last clip so the film ends on a downbeat, else on a beat."""
        return self.change_on_bar(start, frames, shortest, limit, _Boundary(0, 0))

    def _bar_only(self, index: int) -> float | None:
        return 0.0 if self._bar[index] else None

    def _best(
        self,
        start: int,
        frames: int,
        shortest: int,
        limit: int,
        boundary: _Boundary,
        penalty: Callable[[int], float | None],
    ) -> int | None:
        # The change reads at start + n - overlap + centre; solve for n per beat.
        shift = boundary.overlap - boundary.centre
        low = bisect.bisect_left(self._beats, start + shortest - shift)
        high = bisect.bisect_right(self._beats, start + limit - shift)
        best: tuple[float, int] | None = None
        for index in range(low, high):
            cost = penalty(index)
            if cost is None:
                continue
            length = self._beats[index] - start + shift
            total = abs(length - frames) / self._fps + cost
            if best is None or total < best[0]:
                best = (total, length)
        return None if best is None else best[1]


def loud_beats(energy: tuple[float, ...] | list[float]) -> list[bool]:
    """Per beat, whether it sits in one of the track's loudest sections.

    Energy is read over four bars around the beat, so an accent or a fill does
    not count, and ranked against the track itself: a quiet track still has a
    chorus. A track whose sections barely differ has none.
    """
    if not energy:
        return []
    levels = np.asarray(energy, dtype=float)
    window = np.ones(_SECTION_BEATS) / _SECTION_BEATS
    padded = np.pad(
        levels, (_SECTION_BEATS // 2, _SECTION_BEATS - 1 - _SECTION_BEATS // 2), mode="edge"
    )
    section = np.convolve(padded, window, mode="valid")
    threshold = np.quantile(section, 1 - _LOUD_SHARE)
    middle = float(np.median(section))
    # WHY a floor: on an even track the top third is noise, not a chorus.
    if middle <= 0 or np.std(section) / middle < _EVEN_SPREAD:
        return [False] * len(levels)
    return [bool(value > threshold) for value in section]
