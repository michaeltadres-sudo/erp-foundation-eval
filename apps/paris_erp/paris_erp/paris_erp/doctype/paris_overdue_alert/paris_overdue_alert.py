"""PARIS Overdue Alert (paris_erp/overdue.py, F7 / D-082): written by the scheduled job only; no role creates, changes or deletes one by hand."""
import frappe
from frappe import _
from frappe.model.document import Document


class PARISOverdueAlert(Document):
    def validate(self):
        if not self.flags.get("paris_overdue_alert"):
            frappe.throw(_("[OVERDUE_ALERT_READ_ONLY] Overdue alerts are written by the server only."), frappe.PermissionError)

    def on_trash(self):
        if not frappe.flags.in_uninstall:
            frappe.throw(_("[OVERDUE_ALERT_READ_ONLY] Overdue alerts are not deleted."), frappe.PermissionError)
