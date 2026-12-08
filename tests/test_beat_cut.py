"""Beat cut: every shot change lands on a beat of the film's track."""

from __future__ import annotations

import wave
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from immich_memories.audio.beat_tracker import BeatGrid
from immich_memories.processing.assembly_config import AssemblyClip
from immich_memories.recap.beat_cut import loud_beats, shot_unit_beats, snap_to_beats
from immich_memories.recap.beat_track import render_beat_track, repeated_grid

FPS = 30


def _grid(bpm: float, seconds: float = 120.0, offset: float = 0.0) -> BeatGrid:
    period = 60.0 / bpm
    beats = tuple(offset + i * period for i in range(int((seconds - offset) / period)))
    return BeatGrid(
        bpm=bpm,
        beats=beats,
        downbeats=beats[::4],
        beats_per_bar=4,
        energy=tuple(0.5 for _ in beats),
        duration=seconds,
    )


def _film(content: list[float]) -> list[AssemblyClip]:
    title = AssemblyClip(Path("title.mp4"), 3.5, asset_id="title_screen", is_title_screen=True)
    ending = AssemblyClip(Path("ending.mp4"), 4.0, asset_id="ending", is_title_screen=True)
    shots = [
        AssemblyClip(Path(f"shot{i}.mp4"), seconds, asset_id=f"a{i}", is_photo=i % 2 == 0)
        for i, seconds in enumerate(content)
    ]
    return [title, *shots, ending]


