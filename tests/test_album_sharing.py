"""Sharing an album with a partner and listing who shares with this key, against Immich's spec."""

from __future__ import annotations

import json

import httpx

from immich_memories.api.sync_client import SyncImmichClient
from tests.immich_fakes import ImmichWire

ALBUM = "7a1c0d52-6f0b-4a6e-b0c1-2f3d4e5f6a70"
SAM = "0b6d3f0e-3c1a-4c53-9a53-5f1f4a6f2a11"
OTHER = "1c7e4a1f-4d2b-4d64-8b64-6a2a5b7a3b22"


def _server(members: list[dict]):
    puts: list[dict] = []

    def serve(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/partners":
            assert request.url.params["direction"] == "shared-with"
            return httpx.Response(
                200,
                json=[
                    {
                        "id": SAM,
                        "name": "Sam",
                        "email": "sam@example.invalid",
                        "inTimeline": True,
                    }
                ],
            )
        if request.method == "GET" and path == f"/api/albums/{ALBUM}":
            return httpx.Response(200, json={"id": ALBUM, "albumUsers": members})
        if request.method == "PUT" and path == f"/api/albums/{ALBUM}/users":
            puts.append(json.loads(request.content))
            return httpx.Response(200, json={"id": ALBUM})
        return httpx.Response(404, json={"message": "no", "statusCode": 404})

    return serve, puts


def _client(wire: ImmichWire) -> SyncImmichClient:
    client = SyncImmichClient(base_url="https://immich.test", api_key="key", api_version="v2")
    # WHY: Immich's HTTP API, refusing what the real server refuses.
    client._async_client._client = httpx.AsyncClient(
        base_url="https://immich.test", transport=wire.transport
    )
    return client


def test_lists_the_users_who_share_with_this_key():
    serve, _ = _server([])
    wire = ImmichWire(serve)
    with _client(wire) as client:
        partners = client.shared_with_me()
    wire.assert_clean()
    assert [(p["id"], p["name"], p["inTimeline"]) for p in partners] == [(SAM, "Sam", True)]


def test_shares_the_album_as_a_viewer():
    serve, puts = _server([{"user": {"id": OTHER}, "role": "editor"}])
    wire = ImmichWire(serve)
    with _client(wire) as client:
        assert client.share_album(ALBUM, SAM) is True
    wire.assert_clean()
    assert puts == [{"albumUsers": [{"userId": SAM, "role": "viewer"}]}]


def test_an_album_already_shared_with_them_is_left_alone():
    serve, puts = _server([{"user": {"id": SAM}, "role": "viewer"}])
    wire = ImmichWire(serve)
    with _client(wire) as client:
        assert client.share_album(ALBUM, SAM) is False
    wire.assert_clean()
    assert puts == []
