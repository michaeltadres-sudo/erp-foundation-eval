"""PARIS Audit Log (paris_erp/audit_log.py): written only by the server, in the same transaction as the action it
records. No role may create, change or delete a row (the doctype grants read only; this controller also refuses any
save that is not a server insert, and any delete)."""
import frappe
from frappe import _
from frappe.model.document import Document


class PARISAuditLog(Document):
    def validate(self):
        if not self.is_new() or not self.flags.get("paris_audit_log"):
            frappe.throw(_("[AUDIT_LOG_READ_ONLY] PARIS Audit Log rows are written by the server only and never changed."), frappe.PermissionError)

    def on_trash(self):
        frappe.throw(_("[AUDIT_LOG_READ_ONLY] PARIS Audit Log rows cannot be deleted."), frappe.PermissionError)
