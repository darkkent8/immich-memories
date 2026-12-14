"""Counting one day's pictures for an on-this-day recap job."""

from __future__ import annotations

from datetime import UTC, date, datetime
from types import SimpleNamespace

import pytest

from immich_memories.automation.recap_counts import day_counter
from immich_memories.config.loader import Config
from immich_memories.recap.schedule import RecapPeriod, RecapRender
from tests.conftest import make_asset
from tests.immich_fakes import fake_immich_client

DAY = date(2025, 12, 13)


@pytest.fixture
def config() -> Config:
    return Config(
        immich={
            "url": "http://primary.test:2283",
            "api_key": "primary-key",
            "accounts": {"sam": {"url": "http://sam.test:2283", "api_key": "sam-key"}},
        }
    )


def _render(account: str = "primary", partner: str | None = None) -> RecapRender:
    period = RecapPeriod("on-this-day", 2026, first=date(2026, 12, 13), last=date(2026, 12, 13))
    return RecapRender(
        "d", period, "landscape", "key", None, False, None, None, None, account, partner
    )


@pytest.fixture
def opened(monkeypatch: pytest.MonkeyPatch) -> list[SimpleNamespace]:
    """Every client the counter opens, with the arguments it was built with."""
    log: list[SimpleNamespace] = []
    visible = make_asset("a1", file_created_at=datetime(2025, 12, 13, 10, tzinfo=UTC))
    hidden = make_asset("a2", file_created_at=datetime(2025, 12, 13, 11, tzinfo=UTC)).model_copy(
        update={"visibility": "hidden"}
    )
    trashed = make_asset("a3", file_created_at=datetime(2025, 12, 13, 12, tzinfo=UTC)).model_copy(
        update={"is_trashed": True}
    )

    def build(**kwargs: object):
        # WHY: the Immich server; the filtering of hidden and trashed assets is the real code.
        client = fake_immich_client()
        client.get_assets_for_date_range.return_value = [visible, hidden, trashed]
        client.generated_asset_ids.return_value = frozenset()
        client.get_current_user.return_value = SimpleNamespace(id="user-self")
        client.__enter__.return_value = client
        log.append(SimpleNamespace(kwargs=kwargs, client=client))
        return client

    monkeypatch.setattr("immich_memories.api.sync_client.SyncImmichClient", build)
    return log


def test_hidden_and_trashed_pictures_are_not_counted(config, opened):
    with day_counter(config) as count:
        assert count(_render(), DAY) == 1


def test_one_client_per_account_and_owner_is_opened_once_and_closed(config, opened):
    partner = "0b6d3f0e-3c1a-4c53-9a53-5f1f4a6f2a11"
    with day_counter(config) as count:
        count(_render(), DAY)
        count(_render(), date(2024, 12, 13))
        count(_render("sam"), DAY)
        count(_render(partner=partner), DAY)
    clients = [(o.kwargs.get("base_url"), o.kwargs.get("owner_id")) for o in opened]
    # The primary counts only its own pictures, as its films do: partner-shared ones are out.
    assert ("http://primary.test:2283", "user-self") in clients
    assert ("http://sam.test:2283", "user-self") in clients
    assert ("http://primary.test:2283", partner) in clients
    # The "self" owner is looked up with one throwaway probe before its real client.
    assert clients.count(("http://primary.test:2283", None)) == 1
    assert len(clients) == 5
    real = [o.client for o in opened if o.kwargs.get("owner_id") == "user-self"]
    for client in real:
        client.close.assert_called_once()
