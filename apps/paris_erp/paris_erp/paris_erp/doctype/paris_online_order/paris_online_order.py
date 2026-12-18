"""PARIS Online Order (F27, D-085): the rules are in paris_erp.online_orders; this controller only calls them."""
from frappe.model.document import Document

from paris_erp import online_orders


class PARISOnlineOrder(Document):
    def validate(self):
        online_orders.validate_order(self)

    def on_trash(self):
        online_orders.on_trash(self)

    def before_rename(self, old, new, merge=False):
        online_orders.before_rename(self, old, new, merge)
