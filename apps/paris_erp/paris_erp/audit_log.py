"""PARIS Audit Log: one row per exceptional action (owner decision D-025): who (user and roles at that moment), what
(event, document, branch, details) and why (the reason the person gave). Rows are written only by the server, in the
same transaction as the action itself, and cannot be changed or deleted by any role (see the doctype controller)."""
import json

import frappe
from frappe.utils import cstr, now_datetime

EVENTS = ("pos_exception", "cross_branch_approval", "return_approval", "return_approval_used", "refund_mode_override",
          "cash_limit_approval")


def log(event, reference_doctype=None, reference_name=None, reason=None, pos_profile=None, branch=None, details=None):
    user = frappe.session.user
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
