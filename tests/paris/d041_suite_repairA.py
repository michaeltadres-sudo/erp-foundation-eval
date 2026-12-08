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
import emergency_harness as EH  # noqa: E402
import stepup_auto  # noqa: E402
from common import Report  # noqa: E402
from d041_fixtures import audit_rows, bench, bench_json, compose, designated_owner, sql, totp  # noqa: E402
from erp_api import S, URL  # noqa: E402

stepup_auto.OFF = True
R = Report("paris_d041_repairA")
TAG = time.strftime("%H%M%S")
PW = "Test-" + secrets.token_hex(8) + "-Qq9!"
SETTINGS = f"{URL}/api/resource/PARIS Settings/PARIS Settings"
OWNER, SM2, ACC, VICTIM, CASH = (f"rpa{x}{TAG}@test.paris" for x in ("own", "sm", "acc", "v1", "cash"))
ORDINARY = ["Accounts Manager", "Stock Manager", "Purchase Manager", "Sales Manager", "Item Manager", "Script Manager"]      # the ordinary roles a manager has: the permission engine of Frappe does not decide these tests
USERS = {OWNER: ["System Manager"] + ORDINARY, SM2: ["System Manager"] + ORDINARY, CASH: ["PARIS Cashier"], ACC: ["Accounts Manager", "Accounts User"], VICTIM: ["Sales User"]}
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
            if c + off not in USED and (secret, c + off) not in stepup_auto._used:      # D-066 harness: one register with the emergency harness
                USED.add(c + off)
                stepup_auto._used.add((secret, c + off))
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


def why(label, r, force=False):
    """Diagnostic line for a response that carries none of our tags (who refused it?)."""
    if r is not None and r.status_code >= 400 and (force or tagof(r).startswith("HTTP")):
        info(f"{label}: HTTP {r.status_code} {(r.text or '')[:260]!r}")
        try:
            info(f"{label}: traceback tail {str(r.json().get('exc'))[-900:]!r}")
        except Exception:  # noqa: BLE001
            pass


def mode_now():
    return bench("paris_erp.settings_read.mode").strip('"')


def set_mode(mode, why):
    """D-066 (policy edit of the harness): raising acts at once; lowering is a request approved by the TEST emergency approver's passkey (the real path)."""
    if mode == "audit":
        out = EH.lower("mode_audit", f"RepairA suite {why} {TAG}")
        return dict(out or {}, mode=bench("paris_erp.settings_read.mode").strip('"'))
    return bench_json("paris_erp.access_control.set_mode", kwargs={"mode": mode, "reason": f"TEST RepairA suite {why} {TAG}"})


def now_stamp():
    return bench("frappe.utils.now")


def truth(out):
    """bench execute prints nothing for a falsy result (rc=0): read it as false."""
    return "true" if str(out).strip().strip('"').lower() == "true" else "false"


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


GRANTED = []


def grant(doctype, roles=("System Manager", "Accounts Manager")):
    """Frappe's own permission engine refuses a non-Administrator on some doctypes before our rule is reached. To prove OUR rule the fixtures are given full rights on the doctype
    (Custom DocPerm rows written by SQL from the test, removed in ungrant_all); then only the owner-only rule stands between them and the action."""
    for role in roles:
        name = f"ra-{TAG}-{doctype}-{role}".replace(" ", "-")
        out_ = bench("frappe.db.sql", args=["insert into `tabCustom DocPerm` (name, creation, modified, modified_by, owner, docstatus, idx, parent, role, permlevel, `read`, `write`, `create`, `delete`, `share`, `export`, `report`) "
            "values (%s, now(), now(), 'Administrator', 'Administrator', 0, 0, %s, %s, 0, 1, 1, 1, 1, 1, 1, 1)", [name, doctype, role]])
        info(f"grant {doctype} to {role}: bench says {out_[:120]!r}; rows now {len(sql('select name from `tabCustom DocPerm` where name=%s', [name]))}")
        GRANTED.append((name, doctype))
    clear_cache(doctype)


def granted(doctypes, fn):
    try:
        for dt in doctypes:
            grant(dt)
        return fn()
    finally:
        ungrant_all()


def ungrant_all():
    for name, doctype in GRANTED:
        sql("delete from `tabCustom DocPerm` where name=%s", [name])
        clear_cache(doctype)
    GRANTED.clear()


def setup():
    have = {x["name"] for x in sql("select name from tabRole")}
    info("roles missing on this site (left out of the fixtures): " + ", ".join(sorted({r for rs in USERS.values() for r in rs} - have)))
    for u, roles in USERS.items():
        roles = [r for r in roles if r in have]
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
            res[f"{prop}={value}"] = {"owner read": bench("paris_erp.owner.owner_account").strip('"'), "Administrator is owner": truth(bench("paris_erp.owner.is_owner", args=["Administrator"])),
                                      "Administrator gives Accounts Manager": tagof(r), "roles": roles_of(VICTIM)}
        finally:
            unplant(ps, "PARIS Settings")
            restore_victim()
    R.check("RA3_a_property_setter_planted_by_sql_does_not_remove_the_owner_designation", res,
            {k: {"owner read": OWNER, "Administrator is owner": "false", "Administrator gives Accounts Manager": "ACCESS_OWNER_ONLY", "roles": ["Sales User"]} for k in res})
    # drill (docs/PARIS_WP3_ROLLBACK.md): a Property Setter planted on a protected doctype is removed from the bench, which no guard stands in front of
    ps = plant("PARIS Settings", "owner_account", "reqd", "0")
    found = len(sql("select name from `tabProperty Setter` where name=%s", [ps]))
    bench("frappe.delete_doc", kwargs={"doctype": "Property Setter", "name": ps, "force": 1})
    clear_cache()
    R.check("DRILL1_a_planted_property_setter_is_removed_from_the_bench", {"planted": found, "left": len(sql("select name from `tabProperty Setter` where name=%s", [ps]))}, {"planted": 1, "left": 0})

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
            info(f"RA4 {who} {how}: HTTP {r.status_code} {r.text[:100]!r}")
            # Frappe's own permission check refuses first (PARIS Settings grants no delete); the bulk route answers 200 and skips the record: the proof is that the rows are still there
            res[f"{who} {how}"] = {"settings kept": len(settings_rows()) == len(snap)}
    R.check("RA4_no_request_deletes_PARIS_Settings", res, {k: {"settings kept": True} for k in res})
    # the second layer (AC-SETTINGS-PROTECTED on_trash) is reached only by code that skips permissions: a background job does exactly that
    since_job = now_stamp()
    bench("frappe.enqueue", kwargs={"method": "frappe.delete_doc", "queue": "short", "enqueue_after_commit": True, "doctype": "PARIS Settings", "name": "PARIS Settings", "ignore_permissions": True})
    job_rows = []
    for _ in range(20):
        time.sleep(3)
        job_rows = rows_since(since_job, rule="AC-SETTINGS-PROTECTED")
        if job_rows:
            break
    R.check("RA4_a_delete_that_skips_permissions_in_a_job_is_refused_for_everybody_and_leaves_a_row",
            {"rows": len(job_rows) >= 1, "outcome": sorted({x.get("outcome") for x in job_rows}), "settings kept": len(settings_rows()) == len(snap)}, {"rows": True, "outcome": ["refused"], "settings kept": True})
    rr = S.post(f"{URL}{M}frappe.client.rename_doc", data={"doctype": "PARIS Settings", "old_name": "PARIS Settings", "new_name": "PARIS Settings X"}, timeout=120)
    R.check("RA4_no_request_renames_PARIS_Settings", {"refused": rr.status_code >= 400, "rows kept": settings_rows() == snap}, {"refused": True, "rows kept": True})
    time.sleep(2)
    rows = [x for x in rows_since(since, rule="AC-SETTINGS-PROTECTED")]
    R.check("RA4_every_refused_rename_leaves_a_row", {"rows": len(rows) >= 1, "outcome": sorted({x.get("outcome") for x in rows})}, {"rows": True, "outcome": ["refused"]})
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
               "Administrator is owner": truth(bench("paris_erp.owner.is_owner", args=["Administrator"]))}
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
        key = (sql("select api_key from tabUser where name=%s", [VICTIM]) or [{}])[0].get("api_key")
        R.check("RA2_a_fault_in_the_method_rule_refuses", {"tag": tagof(r), "no key made": not key}, {"tag": "ACCESS_GUARD_FAULT", "no key made": True})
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
        R.check("RA2_the_bench_console_is_not_refused_by_a_fault", {"victim disabled by the bench": str((sql("select enabled from tabUser where name=%s", [VICTIM]) or [{}])[0].get("enabled")) == "0"}, {"victim disabled by the bench": True})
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

