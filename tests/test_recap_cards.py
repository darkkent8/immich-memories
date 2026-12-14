"""What the recap's stats cards say: the mapping from stats to cards, and the count-up."""

from __future__ import annotations

from datetime import date, datetime, time

import pytest

from immich_memories.recap.cards import (
    cards_from_stats,
    count_up,
    load_recap_deck,
    period_from_range,
)
from immich_memories.recap.stats import (
    DayCount,
    MonthCount,
    PersonCount,
    PlaceCount,
    RecapAsset,
    RecapPeriod,
    RecapPerson,
    RecapStats,
    Streak,
    compute_stats,
)


def _stats(period: RecapPeriod, **overrides) -> RecapStats:
    fields = {
        "photos": 99,
        "videos": 7,
        "days_with_pictures": 20,
        "top_people": [PersonCount("p1", "Alex", 30), PersonCount("p2", "Sam", 12)],
        "top_places": [
            PlaceCount("Springfield", "Exampleland", 40),
            PlaceCount(None, "Exampleland", 5),
            PlaceCount(None, None, 2),
        ],
        "longest_streak": Streak(12, date(2025, 7, 1), date(2025, 7, 12)),
        "busiest_month": MonthCount(date(2025, 8, 1), 126),
        "busiest_day": DayCount(date(2025, 7, 6), 9),
    }
    fields.update(overrides)
    return RecapStats(period=period, **fields)


def _by_kind(cards):
    return {card.kind: card for card in cards}


def test_a_month_gets_every_card_with_its_numbers_and_busiest_day():
    cards = _by_kind(cards_from_stats(_stats(RecapPeriod(2025, 7))))

    assert list(cards) == ["totals", "people", "places", "streak", "busiest"]
    assert cards["totals"].heading == "July 2025 in pictures"
    assert [(r.value, r.label) for r in cards["totals"].rows] == [(99, "photos"), (7, "videos")]
    assert [r.label for r in cards["people"].rows] == ["Alex", "Sam"]
    assert cards["people"].rows[0].person_id == "p1"
    assert [r.label for r in cards["places"].rows] == ["Springfield, Exampleland", "Exampleland"]
    assert cards["streak"].rows[0].value == 12
    assert cards["streak"].rows[0].label == "days in a row"
    assert cards["streak"].caption == "1 Jul – 12 Jul"
    assert cards["busiest"].heading == "Busiest day: Sunday 6 July"
    assert (cards["busiest"].rows[0].value, cards["busiest"].rows[0].label) == (9, "pictures")


def test_a_year_names_its_busiest_month():
    cards = _by_kind(cards_from_stats(_stats(RecapPeriod(2025))))

    assert cards["totals"].heading == "2025 in pictures"
    assert cards["busiest"].heading == "Busiest month: August"
    assert cards["busiest"].rows[0].value == 126


def test_a_card_without_data_is_left_out():
    stats = _stats(
        RecapPeriod(2025, 7),
        videos=0,
        top_people=[],
        top_places=[],
        longest_streak=Streak(1, date(2025, 7, 3), date(2025, 7, 3)),
    )

    cards = _by_kind(cards_from_stats(stats))

    assert list(cards) == ["totals", "busiest"]
    assert [r.label for r in cards["totals"].rows] == ["photos"]


def test_an_empty_period_has_no_cards():
    stats = compute_stats([], RecapPeriod(2025, 7))

    assert cards_from_stats(stats) == []


@pytest.mark.parametrize(
    ("start", "end", "expected"),
    [
        (date(2025, 7, 1), date(2025, 7, 31), RecapPeriod(2025, 7)),
        (date(2024, 2, 1), date(2024, 2, 29), RecapPeriod(2024, 2)),
        (date(2025, 1, 1), date(2025, 12, 31), RecapPeriod(2025)),
        (date(2025, 7, 2), date(2025, 7, 31), None),
        (date(2025, 7, 1), date(2025, 8, 31), None),
        (None, date(2025, 7, 31), None),
        # The generation window: the first instant of the first day to the last of the last.
        (datetime(2025, 7, 1), datetime.combine(date(2025, 7, 31), time.max), RecapPeriod(2025, 7)),
        (datetime(2025, 1, 1), datetime.combine(date(2025, 12, 31), time.max), RecapPeriod(2025)),
    ],
)
def test_a_range_is_a_period_only_when_it_is_exactly_one_month_or_year(start, end, expected):
    assert period_from_range(start, end) == expected


