"""Music styles: the picker prefers the styles you like within the film's mood."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from immich_memories.audio.bundled_music import bundled_track_for_mood


def _library(tmp_path: Path, names: dict[str, list[str]]) -> Path:
    for mood, files in names.items():
        (tmp_path / mood).mkdir(parents=True)
        for name in files:
            (tmp_path / mood / name).write_bytes(b"")
    return tmp_path


def test_a_preferred_style_wins_within_the_mood(tmp_path: Path) -> None:
    library = _library(
        tmp_path,
        {"happy": ["happy_citypop_s1.opus", "happy_lofi_s2.opus", "happy_funk_s3.opus"]},
    )

    picks = {
        bundled_track_for_mood("happy", library=library, styles=("lofi",)).name for _ in range(20)
    }

    assert picks == {"happy_lofi_s2.opus"}


@pytest.mark.parametrize(
    ("style", "expected"),
    [
        ("pop", {"the-synth-pop-1.mp3", "party_pop_2.mp3"}),
        ("future bass", {"future-bass-3.mp3"}),
        ("lo-fi", {"chill_lofi_4.mp3"}),
    ],
)
def test_a_style_matches_whole_words_in_the_file_name(
    tmp_path: Path, style: str, expected: set[str]
) -> None:
    library = _library(
        tmp_path,
        {
            "happy": [
                "the-synth-pop-1.mp3",
                "party_pop_2.mp3",
                "future-bass-3.mp3",
                "chill_lofi_4.mp3",
                "happy_citypop_5.mp3",
            ]
        },
    )

    picks = {
        bundled_track_for_mood("happy", library=library, styles=(style,)).name for _ in range(40)
    }

    assert picks == expected


def test_a_mood_with_none_of_the_styles_plays_any_of_its_tracks(tmp_path: Path) -> None:
    library = _library(tmp_path, {"calm": ["calm_piano_s1.opus"]})

    track = bundled_track_for_mood("calm", library=library, styles=("lofi",))

    assert track is not None and track.name == "calm_piano_s1.opus"


SLOW, FAST = 68.0, 128.0


def _flat(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A folder of loose tracks: slow-lofi, fast-pop, mid-acoustic."""
    for name in ("slow-lofi.mp3", "fast-pop.mp3", "mid-acoustic.mp3"):
        (tmp_path / name).write_bytes(b"")
    tempo = {"slow-lofi.mp3": SLOW, "fast-pop.mp3": FAST, "mid-acoustic.mp3": 96.0}
    # WHY: reading a tempo decodes the audio; the table stands in for that boundary.
    monkeypatch.setattr(
        "immich_memories.audio.beat_tracker.detect_beat_grid",
        lambda p: SimpleNamespace(bpm=tempo[p.name]),
    )
    return tmp_path


def test_loose_tracks_serve_any_mood_and_calm_prefers_the_slow_ones(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    library = _flat(tmp_path, monkeypatch)

    picks = {bundled_track_for_mood("calm", library=library).name for _ in range(40)}

    assert picks == {"slow-lofi.mp3"}


def test_an_energetic_film_prefers_the_fast_loose_tracks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    library = _flat(tmp_path, monkeypatch)

    picks = {bundled_track_for_mood("energetic", library=library).name for _ in range(40)}

    assert picks == {"fast-pop.mp3"}


def test_styles_narrow_the_loose_tracks_after_tempo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    library = _flat(tmp_path, monkeypatch)

    picks = {
        bundled_track_for_mood("happy", library=library, styles=("acoustic",)).name
        for _ in range(40)
    }

    assert picks == {"mid-acoustic.mp3"}


def test_a_mood_folder_still_beats_loose_tracks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    library = _flat(tmp_path, monkeypatch)
    (library / "calm").mkdir()
    (library / "calm" / "calm_piano.mp3").write_bytes(b"")

    track = bundled_track_for_mood("calm", library=library)

    assert track is not None and track.name == "calm_piano.mp3"


def test_your_flat_folder_beats_the_bundle_for_a_mood_it_has_no_folder_for(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from immich_memories.audio.bundled_music import library_has_tracks, music_library_for_mood

    library = _flat_dir(tmp_path, monkeypatch)
    bundle = tmp_path / "bundle"
    (bundle / "happy").mkdir(parents=True)
    (bundle / "happy" / "b.opus").write_bytes(b"")

    assert library_has_tracks(library)
    assert music_library_for_mood("happy", library, bundle) == library
    assert music_library_for_mood("calm", library, bundle) == library


def _flat_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    mine = tmp_path / "mine"
    mine.mkdir()
    return _flat(mine, monkeypatch)
