"""Which recap films are due, and the generate command that makes each one.

Pure: no clock, store or process. Callers pass today's date and the memory keys already made.
"""

from __future__ import annotations

import calendar
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from immich_memories.automation.candidates import make_memory_key
from immich_memories.config.models.automation import RecapJobConfig
from immich_memories.config.models.resources import PRIMARY_ACCOUNT
from immich_memories.recap.cards import MONTHS
from immich_memories.self_command import self_command

# WHY "scheduled" and not "auto": the cooldown reads the last completed `source == auto` film,
# so an auto-sourced recap would make the day's ordinary automatic film wait out the cooldown.
RECAP_SOURCE = "scheduled"

# WHY 60 s: Google Photos' recaps and highlight videos are short (highlights default to a
# minute), and a year left to the film default runs for minutes. Cards add their time on top.
PRESET_DURATION_SECONDS = {
    "monthly-recap": 60,
    "yearly-recap": 60,
    "weekly-recap": 40,
    "on-this-day": 40,
}


@dataclass(frozen=True)
class RecapPeriod:
    """The calendar month, year or week (or a single day) a recap covers.

    A week or a day sets `first` and `last`; `partial` marks a week filmed before it ended.
    """

    preset: str
    year: int
    month: int | None = None
    first: date | None = None
    last: date | None = None
    partial: bool = False

    @property
    def start(self) -> date:
        """First day of the period."""
        if self.first is not None:
            return self.first
        return date(self.year, self.month or 1, 1)

    @property
    def end(self) -> date:
        """Last day of the period."""
        if self.last is not None:
            return self.last
        month = self.month or 12
        return date(self.year, month, calendar.monthrange(self.year, month)[1])

    @property
    def label(self) -> str:
        """`2025-07` for a month, `2025` for a year, `2026-W50` for a week, the day for a day."""
        if self.preset == "weekly-recap":
            return f"{self.year}-W{self.start.isocalendar().week:02d}"
        if self.preset == "on-this-day":
            return self.start.isoformat()
        return f"{self.year}-{self.month:02d}" if self.month else str(self.year)

    @property
    def memory_type(self) -> str:
        """The memory type the period's film key is recorded under."""
        if self.preset == "weekly-recap":
            return "weekly_recap"
        if self.preset == "on-this-day":
            return "on_this_day"
        return "monthly_highlights" if self.month else "year_in_review"


def local_today(now: datetime | None = None, tz: str | None = None) -> date:
    """Today's date in `tz` (the host's zone when None); `now` defaults to the present."""
    moment = now or datetime.now().astimezone()
    if moment.tzinfo is None:
        moment = moment.astimezone()
    zone = ZoneInfo(tz) if tz else None
    return moment.astimezone(zone).date()


def _week_of(day: date, *, partial_until: date | None = None) -> RecapPeriod:
    monday = day - timedelta(days=day.weekday())
    sunday = monday + timedelta(days=6)
    return RecapPeriod(
        "weekly-recap",
        monday.isocalendar().year,
        first=monday,
        last=partial_until or sunday,
        partial=partial_until is not None,
    )


def due_period(preset: str, today: date, *, so_far: bool = False) -> RecapPeriod | None:
    """The period a preset films on `today`, or None when it is not due.

    A weekly job owes the previous Monday to Sunday every day until it is made; `so_far`
    films this week's Monday to today instead. On this day always films today's date.

    Raises:
        ValueError: `so_far` with a preset that is not weekly.
    """
    if so_far and preset != "weekly-recap":
        raise ValueError("so_far applies to weekly-recap only")
    if preset == "weekly-recap":
        if so_far:
            return _week_of(today, partial_until=today)
        return _week_of(today - timedelta(days=7))
    if preset == "on-this-day":
        return RecapPeriod(preset, today.year, first=today, last=today)
    if preset == "monthly-recap":
        year, month = (today.year - 1, 12) if today.month == 1 else (today.year, today.month - 1)
        return RecapPeriod(preset, year, month)
    if preset == "yearly-recap" and today.month == 1:
        return RecapPeriod(preset, today.year - 1)
    return None


def anniversary_days(today: date, years_back: int = 30) -> list[date]:
    """The same month and day in each earlier year, newest first, where that date exists."""
    days: list[date] = []
    for back in range(1, years_back + 1):
        year = today.year - back
        if year < 1:
            break
        try:
            days.append(today.replace(year=year))
        except ValueError:  # 29 February in a year that has none
            continue
    return days


def album_name(template: str, period: RecapPeriod) -> str:
    """Fill the album template for a period; the result is stripped."""
    month = period.month or 0
    return template.format(
        year=period.year,
        month=f"{month:02d}",
        month_name=calendar.month_name[month] if month else "",
        period=period.label,
    ).strip()


