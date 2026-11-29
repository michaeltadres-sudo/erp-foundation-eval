"""Lists of whitelisted Frappe / ERPNext methods that paris_erp guards at the method (review 7). Pure data, imported by
hooks.py (override_whitelisted_methods), blind.py (the rules) and overrides.py (the wrappers).

Found by AST scans of the exact versions CI runs (frappe v16.60.2, erpnext v16.60.0): @frappe.whitelist methods that
return an account balance, an outstanding amount, a stock value or a chart-source series without taking a doctype
(review 7 R7-2), and the Dashboard Chart / Number Card creators that insert with ignore_permissions."""

# Refused to a blind cashier (money / stock totals built on the server, no doctype argument).
BALANCE_METHODS = (
    "erpnext.accounts.utils.get_account_balances",
    "erpnext.accounts.utils.get_account_balances_coa",
    "erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool.get_account_balance",
    "erpnext.accounts.doctype.bank_account.bank_account.get_closing_balance_as_per_statement",
    "erpnext.accounts.dashboard_chart_source.account_balance_timeline.account_balance_timeline.get",
    "erpnext.accounts.doctype.journal_entry.journal_entry.get_default_bank_cash_account",
    "erpnext.accounts.doctype.journal_entry.journal_entry.get_average_exchange_rate",
    "erpnext.accounts.doctype.journal_entry.journal_entry.get_outstanding",
    "erpnext.accounts.doctype.payment_entry.payment_entry.get_outstanding_reference_documents",
    "erpnext.accounts.doctype.payment_entry.payment_entry.get_reference_details",
    "erpnext.accounts.doctype.invoice_discounting.invoice_discounting.get_invoices",
    "erpnext.stock.dashboard_chart_source.stock_value_by_item_group.stock_value_by_item_group.get",
    "erpnext.stock.doctype.quick_stock_balance.quick_stock_balance.get_stock_item_details",
    "erpnext.selling.page.sales_funnel.sales_funnel.get_funnel_data",
    # Review 8 R8-3: ERPNext 16's Customer Overview (sums of base_net_total, receivables, outstanding, credit used)
    "erpnext.selling.doctype.customer.customer_overview.get_customer_overview",
    "erpnext.selling.doctype.customer.customer_overview.get_customer_receivables",
)

# Review 8 R8-3: DOCUMENT methods (self) a blind cashier reaches through run_doc_method on a document he can read (a Sales
# Invoice, also one he makes up in the request): they read other parties' money outside permissions. Refused to a blind
# user at before_request (blind.doc_method_of); the scan (tests/paris/scan_aggregates.py, "docmethods") finds them.
BLIND_DOC_METHODS = (
    "erpnext.controllers.accounts_controller.AccountsController.set_advances",           # Payment Entry / Journal Entry advances of the customer
    "erpnext.accounts.doctype.sales_invoice.sales_invoice.SalesInvoice.add_timesheet_data",   # billing amounts of a project's timesheets
)

# Refused to every branch-restricted user (cashier, branch manager): they insert with ignore_permissions.
BRANCH_REFUSED_METHODS = (
    "frappe.desk.doctype.dashboard_chart.dashboard_chart.create_dashboard_chart",
    "frappe.desk.doctype.dashboard_chart.dashboard_chart.create_report_chart",
    "frappe.desk.doctype.dashboard_chart.dashboard_chart.add_chart_to_dashboard",
    "frappe.desk.doctype.number_card.number_card.create_number_card",
    "frappe.desk.doctype.number_card.number_card.create_report_number_card",
    "frappe.desk.doctype.number_card.number_card.add_card_to_dashboard",
    # D-033 (R8-8): sums the whole company's sales from Sales Invoice (the Company form's Sales graph): owner only
    "frappe.utils.goal.get_monthly_goal_graph_data",
)

# __onload keys that carry money aggregates (set_onload scan): removed for a blind cashier by blind.strip_onload.
MONEY_ONLOAD_KEYS = ("dashboard_info", "opening_invoices_summary", "activity_summary")


def wrapper_name(method):
    return "g_" + method.replace(".", "_")
