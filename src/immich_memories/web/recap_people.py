"""Whose libraries recaps can be made from, and the Immich accounts a person's key is kept in.

The stored `immich.accounts` row is read and rewritten here as it is in the database, never
from the loaded config: the loaded one also holds keys the environment or config.yaml set, and
saving that map would copy them into the database. A key is never in an answer: only whether
one exists and which layer it comes from.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request

from immich_memories.config.loader import Config
from immich_memories.config.models.resources import PRIMARY_ACCOUNT, is_account_name
from immich_memories.config.sources import SettingSource, describe_settings
from immich_memories.settings_edit import SettingRefused, same_server, save_settings
from immich_memories.settings_store import SECRET_KEY_ENV, read_settings, secret_key_from_env
from immich_memories.web.connection import MOVED_WITHOUT_KEY
from immich_memories.web.dependencies import config_file, current_config
from immich_memories.web.recap_probe import OpenerDep, partners_of, probe_immich, refuse_cross_site
from immich_memories.web.recap_schemas import (
    AccountEntry,
    AccountsStore,
    AccountTestEntry,
    AccountTestResult,
    KeySource,
    RecapPerson,
    Route,
)

router = APIRouter(prefix="/api/v1/recaps", tags=["recaps"])

ACCOUNTS_KEY = "immich.accounts"
PARTNER_PREFIX = "partner:"

ConfigDep = Annotated[Config, Depends(current_config)]
PathDep = Annotated[Path, Depends(config_file)]


def _env_name(name: str, field: str) -> str:
    return f"IMMICH_MEMORIES_IMMICH__ACCOUNTS__{name.upper()}__{field}"


def _env_hint(name: str) -> str:
    return (
        f"Set {_env_name(name, 'URL')} and {_env_name(name, 'API_KEY')} in the environment "
        "of the server instead."
    )


def stored_accounts(config: Config) -> dict[str, dict[str, Any]]:
    """The accounts saved in the database, keys included; never the env or file ones.

    Raises:
        SettingRefused: the saved accounts exist but this server's secret key cannot open
            them, so rewriting the map would erase them.
    """
    with read_settings(config) as store:
        if store is None:
            return {}
        if ACCOUNTS_KEY in store.unreadable_keys():
            raise SettingRefused(
                f"The saved accounts cannot be read with the current {SECRET_KEY_ENV}; "
                "restore that key before changing them."
            )
        rows = store.values().get(ACCOUNTS_KEY) or {}
    return {str(name): dict(row) for name, row in rows.items() if isinstance(row, dict)}


def _source(config: Config, path: Path, key: str) -> SettingSource | None:
    return next((e for e in describe_settings(config, path=path) if e.key == key), None)


def accounts_store_state(config: Config, path: Path) -> AccountsStore:
    """Whether the page can save accounts, and if not why: the rule PUT /accounts enforces."""
    entry = _source(config, path, ACCOUNTS_KEY)
    if entry is not None and entry.source == "env":
        return AccountsStore(writable=False, reason="set_in_env")
    if entry is not None and entry.source == "file":
        return AccountsStore(writable=False, reason="set_in_config")
    if not secret_key_from_env():
        return AccountsStore(writable=False, reason="no_secret_key")
    return AccountsStore(writable=True)


def _writable(config: Config, path: Path, name: str) -> None:
    """409 when env or config.yaml owns the accounts, 422 when no secret key can seal a key."""
    state = accounts_store_state(config, path)
    if state.reason in ("set_in_env", "set_in_config"):
        owner = "the environment" if state.reason == "set_in_env" else "config.yaml"
        raise HTTPException(409, f"The accounts are set by {owner}. {_env_hint(name)}")
    if state.reason == "no_secret_key":
        raise HTTPException(
            422,
            f"{SECRET_KEY_ENV} is not set, so an API key cannot be stored in the database. "
            f"Set it, or: {_env_hint(name)}",
        )


def _valid_name(name: str) -> str:
    if not is_account_name(name):
        raise HTTPException(
            422, "The account name is letters, digits, dash, underscore and dot, and not 'primary'"
        )
    return name


def _jobs_using(config: Config, account: str) -> list[str]:
    return [j.name for j in config.automation.recap_jobs if j.account == account]


@router.post("/accounts/test", response_model=AccountTestResult)
def test_account(
    entry: AccountTestEntry,
    request: Request,
    config: ConfigDep,
    open_client: OpenerDep,
) -> AccountTestResult:
    """Try a server and key without saving; a stored key only ever goes to its own server."""
    refuse_cross_site(request, config)
    url, typed = entry.url.strip(), entry.api_key.strip()
    known = config.immich.accounts.get(entry.name)
    key = typed
    if not typed and known is not None:
        if not same_server(url, known.url):
            raise HTTPException(422, MOVED_WITHOUT_KEY)
        key = known.api_key
    if not url or not key:
        raise HTTPException(422, "Please enter both URL and API key")
    found = probe_immich(open_client, url, key, str(config.immich.api_version))
    return AccountTestResult(
        reachable=found.reachable,
        user_name=found.user_name,
        missing_read=list(found.missing_read),
        missing_upload=list(found.missing_upload),
        error=found.error,
    )


@router.put("/accounts/{name}", status_code=204)
def save_account(name: str, entry: AccountEntry, config: ConfigDep, path: PathDep) -> None:
    """Store an account's server and key in the database (sealed with the secret key)."""
    _valid_name(name)
    _writable(config, path, name)
    url, typed = entry.url.strip(), entry.api_key.strip()
    try:
        rows = stored_accounts(config)
        old = rows.get(name, {})
        key = typed
        if not typed and old.get("api_key"):
            if not same_server(url, str(old.get("url", ""))):
                raise HTTPException(422, MOVED_WITHOUT_KEY)
            key = str(old["api_key"])
        if not url or not key:
            raise HTTPException(422, "Please enter both URL and API key")
        save_settings({ACCOUNTS_KEY: rows | {name: old | {"url": url, "api_key": key}}}, path=path)
    except SettingRefused as refused:
        raise HTTPException(422, str(refused)) from refused


