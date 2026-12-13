"""`generate --recap-cards`: off by default, and the cards land right after the opening title."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from click.testing import CliRunner

from immich_memories.cli.generate_options import run_options
from immich_memories.config import Config
from immich_memories.generate import GenerationParams
from immich_memories.generate_settings import build_title_settings
from immich_memories.processing.assembly_config import (
    AssemblyClip,
    AssemblySettings,
    TitleScreenSettings,
    standalone_assembly_encoding_plan,
)
from immich_memories.processing.title_inserter import TitleInserter
from immich_memories.recap.cards import CardRow, RecapCard, RecapCardDeck
from immich_memories.recap.stats import RecapPeriod


def _params(tmp_path, **kwargs) -> GenerationParams:
    return GenerationParams(
        clips=[],
        output_path=tmp_path / "film.mp4",
        config=Config(),
        date_start=date(2025, 7, 1),
        date_end=date(2025, 7, 31),
        **kwargs,
    )


def test_cards_are_off_by_default():
    assert TitleScreenSettings().recap_cards is None
    assert (
        GenerationParams(clips=[], output_path=Path("f.mp4"), config=Config()).recap_cards is False
    )


def test_the_flag_exists_and_defaults_off():
    import click

    @click.command()
    @run_options
    def probe(**options):
        click.echo(str(options["recap_cards"]))

    assert CliRunner().invoke(probe, []).output.strip() == "False"
    assert CliRunner().invoke(probe, ["--recap-cards"]).output.strip() == "True"


def test_beat_sync_flag_is_unset_by_default_and_overrides_the_config():
    import click

    from immich_memories.cli.generate import _apply_run_overrides

    @click.command()
    @run_options
    def probe(**options):
        click.echo(str(options["beat_sync"]))

    assert CliRunner().invoke(probe, []).output.strip() == "None"
    assert CliRunner().invoke(probe, ["--beat-sync"]).output.strip() == "True"
    assert CliRunner().invoke(probe, ["--no-beat-sync"]).output.strip() == "False"

    config = Config()
    default = config.audio.beat_sync
    _apply_run_overrides(config, None, None, None, None)
    assert config.audio.beat_sync is default
    _apply_run_overrides(config, None, None, None, not default)
    assert config.audio.beat_sync is (not default)


def test_without_the_flag_the_library_is_not_read(tmp_path, monkeypatch):
    loader = MagicMock()
    # WHY: the Immich read the cards would make; it must not happen without the flag.
    monkeypatch.setattr("immich_memories.recap.cards.load_recap_deck", loader)

    settings = build_title_settings(_params(tmp_path, client=MagicMock()), Config(), [])

    assert settings is not None
    assert settings.recap_cards is None
    loader.assert_not_called()


def test_with_the_flag_a_calendar_month_loads_its_deck(tmp_path, monkeypatch):
    deck = RecapCardDeck()
    loader = MagicMock(return_value=deck)
    # WHY: the Immich read; the period maths and the wiring are what this test runs.
    monkeypatch.setattr("immich_memories.recap.cards.load_recap_deck", loader)
    client = MagicMock()

    settings = build_title_settings(
        _params(tmp_path, client=client, recap_cards=True), Config(), []
    )

    assert settings is not None
    assert settings.recap_cards is deck
    loader.assert_called_once_with(client, RecapPeriod(2025, 7), kinds=None)


def test_with_the_flag_an_odd_range_skips_the_cards_with_a_warning(tmp_path, monkeypatch, caplog):
    loader = MagicMock()
    # WHY: the Immich read; an odd range must never reach it.
    monkeypatch.setattr("immich_memories.recap.cards.load_recap_deck", loader)
    params = _params(tmp_path, client=MagicMock(), recap_cards=True)
    params.date_end = date(2025, 8, 15)

    settings = build_title_settings(params, Config(), [])

    assert settings is not None
    assert settings.recap_cards is None
    loader.assert_not_called()
    assert "Recap cards skipped" in caplog.text


def _content(name: str) -> AssemblyClip:
    return AssemblyClip(path=Path(f"/{name}.mp4"), asset_id=name, duration=5.0, date="2025-07-02")


def test_cards_follow_the_opening_title_and_come_before_the_content(tmp_path, monkeypatch):
    card = RecapCard("totals", "July 2025 in pictures", (CardRow("photos", 3),))
    settings = AssemblySettings(
        encoding_plan=standalone_assembly_encoding_plan(),
        title_screens=TitleScreenSettings(
            title_background="gradient",
            show_ending_screen=False,
            divider_mode="none",
            show_month_dividers=False,
            recap_cards=RecapCardDeck(cards=[card, card]),
        ),
    )
    generator = MagicMock()
    generator.generate_title_screen.return_value = SimpleNamespace(
        path=Path("/cards/title.mp4"), duration=3.5
    )
    # WHY: the title generator and the card encoder run FFmpeg; the inserter is under test.
    monkeypatch.setattr("immich_memories.titles.TitleScreenGenerator", lambda **_kw: generator)
    monkeypatch.setattr(
        "immich_memories.recap.cards_render.render_recap_cards",
        lambda deck, _generator: [
            SimpleNamespace(path=Path(f"/cards/{i}.mp4"), duration=3.0, screen_type="totals")
            for i, _ in enumerate(deck.cards)
        ],
    )
    inserter = TitleInserter(settings, MagicMock())
    monkeypatch.setattr(inserter, "_resolve_assembly_params", lambda _c: (320, 180, 30, "sdr"))
    seen: list[AssemblyClip] = []

    def assemble(final, output_path, _progress):
        seen.extend(final)
        return output_path

    inserter.assemble_with_titles([_content("a"), _content("b")], tmp_path / "o.mp4", assemble)

    assert [c.asset_id for c in seen[:4]] == [
        "title_screen",
        "recap_card_totals",
        "recap_card_totals",
        "a",
    ]
    assert all(c.is_title_screen for c in seen[1:3])


def test_recap_cards_go_on_top_of_the_film_like_map_time() -> None:
    from pathlib import Path

    from immich_memories.processing.assembly_config import AssemblyClip, TitleScreenSettings
    from immich_memories.processing.film_timeline import measure_film_timeline

    def clip(asset_id: str, seconds: float, *, title: bool = False) -> AssemblyClip:
        return AssemblyClip(
            path=Path(f"/{asset_id}.mp4"),
            duration=seconds,
            date=None,
            asset_id=asset_id,
            is_title_screen=title,
        )

    timeline = measure_film_timeline(
        [
            clip("title_screen", 3.5, title=True),
            clip("recap_card_totals", 3.0, title=True),
            clip("recap_card_people", 3.0, title=True),
            clip("a1", 10.0),
            clip("ending_screen", 4.0, title=True),
        ],
        TitleScreenSettings(),
    )

    assert (timeline.content_seconds, timeline.title_seconds) == (10.0, 7.5)
    assert timeline.recap_card_seconds == 6.0
    assert timeline.seconds_on_top == 6.0
    assert timeline.as_dict()["recap_card_seconds"] == 6.0
    assert "6.0s recap cards" in timeline.describe()


def test_a_film_without_cards_keeps_its_run_record_shape() -> None:
    from immich_memories.processing.film_timeline import FilmTimeline

    assert "recap_card_seconds" not in FilmTimeline(10.0, 7.5, 0.0).as_dict()


def test_a_render_longer_by_its_cards_is_on_budget(tmp_path) -> None:
    from immich_memories.config.loader import Config
    from immich_memories.generate import GenerationParams
    from immich_memories.generate_timeline import validate_final_duration
    from immich_memories.processing.film_timeline import FilmTimeline

    params = GenerationParams(
        clips=[], output_path=tmp_path / "film.mp4", config=Config(), target_duration_seconds=60.0
    )
    on_top = FilmTimeline(53.5, 10.5, 0.0, 15.0).seconds_on_top

    assert validate_final_duration(params, 73.0, on_top) is None
