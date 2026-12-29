"""The owner's «ركّب التحديث» button on the trial copy (owner decision D-149, 26 Dec 2026, «اطلبه»). Contract 1 with the server's fixed update service
(the private note trial-update-button-interface.md; the service: deploy/trial/update/service.py).

The program only LEAVES A REQUEST and SHOWS what the service did: it runs no command, calls no outside site and holds no server key. The service (root,
a timer, one run at a time) calls the four plain functions below inside the backend container with JSON on stdin and reads one JSON line back. They
are NOT whitelisted. It trusts only `request` (^[A-Za-z0-9-]{1,40}$) and `commit` (^[0-9a-f]{40}$) from what they return.

  version()            {"contract": 1}
  pending()            {"request": null} or {"request", "commit", "requested_at"}: the oldest request still `requested`
  set_available(d)     d = {installed, candidate, state (none|waiting|ready), code, notes, checked_at}: what the owner may install now
  report(d)            d = {request, commit, state, code, detail, at, installed}: the outcome of one request; recreates a missing row (a restored
                       backup brings the database back to before the press); the same call twice changes nothing

For the owner (whitelisted; every route refused on a site whose config has no paris_trial_update = 1, so it never appears on the real system):
  status()             GET: the installed version, the version ready (and what is new in it), the last request and its outcome
  request_update(commit, password)   POST: the owner signed in as himself, his password asked again, the version he was shown; one open request at a
                       time (a second press while one waits or runs starts nothing); logged (update_requested).
What it does not protect against (D-149): whoever can push to the install branch and make the lab runs pass decides what is installed."""
import datetime
import json
import re
from zoneinfo import ZoneInfo

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import cint, cstr, get_datetime, get_system_timezone, now_datetime

DT = "PARIS Update Request"
CONTRACT = 1
COMMIT = re.compile(r"^[0-9a-f]{40}$")
REQUEST = re.compile(r"^[A-Za-z0-9-]{1,40}$")
REQ_STATES = ("requested", "running", "done", "refused", "returned", "stuck")
CAND_STATES = ("none", "waiting", "ready")
CODES = ("OK", "NOT_HEAD", "NOT_NEWER", "CHECKS_NOT_GREEN", "GITHUB_NO_ANSWER", "REBUILD_REFUSED", "EXPIRED", "BACKUP_FAILED",
         "INSTALL_FAILED_RETURNED", "INSTALL_FAILED_STUCK", "HALF_UPDATED", "BUSY")
OPEN = ("requested", "running")


def enabled():
    return cint(frappe.conf.get("paris_trial_update")) == 1


def _need_enabled():
    if not enabled():
        frappe.throw(_("[NOT_AVAILABLE] Updating from the program is not switched on for this site."), frappe.PermissionError)


def _save(doc, set_name=None):
    doc.flags.paris_trial_update = True
    doc.flags.ignore_permissions = True
    doc.flags.ignore_links = True
    # frappe.get_doc({...}) is not marked new (only new_doc is): a row without a name is inserted, under the name asked for when there is one
    if doc.get("__islocal") or not doc.get("name"):
        doc.insert(set_name=set_name)
    else:
        doc.save()
    return doc


def _status_row():
    name = frappe.db.get_value(DT, {"kind": "status"}, "name", order_by="creation asc")
    return frappe.get_doc(DT, name) if name else frappe.get_doc({"doctype": DT, "kind": "status"})


def _text(v, n):
    return cstr(v)[:n] if v is not None else None


def _dt(v):
    """The service speaks UTC with its zone; the site keeps its own time without one."""
    try:
        t = datetime.datetime.fromisoformat(cstr(v))
        if t.tzinfo is None:            # the contract says UTC: a time without a zone is read as UTC, never as the machine's own zone
            t = t.replace(tzinfo=datetime.timezone.utc)
        return t.astimezone(ZoneInfo(get_system_timezone())).replace(tzinfo=None, microsecond=0)
    except Exception:  # noqa: BLE001
        frappe.logger("paris_erp").warning(f"trial_update: unreadable time {cstr(v)[:40]!r}, read as now")       # review: not silent
        return now_datetime()


def _utc(t):
    return get_datetime(t).replace(tzinfo=ZoneInfo(get_system_timezone()), microsecond=0).astimezone(datetime.timezone.utc).isoformat()


# ---------------------------------------------------------------- the service's four functions (not whitelisted)
def version():
    return {"contract": CONTRACT}


def pending():
    rows = frappe.get_all(DT, filters={"kind": "request", "state": "requested"}, fields=["name", "commit", "requested_at"], order_by="requested_at asc, creation asc",
                          limit=1)
    if not rows:
        return {"request": None}
    r = rows[0]
    return {"request": r.name, "commit": r.commit, "requested_at": _utc(r.requested_at)}


