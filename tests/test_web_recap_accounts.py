"""The wizard's people and accounts: keys are stored sealed, tested safely, and never sent back."""

from __future__ import annotations

import json

import pytest

from immich_memories.config import get_config
from immich_memories.web.recap_people import stored_accounts
from tests.web_recap_fixtures import (
    BOB_KEY,
    BOB_URL,
    PARTNER_ID,
    PRIMARY_KEY,
    PRIMARY_URL,
    fake_client,
)

pytest_plugins = ["tests.web_recap_fixtures"]

BOB = {"url": BOB_URL, "api_key": BOB_KEY}
STORED_BOB = f"  accounts:\n    bob:\n      url: {BOB_URL}\n      api_key: {BOB_KEY}\n"
MONTHLY = {"name": "monthly", "preset": "monthly-recap"}


def test_a_saved_account_is_sealed_in_the_store_and_listed_without_its_key(build):
    client = build()

    saved = client.put("/api/v1/recaps/accounts/bob", json=BOB)

    assert saved.status_code == 204
    assert get_config().immich.accounts["bob"].api_key == BOB_KEY
    assert stored_accounts(get_config())["bob"]["api_key"] == BOB_KEY
    people = client.get("/api/v1/recaps/people").json()
    assert {p["id"]: (p["has_key"], p["key_source"]) for p in people} == {
        "primary": (True, "config"),
        "bob": (True, "store"),
    }
    assert BOB_URL not in json.dumps(people)


def test_saving_an_account_leaves_keys_the_environment_set_out_of_the_database(build, monkeypatch):
    monkeypatch.setenv("IMMICH_MEMORIES_IMMICH__ACCOUNTS__CARLA__URL", "https://carla.example.test")
    monkeypatch.setenv(
        "IMMICH_MEMORIES_IMMICH__ACCOUNTS__CARLA__API_KEY",
        "carla-env-key-0123456789",  # gitleaks:allow -- synthetic key
    )
    client = build()
    assert "carla" in get_config().immich.accounts

    assert client.put("/api/v1/recaps/accounts/bob", json=BOB).status_code == 204

    assert set(stored_accounts(get_config())) == {"bob"}
    sources = {p["id"]: p["key_source"] for p in client.get("/api/v1/recaps/people").json()}
    assert sources["carla"] == "env"
    assert sources["bob"] == "store"


def test_an_account_without_a_secret_key_is_refused_with_the_env_names_to_use(build):
    client = build(secret=False)

    answer = client.put("/api/v1/recaps/accounts/bob", json=BOB)

    assert answer.status_code == 422
    detail = answer.json()["detail"]
    assert "IMMICH_MEMORIES_SECRET_KEY" in detail
    assert "IMMICH_MEMORIES_IMMICH__ACCOUNTS__BOB__API_KEY" in detail
    assert "IMMICH_MEMORIES_IMMICH__ACCOUNTS__BOB__URL" in detail
    assert client.get("/api/v1/recaps/health").json()["can_store_secrets"] is False


def test_accounts_that_config_yaml_owns_are_not_overwritten_from_the_page(build):
    client = build(STORED_BOB)

    answer = client.put("/api/v1/recaps/accounts/dana", json=BOB)
    removal = client.delete("/api/v1/recaps/accounts/bob")

    assert answer.status_code == 409
    assert "IMMICH_MEMORIES_IMMICH__ACCOUNTS__DANA__API_KEY" in answer.json()["detail"]
    assert removal.status_code == 409
    sources = {p["id"]: p["key_source"] for p in client.get("/api/v1/recaps/people").json()}
    assert sources["bob"] == "config"


def test_a_stored_key_is_not_sent_to_a_new_address_without_a_typed_key(build):
    client = build()
    client.put("/api/v1/recaps/accounts/bob", json=BOB)

    moved = client.put("/api/v1/recaps/accounts/bob", json={"url": "https://elsewhere.test"})
    same = client.put("/api/v1/recaps/accounts/bob", json={"url": BOB_URL + "/"})

    assert moved.status_code == 422
    assert same.status_code == 204
    assert stored_accounts(get_config())["bob"]["api_key"] == BOB_KEY


@pytest.mark.parametrize("name", ["primary", "has space", "-x"])
def test_an_account_name_the_config_would_refuse_is_refused_first(build, name):
    client = build()

    assert client.put(f"/api/v1/recaps/accounts/{name}", json=BOB).status_code in (404, 422)


