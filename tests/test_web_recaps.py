"""The Recaps wizard API: health, partners, the saved jobs, running one, and its history."""

from __future__ import annotations

import json
import time
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from immich_memories.config import get_config
from immich_memories.config.models.automation import RecapJobConfig
from immich_memories.db import open_store
from immich_memories.recap.schedule import RecapPeriod, recap_memory_key
from immich_memories.tracking import RunDatabase
from immich_memories.tracking.models import RunMetadata
from immich_memories.web.job_routes import cli_executable
from immich_memories.web.recaps import as_of_for
from tests.python_scripts import python_shebang
from tests.web_recap_fixtures import BOB_KEY, BOB_URL, PARTNER_ID, PRIMARY_URL, fake_client

pytest_plugins = ["tests.web_recap_fixtures"]

BOB_ACCOUNT = f"  accounts:\n    bob:\n      url: {BOB_URL}\n      api_key: {BOB_KEY}\n"
MONTHLY = {"name": "monthly", "preset": "monthly-recap"}


def test_health_reports_each_server_encoder_and_music(build, immich, tmp_path, monkeypatch):
    own = tmp_path / "mine"
    for mood, count in {"calm": 2, "happy": 1}.items():
        (own / mood).mkdir(parents=True)
        for n in range(count):
            (own / mood / f"{n}.mp3").write_bytes(b"x")
    monkeypatch.setenv("IMMICH_MEMORIES_AUDIO__LOCAL_MUSIC_DIR", str(own))
    immich.by_url[PRIMARY_URL] = fake_client(permissions=frozenset({"asset.read"}))
    client = build(BOB_ACCOUNT)

    body = client.get("/api/v1/recaps/health").json()

    assert body["immich"]["reachable"] is True
    assert body["immich"]["user_name"] == "Alex"
    assert "asset.upload" in body["immich"]["missing_upload"]
    assert "asset.read" not in body["immich"]["missing_read"]
    assert body["immich"]["missing_share"]
    assert body["accounts"] == [
        {
            "name": "bob",
            "reachable": True,
            "missing_read": [],
            "missing_upload": [],
            "error": None,
        }
    ]
    assert body["encoder"] == {
        "backend": "nvidia",
        "device": "Test GPU",
        "h264": True,
        "h265": False,
    }
    assert body["music"]["own_dir_found"] is True
    moods = {m["mood"]: m["own"] for m in body["music"]["moods"]}
    assert moods == {"calm": 2, "tender": 0, "nostalgic": 0, "happy": 1, "energetic": 0}
    assert body["can_store_secrets"] is True
    assert PRIMARY_URL not in json.dumps(body)
    assert BOB_URL not in json.dumps(body)


def test_an_unreachable_server_is_a_finding_with_a_short_error_not_a_failure(build, immich):
    del immich.by_url[PRIMARY_URL]
    client = build()

    answer = client.get("/api/v1/recaps/health")

    assert answer.status_code == 200
    immich_part = answer.json()["immich"]
    assert immich_part["reachable"] is False
    assert immich_part["error"]
    assert PRIMARY_URL not in immich_part["error"]


def test_health_and_partners_refuse_a_request_another_site_sent(build):
    client = build()
    other = {"sec-fetch-site": "cross-site"}

    assert client.get("/api/v1/recaps/health", headers=other).status_code == 403
    assert client.get("/api/v1/recaps/partners", headers=other).status_code == 403


def test_partners_are_the_people_who_share_their_library(build, immich):
    immich.by_url[PRIMARY_URL] = fake_client(
        partners=[
            {"id": PARTNER_ID, "name": "Sam", "email": "sam@example.test", "inTimeline": True}
        ]
    )
    client = build()

    assert client.get("/api/v1/recaps/partners").json() == [
        {"user_id": PARTNER_ID, "name": "Sam", "email": "sam@example.test", "in_timeline": True}
    ]


def test_a_saved_job_lists_with_its_route_next_run_and_period(build):
    client = build(BOB_ACCOUNT)

    saved = client.put("/api/v1/recaps/jobs/monthly", json=MONTHLY)
    assert saved.status_code == 200
    mine = client.put(
        "/api/v1/recaps/jobs/bobs", json={**MONTHLY, "name": "bobs", "account": "bob"}
    )
    assert mine.status_code == 200

    jobs = client.get("/api/v1/recaps/jobs").json()
    assert [(j["job"]["name"], j["route"]) for j in jobs] == [
        ("monthly", "primary"),
        ("bobs", "own_key"),
    ]
    first = jobs[0]
    assert first["due_now"] is True
    assert date.fromisoformat(first["next_run"]) >= date.today().replace(day=1)
    assert len(first["period"]) == 7


