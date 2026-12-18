"""PARIS Branch Expense (F12, D-083): the rules are in paris_erp.expenses; this controller only calls them."""
from frappe.model.document import Document

from paris_erp import expenses


class PARISBranchExpense(Document):
    def _validate_links(self, *args, **kwargs):
        # Frappe checks the links before any hook runs: a new expense loses the client's controlled fields (status, Journal Entry, approver) first
        expenses.before_validate(self)
        return super()._validate_links(*args, **kwargs)

    def before_validate(self):
        expenses.before_validate(self)

    def validate(self):
        expenses.validate(self)

    def after_insert(self):
        expenses.after_insert(self)

    def on_trash(self):
        expenses.on_trash(self)

    def before_rename(self, old, new, merge=False):
        expenses.before_rename(self, old, new, merge)
