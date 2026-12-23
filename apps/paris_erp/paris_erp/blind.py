"""Blind count everywhere (owner decision D-026 #2): a cashier must not learn the expected drawer amount of his shift
before he has submitted what he counted, through any other screen, report, search, API or print.

paris_erp.api.pos.close_shift / shift_summary already hide the expected amount from a cashier, and pos_guard makes
close_shift the only way to close a shift. This module closes the other routes, for a "blind" user: branch-restricted
(listed on a POS Profile, see branch.py), not a PARIS Branch Manager and not an accountant / owner (Accounts User,
Accounts Manager, System Manager). It is a before_request hook (official Frappe extension point) that refuses, with
[BLIND_COUNT] (HTTP 403):
- ERPNext's whitelisted closing helpers that add up a shift (pos_closing_entry.get_invoices, ...);
- money reports (query_report run / export / prepared results) of the Accounts or Selling module or on a money doctype
  (Sales Register, POS Register, General Ledger, Accounts Receivable, Sales Payment Summary, Sales Analytics, ...);
- aggregates on a money doctype: any group_by, or a field / fieldname with a function (sum(...), count(...), ...),
  through frappe.client.get_list / get_value, /api/resource lists, frappe.desk.reportview (and its group-by counts and
  sidebar stats);
- any read of Mode of Payment, GL Entry, Payment Ledger Entry, Payment Entry and Journal Entry;
- Report Builder / report exports;
- prints and PDFs of shift documents (POS Opening / Closing Entry).
NOT blocked (owner decision: no needless restriction): his own individual invoices, their lines and payments, and
their receipts (prints of a Sales Invoice). Accepted limit: a cashier can still add up his own receipts by hand (or
list his branch's invoices one row each and add them up himself); that is not prevented."""
import json
import re
from urllib.parse import unquote

import frappe
from frappe import _

from paris_erp import branch as B
from paris_erp import clock
from paris_erp import child_guard
from paris_erp import guarded_methods as G
from paris_erp import owner_guard

EXPECTED_READERS = ("Accounts User", "Accounts Manager", "System Manager")
MONEY_DOCTYPES = {"Sales Invoice", "Sales Invoice Payment", "Sales Invoice Item", "POS Invoice", "POS Invoice Item", "POS Closing Entry",
                  "POS Opening Entry", "PARIS Cash Move", "PARIS Gift Card Entry", "Payment Entry", "Journal Entry", "GL Entry",
                  "Payment Ledger Entry", "Mode of Payment", "Sales Invoice Timesheet",
                  "PARIS Cheque",      # F10 (D-083): post-dated cheques are money (totals and counts closed as for the others)
                  "PARIS Branch Expense",      # F12 (D-083): branch expenses are money
                  "PARIS Employee Advance", "PARIS Advance Deduction"}      # F16 (D-083): salaries are personal data and money
MONEY_DOCTYPES |= {"PARIS Deposit", "PARIS Deposit Item"}     # F21 (D-084): deposits move the shift's cash: no total / count over them for a blind cashier
MONEY_DOCTYPES |= {"PARIS Cash Handover"}     # F25 (D-085): cash handovers are money
MONEY_DOCTYPES |= {"PARIS Obligation"}      # F34 (D-086): the owner's fixed obligations (rents, taxes, insurance) are company money
NO_READ_DOCTYPES = {"Mode of Payment", "GL Entry", "Payment Ledger Entry", "Payment Entry", "Journal Entry", "Journal Entry Account"}
SHIFT_DOCTYPES = {"POS Opening Entry", "POS Closing Entry"}
BLOCKED_METHODS = {
    "erpnext.accounts.doctype.pos_closing_entry.pos_closing_entry.get_invoices",
    "erpnext.accounts.doctype.pos_closing_entry.pos_closing_entry.make_closing_entry_from_opening",
    "erpnext.accounts.doctype.pos_invoice_merge_log.pos_invoice_merge_log.get_pos_invoices",
    "erpnext.accounts.report.pos_register.pos_register.get_pos_invoices",
    "frappe.desk.reportview.get_group_by_count",
    "frappe.desk.listview.get_group_by_count",
    "frappe.desk.reportview.get_sidebar_stats",
    "frappe.desk.reportview.export_query",
    "frappe.desk.query_report.export_query",
}
# Review 6 R6-1: whitelisted Frappe / ERPNext methods that build an aggregate ON THE SERVER from a user-supplied doctype
# (no field spec in the request, so neither the request check nor the query hook sees it). Found by scanning the
# frappe and erpnext v16 sources for @frappe.whitelist methods taking a doctype / chart / card and building SUM / COUNT /
# group-by queries (see docs/PARIS_POS_API.md, review 6). A blind cashier gets none of them; every one is also routed
# through paris_erp/overrides.py, so the rule holds at the method on every route.
SERVER_AGGREGATE_METHODS = {
    "frappe.desk.doctype.number_card.number_card.get_result",
    "frappe.desk.doctype.number_card.number_card.get_percentage_difference",
    "frappe.desk.doctype.dashboard_chart.dashboard_chart.get",
    "frappe.desk.reportview.get_stats",
    "frappe.desk.reportview.get_filter_dashboard_data",
    "frappe.workflow.doctype.workflow.workflow.get_workflow_state_count",
    "frappe.desk.notifications.get_open_count",
    "frappe.core.doctype.data_import.data_import.get_export_count",
    "erpnext.stock.dashboard_chart_source.warehouse_wise_stock_value.warehouse_wise_stock_value.get",
}
SERVER_AGGREGATE_METHODS |= set(G.BALANCE_METHODS)          # review 7 R7-2
REPORT_METHODS = {"frappe.desk.query_report.run", "frappe.desk.query_report.background_enqueue_run", "frappe.desk.query_report.export_query",
                  "frappe.desk.query_report.get_prepared_report_result", "frappe.core.doctype.prepared_report.prepared_report.get_reports_in_queued_state",
                  "frappe.core.doctype.prepared_report.prepared_report.make_prepared_report"}
REPORT_MODULES = {"Accounts", "Selling"}
PRINT_METHODS = {"frappe.utils.print_format.download_pdf", "frappe.utils.print_format.download_multi_pdf",
                 "frappe.www.printview.get_html_and_style", "frappe.www.printview.get_rendered_raw_commands",
                 "frappe.utils.print_format.report_to_pdf",
                 "frappe.utils.weasyprint.download_pdf", "frappe.utils.print_format_generator.download_pdf"}        # UPG-1664 (review 11 T02): the other PDF route of a document print (asserted once Chromium starts in CI)
