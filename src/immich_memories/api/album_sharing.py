"""Sharing an album with another Immich user, and who shares their library with this key."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

RequestFn = Callable[..., Any]

SHARE_ROLE = "viewer"


class AlbumSharing:
    """Partner lookups and album shares against the Immich API."""

    def __init__(self, request_fn: RequestFn) -> None:
        self._request = request_fn

    async def shared_with_me(self) -> list[dict]:
        """The users whose libraries are shared with this key's user.

        Each row carries `id`, `name`, `email` and `inTimeline`.
        """
        data = await self._request("GET", "/partners", params={"direction": "shared-with"})
        return [row for row in data if isinstance(row, dict)] if isinstance(data, list) else []

    async def share_album(self, album_id: str, user_id: str) -> bool:
        """Give a user viewer access to an album; False when they already had access."""
        album = await self._request("GET", f"/albums/{album_id}")
        users = album.get("albumUsers", []) if isinstance(album, dict) else []
        if any(_member_id(row) == user_id for row in users):
            return False
        await self._request(
            "PUT",
            f"/albums/{album_id}/users",
            json={"albumUsers": [{"userId": user_id, "role": SHARE_ROLE}]},
        )
        return True


def _member_id(row: Any) -> str | None:
    if not isinstance(row, dict):
        return None
    user = row.get("user")
    return user.get("id") if isinstance(user, dict) else row.get("userId")