def test_count_up_starts_at_zero_settles_early_and_never_goes_down():
    values = [count_up(126, i / 100, 3.0) for i in range(0, 301)]

    assert values[0] == 0
    assert values == sorted(values)
    assert count_up(126, 0.6 * 3.0, 3.0) == 126
    assert values[-1] == 126


class _Source:
    """A library with two pictures of Alex, whose face cannot be fetched."""

    def __init__(self):
        self.thumbnails = ["p1", "p2"]

    def generated_asset_ids(self, within=None):
        return frozenset()

    def get_assets_for_date_range(self, date_range):
        return []

    def get_person_thumbnail(self, person_id):
        if person_id == "p2":
            raise RuntimeError("gone")
        return b"png-bytes"


def test_the_deck_keeps_the_faces_it_could_fetch_and_skips_the_rest(monkeypatch):
    people = (RecapPerson("p1", "Alex"), RecapPerson("p2", "Sam"))
    assets = [RecapAsset("a1", date(2025, 7, 2), people=people)]
    # WHY: the Immich read; the cards and the face fetching are what this test runs.
    monkeypatch.setattr("immich_memories.recap.cards.load_recap_assets", lambda *_a: assets)

    deck = load_recap_deck(_Source(), RecapPeriod(2025, 7))

    assert deck.faces == {"p1": b"png-bytes"}
    assert "people" in {card.kind for card in deck.cards}


@pytest.mark.feature("recap.generate-recap-card-kinds")
def test_a_kinds_filter_keeps_only_those_cards_and_skips_the_faces(monkeypatch):
    people = (RecapPerson("p1", "Alex"),)
    assets = [RecapAsset("a1", date(2025, 7, 2), people=people)]
    monkeypatch.setattr("immich_memories.recap.cards.load_recap_assets", lambda *_a: assets)

    deck = load_recap_deck(_Source(), RecapPeriod(2025, 7), kinds=["totals"])

    assert [card.kind for card in deck.cards] == ["totals"]
    assert deck.faces == {}


@pytest.mark.feature("recap.generate-recap-card-kinds")
def test_card_kinds_parse_from_the_flag_value():
    from immich_memories.recap.cards import parse_card_kinds

    assert parse_card_kinds("totals, places") == ["totals", "places"]
    assert parse_card_kinds(None) is None
    assert parse_card_kinds("") is None
    with pytest.raises(ValueError, match="weather"):
        parse_card_kinds("totals,weather")


class TestWeekCards:
    def test_a_monday_start_range_of_up_to_seven_days_is_a_week(self):
        full = period_from_range(date(2026, 12, 7), date(2026, 12, 13))
        partial = period_from_range(datetime(2026, 12, 7), datetime(2026, 12, 10))
        assert full == RecapPeriod(2026, first=date(2026, 12, 7), last=date(2026, 12, 13))
        assert partial is not None
        assert (partial.start, partial.end) == (date(2026, 12, 7), date(2026, 12, 10))

    def test_other_ranges_are_not_a_week(self):
        assert period_from_range(date(2026, 12, 8), date(2026, 12, 13)) is None  # a Tuesday
        assert period_from_range(date(2026, 12, 7), date(2026, 12, 14)) is None  # eight days

    def test_months_and_years_still_win(self):
        assert period_from_range(date(2026, 6, 1), date(2026, 6, 30)) == RecapPeriod(2026, 6)
        assert period_from_range(date(2026, 1, 1), date(2026, 12, 31)) == RecapPeriod(2026)

    @pytest.mark.parametrize(
        ("first", "last", "heading"),
        [
            (date(2026, 12, 7), date(2026, 12, 13), "7–13 December 2026 in pictures"),
            (date(2026, 11, 30), date(2026, 12, 6), "30 November – 6 December 2026 in pictures"),
            (date(2026, 12, 28), date(2027, 1, 3), "28 December 2026 – 3 January 2027 in pictures"),
        ],
    )
    def test_the_totals_heading_names_the_dates(self, first, last, heading):
        period = RecapPeriod(first.year, first=first, last=last)
        cards = cards_from_stats(_stats(period))
        assert cards[0].kind == "totals"
        assert cards[0].heading == heading

    def test_a_week_has_a_busiest_day_not_a_busiest_month(self):
        period = RecapPeriod(2026, first=date(2026, 12, 7), last=date(2026, 12, 13))
        stats = _stats(period, busiest_day=DayCount(date(2026, 12, 9), 14))
        busiest = next(c for c in cards_from_stats(stats) if c.kind == "busiest")
        assert busiest.heading == "Busiest day: Wednesday 9 December"
