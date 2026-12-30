app_name = "paris_erp"
app_title = "PARIS ERP"
app_publisher = "PARIS (TEST)"
app_description = "PARIS ERP: custom app for the PARIS clothing stores on ERPNext 16"
app_email = "test.admin@example.com"
app_license = "Proprietary, internal use only (see docs/PARIS_APP_PLAN.md, licence note)"

required_apps = ["erpnext"]

after_install = "paris_erp.install.after_install"
after_migrate = "paris_erp.install.after_migrate"
before_uninstall = "paris_erp.install.before_uninstall"
after_uninstall = "paris_erp.install.after_uninstall"

# Exported/imported with `bench export-fixtures` / install / migrate.
# Every field carries module "PARIS ERP", so `uninstall-app` removes it again.
fixtures = [{"dt": "Custom Field", "filters": [["module", "=", "PARIS ERP"]]}]

# Form code added after ERPNext's own (see the comments in each file): keeps the desk Cancel buttons consistent
# with the cancel rules in cash_difference.py.
doctype_js = {
    "POS Closing Entry": "public/js/pos_closing_entry.js",
    "Journal Entry": "public/js/journal_entry.js",
    "Purchase Invoice": "public/js/supplier_price_note.js",     # F13 D-099: the Supplier price button
    "Purchase Receipt": "public/js/supplier_price_note.js",
}

# POS closing cash difference (docs/PARIS_APP_PLAN.md, section 2). See cash_difference.py for why the posting
# happens in before_submit and the reversal in before_cancel.
doc_events = {
    "POS Closing Entry": {
        # pos_guard first (D-026 #2: closings only through close_shift or a logged exception); then drawer: it puts the
        # shift's cash moves and gift-card cash into the expected amount the desk sent.
        "validate": "paris_erp.pos_guard.validate",
        "before_submit": ["paris_erp.pos_guard.before_submit", "paris_erp.drawer.closing_before_submit", "paris_erp.cash_difference.before_submit"],
        "on_submit": "paris_erp.cash_difference.on_submit",
        "before_cancel": ["paris_erp.pos_guard.before_cancel", "paris_erp.cash_difference.before_cancel"],
        "on_cancel": "paris_erp.cash_difference.on_cancel",
        "before_update_after_submit": "paris_erp.shift_guard.before_update_after_submit",
    },
    # Review 9 R9-1: the state of a submitted shift is derived from its closings, never typed (shift_guard)
    "POS Opening Entry": {
        "before_update_after_submit": "paris_erp.shift_guard.before_update_after_submit",
    },
    "Journal Entry": {
        "before_cancel": ["paris_erp.cash_difference.block_direct_je_cancel", "paris_erp.gift_card.block_direct_je_cancel"],
    },
    # Credit limits are set by a manager only (credit_guard.py, audit finding AUD-8).
    "Customer": {
        "validate": ["paris_erp.credit_guard.validate_customer", "paris_erp.overdue.validate_customer"],      # F7: credit days / alert interval too
    },
    # Price history for offline sales (pricing.py).
    "Item Price": {
        "on_update": "paris_erp.pricing.log_change",
    },
    # Cashier API (docs/PARIS_POS_API.md): no POS sale outside the cashier flow (pos_guard.py, owner decision D-025 #1);
    # a Gift Card payment is valid only through the API; cancel gives it back.
    "Sales Invoice": {
        "validate": "paris_erp.pos_guard.validate",
        "before_submit": ["paris_erp.pos_guard.before_submit", "paris_erp.gift_card.block_direct_gift_card_payment",
                          "paris_erp.returns.before_submit", "paris_erp.overdue.before_submit_invoice"],     # F7 (D-082): due date fixed; optional overdue block
        "before_cancel": ["paris_erp.pos_guard.before_cancel", "paris_erp.returns.before_cancel"],
        "before_update_after_submit": ["paris_erp.shift_guard.before_update_after_submit", "paris_erp.pos_guard.before_update_after_submit"],
        "on_trash": "paris_erp.pos_guard.on_trash",
        "on_cancel": ["paris_erp.gift_card.reverse_on_cancel", "paris_erp.returns.on_cancel"],
    },
    "POS Invoice": {
        "validate": "paris_erp.pos_guard.validate",
        "before_submit": "paris_erp.pos_guard.before_submit",
        "before_cancel": "paris_erp.pos_guard.before_cancel",
        "before_update_after_submit": ["paris_erp.shift_guard.before_update_after_submit", "paris_erp.pos_guard.before_update_after_submit"],
        "on_trash": "paris_erp.pos_guard.on_trash",
    },
    # Branch separation (branch.py, owner decision D-025 #2): keep the users' User Permissions in step with the profiles.
    "POS Profile": {
        "before_validate": "paris_erp.owner_till.guard_drawer",     # D-148: the owner's drawer, refused before ERPNext's own checks
        "validate": ["paris_erp.roles.validate_pos_profile",       # D-026 #5: a cashier is never an accountant
                     "paris_erp.limits.validate_pos_profile",      # D-027 B: limit changes need a reason and are logged
                     "paris_erp.owner_till.validate_profile"],     # D-148: the owner's own drawer lists the owner alone, marked by him only
        "on_update": ["paris_erp.branch.on_pos_profile_change", "paris_erp.limits.on_update_pos_profile"],
        "on_trash": "paris_erp.owner_till.on_trash_profile",       # D-148 review: the owner's drawer is deleted by him only
    },
    "User": {
        "before_validate": "paris_erp.owner_guard.validate_user",   # review 9 R9-2: sees a typed new_password (the controller clears it in validate)
        "validate": ["paris_erp.roles.validate_user", "paris_erp.owner_guard.validate_user"],
        "on_trash": "paris_erp.owner_guard.on_trash",           # review 9 R9-2
        "before_rename": "paris_erp.owner_guard.before_rename",  # review 9 R9-2
        "after_rename": "paris_erp.owner_guard.after_rename",    # review 9 R9-3: the grant of a renamed user id is dropped and logged
    },
    "Role Profile": {
        "validate": ["paris_erp.roles.validate_role_profile", "paris_erp.owner_guard.validate_role_profile"],     # R10-1: the owner's role cascade
    },
    "Has Role": {
        "validate": "paris_erp.roles.validate_has_role",          # review 3 F2: a role row saved on its own
    },
    # review 2, P01 / P02, D-027: no stock document by branch staff (branch.guard_stock_document)
    **{dt: {ev: "paris_erp.branch.guard_stock_document" for ev in ("validate", "before_submit", "before_cancel", "on_trash")}
       for dt in ("Stock Entry", "Delivery Note", "Sales Order", "Stock Reconciliation", "Purchase Receipt", "Material Request",
                  "Pricing Rule", "Pick List")},                # review 3 F5: prices and picking are not made by branch staff
}

# Blind count everywhere (blind.py, owner decision D-026 #2): a cashier cannot learn the expected drawer amount through
# reports, aggregates, ERPNext's closing helpers, money doctypes or shift prints.
before_request = ["paris_erp.blind.before_request", "paris_erp.anomaly.before_request", "paris_erp.integrity.request_tick", "paris_erp.emergency.request_tick"]      # D-066: restore / expiry and out-of-band check at every request      # review D RD-1: the integrity check, queued at most every five minutes
before_job = ["paris_erp.capture_tools.neutralise"]           # D-057 NF-1: Frappe's recorder never keeps a job either
# ARCH-1: before_request runs before authentication (the user is still Guest for an API key / token / OAuth request): the same checks again after it
auth_hooks = ["paris_erp.blind.after_auth"]
# D-027 B: the owner's daily exceptions digest, written just after midnight for the day that ended (in-app only).
# D-041 WP1: the audit seals every five minutes (rows a request did not seal), and at 00:10 the full sweep, the chain check of the day that
# ended and its head for off-box storage, before the 00:15 digest.
scheduler_events = {"cron": {"15 0 * * *": ["paris_erp.exceptions_report.scheduled_digest"],
                             "*/5 * * * *": ["paris_erp.audit_chain.seal_pending", "paris_erp.capture_tools.scheduled", "paris_erp.integrity.scheduled", "paris_erp.emergency.scheduled"],
                             "10 0 * * *": ["paris_erp.audit_chain.nightly_sweep"],
                             "5 0 * * *": ["paris_erp.branch.expire_authorities"],
                             "0 8 * * *": ["paris_erp.overdue.scheduled"],        # F7 (D-082): overdue receivables alerts on the owner's schedule       # D-058: branch authorities expire by themselves
                             "30 7 * * *": ["paris_erp.anomaly.scheduled"]}}          # F15: the anomaly rules, for the days up to yesterday       # D-058: branch authorities expire by themselves

# PARIS Audit Log rows point at the document they record; they must not stop ERPNext from deleting a draft (the delete
# is itself logged). Rows are never deleted (the doctype refuses it).
ignore_links_on_delete = ["PARIS Audit Log"]

# Branch separation (branch.py, owner decision D-025 #2): a branch-restricted user (cashier / branch manager) reads only
# the documents of their own branches, in lists and one by one.
permission_query_conditions = {
    "Sales Invoice": "paris_erp.branch.q_sales_invoice",
    "POS Invoice": "paris_erp.branch.q_pos_invoice",
    "POS Opening Entry": "paris_erp.branch.q_pos_opening",
    "POS Closing Entry": "paris_erp.branch.q_pos_closing",
    "PARIS Cash Move": "paris_erp.branch.q_cash_move",
    "PARIS Sync Issue": "paris_erp.branch.q_sync_issue",
    "PARIS Gift Card": "paris_erp.branch.q_gift_card",
    # D-026 #4: the gift card ledger is read by the managers (their branches' entries) and the accountants only
    "PARIS Gift Card Entry": "paris_erp.branch.q_gift_card_entry",
    "PARIS WhatsApp Message": "paris_erp.branch.q_whatsapp",
    "PARIS Return Approval": "paris_erp.branch.q_return_approval",
    "POS Profile": "paris_erp.branch.q_pos_profile",       # review 2, Q02: another branch's profile is not readable
}
has_permission = {dt: "paris_erp.branch.has_permission" for dt in permission_query_conditions}
# F7 (D-082): overdue alerts, a branch manager reads his own branches' rows only; a cashier none
permission_query_conditions["PARIS Overdue Alert"] = "paris_erp.overdue.q_alert"
has_permission["PARIS Overdue Alert"] = "paris_erp.overdue.alert_permission"
# Stock documents by warehouse (review 2, P01 / Q01 / Q03): a branch user sees only his branches' stock.
permission_query_conditions.update({
    "Stock Ledger Entry": "paris_erp.branch.q_stock_ledger_entry", "Bin": "paris_erp.branch.q_bin",
    "Stock Entry": "paris_erp.branch.q_stock_entry", "Delivery Note": "paris_erp.branch.q_delivery_note",
    "Sales Order": "paris_erp.branch.q_sales_order", "Stock Reconciliation": "paris_erp.branch.q_stock_reconciliation",
    "Material Request": "paris_erp.branch.q_material_request",      # D-075
    "File": "paris_erp.branch.q_file",                     # review 2, Q04
})
has_permission.update({dt: "paris_erp.branch.has_permission_by_warehouse" for dt in
                       ("Stock Ledger Entry", "Bin", "Stock Entry", "Delivery Note", "Sales Order", "Stock Reconciliation", "Material Request")})

# F1 SEASONS (D-076 / D-079, season.py): the season of every purchase line is defaulted from the item and mandatory at submit; branch staff never change an
# item's season; PARIS Season is written by the back office only (branch staff read).
def _as_list(v):
    return [v] if isinstance(v, str) else list(v or [])