def test_an_account_a_job_uses_cannot_be_deleted_and_a_free_one_can(build):
    client = build()
    client.put("/api/v1/recaps/accounts/bob", json=BOB)
    client.put("/api/v1/recaps/jobs/bobs", json={**MONTHLY, "name": "bobs", "account": "bob"})

    refused = client.delete("/api/v1/recaps/accounts/bob")
    client.delete("/api/v1/recaps/jobs/bobs")
    removed = client.delete("/api/v1/recaps/accounts/bob")

    assert refused.status_code == 409
    assert "bobs" in refused.json()["detail"]
    assert removed.status_code == 204
    assert "bob" not in get_config().immich.accounts
    assert client.delete("/api/v1/recaps/accounts/bob").status_code == 404


def test_testing_a_typed_key_reports_who_it_is_and_what_it_lacks(build, immich):
    immich.by_url[BOB_URL] = fake_client(name="Bob", permissions=frozenset({"asset.read"}))
    client = build()

    body = client.post("/api/v1/recaps/accounts/test", json={"name": "bob", **BOB}).json()

    assert body["reachable"] is True
    assert body["user_name"] == "Bob"
    assert "asset.upload" in body["missing_upload"]
    assert "asset.read" not in body["missing_read"]


def test_testing_a_stored_account_uses_its_key_only_at_its_own_address(build, immich):
    client = build(STORED_BOB)

    same = client.post("/api/v1/recaps/accounts/test", json={"name": "bob", "url": BOB_URL})
    moved = client.post(
        "/api/v1/recaps/accounts/test", json={"name": "bob", "url": "https://elsewhere.test"}
    )

    assert same.json()["reachable"] is True
    assert moved.status_code == 422
    assert "https://elsewhere.test" not in immich.asked
    assert (
        client.post(
            "/api/v1/recaps/accounts/test", json={"name": "new", "url": BOB_URL}
        ).status_code
        == 422
    )


def test_a_server_that_does_not_answer_is_reported_without_the_address(build):
    client = build()

    body = client.post(
        "/api/v1/recaps/accounts/test",
        json={"name": "bob", "url": "https://down.example.test", "api_key": BOB_KEY},
    ).json()

    assert body["reachable"] is False
    assert body["error"]
    assert "down.example.test" not in body["error"]


def test_testing_an_account_refuses_a_request_another_site_sent(build):
    client = build()

    answer = client.post(
        "/api/v1/recaps/accounts/test",
        json={"name": "bob", **BOB},
        headers={"sec-fetch-site": "cross-site"},
    )

    assert answer.status_code == 403


def test_people_list_the_primary_each_account_and_each_partner_a_job_films(build, immich):
    immich.by_url[PRIMARY_URL] = fake_client(
        partners=[{"id": PARTNER_ID, "name": "Sam", "email": "s@example.test", "inTimeline": False}]
    )
    client = build(STORED_BOB)
    client.put("/api/v1/recaps/jobs/mine", json={**MONTHLY, "name": "mine"})
    client.put("/api/v1/recaps/jobs/bobs", json={**MONTHLY, "name": "bobs", "account": "bob"})
    client.put(
        "/api/v1/recaps/jobs/sams", json={**MONTHLY, "name": "sams", "partner_user_id": PARTNER_ID}
    )

    people = {p["id"]: p for p in client.get("/api/v1/recaps/people").json()}

    assert set(people) == {"primary", "bob", f"partner:{PARTNER_ID}"}
    assert people["primary"]["jobs"] == ["mine"]
    assert (people["bob"]["route"], people["bob"]["jobs"]) == ("own_key", ["bobs"])
    sam = people[f"partner:{PARTNER_ID}"]
    assert (sam["label"], sam["route"], sam["jobs"]) == ("Sam", "partner", ["sams"])
    assert sam["has_key"] is True
    assert PRIMARY_KEY not in json.dumps(people)


def test_health_says_before_a_key_is_typed_whether_accounts_can_be_saved(build):
    assert build().get("/api/v1/recaps/health").json()["accounts_store"] == {
        "writable": True,
        "reason": None,
    }
    assert build(secret=False).get("/api/v1/recaps/health").json()["accounts_store"] == {
        "writable": False,
        "reason": "no_secret_key",
    }
    assert build(STORED_BOB).get("/api/v1/recaps/health").json()["accounts_store"] == {
        "writable": False,
        "reason": "set_in_config",
    }
