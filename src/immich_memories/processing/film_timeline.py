"""What the finished film spends its seconds on: content, titles, and map time on top.

A trip's maps fly and then hold (6 to 8 s), where the card or title they replace
costs its regular length (the divider or title duration). The film's budget only
ever reserved the regular length, so the difference is extra: it goes on top of
the requested length rather than out of the pictures, and is reported as such.
Recap stats cards (`--recap-cards`) are never in the budget either: they go on top the same way.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from immich_memories.processing.assembly_config import AssemblyClip

# The asset id of every recap stats card clip starts with this.
RECAP_CARD_PREFIX = "recap_card_"


@dataclass(frozen=True)
class FilmTimeline:
    """Seconds of content, of titles at their regular cost, and of map time past it."""

    content_seconds: float
    title_seconds: float
    map_extra_seconds: float
    recap_card_seconds: float = 0.0

    @property
    def seconds_on_top(self) -> float:
        """Seconds the film may run past its requested length: map time and recap cards."""
        return self.map_extra_seconds + self.recap_card_seconds

    def as_dict(self) -> dict[str, float]:
        """The rounded numbers a run record keeps; recap cards only when the film has them."""
        record = {key: round(value, 1) for key, value in asdict(self).items()}
        if not self.recap_card_seconds:
            del record["recap_card_seconds"]
        return record

    def describe(self) -> str:
        """One line for a log or a run summary."""
        line = (
            f"{self.content_seconds:.1f}s content + {self.title_seconds:.1f}s titles"
            f" + {self.map_extra_seconds:.1f}s map extra"
        )
        if self.recap_card_seconds:
            line += f" + {self.recap_card_seconds:.1f}s recap cards"
        return line


def _regular_seconds(clip: AssemblyClip, title_settings: Any) -> float | None:
    """What a map-capable screen costs in the budget, or None for any other clip."""
    if clip.asset_id == "title_screen":
        return float(title_settings.title_duration)
    if clip.asset_id.startswith("location_"):
        return float(title_settings.month_divider_duration)
    return None


def measure_film_timeline(final_clips: list[AssemblyClip], title_settings: Any) -> FilmTimeline:
    """Split a composed clip list into content, regular title time and map extra."""
    content = titles = extra = cards = 0.0
    for clip in final_clips:
        if not clip.is_title_screen:
            content += clip.duration
            continue
        if clip.asset_id.startswith(RECAP_CARD_PREFIX):
            cards += clip.duration
            continue
        regular = _regular_seconds(clip, title_settings)
        over = max(0.0, clip.duration - regular) if regular is not None else 0.0
        titles += clip.duration - over
        extra += over
    return FilmTimeline(content, titles, extra, cards)