for _dt in ("Purchase Invoice", "Purchase Receipt"):
    doc_events.setdefault(_dt, {})
    doc_events[_dt]["validate"] = ["paris_erp.season.validate_purchase_lines"] + _as_list(doc_events[_dt].get("validate"))
    doc_events[_dt]["before_submit"] = _as_list(doc_events[_dt].get("before_submit")) + ["paris_erp.season.before_submit_purchase_lines"]
    doc_events[_dt]["on_submit"] = _as_list(doc_events[_dt].get("on_submit")) + ["paris_erp.season.on_submit_purchase_lines"]
doc_events.setdefault("Item", {})
doc_events["Item"]["validate"] = _as_list(doc_events["Item"].get("validate")) + ["paris_erp.season.guard_item_season"]
has_permission["PARIS Season"] = "paris_erp.season.has_permission"

# Cashier screen (desk page /desk/paris-pos): its offline service worker is served at /paris-pos-sw.js (see sw.py).
page_renderer = ["paris_erp.sw.ServiceWorkerPage", "paris_erp.owner_home.OwnerHomePage"]      # F35 (D-089): the owner home page

# D-029 #3: the chief accountant reads the detailed PARIS Audit Log read-only, and every read is recorded (list and
# form, by anyone but Administrator) as a PARIS Audit Log Access row, written at the end of the request.
permission_query_conditions["PARIS Audit Log"] = "paris_erp.audit_access.query_conditions"
has_permission["PARIS Audit Log"] = "paris_erp.audit_access.has_permission"
# F8 / D-082: statement reconciliations for the owner and the accountants only (supplier ones need PUR-VIEW)
permission_query_conditions["PARIS Reconciliation"] = "paris_erp.reconcile.q_reconciliation"
has_permission["PARIS Reconciliation"] = "paris_erp.reconcile.reconciliation_permission"
# D-057 RA-15: buying Item Price rows only for holders of PUR-VIEW; the cost keys out of a selling get_item_details answer
permission_query_conditions["Item Price"] = "paris_erp.cost_guard.q_item_price"
has_permission["Item Price"] = "paris_erp.cost_guard.item_price_permission"
permission_query_conditions["PARIS Owner Recovery"] = "paris_erp.recovery.query_conditions"          # review C RC_R01: the owner's alone
has_permission["PARIS Owner Recovery"] = "paris_erp.recovery.has_permission"
# D-057 NF-1: the capture tools (Recorder: nobody; RQ Job / Console Log / System Console: the owner) and the scrub of the logs a non-owner can read
has_permission.update({dt: "paris_erp.capture_tools.no_permission" for dt in ("Recorder", "Recorder Query", "Recorder Suggested Index")})
has_permission.update({dt: "paris_erp.capture_tools.owner_permission" for dt in ("RQ Job", "Console Log", "System Console")})
for _dt in ("Error Log", "Integration Request", "Webhook Request Log", "Scheduled Job Log", "Access Log"):
    doc_events.setdefault(_dt, {})
    doc_events[_dt]["before_insert"] = "paris_erp.capture_tools.scrub"
    doc_events[_dt]["before_save"] = "paris_erp.capture_tools.scrub"
after_request = ["paris_erp.branch.strip_keeper_response", "paris_erp.audit_access.after_request", "paris_erp.audit_log.flush_deferred", "paris_erp.audit_chain.after_request"]

# Review 3 F1: closing helpers, reports, exports and group-by counts are guarded at the method for every API route.
override_doctype_class = {"Company": "paris_erp.overrides.PARISCompany"}     # D-036

override_whitelisted_methods = {
    "erpnext.accounts.doctype.pos_closing_entry.pos_closing_entry.get_invoices": "paris_erp.overrides.closing_get_invoices",
    "erpnext.accounts.doctype.pos_closing_entry.pos_closing_entry.make_closing_entry_from_opening": "paris_erp.overrides.closing_make_from_opening",
    "erpnext.accounts.doctype.pos_closing_entry.pos_closing_entry.get_cashiers": "paris_erp.overrides.closing_get_cashiers",
    "erpnext.accounts.doctype.pos_invoice_merge_log.pos_invoice_merge_log.get_pos_invoices": "paris_erp.overrides.merge_log_get_pos_invoices",
    "frappe.desk.query_report.run": "paris_erp.overrides.query_report_run",
    "frappe.desk.query_report.export_query": "paris_erp.overrides.query_report_export_query",
    "frappe.core.doctype.prepared_report.prepared_report.make_prepared_report": "paris_erp.overrides.prepared_report_make",
    "frappe.core.doctype.prepared_report.prepared_report.get_reports_in_queued_state": "paris_erp.overrides.prepared_report_queued",
    "frappe.desk.reportview.export_query": "paris_erp.overrides.reportview_export_query",
    "frappe.desk.reportview.get_sidebar_stats": "paris_erp.overrides.reportview_sidebar_stats",
    "frappe.desk.listview.get_group_by_count": "paris_erp.overrides.listview_group_by_count",
    # review 6 R6-1: methods that build aggregates on the server from a user-supplied doctype
    "frappe.desk.doctype.number_card.number_card.get_result": "paris_erp.overrides.number_card_get_result",
    "frappe.desk.doctype.number_card.number_card.get_percentage_difference": "paris_erp.overrides.number_card_percentage_difference",
    "frappe.desk.doctype.dashboard_chart.dashboard_chart.get": "paris_erp.overrides.dashboard_chart_get",
    "frappe.desk.reportview.get_stats": "paris_erp.overrides.reportview_get_stats",
    "frappe.desk.reportview.get_filter_dashboard_data": "paris_erp.overrides.reportview_filter_dashboard_data",
    "frappe.workflow.doctype.workflow.workflow.get_workflow_state_count": "paris_erp.overrides.workflow_state_count",
    "frappe.desk.notifications.get_open_count": "paris_erp.overrides.notifications_open_count",
    "frappe.core.doctype.data_import.data_import.get_export_count": "paris_erp.overrides.data_import_export_count",
    "erpnext.stock.dashboard_chart_source.warehouse_wise_stock_value.warehouse_wise_stock_value.get": "paris_erp.overrides.erpnext_warehouse_stock_value",
    # review 10 R10-6: the documents linked to a document, for branch staff only those they may read (no hidden count, no foreign names)
    "frappe.desk.form.linked_with.get": "paris_erp.overrides.linked_with_get",
    "frappe.desk.form.linked_with.get_submitted_linked_docs": "paris_erp.overrides.linked_with_submitted",
}

# Review 7 R7-2 / chart creators: wrappers generated in paris_erp.overrides from paris_erp.guarded_methods
from paris_erp import guarded_methods as _G  # noqa: E402

override_whitelisted_methods["erpnext.stock.get_item_details.get_item_details"] = "paris_erp.cost_guard.get_item_details"      # D-057 RA-15
# review C RC-2: the cost keys are removed from these answers for a user without PUR-VIEW (the quantities stay)
override_whitelisted_methods["erpnext.stock.dashboard.item_dashboard.get_data"] = "paris_erp.cost_guard.item_dashboard_get_data"
override_whitelisted_methods["erpnext.stock.doctype.quick_stock_balance.quick_stock_balance.get_stock_item_details"] = "paris_erp.cost_guard.quick_stock_balance_details"
override_whitelisted_methods["erpnext.stock.doctype.stock_entry.stock_entry.get_warehouse_details"] = "paris_erp.cost_guard.stock_entry_warehouse_details"

override_whitelisted_methods.update({m: f"paris_erp.overrides.{_G.wrapper_name(m)}" for m in _G.BALANCE_METHODS + _G.BRANCH_REFUSED_METHODS})
override_whitelisted_methods.update({m: f"paris_erp.overrides.{_G.wrapper_name(m)}" for m in _G.DISPATCHER_METHODS})     # review 12 R12-2
override_whitelisted_methods.update({m: f"paris_erp.overrides.{_G.wrapper_name(m)}" for m in _G.ACCESS_WRAPPED})         # D-046 WP3: identity methods are the owner's
on_login = ["paris_erp.access_control.on_login", "paris_erp.owner_home.on_login"]      # F35: the access check first, then the owner home page
app_include_js = ["/assets/paris_erp/js/paris_stepup.js"]        # D-047 WP3b: the dialog that answers [STEP_UP_REQUIRED] (the control is the server check)
# Review 7 R7-1: money aggregates removed from a form's __onload for a blind cashier
doc_events.setdefault("*", {})["onload"] = "paris_erp.blind.strip_onload"
# Review 10 R10-3: documents that authenticate or act as an account (OAuth tokens, User Permission, Contact linked to a login) for the owner account
for _dt in ("OAuth Bearer Token", "OAuth Authorization Code", "User Permission", "Contact"):
    for _ev in ("validate", "on_trash"):
        _cur = doc_events.setdefault(_dt, {}).get(_ev)
        _new = "paris_erp.owner_guard.validate_account_doc"
        doc_events[_dt][_ev] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + [_new]
# Review 10 R10-5: a Prepared Report / Auto Email Report of an Accounts / Selling report is not made by a non-owner System Manager / Administrator
for _dt in ("Prepared Report", "Auto Email Report"):
    doc_events.setdefault(_dt, {})["validate"] = "paris_erp.blind.report_doc_guard"
# Review 8 R8-1: a child row saved or deleted on its own (not by its parent's save) is refused, for every doctype
# (paris_erp.child_guard: the REST routes are refused at before_request, this covers every other route to a child's own save)
doc_events["*"].update({ev: "paris_erp.child_guard.refuse_alone" for ev in ("before_insert", "validate", "before_update_after_submit", "on_trash")})
# D-041 WP2: the access_control choke point (audit-only: nothing is refused by it). It is APPENDED to what the line above set for "*", for every document event
# the registry uses; the doctype is looked up in paris_erp.access_registry inside the guard (one dict lookup for a doctype outside it).
for _ev in ("before_insert", "before_validate", "validate", "on_trash", "before_rename"):
    _cur = doc_events["*"].get(_ev)
    doc_events["*"][_ev] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.access_control.guard"]
# review C RC-1: HTML hidden in a JSON string (Frappe's sanitize_html returns valid JSON unchanged) is sanitised for every document, before Frappe's own sanitising
for _ev in ("validate", "before_update_after_submit"):
    _cur = doc_events["*"].get(_ev)
    doc_events["*"][_ev] = ["paris_erp.xss_guard.clean_json_html"] + ([_cur] if isinstance(_cur, str) else list(_cur or []))
# D-062 (NEW-A2-2): an automation never runs as the owner or a never-list account (every mode); the run's audit rows name the flow and its author
for _dt, _fn in (("Automation Flow", "paris_erp.automation_guard.validate_flow"), ("Flow Trigger", "paris_erp.automation_guard.validate_trigger")):
    for _ev in ("before_validate", "validate"):          # before_validate: answered before any other rule; validate: again after the doctype filled its defaults
        _cur = doc_events.setdefault(_dt, {}).get(_ev)
        doc_events[_dt][_ev] = [_fn] + ([_cur] if isinstance(_cur, str) else list(_cur or []))
doc_events.setdefault("Automation Run", {})["before_insert"] = "paris_erp.automation_guard.run_started"
# review D RD-1 (D-064): a scheduled job runs only a scheduler event an installed app declares (or a Server Script's), whoever saves it
for _ev in ("before_validate", "validate"):
    _cur = doc_events.setdefault("Scheduled Job Type", {}).get(_ev)
    doc_events["Scheduled Job Type"][_ev] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.scheduler_guard.validate_job_type"]
_cur = doc_events.setdefault("User", {}).get("validate_reset_password")
doc_events["User"]["validate_reset_password"] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.access_control.validate_reset_password"]
# Review 8 R8-2: a POS Profile User row (a listing) applies the allow-list and the cashier-is-never-an-accountant rule itself
doc_events["POS Profile User"] = {"before_insert": "paris_erp.roles.validate_pos_profile_user", "validate": "paris_erp.roles.validate_pos_profile_user"}

