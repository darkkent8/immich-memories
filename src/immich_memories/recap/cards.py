"""The recap's stats cards as data: what each card says, before any pixel is drawn.

`cards_from_stats` maps `RecapStats` to cards and skips a card whose data is empty.
`load_recap_deck` reads the library once and fetches the faces of the top people. Layout is in
`cards_layout.py` and drawing and encoding in `cards_render.py`.
"""

from __future__ import annotations

import logging
from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Protocol

from immich_memories.recap.loader import RecapSource, load_recap_assets
from immich_memories.recap.stats import (
    DEFAULT_TOP,
    PlaceCount,
    RecapPeriod,
    RecapStats,
    compute_stats,
)

logger = logging.getLogger(__name__)

CARD_KINDS = ("totals", "people", "places", "streak", "busiest")

MONTHS = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)  # fmt: skip
_WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


@dataclass(frozen=True)
class CardRow:
    """One line of a card: a big number with its label, or a name with its count."""

    label: str
    value: int
    person_id: str | None = None


@dataclass(frozen=True)
class RecapCard:
    kind: str  # "totals", "people", "places", "streak" or "busiest"
    heading: str
    rows: tuple[CardRow, ...]
    caption: str | None = None
    unit: str = ""  # what a list row counts, shown after its number


@dataclass
class RecapCardDeck:
    cards: list[RecapCard] = field(default_factory=list)
    faces: dict[str, bytes] = field(default_factory=dict)


class RecapDeckSource(RecapSource, Protocol):
    def get_person_thumbnail(self, person_id: str) -> bytes: ...


def period_from_range(start: date | None, end: date | None) -> RecapPeriod | None:
    """The calendar month or year a date range covers exactly, or a Monday-start week, else None."""
    if start is None or end is None:
        return None
    # The generation window arrives as datetimes, and a datetime never equals a date.
    start, end = _as_date(start), _as_date(end)
    for period in (RecapPeriod(start.year), RecapPeriod(start.year, start.month)):
        if period.start == start and period.end == end:
            return period
    if start.weekday() == 0 and 0 <= (end - start).days <= 6:
        return RecapPeriod(start.year, first=start, last=end)
    return None


def _as_date(value: date) -> date:
    return value.date() if isinstance(value, datetime) else value


def count_up(value: int, t: float, duration: float) -> int:
    """The number shown t seconds in: 0 at the start, settled from 60% of the duration on."""
    settle = 0.6 * duration
    if value <= 0 or t >= settle or settle <= 0:
        return max(value, 0)
    progress = max(t, 0.0) / settle
    return int(value * (1.0 - (1.0 - progress) ** 3))


def _pluralise(count: int, singular: str, plural: str) -> str:
    return singular if count == 1 else plural


def _place_label(place: PlaceCount) -> str:
    return ", ".join(part for part in (place.city, place.country) if part)


def range_heading(start: date, end: date) -> str:
    """`7–13 December 2026`, `30 November – 6 December 2026`, or across a new year in full."""
    if start == end:
        return f"{start.day} {MONTHS[start.month - 1]} {start.year}"
    if start.year != end.year:
        first = f"{start.day} {MONTHS[start.month - 1]} {start.year}"
        return f"{first} – {end.day} {MONTHS[end.month - 1]} {end.year}"
    if start.month != end.month:
        first = f"{start.day} {MONTHS[start.month - 1]}"
        return f"{first} – {end.day} {MONTHS[end.month - 1]} {end.year}"
    return f"{start.day}–{end.day} {MONTHS[end.month - 1]} {end.year}"


def _totals_card(stats: RecapStats) -> RecapCard | None:
    if stats.total == 0:
        return None
    period = stats.period
    if period.kind in ("week", "day"):
        heading = range_heading(period.start, period.end)
    elif period.month:
        heading = f"{MONTHS[period.month - 1]} {period.year}"
    else:
        heading = str(period.year)
    rows = [
        CardRow(_pluralise(count, singular, plural), count)
        for count, singular, plural in (
            (stats.photos, "photo", "photos"),
            (stats.videos, "video", "videos"),
        )
        if count
    ]
    return RecapCard("totals", f"{heading} in pictures", tuple(rows))


def _people_card(stats: RecapStats) -> RecapCard | None:
    if not stats.top_people:
        return None
    rows = tuple(CardRow(p.name, p.count, p.id) for p in stats.top_people)
    return RecapCard("people", "Most photographed", rows, unit="pictures")


def _places_card(stats: RecapStats) -> RecapCard | None:
    rows = tuple(
        CardRow(label, place.count) for place in stats.top_places if (label := _place_label(place))
    )
    return RecapCard("places", "Favourite places", rows, unit="pictures") if rows else None


def _streak_card(stats: RecapStats) -> RecapCard | None:
    streak = stats.longest_streak
    if streak is None or streak.days < 2:
        return None
    caption = f"{streak.start.day} {MONTHS[streak.start.month - 1][:3]} – "
    caption += f"{streak.end.day} {MONTHS[streak.end.month - 1][:3]}"
    return RecapCard("streak", "Longest streak", (CardRow("days in a row", streak.days),), caption)


def _busiest_card(stats: RecapStats) -> RecapCard | None:
    if stats.period.kind == "year":
        if stats.busiest_month is None:
            return None
        heading = f"Busiest month: {MONTHS[stats.busiest_month.month.month - 1]}"
        count = stats.busiest_month.count
    else:
        if stats.busiest_day is None:
            return None
        day = stats.busiest_day.day
        heading = f"Busiest day: {_WEEKDAYS[day.weekday()]} {day.day} {MONTHS[day.month - 1]}"
        count = stats.busiest_day.count
    return RecapCard(
        "busiest", heading, (CardRow(_pluralise(count, "picture", "pictures"), count),)
    )


def cards_from_stats(stats: RecapStats) -> list[RecapCard]:
    """Totals, people, places, streak and busiest month or day; a card without data is left out."""
    builders = (_totals_card, _people_card, _places_card, _streak_card, _busiest_card)
    return [card for build in builders if (card := build(stats)) is not None]


def parse_card_kinds(value: str | None) -> list[str] | None:
    """Parse a comma-separated card list; blank means every card, unknown names raise."""
    names = [n.strip() for n in (value or "").split(",") if n.strip()]
    unknown = [n for n in names if n not in CARD_KINDS]
    if unknown:
        raise ValueError(f"Unknown recap card kind(s): {', '.join(unknown)}")
    return names or None


def load_recap_deck(
    client: RecapDeckSource,
    period: RecapPeriod,
    *,
    top: int = DEFAULT_TOP,
    kinds: Collection[str] | None = None,
) -> RecapCardDeck:
    """Read the period's pictures, build the cards and fetch the top people's faces.

    `kinds` keeps only those cards (None or empty keeps all); faces are fetched only
    when the people card is kept.
    """
    stats = compute_stats(load_recap_assets(client, period), period, top=top)
    wanted = set(kinds) if kinds else set(CARD_KINDS)
    faces: dict[str, bytes] = {}
    for person in stats.top_people if "people" in wanted else ():
        try:
            faces[person.id] = client.get_person_thumbnail(person.id)
        except Exception:
            # WHY broad: a missing face only means the card draws an initial instead.
            logger.warning("Could not fetch a face for a recap card; drawing an initial")
    cards = [c for c in cards_from_stats(stats) if c.kind in wanted]
    return RecapCardDeck(cards=cards, faces=faces)
