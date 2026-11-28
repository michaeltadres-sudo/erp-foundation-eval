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
from urllib.parse import unquote

import frappe
from frappe import _

from paris_erp import branch as B

EXPECTED_READERS = ("Accounts User", "Accounts Manager", "System Manager")
MONEY_DOCTYPES = {"Sales Invoice", "Sales Invoice Payment", "Sales Invoice Item", "POS Invoice", "POS Invoice Item", "POS Closing Entry",
                  "POS Opening Entry", "PARIS Cash Move", "PARIS Gift Card Entry", "Payment Entry", "Journal Entry", "GL Entry",
                  "Payment Ledger Entry", "Mode of Payment", "Sales Invoice Timesheet"}
NO_READ_DOCTYPES = {"Mode of Payment", "GL Entry", "Payment Ledger Entry", "Payment Entry", "Journal Entry", "Journal Entry Account"}
SHIFT_DOCTYPES = {"POS Opening Entry", "POS Closing Entry"}
BLOCKED_METHODS = {
    "erpnext.accounts.doctype.pos_closing_entry.pos_closing_entry.get_invoices",
    "erpnext.accounts.doctype.pos_closing_entry.pos_closing_entry.make_closing_entry_from_opening",
    "erpnext.accounts.doctype.pos_invoice_merge_log.pos_invoice_merge_log.get_pos_invoices",
    "erpnext.accounts.report.pos_register.pos_register.get_pos_invoices",
    "frappe.desk.reportview.get_group_by_count",
    "frappe.desk.reportview.get_sidebar_stats",
    "frappe.desk.reportview.export_query",
    "frappe.desk.query_report.export_query",
}
REPORT_METHODS = {"frappe.desk.query_report.run", "frappe.desk.query_report.background_enqueue_run",
                  "frappe.desk.query_report.get_prepared_report_result", "frappe.core.doctype.prepared_report.prepared_report.get_reports_in_queued_state"}
REPORT_MODULES = {"Accounts", "Selling"}
PRINT_METHODS = {"frappe.utils.print_format.download_pdf", "frappe.utils.print_format.download_multi_pdf",
                 "frappe.www.printview.get_html_and_style", "frappe.www.printview.get_rendered_raw_commands",
                 "frappe.utils.print_format.report_to_pdf"}
PRINT_PATHS = ("/printview", "/api/method/frappe.utils.print_format.download_pdf")


def is_blind(user=None):
    user = user or frappe.session.user
    if user in ("Administrator", "Guest") or not B.is_restricted(user):
        return False
    roles = set(frappe.get_roles(user))
    return not (roles & set(EXPECTED_READERS)) and B.MANAGER_ROLE not in roles


def _refuse(what):
    frappe.local.message_log = []
    frappe.throw(_("[BLIND_COUNT] {0} is not open to a cashier: the drawer's expected amount is shown only after the count, on the "
                   "PARIS closing screen.").format(what), frappe.PermissionError, title=_("PARIS cashier"))


def _text(value):
    if value is None:
        return ""
    return value if isinstance(value, str) else json.dumps(value, default=str)


def _doctype_of(path, fd):
    dt = fd.get("doctype") or fd.get("ref_doctype")
    for prefix in ("/api/resource/", "/api/v2/document/", "/api/v2/doctype/"):
        if path.startswith(prefix):
            dt = unquote(path[len(prefix):].split("/")[0])
    return dt if isinstance(dt, str) else None


def _report_blocked(name):
    if not name or not isinstance(name, str):
        return False
    r = frappe.db.get_value("Report", name, ["module", "ref_doctype"], as_dict=True)
    return bool(r) and (r.module in REPORT_MODULES or r.ref_doctype in MONEY_DOCTYPES)


def _aggregate(fd):
    if fd.get("group_by") or fd.get("aggregate_on_field") or fd.get("aggregate_function"):
        return True
    for key in ("fields", "fieldname", "order_by"):
        t = _text(fd.get(key))
        if "(" in t and key != "order_by":
            return True
    return False


