"""Scheduled recap jobs: which period is due, the album name, the command, and never twice."""

from __future__ import annotations

import dataclasses
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError

from immich_memories.automation.models import ProcessResult
from immich_memories.automation.recap_jobs import RecapStatus, run_recap_jobs
from immich_memories.automation.runner import AutoRunner
from immich_memories.config.loader import Config
from immich_memories.config.models.automation import AutomationConfig, RecapJobConfig
from immich_memories.recap.schedule import (
    album_name,
    anniversary_days,
    due_period,
    local_today,
    next_run_date,
    plan_recaps,
    recap_argv,
    recap_memory_key,
)
from immich_memories.tracking.models import RunMetadata


def _job(**kw: object) -> RecapJobConfig:
    base: dict[str, object] = {"name": "m", "preset": "monthly-recap"}
    return RecapJobConfig(**(base | kw))  # type: ignore[arg-type]


class TestDuePeriod:
    @pytest.mark.parametrize(
        ("today", "label"),
        [
            (date(2025, 8, 1), "2025-07"),
            (date(2025, 8, 15), "2025-07"),
            (date(2026, 1, 1), "2025-12"),
        ],
    )
    def test_monthly_is_previous_month(self, today: date, label: str) -> None:
        period = due_period("monthly-recap", today)
        assert period is not None
        assert period.label == label

    @pytest.mark.parametrize(
        ("today", "label"),
        [(date(2026, 1, 1), "2025"), (date(2026, 1, 31), "2025"), (date(2026, 2, 1), None)],
    )
    def test_yearly_is_due_in_january_only(self, today: date, label: str | None) -> None:
        period = due_period("yearly-recap", today)
        assert (period.label if period else None) == label

    def test_leap_february_ends_on_the_29th(self) -> None:
        period = due_period("monthly-recap", date(2024, 3, 2))
        assert period is not None
        assert (period.start, period.end) == (date(2024, 2, 1), date(2024, 2, 29))
        assert period.memory_type == "monthly_highlights"

    def test_year_period_covers_the_year(self) -> None:
        period = due_period("yearly-recap", date(2026, 1, 5))
        assert period is not None
        assert (period.start, period.end) == (date(2025, 1, 1), date(2025, 12, 31))
        assert period.memory_type == "year_in_review"


class TestLocalToday:
    def test_utc_late_evening_is_next_day_in_london_summer(self) -> None:
        now = datetime(2025, 7, 31, 23, 30, tzinfo=UTC)
        today = local_today(now, "Europe/London")
        assert today == date(2025, 8, 1)
        period = due_period("monthly-recap", today)
        assert period is not None
        assert period.label == "2025-07"

    def test_winter_london_is_still_the_same_day(self) -> None:
        today = local_today(datetime(2025, 12, 31, 23, 59, tzinfo=UTC), "Europe/London")
        assert today == date(2025, 12, 31)
        monthly = due_period("monthly-recap", today)
        assert monthly is not None
        assert monthly.label == "2025-11"
        assert due_period("yearly-recap", today) is None

    def test_offset_instant_converts_into_the_zone(self) -> None:
        plus_one = datetime.fromisoformat("2026-01-01T00:30:00+01:00")
        today = local_today(plus_one, "Europe/London")
        assert today == date(2025, 12, 31)
        period = due_period("monthly-recap", today)
        assert period is not None
        assert period.label == "2025-11"

    def test_job_timezone_decides_today_in_a_plan(self) -> None:
        now = datetime(2025, 7, 31, 23, 30, tzinfo=UTC)
        plan = plan_recaps([_job(timezone="Europe/London")], set(), now=now)
        assert [r.period.label for r, _ in plan] == ["2025-07"]
        plan = plan_recaps([_job(timezone="UTC")], set(), now=now)
        assert [r.period.label for r, _ in plan] == ["2025-06"]


