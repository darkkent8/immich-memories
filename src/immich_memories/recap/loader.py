"""Read a recap period's pictures from Immich through the app's own client."""

from __future__ import annotations

from datetime import datetime, time
from typing import TYPE_CHECKING, Protocol

from immich_memories.api.models import Asset, AssetType
from immich_memories.recap.stats import RecapAsset, RecapPeriod, RecapPerson
from immich_memories.timeperiod import DateRange

if TYPE_CHECKING:
    from collections.abc import Sequence

# Hidden assets are the video halves of live photos and the like; locked ones are private.
_COUNTED_VISIBILITY = frozenset({"timeline", "archive"})


class RecapSource(Protocol):
    """The two reads the recap needs; `SyncImmichClient` provides both."""

    def get_assets_for_date_range(self, date_range: DateRange) -> list[Asset]: ...

    def generated_asset_ids(self, within: Sequence[DateRange] | None = None) -> frozenset[str]: ...


def period_range(period: RecapPeriod) -> DateRange:
    """The period as naive bounds, which the client reads on each picture's own clock."""
    return DateRange(
        start=datetime.combine(period.start, time.min),
        end=datetime.combine(period.end, time.max),
    )


def to_recap_asset(asset: Asset) -> RecapAsset:
    exif = asset.exif_info
    return RecapAsset(
        id=asset.id,
        local_date=asset.local_taken_at.date(),
        is_video=asset.type == AssetType.VIDEO,
        people=tuple(
            RecapPerson(id=p.id, name=p.name) for p in asset.people if p.name and not p.is_hidden
        ),
        city=exif.city if exif else None,
        country=exif.country if exif else None,
    )


def load_recap_assets(source: RecapSource, period: RecapPeriod) -> list[RecapAsset]:
    """Every picture and video of the period a person would see in their timeline.

    Trashed, hidden and locked assets are left out, and so are the films this app uploaded.
    """
    window = period_range(period)
    ours = source.generated_asset_ids(within=[window])
    return [
        to_recap_asset(a)
        for a in source.get_assets_for_date_range(window)
        if not a.is_trashed and a.visibility in _COUNTED_VISIBILITY and a.id not in ours
    ]