# ---------------------------------------------------------------------------------------------------------------- RA-12 / RA-13
def enabled_of(user):
    return str((sql("select enabled from tabUser where name=%s", [user]) or [{}])[0].get("enabled"))


def n_devices():
    return len(sql("select name from `tabPARIS Owner Device` where user=%s and status='Active'", [OWNER]))


class Device:
    """D-062 harness change (policy edit, documented in docs/PARIS_REPAIR_ROUND_A2.md section 13): the owner's device is a PASSKEY (WebAuthn, ES256, user presence and
    verification) since WebCrypto browser keys are retired. The interface of the older v2 harness is kept: .kid, .register(...), .proof(method, url, body=, sess=, kid=,
    nonce=): the nonce is fetched from `sess` bound to THIS operation (method, path with query, body hash), the proof is a wa1 assertion over it. Assertions unchanged
    except where a case existed only for the v2 format (stale time -> a nonce bound to another operation)."""

    def __init__(self):
        import base64
        import hashlib
        import os
        from urllib.parse import urlsplit
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        self.priv = ec.generate_private_key(ec.SECP256R1())
        der = self.priv.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        self.pub = base64.b64encode(der).decode()
        self.kid = hashlib.sha256(der).hexdigest()[:32]
        self.cred = base64.urlsafe_b64encode(os.urandom(16)).rstrip(b"=").decode()
        self.count = 0
        self.rp = urlsplit(URL).hostname

    @staticmethod
    def _b64u(b):
        import base64
        return base64.urlsafe_b64encode(b).rstrip(b"=").decode()

    @staticmethod
    def _nonce(sess, op=None):
        data = {"count": 1}
        if op:
            data["op"] = op
        rr = sess.post(f"{URL}{M}paris_erp.stepup.nonce", data=data, timeout=60)
        try:
            return (rr.json().get("message") or {}).get("nonces", [None])[0]
        except ValueError:
            return None

    def _ad(self, flags, count=None):
        import hashlib
        if count is None:
            self.count += 1
            count = self.count
        return hashlib.sha256(self.rp.encode()).digest() + bytes([flags]) + count.to_bytes(4, "big")

    def _sign(self, ad, cdj):
        import hashlib
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec
        return self.priv.sign(ad + hashlib.sha256(cdj).digest(), ec.ECDSA(hashes.SHA256()))

    def register(self, sess, otp, label="CI device", signer=None):
        """register_passkey with the owner's code; `signer` = a passkey he already has (a new device is approved from an enrolled one)."""
        import hashlib
        from urllib.parse import urlencode
        n = self._nonce(sess)
        ad = self._ad(0x45, count=0)
        cdj = json.dumps({"type": "webauthn.create", "challenge": self._b64u(hashlib.sha256(f"paris-register-wa1|{n}".encode()).digest()), "origin": URL.rstrip("/"),
                          "crossOrigin": False}).encode()
        data = {"otp": otp, "nonce": n, "public_key": self.pub, "credential_id": self.cred, "authenticator_data": self._b64u(ad), "client_data_json": self._b64u(cdj), "label": label}
        url = f"{URL}{M}paris_erp.stepup.register_passkey"
        headers = {"Content-Type": "application/x-www-form-urlencoded"}
        body = urlencode(data).encode()
        if signer is not None:
            headers["X-Paris-Proof"] = signer.proof("POST", url, body=body, sess=sess)
        return sess.post(url, data=body, headers=headers, timeout=60)

    def proof(self, method, url, ts=None, nonce=None, kid=None, body=b"", sess=None, op=None):
        import hashlib
        from urllib.parse import unquote, urlsplit
        sp = urlsplit(url)
        target = unquote(sp.path) + ("?" + sp.query if sp.query else "")
        bsha = hashlib.sha256(body or b"").hexdigest()
        op = op or hashlib.sha256(f"{method.upper()}|{target}|{bsha}".encode()).hexdigest()[:32]
        if nonce is None and sess is not None:
            nonce = self._nonce(sess, op)
        nonce = nonce or secrets.token_urlsafe(24)
        kid = kid or self.kid
        ch = self._b64u(hashlib.sha256(f"paris-proof-wa1|{kid}|{nonce}|{op}|{method.upper()}|{target}|{bsha}".encode()).digest())
        ad = self._ad(0x05)
        cdj = json.dumps({"type": "webauthn.get", "challenge": ch, "origin": URL.rstrip("/"), "crossOrigin": False}).encode()
        return ".".join(["wa1", kid, nonce, self._b64u(ad), self._b64u(cdj), self._b64u(self._sign(ad, cdj))])


def _body(kw):
    """The exact bytes a request will carry (json= / data= encoded here, so that the signature covers them)."""
    from urllib.parse import urlencode
    if "json" in kw:
        return json.dumps(kw.pop("json")).encode(), {"Content-Type": "application/json"}
    if isinstance(kw.get("data"), dict):
        return urlencode(kw.pop("data")).encode(), {"Content-Type": "application/x-www-form-urlencoded"}
    return b"", {}


def signed(sess, dev, method, url, **kw):
    body, h = _body(kw)
    headers = dict(kw.pop("headers", {}), **h, **{"X-Paris-Proof": dev.proof(method, url, body=body, sess=sess)})
    return sess.request(method, url, headers=headers, data=body or None, timeout=120, **kw)


def with_proof(sess, method, url, header, **kw):
    body, h = _body(kw)
    return sess.request(method, url, headers=dict(h, **{"X-Paris-Proof": header}), data=body or None, timeout=60, **kw)


