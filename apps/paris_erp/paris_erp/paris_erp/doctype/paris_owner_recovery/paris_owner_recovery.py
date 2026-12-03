"""PARIS Owner Recovery (D-058, OD-A2-1, paris_erp/recovery.py): written by paris_erp.recovery only (flag paris_recovery_write): not by REST, not by Administrator, not by a
Data Import. Never deleted or renamed, so the history stays."""
import frappe
from frappe import _
from frappe.model.document import Document


class PARISOwnerRecovery(Document):
    def validate(self):
        if not self.flags.get("paris_recovery_write") and not (frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch):
            frappe.throw(_("[ACCESS_OWNER_ONLY] An owner recovery is started and completed from the server (bench) only."), frappe.PermissionError)

    def on_trash(self):
        if not frappe.flags.in_uninstall:
            frappe.throw(_("[ACCESS_OWNER_ONLY] An owner recovery is never deleted, so its history stays."), frappe.PermissionError)

    def before_rename(self, old, new, merge=False):
        frappe.throw(_("[ACCESS_OWNER_ONLY] An owner recovery cannot be renamed."), frappe.PermissionError)