PRINT_PATHS = ("/printview", "/api/method/frappe.utils.print_format.download_pdf")


DATA_EXPORT = "frappe.core.doctype.data_import.data_import.download_template"


def sells_now(user, pos_profile=None):
    """True while the user has his own open shift (in the given profile, or any): the cashier / sales context."""
    from paris_erp import shift_guard      # review 9 R9-1: a shift is open until a submitted closing exists; the status field alone is not trusted

    return bool(shift_guard.open_shifts(user=user, pos_profile=pos_profile))


def is_blind(user=None):
    """A branch user who must not learn a drawer's expected amount: a cashier, and (owner decision D-032 (3)) a branch
    manager while he is selling himself (has his own open shift)."""
    user = user or frappe.session.user
    if user in ("Administrator", "Guest") or not B.is_restricted(user):
        return False
    roles = set(frappe.get_roles(user))
    if roles & set(EXPECTED_READERS):
        return False
    return B.MANAGER_ROLE not in roles or sells_now(user)


# D-034: the methods a granted user may use. All of them read through frappe.get_list, so the branch permission conditions limit
# them to his own branch; everything else the blind count closes stays closed for him (company-wide / balance methods, number
# cards, charts, reports, closing helpers, prints of shift documents, Mode of Payment / GL / Payment / Journal reads).
GRANT_OPEN_METHODS = {"frappe.desk.listview.get_group_by_count", "frappe.desk.reportview.get_group_by_count", "frappe.desk.reportview.get_sidebar_stats",
                      "frappe.desk.reportview.get_stats", "frappe.desk.reportview.get_filter_dashboard_data", "frappe.desk.notifications.get_open_count"}


# Owner decision D-036: the company's volume of activity is for the designated owner account ONLY. A System Manager who is not the owner
# and Administrator (while an owner is designated) keep every technical / admin duty (users, settings, doctypes, backups, lists and single
# documents) but are refused every aggregate indicator: Company open counts and the Company's own figure fields, goal graphs, number cards,
# dashboard charts, counts / totals / groupings over the money doctypes on every route (resource, v1, v2, frappe.client.*, reportview, the cmd
# route), group-by / sidebar / stats, and the Accounts / Selling reports. An accountant (Accounts Manager / Accounts User) keeps his reports.
ACCOUNTING_ROLES = ("Accounts Manager", "Accounts User")
OWNER_ONLY_METHODS = {"frappe.desk.doctype.number_card.number_card.get_result", "frappe.desk.doctype.number_card.number_card.get_percentage_difference",
                      "frappe.desk.doctype.dashboard_chart.dashboard_chart.get", "frappe.utils.goal.get_monthly_goal_graph_data",
                      "erpnext.stock.dashboard_chart_source.warehouse_wise_stock_value.warehouse_wise_stock_value.get"}
# the balance / volume methods of the company (not the per-customer or per-document ones, e.g. the Customer overview, outstanding of one invoice)
COMPANY_BALANCE_METHODS = set(G.BALANCE_METHODS[:5]) | {"erpnext.stock.dashboard_chart_source.stock_value_by_item_group.stock_value_by_item_group.get",
                                                        "erpnext.stock.doctype.quick_stock_balance.quick_stock_balance.get_stock_item_details",
                                                        "erpnext.selling.page.sales_funnel.sales_funnel.get_funnel_data"}
DOCTYPE_AGG_METHODS = {"frappe.desk.listview.get_group_by_count", "frappe.desk.reportview.get_group_by_count", "frappe.desk.reportview.get_sidebar_stats",
                       "frappe.desk.reportview.get_stats", "frappe.desk.reportview.get_filter_dashboard_data", "frappe.desk.reportview.get_count",
                       "frappe.workflow.doctype.workflow.workflow.get_workflow_state_count", "frappe.core.doctype.data_import.data_import.get_export_count",
                       "frappe.desk.reportview.export_query", "frappe.desk.notifications.get_open_count", "frappe.client.get_count"}
# R10-8: doctypes outside MONEY_DOCTYPES that move with every sale: a total / count / grouping over them is an indicator of the company's volume too
VOLUME_DOCTYPES = MONEY_DOCTYPES | {"PARIS Gift Card", "Version", "Stock Ledger Entry", "Loyalty Point Entry", "Sales Taxes and Charges"}
COMPANY_FIGURE_FIELDS = ("transactions_annual_history", "total_monthly_sales", "sales_monthly_history")


def owner_only_figures(user=None):
    """True for a user to whom the company-wide figures are closed (D-036): not the designated owner, and Administrator or a System Manager
    who is no accountant. Before an owner is designated Administrator is the owner (D-033), so nothing is closed."""
    from paris_erp import owner

    user = user or frappe.session.user
    if not user or user == "Guest" or not owner.owner_account() or owner.is_owner(user):
        return False
    if user == "Administrator":
        return True
    roles = set(frappe.get_roles(user))
    return "System Manager" in roles and not roles & set(ACCOUNTING_ROLES)


def _closed(what):
    from paris_erp import audit_log

    try:
        audit_log.log("control_change_refused", "(company-wide figures)", what[:140], reason=what,
                      details={"control": "company-wide figures", "attempt": what, "before": {"company_figures": "owner account only"}, "after": {"attempted": what}})
        frappe.db.commit()  # nosemgrep: the record of a refused attempt must survive
    except Exception:  # noqa: BLE001
        frappe.db.rollback()
    frappe.local.message_log = []
    frappe.throw(_("[COMPANY_FIGURES] {0}: the company-wide figures are for the designated owner account only.").format(what),
                 frappe.PermissionError, title=_("PARIS owner"))


# R10-5: the print / export / attachment layer of D-036. The Company's own figures and the Accounts / Selling reports reach a non-owner by a print
# (any print method or /printview, whichever parameter names the doctype), a Data Import template / Data Export with data, a Prepared Report or an
# Auto Email Report (inserted through REST, read back through its attachment / download).
PRINT_LAYER_METHODS = PRINT_METHODS | {"frappe.utils.print_format.download_multi_pdf_async", "frappe.utils.print_format.print_by_server"}
DATA_EXPORT_METHODS = {DATA_EXPORT, "frappe.core.doctype.data_export.exporter.export_data"}
REPORT_ATTACHMENT_METHODS = {"frappe.core.doctype.prepared_report.prepared_report.download_attachment": ("Prepared Report", "dn", "report_name"),
                             "frappe.email.doctype.auto_email_report.auto_email_report.download": ("Auto Email Report", "name", "report"),
                             "frappe.email.doctype.auto_email_report.auto_email_report.send_now": ("Auto Email Report", "name", "report"),
                             "frappe.email.doctype.auto_email_report.auto_email_report.view": ("Auto Email Report", "name", "report")}