def sec_ra12(secret):
    # RA-12: the counters are atomic. 24 parallel wrong codes: at most five are judged, the rest are locked; two parallel uses of one valid code: one wins
    import threading
    own = login(OWNER)
    thief = copy_of(own)
    out = []

    def guess(i):
        r = verify(thief, f"{(i * 7919) % 1000000:06d}")
        out.append("BAD" if "STEP_UP_BAD_CODE" in (r.text or "") else "LOCKED" if "STEP_UP_LOCKED" in (r.text or "") else f"http{r.status_code}")
    th = [threading.Thread(target=guess, args=(i + 1,)) for i in range(24)]
    [t.start() for t in th]
    [t.join() for t in th]
    R.check("RA12_24_parallel_wrong_codes_judge_at_most_five_and_lock_the_rest", {"judged": out.count("BAD") <= 5, "locked": out.count("LOCKED") >= 19, "other": [x for x in out if x not in ("BAD", "LOCKED")]},
            {"judged": True, "locked": True, "other": []})
    bench("paris_erp.stepup.reset_attempts", args=[OWNER])
    c = code(secret)
    a, b = login(OWNER), login(OWNER)
    res = []
    th = [threading.Thread(target=lambda s=s: res.append(verify(s, c).status_code)) for s in (a, b)]
    [t.start() for t in th]
    [t.join() for t in th]
    res = sorted(res)
    R.check("RA12_two_parallel_uses_of_one_valid_code_one_wins", {"statuses": [res[0], res[1] >= 400]}, {"statuses": [200, True]})
    bench("paris_erp.stepup.reset_attempts", args=[OWNER])


def sec_ra13(secret):
    sm2 = CTX["sm2"]
    bench("paris_erp.stepup.revoke_all_devices", kwargs={"reason": f"TEST RepairA clean start {TAG}"})
    own = login(OWNER)
    d1 = Device()
    bench("frappe.installer.update_site_config", args=["paris_webauthn_origin", URL.rstrip("/")])      # D-062: passkeys of this origin
    reg = d1.register(own, code(secret), "CI device 1")
    R.check("RA13_the_owner_registers_his_first_device_with_a_code", {"status": reg.status_code, "devices": n_devices()}, {"status": 200, "devices": 1})
    for who, s_ in (("sm2", sm2), ("Administrator", S)):
        r = Device().register(s_, "000000", "intruder")
        w = s_.post(f"{URL}/api/resource/PARIS Owner Device", json={"kid": "x" * 32, "user": OWNER, "public_key": d1.pub, "status": "Active"}, timeout=60)
        R.check(f"RA13_{who}_cannot_register_a_device_or_write_one", {"register": tagof(r), "write refused": w.status_code >= 400, "devices": n_devices()}, {"register": "ACCESS_OWNER_ONLY", "write refused": True, "devices": 1})
    url = f"{URL}/api/resource/User/{VICTIM}"
    body = role_body(["Accounts Manager"])
    # E02b closed: a copy of the cookie from the same address with the same client string no longer inherits the code
    same = copy_of(own, ua=own.headers.get("User-Agent"))
    r = same.put(url, json=body, timeout=60)
    R.check("RA13_a_copied_cookie_with_the_same_client_string_no_longer_inherits_the_code", {"asked": asks_step_up(r), "device proof named": "DEVICE_PROOF_REQUIRED" in r.text, "roles": roles_of(VICTIM)},
            {"asked": True, "device proof named": True, "roles": ["Sales User"]})
    r = signed(own, d1, "PUT", url, json=body)
    ok_roles = roles_of(VICTIM)
    restore_victim()
    R.check("RA13_control_the_registered_device_acts_normally", {"status": r.status_code, "roles": ok_roles}, {"status": 200, "roles": ["Accounts Manager", "Sales User"]})
    # proofs that must not work
    other = Device()
    bb = json.dumps(body).encode()
    h_ok = d1.proof("PUT", url, body=bb, sess=own)
    cases = {
        # D-062 policy edit: a passkey proof carries no time (the v2 "stale time" case); its equivalent is a nonce bound to another operation
        "replayed proof": None, "stale time": lambda: d1.proof("PUT", url, nonce=Device._nonce(own, "0" * 32), body=bb),
        "other path": lambda: d1.proof("PUT", url + "x", body=bb, sess=own), "other method": lambda: d1.proof("POST", url, body=bb, sess=own),
        "key not registered": lambda: other.proof("PUT", url, body=bb, sess=own), "registered kid, foreign signature": lambda: other.proof("PUT", url, kid=d1.kid, body=bb, sess=own),
        "garbage": lambda: "a.b.c.d"}
    res = {}
    first = with_proof(own, "PUT", url, h_ok, json=body)
    restore_victim()
    replay = with_proof(own, "PUT", url, h_ok, json=body)
    res["replayed proof"] = (first.status_code, asks_step_up(replay))
    for k, mk in cases.items():
        if mk is None:
            continue
        r = with_proof(own, "PUT", url, mk(), json=body)
        res[k] = asks_step_up(r)
    R.check("RA13_bad_proofs_are_refused_and_nothing_changes", {"results": res, "roles": roles_of(VICTIM)},
            {"results": {"replayed proof": (200, True), "stale time": True, "other path": True, "other method": True, "key not registered": True, "registered kid, foreign signature": True, "garbage": True},
             "roles": ["Sales User"]})
    # a new session: the code cannot even be tried without the device
    new = login(OWNER)
    c = code(secret)
    r0 = verify(new, c)
    r1 = signed(new, d1, "POST", VERIFY, data={"otp": c})
    after = signed(new, d1, "PUT", url, json=body)
    restore_victim()
    R.check("RA13_the_code_is_not_judged_without_the_device_and_with_it_the_session_is_bound",
            {"without proof": "DEVICE_PROOF_REQUIRED" in r0.text, "the code was not burned (the same code works with the proof)": r1.status_code, "valid_seconds": (r1.json().get("message") or {}).get("valid_seconds") if r1.status_code == 200 else None,
             "acts with proof": after.status_code}, {"without proof": True, "the code was not burned (the same code works with the proof)": 200, "valid_seconds": 300, "acts with proof": 200})
    # a second device: approved from the first (a code, and a request signed by the first)
    d2 = Device()
    blind_reg = d2.register(login(OWNER), code(secret), "CI device 2")
    ok_reg = d2.register(own, code(secret), "CI device 2", signer=d1)
    R.check("RA13_a_new_device_is_approved_from_a_registered_one_only", {"without a registered device": "DEVICE_PROOF_REQUIRED" in blind_reg.text, "approved": ok_reg.status_code, "devices": n_devices()},
            {"without a registered device": True, "approved": 200, "devices": 2})
    rv = signed(own, d1, "POST", f"{URL}{M}paris_erp.stepup.revoke_device", data={"kid": d2.kid, "otp": code(secret)})
    gone = signed(own, d2, "PUT", url, json=body)
    R.check("RA13_a_revoked_device_is_refused", {"revoked": rv.status_code, "devices": n_devices(), "revoked device acts": gone.status_code < 400, "roles": roles_of(VICTIM)},
            {"revoked": 200, "devices": 1, "revoked device acts": False, "roles": ["Sales User"]})
    since = now_stamp()
    time.sleep(1)
    rows = [x for x in audit_rows(rule="AC-OWNER-DEVICE")]
    R.check("RA13_registrations_and_revocations_are_rows", sorted({x.get("event") for x in rows}), ["device_registered", "device_revoked"])
    # the lost device: the bench path
    ben = bench_json("paris_erp.stepup.revoke_all_devices", kwargs={"reason": f"TEST RepairA the device is lost {TAG}"})
    fresh_login = login(OWNER)
    v = verify(fresh_login, code(secret))
    act = fresh_login.put(url, json=body, timeout=60)
    restore_victim()
    lost_rows = [x for x in audit_rows(event="device_revoked") if x.get("route") == "bench" and TAG in (x.get("reason") or "")]
    R.check("RA13_lost_device_the_bench_revokes_all_and_the_owner_is_back_to_code_only",
            {"revoked": sorted(ben.get("revoked") or []) == [d1.kid], "os user logged": bool(lost_rows) and bool(json.loads(lost_rows[0].get("details") or "{}").get("os_user")), "devices": n_devices(),
             "verify": v.status_code, "act": act.status_code}, {"revoked": True, "os user logged": True, "devices": 0, "verify": 200, "act": 200})
    del since


