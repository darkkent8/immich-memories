"""An API client over a throwaway config and store, with Immich faked, for the Recaps wizard tests."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from immich_memories.api.models import UserInfo
from immich_memories.api.permissions import ApiKeyCapabilities
from immich_memories.config import get_config
from immich_memories.config.loader import load_config, set_config
from immich_memories.processing.hardware import HWAccelBackend, HWAccelCapabilities
from immich_memories.web.dependencies import config_file, current_config
from immich_memories.web.recap_probe import encoder_probe, immich_client_opener
from tests.immich_fakes import fake_immich_client
from tests.web_api_fixtures import api_client, config_in

PRIMARY_URL = "https://photos.example.test"
PRIMARY_KEY = "sentinel-primary-key-0123456789"  # gitleaks:allow -- synthetic key
BOB_URL = "https://bob.example.test"
BOB_KEY = "sentinel-bob-key-0123456789"  # gitleaks:allow -- synthetic key
SECRET_KEY = "x" * 40
# Keys never appear in any body. Addresses may (an album link is one), so tests check those where
# an address would be a leak.
SENTINELS = (PRIMARY_KEY, BOB_KEY)
PARTNER_ID = "0b9e6a7c-1c1d-4d57-9a53-2f1a2f9f1c11"


def fake_client(
    *, name: str = "Alex", permissions: frozenset[str] = frozenset({"all"}), **extra: Any
) -> Any:
    """A client that answers like Immich would, built from the real client's signatures."""
    client = fake_immich_client()
    client.get_current_user.return_value = UserInfo(id="u-1", email="alex@example.test", name=name)
    client.get_key_capabilities.return_value = ApiKeyCapabilities(permissions)
    client.shared_with_me.return_value = extra.get("partners", [])
    client.find_album_by_name.return_value = extra.get("album_id", "album-1")
    return client


class Immich:
    """Hands out fakes by server address and remembers which servers were asked."""

    def __init__(self) -> None:
        self.by_url: dict[str, Any] = {PRIMARY_URL: fake_client(), BOB_URL: fake_client(name="Bob")}
        self.asked: list[str] = []

    def __call__(self, url: str, _key: str, _version: str) -> Any:
        self.asked.append(url)
        if url not in self.by_url:
            raise OSError("connection refused")
        return self.by_url[url]


def encoder(backend: HWAccelBackend = HWAccelBackend.NVIDIA) -> HWAccelCapabilities:
    return HWAccelCapabilities(
        backend=backend,
        device_name="Test GPU",
        supports_h264_encode=True,
        supports_h265_encode=False,
    )


@pytest.fixture
def immich() -> Immich:
    return Immich()


@pytest.fixture
def build(tmp_path: Path, immich: Immich, monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable]:
    """`build(yaml)` starts a client whose config.yaml is `yaml` over the test's own cache."""
    seen: list[str] = []

    def make(extra_yaml: str = "", *, secret: bool = True) -> TestClient:
        monkeypatch.delenv("IMMICH_MEMORIES_SECRET_KEY", raising=False)
        if secret:
            monkeypatch.setenv("IMMICH_MEMORIES_SECRET_KEY", SECRET_KEY)
        base = config_in(tmp_path)
        path = tmp_path / "config.yaml"
        path.write_text(
            f"cache:\n  directory: {base.cache.directory}\n  database: {base.cache.database}\n"
            f"immich:\n  url: {PRIMARY_URL}\n  api_key: {PRIMARY_KEY}\n" + extra_yaml
        )
        load_config(path)
        client = api_client(get_config())
        # The saves reload the process's config; the app has to follow it.
        client.app.dependency_overrides[current_config] = get_config
        client.app.dependency_overrides[config_file] = lambda: path
        client.app.dependency_overrides[immich_client_opener] = lambda: immich
        client.app.dependency_overrides[encoder_probe] = lambda: encoder
        original = client.request

        def recording(*args: Any, **kwargs: Any) -> Any:
            response = original(*args, **kwargs)
            seen.append(response.text)
            return response

        client.request = recording  # type: ignore[method-assign]
        client.config_path = path  # type: ignore[attr-defined]
        return client

    yield make
    set_config(None)
    leaked = [s for text in seen for s in SENTINELS if s in text]
    assert not leaked, "an API key reached a response body"


@pytest.fixture
def no_leaks_in_logs(caplog: pytest.LogCaptureFixture) -> Iterator[None]:
    yield
    assert not any(s in caplog.text for s in SENTINELS)
