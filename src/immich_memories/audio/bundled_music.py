"""Bundled royalty-free music, used when no generation backend is available.

The music-v3 library (``models fetch``, built into the Docker image) plays when it
is installed. Otherwise the older tracks of the separate ``immich-memories-music``
distribution (the ``music`` extra) do, so a plain install stays small and the
Docker image has music without a GPU or a music server.

Your own folder (``audio.local_music_dir``), laid out the same way, takes the
bundle's place for every mood it has a folder for.
"""

from __future__ import annotations

import itertools
import logging
import random
import re
from collections.abc import Sequence
from pathlib import Path

from immich_memories.audio.mood_analyzer import MOOD_FOLDERS

logger = logging.getLogger(__name__)

_SUFFIXES = (".opus", ".mp3", ".m4a", ".flac", ".ogg", ".wav")

# The package ships five folders; the analyser's mood families are wider than
# that. A near neighbour is better music for the memory than the flat pool, so
# the families with no folder of their own borrow the closest one that has.


def bundled_library() -> Path | None:
    """Directory of bundled tracks: the music-v3 library when installed, else the 0.1.0 package.

    Reads the disk only. A film never downloads music; ``models fetch`` and the
    image build put music-v3 in place ahead of time.
    """
    from immich_memories.music_library import installed_music_v3

    installed = installed_music_v3()
    if installed is not None:
        return installed
    try:
        from immich_memories_music import tracks_dir
    except ImportError:
        logger.info("music-v3 is not installed and the music package is absent; no bundled music")
        return None
    directory = tracks_dir()
    if not directory.is_dir():
        return None
    logger.info("music-v3 is not installed; using the 0.1.0 tracks (run `models fetch`)")
    return directory


def music_library_for_mood(
    mood: str | None,
    own_library: Path | None,
    bundled: Path | None,
    *,
    own_library_named: bool = True,
) -> Path | None:
    """The library a film of this mood picks its music from: your folder, else the bundle.

    Your folder wins for every mood it has tracks for. A mood it lacks plays the
    bundled tracks for that mood; a mood neither has a folder for picks from all
    of your folder, since any track of yours is closer to what you want than any
    bundled one. The log names the mood, never the folder: the path comes from
    the config.
    """
    family = (mood or "").lower()
    if own_library is None or not _all_tracks(own_library):
        # The default folder rarely exists; only a folder someone named is worth a warning.
        log = logger.warning if own_library_named else logger.debug
        log("Your music folder is missing or has no tracks; films use the bundled music")
        return bundled
    # Loose tracks in your folder serve every mood: you need not sort them.
    if not family or _mood_folder_tracks(family, own_library) or _tracks_in(own_library):
        logger.info("Picking %s music from your music folder", family or "any")
        return own_library
    if bundled is not None and bundled.is_dir() and _mood_folder_tracks(family, bundled):
        logger.info("Your music folder has no %s tracks; using the bundled ones", family)
        return bundled
    # Neither library has the mood: any track of yours is closer to what you want.
    logger.info("No library has %s tracks; picking from all of your music folder", family)
    return own_library


def bundled_track_for_mood(
    mood: str | None,
    library: Path | None = None,
    cadence_seconds: float | None = None,
    styles: Sequence[str] = (),
) -> Path | None:
    """Pick a bundled track for a mood, at random so repeats differ.

    Falls back to any bundled track when the mood has no folder of its own: some
    music beats silence, and the analyser's mood vocabulary is wider than the set
    of moods we ship.

    With a photo cadence, the pick stops being random and becomes the track whose
    beat divides that cadence -- the bundled counterpart to asking a generator
    for a beat-aligned tempo (#312). Without photos there is no rhythm to sync
    to, so variety wins and the choice stays random.

    ``styles`` (`audio.music_styles`) narrows the mood's tracks to those whose
    file name names one of them; a mood with none of them keeps all its tracks.
    """
    root = library if library is not None else bundled_library()
    if root is None or not root.is_dir():
        return None

    candidates = _mood_candidates(mood, root)
    if not candidates:
        return None
    candidates = in_styles(candidates, styles) or candidates

    chosen = _fitting_track(candidates, cadence_seconds) or random.choice(candidates)
    logger.info("Using music track: %s/%s", chosen.parent.name, chosen.name)
    return chosen


