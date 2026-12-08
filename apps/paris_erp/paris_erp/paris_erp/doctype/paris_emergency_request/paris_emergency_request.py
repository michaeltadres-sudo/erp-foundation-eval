"""PARIS Emergency Request (D-066, paris_erp/emergency.py): written by paris_erp.emergency only (flag paris_emergency_write): not by REST, not by Administrator, not by a
Data Import. Never deleted or renamed, so the history stays."""
import frappe
from frappe import _
from frappe.model.document import Document


class PARISEmergencyRequest(Document):
    def validate(self):
        if not self.flags.get("paris_emergency_write") and not (frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch):
            frappe.throw(_("[ACCESS_OWNER_ONLY] An emergency request is made from the server (bench) and approved with a passkey only."), frappe.PermissionError)

    def on_trash(self):
        if not frappe.flags.in_uninstall:
            frappe.throw(_("[ACCESS_OWNER_ONLY] An emergency request is never deleted, so its history stays."), frappe.PermissionError)

    def before_rename(self, old, new, merge=False):
        frappe.throw(_("[ACCESS_OWNER_ONLY] An emergency request cannot be renamed."), frappe.PermissionError)
