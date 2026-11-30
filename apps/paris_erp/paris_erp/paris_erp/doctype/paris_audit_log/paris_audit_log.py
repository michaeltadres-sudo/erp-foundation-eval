"""PARIS Audit Log (paris_erp/audit_log.py): written only by the server, in the same transaction as the action it
records. No role may create, change or delete a row (the doctype grants read only; this controller also refuses any
save that is not a server insert, any delete and any rename, and a row whose hash is not the hash of its own content)."""
import frappe
from frappe import _
from frappe.model.document import Document


class PARISAuditLog(Document):
    def validate(self):
        if not self.is_new() or not self.flags.get("paris_audit_log"):
            frappe.throw(_("[AUDIT_LOG_READ_ONLY] PARIS Audit Log rows are written by the server only and never changed."), frappe.PermissionError)
        from paris_erp.audit_chain import check_row_hash

        check_row_hash(self)

    def on_trash(self):
        frappe.throw(_("[AUDIT_LOG_READ_ONLY] PARIS Audit Log rows cannot be deleted."), frappe.PermissionError)

    def before_rename(self, old, new, merge=False):
        frappe.throw(_("[AUDIT_LOG_READ_ONLY] PARIS Audit Log rows cannot be renamed."), frappe.PermissionError)
