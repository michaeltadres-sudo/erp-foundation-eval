"""F7 (D-082): the chain-wide overdue receivables (customer, branch, invoices, amount, aging 1-30 / 31-60 / 61-90 / 90+, most days overdue, last payment).
Chain-wide roles only: a branch-restricted user (cashier, branch manager) is refused here (PermissionError) and by blind.REPORT_ALLOW, which stays closed;
a branch manager reads his own branches' PARIS Overdue Alert rows and overdue.overdue_list instead. D-036: a non-owner System Manager who is no
accountant is refused the chain-wide figures (overdue._company_figures_check, and the report guard since ref_doctype is Sales Invoice)."""
import frappe
from frappe import _

from paris_erp import branch as B
from paris_erp import overdue


def execute(filters=None):
    filters = frappe._dict(filters or {})
    user = frappe.session.user
    if B.is_restricted(user):
        frappe.throw(_("[PERMISSION] The overdue receivables report is chain-wide; branch staff use the overdue alerts of their branch."), frappe.PermissionError)
    overdue._company_figures_check(user, None)
    rows = overdue.overdue_rows(customers=[filters.customer] if filters.get("customer") else None)
    if filters.get("branch"):
        rows = [x for x in rows if x["branch"] == filters.branch]
    columns = [
        {"fieldname": "customer", "label": _("Customer"), "fieldtype": "Link", "options": "Customer", "width": 160},
        {"fieldname": "customer_name", "label": _("Customer name"), "fieldtype": "Data", "width": 180},
        {"fieldname": "branch", "label": _("Branch"), "fieldtype": "Link", "options": "Warehouse", "width": 140},
        {"fieldname": "invoice_count", "label": _("Invoices"), "fieldtype": "Int", "width": 80},
        {"fieldname": "overdue_amount", "label": _("Overdue"), "fieldtype": "Currency", "width": 120},
        {"fieldname": "b_1_30", "label": _("1-30"), "fieldtype": "Currency", "width": 110},
        {"fieldname": "b_31_60", "label": _("31-60"), "fieldtype": "Currency", "width": 110},
        {"fieldname": "b_61_90", "label": _("61-90"), "fieldtype": "Currency", "width": 110},
        {"fieldname": "b_90_plus", "label": _("90+"), "fieldtype": "Currency", "width": 110},
        {"fieldname": "max_days_overdue", "label": _("Most days overdue"), "fieldtype": "Int", "width": 110},
        {"fieldname": "last_payment_date", "label": _("Last payment"), "fieldtype": "Date", "width": 110},
        {"fieldname": "invoices", "label": _("Invoices (oldest first)"), "fieldtype": "Data", "width": 260},
    ]
    data = [dict(x, invoices=", ".join(x["invoices"])) for x in rows]
    return columns, data
