"""PARIS Binlog Segment (B3, paris_erp/binlog.py): one row per shipped binary log segment. Written by paris_erp.binlog only; never deleted by a request."""
import frappe
from frappe import _
from frappe.model.document import Document


class PARISBinlogSegment(Document):
    def validate(self):
        if not self.flags.get("paris_backup_write") and not (frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch):
            frappe.throw(_("[ACCESS_OWNER_ONLY] A binary log segment record is written by the shipping job only."), frappe.PermissionError)

    def on_trash(self):
        if not self.flags.get("paris_backup_write") and not frappe.flags.in_uninstall:
            frappe.throw(_("[ACCESS_OWNER_ONLY] A binary log segment record is not deleted."), frappe.PermissionError)