def sec_browser(secret):
    # D-062 policy edit (documented, docs/PARIS_REPAIR_ROUND_A2.md section 13): this browser test drove the desk's WebCrypto browser key, which D-062 retired (the server
    # refuses its registration and its proofs; the desk no longer makes one). The same behaviours with the desk's passkey are tested in the A2 suite with Chromium's virtual
    # authenticator: A2_P05 (register, sign one operation, a copy of the cookie refused, no assertion without user verification), A2_P06 (the operation is shown before the
    # passkey signs), A2_K02 / K04 (no browser key, a page script cannot act), A2_K09 (revocation). Old expectation: RA13_browser_... PASS with a WebCrypto key.
    R.not_tested("RA13_browser_the_desk_registers_signs_and_keeps_normal_use_working", "D-062: WebCrypto browser keys are retired; the desk's passkey flow is tested by A2_P05, A2_P06, A2_K02, A2_K04, A2_K09")
    return
    try:
        from playwright.sync_api import sync_playwright
    except Exception as e:  # noqa: BLE001
        R.not_tested("RA13_browser", f"playwright is not available: {e}")
        return
    bench("paris_erp.stepup.revoke_all_devices", kwargs={"reason": f"TEST RepairA browser start {TAG}"})
    ctl = {"doctype": "User", "name": VICTIM, "fieldname": "enabled", "value": 0}
    ACT = "(a) => frappe.xcall('frappe.client.set_value', a).then(() => 'ok').catch(() => 'error')"
    res = {}
    try:
        with sync_playwright() as p:
            b = p.chromium.launch()

            def open_page(ctx):
                page = ctx.new_page()
                page.goto(f"{URL}/app/todo", wait_until="domcontentloaded", timeout=120000)
                page.wait_for_function("window.frappe && frappe.boot && frappe.boot.user && frappe.session && frappe.session.user", timeout=120000)
                return page

            ctx1 = b.new_context()
            ctx1.request.post(f"{URL}/api/method/login", form={"usr": OWNER, "pwd": PW})
            page = open_page(ctx1)
            res["asset loaded"] = bool(page.evaluate("() => !!(frappe.paris_device && frappe.paris_device.register)"))
            if not res["asset loaded"]:
                R.check("RA13_browser_the_desk_asset_is_loaded", res, {"asset loaded": True})
                return
            reg = page.evaluate("(o) => frappe.paris_device.register(o, 'CI browser 1').then(r => 'ok:' + r.kid).catch(e => 'error ' + JSON.stringify(e).slice(0, 200))", code(secret))
            res["registered"] = reg.startswith("ok:") and n_devices() == 1
            res["action signed in the page"] = (page.evaluate(ACT, ctl), enabled_of(VICTIM))
            restore_victim()
            page2 = open_page(ctx1)                                    # a second tab: the same key (IndexedDB), the same session
            res["second tab"] = (page2.evaluate(ACT, ctl), enabled_of(VICTIM))
            restore_victim()
            ua = page.evaluate("() => navigator.userAgent")
            sid = [c_ for c_ in ctx1.cookies() if c_["name"] == "sid"][0]["value"]
            t = requests.Session()
            t.cookies.set("sid", sid)
            t.headers["User-Agent"] = ua
            t.headers["X-Frappe-CSRF-Token"] = page.evaluate("() => frappe.csrf_token")      # whoever holds the cookie can read the desk page and its token
            tr = t.put(f"{URL}/api/resource/User/{VICTIM}", json={"enabled": 0}, timeout=60)
            info(f"RA13 copy of the cookie: HTTP {tr.status_code} {tr.text[:240]!r}")
            res["a copy of the cookie (same client string)"] = (asks_step_up(tr), enabled_of(VICTIM))
            # the dialog: the code is old (window shortened), the action asks, the owner types a code, the request is repeated signed
            bench("frappe.installer.update_site_config", args=["paris_stepup_window", 15])
            time.sleep(18)
            page.on("response", lambda r_: info(f"RA13 page response {r_.status} {r_.request.method} {r_.url[-70:]} {(r_.text() if ('stepup' in r_.url or 'set_value' in r_.url) else '')[:200]!r}") if ("stepup" in r_.url or "set_value" in r_.url) else None)
            page.evaluate("(a) => { window.__x = null; frappe.xcall('frappe.client.set_value', a).then(() => { window.__x = 'ok'; }).catch(() => { window.__x = 'error'; }); }", ctl)
            page.wait_for_selector(".modal.show input[data-fieldname='otp']", timeout=30000)
            # the modal is animated in the headless browser (Playwright never sees it "stable"), so the real dialog object is driven: the code is set in its field, its own primary button is pressed
            page.on("console", lambda m_: info(f"RA13 console {m_.type}: {m_.text[:200]}") if m_.type in ("error", "warning") else None)
            page.on("pageerror", lambda e_: info(f"RA13 pageerror: {str(e_)[:300]}"))
            drv = page.evaluate("""(c) => { const m = $('.modal.show').filter(function () { return $(this).find("input[data-fieldname='otp']").length; }).last();
                if (!m.length) return 'no dialog'; const i = m.find("input[data-fieldname='otp']"); i.val(c).trigger('input').trigger('change').trigger('blur');
                const b = m.find('.btn-modal-primary:visible'); const t = b.text(); b.trigger('click'); return 'clicked ' + t; }""", code(secret))
            info("RA13 dialog drive: " + str(drv))
            time.sleep(2)
            info("RA13 after submit: " + json.dumps(page.evaluate("() => ({open: (frappe.ui.open_dialogs || []).length, shown: Array.from(document.querySelectorAll('.modal.show')).map(m => (m.innerText || '').slice(0, 160))})")))
            for _ in range(30):
                time.sleep(1)
                if enabled_of(VICTIM) == "0":
                    break
            res["dialog flow"] = (page.evaluate("() => window.__x"), enabled_of(VICTIM))
            restore_victim()
            bench("frappe.installer.update_site_config", args=["paris_stepup_window", 300])
            # a new browser: asks, is approved from the first, then works
            ctx2 = b.new_context()
            ctx2.request.post(f"{URL}/api/method/login", form={"usr": OWNER, "pwd": PW})
            pg2 = open_page(ctx2)
            pk = pg2.evaluate("() => frappe.paris_device.request()")
            ap = page.evaluate("(a) => frappe.paris_device.approve(a[0], 'CI browser 2', a[1]).then(() => 'ok').catch(e => 'error ' + JSON.stringify(e).slice(0, 200))", [pk, code(secret)])
            res["approved"] = (ap, n_devices())
            pg2.evaluate("() => frappe.paris_device.activate()")
            vv = pg2.evaluate("(o) => frappe.xcall('paris_erp.stepup.verify', {otp: o}).then(() => 'ok').catch(() => 'error')", code(secret))
            res["new browser acts"] = (vv, pg2.evaluate(ACT, ctl), enabled_of(VICTIM))
            restore_victim()
            kid2 = pg2.evaluate("() => frappe.paris_device.state().then(s => s.kid)")
            rv = page.evaluate("(a) => frappe.paris_device.revoke(a[0], a[1]).then(() => 'ok').catch(() => 'error')", [kid2, code(secret)])
            res["revoked"] = (rv, n_devices(), pg2.evaluate(ACT, ctl), enabled_of(VICTIM))
            restore_victim()
            b.close()
    finally:
        bench("frappe.installer.update_site_config", args=["paris_stepup_window", 300])
        bench("paris_erp.stepup.revoke_all_devices", kwargs={"reason": f"TEST RepairA browser end {TAG}"})
        restore_victim()
    R.check("RA13_browser_the_desk_registers_signs_and_keeps_normal_use_working", res,
            {"asset loaded": True, "registered": True, "action signed in the page": ("ok", "0"), "second tab": ("ok", "0"), "a copy of the cookie (same client string)": (True, "1"),
             "dialog flow": ("error", "0"), "approved": ("ok", 2), "new browser acts": ("ok", "ok", "0"), "revoked": ("ok", 1, "error", "1")})

