"""Which Immich account a finished run was made for, so a later upload goes back to it."""

from __future__ import annotations

from immich_memories.config.loader import Config
from immich_memories.config.models.resources import PRIMARY_ACCOUNT
from immich_memories.db import open_store
from immich_memories.operations.run_index import attempt_dir_for_run
from immich_memories.processing.render_inputs import read_cut_titles


def run_account(config: Config, run_id: str) -> str:
    """The account `generate --immich-account` made the run for; the primary when none."""
    attempt = attempt_dir_for_run(run_id, store=open_store(config))
    titles = read_cut_titles(attempt) if attempt else None
    name = titles.preset_params.get("immich_account") if titles else None
    return name if isinstance(name, str) and name else PRIMARY_ACCOUNT


class RunAccountUnavailable(LookupError):
    """The run was made for an account the config no longer holds."""


def config_for_run(config: Config, run_id: str) -> Config:
    """`config` itself, or a copy whose Immich is the run's own account.

    Raises:
        RunAccountUnavailable: the run's account is not in the config any more; sending the
            film to the primary instead would put one person's film in another's library.
    """
    name = run_account(config, run_id)
    if name == PRIMARY_ACCOUNT:
        return config
    if name not in config.immich.accounts:
        raise RunAccountUnavailable(
            "This film was made for an Immich account the config no longer has."
        )
    return config.model_copy(update={"immich": config.immich.as_account(name)})
