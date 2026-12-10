"""Run the configured recap jobs: render what is due and not yet made, never twice."""

from __future__ import annotations

import logging
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date
from enum import StrEnum
from pathlib import Path
from typing import Protocol

from immich_memories.automation.models import ProcessResult
from immich_memories.config.loader import Config
from immich_memories.config.models.resources import PRIMARY_ACCOUNT
from immich_memories.recap.schedule import RecapRender, plan_recaps, recap_argv

logger = logging.getLogger(__name__)


class RecapStatus(StrEnum):
    """What became of one owed film."""

    DONE = "done"
    ALREADY_MADE = "skipped-already-made"
    DRY_RUN = "dry-run"
    FAILED = "failed"


@dataclass(frozen=True)
class RecapJobOutcome:
    """The result for one job, period and orientation."""

    job: str
    period: str
    orientation: str
    album: str | None
    status: RecapStatus
    reason: str = ""
    memory_key: str = ""

    def to_dict(self) -> dict[str, str | None]:
        """JSON-ready form."""
        return {
            "job": self.job,
            "period": self.period,
            "orientation": self.orientation,
            "album": self.album,
            "status": self.status.value,
            "reason": self.reason,
            "memory_key": self.memory_key,
        }


class _DoneKeys(Protocol):
    def get_generated_memory_keys(self) -> set[str]: ...


def _outcome(render: RecapRender, status: RecapStatus, reason: str = "") -> RecapJobOutcome:
    return RecapJobOutcome(
        render.job,
        render.period.label,
        render.orientation,
        render.album,
        status,
        reason,
        render.memory_key,
    )


def _render(
    render: RecapRender,
    execute: Callable[[list[str]], ProcessResult],
    config_path: Path | None,
) -> RecapJobOutcome:
    try:
        result = execute(recap_argv(render, config_path=config_path))
    except subprocess.TimeoutExpired:
        return _outcome(render, RecapStatus.FAILED, "generation timed out")
    except Exception as exc:
        reason = f"generation could not run: {type(exc).__name__}"
        return _outcome(render, RecapStatus.FAILED, reason)
    if result.returncode != 0:
        reason = f"generation exited with code {result.returncode}"
        return _outcome(render, RecapStatus.FAILED, reason)
    return _outcome(render, RecapStatus.DONE)


def _shared(
    render: RecapRender,
    outcome: RecapJobOutcome,
    share: Callable[[RecapRender], str | None] | None,
) -> RecapJobOutcome:
    """Share a partner film's album with the partner; a failure is a note, not a failed film."""
    if share is None or not render.partner_user_id or not render.album:
        return outcome
    try:
        problem = share(render)
    except Exception as exc:
        problem = f"album could not be shared: {type(exc).__name__}"
    if not problem:
        return outcome
    return replace(outcome, reason="; ".join(filter(None, [outcome.reason, problem])))


def run_recap_jobs(
    config: Config,
    *,
    db: _DoneKeys,
    execute: Callable[[list[str]], ProcessResult],
    config_path: Path | None = None,
    today: date | None = None,
    only_job: str | None = None,
    dry_run: bool = False,
    remake: bool = False,
    share: Callable[[RecapRender], str | None] | None = None,
    progress: Callable[[int, int, RecapRender], None] | None = None,
) -> list[RecapJobOutcome]:
    """Render each film the enabled jobs owe and the store does not hold yet.

    Sequential; a failed render does not stop the rest. The done keys are read again before
    every render, so a film made meanwhile (a second host, a manual run) is not made twice.
    A dry run reports the plan and renders nothing. `remake` films again what the store
    already holds. A job for an account the config lacks fails alone. After a partner's film
    is made (or was), `share` gives the partner the album; it returns a problem or None.
    """
    jobs = [j for j in config.automation.recap_jobs if only_job in (None, j.name)]
    outcomes: list[RecapJobOutcome] = []
    plan = plan_recaps(jobs, db.get_generated_memory_keys(), today=today)
    for index, (render, _) in enumerate(plan, start=1):
        if progress is not None:
            progress(index, len(plan), render)
        if render.account != PRIMARY_ACCOUNT and render.account not in config.immich.accounts:
            outcome = _outcome(render, RecapStatus.FAILED, "account is not configured")
        elif not remake and render.memory_key in db.get_generated_memory_keys():
            outcome = _shared(render, _outcome(render, RecapStatus.ALREADY_MADE), share)
        elif dry_run:
            outcome = _outcome(render, RecapStatus.DRY_RUN)
        else:
            outcome = _render(render, execute, config_path)
            if outcome.status is RecapStatus.DONE:
                outcome = _shared(render, outcome, share)
        logger.info(
            "Recap %s %s %s: %s", render.job, outcome.period, render.orientation, outcome.status
        )
        outcomes.append(outcome)
    return outcomes
