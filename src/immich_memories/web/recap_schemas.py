"""The /api/v1/recaps contract: what the Recaps wizard reads and writes.

No model here carries a key or a server address: the wizard learns whether a key exists and
where it comes from, never the key.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel

from immich_memories.config.models.automation import RecapJobConfig

Route = Literal["primary", "own_key", "partner"]
KeySource = Literal["env", "config", "store"]


class AccountHealth(BaseModel):
    name: str
    reachable: bool
    missing_read: list[str]
    missing_upload: list[str]
    error: str | None = None


class PrimaryHealth(BaseModel):
    reachable: bool
    user_name: str | None
    missing_read: list[str]
    missing_upload: list[str]
    missing_share: list[str]
    error: str | None = None


class EncoderHealth(BaseModel):
    backend: str
    device: str
    h264: bool
    h265: bool


class MoodTracks(BaseModel):
    mood: str
    own: int
    bundled: int


class MusicHealth(BaseModel):
    own_dir_found: bool
    moods: list[MoodTracks]


class AccountsStore(BaseModel):
    """Whether the page can save an account's key, and if not, which layer stands in the way."""

    writable: bool
    reason: Literal["no_secret_key", "set_in_env", "set_in_config"] | None = None


class RecapHealth(BaseModel):
    immich: PrimaryHealth
    accounts: list[AccountHealth]
    encoder: EncoderHealth
    music: MusicHealth
    can_store_secrets: bool
    accounts_store: AccountsStore


class Partner(BaseModel):
    user_id: str
    name: str
    email: str
    in_timeline: bool


class RecapPerson(BaseModel):
    """Whose library a film can be made from: id is `primary`, an account name or `partner:<id>`."""

    id: str
    label: str
    route: Route
    has_key: bool
    key_source: KeySource | None
    jobs: list[str]


class AccountTestEntry(BaseModel):
    name: str
    url: str
    api_key: str = ""


class AccountEntry(BaseModel):
    url: str
    api_key: str = ""


class AccountTestResult(BaseModel):
    reachable: bool
    user_name: str | None
    missing_read: list[str]
    missing_upload: list[str]
    error: str | None = None


class RecapJobView(BaseModel):
    """A job as saved, with what the schedule says about it today."""

    job: RecapJobConfig
    route: Route
    # None for a disabled job.
    next_run: date | None
    # The period the next run films (`2025-07`, or `2025`); null for a disabled job.
    period: str | None
    due_now: bool


class RecapPreview(BaseModel):
    next_run: date | None
    period: str | None
    album: str | None
    memory_keys: list[str]
    already_made: list[str]


class RecapRunRequest(BaseModel):
    # `YYYY-MM` for a monthly job, `YYYY` for a yearly one, `YYYY-Www` (or `this-week` for the
    # week so far) for a weekly one, `YYYY-MM-DD` for on-this-day; unset films what is due today.
    period: str | None = None
    remake: bool = False


class RecapHistoryEntry(BaseModel):
    run_id: str
    job: str | None
    person: str
    period: str | None
    orientation: str | None
    status: str
    completed_at: str | None
    album: str | None
    album_url: str | None
