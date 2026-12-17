"""Review 3 F1: the closing helpers and the report / export / aggregate methods are guarded AT THE METHOD, whatever
route reaches it (/api/method, /api/v1/method, /api/v2/method, /api/v2/method/<doctype>/<method>, desk calls).
hooks.override_whitelisted_methods points each original to a wrapper here; Frappe resolves the override in every API
version (frappe.override_whitelisted_method in frappe.handler and frappe.api.v2). Each wrapper runs blind.check_method
(the same rules as the before_request hook), then the original, which must itself be whitelisted for the request's
HTTP method (a wrapper never exposes more than the original did)."""
import frappe
from frappe import _

from paris_erp import blind
from paris_erp import guarded_methods as G

GUARDED = (
    "erpnext.accounts.doctype.pos_closing_entry.pos_closing_entry.get_invoices",
    "erpnext.accounts.doctype.pos_closing_entry.pos_closing_entry.make_closing_entry_from_opening",
    "erpnext.accounts.doctype.pos_closing_entry.pos_closing_entry.get_cashiers",
    "erpnext.accounts.doctype.pos_invoice_merge_log.pos_invoice_merge_log.get_pos_invoices",
    "frappe.desk.query_report.run",
    "frappe.desk.query_report.export_query",
    "frappe.core.doctype.prepared_report.prepared_report.make_prepared_report",
    "frappe.core.doctype.prepared_report.prepared_report.get_reports_in_queued_state",
    "frappe.desk.reportview.export_query",
    "frappe.desk.reportview.get_sidebar_stats",
    "frappe.desk.listview.get_group_by_count",
    "frappe.desk.doctype.number_card.number_card.get_result",
    "frappe.desk.doctype.number_card.number_card.get_percentage_difference",
    "frappe.desk.doctype.dashboard_chart.dashboard_chart.get",
    "frappe.desk.reportview.get_stats",
    "frappe.desk.reportview.get_filter_dashboard_data",
    "frappe.workflow.doctype.workflow.workflow.get_workflow_state_count",
    "frappe.desk.notifications.get_open_count",
    "frappe.core.doctype.data_import.data_import.get_export_count",
    "erpnext.stock.dashboard_chart_source.warehouse_wise_stock_value.warehouse_wise_stock_value.get",
    "frappe.desk.form.linked_with.get",
    "frappe.desk.form.linked_with.get_submitted_linked_docs",
)


def _guarded_original(original, kwargs):
    kwargs = {k: v for k, v in (kwargs or {}).items() if k != "cmd"}
    fd = dict(frappe.local.form_dict or {}, **kwargs)
    blind.check_method(original, fd)
    from paris_erp import access_control

    access_control.method_rule(original, fd)      # D-046 WP3: the identity methods are the owner's, at the method, whatever route reached it
    blind.guard_dispatch(original, fd)      # review 12 R12-2: a dispatcher runs the method it is told to under that method's rules
    fn = frappe.get_attr(original)
    frappe.is_whitelisted(fn)
    allowed = getattr(frappe, "allowed_http_methods_for_whitelisted_func", {}).get(fn)
    req = getattr(frappe.local, "request", None)
    if allowed and req is not None and req.method not in allowed:
        frappe.throw(_("Not permitted"), frappe.PermissionError)
    return frappe.call(fn, **kwargs)


@frappe.whitelist(methods=["GET", "POST"])
def closing_get_invoices(**kwargs):
    return _guarded_original(GUARDED[0], kwargs)


@frappe.whitelist(methods=["GET", "POST"])
def closing_make_from_opening(**kwargs):
    return _guarded_original(GUARDED[1], kwargs)


@frappe.whitelist(methods=["GET", "POST"])
def closing_get_cashiers(**kwargs):
    return _guarded_original(GUARDED[2], kwargs)


@frappe.whitelist(methods=["GET", "POST"])
def merge_log_get_pos_invoices(**kwargs):
    return _guarded_original(GUARDED[3], kwargs)


@frappe.whitelist(methods=["GET", "POST"])
def query_report_run(**kwargs):
    return _guarded_original(GUARDED[4], kwargs)


@frappe.whitelist(methods=["GET", "POST"])
def query_report_export_query(**kwargs):
    return _guarded_original(GUARDED[5], kwargs)


@frappe.whitelist(methods=["GET", "POST"])
def prepared_report_make(**kwargs):
    return _guarded_original(GUARDED[6], kwargs)


@frappe.whitelist(methods=["GET", "POST"])
def prepared_report_queued(**kwargs):
    return _guarded_original(GUARDED[7], kwargs)


