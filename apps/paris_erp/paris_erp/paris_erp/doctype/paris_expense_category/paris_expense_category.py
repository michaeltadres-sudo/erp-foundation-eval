"""PARIS Expense Category (F12, D-083): the owner's list and limits; the rules are in paris_erp.expenses."""
from frappe.model.document import Document

from paris_erp import expenses


class PARISExpenseCategory(Document):
    def validate(self):
        expenses.validate_category(self)

    def on_update(self):
        expenses.on_update_category(self)

    def on_trash(self):
        expenses.on_trash_category(self)

    def before_rename(self, old, new, merge=False):
        expenses.before_rename_category(self, old, new, merge)
