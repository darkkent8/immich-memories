"""The Recaps wizard's API: health, the saved recap jobs, running one, and what it made.

Jobs are saved as the one `automation.recap_jobs` setting, rebuilt from the loaded config on
every change. Running one starts `auto recap` as a web job, so the page follows it through
the same /api/v1/jobs machinery as a render.
"""

from __future__ import annotations

import re
import shlex
from contextlib import suppress
from datetime import date, timedelta
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from immich_memories.config.loader import Config
from immich_memories.config.models.automation import RecapJobConfig
from immich_memories.config.models.resources import PRIMARY_ACCOUNT
from immich_memories.db import open_store
from immich_memories.recap.schedule import (
    RecapPeriod,
    album_name,
    due_period,
    local_today,
    next_run_date,
    recap_memory_key,
)
from immich_memories.settings_edit import SettingRefused, save_settings
from immich_memories.settings_store import secret_key_from_env
from immich_memories.tracking import RunDatabase
from immich_memories.web.dependencies import config_file, current_config
from immich_memories.web.job_routes import (
    JobView,
    busy_response,
    cli_executable,
    config_flag_path,
    job_runner,
    job_view,
)
from immich_memories.web.jobs import JobBusy, JobRunner
from immich_memories.web.recap_people import accounts_store_state
from immich_memories.web.recap_probe import (
    EncoderProbe,
    OpenerDep,
    encoder_health,
    encoder_probe,
    music_health,
    partners_of,
    probe_immich,
    refuse_cross_site,
)
from immich_memories.web.recap_schemas import (
    AccountHealth,
    Partner,
    PrimaryHealth,
    RecapHealth,
    RecapJobView,
    RecapPreview,
    RecapRunRequest,
)

router = APIRouter(prefix="/api/v1/recaps", tags=["recaps"])

JOBS_KEY = "automation.recap_jobs"

ConfigDep = Annotated[Config, Depends(current_config)]
PathDep = Annotated[Path, Depends(config_file)]


@router.get("/health", response_model=RecapHealth)
def read_health(
    request: Request,
    config: ConfigDep,
    path: PathDep,
    open_client: OpenerDep,
    detect: Annotated[EncoderProbe, Depends(encoder_probe)],
) -> RecapHealth:
    """What the wizard needs to be true: Immich reachable, rights, an encoder, music."""
    refuse_cross_site(request, config)
    version = str(config.immich.api_version)
    primary = probe_immich(open_client, config.immich.url, config.immich.api_key, version)
    accounts = []
    for name in sorted(config.immich.accounts):
        account = config.immich.accounts[name]
        found = probe_immich(open_client, account.url, account.api_key, str(account.api_version))
        accounts.append(
            AccountHealth(
                name=name,
                reachable=found.reachable,
                missing_read=list(found.missing_read),
                missing_upload=list(found.missing_upload),
                error=found.error,
            )
        )
    return RecapHealth(
        immich=PrimaryHealth(
            reachable=primary.reachable,
            user_name=primary.user_name,
            missing_read=list(primary.missing_read),
            missing_upload=list(primary.missing_upload),
            missing_share=list(primary.missing_share),
            error=primary.error,
        ),
        accounts=accounts,
        encoder=encoder_health(detect),
        music=music_health(config),
        can_store_secrets=secret_key_from_env() is not None,
        accounts_store=accounts_store_state(config, path),
    )


@router.get("/partners", response_model=list[Partner])
def read_partners(request: Request, config: ConfigDep, open_client: OpenerDep) -> list[Partner]:
    """People who share their library with the primary account."""
    refuse_cross_site(request, config)
    return partners_of(config, open_client)


def _done_keys(config: Config) -> set[str]:
    return RunDatabase(open_store(config)).get_generated_memory_keys()


def _job_today(job: RecapJobConfig) -> date:
    return local_today(tz=job.timezone)


def _next_period(job: RecapJobConfig, done: set[str]) -> tuple[date | None, RecapPeriod | None]:
    if not job.enabled:
        return None, None
    day = next_run_date(job, _job_today(job), done)
    return day, due_period(job.preset, day)


def _view(job: RecapJobConfig, done: set[str]) -> RecapJobView:
    day, period = _next_period(job, done)
    return RecapJobView(
        job=job,
        route=job.route,
        next_run=day,
        period=period.label if period else None,
        due_now=day == _job_today(job),
    )


def _find(config: Config, name: str) -> RecapJobConfig:
    for job in config.automation.recap_jobs:
        if job.name == name:
            return job
    raise HTTPException(404, "There is no recap job with that name.")


@router.get("/jobs", response_model=list[RecapJobView])
def read_jobs(config: ConfigDep) -> list[RecapJobView]:
    """Every saved job with its route, its next run and the period that run films."""
    jobs = config.automation.recap_jobs
    done = _done_keys(config) if jobs else set()
    return [_view(job, done) for job in jobs]


def _save_jobs(jobs: list[RecapJobConfig], path: Path) -> None:
    try:
        save_settings({JOBS_KEY: [j.model_dump(mode="json") for j in jobs]}, path=path)
    except SettingRefused as refused:
        raise HTTPException(422, str(refused)) from refused