def _doctypes_named(fd):
    """Every doctype a request names, in any parameter a print / export method reads: doctype, doc, ref_doctype, dt, as a string, as JSON
    ({"doctype": X, "name": N}) or as {doctype: [names]} (R10-7)."""
    out = set()
    for key in ("doctype", "doc", "ref_doctype", "dt", "parent_doctype"):
        v = (fd or {}).get(key)
        if isinstance(v, str):
            v = v.strip()
            if v[:1] in ("{", "["):
                try:
                    v = json.loads(v)
                except ValueError:
                    pass
        if isinstance(v, str):
            out.add(v)
        elif isinstance(v, dict):
            out |= {v["doctype"]} if isinstance(v.get("doctype"), str) else {k for k in v if isinstance(k, str)}
    return out


def report_doc_guard(doc, method=None):
    """R10-5, doc_events validate of Prepared Report / Auto Email Report: a non-owner (owner_only_figures) does not make one of an Accounts / Selling report."""
    if not getattr(frappe.local, "request", None) or not owner_only_figures():
        return
    name = doc.get("report_name") or doc.get("report")
    if _company_report_blocked(name):
        _closed(f"{doc.doctype} of the report {name}")


def company_wide_guard(path, fd, cmd):
    """before_request, for owner_only_figures(user): every route (path or cmd=), Administrator included."""
    dt = _doctype_of(path, fd)
    named = _doctypes_named(fd)
    if (cmd in PRINT_LAYER_METHODS or path.startswith("/printview")) and "Company" in named:
        _closed("A print of the Company")
    if cmd in DATA_EXPORT_METHODS and named & (MONEY_DOCTYPES | {"Company"}):
        with_data = fd.get("export_records") != "blank_template" if cmd == DATA_EXPORT else _truthy(fd.get("with_data"))
        if with_data:
            _closed(f"{cmd} with data over {', '.join(sorted(named & (MONEY_DOCTYPES | {'Company'})))}")
    if cmd in REPORT_ATTACHMENT_METHODS:
        doctype, arg, field = REPORT_ATTACHMENT_METHODS[cmd]
        ref = fd.get(arg)
        if isinstance(ref, str) and _company_report_blocked(frappe.db.get_value(doctype, ref, field)):
            _closed(f"{cmd} of {doctype} {ref}")
    if path.startswith("/private/files/"):
        f = frappe.db.get_value("File", {"file_url": unquote(path)}, ["attached_to_doctype", "attached_to_name"], as_dict=True)
        if f and f.attached_to_doctype == "Prepared Report" and _company_report_blocked(frappe.db.get_value("Prepared Report", f.attached_to_name, "report_name")):
            _closed("The attachment of a Prepared Report")
    if cmd == "frappe.desk.notifications.get_open_count" and dt == "Company":
        _closed("Company transaction counts")
    if cmd in OWNER_ONLY_METHODS or cmd in COMPANY_BALANCE_METHODS:
        _closed(cmd)
    if cmd in DOCTYPE_AGG_METHODS and (dt in VOLUME_DOCTYPES or dt == "Company"):
        _closed(f"{cmd} over {dt}")
    if dt in VOLUME_DOCTYPES and (_aggregate(fd) or _count_route(path)):
        _closed(f"A total, count or grouping over {dt}")
    if dt == "Company":
        text = _text(fd.get("fields")) + _text(fd.get("fieldname")) + _text(fd.get("filters")) + _text(fd.get("order_by")) + _text(fd.get("group_by"))
        if any(f in text for f in COMPANY_FIGURE_FIELDS) or "*" in _text(fd.get("fields")):
            _closed("Company figure fields")
    if cmd in REPORT_METHODS and _company_report_blocked(fd.get("report_name")):
        _closed(f"Report {fd.get('report_name')}")


def has_figures_grant(user):
    """The owner's grant (PARIS Figures Grant, name = user). Read from the database on every call: a removal applies at once."""
    # review 9 R9-3: the grant belongs to the person, not to a name. It is bound to the creation time of the User record it was made for
    # (user_creation, set by the server at grant time; only the owner changes a grant): a grant row whose user field is another id, or
    # whose recorded creation time differs from the record that now carries the id (a deleted and re-created user, a renamed-into id),
    # is not a grant. A row without the recorded creation time (made before this rule) is not a grant until the owner grants again.
    if not user or not frappe.db.table_exists("PARIS Figures Grant"):
        return False
    row = frappe.db.get_value("PARIS Figures Grant", user, ["user", "user_creation", "valid_until"], as_dict=True)
    from paris_erp import owner

    if not row or not owner.same_user(row.user, user) or not row.user_creation:       # R12-1: the id as the database matches it
        return False
    if row.valid_until and frappe.utils.getdate(row.valid_until) < clock.today():     # review E RE-1: the PARIS date
        return False                                                                  # D-060 / D-062: the duration the owner chose has passed
    return str(row.user_creation) == str(frappe.db.get_value("User", user, "creation"))


def sees_branch_figures(user=None):
    """D-034: a granted branch user sees today's sales and totals of his OWN branch (the aggregate routes, limited by the branch
    permission conditions) while he has no open shift of his own. While he has one (the shift he is closing) the blind count
    holds in full: no route may let him add up the expected cash of that drawer."""
    user = user or frappe.session.user
    if user in ("Administrator", "Guest") or not B.is_restricted(user) or set(frappe.get_roles(user)) & set(EXPECTED_READERS):
        return False
    return has_figures_grant(user) and not sells_now(user)


def _refuse(what):
    frappe.local.message_log = []
    frappe.throw(_("[BLIND_COUNT] {0} is not open to a cashier: the drawer's expected amount is shown only after the count, on the "
                   "PARIS closing screen.").format(what), frappe.PermissionError, title=_("PARIS cashier"))


def _text(value):
    if value is None:
        return ""
    return value if isinstance(value, str) else json.dumps(value, default=str)