def test_replacing_a_job_keeps_its_place_and_deleting_removes_it(build):
    client = build()
    for name in ("a", "b", "c"):
        client.put(f"/api/v1/recaps/jobs/{name}", json={**MONTHLY, "name": name})

    client.put("/api/v1/recaps/jobs/b", json={**MONTHLY, "name": "b", "enabled": False})
    names = [
        (j["job"]["name"], j["job"]["enabled"]) for j in client.get("/api/v1/recaps/jobs").json()
    ]
    assert names == [("a", True), ("b", False), ("c", True)]
    assert client.get("/api/v1/recaps/jobs").json()[1]["next_run"] is None

    assert client.delete("/api/v1/recaps/jobs/a").status_code == 204
    assert [j["job"]["name"] for j in client.get("/api/v1/recaps/jobs").json()] == ["b", "c"]
    assert client.delete("/api/v1/recaps/jobs/a").status_code == 404


def test_a_job_for_an_account_that_is_not_set_up_is_refused(build):
    client = build()

    answer = client.put("/api/v1/recaps/jobs/x", json={**MONTHLY, "name": "x", "account": "ghost"})

    assert answer.status_code == 422
    assert "account" in answer.json()["detail"]


def test_the_name_in_the_address_must_be_the_jobs_name(build):
    client = build()

    assert client.put("/api/v1/recaps/jobs/other", json=MONTHLY).status_code == 422


def test_jobs_set_in_config_yaml_cannot_be_changed_from_the_page(build):
    client = build("automation:\n  recap_jobs:\n    - name: fixed\n      preset: monthly-recap\n")

    answer = client.put("/api/v1/recaps/jobs/monthly", json=MONTHLY)

    assert answer.status_code == 422
    assert "config.yaml" in answer.json()["detail"]


def test_preview_names_the_period_album_and_what_is_already_made(build):
    client = build()
    client.put(
        "/api/v1/recaps/jobs/monthly",
        json={**MONTHLY, "orientations": ["landscape", "portrait"], "album": "Recaps {period}"},
    )
    today = date.today()
    period = RecapPeriod(
        "monthly-recap", today.year - (today.month == 1), (today.month - 2) % 12 + 1
    )
    made = recap_memory_key(period, "landscape")
    config = get_config()
    RunDatabase(open_store(config)).save_run(
        RunMetadata(
            run_id="20260101_000000_aaaa",
            created_at=datetime.now(UTC),
            completed_at=datetime.now(UTC),
            status="completed",
            memory_key=made,
            output_path="/films/a.mp4",
            source="scheduled",
        )
    )

    preview = client.get("/api/v1/recaps/jobs/monthly/preview").json()

    assert preview["period"] == period.label
    assert preview["album"] == f"Recaps {period.label}"
    assert preview["memory_keys"] == [made, recap_memory_key(period, "portrait")]
    assert preview["already_made"] == [made]
    assert client.get("/api/v1/recaps/jobs/ghost/preview").status_code == 404


@pytest.mark.parametrize(
    ("preset", "period", "expected"),
    [
        ("monthly-recap", "2025-07", date(2025, 8, 1)),
        ("monthly-recap", "2025-12", date(2026, 1, 1)),
        ("yearly-recap", "2025", date(2026, 1, 1)),
        ("weekly-recap", "2026-W50", date(2026, 12, 14)),
        ("weekly-recap", "2026-W53", date(2027, 1, 4)),
        ("on-this-day", "2026-12-13", date(2026, 12, 13)),
    ],
)
def test_a_period_is_filmed_as_of_the_first_day_after_it(preset, period, expected):
    job = RecapJobConfig(name="j", preset=preset)

    assert as_of_for(job, period) == expected


@pytest.mark.parametrize(
    ("preset", "period"),
    [
        ("monthly-recap", "2025"),
        ("monthly-recap", "2025-13"),
        ("yearly-recap", "2025-07"),
        ("monthly-recap", "this-week"),
        ("weekly-recap", "2025-07"),
        ("weekly-recap", "2025-W54"),
        ("weekly-recap", "2025-W53"),  # 2025 has 52 ISO weeks
        ("on-this-day", "2025-02-30"),
        ("on-this-day", "this-week"),
    ],
)
def test_a_period_of_the_wrong_shape_for_the_preset_is_refused(preset, period):
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as refused:
        as_of_for(RecapJobConfig(name="j", preset=preset), period)

    assert refused.value.status_code == 422


@pytest.fixture
def recorded_client(build, tmp_path):
    """A client whose `immich-memories` records the command it was started with."""
    recorder = tmp_path / "argv.json"
    fake = tmp_path / "immich-memories"
    fake.write_text(
        python_shebang() + f"import json, sys\n"
        f"open({str(recorder)!r}, 'w').write(json.dumps(sys.argv[1:]))\n"
    )
    fake.chmod(0o755)
    client = build()
    # WHY: the real CLI child needs Immich; these checks are about the command the web runs.
    client.app.dependency_overrides[cli_executable] = lambda: str(fake)
    client.recorded = recorder
    client.put("/api/v1/recaps/jobs/monthly", json=MONTHLY)
    return client