class TestPresetDuration:
    @pytest.mark.parametrize(
        ("preset", "today"),
        [("monthly-recap", date(2025, 8, 1)), ("yearly-recap", date(2026, 1, 1))],
    )
    def test_a_recap_is_a_minute_unless_the_job_says_otherwise(
        self, preset: str, today: date
    ) -> None:
        [(render, _)] = plan_recaps([_job(preset=preset)], set(), today=today)
        assert render.duration == 60
        [(render, _)] = plan_recaps([_job(preset=preset, duration=120)], set(), today=today)
        assert render.duration == 120


class TestAlbumName:
    def test_each_placeholder(self) -> None:
        period = due_period("monthly-recap", date(2025, 8, 3))
        assert period is not None
        assert album_name("{year}|{month}|{month_name}|{period}", period) == "2025|07|July|2025-07"

    def test_yearly_period_placeholder_is_the_year(self) -> None:
        period = due_period("yearly-recap", date(2026, 1, 3))
        assert period is not None
        assert album_name(" Year {period} ", period) == "Year 2025"

    def test_yearly_rejects_month_placeholders(self) -> None:
        with pytest.raises(ValidationError):
            _job(preset="yearly-recap", album="{month_name} {year}")

    def test_unknown_placeholder_and_empty_result_are_rejected(self) -> None:
        with pytest.raises(ValidationError):
            _job(album="{nope}")
        with pytest.raises(ValidationError):
            _job(album="   ")


class TestConfigValidation:
    def test_defaults(self) -> None:
        job = _job()
        assert job.orientations == ["landscape"]
        assert job.recap_cards is True
        assert job.album == "Recaps {year}"

    def test_orientations_deduplicated_and_non_empty(self) -> None:
        assert _job(orientations=["portrait", "portrait", "landscape"]).orientations == [
            "portrait",
            "landscape",
        ]
        with pytest.raises(ValidationError):
            _job(orientations=[])

    def test_bad_timezone(self) -> None:
        with pytest.raises(ValidationError):
            _job(timezone="Mars/Olympus")

    def test_duplicate_names(self) -> None:
        with pytest.raises(ValidationError):
            AutomationConfig(recap_jobs=[_job(), _job()])


class TestArgv:
    def test_a_solo_on_this_day_names_its_day(self) -> None:
        plan = plan_recaps([_job(preset="on-this-day")], set(), today=date(2026, 12, 13))
        render = dataclasses.replace(plan[0][0], solo_day=date(2019, 12, 13))
        argv = recap_argv(render, config_path=None)
        assert argv[argv.index("--start") + 1 : argv.index("--end") + 2] == [
            "2019-12-13",
            "--end",
            "2019-12-13",
        ]
        assert argv[argv.index("--subtitle") + 1] == "13 December 2019"

    def _render(self, **kw: object):
        plan = plan_recaps([_job(**kw)], set(), today=date(2025, 8, 1))
        return plan[0][0]

    def test_card_subset_is_passed_to_generate(self) -> None:
        argv = recap_argv(self._render(recap_card_kinds=["totals", "places"]), config_path=None)
        assert argv[argv.index("--recap-card-kinds") + 1] == "totals,places"

    @pytest.mark.parametrize("kw", [{}, {"recap_card_kinds": []}, {"recap_cards": False}])
    def test_no_subset_flag_for_all_cards_or_no_cards(self, kw: dict) -> None:
        kw = {"recap_card_kinds": ["totals"], **kw} if "recap_cards" in kw else kw
        assert "--recap-card-kinds" not in recap_argv(self._render(**kw), config_path=None)

    def test_unknown_card_kind_rejected(self) -> None:
        with pytest.raises(ValidationError):
            _job(recap_card_kinds=["weather"])

    def test_monthly_portrait_command(self) -> None:
        render = self._render(orientations=["portrait"], album="Recaps {year}")
        argv = recap_argv(render, config_path=Path("c.yaml"))
        assert argv[-19:] == [
            "--config",
            "c.yaml",
            "generate",
            "--memory-type",
            "monthly_highlights",
            "--year",
            "2025",
            "--month",
            "7",
            "--orientation",
            "portrait",
            "--recap-cards",
            "--duration",
            "60",
            "--upload-to-immich",
            "--album",
            "Recaps 2025",
            "--source=scheduled",
            f"--memory-key={recap_memory_key(render.period, 'portrait')}",
        ]

    @pytest.mark.feature("recap.generate-recap-cards")
    def test_optional_flags_follow_the_job(self) -> None:
        off = recap_argv(self._render(recap_cards=False, upload=False), config_path=None)
        assert "--recap-cards" not in off
        assert "--upload-to-immich" not in off
        assert "--album" not in off
        on = recap_argv(self._render(duration=90, music="auto"), config_path=None)
        assert on[on.index("--duration") + 1] == "90"
        assert on[on.index("--music") + 1] == "auto"

    @pytest.mark.feature("recap.generate-beat-sync")
    def test_beat_sync_flag_follows_the_job(self) -> None:
        on = recap_argv(self._render(beat_sync=True), config_path=None)
        off = recap_argv(self._render(beat_sync=False), config_path=None)
        unset = recap_argv(self._render(), config_path=None)
        assert "--beat-sync" in on
        assert "--no-beat-sync" not in on
        assert "--no-beat-sync" in off
        assert "--beat-sync" not in off
        assert "--beat-sync" not in unset
        assert "--no-beat-sync" not in unset

    def test_yearly_has_no_month(self) -> None:
        plan = plan_recaps([_job(preset="yearly-recap")], set(), today=date(2026, 1, 2))
        argv = recap_argv(plan[0][0], config_path=None)
        assert "--month" not in argv
        assert argv[argv.index("--memory-type") + 1] == "year_in_review"