# F3 bulk barcode labels: Jinja method of the native Print Formats 'PARIS Labels ...'
jenv = {"methods": ["paris_labels:paris_erp.labels.paris_labels"]}
# R1-B1 (D-076): the receipt-confirmation fields of a Stock Entry are server-set only, for every user
doc_events.setdefault("Stock Entry", {})
doc_events["Stock Entry"]["validate"] = (["paris_erp.branch.guard_receipt_fields"] + ([doc_events["Stock Entry"]["validate"]] if isinstance(doc_events["Stock Entry"].get("validate"), str) else list(doc_events["Stock Entry"].get("validate") or [])))
doc_events["Stock Entry"]["before_submit"] = ([doc_events["Stock Entry"]["before_submit"]] if isinstance(doc_events["Stock Entry"].get("before_submit"), str) else list(doc_events["Stock Entry"].get("before_submit") or [])) + ["paris_erp.branch.mark_receipt_pending"]
# D-097 (Michael, 11 Dec): every permission is the owner's per-person choice (permission_rules); the owner's alert of an [ASK_OWNER] refusal survives it
if "paris_erp.permission_rules.flush_asks" not in after_request:
    after_request.insert(0, "paris_erp.permission_rules.flush_asks")
# F10 (D-083): post-dated cheques. The Payment Entry and Journal Entries of a cheque change only through the cheque (cancel, delete, change after
# submit: refused); a customer's bounced-cheque record is kept by the cheques; a branch manager reads his own branches' cheques only; daily due alerts.
for _dt in ("Payment Entry", "Journal Entry"):
    for _ev in ("before_cancel", "on_trash", "before_update_after_submit"):
        _cur = doc_events.setdefault(_dt, {}).get(_ev)
        doc_events[_dt][_ev] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.cheques.guard_ledger"]
_cur = doc_events.setdefault("Customer", {}).get("validate")
doc_events["Customer"]["validate"] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.cheques.validate_customer"]
_cur = doc_events.setdefault("PARIS Settings", {}).get("validate")
doc_events["PARIS Settings"]["validate"] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.cheques.validate_settings"]
permission_query_conditions["PARIS Cheque"] = "paris_erp.cheques.q_cheque"
has_permission["PARIS Cheque"] = "paris_erp.cheques.cheque_permission"
scheduler_events["cron"].setdefault("0 8 * * *", []).append("paris_erp.cheques.scheduled")
if "paris_erp.permission_rules.flush_asks" not in after_request:
    after_request.insert(0, "paris_erp.permission_rules.flush_asks")      # D-097: the owner's alert of an [ASK_OWNER] refusal survives the refusal
# F11 (D-083): monthly statements of the wholesale customers (statements.py). Statements, batches, their PDF files and their queued WhatsApp messages are
# written by the server only and never changed after; a branch manager reads the statements of his own branches' customers only, never a batch; D-036
# (a non-owner System Manager and Administrator once an owner is designated: paris_erp.statements.refuse_request at every route); the settings and the
# customer flag are the owner's; the scheduler makes the Draft batch on the owner's day (nothing is sent).
permission_query_conditions["PARIS Customer Statement"] = "paris_erp.statements.q_statement"
has_permission["PARIS Customer Statement"] = "paris_erp.statements.statement_permission"
permission_query_conditions["PARIS Statement Batch"] = "paris_erp.statements.q_batch"
has_permission["PARIS Statement Batch"] = "paris_erp.statements.batch_permission"
permission_query_conditions["PARIS WhatsApp Message"] = ["paris_erp.branch.q_whatsapp", "paris_erp.statements.q_whatsapp"]
# one hook (the branch rule first, then the statement rule): Frappe 16.60 runs every hook and refuses at the first falsy answer (None refuses too)
# has_permission["PARIS WhatsApp Message"] is set with every feature's hook in the integration block at the end
permission_query_conditions["File"] = ["paris_erp.branch.q_file", "paris_erp.statements.q_file"]
# has_permission["File"] is set with every feature's hook in the integration block at the end
for _ev in ("before_insert", "validate", "on_trash"):
    _cur = doc_events.setdefault("File", {}).get(_ev)
    doc_events["File"][_ev] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.statements.guard_file"]
for _ev in ("before_insert", "validate", "on_trash", "before_rename"):
    _cur = doc_events.setdefault("PARIS WhatsApp Message", {}).get(_ev)
    doc_events["PARIS WhatsApp Message"][_ev] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.statements.guard_whatsapp"]
# a DocShare opens a document past every has_permission hook: never on a statement, a batch, a statement message or their PDF files
for _ev in ("before_insert", "validate"):
    _cur = doc_events.setdefault("DocShare", {}).get(_ev)
    doc_events["DocShare"][_ev] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.statements.guard_share"]
for _dt, _ev, _fn in (("PARIS Settings", "validate", "paris_erp.statements.validate_settings"), ("PARIS Settings", "on_update", "paris_erp.statements.on_update_settings"),
                      ("Customer", "validate", "paris_erp.statements.validate_customer")):
    _cur = doc_events.setdefault(_dt, {}).get(_ev)
    doc_events[_dt][_ev] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + [_fn]
before_request.append("paris_erp.statements.before_request")       # runs paris_erp.statements.refuse_request
auth_hooks.append("paris_erp.statements.after_auth")               # the same for an API key / token request, once authenticated
scheduler_events["cron"].setdefault("0 6 * * *", []).append("paris_erp.statements.scheduled")
if "paris_erp.permission_rules.flush_asks" not in after_request:
    after_request.insert(0, "paris_erp.permission_rules.flush_asks")      # D-097: the owner's alert of an [ASK_OWNER] refusal survives the refusal
# D-097 (Michael, 11 Dec): every permission is the owner's per-person choice (permission_rules); the owner's alert of an [ASK_OWNER] refusal survives it
if "paris_erp.permission_rules.flush_asks" not in after_request:
    after_request.insert(0, "paris_erp.permission_rules.flush_asks")

# F12 / D-083: branch expenses with a receipt photo. A branch manager his own branches' expenses only (D-097 rules on top); the receipt files only
# for who may view their expense (list, permission, every route; Administrator too), never deleted, moved, made public or shared; the expense's
# Journal Entries change only through the expense; the Version rows of the expenses and categories are the owner's.
permission_query_conditions["PARIS Branch Expense"] = "paris_erp.expenses.q_expense"
for _pay_dt in ("PARIS Pay Rate", "PARIS Pay Adjustment", "PARIS Piece Rate"):          # D-146: salaries are personal data (the owner, the pay sheet's readers); PIECE-1: a rate per piece too
    permission_query_conditions[_pay_dt] = "paris_erp.payroll.pay_query"
    has_permission[_pay_dt] = "paris_erp.payroll.pay_permission"
# PIECE-1: a production day (no money on it) is read by the owner, who records or approves them, and the pay sheet's readers
has_permission["PARIS Production Log"] = "paris_erp.payroll.production_permission"
permission_query_conditions["PARIS Production Log"] = "paris_erp.payroll.production_query"
before_request.append("paris_erp.payroll.before_request")           # D-036 at every route (Frappe lets Administrator past has_permission hooks)
auth_hooks.append("paris_erp.payroll.after_auth")
has_permission["PARIS Branch Expense"] = "paris_erp.expenses.expense_permission"
# permission_query_conditions["File"] is set with every feature's hook in the integration block at the end          # wraps paris_erp.branch.q_file (review 2, Q04)
# has_permission["File"] is set with every feature's hook in the integration block at the end
# permission_query_conditions["Version"] is set with every feature's hook in the integration block at the end
# has_permission["Version"] is set with every feature's hook in the integration block at the end
before_request.append("paris_erp.expenses.before_request")
auth_hooks.append("paris_erp.expenses.after_auth")
_file_ev = doc_events.setdefault("File", {})
for _ev in ("before_insert", "before_validate", "on_trash"):     # before_validate: ahead of File.validate, which moves a file whose privacy changed
    _cur = _file_ev.get(_ev)
    _file_ev[_ev] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.expenses.guard_file"]
# a DocShare opens a document even when its has_permission hook refuses (proven by f9 / f12 runtime attacks): no share of an expense or a receipt
_share_ev = doc_events.setdefault("DocShare", {})
for _ev in ("before_insert", "validate"):
    _cur = _share_ev.get(_ev)
    _share_ev[_ev] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.expenses.guard_share"]
for _ev in ("before_cancel", "on_trash", "before_update_after_submit"):
    _cur = doc_events.setdefault("Journal Entry", {}).get(_ev)
    doc_events["Journal Entry"][_ev] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.expenses.guard_ledger"]
# F13 (D-083) supplier price change alert and returns awaiting a credit note (paris_erp.supplier_watch): APPENDED to what is above, so the
# existing guards (branch.guard_stock_document on a Purchase Receipt) still run first
for _dt, _evs in (("Purchase Invoice", ("validate", "before_submit", "on_submit", "on_cancel", "on_trash")),
                  ("Purchase Receipt", ("validate", "before_submit", "on_submit", "on_cancel", "on_trash")),
                  ("Landed Cost Voucher", ("validate", "before_submit"))):
    for _ev in _evs:
        _fn = {"validate": "doc_validate", "before_submit": "doc_before_submit", "on_submit": "doc_on_submit"}.get(_ev, "doc_closed")
        _cur = doc_events.setdefault(_dt, {}).get(_ev)
        doc_events[_dt][_ev] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + [f"paris_erp.supplier_watch.{_fn}"]
_cur = doc_events.setdefault("DocShare", {}).get("validate")
doc_events["DocShare"]["validate"] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.supplier_watch.guard_share"]
# Fable review B2: a credit note matched by hand and then cancelled reopens its return (APPENDED, existing handlers kept)
for _dt in ("Journal Entry", "Purchase Invoice"):
    _cur = doc_events.setdefault(_dt, {}).get("on_cancel")
    doc_events[_dt]["on_cancel"] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.supplier_watch.voucher_cancelled"]
permission_query_conditions["PARIS Supplier Alert"] = "paris_erp.supplier_watch.query_conditions"
has_permission["PARIS Supplier Alert"] = "paris_erp.supplier_watch.has_permission"
before_request.append("paris_erp.supplier_watch.before_request")
auth_hooks.append("paris_erp.supplier_watch.after_auth")
after_request.append("paris_erp.supplier_watch.flush_pending")
if "paris_erp.permission_rules.flush_asks" not in after_request:          # D-097 (as in F9 / F10 / F15): the owner's alerts of [ASK_OWNER]
    after_request.insert(0, "paris_erp.permission_rules.flush_asks")
scheduler_events["cron"].setdefault("40 7 * * *", []).append("paris_erp.supplier_watch.scheduled")
ignore_links_on_delete.append("PARIS Supplier Alert")       # its rows point at the purchase document; a draft is still deleted (its rows close)
# F14 (D-083): season-end settlement pack per supplier (season_pack.py). The pack and its private files are the server's (never changed, deleted,
# renamed or shared); who reads them is the owner's D-097 rule (SPK-VIEW, owner only by default); D-036 at every route (before_request /
# after_auth); its settings are the owner's (PARIS Settings permission level 1). Values are appended as lists so other features' hooks stay.
permission_query_conditions["PARIS Season Pack"] = "paris_erp.season_pack.q_pack"
has_permission["PARIS Season Pack"] = "paris_erp.season_pack.pack_permission"
permission_query_conditions["File"] = _as_list(permission_query_conditions.get("File")) + ["paris_erp.season_pack.q_file"]
has_permission["File"] = _as_list(has_permission.get("File")) + ["paris_erp.season_pack.file_permission"]
permission_query_conditions["Version"] = _as_list(permission_query_conditions.get("Version")) + ["paris_erp.season_pack.q_version"]
has_permission["Version"] = _as_list(has_permission.get("Version")) + ["paris_erp.season_pack.version_permission"]
for _ev in ("before_insert", "before_validate", "validate", "on_trash"):
    _cur = doc_events.setdefault("File", {}).get(_ev)
    doc_events["File"][_ev] = _as_list(_cur) + ["paris_erp.season_pack.guard_file"]