# ---------------------------------------------------------------------------------------------------------------- RA-7 / RA-8
def oauth_client():
    if CTX.get("client"):
        return CTX["client"]
    cl = S.post(f"{URL}/api/resource/OAuth Client", json={"doctype": "OAuth Client", "app_name": f"TEST RepairA {TAG}", "scopes": "all openid", "redirect_uris": "https://example.invalid/cb",
                                                        "default_redirect_uri": "https://example.invalid/cb", "grant_type": "Authorization Code", "response_type": "Code", "skip_authorization": 1}, timeout=120)
    CTX["client"] = cl.json()["data"]["name"] if cl.status_code < 400 else None
    return CTX["client"]


def mint(sess, user):
    from datetime import datetime, timedelta
    tok = secrets.token_hex(15)
    r = sess.post(f"{URL}/api/resource/OAuth Bearer Token", json={"doctype": "OAuth Bearer Token", "client": oauth_client(), "user": user, "scopes": "all", "access_token": tok,
                                                                "refresh_token": secrets.token_hex(15), "expires_in": 36000,
                                                                "expiration_time": (datetime.now() + timedelta(hours=10)).strftime("%Y-%m-%d %H:%M:%S"), "status": "Active"}, timeout=120)
    return tok, r


def whoami_bearer(tok):
    r = requests.get(f"{URL}{M}frappe.auth.get_logged_user", headers={"Authorization": f"Bearer {tok}"}, timeout=60)
    return r.json().get("message") if r.status_code == 200 else f"http{r.status_code}"


def sec_ra7(secret):
    sm2 = CTX["sm2"]
    if not oauth_client():
        R.not_tested("RA7_oauth", "no OAuth Client could be made")
        return
    made = []
    try:
        res = {}
        for who, s_ in (("Administrator", S), ("sm2", sm2)):
            for target in (ACC, "Administrator"):
                tok, r = mint(s_, target)
                made.append(tok)
                res[f"{who} mints for {'the accountant' if target == ACC else 'Administrator'}"] = tagof(r)
                why(f"RA7 {who} mints for {target}", r)
        R.check("RA7_nobody_but_the_owner_mints_a_token_for_a_sensitive_account_or_Administrator", res, {k: "ACCESS_OWNER_ONLY" for k in res})
        tok, r = mint(S, VICTIM)
        made.append(tok)
        R.check("RA7_control_a_token_for_an_ordinary_account_is_unchanged_audit_only", r.status_code, 200)
        own = stepped(secret)
        tok, r = mint(own, ACC)
        made.append(tok)
        why("RA7 owner with a code mints", r)
        R.check("RA7_control_the_owner_with_a_code_mints_one_for_an_accountant_and_it_works", {"mint": r.status_code, "acts as": whoami_bearer(tok) if r.status_code < 400 else None}, {"mint": 200, "acts as": ACC})
        nocode = login(OWNER)
        tok, r = mint(nocode, ACC)
        made.append(tok)
        R.check("RA7_the_owner_without_a_code_is_asked_for_one", asks_step_up(r), True)
    finally:
        for t in made:
            sql("delete from `tabOAuth Bearer Token` where access_token=%s", [t])


def sec_ra8(secret):
    sm2 = CTX["sm2"]
    own = stepped(secret)
    g = {"owner": own.post(f"{URL}{M}frappe.core.doctype.user.user.generate_keys", data={"user": "Administrator"}, timeout=60),
         "sm2": sm2.post(f"{URL}{M}frappe.core.doctype.user.user.generate_keys", data={"user": "Administrator"}, timeout=60)}
    R.check("RA8_no_api_key_can_be_made_for_Administrator", {k: tagof(v) for k, v in g.items()}, {"owner": "ACCESS_OWNER_ONLY", "sm2": "ACCESS_OWNER_ONLY"})
    key, sec_ = "ra" + secrets.token_hex(7), "ra" + secrets.token_hex(7)          # a key left on Administrator from before: planted by the bench (TEST site)
    old_key = bench("frappe.db.get_value", args=["User", "Administrator", "api_key"]).strip('"')
    bench("frappe.db.set_value", args=["User", "Administrator", "api_key", key])
    bench("frappe.utils.password.set_encrypted_password", args=["User", "Administrator", sec_, "api_secret"])
    orig = (bench_json("frappe.get_site_config") or {}).get("admin_login_ips")
    hdr = {"Authorization": f"token {key}:{sec_}"}
    out = {}
    try:
        ok_before = requests.get(f"{URL}{M}frappe.auth.get_logged_user", headers=hdr, timeout=60).json().get("message")
        bench("frappe.installer.update_site_config", args=["admin_login_ips", "203.0.113.0/24"])
        out["key GET"] = tagof(requests.get(f"{URL}{M}frappe.auth.get_logged_user", headers=hdr, timeout=60))
        out["key write"] = tagof(requests.post(f"{URL}/api/resource/ToDo", json={"description": f"RA8 {TAG}"}, headers=hdr, timeout=60))
        out["cookie GET"] = tagof(S.get(f"{URL}/api/resource/ToDo?limit_page_length=1", timeout=60))
        out["cookie write"] = tagof(S.post(f"{URL}/api/resource/ToDo", json={"description": f"RA8 cookie {TAG}"}, timeout=60))
        out["owner (not Administrator) unaffected"] = own.get(f"{URL}/api/resource/ToDo?limit_page_length=1", timeout=60).status_code
    finally:
        bench("frappe.installer.update_site_config", args=["admin_login_ips", orig if orig is not None else ""])
        bench("frappe.db.set_value", args=["User", "Administrator", "api_key", None if old_key in ("None", "", "null") else old_key])
        sql("delete from __Auth where doctype='User' and name='Administrator' and fieldname='api_secret'")
    after = S.get(f"{URL}/api/resource/ToDo?limit_page_length=1", timeout=60).status_code
    R.check("RA8_administrator_by_cookie_or_key_is_refused_outside_admin_login_ips_on_every_path",
            {"key works from the listed address": ok_before, "after restore": after, **out},
            {"key works from the listed address": "Administrator", "after restore": 200, "key GET": "ADMIN_IP", "key write": "ADMIN_IP", "cookie GET": "ADMIN_IP", "cookie write": "ADMIN_IP",
             "owner (not Administrator) unaffected": 200})