def _finished(client, job_id):
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        job = client.get(f"/api/v1/jobs/{job_id}").json()
        if job["status"] != "running":
            return job
        time.sleep(0.05)
    pytest.fail("job never finished")


def test_running_a_period_starts_auto_recap_as_of_the_day_after_it(recorded_client):
    answer = recorded_client.post(
        "/api/v1/recaps/jobs/monthly/run", json={"period": "2025-07", "remake": True}
    )

    assert answer.status_code == 202
    job = _finished(recorded_client, answer.json()["id"])
    assert job["kind"] == "recap"
    argv = json.loads(recorded_client.recorded.read_text())
    assert argv[argv.index("auto") :][:8] == [
        "auto", "recap", "--job", "monthly", "--as-of", "2025-08-01", "--remake", "--progress-file",
    ]  # fmt: skip
    assert "--remake" in job["command"]
    assert "--progress-file" not in job["command"]


def _weekly_run(client, period):
    client.put("/api/v1/recaps/jobs/weekly", json={"name": "weekly", "preset": "weekly-recap"})
    answer = client.post("/api/v1/recaps/jobs/weekly/run", json={"period": period})
    assert answer.status_code == 202
    _finished(client, answer.json()["id"])
    return json.loads(client.recorded.read_text())


def test_this_week_films_the_weekly_job_so_far_as_of_today(recorded_client):
    argv = _weekly_run(recorded_client, "this-week")

    assert "--so-far" in argv
    assert argv[argv.index("--as-of") + 1] == date.today().isoformat()


def test_a_named_week_is_filmed_as_of_the_monday_after_it(recorded_client):
    argv = _weekly_run(recorded_client, "2026-W50")

    assert "--so-far" not in argv
    assert argv[argv.index("--as-of") + 1] == "2026-12-14"


def test_a_day_runs_the_on_this_day_job_as_of_that_day(recorded_client):
    recorded_client.put(
        "/api/v1/recaps/jobs/otd", json={"name": "otd", "preset": "on-this-day", "min_pictures": 12}
    )
    answer = recorded_client.post("/api/v1/recaps/jobs/otd/run", json={"period": "2026-12-13"})

    _finished(recorded_client, answer.json()["id"])
    argv = json.loads(recorded_client.recorded.read_text())
    assert argv[argv.index("--as-of") + 1] == "2026-12-13"
    assert "--so-far" not in argv


def test_a_period_of_the_wrong_shape_is_a_422_that_names_the_shape(recorded_client):
    recorded_client.put(
        "/api/v1/recaps/jobs/weekly", json={"name": "weekly", "preset": "weekly-recap"}
    )

    answer = recorded_client.post("/api/v1/recaps/jobs/weekly/run", json={"period": "2025-07"})

    assert answer.status_code == 422
    assert "YYYY-Www" in answer.json()["detail"]


def test_the_new_presets_list_with_their_period_and_keep_min_pictures(recorded_client):
    saved = recorded_client.put(
        "/api/v1/recaps/jobs/otd", json={"name": "otd", "preset": "on-this-day", "min_pictures": 12}
    )
    weekly = recorded_client.put(
        "/api/v1/recaps/jobs/weekly", json={"name": "weekly", "preset": "weekly-recap"}
    )

    assert saved.json()["job"]["min_pictures"] == 12
    assert saved.json()["period"] == date.today().isoformat()
    assert "-W" in weekly.json()["period"]
    listed = {j["job"]["name"]: j for j in recorded_client.get("/api/v1/recaps/jobs").json()}
    assert listed["otd"]["job"]["min_pictures"] == 12
    preview = recorded_client.get("/api/v1/recaps/jobs/weekly/preview").json()
    assert preview["period"] == weekly.json()["period"]


def test_a_run_without_a_period_films_what_is_due_today_and_remakes_only_when_asked(
    recorded_client,
):
    answer = recorded_client.post("/api/v1/recaps/jobs/monthly/run", json={})

    _finished(recorded_client, answer.json()["id"])
    argv = json.loads(recorded_client.recorded.read_text())
    assert argv[argv.index("--as-of") + 1] == date.today().isoformat()
    assert "--remake" not in argv


def test_a_second_run_while_one_is_running_is_a_conflict(recorded_client, tmp_path):
    slow = tmp_path / "slow"
    slow.write_text(python_shebang() + "import time\ntime.sleep(5)\n")
    slow.chmod(0o755)
    recorded_client.app.dependency_overrides[cli_executable] = lambda: str(slow)
    first = recorded_client.post("/api/v1/recaps/jobs/monthly/run", json={})

    second = recorded_client.post("/api/v1/recaps/jobs/monthly/run", json={})

    assert second.status_code == 409
    assert second.json()["job"]["id"] == first.json()["id"]
    recorded_client.post(f"/api/v1/jobs/{first.json()['id']}/cancel")


