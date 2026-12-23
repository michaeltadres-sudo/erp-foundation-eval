"""D-057 NF-1: Frappe's Recorder and the other request / job capture and replay tools, closed for every user on every path; secrets kept out of every log a non-owner can read.

Why: Frappe's own before_request hook `frappe.recorder.record` (it runs first, before any app) keeps the request headers (Cookie, X-Paris-Proof) and form_dict (the owner's
step-up code) when the Redis flag `recorder-intercept` is set, and dumps them to Redis after the response, where `frappe.recorder.get` / `export_data` and the virtual doctype
Recorder show them to Administrator (review B, RB_REC). PARIS cannot reorder Frappe's hooks, so:

  neutralise()     PARIS before_request and before_job: the Recorder object of the request / job is cleaned up and removed BEFORE it can be dumped (what Frappe's own
                   do_not_record does), and the flag is put back to False, whatever set it (a route, the bench, Redis directly).
  purge()          after_migrate and the 5-minute sealer job: the flag off, the recorder config and every stored recording deleted.
  request_rule()   PARIS before_request: the whitelisted methods of the Recorder are refused for EVERYBODY (owner included: a profiler is a server, bench, tool), by the
                   function Frappe will run (blind.method_of: /api/method, /api/v1, /api/v2, cmd=, aliases); the doctypes Recorder / Recorder Query / Recorder Suggested
                   Index are refused on every document route; System Console, RQ Job, Console Log and the "run a scheduled job now" methods are the owner's alone (with
                   his step-up, access_control.require_owner).
  scrub()          Error Log, Integration Request, Webhook Request Log, Scheduled Job Log, Access Log: before insert (and a sweep in the sealer job) the values of the
                   step-up code fields and anything shaped like a device proof are masked; Frappe's own mask (frappe.utils.logger.sanitized_dict) does not cover `otp`.
"""
import json
import re

import frappe

RECORDER_FLAG, RECORDER_CONFIG = "recorder-intercept", "recorder-config"
RECORDER_HASHES = ("recorder-requests", "recorder-requests-sparse")

CLOSED_METHODS = frozenset({
    "frappe.recorder.status", "frappe.recorder.start", "frappe.recorder.stop", "frappe.recorder.get", "frappe.recorder.export_data", "frappe.recorder.delete",
    "frappe.recorder.import_data", "frappe.core.doctype.recorder.recorder.add_indexes", "frappe.core.doctype.recorder.recorder.optimize",
})
OWNER_METHODS = frozenset({
    "frappe.desk.doctype.system_console.system_console.execute_code", "frappe.desk.doctype.system_console.system_console.show_processlist",
    "frappe.core.doctype.rq_job.rq_job.remove_failed_jobs", "frappe.core.doctype.rq_job.rq_job.stop_job",
    "frappe.core.doctype.scheduled_job_type.scheduled_job_type.execute_event", "frappe.core.doctype.scheduled_job_type.scheduled_job_type.skip_next_execution",
})
CLOSED_DOCTYPES = frozenset({"recorder", "recorder query", "recorder suggested index"})
OWNER_DOCTYPES = frozenset({"rq job", "console log", "system console"})
DOCTYPE_ARGS = ("doctype", "dt", "parent", "ref_doctype", "reference_doctype")

SECRET_KEYS = frozenset({"otp", "totp", "stepup_otp", "second_person_secret", "recovery_code", "x-paris-proof", "cookie", "authorization", "x-frappe-csrf-token"})
PROOF_RE = re.compile(r"v2\.[0-9a-f]{32}\.\d{10}\.[A-Za-z0-9_-]{16,64}\.[A-Za-z0-9_-]+|[0-9a-f]{32}\.\d{10}\.[A-Za-z0-9_-]{16,64}\.[A-Za-z0-9_-]{40,}")
OTP_FIELD_RE = re.compile(r"""(["']?(?:otp|totp|stepup_otp|second_person_secret|recovery_code)["']?\s*[:=]\s*["']?)([^"'&,}\s]+)""", re.I)
MASK = "********"
SCRUB_DOCTYPES = {"Error Log": ("error", "metadata", "method"), "Integration Request": ("data", "output", "error", "request_headers", "response_headers"),
                  "Webhook Request Log": ("headers", "data", "response"), "Scheduled Job Log": ("details", "debug_log"), "Access Log": ("filters", "page")}