@pytest.fixture
def config(tmp_path: Path) -> Config:
    return Config(
        immich={"url": "http://immich.test:2283", "api_key": "test-key"},
        cache={"database": str(tmp_path / "test.db"), "directory": str(tmp_path / "cache")},
    )


class _Child:
    """Fake generate child that records a finished film as the real one does."""

    def __init__(self, runner: AutoRunner, fail: set[str] | None = None) -> None:
        self.runner = runner
        self.fail = fail or set()
        self.calls: list[list[str]] = []

    def __call__(self, cmd: list[str]) -> ProcessResult:
        self.calls.append(cmd)
        orientation = cmd[cmd.index("--orientation") + 1]
        if orientation in self.fail:
            return ProcessResult(returncode=1, stdout="", stderr="boom")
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


def _runner(config: Config, **job: object) -> AutoRunner:
    config.automation.recap_jobs = [_job(orientations=["landscape", "portrait"], **job)]
    return AutoRunner(config)


def _statuses(outcomes) -> list[tuple[str, str]]:
    return [(o.orientation, o.status.value) for o in outcomes]


class TestRunRecapJobs:
    @pytest.mark.feature("recap.auto-recap")
    def test_second_run_renders_nothing(self, config: Config) -> None:
        runner = _runner(config)
        child = _Child(runner)
        kw = {"db": runner.db, "execute": child, "today": date(2025, 8, 1)}
        first = run_recap_jobs(config, **kw)
        second = run_recap_jobs(config, **kw)
        assert _statuses(first) == [("landscape", "done"), ("portrait", "done")]
        assert _statuses(second) == [
            ("landscape", "skipped-already-made"),
            ("portrait", "skipped-already-made"),
        ]
        assert len(child.calls) == 2

    def test_only_the_missing_orientation_renders(self, config: Config) -> None:
        runner = _runner(config)
        child = _Child(runner)
        plan = plan_recaps(config.automation.recap_jobs, set(), today=date(2025, 8, 1))
        runner.db.save_run(
            RunMetadata(
                run_id="old",
                created_at=datetime.now(tz=UTC),
                status="completed",
                memory_key=plan[0][0].memory_key,
                output_path="/films/a.mp4",
            )
        )
        outcomes = run_recap_jobs(config, db=runner.db, execute=child, today=date(2025, 8, 1))
        assert _statuses(outcomes) == [
            ("landscape", "skipped-already-made"),
            ("portrait", "done"),
        ]
        assert len(child.calls) == 1

    def test_failure_does_not_stop_the_rest_and_is_retried(self, config: Config) -> None:
        runner = _runner(config)
        child = _Child(runner, fail={"landscape"})
        kw = {"db": runner.db, "today": date(2025, 8, 1)}
        outcomes = run_recap_jobs(config, execute=child, **kw)
        assert _statuses(outcomes) == [("landscape", "failed"), ("portrait", "done")]
        assert "code 1" in outcomes[0].reason
        child.fail.clear()
        again = run_recap_jobs(config, execute=child, **kw)
        assert _statuses(again) == [
            ("landscape", "done"),
            ("portrait", "skipped-already-made"),
        ]

    def test_dry_run_and_job_filter_and_disabled(self, config: Config) -> None:
        runner = _runner(config)
        child = _Child(runner)
        outcomes = run_recap_jobs(
            config, db=runner.db, execute=child, today=date(2025, 8, 1), dry_run=True
        )
        assert {o.status for o in outcomes} == {RecapStatus.DRY_RUN}
        assert child.calls == []
        none = run_recap_jobs(
            config, db=runner.db, execute=child, today=date(2025, 8, 1), only_job="other"
        )
        assert none == []
        config.automation.recap_jobs[0] = config.automation.recap_jobs[0].model_copy(
            update={"enabled": False}
        )
        off = run_recap_jobs(config, db=runner.db, execute=child, today=date(2025, 8, 1))
        assert off == []