for _ev in ("before_insert", "validate"):
    _cur = doc_events.setdefault("DocShare", {}).get(_ev)
    doc_events["DocShare"][_ev] = _as_list(_cur) + ["paris_erp.season_pack.guard_share"]
_cur = doc_events.setdefault("PARIS Settings", {}).get("validate")
doc_events["PARIS Settings"]["validate"] = _as_list(_cur) + ["paris_erp.season_pack.validate_settings"]
before_request.append("paris_erp.season_pack.before_request")
auth_hooks.append("paris_erp.season_pack.after_auth")
# D-100: supplier shortage claims (shortage_claim.py). The claim and its private files are the server's (never deleted, renamed or shared);
# who sees them is the owner's D-097 rule (SHC-VIEW / CREATE / APPROVE / SETTLE, owner only by default); D-036 at every route. A deduction is
# a debit note (Update Stock off) or a journal entry carrying the claim, checked on submit and reversed on cancel; a receipt line carrying the
# claim brings the short goods (refused while a deduction stands). Values are appended as lists so other features' hooks stay.
permission_query_conditions["PARIS Shortage Claim"] = "paris_erp.shortage_claim.q_claim"
permission_query_conditions["PARIS Shortage Claim Settlement"] = "paris_erp.shortage_claim.q_child"
has_permission["PARIS Shortage Claim"] = "paris_erp.shortage_claim.claim_permission"
permission_query_conditions["File"] = _as_list(permission_query_conditions.get("File")) + ["paris_erp.shortage_claim.q_file"]
has_permission["File"] = _as_list(has_permission.get("File")) + ["paris_erp.shortage_claim.file_permission"]
permission_query_conditions["Version"] = _as_list(permission_query_conditions.get("Version")) + ["paris_erp.shortage_claim.q_version"]
has_permission["Version"] = _as_list(has_permission.get("Version")) + ["paris_erp.shortage_claim.version_permission"]
for _ev in ("before_insert", "before_validate", "validate", "on_trash"):
    _cur = doc_events.setdefault("File", {}).get(_ev)
    doc_events["File"][_ev] = _as_list(_cur) + ["paris_erp.shortage_claim.guard_file"]
for _ev in ("before_insert", "validate"):
    _cur = doc_events.setdefault("DocShare", {}).get(_ev)
    doc_events["DocShare"][_ev] = _as_list(_cur) + ["paris_erp.shortage_claim.guard_share"]
for _dt, _fn in (("Purchase Invoice", "paris_erp.shortage_claim.on_invoice_event"), ("Journal Entry", "paris_erp.shortage_claim.on_journal_event"),
                 ("Purchase Receipt", "paris_erp.shortage_claim.on_receipt_event")):
    for _ev in ("before_validate", "before_submit", "on_submit", "before_cancel", "on_cancel"):
        _cur = doc_events.setdefault(_dt, {}).get(_ev)
        doc_events[_dt][_ev] = _as_list(_cur) + [_fn]
before_request.append("paris_erp.shortage_claim.before_request")
auth_hooks.append("paris_erp.shortage_claim.after_auth")
if "paris_erp.permission_rules.flush_asks" not in after_request:
    after_request.insert(0, "paris_erp.permission_rules.flush_asks")   # D-097: the owner's Ask alert survives the refusal
# F15 (D-083): anomalies. A branch manager sees his branch only, never an item about himself; cost items only for who sees cost (anomaly.py).
permission_query_conditions["PARIS Anomaly"] = "paris_erp.anomaly.query_conditions"
has_permission["PARIS Anomaly"] = "paris_erp.anomaly.has_permission"
permission_query_conditions["PARIS Anomaly Person"] = "paris_erp.anomaly.person_query_conditions"
has_permission["PARIS Anomaly Person"] = "paris_erp.anomaly.has_permission"
# F16 (D-083): employee advances deducted from pay (advances.py). The advance and its deductions change only through the advance actions (never deleted;
# an advance with deductions never cancelled); their Journal Entries and drawer cash move change only through the advance; scope per person (D-097),
# cashier sees nothing, branch isolation, D-036 at every route. Merge note: F10 / F24 / F26 add the same flush_asks line: keep one.
doc_events["PARIS Employee Advance"] = {"before_validate": "paris_erp.advances.before_validate", "validate": "paris_erp.advances.validate",
                                        "after_insert": "paris_erp.advances.after_insert", "on_update": "paris_erp.advances.on_update",
                                        "on_trash": "paris_erp.advances.on_trash", "before_rename": "paris_erp.advances.before_rename"}
doc_events["PARIS Advance Deduction"] = {"validate": "paris_erp.advances.validate_deduction", "on_trash": "paris_erp.advances.deduction_on_trash",
                                         "before_rename": "paris_erp.advances.deduction_before_rename"}
for _ev, _fn in (("validate", "guard_cash_move"), ("before_cancel", "cash_move_before_cancel"), ("on_submit", "cash_move_on_submit"),
                 ("on_update", "cash_move_on_update")):
    _cur = doc_events.setdefault("PARIS Cash Move", {}).get(_ev)
    doc_events["PARIS Cash Move"][_ev] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.advances." + _fn]
for _ev in ("before_cancel", "on_trash", "before_update_after_submit"):
    _cur = doc_events.setdefault("Journal Entry", {}).get(_ev)
    doc_events["Journal Entry"][_ev] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.advances.guard_ledger"]
for _ev in ("before_insert", "validate"):
    _cur = doc_events.setdefault("DocShare", {}).get(_ev)
    doc_events["DocShare"][_ev] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.advances.guard_share"]
_cur = doc_events.setdefault("PARIS Settings", {}).get("validate")
doc_events["PARIS Settings"]["validate"] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.advances.validate_settings"]
permission_query_conditions["PARIS Employee Advance"] = "paris_erp.advances.q_advance"
permission_query_conditions["PARIS Advance Deduction"] = "paris_erp.advances.q_deduction"
has_permission["PARIS Employee Advance"] = "paris_erp.advances.has_permission"
has_permission["PARIS Advance Deduction"] = "paris_erp.advances.has_permission"
before_request.append("paris_erp.advances.before_request")
auth_hooks.append("paris_erp.advances.after_auth")
page_renderer.append("paris_erp.advances.AdvancesPage")
if "paris_erp.permission_rules.flush_asks" not in after_request:
    after_request.insert(0, "paris_erp.permission_rules.flush_asks")      # D-097: the owner's alert of an [ASK_OWNER] refusal survives the refusal
# F17 (D-083): the pre-month-close checklist. A PARIS month lock (an ERPNext Accounting Period named "PARIS MCL ...") changes only through
# close_month / reopen_month (the owner, step-up): edited, disabled, renamed or deleted any other way, whoever asks, it is refused.
# Fable review B1 (c): also before ERPNext's own validate (insert, before_validate), so an overlap is answered by the PARIS guard.
from paris_erp import month_close_logic as M17  # noqa: E402

for _ev in M17.PERIOD_EVENTS:
    _cur = doc_events.setdefault("Accounting Period", {}).get(_ev)
    doc_events["Accounting Period"][_ev] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.month_close.guard_period"]
# Fable review B2 / B3: the PARIS lock on every locked doctype (ERPNext's period-closing doctypes and the POS documents), FIRST in each list:
# save / submit dated in a closed month, cancel, update after submit, re-dating and delete of a document of a closed month, whoever asks.
for _dt in M17.LOCKED_DOCTYPES:
    for _ev in M17.LOCK_EVENTS:
        _cur = doc_events.setdefault(_dt, {}).get(_ev)
        doc_events[_dt][_ev] = ["paris_erp.month_close.guard_document"] + ([_cur] if isinstance(_cur, str) else list(_cur or []))
_cur = doc_events.setdefault("PARIS Settings", {}).get("validate")
doc_events["PARIS Settings"]["validate"] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.month_close.validate_settings"]
if "paris_erp.permission_rules.flush_asks" not in after_request:
    after_request.insert(0, "paris_erp.permission_rules.flush_asks")      # D-097: the owner's alert of an [ASK_OWNER] refusal survives the refusal
# F18 (D-084): smart branch transfer suggestions (transfer_suggest.py). A suggestion is written by the server only (never edited, deleted, renamed,
# shared or given a file, Administrator included); the doctype is read by the owner and the chain-wide stock grant holders; D-036 route guard.
_TRS_DT = "PARIS Transfer Suggestion"

doc_events[_TRS_DT] = {ev: "paris_erp.transfer_suggest.guard_doc" for ev in ("before_insert", "validate", "on_trash", "before_update_after_submit", "before_rename")}
for _dt, _ev, _fn in (("DocShare", "validate", "guard_share"), ("DocShare", "before_insert", "guard_share"), ("File", "before_insert", "guard_file"),
                      ("File", "validate", "guard_file"), ("File", "on_trash", "guard_file"), ("PARIS Settings", "validate", "validate_settings"),
                      ("Stock Entry", "on_trash", "on_stock_entry_trash")):
    _cur = doc_events.setdefault(_dt, {}).get(_ev)
    doc_events[_dt][_ev] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + [f"paris_erp.transfer_suggest.{_fn}"]
# Fable review: an F18 draft can be deleted by whoever has the delete right although a line links it; the line is marked Draft Deleted
ignore_links_on_delete.append(_TRS_DT)
permission_query_conditions[_TRS_DT] = "paris_erp.transfer_suggest.query_conditions"
has_permission[_TRS_DT] = "paris_erp.transfer_suggest.has_permission"
before_request.insert(1, "paris_erp.transfer_suggest.before_request")
auth_hooks.append("paris_erp.transfer_suggest.after_auth")
scheduler_events["cron"].setdefault("30 6 * * *", []).append("paris_erp.transfer_suggest.scheduled")       # runs on the owner's weekday only
if "paris_erp.permission_rules.flush_asks" not in after_request:
    after_request.insert(0, "paris_erp.permission_rules.flush_asks")      # D-097: the owner's alert of an [ASK_OWNER] refusal survives the refusal
# F19 (D-084): dead / slow stock alert (dead_stock.py): read-only whitelisted calls and the owner's marks (PARIS Audit Log rows); its settings are
# the owner's (PARIS Settings permission level 1, fresh reason, logged before / after, his own session and step-up once designated).
_cur = doc_events.setdefault("PARIS Settings", {}).get("validate")
doc_events["PARIS Settings"]["validate"] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.dead_stock.validate_settings"]
if "paris_erp.permission_rules.flush_asks" not in after_request:
    after_request.insert(0, "paris_erp.permission_rules.flush_asks")      # D-097: the owner's alert of an [ASK_OWNER] refusal survives the refusal
# merged (paris-lab integration): entries the merged branch added inside the base definitions
scheduler_events.setdefault("cron", {}).setdefault("30 6 * * 6", []).append("paris_erp.dead_stock.scheduled_weekly")
if "paris_erp.permission_rules.flush_asks" not in after_request:
    after_request.insert(0, "paris_erp.permission_rules.flush_asks")      # D-097: the owner's alert of an [ASK_OWNER] refusal survives the refusal