# ---------------------------------------------------------------------------------------------------------------- recording
def neutralise(*args, **kwargs):
    rec = getattr(frappe.local, "_recorder", None)
    if rec is None:
        return
    try:
        rec.cleanup()
    except Exception:  # noqa: BLE001  (the object is removed whatever its cleanup says)
        pass
    try:
        del frappe.local._recorder
    except AttributeError:
        pass
    try:
        frappe.client_cache.set_value(RECORDER_FLAG, False)
        frappe.cache.delete_value(RECORDER_CONFIG)
    except Exception:  # noqa: BLE001
        pass


def purge():
    """The flag off and every recording deleted (after_migrate, the sealer job, the bench)."""
    try:
        frappe.client_cache.set_value(RECORDER_FLAG, False)
    except Exception:  # noqa: BLE001
        pass
    frappe.cache.delete_value(RECORDER_CONFIG)
    for h in RECORDER_HASHES:
        frappe.cache.delete_value(h)
    return {"purged": list(RECORDER_HASHES)}


# ---------------------------------------------------------------------------------------------------------------- routes
def _doctype_named(path, fd):
    from paris_erp.access_control import key

    names = []
    for p in ("/api/resource/", "/api/v1/resource/", "/api/v2/document/", "/api/v2/doctype/", "/app/"):
        if path.startswith(p):
            names.append(path[len(p):].split("/")[0].replace("-", " "))
    for a in DOCTYPE_ARGS:
        v = fd.get(a)
        if isinstance(v, str):
            names.append(v)
    for a in ("doc", "docs"):
        v = fd.get(a)
        if isinstance(v, str) and v.strip().startswith("{"):
            try:
                names.append((json.loads(v) or {}).get("doctype") or "")
            except ValueError:
                pass
        elif isinstance(v, dict):
            names.append(v.get("doctype") or "")
    from urllib.parse import unquote

    return {key(unquote(n)) for n in names if n}


def _refuse(what):
    from paris_erp import access_control as AC

    AC._refuse_direct("AC-CAPTURE-TOOL", what, None, why="a request capture / replay tool: closed for every user (D-057 NF-1); a server (bench) tool only")


def request_rule(user, path, fd, method):
    """Called from blind.before_request for every request (Guest and Administrator included)."""
    from paris_erp import access_control as AC

    if AC.owner_guard._skip() or AC.owner_guard._console():
        return
    if method in CLOSED_METHODS or path.rstrip("/") in ("/app/recorder",):
        _refuse(f"{method or path}")
    named = _doctype_named(path, fd)
    if named & CLOSED_DOCTYPES:
        _refuse("the Recorder doctype")
    if method in OWNER_METHODS:
        AC.require_owner(method, None, "AC-CAPTURE-OWNER")
    if named & OWNER_DOCTYPES and user not in ("", "Guest"):
        AC.require_owner("doctype " + ", ".join(sorted(named & OWNER_DOCTYPES)), None, "AC-CAPTURE-OWNER")


def no_permission(doc=None, ptype=None, user=None, *args, **kwargs):
    """has_permission hook of the Recorder doctypes: nobody (the bench reads Redis directly if ever needed)."""
    return False


def owner_permission(doc=None, ptype=None, user=None, *args, **kwargs):
    """has_permission hook of RQ Job / Console Log / System Console: the designated owner only (not impersonated); the step-up is asked by request_rule."""
    from paris_erp.owner import is_owner

    return bool(is_owner(user or frappe.session.user))


