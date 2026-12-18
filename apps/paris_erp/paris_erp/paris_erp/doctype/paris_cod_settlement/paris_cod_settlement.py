"""PARIS COD Settlement (F27, D-085): a courier's settlement sheet; the rules are in paris_erp.online_orders."""
from frappe.model.document import Document

from paris_erp import online_orders


class PARISCODSettlement(Document):
    def validate(self):
        online_orders.validate_settlement(self)

    def on_trash(self):
        online_orders.on_trash(self)

    def before_rename(self, old, new, merge=False):
        online_orders.before_rename(self, old, new, merge)