@router.put("/jobs/{name}", response_model=RecapJobView)
def save_job(name: str, job: RecapJobConfig, config: ConfigDep, path: PathDep) -> RecapJobView:
    """Add the job, or replace the one of that name."""
    if job.name != name:
        raise HTTPException(422, "The job's name must match the name in the address.")
    if job.account != PRIMARY_ACCOUNT and job.account not in config.immich.accounts:
        raise HTTPException(422, "That Immich account is not set up; add its key first.")
    jobs = [j for j in config.automation.recap_jobs if j.name != name]
    # Keep a replaced job where it was, so the list does not reshuffle on every edit.
    index = next((i for i, j in enumerate(config.automation.recap_jobs) if j.name == name), None)
    jobs.insert(len(jobs) if index is None else index, job)
    _save_jobs(jobs, path)
    return _view(job, _done_keys(config))


@router.delete("/jobs/{name}", status_code=204)
def delete_job(name: str, config: ConfigDep, path: PathDep) -> None:
    _find(config, name)
    _save_jobs([j for j in config.automation.recap_jobs if j.name != name], path)


@router.get("/jobs/{name}/preview", response_model=RecapPreview)
def preview_job(name: str, config: ConfigDep) -> RecapPreview:
    """What the next run would make: its period, album and which films already exist."""
    job = _find(config, name)
    done = _done_keys(config)
    day, period = _next_period(job, done)
    if period is None:
        return RecapPreview(next_run=day, period=None, album=None, memory_keys=[], already_made=[])
    keys = [recap_memory_key(period, o, job.account, job.partner_user_id) for o in job.orientations]
    return RecapPreview(
        next_run=day,
        period=period.label,
        album=album_name(job.album, period) if job.upload else None,
        memory_keys=keys,
        already_made=[k for k in keys if k in done],
    )


_MONTH = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")
_YEAR = re.compile(r"^(\d{4})$")
_WEEK = re.compile(r"^(\d{4})-W(0[1-9]|[1-4]\d|5[0-3])$")
_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
THIS_WEEK = "this-week"
_SHAPES = {
    "monthly-recap": "YYYY-MM",
    "yearly-recap": "YYYY",
    "weekly-recap": "YYYY-Www or this-week",
    "on-this-day": "YYYY-MM-DD",
}


def is_so_far(job: RecapJobConfig, period: str | None) -> bool:
    """Whether the run films the weekly job's current week up to today."""
    return job.preset == "weekly-recap" and period == THIS_WEEK


def as_of_for(job: RecapJobConfig, period: str | None) -> date:
    """The `--as-of` day on which the job films `period`: the first day after it.

    `this-week` (weekly jobs) films the current week so far, as of today.

    Raises:
        HTTPException: 422 when the period does not fit the job's preset, or none is due today.
    """
    if period is None:
        today = _job_today(job)
        if due_period(job.preset, today) is None:
            raise HTTPException(422, "Nothing is due today for this job; choose a period.")
        return today
    if job.preset == "monthly-recap" and (match := _MONTH.match(period)):
        year, month = int(match[1]), int(match[2])
        return date(year + (month == 12), month % 12 + 1, 1)
    if job.preset == "yearly-recap" and (match := _YEAR.match(period)):
        return date(int(match[1]) + 1, 1, 1)
    if is_so_far(job, period):
        return _job_today(job)
    if job.preset == "weekly-recap" and period and (match := _WEEK.match(period)):
        # A week 53 the year does not have falls through to the shape error.
        with suppress(ValueError):
            return date.fromisocalendar(int(match[1]), int(match[2]), 1) + timedelta(days=7)
    if job.preset == "on-this-day" and period and _DAY.match(period):
        with suppress(ValueError):
            return date.fromisoformat(period)
    raise HTTPException(422, f"This job films one {_SHAPES[job.preset]} period at a time.")


@router.post("/jobs/{name}/run", response_model=JobView, status_code=202, responses={409: {}})
def run_job(
    name: str,
    options: RecapRunRequest,
    config: ConfigDep,
    runner: Annotated[JobRunner, Depends(job_runner)],
    executable: Annotated[str, Depends(cli_executable)],
) -> JobView | JSONResponse:
    """Make a job's films for one period now, as a web job the page can follow."""
    from uuid import uuid4

    job = _find(config, name)
    as_of = as_of_for(job, options.period)
    job_id = uuid4().hex
    progress_file = runner.progress_path(job_id)
    config_flag = config_flag_path()
    flags = [
        "--job",
        name,
        "--as-of",
        as_of.isoformat(),
        *(["--so-far"] if is_so_far(job, options.period) else []),
        *(["--remake"] if options.remake else []),
    ]
    argv = [
        executable,
        *(["--config", str(config_flag)] if config_flag else []),
        "auto",
        "recap",
        *flags,
        "--progress-file",
        str(progress_file),
    ]
    shown = shlex.join(["immich-memories", "auto", "recap", *flags])
    try:
        started = runner.start(
            "recap", argv, meta={"shown": shown, "progress_file": str(progress_file)}, job_id=job_id
        )
    except JobBusy as busy:
        return busy_response(busy, config)
    return job_view(config, started)
