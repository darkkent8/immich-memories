"""`recap stats` reads the period from Immich and prints the documented JSON."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest
from click.testing import CliRunner

from immich_memories.api.models import Asset, AssetType, ExifInfo, Person
from immich_memories.config.loader import Config
from immich_memories.recap.loader import load_recap_assets
from immich_memories.recap.stats import RecapPeriod
from tests.immich_fakes import fake_immich_client


def _asset(key: str, local: datetime, offset_hours: int = 1, **kw) -> Asset:
    """A picture at `local` on a clock `offset_hours` ahead of UTC, as Immich reports it."""
    instant = (local - timedelta(hours=offset_hours)).replace(tzinfo=UTC)
    fields = {
        "id": key,
        "type": kw.pop("type", AssetType.IMAGE),
        "fileCreatedAt": instant,
        "fileModifiedAt": instant,
        "updatedAt": instant,
        "localDateTime": local.replace(tzinfo=UTC),
        "exifInfo": ExifInfo(city=kw.pop("city", None), country=kw.pop("country", None)),
    }
    return Asset(**fields, **kw)


def _client(assets: list[Asset], ours: frozenset[str] = frozenset()):
    client = fake_immich_client()
    client.get_assets_for_date_range.return_value = assets
    client.generated_asset_ids.return_value = ours
    return client


def test_the_loader_uses_local_dates_and_leaves_out_what_a_timeline_hides():
    kit = Person(id="p-kit", name="Kit")
    hidden_person = Person(id="p-hidden", name="Hidden", isHidden=True)
    assets = [
        # 00:30 on New Year's Day in Brussels is still 2024 in UTC.
        _asset(
            "new-year",
            datetime(2025, 1, 1, 0, 30),
            people=[kit, hidden_person],
            city="Brussels",
            country="Belgium",
        ),
        _asset("clip", datetime(2025, 1, 2, 12), type=AssetType.VIDEO),
        _asset("trashed", datetime(2025, 1, 3, 12), isTrashed=True),
        _asset("live-half", datetime(2025, 1, 3, 12), visibility="hidden"),
        _asset("archived", datetime(2025, 1, 4, 12), visibility="archive"),
        _asset("our-film", datetime(2025, 1, 5, 12), type=AssetType.VIDEO),
    ]
    client = _client(assets, ours=frozenset({"our-film"}))

    loaded = load_recap_assets(client, RecapPeriod(2025))

    assert [a.id for a in loaded] == ["new-year", "clip", "archived"]
    first = loaded[0]
    assert first.local_date.isoformat() == "2025-01-01"
    assert [p.name for p in first.people] == ["Kit"]
    assert (first.city, first.country) == ("Brussels", "Belgium")
    assert loaded[1].is_video
    window = client.get_assets_for_date_range.call_args.args[0]
    assert (window.start, window.end.date().isoformat()) == (datetime(2025, 1, 1), "2025-12-31")


def _invoke(client, *args: str):
    from immich_memories.cli import main

    config = Config()
    config.immich.url = "https://immich.example"
    config.immich.api_key = "test-key"
    # WHY: the CLI group loads the user's real config; Immich is the external boundary.
    with (
        patch("immich_memories.cli.init_config_dir"),
        patch("immich_memories.cli.get_config", return_value=config),
        patch("immich_memories.config.get_config", return_value=config),
        patch("immich_memories.api.sync_client.SyncImmichClient") as opened,
    ):
        opened.return_value.__enter__.return_value = client
        return CliRunner().invoke(main, ["recap", "stats", *args], catch_exceptions=False)


@pytest.mark.feature("recap.stats")
def test_recap_stats_prints_json_for_a_month():
    kit = Person(id="p-kit", name="Kit")
    client = _client(
        [
            _asset("a", datetime(2025, 7, 1, 9), people=[kit], city="Bergen", country="Norway"),
            _asset("b", datetime(2025, 7, 2, 9), people=[kit], city="Bergen", country="Norway"),
            _asset("c", datetime(2025, 7, 2, 18)),
        ]
    )

    result = _invoke(client, "--year", "2025", "--month", "7", "--json")

    assert result.exit_code == 0, result.output
    data = json.loads(result.output)
    assert data["period"]["kind"] == "month"
    assert data["counts"] == {"photos": 3, "videos": 0, "total": 3}
    assert data["top_people"] == [{"id": "p-kit", "name": "Kit", "count": 2}]
    assert data["top_places"] == [{"city": "Bergen", "country": "Norway", "count": 2}]
    assert data["longest_streak"] == {"days": 2, "start": "2025-07-01", "end": "2025-07-02"}
    assert data["busiest_day"] == {"date": "2025-07-02", "count": 2}


@pytest.mark.feature("recap.stats")
def test_recap_stats_prints_a_table_by_default():
    client = _client([_asset("a", datetime(2025, 3, 31, 9), city="Bergen", country="Norway")])

    result = _invoke(client, "--year", "2025")

    assert result.exit_code == 0, result.output
    assert "2025 recap" in result.output
    assert "Bergen, Norway (1)" in result.output
    assert "1 days, 2025-03-31 to 2025-03-31" in result.output


def test_recap_stats_refuses_a_month_out_of_range():
    result = _invoke(_client([]), "--year", "2025", "--month", "13")

    assert result.exit_code == 2
