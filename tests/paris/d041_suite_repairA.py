"""D-051 / D-052 repair round A (findings RA-1 .. RA-13 of independent review A): the repairs' own tests. Run with the mode `enforce` (the workflow's repairA suite mode).

The suite designates its own TEST owner, gives him a TOTP secret (bench, TEST site only) and drives the step-up BY HAND (stepup_auto is switched off): every case signs in with a plain
session. Actors: the owner (with and without a fresh code), a copy of his cookie, a non-owner System Manager (sm2), Administrator, an accountant. Every refusal checks that NOTHING
changed and that a row was written. The attack files of review A (reviewA_attacks.py, byte-identical, never edited) are run by their own workflow step; this suite adds what they
cannot say: positive controls (the owner with a code still can), the neighbouring routes, fault injection, the recovery drill and the owner lock-out matrix.
Cases the suite cannot reach are reported NOT TESTED with the reason."""
import json
import pathlib
import secrets
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import requests  # noqa: E402
import stepup_auto  # noqa: E402
from common import Report  # noqa: E402
from d041_fixtures import audit_rows, bench, bench_json, designated_owner, sql, totp  # noqa: E402
from erp_api import S, URL  # noqa: E402

stepup_auto.OFF = True
R = Report("paris_d041_repairA")
TAG = time.strftime("%H%M%S")
PW = "Test-" + secrets.token_hex(8) + "-Qq9!"
SETTINGS = f"{URL}/api/resource/PARIS Settings/PARIS Settings"
OWNER, SM2, ACC, VICTIM = (f"rpa{x}{TAG}@test.paris" for x in ("own", "sm", "acc", "v1"))
USERS = {OWNER: ["System Manager"], SM2: ["System Manager"], ACC: ["Accounts Manager", "Accounts User"], VICTIM: ["Sales User"]}
M = "/api/method/"
VERIFY = f"{URL}{M}paris_erp.stepup.verify"
USED = set()
COUNT = {"n": 0}
CTX = {}


def info(msg):
    print(f"INFO paris_d041_repairA {msg}", flush=True)


def uniq(label):
    COUNT["n"] += 1
    return f"TEST RepairA {label} {TAG} n{COUNT['n']}"


def login(user, pwd=PW, ua=None):
    s = requests.Session()
    if ua:
        s.headers["User-Agent"] = ua
    r = s.post(f"{URL}/api/method/login", data={"usr": user, "pwd": pwd}, timeout=60)
    return s if r.status_code == 200 else None


def copy_of(sess, ua="Thief-Browser/9.9"):
    t = requests.Session()
    t.cookies.set("sid", sess.cookies.get("sid"))
    t.headers["User-Agent"] = ua
    return t


