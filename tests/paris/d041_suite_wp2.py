"""D-041 WP2 (docs/PARIS_ACCESS_IMPLEMENTATION_PLAN.md): the access_control choke point in AUDIT-ONLY mode.
Nothing is refused by the new layer; every change that enforcement (WP3) would refuse is written as one `access_would_refuse` row (outcome would_refuse, route
doc_event:<event>, explicit sensitivity); every change the owner makes is written as an access_change / credential_change / security_setting_change /
customisation_change row with before / after.
CHECK ids follow the plan's test table: MIG-01 (non-owner System Manager on the representative routes), AU-02 (owner change logged with before / after),
AU-07 (one row per attempt on the owner account), BYP-CASE-01..04 (spelling variants of doctype names and user ids), plus the inventory report and the
registered derived flow (branch_sync). The fixtures are made through Administrator while no owner is designated (Administrator is then the owner)."""
import json
import pathlib
import secrets
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from common import Report  # noqa: E402
from d041_fixtures import audit_rows, bench, bench_json, designated_owner, sql  # noqa: E402
from erp_api import S, URL  # noqa: E402

R = Report("paris_d041_wp2")
TAG = time.strftime("%H%M%S")
SM2 = f"wp2sm{TAG}@test.paris"
VICTIM = f"wp2victim{TAG}@test.paris"
PW = "Test-" + secrets.token_hex(8) + "-Qq9!"
WOULD = "access_would_refuse"
SESSIONS = {}


def info(msg):
    print(f"INFO paris_d041_wp2 {msg}", flush=True)


def login(user, pw):
    import requests
    s = requests.Session()
    r = s.post(f"{URL}/api/method/login", data={"usr": user, "pwd": pw}, timeout=60)
    r.raise_for_status()
    return s


def names(**f):
    return {r["name"] for r in audit_rows(**f)}


def new_rows(before, **f):
    time.sleep(1)
    return [r for r in audit_rows(**f) if r["name"] not in before]


def a_company():
    rows = bench_json("frappe.get_all", kwargs={"doctype": "Company", "pluck": "name", "limit_page_length": 1})
    return rows[0] if isinstance(rows, list) and rows else None


COMPANY = None


def setup():
    global COMPANY
    COMPANY = a_company()
    info(f"fixture company for the User Permission case: {COMPANY!r}")
    for u, roles in ((SM2, ["System Manager"]), (VICTIM, ["Sales User"])):
        r = S.post(f"{URL}/api/resource/User", json={"email": u, "first_name": "WP2", "send_welcome_email": 0, "new_password": PW, "roles": [{"role": x} for x in roles]}, timeout=120)
        info(f"fixture user {u}: {r.status_code}")
    SESSIONS["sm2"] = login(SM2, PW)


def teardown():
    for u in (SM2, VICTIM):
        S.delete(f"{URL}/api/resource/User/{u}", timeout=120)


