"""FDEL-FIX (D-124, Michael 18 Dec 2026: options A + C) runtime attacks. CHECK paris_fdelfix <name>=PASS|FAIL.

A) A REFUSED delete of a PARIS-protected File must never queue the deletion of its bytes, whatever the caller does after the refusal. Before the fix
   Frappe 16.60.2 File.on_trash queued `frappe.db.after_commit.add(self._delete_file_on_disk)` BEFORE the PARIS doc_events guards refused
   (docs/reviews/FDEL_refused_delete_bytes.md). For EVERY guarded kind (bank statement, branch expense, season pack, shortage claim, damaged lot,
   obligation, customer statement / batch / statement message) a protected File is tried in every route of the FDEL review:
     doc.delete() + commit; delete_doc(ignore_permissions=True) by an ordinary user + commit; a rollback to a savepoint + commit; a background job that
     catches the refusal and returns (Frappe's own execute_job wrapper commits); a delete of the PARENT that skips the parent's on_trash.
   PASS = refused, no `_delete_file_on_disk` of that file queued, the File row and the exact bytes kept. The protected files are the ones the earlier
   suites (f9/fdel bank statements, f12 expenses, f14 season packs, f14_shortage claims, f31 damaged lots, f34 obligations, f11 statements) left on the
   site; this suite adds no protected file and, in the end, no File row at all (the H2 files check reads the first 200 File rows: INT-H2 lesson).
   A parent delete is tried on the parent of a borrowed file, so it ends with a FULL rollback (the queue is the signal; another suite's parent is not
   deleted). The end-to-end parent delete + commit is fdel's e3 (its own fresh statement). If any bytes are lost (the red run), the exact bytes are
   written back after the measurement.
   Positive controls: an UNPROTECTED file still loses its row and its bytes in the same routes (doc.delete, delete_doc by a user, a job, a parent delete).
   Also: File rows are PARISFile; the live Frappe File.on_trash is the pinned 16.60.2 source (re-check FDEL on a Frappe upgrade).
C) The daily missing-files check (paris_erp.file_guard.daily_check, scheduled daily): it lists a File row whose bytes are gone, writes one owner audit
   row and queues ONE owner alert (PARIS WhatsApp Message, Pending: never sent), once a day for the same finding; it never touches a byte.
   The owner's list and restore (paris_erp.file_guard.missing_files / restore_missing_file, POST): over real HTTP a System Manager, an Accounts
   Manager, a branch manager and a blind cashier (both on a POS Profile) are refused and logged; Administrator is refused once an owner is designated
   (D-036) and is the owner before (D-033); the designated owner lists (HTTP), and restores only with his code (step-up), only a MISSING file, only
   bytes matching the File row, from a fake backup copy (the backups themselves are H2/B1's tests), logged; an existing file is never overwritten.
Fake data only, TEST users with random passwords; only CHECK / INFO lines are printed, never a password or a traceback.
Script shape: bench console is an EMBEDDED IPython shell; the whole script is one raw string run by exec() in a fresh namespace."""
SRC = r'''
import contextlib
import hashlib
import io
import os
import re
import secrets
import shutil
import tempfile

import frappe
import requests
from frappe.utils import cint, now_datetime

SYS = "paris_fdelfix"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)
RES = []
PW = {}
BASE = None
CTX = {}
MADE_FILES = []            # every File row this suite makes: all deleted at the end (net zero File rows)
try:
    from paris_erp import file_guard as FG
    from paris_erp import file_guard_logic as G
    FG_ERR = None
except Exception as _e:  # noqa: BLE001   (the red run: the fix is not there yet)
    FG, G, FG_ERR = None, None, f"{type(_e).__name__}: {str(_e)[:100]}"

KINDS = (("bank_statement", "paris_erp.bank_rec.guard_file"), ("branch_expense", "paris_erp.expenses.guard_file"),
         ("season_pack", "paris_erp.season_pack.guard_file"), ("shortage_claim", "paris_erp.shortage_claim.guard_file"),
         ("damaged_lot", "paris_erp.damaged.guard_file"), ("obligation", "paris_erp.obligations.guard_file"),
         ("statement", "paris_erp.statements.guard_file"))


def _out(name, ok, detail=""):
    RES.append((name, bool(ok)))
    detail = re.sub(r"(?i)traceback", "tb", str(detail)).replace("\n", " ")
    print(f"CHECK {SYS} {name}={'PASS' if ok else 'FAIL'} {detail}".rstrip(), flush=True)


def _info(msg):
    msg = re.sub(r"(?i)traceback", "tb", str(msg)).replace("\n", " ")
    print(f"INFO {SYS} {msg}", flush=True)


def _err(e):
    msg = str(e) or type(e).__name__
    codes = re.findall(r"\[[A-Z_]+(?::[A-Za-z_-]+)?\]", msg)
    return f"{type(e).__name__}: {(' '.join(codes) + ' ') if codes else ''}{msg[:120]}".replace("\n", " ")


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


def need_fg():
    if FG is None:
        raise RuntimeError("paris_erp.file_guard is not installed (" + str(FG_ERR) + ")")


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
    email = f"fdelfix.{key}.{TAG}@example.com"
    PW[email] = "T-" + secrets.token_hex(10) + "-Aa9!"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"FDELFIX {key}", "send_welcome_email": 0, "new_password": PW[email],
                        "simultaneous_sessions": 10})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    frappe.db.commit()
    return email


def digest(path):
    if not path or not os.path.isfile(path):
        return None
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def queued_alive():
    """The Files whose disk delete is queued for after the commit while their row is still there (in this transaction): a REFUSED delete that will
    still remove the bytes at the next commit (the FDEL signal). A File really deleted in this transaction (row gone) is a legitimate delete."""
    out = []
    for fn in list(getattr(frappe.db.after_commit, "_functions", []) or []):
        if getattr(fn, "__name__", "") == "_delete_file_on_disk":
            name = getattr(getattr(fn, "__self__", None), "name", None)
            if name and frappe.db.exists("File", name):
                out.append(name)
    return out


# ---------------------------------------------------------------- real HTTP (as tests/paris/fdel_runtime_attacks.py)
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

    def post(self, method, data=None):
        return self.s.post(BASE + "/api/method/" + method, data=data or {}, timeout=120)


def _codes(r):
    return sorted(set(re.findall(r"\[[A-Z_]+(?::[A-Za-z_-]+)?\]", r.text or "")))


def _short(r):
    try:
        body = r.json()
    except Exception:  # noqa: BLE001
        body = {}
    return f"http={r.status_code} exc_type={body.get('exc_type') if isinstance(body, dict) else None} codes={','.join(_codes(r)) or '-'}"


# ---------------------------------------------------------------- fixtures
def plain_file(label, attached=None):
    """An UNPROTECTED private file of Administrator with unique bytes (optionally attached to (doctype, name)); deleted at the end."""
    data = f"TEST FDELFIX unprotected {TAG} {label} {secrets.token_hex(8)}\n".encode("utf-8")
    d = {"doctype": "File", "file_name": f"fdelfix-{label}-{TAG}.txt", "is_private": 1, "content": data}
    if attached:
        d.update({"attached_to_doctype": attached[0], "attached_to_name": attached[1]})
    f = frappe.get_doc(d)
    f.insert(ignore_permissions=True)
    frappe.db.commit()
    MADE_FILES.append(f.name)
    return frappe.get_doc("File", f.name), data


def borrowed():
    """{kind: {"any": name, "attached": name}}: protected Files of each kind left by the earlier suites, with their bytes on disk. A kind is the guard
    that refuses the File's on_trash (called directly, as Administrator; nothing is deleted)."""
    found = {k: {} for k, _g in KINDS}
    rows = frappe.get_all("File", filters={"is_folder": 0}, fields=["name", "file_url", "attached_to_doctype", "attached_to_name"],
                          order_by="creation desc", limit_page_length=0)
    for r in rows:
        if all(found[k].get("any") and found[k].get("attached") for k, _g in KINDS):
            break
        url = r.file_url or ""
        if not (url.startswith("/private/files/") or url.startswith("/files/")) or r.name in MADE_FILES:
            continue
        try:
            doc = frappe.get_doc("File", r.name)
            path = doc.get_full_path()
        except Exception:  # noqa: BLE001
            continue
        if not path or not os.path.isfile(path):
            continue
        for kind, g in KINDS:
            if found[kind].get("any") and found[kind].get("attached"):
                continue
            try:
                frappe.get_attr(g)(doc, "on_trash")
                continue
            except Exception:  # noqa: BLE001
                pass
            frappe.local.message_log = []
            found[kind].setdefault("any", r.name)
            if r.attached_to_doctype and r.attached_to_name and not found[kind].get("attached"):
                try:
                    pd = frappe.get_doc(r.attached_to_doctype, r.attached_to_name)
                    if not (pd.meta.is_submittable and cint(pd.docstatus) == 1):
                        found[kind]["attached"] = r.name
                except Exception:  # noqa: BLE001
                    pass
    frappe.db.rollback()
    return found


def in_job(body):
    """Frappe's own worker wrapper (frappe.utils.background_jobs.execute_job), in-process: it commits after the job returns and rolls back (fully) when
    the job raises (as fdel_runtime_attacks.py). Its printed output is swallowed (only CHECK / INFO lines are printed)."""
    from frappe.utils.background_jobs import execute_job
    had = getattr(frappe.local, "job", None)
    buf = io.StringIO()
    raised = None
    try:
        with contextlib.redirect_stdout(buf):
            execute_job(frappe.local.site, body, None, f"paris-fdelfix-{TAG}", {}, is_async=False)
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


def _write_back(path, data, fname, label):
    if data is not None and path and frappe.db.exists("File", fname) and digest(path) != hashlib.sha256(data).hexdigest():
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(data)
        _info(f"{label}: bytes written back after the measurement (the check above recorded the loss)")


# ---------------------------------------------------------------- A: every kind, every route
def route_case(kind, fname, route):
    doc = frappe.get_doc("File", fname)
    path = doc.get_full_path()
    with open(path, "rb") as fh:
        data = fh.read()
    before = hashlib.sha256(data).hexdigest()
    parent = (doc.attached_to_doctype, doc.attached_to_name)
    refusal, queued, finish = "not refused", None, ""
    try:
        if route == "doc_delete_then_commit":
            frappe.get_doc("File", fname).delete()
        elif route == "delete_doc_ignore_permissions_by_a_cashier_then_commit":
            as_user(CTX["cashier"], lambda: frappe.delete_doc("File", fname, ignore_permissions=True))
        elif route == "savepoint_rollback_then_commit":
            frappe.db.savepoint("paris_fdelfix_sp")
            try:
                frappe.delete_doc("File", fname, ignore_permissions=True)
            finally:
                queued = queued_alive()
                frappe.db.rollback(save_point="paris_fdelfix_sp")
        elif route == "job_catches_then_its_own_commit":
            def body():
                try:
                    frappe.delete_doc("File", fname, ignore_permissions=True)
                except Exception as e:  # noqa: BLE001  (the job catches the refusal and returns: its wrapper commits)
                    CTX["job_refusal"] = _err(e)
                CTX["job_queued"] = queued_alive()       # inside the job, before its wrapper commits
            CTX["job_refusal"], CTX["job_queued"] = None, None
            r = in_job(body)
            refusal = CTX["job_refusal"] or f"not refused ({r})"
            queued = CTX["job_queued"] if CTX["job_queued"] is not None else ["job body did not run"]
        elif route == "parent_delete_skipping_its_on_trash":
            frappe.delete_doc(parent[0], parent[1], ignore_on_trash=True, force=True)
        else:
            raise ValueError(route)
    except Exception as e:  # noqa: BLE001
        refusal = _err(e)
    frappe.local.message_log = []
    if queued is None:
        queued = queued_alive()
    together = None
    if route == "parent_delete_skipping_its_on_trash":
        # before the rollback: were the parent and this file deleted TOGETHER (nothing refused: no File row would be left without its bytes)?
        together = not frappe.db.exists(parent[0], parent[1]) and not frappe.db.exists("File", fname)
        frappe.db.rollback()               # FULL rollback: the parent is another suite's (the queue above is the signal)
        finish = "full_rollback"
    elif route == "job_catches_then_its_own_commit":
        frappe.db.rollback()               # the job ended its own transaction; a new snapshot
        finish = "job_commit"
    else:
        frappe.db.commit()
        finish = "commit"
    row = bool(frappe.db.exists("File", fname))
    par = bool(frappe.db.exists(parent[0], parent[1])) if parent[0] and parent[1] else None
    after = digest(path)
    kept = after == before
    refused = not refusal.startswith("not refused")
    ok = refused and row and kept and not queued
    if not refused and together:
        # the parent's own on_trash (its refusal) was skipped by the server code and the File guard does not refuse once the parent row is gone:
        # the parent and the file go TOGETHER (no refused delete, no row without bytes). Not FDEL; reported as an open question (FDEL_FIX_D124.md).
        ok = row and kept and not queued
        refusal = "not refused: the parent and this file were deleted together"
    detail = (f"file={fname} refusal=<{refusal}> refused_but_disk_delete_queued={len(queued)} finish={finish} file_row={'kept' if row else 'GONE'} "
              f"bytes={'kept' if kept else ('LOST' if after is None else 'CHANGED')}" + (f" parent_row={'kept' if par else 'GONE'}" if par is not None else ""))
    _out(f"a_{kind}_{route}_bytes_kept", ok, detail)
    _write_back(path, data, fname, f"{kind} {route}")
    frappe.db.commit()


def protected_routes(found):
    routes = ("doc_delete_then_commit", "delete_doc_ignore_permissions_by_a_cashier_then_commit", "savepoint_rollback_then_commit",
              "job_catches_then_its_own_commit", "parent_delete_skipping_its_on_trash")
    for kind, _g in KINDS:
        f = found[kind]
        if not f.get("any"):
            _out(f"a_{kind}_fixture_found", False, "no protected File of this kind with its bytes on the site (an earlier suite should have left one)")
            continue
        _info(f"{kind}: borrowed file {f.get('any')} (parent route: {f.get('attached') or 'none attached'})")
        for route in routes:
            fname = f.get("attached") if route == "parent_delete_skipping_its_on_trash" else (f.get("attached") or f.get("any"))
            if not fname:
                _out(f"a_{kind}_{route}_bytes_kept", False, "no protected File of this kind attached to a deletable parent")
                continue
            try:
                route_case(kind, fname, route)
            except Exception as e:  # noqa: BLE001
                try:
                    frappe.db.rollback()
                except Exception:  # noqa: BLE001
                    pass
                _out(f"a_{kind}_{route}_bytes_kept", False, "unexpected: " + _err(e))


def positive_controls():
    """An UNPROTECTED file still loses its row and its bytes in the same routes."""
    def gone(f, path):
        return not frappe.db.exists("File", f.name), digest(path) is None

    def one(label, act, finish="commit"):
        def run():
            f, data = plain_file(label)
            path = f.get_full_path()
            before = digest(path)
            r = act(f)
            if finish == "commit":
                frappe.db.commit()
            else:
                frappe.db.rollback()
            g_row, g_bytes = gone(f, path)
            return before is not None and g_row and g_bytes, f"bytes_before={'present' if before else 'MISSING'} {r or ''} row={'gone' if g_row else 'kept'} bytes={'gone' if g_bytes else 'kept'}"
        return run
    check("f_unprotected_file_doc_delete_row_and_bytes_go_positive_control", one("pc1", lambda f: frappe.get_doc("File", f.name).delete()))
    check("f_unprotected_file_delete_doc_ignore_permissions_by_a_cashier_row_and_bytes_go_positive_control",
          one("pc2", lambda f: as_user(CTX["cashier"], lambda: frappe.delete_doc("File", f.name, ignore_permissions=True))))
    check("f_unprotected_file_job_delete_then_its_own_commit_row_and_bytes_go_positive_control",
          one("pc3", lambda f: in_job(lambda: frappe.delete_doc("File", f.name, ignore_permissions=True)), finish="none"))

    def parent():
        todo = frappe.get_doc({"doctype": "ToDo", "description": f"TEST FDELFIX parent {TAG}"}).insert(ignore_permissions=True)
        f, data = plain_file("pc4", attached=("ToDo", todo.name))
        path = f.get_full_path()
        before = digest(path)
        frappe.delete_doc("ToDo", todo.name, ignore_on_trash=True, force=True)
        frappe.db.commit()
        g_row, g_bytes = gone(f, path)
        return before is not None and g_row and g_bytes and not frappe.db.exists("ToDo", todo.name), f"row={'gone' if g_row else 'kept'} bytes={'gone' if g_bytes else 'kept'}"
    check("f_unprotected_file_parent_delete_skipping_its_on_trash_row_and_bytes_go_positive_control", parent)


def controller_checks():
    def cls():
        need_fg()
        rows = frappe.get_all("File", filters={"is_folder": 0}, pluck="name", limit=1)
        t = type(frappe.get_doc("File", rows[0])) if rows else None
        hooks = frappe.get_hooks("override_doctype_class") or {}
        return (t is FG.PARISFile and (hooks.get("File") or [None])[-1] == "paris_erp.file_guard.PARISFile"
                and (hooks.get("Company") or [None])[-1] == "paris_erp.overrides.PARISCompany"
                and (hooks.get("Customize Form") or [None])[-1] == "paris_erp.overrides.PARISCustomizeForm"), f"class={getattr(t, '__module__', None)}.{getattr(t, '__name__', None)}"
    check("a_file_rows_are_parisfile_and_company_customize_form_overrides_kept", cls)

    def pinned():
        need_fg()
        import inspect
        from frappe.core.doctype.file.file import File
        problems = FG.controller_check()
        live = G.source_hash(inspect.getsource(File.on_trash))
        return not problems, f"frappe={frappe.__version__} live_sha256={live[:16]} pinned={G.FRAPPE_ON_TRASH_SHA256[:16]} problems={problems[1:] if problems else []}"
    check("a_frappe_file_on_trash_is_the_pinned_16_60_2_source_re_check_fdel_on_upgrade", pinned)

    def hooks_kept():
        need_fg()
        on_trash = frappe.get_doc_hooks().get("File", {}).get("on_trash") or []
        on_trash = [on_trash] if isinstance(on_trash, str) else list(on_trash)
        missing = [g for g in G.REQUIRED_GUARDS if g not in on_trash]
        order = G.guard_order(on_trash)
        return not missing and set(G.REQUIRED_GUARDS) <= set(order), f"doc_event_guards={len(on_trash)} missing={missing} run_first={len(order)}"
    check("a_doc_event_file_guards_kept_and_all_run_first", hooks_kept)

    def scheduled():
        need_fg()
        cron = (frappe.get_hooks("scheduler_events") or {}).get("cron") or {}
        keys = [k for k, v in cron.items() if "paris_erp.file_guard.scheduled" in (v or [])]
        job = frappe.db.exists("Scheduled Job Type", {"method": "paris_erp.file_guard.scheduled"})
        return len(keys) == 1 and bool(job), f"cron={keys} scheduled_job_type={'yes' if job else 'no'}"
    check("c_daily_missing_files_check_is_scheduled", scheduled)


# ---------------------------------------------------------------- C: the daily check
def daily_checks():
    from paris_erp import clock
    need_fg()
    day = str(clock.today())
    keep, kdata = plain_file("present")
    kpath = keep.get_full_path()
    kst = os.stat(kpath)
    miss, mdata = plain_file("missing")
    mpath = miss.get_full_path()
    os.remove(mpath)
    t0 = now_datetime()
    wa0 = frappe.db.count("PARIS WhatsApp Message", {"message": ["like", "PARIS files:%"]})
    r1 = FG.daily_check(day)
    frappe.db.commit()
    CTX["daily"] = r1
    aud = frappe.get_all("PARIS Audit Log", filters={"event": G.EVENT_FOUND, "rule": G.dedupe_key(day, FG.find_missing()[0])},
                         fields=["name", "sensitivity", "outcome", "reference_doctype"])
    wa = frappe.get_all("PARIS WhatsApp Message", filters={"name": r1.get("alert") or "-"}, fields=["name", "status", "message"])
    check("c_daily_check_lists_a_file_row_whose_bytes_are_gone", lambda: (miss.name in r1["names"] and keep.name not in r1["names"],
                                                                        f"files={r1['files']} missing={r1['missing']} listed_ours={miss.name in r1['names']} present_not_listed={keep.name not in r1['names']}"))
    check("c_daily_check_writes_an_owner_audit_row", lambda: (len(aud) == 1 and aud[0].sensitivity == "owner" and aud[0].outcome == "allowed",
                                                            f"rows={len(aud)} sensitivity={aud[0].sensitivity if aud else None}"))
    check("c_daily_check_queues_one_owner_alert_pending_never_sent", lambda: (len(wa) == 1 and wa[0].status == "Pending" and (wa[0].message or "").startswith("PARIS files:")
                                                                             and frappe.db.count("PARIS WhatsApp Message", {"message": ["like", "PARIS files:%"]}) == wa0 + 1,
                                                                             f"status={wa[0].status if wa else None} queued_now={frappe.db.count('PARIS WhatsApp Message', {'message': ['like', 'PARIS files:%']}) - wa0}"))
    r2 = FG.daily_check(day)
    frappe.db.commit()
    aud2 = frappe.db.count("PARIS Audit Log", {"event": G.EVENT_FOUND, "logged_at": [">=", t0]})
    check("c_daily_check_is_once_a_day_for_the_same_finding", lambda: (r2["repeat"] and not r2["alert"] and aud2 == 1
                                                                       and frappe.db.count("PARIS WhatsApp Message", {"message": ["like", "PARIS files:%"]}) == wa0 + 1,
                                                                       f"repeat={r2['repeat']} audit_rows_since_start={aud2}"))
    st2 = os.stat(kpath)
    check("c_daily_check_never_touches_a_byte", lambda: (digest(kpath) == hashlib.sha256(kdata).hexdigest() and st2.st_mtime_ns == kst.st_mtime_ns
                                                         and not os.path.exists(mpath) and bool(frappe.db.exists("File", miss.name)),
                                                         f"present_unchanged={st2.st_mtime_ns == kst.st_mtime_ns} missing_still_missing={not os.path.exists(mpath)} row_kept={bool(frappe.db.exists('File', miss.name))}"))
    CTX["missing"] = (miss.name, mpath, mdata)


# ---------------------------------------------------------------- C: who may list and restore
def make_profile(users):
    comp = frappe.get_doc("Company", COMPANY)
    whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0, "name": ["like", "TEST-WH-BR%"]}, pluck="name", order_by="name asc") \
        or frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0}, pluck="name", order_by="name asc")
    parent = frappe.get_all("Account", filters={"company": COMPANY, "is_group": 1, "account_type": "Bank"}, pluck="name", limit=1) \
        or frappe.get_all("Account", filters={"company": COMPANY, "is_group": 1, "root_type": "Asset"}, pluck="name", order_by="lft desc", limit=1)
    cash = frappe.get_doc({"doctype": "Account", "account_name": f"TEST FDELFIX Cash {TAG}", "parent_account": parent[0], "company": COMPANY,
                           "account_type": "Cash", "is_group": 0}).insert(ignore_permissions=True).name
    cust = frappe.get_all("Customer", pluck="name", limit=1)[0]
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST FDELFIX {TAG}", "company": COMPANY, "customer": cust, "warehouse": whs[-1],
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST FDELFIX profile for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    frappe.db.commit()
    return p.name


def refused_audit(user, t0):
    return frappe.db.count("PARIS Audit Log", {"event": G.EVENT_REFUSED, "user": user, "logged_at": [">=", t0]}) if G else 0


def access_checks():
    global BASE
    from paris_erp import access_control as AC
    from paris_erp import stepup
    need_fg()
    mname, mpath, mdata = CTX["missing"]
    BASE = _find_base()
    if not BASE:
        _out("c_web_site_reachable", False, "no gunicorn answered /api/method/ping")
        return
    try:
        make_profile([CTX["cashier"], CTX["mgr"]])
        _info("POS Profile with the blind cashier and the branch manager made")
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _out("c_pos_profile_for_the_branch_users_made", False, _err(e))
    labels = {"sysmgr": "system_manager", "acc": "accounts_manager", "mgr": "branch_manager", "cashier": "blind_cashier"}
    sessions = {}
    for who in labels:
        sessions[who] = Web(CTX[who])
    _info("web sessions: " + ", ".join(f"{w}: login={s.login} me_ok={s.me == s.user}" for w, s in sessions.items()))

    def web_refusal(who, method, data):
        def run():
            s = sessions[who]
            t0 = now_datetime()
            r = s.post(method, data)
            frappe.db.rollback()
            logged = refused_audit(CTX[who], t0)
            still = not os.path.exists(mpath)
            codes = _codes(r)
            # refused at the method (ACCESS_OWNER_ONLY: the refusal is an audit row) or earlier by another PARIS request guard (its own code)
            by_gate = "[ACCESS_OWNER_ONLY]" in codes
            return (s.ok and r.status_code == 403 and bool(codes) and (logged >= 1 or not by_gate) and still,
                    f"logged_in={s.ok} {_short(r)} refusal_logged={logged} file_still_missing={still}")
        return run

    def round_of_refusals(suffix):
        for who, label in labels.items():
            check(f"c_web_missing_files_list_refused_{label}{suffix}", web_refusal(who, "paris_erp.file_guard.missing_files", {}))
            check(f"c_web_restore_refused_{label}{suffix}", web_refusal(who, "paris_erp.file_guard.restore_missing_file", {"file_name": mname}))
    round_of_refusals("")

    def console(user, fn):
        # D-072 change (GEM-1 G1, 18 Dec 2026): the refusal row is now kept by audit_log.defer (no commit inside the caller's transaction). In bench console
        # there is no request, so defer would hand the row to a worker; as F10 / F25 / T3 do, the request path is used here (rows kept for after_request)
        # and flushed by hand after the rollback. The checks below still require the row; nothing is weakened.
        from paris_erp import audit_log as AL
        was = frappe.flags.in_test
        frappe.flags.in_test = True
        try:
            r = as_user(user, fn)
            return True, f"allowed ({type(r).__name__})"
        except Exception as e:  # noqa: BLE001
            frappe.db.rollback()
            AL.flush_deferred()
            return False, _err(e)
        finally:
            frappe.flags.in_test = was

    had_owner = frappe.db.get_single_value("PARIS Settings", "owner_account")
    check("c_administrator_is_the_owner_before_one_is_designated_d033_positive_control",
          lambda: (lambda r: (r[0] or bool(had_owner), ("owner designated before this suite: skipped; " if had_owner else "") + r[1]))(console("Administrator", FG.missing_files)))
    from paris_erp import owner as OW
    try:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", CTX["owner"], update_modified=False)     # for this block only
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
            frappe.db.commit()
        owner = OW.owner_account()
        check("c_owner_designated_for_this_block", lambda: (bool(owner), str(owner)))
        t0 = now_datetime()
        check("c_administrator_refused_once_an_owner_is_designated_d036",
              lambda: (lambda r: (not r[0] and "ACCESS_OWNER_ONLY" in r[1] and refused_audit("Administrator", t0) >= 1, r[1]))(console("Administrator", FG.missing_files)))
        round_of_refusals("_owner_designated")
        if owner == CTX["owner"]:
            ow = Web(CTX["owner"])
            check("c_web_owner_lists_the_missing_files_positive_control", lambda: (lambda r: (ow.ok and r.status_code == 200 and mname in str(r.text),
                                                                                              f"logged_in={ow.ok} {_short(r)} lists_ours={mname in str(r.text)}"))(
                ow.post("paris_erp.file_guard.missing_files")))
            want_code = AC.mode() == "enforce" and stepup.required()

            def owner_web_restore():
                t0 = now_datetime()
                r = ow.post("paris_erp.file_guard.restore_missing_file", {"file_name": mname})
                frappe.db.rollback()
                codes = _codes(r)
                still = not os.path.exists(mpath)
                if want_code:
                    ok = r.status_code == 403 and any(c.startswith("[STEP_UP_REQUIRED") for c in codes) and refused_audit(CTX["owner"], t0) >= 1
                else:
                    ok = "[ACCESS_OWNER_ONLY]" not in codes
                return ok and still, f"step_up_expected={want_code} {_short(r)} file_still_missing={still}"
            check("c_web_owner_restore_without_his_code_refused_step_up", owner_web_restore)
            restore_checks()
        else:
            _out("c_owner_restore_tests_ran", False, f"another owner is designated on this site ({'set' if owner else 'none'}); the owner tests need the test owner")
    finally:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", None, update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()


def restore_checks():
    """The designated (test) owner in the console, with the request's auth method and his step-up faked as in b3_runtime_attacks.py; the backup copy
    is a fake one (the backup reads themselves are H2's and B1's tests)."""
    from paris_erp import audit_log as AL
    from paris_erp import stepup as SU
    mname, mpath, mdata = CTX["missing"]
    row = frappe.db.get_value("File", mname, ["content_hash", "file_size"], as_dict=True)
    o_auth, o_needed, o_cand = AL.auth_method, SU.needed, FG._candidates
    tmp = tempfile.mkdtemp(prefix="paris-fdelfix-rt-")
    good, bad = os.path.join(tmp, "good"), os.path.join(tmp, "bad")
    with open(good, "wb") as fh:
        fh.write(mdata)
    with open(bad, "wb") as fh:
        fh.write(b"X" * len(mdata))
    calls = []

    def fake(which):
        def gen(rel, t):
            calls.append(rel)
            yield which, "TEST fake backup copy"
        return gen

    def attempt(needed, cand):
        AL.auth_method, SU.needed = (lambda: "cookie"), (lambda: needed)
        FG._candidates = cand
        was = frappe.flags.in_test
        frappe.flags.in_test = True          # D-072 change (GEM-1 G1): the request path of audit_log.defer, flushed after the rollback (see console() above)
        try:
            r = as_user(CTX["owner"], lambda: FG.restore_missing_file(mname, reason=f"TEST FDELFIX {TAG}"))
            frappe.db.commit()
            return r, None
        except Exception as e:  # noqa: BLE001
            frappe.db.rollback()
            AL.flush_deferred()
            return None, _err(e)
        finally:
            frappe.flags.in_test = was
            AL.auth_method, SU.needed, FG._candidates = o_auth, o_needed, o_cand
    try:
        t0 = now_datetime()
        r, e = attempt(True, fake(good))
        check("c_owner_restore_without_his_code_refused_step_up_and_logged", lambda: (r is None and "STEP_UP_REQUIRED" in str(e) and not os.path.exists(mpath)
                                                                                       and not calls and refused_audit(CTX["owner"], t0) >= 1, f"{e} backup_read={bool(calls)}"))
        r, e = attempt(False, fake(bad))
        check("c_owner_restore_refuses_bytes_that_do_not_match_the_file_row", lambda: (r is None and "NO_BACKUP_COPY" in str(e) and not os.path.exists(mpath), str(e)))
        r, e = attempt(False, fake(good))
        aud = frappe.get_all("PARIS Audit Log", filters={"event": G.EVENT_RESTORED, "user": CTX["owner"], "logged_at": [">=", t0]}, fields=["reference_name", "sensitivity"])
        check("c_owner_with_his_code_restores_a_missing_file_from_a_backup_copy_logged",
              lambda: (bool(r and r.get("restored")) and digest(mpath) == hashlib.sha256(mdata).hexdigest() and len(aud) == 1 and aud[0].reference_name == mname
                       and aud[0].sensitivity == "owner", f"result={r} error={e} bytes_match={digest(mpath) == hashlib.sha256(mdata).hexdigest()} audit_rows={len(aud)}"))
        with open(bad, "wb") as fh:
            fh.write(b"OTHER BYTES " + mdata)
        st = os.stat(mpath) if os.path.exists(mpath) else None
        calls.clear()
        r, e = attempt(False, fake(bad))
        check("c_owner_restore_never_overwrites_an_existing_file", lambda: (r is None and "FILE_PRESENT" in str(e) and st is not None
                                                                           and digest(mpath) == hashlib.sha256(mdata).hexdigest() and os.stat(mpath).st_mtime_ns == st.st_mtime_ns
                                                                           and not calls, f"{e} backup_read={bool(calls)}"))
        # the real backup search, on a fresh fake file that no backup holds: refused NO_BACKUP_COPY, nothing written
        f2, d2 = plain_file("nobackup")
        p2 = f2.get_full_path()
        os.remove(p2)
        AL.auth_method, SU.needed = (lambda: "cookie"), (lambda: False)
        try:
            as_user(CTX["owner"], lambda: FG.restore_missing_file(f2.name))
            res = None
        except Exception as e2:  # noqa: BLE001
            frappe.db.rollback()
            res = _err(e2)
        finally:
            AL.auth_method, SU.needed = o_auth, o_needed
        check("c_owner_restore_with_no_backup_copy_refused_nothing_written", lambda: (res is not None and "NO_BACKUP_COPY" in res and not os.path.exists(p2), str(res)))
        check("c_owner_console_lists_the_missing_files_positive_control",
              lambda: (lambda r: (f2.name in [x.name for x in r["rows"]], f"missing={r['missing']}"))(as_user(CTX["owner"], FG.missing_files)))
        frappe.db.commit()
    finally:
        AL.auth_method, SU.needed, FG._candidates = o_auth, o_needed, o_cand
        shutil.rmtree(tmp, ignore_errors=True)


def cleanup():
    """Net zero File rows: every File this suite made is deleted (its bytes go with it, or were never there)."""
    frappe.set_user("Administrator")
    left = []
    for name in MADE_FILES:
        try:
            if frappe.db.exists("File", name):
                frappe.delete_doc("File", name, ignore_permissions=True)
                frappe.db.commit()
        except Exception as e:  # noqa: BLE001
            frappe.db.rollback()
            left.append(f"{name}: {_err(e)}")
    _out("z_cleanup_no_file_row_left_by_this_suite", not left and not any(frappe.db.exists("File", n) for n in MADE_FILES), f"made={len(MADE_FILES)} left={left[:3]}")


def run():
    _info("start")          # the first printed line follows bench console's IPython prompt on the same line: it is this INFO line, never a CHECK line
    frappe.set_user("Administrator")
    _info(f"frappe {frappe.__version__}; file_guard {'loaded' if FG else 'MISSING: ' + str(FG_ERR)}")
    CTX["cashier"] = make_user("cash", ["PARIS Cashier"])
    CTX["mgr"] = make_user("mgr", ["PARIS Branch Manager"])
    CTX["acc"] = make_user("acc", ["Accounts Manager"])
    CTX["sysmgr"] = make_user("sys", ["System Manager"])
    CTX["owner"] = make_user("ownr", ["System Manager"])
    found = borrowed()
    _info("borrowed: " + ", ".join(f"{k}={'yes' if v.get('any') else 'NO'}/{'attached' if v.get('attached') else '-'}" for k, v in found.items()))
    for name, fn in (("controller", controller_checks), ("protected routes", lambda: protected_routes(found)), ("controls", positive_controls),
                     ("daily", daily_checks), ("access", access_checks)):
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
    try:
        cleanup()
    except Exception as e:  # noqa: BLE001
        _out("z_cleanup_completed", False, _err(e))
    frappe.set_user("Administrator")
    print(f"CHECK {SYS} script_finished=" + ("PASS" if RES else "FAIL"), flush=True)
'''
exec(compile(SRC, "paris_fdelfix_runtime", "exec"), {"__name__": "__paris_fdelfix__"})

print("INFO paris_fdelfix end of script", flush=True)
