"""The TrueNAS scheduled-recap deployment: compose file and example config stay consistent."""

import re
from pathlib import Path

import yaml

from immich_memories.config import Config

ROOT = Path(__file__).resolve().parents[1]
COMPOSE = ROOT / "deploy/truenas/immich-memories-recap.yaml"
CONFIG = ROOT / "deploy/truenas/config.example.yaml"


def _service() -> dict:
    return yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))["services"]["immich-memories"]


def _mounts() -> dict[str, tuple[str, str]]:
    """Container path -> (host path, mode)."""
    mounts = {}
    for entry in _service()["volumes"]:
        host, target, *mode = entry.split(":")
        mounts[target] = (host, mode[0] if mode else "rw")
    return mounts


def test_compose_reserves_an_nvidia_gpu():
    devices = _service()["deploy"]["resources"]["reservations"]["devices"]
    assert any(d["driver"] == "nvidia" and "gpu" in d["capabilities"] for d in devices)
    env = _service()["environment"]
    assert env["NVIDIA_DRIVER_CAPABILITIES"] == "compute,video,utility,graphics"


def test_compose_runs_on_london_time_and_restarts():
    service = _service()
    assert service["environment"]["TZ"] == "Europe/London"
    assert service["restart"] == "unless-stopped"
    assert service["pull_policy"] == "never"


def test_compose_fetches_models_before_the_ui_starts():
    # Without the models the first scheduled recap fails (preflight: encoder export missing).
    script = _service()["command"][-1]
    assert script.index("immich-memories models fetch") < script.index("exec immich-memories ui")
    assert "--host 0.0.0.0" in script


def test_compose_mounts_datasets_under_mnt():
    mounts = _mounts()
    assert mounts["/home/immich/.immich-memories"][0].endswith("/config")
    assert mounts["/home/immich/.immich-memories/cache"][0].endswith("/cache")
    assert mounts["/home/immich/.immich-memories/models"][0].endswith("/models")
    assert mounts["/app/output"][0].endswith("/output")
    assert mounts["/music"][1] == "ro"
    assert all(host.startswith("/mnt/") for host, _ in mounts.values())


def test_compose_carries_placeholders_only():
    env = _service()["environment"]
    assert env["IMMICH_API_KEY"] == "replace-with-your-immich-api-key"
    for name in ("IMMICH_MEMORIES_SECRET_KEY", "IMMICH_MEMORIES_AUTH_PASSWORD"):
        assert str(env[name]).startswith("replace-with"), name
    for name, value in env.items():
        if not str(value).startswith("replace-with"):
            assert not re.fullmatch(r"[A-Za-z0-9+/_=-]{32,}", str(value)), name


def test_example_config_schedules_both_recaps(monkeypatch, tmp_path):
    monkeypatch.setenv("IMMICH_URL", "http://truenas.example:30041")
    monkeypatch.setenv("IMMICH_API_KEY", "replace-with-your-immich-api-key")
    config = Config.from_yaml(CONFIG)

    assert config.automation.enabled is True
    jobs = {job.preset: job for job in config.automation.recap_jobs}
    assert set(jobs) == {"monthly-recap", "yearly-recap"}
    for job in jobs.values():
        assert set(job.orientations) == {"landscape", "portrait"}
        assert job.recap_cards is True
        assert job.beat_sync is True
        assert job.timezone == "Europe/London"
    assert config.audio.local_music_dir == "/music"
    assert config.audio.beat_sync is True
    assert (
        yaml.safe_load(CONFIG.read_text(encoding="utf-8"))["output"]["directory"] == "/app/output"
    )
    assert config.hardware.backend == "auto"


def test_example_config_music_dir_matches_the_compose_mount(monkeypatch):
    monkeypatch.setenv("IMMICH_URL", "http://truenas.example:30041")
    monkeypatch.setenv("IMMICH_API_KEY", "replace-with-your-immich-api-key")
    config = Config.from_yaml(CONFIG)
    assert config.audio.local_music_dir in _mounts()
