"""PARIS Monthly Branch Expenses (F12, D-083): posted branch expenses per branch and category, this month against the previous month. The scope
(a branch manager: his own branches; D-036; D-097) is paris_erp.expenses.monthly_report's; opening it in the desk is the action EXP-DESK-REPORT
(D-119, paris_erp.expenses.desk_report)."""
from frappe import _

from paris_erp import expenses


def execute(filters=None):
    filters = filters or {}
    # D-119: the desk report is its own action (EXP-DESK-REPORT), on top of the method's scope
    r = expenses.desk_report(month=filters.get("month") or None, branch=filters.get("branch") or None)
    columns = [
        {"fieldname": "branch", "label": _("Branch / الفرع"), "fieldtype": "Link", "options": "Warehouse", "width": 180},
        {"fieldname": "category", "label": _("Category / البند"), "fieldtype": "Link", "options": "PARIS Expense Category", "width": 180},
        {"fieldname": "this_month", "label": _("This month / هذا الشهر"), "fieldtype": "Currency", "width": 130},
        {"fieldname": "previous_month", "label": _("Previous month / الشهر السابق"), "fieldtype": "Currency", "width": 130},
        {"fieldname": "difference", "label": _("Difference / الفرق"), "fieldtype": "Currency", "width": 120},
        {"fieldname": "change_percent", "label": _("Change % / التغير"), "fieldtype": "Percent", "width": 100},
        {"fieldname": "count", "label": _("Expenses / عدد"), "fieldtype": "Int", "width": 80},
    ]
    return columns, r["rows"]