# F20 (D-084): the morning owner summary, queued once a day from the owner's time on (morning_summary.py). Its PARIS WhatsApp Message row is
# marked owner_only: the owner's alone in lists, by name, through shares and on every route (Administrator too, once an owner is designated).
scheduler_events["cron"].setdefault("*/15 * * * *", []).append("paris_erp.morning_summary.scheduled")
# permission_query_conditions["PARIS WhatsApp Message"] is set with every feature's hook in the integration block at the end       # calls branch.q_whatsapp itself
# has_permission["PARIS WhatsApp Message"] is set with every feature's hook in the integration block at the end     # calls branch.has_permission itself
for _ev, _fn in (("validate", "paris_erp.morning_summary.validate_whatsapp"), ("on_trash", "paris_erp.morning_summary.on_trash_whatsapp")):
    _cur = doc_events.setdefault("PARIS WhatsApp Message", {}).get(_ev)
    doc_events["PARIS WhatsApp Message"][_ev] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + [_fn]
_cur = doc_events.setdefault("DocShare", {}).get("validate")
doc_events["DocShare"]["validate"] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.morning_summary.validate_share"]
before_request.insert(1, "paris_erp.morning_summary.before_request")
auth_hooks.append("paris_erp.morning_summary.after_auth")

# F21 (D-084): customer deposits and reservations (paris_erp.deposits, docs/features/F21.md). Shared keys are APPENDED to, never assigned
# (the same pattern as F27's online orders, so both merge; the flush_asks line is shared with F10 / F27: keep one copy at merge).
if "paris_erp.permission_rules.flush_asks" not in after_request:
    after_request.insert(0, "paris_erp.permission_rules.flush_asks")      # D-097: the owner's alert of an [ASK_OWNER] refusal survives the refusal
permission_query_conditions["PARIS Deposit"] = "paris_erp.deposits.q_deposit"
has_permission["PARIS Deposit"] = "paris_erp.deposits.deposit_permission"
permission_query_conditions["PARIS Deposit Item"] = "paris_erp.deposits.q_deposit_item"
has_permission["PARIS Deposit Item"] = "paris_erp.deposits.deposit_permission"
for _hk, _fn in ((permission_query_conditions, "paris_erp.deposits.q_version"), (has_permission, "paris_erp.deposits.version_permission")):
    _cur = _hk.get("Version")
    _hk["Version"] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + [_fn]
_cur = doc_events.setdefault("DocShare", {}).get("validate")
doc_events["DocShare"]["validate"] = ["paris_erp.deposits.guard_share"] + ([_cur] if isinstance(_cur, str) else list(_cur or []))
# a deposit's money is allocated only by its own pickup; a sale never takes a reserved piece; the deposit's entries change only through it
for _dt in ("Sales Invoice", "POS Invoice"):
    # guard_advances also after the controller's validate and at submit: an invoice that fetches its advances itself is checked too
    for _ev, _fn in (("before_validate", "paris_erp.deposits.guard_advances"), ("validate", "paris_erp.deposits.guard_advances"),
                     ("validate", "paris_erp.deposits.guard_sale"), ("before_submit", "paris_erp.deposits.guard_advances")):
        _cur = doc_events.setdefault(_dt, {}).get(_ev)
        doc_events[_dt][_ev] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + [_fn]
for _dt, _evs in (("Sales Invoice", ("before_cancel", "on_trash")), ("Journal Entry", ("before_cancel", "on_trash", "before_update_after_submit")),
                  ("Payment Entry", ("before_cancel", "on_trash", "before_update_after_submit"))):
    for _ev in _evs:
        _cur = doc_events.setdefault(_dt, {}).get(_ev)
        doc_events[_dt][_ev] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.deposits.guard_ledger"]
_cur = doc_events.setdefault("PARIS Settings", {}).get("validate")
doc_events["PARIS Settings"]["validate"] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.deposits.validate_settings"]
# D-036: Administrator skips has_permission hooks: his routes (and a non-accountant System Manager's) are refused here once an owner is designated
before_request.append("paris_erp.deposits.before_request")
auth_hooks.append("paris_erp.deposits.after_auth")
# overdue pickups: once a day (the schedule mechanism of F7), alerts in the app and reminders queued Pending
scheduler_events["cron"].setdefault("5 8 * * *", []).append("paris_erp.deposits.scheduled")
# F22 (D-085, "when needed" 11 Dec): automatic purchase order suggestions (auto_po.py). Every morning: the weekly drafts on the owner's day, the
# daily reorder-point check on the other days; drafts only (ERPNext Purchase Orders left as drafts), nothing sent to a supplier. A PARIS draft's
# approval (submit) is the owner's (D-097 APO-APPROVE) and its mark cannot be added or removed by hand. The settings are the owner's.
scheduler_events["cron"].setdefault("0 7 * * *", []).append("paris_erp.auto_po.scheduled_daily")
for _ev, _fn in (("validate", "paris_erp.auto_po.validate_purchase_order"), ("before_submit", "paris_erp.auto_po.before_submit_purchase_order")):
    _cur = doc_events.setdefault("Purchase Order", {}).get(_ev)
    doc_events["Purchase Order"][_ev] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + [_fn]
_cur = doc_events.setdefault("PARIS Settings", {}).get("validate")
doc_events["PARIS Settings"]["validate"] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.auto_po.validate_settings"]
if "paris_erp.permission_rules.flush_asks" not in after_request:
    after_request.insert(0, "paris_erp.permission_rules.flush_asks")      # D-097: the owner's alert of an [ASK_OWNER] refusal survives the refusal
# F23 (D-085): size curve per branch (size_curve.py): read-only whitelisted calls, no doctype of its own; its settings are the owner's (PARIS Settings
# permission level 1, fresh reason, logged before / after, his own session and step-up once designated). D-097: the owner's Ask alert survives the refusal.
_cur = doc_events.setdefault("PARIS Settings", {}).get("validate")
doc_events["PARIS Settings"]["validate"] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.size_curve.validate_settings"]
if "paris_erp.permission_rules.flush_asks" not in after_request:
    after_request.insert(0, "paris_erp.permission_rules.flush_asks")
# F24 (D-085): weekly gross margin (margin.py): a read-only whitelisted call, owner only by default (D-097 MARGIN-VIEW); its minimum margin is the
# owner's setting (PARIS Settings permission level 1, fresh reason, logged before / after, his own session and step-up once designated);
# Saturday 07:00 the owner's alert of the last week (no figure, WhatsApp queued Pending).
_cur = doc_events.setdefault("PARIS Settings", {}).get("validate")
doc_events["PARIS Settings"]["validate"] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.margin.validate_settings"]
scheduler_events["cron"].setdefault("0 7 * * 6", []).append("paris_erp.margin.scheduled_weekly")
if "paris_erp.permission_rules.flush_asks" not in after_request:
    after_request.insert(0, "paris_erp.permission_rules.flush_asks")      # D-097: the owner's alert of an [ASK_OWNER] refusal survives the refusal
# F25 (D-085): cash handover from a branch to the main treasury / the owner / a bank / a courier (paris_erp.cash_handover). A handover is
# read through its own rule (the parties, and the branches the D-097 HO-VIEW decision opens); nothing posts until its receiver confirms.
permission_query_conditions["PARIS Cash Handover"] = "paris_erp.cash_handover.q_handover"
has_permission["PARIS Cash Handover"] = "paris_erp.cash_handover.handover_permission"
# the Journal Entry of a confirmed handover is never cancelled, changed or deleted on its own
for _ev in ("before_cancel", "on_trash", "before_update_after_submit"):
    _cur = doc_events.setdefault("Journal Entry", {}).get(_ev)
    doc_events["Journal Entry"][_ev] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.cash_handover.guard_ledger"]
# no share of a handover (or of a Version row of one), nothing attached to it, its Version rows the owner's alone
_cur = doc_events.setdefault("DocShare", {}).get("validate")
doc_events["DocShare"]["validate"] = ["paris_erp.cash_handover.guard_share"] + ([_cur] if isinstance(_cur, str) else list(_cur or []))
for _ev in ("before_insert", "before_validate"):
    _cur = doc_events.setdefault("File", {}).get(_ev)
    doc_events["File"][_ev] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.cash_handover.guard_file"]
for _hk, _fn in ((permission_query_conditions, "paris_erp.cash_handover.q_version"), (has_permission, "paris_erp.cash_handover.version_permission")):
    _cur = _hk.get("Version")
    _hk["Version"] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + [_fn]
# the owner's handover settings are sane (who may change them: limits.HANDOVER_OWNER_FIELDS, in the controller's validate before this)
_cur = doc_events.setdefault("PARIS Settings", {}).get("validate")
doc_events["PARIS Settings"]["validate"] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.cash_handover.validate_settings"]
# every morning: the unconfirmed handovers older than the owner's hours (one owner alert, WhatsApp queued Pending, never sent here)
scheduler_events["cron"].setdefault("0 9 * * *", []).append("paris_erp.cash_handover.scheduled")
before_request.append("paris_erp.cash_handover.before_request")
auth_hooks.append("paris_erp.cash_handover.after_auth")
# D-097: the owner's alerts of requests refused with [ASK_OWNER] (permission_rules.flush_asks), written after the refusal
if "paris_erp.permission_rules.flush_asks" not in after_request:
    after_request.insert(0, "paris_erp.permission_rules.flush_asks")
# F26 (D-085): 30-day cash flow forecast (cashflow.py): a read-only whitelisted call and the phone page /paris-cashflow, owner only by default
# (D-097 CASHFLOW-VIEW); its minimum balance is the owner's setting (PARIS Settings permission level 1, fresh reason, logged before / after,
# his own session and step-up once designated). Merge note: F24 / F10 add the same flush_asks line and F35 its own page renderer: keep one of each.
_cur = doc_events.setdefault("PARIS Settings", {}).get("validate")
doc_events["PARIS Settings"]["validate"] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.cashflow.validate_settings"]
page_renderer.append("paris_erp.cashflow.CashflowPage")
if "paris_erp.permission_rules.flush_asks" not in after_request:
    after_request.insert(0, "paris_erp.permission_rules.flush_asks")      # D-097: the owner's alert of an [ASK_OWNER] refusal survives the refusal

# F27 (D-085): online orders and courier COD settlements (paris_erp.online_orders, docs/features/F27.md). Shared keys are APPENDED to, never assigned.
if "paris_erp.permission_rules.flush_asks" not in after_request:
    after_request.insert(0, "paris_erp.permission_rules.flush_asks")      # D-097: the owner's alert of an [ASK_OWNER] refusal survives the refusal
permission_query_conditions["PARIS Online Order"] = "paris_erp.online_orders.q_order"
has_permission["PARIS Online Order"] = "paris_erp.online_orders.order_permission"
permission_query_conditions["PARIS Online Order Item"] = "paris_erp.online_orders.q_order_item"
has_permission["PARIS Online Order Item"] = "paris_erp.online_orders.order_permission"
permission_query_conditions["PARIS COD Settlement"] = "paris_erp.online_orders.q_settlement"
has_permission["PARIS COD Settlement"] = "paris_erp.online_orders.settlement_permission"
permission_query_conditions["PARIS COD Settlement Line"] = "paris_erp.online_orders.q_settlement_line"
has_permission["PARIS COD Settlement Line"] = "paris_erp.online_orders.settlement_permission"
for _hk, _fn in ((permission_query_conditions, "paris_erp.online_orders.q_version"), (has_permission, "paris_erp.online_orders.version_permission")):
    _cur = _hk.get("Version")
    _hk["Version"] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + [_fn]
_cur = doc_events.setdefault("DocShare", {}).get("validate")
doc_events["DocShare"]["validate"] = ["paris_erp.online_orders.guard_share"] + ([_cur] if isinstance(_cur, str) else list(_cur or []))
# a counter sale never takes a piece an open online order reserved; the order's invoice and a settlement's journal change only through them
for _dt in ("Sales Invoice", "POS Invoice"):
    _cur = doc_events.setdefault(_dt, {}).get("validate")
    doc_events[_dt]["validate"] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.online_orders.guard_sale"]
for _dt, _evs in (("Sales Invoice", ("before_cancel", "on_trash")), ("Journal Entry", ("before_cancel", "on_trash", "before_update_after_submit"))):
    for _ev in _evs:
        _cur = doc_events.setdefault(_dt, {}).get(_ev)
        doc_events[_dt][_ev] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.online_orders.guard_ledger"]
