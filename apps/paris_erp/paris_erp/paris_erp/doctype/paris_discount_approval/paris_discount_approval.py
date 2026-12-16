"""PARIS Discount Approval (F37, paris_erp.discounts): written only by the discount actions (request, decision, PIN at the till, use);
no role writes it and this controller refuses a save, a delete or a rename from anywhere else."""
import frappe
from frappe import _
from frappe.model.document import Document


class PARISDiscountApproval(Document):
    def validate(self):
        from paris_erp import discounts

        discounts.guarded_write(self, _("Discount approval {0}").format(self.name or _("(new)")))

    def on_trash(self):
        frappe.throw(_("[DISCOUNT_LOCKED] A discount approval cannot be deleted."), frappe.PermissionError)

    def before_rename(self, old, new, merge=False):
        frappe.throw(_("[DISCOUNT_LOCKED] A discount approval is not renamed."), frappe.PermissionError)
