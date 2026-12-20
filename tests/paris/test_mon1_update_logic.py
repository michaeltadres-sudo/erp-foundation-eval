"""MON-1 (D-133 (3), D-071 lanes): the pure part of the update routine (paris_erp/update_check_logic.py, no Frappe, no network).
Run: python3 -m pytest -q tests/paris/test_mon1_update_logic.py
The tags and release notes are RECORDED responses of the public GitHub API (shape of /repos/<o>/<r>/tags and /releases); nothing is fetched here.
The routine only reports: it never applies an update (the report waits for the lab test, then for Michael's approval)."""
import datetime
import pathlib
import re
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"))
from paris_erp import update_check_logic as U  # noqa: E402

TAGS_FRAPPE = [{"name": n} for n in ("v17.0.0-beta.3", "v16.62.0", "v16.61.1", "v16.61.0", "v16.60.2", "v16.60.1", "v15.90.0", "develop-nightly",
                                     "v16.63.0-rc.1", "v16")]
TAGS_ERPNEXT = [{"name": n} for n in ("v16.60.0", "v16.59.3", "v15.99.0")]
REL_FRAPPE = [
    {"tag_name": "v16.62.0", "name": "v16.62.0", "draft": False, "prerelease": False, "published_at": "2026-12-18T10:00:00Z",
     "body": "## [16.62.0]\n### Bug Fixes\n* fix: list view filter\n### Features\n* feat: faster report export\n* feat(print): QR on invoices\n"},
    {"tag_name": "v16.61.1", "name": "v16.61.1", "draft": False, "prerelease": False, "published_at": "2026-12-10T10:00:00Z",
     "body": "### Security\n* fix: permission check on file download (GHSA-xxxx-yyyy-zzzz)\n"},
    {"tag_name": "v16.61.0", "name": "v16.61.0", "draft": False, "prerelease": False, "published_at": "2026-12-05T10:00:00Z", "body": "### Bug Fixes\n* fix: x\n"},
    {"tag_name": "v16.63.0-rc.1", "name": "pre", "draft": False, "prerelease": True, "published_at": "2026-12-19T10:00:00Z", "body": "security fix"},
    {"tag_name": "v16.64.0", "name": "draft", "draft": True, "prerelease": False, "published_at": None, "body": "CVE-2026-1234"},
]


# ---------------------------------------------------------------- versions
@pytest.mark.parametrize("tag,want", [("v16.60.2", (16, 60, 2)), ("16.60.2", (16, 60, 2)), ("v16.63.0-rc.1", None), ("v17.0.0-beta.3", None),
                                      ("develop-nightly", None), ("v16", None), ("", None), (None, None), ("v16.60.2; rm -rf /", None)])
def test_parse_version(tag, want):
    assert U.parse_version(tag) == want


def test_v16_tags_only_stable_major_16_sorted():
    vs = U.versions(TAGS_FRAPPE)
    assert [t for _v, t in vs] == ["v16.60.1", "v16.60.2", "v16.61.0", "v16.61.1", "v16.62.0"]


def test_versions_survives_garbage():
    assert U.versions("not a list") == [] and U.versions([1, None, {"x": 1}, {"name": 5}]) == []


def test_releases_flag_security_and_collect_features():
    info = U.releases_info(REL_FRAPPE)
    assert set(info) == {"v16.62.0", "v16.61.1", "v16.61.0"}            # no pre-release, no draft
    assert info["v16.61.1"]["security"] and not info["v16.62.0"]["security"] and not info["v16.61.0"]["security"]
    assert info["v16.62.0"]["features"] == ["faster report export", "QR on invoices"]


@pytest.mark.parametrize("body,want", [("### Security\n* x", True), ("fix CVE-2026-1234", True), ("GHSA-abcd-efgh-ijkl", True), ("fix: secure cookie flag", False),
                                       ("", False), (None, False)])
def test_security_detection(body, want):
    assert U.is_security(body) is want


# ---------------------------------------------------------------- the plan
def fetched():
    return {"frappe": {"tags": TAGS_FRAPPE, "releases": REL_FRAPPE}, "erpnext": {"tags": TAGS_ERPNEXT, "releases": []},
            "hrms": {"tags": [{"name": "v16.5.0"}], "releases": None}}


def test_plan_newer_security_and_not_installed():
    r = U.plan({"frappe": "16.60.2", "erpnext": "16.60.0", "hrms": None}, fetched())
    by = {a["app"]: a for a in r["apps"]}
    assert by["frappe"]["latest"] == "v16.62.0" and by["frappe"]["newer"] == ["v16.61.0", "v16.61.1", "v16.62.0"] and by["frappe"]["security"] == ["v16.61.1"]
    assert by["erpnext"]["newer"] == [] and by["erpnext"]["latest"] == "v16.60.0"
    assert by["hrms"]["installed"] is None and by["hrms"]["newer"] == []          # not installed: nothing to update, the latest is shown
    assert r["newer"] and r["security"] and r["status"] == U.WAITING_LAB


def test_plan_nothing_new():
    r = U.plan({"frappe": "16.62.0", "erpnext": "16.60.0"}, {"frappe": fetched()["frappe"], "erpnext": fetched()["erpnext"]})
    assert not r["newer"] and not r["security"] and r["status"] == U.NO_UPDATE


def test_plan_fetch_error_is_reported_not_hidden():
    r = U.plan({"frappe": "16.60.2"}, {"frappe": {"error": "URLError: no route"}})
    assert r["errors"] == ["frappe: URLError: no route"] and r["status"] == U.CHECK_FAILED


def test_plan_without_release_notes_still_finds_versions():
    r = U.plan({"frappe": "16.60.2"}, {"frappe": {"tags": TAGS_FRAPPE, "releases": None}})
    a = r["apps"][0]
    assert a["newer"] and a["security"] == [] and a["notes_missing"]