def mig_01():
    """MIG-01: a non-owner System Manager keeps working (nothing refused by the new layer); each change is one would_refuse row with actor, route and target."""
    sm = SESSIONS["sm2"]
    stem = f"WP2{TAG}"
    cases = [
        ("REST PUT User", "User", VICTIM, lambda: sm.put(f"{URL}/api/resource/User/{VICTIM}", json={"mobile_no": "0100" + TAG}, timeout=120)),
        ("REST POST User", "User", f"wp2new{TAG}@test.paris", lambda: sm.post(f"{URL}/api/resource/User", json={"email": f"wp2new{TAG}@test.paris", "first_name": "N", "send_welcome_email": 0}, timeout=120)),
        ("v2 PATCH User", "User", VICTIM, lambda: sm.patch(f"{URL}/api/v2/document/User/{VICTIM}", json={"mobile_no": "0111" + TAG}, timeout=120)),
        ("set_value User", "User", VICTIM, lambda: sm.post(f"{URL}/api/method/frappe.client.set_value", data={"doctype": "User", "name": VICTIM, "fieldname": "mobile_no", "value": "0122" + TAG}, timeout=120)),
        ("REST POST Role", "Role", stem + " Role", lambda: sm.post(f"{URL}/api/resource/Role", json={"role_name": stem + " Role"}, timeout=120)),
        ("REST POST Custom DocPerm", "Custom DocPerm", None, lambda: sm.post(f"{URL}/api/resource/Custom DocPerm", json={"parent": "Note", "role": "Guest", "permlevel": 0, "read": 1}, timeout=120)),
        ("REST POST User Permission", "User Permission", None, lambda: sm.post(f"{URL}/api/resource/User Permission", json={"user": VICTIM, "allow": "Company", "for_value": COMPANY}, timeout=120)),
        ("REST POST Role Profile", "Role Profile", stem + " RP", lambda: sm.post(f"{URL}/api/resource/Role Profile", json={"role_profile": stem + " RP", "roles": [{"role": "Sales User"}]}, timeout=120)),
        ("REST POST Print Format", "Print Format", stem + " PF", lambda: sm.post(f"{URL}/api/resource/Print Format", json={"name": stem + " PF", "doc_type": "Note", "html": "<p>x</p>", "custom_format": 1}, timeout=120)),
        ("REST PUT System Settings", "System Settings", "System Settings", lambda: sm.put(f"{URL}/api/resource/System Settings/System Settings", json={"session_expiry": "240:00"}, timeout=120)),
    ]
    out = {}
    for label, doctype, target, call in cases:
        before = names(event=WOULD)
        r = call()
        rows = [x for x in new_rows(before, event=WOULD) if x.get("target_doctype") == doctype]
        row = rows[0] if rows else {}
        body = r.text or ""
        if r.status_code >= 400:
            info(f"MIG-01 {label}: HTTP {r.status_code} body: {' '.join(body.split())[:500]}")
        info(f"MIG-01 {label}: status {r.status_code}; rows {len(rows)}; {json.dumps({k: row.get(k) for k in ('actor', 'route', 'target_doctype', 'target_name', 'sensitivity', 'outcome', 'rule')}, default=str)}")
        out[label] = {"not refused by the new layer": "ACCESS_OWNER_ONLY" not in body,
                      "one would_refuse row": len(rows) == 1,
                      "actor": row.get("actor"), "outcome": row.get("outcome"), "doc_event route": str(row.get("route") or "").split(":")[0] == "doc_event",
                      "sensitivity set": row.get("sensitivity") in ("owner", "sensitive", "normal")}
    want = {k: {"not refused by the new layer": True, "one would_refuse row": True, "actor": SM2, "outcome": "would_refuse", "doc_event route": True, "sensitivity set": True} for k in out}
    R.check("MIG01_non_owner_system_manager_is_not_refused_and_each_change_is_logged_once", out, want)
    # the DELETE of the user, separately: the delete itself must still work as before
    before = names(event=WOULD)
    d = sm.delete(f"{URL}/api/resource/User/{VICTIM}", timeout=120)
    rows = [x for x in new_rows(before, event=WOULD) if x.get("target_doctype") == "User"]
    R.check("MIG01b_delete_user_is_logged_once_and_not_refused_by_the_new_layer", {"no owner-only text": "ACCESS_OWNER_ONLY" not in (d.text or ""), "rows": len(rows), "route": (rows[0].get("route") if rows else None)},
            {"no owner-only text": True, "rows": 1, "route": "doc_event:on_trash"})
    S.post(f"{URL}/api/resource/User", json={"email": VICTIM, "first_name": "WP2", "send_welcome_email": 0, "new_password": PW, "roles": [{"role": "Sales User"}]}, timeout=120)