RESOURCE_PREFIXES = ("/api/resource/", "/api/v1/resource/", "/api/v2/document/", "/api/v2/doctype/")
METHOD_PREFIXES = ("/api/method/", "/api/v1/method/", "/api/v2/method/")


_NAME = re.compile(r"^[A-Za-z_]\w*(\.[A-Za-z_]\w*)+$")
_CANONICAL = {}


def is_test_module(cmd):
    """Review 11 R11-3: a method of a test module (frappe.tests.*, erpnext.tests.*, anything.test_*) is not a route for anybody: those modules ship in the
    image and import (so alias) whitelisted functions of the real modules."""
    parts = (cmd or "").split(".")[:-1]
    return any(p in ("tests", "test") or p.startswith("test_") for p in parts)


def guarded_names():
    """Every method name any PARIS rule is keyed on (before_request rules and override_whitelisted_methods wrappers)."""
    from paris_erp import overrides

    names = set(BLOCKED_METHODS) | set(SERVER_AGGREGATE_METHODS) | set(REPORT_METHODS) | set(PRINT_LAYER_METHODS) | set(OWNER_ONLY_METHODS) | set(COMPANY_BALANCE_METHODS)
    names |= set(DOCTYPE_AGG_METHODS) | set(DATA_EXPORT_METHODS) | set(REPORT_ATTACHMENT_METHODS) | set(CLOSING_HELPERS) | set(G.BRANCH_REFUSED_METHODS)
    names |= set(G.BALANCE_METHODS) | set(owner_guard.ACCOUNT_METHODS) | set(overrides.GUARDED) | {"frappe.desk.notifications.get_open_count", "frappe.client.get_count"}
    names |= set(G.DISPATCHER_METHODS) | set(G.BEFORE_REQUEST_DISPATCHERS)       # review 12 R12-2
    names |= set(G.ACCESS_WRAPPED) | {"frappe.core.doctype.user.user.update_password", "frappe.www.login.send_login_link", "frappe.www.login.login_via_key"}     # D-046 WP3
    from paris_erp import capture_tools, cost_guard, jobproof

    names |= set(capture_tools.CLOSED_METHODS) | set(capture_tools.OWNER_METHODS)          # D-057 NF-1
    names |= set(cost_guard.VALUATION_METHODS) | {cost_guard.ITEM_DETAILS}                 # D-057 RA-15
    names |= set(cost_guard.CONDITIONAL) | set(cost_guard.STRIPPED) | {cost_guard.CHART_GET}  # review C RC-2
    names |= set(jobproof.BULK_METHODS)                                                    # D-057 RA-5
    return names


def canonical_method(name):
    """Review 11 R11-3: the guarded method Frappe will really run for `name`. frappe.get_attr('<module>.<name>') returns the SAME function object for a
    whitelisted function imported into another module (data_import.get_count is reportview.get_count, print_format.run is query_report.run, ...), so
    the rules follow the function object: the name of the guarded method that is that function, else `name` unchanged."""
    if name and "." not in name and name.isidentifier():
        # frappe.handler.get_attr: a name without a dot is looked up in the handler module's namespace (the deprecated shorthand: upload_file, run_doc_method, ping ...)
        from importlib import import_module      # (not `import frappe.handler`: that would make `frappe` a local name of this function)

        if callable(vars(import_module("frappe.handler")).get(name)):
            name = "frappe.handler." + name
    if not name or not _NAME.match(name):
        return name
    if name in _CANONICAL:
        return _CANONICAL[name]
    result = name
    try:
        if name.split(".")[0] in frappe.get_installed_apps() and not is_test_module(name):
            if "functions" not in _CANONICAL:
                table = {}
                for n in sorted(guarded_names()):
                    try:
                        table.setdefault(frappe.get_attr(n), n)
                    except Exception:  # noqa: BLE001  (a name this version of the apps does not have)
                        continue
                _CANONICAL["functions"] = table
            result = _CANONICAL["functions"].get(frappe.get_attr(name), name)
    except Exception:  # noqa: BLE001  (not a function of an installed app: Frappe refuses the call itself)
        result = name
    _CANONICAL[name] = result
    return result


def method_of(path, fd):
    """The guarded method a request runs: the method named by the request (raw_method_of), resolved to the function Frappe will call."""
    return canonical_method(raw_method_of(path, fd))


def raw_method_of(path, fd):
    """The whitelisted method a request runs, resolved as Frappe's router resolves it (frappe/api/__init__.py API_URL_MAP, v1.py, v2.py), for
    every form (review 3 F1, review 12 R12-3):
    - form_dict.cmd wins over any path (frappe/app.py runs it BEFORE it routes /api/; review 10 R10-2, see by_cmd);
    - v1, /api/method/<path:method> and /api/v1/method/<path:method>: handle_rpc_call takes method.split("/")[0], so /api/method/<m>/<anything>
      runs <m>;
    - v2, /api/v2/method/<method> and /api/v2/method/<doctype>/<method> (the doctype controller's module): the converters do not match "/", so
      one segment is the method, two segments are doctype + method, anything longer is a 404 in Frappe (returned whole, it names no method).
    Frappe's map has strict_slashes=False (a trailing slash is the same route) and merge_slashes=False (a leading slash after the prefix is no
    route at all; here it is stripped, the conservative reading)."""
    cmd = fd.get("cmd")
    if isinstance(cmd, str) and cmd:
        return cmd
    for prefix in METHOD_PREFIXES:
        if path.startswith(prefix):
            rest = unquote(path[len(prefix):]).strip("/")
            if prefix != "/api/v2/method/":
                return rest.split("/")[0]
            if "/" in rest:
                dt, meth = rest.split("/", 1)
                if dt == "run_doc_method" or "/" in meth:
                    return rest
                try:
                    from frappe.modules.utils import load_doctype_module

                    return load_doctype_module(dt).__name__ + "." + meth
                except Exception:  # noqa: BLE001  (an unknown doctype: Frappe refuses the call itself)
                    return rest
            return rest
    return ""


def by_cmd(fd):
    """True when Frappe runs form_dict.cmd for this request (R10-2): the path is then not what the request does."""
    return bool((fd or {}).get("cmd"))


BLIND_DOC_METHOD_NAMES = {m.rsplit(".", 1)[1] for m in G.BLIND_DOC_METHODS}


