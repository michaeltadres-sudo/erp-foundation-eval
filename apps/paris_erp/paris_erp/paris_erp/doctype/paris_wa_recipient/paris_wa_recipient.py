"""PARIS WA Recipient (WA-FREE, D-140): written by paris_erp.wa_free only (flag paris_wa_free_write): not by REST, not by Administrator, not by a
Data Import. Never deleted or renamed, so the consent history stays."""
import frappe
from frappe import _
from frappe.model.document import Document


class PARISWARecipient(Document):
    def validate(self):
        if not self.flags.get("paris_wa_free_write") and not (frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch):
            frappe.throw(_("[WA_LOCKED] WhatsApp recipients are written by their own consent and stop only."), frappe.PermissionError)

    def on_trash(self):
        if not frappe.flags.in_uninstall:
            frappe.throw(_("[WA_LOCKED] A WhatsApp recipient is stopped, not deleted, so the consent history stays."), frappe.PermissionError)

    def before_rename(self, old, new, merge=False):
        frappe.throw(_("[WA_LOCKED] A WhatsApp recipient cannot be renamed."), frappe.PermissionError)
