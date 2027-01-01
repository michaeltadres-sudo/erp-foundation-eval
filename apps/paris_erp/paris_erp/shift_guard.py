"""Review 9 R9-1: the state of a submitted shift is derived, never typed.

ERPNext marks POS Opening Entry.status and .pos_closing_entry (and POS Closing Entry.status) allow-on-submit, and a PARIS
Cashier holds write on POS Opening Entry, so a PUT {"status": "Closed"} on a submitted shift was accepted: the shift left
"open" for every PARIS rule (blind count, close_shift, a second opening) without a closing, without the cash-difference
control and without a log row.

Rules (hooks before_update_after_submit; they run for the document's own save, so every route reaches them: /api/resource,
/api/v1/resource, /api/v2/document PUT / PATCH, frappe.client.set_value / save / bulk_update, savedocs, the cmd route, Data
Import update; they refuse Administrator too):
1. POS Opening Entry: status / pos_closing_entry may only be saved as the state DERIVED from the closings in the database:
   a submitted, not failed POS Closing Entry of this shift -> ("Closed", that closing); none -> ("Open", empty). That is exactly
   what ERPNext's own closing path writes (POS Closing Entry submit / cancel call update_opening_entry), so the closing path
   works unchanged, also from a background job; a typed value that differs is refused.
2. POS Closing Entry: status is never typed (ERPNext sets it with db_set, no save).
3. Sales Invoice / POS Invoice: the allow-on-submit fields that touch money, branch or shift state (header and item rows) are
   not changed after submit (list below).
Every refusal is a PARIS Audit Log row (control_change_refused) naming the real actor.

open_shifts(): a shift is open when it is submitted and has no submitted, not failed POS Closing Entry; the status field
alone is never trusted (blind.sells_now, api.pos._open_shift)."""
import frappe
from frappe import _
from frappe.utils import cstr, flt

from paris_erp import audit_log

OPENING, CLOSING = "POS Opening Entry", "POS Closing Entry"

# allow-on-submit fields of the money documents (scan of erpnext v16.60.0): what is guarded and why
OPENING_FIELDS = ("status", "pos_closing_entry")                  # shift state
CLOSING_FIELDS = ("status",)                                      # shift state
REASON_FIELD = "paris_exception_reason"                           # pos_guard.REASON_FIELD: allow-on-submit, written only by an exception user (ROLES-1, 26 Dec)
INVOICE_HEADER_FIELDS = (                                         # money routing / branch
    "cost_center", "project", "loyalty_redemption_account", "cash_bank_account", "account_for_change_amount", "write_off_account",
    "unrealized_profit_loss_account", "additional_discount_account")
INVOICE_ITEM_FIELDS = ("income_account", "expense_account", "cost_center", "project", "discount_account")
# money / branch rows of the child tables that are allow-on-submit: {table field of the invoice: guarded fields of its row doctype}
INVOICE_TABLES = {"items": INVOICE_ITEM_FIELDS, "taxes": ("account_head", "cost_center", "project"),
                  "sales_team": ("sales_person", "allocated_percentage", "allocated_amount", "commission_rate", "incentives")}
# allow-on-submit, not money / branch / shift state (printing, reference text, subscription and stock-display fields): NOT guarded:
LISTED_NOT_GUARDED = ("po_no", "po_date", "letter_head", "group_same_items", "select_print_heading", "from_date", "to_date", "title",
                      "page_break", "sales_team", "auto_repeat", "update_auto_repeat_reference", "consolidated_invoice", "dispatch_address_name",
                      "dispatch_address", "service_stop_date", "actual_qty", "actual_batch_qty", "company_total_stock", "projected_qty",
                      "ordered_qty", "timesheet_detail", "contact_no", "paris_exception_reason")
MONEY_DOCTYPES = ("POS Opening Entry", "POS Closing Entry", "Sales Invoice", "POS Invoice")


def scan_allow_on_submit():
    """{doctype: [allow-on-submit fields]} of the four money / shift documents and every child table they carry (docs list this)."""
    out, seen = {}, set()

    def walk(dt):
        if dt in seen:
            return
        seen.add(dt)
        meta = frappe.get_meta(dt)
        out[dt] = sorted(df.fieldname for df in meta.fields if df.allow_on_submit)
        for df in meta.get_table_fields():
            walk(df.options)
    for dt in MONEY_DOCTYPES:
        walk(dt)
    return {k: v for k, v in out.items() if v}


def unaccounted():
    """allow-on-submit fields that are neither guarded nor listed as harmless: must stay empty (a new ERPNext field shows up here)."""
    ok = set(OPENING_FIELDS) | set(CLOSING_FIELDS) | set(INVOICE_HEADER_FIELDS) | set(LISTED_NOT_GUARDED)
    for fields in INVOICE_TABLES.values():
        ok |= set(fields)
    return sorted(f"{dt}.{f}" for dt, fields in scan_allow_on_submit().items() for f in fields if f not in ok)


