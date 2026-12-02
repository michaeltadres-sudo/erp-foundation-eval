"""PARIS Owner Device (D-052 RA-13, paris_erp/stepup.py): the public key of a device the owner registered. Written by stepup.register_device / revoke_device / the bench only
(flag paris_stepup_write): not by REST, not by Administrator, not by a Data Import. Never deleted, so the history stays."""
import frappe
from frappe import _
from frappe.model.document import Document


class PARISOwnerDevice(Document):
    def validate(self):
        if not self.flags.get("paris_stepup_write") and not (frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch):
            frappe.throw(_("[ACCESS_OWNER_ONLY] Owner devices are registered and revoked through the step-up only."), frappe.PermissionError)

    def on_trash(self):
        if not frappe.flags.in_uninstall:
            frappe.throw(_("[ACCESS_OWNER_ONLY] An owner device is revoked, not deleted, so its history stays."), frappe.PermissionError)

    def before_rename(self, old, new, merge=False):
        frappe.throw(_("[ACCESS_OWNER_ONLY] An owner device cannot be renamed."), frappe.PermissionError)
