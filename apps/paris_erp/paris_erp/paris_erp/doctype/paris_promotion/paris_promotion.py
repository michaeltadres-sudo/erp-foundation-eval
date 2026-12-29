"""PARIS Promotion (D-146): the rules (owner only, a reason, locked once started, never deleted then, logged) are in paris_erp.promotions."""
from frappe.model.document import Document

from paris_erp import promotions


class PARISPromotion(Document):
    def validate(self):
        promotions.validate(self)

    def on_update(self):
        promotions.on_update(self)

    def on_trash(self):
        promotions.on_trash(self)
