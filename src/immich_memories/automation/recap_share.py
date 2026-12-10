"""Give a partner access to the album their recap went into."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from immich_memories.config.loader import Config
from immich_memories.recap.schedule import RecapRender


def album_sharer(
    config: Config, open_client: Callable[[], Any] | None = None
) -> Callable[[RecapRender], str | None]:
    """A `share` for `run_recap_jobs`: one primary-key client, opened on first use.

    Returns a problem sentence (never a config value), or None once the partner can see the album.
    """

    def share(render: RecapRender) -> str | None:
        from immich_memories.api.sync_client import SyncImmichClient

        if not render.album or not render.partner_user_id:
            return None
        opener = open_client or (
            lambda: SyncImmichClient(
                base_url=config.immich.url,
                api_key=config.immich.api_key,
                api_version=config.immich.api_version,
            )
        )
        with opener() as client:
            if not client.get_key_capabilities().allows("albumUser.create"):
                return "album not shared: the key lacks albumUser.create"
            album_id = client.find_album_by_name(render.album)
            if album_id is None:
                return "album not shared: the album was not found"
            client.share_album(album_id, render.partner_user_id)
        return None

    return share
