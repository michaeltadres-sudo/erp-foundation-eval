"""PARIS Health Event (MON-1, D-133 (3)): one health alert, recovery note or gap. Written by paris_erp.health only; never changed or deleted."""
import frappe
from frappe import _
from frappe.model.document import Document


class PARISHealthEvent(Document):
    def validate(self):
        if not self.flags.get("paris_health_writer") and not (frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch):
            frappe.throw(_("[OWNER_ONLY] A health event is written by the health job only."), frappe.PermissionError)
        if not self.is_new():
            frappe.throw(_("[OWNER_ONLY] A health event is never changed."), frappe.PermissionError)

    def on_trash(self):
        if not frappe.flags.in_uninstall:
            frappe.throw(_("[OWNER_ONLY] A health event is not deleted."), frappe.PermissionError)
