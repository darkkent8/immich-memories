"""Recap statistics for one month or one calendar year of a library.

`compute_stats` is a pure function over `RecapAsset`s, the few facts a recap needs from each
picture. Every date is the picture's own local date, the one Immich's timeline files it under, so
a New Year's Eve party abroad counts for 31 December wherever the server runs.

`RecapStats.to_dict()` is the stable JSON shape the recap's stats cards read; its keys are
documented in `docs-site/docs/reference/recap-stats.md`.
"""

from __future__ import annotations

import calendar
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

SCHEMA_VERSION = 1
DEFAULT_TOP = 5


@dataclass(frozen=True)
class RecapPeriod:
    """A calendar year, one month of it when `month` is set, or the days `first` to `last`."""

    year: int
    month: int | None = None
    first: date | None = None
    last: date | None = None

    def __post_init__(self) -> None:
        if self.month is not None and not 1 <= self.month <= 12:
            raise ValueError(f"month must be 1 to 12, not {self.month}")

    @property
    def kind(self) -> str:
        if self.first is not None and self.last is not None:
            return "day" if self.first == self.last else "week"
        return "year" if self.month is None else "month"

    @property
    def start(self) -> date:
        if self.first is not None:
            return self.first
        return date(self.year, self.month or 1, 1)

    @property
    def end(self) -> date:
        if self.last is not None:
            return self.last
        month = self.month or 12
        return date(self.year, month, calendar.monthrange(self.year, month)[1])

    def contains(self, day: date) -> bool:
        return self.start <= day <= self.end


@dataclass(frozen=True)
class RecapPerson:
    id: str
    name: str


@dataclass(frozen=True)
class RecapAsset:
    """What the recap reads from one picture or video."""

    id: str
    local_date: date
    is_video: bool = False
    people: tuple[RecapPerson, ...] = ()
    city: str | None = None
    country: str | None = None


@dataclass(frozen=True)
class PersonCount:
    id: str
    name: str
    count: int


@dataclass(frozen=True)
class PlaceCount:
    city: str | None
    country: str | None
    count: int


@dataclass(frozen=True)
class Streak:
    days: int
    start: date
    end: date


@dataclass(frozen=True)
class MonthCount:
    month: date  # the first of the month
    count: int


@dataclass(frozen=True)
class DayCount:
    day: date
    count: int


@dataclass(frozen=True)
class RecapStats:
    period: RecapPeriod
    photos: int
    videos: int
    days_with_pictures: int
    top_people: list[PersonCount] = field(default_factory=list)
    top_places: list[PlaceCount] = field(default_factory=list)
    longest_streak: Streak | None = None
    busiest_month: MonthCount | None = None
    busiest_day: DayCount | None = None

    @property
    def total(self) -> int:
        return self.photos + self.videos

    def to_dict(self) -> dict[str, Any]:
        """The documented JSON shape; dates are ISO strings, an empty period gives nulls."""
        streak, month, day = self.longest_streak, self.busiest_month, self.busiest_day
        return {
            "schema_version": SCHEMA_VERSION,
            "period": {
                "kind": self.period.kind,
                "year": self.period.year,
                "month": self.period.month,
                "start": self.period.start.isoformat(),
                "end": self.period.end.isoformat(),
            },
            "counts": {"photos": self.photos, "videos": self.videos, "total": self.total},
            "days_with_pictures": self.days_with_pictures,
            "top_people": [{"id": p.id, "name": p.name, "count": p.count} for p in self.top_people],
            "top_places": [
                {"city": p.city, "country": p.country, "count": p.count} for p in self.top_places
            ],
            "longest_streak": None
            if streak is None
            else {
                "days": streak.days,
                "start": streak.start.isoformat(),
                "end": streak.end.isoformat(),
            },
            "busiest_month": None
            if month is None
            else {"month": month.month.strftime("%Y-%m"), "count": month.count},
            "busiest_day": None
            if day is None
            else {"date": day.day.isoformat(), "count": day.count},
        }


def compute_stats(
    assets: Iterable[RecapAsset], period: RecapPeriod, *, top: int = DEFAULT_TOP
) -> RecapStats:
    """Count a period's pictures: totals, top people and places, streak, busiest month and day.

    Assets whose local date falls outside the period are ignored, and an asset listed twice
    counts once. Ties break towards the earlier date, then by name, so the result is stable.
    """
    in_period = {a.id: a for a in assets if period.contains(a.local_date)}
    kept = list(in_period.values())
    per_day = Counter(a.local_date for a in kept)
    per_month = Counter(a.local_date.replace(day=1) for a in kept)
    videos = sum(1 for a in kept if a.is_video)
    return RecapStats(
        period=period,
        photos=len(kept) - videos,
        videos=videos,
        days_with_pictures=len(per_day),
        top_people=_top_people(kept, top),
        top_places=_top_places(kept, top),
        longest_streak=longest_streak(per_day),
        busiest_month=_busiest(per_month, MonthCount),
        busiest_day=_busiest(per_day, DayCount),
    )


def longest_streak(days: Iterable[date]) -> Streak | None:
    """The longest run of consecutive days; the earliest wins a tie, None for no days."""
    best: Streak | None = None
    run_start: date | None = None
    previous: date | None = None
    for day in sorted(set(days)):
        if previous is None or day - previous != timedelta(days=1):
            run_start = day
        previous = day
        assert run_start is not None
        length = (day - run_start).days + 1
        if best is None or length > best.days:
            best = Streak(days=length, start=run_start, end=day)
    return best


def _busiest(counts: Counter[date], make: type[MonthCount] | type[DayCount]) -> Any:
    if not counts:
        return None
    when, count = min(counts.items(), key=lambda item: (-item[1], item[0]))
    return make(when, count)


def _top_people(assets: list[RecapAsset], top: int) -> list[PersonCount]:
    counts: Counter[RecapPerson] = Counter()
    for asset in assets:
        counts.update({p for p in asset.people if p.name.strip()})
    ranked = sorted(
        counts.items(), key=lambda item: (-item[1], item[0].name.casefold(), item[0].id)
    )
    return [PersonCount(id=p.id, name=p.name, count=n) for p, n in ranked[:top]]


def _top_places(assets: list[RecapAsset], top: int) -> list[PlaceCount]:
    counts = Counter((a.city, a.country) for a in assets if a.city or a.country)
    ranked = sorted(
        counts.items(),
        key=lambda item: (-item[1], (item[0][1] or "").casefold(), (item[0][0] or "").casefold()),
    )
    return [PlaceCount(city=city, country=country, count=n) for (city, country), n in ranked[:top]]
