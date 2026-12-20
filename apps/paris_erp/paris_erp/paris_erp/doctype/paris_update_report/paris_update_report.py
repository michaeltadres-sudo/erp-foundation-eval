"""PARIS Update Report (MON-1, D-133 (3), D-071): written by paris_erp.update_check only (its status moves only along the D-071 lanes); never deleted."""
import frappe
from frappe import _
from frappe.model.document import Document


class PARISUpdateReport(Document):
    def validate(self):
        if not self.flags.get("paris_health_writer") and not (frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch):
            frappe.throw(_("[OWNER_ONLY] An update report is written by the update routine only."), frappe.PermissionError)

    def on_trash(self):
        if not frappe.flags.in_uninstall:
            frappe.throw(_("[OWNER_ONLY] An update report is not deleted."), frappe.PermissionError)