def doc_method_of(path, cmd, fd):
    """The document method a request runs: run_doc_method (/api/method, /api/v1/method, /api/v2/method: form_dict.method)
    or /api/v2/document/<doctype>/<name>/method/<method>."""
    if cmd in ("run_doc_method", "frappe.handler.run_doc_method", "runserverobj", "frappe.handler.runserverobj"):      # R12-3 (+ the deprecated alias, as template_guard)
        m = fd.get("method")
        return m if isinstance(m, str) else ""
    if path.startswith("/api/v2/document/") and "/method/" in path:
        return unquote(path.rsplit("/method/", 1)[1]).strip("/")
    # UPG-1664: the v1 REST route /api/resource/<doctype>/<name>/ runs the document method named by run_method (POST, and on Frappe
    # v16.68.0 also QUERY with read permission only): the same rules as the routes above
    for prefix in ("/api/resource/", "/api/v1/resource/"):
        if path.startswith(prefix) and len([p for p in path[len(prefix):].split("/") if p]) >= 2:
            m = fd.get("run_method")
            return m if isinstance(m, str) else ""
    return ""


def _doctype_of(path, fd):
    dt = fd.get("doctype") or fd.get("ref_doctype")
    for prefix in RESOURCE_PREFIXES:
        if path.startswith(prefix):
            dt = unquote(path[len(prefix):].split("/")[0])
    return dt if isinstance(dt, str) else None


def _report_blocked(name):
    if not name or not isinstance(name, str):
        return False
    r = frappe.db.get_value("Report", name, ["module", "ref_doctype"], as_dict=True)
    return bool(r) and (r.module in REPORT_MODULES or r.ref_doctype in MONEY_DOCTYPES)


def _company_report_blocked(name):
    """WP6E (review 11 T02), for the owner-only figures rule (company_wide_guard, report_doc_guard): a report is closed when its module is Accounts / Selling
    or its reference doctype is a money doctype OR a volume doctype (Stock Ledger, Stock Balance: their rows carry the valuation and the sales volume).
    The blind branch rules (check_method) keep _report_blocked and their allow-list."""
    if not name or not isinstance(name, str):
        return False
    from paris_erp import template_guard_logic as TL

    r = frappe.db.get_value("Report", name, ["module", "ref_doctype"], as_dict=True)
    return bool(r) and TL.report_closed(r.module, r.ref_doctype, REPORT_MODULES, MONEY_DOCTYPES, VOLUME_DOCTYPES)


AGG_WORDS = re.compile(r"(?<![\w])(sum|count|avg|min|max|group_concat|distinct|stddev|variance)(?![\w])", re.I)


def _spec_aggregate(v):
    """Review 5 F1b: any aggregate field spec, whatever its syntax: a function in text ("sum(x)", "SUM(x) as t",
    "distinct x"), a dict spec of Frappe 16 ({"SUM": "x"}, {"COUNT": "*"}, an alias dict), nested in lists, JSON-encoded."""
    if v is None:
        return False
    if isinstance(v, str):
        s = v.strip()
        if s[:1] in ("[", "{"):
            try:
                return _spec_aggregate(json.loads(s))
            except ValueError:
                pass
        return "(" in s or bool(AGG_WORDS.search(s))
    if isinstance(v, dict):
        return True
    if isinstance(v, (list, tuple)):
        return any(_spec_aggregate(x) for x in v)
    return False


def _truthy(v):
    return v not in (None, "", 0, "0", False, "false", "False", "null")


def _count_route(path):
    """ARCH-6: GET /api/v2/doctype/<doctype>/count is a COUNT over the doctype built from the path alone (no field spec in the request)."""
    return path.startswith("/api/v2/doctype/") and path.rstrip("/").endswith("/count")


def _aggregate(fd):
    if any(_truthy(fd.get(k)) for k in ("group_by", "aggregate_on_field", "aggregate_function", "distinct")):
        return True
    return any(_spec_aggregate(fd.get(k)) for k in ("fields", "fieldname", "pluck"))


def guard_aggregate_query(doctype):
    """Review 5 F1b, at the query: called from the permission query hook of the money doctypes (branch._query), so every
    permission-checked list / value / count query of a request (any route, any syntax) by a blind cashier is refused when
    the request asks for an aggregate. The cashier API's own requests carry no field specs."""
    try:
        user = frappe.session.user
    except AttributeError:
        return
    if doctype not in MONEY_DOCTYPES or not getattr(frappe.local, "request", None) or not is_blind(user) or sees_branch_figures(user):
        return
    if _aggregate(frappe.local.form_dict or {}):
        _refuse(_("A total or grouping over {0}").format(doctype))


# Review 2 #11 (Q03, Sales Analytics / Item-wise Sales History / Stock Ledger): a branch user (cashier or branch
# manager) runs no query / script report except these. Empty: the cashier works on the cashier screen only.
REPORT_ALLOW = {"PARIS Monthly Branch Expenses"}      # F12 (D-083): scoped to his own branches by paris_erp.expenses.monthly_report

# Review 2 #4 (Q02): ERPNext's whitelisted closing helpers read any shift; a branch user may use them only for a POS
# Profile of his own branch (a blind cashier gets none of them at all, BLOCKED_METHODS).
CLOSING_HELPERS = {"erpnext.accounts.doctype.pos_closing_entry.pos_closing_entry.get_invoices",
                   "erpnext.accounts.doctype.pos_closing_entry.pos_closing_entry.make_closing_entry_from_opening",
                   "erpnext.accounts.doctype.pos_closing_entry.pos_closing_entry.get_cashiers"}


# Review 2 #7 (C01) / D-025 Q8: the PARIS limits on a POS Profile are permission level 1 (System Manager). Frappe drops
# a lower-level write of them silently; a request that would change one is refused explicitly instead.
LIMIT_FIELDS = ("paris_cash_out_shift_cap", "paris_cash_move_cap", "paris_max_discount_percent", "paris_max_discount_percent_manager")
# Review 3 F3: the PARIS Settings controls (permission level 1) the same way.
SETTINGS_FIELDS = ("enable_cash_difference_posting", "cash_out_shift_limit", "gift_card_max_balance", "setup_load_mode",
                   "setup_load_mode_days", "mutual_approval_window_days", "overdue_default_credit_days", "overdue_alert_every_days",
                   "overdue_block_credit_sales", "overdue_block_threshold", "reconcile_ai_extraction", "cheque_alert_days_ahead",
                   "advance_owner_limit", "obligation_reminder_days", "bank_rec_date_window_days", "bank_rec_fee_tolerance")