# ---------------------------------------------------------------------------------------------------------------- RA-6
def sec_ra6(secret):
    sm2 = CTX["sm2"]
    cs = lambda n: {"doctype": "Client Script", "name": f"RA client {TAG} {n}", "dt": "ToDo", "view": "Form", "enabled": 0, "script": "// repair A test"}  # noqa: E731
    ss = {"doctype": "Server Script", "name": f"RA server {TAG}", "script_type": "API", "api_method": f"ra_{TAG}", "enabled": 0, "script": "frappe.response['message'] = 1"}
    res = {}
    for who, s_ in (("sm2", sm2), ("Administrator", S)):
        res[f"{who} Client Script"] = tagof(s_.post(f"{URL}/api/resource/Client Script", json=cs(who), timeout=60))
        rr_ = s_.post(f"{URL}/api/resource/Server Script", json=dict(ss, name=ss["name"] + who, api_method=ss["api_method"] + who[:2]), timeout=60)
        res[f"{who} Server Script"] = tagof(rr_)
        why(f"RA6 {who} Server Script", rr_)
    R.check("RA6_nobody_but_the_owner_saves_a_client_or_server_script", res, {k: "ACCESS_OWNER_ONLY" for k in res})
    R.check("RA6_nothing_was_saved", len(sql("select name from `tabClient Script` where name like %s", [f"RA client {TAG}%"])) + len(sql("select name from `tabServer Script` where name like %s", [f"RA server {TAG}%"])), 0)
    nocode = login(OWNER)
    r0 = nocode.post(f"{URL}/api/resource/Client Script", json=cs("nocode"), timeout=60)
    own = stepped(secret)
    r1 = own.post(f"{URL}/api/resource/Client Script", json=cs("owner"), timeout=60)
    name = f"RA client {TAG} owner"
    # a non-owner cannot change, enable or delete the owner's script either
    ch = sm2.put(f"{URL}/api/resource/Client Script/{name}", json={"enabled": 1}, timeout=60)
    dl = S.delete(f"{URL}/api/resource/Client Script/{name}", timeout=60)
    still = sql("select enabled from `tabClient Script` where name=%s", [name])
    rn = S.post(f"{URL}{M}frappe.client.rename_doc", data={"doctype": "Client Script", "old_name": name, "new_name": name + " renamed"}, timeout=60)
    still_named = len(sql("select name from `tabClient Script` where name=%s", [name]))
    R.check("RA6_the_owner_without_a_code_is_asked_the_owner_with_a_code_saves_others_cannot_change_enable_rename_or_delete",
            {"no code": asks_step_up(r0), "owner with code": r1.status_code, "sm2 enables": tagof(ch), "Administrator deletes": tagof(dl), "script kept disabled": [x.get("enabled") for x in still],
             "Administrator renames": tagof(rn), "kept its name": still_named},
            {"no code": True, "owner with code": 200, "sm2 enables": "ACCESS_OWNER_ONLY", "Administrator deletes": "ACCESS_OWNER_ONLY", "script kept disabled": [0], "Administrator renames": "ACCESS_OWNER_ONLY",
             "kept its name": 1})
    d2 = own.delete(f"{URL}/api/resource/Client Script/{name}", timeout=60)
    R.check("RA6_the_owner_with_a_code_removes_it", {"status": d2.status_code, "left": len(sql("select name from `tabClient Script` where name=%s", [name]))}, {"status": 202 if d2.status_code == 202 else 200, "left": 0})

# ---------------------------------------------------------------------------------------------------------------- RA-5
def sec_ra5(secret):
    chk = bench_json("paris_erp.jobproof.selfcheck")
    R.check("RA5_canary_the_frappe_pieces_the_job_proof_depends_on_are_where_it_expects_them", chk, {k: True for k in chk} if isinstance(chk, dict) else "dict")
    own = stepped(secret)
    sid = own.cookies.get("sid")
    cases = bench_json("paris_erp.jobproof.selftest", kwargs={"sid": sid, "user": OWNER})
    if isinstance(cases, dict) and "_why" in cases:
        info("RA5 reasons: " + json.dumps(cases.pop("_why")))
    if isinstance(cases, dict) and "error" in cases:
        info("RA5 selftest error: " + str(cases["error"]).replace("\n", " | ")[:900])
    if isinstance(cases, dict) and "unparsed" in cases:
        rc_, out_ = compose("exec", "-T", "backend", "bench", "--site", "frontend", "execute", "paris_erp.jobproof.selftest", "--kwargs", repr({"sid": sid, "user": OWNER}))
        info("RA5 selftest traceback tail: " + " | ".join(out_.strip().splitlines()[-12:])[:1500])
    R.check("RA5_the_proof_holds_only_for_the_job_it_was_made_for_once_and_while_everything_it_rests_on_holds", cases,
            {"valid proof": True, "replay of the same proof": [True, False], "no proof stored": False, "expired": False, "another user": False, "another method": False, "session ended": False,
             "second factor reset": False, "device revoked": False, "unknown token": False})
    ended = login(OWNER)
    verify(ended, code(secret))
    sid2 = ended.cookies.get("sid")
    ended.post(f"{URL}/api/method/logout", timeout=60)
    after = bench_json("paris_erp.jobproof.selftest", kwargs={"sid": sid2, "user": OWNER})
    if isinstance(after, dict) and "_why" in after:
        after.pop("_why")
    R.check("RA5_logging_out_ends_the_proof", {"valid proof after logout": after.get("valid proof") if isinstance(after, dict) else after}, {"valid proof after logout": False})
    # end to end: a 20-document bulk update is a background job
    meth = f"{URL}{M}frappe.desk.doctype.bulk_update.bulk_update.submit_cancel_or_update_docs"
    data = {"doctype": "User", "docnames": json.dumps([VICTIM] * 20), "action": "update", "data": json.dumps({"enabled": 0})}
    since = now_stamp()
    nocode = login(OWNER)
    r0 = nocode.post(meth, data=data, timeout=120)
    time.sleep(30)
    no_code_state = enabled_of(VICTIM)
    restore_victim()
    r1 = own.post(meth, data=data, timeout=120)
    time.sleep(30)
    with_code_state = enabled_of(VICTIM)
    restore_victim()
    rows = rows_since(since)
    info("RA5 e2e rows: " + json.dumps([(x.get("auth_method"), x.get("outcome"), x.get("rule"), (x.get("reason") or "")[:110], (x.get("details") or "")[-420:]) for x in rows if x.get("auth_method") == "job"][:2]))
    refused = [x for x in rows if "valid step-up proof" in (x.get("details") or "") or "valid step-up proof" in (x.get("reason") or "")]
    allowed = [x for x in rows if x.get("auth_method") == "job" and x.get("outcome") == "allowed" and (x.get("rule") or "").startswith("AC-USER")]
    R.check("RA5_end_to_end_a_job_of_the_owner_needs_the_proof",
            {"enqueued (no code)": r0.status_code, "owner without a code: victim enabled": no_code_state, "refusal row names the missing proof": bool(refused),
             "enqueued (with code)": r1.status_code, "owner with a code: the job runs, victim disabled": with_code_state, "allowed job rows": bool(allowed)},
            {"enqueued (no code)": 200, "owner without a code: victim enabled": "1", "refusal row names the missing proof": True, "enqueued (with code)": 200,
             "owner with a code: the job runs, victim disabled": "0", "allowed job rows": True})

