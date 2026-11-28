"""The owner's daily exceptions report (owner decision D-027 B). In the app only: no WhatsApp, no e-mail.

Source: PARIS Audit Log, where every out-of-policy action is written by the server in the same transaction as the
action itself (rows nobody can change or delete):
  pos_exception          a POS sale or closing created / submitted / cancelled / deleted outside the cashier screen
                         (Accounts Manager / System Manager with a reason), closing cancels included
  limit_change           a PARIS limit changed (POS Profile caps and discount caps, PARIS Settings shift limit and gift
                         card maximum), with the values before and after
  exceptional_discount   a sale with a discount above the cashier cap (allowed by the manager cap)
  refund_mode_override   a refund paid in another way than the sale was paid (approved)
  return_approval        a manager's or the owner's decision on a return approval
  return_approval_used   an approved return executed (by another person than the approver)
  cross_branch_approval  a manager acting for another branch with a PARIS Branch Authority
  authority_change       a PARIS Branch Authority granted, changed, enabled or disabled
  cash_limit_approval    a cash move above the limits approved or rejected
Each row: employee, branch, transaction, action, value before and after, reason, timestamp.

daily_exceptions(day) shows one day; the scheduled job (hooks.scheduler_events) writes one PARIS Exceptions Digest per
day for the day that ended, rebuilt from the log when run again (one digest per day, each log row once). Only the owner
(System Manager / PARIS Owner) reads either."""
import json

import frappe
from frappe import _
from frappe.utils import add_days, getdate, now_datetime, nowdate

from paris_erp.reason_rules import day_bounds

READERS = ("System Manager", "PARIS Owner")
DIGEST = "PARIS Exceptions Digest"
LABELS = {
    "pos_exception": "POS exception outside the cashier screen",
    "limit_change": "Limit changed",
    "exceptional_discount": "Discount above the cashier cap",
    "refund_mode_override": "Refund paid another way than the sale",
    "return_approval": "Return approval decided",
    "return_approval_used": "Approved return executed",
    "cross_branch_approval": "Action for another branch (branch authority)",
    "authority_change": "Branch authority granted / changed",
    "cash_limit_approval": "Cash move above the limit decided",
    "control_change_refused": "Refused attempt to change a limit or control",
    "gift_card_cancel": "Gift card issue / top-up cancelled",
    "cash_move_cancel": "Posted cash move cancelled",
    "credit_limit_change": "Customer credit limit changed",
}


def is_reader(user=None):
    user = user or frappe.session.user
    return user == "Administrator" or bool(set(frappe.get_roles(user)) & set(READERS))


def _only_owner():
    try:
        frappe.only_for(READERS)
    except frappe.PermissionError:
        frappe.local.message_log = []
        frappe.throw(_("[PERMISSION] The daily exceptions report is for the owner only."), frappe.PermissionError)


def _action(event, det, reference_doctype):
    label = LABELS.get(event, event)
    extra = det.get("action") or det.get("decision")
    if event == "pos_exception":
        return f"{label}: {extra} {reference_doctype}" if extra else label
    if event == "limit_change":
        return f"{label}: {', '.join(det.get('fields') or [])}" + (" (first configuration)" if det.get("initial") else "")
    return f"{label}: {extra}" if extra else label


def row(log, names=None):
    try:
        det = json.loads(log.details or "{}")
    except ValueError:
        det = {}
    names = names if names is not None else {}
    return {"log": log.name, "timestamp": str(log.logged_at), "employee": log.user, "employee_name": names.get(log.user) or log.user,
            "roles": log.roles, "branch": log.branch, "pos_profile": log.pos_profile, "event": log.event,
            "transaction": f"{log.reference_doctype} {log.reference_name}" if log.reference_name else None,
            "reference_doctype": log.reference_doctype, "reference_name": log.reference_name,
            "action": _action(log.event, det, log.reference_doctype), "before": det.get("before"), "after": det.get("after"),
            "reason": log.reason}