def recap_memory_key(
    period: RecapPeriod,
    orientation: str,
    account: str = PRIMARY_ACCOUNT,
    partner: str | None = None,
) -> str:
    """The memory key a recap film is recorded under: one per period, orientation and person.

    The primary's own film keeps the key it always had; another account or a partner's
    library adds `@account` and `>partner`, so two people's films never share a key.
    """
    discriminator = f"recap-sofar-{orientation}" if period.partial else f"recap-{orientation}"
    if account != PRIMARY_ACCOUNT or partner:
        discriminator += f"@{account}"
    if partner:
        discriminator += f">{partner}"
    return make_memory_key(
        period.memory_type, period.start, period.end, discriminator=discriminator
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
    account: str = PRIMARY_ACCOUNT
    partner_user_id: str | None = None
    recap_card_kinds: tuple[str, ...] = ()
    min_pictures: int | None = None  # on-this-day only: pictures an earlier year needs
    # on-this-day only: set when one earlier year holds the pictures, which `on_this_day`
    # (two years at least) would refuse; the film is then that day's own range.
    solo_day: date | None = None

    @property
    def owner_id(self) -> str | None:
        """The `--owner-id` the film's library is filtered to: a partner, `self`, or no filter."""
        if self.partner_user_id:
            return self.partner_user_id
        return None if self.account == PRIMARY_ACCOUNT else "self"


def _job_today(job: RecapJobConfig, today: date | None, now: datetime | None) -> date:
    return today if today is not None else local_today(now, job.timezone)


def _job_renders(job: RecapJobConfig, period: RecapPeriod) -> list[RecapRender]:
    """The films a job owes for one period: one per orientation."""
    album = album_name(job.album, period) if job.upload else None
    on_this_day = job.preset == "on-this-day"
    return [
        RecapRender(
            job.name,
            period,
            orientation,
            recap_memory_key(period, orientation, job.account, job.partner_user_id),
            album,
            job.recap_cards and not on_this_day,
            job.duration if job.duration is not None else PRESET_DURATION_SECONDS[job.preset],
            job.music,
            job.beat_sync,
            job.account,
            job.partner_user_id,
            tuple(job.recap_card_kinds or ()),
            job.min_pictures if on_this_day else None,
        )
        for orientation in job.orientations
    ]


def plan_recaps(
    jobs: Iterable[RecapJobConfig],
    done_keys: Iterable[str],
    *,
    today: date | None = None,
    now: datetime | None = None,
    so_far: bool = False,
) -> list[tuple[RecapRender, bool]]:
    """Every film the enabled jobs owe today, each with whether it already exists.

    An explicit `today` wins; otherwise each job reads `now` (the present) in its own timezone.
    `so_far` films the current week of the weekly jobs and skips every other job.
    """
    done = set(done_keys)
    plan: list[tuple[RecapRender, bool]] = []
    for job in jobs:
        if not job.enabled or (so_far and job.preset != "weekly-recap"):
            continue
        period = due_period(job.preset, _job_today(job, today, now), so_far=so_far)
        if period is not None:
            plan.extend((render, render.memory_key in done) for render in _job_renders(job, period))
    return plan


# One entry per optional generate flag: adding a passthrough is one line here.
_FLAG_BUILDERS: tuple[Callable[[RecapRender], list[str]], ...] = (
    lambda r: ["--recap-cards"] if r.recap_cards else [],
    lambda r: (
        ["--recap-card-kinds", ",".join(r.recap_card_kinds)]
        if r.recap_cards and r.recap_card_kinds
        else []
    ),
    lambda r: ["--duration", str(r.duration)] if r.duration is not None else [],
    lambda r: ["--music", r.music] if r.music is not None else [],
    lambda r: [] if r.beat_sync is None else ["--beat-sync" if r.beat_sync else "--no-beat-sync"],
    lambda r: ["--upload-to-immich", "--album", r.album] if r.album else [],
    lambda r: ["--immich-account", r.account] if r.account != PRIMARY_ACCOUNT else [],
    lambda r: ["--owner-id", r.owner_id] if r.owner_id else [],
)


def _period_args(render: RecapRender) -> list[str]:
    """The generate flags that select the period's pictures."""
    period = render.period
    if period.preset == "weekly-recap":
        return ["--start", period.start.isoformat(), "--end", period.end.isoformat()]
    if period.preset == "on-this-day" and render.solo_day:
        day = render.solo_day
        return [
            "--start", day.isoformat(), "--end", day.isoformat(),
            "--title", "On this day",
            "--subtitle", f"{day.day} {MONTHS[day.month - 1]} {day.year}",
        ]  # fmt: skip
    if period.preset == "on-this-day":
        return ["--memory-type", "on_this_day", "--day", period.start.isoformat()]
    args = ["--memory-type", period.memory_type, "--year", str(period.year)]
    if period.month:
        args.extend(["--month", str(period.month)])
    return args


def recap_argv(render: RecapRender, *, config_path: Path | None) -> list[str]:
    """The `generate` command line that makes one recap film."""
    argv = self_command()
    if config_path is not None:
        argv.extend(["--config", str(config_path)])
    argv.append("generate")
    argv.extend(_period_args(render))
    argv.extend(["--orientation", render.orientation])
    for build in _FLAG_BUILDERS:
        argv.extend(build(render))
    argv.extend([f"--source={RECAP_SOURCE}", f"--memory-key={render.memory_key}"])
    return argv


def next_run_date(job: RecapJobConfig, today: date, done_keys: Iterable[str]) -> date:
    """The first day, today or later, the job owes a film that is not made yet.

    A monthly job owes last month's film every day of the month; a yearly job only in
    January; a weekly job owes the previous week every day, and an on-this-day job today's
    date. Once every orientation of the due period is made, the answer moves to the next
    period (a yearly job's next January 1st, a weekly job's next Monday, tomorrow).
    """
    done = set(done_keys)
    day = today
    for _ in range(25):
        period = due_period(job.preset, day)
        if period is not None and any(
            recap_memory_key(period, o, job.account, job.partner_user_id) not in done
            for o in job.orientations
        ):
            return day
        day = _next_period_start(job.preset, day)
    return day


def _next_period_start(preset: str, day: date) -> date:
    """The next day a job's period changes: next Monday, tomorrow, next month or next January."""
    if preset == "weekly-recap":
        return day + timedelta(days=7 - day.weekday())
    if preset == "on-this-day":
        return day + timedelta(days=1)
    if preset == "monthly-recap":
        return date(day.year + (day.month == 12), day.month % 12 + 1, 1)
    return date(day.year + 1, 1, 1)