def _mood_candidates(mood: str | None, root: Path) -> list[Path]:
    """Tracks in the mood's own folder, else the loose ones by tempo, else the whole library."""
    family = (mood or "").lower()
    folder = _mood_folder_tracks(family, root)
    if folder:
        return folder
    loose = _tracks_in(root) if root.is_dir() else []
    return _near_mood_tempo(loose, family) if loose else _all_tracks(root)


# A mood's tempo runs from slow (calm) to fast (energetic); a loose track fits a film
# when its tempo is near. WHY not half or double too: a fast pop track at 128 would then
# pass for a calm one at 64, which is exactly the mistake this is here to avoid.
_SLOWEST_BPM = 70.0
_BPM_SPAN = 60.0
_BPM_TOLERANCE = 25.0


def _near_mood_tempo(tracks: list[Path], family: str) -> list[Path]:
    """The tracks whose tempo suits the mood, else all of them."""
    from immich_memories.audio.beat_tracker import detect_beat_grid
    from immich_memories.audio.generators.ace_step_captions import MOOD_PROFILES

    profile = MOOD_PROFILES.get(MOOD_FOLDERS.get(family, family))
    if profile is None:
        return tracks
    target = _SLOWEST_BPM + _BPM_SPAN * profile.energy
    near = []
    for track in tracks:
        # The beat tracker's tempo, not the coarse one `track_for_cadence` reads: that one
        # lands an octave off often enough to call a fast pop track slow. Read once, kept.
        grid = detect_beat_grid(track)
        if grid is not None and abs(grid.bpm - target) <= _BPM_TOLERANCE:
            near.append(track)
    return near or tracks


def _mood_folder_tracks(family: str, root: Path) -> list[Path]:
    """The tracks of a mood's folder: its own name first, then the near neighbour's.

    The bundle has no folder for some moods; a library of your own may.
    """
    for name in dict.fromkeys((family, MOOD_FOLDERS.get(family, family))):
        folder = root / name
        tracks = _tracks_in(folder) if folder.is_dir() else []
        if tracks:
            return tracks
    return []


def in_styles(tracks: list[Path], styles: Sequence[str]) -> list[Path]:
    """The tracks whose file name names one of ``styles``, as whole words.

    "pop" finds synth-pop and party_pop but not citypop; "lo-fi" and "lofi"
    are the same style, as are "future bass" and future-bass.
    """
    wanted = {_squashed(style) for style in styles} - {""}
    return [track for track in tracks if wanted & _style_words(track.stem)]


def _squashed(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _style_words(stem: str) -> set[str]:
    words = [word for word in re.split(r"[^a-z0-9]+", stem.lower()) if word]
    # WHY pairs: a two-word style ("lo-fi", "future bass") is split by the name's separators.
    return set(words) | {a + b for a, b in itertools.pairwise(words)}


def library_has_tracks(root: Path | None) -> bool:
    """Whether a music library holds at least one track in a mood folder."""
    return root is not None and bool(_all_tracks(root))


def _all_tracks(root: Path) -> list[Path]:
    """Every track in the library: its mood folders, and tracks loose in the folder itself."""
    if not root.is_dir():
        return []
    return sorted(
        [track for child in root.iterdir() if child.is_dir() for track in _tracks_in(child)]
        + _tracks_in(root)
    )


def _tracks_in(folder: Path) -> list[Path]:
    return sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in _SUFFIXES)


def _fitting_track(candidates: list[Path], cadence_seconds: float | None) -> Path | None:
    """The candidate whose beat lands on the cadence, when there is one to land on."""
    if not cadence_seconds:
        return None
    from immich_memories.audio.track_tempo import track_for_cadence

    return track_for_cadence(candidates, cadence_seconds)
