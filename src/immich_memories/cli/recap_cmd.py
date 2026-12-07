"""The `recap` commands: a month or a year of the library in numbers."""

from __future__ import annotations

import json
import sys
from typing import Any

import click

from immich_memories.cli._helpers import console, print_error
from immich_memories.recap.stats import DEFAULT_TOP, RecapStats


def register_recap_commands(cli_group: click.Group) -> None:
    """Register the `recap` group on the main CLI group."""

    @click.group("recap")
    def recap() -> None:
        """Google-Photos-style recaps of a month or a year."""

    @recap.command("stats")
    @click.option("--year", type=int, required=True, help="Calendar year to count")
    @click.option(
        "--month", type=click.IntRange(1, 12), default=None, help="Count only this month (1-12)"
    )
    @click.option(
        "--top",
        type=click.IntRange(1, 50),
        default=DEFAULT_TOP,
        show_default=True,
        help="How many people and places to list",
    )
    @click.option(
        "--json", "as_json", is_flag=True, help="Print the stats as JSON (schema_version 1)"
    )
    @click.pass_context
    def stats(ctx: click.Context, year: int, month: int | None, top: int, as_json: bool) -> None:
        """Count a month or a year: photos and videos, top people and places, the longest
        streak of days with pictures, the busiest month and day.

        Dates are each picture's own local date. Trashed, hidden and locked pictures and
        the films this app uploaded are not counted.
        """
        from immich_memories.api.sync_client import SyncImmichClient
        from immich_memories.recap.loader import load_recap_assets
        from immich_memories.recap.stats import RecapPeriod, compute_stats

        config = ctx.obj["config"]
        if not config.immich.url or not config.immich.api_key:
            print_error("Immich not configured. Run 'immich-memories config' first.")
            sys.exit(1)
        period = RecapPeriod(year=year, month=month)
        with SyncImmichClient(
            base_url=config.immich.url,
            api_key=config.immich.api_key,
            api_version=config.immich.api_version,
        ) as client:
            result = compute_stats(load_recap_assets(client, period), period, top=top)
        if as_json:
            click.echo(json.dumps(result.to_dict(), indent=2, ensure_ascii=False))
        else:
            _print_table(result)

    cli_group.add_command(recap)


def _print_table(result: RecapStats) -> None:
    from rich.table import Table

    data: dict[str, Any] = result.to_dict()
    period = data["period"]
    title = (
        f"{period['start'][:7]} recap" if period["kind"] == "month" else f"{period['year']} recap"
    )
    table = Table(title=title, show_header=False)
    table.add_column("Stat", style="cyan")
    table.add_column("Value")
    counts = data["counts"]
    table.add_row(
        "Pictures", f"{counts['total']} ({counts['photos']} photos, {counts['videos']} videos)"
    )
    table.add_row("Days with pictures", str(data["days_with_pictures"]))
    streak = data["longest_streak"]
    table.add_row(
        "Longest streak",
        f"{streak['days']} days, {streak['start']} to {streak['end']}" if streak else "-",
    )
    busiest_month = data["busiest_month"]
    table.add_row(
        "Busiest month",
        f"{busiest_month['month']} ({busiest_month['count']})" if busiest_month else "-",
    )
    busiest_day = data["busiest_day"]
    table.add_row(
        "Busiest day", f"{busiest_day['date']} ({busiest_day['count']})" if busiest_day else "-"
    )
    people = ", ".join(f"{p['name']} ({p['count']})" for p in data["top_people"])
    table.add_row("Top people", people or "-")
    places = ", ".join(
        f"{', '.join(x for x in (p['city'], p['country']) if x)} ({p['count']})"
        for p in data["top_places"]
    )
    table.add_row("Top places", places or "-")
    console.print(table)