def au_02():
    """AU-02: the owner's own change is logged (access_change / credential_change) with before / after."""
    if designated_owner():
        R.not_tested("AU02_owner_change_is_logged_with_before_after", "an owner is designated on this site; the test uses Administrator as the owner")
        return
    before = names(event="access_change")
    r = S.put(f"{URL}/api/resource/User/{VICTIM}", json={"roles": [{"role": "Sales User"}, {"role": "Sales Manager"}]}, timeout=120)
    rows = [x for x in new_rows(before, event="access_change") if x.get("target_user") == VICTIM]
    row = rows[0] if rows else {}
    det = row.get("details") or ""
    R.check("AU02_owner_change_is_logged_with_before_after", {"status ok": r.status_code < 400, "one row": len(rows), "actor": row.get("actor"), "outcome": row.get("outcome"),
                                                               "sensitivity set": row.get("sensitivity") in ("owner", "sensitive", "normal"), "before and after in details": '"before"' in det and '"after"' in det,
                                                               "sales manager in after": "Sales Manager" in det},
            {"status ok": True, "one row": 1, "actor": "Administrator", "outcome": "allowed", "sensitivity set": True, "before and after in details": True, "sales manager in after": True})
    b2 = names(event="credential_change")
    S.put(f"{URL}/api/resource/User/{VICTIM}", json={"new_password": "Test-" + secrets.token_hex(8) + "-Zz9!"}, timeout=120)
    c = [x for x in new_rows(b2, event="credential_change") if x.get("target_user") == VICTIM]
    R.check("AU02b_owner_password_change_is_a_credential_change_row_without_the_secret", {"rows": len(c), "secret_in_details": any("Test-" in (x.get("details") or "") for x in c)}, {"rows": 1, "secret_in_details": False})


def au_07():
    """AU-07: sm2's attempt on the owner's account is one row (the owner guard's), not two."""
    if designated_owner():
        R.not_tested("AU07_one_row_per_attempt_on_the_owner_account", "an owner is already designated on this site; the test designates its own")
        return
    owner = VICTIM              # the owner_guard protects the DESIGNATED owner account only (D-033); the test designates one through bench (the documented path) and clears it
    bench("frappe.db.set_single_value", args=["PARIS Settings", "owner_account", owner])
    try:
        _au_07_attempt(owner)
    finally:
        bench("frappe.db.set_single_value", args=["PARIS Settings", "owner_account", None])
        info(f"AU-07 designation cleared: {designated_owner()!r}")


def _au_07_attempt(owner):
    info(f"AU-07 designated owner for this test: {designated_owner()!r}")
    before_a = names(event="control_change_refused")
    before_b = names(event=WOULD)
    sm = SESSIONS["sm2"]
    r = sm.put(f"{URL}/api/resource/User/{owner}", json={"mobile_no": "0100" + TAG}, timeout=120)
    a = new_rows(before_a, event="control_change_refused")
    b = [x for x in new_rows(before_b, event=WOULD) if x.get("target_name") == owner]
    info(f"AU-07 sm2 PUT on {owner}: HTTP {r.status_code} body: {' '.join((r.text or '').split())[:400]}")
    R.check("AU07_one_row_per_attempt_on_the_owner_account", {"refused": r.status_code >= 400, "owner guard rows": len(a), "second would_refuse rows": len(b)},
            {"refused": True, "owner guard rows": 1, "second would_refuse rows": 0})


def byp_case():
    """BYP-CASE-01..04: spelling variants are one doctype / one user."""
    def canon(v):
        return bench("paris_erp.access_control.canonical_doctype", args=[v])
    variants = {"01 case": ["user", "USER", "uSeR"], "02 padding": [" User", "User ", "\tUser"], "03 full-width": ["Ｕｓｅｒ"], "04 accent": ["Usér", "Üser"]}
    out = {k: [canon(v) for v in vs] for k, vs in variants.items()}
    R.check("BYPCASE_doctype_spelling_variants_are_the_same_doctype", out, {k: ["User"] * len(vs) for k, vs in variants.items()})
    cls = bench_json("paris_erp.access_control.classify_user_ids", args=[[SM2, SM2.upper(), SM2.replace("@", "＠")]])
    R.check("BYPCASE05_user_id_variants_are_the_same_user", cls, [SM2, SM2, SM2])
    unknown = bench("paris_erp.access_control.canonical_doctype", args=["Sales Invoice"])
    info(f"BYPCASE06 raw bench output for a doctype outside the registry: {unknown!r}")
    # bench prints nothing for None and the fixture wrapper then answers "rc=<code>"; a doctype the registry knows would print its name
    R.check("BYPCASE06_a_doctype_outside_the_registry_is_none", unknown in ("", "None") or unknown.startswith("rc="), True)