# ---------------------------------------------------------------------------------------------------------------- D-054 capabilities, RA-10, RA-11
def share_rows(user, dt, name):
    return len(sql("select name from tabDocShare where user=%s and share_doctype=%s and share_name=%s", [user, dt, name]))


def first(table, where=""):
    rows = sql(f"select name from `tab{table}` {where} order by creation limit 1")
    return rows[0]["name"] if rows else None


def sec_capabilities():
    caps = ["cashier.add", "cashier.link_pos", "cashier.move_pos", "cashier.enable_disable", "cashier.edit_perms", "purchase.view", "purchase.share_ro", "purchase.export", "stock.view",
            "stock.share_ro", "stock.export"]
    got = {c: (truth(bench("paris_erp.capabilities.has_capability", args=[OWNER, c, {"branch": "x"}])), truth(bench("paris_erp.capabilities.has_capability", args=[SM2, c, {}])))
           for c in caps}
    R.check("CAP1_every_capability_id_passes_for_the_owner_and_for_nobody_else_until_a_grant_store_exists", got, {c: ("true", "false") for c in caps})
    R.check("CAP1_an_unknown_capability_and_Guest_never_pass", [truth(bench("paris_erp.capabilities.has_capability", args=[OWNER, "nonsense.thing", {}])),
                                                              truth(bench("paris_erp.capabilities.has_capability", args=["Guest", "stock.view", {}]))], ["false", "false"])


def sec_ra10(secret):
    sm2, acc = CTX["sm2"], CTX["acc"]
    item, cust, wh = first("Item"), first("Customer"), first("Warehouse", "where is_group=0")
    sup = first("Supplier")
    targets = [x for x in (("Item", item), ("Customer", cust), ("Warehouse", wh), ("Supplier", sup)) if x[1]]
    res = {}
    for who, s_ in (("sm2", sm2), ("acc", acc), ("Administrator", S)):
        for dt, n in targets:
            r = s_.post(f"{URL}{M}frappe.share.add", data={"doctype": dt, "name": n, "user": VICTIM, "read": 1}, timeout=120)
            res[f"{who} {dt}"] = (tagof(r), share_rows(VICTIM, dt, n))
            why(f"RA10 {who} {dt}", r)
    R.check("RA10_a_read_only_share_of_a_stock_buying_or_selling_record_is_the_owners_alone", res, {k: ("ACCESS_OWNER_ONLY", 0) for k in res})
    td = S.post(f"{URL}/api/resource/ToDo", json={"description": f"RA10 control {TAG}"}, timeout=60).json()["data"]["name"]
    since = now_stamp()
    r = sm2.post(f"{URL}{M}frappe.share.add", data={"doctype": "ToDo", "name": td, "user": VICTIM, "read": 1}, timeout=60)
    time.sleep(1)
    R.check("RA10_control_a_read_only_share_of_an_ordinary_record_stays_free_and_unlogged", {"status": r.status_code, "rows": len([x for x in rows_since(since, rule="AC-DOCSHARE") if td in json.dumps(x)])}, {"status": 200, "rows": 0})
    sql("delete from tabDocShare where user=%s and share_doctype='ToDo'", [VICTIM])
    own = stepped(secret)
    nocode = login(OWNER)
    r0 = nocode.post(f"{URL}{M}frappe.share.add", data={"doctype": "Item", "name": item, "user": VICTIM, "read": 1}, timeout=60)
    since = now_stamp()
    r1 = own.post(f"{URL}{M}frappe.share.add", data={"doctype": "Item", "name": item, "user": VICTIM, "read": 1}, timeout=60)
    why("RA10 owner with a code shares Item", r1, True)
    r2 = own.post(f"{URL}{M}frappe.share.add", data={"doctype": "Warehouse", "name": wh, "user": VICTIM, "read": 1}, timeout=60)
    time.sleep(2)
    rows = [x for x in rows_since(since, rule="AC-DOCSHARE") if x.get("outcome") == "allowed"]
    vic = login(VICTIM)
    edit = vic.put(f"{URL}/api/resource/Warehouse/{wh}", json={"warehouse_name": "RA10 renamed"}, timeout=60) if vic else None
    delete = vic.delete(f"{URL}/api/resource/Warehouse/{wh}", timeout=60) if vic else None
    R.check("RA10_the_owner_with_a_code_shares_read_only_every_share_is_a_row_and_a_read_only_share_never_edits_or_deletes",
            {"no code asks": asks_step_up(r0), "Item": r1.status_code, "Warehouse": r2.status_code, "allowed rows": len(rows) >= 2,
             "receiver edits": edit.status_code >= 400 if edit is not None else None, "receiver deletes": delete.status_code >= 400 if delete is not None else None},
            {"no code asks": True, "Item": 200, "Warehouse": 200, "allowed rows": True, "receiver edits": True, "receiver deletes": True})
    # the revocation hook (D-054): the shares made by a holder of stock.share_ro are voided at once, each removal is a row
    since = now_stamp()
    gone = bench_json("paris_erp.capabilities.revoke_shares", kwargs={"by_user": OWNER, "capability": "stock.share_ro"})
    time.sleep(2)
    R.check("RA10_revoking_the_share_capability_voids_the_shares_at_once_and_each_removal_is_a_row",
            {"removed": isinstance(gone, list) and len(gone) >= 2, "left": share_rows(VICTIM, "Item", item) + share_rows(VICTIM, "Warehouse", wh), "rows": len(rows_since(since, rule="AC-DOCSHARE")) >= 2},
            {"removed": True, "left": 0, "rows": True})
    sql("delete from tabDocShare where user=%s and share_doctype!='User'", [VICTIM])


