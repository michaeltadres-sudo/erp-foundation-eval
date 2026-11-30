"""PARIS Audit Log: one row per exceptional action (owner decision D-025): who (user and roles at that moment), what
(event, document, branch, details) and why (the reason the person gave). Rows are written only by the server, in the
same transaction as the action itself, and cannot be changed or deleted by any role (see the doctype controller)."""
import json

import frappe
from frappe.utils import cstr, now_datetime

EVENTS = ("pos_exception", "cross_branch_approval", "return_approval", "return_approval_used", "refund_mode_override",
          "cash_limit_approval")


def impersonator():
    """Review 9 R9-2: the real person of an impersonation session (frappe stores him in the session data), else None."""
    try:
        return (frappe.session.data or {}).get("impersonated_by") or None
    except Exception:  # noqa: BLE001
        return None


def log(event, reference_doctype=None, reference_name=None, reason=None, pos_profile=None, branch=None, details=None):
    user = frappe.session.user
    real = impersonator()
    if real and real != user:           # the row names the real actor; the account he acts as is in the details
        details = dict(details or {}, impersonated_by=real, acting_as=user)
        user = real
    doc = frappe.get_doc({
        "doctype": "PARIS Audit Log", "event": event, "user": user,
        "roles": ", ".join(sorted(r for r in frappe.get_roles(user) if r not in ("All", "Guest", "Desk User")))[:1000],
        "reference_doctype": reference_doctype, "reference_name": reference_name, "pos_profile": pos_profile or None,
        "branch": branch or (frappe.db.get_value("POS Profile", pos_profile, "warehouse") if pos_profile else None), "reason": cstr(reason)[:2000] or None,
        "logged_at": now_datetime(), "details": json.dumps(details or {}, default=str, ensure_ascii=False, indent=1)})
    doc.flags.ignore_permissions = True
    doc.flags.ignore_links = True       # the logged document may be one being inserted in this same transaction
    doc.flags.paris_audit_log = True
    doc.insert()
    return doc.name


def defer(event, reference_doctype=None, reference_name=None, reason=None, pos_profile=None, branch=None, details=None):
    """Queue a PARIS Audit Log row for the end of the request (flush_deferred, hooks.after_request). For a refusal: the
    refusal rolls the request's transaction back and a document hook cannot commit, so the record of the refused attempt is
    written after the response is built, in its own commit."""
    real = impersonator()
    if real and real != frappe.session.user:
        details = dict(details or {}, impersonated_by=real, acting_as=frappe.session.user)
    row = {"user": real or frappe.session.user, "event": event, "reference_doctype": reference_doctype, "reference_name": reference_name,
           "reason": reason, "pos_profile": pos_profile, "branch": branch, "details": details}
    if not getattr(frappe.local, "request", None) and not (frappe.flags.in_test or frappe.flags.in_install or frappe.flags.in_migrate):
        # No request means no after_request (a Data Import or other background job): the surrounding work rolls back on the refusal,
        # so the record goes to the queue (not tied to this transaction) and a worker writes it in its own commit.
        frappe.enqueue("paris_erp.audit_log.write_row", queue="short", enqueue_after_commit=False, row=row)
        return
    pend = getattr(frappe.local, "paris_deferred_logs", None)
    if pend is None:
        pend = frappe.local.paris_deferred_logs = []
    pend.append(row)


def write_row(row):
    """Worker side of defer() for a refusal that happened outside a request: the row names the person who tried."""
    user = frappe.session.user
    try:
        frappe.session.user = row["user"]
        log(row["event"], row["reference_doctype"], row["reference_name"], reason=row["reason"], pos_profile=row["pos_profile"],
            branch=row["branch"], details=row["details"])
        frappe.db.commit()  # nosemgrep: the record of a refused attempt must survive
    finally:
        frappe.session.user = user


def flush_deferred(response=None, request=None):
    pend = getattr(frappe.local, "paris_deferred_logs", None)
    if not pend:
        return
    frappe.local.paris_deferred_logs = []
    try:
        for p in pend:
            user = frappe.session.user
            try:
                frappe.session.user = p["user"]          # the log row names the person who tried
                log(p["event"], p["reference_doctype"], p["reference_name"], reason=p["reason"], pos_profile=p["pos_profile"],
                    branch=p["branch"], details=p["details"])
            finally:
                frappe.session.user = user
        frappe.db.commit()  # nosemgrep: the record of a refused attempt survives the refusal
    except Exception:
        frappe.db.rollback()
        frappe.log_error(title="PARIS Audit Log: deferred row not recorded")
