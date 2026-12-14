"""Tell the user, once per person and period, that a scheduled recap is ready or failed."""

from __future__ import annotations

import logging
from collections.abc import Iterable
from datetime import date

from immich_memories.automation.notifications import send_configured_notification
from immich_memories.automation.recap_jobs import RecapJobOutcome, RecapStatus
from immich_memories.config.loader import Config
from immich_memories.config.models.automation import RecapJobConfig
from immich_memories.config.models.resources import PRIMARY_ACCOUNT
from immich_memories.recap.cards import MONTHS, range_heading

logger = logging.getLogger(__name__)


def _period_text(preset: str, label: str) -> str:
    """`November 2026`, `2026`, `7–13 December 2026` or `On this day (13 December)`."""
    if preset == "weekly-recap":
        year, _, week = label.partition("-W")
        monday = date.fromisocalendar(int(year), int(week), 1)
        return range_heading(monday, date.fromordinal(monday.toordinal() + 6))
    if preset == "on-this-day":
        day = date.fromisoformat(label)
        return f"On this day ({day.day} {MONTHS[day.month - 1]})"
    year, _, month = label.partition("-")
    return f"{MONTHS[int(month) - 1]} {year}" if month else year


def _who(job: RecapJobConfig, period: str) -> str:
    """`Your 2026 recap`, `Alex's 2026 recap`, `Your On this day film`, or the partner job's name."""
    if job.partner_user_id:
        owner = job.name
    else:
        owner = "Your" if job.account == PRIMARY_ACCOUNT else f"{job.account.title()}'s"
    if job.preset == "on-this-day":
        return f"{owner} On this day film"
    return f"{owner} {period} recap"


def _album_link(config: Config, job: RecapJobConfig, album: str | None) -> str | None:
    """A link to the film's album on the job's account; None on any failure."""
    if not album:
        return None
    try:
        from immich_memories.api.sync_client import SyncImmichClient

        immich = (
            config.immich
            if job.account == PRIMARY_ACCOUNT
            else config.immich.as_account(job.account)
        )
        client = SyncImmichClient(
            base_url=immich.url, api_key=immich.api_key, api_version=str(immich.api_version)
        )
        try:
            album_id = client.find_album_by_name(album)
            return immich.album_url(album_id) if album_id else None
        finally:
            client.close()
    except Exception as exc:  # WHY: a missing link never blocks the notice
        logger.warning("Recap album link unavailable: %s", type(exc).__name__)
        return None


def _film_path(config: Config, outcomes: Iterable[RecapJobOutcome]) -> str | None:
    """The first made film's file, for the thumbnail; None when the store cannot say."""
    from immich_memories.db import open_store
    from immich_memories.tracking import RunDatabase

    try:
        db = RunDatabase(open_store(config))
        for outcome in outcomes:
            run = db.get_completed_run_by_memory_key(outcome.memory_key)
            if run is not None and run.output_path:
                return run.output_path
    except Exception as exc:  # WHY: a missing thumbnail never blocks the notice
        logger.warning("Recap film lookup unavailable: %s", type(exc).__name__)
    return None


def _send_group(
    config: Config, job: RecapJobConfig, label: str, group: list[RecapJobOutcome]
) -> None:
    failed = [o for o in group if o.status is RecapStatus.FAILED]
    made = [o for o in group if o.status is RecapStatus.DONE]
    if not failed and not made:
        return
    period = _period_text(job.preset, label)
    subject = _who(job, period)
    if failed:
        reasons = [f"{o.orientation}: {o.reason or 'failed'}" for o in failed]
        send_configured_notification(
            config,
            job.preset,
            False,
            title=f"{subject} failed",
            body="\n".join([period, *reasons]),
        )
        return
    orientations = ", ".join(o.orientation for o in made)
    album = made[0].album
    lines = [period, f"Album: {album} · {orientations}" if album else orientations]
    if link := _album_link(config, job, album):
        lines.append(link)
    send_configured_notification(
        config,
        job.preset,
        True,
        output_path=_film_path(config, made) if config.notifications.attach_thumbnail else None,
        title=f"{subject} is ready",
        body="\n".join(lines),
    )


def notify_recap_outcomes(config: Config, outcomes: list[RecapJobOutcome]) -> None:
    """Send one notice per job and period (both orientations together); never raises."""
    notif = config.notifications
    if not notif.enabled or not notif.urls:
        return
    jobs = {job.name: job for job in config.automation.recap_jobs}
    groups: dict[tuple[str, str], list[RecapJobOutcome]] = {}
    for outcome in outcomes:
        groups.setdefault((outcome.job, outcome.period), []).append(outcome)
    for (name, label), group in groups.items():
        if name not in jobs:
            continue
        try:
            _send_group(config, jobs[name], label, group)
        except Exception as exc:  # WHY: a notice never fails a finished job
            logger.warning("Recap notification failed: %s", type(exc).__name__)
