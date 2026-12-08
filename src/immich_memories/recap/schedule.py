"""Which recap films are due, and the generate command that makes each one.

Pure: no clock, store or process. Callers pass today's date and the memory keys already made.
"""

from __future__ import annotations

import calendar
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from immich_memories.automation.candidates import make_memory_key
from immich_memories.config.models.automation import RecapJobConfig
from immich_memories.self_command import self_command

# WHY "scheduled" and not "auto": the cooldown reads the last completed `source == auto` film,
# so an auto-sourced recap would make the day's ordinary automatic film wait out the cooldown.
RECAP_SOURCE = "scheduled"

# WHY 60 s: Google Photos' recaps and highlight videos are short (highlights default to a
# minute), and a year left to the film default runs for minutes. Cards add their time on top.
PRESET_DURATION_SECONDS = {"monthly-recap": 60, "yearly-recap": 60}


@dataclass(frozen=True)
class RecapPeriod:
    """The calendar month or year a recap covers."""

    preset: str
    year: int
    month: int | None = None

    @property
    def start(self) -> date:
        """First day of the period."""
        return date(self.year, self.month or 1, 1)

    @property
    def end(self) -> date:
        """Last day of the period."""
        month = self.month or 12
        return date(self.year, month, calendar.monthrange(self.year, month)[1])

    @property
    def label(self) -> str:
        """`2025-07` for a month, `2025` for a year."""
        return f"{self.year}-{self.month:02d}" if self.month else str(self.year)

    @property
    def memory_type(self) -> str:
        """The generate --memory-type that films this period."""
        return "monthly_highlights" if self.month else "year_in_review"


def local_today(now: datetime | None = None, tz: str | None = None) -> date:
    """Today's date in `tz` (the host's zone when None); `now` defaults to the present."""
    moment = now or datetime.now().astimezone()
    if moment.tzinfo is None:
        moment = moment.astimezone()
    zone = ZoneInfo(tz) if tz else None
    return moment.astimezone(zone).date()


def due_period(preset: str, today: date) -> RecapPeriod | None:
    """The period a preset films on `today`, or None when it is not due."""
    if preset == "monthly-recap":
        year, month = (today.year - 1, 12) if today.month == 1 else (today.year, today.month - 1)
        return RecapPeriod(preset, year, month)
    if preset == "yearly-recap" and today.month == 1:
        return RecapPeriod(preset, today.year - 1)
    return None


def album_name(template: str, period: RecapPeriod) -> str:
    """Fill the album template for a period; the result is stripped."""
    month = period.month or 0
    return template.format(
        year=period.year,
        month=f"{month:02d}",
        month_name=calendar.month_name[month] if month else "",
        period=period.label,
    ).strip()


def recap_memory_key(period: RecapPeriod, orientation: str) -> str:
    """The memory key a recap film is recorded under, one per period and orientation."""
    return make_memory_key(
        period.memory_type, period.start, period.end, discriminator=f"recap-{orientation}"
    )


@dataclass(frozen=True)
class RecapRender:
    """One film a recap job owes: a period in one orientation."""

    job: str
    period: RecapPeriod
    orientation: str
    memory_key: str
    album: str | None
    recap_cards: bool
    duration: int | None = None
    music: str | None = None
    beat_sync: bool | None = None


def _job_today(job: RecapJobConfig, today: date | None, now: datetime | None) -> date:
    return today if today is not None else local_today(now, job.timezone)


def plan_recaps(
    jobs: Iterable[RecapJobConfig],
    done_keys: Iterable[str],
    *,
    today: date | None = None,
    now: datetime | None = None,
) -> list[tuple[RecapRender, bool]]:
    """Every film the enabled jobs owe today, each with whether it already exists.

    An explicit `today` wins; otherwise each job reads `now` (the present) in its own timezone.
    """
    done = set(done_keys)
    plan: list[tuple[RecapRender, bool]] = []
    for job in jobs:
        period = due_period(job.preset, _job_today(job, today, now)) if job.enabled else None
        if period is None:
            continue
        album = album_name(job.album, period) if job.upload else None
        for orientation in job.orientations:
            key = recap_memory_key(period, orientation)
            render = RecapRender(
                job.name,
                period,
                orientation,
                key,
                album,
                job.recap_cards,
                job.duration if job.duration is not None else PRESET_DURATION_SECONDS[job.preset],
                job.music,
                job.beat_sync,
            )
            plan.append((render, key in done))
    return plan


# One entry per optional generate flag: adding a passthrough is one line here.
_FLAG_BUILDERS: tuple[Callable[[RecapRender], list[str]], ...] = (
    lambda r: ["--recap-cards"] if r.recap_cards else [],
    lambda r: ["--duration", str(r.duration)] if r.duration is not None else [],
    lambda r: ["--music", r.music] if r.music is not None else [],
    lambda r: [] if r.beat_sync is None else ["--beat-sync" if r.beat_sync else "--no-beat-sync"],
    lambda r: ["--upload-to-immich", "--album", r.album] if r.album else [],
)


def recap_argv(render: RecapRender, *, config_path: Path | None) -> list[str]:
    """The `generate` command line that makes one recap film."""
    argv = self_command()
    if config_path is not None:
        argv.extend(["--config", str(config_path)])
    argv.extend(["generate", "--memory-type", render.period.memory_type])
    argv.extend(["--year", str(render.period.year)])
    if render.period.month:
        argv.extend(["--month", str(render.period.month)])
    argv.extend(["--orientation", render.orientation])
    for build in _FLAG_BUILDERS:
        argv.extend(build(render))
    argv.extend([f"--source={RECAP_SOURCE}", f"--memory-key={render.memory_key}"])
    return argv
