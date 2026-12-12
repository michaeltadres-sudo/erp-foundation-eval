"""PARIS Deposit (F21, D-084): the rules are in paris_erp.deposits; this controller only calls them."""
from frappe.model.document import Document

from paris_erp import deposits


class PARISDeposit(Document):
    def before_insert(self):
        deposits.validate_deposit(self)

    def validate(self):
        deposits.validate_deposit(self)

    def on_trash(self):
        deposits.on_trash(self)

    def before_rename(self, old, new, merge=False):
        deposits.before_rename(self, old, new, merge)
