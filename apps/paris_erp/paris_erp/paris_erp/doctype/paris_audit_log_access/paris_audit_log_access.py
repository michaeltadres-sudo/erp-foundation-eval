"""PARIS Audit Log Access (paris_erp/audit_access.py): written by the server only, never changed or deleted."""
import frappe
from frappe import _
from frappe.model.document import Document


class PARISAuditLogAccess(Document):
    def validate(self):
        if not self.is_new() or not self.flags.get("paris_audit_access"):
            frappe.throw(_("[AUDIT_LOG_READ_ONLY] PARIS Audit Log Access rows are written by the server only and never changed."),
                         frappe.PermissionError)
        from paris_erp.audit_chain import check_row_hash

        check_row_hash(self)

    def before_rename(self, old, new, merge=False):
        frappe.throw(_("[AUDIT_LOG_READ_ONLY] PARIS Audit Log Access rows cannot be renamed."), frappe.PermissionError)

    def on_trash(self):
        if not frappe.flags.in_uninstall:
            frappe.throw(_("[AUDIT_LOG_READ_ONLY] PARIS Audit Log Access rows cannot be deleted."), frappe.PermissionError)
