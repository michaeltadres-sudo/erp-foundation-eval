"""WP6 early closure X01 (Michael's decision of 18 Dec 2026): a Notification's preview methods render / evaluate the document the CALLER sends (run_doc_method with
docs: Frappe builds the document from that body, so the template need not be saved). Saving a Notification is already the owner's alone (access_registry.CODE_BEARING);
previewing one is too, on every route (run_doc_method in any spelling the router resolves, /api/v2/document/<doctype>/<name>/method/<method>, a dispatcher's inner
call). Called by blind.apply_rules for every signed-in user, Administrator included. The rules are in template_guard_logic (pure, unit-tested)."""
import frappe
from frappe import _

from paris_erp import template_guard_logic as L

RULE = "WP6E-TEMPLATE-PREVIEW"


def _refuse(what):
    from paris_erp import audit_log

    try:
        audit_log.log("control_change_refused", "Notification", what[:140], reason=what, rule=RULE,
                      details={"control": "server templates", "attempt": what, "before": {"preview": "owner account only"}, "after": {"attempted": what}})
        frappe.db.commit()  # nosemgrep: the record of a refused attempt must survive
    except Exception:  # noqa: BLE001
        frappe.db.rollback()
    frappe.local.message_log = []
    frappe.throw(_("[OWNER_TEMPLATE] {0}: a Notification's template and condition run on the server; previewing one is for the designated owner account only.").format(what),
                 frappe.PermissionError, title=_("PARIS owner"))


def request_rule(user, path, cmd, fd):
    if not user or user == "Guest":
        return
    method, doctype = L.doc_method_target(path, cmd, fd)
    if not method or not doctype:
        return
    from paris_erp.owner import is_owner

    if L.preview_refused(method, doctype, bool(is_owner(user))):
        _refuse(f"{doctype}.{method}")