SETTINGS_FIELDS += ("supplier_price_alert_percent", "supplier_price_require_approval", "supplier_credit_note_days")      # F13 (D-083)


def _limit_change(path, fd):
    from frappe.utils import flt

    dt = _doctype_of(path, fd)
    values, name = {}, None
    doc = fd.get("doc")
    if isinstance(doc, str):
        try:
            doc = json.loads(doc)
        except ValueError:
            doc = None
    if isinstance(doc, dict):
        dt, name, values = doc.get("doctype") or dt, doc.get("name"), doc
    elif fd.get("fieldname"):
        fn = fd.get("fieldname")
        if isinstance(fn, str) and fn.startswith("{"):
            try:
                fn = json.loads(fn)
            except ValueError:
                pass
        values = fn if isinstance(fn, dict) else {fn: fd.get("value")}
        name = fd.get("name")
    else:
        values = fd
        name = fd.get("name")
        for prefix in RESOURCE_PREFIXES[:3]:
            if path.startswith(prefix):
                rest = path[len(prefix):].strip("/").split("/")
                name = unquote(rest[1]) if len(rest) > 1 else name
    fields = LIMIT_FIELDS if dt == "POS Profile" else (SETTINGS_FIELDS if dt == "PARIS Settings" else ())
    if not fields or not any(f in values for f in fields):
        return False
    if dt == "PARIS Settings":
        stored = {f: frappe.db.get_single_value("PARIS Settings", f) for f in fields}
    else:
        stored = frappe.db.get_value("POS Profile", name, list(fields), as_dict=True) if name and frappe.db.exists("POS Profile", name) else {}
    changed = {f: values.get(f) for f in fields if f in values and (not stored or abs(flt(values.get(f)) - flt(stored.get(f))) > 1e-9)}
    if changed:
        frappe.local.paris_refused_control = {"doctype": dt, "name": name or dt, "before": {f: (stored or {}).get(f) for f in changed},
                                              "after": changed}
    return bool(changed)


def _log_refused_control():
    """Review 3 F3: a refused attempt to change a PARIS limit or control is itself an exception for the owner: logged
    (control_change_refused, before / attempted after) and committed on its own, then the request is refused."""
    info = getattr(frappe.local, "paris_refused_control", None)
    if not info:
        return
    try:
        from paris_erp.audit_log import log

        log("control_change_refused", info["doctype"], info["name"], reason=None,
            pos_profile=info["name"] if info["doctype"] == "POS Profile" else None,
            details={"before": info["before"], "after": info["after"], "refused": True})
        frappe.db.commit()  # nosemgrep: the record of a refused attempt survives the refusal
    except Exception:  # noqa: BLE001
        frappe.db.rollback()


def check_method(cmd, fd, user=None):
    """The method-level rules, used by before_request (every route) AND by the wrappers of paris_erp/overrides.py that
    replace the ERPNext / Frappe methods themselves (override_whitelisted_methods; review 3 F1: enforced at the target,
    whatever the URL)."""
    user = user or frappe.session.user
    if not user or user in ("Guest", "Administrator") or not cmd or not B.is_restricted(user):
        return
    fd = fd or {}
    if cmd in G.BRANCH_REFUSED_METHODS:     # review 7: inserts with ignore_permissions; not for branch staff
        frappe.local.message_log = []
        frappe.throw(_("[PERMISSION] {0} is not open to branch staff.").format(cmd), frappe.PermissionError)
    if cmd == "frappe.desk.notifications.get_open_count" and fd.get("doctype") == "Company":
        # D-033 (R8-8): the Company form's transaction counts and per-day history are company-wide: owner only
        frappe.local.message_log = []
        frappe.throw(_("[COMPANY_FIGURES] The company-wide transaction counts are for the owner only; a branch user sees counts "
                       "within his own branch / shift."), frappe.PermissionError)
    if cmd in REPORT_METHODS and fd.get("report_name") not in REPORT_ALLOW:
        _refuse(_("Report {0}").format(fd.get("report_name")))
    if cmd == DATA_EXPORT and fd.get("export_records") != "blank_template":     # review 10 R10-7: Frappe exports data for ANY other value (omitted, empty, odd case)
        # review 9 R9-6: the Data Import template download exports rows of any doctype the user can read (invoice ids and amounts
        # included); branch staff download blank templates only (reportview / report exports are refused the same way)
        _refuse(_("A data export ({0})").format(fd.get("export_records")))
    if cmd in CLOSING_HELPERS:
        prof = fd.get("pos_profile")
        if not isinstance(prof, str) or prof not in B.allowed_profiles(user):
            _refuse(cmd)
    if not is_blind(user):
        return
    if cmd in BLOCKED_METHODS or cmd in SERVER_AGGREGATE_METHODS:
        if not (cmd in GRANT_OPEN_METHODS and sees_branch_figures(user)):
            _refuse(cmd)
    if cmd in REPORT_METHODS and _report_blocked(fd.get("report_name")):
        _refuse(_("Report {0}").format(fd.get("report_name")))


def strip_onload(doc, method=None):
    """Review 7 R7-1, doc_events "*" onload: a form's __onload may carry money aggregates computed outside permissions
    (Customer / Supplier / Sales Person dashboard_info: billing this year, unpaid; Project activity_summary; Opening
    Invoice Creation Tool summary). For a blind cashier they are removed after the controller's onload, on every route."""
    try:
        user = frappe.session.user
    except AttributeError:
        return
    if not getattr(frappe.local, "request", None) or not is_blind(user):
        return
    onload = doc.get("__onload")
    if onload:
        for key in G.MONEY_ONLOAD_KEYS:
            onload.pop(key, None)


def after_auth():
    """ARCH-1: Frappe runs the before_request hooks inside init_request, BEFORE validate_auth(); for an API key / token / OAuth request the
    user is still Guest then, so every rule of before_request was skipped. This auth_hooks entry runs the same checks once the request
    is authenticated (frappe.auth.validate_auth_via_hooks, after validate_oauth / validate_auth_via_api_keys). Cookie sessions are
    already authenticated in init_request and are checked there; this runs only for a request that carries an Authorization header."""
    if not getattr(frappe.local, "request", None) or not frappe.get_request_header("Authorization"):
        return
    if frappe.session.user in ("", "Guest"):
        return
    before_request()


