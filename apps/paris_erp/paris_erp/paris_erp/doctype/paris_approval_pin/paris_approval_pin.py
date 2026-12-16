"""PARIS Approval PIN (F37): a salted hash of a manager's own approval PIN, written only by paris_erp.discounts.set_approval_pin."""
import frappe
from frappe import _
from frappe.model.document import Document


class PARISApprovalPIN(Document):
    def validate(self):
        from paris_erp import discounts

        discounts.guarded_write(self, _("Approval PIN"))

    def on_trash(self):
        from paris_erp import discounts

        discounts.guarded_write(self, _("Deleting an approval PIN"))

    def before_rename(self, old, new, merge=False):
        frappe.throw(_("[DISCOUNT_LOCKED] An approval PIN is not renamed."), frappe.PermissionError)