class TestRunnerHook:
    def _cooling_runner(self, config: Config) -> tuple[AutoRunner, _Child]:
        config.automation.recap_jobs = [_job(orientations=["landscape"])]
        runner = AutoRunner(config)
        child = _Child(runner)
        runner.execute = child
        runner.db.save_run(
            RunMetadata(
                run_id="recent",
                created_at=datetime.now(tz=UTC) - timedelta(hours=1),
                status="completed",
                source="auto",
            )
        )
        return runner, child

    def test_recaps_run_before_the_cooldown_check(self, config: Config) -> None:
        runner, child = self._cooling_runner(config)
        result = runner.run_one(cooldown_hours=24)
        assert result.reason == "cooldown active"
        assert len(child.calls) == 1
        assert "--source=scheduled" in child.calls[0]

    def test_a_named_candidate_skips_the_recaps(self, config: Config) -> None:
        runner, child = self._cooling_runner(config)
        runner.run_one(cooldown_hours=24, candidate_key="x")
        assert child.calls == []

    def test_dry_run_renders_nothing(self, config: Config) -> None:
        runner, child = self._cooling_runner(config)
        runner.run_one(cooldown_hours=24, dry_run=True)
        assert child.calls == []


class TestRecapCommand:
    @pytest.mark.feature("recap.auto-recap")
    def test_dry_run_lists_each_film_and_json_is_parseable(self, config: Config) -> None:
        import json

        from click.testing import CliRunner

        from immich_memories.cli.auto_cmd import recap_cmd

        config.automation.recap_jobs = [_job(orientations=["landscape", "portrait"])]
        obj = {"config": config, "config_path": None}
        runner = CliRunner()
        text = runner.invoke(recap_cmd, ["--as-of", "2025-08-01", "--dry-run"], obj=obj)
        assert text.exit_code == 0
        assert "m  2025-07  portrait  Recaps 2025  dry-run" in text.output
        data = runner.invoke(recap_cmd, ["--as-of", "2025-08-01", "--dry-run", "--json"], obj=obj)
        assert [o["status"] for o in json.loads(data.output)] == ["dry-run", "dry-run"]
        bad = runner.invoke(recap_cmd, ["--job", "nope"], obj=obj)
        assert bad.exit_code != 0


