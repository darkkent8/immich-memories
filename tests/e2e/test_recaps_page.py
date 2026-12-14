"""The Recaps wizard walks health, people, schedules, run and history in the browser.

The recap endpoints are answered by the browser route layer: the page is the thing under test, and
the server side has its own unit tests (tests/test_web_recaps.py).
"""

import json

import pytest
from playwright.sync_api import Page, Route, expect

pytestmark = pytest.mark.e2e

_HEALTH = {
    "immich": {
        "reachable": True,
        "user_name": "Sam",
        "missing_read": [],
        "missing_upload": [],
        "missing_share": ["partner.create"],
    },
    "accounts": [
        {"name": "alex", "reachable": True, "missing_read": [], "missing_upload": ["asset.upload"]}
    ],
    "encoder": {"backend": "nvenc", "device": "Test GPU", "h264": True, "h265": False},
    "music": {"own_dir_found": True, "moods": [{"mood": "calm", "own": 3, "bundled": 5}]},
    "can_store_secrets": False,
    "accounts_store": {"writable": False, "reason": "no_secret_key"},
}
_PEOPLE = [
    {
        "id": "primary",
        "label": "Sam",
        "route": "primary",
        "has_key": True,
        "key_source": None,
        "jobs": [],
    },
    {
        "id": "partner:p1",
        "label": "Robin",
        "route": "partner",
        "has_key": False,
        "key_source": None,
        "jobs": [],
    },
]
_PARTNERS = [{"user_id": "p1", "name": "Robin", "email": "robin@example.com", "in_timeline": False}]


def _json(route: Route, body, status: int = 200) -> None:
    route.fulfill(status=status, content_type="application/json", body=json.dumps(body))


@pytest.fixture
def recap_api(page: Page):
    """Answer /api/v1/recaps/* from a tiny in-memory state; record what the page saved."""
    saved: dict[str, dict] = {}

    def handle(route: Route) -> None:
        request = route.request
        path = request.url.split("/api/v1/recaps", 1)[1].split("?")[0]
        if path == "/health":
            return _json(route, _HEALTH)
        if path == "/people":
            return _json(
                route,
                [
                    {
                        **person,
                        "jobs": [
                            name
                            for name, job in saved.items()
                            if f"partner:{job.get('partner_user_id')}" == person["id"]
                        ],
                    }
                    for person in _PEOPLE
                ],
            )
        if path == "/partners":
            return _json(route, _PARTNERS)
        if path == "/history":
            return _json(route, [])
        if path == "/jobs" and request.method == "GET":
            return _json(
                route,
                [
                    {
                        "job": job,
                        "route": "primary",
                        "next_run": "2026-02-01",
                        "period": "2026-01",
                        "due_now": False,
                    }
                    for job in saved.values()
                ],
            )
        if path.endswith("/preview"):
            return _json(
                route,
                {
                    "next_run": "2026-02-01",
                    "period": "2026-01",
                    "album": "Recaps 2026-01",
                    "memory_keys": [],
                    "already_made": ["2025-12"],
                },
            )
        if path.startswith("/jobs/") and request.method == "PUT":
            job = request.post_data_json
            saved[job["name"]] = job
            return _json(
                route,
                {
                    "job": job,
                    "route": "primary",
                    "next_run": None,
                    "period": None,
                    "due_now": False,
                },
            )
        return _json(route, {"detail": "unexpected"}, 404)

    page.route("**/api/v1/recaps/**", handle)
    return saved


def test_health_and_partner_warnings(page: Page, launch_app_url: str, recap_api):
    page.goto(f"{launch_app_url}/app/recaps")
    expect(page.get_by_role("heading", name="Recaps", level=1)).to_be_visible()
    expect(page.get_by_text("Immich is reachable as Sam.")).to_be_visible()
    expect(page.get_by_text("only for partner recaps", exact=False)).to_be_visible()
    expect(page.get_by_text("Test GPU", exact=False)).to_be_visible()

    page.get_by_role("tab", name="People").click()
    page.get_by_role("button", name="Add a partner who shares their library").click()
    page.get_by_test_id("partner-form").locator("select").select_option("p1")
    expect(page.get_by_test_id("partner-timeline-warning")).to_contain_text("Show in timeline")


