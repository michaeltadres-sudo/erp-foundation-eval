"""PARIS Update Request (D-149, paris_erp/trial_update.py): written by the server only; no role creates, changes or deletes one by hand."""
import frappe
from frappe import _
from frappe.model.document import Document


class PARISUpdateRequest(Document):
    def validate(self):
        if not self.flags.get("paris_trial_update"):
            frappe.throw(_("[UPDATE_READ_ONLY] An update request is written by the server only."), frappe.PermissionError)

    def on_trash(self):
        if not frappe.flags.in_uninstall:
            frappe.throw(_("[UPDATE_READ_ONLY] An update request is not deleted."), frappe.PermissionError)
