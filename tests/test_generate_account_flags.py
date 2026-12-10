"""`generate --immich-account` and `--owner-id`: a recap read and delivered as another person."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from click.testing import CliRunner

from immich_memories.api.immich import ImmichClient
from immich_memories.cli import main
from immich_memories.cli.run_people import run_client, run_immich
from immich_memories.config.loader import Config
from immich_memories.config.models.resources import ImmichConfig

PARTNER = "0b6d3f0e-3c1a-4c53-9a53-5f1f4a6f2a11"


def _config() -> Config:
    return Config(
        immich={
            "url": "https://immich.test",
            "api_key": "primary-key",
            "public_url": "https://photos.test",
            "native_sharing": True,
            "accounts": {
                "sam": {"url": "https://immich.test", "api_key": "sam-key"},
                "elsewhere": {"url": "https://other.test", "api_key": "else-key"},
            },
        }
    )


def _generate(*flags: str) -> tuple[list[tuple[ImmichConfig, str | None]], object]:
    """Run `generate` up to the Immich connection and return what it was asked to open."""
    seen: list[tuple[ImmichConfig, str | None]] = []

    def stop(immich: ImmichConfig, accounts: object, owner_id: str | None = None):
        seen.append((immich, owner_id))
        raise SystemExit(0)

    # WHY: run the real CLI up to the Immich connection, sealed from the owner's files.
    with (
        # WHY: avoid creating configuration files in the owner's home.
        patch("immich_memories.cli.init_config_dir"),
        # WHY: the run reads this config, not one from disk.
        patch("immich_memories.cli.get_config", return_value=_config()),
        # WHY: the Immich connection is the boundary; stop there and capture what it receives.
        patch("immich_memories.cli.generate.run_client", stop),
    ):
        result = CliRunner().invoke(main, ["generate", "--year", "2025", *flags])
    return seen, result


def test_the_account_flag_stands_in_for_the_primary_connection():
    seen, result = _generate("--immich-account", "sam", "--owner-id", "self")
    assert result.exit_code == 0, result.output
    ((immich, owner),) = seen
    assert (immich.url, immich.api_key, owner) == ("https://immich.test", "sam-key", "self")
    assert immich.accounts == {}
    assert immich.native_sharing is False


def test_a_partner_run_stays_on_the_primary_key_and_filters_by_owner():
    seen, result = _generate("--owner-id", PARTNER)
    assert result.exit_code == 0, result.output
    ((immich, owner),) = seen
    assert (immich.api_key, owner) == ("primary-key", PARTNER)


def test_an_unknown_account_is_a_usage_error_that_does_not_print_keys():
    _, result = _generate("--immich-account", "nobody")
    assert result.exit_code == 2
    assert "--immich-account" in result.output
    assert "primary-key" not in result.output
    assert "sam-key" not in result.output


def test_the_flags_are_hidden_from_help():
    result = CliRunner().invoke(main, ["generate", "--help"])
    assert "--immich-account" not in result.output
    assert "--owner-id" not in result.output


def test_links_keep_the_public_url_only_on_the_same_server():
    immich = _config().immich
    assert run_immich(immich, "sam").public_url == "https://photos.test"
    assert run_immich(immich, "elsewhere").public_url == ""
    assert run_immich(immich, None) is immich
    assert run_immich(immich, "primary") is immich


def test_self_means_the_keys_own_user_and_filters_search_to_it():
    immich = ImmichConfig(url="https://immich.test", api_key="sam-key")
    opened: list[ImmichClient] = []

    async def me(self: ImmichClient):
        from types import SimpleNamespace

        return SimpleNamespace(id="sam-id")

    # WHY: Immich's /users/me and the read-permission probe are the HTTP boundary.
    with (
        patch.object(ImmichClient, "get_current_user", me),
        patch.object(ImmichClient, "require_read_permissions", _noop),
        run_client(immich, (), owner_id="self") as client,
    ):
        opened.append(client._async_client)
    assert opened[0].search._owner_id == "sam-id"
    assert opened[0].owner_id == "sam-id"


def test_an_owner_filter_cannot_combine_with_household_accounts():
    from click import UsageError

    with pytest.raises(UsageError):
        run_client(_config().immich, ("sam",), owner_id=PARTNER)


async def _noop(self: ImmichClient) -> None:
    return None


def _finished_run(config: Config, tmp_path, account: str | None) -> str:
    from immich_memories.db import open_store
    from immich_memories.operations.run_index import record_run_attempt
    from immich_memories.processing.render_inputs import write_cut_titles

    attempt = tmp_path / "attempt"
    attempt.mkdir()
    params = {"immich_account": account} if account else {}
    write_cut_titles(attempt, title=None, subtitle=None, source="llm", preset_params=params)
    record_run_attempt("run-1", attempt, tmp_path / "film.mp4", store=open_store(config))
    return "run-1"


def test_a_later_upload_goes_back_to_the_account_the_film_was_made_for(tmp_path):
    from immich_memories.operations.run_account import config_for_run

    config = _config()
    config.cache.database = str(tmp_path / "store.db")
    run_id = _finished_run(config, tmp_path, "sam")
    assert config_for_run(config, run_id).immich.api_key == "sam-key"


def test_a_run_for_a_removed_account_is_refused_instead_of_going_to_the_primary(tmp_path):
    from immich_memories.operations.run_account import RunAccountUnavailable, config_for_run

    config = _config()
    config.cache.database = str(tmp_path / "store.db")
    run_id = _finished_run(config, tmp_path, "gone")
    with pytest.raises(RunAccountUnavailable):
        config_for_run(config, run_id)


def test_a_primary_run_keeps_the_config_as_it_is(tmp_path):
    from immich_memories.operations.run_account import config_for_run

    config = _config()
    config.cache.database = str(tmp_path / "store.db")
    run_id = _finished_run(config, tmp_path, None)
    assert config_for_run(config, run_id) is config