_cur = doc_events.setdefault("PARIS Settings", {}).get("validate")
doc_events["PARIS Settings"]["validate"] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.online_orders.validate_settings"]
# D-036: Administrator skips has_permission hooks: his routes (and a non-accountant System Manager's) are refused here once an owner is designated
before_request.append("paris_erp.online_orders.before_request")
auth_hooks.append("paris_erp.online_orders.after_auth")
# F28 (D-085): seasonal customer campaigns, prepared and approved by the owner, messages QUEUED only (campaigns.py). Campaigns, their customers, their
# code uses and their messages: the owner's (a branch viewer the owner allows sees his branches' customers); never shared, exported or re-pointed; an
# opted-out customer never gets a queued message.
permission_query_conditions["PARIS Campaign"] = "paris_erp.campaigns.q_campaign"
permission_query_conditions["PARIS Campaign Recipient"] = "paris_erp.campaigns.q_recipient"
permission_query_conditions["PARIS Campaign Redemption"] = "paris_erp.campaigns.q_redemption"
for _dt in ("PARIS Campaign", "PARIS Campaign Recipient", "PARIS Campaign Redemption"):
    has_permission[_dt] = "paris_erp.campaigns.has_permission"
_cur = permission_query_conditions.get("PARIS WhatsApp Message")
permission_query_conditions["PARIS WhatsApp Message"] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.campaigns.q_whatsapp"]
# has_permission["PARIS WhatsApp Message"] is set with every feature's hook in the integration block at the end
for _ev in ("before_insert", "validate", "on_trash", "before_rename"):
    _cur = doc_events.setdefault("PARIS WhatsApp Message", {}).get(_ev)
    doc_events["PARIS WhatsApp Message"][_ev] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.campaigns.guard_whatsapp"]
for _dt, _ev, _fn in (("Customer", "validate", "paris_erp.campaigns.validate_customer"), ("Customer", "on_update", "paris_erp.campaigns.on_update_customer"),
                      ("DocShare", "before_insert", "paris_erp.campaigns.guard_share"), ("DocShare", "validate", "paris_erp.campaigns.guard_share"),
                      ("Version", "before_insert", "paris_erp.campaigns.guard_version")):
    _cur = doc_events.setdefault(_dt, {}).get(_ev)
    doc_events[_dt][_ev] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + [_fn]
before_request.append("paris_erp.campaigns.before_request")       # D-036: Administrator skips has_permission hooks
auth_hooks.append("paris_erp.campaigns.after_auth")               # the same for an API key / token request, once authenticated
if "paris_erp.permission_rules.flush_asks" not in after_request:
    after_request.insert(0, "paris_erp.permission_rules.flush_asks")      # D-097: the owner's alert of an [ASK_OWNER] refusal survives the refusal
# merged (paris-lab integration): entries the merged branch added inside the base definitions
permission_query_conditions.setdefault("PARIS WhatsApp Message", []).append("paris_erp.branch.q_whatsapp")
# F29 (D-086): the owner approvals inbox (paris_erp.approvals): every morning one reminder of the requests waiting longer than the owner's hours
# (a desk alert and one WhatsApp message QUEUED Pending, never sent here); the owner's reminder setting is sane
scheduler_events["cron"].setdefault("0 9 * * *", []).append("paris_erp.approvals.scheduled")
_cur = doc_events.setdefault("PARIS Settings", {}).get("validate")
doc_events["PARIS Settings"]["validate"] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.approvals.validate_settings"]
# D-097: the owner's alerts of requests refused with [ASK_OWNER] (permission_rules.flush_asks), written after the refusal
if "paris_erp.permission_rules.flush_asks" not in after_request:
    after_request.insert(0, "paris_erp.permission_rules.flush_asks")
# F30 (D-086): supplier scorecard (supplier_score.py): a read-only whitelisted call, no doctype of its own; its settings are the owner's (PARIS Settings
# permission level 1, fresh reason, logged before / after, his own session and step-up once designated). D-097: the owner's Ask alert survives the refusal.
_cur = doc_events.setdefault("PARIS Settings", {}).get("validate")
doc_events["PARIS Settings"]["validate"] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.supplier_score.validate_settings"]
if "paris_erp.permission_rules.flush_asks" not in after_request:
    after_request.insert(0, "paris_erp.permission_rules.flush_asks")

# F31 (D-086): damaged / defective goods (paris_erp.damaged, docs/features/F31.md). A lot and its setting are read through these hooks only
# (Administrator skips has_permission hooks: damaged.before_request / after_auth guard his routes, D-036).
permission_query_conditions["PARIS Damaged Lot"] = "paris_erp.damaged.q_lot"
has_permission["PARIS Damaged Lot"] = "paris_erp.damaged.lot_permission"
permission_query_conditions["PARIS Damaged Warehouse"] = "paris_erp.damaged.q_mapping"
has_permission["PARIS Damaged Warehouse"] = "paris_erp.damaged.mapping_permission"
permission_query_conditions["PARIS Damaged Loss Account"] = "paris_erp.damaged.q_loss"
has_permission["PARIS Damaged Loss Account"] = "paris_erp.damaged.loss_permission"
# review fix 3: the shared keys (File, Version, PARIS Settings validate) are APPENDED to, never assigned: a merge with F9 / F11 / DVG keeps
# every feature's guard (Frappe ANDs the query conditions of a list and refuses when any has_permission hook of a list refuses).
# a lot's photo: the branch rule of branch.q_file AND the lot's own reader; never deleted, shared, moved or made public
for _hk, _fn in ((permission_query_conditions, "paris_erp.damaged.q_file"), (has_permission, "paris_erp.damaged.file_permission")):
    _cur = _hk.get("File")
    _hk["File"] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + [_fn]
for _ev in ("before_insert", "before_validate", "on_trash"):
    _cur = doc_events.setdefault("File", {}).get(_ev)
    doc_events["File"][_ev] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.damaged.guard_file"]
_cur = doc_events.setdefault("DocShare", {}).get("validate")
doc_events["DocShare"]["validate"] = ["paris_erp.damaged.guard_share"] + ([_cur] if isinstance(_cur, str) else list(_cur or []))
# the lot keeps no Version rows (track_changes 0); any Version row of it is the owner's alone
for _hk, _fn in ((permission_query_conditions, "paris_erp.damaged.q_version"), (has_permission, "paris_erp.damaged.version_permission")):
    _cur = _hk.get("Version")
    _hk["Version"] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + [_fn]
# the transfer and the write-off of a lot are never cancelled, changed or deleted on their own
for _ev in ("before_cancel", "on_trash", "before_update_after_submit"):
    _cur = doc_events["Stock Entry"].get(_ev)
    doc_events["Stock Entry"][_ev] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.damaged.guard_ledger"]
# a damaged warehouse is never sellable: no POS Profile takes it, no POS sale takes a piece out of it (the guard runs first);
# a normal Sales Invoice takes a piece out only for a lot the owner decided "sell as defective", naming the lot, within its quantity
# (before_validate: answered before the controller's own validation; validate and before_submit again (review fix 5): a warehouse set by the
# controller after before_validate, or changed before submit, is seen; before_cancel: a cancel that would take stock out of it)
_cur = doc_events.setdefault("POS Profile", {}).get("before_validate")
doc_events["POS Profile"]["before_validate"] = ["paris_erp.damaged.guard_pos_profile"] + ([_cur] if isinstance(_cur, str) else list(_cur or []))
for _dt in ("Sales Invoice", "POS Invoice"):
    for _ev in ("before_validate", "validate", "before_submit"):
        _cur = doc_events.setdefault(_dt, {}).get(_ev)
        doc_events[_dt][_ev] = ["paris_erp.damaged.guard_sale"] + ([_cur] if isinstance(_cur, str) else list(_cur or []))
_cur = doc_events["Sales Invoice"].get("before_cancel")
doc_events["Sales Invoice"]["before_cancel"] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.damaged.guard_sale"]
# review fix 1: no other stock document takes goods out of a damaged warehouse (the write-off of a lot is the one sanctioned Stock Entry);
# a cancel that would take goods out (a receipt into it) is refused too. Appended after the ledger guard (DMG_LEDGER answers first).
for _dt in ("Stock Entry", "Stock Reconciliation", "Delivery Note", "Purchase Receipt", "Purchase Invoice"):
    for _ev in ("before_validate", "validate", "before_submit", "before_cancel"):
        _cur = doc_events.setdefault(_dt, {}).get(_ev)
        doc_events[_dt][_ev] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.damaged.guard_stock_source"]
_cur = doc_events.setdefault("PARIS Settings", {}).get("validate")      # the loss account is an Expense ledger of a loss type
doc_events["PARIS Settings"]["validate"] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.damaged.validate_settings"]
before_request.append("paris_erp.damaged.before_request")
auth_hooks.append("paris_erp.damaged.after_auth")
# D-097: the owner's alerts of requests refused with [ASK_OWNER] (permission_rules.flush_asks), written after the refusal
if "paris_erp.permission_rules.flush_asks" not in after_request:
    after_request.insert(0, "paris_erp.permission_rules.flush_asks")
# merged (paris-lab integration): entries the merged branch added inside the base definitions
permission_query_conditions.setdefault("File", []).append("paris_erp.branch.q_file")

# F32 (D-086, D-097, D-036): staff attendance from the phone (paris_erp.attendance, docs/features/F32.md). Records, branch settings and month
# approvals are written by the attendance actions only and read through these hooks (Administrator skips has_permission hooks:
# attendance.before_request / after_auth guard his routes, D-036). Shared keys are APPENDED to.
for _dt in ("PARIS Attendance", "PARIS Attendance Branch", "PARIS Attendance Close"):
    doc_events.setdefault(_dt, {}).update({"validate": "paris_erp.attendance.validate_doc", "on_trash": "paris_erp.attendance.on_trash_doc",
                                           "before_rename": "paris_erp.attendance.before_rename_doc"})
    permission_query_conditions[_dt] = "paris_erp.attendance." + {"PARIS Attendance": "q_attendance", "PARIS Attendance Branch": "q_branch"}.get(_dt, "q_close")
    has_permission[_dt] = "paris_erp.attendance.doc_permission"
_cur = doc_events.setdefault("DocShare", {}).get("validate")
doc_events["DocShare"]["validate"] = ["paris_erp.attendance.guard_share"] + ([_cur] if isinstance(_cur, str) else list(_cur or []))
for _hk, _fn in ((permission_query_conditions, "paris_erp.attendance.q_version"), (has_permission, "paris_erp.attendance.version_permission")):
    _cur = _hk.get("Version")
    _hk["Version"] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + [_fn]
# the attendance branch and the login of an employee change on every route only with ATT-STAFF-SETUP, within the branch
_cur = doc_events.setdefault("Employee", {}).get("validate")
doc_events["Employee"]["validate"] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.attendance.validate_employee"]
before_request.append("paris_erp.attendance.before_request")
auth_hooks.append("paris_erp.attendance.after_auth")
# D-097: the owner's alerts of requests refused with [ASK_OWNER] (permission_rules.flush_asks), written after the refusal
if "paris_erp.permission_rules.flush_asks" not in after_request:
    after_request.insert(0, "paris_erp.permission_rules.flush_asks")
# F33 (D-086): monthly branch ranking (branch_rank.py): a read-only whitelisted call (D-097 RANK-VIEW-ALL owner only by default, RANK-VIEW-OWN
# a branch manager's own card, MARGIN-VIEW for the margin; branch isolation and D-036 fixed); the 1st of each month 08:00 the owner's alert
# (no figure, WhatsApp queued Pending).
scheduler_events["cron"].setdefault("0 8 1 * *", []).append("paris_erp.branch_rank.scheduled_monthly")
if "paris_erp.permission_rules.flush_asks" not in after_request:
    after_request.insert(0, "paris_erp.permission_rules.flush_asks")      # D-097: the owner's alert of an [ASK_OWNER] refusal survives the refusal
