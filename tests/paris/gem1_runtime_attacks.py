"""GEM-1 (queued 18 Dec 2026): prove or disprove by runtime tests three points of Gemini's review of FDEL-FIX. CHECK paris_gem1 <name>=PASS|FAIL.

G1  restore_missing_file's refuse() and _gate() call frappe.db.commit() before they throw, to keep the refusal's audit row. A commit there also commits
    whatever the CALLER wrote earlier in the same transaction. Test: server code makes a pending write (a ToDo), then the restore / the list is refused
    (at the gate: a non-owner; inside the restore: an unknown file, with the gate passed by the test); the caller's transaction is rolled back after
    the refusal. PASS = the pending write is NOT in the database. Kept as checks: the refusal row still exists (the request path: rows kept for
    after_request, written after the rollback; flushed here by hand as F10 / F25 / T3 do).
G2  PARISFile.on_trash runs the paris_erp File guards and the doc_events run them again. Test: an ALLOWED delete of an UNPROTECTED file (attached to a
    ToDo) leaves at most ONE row of each kind (comment, deleted document, PARIS audit row, deferred audit row, error log): no doubles. Also a REFUSED
    delete of a protected file records at most one refusal row per event.
G4  A NON-protected File row sharing the file_url of a PROTECTED row is deleted (Frappe 16.60.2 File._delete_file_on_disk decides whether the bytes are
    shared by content_hash). Variants: the twin as Frappe makes it, the twin with another content_hash, the twin with no content_hash (both set on the
    server). PASS = the protected row and its exact bytes are kept. Positive control: an unshared unprotected file loses its bytes.
Fake data only; TEST users with random passwords; only CHECK / INFO lines are printed, never a password or a traceback. Every File row and ToDo this
suite makes is deleted at the end, and any protected bytes lost in a measurement are written back.
Script shape: bench console is an EMBEDDED IPython shell; the whole script is one raw string run by exec() in a fresh namespace."""
SRC = r'''
import hashlib
import inspect
import os
import re
import secrets

import frappe
from frappe.utils import cint, now_datetime

SYS = "paris_gem1"
TAG = secrets.token_hex(3)
RES = []
CTX = {}
MADE_FILES = []
MADE_TODOS = []
RESTORE = {}               # path -> exact bytes of a protected file measured by G4 (written back if lost)
try:
    from paris_erp import file_guard as FG
    from paris_erp import file_guard_logic as G
    from paris_erp import audit_log as AL
    FG_ERR = None
except Exception as _e:  # noqa: BLE001
    FG, G, AL, FG_ERR = None, None, None, f"{type(_e).__name__}: {str(_e)[:100]}"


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
    email = f"gem1.{key}.{TAG}@example.com"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"GEM1 {key}", "send_welcome_email": 0,
                        "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"})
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


def pending_todo(label):
    """A write of the CALLER, not committed."""
    t = frappe.get_doc({"doctype": "ToDo", "description": f"TEST GEM1 pending write {label} {TAG}"}).insert(ignore_permissions=True)
    MADE_TODOS.append(t.name)
    return t.name


def refused_rows(user, t0):
    return frappe.db.count("PARIS Audit Log", {"event": G.EVENT_REFUSED, "user": user, "logged_at": [">=", t0]})


class in_test_mode:
    """The request path of audit_log.defer: rows kept in memory for after_request (flush_deferred), not handed to a worker."""
    def __enter__(self):
        self.was = frappe.flags.in_test
        frappe.flags.in_test = True
        frappe.local.paris_deferred_logs = []
        return self

    def __exit__(self, *a):
        frappe.flags.in_test = self.was
        return False


# ================================================================================================================================ G1
def g1_case(label, user, call, code):
    """A pending write of the caller, then the refused call, then the caller's rollback: is the pending write in the database?"""
    def run():
        need_fg()
        frappe.db.rollback()
        frappe.set_user("Administrator")
        todo = pending_todo(label)
        err = None
        try:
            as_user(user, call)
        except Exception as e:  # noqa: BLE001
            err = _err(e)
        frappe.local.message_log = []
        frappe.db.rollback()                 # the caller's transaction ends without a commit
        kept = bool(frappe.db.exists("ToDo", todo))
        if kept:
            frappe.delete_doc("ToDo", todo, ignore_permissions=True, force=True)
            frappe.db.commit()
        refused = bool(err) and code in err
        return refused and not kept, f"refusal=<{err}> callers_pending_write={'COMMITTED by the refusal' if kept else 'not committed'}"
    return run


def g1_row_case(label, user, call, code):
    """The same refusal on the request path: after the caller's rollback the refusal row is still written (flushed as after_request does)."""
    def run():
        need_fg()
        frappe.db.rollback()
        t0 = now_datetime()
        err = None
        with in_test_mode():
            todo = pending_todo(label)
            try:
                as_user(user, call)
            except Exception as e:  # noqa: BLE001
                err = _err(e)
            frappe.local.message_log = []
            frappe.db.rollback()
            AL.flush_deferred()
        frappe.db.commit()
        n = refused_rows(user, t0)
        kept = bool(frappe.db.exists("ToDo", todo))
        if kept:
            frappe.delete_doc("ToDo", todo, ignore_permissions=True, force=True)
            frappe.db.commit()
        return bool(err) and code in err and n >= 1, f"refusal=<{err}> refusal_rows={n} callers_pending_write={'committed' if kept else 'not committed'}"
    return run


def g1_checks():
    from paris_erp import backup as B
    need_fg()
    plain = CTX["plain"]
    nofile = f"gem1-no-such-file-{TAG}"
    check("g1_gate_refusal_of_the_list_does_not_commit_the_callers_pending_write",
          g1_case("gate-list", plain, FG.missing_files, "ACCESS_OWNER_ONLY"))
    check("g1_gate_refusal_of_the_restore_does_not_commit_the_callers_pending_write",
          g1_case("gate-restore", plain, lambda: FG.restore_missing_file(nofile), "ACCESS_OWNER_ONLY"))
    check("g1_gate_refusal_row_still_written_after_the_callers_rollback",
          g1_row_case("gate-row", plain, lambda: FG.restore_missing_file(nofile), "ACCESS_OWNER_ONLY"))
    # refuse() inside the restore: the gate and the reader check are passed by the test (only the owner with his code passes them for real: fdelfix)
    o_gate, o_reader = FG._gate, B._require_reader
    FG._gate, B._require_reader = (lambda *a, **k: None), (lambda *a, **k: None)
    try:
        check("g1_restore_refuse_does_not_commit_the_callers_pending_write",
              g1_case("refuse", "Administrator", lambda: FG.restore_missing_file(nofile), "FILE_UNKNOWN"))
        check("g1_restore_refuse_row_still_written_after_the_callers_rollback",
              g1_row_case("refuse-row", "Administrator", lambda: FG.restore_missing_file(nofile), "FILE_UNKNOWN"))
    finally:
        FG._gate, B._require_reader = o_gate, o_reader

    def control():
        todo = pending_todo("control")
        frappe.db.commit()
        return bool(frappe.db.exists("ToDo", todo)), "a committed ToDo is found (the measurement sees a commit)"
    check("g1_a_committed_write_is_found_positive_control", control)


# ================================================================================================================================ G2
def plain_file(label, attached=None):
    data = f"TEST GEM1 unprotected {TAG} {label} {secrets.token_hex(8)}\n".encode("utf-8")
    d = {"doctype": "File", "file_name": f"gem1-{label}-{TAG}.txt", "is_private": 1, "content": data}
    if attached:
        d.update({"attached_to_doctype": attached[0], "attached_to_name": attached[1]})
    f = frappe.get_doc(d)
    f.insert(ignore_permissions=True)
    frappe.db.commit()
    MADE_FILES.append(f.name)
    return frappe.get_doc("File", f.name), data


def side_rows(names, t0):
    """{kind: count} of rows made since t0 that name one of `names` (the file, its parent)."""
    out = {}
    names = [n for n in names if n]
    for r in frappe.get_all("Comment", filters={"reference_name": ["in", names], "creation": [">=", t0]}, fields=["comment_type"]):
        k = f"Comment:{r.comment_type}"
        out[k] = out.get(k, 0) + 1
    for r in frappe.get_all("Deleted Document", filters={"deleted_name": ["in", names], "creation": [">=", t0]}, fields=["deleted_doctype"]):
        k = f"Deleted Document:{r.deleted_doctype}"
        out[k] = out.get(k, 0) + 1
    seen = {}
    for field in ("reference_name", "target_name"):
        for r in frappe.get_all("PARIS Audit Log", filters={field: ["in", names], "logged_at": [">=", t0]}, fields=["name", "event"]):
            seen[r.name] = r.event                  # one row counted once, whichever field names the file
    for ev in seen.values():
        k = f"PARIS Audit Log:{ev}"
        out[k] = out.get(k, 0) + 1
    n_err = frappe.db.count("Error Log", {"creation": [">=", t0]})
    if n_err:
        out["info:Error Log (any, not counted as a double)"] = n_err
    return out


def guard_counter():
    """Wraps every paris_erp File on_trash guard (doc_events call frappe.get_attr each time; PARISFile too): {path: calls}."""
    calls = {}
    saved = []
    paths = G.guard_order(frappe.get_doc_hooks().get("File", {}).get("on_trash"))
    for path in paths:
        mod_name, fn_name = path.rsplit(".", 1)
        mod = frappe.get_module(mod_name)
        orig = getattr(mod, fn_name)

        def wrap(*a, _orig=orig, _path=path, **k):
            calls[_path] = calls.get(_path, 0) + 1
            return _orig(*a, **k)
        saved.append((mod, fn_name, orig))
        setattr(mod, fn_name, wrap)

    def undo():
        for mod, fn_name, orig in saved:
            setattr(mod, fn_name, orig)
    return calls, undo


def g2_checks():
    need_fg()

    def allowed():
        todo = frappe.get_doc({"doctype": "ToDo", "description": f"TEST GEM1 parent {TAG}"}).insert(ignore_permissions=True)
        frappe.db.commit()
        MADE_TODOS.append(todo.name)
        f, data = plain_file("g2", attached=("ToDo", todo.name))
        path = f.get_full_path()
        frappe.db.commit()
        t0 = now_datetime()
        calls, undo = guard_counter()
        deferred = []
        try:
            with in_test_mode():
                frappe.delete_doc("File", f.name, ignore_permissions=True)
                deferred = list(frappe.local.paris_deferred_logs or [])
                AL.flush_deferred()
            frappe.db.commit()
        finally:
            undo()
        rows = side_rows([f.name, todo.name], t0)
        dev = {}
        for d in deferred:
            dev[d["event"]] = dev.get(d["event"], 0) + 1
        doubles = {k: n for k, n in list(rows.items()) + [("deferred:" + e, n) for e, n in dev.items()] if n > 1 and not k.startswith("info:")}
        gone = not frappe.db.exists("File", f.name) and digest(path) is None
        _info(f"g2 allowed delete: each paris_erp File on_trash guard ran {sorted(set(calls.values()))} time(s) ({len(calls)} guards); rows={rows} deferred={dev}")
        return gone and not doubles, f"file_row_and_bytes_gone={gone} rows={rows} deferred={dev} doubles={doubles or 'none'}"
    check("g2_allowed_delete_of_an_unprotected_file_leaves_no_double_row", allowed)

    def refused():
        x = protected_files(1)
        if not x:
            return False, "no protected File with its bytes on the site (an earlier suite should have left one)"
        name, kind = x[0]
        t0 = now_datetime()
        calls, undo = guard_counter()
        err, deferred = None, []
        try:
            with in_test_mode():
                frappe.db.savepoint("paris_gem1_g2")
                try:
                    frappe.delete_doc("File", name, ignore_permissions=True)
                except Exception as e:  # noqa: BLE001
                    err = _err(e)
                frappe.db.rollback(save_point="paris_gem1_g2")
                deferred = list(frappe.local.paris_deferred_logs or [])
                frappe.local.paris_deferred_logs = []        # measured only: nothing written for this probe
            frappe.local.message_log = []
            frappe.db.rollback()
        finally:
            undo()
        rows = side_rows([name], t0)
        dev = {}
        for d in deferred:
            dev[d["event"]] = dev.get(d["event"], 0) + 1
        doubles = {k: n for k, n in list(rows.items()) + [("deferred:" + e, n) for e, n in dev.items()] if n > 1 and not k.startswith("info:")}
        return bool(err) and not doubles and frappe.db.exists("File", name), (f"file={name} guard={kind} refusal=<{err}> guard_calls={sum(calls.values())} "
                                                                               f"rows={rows} deferred={dev} doubles={doubles or 'none'}")
    check("g2_refused_delete_of_a_protected_file_records_at_most_one_row_per_event", refused)


# ================================================================================================================================ G4
def protected_files(limit):
    """[(name, guard)]: File rows with their bytes on disk that a paris_erp guard refuses to delete (one per guard, newest first)."""
    out, seen = [], set()
    rows = frappe.get_all("File", filters={"is_folder": 0}, fields=["name", "file_url"], order_by="creation desc", limit_page_length=0)
    paths = G.guard_order(frappe.get_doc_hooks().get("File", {}).get("on_trash"))
    for r in rows:
        if len(out) >= limit:
            break
        url = r.file_url or ""
        if not (url.startswith("/private/files/") or url.startswith("/files/")) or r.name in MADE_FILES:
            continue
        try:
            doc = frappe.get_doc("File", r.name)
            if not os.path.isfile(doc.get_full_path()):
                continue
        except Exception:  # noqa: BLE001
            continue
        for p in paths:
            if p in seen:
                continue
            try:
                with in_test_mode():
                    frappe.get_attr(p)(doc, "on_trash")
                    frappe.local.paris_deferred_logs = []
                continue
            except Exception:  # noqa: BLE001
                frappe.local.paris_deferred_logs = []
                frappe.local.message_log = []
                seen.add(p)
                out.append((r.name, p.split(".")[1]))
                break
    frappe.db.rollback()
    return out


def twin_case(xname, guard, variant):
    x = frappe.get_doc("File", xname)
    xpath = x.get_full_path()
    with open(xpath, "rb") as fh:
        xdata = fh.read()
    RESTORE[xpath] = (xdata, xname)
    before = hashlib.sha256(xdata).hexdigest()
    twin, made, deleted = None, "not made", "not tried"
    try:
        t = frappe.get_doc({"doctype": "File", "file_url": x.file_url, "is_private": cint(x.is_private), "file_name": f"gem1-twin-{variant}-{TAG}{os.path.splitext(x.file_url)[1]}"})
        t.insert(ignore_permissions=True)
        frappe.db.commit()
        twin = t.name
        MADE_FILES.append(twin)
        made = "made"
        if variant != "as_frappe_makes_it":
            frappe.db.set_value("File", twin, "file_url", x.file_url, update_modified=False)
            frappe.db.set_value("File", twin, "content_hash", secrets.token_hex(16) if variant == "another_content_hash" else None, update_modified=False)
            frappe.db.commit()
        trow = frappe.db.get_value("File", twin, ["file_url", "content_hash"], as_dict=True)
        made += f" same_url={trow.file_url == x.file_url} same_hash={bool(trow.content_hash) and trow.content_hash == x.content_hash} twin_hash={'set' if trow.content_hash else 'none'}"
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        made = "refused at insert: " + _err(e)
    if twin:
        try:
            frappe.delete_doc("File", twin, ignore_permissions=True)
            frappe.db.commit()
            deleted = "deleted"
        except Exception as e:  # noqa: BLE001
            frappe.db.rollback()
            deleted = "delete refused: " + _err(e)
    row = bool(frappe.db.exists("File", xname))
    kept = digest(xpath) == before
    if not kept:
        os.makedirs(os.path.dirname(xpath), exist_ok=True)
        with open(xpath, "wb") as fh:
            fh.write(xdata)
        _info(f"g4 {variant}: the protected bytes were written back after the measurement (the check recorded the loss)")
    return row and kept, f"protected={xname} guard={guard} twin={made}; twin {deleted}; protected_row={'kept' if row else 'GONE'} bytes={'kept' if kept else 'LOST'}"


def g4_checks():
    need_fg()
    from frappe.core.doctype.file.file import File
    try:
        src = inspect.getsource(File._delete_file_on_disk)
        _info(f"g4 frappe {frappe.__version__} File._delete_file_on_disk sha256={hashlib.sha256(src.encode()).hexdigest()[:16]} decides by content_hash: {'content_hash' in src}")
    except Exception as e:  # noqa: BLE001
        _info("g4 File._delete_file_on_disk source not readable: " + _err(e))
    meta = frappe.get_meta("File")
    _info("g4 File fields read_only: " + ", ".join(f"{f}={cint((meta.get_field(f) or frappe._dict()).read_only)}" for f in ("file_url", "content_hash")))
    xs = protected_files(8)
    _info("g4 protected files found: " + (", ".join(f"{g}" for _n, g in xs) or "none"))
    if not xs:
        _out("g4_protected_fixture_found", False, "no protected File with its bytes on the site (an earlier suite should have left one)")
        return
    for variant in ("as_frappe_makes_it", "another_content_hash", "no_content_hash"):
        for name, guard in xs:
            check(f"g4_twin_{variant}_deleted_protected_bytes_kept_{guard}", lambda n=name, g=guard, v=variant: twin_case(n, g, v))

    def control():
        f, data = plain_file("g4pc")
        path = f.get_full_path()
        before = digest(path)
        frappe.delete_doc("File", f.name, ignore_permissions=True)
        frappe.db.commit()
        return before is not None and digest(path) is None, f"bytes_before={'present' if before else 'MISSING'} after={'gone' if digest(path) is None else 'kept'}"
    check("g4_unshared_unprotected_file_loses_its_bytes_positive_control", control)


# ================================================================================================================================ run
def cleanup():
    frappe.set_user("Administrator")
    left = []
    for name in MADE_FILES:
        try:
            if frappe.db.exists("File", name):
                frappe.delete_doc("File", name, ignore_permissions=True)
                frappe.db.commit()
        except Exception as e:  # noqa: BLE001
            frappe.db.rollback()
            # a twin this suite made on a protected file_url is itself refused by that file's guard (it points at the protected bytes):
            # remove only its table row, never anything on disk (the bytes belong to the protected row)
            try:
                url = frappe.db.get_value("File", name, "file_url")
                if url and frappe.db.count("File", {"file_url": url, "name": ["!=", name]}):
                    frappe.db.delete("File", {"name": name})
                    frappe.db.commit()
                    continue
            except Exception:  # noqa: BLE001
                frappe.db.rollback()
            left.append(f"{name}: {_err(e)}")
    for path, (data, xname) in RESTORE.items():
        if frappe.db.exists("File", xname) and digest(path) != hashlib.sha256(data).hexdigest():
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as fh:
                fh.write(data)
            _info(f"cleanup: the bytes of protected file {xname} were written back")
    for name in MADE_TODOS:
        try:
            if frappe.db.exists("ToDo", name):
                frappe.delete_doc("ToDo", name, ignore_permissions=True, force=True)
                frappe.db.commit()
        except Exception as e:  # noqa: BLE001
            frappe.db.rollback()
            left.append(f"{name}: {_err(e)}")
    _out("z_cleanup_no_file_or_todo_left_by_this_suite", not left and not any(frappe.db.exists("File", n) for n in MADE_FILES),
         f"files={len(MADE_FILES)} todos={len(MADE_TODOS)} left={left[:3]}")


def run():
    _info("start")          # the first printed line follows bench console's IPython prompt on the same line: it is this INFO line, never a CHECK line
    frappe.set_user("Administrator")
    _info(f"frappe {frappe.__version__}; file_guard {'loaded' if FG else 'MISSING: ' + str(FG_ERR)}")
    CTX["plain"] = make_user("plain", ["PARIS Cashier"])
    for name, fn in (("g1", g1_checks), ("g2", g2_checks), ("g4", g4_checks)):
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            try:
                frappe.db.rollback()
            except Exception:  # noqa: BLE001
                pass
            _out(f"group_{name}_completed", False, _err(e))
        finally:
            frappe.set_user("Administrator")
            frappe.flags.in_test = False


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
exec(compile(SRC, "paris_gem1_runtime", "exec"), {"__name__": "__paris_gem1__"})

print("INFO paris_gem1 end of script", flush=True)
