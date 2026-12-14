"""The recap's statistics over a month or a year, on each picture's own local date."""

from __future__ import annotations

from datetime import date

import pytest

from immich_memories.recap.stats import (
    RecapAsset,
    RecapPeriod,
    RecapPerson,
    compute_stats,
    longest_streak,
)

YEAR = RecapPeriod(2025)
JULY = RecapPeriod(2025, 7)
KIT = RecapPerson("p-kit", "Kit")
ROBIN = RecapPerson("p-robin", "Robin")
UNNAMED = RecapPerson("p-unnamed", "")


def _on(day: date, n: int = 1, **kw) -> list[RecapAsset]:
    return [
        RecapAsset(id=f"{day.isoformat()}-{kw.get('city')}-{i}", local_date=day, **kw)
        for i in range(n)
    ]


def test_no_pictures_gives_zero_counts_and_nulls():
    stats = compute_stats([], JULY)

    assert stats.total == 0
    assert stats.days_with_pictures == 0
    assert stats.longest_streak is None
    assert stats.busiest_month is None
    assert stats.busiest_day is None
    assert stats.to_dict()["longest_streak"] is None


def test_a_single_day_is_a_one_day_streak_and_the_busiest_day():
    stats = compute_stats(_on(date(2025, 7, 9), 3), JULY)

    assert (stats.longest_streak.days, stats.longest_streak.start, stats.longest_streak.end) == (
        1,
        date(2025, 7, 9),
        date(2025, 7, 9),
    )
    assert (stats.busiest_day.day, stats.busiest_day.count) == (date(2025, 7, 9), 3)


def test_photos_and_videos_are_counted_apart():
    assets = _on(date(2025, 7, 1), 4) + [RecapAsset("v1", date(2025, 7, 2), is_video=True)]

    counts = compute_stats(assets, JULY).to_dict()["counts"]

    assert counts == {"photos": 4, "videos": 1, "total": 5}


def test_a_streak_crosses_a_month_boundary_in_a_year():
    days = [
        date(2025, 3, 30),
        date(2025, 3, 31),
        date(2025, 4, 1),
        date(2025, 4, 2),
        date(2025, 6, 1),
        date(2025, 6, 2),
    ]
    stats = compute_stats([a for d in days for a in _on(d)], YEAR)

    assert (stats.longest_streak.days, stats.longest_streak.start, stats.longest_streak.end) == (
        4,
        date(2025, 3, 30),
        date(2025, 4, 2),
    )


def test_a_month_recap_stops_its_streak_at_the_month_edge():
    days = [date(2025, 6, 29), date(2025, 6, 30), date(2025, 7, 1), date(2025, 7, 2)]
    stats = compute_stats([a for d in days for a in _on(d)], JULY)

    assert stats.total == 2
    assert (stats.longest_streak.start, stats.longest_streak.days) == (date(2025, 7, 1), 2)


def test_tied_streaks_and_busiest_days_go_to_the_earliest():
    days = [date(2025, 7, 1), date(2025, 7, 2), date(2025, 7, 10), date(2025, 7, 11)]
    stats = compute_stats([a for d in days for a in _on(d, 2)], JULY)

    assert stats.longest_streak.start == date(2025, 7, 1)
    assert stats.busiest_day.day == date(2025, 7, 1)


def test_tied_busiest_months_go_to_the_earliest():
    stats = compute_stats(_on(date(2025, 9, 1), 2) + _on(date(2025, 2, 1), 2), YEAR)

    assert stats.to_dict()["busiest_month"] == {"month": "2025-02", "count": 2}


def test_dates_are_the_pictures_local_dates_not_utc():
    # A picture at 00:30 on 1 January in Brussels is 23:30 UTC on 31 December; its local date
    # is what the loader hands over, and the 2025 recap must not lose it.
    stats = compute_stats(_on(date(2025, 1, 1)), YEAR)
    assert stats.total == 1
    assert compute_stats(_on(date(2025, 1, 1)), RecapPeriod(2024)).total == 0


def test_the_same_asset_listed_twice_counts_once():
    asset = RecapAsset("a1", date(2025, 7, 3))

    assert compute_stats([asset, asset], JULY).total == 1


def test_top_people_are_named_and_counted_once_per_picture():
    assets = _on(date(2025, 7, 1), 3, people=(KIT, ROBIN)) + _on(
        date(2025, 7, 2), 2, people=(KIT, KIT, UNNAMED)
    )

    people = compute_stats(assets, JULY).to_dict()["top_people"]

    assert people == [
        {"id": "p-kit", "name": "Kit", "count": 5},
        {"id": "p-robin", "name": "Robin", "count": 3},
    ]


def test_tied_people_sort_by_name_and_top_limits_the_list():
    assets = _on(date(2025, 7, 1), people=(ROBIN,)) + _on(date(2025, 7, 2), people=(KIT,))

    stats = compute_stats(assets, JULY, top=1)

    assert [p.name for p in stats.top_people] == ["Kit"]


def test_top_places_are_city_and_country_and_skip_unknown_places():
    assets = (
        _on(date(2025, 7, 1), 3, city="Bergen", country="Norway")
        + _on(date(2025, 7, 2), 1, city=None, country="Sweden")
        + _on(date(2025, 7, 3), 5)
    )

    places = compute_stats(assets, JULY).to_dict()["top_places"]

    assert places == [
        {"city": "Bergen", "country": "Norway", "count": 3},
        {"city": None, "country": "Sweden", "count": 1},
    ]


def test_the_json_shape_names_its_period_and_version():
    data = compute_stats(_on(date(2025, 2, 14), 2), RecapPeriod(2025, 2)).to_dict()

    assert data["schema_version"] == 1
    assert data["period"] == {
        "kind": "month",
        "year": 2025,
        "month": 2,
        "start": "2025-02-01",
        "end": "2025-02-28",
    }
    assert data["longest_streak"] == {"days": 1, "start": "2025-02-14", "end": "2025-02-14"}
    assert data["busiest_day"] == {"date": "2025-02-14", "count": 2}
    assert data["days_with_pictures"] == 1


def test_longest_streak_ignores_order_and_repeats():
    days = [date(2025, 5, 3), date(2025, 5, 1), date(2025, 5, 2), date(2025, 5, 2)]

    assert longest_streak(days).days == 3


def test_a_month_outside_1_to_12_is_refused():
    with pytest.raises(ValueError, match="month"):
        RecapPeriod(2025, 13)


def test_a_week_or_a_day_is_its_own_kind_and_covers_its_dates():
    week = RecapPeriod(2026, first=date(2026, 12, 7), last=date(2026, 12, 13))
    day = RecapPeriod(2026, first=date(2026, 12, 7), last=date(2026, 12, 7))
    assert (week.kind, day.kind) == ("week", "day")
    assert (week.start, week.end) == (date(2026, 12, 7), date(2026, 12, 13))
    assert week.contains(date(2026, 12, 13))
    assert not week.contains(date(2026, 12, 14))
    shown = compute_stats([], week).to_dict()["period"]
    assert (shown["kind"], shown["start"], shown["end"]) == ("week", "2026-12-07", "2026-12-13")
