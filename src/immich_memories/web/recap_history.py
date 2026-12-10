"""The films scheduled recaps made, per person, with a link to each one's album when Immich answers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from immich_memories.config.loader import Config
from immich_memories.config.models.resources import PRIMARY_ACCOUNT
from immich_memories.db import open_store
from immich_memories.recap.schedule import RECAP_SOURCE
from immich_memories.tracking import RunDatabase
from immich_memories.tracking.models import RunMetadata
from immich_memories.web.dependencies import current_config
from immich_memories.web.recap_people import PARTNER_PREFIX
from immich_memories.web.recap_probe import UNREACHABLE, ClientOpener, OpenerDep
from immich_memories.web.recap_schemas import RecapHistoryEntry

router = APIRouter(prefix="/api/v1/recaps", tags=["recaps"])

_HISTORY_LIMIT = 100
_PRESETS = {"monthly_highlights": "monthly-recap", "year_in_review": "yearly-recap"}


@dataclass(frozen=True)
class RecapKey:
    """What a recap memory key says: `type:start:end::recap-<orientation>[@account[>partner]]`."""

    preset: str
    period: str
    orientation: str
    account: str
    partner: str | None

    @property
    def person(self) -> str:
        """The id /people gives this film's owner."""
        if self.partner:
            return PARTNER_PREFIX + self.partner
        return self.account


def parse_recap_key(key: str | None) -> RecapKey | None:
    """The parts of a recap memory key, or None for a key a recap did not write."""
    parts = (key or "").split(":", 4)
    if len(parts) != 5 or parts[0] not in _PRESETS or not parts[4].startswith("recap-"):
        return None
    start = parts[1]
    period = start[:7] if parts[0] == "monthly_highlights" else start[:4]
    orientation, _, owner = parts[4].removeprefix("recap-").partition("@")
    account, _, partner = owner.partition(">")
    return RecapKey(
        _PRESETS[parts[0]], period, orientation, account or PRIMARY_ACCOUNT, partner or None
    )


def _album_url(config: Config, opener: ClientOpener, account: str, album: str | None) -> str | None:
    """A link to the album by name on the film's own account; None when it cannot be told."""
    if not album or (account != PRIMARY_ACCOUNT and account not in config.immich.accounts):
        return None
    immich = config.immich if account == PRIMARY_ACCOUNT else config.immich.as_account(account)
    if not immich.url or not immich.api_key:
        return None
    try:
        client = opener(immich.url, immich.api_key, str(immich.api_version))
        try:
            return immich.album_url(client.find_album_by_name(album))
        finally:
            client.close()
    except UNREACHABLE:
        return None


def _job_name(config: Config, key: RecapKey) -> str | None:
    for job in config.automation.recap_jobs:
        if (
            job.preset == key.preset
            and job.account == key.account
            and job.partner_user_id == key.partner
            and key.orientation in job.orientations
        ):
            return job.name
    return None


def _entry(
    config: Config, opener: ClientOpener, run: RunMetadata, key: RecapKey, urls: dict
) -> RecapHistoryEntry:
    album = run.delivery_album
    lookup = (key.account, album)
    if lookup not in urls:
        urls[lookup] = _album_url(config, opener, key.account, album)
    return RecapHistoryEntry(
        run_id=run.run_id,
        job=_job_name(config, key),
        person=key.person,
        period=key.period,
        orientation=key.orientation,
        status=run.status,
        completed_at=run.completed_at.isoformat() if run.completed_at else None,
        album=album,
        album_url=urls[lookup],
    )


@router.get("/history", response_model=list[RecapHistoryEntry])
def read_history(
    config: Annotated[Config, Depends(current_config)],
    open_client: OpenerDep,
    person: Annotated[str | None, Query()] = None,
) -> list[RecapHistoryEntry]:
    """Scheduled recap runs, newest first; `person` is an id from /people."""
    runs = RunDatabase(open_store(config)).list_runs(
        limit=_HISTORY_LIMIT, source=RECAP_SOURCE, with_events=False
    )
    urls: dict[tuple[str, str | None], str | None] = {}
    entries = []
    for run in runs:
        key = parse_recap_key(run.memory_key)
        if key is not None and person in (None, key.person):
            entries.append(_entry(config, open_client, run, key, urls))
    return entries