def collect(day):
    start, end = day_bounds(getdate(day))
    logs = frappe.get_all("PARIS Audit Log", filters=[["logged_at", ">=", start], ["logged_at", "<", end]],
                          fields=["name", "event", "user", "roles", "logged_at", "reference_doctype", "reference_name", "pos_profile",
                                  "branch", "reason", "details"], order_by="logged_at asc, name asc", limit_page_length=0)
    users = {lg.user for lg in logs}
    names = {u.name: u.full_name for u in frappe.get_all("User", filters={"name": ["in", list(users)]}, fields=["name", "full_name"])} if users else {}
    return [row(lg, names) for lg in logs]


@frappe.whitelist(methods=["GET", "POST"])
def daily_exceptions(day: str | None = None):
    """The owner's report for one day (default: today so far)."""
    frappe.only_for(READERS) if is_reader() else _only_owner()
    d = getdate(day or nowdate())
    rows = collect(d)
    return {"day": str(d), "count": len(rows), "rows": rows}


def _write_digest(d):
    rows = collect(d)
    values = {"rows": json.dumps(rows, default=str, ensure_ascii=False, indent=1), "row_count": len(rows),
              "generated_on": now_datetime(), "generated_by": frappe.session.user}
    name = frappe.db.get_value(DIGEST, {"day": d}, "name", for_update=True)
    doc = frappe.get_doc(DIGEST, name) if name else frappe.get_doc(dict(values, doctype=DIGEST, day=d))
    doc.update(values)
    doc.flags.ignore_permissions = True
    doc.flags.paris_exceptions_digest = True
    doc.save() if name else doc.insert()
    return doc.name


def build_digest(day):
    """Write (or rewrite) the one digest of that day from the log, and commit it; returns its name.

    Review 3 F6: builds of the same day at the same moment (the scheduler and the owner, or several owners) are
    serialised by a named database lock (GET_LOCK) held until the digest is committed, so the second build reads the
    first one and rewrites it: no duplicate, no deadlock. A deadlock or a duplicate that still happens (another path,
    lock timeout) is retried after a rollback, up to 5 times. This runs in its own request / job, so the commit and the
    rollback concern the digest only."""
    import random
    import time

    d = getdate(day)
    key = f"paris_digest:{frappe.local.site}:{d}"
    for attempt in range(5):
        got = frappe.db.sql("SELECT GET_LOCK(%s, %s)", (key, 60))
        try:
            name = _write_digest(d)
            frappe.db.commit()  # nosemgrep: the digest is the whole work of this request / job
            return name
        except (frappe.QueryDeadlockError, frappe.DuplicateEntryError, frappe.QueryTimeoutError):
            frappe.db.rollback()
            if attempt == 4:
                raise
            time.sleep(0.2 + random.random() * 0.5)
        finally:
            if got and got[0][0] == 1:
                frappe.db.sql("SELECT RELEASE_LOCK(%s)", (key,))


def scheduled_digest():
    """Scheduler entry (hooks.scheduler_events): the digest of the day that has just ended."""
    name = build_digest(add_days(nowdate(), -1))
    frappe.db.commit()  # nosemgrep: a scheduled job commits its own work
    return name


@frappe.whitelist(methods=["POST"])
def run_daily_digest(day: str | None = None):
    """The owner rebuilds one day's digest now (default: yesterday), the same code as the scheduled job."""
    frappe.only_for(READERS) if is_reader() else _only_owner()
    d = getdate(day or add_days(nowdate(), -1))
    if d > getdate(nowdate()):
        frappe.throw(_("[BAD_PAYLOAD] {0} is in the future").format(d))
    name = build_digest(d)
    doc = frappe.get_doc(DIGEST, name)
    return {"digest": name, "day": str(d), "row_count": doc.row_count, "logs": [r["log"] for r in json.loads(doc.rows or "[]")]}