def test_own_key_form_names_env_vars_and_keeps_the_key_masked(
    page: Page, launch_app_url: str, recap_api
):
    page.goto(f"{launch_app_url}/app/recaps")
    page.get_by_role("tab", name="People").click()
    page.get_by_role("button", name="Add a person with their own Immich key").click()
    page.get_by_label("Name", exact=True).fill("Alex")
    expect(page.get_by_text("IMMICH_MEMORIES_IMMICH__ACCOUNTS__ALEX__API_KEY")).to_be_visible()
    expect(page.get_by_test_id("accounts-not-writable")).to_contain_text("TrueNAS app")
    expect(page.get_by_label("API key")).to_have_attribute("type", "password")
    expect(page.get_by_label("API key")).to_be_disabled()


def test_a_schedule_is_saved_and_shows_the_next_film(page: Page, launch_app_url: str, recap_api):
    page.goto(f"{launch_app_url}/app/recaps")
    page.get_by_role("tab", name="Schedules").click()
    monthly = page.get_by_role("region", name="Monthly").first
    monthly.get_by_label("Make this recap automatically").check()
    monthly.get_by_role("button", name="Save").click()
    expect(monthly.get_by_text("Saved.")).to_be_visible()
    expect(monthly.get_by_test_id("job-preview")).to_contain_text("Next film:")
    assert recap_api["primary-monthly"]["enabled"] is True


def test_a_partner_gets_a_job_named_after_them_and_leaves_the_dropdown(
    page: Page, launch_app_url: str, recap_api
):
    page.goto(f"{launch_app_url}/app/recaps")
    page.get_by_role("tab", name="People").click()
    page.get_by_role("button", name="Add a partner who shares their library").click()
    page.get_by_test_id("partner-form").locator("select").select_option("p1")
    page.get_by_role("button", name="Add partner").click()
    expect(page.get_by_text("Robin \u00b7 Monthly")).to_be_visible()
    assert list(recap_api) == ["robin-monthly"]
    page.get_by_role("button", name="Add a partner who shares their library").click()
    expect(page.get_by_text("Nobody shares their library with you yet.")).to_be_visible()


def test_weekly_and_on_this_day_editors_save_and_the_run_step_offers_this_week(
    page: Page, launch_app_url: str, recap_api
):
    page.goto(f"{launch_app_url}/app/recaps")
    page.get_by_role("tab", name="Schedules").click()
    for person in ("Sam", "Robin"):
        section = page.get_by_role("region", name=person, exact=True)
        expect(section.get_by_role("region", name="Weekly")).to_be_visible()
        expect(section.get_by_role("region", name="On this day")).to_be_visible()

    on_this_day = page.get_by_role("region", name="On this day").first
    expect(on_this_day.get_by_label("Minimum pictures that day")).to_have_value("30")
    expect(on_this_day.get_by_label("Add recap cards")).to_have_count(0)
    on_this_day.get_by_label("Minimum pictures that day").fill("12")
    on_this_day.get_by_role("button", name="Save").click()
    expect(on_this_day.get_by_text("Saved.")).to_be_visible()
    assert recap_api["primary-on-this-day"]["min_pictures"] == 12

    weekly = page.get_by_role("region", name="Weekly").first
    weekly.get_by_label("Make this recap automatically").check()
    weekly.get_by_role("button", name="Save").click()
    expect(weekly.get_by_text("Saved.")).to_be_visible()
    assert recap_api["primary-weekly"]["preset"] == "weekly-recap"

    page.get_by_role("tab", name="Run").click()
    expect(page.get_by_role("button", name="Run this week")).to_have_count(1)
