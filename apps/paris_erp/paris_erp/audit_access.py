"""Every read of the detailed PARIS Audit Log is recorded (owner decision D-029 #3).

The chief accountant (Accounts Manager) and the owner (System Manager) read the log; nobody creates, changes or
deletes a row (doctype permissions are read only and the controller refuses any other write). Each read by a signed-in
user other than Administrator leaves one PARIS Audit Log Access row per request and kind:
- "list": any list, count, report view, export or frappe.client get_list / get_value (the permission query hook,
  which Frappe calls for every permission-checked query on the doctype);
- "read": one row opened (form, /api/resource/PARIS Audit Log/<name>, frappe.client.get), from the has_permission hook.
The rows are collected during the request and written by the after_request hook, which commits them on their own:
a GET request is never committed by Frappe, and a read that ends in an error is still a read.
Server code reading the log with ignore_permissions (the exceptions report, reason checks) is not a user's read."""
import json

import frappe
from frappe.utils import now_datetime

DOCTYPE = "PARIS Audit Log"
ACCESS = "PARIS Audit Log Access"


def _pending():
    if not hasattr(frappe.local, "paris_audit_reads"):
        frappe.local.paris_audit_reads = []
    return frappe.local.paris_audit_reads


def _record(kind, user=None, name=None):
    user = user or frappe.session.user
    if user in ("Administrator", "Guest") or frappe.flags.in_install or frappe.flags.in_migrate:
        return
    pend = _pending()
    if any(p["access_type"] == kind and p["reference_name"] == name and p["user"] == user for p in pend):
        return
    req = getattr(frappe.local, "request", None)
    form = getattr(frappe.local, "form_dict", None) or {}
    pend.append({"user": user, "access_type": kind, "reference_name": name, "accessed_at": now_datetime(),
                 "path": (req.path if req is not None else None), "method": (req.method if req is not None else None),
                 "filters": json.dumps({k: form.get(k) for k in ("filters", "fields", "or_filters", "limit_page_length") if form.get(k)},
                                       default=str)[:2000]})


def query_conditions(user=None, doctype=None):
    _record("list", user=user)
    return ""


def has_permission(doc, ptype=None, user=None, debug=False):
    if (ptype or "read") == "read":
        _record("read", user=user, name=getattr(doc, "name", None) or (doc if isinstance(doc, str) else None))
    return True          # never grants: the doctype permissions decide (read only, System Manager / Accounts Manager)


def after_request(response=None, request=None):
    pend = getattr(frappe.local, "paris_audit_reads", None)
    if not pend:
        return
    frappe.local.paris_audit_reads = []
    try:
        from paris_erp import audit_log
        from paris_erp.audit_chain import content_hash

        ctx = audit_log.context()
        for p in pend:
            doc = frappe.get_doc(dict(p, doctype=ACCESS, roles=", ".join(sorted(
                r for r in frappe.get_roles(p["user"]) if r not in ("All", "Guest", "Desk User")))[:1000],
                actor=p["user"], auth_method=ctx["auth_method"], route=ctx["route"], ip=ctx["ip"], request_id=ctx["request_id"],
                target_doctype=DOCTYPE, target_name=p.get("reference_name"), sensitivity="sensitive", outcome="allowed"))
            doc.row_hash = content_hash(ACCESS, doc)
            doc.flags.ignore_permissions = True
            doc.flags.ignore_links = True
            doc.flags.paris_audit_access = True
            doc.insert()
            stored = frappe.db.sql("select * from `tabPARIS Audit Log Access` where name = %s", (doc.name,), as_dict=True)[0]
            if content_hash(ACCESS, stored) != doc.row_hash:
                frappe.db.set_value(ACCESS, doc.name, "row_hash", content_hash(ACCESS, stored), update_modified=False)
            frappe.local.paris_audit_wrote = True
        frappe.db.commit()  # nosemgrep: the access record is kept even for a GET (never committed by Frappe)
    except Exception:
        frappe.db.rollback()
        frappe.log_error(title="PARIS Audit Log Access not recorded")
