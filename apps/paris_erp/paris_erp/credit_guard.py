"""Customer credit limits are set by a manager (owner decision 28 Nov / D-011(1), review finding 7). Audit finding AUD-8:
every cashier holds Sales User and Sales Manager, which may write Customer, so a cashier could give any customer (or
themselves) a credit limit through the standard REST API and then sell on credit through the cashier screen.
Customer validate: a change of the credit limits (amount or bypass flag) needs a manager role."""
import frappe
from frappe import _
from frappe.utils import cint, flt

MANAGER_ROLES = ("PARIS Branch Manager", "Accounts Manager", "System Manager")


def _limits(rows):
    return {r.get("company"): (flt(r.get("credit_limit")), cint(r.get("bypass_credit_limit_check"))) for r in rows or []
            if flt(r.get("credit_limit")) or cint(r.get("bypass_credit_limit_check"))}


def validate_customer(doc, method=None):
    user = frappe.session.user
    if frappe.flags.in_install or frappe.flags.in_migrate:
        return
    new = _limits(doc.get("credit_limits"))
    before = doc.get_doc_before_save() if not doc.is_new() else None
    old = _limits(before.get("credit_limits")) if before else {}
    if new == old:
        return
    if user == "Administrator":
        return _log_change(doc, old, new)
    roles = set(frappe.get_roles(user))
    controller = frappe.db.get_single_value("Accounts Settings", "credit_controller")
    if not (roles & set(MANAGER_ROLES) or (controller and controller in roles)):
        frappe.throw(_("[PERMISSION] Only a manager sets a customer's credit limit."), frappe.PermissionError)
    _log_change(doc, old, new)


def _log_change(doc, old, new):
    """Review 3 F3: every change of a customer's credit limit is a row of the owner's exceptions report."""
    from paris_erp.audit_log import log

    fmt = lambda d: {c: {"credit_limit": v[0], "bypass_credit_limit_check": v[1]} for c, v in d.items()}  # noqa: E731
    log("credit_limit_change", "Customer", doc.name, reason=None,
        details={"customer_name": doc.get("customer_name"), "before": fmt(old), "after": fmt(new)})