@frappe.whitelist(methods=["GET", "POST"])
def reportview_export_query(**kwargs):
    return _guarded_original(GUARDED[8], kwargs)


@frappe.whitelist(methods=["GET", "POST"])
def reportview_sidebar_stats(**kwargs):
    return _guarded_original(GUARDED[9], kwargs)


@frappe.whitelist(methods=["GET", "POST"])
def listview_group_by_count(**kwargs):
    return _guarded_original(GUARDED[10], kwargs)


@frappe.whitelist(methods=["GET", "POST"])
def number_card_get_result(**kwargs):
    return _guarded_original(GUARDED[11], kwargs)


@frappe.whitelist(methods=["GET", "POST"])
def number_card_percentage_difference(**kwargs):
    return _guarded_original(GUARDED[12], kwargs)


@frappe.whitelist(methods=["GET", "POST"])
def dashboard_chart_get(**kwargs):
    return _guarded_original(GUARDED[13], kwargs)


@frappe.whitelist(methods=["GET", "POST"])
def reportview_get_stats(**kwargs):
    return _guarded_original(GUARDED[14], kwargs)


@frappe.whitelist(methods=["GET", "POST"])
def reportview_filter_dashboard_data(**kwargs):
    return _guarded_original(GUARDED[15], kwargs)


@frappe.whitelist(methods=["GET", "POST"])
def workflow_state_count(**kwargs):
    return _guarded_original(GUARDED[16], kwargs)


@frappe.whitelist(methods=["GET", "POST"])
def notifications_open_count(**kwargs):
    return _branch_counts(_guarded_original(GUARDED[17], kwargs), kwargs)


def _branch_counts(result, kwargs):
    """Review 9 R9-4: ERPNext counts the documents linked to a document with frappe.get_all (no permission filter) and adds the
    doctype's per-day timeline over all documents. For a branch-restricted user every count is re-counted with frappe.get_list
    (his own branch's documents only) and the timeline is removed."""
    from paris_erp import branch as B

    user = frappe.session.user
    if not isinstance(result, dict) or user in ("Administrator", "Guest") or not B.is_restricted(user):
        return result
    from frappe.desk.notifications import get_filters_for

    name = kwargs.get("name") or (frappe.local.form_dict or {}).get("name")
    count = result.get("count")
    if isinstance(count, dict):
        for entry in count.get("external_links_found") or []:
            dt, field = entry.get("doctype"), entry.get("fieldname")
            if not dt or not field or not name:
                entry["count"] = entry["open_count"] = 0
                continue
            try:
                filters = {field: name}
                entry["count"] = len(frappe.get_list(dt, filters=filters, pluck="name", limit_page_length=100))
                open_filters = get_filters_for(dt)
                entry["open_count"] = len(frappe.get_list(dt, filters=dict(filters, **open_filters), pluck="name", limit_page_length=100)) if open_filters else 0
            except Exception:  # noqa: BLE001  (a doctype the user may not read: no count)
                entry["count"] = entry["open_count"] = 0
        count["external_links_found"] = [e for e in (count.get("external_links_found") or [])]
    result.pop("timeline_data", None)
    return result


@frappe.whitelist(methods=["GET", "POST"])
def data_import_export_count(**kwargs):
    return _guarded_original(GUARDED[18], kwargs)


@frappe.whitelist(methods=["GET", "POST"])
def erpnext_warehouse_stock_value(**kwargs):
    return _guarded_original(GUARDED[19], kwargs)


def _permitted_docs(entry):
    """Review 10 R10-6: keep only the documents the user may read (the branch permission conditions apply) and recount."""
    docs = [d for d in entry.get("docs") or [] if isinstance(d, dict) and d.get("name") and frappe.has_permission(d.get("doctype") or entry.get("doctype"), "read", doc=d["name"])]
    return docs


def _only_permitted(result):
    from paris_erp import branch as B

    user = frappe.session.user
    if not isinstance(result, dict) or user in ("Administrator", "Guest") or not B.is_restricted(user):
        return result
    if isinstance(result.get("docs"), list):        # get_submitted_linked_docs: {"docs": [{"doctype", "name", "docstatus"}], "count": n}
        result["docs"] = _permitted_docs(result)
        result["count"] = len(result["docs"])
        return result
    for dt, entry in list(result.items()):          # linked_with.get: {doctype: {"count", "docs", "hidden_count"}}
        if not isinstance(entry, dict):
            continue
        if isinstance(entry.get("docs"), list):
            entry["docs"] = [d for d in entry["docs"] if not isinstance(d, dict) or not d.get("name") or frappe.has_permission(dt, "read", doc=d["name"])]
            entry["count"] = len(entry["docs"])
        entry.pop("hidden_count", None)
        if "count" in entry and not isinstance(entry.get("docs"), list):
            entry["count"] = 0
    return result


