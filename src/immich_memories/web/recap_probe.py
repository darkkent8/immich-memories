"""What the Recaps wizard asks of Immich, the encoder and the music folders, without leaking a key.

A probe answers with what it found, never with an exception: an unreachable server is a
fact the wizard shows. Error text is sanitised and has the probed address and key removed.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated

import httpx
from fastapi import Depends, HTTPException, Request

from immich_memories.api.immich import ImmichAPIError
from immich_memories.config.loader import Config
from immich_memories.processing.hardware import HWAccelCapabilities
from immich_memories.security import sanitize_error_message
from immich_memories.web.recap_schemas import EncoderHealth, MoodTracks, MusicHealth, Partner

if TYPE_CHECKING:
    from immich_memories.api.sync_client import SyncImmichClient

# url, key, api version -> a client the caller closes.
ClientOpener = Callable[[str, str, str], "SyncImmichClient"]
EncoderProbe = Callable[[], HWAccelCapabilities]

_ERROR_LIMIT = 160
UNREACHABLE = (ImmichAPIError, httpx.HTTPError, OSError, ValueError)


def immich_client_opener() -> ClientOpener:
    """Open a client for one server; tests replace this to answer without a network."""

    def open_client(url: str, key: str, version: str) -> SyncImmichClient:
        from immich_memories.api.sync_client import SyncImmichClient

        return SyncImmichClient(base_url=url, api_key=key, api_version=version)

    return open_client


def encoder_probe() -> EncoderProbe:
    """Detect the encoder the renders would use; tests replace this."""
    from immich_memories.processing.hardware_detection import detect_hardware_acceleration

    return detect_hardware_acceleration


OpenerDep = Annotated[ClientOpener, Depends(immich_client_opener)]


def refuse_cross_site(request: Request, config: Config) -> None:
    """A probe calls out to Immich, so a page on another site may not make this server do it."""
    from immich_memories.web.request_origin import cross_site_request

    if cross_site_request(dict(request.headers), config):
        raise HTTPException(403, "This check runs only from this app's own pages")


def safe_error(error: BaseException, *secrets: str) -> str:
    """A short message for the page: sanitised, the address and key blanked, cut to length."""
    text = sanitize_error_message(str(error)) or type(error).__name__
    for secret in sorted((s for s in secrets if s), key=len, reverse=True):
        text = text.replace(secret, "***").replace(secret.rstrip("/"), "***")
    return text[:_ERROR_LIMIT]


@dataclass(frozen=True)
class ProbeResult:
    reachable: bool
    user_name: str | None = None
    missing_read: tuple[str, ...] = ()
    missing_upload: tuple[str, ...] = ()
    missing_share: tuple[str, ...] = ()
    error: str | None = None


def probe_immich(opener: ClientOpener, url: str, key: str, version: str) -> ProbeResult:
    """Who the key is and which permissions it lacks; unreachable (with a reason) otherwise."""
    if not url or not key:
        return ProbeResult(False, error="No server address or API key is set")
    try:
        client = opener(url, key, version)
        try:
            user = client.get_current_user()
            caps = client.get_key_capabilities()
        finally:
            client.close()
    except UNREACHABLE as error:
        return ProbeResult(False, error=safe_error(error, url, key))
    return ProbeResult(
        True,
        user.name or user.email,
        caps.missing_read,
        caps.missing_upload,
        caps.missing_share,
    )


def encoder_health(probe: EncoderProbe) -> EncoderHealth:
    found = probe()
    return EncoderHealth(
        backend=found.backend.value,
        device=found.device_name,
        h264=found.supports_h264_encode,
        h265=found.supports_h265_encode,
    )


def music_health(config: Config) -> MusicHealth:
    from immich_memories.music_library import (
        MUSIC_V3_MOODS,
        installed_music_v3,
        mood_track_counts,
    )

    own_dir = config.audio.local_music_path
    own = mood_track_counts(own_dir)
    library = installed_music_v3()
    bundled = mood_track_counts(library) if library else dict.fromkeys(MUSIC_V3_MOODS, 0)
    return MusicHealth(
        own_dir_found=own_dir.is_dir(),
        moods=[MoodTracks(mood=m, own=own[m], bundled=bundled[m]) for m in MUSIC_V3_MOODS],
    )


def partners_of(config: Config, opener: ClientOpener) -> list[Partner]:
    """The people who share their library with the primary; empty when Immich does not answer."""
    if not config.immich.url or not config.immich.api_key:
        return []
    try:
        client = opener(config.immich.url, config.immich.api_key, str(config.immich.api_version))
        try:
            rows = client.shared_with_me()
        finally:
            client.close()
    except UNREACHABLE:
        return []
    return [
        Partner(
            user_id=str(row["id"]),
            name=str(row.get("name") or ""),
            email=str(row.get("email") or ""),
            in_timeline=bool(row.get("inTimeline")),
        )
        for row in rows
        if row.get("id")
    ]