def set_available(d):
    d = d if isinstance(d, dict) else json.loads(d or "{}")
    state = cstr(d.get("state"))
    if state not in CAND_STATES:
        frappe.throw(_("[BAD_PAYLOAD] state {0!r}").format(state))
    doc = _status_row()
    cand = cstr(d.get("candidate"))
    doc.update({"commit": cand if COMMIT.match(cand) else None, "state": state, "code": _text(d.get("code"), 40),
                "installed": cstr(d.get("installed")) if COMMIT.match(cstr(d.get("installed"))) else None,
                "notes": _text(d.get("notes"), 2000), "finished_at": _dt(d.get("checked_at"))})
    _save(doc)
    frappe.db.commit()
    return {"ok": True}


def report(d):
    d = d if isinstance(d, dict) else json.loads(d or "{}")
    req, commit, state = cstr(d.get("request")), cstr(d.get("commit")), cstr(d.get("state"))
    if not REQUEST.match(req) or not COMMIT.match(commit) or state not in REQ_STATES[1:]:
        frappe.throw(_("[BAD_PAYLOAD] request, commit or state"))
    new = not frappe.db.exists(DT, req)
    if not new:
        doc = frappe.get_doc(DT, req)
        if doc.kind != "request" or doc.commit != commit:
            frappe.throw(_("[BAD_PAYLOAD] request {0} is another request").format(req))
        if doc.state not in OPEN and doc.state != state:
            frappe.throw(_("[BAD_STATE] request {0} already ended as {1}").format(req, doc.state))       # review: forward only
    else:          # a restored backup does not hold the press: the row comes back from the service's own record
        doc = frappe.get_doc({"doctype": DT, "kind": "request", "commit": commit, "requested_at": _dt(d.get("at"))})
    changed = (doc.state, doc.code, doc.detail, doc.installed) != (state, _text(d.get("code"), 40), _text(d.get("detail"), 200),
                                                                  cstr(d.get("installed")) if COMMIT.match(cstr(d.get("installed"))) else None)
    if new or changed:
        doc.update({"state": state, "code": _text(d.get("code"), 40), "detail": _text(d.get("detail"), 200),
                    "installed": cstr(d.get("installed")) if COMMIT.match(cstr(d.get("installed"))) else None,
                    "finished_at": _dt(d.get("at")) if state not in OPEN else None})
        _save(doc, set_name=req if new else None)
        frappe.db.commit()
    return {"ok": True}


# ---------------------------------------------------------------- the owner's page
def _owner_only():
    from paris_erp.owner_till import owner_himself

    if not owner_himself():
        frappe.local.message_log = []
        frappe.throw(_("[OWNER_ONLY] Installing an update is for the owner account only, signed in as himself."), frappe.PermissionError)


@frappe.whitelist(methods=["GET"])
def status():
    _need_enabled()
    _owner_only()
    s = frappe.db.get_value(DT, {"kind": "status"}, ["commit", "state", "code", "installed", "notes", "finished_at"], as_dict=True, order_by="creation asc") or {}
    last = frappe.get_all(DT, filters={"kind": "request"}, fields=["name", "commit", "state", "code", "requested_at", "finished_at", "installed"],
                          order_by="requested_at desc, creation desc", limit=1)
    return {"installed": s.get("installed"), "candidate": s.get("commit"), "candidate_state": s.get("state") or "none", "notes": s.get("notes"),
            "checked_at": str(s.get("finished_at") or "")[:19] or None, "last": ({k: (str(v)[:19] if k.endswith("_at") and v else v) for k, v in last[0].items()}
                                                                              if last else None)}


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=5, seconds=600, user_based=True)          # review: a held session cannot guess the password freely
def request_update(commit: str, password: str):
    _need_enabled()
    _owner_only()
    from frappe.utils.password import check_password

    try:
        check_password(frappe.session.user, password)
    except frappe.AuthenticationError:
        frappe.local.message_log = []
        from paris_erp import audit_log

        audit_log.defer("update_refused", DT, "(request)", reason="wrong password at the update button (D-149)", details={"code": "WRONG_PASSWORD"})
        frappe.throw(_("[WRONG_PASSWORD] The password is not right."), frappe.PermissionError)
    commit = cstr(commit)
    frappe.db.sql(f"select name from `tab{DT}` where kind = 'status' for update")      # two presses at once: one request; read what is ready after the lock
    s = frappe.db.get_value(DT, {"kind": "status"}, ["commit", "state"], as_dict=True, order_by="creation asc") or {}
    if not COMMIT.match(commit) or s.get("state") != "ready" or s.get("commit") != commit:
        frappe.throw(_("[NOT_READY] This version is not the one ready to install now; open the page again."))
    if frappe.get_all(DT, filters={"kind": "request", "state": ["in", list(OPEN)]}, limit=1):
        frappe.throw(_("[BUSY] An update is already waiting or being installed."))
    doc = frappe.get_doc({"doctype": DT, "kind": "request", "commit": commit, "state": "requested", "requested_by": frappe.session.user,
                          "requested_at": now_datetime()})
    _save(doc)
    from paris_erp import audit_log

    audit_log.log("update_requested", DT, doc.name, reason=f"the owner asked to install version {commit[:12]} (D-149)",
                  details={"commit": commit, "approved_by": "the owner himself (D-149)"})
    return {"request": doc.name, "state": "requested"}