# ---------------------------------------------------------------------------------------------------------------------------------------------
# Review 12 R12-2: dispatchers. A whitelisted function that calls ANOTHER whitelisted method named in one of its arguments (guarded_methods.
# DISPATCHER_METHODS) is a route to that method whose request names only the dispatcher: the rules keyed on the method, the doctype or a field spec in
# fields / fieldname saw `map_docs` and a harmless target_doc. The method named runs under the same rules, with the arguments it really gets.
def _json(v):
    if isinstance(v, str):
        try:
            return json.loads(v)
        except ValueError:
            return v
    return v


def _mapper_one(fd):
    return fd.get("method"), [((fd.get("source_name"),), {})]


def _mapper_many(fd):
    sources = _json(fd.get("source_names"))
    args = fd.get("args")
    calls = []
    for src in sources if isinstance(sources, list) else []:
        calls.append((((src, fd.get("target_doc"), _json(args)) if args else (src, fd.get("target_doc"))), {}))
    return fd.get("method"), calls


def _tree(fd):
    skip = ("doctype", "label", "parent", "tree_method", "cmd", "data")
    return fd.get("tree_method"), [((fd.get("doctype"), fd.get("parent")), {k: v for k, v in fd.items() if k not in skip})]


def _search(fd):
    query = fd.get("query")
    start = fd.get("start", 0)
    length = fd.get("page_length", 10)
    return query, [((fd.get("doctype"), fd.get("txt"), fd.get("searchfield") or "name", start, length, fd.get("filters")), {})] if query else []


def _link_validation(fd):
    return fd.get("query"), [((fd.get("doctype"), fd.get("docname"), fd.get("searchfield") or "name", 0, 10, fd.get("filters")), {})] if fd.get("query") else []


def _no_arguments(fd):
    return fd.get("method"), [((), {})]


DISPATCH_ARGUMENTS = {
    "frappe.model.mapper.make_mapped_doc": _mapper_one,
    "frappe.model.mapper.map_docs": _mapper_many,
    "frappe.desk.treeview.get_all_nodes": _tree,
    "frappe.desk.search.search_widget": _search,
    "frappe.desk.search.search_link": _search,
    "frappe.client.validate_link_and_fetch": _link_validation,
    "frappe.handler.upload_file": _no_arguments,        # `method()` with no arguments: it reads form_dict, which the merged fd below stands for
}


def _bound(fn, args, kwargs):
    """The arguments fn really gets, by name (a **kwargs parameter flattened); None when the call does not bind (Frappe's call fails with a TypeError)."""
    import inspect

    try:
        sig = inspect.signature(fn)
        bound = sig.bind(*args, **kwargs)
    except (TypeError, ValueError):
        return None
    out = {}
    for name, value in bound.arguments.items():
        kind = sig.parameters[name].kind
        if kind is inspect.Parameter.VAR_KEYWORD:
            out.update(value)
        elif kind is not inspect.Parameter.VAR_POSITIONAL:
            out[name] = value
    return out


def guard_dispatch(cmd, fd, user=None):
    """R12-2: `cmd` is a dispatcher: apply the rules of the method it is told to run, with the arguments that method gets. A no-op for any other cmd."""
    maker = DISPATCH_ARGUMENTS.get(cmd)
    user = user or frappe.session.user
    if not maker or not user or user == "Guest":
        return
    fd = fd or {}
    method, calls = maker(fd)
    if not isinstance(method, str) or not method:
        return
    inner = canonical_method(method)
    if is_test_module(method) or is_test_module(inner):
        frappe.local.message_log = []
        frappe.throw(_("[TEST_MODULE] Methods of test modules are not routes."), frappe.PermissionError)
    try:
        fn = frappe.get_attr(method)
    except Exception:  # noqa: BLE001  (not a method: Frappe refuses the call itself)
        return
    if not calls:
        calls = [((), {})]
    for args, kwargs in calls:
        got = _bound(fn, args, kwargs)
        if got is None:
            continue
        http = getattr(getattr(frappe.local, "request", None), "method", "POST")
        apply_rules(user, "", dict({k: v for k, v in fd.items() if k != "cmd"}, **got), inner, http)


def _caller_named(cmd, path):
    return cmd.startswith(G.CALLER_NAMED_PREFIXES) or path.startswith("/api/v2/mcp")


def _not_open_here(what):
    frappe.local.message_log = []
    frappe.throw(_("[PERMISSION] {0} runs methods chosen by its caller (any whitelisted method, any arguments) and is not open to this user.").format(what),
                 frappe.PermissionError)


def _mcp_call():
    """(method, args) of an MCP tools/call call_method request body (JSON-RPC), else (None, None)."""
    try:
        body = json.loads(frappe.local.request.get_data(as_text=True) or "{}")
        params = body.get("params") or {}
        a = params.get("arguments") or {}
        if body.get("method") == "tools/call" and params.get("name") == "call_method" and isinstance(a.get("method"), str):
            return a["method"], (a.get("args") if isinstance(a.get("args"), dict) else {})
    except Exception:  # noqa: BLE001
        pass
    return None, None


def caller_named_rule(user, cmd, path, fd, http):
    """R13-1 (D-041 direction): MCP (/api/v2/mcp, tools/call call_method) and Flow (frappe.flow.*) run ANY whitelisted method the caller names, inside a
    request whose path is not that method, so the per-method rules never saw it (a System Manager with an accounting role cleared the owner's 2FA
    secret). They are open to the designated owner only (Administrator while none is designated); everybody else is refused and the attempt is logged.
    For the owner a second layer runs the named method through the same rules as a dispatcher's inner call. Restricted users keep their own refusals."""
    from paris_erp import owner

    if not user or user == "Guest" or not (path.startswith("/api/v2/mcp") or (cmd or "").startswith(G.CALLER_NAMED_PREFIXES)):
        return
    if B.is_restricted(user) and user != "Administrator":
        return
    what = cmd or path
    if not owner.is_owner(user):
        from paris_erp import audit_log

        try:
            audit_log.log("control_change_refused", "(MCP / Flow)", what[:140], reason=what,
                          details={"control": "caller-named methods (MCP / Flow)", "attempt": what, "before": {"open_to": "owner account only"}, "after": {"attempted": what}})
            frappe.db.commit()  # nosemgrep: the record of a refused attempt must survive
        except Exception:  # noqa: BLE001
            frappe.db.rollback()
        frappe.local.message_log = []
        frappe.throw(_("[OWNER_ACCOUNT] {0} runs methods chosen by its caller; it is open to the designated owner account only.").format(what),
                     frappe.PermissionError, title=_("PARIS owner"))
    inner, args = _mcp_call() if path.startswith("/api/v2/mcp") else (None, None)
    if inner or not path.startswith("/api/v2/mcp"):       # D-043: every call the owner makes through MCP / Flow is a PARIS Audit Log row too
        from paris_erp import audit_log

        try:
            audit_log.log("caller_named_call", "(MCP / Flow)", (inner or what)[:140], reason=what, branch="(owner account)",
                          details={"control": "caller-named methods (MCP / Flow)", "via": what, "method": inner, "arguments": sorted((args or {}).keys()),
                                   "before": {"open_to": "owner account only"}, "after": {"called": inner or what}})
            frappe.db.commit()  # nosemgrep: the record of a sensitive call is written before it runs
        except Exception:  # noqa: BLE001
            frappe.db.rollback()
    if inner:
        apply_rules(user, "", dict(args or {}), canonical_method(inner), http)