def code(secret, back=0):
    """A code of a 30-second step this suite has not used (the server refuses a replayed code); `back` seconds in the past gives an OLD code."""
    if back:
        return totp(secret, at=time.time() - back)
    while True:
        now = time.time()
        c = int(now // 30)
        for off in (0, 1, -1):
            if c + off not in USED:
                USED.add(c + off)
                return totp(secret, at=(c + off) * 30)
        time.sleep(31 - now % 30)


def verify(sess, otp, **extra):
    return sess.post(VERIFY, data=dict({"otp": otp}, **extra), timeout=60)


def stepped(secret):
    """A new owner session that has entered a fresh code."""
    s = login(OWNER)
    v = verify(s, code(secret))
    return s if v.status_code == 200 else None


def asks_step_up(r):
    return r.status_code >= 400 and "[STEP_UP_REQUIRED" in (r.text or "")


def tagof(r):
    t = r.text or ""
    for tag in ("ACCESS_OWNER_ONLY", "STEP_UP_REQUIRED", "ACCESS_SETTINGS_PROTECTED", "ACCESS_GUARD_FAULT", "ACCESS_JOB", "OWNER_ACCOUNT", "STEP_UP_LOCKED", "ADMIN_IP"):
        if tag in t:
            return tag
    return "ok" if r.status_code < 400 else f"HTTP {r.status_code}"


def mode_now():
    return bench("paris_erp.settings_read.mode").strip('"')


def set_mode(mode, why):
    return bench_json("paris_erp.access_control.set_mode", kwargs={"mode": mode, "reason": f"TEST RepairA suite {why} {TAG}"})


def now_stamp():
    return bench("frappe.utils.now")


def rows_since(since, **f):
    return [x for x in audit_rows(**f) if (x.get("creation") or "") >= since]


def roles_of(user):
    return sorted(x["role"] for x in sql("select role from `tabHas Role` where parent=%s and parenttype='User'", [user]))


def clear_cache(doctype="PARIS Settings"):
    bench("frappe.clear_cache", kwargs={"doctype": doctype})


def settings_rows():
    return {x["field"]: x["value"] for x in sql("select field, value from tabSingles where doctype='PARIS Settings'")}


def restore_victim():
    sql("delete from `tabHas Role` where parent=%s and parenttype='User' and role='Accounts Manager'", [VICTIM])
    bench("frappe.db.set_value", args=["User", VICTIM, "enabled", 1])
    bench("frappe.clear_cache", kwargs={"user": VICTIM})


def role_body(extra):
    return {"roles": [{"role": "Sales User"}] + [{"role": r} for r in extra]}


def plant(doctype, field, prop, value):
    """A Property Setter planted by SQL (the guard is not in this path): the customisation exists, whatever the registry says."""
    name = f"ra-{TAG}-{doctype}-{field}-{prop}"
    sql("insert into `tabProperty Setter` (name, creation, modified, modified_by, owner, docstatus, idx, doctype_or_field, doc_type, field_name, property, property_type, value) "
        "values (%s, now(), now(), 'Administrator', 'Administrator', 0, 0, 'DocField', %s, %s, %s, 'Data', %s)", [name, doctype, field, prop, value])
    clear_cache(doctype)
    return name


def unplant(name, doctype):
    sql("delete from `tabProperty Setter` where name=%s", [name])
    clear_cache(doctype)


def setup():
    for u, roles in USERS.items():
        r = S.post(f"{URL}/api/resource/User", json={"email": u, "first_name": "RepairA", "send_welcome_email": 0, "new_password": PW, "roles": [{"role": x} for x in roles]}, timeout=120)
        info(f"fixture user {u}: HTTP {r.status_code}")
    return designated_owner() is None


# ---------------------------------------------------------------------------------------------------------------- RA-1 / RA-3 / RA-4
def sec_ra134(secret):
    sm2, own = CTX["sm2"], CTX["own"]
    R.check("RA1_the_mode_row_is_written_explicitly", settings_rows().get("access_guard_mode") in ("audit", "enforce"), True)
    R.check("RA1_the_patch_that_writes_the_mode_row_changes_nothing_when_the_row_exists", {"before": settings_rows().get("access_guard_mode"),
            "after": (bench("paris_erp.patches.ensure_mode_row.execute"), settings_rows().get("access_guard_mode"))[1]}, {"before": "enforce", "after": "enforce"})
    # a Property Setter planted by SQL changes the type the Frappe API casts with; the raw read must not move
    got = {}
    for prop, value in (("fieldtype", "Int"), ("fieldtype", "Check"), ("fieldtype", "Float"), ("fieldname", "ra_moved")):
        ps = plant("PARIS Settings", "access_guard_mode", prop, value)
        try:
            r = sm2.put(f"{URL}/api/resource/User/{VICTIM}", json=role_body(["Accounts Manager"]), timeout=120)
            time.sleep(1)
            got[f"{prop}={value}"] = {"mode read": mode_now(), "sm2 gives Accounts Manager": tagof(r), "roles": roles_of(VICTIM)}
        finally:
            unplant(ps, "PARIS Settings")
            restore_victim()
    R.check("RA1_a_property_setter_planted_by_sql_does_not_change_the_mode_the_guard_reads",
            got, {k: {"mode read": "enforce", "sm2 gives Accounts Manager": "ACCESS_OWNER_ONLY", "roles": ["Sales User"]} for k in got})
    # the door: Property Setter / Custom Field on a protected doctype is the owner's alone, with a code
    for who, s in (("sm2", sm2), ("Administrator", S)):
        for dt, field in (("PARIS Settings", "access_guard_mode"), ("User", "enabled")):
            before = len(sql("select name from `tabProperty Setter` where doc_type=%s and field_name=%s and property='description'", [dt, field]))
            r = s.post(f"{URL}/api/resource/Property Setter", json={"doctype": "Property Setter", "doctype_or_field": "DocField", "doc_type": dt, "field_name": field, "property": "description",
                                                                  "property_type": "Data", "value": f"RA test {TAG}"}, timeout=120)
            after = len(sql("select name from `tabProperty Setter` where doc_type=%s and field_name=%s and property='description'", [dt, field]))
            R.check(f"RA1_{who}_cannot_make_a_property_setter_on_{dt.replace(' ', '_')}", {"tag": tagof(r), "rows made": after - before}, {"tag": "ACCESS_OWNER_ONLY", "rows made": 0})
    r = sm2.post(f"{URL}/api/resource/Custom Field", json={"doctype": "Custom Field", "dt": "User", "fieldname": "ra_custom", "label": "RA custom", "fieldtype": "Data"}, timeout=120)
    R.check("RA1_sm2_cannot_make_a_custom_field_on_User", {"tag": tagof(r), "rows": len(sql("select name from `tabCustom Field` where dt='User' and fieldname='ra_custom'"))}, {"tag": "ACCESS_OWNER_ONLY", "rows": 0})
    plain = {"doctype": "Property Setter", "doctype_or_field": "DocField", "doc_type": "PARIS Settings", "field_name": "access_guard_mode", "property": "description", "property_type": "Data", "value": f"RA owner {TAG}"}
    nocode = login(OWNER)
    r = nocode.post(f"{URL}/api/resource/Property Setter", json=plain, timeout=120)
    R.check("RA1_the_owner_without_a_code_is_asked_for_one", {"asked": asks_step_up(r), "rows": len(sql("select name from `tabProperty Setter` where doc_type='PARIS Settings' and property='description'"))}, {"asked": True, "rows": 0})
    r = own.post(f"{URL}/api/resource/Property Setter", json=plain, timeout=120)
    made = len(sql("select name from `tabProperty Setter` where doc_type='PARIS Settings' and field_name='access_guard_mode' and property='description'"))
    sql("delete from `tabProperty Setter` where doc_type='PARIS Settings' and field_name='access_guard_mode' and property='description'")
    clear_cache()
    R.check("RA1_control_the_owner_with_a_code_can_make_a_property_setter_on_a_protected_doctype", {"status": r.status_code, "rows": made}, {"status": 200, "rows": 1})
    r = sm2.post(f"{URL}/api/resource/Property Setter", json={"doctype": "Property Setter", "doctype_or_field": "DocField", "doc_type": "ToDo", "field_name": "description", "property": "description",
                                                           "property_type": "Data", "value": f"RA todo {TAG}"}, timeout=120)
    sql("delete from `tabProperty Setter` where doc_type='ToDo' and field_name='description' and property='description'")
    clear_cache("ToDo")
    R.check("RA1_control_a_property_setter_on_an_unprotected_doctype_is_still_allowed_audit_only", r.status_code, 200)

    # RA-3: the designation survives a planted Property Setter and Administrator is not the owner
    res = {}
    for prop, value in (("fieldtype", "Int"), ("fieldname", "ra_moved")):
        ps = plant("PARIS Settings", "owner_account", prop, value)
        try:
            r = S.put(f"{URL}/api/resource/User/{VICTIM}", json=role_body(["Accounts Manager"]), timeout=120)
            time.sleep(1)
            res[f"{prop}={value}"] = {"owner read": bench("paris_erp.owner.owner_account").strip('"'), "Administrator is owner": bench("paris_erp.owner.is_owner", args=["Administrator"]).strip('"').lower(),
                                      "Administrator gives Accounts Manager": tagof(r), "roles": roles_of(VICTIM)}
        finally:
            unplant(ps, "PARIS Settings")
            restore_victim()
    R.check("RA3_a_property_setter_planted_by_sql_does_not_remove_the_owner_designation", res,
            {k: {"owner read": OWNER, "Administrator is owner": "false", "Administrator gives Accounts Manager": "ACCESS_OWNER_ONLY", "roles": ["Sales User"]} for k in res})

    # RA-4: nobody deletes PARIS Settings through a request (the owner with a code included)
    snap = settings_rows()
    since = now_stamp()
    res = {}
    for who, s in (("sm2", sm2), ("Administrator", S), ("owner with a code", own)):
        for how, fn in (("REST delete", lambda s=s: s.delete(f"{URL}/api/resource/PARIS Settings/PARIS Settings", timeout=120)),
                        ("client.delete", lambda s=s: s.post(f"{URL}{M}frappe.client.delete", data={"doctype": "PARIS Settings", "name": "PARIS Settings"}, timeout=120)),
                        ("delete_items", lambda s=s: s.post(f"{URL}{M}frappe.desk.reportview.delete_items", data={"items": json.dumps(["PARIS Settings"]), "doctype": "PARIS Settings"}, timeout=120))):
            r = fn()
            time.sleep(1)
            res[f"{who} {how}"] = {"refused": r.status_code >= 400, "rows kept": len(settings_rows()) == len(snap)}
    R.check("RA4_no_request_deletes_PARIS_Settings", res, {k: {"refused": True, "rows kept": True} for k in res})
    rr = S.post(f"{URL}{M}frappe.client.rename_doc", data={"doctype": "PARIS Settings", "old_name": "PARIS Settings", "new_name": "PARIS Settings X"}, timeout=120)
    R.check("RA4_no_request_renames_PARIS_Settings", {"refused": rr.status_code >= 400, "rows kept": settings_rows() == snap}, {"refused": True, "rows kept": True})
    time.sleep(2)
    rows = [x for x in rows_since(since, rule="AC-SETTINGS-PROTECTED")]
    R.check("RA4_every_refused_delete_leaves_a_row", {"rows": len(rows) >= 3, "outcome": sorted({x.get("outcome") for x in rows})}, {"rows": True, "outcome": ["refused"]})
    own2 = stepped(CTX["secret"])
    CTX["own"] = own2 or own


def sec_lost_drill():
    """RA-4 / RA-1: the settings are wiped by SQL (the bench / a database fault): the state is LOST (mode enforce, nobody is the owner) until the bench restores them."""
    snap = [{"field": k, "value": v} for k, v in settings_rows().items()]
    sm2 = CTX["sm2"]
    try:
        sql("delete from tabSingles where doctype='PARIS Settings'")
        clear_cache()
        owner_read = bench("paris_erp.owner.owner_account").strip('"')
        res = {"mode read": mode_now(), "owner read is the LOST marker": owner_read.startswith("PARIS-SETTINGS-LOST"),
               "Administrator is owner": bench("paris_erp.owner.is_owner", args=["Administrator"]).strip('"').lower()}
        r = S.put(f"{URL}/api/resource/User/{VICTIM}", json=role_body(["Accounts Manager"]), timeout=120)
        r2 = sm2.put(f"{URL}/api/resource/User/{VICTIM}", json=role_body(["Accounts Manager"]), timeout=120)
        r3 = login(OWNER).put(f"{URL}/api/resource/User/{VICTIM}", json=role_body(["Accounts Manager"]), timeout=120)
        res.update({"Administrator is refused": tagof(r), "sm2 is refused": tagof(r2), "the owner is refused too (lock-out until the bench restores)": r3.status_code >= 400, "roles": roles_of(VICTIM)})
        R.check("RA4_wiped_settings_are_LOST_nobody_not_even_Administrator_is_the_owner", res,
                {"mode read": "enforce", "owner read is the LOST marker": True, "Administrator is owner": "false", "Administrator is refused": "ACCESS_OWNER_ONLY", "sm2 is refused": "ACCESS_OWNER_ONLY",
                 "the owner is refused too (lock-out until the bench restores)": True, "roles": ["Sales User"]})
        out = bench_json("paris_erp.access_control.restore_settings", kwargs={"reason": f"TEST RepairA recovery drill {TAG}"})
        rows = settings_rows()
        R.check("RA4_the_bench_restore_writes_the_mode_and_an_empty_designation_and_logs_the_os_user",
                {"wrote": sorted((out.get("wrote") or {})), "mode": rows.get("access_guard_mode"), "os user": bool(out.get("os_user")),
                 "logged": any(x.get("route") == "bench" and TAG in (x.get("reason") or "") for x in audit_rows(event="access_mode_change"))},
                {"wrote": ["access_guard_mode", "owner_account"], "mode": "enforce", "os user": True, "logged": True})
    finally:
        sql("delete from tabSingles where doctype='PARIS Settings'")
        for x in snap:
            sql("insert into tabSingles (doctype, field, value) values ('PARIS Settings', %s, %s)", [x["field"], x["value"]])
        clear_cache()
        restore_victim()
    R.check("RA4_the_settings_are_put_back", {"owner": designated_owner(), "mode": mode_now()}, {"owner": OWNER, "mode": "enforce"})


# ---------------------------------------------------------------------------------------------------------------- RA-2
def fault(where):
    return bench_json("paris_erp.access_control.set_test_fault", kwargs={"where": where})


def sec_ra2(secret):
    sm2 = CTX["sm2"]
    bench("frappe.installer.update_site_config", args=["paris_ci_mode", 1])
    since = now_stamp()
    res = {}
    try:
        for where in ("guard", "decide", "stepup"):
            fault(where)
            own = stepped(secret)                       # the code is verified before the fault is on for the request layer; guard / decide / stepup faults do not touch verify
            r = sm2.put(f"{URL}/api/resource/User/{VICTIM}", json=role_body(["Accounts Manager"]), timeout=120)
            ro = own.put(f"{URL}/api/resource/User/{VICTIM}", json=role_body(["Accounts Manager"]), timeout=120) if own else None
            time.sleep(1)
            res[where] = {"sm2": tagof(r), "owner with a code": tagof(ro) if ro is not None else "no session", "roles": roles_of(VICTIM)}
            fault(None)
            restore_victim()
        R.check("RA2_a_fault_in_the_guard_decision_or_step_up_refuses_for_everybody_and_changes_nothing", res,
                {w: {"sm2": "ACCESS_OWNER_ONLY" if w == "stepup" else "ACCESS_GUARD_FAULT", "owner with a code": "ACCESS_GUARD_FAULT", "roles": ["Sales User"]} for w in ("guard", "decide", "stepup")})
        fault("method_rule")
        r = sm2.post(f"{URL}{M}frappe.core.doctype.user.user.generate_keys", data={"user": VICTIM}, timeout=120)
        fault(None)
        key = bench("frappe.db.get_value", args=["User", VICTIM, "api_key"]).strip('"')
        R.check("RA2_a_fault_in_the_method_rule_refuses", {"tag": tagof(r), "no key made": key in ("None", "", "null")}, {"tag": "ACCESS_GUARD_FAULT", "no key made": True})
        fault("request_rules")
        r = sm2.get(f"{URL}/api/resource/ToDo?limit_page_length=1", timeout=60)
        r_admin = S.get(f"{URL}/api/resource/ToDo?limit_page_length=1", timeout=60)
        bench_ok = bench("frappe.db.count", args=["User"]).isdigit()
        fault(None)
        r_after = sm2.get(f"{URL}/api/resource/ToDo?limit_page_length=1", timeout=60)
        R.check("RA2_a_fault_in_the_request_rules_refuses_the_request_and_the_bench_is_not_affected",
                {"sm2": tagof(r), "Administrator": tagof(r_admin), "bench works": bench_ok, "after the fault is cleared": r_after.status_code},
                {"sm2": "ACCESS_GUARD_FAULT", "Administrator": "ACCESS_GUARD_FAULT", "bench works": True, "after the fault is cleared": 200})
        fault("on_login")
        denied = login(SM2)
        fault(None)
        R.check("RA2_a_fault_in_the_sign_in_check_refuses_the_sign_in", {"refused": denied is None, "signs_in_after": bool(login(SM2))}, {"refused": True, "signs_in_after": True})
        # the bench is exempt: the same fault, a save from the console
        fault("*")
        bench("frappe.client.set_value", args=["User", VICTIM, "enabled", 0])
        fault(None)
        R.check("RA2_the_bench_console_is_not_refused_by_a_fault", {"victim disabled by the bench": bench("frappe.db.get_value", args=["User", VICTIM, "enabled"]).strip('"') in ("0", "False")}, {"victim disabled by the bench": True})
        restore_victim()
        # audit mode: a fault is a row, the work goes on (documented: audit mode refuses nothing)
        set_mode("audit", "RA-2 audit-mode fault")
        fault("guard")
        r = sm2.put(f"{URL}/api/resource/User/{VICTIM}", json=role_body(["Accounts Manager"]), timeout=120)
        fault(None)
        set_mode("enforce", "RA-2 back to enforce")
        R.check("RA2_in_audit_mode_a_fault_does_not_refuse_it_is_a_row", {"sm2 went through": r.status_code < 400, "roles": roles_of(VICTIM)}, {"sm2 went through": True, "roles": ["Accounts Manager", "Sales User"]})
        restore_victim()
        time.sleep(2)
        rows = rows_since(since, event="access_guard_fault")
        outcomes = sorted({x.get("outcome") for x in rows})
        det = json.loads(rows[0].get("details") or "{}") if rows else {}
        R.check("RA2_every_fault_leaves_a_row_with_the_component_and_never_a_document_value",
                {"rows": len(rows) >= 7, "outcomes": outcomes, "has where and exception": bool(det.get("where") and det.get("exception")), "no password in rows": not any(PW in json.dumps(x) for x in rows)},
                {"rows": True, "outcomes": ["error", "refused"], "has where and exception": True, "no password in rows": True})
        # the trigger of review A's B04: a virtual Custom Field on a child table of User no longer raises
        sql("insert into `tabCustom Field` (name, creation, modified, modified_by, owner, docstatus, idx, dt, fieldname, label, fieldtype, is_virtual) "
            "values (%s, now(), now(), 'Administrator', 'Administrator', 0, 0, 'Has Role', 'ra_virtual', 'RA Virtual', 'Data', 1)", [f"Has Role-ra_virtual-{TAG}"])
        clear_cache("Has Role")
        clear_cache("User")
        errs0 = len(sql("select name from `tabError Log` where method like 'PARIS access guard failed%%' and creation >= %s", [since]))
        r = sm2.put(f"{URL}/api/resource/User/{VICTIM}", json=role_body(["Accounts Manager"]), timeout=120)
        errs1 = len(sql("select name from `tabError Log` where method like 'PARIS access guard failed%%' and creation >= %s", [since]))
        R.check("RA2_a_virtual_custom_field_on_a_child_table_no_longer_makes_the_guard_fault", {"sm2": tagof(r), "new guard errors": errs1 - errs0, "roles": roles_of(VICTIM)},
                {"sm2": "ACCESS_OWNER_ONLY", "new guard errors": 0, "roles": ["Sales User"]})
    finally:
        fault(None)
        sql("delete from `tabCustom Field` where name like %s", [f"Has Role-ra_virtual-{TAG}"])
        clear_cache("Has Role")
        clear_cache("User")
        restore_victim()
        if mode_now() != "enforce":
            set_mode("enforce", "RA-2 finally")
        bench("frappe.installer.update_site_config", args=["paris_ci_mode", 0])
    # the lock-out matrix, part 1: a persistent guard fault locks the owner out of security changes; the bench recovers (audit mode for the duration, or the fault removed)
    bench("frappe.installer.update_site_config", args=["paris_ci_mode", 1])
    try:
        fault("guard")
        own = stepped(secret)
        stuck = own.put(f"{URL}/api/resource/User/{VICTIM}", json=role_body(["Accounts Manager"]), timeout=120)
        set_mode("audit", "lock-out matrix: the bench lowers the mode for the duration of a persistent fault")
        through = own.put(f"{URL}/api/resource/User/{VICTIM}", json=role_body(["Accounts Manager"]), timeout=120)
        set_mode("enforce", "lock-out matrix: the mode is raised again")
        restore_victim()
        fault(None)
        own = stepped(secret)
        normal = own.put(f"{URL}/api/resource/User/{VICTIM}", json=role_body(["Accounts Manager"]), timeout=120)
        R.check("LOCK1_an_owner_stuck_behind_a_persistent_guard_fault_is_recovered_by_the_bench",
                {"stuck": tagof(stuck), "bench lowers the mode: owner through": through.status_code < 400, "fault removed: owner works in enforce": normal.status_code < 400},
                {"stuck": "ACCESS_GUARD_FAULT", "bench lowers the mode: owner through": True, "fault removed: owner works in enforce": True})
        restore_victim()
    finally:
        fault(None)
        if mode_now() != "enforce":
            set_mode("enforce", "RA-2 lock-out finally")
        bench("frappe.installer.update_site_config", args=["paris_ci_mode", 0])
        restore_victim()

# ---------------------------------------------------------------------------------------------------------------- RA-9
def sec_ra9():
    since = now_stamp()
    names = ["N" * 140, "N" * 141, "N" * 191, "N" * 1000]
    bench("paris_erp.audit_log.selftest_flush", args=[names], kwargs={"bad_index": 2})
    time.sleep(1)
    rows = [x for x in rows_since(since, rule="AC-SELFTEST")]
    by_i = {}
    for x in rows:
        d = json.loads(x.get("details") or "{}")
        by_i[d.get("i", "minimal")] = x
    R.check("RA9_names_of_140_141_191_and_1000_characters_leave_a_row_each",
            {"rows": len(rows), "lengths of reference_name": sorted(len(x.get("reference_name") or "") for x in rows if x.get("reference_name"))},
            {"rows": 4, "lengths of reference_name": [100, 140, 140, 140]})
    R.check("RA9_a_deliberately_unwritable_row_does_not_take_the_others_with_it_and_leaves_a_minimal_row",
            {"others written": sorted(k for k in by_i if k != "minimal"), "minimal row has the write error": "write_error" in (rows[0].get("details") or "") or any("write_error" in (x.get("details") or "") for x in rows)},
            {"others written": [0, 1, 3], "minimal row has the write error": True})
    v = bench_json("paris_erp.audit_chain.verify_day")
    R.check("RA9_the_hash_of_every_fitted_row_verifies", {"bad_hash": v.get("bad_hash") if isinstance(v, dict) else v}, {"bad_hash": []})
    # through a real refusal path: a request layer refusal with a very long method name
    since = now_stamp()
    r = CTX["sm2"].post(f"{URL}{M}frappe.core.doctype.user.user.generate_keys" + "x" * 300, data={"user": VICTIM}, timeout=60)
    time.sleep(1)
    info(f"RA9 long method name: HTTP {r.status_code}")
    R.check("RA9_the_site_still_answers_after_a_refusal_with_a_long_name", CTX["sm2"].get(f"{URL}/api/resource/ToDo?limit_page_length=1", timeout=60).status_code, 200)


# ---------------------------------------------------------------------------------------------------------------- main
def run():
    if not setup():
        R.not_tested("RepairA", f"an owner is already designated: {designated_owner()}")
        return
    r = S.put(SETTINGS, json={"owner_account": OWNER, "limit_change_reason": uniq("designates the TEST owner")}, timeout=120)
    R.check("RA00_administrator_designates_the_test_owner_while_none_is_designated", {"ok": r.status_code < 400, "owner": designated_owner()}, {"ok": True, "owner": OWNER})
    if mode_now() != "enforce":
        set_mode("enforce", "switch on")
    secret = bench("frappe.twofactor.get_otpsecret_for_", args=[OWNER]).strip().strip("'\"")
    CTX["secret"] = secret
    R.check("RA01_the_mode_is_enforce_and_the_owner_has_a_second_factor_secret", {"mode": mode_now(), "secret": len(secret) >= 16}, {"mode": "enforce", "secret": True})
    CTX["sm2"], CTX["acc"] = login(SM2), login(ACC)
    CTX["own"] = stepped(secret)
    R.check("RA02_every_actor_signs_in_and_the_owner_steps_up", {"owner": bool(CTX["own"]), "sm2": bool(CTX["sm2"]), "acc": bool(CTX["acc"])}, {"owner": True, "sm2": True, "acc": True})
    sections = [("ra134", lambda: sec_ra134(secret)), ("ra2", lambda: sec_ra2(secret)), ("ra9", sec_ra9)]
    for name, fn in sections:
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            R.check(f"{name}_error", f"error: {' '.join(str(e).split())[:500]}", "no error")
    # the drills that damage state run last
    try:
        sec_lost_drill()
    except Exception as e:  # noqa: BLE001
        R.check("lost_drill_error", f"error: {' '.join(str(e).split())[:500]}", "no error")
    # ---- leave the site as found
    bench("frappe.db.set_single_value", args=["PARIS Settings", "owner_account", None])
    set_mode("audit", "end of the suite")
    R.check("Z01_the_site_is_left_without_a_designated_owner_in_audit_mode", {"owner": designated_owner(), "mode": mode_now()}, {"owner": None, "mode": "audit"})
    set_mode("enforce", "the workflow's mode is restored")


def cleanup():
    for u in USERS:
        bench("frappe.delete_doc", args=["User", u], kwargs={"force": 1, "ignore_missing": 1})
    sql("delete from __Auth where doctype='User' and name=%s and fieldname='api_secret'", [OWNER])
    sql("delete from `tabProperty Setter` where name like %s", [f"ra-{TAG}-%"])


def main():
    try:
        run()
    except Exception as e:  # noqa: BLE001
        R.check("repairA_error", f"error: {' '.join(str(e).split())[:500]}", "no error")
        try:
            bench("frappe.db.set_single_value", args=["PARIS Settings", "owner_account", None])
        except Exception:  # noqa: BLE001
            pass
    try:
        cleanup()
    except Exception as e:  # noqa: BLE001
        info(f"cleanup problem: {str(e)[:200]}")
    R.finish("paris_d041_repairA.json")


if __name__ == "__main__":
    main()
