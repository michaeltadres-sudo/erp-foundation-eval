"""D-046 WP3 STEP 0: the rollback and recovery paths of docs/PARIS_WP3_ROLLBACK.md, proved BEFORE enforcement is on (this file runs before the workflow switches the mode).
Paths: the owner signs in; the owner switches the mode in the desk (both ways) with a reason; a non-owner cannot; the bench switches it (both ways) and names the OS user;
Administrator signs in from the allowed address (and which address the backend sees behind nginx is printed); the designation is cleared and made again from the bench."""
import pathlib
import secrets
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import requests  # noqa: E402
from common import Report  # noqa: E402
from d041_fixtures import audit_rows, bench, bench_json, designated_owner, owner_session  # noqa: E402
import emergency_harness as EH  # noqa: E402
from erp_api import ADMIN_PW, S, URL  # noqa: E402

R = Report("paris_d041_wp3_step0")
TAG = time.strftime("%H%M%S")
OWNER = f"wp3own{TAG}@test.paris"
SM2 = f"wp3sm{TAG}@test.paris"
PW = "Test-" + secrets.token_hex(8) + "-Qq9!"
SETTINGS = f"{URL}/api/resource/PARIS Settings/PARIS Settings"


def info(msg):
    print(f"INFO paris_d041_wp3_step0 {msg}", flush=True)


def mode_now():
    return bench("frappe.db.get_single_value", args=["PARIS Settings", "access_guard_mode"])


def put(sess, values, reason):
    return sess.put(SETTINGS, json={**values, "limit_change_reason": f"TEST WP3 step 0 {reason} {TAG}-{secrets.token_hex(2)}"}, timeout=120)


def setup():
    for u, roles in ((OWNER, ["System Manager"]), (SM2, ["System Manager"])):
        r = S.post(f"{URL}/api/resource/User", json={"email": u, "first_name": "WP3", "send_welcome_email": 0, "new_password": PW, "roles": [{"role": x} for x in roles]}, timeout=120)
        info(f"fixture user {u}: HTTP {r.status_code}")
    return designated_owner() is None