@router.delete("/accounts/{name}", status_code=204)
def delete_account(name: str, config: ConfigDep, path: PathDep) -> None:
    """Forget a stored account; refused while a recap job still films from it."""
    _valid_name(name)
    if name not in config.immich.accounts:
        raise HTTPException(404, "There is no such account.")
    if used := _jobs_using(config, name):
        raise HTTPException(409, f"The recap job {', '.join(used)} still uses this account.")
    _writable(config, path, name)
    try:
        rows = stored_accounts(config)
        if name not in rows:
            raise HTTPException(
                409, f"This account is not stored in the database. {_env_hint(name)}"
            )
        rows.pop(name)
        save_settings({ACCOUNTS_KEY: rows}, path=path)
    except SettingRefused as refused:
        raise HTTPException(422, str(refused)) from refused


def _key_source(config: Config, path: Path, account: str) -> KeySource | None:
    """Which layer supplies an account's key; None when it has none."""
    if account == PRIMARY_ACCOUNT:
        entry = _source(config, path, "immich.api_key")
        if not config.immich.api_key:
            return None
        return _LAYERS.get(entry.source if entry else "", "config")
    if account not in config.immich.accounts or not config.immich.accounts[account].api_key:
        return None
    entry = _source(config, path, ACCOUNTS_KEY)
    if os.environ.get(_env_name(account, "API_KEY")) or (entry and entry.source == "env"):
        return "env"
    if entry and entry.source == "file":
        return "config"
    try:
        return "store" if stored_accounts(config).get(account, {}).get("api_key") else "config"
    except SettingRefused:
        return "config"


_LAYERS: dict[str, KeySource] = {"env": "env", "file": "config", "database": "store"}


@router.get("/people", response_model=list[RecapPerson])
def read_people(config: ConfigDep, path: PathDep, open_client: OpenerDep) -> list[RecapPerson]:
    """The primary, each extra account and each partner a job films, with where their key is."""
    jobs = config.automation.recap_jobs
    partner_jobs = {j.partner_user_id: j for j in jobs if j.partner_user_id}
    names = {p.user_id: p.name for p in partners_of(config, open_client)} if partner_jobs else {}

    def person(ident: str, label: str, route: Route, account: str, used: list[str]) -> RecapPerson:
        source = _key_source(config, path, account)
        return RecapPerson(
            id=ident, label=label, route=route, has_key=source is not None, key_source=source,
            jobs=used,
        )  # fmt: skip

    def named(account: str, route: str) -> list[str]:
        return [j.name for j in jobs if j.route == route and j.account == account]

    people = [
        person(
            "primary", "Primary account", "primary", PRIMARY_ACCOUNT, named("primary", "primary")
        )
    ]
    people += [
        person(name, name, "own_key", name, named(name, "own_key"))
        for name in sorted(config.immich.accounts)
    ]
    for partner, job in sorted(partner_jobs.items()):
        label = names.get(partner) or f"Partner {partner[:8]}"
        used = [j.name for j in jobs if j.partner_user_id == partner]
        people.append(person(PARTNER_PREFIX + partner, label, "partner", job.account, used))
    return people