# F34 (D-086): fixed obligations reminders (obligations.py). Owner only by default (D-097 actions OBL-*); an obligation changes only through its
# actions once done (never deleted); "paid" only links an existing submitted payment (one document, one obligation); its private documents and the
# owner's reminder messages are the owner's (query + document rules, never shared, never deleted, no Version rows); D-036 at every route; reminders
# every morning (desk + WhatsApp QUEUED Pending to the owner). Merge note: F10 / F16 / F24 / F26 add the same flush_asks line: keep one.


def _f34_add(target, key, fn):
    cur = target.get(key)
    target[key] = ([cur] if isinstance(cur, str) else list(cur or [])) + [fn]


doc_events["PARIS Obligation"] = {"before_insert": "paris_erp.obligations.before_insert", "validate": "paris_erp.obligations.validate",
                                  "after_insert": "paris_erp.obligations.after_insert", "on_update": "paris_erp.obligations.on_update",
                                  "on_trash": "paris_erp.obligations.on_trash", "before_rename": "paris_erp.obligations.before_rename"}
for _ev in ("before_insert", "before_validate", "validate", "on_trash"):
    _f34_add(doc_events.setdefault("File", {}), _ev, "paris_erp.obligations.guard_file")
_f34_add(doc_events["File"], "after_insert", "paris_erp.obligations.file_after_insert")
for _ev in ("before_insert", "validate", "on_trash"):
    _f34_add(doc_events.setdefault("PARIS WhatsApp Message", {}), _ev, "paris_erp.obligations.guard_whatsapp")
for _ev in ("before_insert", "validate"):
    _f34_add(doc_events.setdefault("DocShare", {}), _ev, "paris_erp.obligations.guard_share")
for _dt in ("Payment Entry", "Journal Entry"):
    _f34_add(doc_events.setdefault(_dt, {}), "on_cancel", "paris_erp.obligations.on_payment_cancel")
_f34_add(doc_events.setdefault("PARIS Settings", {}), "validate", "paris_erp.obligations.validate_settings")
permission_query_conditions["PARIS Obligation"] = "paris_erp.obligations.q_obligation"
has_permission["PARIS Obligation"] = "paris_erp.obligations.has_permission"
_f34_add(permission_query_conditions, "PARIS WhatsApp Message", "paris_erp.obligations.q_whatsapp")
_f34_add(has_permission, "PARIS WhatsApp Message", "paris_erp.obligations.whatsapp_permission")      # Frappe 16 runs every hook; the first False refuses
_f34_add(permission_query_conditions, "File", "paris_erp.obligations.q_file")
_f34_add(has_permission, "File", "paris_erp.obligations.file_permission")
before_request.append("paris_erp.obligations.before_request")
auth_hooks.append("paris_erp.obligations.after_auth")
page_renderer.append("paris_erp.obligations.ObligationsPage")
scheduler_events["cron"].setdefault("30 7 * * *", []).append("paris_erp.obligations.scheduled")
if "paris_erp.permission_rules.flush_asks" not in after_request:
    after_request.insert(0, "paris_erp.permission_rules.flush_asks")      # D-097: the owner's alert of an [ASK_OWNER] refusal survives the refusal
# merged (paris-lab integration): entries the merged branch added inside the base definitions
has_permission.setdefault("PARIS WhatsApp Message", []).append("paris_erp.branch.has_permission")
# merged (paris-lab integration): entries the merged branch added inside the base definitions
# F36 (D-089) simple screens per role (paris_erp.role_screens): what a staff screen does not show is refused on the server too, by every
# route: documents and lists of every doctype ("*" hooks: they only narrow, a doctype outside ERPNext's business modules is left to its own
# rules), desk URLs / REST / /api/method / reports / pages / workspaces at the request (appended LAST, so that the older, more specific
# refusals answer first), the same after authentication for API key / token requests, global search and the workspace sidebar.
has_permission["*"] = "paris_erp.role_screens.has_permission"
permission_query_conditions["*"] = "paris_erp.role_screens.query_conditions"
before_request.append("paris_erp.role_screens.before_request")
auth_hooks.append("paris_erp.role_screens.after_auth")
override_whitelisted_methods["frappe.utils.global_search.search"] = "paris_erp.role_screens.global_search"
override_whitelisted_methods["frappe.desk.desktop.get_workspace_sidebar_items"] = "paris_erp.role_screens.workspace_sidebar"
# STAFF SCREENS (24 Dec): an ERPNext workspace without the number cards and charts a person is refused (blind count, D-036); every guard of
# the original still runs first (overrides._guarded_original), and a simple screen is still refused every workspace (request_rule)
override_whitelisted_methods["frappe.desk.desktop.get_desktop_page"] = "paris_erp.role_screens.desktop_page"
boot_session = "paris_erp.role_screens.boot_session"
# STAFF SCREENS (24 Dec): the desk settings are set by Frappe after boot_session; a simple screen gets no search / notifications tab there
extend_bootinfo = ["paris_erp.role_screens.extend_bootinfo"]
app_include_js.append("/paris-role-screens.js")          # served by paris_erp.role_screens.ScriptPage (no /assets build needed)
page_renderer.append("paris_erp.role_screens.ScriptPage")

# F4 (D-079, D-075): the monthly stocktake per branch (paris_erp.stocktake, docs/features/F4.md). Its documents are read through these hooks only
# (Administrator skips has_permission hooks: stocktake.before_request / after_auth guard his routes, D-036). Shared keys are APPENDED to.
permission_query_conditions["PARIS Stocktake"] = "paris_erp.stocktake.q_stocktake"
has_permission["PARIS Stocktake"] = "paris_erp.stocktake.stocktake_permission"
permission_query_conditions["PARIS Stocktake Count"] = "paris_erp.stocktake.q_count"
has_permission["PARIS Stocktake Count"] = "paris_erp.stocktake.count_permission"
permission_query_conditions["PARIS Stocktake Line"] = "paris_erp.stocktake.q_line"
has_permission["PARIS Stocktake Line"] = "paris_erp.stocktake.line_permission"
_cur = doc_events.setdefault("DocShare", {}).get("validate")
doc_events["DocShare"]["validate"] = ["paris_erp.stocktake.guard_share"] + ([_cur] if isinstance(_cur, str) else list(_cur or []))
# the stocktake keeps no Version rows (track_changes 0); any Version row of it is the owner's alone
for _hk, _fn in ((permission_query_conditions, "paris_erp.stocktake.q_version"), (has_permission, "paris_erp.stocktake.version_permission")):
    _cur = _hk.get("Version")
    _hk["Version"] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + [_fn]
# the issue and the receipt of a stocktake are never cancelled, changed or deleted on their own
for _ev in ("before_cancel", "on_trash", "before_update_after_submit"):
    _cur = doc_events["Stock Entry"].get(_ev)
    doc_events["Stock Entry"][_ev] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.stocktake.guard_ledger"]
_cur = doc_events.setdefault("PARIS Settings", {}).get("validate")      # the small-difference limits are the owner's
doc_events["PARIS Settings"]["validate"] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.stocktake.validate_settings"]
before_request.append("paris_erp.stocktake.before_request")
auth_hooks.append("paris_erp.stocktake.after_auth")
# D-097: the owner's alerts of requests refused with [ASK_OWNER] (permission_rules.flush_asks), written after the refusal
if "paris_erp.permission_rules.flush_asks" not in after_request:
    after_request.insert(0, "paris_erp.permission_rules.flush_asks")

# F5 (D-080, D-091, D-097): salesperson per cashier line, monthly targets, commissions (paris_erp.sales_team, docs/features/F5.md). Rules and
# targets are read through these hooks only (Administrator skips has_permission hooks: sales_team.before_request / after_auth guard his
# routes, D-036). Shared keys are APPENDED to.
for _dt in ("PARIS Commission Rule", "PARIS Sales Target"):
    permission_query_conditions[_dt] = "paris_erp.sales_team." + ("q_rule" if _dt == "PARIS Commission Rule" else "q_target")
    has_permission[_dt] = "paris_erp.sales_team.doc_permission"
_cur = doc_events.setdefault("DocShare", {}).get("validate")
doc_events["DocShare"]["validate"] = ["paris_erp.sales_team.guard_share"] + ([_cur] if isinstance(_cur, str) else list(_cur or []))
# rules and targets keep no Version rows (track_changes 0); any Version row of them is the owner's alone
for _hk, _fn in ((permission_query_conditions, "paris_erp.sales_team.q_version"), (has_permission, "paris_erp.sales_team.version_permission")):
    _cur = _hk.get("Version")
    _hk["Version"] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + [_fn]
# the branch and the login of a salesperson are changed by the owner or whom he allows (SALES-TEAM-SETUP), on every route
_cur = doc_events.setdefault("Sales Person", {}).get("validate")
doc_events["Sales Person"]["validate"] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.sales_team.validate_sales_person"]
before_request.append("paris_erp.sales_team.before_request")
auth_hooks.append("paris_erp.sales_team.after_auth")
# D-097: the owner's alerts of requests refused with [ASK_OWNER] (permission_rules.flush_asks), written after the refusal
if "paris_erp.permission_rules.flush_asks" not in after_request:
    after_request.insert(0, "paris_erp.permission_rules.flush_asks")

# D-097 (Michael, 11 Dec): every permission is the owner's per-person choice (permission_rules); the owner's alert of an [ASK_OWNER] refusal survives it
if "paris_erp.permission_rules.flush_asks" not in after_request:
    after_request.insert(0, "paris_erp.permission_rules.flush_asks")

# F9 / D-083: bank / InstaPay / wallet statement reconciliation. The statements for the owner, the accountants and (by the owner's rule) a branch
# manager for his own branch's cash account; their files only for who may view the statement (list, permission, every route; Administrator too)
permission_query_conditions["PARIS Bank Statement"] = "paris_erp.bank_rec.q_statement"
has_permission["PARIS Bank Statement"] = "paris_erp.bank_rec.statement_permission"
# permission_query_conditions["File"] is set with every feature's hook in the integration block at the end          # wraps paris_erp.branch.q_file (review 2, Q04)
# has_permission["File"] is set with every feature's hook in the integration block at the end
before_request.append("paris_erp.bank_rec.before_request")
auth_hooks.append("paris_erp.bank_rec.after_auth")
# F9 review of 11 Dec: the statement lines by list (B3), the Version rows of the F9 records (B2; Administrator: the route guard), and the
# record of the vouchers a reviewed statement reconciled (B1: the owner reads it; the server writes it)
permission_query_conditions["PARIS Bank Statement Line"] = "paris_erp.bank_rec.q_line"
# permission_query_conditions["Version"] is set with every feature's hook in the integration block at the end
# has_permission["Version"] is set with every feature's hook in the integration block at the end
permission_query_conditions["PARIS Bank Voucher Claim"] = "paris_erp.bank_rec.q_claim"
has_permission["PARIS Bank Voucher Claim"] = "paris_erp.bank_rec.claim_permission"
_file_ev = doc_events.setdefault("File", {})
for _ev in ("before_validate", "on_trash"):          # before_validate: ahead of File.validate, which moves a file whose privacy changed
    _cur = _file_ev.get(_ev)
    _file_ev[_ev] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.bank_rec.guard_file"]