def _changes(clips: list[AssemblyClip], transitions: list[str], fade: float) -> list[int]:
    """Frames where each change reads, by the assembler's own frame clock."""
    fade_frames = int(fade * FPS)
    start, changes = 0, []
    for clip, kind in zip(clips, [*transitions, "end"], strict=True):
        frames = int(clip.duration * FPS)
        overlap = fade_frames if kind == "fade" else 0
        changes.append(start + frames - overlap + (overlap // 2))
        start += frames - overlap
    return changes


def _playable(extra: float):
    return lambda clip: clip.duration + extra


CONTENT = [2.7, 3.1, 4.4, 1.9, 3.6, 2.2, 5.0, 3.3, 2.8, 4.1]


@pytest.mark.parametrize("bpm", [84.0, 100.0, 120.0, 128.0, 150.0])
def test_hard_cuts_land_on_beats_and_the_film_ends_on_a_bar(bpm: float) -> None:
    grid = _grid(bpm)
    clips = _film(CONTENT)
    transitions = ["cut"] * (len(clips) - 1)

    snapped = snap_to_beats(
        clips, transitions, grid=grid, fps=FPS, fade_seconds=0.5, playable_seconds=_playable(1.0)
    )

    beats = {round(b * FPS) for b in grid.beats}
    bars = {round(b * FPS) for b in grid.downbeats}
    changes = _changes(snapped, transitions, 0.5)
    assert all(change in beats for change in changes)
    assert changes[0] in bars, "the title hands over on a bar line"
    assert changes[-1] in bars, "the film ends on a downbeat"
    for before, after in zip(clips, snapped, strict=True):
        assert after.duration <= before.duration + 1.0 + 1e-3


def test_crossfades_are_centred_on_beats() -> None:
    grid = _grid(110.0)
    clips = _film(CONTENT)
    transitions = ["fade" if i % 2 else "cut" for i in range(len(clips) - 1)]

    snapped = snap_to_beats(
        clips, transitions, grid=grid, fps=FPS, fade_seconds=0.5, playable_seconds=_playable(1.0)
    )

    beats = {round(b * FPS) for b in grid.beats}
    assert all(change in beats for change in _changes(snapped, transitions, 0.5))


def test_a_clip_with_no_spare_footage_only_shrinks() -> None:
    clips = _film(CONTENT)
    transitions = ["cut"] * (len(clips) - 1)

    snapped = snap_to_beats(
        clips,
        transitions,
        grid=_grid(97.0),
        fps=FPS,
        fade_seconds=0.5,
        playable_seconds=lambda _: None,
    )

    assert all(
        int(a.duration * FPS) <= int(b.duration * FPS) for a, b in zip(snapped, clips, strict=True)
    )
    beats = {round(b * FPS) for b in _grid(97.0).beats}
    assert all(change in beats for change in _changes(snapped, transitions, 0.5))


def test_a_certified_live_interval_keeps_its_length() -> None:
    clips = _film(CONTENT)
    transitions = ["cut"] * (len(clips) - 1)

    snapped = snap_to_beats(
        clips,
        transitions,
        grid=_grid(120.0),
        fps=FPS,
        fade_seconds=0.5,
        playable_seconds=_playable(1.0),
        certified=frozenset({"a3"}),
    )

    assert snapped[4] is clips[4]


@pytest.mark.parametrize(("bpm", "unit"), [(60.0, 2), (90.0, 2), (120.0, 4), (174.0, 4)])
def test_shot_unit_lasts_about_a_second_or_more(bpm: float, unit: int) -> None:
    assert shot_unit_beats(bpm) == unit


def test_repeated_grid_stays_periodic_across_the_seam() -> None:
    grid = _grid(120.0, seconds=30.0, offset=0.25)

    looped = repeated_grid(grid, grid.downbeats[0], grid.downbeats[-1], 3)

    gaps = np.diff(looped.beats)
    assert looped.beats[0] == 0.0
    assert np.allclose(gaps, 0.5, atol=1e-6)
    assert len(looped.energy) == len(looped.beats)
    assert looped.downbeats[0] == 0.0


def _click_track(path: Path, bpm: float, seconds: float, offset: float) -> None:
    rate = 22050
    samples = np.zeros(int(seconds * rate), dtype=np.float32)
    click = np.exp(-np.linspace(0, 8, int(0.03 * rate))) * np.sin(
        2 * np.pi * 1000 * np.arange(int(0.03 * rate)) / rate
    )
    for i, t in enumerate(np.arange(offset, seconds - 0.1, 60.0 / bpm)):
        at = int(t * rate)
        gain = 0.9 if i % 4 == 0 else 0.4
        samples[at : at + click.size] += gain * click[: samples.size - at]
    pcm = (np.clip(samples, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(pcm.tobytes())


def test_render_beat_track_starts_on_a_downbeat_and_covers_the_film(tmp_path: Path) -> None:
    from immich_memories.audio.audio_decode import decode_mono_float
    from immich_memories.audio.beat_tracker import track_beats

    source = tmp_path / "clicks.wav"
    _click_track(source, 120.0, 20.0, offset=0.6)
    grid = track_beats(decode_mono_float(source, 22050), 22050)
    assert grid is not None

    written, prepared = render_beat_track(source, grid, 45.0, tmp_path / "prepared.wav")

    with wave.open(str(written)) as result:
        seconds = result.getnframes() / result.getframerate()
    assert seconds >= 45.0
    assert prepared.duration == pytest.approx(seconds, abs=0.01)
    assert prepared.downbeats[0] == 0.0


def _params(tmp_path: Path, *, beat_sync: bool, music: Path | None):
    from immich_memories.config import Config
    from immich_memories.generate import GenerationParams

    config = Config()
    config.audio.beat_sync = beat_sync
    return GenerationParams(
        clips=[],
        output_path=tmp_path / "film.mp4",
        config=config,
        music_path=music,
        target_duration_seconds=30.0,
    )


def test_beat_sync_plays_a_prepared_track_that_starts_on_a_bar(tmp_path: Path) -> None:
    from immich_memories.recap.beat_track import beat_track_for

    source = tmp_path / "clicks.wav"
    _click_track(source, 120.0, 20.0, offset=0.6)

    beat = beat_track_for(_params(tmp_path, beat_sync=True, music=source), [])

    assert beat is not None
    track, grid = beat
    assert track != source and track.is_file()
    assert grid.downbeats[0] == 0.0
    assert grid.duration >= 30.0


def test_beat_sync_off_or_without_a_track_cuts_as_usual(tmp_path: Path) -> None:
    from immich_memories.recap.beat_track import beat_track_for

    source = tmp_path / "clicks.wav"
    _click_track(source, 120.0, 20.0, offset=0.6)

    assert beat_track_for(_params(tmp_path, beat_sync=False, music=source), []) is None
    assert (
        beat_track_for(_params(tmp_path, beat_sync=True, music=tmp_path / "nowhere.wav"), [])
        is None
    )


def test_without_music_the_track_comes_from_the_films_mood_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from immich_memories.recap.beat_track import beat_track_for

    library = tmp_path / "music"
    for mood, bpm in (("calm", 80.0), ("energetic", 128.0)):
        (library / mood).mkdir(parents=True)
        _click_track(library / mood / f"{mood}.wav", bpm, 20.0, offset=0.3)
    params = _params(tmp_path, beat_sync=True, music=None)
    params.config.audio.local_music_dir = str(library)
    # WHY: the mood reader is the music phase's boundary (an LLM or the film's facts).
    monkeypatch.setattr(
        "immich_memories.generate_music.music_evidence",
        lambda _config, clips, _attempt, _memory_type: (clips, "energetic", None),
    )

    beat = beat_track_for(params, [])

    assert beat is not None
    assert beat[0].stem == "energetic"
    assert beat[1].bpm == pytest.approx(128.0, abs=2.0)


def _sectioned_grid(bpm: float, seconds: float = 120.0) -> BeatGrid:
    """A track whose middle third is its loud section."""
    grid = _grid(bpm, seconds)
    third = len(grid.beats) // 3
    energy = tuple(1.0 if third <= i < 2 * third else 0.5 for i in range(len(grid.beats)))
    return replace(grid, energy=energy)


def test_loud_sections_are_found_and_an_even_track_has_none() -> None:
    sectioned = _sectioned_grid(120.0)
    third = len(sectioned.beats) // 3

    loud = loud_beats(sectioned.energy)

    assert all(loud[third + 8 : 2 * third - 8])
    assert not any(loud[: third - 8]) and not any(loud[2 * third + 8 :])
    assert not any(loud_beats(_grid(120.0).energy))


def test_shots_run_shorter_in_the_loud_section_and_still_cut_on_beats() -> None:
    grid = _sectioned_grid(120.0)
    clips = _film([3.5] * 30)
    transitions = ["cut"] * (len(clips) - 1)

    snapped = snap_to_beats(
        clips, transitions, grid=grid, fps=FPS, fade_seconds=0.5, playable_seconds=_playable(1.0)
    )

    beats = {round(b * FPS) for b in grid.beats}
    changes = _changes(snapped, transitions, 0.5)
    assert all(change in beats for change in changes)
    loud = loud_beats(grid.energy)
    starts = [0, *changes[:-1]]
    beat_index = {round(b * FPS): i for i, b in enumerate(grid.beats)}
    in_loud = [
        shot.duration
        for shot, start in zip(snapped[1:-1], starts[1:-1], strict=True)
        if loud[beat_index[start]]
    ]
    in_quiet = [
        shot.duration
        for shot, start in zip(snapped[1:-1], starts[1:-1], strict=True)
        if not loud[beat_index[start]]
    ]
    assert in_loud and in_quiet
    assert max(in_loud) < min(in_quiet)


def test_the_engine_retimes_planned_clips_but_not_a_live_interval() -> None:
    from immich_memories.processing.assembly_config import (
        AssemblySettings,
        standalone_assembly_encoding_plan,
    )
    from immich_memories.processing.assembly_engine import AssemblyEngine
    from immich_memories.processing.clip_encoder import ClipEncoder
    from immich_memories.processing.ffmpeg_prober import FFmpegProber

    settings = AssemblySettings(
        encoding_plan=standalone_assembly_encoding_plan(),
        beat_grid=_grid(100.0),
        beat_locked=frozenset({"a3"}),
    )
    prober = FFmpegProber(settings)
    engine = AssemblyEngine(settings, prober, ClipEncoder(settings, prober))
    clips = _film(CONTENT)
    transitions = ["cut"] * (len(clips) - 1)

    # WHY private: the public path renders the whole film; this is the seam beat sync adds.
    snapped = engine._snapped_to_beats(clips, transitions, FPS)

    assert snapped[4] is clips[4]
    beats = {round(b * FPS) for b in _grid(100.0).beats}
    changes = _changes(snapped, transitions, 0.5)
    assert sum(change in beats for change in changes) == len(changes) - 1