# ---------------------------------------------------------------------------------------------------------------- secrets in logs
def scrub_value(value):
    """Masks step-up codes, device proofs and secret headers in a JSON text, a dict / list or a plain text."""
    if value is None:
        return value
    if isinstance(value, dict):
        return {k: (MASK if str(k).lower() in SECRET_KEYS else scrub_value(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [scrub_value(v) for v in value]
    if not isinstance(value, str):
        return value
    text = value
    s = text.strip()
    if s[:1] in "{[":
        try:
            return json.dumps(scrub_value(json.loads(s)), default=str)
        except ValueError:
            pass
    text = PROOF_RE.sub(MASK, text)
    return OTP_FIELD_RE.sub(lambda m: m.group(1) + MASK, text)


def scrub(doc, method=None, *args, **kwargs):
    """doc_events before_insert / before_save of the log doctypes. Never stops the log itself (a failure here leaves the value to the sealer's sweep)."""
    try:
        for f in SCRUB_DOCTYPES.get(doc.doctype, ()):
            v = doc.get(f)
            if v:
                nv = scrub_value(v)
                if nv != v:
                    doc.set(f, nv)
    except Exception:  # noqa: BLE001
        pass


def sweep(limit=500):
    """The sealer job (and the bench): logs written by a path that skips doc events (a raw insert) are scrubbed too."""
    n = 0
    for dt, fields in SCRUB_DOCTYPES.items():
        if not frappe.db.table_exists(dt):
            continue
        cols = [f for f in fields if frappe.db.has_column(dt, f)]
        if not cols:
            continue
        ors = [[c, "like", pat] for c in cols for pat in ("%otp%", "%v2.%", "%X-Paris-Proof%")]
        rows = frappe.get_all(dt, or_filters=ors, fields=["name"] + cols, order_by="creation desc", limit_page_length=int(limit), ignore_permissions=True)
        for r in rows:
            upd = {c: scrub_value(r[c]) for c in cols if r.get(c) and scrub_value(r[c]) != r[c]}
            if upd:
                frappe.db.set_value(dt, r.name, upd, update_modified=False)
                n += 1
    return {"scrubbed": n}


def scheduled():
    """Every five minutes: the recorder purged, the logs swept."""
    purge()
    return sweep()


TEXT_TYPES = ("varchar", "text", "tinytext", "mediumtext", "longtext", "json")


def secret_scan(needles):
    """Bench only (CI, D-057 NF-1 proof): every text column of every table of the site's database is searched for each needle ({label: value}); a label starting with
    "code" is searched only next to an otp field name (a six-digit number alone is everywhere). The session id is allowed in tabSessions (Frappe's own session store,
    not readable through the web). Returns {label: [table(count), ...]} for the hits; {} = found nowhere."""
    from frappe.query_builder import Table
    from frappe.query_builder.functions import Count

    if getattr(frappe.local, "request", None) or getattr(frappe.local, "job", None):
        raise frappe.PermissionError("secret_scan is for the bench console only")
    cols = frappe.db.sql("select table_name, column_name from information_schema.columns where table_schema = database() and data_type in %(t)s", {"t": TEXT_TYPES}, as_dict=True)
    tables = {}
    for c in cols:
        tables.setdefault(c.table_name if "table_name" in c else c.TABLE_NAME, []).append(c.column_name if "column_name" in c else c.COLUMN_NAME)
    hits = {}
    for label, value in (needles or {}).items():
        if not value:
            continue
        pat = f"%otp%{value}%" if label.startswith("code") else f"%{value}%"
        for t, cs in tables.items():
            if label == "session id" and t == "tabSessions":
                continue
            tb = Table(t)
            crit = None
            for c in cs:
                crit = tb[c].like(pat) if crit is None else (crit | tb[c].like(pat))
            try:
                n = frappe.qb.from_(tb).select(Count("*")).where(crit).run()[0][0]
            except Exception:  # noqa: BLE001  (a view or a table that cannot be read is listed, not skipped)
                hits.setdefault("unreadable tables", []).append(t)
                continue
            if n:
                hits.setdefault(label, []).append(f"{t}({n})")
                if label.startswith("code"):
                    # paris-lab merge (diagnostic only, the verdict above is unchanged): for a code hit, the text around each place the code sits after
                    # "otp", so a report tells a stored code from a six-digit number that merely follows the word otp somewhere in a long text
                    for c in cs:
                        for (txt,) in frappe.qb.from_(tb).select(tb[c]).where(tb[c].like(pat)).limit(3).run():
                            s = str(txt or "")
                            for i in [k for k in range(len(s)) if s.startswith(value, k)][:3]:
                                j = s.rfind("otp", 0, i)
                                hits.setdefault(label + " context", []).append(
                                    f"{t}.{c}: ...{s[max(0, i - 60):i + 6 + 20]}... (last 'otp' {i - j if j >= 0 else -1} chars before)")
    return hits