@frappe.whitelist(methods=["GET", "POST"])
def linked_with_get(**kwargs):
    return _only_permitted(_guarded_original(GUARDED[20], kwargs))


@frappe.whitelist(methods=["GET", "POST"])
def linked_with_submitted(**kwargs):
    return _only_permitted(_guarded_original(GUARDED[21], kwargs))


WRAPPERS = dict(zip(GUARDED, ("closing_get_invoices", "closing_make_from_opening", "closing_get_cashiers", "merge_log_get_pos_invoices",
                              "query_report_run", "query_report_export_query", "prepared_report_make", "prepared_report_queued",
                              "reportview_export_query", "reportview_sidebar_stats", "listview_group_by_count",
                              "number_card_get_result", "number_card_percentage_difference", "dashboard_chart_get", "reportview_get_stats", "reportview_filter_dashboard_data", "workflow_state_count", "notifications_open_count", "data_import_export_count", "erpnext_warehouse_stock_value",
                              "linked_with_get", "linked_with_submitted")))


def _make_wrapper(original):
    def wrapper(**kwargs):
        return _guarded_original(original, kwargs)
    wrapper.__name__ = G.wrapper_name(original)
    wrapper.__qualname__ = wrapper.__name__
    wrapper.__module__ = __name__
    return frappe.whitelist(methods=["GET", "POST"])(wrapper)


# Review 7: the balance methods and the chart / card creators, one wrapper each (names from guarded_methods.wrapper_name)
for _m in G.BALANCE_METHODS + G.BRANCH_REFUSED_METHODS + G.DISPATCHER_METHODS + G.ACCESS_WRAPPED:
    globals()[G.wrapper_name(_m)] = _make_wrapper(_m)


# Owner decision D-036: the Company's own figure fields (counts per day of the whole company's transactions, monthly sales totals) are not
# part of any document a non-owner System Manager / Administrator reads through a request (REST, desk form, frappe.client.get): removed
# from the document's dict for them. (Lists / exports naming them are refused in blind.company_wide_guard.)
try:
    from erpnext.setup.doctype.company.company import Company as _ERPNextCompany
except ImportError:  # pragma: no cover
    _ERPNextCompany = frappe.model.document.Document


class PARISCompany(_ERPNextCompany):
    def as_dict(self, *args, **kwargs):
        d = super().as_dict(*args, **kwargs)
        if getattr(frappe.local, "request", None) and blind.owner_only_figures():
            for f in blind.COMPANY_FIGURE_FIELDS:
                d.pop(f, None)
        return d


# T5 (RF5 t1): Frappe's Customize Form writes a changed Custom Field with db_update (update_in_custom_field): no document event runs, so the
# access rule on a Custom Field (D-064 RD-2: a Custom Field of module PARIS ERP is the owner's; D-058: one carrying screen code is the owner's)
# never heard of it, and a System Manager could make the line's salesperson allow-on-submit there. The changed Custom Field is put through the
# same rule as its own save (access_control.guard at "validate": refused, logged or allowed exactly as a Custom Field save) before Frappe writes it.
try:
    from frappe.custom.doctype.customize_form.customize_form import CustomizeForm as _FrappeCustomizeForm
    from frappe.custom.doctype.customize_form.customize_form import docfield_properties as _DOCFIELD_PROPERTIES
    from frappe.custom.doctype.customize_form.customize_form import is_standard_or_system_generated_field as _is_standard
except ImportError:  # pragma: no cover
    _FrappeCustomizeForm, _DOCFIELD_PROPERTIES, _is_standard = frappe.model.document.Document, {}, None


class PARISCustomizeForm(_FrappeCustomizeForm):
    def update_in_custom_field(self, df, i):
        meta_df = frappe.get_meta(self.doc_type).get("fields", {"fieldname": df.fieldname})
        if meta_df and _is_standard is not None and not _is_standard(meta_df[0]):
            from paris_erp import access_control

            # the Custom Field as Frappe is about to write it (the same comparison as update_in_custom_field), checked as its own save would be
            custom_field = frappe.get_doc("Custom Field", meta_df[0].name)
            for prop in _DOCFIELD_PROPERTIES:
                if df.get(prop) != custom_field.get(prop):
                    custom_field.set(prop, df.get(prop))
            if i != 0 and custom_field.insert_after != self.fields[i - 1].fieldname:
                custom_field.insert_after = self.fields[i - 1].fieldname
            access_control.guard(custom_field, "validate")
        return super().update_in_custom_field(df, i)