def test_installed_newer_than_tags_is_not_a_downgrade():
    r = U.plan({"frappe": "16.70.0"}, {"frappe": {"tags": TAGS_FRAPPE, "releases": REL_FRAPPE}})
    assert r["apps"][0]["newer"] == [] and r["status"] == U.NO_UPDATE


# ---------------------------------------------------------------- when it runs
def dt(s):
    return datetime.datetime.fromisoformat(s)


@pytest.mark.parametrize("now,last_m,last_d,want", [
    ("2027-01-01 04:10", None, None, "monthly"),
    ("2027-01-01 03:10", None, None, None),                     # before the owner's hour
    ("2027-01-01 04:10", "2027-01-01", "2027-01-01", None),     # done this month and today
    ("2027-01-05 09:00", "2026-12-01", "2027-01-04", "monthly"),  # the server was off on the 1st: it catches up
    ("2027-01-05 09:00", "2027-01-01", "2027-01-04", "security"),  # daily security look
    ("2027-01-05 09:00", "2027-01-01", "2027-01-05", None),
])
def test_due(now, last_m, last_d, want):
    assert U.due(dt(now), day=1, hour=4, last_monthly=last_m, last_daily=last_d) == want


def test_due_day_after_end_of_month_is_clamped():
    assert U.due(dt("2027-02-28 05:00"), day=31, hour=4, last_monthly="2027-01-31", last_daily=None) == "monthly"


def test_new_security_only_once():
    r = U.plan({"frappe": "16.60.2"}, {"frappe": {"tags": TAGS_FRAPPE, "releases": REL_FRAPPE}})
    assert U.new_security(r, set()) == ["frappe v16.61.1"]
    assert U.new_security(r, {"frappe v16.61.1"}) == []


# ---------------------------------------------------------------- the Arabic report and the lanes
def test_report_text_plain_arabic_and_asks_approval():
    r = U.plan({"frappe": "16.60.2", "erpnext": "16.60.0"}, fetched())
    t = U.report_text(r, "monthly")
    assert "Frappe" in t and "16.60.2" in t and "16.62.0" in t and "أمني" in t
    assert "المعمل" in t and "موافقتك" in t
    assert "\n" in t and len(t) < 1500


def test_report_text_nothing_new():
    r = U.plan({"frappe": "16.62.0"}, {"frappe": {"tags": TAGS_FRAPPE, "releases": REL_FRAPPE}})
    assert "مفيش تحديث" in U.report_text(r, "monthly")


def test_report_text_never_holds_a_url_or_secret():
    r = U.plan({"frappe": "16.60.2"}, {"frappe": {"error": "HTTPError 403 token=abc123 https://api.github.com/x"}})
    t = U.report_text(r, "monthly")
    assert "token=" not in t and "https://" not in t


@pytest.mark.parametrize("status,result,want", [
    (U.WAITING_LAB, "pass", U.WAITING_OWNER), (U.WAITING_LAB, "fail", U.LAB_FAILED),
    (U.WAITING_OWNER, "approve", U.APPROVED), (U.WAITING_OWNER, "reject", U.REJECTED),
])
def test_lane_moves(status, result, want):
    assert U.next_status(status, result) == want


@pytest.mark.parametrize("status,result", [(U.WAITING_LAB, "approve"), (U.LAB_FAILED, "approve"), (U.NO_UPDATE, "pass"), (U.APPROVED, "approve"),
                                           (U.WAITING_OWNER, "apply"), (U.WAITING_LAB, "apply")])
def test_lane_refuses_skipping_the_lab_or_applying(status, result):
    with pytest.raises(ValueError):
        U.next_status(status, result)


def test_there_is_no_apply_state():
    assert not any("appl" in s.lower() and "not" not in s.lower() for s in U.STATUSES if s != U.APPROVED)
    assert "apply" not in U.RESULTS


# ---------------------------------------------------------------- what is new
def test_whats_new_lists_features_and_addons():
    r = U.plan({"frappe": "16.60.2", "erpnext": "16.60.0"}, fetched())
    note = U.whats_new(r, {"frappe/print_designer": [{"name": "v1.6.0"}, {"name": "v1.5.2"}], "bad slug!": [{"name": "v9"}]})
    assert "faster report export" in note and "QR on invoices" in note and "print_designer" in note and "v1.6.0" in note
    assert "bad slug" not in note and "مجاني" in note


def test_whats_new_bounded():
    many = [{"tag_name": f"v16.{60 + i}.0", "draft": False, "prerelease": False, "body": "\n".join(f"* feat: thing {i}-{j}" for j in range(30))}
            for i in range(1, 6)]
    r = U.plan({"frappe": "16.60.0"}, {"frappe": {"tags": [{"name": f"v16.{60 + i}.0"} for i in range(6)], "releases": many}})
    note = U.whats_new(r, {})
    assert note.count("\n• ") <= U.MAX_FEATURES + 2 and len(note) < 3000


@pytest.mark.parametrize("slug,ok", [("frappe/hrms", True), ("frappe/print_designer", True), ("a-b/c.d_e", True), ("../etc", False), ("frappe", False),
                                     ("frappe/hrms/x", False), ("http://x/y", False), ("a/b?c", False), ("", False)])
def test_slug(slug, ok):
    assert U.valid_slug(slug) is ok


def test_urls_are_the_public_api_without_token():
    t, r = U.urls("frappe/frappe")
    assert t == "https://api.github.com/repos/frappe/frappe/tags?per_page=100"
    assert r == "https://api.github.com/repos/frappe/frappe/releases?per_page=30"
    with pytest.raises(ValueError):
        U.urls("../x")
    assert not re.search("token|access", t + r)