PARTNER = "0b6d3f0e-3c1a-4c53-9a53-5f1f4a6f2a11"


class TestRecapsForAnotherPerson:
    def test_primary_key_is_unchanged_and_others_are_told_apart(self) -> None:
        period = due_period("monthly-recap", date(2025, 8, 1))
        assert period is not None
        assert recap_memory_key(period, "landscape").endswith(":recap-landscape")
        assert recap_memory_key(period, "landscape", "sam").endswith(":recap-landscape@sam")
        assert recap_memory_key(period, "landscape", "primary", PARTNER).endswith(
            f":recap-landscape@primary>{PARTNER}"
        )

    def test_the_route_follows_the_fields(self) -> None:
        assert _job().route == "primary"
        assert _job(account="sam").route == "own_key"
        assert _job(partner_user_id=PARTNER).route == "partner"
        assert _job(account="sam", partner_user_id=PARTNER).route == "partner"

    @pytest.mark.parametrize(
        "fields", [{"account": "Sam Jones"}, {"account": "a__b"}, {"partner_user_id": "sam"}]
    )
    def test_a_bad_account_or_partner_is_refused(self, fields: dict[str, str]) -> None:
        with pytest.raises(ValidationError):
            _job(**fields)

    def _argv(self, **job: object) -> list[str]:
        (render, _), *_ = plan_recaps([_job(**job)], set(), today=date(2025, 8, 1))
        return recap_argv(render, config_path=None)

    def test_primary_job_passes_no_account_flags(self) -> None:
        argv = self._argv()
        assert "--immich-account" not in argv
        assert "--owner-id" not in argv

    def test_own_key_job_reads_as_that_account_and_keeps_its_own_pictures(self) -> None:
        argv = self._argv(account="sam")
        assert argv[argv.index("--immich-account") + 1] == "sam"
        assert argv[argv.index("--owner-id") + 1] == "self"
        assert (
            f"--memory-key={plan_recaps([_job(account='sam')], set(), today=date(2025, 8, 1))[0][0].memory_key}"
            in argv
        )

    def test_partner_job_filters_to_the_partner_on_the_primary_key(self) -> None:
        argv = self._argv(partner_user_id=PARTNER)
        assert "--immich-account" not in argv
        assert argv[argv.index("--owner-id") + 1] == PARTNER


class TestNextRunDate:
    def test_a_monthly_job_with_its_films_made_waits_for_next_month(self) -> None:
        job = _job()
        today = date(2025, 8, 10)
        assert next_run_date(job, today, set()) == today
        done = {r.memory_key for r, _ in plan_recaps([job], set(), today=today)}
        assert next_run_date(job, today, done) == date(2025, 9, 1)

    def test_a_yearly_job_runs_in_january(self) -> None:
        job = _job(preset="yearly-recap")
        assert next_run_date(job, date(2025, 8, 10), set()) == date(2026, 1, 1)
        assert next_run_date(job, date(2026, 1, 5), set()) == date(2026, 1, 5)
        done = {r.memory_key for r, _ in plan_recaps([job], set(), today=date(2026, 1, 5))}
        assert next_run_date(job, date(2026, 1, 5), done) == date(2027, 1, 1)

    def test_it_counts_only_the_jobs_own_films(self) -> None:
        mine = _job(account="sam")
        primary_done = {
            r.memory_key for r, _ in plan_recaps([_job()], set(), today=date(2025, 8, 1))
        }
        assert next_run_date(mine, date(2025, 8, 1), primary_done) == date(2025, 8, 1)


WEEKLY = {"name": "w", "preset": "weekly-recap", "album": "Recaps {period}"}
OTD = {"name": "d", "preset": "on-this-day", "min_pictures": 5}