def sec_ra11(secret):
    from erp_api import COMPANY
    sm2 = CTX["sm2"]
    try:
        from erp_setup import ensure_pos_masters
        ensure_pos_masters("RA Walk-in")
    except Exception as e:  # noqa: BLE001
        info(f"RA11 ensure_pos_masters: {e}")
    own = stepped(secret)
    comp = (S.get(f"{URL}/api/resource/Company/{COMPANY}", timeout=60).json().get("data") or {})
    wh = (sql("select name from tabWarehouse where is_group=0 and company=%s order by creation limit 1", [COMPANY]) or [{}])[0].get("name")
    name = f"RA BR {TAG}"
    body = {"doctype": "POS Profile", "__newname": name, "company": COMPANY, "warehouse": wh, "currency": "EGP", "write_off_account": comp.get("write_off_account"),
            "write_off_cost_center": comp.get("cost_center"), "cost_center": comp.get("cost_center"), "payments": [{"mode_of_payment": "Cash", "default": 1}], "applicable_for_users": []}
    made_by_admin = S.post(f"{URL}/api/resource/POS Profile", json=dict(body, __newname=name + " admin"), timeout=120)
    r = own.post(f"{URL}/api/resource/POS Profile", json=body, timeout=120)
    why("RA11 owner creates the POS Profile", r)
    prof = r.json()["data"]["name"] if r.status_code < 400 else None
    R.check("RA11_a_branch_POS_Profile_is_made_by_the_owner_with_a_code_not_by_Administrator", {"Administrator": tagof(made_by_admin), "owner": r.status_code}, {"Administrator": "ACCESS_OWNER_ONLY", "owner": 200})
    if not prof:
        return
    CTX["pos_profile"] = prof
    ups = lambda: len(sql("select name from `tabUser Permission` where user=%s and allow='POS Profile'", [CASH]))  # noqa: E731
    users = [{"user": CASH, "default": 0}]
    res = {}
    for who, s_ in (("sm2", sm2), ("Administrator", S)):
        r = s_.put(f"{URL}/api/resource/POS Profile/{prof}", json={"applicable_for_users": users}, timeout=120)
        res[who] = (tagof(r), len(sql("select name from `tabPOS Profile User` where parent=%s", [prof])), ups())
        why(f"RA11 {who} lists a cashier", r)
    R.check("RA11_a_non_owner_cannot_list_a_cashier_on_a_POS_Profile_and_no_user_permission_follows", res, {k: ("ACCESS_OWNER_ONLY", 0, 0) for k in res})
    nocode = login(OWNER)
    r0 = nocode.put(f"{URL}/api/resource/POS Profile/{prof}", json={"applicable_for_users": users}, timeout=120)
    own = stepped(secret)                                          # the owner enters the code, then acts (the desk does the same); the earlier refused requests do not use it up
    since = now_stamp()
    r1 = own.put(f"{URL}/api/resource/POS Profile/{prof}", json={"applicable_for_users": users}, timeout=120)
    why("RA11 owner with a code lists a cashier", r1, True)
    if r1.status_code >= 400:
        time.sleep(2)
        info("RA11 refusal rows: " + json.dumps([(x.get("rule"), (x.get("details") or "")[-700:]) for x in rows_since(since, event="access_refused")][:2]))
    time.sleep(2)
    flow = [x for x in rows_since(since, rule="AC-FLOW-BRANCH_SYNC") if x.get("outcome") == "allowed"]
    R.check("RA11_the_owner_with_a_code_lists_him_the_derived_flow_runs_and_names_its_cause",
            {"no code asks": asks_step_up(r0), "owner": r1.status_code, "user permissions made": ups() > 0, "flow row derived from the owner's save": any(prof in (x.get("derived_from") or "") and OWNER in (x.get("derived_from") or "") for x in flow)},
            {"no code asks": True, "owner": 200, "user permissions made": True, "flow row derived from the owner's save": True})
    rs = {"sm2": tagof(sm2.post(f"{URL}{M}paris_erp.branch.resync_user_permissions", timeout=120)), "Administrator": tagof(S.post(f"{URL}{M}paris_erp.branch.resync_user_permissions", timeout=120))}
    R.check("RA11_the_resync_route_is_the_owners_act_too", rs, {"sm2": "ACCESS_OWNER_ONLY", "Administrator": "ACCESS_OWNER_ONLY"})
    rm = sm2.put(f"{URL}/api/resource/POS Profile/{prof}", json={"applicable_for_users": []}, timeout=120)
    still = ups()
    own = stepped(secret)
    r2 = own.put(f"{URL}/api/resource/POS Profile/{prof}", json={"applicable_for_users": []}, timeout=120)
    time.sleep(1)
    R.check("RA11_removing_a_cashier_is_the_owners_alone_and_his_user_permissions_go_with_him", {"sm2 removes": tagof(rm), "kept while refused": still > 0, "owner removes": r2.status_code, "left": ups()},
            {"sm2 removes": "ACCESS_OWNER_ONLY", "kept while refused": True, "owner removes": 200, "left": 0})


# ---------------------------------------------------------------------------------------------------------------- main
def run():
    if not setup():
        R.not_tested("RepairA", f"an owner is already designated: {designated_owner()}")
        return
    r = S.put(SETTINGS, json={"owner_account": OWNER, "limit_change_reason": uniq("designates the TEST owner")}, timeout=120)
    R.check("RA00_administrator_designates_the_test_owner_while_none_is_designated", {"ok": r.status_code < 400, "owner": designated_owner()}, {"ok": True, "owner": OWNER})
    if mode_now() != "enforce":
        set_mode("enforce", "switch on")
    # D-066: the TEST owner designates the TEST emergency approver (his own passkey approves every lowering of this suite)
    EH.prepare_approver("RepairA suite")
    EH.lower("binding_off", "RepairA suite: the pre-D-065 code-only cases run under an approved emergency binding_off (policy edit)")
    secret = bench("frappe.twofactor.get_otpsecret_for_", args=[OWNER]).strip().strip("'\"")
    CTX["secret"] = secret
    R.check("RA01_the_mode_is_enforce_and_the_owner_has_a_second_factor_secret", {"mode": mode_now(), "secret": len(secret) >= 16}, {"mode": "enforce", "secret": True})
    CTX["sm2"], CTX["acc"] = login(SM2), login(ACC)
    CTX["own"] = stepped(secret)
    R.check("RA02_every_actor_signs_in_and_the_owner_steps_up", {"owner": bool(CTX["own"]), "sm2": bool(CTX["sm2"]), "acc": bool(CTX["acc"])}, {"owner": True, "sm2": True, "acc": True})
    sections = [("ra134", lambda: sec_ra134(secret)), ("ra2", lambda: sec_ra2(secret)), ("ra9", sec_ra9), ("ra12", lambda: sec_ra12(secret)), ("ra13", lambda: sec_ra13(secret)), ("browser", lambda: sec_browser(secret)), ("ra7", lambda: granted(["OAuth Bearer Token"], lambda: sec_ra7(secret))), ("ra8", lambda: sec_ra8(secret)), ("ra6", lambda: granted(["Server Script", "Client Script"], lambda: sec_ra6(secret))), ("ra5", lambda: sec_ra5(secret)), ("cap", sec_capabilities), ("ra10", lambda: granted(["Item", "Customer", "Supplier", "Warehouse"], lambda: sec_ra10(secret))), ("ra11", lambda: granted(["POS Profile"], lambda: sec_ra11(secret)))]
    only = [x for x in __import__("os").environ.get("RA_SECTIONS", "").replace(" ", "").split(",") if x]       # a targeted re-run of some sections (CI input `sections`); empty = all
    for name, fn in sections:
        if only and name not in only:
            continue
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
