"""Coordinator condition (8 Dec 2026) on the D-065 port of tests/paris/stepup_auto.py: the helper answers a DEVICE_* / STEP_UP refusal with the owner's software passkey ONLY
for the suite's own owner session (the Session object that signed in with a password, on the sid it got). An attacker's copy of that cookie, a cookie set by hand on a new
session, and any other user get the server's refusal unanswered. Runs with stepup_auto ON (as the ported suites do), on the owner the earlier suites left designated, or on
a TEST owner it designates itself."""
import os
import secrets
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import requests  # noqa: E402
from common import Report  # noqa: E402  (installs stepup_auto, as for every ported suite)
import emergency_harness as EH  # noqa: E402
import stepup_auto  # noqa: E402
from d041_fixtures import bench, designated_owner, sql  # noqa: E402
from erp_api import S, URL  # noqa: E402

R = Report("paris_stepup_auto_selftest")
TAG = secrets.token_hex(3)
OWNER = f"rpsaown{TAG}@test.paris"
SM = f"rpsasm{TAG}@test.paris"
PW = "Sa-" + secrets.token_hex(8) + "-Qq9!"
VICTIM = f"rpsav{TAG}@test.paris"


def tag(r):
    t = r.text or ""
    for x in ("DEVICE_PROOF_REQUIRED", "DEVICE_REQUIRED", "DEVICE_PROOF_INVALID", "STEP_UP_REQUIRED", "ACCESS_OWNER_ONLY"):
        if x in t:
            return x
    return "ok" if r.status_code < 400 else f"HTTP {r.status_code}"


def main():
    stepup_auto.OFF = False
    if designated_owner():
        R.not_tested("SA00", f"an owner is designated: {designated_owner()}")
        return R.finish("paris_stepup_auto_selftest.json")
    for u, roles in ((OWNER, ["System Manager"]), (SM, ["System Manager"]), (VICTIM, ["Sales User"])):
        bench("frappe.client.insert", kwargs={"doc": {"doctype": "User", "email": u, "first_name": "SA", "send_welcome_email": 0, "new_password": PW,
                                                       "roles": [{"role": r} for r in roles]}})
    S.put(f"{URL}/api/resource/PARIS Settings/PARIS Settings", json={"owner_account": OWNER, "limit_change_reason": f"TEST stepup_auto selftest {TAG}"}, timeout=60)
    bench("frappe.installer.update_site_config", args=["paris_webauthn_origin", URL.rstrip("/")])
    own = requests.Session()
    own.post(f"{URL}/api/method/login", data={"usr": OWNER, "pwd": PW}, timeout=60)
    if own.cookies.get("sid") is None or getattr(own, "_paris_user", None) is None:
        own = EH.owner_login(OWNER)                             # the site asks a second factor at sign-in: the harness signs in (and the suite marks the session)
        stepup_auto.allow(own)
    url, body = f"{URL}/api/resource/User/{VICTIM}", {"roles": [{"role": "Sales User"}, {"role": "Accounts Manager"}]}
    copy = requests.Session()
    copy.cookies.set("sid", own.cookies.get("sid"))
    copy._paris_user = OWNER                                    # even a copy that claims the owner's name is not in the allow-list
    sm = requests.Session()
    sm.post(f"{URL}/api/method/login", data={"usr": SM, "pwd": PW}, timeout=60)
    res = {"copied cookie (another session object)": tag(copy.put(url, json=body, timeout=60)),
           "other user (System Manager)": tag(sm.put(url, json=body, timeout=60))}
    roles_after_attack = sorted(x["role"] for x in sql("select role from `tabHas Role` where parent=%s and parenttype='User'", [VICTIM]))
    res["control: the suite's own owner session"] = tag(own.put(url, json=body, timeout=60))
    R.check("SA01_stepup_auto_answers_only_the_suites_own_owner_session",
            dict(res, **{"victim roles after the attacks": roles_after_attack}),
            {"copied cookie (another session object)": "DEVICE_REQUIRED",
             "other user (System Manager)": "ACCESS_OWNER_ONLY", "control: the suite's own owner session": "ok", "victim roles after the attacks": ["Sales User"]})
    bench("frappe.db.set_single_value", args=["PARIS Settings", "owner_account", None])
    EH.raise_all(f"stepup_auto selftest end {TAG}")
    R.finish("paris_stepup_auto_selftest.json")


if __name__ == "__main__":
    main()
