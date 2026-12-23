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


# Review 12 R12-2: whitelisted DISPATCHERS: functions that call another whitelisted method named in an argument (frappe.model.mapper.make_mapped_doc /
# map_docs: `method`; frappe.desk.treeview.get_all_nodes: `tree_method`; frappe.desk.search.search_widget / search_link and
# frappe.client.validate_link_and_fetch: `query`). Found by the AST scan of paris_erp.alias_scan.dispatchers over the installed Frappe and ERPNext.
# The method they call runs under the rules of THAT method with the arguments it really gets (blind.guard_dispatch); each is also routed through
# paris_erp.overrides so that the rule holds on every route that resolves overrides (REST, v2, desk, Flow tools, MCP).
DISPATCHER_METHODS = (
    "frappe.model.mapper.make_mapped_doc",
    "frappe.model.mapper.map_docs",
    "frappe.desk.treeview.get_all_nodes",
    "frappe.desk.search.search_widget",
    "frappe.desk.search.search_link",
    "frappe.client.validate_link_and_fetch",
)
# frappe.handler.upload_file runs `method` (no arguments) and is a guest route (a wrapper would be a guest-whitelisted method of this app): guarded in
# before_request only. Flow (the agent's call_api / run_action tools) and MCP (/api/v2/mcp, tools/call) run ANY whitelisted method named by the caller with the
# caller's arguments: closed to every user the blind count or the company-figure rule applies to.
BEFORE_REQUEST_DISPATCHERS = ("frappe.handler.upload_file",)
CALLER_NAMED_PREFIXES = ("frappe.flow.", "frappe.mcp.")


# D-046 WP3: whitelisted methods only the designated owner may call (paris_erp.access_control.method_rule / require_owner), one wrapper each in paris_erp.overrides.
ACCESS_OWNER_ONLY_METHODS = (
    "frappe.core.doctype.user.user.generate_keys",
    "frappe.core.doctype.user.user.impersonate",
    "frappe.client.get_password",
    "frappe.utils.backups.get_backup_encryption_key",
    "frappe.desk.page.backups.backups.schedule_files_backup",
    "frappe.core.doctype.scheduled_job_type.scheduled_job_type.execute_event",
    "frappe.core.doctype.scheduled_job_type.scheduled_job_type.skip_next_execution",     # review D RD-1: a skipped run of the sealer / digest
    "frappe.core.doctype.rq_job.rq_job.stop_job",                                          # review D RD-1: a PARIS job stopped in the queue
    "frappe.core.doctype.rq_job.rq_job.remove_failed_jobs",                                # review D RD-1: the evidence of failed jobs
    "frappe.desk.doctype.system_console.system_console.execute_code",
    "frappe.sessions.clear_all_sessions",
    "frappe.utils.print_format_generator.render_jinja_template",   # UPG-1664 review: renders ANY Jinja the caller sends as him (WP6E: Jinja is the owner's alone)
)
ACCESS_RESET_OTP = "frappe.twofactor.reset_otp_secret"      # own 2FA allowed; another account's: owner only
ACCESS_WRAPPED = ACCESS_OWNER_ONLY_METHODS + (ACCESS_RESET_OTP,)