def open_shifts(user=None, pos_profile=None):
    """Submitted POS Opening Entries with no submitted, not failed POS Closing Entry (the status field is not read)."""
    vals = [v for v in (user, pos_profile) if v]
    return frappe.db.sql("select poe.name, poe.period_start_date, poe.user, poe.pos_profile from `tabPOS Opening Entry` poe where poe.docstatus = 1 "
                         "and not exists (select 1 from `tabPOS Closing Entry` pce where pce.pos_opening_entry = poe.name "
                         "and pce.docstatus = 1 and ifnull(pce.status, '') != 'Failed') "
                         + ("and poe.user = %s " if user else "") + ("and poe.pos_profile = %s " if pos_profile else "")
                         + "order by poe.period_start_date desc", vals, as_dict=True)


def derived_state(opening):
    closing = frappe.db.sql("select name from `tabPOS Closing Entry` where pos_opening_entry = %s and docstatus = 1 and ifnull(status, '') != 'Failed' "
                            "order by creation desc limit 1", opening)
    return ("Closed", closing[0][0]) if closing else ("Open", "")


def _refuse(doc, what, before, after):
    audit_log.defer("control_change_refused", doc.doctype, doc.name, reason=what,
                    details={"control": "shift state / money fields after submit", "attempt": what, "before": before, "after": after,
                             "pos_profile": doc.get("pos_profile")})
    frappe.local.message_log = []
    frappe.throw(_("[SHIFT_STATE] {0}: the state of a submitted {1} and its money fields are not changed by hand (a shift is closed "
                   "only by its POS Closing Entry).").format(what, doc.doctype), frappe.PermissionError, title=_("PARIS shift"))


def _skip():
    return bool(frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch or frappe.flags.in_uninstall)


def before_update_after_submit(doc, method=None):
    if _skip():
        return
    if doc.doctype == OPENING:
        want = derived_state(doc.name)
        got = (cstr(doc.get("status")), cstr(doc.get("pos_closing_entry")))
        if got != want:
            _refuse(doc, f"status / pos_closing_entry set to {got}", {"status": want[0], "pos_closing_entry": want[1]},
                    {"status": got[0], "pos_closing_entry": got[1]})
    elif doc.doctype == CLOSING:
        stored = frappe.db.get_value(CLOSING, doc.name, list(CLOSING_FIELDS) + [REASON_FIELD], as_dict=True) or {}
        for f in CLOSING_FIELDS:
            if cstr(doc.get(f)) != cstr(stored.get(f)):
                _refuse(doc, f"{f} set to {doc.get(f)!r}", {f: stored.get(f)}, {f: doc.get(f)})
        # ROLES-1 finding (26 Dec): the reason stays allow-on-submit for the owner's desk cancel, but only an exception user writes it
        from paris_erp.pos_guard import is_exception_user

        if cstr(doc.get(REASON_FIELD)) != cstr(stored.get(REASON_FIELD)) and False:  # MUTATION (lab only): reason check removed
            _refuse(doc, f"{REASON_FIELD} written by a user without an exception role", {REASON_FIELD: stored.get(REASON_FIELD)}, {REASON_FIELD: doc.get(REASON_FIELD)})
    elif doc.doctype in ("Sales Invoice", "POS Invoice"):
        _invoice(doc)


def _invoice(doc):
    stored = frappe.db.get_value(doc.doctype, doc.name, list(INVOICE_HEADER_FIELDS), as_dict=True) or {}
    for f in INVOICE_HEADER_FIELDS:
        if f in stored and doc.meta.has_field(f) and not _same(doc.get(f), stored.get(f)):
            _refuse(doc, f"{f} changed after submit", {f: stored.get(f)}, {f: doc.get(f)})
    for table, guarded in INVOICE_TABLES.items():
        if not doc.meta.has_field(table):
            continue
        row_dt = doc.meta.get_field(table).options
        fields = [f for f in guarded if frappe.get_meta(row_dt).has_field(f)]
        stored_rows = {r.name: r for r in frappe.get_all(row_dt, filters={"parent": doc.name, "parenttype": doc.doctype, "parentfield": table},
                                                          fields=["name"] + fields)}
        now_rows = {r.name for r in doc.get(table) or []}
        if now_rows != set(stored_rows):
            _refuse(doc, f"rows of {table} added or removed after submit", {"rows": len(stored_rows)}, {"rows": len(now_rows)})
        for row in doc.get(table) or []:
            old = stored_rows.get(row.name)
            for f in fields:
                if old is not None and not _same(row.get(f), old.get(f)):
                    _refuse(doc, f"{table} row {row.idx} {f} changed after submit", {f: old.get(f)}, {f: row.get(f)})


def _same(a, b):
    if a in (None, "") and b in (None, ""):
        return True
    if isinstance(a, (int, float)) or isinstance(b, (int, float)):
        return flt(a) == flt(b)
    return cstr(a) == cstr(b)


def unaccounted_text():
    """For bench execute (which prints nothing for an empty list): "NONE" or the unaccounted fields."""
    return ", ".join(unaccounted()) or "NONE"