def inventory():
    """INV: the owner-only inventory report lists the standing access (System Manager holders, API keys, Custom DocPerms) as data."""
    out = bench_json("paris_erp.inventory.report")
    keys = ("system_managers", "administrator_logins_90d", "api_keys", "oauth_tokens", "impersonate_perms", "custom_docperms_not_by_owner", "accountants", "figures_grants")
    R.check("INV01_inventory_report_has_every_section", {k: k in out for k in keys}, {k: True for k in keys})
    R.check("INV02_the_test_system_manager_is_listed", SM2 in json.dumps(out.get("system_managers", [])), True)


def flow():
    """FLOW: a registered derived flow (branch_sync) writes its User Permission changes as ONE summary row with derived_from, and no would_refuse row per write."""
    profiles = bench_json("frappe.get_all", kwargs={"doctype": "POS Profile", "pluck": "name", "limit_page_length": 1})
    if not isinstance(profiles, list) or not profiles:
        R.not_tested("FLOW01_a_derived_flow_is_one_summary_row_with_its_cause", "no POS Profile on this site to seed a stale User Permission")
        return
    bench("frappe.client.insert", kwargs={"doc": {"doctype": "User Permission", "user": VICTIM, "allow": "POS Profile", "for_value": profiles[0], "apply_to_all_doctypes": 0, "applicable_for": "POS Opening Entry"}})
    before_w, before_c = names(event=WOULD), names(event="access_change")
    bench("paris_erp.branch.sync_user_permissions", args=[[VICTIM]], kwargs={"cause": f"test:{VICTIM}"})
    w = [x for x in new_rows(before_w, event=WOULD) if x.get("target_user") == VICTIM]
    c = [x for x in new_rows(before_c, event="access_change") if x.get("rule") == "AC-FLOW-BRANCH_SYNC"]
    R.check("FLOW01_a_derived_flow_is_one_summary_row_with_its_cause", {"would_refuse rows": len(w), "summary rows": len(c), "derived_from": (c[0].get("derived_from") if c else None)},
            {"would_refuse rows": 0, "summary rows": 1, "derived_from": f"test:{VICTIM}"})


def bench_row():
    """A bench write is allowed and logged (the console is the audit's own context), never a would_refuse."""
    before = names(event=WOULD)
    bench("frappe.client.set_value", kwargs={"doctype": "User", "name": VICTIM, "fieldname": "mobile_no", "value": "0133" + TAG})
    R.check("BENCH01_a_bench_write_is_not_a_would_refuse", len(new_rows(before, event=WOULD)), 0)


def false_positive_review():
    """Every would_refuse row of the whole run (all suites before this one included), grouped by rule and user, for the review before enforcement."""
    rows = sql("select rule, user, route, count(*) as n from `tabPARIS Audit Log` where event = %s group by rule, user, route order by n desc", [WOULD])
    for r in rows:
        info(f"WOULD_REFUSE rule={r.get('rule')} user={r.get('user')} route={r.get('route')} n={r.get('n')}")
    allowed = sql("select event, rule, user, count(*) as n from `tabPARIS Audit Log` where event in ('access_change','credential_change','credential_self','security_setting_change','customisation_change','reset_requested') group by event, rule, user order by n desc")
    for r in allowed:
        info(f"ACCESS_ROW event={r.get('event')} rule={r.get('rule')} user={r.get('user')} n={r.get('n')}")
    info(f"WOULD_REFUSE total groups {len(rows)}; ACCESS_ROW groups {len(allowed)}")
    R.check("FP01_the_false_positive_listing_was_produced", isinstance(rows, list) and isinstance(allowed, list), True)


def main():
    try:
        setup()
    except Exception as e:  # noqa: BLE001
        R.check("setup", f"error: {' '.join(str(e).split())[:400]}", "no error")
    for fn in (mig_01, au_02, au_07, byp_case, inventory, flow, bench_row, false_positive_review):
        try:
            fn()
        except Exception as e:  # noqa: BLE001 - any error is a FAIL of that test
            R.check(fn.__name__, f"error: {' '.join(str(e).split())[:400]}", "no error")
    try:
        teardown()
    except Exception:  # noqa: BLE001
        pass
    R.not_tested("MIG02_OAU_and_enforcement_cases", "the refusal itself, the method wrappers, the guest routes and the mode switch are WP3; this package refuses nothing")
    R.finish("paris_d041_wp2.json")


if __name__ == "__main__":
    main()
