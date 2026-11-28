"""Shift open / summary / close for the PARIS cashier screen (docs/PARIS_POS_UI.md, "Contract gap: shift").

docs/PARIS_POS_API.md has no shift methods: bootstrap only reports `open_shift`. These three thin methods reuse the
contract's own checks (`pos._profile`, `pos._open_shift`, `[CODE]` errors) and ERPNext's / paris_erp's own numbers:
- open_shift submits a POS Opening Entry the way ERPNext's create_opening_voucher does (normal permissions: the
  cashier needs the roles ERPNext asks for, Sales Manager in v16.60.0).
- shift_summary and close_shift compute the expected amounts with cash_difference._server_numbers, the very function
  the PARIS closing check runs in before_submit (opening + invoice payments net of change + cash moves + gift-card
  cash), so the amount the screen shows is the amount the server accepts.
- close_shift submits a POS Closing Entry with the counted amounts; the paris_erp hooks post any cash difference."""
import json

import frappe
from frappe.utils import cint, flt, now_datetime, today

from paris_erp.api import pos
from paris_erp import cash_difference


def _counted(value):
    if isinstance(value, dict):
        return value
    try:
        data = json.loads(value or "{}")
    except ValueError:
        pos.fail("BAD_PAYLOAD", "counted is not valid JSON")
    if not isinstance(data, dict):
        pos.fail("BAD_PAYLOAD", "counted must be a JSON object {mode_of_payment: amount}")
    return data


@frappe.whitelist(methods=["POST"])
def open_shift(pos_profile: str, opening_cash: str | float | None = 0):
    profile = pos._profile(pos_profile)
    pos._check_invoice_type()
    amount = flt(opening_cash)
    if amount < 0:
        pos.fail("BAD_PAYLOAD", "the opening cash cannot be negative")
    current = pos._open_shift(profile, required=False)
    if current:
        same = current.user == frappe.session.user and str(current.period_start_date)[:10] == today()
        if same:
            return {"status": "existing", "shift": current.name, "period_start_date": str(current.period_start_date)}
        pos.fail("SHIFT_OPEN_ELSEWHERE", f"shift {current.name} of {current.user} is still open on {profile.name}; close it first")
    cash_mode = pos._cash_mode(profile, pos._mode_types(profile))
    doc = frappe.get_doc({
        "doctype": "POS Opening Entry", "period_start_date": now_datetime(), "posting_date": today(), "user": frappe.session.user,
        "pos_profile": profile.name, "company": profile.company,
        "balance_details": [{"mode_of_payment": p.mode_of_payment, "opening_amount": amount if p.mode_of_payment == cash_mode else 0}
                            for p in profile.payments],
    })
    doc.submit()
    return {"status": "created", "shift": doc.name, "period_start_date": str(doc.period_start_date)}


def _closing_doc(profile, shift):
    from erpnext.accounts.doctype.pos_closing_entry.pos_closing_entry import get_session_invoices

    end = now_datetime()
    invoices = [i for i in get_session_invoices(shift.period_start_date, end, profile.name, frappe.session.user)
                if i.get("doctype", "Sales Invoice") == "Sales Invoice"]
    doc = frappe.get_doc({
        "doctype": "POS Closing Entry", "pos_opening_entry": shift.name, "period_start_date": shift.period_start_date,
        "period_end_date": end, "posting_date": today(), "company": profile.company, "pos_profile": profile.name,
        "user": frappe.session.user,
        "grand_total": sum(flt(i.grand_total) for i in invoices), "net_total": sum(flt(i.net_total) for i in invoices),
        "total_quantity": sum(flt(i.total_qty) for i in invoices),
        "sales_invoices": [{"sales_invoice": i.name, "posting_date": i.posting_date, "customer": i.customer, "grand_total": i.grand_total,
                            "is_return": i.is_return, "return_against": i.return_against} for i in invoices],
    })
    precision = cash_difference._precision(profile.company)
    opening, expected = cash_difference._server_numbers(doc, precision)
    return doc, invoices, opening, expected, precision


def _summary(profile, shift):
    doc, invoices, opening, expected, _p = _closing_doc(profile, shift)
    from paris_erp.drawer import drawer_extras

    return {"shift": shift.name, "period_start_date": str(shift.period_start_date), "user": shift.user,
            "invoice_count": len([i for i in invoices if not cint(i.is_return)]),
            "return_count": len([i for i in invoices if cint(i.is_return)]),
            "grand_total": flt(sum(flt(i.grand_total) for i in invoices), 2),
            "opening": opening, "extras": drawer_extras(shift.name), "expected": expected}


@frappe.whitelist(methods=["POST", "GET"])
def shift_summary(pos_profile: str):
    profile = pos._profile(pos_profile)
    shift = pos._open_shift(profile)
    return _summary(profile, shift)


@frappe.whitelist(methods=["POST"])
def close_shift(pos_profile: str, counted: str):
    """counted: JSON {mode_of_payment: amount counted in the drawer}. A mode left out is taken as its expected amount
    (card and gift-card totals are not counted in a drawer)."""
    profile = pos._profile(pos_profile)
    shift = pos._open_shift(profile)
    counted = _counted(counted)
    for mode, value in counted.items():
        if flt(value) < 0:
            pos.fail("BAD_PAYLOAD", f"counted amount for {mode} cannot be negative")
    doc, _inv, opening, expected, precision = _closing_doc(profile, shift)
    modes = list(dict.fromkeys(list(opening) + list(expected)))
    doc.set("payment_reconciliation", [
        {"mode_of_payment": m, "opening_amount": flt(opening.get(m), precision), "expected_amount": flt(expected.get(m), precision),
         "closing_amount": flt(counted[m], precision) if m in counted else flt(expected.get(m), precision),
         "difference": flt((flt(counted[m]) if m in counted else flt(expected.get(m))) - flt(expected.get(m)), precision)}
        for m in modes])
    doc.insert()
    doc.submit()
    doc.reload()
    return {"closing_entry": doc.name, "shift": shift.name, "cash_difference_je": doc.get(cash_difference.CLOSING_LINK),
            "rows": [{"mode_of_payment": r.mode_of_payment, "expected": flt(r.expected_amount), "counted": flt(r.closing_amount),
                      "difference": flt(r.difference)} for r in doc.payment_reconciliation]}
