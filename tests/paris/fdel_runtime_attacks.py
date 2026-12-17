"""FDEL (proof task, 17 Dec 2026): can a REFUSED delete of a PARIS-protected File still remove its bytes from disk? PROVE OR DISPROVE ONLY.
Nothing in apps/paris_erp is changed by this task and no fix is chosen; the owner decides (docs/reviews/FDEL_refused_delete_bytes.md).

Background (INT-H2, paris-integ-h2 8c77680): f9's throwaway bank statement File was refused by PARIS, yet its bytes were gone after the test committed
(f9 info line bytes_kept=1 after_commit=0). Frappe 16.60.2 frappe/core/doctype/file/file.py File.on_trash (the controller) runs
`frappe.db.after_commit.add(self._delete_file_on_disk)` BEFORE the doc_events on_trash hooks, where every PARIS File guard refuses
(frappe/model/document.py Document.hook: the controller method first, then the hooks). Only a FULL rollback (frappe/database/database.py
Database.rollback without save_point) resets after_commit; a rollback to a savepoint does not, and a commit runs it.

Each case below uses its OWN protected File (a private bank statement file uploaded by bank_rec.upload, unique bytes so no other File row shares its
content_hash) and records: the bytes before, the refusal, how many after-commit callbacks were queued, the File row after, the bytes after the
transaction ended. PASS = the bytes are kept (safe); FAIL = the bytes are lost (when the File row stays: the proven loss). Positive controls say so
in their name (PASS = deletion of an UNPROTECTED file still works). After every case whose bytes were lost while the row stayed, the exact bytes are
written back, so no later suite meets a File row without bytes (INT-H2 lesson).

Cases: a web request (real HTTP to the site's gunicorn, logged-in users with and without delete rights; frappe.client.delete, REST DELETE,
remove_attach, the desk list delete); b server code delete_doc caught + commit (also as a user without the delete right, and a rollback to a
savepoint + commit); c ignore_permissions=True and doc.delete(); d background job (Frappe's own execute_job wrapper run in-process with the job's
own commit / rollback, and a real worker running Frappe's bulk delete job); e deleting the PARENT (the statement's own refusal; and a parent delete
that skips its on_trash); f positive controls; g the control for b with a full rollback; h Frappe's OWN protection of a submitted document's file.
Lines named info_* are records (always PASS; the workflow shows only CHECK lines), not checks.
Fake data only, TEST users with random passwords; only CHECK / INFO lines are printed, never a password or a traceback.
Script shape: bench console is an EMBEDDED IPython shell; the whole script is one raw string run by exec() in a fresh namespace."""
SRC = r'''
import base64
import contextlib
import hashlib
import io
import json
import os
import re
import secrets
import time

import frappe
import requests
from frappe.utils import add_days, cint

SYS = "paris_fdel"
DT = "PARIS Bank Statement"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)
RES = []
PW = {}
BASE = None


def _out(name, ok, detail=""):
    RES.append((name, bool(ok)))
    detail = re.sub(r"(?i)traceback", "tb", str(detail)).replace("\n", " ")
    print(f"CHECK {SYS} {name}={'PASS' if ok else 'FAIL'} {detail}".rstrip(), flush=True)


def _info(msg):
    msg = re.sub(r"(?i)traceback", "tb", str(msg)).replace("\n", " ")
    print(f"INFO {SYS} {msg}", flush=True)


def _err(e):
    msg = str(e) or type(e).__name__
    codes = re.findall(r"\[[A-Z_]+\]", msg)
    return f"{type(e).__name__}: {(' '.join(codes) + ' ') if codes else ''}{msg[:140]}".replace("\n", " ")


def check(name, fn):
    try:
        r = fn()
        ok, detail = (r if isinstance(r, tuple) else (r, ""))
        _out(name, bool(ok), detail)
        return bool(ok)
    except Exception as e:  # noqa: BLE001
        try:
            frappe.db.rollback()
        except Exception:  # noqa: BLE001
            pass
        _out(name, False, "unexpected: " + _err(e))
        return False


def as_user(user, fn):
    from paris_erp import branch as Bm
    frappe.set_user(user)
    Bm.clear_cache()
    try:
        return fn()
    finally:
        frappe.set_user("Administrator")
        Bm.clear_cache()


def make_user(key, roles):
    email = f"fdel.{key}.{TAG}@example.com"
    PW[email] = "T-" + secrets.token_hex(10) + "-Aa9!"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"FDEL {key}", "send_welcome_email": 0, "new_password": PW[email],
                        "simultaneous_sessions": 10})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    frappe.db.commit()
    return email


def b64(data):
    return base64.b64encode(data).decode("ascii")


def digest(path):
    if not path or not os.path.exists(path):
        return None
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


# ---------------------------------------------------------------- real HTTP (as tests/paris/h2_runtime_attacks.py / f25g_runtime_attacks.py)
def _find_base():
    hdr = {"X-Frappe-Site-Name": frappe.local.site, "Host": frappe.local.site}
    for b in ("http://127.0.0.1:8000", "http://backend:8000", "http://frontend:8080", "http://localhost:8080"):
        try:
            r = requests.get(b + "/api/method/ping", headers=hdr, timeout=15)
            if r.status_code == 200 and "pong" in r.text:
                return b
        except Exception:  # noqa: BLE001
            continue
    return None


class Web:
    """One HTTP session of a user, logged in with his password; no desk page is loaded, so no CSRF token is created."""

    def __init__(self, user):
        self.user = user
        self.s = requests.Session()
        self.s.headers.update({"X-Frappe-Site-Name": frappe.local.site, "Host": frappe.local.site, "Accept": "application/json"})
        r = self.s.post(BASE + "/api/method/login", data={"usr": user, "pwd": PW[user]}, timeout=60)
        self.login = r.status_code
        try:
            self.me = self.s.get(BASE + "/api/method/frappe.auth.get_logged_user", timeout=60).json().get("message")
        except Exception:  # noqa: BLE001
            self.me = None

    @property
    def ok(self):
        return self.login == 200 and self.me == self.user

    def call(self, route, name, parent):
        if route == "client_delete":
            return self.s.post(BASE + "/api/method/frappe.client.delete", data={"doctype": "File", "name": name}, timeout=90)
        if route == "rest_delete":
            return self.s.delete(BASE + f"/api/resource/File/{name}", timeout=90)
        if route == "remove_attach":
            return self.s.post(BASE + "/api/method/frappe.desk.form.utils.remove_attach", data={"fid": name, "dt": DT, "dn": parent}, timeout=90)
        if route == "delete_items":
            return self.s.post(BASE + "/api/method/frappe.desk.reportview.delete_items", data={"doctype": "File", "items": json.dumps([name])},
                               timeout=90)
        raise ValueError(route)


def _short(r):
    """Status, Frappe's exception type and any PARIS code: never the body itself (it may carry a server trace for a System Manager)."""
    try:
        body = r.json()
    except Exception:  # noqa: BLE001
        body = {}
    codes = sorted(set(re.findall(r"\[[A-Z_]+\]", r.text or "")))
    msg = body.get("message") if isinstance(body, dict) else None
    return f"http={r.status_code} exc_type={body.get('exc_type') if isinstance(body, dict) else None} codes={','.join(codes) or '-'}" + (
        f" message={str(msg)[:60]}" if msg not in (None, "") else "")


# ---------------------------------------------------------------- fixtures
CTX = {}


def new_statement():
    from paris_erp import clock
    today = clock.today()

    def mk():
        d = frappe.get_doc({"doctype": DT, "account": CTX["bank"], "statement_type": "Bank", "from_date": add_days(today, -7), "to_date": today})
        d.insert()
        return d.name
    return as_user(CTX["acc"], mk)


def protected_file(label):
    """A PARIS-protected File: a bank statement's private file, uploaded by its accountant through bank_rec.upload, with bytes no other File row has."""
    from paris_erp import bank_rec
    st = new_statement()
    csv = ("Date,Reference,Description,Withdrawal,Deposit,Balance\n,,Opening balance,,,5000.00\n"
           f",FDEL-{TAG}-{label}-{secrets.token_hex(8)},TEST FDEL line,,10.00,5010.00\n").encode("utf-8")
    up = as_user(CTX["acc"], lambda: bank_rec.upload(st, f"fdel-{label}.csv", b64(csv)))
    f = frappe.get_doc("File", {"file_url": up["source_file"], "attached_to_doctype": DT, "attached_to_name": st})
    frappe.db.commit()
    shared = frappe.get_all("File", filters={"content_hash": f.content_hash, "name": ["!=", f.name]}, pluck="name") if f.content_hash else ["no hash"]
    return f, st, csv, shared


def plain_file(label, owner):
    """An UNPROTECTED private file (attached to nothing), inserted by `owner`, with unique bytes."""
    data = f"TEST FDEL unprotected {TAG} {label} {secrets.token_hex(8)}\n".encode("utf-8")

    def mk():
        f = frappe.get_doc({"doctype": "File", "file_name": f"fdel-{label}-{TAG}.txt", "is_private": 1, "content": data})
        f.insert()
        return f.name
    name = as_user(owner, mk) if owner != "Administrator" else mk()
    frappe.db.commit()
    return frappe.get_doc("File", name), data


def _restore(path, data, row_exists, label):
    """INT-H2 lesson: a File row must never be left without its bytes for later suites; the exact bytes are written back after the measurement."""
    if row_exists and data is not None and path and not os.path.exists(path):
        with open(path, "wb") as fh:
            fh.write(data)
        _info(f"{label}: bytes written back after the measurement (the check above recorded the loss)")


# ---------------------------------------------------------------- one case
def run_case(name, label, action, finish):
    """action(file_doc, statement) tries the delete (it may raise); finish in ('commit', 'rollback', 'savepoint_commit', 'none')."""
    f, st, data, shared = protected_file(label)
    path = f.get_full_path()
    before = digest(path)
    refusal = "not refused"
    if finish == "savepoint_commit":
        frappe.db.savepoint("paris_fdel_sp")
    try:
        r = action(f, st)
        refusal = "not refused" + (f" ({r})" if r else "")
    except Exception as e:  # noqa: BLE001
        refusal = _err(e)
    frappe.local.message_log = []
    queued = len(frappe.db.after_commit)
    if finish == "commit":
        frappe.db.commit()
    elif finish == "rollback":
        frappe.db.rollback()
    elif finish == "savepoint_commit":
        frappe.db.rollback(save_point="paris_fdel_sp")
        frappe.db.commit()
    else:
        frappe.db.rollback()       # the action ended its own transaction (a job); a rollback here only refreshes the snapshot
    row = bool(frappe.db.exists("File", f.name))
    parent = bool(frappe.db.exists(DT, st))
    after = digest(path)
    kept = before is not None and after == before
    detail = (f"bytes_before={'present' if before else 'MISSING'} refusal=<{refusal}> queued_after_commit={queued} finish={finish} "
              f"file_row_after={'kept' if row else 'gone'} parent_row_after={'kept' if parent else 'gone'} "
              f"bytes_after={'kept' if kept else ('LOST' if after is None else 'CHANGED')} shared_hash_rows={len(shared)}")
    _out(name, kept and not shared, detail)
    _restore(path, data, row, name)
    frappe.db.commit()
    return kept, row


# ---------------------------------------------------------------- the cases
def server_cases():
    # b: server code, Administrator (Frappe skips has_permission hooks for him: the delete reaches on_trash), catches the refusal, commits
    run_case("b_server_delete_doc_refusal_caught_then_commit_bytes_kept", "b1",
             lambda f, st: frappe.delete_doc("File", f.name), "commit")
    # b': the same server code run as the statement's own accountant WITHOUT ignore_permissions: the has_permission hook refuses first
    run_case("b_server_delete_doc_as_user_without_delete_right_refusal_caught_then_commit_bytes_kept", "b2",
             lambda f, st: as_user(CTX["acc"], lambda: frappe.delete_doc("File", f.name)), "commit")
    # b'': a refusal caught by a rollback to a SAVEPOINT (f9's refused() helper, data_import.reverse), then commit
    run_case("b_server_delete_doc_refusal_rolled_back_to_a_savepoint_then_commit_bytes_kept", "b3",
             lambda f, st: frappe.delete_doc("File", f.name), "savepoint_commit")
    # c: ignore_permissions=True (as Administrator and as an ordinary user), and doc.delete()
    run_case("c_server_delete_doc_ignore_permissions_refusal_caught_then_commit_bytes_kept", "c1",
             lambda f, st: frappe.delete_doc("File", f.name, ignore_permissions=True), "commit")
    run_case("c_server_delete_doc_ignore_permissions_as_ordinary_user_refusal_caught_then_commit_bytes_kept", "c2",
             lambda f, st: as_user(CTX["cashier"], lambda: frappe.delete_doc("File", f.name, ignore_permissions=True)), "commit")
    run_case("c_server_doc_delete_refusal_caught_then_commit_bytes_kept", "c3",
             lambda f, st: frappe.get_doc("File", f.name).delete(), "commit")
    run_case("c_server_doc_delete_ignore_permissions_as_accountant_refusal_caught_then_commit_bytes_kept", "c4",
             lambda f, st: as_user(CTX["acc"], lambda: frappe.get_doc("File", f.name).delete(ignore_permissions=True)), "commit")
    # g: control for b: the same refusal followed by a FULL rollback (what a web request and a failed job do)
    run_case("g_server_delete_doc_refusal_caught_then_full_rollback_bytes_kept", "g1",
             lambda f, st: frappe.delete_doc("File", f.name), "rollback")
    # e: deleting the PARENT statement: its own on_trash refuses (PARIS bank_rec.on_trash_doc) before Frappe reaches its attachments
    run_case("e_parent_statement_delete_refusal_caught_then_commit_bytes_kept", "e1",
             lambda f, st: frappe.delete_doc(DT, st), "commit")
    run_case("e_parent_statement_delete_ignore_permissions_refusal_caught_then_commit_bytes_kept", "e2",
             lambda f, st: frappe.delete_doc(DT, st, ignore_permissions=True, force=True), "commit")
    # e': a parent delete that SKIPS the parent's on_trash (frappe.delete_doc ignore_on_trash=True, force=True): Frappe deletes the parent row, then
    # remove_all deletes its attachments with delete_doc(File, ignore_permissions=True), which the File guard refuses
    run_case("e_parent_delete_skipping_its_on_trash_refusal_caught_then_commit_bytes_kept", "e3",
             lambda f, st: frappe.delete_doc(DT, st, ignore_on_trash=True, force=True), "commit")


def job_cases():
    from frappe.utils.background_jobs import execute_job

    def in_job(body):
        """Frappe's own worker wrapper (frappe.utils.background_jobs.execute_job), in-process: it commits after the job returns and rolls back
        (fully) when the job raises. Its printed trace on a raise is swallowed here (only CHECK / INFO lines are printed)."""
        had = getattr(frappe.local, "job", None)
        buf = io.StringIO()
        raised = None
        try:
            with contextlib.redirect_stdout(buf):
                execute_job(frappe.local.site, body, None, f"paris-fdel-{TAG}", {}, is_async=False)
        except Exception as e:  # noqa: BLE001
            raised = _err(e)
        finally:
            if had is None:
                try:
                    del frappe.local.job
                except Exception:  # noqa: BLE001
                    pass
            else:
                frappe.local.job = had
        return f"job raised {raised}" if raised else "job returned"

    def caught(name):
        def body():
            try:
                frappe.delete_doc("File", name, ignore_permissions=True)
            except frappe.PermissionError:
                pass
        return body

    def uncaught(name):
        def body():
            frappe.delete_doc("File", name, ignore_permissions=True)
        return body

    # d: a job that catches the refusal and returns normally: the wrapper's own commit
    run_case("d_job_refusal_caught_then_the_jobs_own_commit_bytes_kept", "d1", lambda f, st: in_job(caught(f.name)), "none")
    # d': a job that lets the refusal raise: the wrapper's full rollback
    run_case("d_job_refusal_raised_then_the_jobs_own_rollback_bytes_kept", "d2", lambda f, st: in_job(uncaught(f.name)), "none")


def real_worker_case():
    """d'': a REAL worker: Frappe's own bulk delete job (frappe.desk.reportview.delete_bulk, what the desk list enqueues for more than 10 rows), on the
    protected file and an unprotected control file of Administrator. delete_bulk rolls back fully after a failed row and commits after a good one."""
    f, st, data, shared = protected_file("d3")
    ctrl, cdata = plain_file("d3-ctrl", "Administrator")
    path, cpath = f.get_full_path(), ctrl.get_full_path()
    before, cbefore = digest(path), digest(cpath)
    job = frappe.enqueue("frappe.desk.reportview.delete_bulk", queue="short", doctype="File", items=[f.name, ctrl.name])
    frappe.db.commit()
    ran, waited = False, 0
    while waited < 240:
        time.sleep(5)
        waited += 5
        frappe.db.rollback()
        if not frappe.db.exists("File", ctrl.name):
            ran = True
            time.sleep(5)        # the retry of the refused row (delete_bulk calls itself again for the rows left)
            frappe.db.rollback()
            break
    row = bool(frappe.db.exists("File", f.name))
    after = digest(path)
    kept = before is not None and after == before
    jid = getattr(job, "id", None)
    _out("d_real_worker_frappe_bulk_delete_job_on_a_protected_file_bytes_kept", kept and not shared,
         f"job_ran={ran} waited_s={waited} file_row_after={'kept' if row else 'gone'} bytes_after={'kept' if kept else 'LOST'} job={'set' if jid else 'none'}")
    _out("d_real_worker_job_ran_and_deleted_the_unprotected_control_positive_control", ran and digest(cpath) is None and cbefore is not None,
         f"control_row={'gone' if ran else 'kept'} control_bytes={'gone' if digest(cpath) is None else 'kept'}")
    _restore(path, data, row, "d_real_worker")
    frappe.db.commit()


def positive_controls():
    # f: an UNPROTECTED file deleted by an allowed user (its own uploader): the row and the bytes go (deletion still works)
    def server():
        f, data = plain_file("f1", CTX["acc"])
        path = f.get_full_path()
        before = digest(path)
        as_user(CTX["acc"], lambda: frappe.delete_doc("File", f.name))
        queued = len(frappe.db.after_commit)
        frappe.db.commit()
        gone_row, gone_bytes = not frappe.db.exists("File", f.name), digest(path) is None
        return before is not None and gone_row and gone_bytes, f"bytes_before={'present' if before else 'MISSING'} queued_after_commit={queued} row={'gone' if gone_row else 'kept'} bytes={'gone' if gone_bytes else 'kept'}"
    check("f_unprotected_file_deleted_by_its_uploader_row_and_bytes_go_positive_control", server)


def frappe_own_protection():
    """h: Frappe's OWN protection (protect_attached_files on a submitted document) refuses INSIDE File.on_trash, before the delete is queued."""
    found, tried = None, []
    cands = ["Payment Entry", "Journal Entry", "Sales Invoice", "Purchase Invoice", "Stock Entry", "Purchase Receipt", "Delivery Note", "Sales Order",
             "Purchase Order", "POS Invoice", "Material Request"]
    try:
        cands += [d for d in frappe.get_all("DocType", filters={"is_submittable": 1, "istable": 0}, pluck="name") if d not in cands]
    except Exception:  # noqa: BLE001
        pass
    for dt in cands:
        try:
            if not cint(frappe.get_meta(dt).get("protect_attached_files")):
                continue
            tried.append(dt)
            dn = frappe.get_all(dt, filters={"docstatus": 1}, pluck="name", limit=1)
            if dn:
                found = (dt, dn[0])
                break
        except Exception:  # noqa: BLE001
            continue
    if not found:
        _out("info_h_frappe_own_protection_not_tested", True, f"no submitted document of a doctype with protect_attached_files (such doctypes: {tried[:8]})")
        return
    dt, dn = found
    data = f"TEST FDEL frappe-own {TAG} {secrets.token_hex(8)}\n".encode("utf-8")
    try:
        f = frappe.get_doc({"doctype": "File", "file_name": f"fdel-h-{TAG}.txt", "attached_to_doctype": dt, "attached_to_name": dn, "is_private": 1,
                            "content": data})
        f.insert(ignore_permissions=True)
        frappe.db.commit()
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _out("info_h_frappe_own_protection_not_tested", True, f"attaching a test file to a submitted {dt} was refused ({_err(e)})")
        return
    path = f.get_full_path()
    before = digest(path)
    refusal = "not refused"
    try:
        frappe.delete_doc("File", f.name)
    except Exception as e:  # noqa: BLE001
        refusal = _err(e)
    frappe.local.message_log = []
    queued = len(frappe.db.after_commit)
    frappe.db.commit()
    row = bool(frappe.db.exists("File", f.name))
    kept = before is not None and digest(path) == before
    _out("h_frappe_own_protection_of_a_submitted_documents_file_refusal_caught_then_commit_bytes_kept", kept,
         f"doctype={dt} refusal=<{refusal}> queued_after_commit={queued} file_row_after={'kept' if row else 'gone'} bytes_after={'kept' if kept else 'LOST'}")
    _restore(path, data, row, "h")
    frappe.db.commit()


def web_cases():
    global BASE
    BASE = _find_base()
    if not BASE:
        _out("a_web_site_reachable", False, "no gunicorn answered /api/method/ping")
        return
    sessions = {who: Web(CTX[who]) for who in ("acc", "cashier", "sysmgr")}
    _info("web sessions: " + ", ".join(f"{w}: login={s.login} me_ok={s.me == s.user}" for w, s in sessions.items()))
    labels = {"acc": "uploader_with_frappe_delete_right", "cashier": "cashier_without_delete_right", "sysmgr": "system_manager_with_delete_right"}
    for who, s in sessions.items():
        for route in ("client_delete", "rest_delete", "remove_attach", "delete_items"):
            def one(who=who, s=s, route=route):
                f, st, data, shared = protected_file(f"a-{who}-{route}")
                path = f.get_full_path()
                before = digest(path)
                r = s.call(route, f.name, st)
                frappe.db.rollback()          # a new snapshot: what the finished request left
                row = bool(frappe.db.exists("File", f.name))
                kept = before is not None and digest(path) == before
                _restore(path, data, row, f"a {who} {route}")
                frappe.db.commit()
                return (s.ok and kept and not shared,
                        f"logged_in={s.ok} {_short(r)} file_row_after={'kept' if row else 'gone'} bytes_after={'kept' if kept else 'LOST'}")
            check(f"a_web_{route}_by_{labels[who]}_bytes_kept", one)

    def web_control():
        s = sessions["acc"]
        f, data = plain_file("f2", CTX["acc"])
        path = f.get_full_path()
        before = digest(path)
        r = s.call("client_delete", f.name, None)
        frappe.db.rollback()
        gone_row, gone_bytes = not frappe.db.exists("File", f.name), digest(path) is None
        return s.ok and before is not None and gone_row and gone_bytes, f"logged_in={s.ok} {_short(r)} row={'gone' if gone_row else 'kept'} bytes={'gone' if gone_bytes else 'kept'}"
    check("f_web_unprotected_file_deleted_by_its_uploader_over_http_row_and_bytes_go_positive_control", web_control)


def run():
    _info("start")          # the first printed line follows bench console's IPython prompt on the same line: it is this INFO line, never a CHECK line
    frappe.set_user("Administrator")
    hooks = frappe.get_doc_hooks().get("File", {}).get("on_trash") or []
    hooks = [hooks] if isinstance(hooks, str) else list(hooks)
    star = frappe.get_doc_hooks().get("*", {}).get("on_trash") or []
    _out("info_file_on_trash_hook_order", True, f"File on_trash hooks run AFTER the File.on_trash controller (which queues the disk delete): {len(hooks)} File hooks "
          f"[{', '.join(h.replace('paris_erp.', '') for h in hooks)}] + '*' hooks [{', '.join(str(h).replace('paris_erp.', '') for h in (star if isinstance(star, list) else [star]))}]")
    parent = frappe.get_all("Account", filters={"company": COMPANY, "is_group": 1, "account_type": "Bank"}, pluck="name", limit=1) \
        or frappe.get_all("Account", filters={"company": COMPANY, "is_group": 1, "root_type": "Asset"}, pluck="name", order_by="lft desc", limit=1)
    a = frappe.get_doc({"doctype": "Account", "account_name": f"TEST FDEL Bank {TAG}", "parent_account": parent[0], "company": COMPANY,
                        "account_type": "Bank", "is_group": 0})
    a.insert(ignore_permissions=True)
    CTX["bank"] = a.name
    CTX["acc"] = make_user("acc", ["Accounts Manager"])
    CTX["cashier"] = make_user("cash", ["PARIS Cashier"])
    CTX["sysmgr"] = make_user("sys", ["System Manager"])
    frappe.db.commit()
    for name, fn in (("server", server_cases), ("job", job_cases), ("real worker", real_worker_case), ("controls", positive_controls),
                     ("frappe own", frappe_own_protection), ("web", web_cases)):
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            try:
                frappe.db.rollback()
            except Exception:  # noqa: BLE001
                pass
            _out(f"group_{name.replace(' ', '_')}_completed", False, _err(e))
        finally:
            frappe.set_user("Administrator")


try:
    run()
except Exception as e:  # noqa: BLE001
    _out("script_completed", False, _err(e))
finally:
    frappe.set_user("Administrator")
    print(f"CHECK {SYS} script_finished=" + ("PASS" if RES else "FAIL"), flush=True)
'''
exec(compile(SRC, "paris_fdel_runtime", "exec"), {"__name__": "__paris_fdel__"})

print("INFO paris_fdel end of script", flush=True)
