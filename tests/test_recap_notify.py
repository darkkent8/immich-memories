"""One notice per person and period for scheduled recaps, through the shared Apprise path."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from immich_memories.automation.recap_jobs import RecapJobOutcome, RecapStatus
from immich_memories.automation.recap_notify import notify_recap_outcomes
from immich_memories.config.loader import Config
from immich_memories.config.models.automation import RecapJobConfig

SEND = "immich_memories.automation.recap_notify.send_configured_notification"
LINK = "immich_memories.automation.recap_notify._album_link"
FILM = "immich_memories.automation.recap_notify._film_path"


@pytest.fixture
def config(tmp_path: Path) -> Config:
    cfg = Config(
        immich={
            "url": "http://immich.test:2283",
            "api_key": "k",
            "accounts": {"alex": {"url": "http://immich.test:2283", "api_key": "a"}},
        },
        cache={"database": str(tmp_path / "t.db"), "directory": str(tmp_path / "c")},
        notifications={"enabled": True, "urls": ["ntfy://topic"]},
    )
    cfg.automation.recap_jobs = [
        RecapJobConfig(name="mine", preset="monthly-recap", album="Recaps"),
        RecapJobConfig(name="alexs", preset="yearly-recap", account="alex", album="Recaps"),
    ]
    return cfg


def _out(job: str, period: str, orientation: str, status: RecapStatus, reason: str = ""):
    return RecapJobOutcome(job, period, orientation, "Recaps", status, reason, f"k-{orientation}")


def _done(job: str, period: str):
    return [_out(job, period, o, RecapStatus.DONE) for o in ("landscape", "portrait")]


def test_one_notice_per_period_with_both_orientations(config: Config) -> None:
    # WHY: Apprise delivery and the Immich album lookup are network calls.
    with patch(SEND) as send, patch(LINK, return_value="http://x/albums/1"), patch(FILM):
        notify_recap_outcomes(config, _done("mine", "2026-11"))
    send.assert_called_once()
    kwargs = send.call_args.kwargs
    assert kwargs["title"] == "Your November 2026 recap is ready"
    assert "landscape, portrait" in kwargs["body"]
    assert "http://x/albums/1" in kwargs["body"]


def test_account_job_names_the_person(config: Config) -> None:
    # WHY: Apprise delivery and the Immich album lookup are network calls.
    with patch(SEND) as send, patch(LINK, return_value=None), patch(FILM):
        notify_recap_outcomes(config, _done("alexs", "2026"))
    assert send.call_args.kwargs["title"] == "Alex's 2026 recap is ready"
    assert "http" not in send.call_args.kwargs["body"]


def test_failure_notice_carries_the_reason(config: Config) -> None:
    failed = [_out("mine", "2026-11", "landscape", RecapStatus.FAILED, "generation timed out")]
    # WHY: Apprise delivery and the Immich album lookup are network calls.
    with patch(SEND) as send:
        notify_recap_outcomes(config, failed)
    assert send.call_args.args[2] is False
    assert send.call_args.kwargs["title"] == "Your November 2026 recap failed"
    assert "generation timed out" in send.call_args.kwargs["body"]


@pytest.mark.parametrize(
    "status", [RecapStatus.ALREADY_MADE, RecapStatus.DRY_RUN, RecapStatus.SKIPPED]
)
def test_nothing_made_sends_nothing(config: Config, status: RecapStatus) -> None:
    # WHY: Apprise delivery and the Immich album lookup are network calls.
    with patch(SEND) as send:
        notify_recap_outcomes(config, [_out("mine", "2026-11", "landscape", status)])
    send.assert_not_called()


def test_disabled_notifications_send_nothing(config: Config) -> None:
    config.notifications.enabled = False
    # WHY: Apprise delivery and the Immich album lookup are network calls.
    with patch(SEND) as send:
        notify_recap_outcomes(config, _done("mine", "2026-11"))
    send.assert_not_called()


def test_on_failure_false_sends_no_failure_through_apprise(config: Config) -> None:
    config.notifications.on_failure = False
    failed = [_out("mine", "2026-11", "landscape", RecapStatus.FAILED, "boom")]
    apprise = MagicMock()
    # WHY: Apprise delivery and the Immich album lookup are network calls.
    with patch.dict("sys.modules", {"apprise": apprise}):
        notify_recap_outcomes(config, failed)
    apprise.Apprise.assert_not_called()


def test_link_lookup_failure_leaves_no_link(config: Config) -> None:
    client = MagicMock()
    client.find_album_by_name.side_effect = OSError("down")
    # WHY: Apprise delivery and the Immich album lookup are network calls.
    with (
        patch("immich_memories.api.sync_client.SyncImmichClient", return_value=client),
        patch(SEND) as send,
        patch(FILM),
    ):
        notify_recap_outcomes(config, _done("mine", "2026-11"))
    send.assert_called_once()
    assert "http" not in send.call_args.kwargs["body"]


def test_weekly_and_on_this_day_period_text(config: Config) -> None:
    config.automation.recap_jobs += [
        RecapJobConfig(name="wk", preset="weekly-recap", album="W"),
        RecapJobConfig(name="otd", preset="on-this-day", album="D"),
    ]
    # WHY: Apprise delivery and the Immich album lookup are network calls.
    with patch(SEND) as send, patch(LINK, return_value=None), patch(FILM):
        notify_recap_outcomes(config, _done("wk", "2026-W50") + _done("otd", "2026-12-13"))
    titles = [c.kwargs["title"] for c in send.call_args_list]
    assert titles == ["Your 7–13 December 2026 recap is ready", "Your On this day film is ready"]
    assert send.call_args_list[1].kwargs["body"].startswith("On this day (13 December)\n")


def test_send_error_never_raises(config: Config) -> None:
    # WHY: Apprise delivery and the Immich album lookup are network calls.
    with patch(SEND, side_effect=RuntimeError("secret")), patch(LINK), patch(FILM):
        notify_recap_outcomes(config, _done("mine", "2026-11"))


def test_runner_notifies_but_dry_run_does_not(config: Config) -> None:
    from datetime import date

    from immich_memories.automation.runner import AutoRunner

    runner = AutoRunner(config)
    # WHY: Apprise delivery and the Immich album lookup are network calls.
    with (
        patch("immich_memories.automation.runner.run_recap_jobs", return_value=[]),
        patch("immich_memories.automation.runner.notify_recap_outcomes") as notify,
    ):
        runner.run_recaps(today=date(2026, 12, 1), dry_run=True)
        notify.assert_not_called()
        runner.run_recaps(today=date(2026, 12, 1))
        notify.assert_called_once()


def test_store_finds_the_film_of_a_memory_key(config: Config) -> None:
    from datetime import UTC, datetime

    from immich_memories.automation.recap_notify import _film_path
    from immich_memories.db import open_store
    from immich_memories.tracking import RunDatabase
    from immich_memories.tracking.models import RunMetadata

    RunDatabase(open_store(config)).save_run(
        RunMetadata(
            run_id="r1",
            created_at=datetime.now(tz=UTC),
            status="completed",
            source="scheduled",
            memory_key="k-landscape",
            output_path="/films/x.mp4",
        )
    )
    assert _film_path(config, _done("mine", "2026-11")) == "/films/x.mp4"