class TestWeeklyPeriod:
    @pytest.mark.parametrize(
        ("today", "first", "last", "label"),
        [
            (date(2026, 12, 13), date(2026, 11, 30), date(2026, 12, 6), "2026-W49"),
            (date(2026, 12, 14), date(2026, 12, 7), date(2026, 12, 13), "2026-W50"),
            (date(2027, 1, 4), date(2026, 12, 28), date(2027, 1, 3), "2026-W53"),
        ],
    )
    def test_the_previous_monday_to_sunday(
        self, today: date, first: date, last: date, label: str
    ) -> None:
        period = due_period("weekly-recap", today)
        assert period is not None
        assert (period.start, period.end, period.label) == (first, last, label)
        assert period.memory_type == "weekly_recap"
        assert period.partial is False

    def test_the_zone_decides_which_week_is_due(self) -> None:
        now = datetime(2026, 12, 13, 23, 30, tzinfo=UTC)
        utc_day = local_today(now, "UTC")
        auckland_day = local_today(now, "Pacific/Auckland")
        assert (utc_day, auckland_day) == (date(2026, 12, 13), date(2026, 12, 14))
        assert due_period("weekly-recap", utc_day).start == date(2026, 11, 30)  # type: ignore[union-attr]
        assert due_period("weekly-recap", auckland_day).start == date(2026, 12, 7)  # type: ignore[union-attr]

    @pytest.mark.feature("recap.weekly-and-on-this-day")
    def test_so_far_films_this_week_up_to_today_under_another_key(self) -> None:
        full = due_period("weekly-recap", date(2026, 12, 14))
        part = due_period("weekly-recap", date(2026, 12, 13), so_far=True)
        assert part is not None
        assert (part.start, part.end, part.partial) == (date(2026, 12, 7), date(2026, 12, 13), True)
        assert full is not None
        assert (full.start, full.end) == (part.start, part.end)
        full_key = recap_memory_key(full, "landscape", "sam")
        part_key = recap_memory_key(part, "landscape", "sam")
        assert full_key != part_key
        assert part_key.endswith(":recap-sofar-landscape@sam")

    def test_so_far_is_for_weekly_jobs_only(self) -> None:
        with pytest.raises(ValueError, match="weekly"):
            due_period("monthly-recap", date(2026, 12, 13), so_far=True)

    def test_album_period_is_the_week_and_month_placeholders_are_refused(self) -> None:
        period = due_period("weekly-recap", date(2026, 12, 14))
        assert period is not None
        assert album_name("Recaps {period}", period) == "Recaps 2026-W50"
        with pytest.raises(ValidationError):
            _job(preset="weekly-recap", album="{month_name}")
        with pytest.raises(ValidationError):
            _job(preset="on-this-day", album="{month}")

    def test_the_command_films_the_dates_with_no_memory_type(self) -> None:
        [(render, _)] = plan_recaps([_job(**WEEKLY)], set(), today=date(2026, 12, 14))
        argv = recap_argv(render, config_path=None)
        assert argv[argv.index("--start") + 1 : argv.index("--end") + 2] == [
            "2026-12-07",
            "--end",
            "2026-12-13",
        ]
        assert "--memory-type" not in argv
        assert "--year" not in argv
        assert argv[argv.index("--duration") + 1] == "40"
        assert "--recap-cards" in argv

    def test_so_far_plan_skips_the_other_presets(self) -> None:
        jobs = [_job(), _job(**WEEKLY), _job(**OTD)]
        plan = plan_recaps(jobs, set(), today=date(2026, 12, 13), so_far=True)
        assert [(r.job, r.period.partial) for r, _ in plan] == [("w", True)]

    def test_next_run_is_the_next_monday_once_made(self) -> None:
        job = _job(**WEEKLY)
        today = date(2026, 12, 16)
        assert next_run_date(job, today, set()) == today
        done = {r.memory_key for r, _ in plan_recaps([job], set(), today=today)}
        assert next_run_date(job, today, done) == date(2026, 12, 21)


