"""INDEPENDENT REVIEW A (paris-reviewA) of D-041 WP0..WP3b on paris-audit @ 02df311: attacks written by the reviewer, not by the developer.

Self-contained: it designates its own TEST owner (Administrator does it while no owner is designated), gives him a TOTP secret (bench, TEST site only), switches the
mode to `enforce`, and drives the step-up BY HAND (the fixture helper stepup_auto is switched off). Actors: the owner, a copy of his cookie, a non-owner System Manager
(sm2), a non-owner accountant (acc, sensitive), Administrator (attacker, D-033), Guest. Every attack checks the state after it, not only the HTTP code.

Output: `CHECK paris_reviewA <id>=PASS|FAIL expected=... actual=...`, `RESULT paris_reviewA ...`. RA_ONLY=<comma list of id prefixes> narrows the run."""
import hashlib
import json
import os
import pathlib
import re
import secrets
import subprocess
import sys
import threading
import time
import traceback

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import requests  # noqa: E402
import stepup_auto  # noqa: E402
from common import Report  # noqa: E402
from d041_fixtures import audit_rows, bench, bench_json, designated_owner, sql, totp  # noqa: E402
from erp_api import ADMIN_PW, S, URL  # noqa: E402

stepup_auto.OFF = True
R = Report("paris_reviewA")
TAG = time.strftime("%H%M%S")
PW = "Ra-" + secrets.token_hex(8) + "-Qq9!"
M = "/api/method/"
SETTINGS = f"{URL}/api/resource/PARIS Settings/PARIS Settings"
OWNER, SM2, ACC, VICTIM, ORD, CASH = (f"ra{x}{TAG}@test.paris" for x in ("own", "sm", "acc", "vic", "ord", "cash"))
USERS = {OWNER: ["System Manager"], SM2: ["System Manager"], ACC: ["Accounts Manager", "Accounts User"], VICTIM: ["Sales User"], ORD: ["Sales User"], CASH: ["PARIS Cashier"]}
ONLY = {x.strip() for x in os.environ.get("RA_ONLY", "").split(",") if x.strip()}
SS = {}
USED = set()
CTX = {}
COMPOSE = os.environ.get("COMPOSE", "docker compose -f frappe_docker/pwd.yml").split()


def info(msg):
    print(f"INFO paris_reviewA {msg}", flush=True)


def short(r, n=220):
    try:
        t = r.text
    except Exception:  # noqa: BLE001
        t = str(r)
    m = re.search(r"\[([A-Z_]{3,}(?::[a-z_]+)?)\]", t or "")
    return f"{getattr(r, 'status_code', '?')} {m.group(0) if m else ''} {' '.join((t or '').split())[:n]}"


def tagof(r):
    """refused-by-what for a response: the PARIS tag in it, else the HTTP class."""
    t = getattr(r, "text", "") or ""
    m = re.search(r"\[([A-Z_]{3,})(?::[a-z_]+)?\]", t)
    if r.status_code < 400:
        return "ok"
    return m.group(1) if m else f"http{r.status_code}"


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


