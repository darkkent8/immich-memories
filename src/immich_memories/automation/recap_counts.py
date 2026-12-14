"""Count the pictures of one day in the library an on-this-day recap job reads."""

from __future__ import annotations

from datetime import date
from types import TracebackType
from typing import TYPE_CHECKING, Any

from immich_memories.config.loader import Config
from immich_memories.config.models.resources import PRIMARY_ACCOUNT
from immich_memories.recap.loader import load_recap_assets
from immich_memories.recap.schedule import RecapRender
from immich_memories.recap.stats import RecapPeriod

if TYPE_CHECKING:
    from immich_memories.api.sync_client import SyncImmichClient


class DayCounter:
    """Callable `(render, day) -> pictures`, one client per account and owner, opened lazily.

    Reads the library as `generate --immich-account ... --owner-id ...` does, so the count
    matches what the film would be made from. Close it (or use it as a context manager)
    when the run is over.
    """

    def __init__(self, config: Config) -> None:
        self._config = config
        self._clients: dict[tuple[str, str | None], SyncImmichClient] = {}

    def __call__(self, render: RecapRender, day: date) -> int:
        client = self._client(render)
        return len(load_recap_assets(client, RecapPeriod(day.year, first=day, last=day)))

    def _client(self, render: RecapRender) -> SyncImmichClient:
        # WHY "self" for the primary: its films keep only its own pictures (household.py
        # primary_owned_only), so partner-shared pictures must not count towards the threshold.
        key = (render.account, render.owner_id or "self")
        if key not in self._clients:
            self._clients[key] = self._open(*key)
        return self._clients[key]

    def _open(self, account: str, owner_id: str | None) -> SyncImmichClient:
        from immich_memories.api.sync_client import SyncImmichClient

        immich = self._config.immich
        if account != PRIMARY_ACCOUNT:
            immich = immich.as_account(account)

        def build(owner: str | None) -> SyncImmichClient:
            extra: dict[str, Any] = {"owner_id": owner} if owner else {}
            return SyncImmichClient(
                base_url=immich.url,
                api_key=immich.api_key,
                api_version=immich.api_version,
                **extra,
            )

        if owner_id == "self":
            # WHY a probe: "self" is the key's own user, which only the server can name.
            with build(None) as probe:
                owner_id = probe.get_current_user().id
        return build(owner_id)

    def close(self) -> None:
        """Close every client opened so far."""
        clients, self._clients = list(self._clients.values()), {}
        for client in clients:
            client.close()

    def __enter__(self) -> DayCounter:
        return self

    def __exit__(
        self,
        _exc_type: type[BaseException] | None,
        _exc: BaseException | None,
        _tb: TracebackType | None,
    ) -> None:
        self.close()


def day_counter(config: Config) -> DayCounter:
    """A counter for the recap jobs of `config`; no connection is made until the first count."""
    return DayCounter(config)