class TestOnThisDay:
    def test_it_films_today_and_keys_by_the_date(self) -> None:
        period = due_period("on-this-day", date(2026, 12, 13))
        assert period is not None
        assert (period.start, period.end, period.label) == (date(2026, 12, 13),) * 2 + (
            "2026-12-13",
        )
        assert recap_memory_key(period, "portrait").startswith("on_this_day:")

    def test_the_command_asks_for_the_day_and_never_for_cards(self) -> None:
        [(render, _)] = plan_recaps([_job(**OTD)], set(), today=date(2026, 12, 13))
        assert render.recap_cards is False
        assert render.min_pictures == 5
        argv = recap_argv(render, config_path=None)
        assert argv[argv.index("--memory-type") + 1 : argv.index("--day") + 2] == [
            "on_this_day",
            "--day",
            "2026-12-13",
        ]
        assert "--recap-cards" not in argv
        assert "--recap-card-kinds" not in argv
        assert argv[argv.index("--duration") + 1] == "40"

    def test_next_run_is_tomorrow_once_made(self) -> None:
        job = _job(**OTD)
        today = date(2026, 12, 13)
        assert next_run_date(job, today, set()) == today
        done = {r.memory_key for r, _ in plan_recaps([job], set(), today=today)}
        assert next_run_date(job, today, done) == date(2026, 12, 14)

    def test_anniversaries_are_the_same_date_in_earlier_years_newest_first(self) -> None:
        days = anniversary_days(date(2026, 12, 13), years_back=3)
        assert days == [date(2025, 12, 13), date(2024, 12, 13), date(2023, 12, 13)]

    def test_29_february_only_meets_leap_years_and_28_february_never_does(self) -> None:
        leap = anniversary_days(date(2028, 2, 29), years_back=8)
        assert leap == [date(2024, 2, 29), date(2020, 2, 29)]
        for day in anniversary_days(date(2027, 2, 28), years_back=8):
            assert (day.month, day.day) == (2, 28)

    def test_min_pictures_is_at_least_one_and_defaults_to_thirty(self) -> None:
        assert _job(**OTD | {"min_pictures": 1}).min_pictures == 1
        assert _job(preset="on-this-day").min_pictures == 30
        with pytest.raises(ValidationError):
            _job(preset="on-this-day", min_pictures=0)


