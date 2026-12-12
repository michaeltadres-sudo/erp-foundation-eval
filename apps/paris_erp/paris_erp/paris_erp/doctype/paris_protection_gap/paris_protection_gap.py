"""PARIS Protection Gap (B4, D-107, paris_erp/replica.py): one row per period when sales were not protected by the standby. Written by paris_erp.replica only; never deleted."""
import frappe
from frappe import _
from frappe.model.document import Document


class PARISProtectionGap(Document):
    def validate(self):
        if not self.flags.get("paris_backup_write") and not (frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch):
            frappe.throw(_("[ACCESS_OWNER_ONLY] A protection gap record is written by the standby monitor only."), frappe.PermissionError)

    def on_trash(self):
        if not frappe.flags.in_uninstall:
            frappe.throw(_("[ACCESS_OWNER_ONLY] A protection gap record is not deleted."), frappe.PermissionError)