# a DocShare opens a document even when its has_permission hook refuses (proven by f9_runtime_attacks): no share of a statement or its file
_share_ev = doc_events.setdefault("DocShare", {})
_cur = _share_ev.get("validate")
_share_ev["validate"] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.bank_rec.guard_share"]
# merged (paris-lab integration): entries the merged branch added inside the base definitions
permission_query_conditions["PARIS Import Run"] = "paris_erp.data_import.query_conditions"
permission_query_conditions["PARIS Import Preset"] = "paris_erp.data_import.query_conditions"
has_permission["PARIS Import Run"] = "paris_erp.data_import.has_permission"
has_permission["PARIS Import Preset"] = "paris_erp.data_import.has_permission"

# F37 (D-091, D-097): POS discounts (paris_erp.discounts, docs/features/F37.md). Approvals and PINs are read through these hooks only and written by
# the discount actions only; the reasons list is the owner's. Administrator skips has_permission hooks: discounts.before_request / after_auth guard
# his routes (D-036). Shared keys are APPENDED to (F5 / F10 add theirs the same way).
permission_query_conditions["PARIS Discount Approval"] = "paris_erp.discounts.q_approval"
has_permission["PARIS Discount Approval"] = "paris_erp.discounts.approval_permission"
permission_query_conditions["PARIS Approval PIN"] = "paris_erp.discounts.q_pin"
has_permission["PARIS Approval PIN"] = "paris_erp.discounts.pin_permission"
_cur = doc_events.setdefault("DocShare", {}).get("validate")
doc_events["DocShare"]["validate"] = ["paris_erp.discounts.guard_share"] + ([_cur] if isinstance(_cur, str) else list(_cur or []))
for _hk, _fn in ((permission_query_conditions, "paris_erp.discounts.q_version"), (has_permission, "paris_erp.discounts.version_permission")):
    _cur = _hk.get("Version")
    _hk["Version"] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + [_fn]
before_request.append("paris_erp.discounts.before_request")
auth_hooks.append("paris_erp.discounts.after_auth")
# D-097: the owner's alerts of requests refused with [ASK_OWNER] (permission_rules.flush_asks), written after the refusal
if "paris_erp.permission_rules.flush_asks" not in after_request:
    after_request.insert(0, "paris_erp.permission_rules.flush_asks")
# merged (paris-lab integration): entries the merged branch added inside the base definitions
doctype_js["Sales Invoice"] = "public/js/sales_invoice_discount.js"
_cur = doc_events.setdefault("Sales Invoice", {}).get("before_submit")
doc_events["Sales Invoice"]["before_submit"] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.discounts.desk_before_submit"]
# merged (paris-lab integration): entries the merged branch added inside the base definitions
_cur = doc_events.setdefault("Sales Invoice", {}).get("before_submit")
doc_events["Sales Invoice"]["before_submit"] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.replica.guard_sale"]
_cur = doc_events.setdefault("POS Invoice", {}).get("before_submit")
doc_events["POS Invoice"]["before_submit"] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.replica.guard_sale"]
scheduler_events.setdefault("cron", {}).setdefault("*/15 * * * *", []).append("paris_erp.backup.scheduled")
scheduler_events.setdefault("cron", {}).setdefault("* * * * *", []).append("paris_erp.binlog.every_minute")
scheduler_events.setdefault("cron", {}).setdefault("* * * * *", []).append("paris_erp.filesync.every_minute")
scheduler_events.setdefault("cron", {}).setdefault("* * * * *", []).append("paris_erp.replica.every_minute")
scheduler_events.setdefault("cron", {}).setdefault("* * * * *", []).append("paris_erp.alert_mail.every_minute")
permission_query_conditions["PARIS Backup Settings"] = "paris_erp.backup.query_conditions"
permission_query_conditions["PARIS Backup Run"] = "paris_erp.backup.query_conditions"
permission_query_conditions["PARIS Binlog Segment"] = "paris_erp.backup.query_conditions"
permission_query_conditions["PARIS File Segment"] = "paris_erp.backup.query_conditions"
permission_query_conditions["PARIS Protection Gap"] = "paris_erp.backup.query_conditions"
permission_query_conditions["PARIS Alert Heartbeat"] = "paris_erp.backup.query_conditions"
has_permission["PARIS Backup Settings"] = "paris_erp.backup.has_permission"
has_permission["PARIS Backup Run"] = "paris_erp.backup.has_permission"
has_permission["PARIS Binlog Segment"] = "paris_erp.backup.has_permission"
has_permission["PARIS File Segment"] = "paris_erp.backup.has_permission"
has_permission["PARIS Protection Gap"] = "paris_erp.backup.has_permission"
has_permission["PARIS Alert Heartbeat"] = "paris_erp.backup.has_permission"

# ---- paris-lab integration (merge of all feature branches, 16 Dec 2026) -----------------------------------------------------------
# Several features guard the same shared doctypes (File, Version, PARIS WhatsApp Message). Each branch assigned its own hook, so after the
# merge the LAST assignment would win and silently drop the other features' guards (a data leak). Frappe 16.60 runs EVERY hook of a list:
# has_permission refuses at the first False (True = no objection), permission query conditions are ANDed. Every hook below was checked at the
# merge to answer an explicit True / False for documents that are not its own, so the full lists keep every feature's guard.
has_permission["File"] = [
    "paris_erp.statements.file_permission",
    "paris_erp.expenses.file_permission",
    "paris_erp.season_pack.file_permission",
    "paris_erp.shortage_claim.file_permission",
    "paris_erp.damaged.file_permission",
    "paris_erp.obligations.file_permission",
    "paris_erp.bank_rec.file_permission",
]
has_permission["PARIS WhatsApp Message"] = [
    "paris_erp.branch.has_permission",
    "paris_erp.statements.whatsapp_permission",
    "paris_erp.morning_summary.has_permission_whatsapp",
    "paris_erp.campaigns.whatsapp_permission",
    "paris_erp.obligations.whatsapp_permission",
]
has_permission["Version"] = [
    "paris_erp.expenses.version_permission",
    "paris_erp.season_pack.version_permission",
    "paris_erp.shortage_claim.version_permission",
    "paris_erp.deposits.version_permission",
    "paris_erp.cash_handover.version_permission",
    "paris_erp.online_orders.version_permission",
    "paris_erp.damaged.version_permission",
    "paris_erp.attendance.version_permission",
    "paris_erp.stocktake.version_permission",
    "paris_erp.sales_team.version_permission",
    "paris_erp.bank_rec.version_permission",
    "paris_erp.discounts.version_permission",
]
permission_query_conditions["File"] = [
    "paris_erp.branch.q_file",
    "paris_erp.statements.q_file",
    "paris_erp.expenses.q_file",
    "paris_erp.season_pack.q_file",
    "paris_erp.shortage_claim.q_file",
    "paris_erp.damaged.q_file",
    "paris_erp.obligations.q_file",
    "paris_erp.bank_rec.q_file",
]
permission_query_conditions["PARIS WhatsApp Message"] = [
    "paris_erp.branch.q_whatsapp",
    "paris_erp.statements.q_whatsapp",
    "paris_erp.morning_summary.q_whatsapp",
    "paris_erp.campaigns.q_whatsapp",
    "paris_erp.obligations.q_whatsapp",
]
permission_query_conditions["Version"] = [
    "paris_erp.expenses.q_version",
    "paris_erp.season_pack.q_version",
    "paris_erp.shortage_claim.q_version",
    "paris_erp.deposits.q_version",
    "paris_erp.cash_handover.q_version",
    "paris_erp.online_orders.q_version",
    "paris_erp.damaged.q_version",
    "paris_erp.attendance.q_version",
    "paris_erp.stocktake.q_version",
    "paris_erp.sales_team.q_version",
    "paris_erp.bank_rec.q_version",
    "paris_erp.discounts.q_version",
]
# F36 (D-089): the simple-screen refusal runs LAST in before_request (after every feature's own request guard), as on its branch.
if "paris_erp.role_screens.before_request" in before_request:
    before_request.remove("paris_erp.role_screens.before_request")
    before_request.append("paris_erp.role_screens.before_request")
# merged (paris-lab integration): entries the merged branch added inside the base definitions
override_doctype_class['Customize Form'] = 'paris_erp.overrides.PARISCustomizeForm'
# FDEL-FIX (D-124, Michael 18 Dec 2026, A + C; docs/reviews/FDEL_FIX_D124.md). A: the File controller runs every PARIS File guard BEFORE Frappe's
# File.on_trash queues the disk delete (paris_erp.file_guard.PARISFile); the doc_events File guards above stay and run again after it. Company and
# Customize Form keep their overrides. C: the daily check of File rows whose bytes are missing on the live site (audit row + queued owner alert).
override_doctype_class["File"] = "paris_erp.file_guard.PARISFile"
scheduler_events["cron"].setdefault("20 6 * * *", []).append("paris_erp.file_guard.scheduled")
page_renderer.append("paris_erp.ask.AskPage")                                  # PAI-1 (D-123): "اسأل باريس" /ask
page_renderer.append("paris_erp.stocktake_page.StocktakePage")                  # STK-PHONE (Michael 19 Dec): the phone counting screen /stocktake
# PAI-2 (D-126): "اسأل باريس" with the free Gemini API, /ask-ai; the owner alone switches it on (PARIS Settings ask_ai_enabled), logged.
page_renderer.append("paris_erp.ask_ai.AskAiPage")
_cur = doc_events.setdefault("PARIS Settings", {}).get("validate")
doc_events["PARIS Settings"]["validate"] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.ask_ai.validate_settings"]
_cur = doc_events["PARIS Settings"].get("on_update")
doc_events["PARIS Settings"]["on_update"] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.ask_ai.on_update_settings"]
# SHIFT-1 (D-132, Michael 20 Dec 2026, option A): every POS Opening Entry a cashier / branch user makes passes the same narrow PARIS checks
# (shift_open.check_opening), through paris_erp.api.pos.open_shift or any other route (guard_opening), and is logged (log_opening).
# Owner / accountants / Administrator unchanged.
for _ev, _fn in (("before_insert", "guard_opening"), ("before_submit", "guard_opening"), ("on_submit", "log_opening")):
    _cur = doc_events.setdefault("POS Opening Entry", {}).get(_ev)
    doc_events["POS Opening Entry"][_ev] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.shift_open." + _fn]
# MENU (Michael 24 Dec 2026, look 2 "شريط ثابت"): one menu registry (paris_erp.menu_logic) for the owner home, the staff screens and the bar;
# the fixed bar and «رجوع» on every desk screen (one small fixed element, no ERPNext file changed) and the doors page /paris-menu.
# The menu lists only what a person may already open: it gives no access and changes no permission (paris_erp.menu).
app_include_js.append("/paris-nav.js")                  # served by paris_erp.menu.NavScriptPage (no /assets build needed)
page_renderer.append("paris_erp.menu.MenuPage")
page_renderer.append("paris_erp.menu.NavScriptPage")

# TEAM-1 «فريقك» (owner 23 Dec 2026; paris_erp.team): the cards, their history and runs are written by the team only and are the owner's alone to
# read ("PARIS Team Card", "PARIS Team Card Event", "PARIS Team Run"; Administrator refused at every route once an owner is designated, D-036);
# the master switch is off by default, the */15 job then does nothing; the morning round runs at the owner's time (10:00).
for _team_dt in ("PARIS Team Card", "PARIS Team Card Event", "PARIS Team Run"):
    permission_query_conditions[_team_dt] = "paris_erp.team.team_query"
    has_permission[_team_dt] = "paris_erp.team.team_permission"
before_request.insert(before_request.index("paris_erp.role_screens.before_request") if "paris_erp.role_screens.before_request" in before_request
                      else len(before_request), "paris_erp.team.before_request")      # before the simple screens' check, which stays last (f36)
auth_hooks.append("paris_erp.team.after_auth")
scheduler_events["cron"].setdefault("*/15 * * * *", []).append("paris_erp.team.scheduled")
_cur = doc_events.setdefault("PARIS Settings", {}).get("validate")
doc_events["PARIS Settings"]["validate"] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.team.validate_settings"]