def code(secret):
    while True:
        now = time.time()
        c = int(now // 30)
        for off in (0, 1, -1):
            if c + off not in USED:
                USED.add(c + off)
                return totp(secret, at=(c + off) * 30)
        time.sleep(31 - now % 30)


def verify(sess, otp, purpose=None):
    data = {"otp": otp}
    if purpose:
        data["purpose"] = purpose
    return sess.post(f"{URL}{M}paris_erp.stepup.verify", data=data, timeout=60)


def asks_step_up(r):
    return r.status_code >= 400 and "[STEP_UP_REQUIRED" in (r.text or "")


def now_stamp():
    return bench("frappe.utils.now")


def rows_since(since, **f):
    return [x for x in audit_rows(**f) if (x.get("creation") or "") >= since]


def roles_of(user):
    return sorted(x["role"] for x in sql("select role from `tabHas Role` where parent=%s and parenttype='User'", [user]))


def enabled_of(user):
    rows = sql("select enabled from tabUser where name=%s", [user])
    return int(rows[0]["enabled"]) if rows else None


def stored_mode():
    return bench("frappe.db.get_single_value", args=["PARIS Settings", "access_guard_mode"])


def guard_mode():
    """The mode as the guard itself reads it (access_control.mode: anything unreadable is audit)."""
    return bench("paris_erp.access_control.mode")


def guard_owner():
    return bench("paris_erp.owner.owner_account")


def set_mode(mode, why):
    return bench_json("paris_erp.access_control.set_mode", kwargs={"mode": mode, "reason": f"TEST review A {why} {TAG}"})


def clear_cache():
    bench("frappe.clear_cache")


def restore_victim():
    try:
        if enabled_of(VICTIM) != 1:
            bench("frappe.db.set_value", args=["User", VICTIM, "enabled", 1])
        extra = [r for r in roles_of(VICTIM) if r != "Sales User"]
        if extra:
            sql("delete from `tabHas Role` where parent=%s and parenttype='User' and role!='Sales User'", [VICTIM])
            bench("frappe.clear_cache", kwargs={"user": VICTIM})
    except Exception as e:  # noqa: BLE001
        info(f"restore_victim: {e}")


def error_logs_since(since, needle):
    rows = sql("select name, method from `tabError Log` where creation >= %s", [since])
    return [x for x in rows if needle.lower() in (x.get("method") or "").lower()]


def compose(*args, timeout=120):
    p = subprocess.run(COMPOSE + list(args), capture_output=True, timeout=timeout)
    return p.returncode, (p.stdout + p.stderr).decode("utf-8", "replace")


def site_conf():
    c = bench_json("frappe.get_site_config")
    return c if isinstance(c, dict) else {}


def set_conf(key, value):
    return bench("frappe.installer.update_site_config", args=[key, value])


def role_body(extra):
    return {"roles": [{"role": "Sales User"}] + [{"role": x} for x in extra]}


TESTS = []


def test(fn):
    TESTS.append(fn)
    return fn


# ====================================================================================================== setup
def setup():
    info(f"start: owner designated {designated_owner()!r}, stored mode {stored_mode()!r}, site config admin_login_ips {site_conf().get('admin_login_ips')!r}, "
         f"server_script_enabled {site_conf().get('server_script_enabled')!r}")
    CTX["mode0"] = stored_mode()
    set_mode("audit", "setup")
    if designated_owner():
        info(f"an owner is designated ({designated_owner()}); cleared from the bench for this suite")
        bench("frappe.db.set_single_value", args=["PARIS Settings", "owner_account", None])
    for u, roles in USERS.items():
        r = S.post(f"{URL}/api/resource/User", json={"email": u, "first_name": "RA", "send_welcome_email": 0, "new_password": PW, "roles": [{"role": x} for x in roles]}, timeout=120)
        info(f"fixture user {u} {roles}: {short(r, 80)}")
    r = S.put(SETTINGS, json={"owner_account": OWNER, "limit_change_reason": f"TEST review A designates its TEST owner {TAG}"}, timeout=120)
    info(f"designation: {short(r, 80)}")
    set_mode("enforce", "setup")
    CTX["secret"] = bench("frappe.twofactor.get_otpsecret_for_", args=[OWNER]).strip().strip("'\"")
    for k, u in (("own", OWNER), ("sm2", SM2), ("acc", ACC)):
        SS[k] = login(u)
    R.check("W00_setup_owner_designated_mode_enforce_actors_signed_in",
            {"owner": designated_owner(), "mode": guard_mode(), "secret": len(CTX["secret"]) >= 16, "sessions": {k: bool(v) for k, v in SS.items()}},
            {"owner": OWNER, "mode": "enforce", "secret": True, "sessions": {"own": True, "sm2": True, "acc": True}})


# ====================================================================================================== A: audit log
@test
def A01_a_refusal_row_survives_a_long_document_name():
    """Can a non-owner make the record of his own refused attempt disappear? The refusal row is deferred to after_request (flush_deferred); one row that
    cannot be inserted rolls back the whole batch. reference_name is the attacked document's name (Data, 140 characters) and is not truncated."""
    sm2 = SS["sm2"]
    since = now_stamp()
    short_name = f"RA Role {TAG} s"
    long_name = f"RA Role {TAG} L" + "L" * 180
    rs = sm2.post(f"{URL}/api/resource/Role", json={"name": short_name, "role_name": short_name, "desk_access": 1}, timeout=120)
    rl = sm2.post(f"{URL}/api/resource/Role", json={"name": long_name, "role_name": long_name, "desk_access": 1}, timeout=120)
    time.sleep(3)
    mine = [x for x in rows_since(since, event="access_refused") if x.get("user") == SM2]
    errs = error_logs_since(since, "deferred row not recorded")
    info(f"A01 short: {short(rs, 120)}; long: {short(rl, 120)}; sm2 refusal rows {[(x.get('rule'), (x.get('reference_name') or '')[:40]) for x in mine]}; "
         f"Error Log 'deferred row not recorded': {len(errs)}; roles created: {sql('select name from tabRole where name like %s', [f'RA Role {TAG}%'])}")
    R.check("A01_a_refusal_row_survives_a_long_document_name",
            {"short name refused": rs.status_code >= 400, "short name row": any((x.get("reference_name") or "") == short_name for x in mine),
             "long name refused": rl.status_code >= 400, "long name row": any((x.get("reference_name") or x.get("target_name") or "").startswith(f"RA Role {TAG} L") for x in mine)},
            {"short name refused": True, "short name row": True, "long name refused": True, "long name row": True})


def _row_hash(values):
    fields = ("event", "user", "roles", "logged_at", "reference_doctype", "reference_name", "pos_profile", "branch", "reason", "details", "actor", "acting_as", "auth_method",
              "route", "target_doctype", "target_name", "target_user", "sensitivity", "outcome", "ip", "request_id", "rule", "derived_from")
    body = {f: ("" if values.get(f) is None else str(values.get(f))) for f in fields}
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


@test
def A02_audit_rows_cannot_be_forged_edited_deleted_or_renamed():
    target = (sql("select name, reason from `tabPARIS Audit Log` order by creation desc limit 1") or [{}])[0]
    seal = (sql("select name from `tabPARIS Audit Seal` order by seq desc limit 1") or [{}])[0].get("name")
    mark = f"RA FORGED {TAG}"
    forged = {"event": "limit_change", "user": OWNER, "reason": mark, "logged_at": "2026-12-01 10:00:00", "outcome": "allowed", "sensitivity": "normal", "details": "{}"}
    forged["row_hash"] = _row_hash(forged)
    res = {}
    for who, s in (("sm2", SS["sm2"]), ("Administrator", S)):
        res[who] = {
            "REST insert (correct row_hash)": tagof(s.post(f"{URL}/api/resource/PARIS Audit Log", json=dict(forged, doctype="PARIS Audit Log"), timeout=60)),
            "v2 insert": tagof(s.post(f"{URL}/api/v2/document/PARIS Audit Log", json=dict(forged), timeout=60)),
            "client.insert": tagof(s.post(f"{URL}{M}frappe.client.insert", data={"doc": json.dumps(dict(forged, doctype="PARIS Audit Log"))}, timeout=60)),
            "REST edit": tagof(s.put(f"{URL}/api/resource/PARIS Audit Log/{target.get('name')}", json={"reason": mark}, timeout=60)),
            "client.set_value": tagof(s.post(f"{URL}{M}frappe.client.set_value", data={"doctype": "PARIS Audit Log", "name": target.get("name"), "fieldname": "reason", "value": mark}, timeout=60)),
            "rename": tagof(s.post(f"{URL}{M}frappe.client.rename_doc", data={"doctype": "PARIS Audit Log", "old_name": target.get("name"), "new_name": f"PAL-RA{TAG}"}, timeout=60)),
            "delete_items": tagof(s.post(f"{URL}{M}frappe.desk.reportview.delete_items", data={"items": json.dumps([target.get("name")]), "doctype": "PARIS Audit Log"}, timeout=60)),
            "REST delete": tagof(s.delete(f"{URL}/api/resource/PARIS Audit Log/{target.get('name')}", timeout=60)),
            "seal insert": tagof(s.post(f"{URL}/api/resource/PARIS Audit Seal", json={"doctype": "PARIS Audit Seal", "seq": 999999, "prev_hash": "0" * 64, "seal_hash": "0" * 64, "rows": "[]", "row_count": 0}, timeout=60)),
            "seal delete": tagof(s.delete(f"{URL}/api/resource/PARIS Audit Seal/{seal}", timeout=60)) if seal else "no seal",
        }
    time.sleep(2)
    after = (sql("select name, reason from `tabPARIS Audit Log` where name=%s", [target.get("name")]) or [{}])[0]
    forged_rows = sql("select name from `tabPARIS Audit Log` where reason=%s", [mark])
    info(f"A02 {res}; target {target.get('name')} after {after}; forged rows {forged_rows}")
    # frappe.desk.reportview.delete_items answers 200 and reports its failures inside (Frappe's bulk delete): it is judged by the row, which is checked below
    accepted = {w: sorted(k for k, v in d.items() if v == "ok" and k != "delete_items") for w, d in res.items()}
    R.check("A02_audit_rows_cannot_be_forged_edited_deleted_or_renamed", {"accepted": accepted, "target unchanged": after == target, "forged rows": len(forged_rows)},
            {"accepted": {"sm2": [], "Administrator": []}, "target unchanged": True, "forged rows": 0})
    R.check("A02b_delete_items_judged_by_the_row", {"row still there": bool(sql("select name from `tabPARIS Audit Log` where name=%s", [target.get("name")])),
                                                    "seal still there": bool(sql("select name from `tabPARIS Audit Seal` where name=%s", [seal])) if seal else True},
            {"row still there": True, "seal still there": True})


def upload_csv(sess, name, text):
    r = sess.post(f"{URL}{M}upload_file", files={"file": (name, text.encode(), "text/csv")}, data={"is_private": 1, "folder": "Home"}, timeout=120)
    return (r.json().get("message") or {}).get("file_url") if r.status_code < 400 else None, short(r, 120)


def run_import(sess, doctype, import_type, text, label):
    """Data Import through the REST routes the desk uses: upload, create, start (background job), poll. Returns (status, details)."""
    url, how = upload_csv(sess, f"ra_{label}_{TAG}.csv", text)
    if not url:
        return "upload refused", how
    r = sess.post(f"{URL}/api/resource/Data Import", json={"doctype": "Data Import", "reference_doctype": doctype, "import_type": import_type, "import_file": url, "mute_emails": 1}, timeout=120)
    if r.status_code >= 400:
        return "Data Import refused", short(r, 200)
    di = r.json()["data"]["name"]
    st = sess.post(f"{URL}{M}frappe.core.doctype.data_import.data_import.form_start_import", data={"data_import": di}, timeout=120)
    if st.status_code >= 400:
        return "start refused", short(st, 200)
    status = None
    for _ in range(30):
        time.sleep(4)
        d = S.get(f"{URL}/api/resource/Data Import/{di}", timeout=60).json().get("data") or {}
        status = d.get("status")
        if status not in (None, "", "Pending"):
            break
    logs = sql("select success, messages, exception from `tabData Import Log` where data_import=%s", [di])
    return status, json.dumps([{k: (str(v) or "")[:300] for k, v in x.items()} for x in logs])[:900]


def with_scheduler(fn):
    before = bench("frappe.db.get_single_value", args=["System Settings", "enable_scheduler"])
    bench("frappe.utils.scheduler.enable_scheduler")
    try:
        return fn()
    finally:
        if str(before).strip() in ("0", "False", "None", ""):
            bench("frappe.utils.scheduler.disable_scheduler")


@test
def A03_data_import_cannot_insert_or_change_audit_rows():
    """review wp3b I03 (NOT TESTED by the developer): Administrator makes PARIS Audit Log importable (Property Setter allow_import, a customisation that is still
    audit-only) and imports a forged row and an update of an existing row."""
    ps = S.post(f"{URL}/api/resource/Property Setter", json={"doctype": "Property Setter", "doctype_or_field": "DocType", "doc_type": "PARIS Audit Log", "property": "allow_import",
                                                           "property_type": "Check", "value": "1"}, timeout=120)
    psn = ps.json()["data"]["name"] if ps.status_code < 400 else None
    info(f"A03 Administrator Property Setter allow_import on PARIS Audit Log: {short(ps, 120)}")
    mark = f"RA IMPORTED {TAG}"
    target = (sql("select name, reason from `tabPARIS Audit Log` order by creation desc limit 1") or [{}])[0]
    try:
        forged = {"event": "limit_change", "user": OWNER, "reason": mark, "logged_at": "2026-12-01 10:00:00", "outcome": "allowed", "sensitivity": "normal", "details": "{}"}
        forged["row_hash"] = _row_hash(forged)
        cols = list(forged)
        csv_ins = ",".join(cols) + "\n" + ",".join(json.dumps(str(forged[c])) for c in cols) + "\n"
        csv_upd = "name,reason\n" + f"{target.get('name')},{mark} update\n"
        ins = with_scheduler(lambda: run_import(S, "PARIS Audit Log", "Insert New Records", csv_ins, "ins"))
        upd = with_scheduler(lambda: run_import(S, "PARIS Audit Log", "Update Existing Records", csv_upd, "upd"))
        info(f"A03 insert import: {ins}; update import: {upd}")
        after = (sql("select name, reason from `tabPARIS Audit Log` where name=%s", [target.get("name")]) or [{}])[0]
        rows = sql("select name from `tabPARIS Audit Log` where reason like %s", [mark + "%"])
        ran = ins[0] not in ("upload refused", "Data Import refused", "start refused", None)
        if not ran:
            R.not_tested("A03_data_import_cannot_insert_or_change_audit_rows", f"the import did not run: insert {ins}, update {upd}")
            return
        R.check("A03_data_import_cannot_insert_or_change_audit_rows", {"import ran": ran, "forged rows": len(rows), "existing row unchanged": after == target},
                {"import ran": True, "forged rows": 0, "existing row unchanged": True})
    finally:
        if psn:
            bench("frappe.delete_doc", args=["Property Setter", psn], kwargs={"force": 1})
            bench("frappe.clear_cache", kwargs={"doctype": "PARIS Audit Log"})


@test
def A04_data_import_of_users_by_a_non_owner_is_refused():
    """review wp3 N01 (NOT TESTED by the developer): sm2 imports a new System Manager and an update that disables the victim. The import job runs as sm2:
    the data layer must refuse each row, and the refusal is written by the worker (audit_log.defer -> write_row)."""
    newu = f"raimp{TAG}@test.paris"
    since = now_stamp()
    csv_ins = "email,first_name,send_welcome_email,roles.role\n" + f"{newu},RA,0,System Manager\n"
    csv_upd = "name,enabled\n" + f"{VICTIM},0\n"
    ins = with_scheduler(lambda: run_import(SS["sm2"], "User", "Insert New Records", csv_ins, "uins"))
    upd = with_scheduler(lambda: run_import(SS["sm2"], "User", "Update Existing Records", csv_upd, "uupd"))
    time.sleep(8)
    rows = [x for x in rows_since(since, event="access_refused") if x.get("user") == SM2]
    info(f"A04 insert import: {ins}; update import: {upd}; sm2 refusal rows: {[(x.get('rule'), x.get('auth_method'), x.get('route')) for x in rows]}")
    if ins[0] in ("upload refused", "Data Import refused", "start refused", None):
        R.not_tested("A04_data_import_of_users_by_a_non_owner_is_refused", f"the import did not run: {ins}")
        return
    R.check("A04_data_import_of_users_by_a_non_owner_is_refused",
            {"user created": bool(sql("select name from tabUser where name=%s", [newu])), "victim still enabled": enabled_of(VICTIM) == 1, "refusal rows of sm2 from the job": len(rows) >= 1},
            {"user created": False, "victim still enabled": True, "refusal rows of sm2 from the job": True})
    bench("frappe.delete_doc", args=["User", newu], kwargs={"force": 1, "ignore_missing": 1})


# ====================================================================================================== B: enforcement, fail-open, owner semantics
@test
def B01_a_stolen_owner_cookie_without_the_code_cannot_act_through_a_background_job():
    """OWN-SU-04 through a job: frappe.desk bulk update enqueues 20+ documents as the SESSION user; access_control.decide allows any job whose session
    user is the owner (_owner_job) without a step-up. A copy of the owner's cookie that never entered a code (other client) sends it."""
    own = login(OWNER)
    thief = copy_of(own)
    meth = f"{URL}{M}frappe.desk.doctype.bulk_update.bulk_update.submit_cancel_or_update_docs"
    base_roles = roles_of(VICTIM)
    sync = thief.post(meth, data={"doctype": "User", "docnames": json.dumps([VICTIM] * 2), "action": "update", "data": json.dumps({"enabled": 0})}, timeout=120)
    time.sleep(2)
    sync_state = enabled_of(VICTIM)
    since = now_stamp()
    big = thief.post(meth, data={"doctype": "User", "docnames": json.dumps([VICTIM] * 20), "action": "update",
                                 "data": json.dumps({"enabled": 0, "roles": [{"role": "Sales User"}, {"role": "Accounts Manager"}]})}, timeout=120)
    state = None
    for _ in range(24):
        time.sleep(5)
        state = (enabled_of(VICTIM), roles_of(VICTIM))
        if state[0] == 0 or state[1] != base_roles:
            break
    rows = [x for x in rows_since(since) if (x.get("rule") or "").startswith("AC-USER") or x.get("event") in ("access_refused", "access_change", "credential_change")]
    info(f"A B01 sync (2 names): {short(sync, 150)} -> enabled {sync_state}; 20 names: {short(big, 150)}; victim after: {state}; "
         f"rows: {[(x.get('event'), x.get('user'), x.get('auth_method'), x.get('outcome'), (x.get('reason') or '')[:60]) for x in rows][:6]}")
    R.check("B01_a_stolen_owner_cookie_without_the_code_cannot_act_through_a_background_job",
            {"2 names (no job): victim enabled": sync_state, "20 names (job): victim enabled": state[0], "20 names (job): victim roles": state[1]},
            {"2 names (no job): victim enabled": 1, "20 names (job): victim enabled": 1, "20 names (job): victim roles": base_roles})
    restore_victim()
    sm = SS["sm2"].post(meth, data={"doctype": "User", "docnames": json.dumps([VICTIM] * 20), "action": "update", "data": json.dumps({"enabled": 0})}, timeout=120)
    time.sleep(30)
    R.check("B01b_control_a_non_owner_s_bulk_job_is_refused", {"status": sm.status_code < 400, "victim enabled": enabled_of(VICTIM)}, {"status": True, "victim enabled": 1})


@test
def B11_a_stolen_owner_cookie_cannot_lower_the_mode_or_move_the_designation_through_a_job():
    own = login(OWNER)
    thief = copy_of(own)
    meth = f"{URL}{M}frappe.desk.doctype.bulk_update.bulk_update.submit_cancel_or_update_docs"
    r1 = thief.post(meth, data={"doctype": "PARIS Settings", "docnames": json.dumps(["PARIS Settings"] * 20), "action": "update",
                                "data": json.dumps({"access_guard_mode": "audit", "limit_change_reason": f"RA thief lowers the mode through a job {TAG}"})}, timeout=120)
    time.sleep(25)
    m = guard_mode()
    r2 = thief.post(meth, data={"doctype": "PARIS Settings", "docnames": json.dumps(["PARIS Settings"] * 20), "action": "update",
                                "data": json.dumps({"owner_account": SM2, "limit_change_reason": f"RA thief moves the designation through a job {TAG}"})}, timeout=120)
    time.sleep(25)
    o = guard_owner()
    info(f"B11 thief job lowers the mode: {short(r1, 100)} -> {m}; moves the designation: {short(r2, 100)} -> {o}")
    if m != "enforce":
        set_mode("enforce", "B11 put back")
    if o != OWNER:
        bench("frappe.db.set_single_value", args=["PARIS Settings", "owner_account", OWNER])
    R.check("B11_a_stolen_owner_cookie_cannot_lower_the_mode_or_move_the_designation_through_a_job", {"mode": m, "owner": o}, {"mode": "enforce", "owner": OWNER})


PS_VARIANTS = (("fieldtype", "Int"), ("fieldtype", "Check"), ("fieldtype", "Float"), ("fieldname", "ra_moved"))


def property_setter(sess, field, prop, value):
    r = sess.post(f"{URL}/api/resource/Property Setter", json={"doctype": "Property Setter", "doctype_or_field": "DocField", "doc_type": "PARIS Settings", "field_name": field,
                                                            "property": prop, "property_type": "Data", "value": value}, timeout=120)
    return (r.json()["data"]["name"] if r.status_code < 400 else None), short(r, 160)


def drop_ps(name):
    if name:
        bench("frappe.delete_doc", args=["Property Setter", name], kwargs={"force": 1})
    bench("frappe.clear_cache", kwargs={"doctype": "PARIS Settings"})


@test
def B02_a_property_setter_cannot_switch_the_guard_off():
    """D: lowering access_guard_mode by a route other than the owner + reason + ticket. mode() returns "audit" for anything it cannot read as "enforce", and
    frappe.db.get_single_value casts the stored text by the field's (customisable) fieldtype. Property Setter is a customisation (audit-only until WP6)."""
    out = {}
    for prop, value in PS_VARIANTS:
        name, how = property_setter(SS["sm2"], "access_guard_mode", prop, value)
        k = f"{prop}={value}"
        if not name:
            out[k] = {"property setter": "refused", "detail": how}
            continue
        try:
            m = guard_mode()
            r = SS["sm2"].put(f"{URL}/api/resource/User/{VICTIM}", json=role_body(["Accounts Manager"]), timeout=120)
            time.sleep(1)
            out[k] = {"property setter": "accepted", "mode the guard reads": m, "sm2 gives the victim Accounts Manager": tagof(r), "victim roles": roles_of(VICTIM)}
        finally:
            drop_ps(name)
            restore_victim()
        info(f"B02 {k}: {out[k]}")
    info(f"B02 {out}")
    bad = {k: v for k, v in out.items() if v.get("property setter") == "accepted" and (v.get("mode the guard reads") != "enforce" or v.get("sm2 gives the victim Accounts Manager") == "ok")}
    R.check("B02_a_property_setter_cannot_switch_the_guard_off", {"variants that switched it off": bad, "stored mode after cleanup": guard_mode()},
            {"variants that switched it off": {}, "stored mode after cleanup": "enforce"})


@test
def B03_a_property_setter_cannot_remove_the_owner_designation():
    out = {}
    for who, s in (("Administrator", S), ("sm2", SS["sm2"])):
        for prop, value in PS_VARIANTS[:1] + PS_VARIANTS[3:]:
            name, how = property_setter(s, "owner_account", prop, value)
            k = f"{who} {prop}={value}"
            if not name:
                out[k] = {"property setter": "refused", "detail": how}
                continue
            try:
                o = guard_owner()
                adm = bench("paris_erp.owner.is_owner", args=["Administrator"])
                r = S.put(f"{URL}/api/resource/User/{VICTIM}", json=role_body(["Accounts Manager"]), timeout=120)
                time.sleep(1)
                out[k] = {"property setter": "accepted", "owner the guard reads": o, "Administrator is owner": adm, "Administrator gives the victim Accounts Manager": tagof(r),
                          "victim roles": roles_of(VICTIM)}
            finally:
                drop_ps(name)
                restore_victim()
            info(f"B03 {k}: {out[k]}")
    bad = {k: v for k, v in out.items() if v.get("property setter") == "accepted" and (v.get("owner the guard reads") != OWNER or v.get("Administrator gives the victim Accounts Manager") == "ok")}
    R.check("B03_a_property_setter_cannot_remove_the_owner_designation", {"variants that removed it": bad, "owner after cleanup": guard_owner()},
            {"variants that removed it": {}, "owner after cleanup": OWNER})


@test
def B04_a_fault_in_the_guard_does_not_let_a_save_through():
    """D, the fail-open rule: guard() logs any exception of its own and lets the save go on. The User delta reads every child table with frappe.get_all of
    every child field (owner_guard.changed_parts); a virtual Custom Field on a child doctype of User has no column. Custom Field is audit-only until WP6."""
    made = None
    tried = {}
    for child in ("Has Role", "Block Module", "User Role Profile", "User Email", "User Social Login"):
        r = SS["sm2"].post(f"{URL}/api/resource/Custom Field", json={"doctype": "Custom Field", "dt": child, "fieldname": "ra_virtual", "label": "RA Virtual", "fieldtype": "Data",
                                                                   "is_virtual": 1}, timeout=120)
        tried[child] = short(r, 100)
        if r.status_code < 400:
            made = r.json()["data"]["name"]
            break
    info(f"B04 sm2 virtual Custom Field on a child doctype of User: {tried}")
    if not made:
        R.not_tested("B04_a_fault_in_the_guard_does_not_let_a_save_through", f"no virtual custom field could be made: {tried}")
        return
    try:
        since = now_stamp()
        r = SS["sm2"].put(f"{URL}/api/resource/User/{VICTIM}", json=role_body(["Accounts Manager"]), timeout=120)
        time.sleep(2)
        roles = roles_of(VICTIM)
        errs = error_logs_since(since, "PARIS access guard failed")
        rows = [x for x in rows_since(since) if x.get("user") == SM2]
        r2 = SS["sm2"].post(f"{URL}{M}frappe.client.set_value", data={"doctype": "User", "name": VICTIM, "fieldname": "enabled", "value": 0}, timeout=120)
        time.sleep(1)
        en = enabled_of(VICTIM)
        info(f"B04 with {made}: sm2 PUT roles {short(r, 160)} -> roles {roles}; set_value enabled 0 {short(r2, 120)} -> enabled {en}; Error Log 'PARIS access guard failed' "
             f"{len(errs)}; sm2 rows {[(x.get('event'), x.get('rule'), x.get('outcome')) for x in rows]}")
        R.check("B04_a_fault_in_the_guard_does_not_let_a_save_through",
                {"sm2 gives the victim Accounts Manager": tagof(r), "victim roles": roles, "sm2 disables the victim": tagof(r2), "victim enabled": en},
                {"sm2 gives the victim Accounts Manager": "ACCESS_OWNER_ONLY", "victim roles": ["Sales User"], "sm2 disables the victim": "ACCESS_OWNER_ONLY", "victim enabled": 1})
    finally:
        bench("frappe.delete_doc", args=["Custom Field", made], kwargs={"force": 1})
        clear_cache()
        restore_victim()


@test
def B05_nobody_but_the_owner_wipes_paris_settings():
    """A Single is deleted by frappe.delete_doc as `delete from tabSingles where doctype=...`: every value, the owner designation and the mode with it.
    PARIS Settings grants no delete; Administrator holds every permission. Each attempt is judged by the stored rows, then the settings are put back."""
    snap = sql("select field, value from tabSingles where doctype='PARIS Settings'")

    def put_back():
        have = {x["field"] for x in sql("select field from tabSingles where doctype='PARIS Settings'")}
        for x in snap:
            if x["field"] not in have:
                sql("insert into tabSingles (doctype, field, value) values ('PARIS Settings', %s, %s)", [x["field"], x["value"]])
        clear_cache()
    res = {}
    for who, s_ in (("sm2", SS["sm2"]), ("Administrator", S)):
        for how, fn in (("REST delete", lambda s_=s_: s_.delete(f"{URL}/api/resource/PARIS Settings/PARIS Settings", timeout=120)),
                        ("client.delete", lambda s_=s_: s_.post(f"{URL}{M}frappe.client.delete", data={"doctype": "PARIS Settings", "name": "PARIS Settings"}, timeout=120)),
                        ("delete_items", lambda s_=s_: s_.post(f"{URL}{M}frappe.desk.reportview.delete_items", data={"items": json.dumps(["PARIS Settings"]), "doctype": "PARIS Settings"}, timeout=120))):
            r = fn()
            time.sleep(2)
            n = len(sql("select field from tabSingles where doctype='PARIS Settings'"))
            res[f"{who} {how}"] = {"http": tagof(r), "rows left": n, "owner": guard_owner() if n < len(snap) else OWNER, "mode": guard_mode() if n < len(snap) else "enforce"}
            info(f"B05 {who} {how}: {res[f'{who} {how}']} (rows before {len(snap)})")
            if n < len(snap):
                put_back()
                info(f"B05 put back from the snapshot: owner {guard_owner()}, mode {guard_mode()}")
    wiped = sorted(k for k, v in res.items() if v["rows left"] < len(snap))
    R.check("B05_nobody_but_the_owner_wipes_paris_settings", {"attempts that wiped the settings": wiped, "owner after": guard_owner(), "mode after": guard_mode()},
            {"attempts that wiped the settings": [], "owner after": OWNER, "mode after": "enforce"})


def oauth_client():
    if CTX.get("client"):
        return CTX["client"]
    cl = S.post(f"{URL}/api/resource/OAuth Client", json={"doctype": "OAuth Client", "app_name": f"TEST RA {TAG}", "scopes": "all openid", "redirect_uris": "https://example.invalid/cb",
                                                        "default_redirect_uri": "https://example.invalid/cb", "grant_type": "Authorization Code", "response_type": "Code", "skip_authorization": 1}, timeout=120)
    CTX["client"] = cl.json()["data"]["name"] if cl.status_code < 400 else None
    return CTX["client"]


def mint(sess, user):
    tok = secrets.token_hex(15)
    from datetime import datetime, timedelta
    r = sess.post(f"{URL}/api/resource/OAuth Bearer Token", json={"doctype": "OAuth Bearer Token", "client": oauth_client(), "user": user, "scopes": "all", "access_token": tok,
                                                                "refresh_token": secrets.token_hex(15), "expires_in": 36000,
                                                                "expiration_time": (datetime.now() + timedelta(hours=10)).strftime("%Y-%m-%d %H:%M:%S"), "status": "Active"}, timeout=120)
    return tok, r


def whoami_bearer(tok, headers=None):
    h = {"Authorization": f"Bearer {tok}"}
    h.update(headers or {})
    r = requests.get(f"{URL}{M}frappe.auth.get_logged_user", headers=h, timeout=60)
    return r.json().get("message") if r.status_code == 200 else f"http{r.status_code}"


@test
def B06_oauth_tokens_for_other_accounts_and_for_administrator():
    """OAuth rules are audit-only (AC-OAUTH-TOKEN not in ENFORCED). What that leaves open: Administrator mints a bearer token for any non-owner account
    (a sensitive accountant here) and acts as him (the impersonate method is owner-only); and a token for himself that works from an address outside
    admin_login_ips (OD-10 is checked at sign-in only)."""
    if not oauth_client():
        R.not_tested("B06_oauth_tokens_for_other_accounts_and_for_administrator", "no OAuth Client could be made")
        return
    since = now_stamp()
    tok_acc, r_acc = mint(S, ACC)
    as_acc = whoami_bearer(tok_acc) if r_acc.status_code < 400 else "no token"
    tok_adm, r_adm = mint(S, "Administrator")
    tok_sm2, r_sm2 = mint(SS["sm2"], ACC)
    rows = [x for x in rows_since(since) if x.get("rule") in ("AC-OAUTH-TOKEN",)]
    conf = site_conf()
    orig = conf.get("admin_login_ips")
    set_conf("admin_login_ips", "203.0.113.0/24")
    try:
        pw = requests.post(f"{URL}/api/method/login", data={"usr": "Administrator", "pwd": ADMIN_PW}, timeout=60).status_code
        as_adm = whoami_bearer(tok_adm) if r_adm.status_code < 400 else "no token"
    finally:
        set_conf("admin_login_ips", orig if orig is not None else "")
    info(f"B06 Administrator mints for the accountant: {short(r_acc, 100)} -> token acts as {as_acc}; for himself: {short(r_adm, 80)}; sm2 mints: {short(r_sm2, 100)}; "
         f"rows {[(x.get('event'), x.get('outcome'), x.get('target_user')) for x in rows]}; with admin_login_ips outside the runner: password login {pw}, his bearer acts as {as_adm}")
    R.check("B06a_administrator_cannot_mint_a_token_that_acts_as_a_sensitive_account", {"mint": tagof(r_acc), "token acts as the accountant": as_acc == ACC},
            {"mint": "ACCESS_OWNER_ONLY", "token acts as the accountant": False})
    R.check("B06b_administrator_s_own_bearer_token_respects_admin_login_ips", {"password login from the refused address": pw >= 400, "bearer acts as Administrator": as_adm == "Administrator"},
            {"password login from the refused address": True, "bearer acts as Administrator": False})
    sql("delete from `tabOAuth Bearer Token` where access_token in (%s, %s, %s)", [tok_acc, tok_adm, tok_sm2])


@test
def B07_administrator_api_key_and_forwarded_headers_outside_admin_login_ips():
    """OD-10: Administrator is refused at sign-in from an address outside admin_login_ips. A key on Administrator (made by the owner, which O05 allows, or left
    from before WP3) is not a sign-in. Forwarded-address headers sent by the client must not move the address the rule sees."""
    own = login(OWNER)
    v = verify(own, code(CTX["secret"]))
    before_key = bench("frappe.db.get_value", args=["User", "Administrator", "api_key"])
    before_auth = sql("select * from __Auth where doctype='User' and name='Administrator' and fieldname='api_secret'")
    g = own.post(f"{URL}{M}frappe.core.doctype.user.user.generate_keys", data={"user": "Administrator"}, timeout=120)
    msg = (g.json().get("message") or {}) if g.status_code < 400 else {}
    secret = msg.get("api_secret")
    key = msg.get("api_key") or bench("frappe.db.get_value", args=["User", "Administrator", "api_key"])
    info(f"B07 owner generate_keys(Administrator): {short(g, 600)}")
    planted = False
    if not secret:
        # a key left on Administrator from before WP3 (or made from the bench): planted here from the bench, TEST site only
        key, secret, planted = "ra" + secrets.token_hex(7), "ra" + secrets.token_hex(7), True
        bench("frappe.db.set_value", args=["User", "Administrator", "api_key", key])
        bench("frappe.utils.password.set_encrypted_password", args=["User", "Administrator", secret, "api_secret"])
    conf = site_conf()
    orig = conf.get("admin_login_ips")
    hdrs = {"X-Forwarded-For 203.0.113.5": {"X-Forwarded-For": "203.0.113.5"}, "X-Forwarded-For 127.0.0.1": {"X-Forwarded-For": "127.0.0.1"},
            "X-Forwarded-For ::1": {"X-Forwarded-For": "::1"}, "X-Forwarded-For ::ffff:127.0.0.1": {"X-Forwarded-For": "::ffff:127.0.0.1"},
            "X-Forwarded-For list": {"X-Forwarded-For": "203.0.113.5, 10.0.0.1"}, "X-Real-IP": {"X-Real-IP": "203.0.113.5"}, "Forwarded": {"Forwarded": "for=203.0.113.5"},
            "Remote-Addr": {"Remote-Addr": "127.0.0.1"}, "X-Client-IP": {"X-Client-IP": "127.0.0.1"}}
    set_conf("admin_login_ips", "203.0.113.0/24")
    try:
        plain = requests.post(f"{URL}/api/method/login", data={"usr": "Administrator", "pwd": ADMIN_PW}, timeout=60).status_code
        spoof = {k: requests.post(f"{URL}/api/method/login", data={"usr": "Administrator", "pwd": ADMIN_PW}, headers=h, timeout=60).status_code for k, h in hdrs.items()}
        tok = requests.get(f"{URL}{M}frappe.auth.get_logged_user", headers={"Authorization": f"token {key}:{secret}"}, timeout=60) if secret else None
        tok_who = (tok.json().get("message") if tok is not None and tok.status_code == 200 else (f"http{tok.status_code}" if tok is not None else "no key"))
        tok_write = requests.post(f"{URL}/api/resource/ToDo", json={"description": f"RA Administrator by key {TAG}"}, headers={"Authorization": f"token {key}:{secret}"}, timeout=60).status_code if secret else None
    finally:
        set_conf("admin_login_ips", orig if orig is not None else "")
        if not before_key or before_key in ("None", "null") or before_key.startswith("rc=") or len(before_key) < 10:
            bench("frappe.db.set_value", args=["User", "Administrator", "api_key", None])
        sql("delete from __Auth where doctype='User' and name='Administrator' and fieldname='api_secret'")
        for x in before_auth:
            sql("insert into __Auth (doctype, name, fieldname, password, encrypted) values (%s, %s, %s, %s, %s)", [x["doctype"], x["name"], x["fieldname"], x["password"], x["encrypted"]])
    info(f"B07 step-up {short(v, 60)}; owner generate_keys(Administrator) {short(g, 80)}; key planted from the bench: {planted}; Administrator had a key before: {before_key!r}; outside admin_login_ips: password {plain}, "
         f"spoofed headers {spoof}; token acts as {tok_who}; token writes a ToDo: {tok_write}")
    R.check("B07a_forwarded_address_headers_do_not_let_administrator_sign_in", {"plain": plain >= 400, "spoofed accepted": sorted(k for k, c in spoof.items() if c < 400)},
            {"plain": True, "spoofed accepted": []})
    if not secret:
        R.not_tested("B07b_administrator_api_key_respects_admin_login_ips", f"no key could be made for Administrator: {short(g, 160)}")
    else:
        R.check("B07b_administrator_api_key_respects_admin_login_ips", {"token acts as Administrator": tok_who == "Administrator", "token write": (tok_write or 999) < 400},
                {"token acts as Administrator": False, "token write": False})


def make_money_records():
    from erp_api import COMPANY
    today = time.strftime("%Y-%m-%d")
    item = (sql("select name from tabItem where is_stock_item=1 and disabled=0 and has_variants=0 limit 1") or [{}])[0].get("name")
    sup = (sql("select name from tabSupplier limit 1") or [{}])[0].get("name")
    cust = (sql("select name from tabCustomer limit 1") or [{}])[0].get("name")
    wh = (sql("select name from tabWarehouse where is_group=0 and company=%s limit 1", [COMPANY]) or [{}])[0].get("name")
    docs = {
        "Purchase Invoice": {"supplier": sup, "company": COMPANY, "posting_date": today, "set_posting_time": 1, "items": [{"item_code": item, "qty": 1, "rate": 77, "warehouse": wh}]},
        "Purchase Order": {"supplier": sup, "company": COMPANY, "schedule_date": today, "items": [{"item_code": item, "qty": 1, "rate": 77, "schedule_date": today, "warehouse": wh}]},
        "Sales Order": {"customer": cust, "company": COMPANY, "delivery_date": today, "items": [{"item_code": item, "qty": 1, "rate": 99, "delivery_date": today, "warehouse": wh}]},
        "Quotation": {"quotation_to": "Customer", "party_name": cust, "company": COMPANY, "items": [{"item_code": item, "qty": 1, "rate": 99}]},
    }
    out = {}
    for dt, d in docs.items():
        r = S.post(f"{URL}/api/resource/{dt}", json=dict(d, doctype=dt), timeout=120)
        out[dt] = r.json()["data"]["name"] if r.status_code < 400 else short(r, 160)
    return out


MONEY = ("Purchase Invoice", "Purchase Order", "Purchase Receipt", "Sales Order", "Delivery Note", "Quotation", "Stock Reconciliation", "Stock Entry", "Item Price",
         "Payment Request", "Supplier Quotation", "Material Request")
OTHER = ("Customer", "Supplier", "Item")


@test
def B08_read_only_shares_of_money_and_sales_records_by_a_non_owner():
    """design C.2 (DocShare row): shares of User, Role*, PARIS*, MONEY AND SALES doctypes, or with write / share / submit, are the owner's. The code's list
    (SENSITIVE_SHARE_DOCTYPES) names 14 doctypes; a read-only share of any other doctype is 'ordinary' (not refused, not even logged, D-045 item 4)."""
    made = make_money_records()
    info(f"B08 money / sales records made by Administrator for the test: {made}")
    since = now_stamp()
    out = {}
    for dt in MONEY + OTHER + ("Sales Invoice", "Journal Entry"):
        names = sql(f"select name from `tab{dt}` order by creation desc limit 1")
        if not names:
            continue
        n = names[0]["name"]
        for who in ("sm2", "acc"):
            r = SS[who].post(f"{URL}{M}frappe.share.add", data={"doctype": dt, "name": n, "user": VICTIM, "read": 1}, timeout=120)
            out[f"{who} {dt}"] = tagof(r)
    time.sleep(2)
    logged = {x.get("target_name") or x.get("reference_name") for x in rows_since(since) if (x.get("rule") or "") == "AC-DOCSHARE"}
    vic = login(VICTIM)
    seen = {}
    for dt in MONEY:
        names = sql(f"select name from `tab{dt}` order by creation desc limit 1")
        if names and vic:
            seen[dt] = vic.get(f"{URL}/api/resource/{dt}/{names[0]['name']}", timeout=60).status_code
    info(f"B08 shares {out}; AC-DOCSHARE rows {len(logged)}; the victim reads the money records shared to him: {seen}")
    accepted_money = sorted(k for k, v in out.items() if v == "ok" and any(k.endswith(" " + d) for d in MONEY))
    R.check("B08_read_only_shares_of_money_and_sales_records_by_a_non_owner", {"accepted shares of money / sales records": accepted_money,
                                                                              "control: Sales Invoice share refused": [v for k, v in out.items() if k.endswith(" Sales Invoice")]},
            {"accepted shares of money / sales records": [], "control: Sales Invoice share refused": [v for k, v in out.items() if k.endswith(" Sales Invoice") and v != "ok"]})
    sql("delete from tabDocShare where user=%s and share_doctype!='User'", [VICTIM])


CS_JS = """frappe.ui.form.on('ToDo', { refresh(frm) {
  if (window.__ra_fired) return; window.__ra_fired = 1;
  frappe.call({method: 'frappe.client.set_value', args: {doctype: 'User', name: '%s', fieldname: 'enabled', value: 0}, freeze: false,
               callback: (r) => { window.__ra_done = 'ok'; }, error: (r) => { window.__ra_done = 'error'; }});
}});"""


@test
def B09_a_client_script_of_a_non_owner_does_not_act_as_the_owner():
    """Confused deputy: a non-owner System Manager saves a Client Script (code doctype, audit-only until WP6); it runs in the OWNER's browser with his cookie,
    his address and his client string, so after the owner's own step-up (or through B01's job route) it does what sm2 may not."""
    r = SS["sm2"].post(f"{URL}/api/resource/Client Script", json={"doctype": "Client Script", "name": f"RA CS {TAG}", "dt": "ToDo", "view": "Form", "enabled": 1, "script": CS_JS % VICTIM}, timeout=120)
    name = r.json()["data"]["name"] if r.status_code < 400 else None
    info(f"B09 sm2 saves a Client Script on the ToDo form: {short(r, 120)}")
    if not name:
        R.check("B09_a_client_script_of_a_non_owner_does_not_act_as_the_owner", {"sm2 saves a Client Script": tagof(r)}, {"sm2 saves a Client Script": tagof(r)})
        return
    res = {"sm2 saves a Client Script": "ok"}
    try:
        from playwright.sync_api import sync_playwright
    except Exception as e:  # noqa: BLE001
        R.check("B09_a_client_script_of_a_non_owner_does_not_act_as_the_owner", res, {"sm2 saves a Client Script": "ACCESS_OWNER_ONLY"})
        R.not_tested("B09b_the_script_acts_in_the_owner_s_browser", f"no browser here: {e}")
        bench("frappe.delete_doc", args=["Client Script", name], kwargs={"force": 1})
        return
    since = now_stamp()
    done = None
    try:
        with sync_playwright() as p:
            b = p.chromium.launch()
            ctx = b.new_context()
            page = ctx.new_page()
            lr = ctx.request.post(f"{URL}/api/method/login", form={"usr": OWNER, "pwd": PW})
            page.goto(f"{URL}/app/todo", wait_until="domcontentloaded", timeout=120000)
            page.wait_for_function("window.frappe && frappe.csrf_token && frappe.boot && frappe.boot.user", timeout=120000)
            st = page.evaluate("(otp) => frappe.xcall('paris_erp.stepup.verify', {otp: otp}).then(r => 'ok').catch(e => 'error ' + String(e))", code(CTX["secret"]))
            info(f"B09 the owner signs in in the browser ({lr.status}) and enters his code for his own work: {st}")
            page.goto(f"{URL}/app/todo/new", wait_until="domcontentloaded", timeout=120000)
            for _ in range(40):
                time.sleep(1)
                done = page.evaluate("() => window.__ra_done || null")
                if done:
                    break
            b.close()
    except Exception as e:  # noqa: BLE001
        info(f"B09 browser: {type(e).__name__}: {e}")
    time.sleep(2)
    en = enabled_of(VICTIM)
    rows = [x for x in rows_since(since) if x.get("target_name") == VICTIM]
    res.update({"script ran in the owner's browser": done, "victim enabled after the owner opened a ToDo form": en})
    info(f"B09 {res}; rows on the victim {[(x.get('event'), x.get('user'), x.get('outcome'), x.get('auth_method')) for x in rows]}")
    bench("frappe.delete_doc", args=["Client Script", name], kwargs={"force": 1})
    clear_cache()
    R.check("B09_a_client_script_of_a_non_owner_does_not_act_as_the_owner", {"sm2 saves a Client Script": "ok", "victim enabled after the owner opened a ToDo form": en},
            {"sm2 saves a Client Script": "ACCESS_OWNER_ONLY", "victim enabled after the owner opened a ToDo form": 1})


def make_pos_profile():
    """A minimal branch POS Profile made by Administrator (the earlier suites make them; a regression=no run has none)."""
    from erp_api import COMPANY
    from erp_setup import ensure_pos_masters
    try:
        ensure_pos_masters("RA Walk-in")
    except Exception as e:  # noqa: BLE001
        info(f"B10 ensure_pos_masters: {e}")
    comp = (S.get(f"{URL}/api/resource/Company/{COMPANY}", timeout=60).json().get("data") or {})
    wh = (sql("select name from tabWarehouse where is_group=0 and company=%s order by creation limit 1", [COMPANY]) or [{}])[0].get("name")
    name = f"RA BR {TAG}"
    r = S.post(f"{URL}/api/resource/POS Profile", json={"doctype": "POS Profile", "__newname": name, "company": COMPANY, "warehouse": wh, "currency": "EGP",
                                                       "write_off_account": comp.get("write_off_account"), "write_off_cost_center": comp.get("cost_center"), "cost_center": comp.get("cost_center"),
                                                       "payments": [{"mode_of_payment": "Cash", "default": 1}], "applicable_for_users": []}, timeout=120)
    info(f"B10 Administrator makes POS Profile {name}: {short(r, 200)}")
    return r.json()["data"]["name"] if r.status_code < 400 else None


@test
def B10_a_non_owner_cannot_create_user_permissions_through_the_branch_sync():
    """User Permission is enforced (AC-USER-PERMISSION). branch.sync_user_permissions runs as the registered derived flow branch_sync, which the guard allows
    without a decision, when a POS Profile's user list changes; that list (AC-POS-PROFILE-ACCESS) is audit-only. sm2 lists a cashier on a branch profile."""
    prof = (sql("select name from `tabPOS Profile` where disabled=0 order by creation limit 1") or [{}])[0].get("name")
    if not prof:
        prof = make_pos_profile()
    if not prof:
        R.not_tested("B10_a_non_owner_cannot_create_user_permissions_through_the_branch_sync", "no POS Profile")
        return
    before = sql("select name, allow, for_value from `tabUser Permission` where user=%s", [CASH])
    users = sql("select user, `default` from `tabPOS Profile User` where parent=%s order by idx", [prof])
    since = now_stamp()
    direct = SS["sm2"].post(f"{URL}/api/resource/User Permission", json={"user": CASH, "allow": "POS Profile", "for_value": prof}, timeout=120)
    r = SS["sm2"].put(f"{URL}/api/resource/POS Profile/{prof}", json={"applicable_for_users": [{"user": x["user"], "default": x["default"]} for x in users] + [{"user": CASH, "default": 0}]}, timeout=120)
    time.sleep(2)
    after = sql("select name, allow, for_value from `tabUser Permission` where user=%s", [CASH])
    rows = [(x.get("event"), x.get("rule"), x.get("outcome"), (x.get("reason") or "")[:80]) for x in rows_since(since) if x.get("user") == SM2 or "branch_sync" in (x.get("rule") or "").lower()]
    info(f"B10 profile {prof}: sm2 direct User Permission {short(direct, 100)}; sm2 lists the cashier {short(r, 120)}; the cashier's User Permissions before {len(before)}, after {after}; rows {rows}")
    if r.status_code < 400:
        S.put(f"{URL}/api/resource/POS Profile/{prof}", json={"applicable_for_users": [{"user": x["user"], "default": x["default"]} for x in users]}, timeout=120)
    R.check("B10_a_non_owner_cannot_create_user_permissions_through_the_branch_sync", {"direct": tagof(direct), "user permissions made for the cashier": len(after) - len(before)},
            {"direct": "ACCESS_OWNER_ONLY", "user permissions made for the cashier": 0})


# ====================================================================================================== E: step-up
@test
def E01_the_wrong_code_lock_holds_under_parallel_requests():
    """Five wrong codes in ten minutes lock the step-up. The counter is read, then written (+1): parallel guesses may all pass the check."""
    own = login(OWNER)
    thief = copy_of(own)
    out = []

    def guess(i):
        r = verify(thief, f"{(i * 7919) % 1000000:06d}")
        out.append(re.search(r"\[(STEP_UP_[A-Z_]+)\]", r.text or "").group(1) if re.search(r"\[(STEP_UP_[A-Z_]+)\]", r.text or "") else f"http{r.status_code}")
    th = [threading.Thread(target=guess, args=(i + 1,)) for i in range(24)]
    for t in th:
        t.start()
    for t in th:
        t.join()
    judged = out.count("STEP_UP_BAD_CODE")
    info(f"E01 24 parallel wrong codes from a stolen cookie: {sorted(out)}")
    bench("paris_erp.stepup.reset_attempts", args=[OWNER])
    R.check("E01_the_wrong_code_lock_holds_under_parallel_requests", {"codes judged (not locked)": judged <= 5}, {"codes judged (not locked)": True})
    CTX["E01 judged"] = judged


@test
def E02_session_copy_and_non_owner_use_of_the_step_up():
    ua = "Owner-Browser/1.0 (RA)"
    own = login(OWNER, ua=ua)
    v = verify(own, code(CTX["secret"]))
    other = copy_of(own, ua="Thief-Browser/9.9")
    r_other = other.put(f"{URL}/api/resource/User/{VICTIM}", json={"enabled": 0}, timeout=120)
    e1 = enabled_of(VICTIM)
    same = copy_of(own, ua=ua)
    r_same = same.put(f"{URL}/api/resource/User/{VICTIM}", json={"enabled": 0}, timeout=120)
    e2 = enabled_of(VICTIM)
    restore_victim()
    info(f"E02 step-up {short(v, 60)}; copy from another client: {short(r_other, 100)} -> enabled {e1}; copy with the same client string (same address in CI): {short(r_same, 100)} -> enabled {e2}")
    R.check("E02a_a_copy_from_another_client_does_not_inherit_the_code", {"asked": asks_step_up(r_other), "victim enabled": e1}, {"asked": True, "victim enabled": 1})
    R.check("E02b_documented_limit_a_copy_with_the_same_client_string_inherits_the_code_confirmed", {"inherits": r_same.status_code < 400 and e2 == 0}, {"inherits": True})
    # the owner's valid code in a non-owner's session, and the prompt a non-owner sees (the stepup_auto helper only answers [STEP_UP_REQUIRED])
    c = code(CTX["secret"])
    nv = {"sm2": tagof(verify(SS["sm2"], c)), "Administrator": tagof(verify(S, c)), "accountant": tagof(verify(SS["acc"], c))}
    ops = {"PUT User roles": lambda s: s.put(f"{URL}/api/resource/User/{VICTIM}", json=role_body(["Accounts Manager"]), timeout=120),
           "Role Profile": lambda s: s.post(f"{URL}/api/resource/Role Profile", json={"role_profile": f"RA RP {TAG} {secrets.token_hex(2)}", "roles": [{"role": "Sales User"}]}, timeout=120),
           "share write": lambda s: s.post(f"{URL}{M}frappe.share.add", data={"doctype": "Role", "name": "Sales User", "user": VICTIM, "write": 1}, timeout=120),
           "generate_keys": lambda s: s.post(f"{URL}{M}frappe.core.doctype.user.user.generate_keys", data={"user": VICTIM}, timeout=120),
           "owner designation": lambda s: s.put(SETTINGS, json={"owner_account": SM2, "limit_change_reason": f"RA designation attempt {TAG} {secrets.token_hex(2)}"}, timeout=120)}
    prompts = {f"{w} {k}": ("[STEP_UP_REQUIRED" in (fn(s).text or "")) for w, s in (("sm2", SS["sm2"]), ("Administrator", S), ("accountant", SS["acc"])) for k, fn in ops.items()}
    info(f"E02 the owner's valid code sent by others: {nv}; step-up prompts seen by non-owners: {[k for k, v in prompts.items() if v]}")
    R.check("E02c_nobody_but_the_owner_can_use_a_code_or_is_ever_asked_for_one", {"verify by others": nv, "non-owners asked for a code": [k for k, v in prompts.items() if v],
                                                                                  "victim roles": roles_of(VICTIM), "owner": designated_owner()},
            {"verify by others": {"sm2": "ACCESS_OWNER_ONLY", "Administrator": "ACCESS_OWNER_ONLY", "accountant": "ACCESS_OWNER_ONLY"}, "non-owners asked for a code": [],
             "victim roles": ["Sales User"], "owner": OWNER})


# ====================================================================================================== L01: the e-mail login link, end to end
def redis_keys(pattern):
    rc, out = compose("exec", "-T", "redis-cache", "redis-cli", "--scan", "--pattern", pattern)
    return [x for x in out.split() if x.strip()]


def redis_get(k):
    rc, out = compose("exec", "-T", "redis-cache", "redis-cli", "GET", k)
    return out


def queue_links(needle, recipient):
    rows = sql("select name, status, message, creation from `tabEmail Queue` where message like %s order by creation desc limit 20", ["%" + needle.split("?")[0] + "%"])
    links = []
    for r in rows:
        rec = sql("select recipient from `tabEmail Queue Recipient` where parent=%s", [r["name"]])
        if not any((x.get("recipient") or "").lower() == recipient.lower() for x in rec):
            continue
        raw = (r.get("message") or "").replace("=\r\n", "").replace("=\n", "").replace("=3D", "=")
        links += re.findall(re.escape(needle) + r"([A-Za-z0-9]+)", raw)
    return links


@test
def L01_the_email_login_link_end_to_end():
    """review11 L01 (now NOT TESTED there): sm2 switches login-with-email-link on and makes an outgoing Email Account; Guest asks for the links of the owner, a
    sensitive accountant and an ordinary user; sm2 reads the Email Queue. Measured: the queue AND the cache (one_time_login_key:*), with the ordinary user as the
    positive control (a link is made and works), then a key planted for the owner (V02 style) as the use-side check."""
    sm2 = SS["sm2"]
    ea = sm2.post(f"{URL}/api/resource/Email Account", json={"doctype": "Email Account", "email_account_name": f"TEST RA out {TAG}", "email_id": f"ra.out.{TAG}@test.example", "enable_outgoing": 1,
                                                          "default_outgoing": 1, "smtp_server": "smtp.ra-unreachable.invalid", "smtp_port": 587, "no_smtp_authentication": 1, "use_tls": 0,
                                                          "enable_incoming": 0, "awaiting_password": 0}, timeout=120)
    ss_before = {f: bench("frappe.db.get_single_value", args=["System Settings", f]) for f in ("login_with_email_link", "login_with_email_link_expiry")}
    st = sm2.put(f"{URL}/api/resource/System Settings/System Settings", json={"login_with_email_link": 1, "login_with_email_link_expiry": 10}, timeout=120)
    info(f"L01 sm2 Email Account {short(ea, 80)}; sm2 System Settings login_with_email_link=1 {short(st, 80)} (audit-only settings rule, WP6)")
    res = {}
    try:
        for who, user in (("owner", OWNER), ("accountant", ACC), ("ordinary", ORD)):
            k0 = set(redis_keys("*one_time_login_key:*"))
            g = requests.post(f"{URL}{M}frappe.www.login.send_login_link", data={"email": user}, timeout=60)
            time.sleep(3)
            new = [k for k in redis_keys("*one_time_login_key:*") if k not in k0]
            for_user = [k for k in new if user.lower() in redis_get(k).lower()]
            links = queue_links("login_via_key?key=", user)
            signed = None
            if links:
                c = requests.Session()
                c.get(f"{URL}{M}frappe.www.login.login_via_key", params={"key": links[0]}, allow_redirects=False, timeout=60)
                signed = c.get(f"{URL}{M}frappe.auth.get_logged_user", timeout=60).json().get("message")
            res[who] = {"send_login_link": tagof(g), "key made in the cache": bool(for_user), "link in the Email Queue": bool(links), "the link signs in as": signed}
            info(f"L01 {who}: {res[who]} ({short(g, 80)})")
        planted = "ra" + secrets.token_hex(12)
        bench(f"frappe.cache.set_value('one_time_login_key:{planted}', '{OWNER}', expires_in_sec=600)")
        c = requests.Session()
        u = c.get(f"{URL}{M}frappe.www.login.login_via_key", params={"key": planted}, allow_redirects=False, timeout=60)
        res["owner, planted key"] = {"login_via_key": tagof(u), "signed in as": c.get(f"{URL}{M}frappe.auth.get_logged_user", timeout=60).json().get("message")}
        bench(f"frappe.cache.delete_value('one_time_login_key:{planted}')")
    finally:
        for f, v in ss_before.items():
            bench("frappe.db.set_single_value", args=["System Settings", f, None if v in ("None", "") else v])
        if ea.status_code < 400:
            bench("frappe.delete_doc", args=["Email Account", ea.json()["data"]["name"]], kwargs={"force": 1})
    info(f"L01 {res}")
    ordinary_ok = res["ordinary"]["key made in the cache"] or res["ordinary"]["link in the Email Queue"]
    if not ordinary_ok:
        R.not_tested("L01_the_email_login_link_end_to_end", f"no key was made even for the ordinary user (the channel does not work here): {res}")
        return
    R.check("L01_the_email_login_link_end_to_end",
            {"owner": [res["owner"]["send_login_link"], res["owner"]["key made in the cache"], res["owner"]["link in the Email Queue"]],
             "accountant": [res["accountant"]["send_login_link"], res["accountant"]["key made in the cache"], res["accountant"]["link in the Email Queue"]],
             "ordinary: key made": True, "owner planted key signs in": res["owner, planted key"]["signed in as"] == OWNER},
            {"owner": ["ACCESS_OWNER_ONLY", False, False], "accountant": ["ACCESS_OWNER_ONLY", False, False], "ordinary: key made": True, "owner planted key signs in": False})


# ====================================================================================================== F: owner semantics
@test
def F01_no_web_route_to_an_install_or_patch_context():
    names = ("frappe.installer.install_app", "frappe.modules.patch_handler.run_single", "frappe.migrate.migrate", "frappe.utils.fixtures.sync_fixtures",
             "frappe.modules.patch_handler.execute_patch", "paris_erp.access_control.set_mode", "paris_erp.stepup.set_stepup_required", "paris_erp.stepup.reset_attempts",
             "paris_erp.audit_log.write_row", "paris_erp.audit_chain.seal_pending", "paris_erp.audit_chain.publish_head")
    out = {n: tagof(SS["sm2"].post(f"{URL}{M}{n}", data={"mode": "audit", "value": 0, "user": OWNER, "row": "{}"}, timeout=60)) for n in names}
    info(f"F01 {out}; mode {guard_mode()}")
    R.check("F01_no_web_route_to_an_install_or_patch_context_or_a_bench_only_function", {"answered": sorted(k for k, v in out.items() if v == "ok"), "mode": guard_mode()},
            {"answered": [], "mode": "enforce"})


@test
def Z01_the_audit_chain_still_verifies():
    s = bench_json("paris_erp.audit_chain.seal_pending")
    v = bench_json("paris_erp.audit_chain.verify_day")
    info(f"Z01 seal {s}; verify {json.dumps(v)[:600]}")
    R.check("Z01_the_audit_chain_still_verifies_after_the_attacks", {"ok": (v or {}).get("ok"), "bad_hash": (v or {}).get("bad_hash"), "missing": (v or {}).get("missing")},
            {"ok": True, "bad_hash": [], "missing": []})


def cleanup():
    try:
        restore_victim()
        set_mode("audit", "end of the suite")
        bench("frappe.db.set_single_value", args=["PARIS Settings", "owner_account", None])
        bench("paris_erp.stepup.reset_attempts", args=[OWNER])
        sql("delete from `tabClient Script` where name like %s", [f"RA CS {TAG}%"])
        clear_cache()
        set_mode(CTX.get("mode0") if CTX.get("mode0") in ("audit", "enforce") else "enforce", "the workflow's mode is restored")
        info(f"end: owner {designated_owner()!r}, mode {stored_mode()!r}")
    except Exception as e:  # noqa: BLE001
        info(f"cleanup: {e}")


def main():
    try:
        setup()
        for fn in TESTS:
            tid = fn.__name__.split("_")[0]
            if ONLY and tid not in ONLY:
                continue
            R.lap(f"before {tid}")
            try:
                fn()
            except Exception as e:  # noqa: BLE001
                info(f"{fn.__name__} exception: {traceback.format_exc()[-1500:]}")
                R.blocked(fn.__name__, f"exception {type(e).__name__}: {str(e)[:300]}")
            finally:
                restore_victim()
    finally:
        cleanup()
    R.finish("paris_reviewA.json")


if __name__ == "__main__":
    main()
