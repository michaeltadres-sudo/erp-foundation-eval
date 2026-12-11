"""PARIS Backup Run (D-087, paris_erp/backup.py): one row per backup, prune, restore drill or alert. Written by paris_erp.backup only; never deleted by a request."""
import frappe
from frappe import _
from frappe.model.document import Document


class PARISBackupRun(Document):
    def validate(self):
        if not self.flags.get("paris_backup_write") and not (frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch):
            frappe.throw(_("[ACCESS_OWNER_ONLY] A backup record is written by the backup job only."), frappe.PermissionError)

    def on_trash(self):
        if not self.flags.get("paris_backup_write") and not frappe.flags.in_uninstall:
            frappe.throw(_("[ACCESS_OWNER_ONLY] A backup record is not deleted."), frappe.PermissionError)