class TestOnThisDayGate:
    def _run(self, config: Config, counts: dict[int, int], **kw: object):
        runner = _runner(config, preset="on-this-day", min_pictures=5)
        child = _Child(runner)
        asked: list[tuple[str, date]] = []

        def count(render, day: date) -> int:
            asked.append((render.orientation, day))
            return counts.get(day.year, 0)

        outcomes = run_recap_jobs(
            config,
            db=runner.db,
            execute=child,
            today=date(2026, 12, 13),
            count_day=count,
            **kw,  # type: ignore[arg-type]
        )
        return outcomes, child, asked

    @pytest.mark.feature("recap.weekly-and-on-this-day")
    def test_below_the_threshold_nothing_is_filmed(self, config: Config) -> None:
        outcomes, child, _ = self._run(config, {2020: 4})
        assert {o.status for o in outcomes} == {RecapStatus.SKIPPED}
        assert outcomes[0].reason == "no earlier year has 5 pictures on this day"
        assert child.calls == []

    @pytest.mark.feature("recap.weekly-and-on-this-day")
    def test_at_the_threshold_it_films_and_counts_once_per_job(self, config: Config) -> None:
        outcomes, child, asked = self._run(config, {2024: 5})
        assert _statuses(outcomes) == [("landscape", "done"), ("portrait", "done")]
        assert len(child.calls) == 2
        # Every anniversary day once, shared by both orientations.
        assert {o for o, _ in asked} == {"landscape"}
        assert [d for _, d in asked] == anniversary_days(date(2026, 12, 13))

    def test_one_year_with_pictures_films_that_day_on_its_own(self, config: Config) -> None:
        _, child, _ = self._run(config, {2019: 7})
        assert len(child.calls) == 2
        for argv in child.calls:
            assert "--memory-type" not in argv
            assert argv[argv.index("--start") + 1] == "2019-12-13"
            assert argv[argv.index("--end") + 1] == "2019-12-13"
            assert argv[argv.index("--title") + 1] == "On this day"
            assert argv[argv.index("--subtitle") + 1] == "13 December 2019"

    def test_two_years_with_pictures_keep_the_on_this_day_memory(self, config: Config) -> None:
        _, child, _ = self._run(config, {2019: 7, 2021: 2})
        for argv in child.calls:
            assert argv[argv.index("--memory-type") + 1] == "on_this_day"
            assert argv[argv.index("--day") + 1] == "2026-12-13"
            assert "--start" not in argv

    def test_a_film_already_made_is_not_counted_again(self, config: Config) -> None:
        outcomes, child, _ = self._run(config, {2024: 9})
        runner = AutoRunner(config)
        calls: list[date] = []
        again = run_recap_jobs(
            config,
            db=runner.db,
            execute=_Child(runner),
            today=date(2026, 12, 13),
            count_day=lambda _r, d: calls.append(d) or 0,
        )
        assert {o.status.value for o in outcomes} == {"done"}
        assert {o.status.value for o in again} == {"skipped-already-made"}
        assert calls == []

    def test_a_counter_that_raises_fails_the_film_without_the_message(self, config: Config) -> None:
        runner = _runner(config, preset="on-this-day")

        def broken(render, day: date) -> int:
            raise RuntimeError("secret-token-123")

        outcomes = run_recap_jobs(
            config, db=runner.db, execute=_Child(runner), today=date(2026, 12, 13), count_day=broken
        )
        assert {o.status for o in outcomes} == {RecapStatus.FAILED}
        assert outcomes[0].reason == "could not count pictures: RuntimeError"

    def test_so_far_runs_skip_the_other_presets(self, config: Config) -> None:
        runner = _runner(config, preset="on-this-day")
        outcomes = run_recap_jobs(
            config, db=runner.db, execute=_Child(runner), today=date(2026, 12, 13), so_far=True
        )
        assert outcomes == []


class TestSoFarCommand:
    def _invoke(self, config: Config, *args: str):
        from click.testing import CliRunner

        from immich_memories.cli.auto_cmd import recap_cmd

        obj = {"config": config, "config_path": None}
        return CliRunner().invoke(recap_cmd, list(args), obj=obj)

    def test_so_far_needs_a_weekly_job_by_name(self, config: Config) -> None:
        config.automation.recap_jobs = [_job(), _job(**WEEKLY)]
        for args in (["--so-far"], ["--so-far", "--job", "m"]):
            result = self._invoke(config, *args)
            assert result.exit_code == 2
            assert "weekly-recap" in result.output

    @pytest.mark.feature("recap.weekly-and-on-this-day")
    def test_so_far_films_the_week_up_to_the_day(self, config: Config) -> None:
        config.automation.recap_jobs = [_job(**WEEKLY)]
        result = self._invoke(
            config, "--so-far", "--job", "w", "--as-of", "2026-12-13", "--dry-run"
        )
        assert result.exit_code == 0
        assert "w  2026-W50  landscape  Recaps 2026-W50  dry-run" in result.output


def test_a_child_that_makes_no_film_is_reported_as_nothing_to_film(config: Config) -> None:
    """generate exits 0 when nothing is worth a film; no film is recorded, so none is 'done'."""
    runner = _runner(config)

    def empty_child(cmd: list[str]) -> ProcessResult:
        return ProcessResult(returncode=0, stdout="", stderr="")

    outcomes = run_recap_jobs(config, db=runner.db, execute=empty_child, today=date(2025, 8, 1))
    assert _statuses(outcomes) == [
        ("landscape", "skipped-nothing-to-film"),
        ("portrait", "skipped-nothing-to-film"),
    ]
