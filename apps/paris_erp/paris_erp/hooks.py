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
        "validate": "paris_erp.credit_guard.validate_customer",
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
                          "paris_erp.returns.before_submit"],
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
        "validate": ["paris_erp.roles.validate_pos_profile",       # D-026 #5: a cashier is never an accountant
                     "paris_erp.limits.validate_pos_profile"],     # D-027 B: limit changes need a reason and are logged
        "on_update": ["paris_erp.branch.on_pos_profile_change", "paris_erp.limits.on_update_pos_profile"],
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
before_request = ["paris_erp.blind.before_request", "paris_erp.integrity.request_tick", "paris_erp.emergency.request_tick"]      # D-066: restore / expiry and out-of-band check at every request      # review D RD-1: the integrity check, queued at most every five minutes
before_job = ["paris_erp.capture_tools.neutralise"]           # D-057 NF-1: Frappe's recorder never keeps a job either
# ARCH-1: before_request runs before authentication (the user is still Guest for an API key / token / OAuth request): the same checks again after it
auth_hooks = ["paris_erp.blind.after_auth"]
# D-027 B: the owner's daily exceptions digest, written just after midnight for the day that ended (in-app only).
# D-041 WP1: the audit seals every five minutes (rows a request did not seal), and at 00:10 the full sweep, the chain check of the day that
# ended and its head for off-box storage, before the 00:15 digest.
scheduler_events = {"cron": {"15 0 * * *": ["paris_erp.exceptions_report.scheduled_digest"],
                             "*/5 * * * *": ["paris_erp.audit_chain.seal_pending", "paris_erp.capture_tools.scheduled", "paris_erp.integrity.scheduled", "paris_erp.emergency.scheduled"],
                             "10 0 * * *": ["paris_erp.audit_chain.nightly_sweep"],
                             "5 0 * * *": ["paris_erp.branch.expire_authorities"]}}       # D-058: branch authorities expire by themselves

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
# Stock documents by warehouse (review 2, P01 / Q01 / Q03): a branch user sees only his branches' stock.
permission_query_conditions.update({
    "Stock Ledger Entry": "paris_erp.branch.q_stock_ledger_entry", "Bin": "paris_erp.branch.q_bin",
    "Stock Entry": "paris_erp.branch.q_stock_entry", "Delivery Note": "paris_erp.branch.q_delivery_note",
    "Sales Order": "paris_erp.branch.q_sales_order", "Stock Reconciliation": "paris_erp.branch.q_stock_reconciliation",
    "File": "paris_erp.branch.q_file",                     # review 2, Q04
})
has_permission.update({dt: "paris_erp.branch.has_permission_by_warehouse" for dt in
                       ("Stock Ledger Entry", "Bin", "Stock Entry", "Delivery Note", "Sales Order", "Stock Reconciliation")})

# Cashier screen (desk page /desk/paris-pos): its offline service worker is served at /paris-pos-sw.js (see sw.py).
page_renderer = ["paris_erp.sw.ServiceWorkerPage"]

# D-029 #3: the chief accountant reads the detailed PARIS Audit Log read-only, and every read is recorded (list and
# form, by anyone but Administrator) as a PARIS Audit Log Access row, written at the end of the request.
permission_query_conditions["PARIS Audit Log"] = "paris_erp.audit_access.query_conditions"
has_permission["PARIS Audit Log"] = "paris_erp.audit_access.has_permission"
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
after_request = ["paris_erp.audit_access.after_request", "paris_erp.audit_log.flush_deferred", "paris_erp.audit_chain.after_request"]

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
on_login = ["paris_erp.access_control.on_login"]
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
