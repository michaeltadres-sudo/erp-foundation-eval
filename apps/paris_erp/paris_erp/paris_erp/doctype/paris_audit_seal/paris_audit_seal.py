"""PARIS Audit Seal (paris_erp/audit_chain.py): one link of the audit hash chain. Written by the sealer only; never changed or deleted."""
import frappe
from frappe import _
from frappe.model.document import Document


class PARISAuditSeal(Document):
    def validate(self):
        if not self.is_new() or not self.flags.get("paris_audit_seal"):
            frappe.throw(_("[AUDIT_LOG_READ_ONLY] PARIS Audit Seal rows are written by the server only and never changed."), frappe.PermissionError)

    def on_trash(self):
        if not frappe.flags.in_uninstall:
            frappe.throw(_("[AUDIT_LOG_READ_ONLY] PARIS Audit Seal rows cannot be deleted."), frappe.PermissionError)

    def before_rename(self, old, new, merge=False):
        frappe.throw(_("[AUDIT_LOG_READ_ONLY] PARIS Audit Seal rows cannot be renamed."), frappe.PermissionError)
