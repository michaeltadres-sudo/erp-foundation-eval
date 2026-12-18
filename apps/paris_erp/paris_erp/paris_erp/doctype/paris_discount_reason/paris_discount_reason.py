"""PARIS Discount Reason (F37, D-091): the owner's list of discount reasons. Only the designated owner account changes it (every route:
the check sits on the document); every change is logged."""
from frappe.model.document import Document


class PARISDiscountReason(Document):
    def validate(self):
        from paris_erp import discounts

        discounts.validate_reason(self)

    def on_trash(self):
        from paris_erp import discounts

        discounts.trash_reason(self)
