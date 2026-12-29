"""PARIS Expense Budget (D-146): the owner's monthly expense budget per branch. OWNER_ONLY: the rules, the reason and the log (before / after)
are in paris_erp.expenses (validate_budget, on_update_budget, on_trash_budget)."""
from frappe.model.document import Document

from paris_erp import expenses


class PARISExpenseBudget(Document):
    def validate(self):
        expenses.validate_budget(self)

    def on_update(self):
        expenses.on_update_budget(self)          # audit_log.log("expense_budget", ... before / after)

    def on_trash(self):
        expenses.on_trash_budget(self)