def test_a_recap_job_reads_its_progress_from_the_file_auto_recap_writes(recorded_client, tmp_path):
    started = recorded_client.post("/api/v1/recaps/jobs/monthly/run", json={}).json()
    _finished(recorded_client, started["id"])
    from immich_memories.cli.progress_file import write_progress

    argv = json.loads(recorded_client.recorded.read_text())
    progress = Path(argv[argv.index("--progress-file") + 1])
    write_progress(
        progress,
        {"phase": "recap", "message": "Recap 2/3: monthly 2025-07 landscape", "fraction": 1 / 3},
    )

    view = recorded_client.get(f"/api/v1/jobs/{started['id']}").json()

    assert view["progress"]["label"] == "Recap 2/3: monthly 2025-07 landscape"
    assert view["progress"]["fraction"] == pytest.approx(1 / 3)


def _save(config, run_id, key, album="Recaps 2025"):
    RunDatabase(open_store(config)).save_run(
        RunMetadata(
            run_id=run_id,
            created_at=datetime(2026, 1, 2, tzinfo=UTC),
            completed_at=datetime(2026, 1, 2, 1, tzinfo=UTC),
            status="completed",
            memory_key=key,
            output_path="/films/a.mp4",
            source="scheduled",
            delivery_album=album,
        )
    )


def test_history_lists_scheduled_films_per_person_with_the_albums_link(build, immich):
    client = build(BOB_ACCOUNT)
    client.put("/api/v1/recaps/jobs/monthly", json=MONTHLY)
    client.put("/api/v1/recaps/jobs/bobs", json={**MONTHLY, "name": "bobs", "account": "bob"})
    july = RecapPeriod("monthly-recap", 2025, 7)
    year = RecapPeriod("yearly-recap", 2025)
    config = get_config()
    _save(config, "20260102_000000_0001", recap_memory_key(july, "landscape"))
    _save(config, "20260102_000000_0002", recap_memory_key(july, "landscape", "bob"), "Bob 2025")
    _save(
        config, "20260102_000000_0003", recap_memory_key(year, "landscape", "primary", PARTNER_ID)
    )
    # A film the web or the CLI made by hand is not a recap.
    _save(config, "20260102_000000_0004", "monthly_highlights:2025-07-01:2025-07-31:")

    rows = {r["run_id"][-4:]: r for r in client.get("/api/v1/recaps/history").json()}

    assert set(rows) == {"0001", "0002", "0003"}
    assert (rows["0001"]["person"], rows["0001"]["period"], rows["0001"]["orientation"]) == (
        "primary", "2025-07", "landscape",
    )  # fmt: skip
    assert rows["0001"]["job"] == "monthly"
    assert rows["0001"]["album_url"] == f"{PRIMARY_URL}/albums/album-1"
    assert (rows["0002"]["person"], rows["0002"]["job"]) == ("bob", "bobs")
    assert rows["0002"]["album_url"] == f"{BOB_URL}/albums/album-1"
    assert rows["0003"]["person"] == f"partner:{PARTNER_ID}"
    assert rows["0003"]["period"] == "2025"
    assert rows["0001"]["status"] == "completed"

    only_bob = client.get("/api/v1/recaps/history", params={"person": "bob"}).json()
    assert [r["run_id"][-4:] for r in only_bob] == ["0002"]


def test_history_without_a_reachable_immich_has_no_link_but_still_lists(build, immich):
    client = build()
    _save(
        get_config(),
        "20260102_000000_0001",
        recap_memory_key(RecapPeriod("monthly-recap", 2025, 7), "landscape"),
    )
    immich.by_url.clear()

    rows = client.get("/api/v1/recaps/history").json()

    assert len(rows) == 1
    assert rows[0]["album_url"] is None
    assert rows[0]["album"] == "Recaps 2025"


def test_a_probe_failure_leaves_no_key_in_the_response_or_the_log(build, immich, no_leaks_in_logs):
    immich.by_url[PRIMARY_URL] = fake_client()
    immich.by_url[PRIMARY_URL].get_current_user.side_effect = __import__(
        "immich_memories.api.immich", fromlist=["ImmichAPIError"]
    ).ImmichAPIError(f"401 from {PRIMARY_URL} with x-api-key: sentinel-primary-key-0123456789")
    client = build()

    body = client.get("/api/v1/recaps/health").json()

    assert body["immich"]["reachable"] is False
    assert "sentinel" not in body["immich"]["error"]
    assert PRIMARY_URL not in body["immich"]["error"]