def apply_rules(user, path, fd, cmd, http, inner=False):
    """Every PARIS rule on a request or on a method call, in one place: before_request applies it to the request (path, form_dict, the method the
    router resolves); guard_dispatch applies it to the method a dispatcher is told to run (path "", the arguments that method gets)."""
    rpath = "" if (inner or not path or by_cmd(fd)) else path      # R10-2: with cmd= the path names nothing the request runs
    api = path.startswith("/api/") or bool(fd.get("cmd")) or not path
    if user and user != "Guest":
        owner_guard.route(cmd if api else "", fd)       # review 9 R9-2: every user, Administrator included
    if user and user != "Guest" and (path.startswith(("/api/", "/printview", "/private/files/")) or fd.get("cmd") or not path) and owner_only_figures(user):
        company_wide_guard(rpath, fd, cmd)                      # D-036
        if _caller_named(cmd, path):
            _closed(f"{cmd or path}: a method chosen by the caller")
    if user and user != "Guest" and cmd in DISPATCH_ARGUMENTS:
        guard_dispatch(cmd, fd, user)
    caller_named_rule(user, cmd, path, fd, http)
    if user and user != "Guest":
        from paris_erp import template_guard

        template_guard.request_rule(user, "" if inner else path, cmd, fd)    # WP6E (X01): a Notification preview is the owner's alone, Administrator included
    if not user or user in ("Guest", "Administrator"):
        return
    # review 9 R9-5: the legacy route (any path with cmd=<method>, handled by frappe.handler) gets the same rules as /api/
    if not (path.startswith("/api/") or path.startswith("/printview") or isinstance(fd.get("cmd"), str) and fd.get("cmd") or not path):
        return
    if (http in ("POST", "PUT", "PATCH") and "System Manager" not in frappe.get_roles(user)
            and _limit_change(rpath, fd)):
        _log_refused_control()
        frappe.local.message_log = []
        frappe.throw(_("[PERMISSION] The PARIS limits and controls (POS Profile limits, PARIS Settings) are set by the owner "
                       "(System Manager) only."), frappe.PermissionError)
    if not B.is_restricted(user):
        return
    if path.startswith("/api/v2/mcp"):
        _refuse("/api/v2/mcp")
    if cmd.startswith(G.CALLER_NAMED_PREFIXES):
        _not_open_here(cmd)
    check_method(cmd, fd, user)
    if not is_blind(user):
        return
    docm = doc_method_of(rpath, cmd, fd)
    if docm and docm in BLIND_DOC_METHOD_NAMES:     # review 8 R8-3: document methods reached through run_doc_method
        _refuse(_("Document method {0}").format(docm))
    dt = _doctype_of(rpath, fd)
    shift_named = _doctypes_named(fd) & SHIFT_DOCTYPES     # review 10 R10-7: doctype and doc parameters, as string / JSON / {doctype: [names]}
    if (cmd in PRINT_LAYER_METHODS or path.startswith("/printview")) and (dt in SHIFT_DOCTYPES or shift_named):
        _refuse(_("Printing a {0}").format(dt if dt in SHIFT_DOCTYPES else sorted(shift_named)[0]))
    if dt in NO_READ_DOCTYPES:
        _refuse(dt)
    if dt in MONEY_DOCTYPES and (_aggregate(fd) or _count_route(rpath)) and not sees_branch_figures(user):
        _refuse(_("A total or grouping over {0}").format(dt))


def before_request():
    """Frappe before_request hook (runs for every request after the session is known)."""
    from paris_erp import capture_tools, stepup

    capture_tools.neutralise()                        # D-057 NF-1: Frappe's recorder (its hook ran first) never keeps this request
    request = getattr(frappe.local, "request", None)
    path = (getattr(request, "path", "") or "") if request else ""
    if request is not None:
        stepup.check_proof_header()                   # D-057 NF-2: a device proof is checked and its nonce consumed on EVERY request that carries one
    if request is not None and path.startswith("/api/"):
        child_guard.route(path, request.method)       # review 8 R8-1: for every user, Administrator included
    try:
        user = frappe.session.user
    except AttributeError:
        return
    fd = frappe.local.form_dict or {}
    if request is not None and (path.startswith("/api/") or fd.get("cmd")) and is_test_module(raw_method_of(path, fd)):
        frappe.local.message_log = []
        frappe.throw(_("[TEST_MODULE] Methods of test modules are not routes."), frappe.PermissionError)
    routed = path.startswith("/api/") or bool(fd.get("cmd"))
    if request is not None:
        capture_tools.request_rule(user, path, fd, method_of(path, fd) if routed else "")      # D-057 NF-1: every user, every route form
        if routed:
            from paris_erp import cost_guard

            cost_guard.request_rule(user, method_of(path, fd), fd)                               # D-057 RA-15: the cost methods, every route form
            from paris_erp import jobproof

            jobproof.request_rule(user, method_of(path, fd))                                      # D-057 RA-5: the owner's bulk jobs need the device proof at enqueue

    def access():
        # D-046 WP3: for every user, Guest and Administrator included. It runs AFTER the PARIS rules above so that the more specific refusal (OWNER_ACCOUNT, COMPANY_FIGURES, ...) is the one that answers
        if request is not None:
            from paris_erp import access_control

            access_control.request_rules(user, path, fd, method_of(path, fd) if routed else "", request.method)
    if not user or user == "Guest" or request is None:
        access()
        return
    if not (routed or path.startswith(("/printview", "/private/files/"))):
        access()
        return
    apply_rules(user, path, fd, method_of(path, fd) if routed else "", request.method)
    access()
