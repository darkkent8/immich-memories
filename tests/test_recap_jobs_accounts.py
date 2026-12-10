"""Recap jobs for another person: an unconfigured account fails alone, a partner gets the album."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from immich_memories.automation.models import ProcessResult
from immich_memories.automation.recap_jobs import RecapStatus, run_recap_jobs
from immich_memories.automation.runner import AutoRunner
from immich_memories.config.loader import Config
from immich_memories.config.models.automation import RecapJobConfig
from immich_memories.recap.schedule import RecapRender
from immich_memories.tracking.models import RunMetadata

PARTNER = "0b6d3f0e-3c1a-4c53-9a53-5f1f4a6f2a11"
TODAY = date(2025, 8, 1)


@pytest.fixture
def config(tmp_path: Path) -> Config:
    return Config(
        immich={
            "url": "http://immich.test:2283",
            "api_key": "test-key",
            "accounts": {"sam": {"url": "http://immich.test:2283", "api_key": "sam-key"}},
        },
        cache={"database": str(tmp_path / "test.db"), "directory": str(tmp_path / "cache")},
    )


def _jobs(config: Config, *jobs: dict) -> AutoRunner:
    config.automation.recap_jobs = [
        RecapJobConfig(**({"preset": "monthly-recap", "album": "Recaps"} | job)) for job in jobs
    ]
    return AutoRunner(config)


class _Child:
    def __init__(self, runner: AutoRunner) -> None:
        self.runner = runner
        self.calls: list[list[str]] = []

    def __call__(self, cmd: list[str]) -> ProcessResult:
        self.calls.append(cmd)
        key = next(a for a in cmd if a.startswith("--memory-key=")).split("=", 1)[1]
        self.runner.db.save_run(
            RunMetadata(
                run_id=f"r-{len(self.calls)}",
                created_at=datetime.now(tz=UTC),
                status="completed",
                source="scheduled",
                memory_key=key,
                output_path="/films/x.mp4",
            )
        )
        return ProcessResult(returncode=0, stdout="", stderr="")


def test_a_job_for_an_account_the_config_lacks_fails_alone(config: Config) -> None:
    runner = _jobs(config, {"name": "ghost", "account": "nobody"}, {"name": "mine"})
    child = _Child(runner)
    outcomes = run_recap_jobs(config, db=runner.db, execute=child, today=TODAY)
    assert [(o.job, o.status, o.reason) for o in outcomes] == [
        ("ghost", RecapStatus.FAILED, "account is not configured"),
        ("mine", RecapStatus.DONE, ""),
    ]
    assert len(child.calls) == 1


def test_a_configured_account_job_renders_under_its_own_key(config: Config) -> None:
    runner = _jobs(config, {"name": "sam-recap", "account": "sam"}, {"name": "mine"})
    child = _Child(runner)
    outcomes = run_recap_jobs(config, db=runner.db, execute=child, today=TODAY)
    assert [o.status for o in outcomes] == [RecapStatus.DONE, RecapStatus.DONE]
    assert outcomes[0].memory_key != outcomes[1].memory_key
    assert outcomes[0].memory_key.endswith("@sam")


def test_the_partner_gets_the_album_after_a_film_and_when_it_was_already_made(
    config: Config,
) -> None:
    runner = _jobs(config, {"name": "p", "partner_user_id": PARTNER})
    child = _Child(runner)
    shared: list[RecapRender] = []

    def share(render: RecapRender) -> str | None:
        shared.append(render)
        return None

    first = run_recap_jobs(config, db=runner.db, execute=child, today=TODAY, share=share)
    again = run_recap_jobs(config, db=runner.db, execute=child, today=TODAY, share=share)
    assert [o.status for o in first] == [RecapStatus.DONE]
    assert [o.status for o in again] == [RecapStatus.ALREADY_MADE]
    assert [r.partner_user_id for r in shared] == [PARTNER, PARTNER]


def test_a_failed_share_is_a_note_and_never_fails_the_film(config: Config) -> None:
    runner = _jobs(config, {"name": "p", "partner_user_id": PARTNER}, {"name": "mine"})
    shared: list[str] = []

    def share(render: RecapRender) -> str | None:
        shared.append(render.job)
        raise RuntimeError("nope")

    outcomes = run_recap_jobs(
        config, db=runner.db, execute=_Child(runner), today=TODAY, share=share
    )
    assert [o.status for o in outcomes] == [RecapStatus.DONE, RecapStatus.DONE]
    assert "could not be shared" in outcomes[0].reason
    assert outcomes[1].reason == ""
    assert shared == ["p"]  # a primary film is never shared


@pytest.mark.feature("recap.auto-recap")
def test_remake_films_again_what_the_store_holds(config: Config) -> None:
    runner = _jobs(config, {"name": "mine"})
    child = _Child(runner)
    run_recap_jobs(config, db=runner.db, execute=child, today=TODAY)
    skipped = run_recap_jobs(config, db=runner.db, execute=child, today=TODAY)
    remade = run_recap_jobs(config, db=runner.db, execute=child, today=TODAY, remake=True)
    assert [o.status for o in skipped] == [RecapStatus.ALREADY_MADE]
    assert [o.status for o in remade] == [RecapStatus.DONE]
    assert len(child.calls) == 2


def test_progress_names_each_film_as_it_starts(config: Config) -> None:
    runner = _jobs(config, {"name": "mine", "orientations": ["landscape", "portrait"]})
    seen: list[tuple[int, int, str]] = []
    run_recap_jobs(
        config,
        db=runner.db,
        execute=_Child(runner),
        today=TODAY,
        progress=lambda i, n, r: seen.append((i, n, r.orientation)),
    )
    assert seen == [(1, 2, "landscape"), (2, 2, "portrait")]
