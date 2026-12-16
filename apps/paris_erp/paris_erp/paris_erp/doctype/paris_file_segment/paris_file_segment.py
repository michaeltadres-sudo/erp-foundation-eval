"""PARIS File Segment (H2, paris_erp/filesync.py): one row per sealed batch of new site files (receipt photos, attachments) synced for point-in-time recovery.
Written by paris_erp.filesync only; never deleted by a request."""
import frappe
from frappe import _
from frappe.model.document import Document


class PARISFileSegment(Document):
    def validate(self):
        if not self.flags.get("paris_backup_write") and not (frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch):
            frappe.throw(_("[ACCESS_OWNER_ONLY] A file batch record is written by the file sync job only."), frappe.PermissionError)

    def on_trash(self):
        if not self.flags.get("paris_backup_write") and not frappe.flags.in_uninstall:
            frappe.throw(_("[ACCESS_OWNER_ONLY] A file batch record is not deleted."), frappe.PermissionError)