def run():
    if not setup():
        R.not_tested("STEP0", f"an owner is already designated: {designated_owner()}")
        return
    start_mode = mode_now()
    R.check("S0_01_the_mode_starts_at_audit", start_mode, "audit")
    r = put(S, {"owner_account": OWNER}, "Administrator designates the TEST owner")
    R.check("S0_02_administrator_designates_the_test_owner", {"status ok": r.status_code < 400, "owner": designated_owner()}, {"status ok": True, "owner": OWNER})
    own = owner_session(OWNER, PW)
    me = own.get(f"{URL}/api/method/frappe.auth.get_logged_user", timeout=60).json().get("message")
    got = own.get(SETTINGS, timeout=60)
    R.check("S0_03_the_owner_signs_in_and_reads_the_settings", {"user": me, "read": got.status_code}, {"user": OWNER, "read": 200})
    sm = requests.Session()
    sm.post(f"{URL}/api/method/login", data={"usr": SM2, "pwd": PW}, timeout=60).raise_for_status()
    # the owner switches in the desk, both ways
    up = put(own, {"access_guard_mode": "enforce"}, "owner switches the mode on")
    m1 = mode_now()
    down = put(own, {"access_guard_mode": "audit"}, "owner rolls the mode back")
    m2 = mode_now()
    R.check("S0_04_the_owner_switches_the_mode_in_the_desk_both_ways", {"on": [up.status_code < 400, m1], "back": [down.status_code < 400, m2]}, {"on": [True, "enforce"], "back": [True, "audit"]})
    noreason = own.put(SETTINGS, json={"access_guard_mode": "enforce"}, timeout=120)
    R.check("S0_05_a_switch_without_a_reason_is_refused", {"refused": noreason.status_code >= 400, "mode": mode_now()}, {"refused": True, "mode": "audit"})
    # a non-owner System Manager and Administrator (not the owner while an owner is designated) cannot
    bad = {"System Manager": put(sm, {"access_guard_mode": "enforce"}, "non-owner tries").status_code,
           "Administrator": put(S, {"access_guard_mode": "enforce"}, "Administrator tries").status_code}
    R.check("S0_06_a_non_owner_cannot_change_the_mode", {"refused": {k: v >= 400 for k, v in bad.items()}, "mode": mode_now()}, {"refused": {"System Manager": True, "Administrator": True}, "mode": "audit"})
    # the bench switches both ways and names the OS user
    on = bench_json("paris_erp.access_control.set_mode", kwargs={"mode": "enforce", "reason": f"TEST WP3 step 0 bench on {TAG}"})
    m3 = mode_now()
    # D-066 (policy edit): an owner is designated (S0_02), so lowering from the bench is a request; the harness approves it with the owner's passkey (the real path)
    off = dict(EH.lower("mode_audit", f"WP3 step 0 bench rollback {TAG}") or {}, mode=mode_now())
    m4 = mode_now()
    rows = [x for x in audit_rows(event="access_mode_change") if "TEST WP3 step 0 bench" in (x.get("reason") or "")]
    R.check("S0_07_the_bench_switches_the_mode_both_ways_and_logs_the_os_user",
            {"on": [on.get("mode"), m3], "back": [off.get("mode"), m4], "rows": len(rows), "os_user_in_row": all('"os_user"' in (x.get("details") or "") for x in rows) and bool(rows)},
            {"on": ["enforce", "enforce"], "back": ["audit", "audit"], "rows": 2, "os_user_in_row": True})
    # the address the backend sees, behind nginx, and Administrator's sign-in from it
    win0 = own.get(SETTINGS, timeout=60).json()["data"].get("mutual_approval_window_days") or 7
    stamp = f"TEST WP3 step 0 address probe {TAG}"
    own.put(SETTINGS, json={"limit_change_reason": stamp, "mutual_approval_window_days": int(win0) + 1}, timeout=120)
    seen = [x.get("ip") for x in audit_rows(event="limit_change") if x.get("reason") == stamp]
    stamp2 = stamp + " spoof"
    own.put(SETTINGS, json={"limit_change_reason": stamp2, "mutual_approval_window_days": int(win0) + 2}, headers={"X-Forwarded-For": "203.0.113.9"}, timeout=120)
    seen2 = [x.get("ip") for x in audit_rows(event="limit_change") if x.get("reason") == stamp2]
    own.put(SETTINGS, json={"limit_change_reason": stamp + " restore", "mutual_approval_window_days": int(win0)}, timeout=120)
    conf = bench_json("frappe.get_site_config")
    allowed = str((conf or {}).get("admin_login_ips") or "")
    info(f"ADDRESS configured admin_login_ips={allowed!r}; the backend recorded ip={seen} for a normal request and ip={seen2} for a request that sent X-Forwarded-For: 203.0.113.9")
    R.check("S0_08_the_address_the_backend_sees_is_the_configured_gateway", {"recorded": seen[:1], "configured": allowed}, {"recorded": [allowed], "configured": allowed})
    adm = requests.Session()
    lr = adm.post(f"{URL}/api/method/login", data={"usr": "Administrator", "pwd": ADMIN_PW}, timeout=60)
    R.check("S0_09_administrator_signs_in_from_the_allowed_address", lr.status_code, 200)
    # recovery from the bench: clear the designation, Administrator is the owner again, a new designation is accepted
    bench("frappe.db.set_single_value", args=["PARIS Settings", "owner_account", None])
    cleared = designated_owner()
    r2 = put(S, {"owner_account": OWNER}, "Administrator designates again after the bench recovery")
    R.check("S0_10_recovery_from_the_bench_clears_the_designation_and_administrator_designates_again",
            {"cleared": cleared, "redesignated": r2.status_code < 400, "owner": designated_owner()}, {"cleared": None, "redesignated": True, "owner": OWNER})
    # leave the site as found: the owner clears his own designation, the fixtures are removed
    put(own, {"owner_account": None}, "owner clears the designation at the end")
    R.check("S0_11_the_site_is_left_without_a_designated_owner_and_in_audit_mode", {"owner": designated_owner(), "mode": mode_now()}, {"owner": None, "mode": "audit"})
    for u in (OWNER, SM2):
        S.delete(f"{URL}/api/resource/User/{u}", timeout=120)


def main():
    try:
        run()
    except Exception as e:  # noqa: BLE001
        R.check("step0_error", f"error: {' '.join(str(e).split())[:500]}", "no error")
        try:
            bench("frappe.db.set_single_value", args=["PARIS Settings", "owner_account", None])
            bench("paris_erp.access_control.set_mode", kwargs={"mode": "audit", "reason": "TEST WP3 step 0 cleanup after an error"})
        except Exception:  # noqa: BLE001
            pass
    R.finish("paris_d041_wp3_step0.json")


if __name__ == "__main__":
    main()
