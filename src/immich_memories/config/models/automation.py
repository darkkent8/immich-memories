"""Configuration models for running unattended.

Which memories get detected without being asked for, and what happens to the
finished video: uploaded back to Immich, and reported on.
"""

from __future__ import annotations

import re
import string
from datetime import date
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field, field_validator, model_validator

from immich_memories.config.models.resources import PRIMARY_ACCOUNT, is_account_name

RECAP_ALBUM_FIELDS = frozenset({"year", "month", "month_name", "period"})
_YEARLY_ONLY_FIELDS = frozenset({"year", "period"})
_UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")


class RecapJobConfig(BaseModel):
    """One scheduled recap: last month or last year, as a film per orientation."""

    name: str = Field(
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]*$",
        description="Unique name of the job (letters, digits, dash, underscore, dot)",
    )
    preset: Literal["monthly-recap", "yearly-recap", "weekly-recap", "on-this-day"] = Field(
        description=(
            "monthly-recap films the previous month; yearly-recap the previous year (in January); "
            "weekly-recap the previous Monday to Sunday; on-this-day today's date in earlier years"
        )
    )
    enabled: bool = Field(default=True, description="Skip the job entirely when false")
    orientations: list[Literal["landscape", "portrait"]] = Field(
        default=["landscape"],
        description="One film per orientation, each rendered once per period",
    )
    recap_cards: bool = Field(
        default=True, description="Add the animated stats cards after the title"
    )
    recap_card_kinds: list[Literal["totals", "people", "places", "streak", "busiest"]] | None = (
        Field(
            default=None,
            description=(
                "Which stats cards to add (totals, people, places, streak, busiest); "
                "unset or empty means all of them"
            ),
        )
    )
    album: str = Field(
        default="Recaps {year}",
        description=(
            "Immich album the films go into. Placeholders: {year}, {month} (07), "
            "{month_name} (July), {period} (2025-07, or 2025 for a yearly recap)"
        ),
    )
    upload: bool = Field(default=True, description="Upload each film to Immich into the album")
    timezone: str | None = Field(
        default=None,
        description="IANA timezone (Europe/London) that decides what today is; unset uses the host's",
    )
    duration: int | None = Field(
        default=None, ge=1, description="Target film length in seconds (generate --duration)"
    )
    music: str | None = Field(
        default=None, description="Music passed to generate --music (a file path, or 'auto')"
    )

    beat_sync: bool | None = Field(
        default=None,
        description="Cut the film to the beat of its music; unset uses the config's audio.beat_sync",
    )

    min_pictures: int = Field(
        default=30,
        ge=1,
        description=(
            "on-this-day only: a film is made when an earlier year has at least this many "
            "pictures on today's date"
        ),
    )

    account: str = Field(
        default=PRIMARY_ACCOUNT,
        description=(
            "Whose library the film is made from: 'primary', or a key of immich.accounts "
            "(read with that account's key and uploaded to that account's own album)"
        ),
    )
    partner_user_id: str | None = Field(
        default=None,
        description=(
            "Immich user id of a partner who shares their library with the account: the film "
            "is made from that person's pictures only, uploaded to the account's album, and "
            "the album is shared with them"
        ),
    )

    @property
    def route(self) -> Literal["primary", "own_key", "partner"]:
        """How the film is made: a partner's shared library, another account's key, or the primary's."""
        if self.partner_user_id is not None:
            return "partner"
        return "primary" if self.account == PRIMARY_ACCOUNT else "own_key"

    @field_validator("account")
    @classmethod
    def _check_account(cls, value: str) -> str:
        if value != PRIMARY_ACCOUNT and not is_account_name(value):
            raise ValueError("account must be 'primary' or the name of an immich.accounts entry")
        return value

    @field_validator("partner_user_id")
    @classmethod
    def _check_partner(cls, value: str | None) -> str | None:
        if value is not None and _UUID.fullmatch(value) is None:
            raise ValueError("partner_user_id must be an Immich user id (a UUID)")
        return value.lower() if value else value

    @field_validator("orientations")
    @classmethod
    def _check_orientations(cls, value: list[str]) -> list[str]:
        if not value:
            raise ValueError("orientations needs at least one of landscape, portrait")
        return list(dict.fromkeys(value))

    @field_validator("timezone")
    @classmethod
    def _check_timezone(cls, value: str | None) -> str | None:
        if value is None:
            return None
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError, OSError) as exc:
            raise ValueError("timezone must be an IANA name like 'Europe/London'") from exc
        return value

    @model_validator(mode="after")
    def _check_album(self) -> RecapJobConfig:
        try:
            fields = {f for _, f, _, _ in string.Formatter().parse(self.album) if f}
        except ValueError as exc:
            raise ValueError(f"album template is not valid: {exc}") from exc
        unknown = fields - RECAP_ALBUM_FIELDS
        if unknown:
            raise ValueError(f"album has unknown placeholders: {', '.join(sorted(unknown))}")
        if self.preset != "monthly-recap" and fields - _YEARLY_ONLY_FIELDS:
            raise ValueError(f"a {self.preset} album can use {{year}} and {{period}} only")
        probe = self.album.format(year="2025", month="01", month_name="January", period="2025")
        if not probe.strip():
            raise ValueError("album must not be empty")
        return self


