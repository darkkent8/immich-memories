"""A partner's shared pictures are readable, but a recap for one person keeps only theirs."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest

from immich_memories.api.models import Asset
from immich_memories.api.search_service import SearchService


def _row(asset_id: str, owner: str) -> dict:
    now = datetime(2025, 7, 4, tzinfo=UTC).isoformat()
    return {
        "id": asset_id,
        "ownerId": owner,
        "type": "IMAGE",
        "fileCreatedAt": now,
        "fileModifiedAt": now,
        "updatedAt": now,
        "originalFileName": f"{asset_id}.jpg",
    }


def _service(owner_id: str | None) -> SearchService:
    page = {
        "assets": {
            "items": [_row("mine", "sam"), _row("shared", "kit"), _row("mine-too", "sam")],
            "nextPage": "2",
            "total": 3,
        }
    }
    # WHY: Immich's search endpoint is the HTTP boundary.
    return SearchService(AsyncMock(return_value=page), owner_id=owner_id)


@pytest.mark.asyncio
async def test_only_the_owners_assets_stay_and_paging_is_kept():
    result = await _service("sam").search_metadata()
    assert [a.id for a in result.assets.items] == ["mine", "mine-too"]
    assert result.next_page == 2


@pytest.mark.asyncio
async def test_without_an_owner_every_asset_stays():
    result = await _service(None).search_metadata()
    assert len(result.assets.items) == 3


def test_a_run_scoped_to_an_owner_keeps_that_owners_assets_not_the_keys():
    from types import SimpleNamespace

    from immich_memories.analysis.sources.household import primary_owned_only

    # WHY: the client is the Immich boundary; only who the key is and which owner it reads matter.
    client = SimpleNamespace(owner_filter="kit", get_current_user=lambda: SimpleNamespace(id="sam"))
    pictures = [Asset(**_row("a", "kit")), Asset(**_row("b", "kit"))]
    assert primary_owned_only(client, pictures) == tuple(pictures)
