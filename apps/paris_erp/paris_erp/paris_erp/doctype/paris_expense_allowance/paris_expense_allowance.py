"""PARIS Expense Allowance (D-138 (1)): one cashier's expense allowance, a row of PARIS Settings.expense_allowances (permission level 1): the
owner alone changes it, with a fresh reason, logged (paris_erp.limits._owner_changes / paris_erp.expenses.allowance_changes)."""
from frappe.model.document import Document


class PARISExpenseAllowance(Document):
    pass