class TripsConfig(BaseModel):
    """Trip detection configuration: homebase location and clustering thresholds."""

    homebase_latitude: float = Field(default=0.0, description="Home latitude (required for trips)")
    homebase_longitude: float = Field(
        default=0.0, description="Home longitude (required for trips)"
    )
    min_distance_km: float = Field(default=50, ge=1, description="Min km from home to count")
    min_duration_days: int = Field(default=2, ge=1, description="Min days to qualify as a trip")
    max_gap_days: int = Field(
        default=2, ge=1, description="Max calendar-day gap before splitting trips"
    )

    @property
    def hemisphere(self) -> str | None:
        """ "north" or "south" from the home base's latitude; None while it is unset (0,0)."""
        if self.homebase_latitude == self.homebase_longitude == 0.0:
            return None
        return "south" if self.homebase_latitude < 0 else "north"

    def validate_homebase(self) -> None:
        """Raise if homebase is still at Null Island (0,0)."""
        if self.homebase_latitude == self.homebase_longitude == 0.0:
            msg = (
                "Set your home coordinates in config "
                "(trips.homebase_latitude / trips.homebase_longitude)"
            )
            raise ValueError(msg)


class AutomationConfig(BaseModel):
    """Smart automation settings for candidate detection and auto-generation."""

    enabled: bool = Field(
        default=False,
        description="Run the daily auto-run decision inside the UI/Docker process",
    )
    daily_at: str = Field(
        default="09:00",
        description="Local wall-clock time (HH:MM) for the in-process daily run",
    )
    cooldown_hours: int = Field(default=24, ge=1, le=168)
    max_delivery_attempts: int = Field(
        default=5,
        ge=1,
        le=50,
        description="Give up on an Immich upload after this many failed attempts",
    )
    upload_to_immich: bool = Field(default=False)
    album_name: str | None = Field(default=None)
    detect_monthly: bool = Field(default=True)
    detect_yearly: bool = Field(default=True)
    detect_trips: bool = Field(default=True)
    detect_person_spotlight: bool = Field(default=True)
    detect_activity_burst: bool = Field(default=True)
    burst_threshold: float = Field(default=2.0, ge=1.0, le=10.0)
    special_days_per_year: int = Field(
        default=6,
        ge=1,
        le=100,
        description=(
            "How many days a year discover-days keeps without a model, strongest first. "
            "A model reading names every occasion it finds"
        ),
    )
    accounts: list[str] = Field(
        default_factory=list,
        description=(
            "Extra Immich accounts (immich.accounts) automation reads alongside the "
            "primary, exactly as generate --accounts does. Empty reads the primary "
            "account alone, as before this setting existed."
        ),
    )
    detect_groups: bool = Field(
        default=True,
        description="Propose a memory for each saved people group (people group add) with content",
    )

    detect_seasons: bool = Field(
        default=True, description="Propose the season that just ended (needs the home base)"
    )
    detect_holidays: bool = Field(
        default=True,
        description="Propose a holiday film when your pictures show the day stands out, across every year",
    )
    detect_albums: bool = Field(
        default=True, description="Propose a film for a new Immich album, or one that has grown"
    )
    detect_person_monthly: bool = Field(
        default=True,
        description="Propose last month's film of each person close to you, from your people list",
    )
    backfill_months: bool = Field(
        default=True,
        description="Fill quiet nights with the months of this year and last that never got a film",
    )
    extra_holidays: list[str] = Field(
        default_factory=list,
        description='Days of your own to film as holidays, each written "MM-DD: name"',
    )
    include_shared_albums: bool = Field(
        default=False, description="Also propose albums other people shared with you"
    )

    recap_jobs: list[RecapJobConfig] = Field(
        default_factory=list,
        description=(
            "Scheduled recap films: each job films the previous month or year on the daily "
            "automation run, once per period and orientation"
        ),
    )

    @field_validator("recap_jobs")
    @classmethod
    def _check_recap_job_names(cls, value: list[RecapJobConfig]) -> list[RecapJobConfig]:
        names = [job.name for job in value]
        if len(set(names)) != len(names):
            raise ValueError("recap_jobs names must be unique")
        return value

    @field_validator("extra_holidays")
    @classmethod
    def _check_extra_holidays(cls, value: list[str]) -> list[str]:
        for entry in value:
            match = re.fullmatch(r"(\d{2})-(\d{2}):\s*(\S.*)", entry.strip())
            if not match:
                raise ValueError(
                    f'extra_holidays entries look like "12-06: Saint Nicholas": {entry!r}'
                )
            try:
                date(2000, int(match[1]), int(match[2]))
            except ValueError as exc:
                raise ValueError(f"extra_holidays has no such day: {entry!r}") from exc
        return [entry.strip() for entry in value]

    @field_validator("daily_at")
    @classmethod
    def _normalize_daily_at(cls, value: str) -> str:
        match = re.fullmatch(r"(\d{1,2}):(\d{2})", value.strip())
        if not match or int(match[1]) > 23 or int(match[2]) > 59:
            raise ValueError("daily_at must be a 24h wall-clock time like '09:00'")
        return f"{int(match[1]):02d}:{match[2]}"


class NotificationConfig(BaseModel):
    """Apprise notification settings for job completion alerts."""

    enabled: bool = Field(default=False)
    urls: list[str] = Field(default_factory=list, description="Apprise notification URLs")
    on_success: bool = Field(default=True)
    on_failure: bool = Field(default=True)
    attach_thumbnail: bool = Field(
        default=False,
        description="Attach a generated video thumbnail to successful notifications",
    )
    cooldown_hours: int = Field(
        default=24,
        ge=1,
        le=168,
        description="Suppress normal delivery attempts after a notification failure",
    )


class UploadConfig(BaseModel):
    """Upload generated videos back to Immich."""

    enabled: bool = Field(default=False, description="Upload generated video to Immich")
    album_name: str | None = Field(
        default=None, description="Album name (created if missing, reused if exists)"
    )
    film_tags: bool = Field(
        default=False,
        description="Tag each uploaded film with its memory type, years and stories",
    )

    def wanted(self, flag: bool | None) -> bool:
        """Whether this run uploads: `--upload-to-immich`/`--no-upload-to-immich` win, else `enabled`."""
        return self.enabled if flag is None else flag
