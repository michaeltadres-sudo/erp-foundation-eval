"""PARIS Cash Handover (F25, D-085): the rules are in paris_erp.cash_handover; this controller only calls them."""
from frappe.model.document import Document

from paris_erp import cash_handover


class PARISCashHandover(Document):
    def before_insert(self):
        cash_handover.before_insert(self)

    def validate(self):
        cash_handover.validate(self)

    def on_trash(self):
        cash_handover.on_trash(self)

    def before_rename(self, old, new, merge=False):
        cash_handover.before_rename(self, old, new, merge)