# Review 2 #11 (Q03, Sales Analytics / Item-wise Sales History / Stock Ledger): a branch user (cashier or branch
# manager) runs no query / script report except these. Empty: the cashier works on the cashier screen only.
REPORT_ALLOW = set()

# Review 2 #4 (Q02): ERPNext's whitelisted closing helpers read any shift; a branch user may use them only for a POS
# Profile of his own branch (a blind cashier gets none of them at all, BLOCKED_METHODS).
CLOSING_HELPERS = {"erpnext.accounts.doctype.pos_closing_entry.pos_closing_entry.get_invoices",
                   "erpnext.accounts.doctype.pos_closing_entry.pos_closing_entry.make_closing_entry_from_opening",
                   "erpnext.accounts.doctype.pos_closing_entry.pos_closing_entry.get_cashiers"}


# Review 2 #7 (C01) / D-025 Q8: the PARIS limits on a POS Profile are permission level 1 (System Manager). Frappe drops
# a lower-level write of them silently; a request that would change one is refused explicitly instead.
LIMIT_FIELDS = ("paris_cash_out_shift_cap", "paris_cash_move_cap", "paris_max_discount_percent", "paris_max_discount_percent_manager")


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
        parts = path.split("/")
        name = unquote(parts[4]) if path.startswith("/api/resource/") and len(parts) > 4 else fd.get("name")
    if dt != "POS Profile" or not any(f in values for f in LIMIT_FIELDS):
        return False
    stored = frappe.db.get_value("POS Profile", name, list(LIMIT_FIELDS), as_dict=True) if name and frappe.db.exists("POS Profile", name) else {}
    return any(f in values and (not stored or abs(flt(values.get(f)) - flt(stored.get(f))) > 1e-9) for f in LIMIT_FIELDS)


def before_request():
    """Frappe before_request hook (runs for every request after the session is known)."""
    try:
        user = frappe.session.user
    except AttributeError:
        return
    if not user or user in ("Guest", "Administrator"):
        return
    request = getattr(frappe.local, "request", None)
    path = (getattr(request, "path", "") or "") if request else ""
    if not (path.startswith("/api/") or path.startswith("/printview")):
        return
    fd = frappe.local.form_dict or {}
    cmd = path[len("/api/method/"):] if path.startswith("/api/method/") else (fd.get("cmd") or "")
    if (frappe.local.request.method in ("POST", "PUT", "PATCH") and "System Manager" not in frappe.get_roles(user)
            and _limit_change(path, fd)):
        frappe.local.message_log = []
        frappe.throw(_("[PERMISSION] The PARIS limits of a POS Profile are set by the owner (System Manager) only."), frappe.PermissionError)
    if not B.is_restricted(user):
        return
    if cmd in REPORT_METHODS and fd.get("report_name") not in REPORT_ALLOW:
        _refuse(_("Report {0}").format(fd.get("report_name")))
    if cmd in CLOSING_HELPERS:
        prof = fd.get("pos_profile")
        if not isinstance(prof, str) or prof not in B.allowed_profiles(user):
            _refuse(cmd)
    if not is_blind(user):
        return
    if cmd in BLOCKED_METHODS:
        _refuse(cmd)
    if cmd in REPORT_METHODS and _report_blocked(fd.get("report_name")):
        _refuse(_("Report {0}").format(fd.get("report_name")))
    dt = _doctype_of(path, fd)
    if (cmd in PRINT_METHODS or path.startswith("/printview")) and dt in SHIFT_DOCTYPES:
        _refuse(_("Printing a {0}").format(dt))
    if dt in NO_READ_DOCTYPES:
        _refuse(dt)
    if dt in MONEY_DOCTYPES and _aggregate(fd):
        _refuse(_("A total or grouping over {0}").format(dt))
