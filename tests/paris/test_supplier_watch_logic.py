"""F13 (D-083) supplier price change alert + supplier returns awaiting a credit note: the pure rules (no Frappe). Written before the code."""
import datetime as dt
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "apps", "paris_erp"))

from paris_erp import supplier_watch_logic as L  # noqa: E402

D0 = dt.date(2026, 12, 11)


def line(**kw):
    row = {"base_net_amount": 1000.0, "item_tax_amount": 0.0, "stock_qty": 10.0, "net_rate": 100.0, "conversion_factor": 1.0, "currency": "EGP"}
    row.update(kw)
    return row


# ---------------------------------------------------------------- settings
def test_settings_fields_and_defaults():
    assert L.settings_fields() == ("supplier_price_alert_percent", "supplier_price_require_approval", "supplier_credit_note_days")
    assert L.defaults() == {"supplier_price_alert_percent": 5, "supplier_price_require_approval": 0, "supplier_credit_note_days": 14}
    s = L.read_settings({})
    assert s == {"percent": 5.0, "require_approval": False, "days": 14}


def test_missing_or_blank_setting_is_the_default_not_zero():
    # frappe.db.get_single_value reads a missing numeric row as 0: the raw reader passes None, which is the default
    s = L.read_settings({"supplier_price_alert_percent": None, "supplier_price_require_approval": None, "supplier_credit_note_days": ""})
    assert s == {"percent": 5.0, "require_approval": False, "days": 14}


def test_stored_settings_are_read():
    s = L.read_settings({"supplier_price_alert_percent": "2.5", "supplier_price_require_approval": "1", "supplier_credit_note_days": "30"})
    assert s == {"percent": 2.5, "require_approval": True, "days": 30}


def test_bad_stored_values_fall_back_to_the_bounds_never_off():
    s = L.read_settings({"supplier_price_alert_percent": "-3", "supplier_credit_note_days": "0"})
    assert s["percent"] == 0.0 and s["days"] == 1
    s = L.read_settings({"supplier_price_alert_percent": "500", "supplier_credit_note_days": "99999"})
    assert s["percent"] == 100.0 and s["days"] == 365
    s = L.read_settings({"supplier_price_alert_percent": "abc"})
    assert s["percent"] == 5.0


def test_check_setting_refuses_out_of_range():
    assert L.check_setting("supplier_price_alert_percent", 7.5) == 7.5
    assert L.check_setting("supplier_credit_note_days", 30) == 30
    assert L.check_setting("supplier_price_require_approval", 1) == 1
    for f, v in (("supplier_price_alert_percent", -1), ("supplier_price_alert_percent", 101), ("supplier_credit_note_days", 0),
                 ("supplier_credit_note_days", 366), ("supplier_price_require_approval", 2), ("supplier_price_alert_percent", "x")):
        with pytest.raises(ValueError):
            L.check_setting(f, v)


# ---------------------------------------------------------------- what is compared
def test_unit_cost_is_per_stock_unit_net_of_discounts_in_company_currency():
    u = L.unit_costs(line(base_net_amount=1200.0, stock_qty=12.0, net_rate=1200.0, conversion_factor=12.0))
    assert u == {"base": 100.0, "txn": 100.0, "currency": "EGP"}


def test_valuation_taxes_are_part_of_the_cost():
    u = L.unit_costs(line(base_net_amount=1000.0, item_tax_amount=100.0))
    assert u["base"] == 110.0 and u["txn"] == 100.0


def test_no_quantity_no_cost():
    assert L.unit_costs(line(stock_qty=0)) is None
    assert L.unit_costs(line(stock_qty=-2)) is None


def test_small_change_is_not_flagged_and_the_threshold_is_strict():
    old, new = L.unit_costs(line()), L.unit_costs(line(base_net_amount=1050.0, net_rate=105.0))
    assert L.compare(new, old, 5.0, 10.0) is None            # exactly 5 %: "more than" 5 % only
    new = L.unit_costs(line(base_net_amount=1051.0, net_rate=105.1))
    f = L.compare(new, old, 5.0, 10.0)
    assert f and f["old_rate"] == 100.0 and f["new_rate"] == 105.1 and f["percent"] == pytest.approx(5.1)


def test_flagged_figures_and_qty_impact():
    old, new = L.unit_costs(line()), L.unit_costs(line(base_net_amount=1100.0, net_rate=110.0))
    f = L.compare(new, old, 5.0, 7.0)
    assert f["difference"] == pytest.approx(10.0) and f["percent"] == pytest.approx(10.0) and f["qty_impact"] == pytest.approx(70.0)
    assert f["compared_in"] == "company currency"


def test_a_lower_price_is_flagged_too():
    old, new = L.unit_costs(line()), L.unit_costs(line(base_net_amount=800.0, net_rate=80.0))
    f = L.compare(new, old, 5.0, 10.0)
    assert f and f["percent"] == pytest.approx(-20.0) and f["qty_impact"] == pytest.approx(-200.0)


def test_same_foreign_currency_is_compared_in_that_currency_too():
    # the exchange rate typed on the invoice was lowered so that the company-currency price looks unchanged: the dollar price rose 10 %
    old = L.unit_costs(line(base_net_amount=1000.0, net_rate=2.0, currency="USD"))
    new = L.unit_costs(line(base_net_amount=1000.0, net_rate=2.2, currency="USD"))
    f = L.compare(new, old, 5.0, 10.0)
    assert f and f["compared_in"] == "USD" and f["percent"] == pytest.approx(10.0)
    # and the company currency still counts when the dollar price is the same (the rate itself moved)
    new2 = L.unit_costs(line(base_net_amount=1100.0, net_rate=2.0, currency="USD"))
    f2 = L.compare(new2, old, 5.0, 10.0)
    assert f2 and f2["compared_in"] == "company currency"


def test_different_currencies_compare_in_company_currency_only():
    old = L.unit_costs(line(base_net_amount=1000.0, net_rate=100.0, currency="EGP"))
    new = L.unit_costs(line(base_net_amount=1000.0, net_rate=2.0, currency="USD"))
    assert L.compare(new, old, 5.0, 10.0) is None


def test_zero_old_price_flags_any_positive_price():
    old = L.unit_costs(line(base_net_amount=0.0, net_rate=0.0))
    new = L.unit_costs(line())
    f = L.compare(new, old, 5.0, 10.0)
    assert f and f["percent"] is None


def test_basis_order_item_then_supplier_code_then_style():
    assert L.BASES == ("item", "supplier code", "style")
    hist = [{"item_code": "V2", "base": 1}, {"item_code": "B", "base": 2}, {"item_code": "A", "base": 3}]
    assert L.pick_last(hist, {"item": {"A"}, "supplier code": {"B"}, "style": {"V2"}})[0] == "item"
    assert L.pick_last(hist, {"item": {"Z"}, "supplier code": {"B"}, "style": {"V2"}})[0] == "supplier code"
    assert L.pick_last(hist, {"item": {"Z"}, "supplier code": set(), "style": {"V2"}})[0] == "style"
    assert L.pick_last(hist, {"item": {"Z"}, "supplier code": set(), "style": set()}) == (None, None)
    # the history is newest first: the first matching row is the last purchase
    assert L.pick_last([{"item_code": "A", "n": 1}, {"item_code": "A", "n": 2}], {"item": {"A"}})[1]["n"] == 1


# ---------------------------------------------------------------- approvals are bound to the exact figures
def fp(**kw):
    parts = {"doctype": "Purchase Invoice", "name": "PI-1", "creation": "2026-12-11 10:00:00", "row": "r1", "item_code": "A", "supplier": "S",
             "company": "C", "currency": "EGP", "conversion_rate": 1.0, "base": 110.0, "txn": 110.0, "stock_qty": 10.0, "uom": "Nos"}
    parts.update(kw)
    return L.fingerprint(parts)


def test_fingerprint_changes_with_any_figure_or_identity():
    base = fp()
    assert base == fp() and len(base) == 40
    for kw in ({"base": 110.01}, {"txn": 111}, {"stock_qty": 11}, {"name": "PI-1-1"}, {"creation": "2026-12-11 10:00:01"}, {"row": "r2"},
               {"item_code": "B"}, {"supplier": "S2"}, {"currency": "USD"}, {"conversion_rate": 1.1}, {"uom": "Box"}, {"company": "C2"}):
        assert fp(**kw) != base, kw


def test_fingerprint_ignores_float_noise():
    assert fp(base=110.000000001) == fp(base=110.0)


# ---------------------------------------------------------------- returns awaiting a credit note
def ret(name, days_ago, value, supplier="S", branch="WA"):
    return {"name": name, "supplier": supplier, "posting_date": D0 - dt.timedelta(days=days_ago), "value": value, "branch": branch}


def test_awaiting_after_n_days_with_value_and_age():
    rows = L.awaiting([ret("R1", 20, 500.0), ret("R2", 3, 400.0)], linked={}, claimed=set(), days=14, today=D0)
    assert [r["name"] for r in rows] == ["R1"]
    assert rows[0]["age"] == 20 and rows[0]["value"] == 500.0 and rows[0]["remaining"] == 500.0 and rows[0]["matched"] == 0.0


def test_exactly_n_days_is_awaiting():
    assert [r["name"] for r in L.awaiting([ret("R1", 14, 10.0)], {}, set(), 14, D0)] == ["R1"]
    assert L.awaiting([ret("R1", 13, 10.0)], {}, set(), 14, D0) == []


def test_linked_debit_note_clears_it_partial_leaves_the_rest():
    rows = L.awaiting([ret("R1", 20, 500.0), ret("R2", 20, 400.0)], linked={"R1": 500.0, "R2": 100.0}, claimed=set(), days=14, today=D0)
    assert [(r["name"], r["remaining"]) for r in rows] == [("R2", 300.0)]


def test_rounding_tolerance():
    assert L.awaiting([ret("R1", 20, 500.0)], {"R1": 499.7}, set(), 14, D0) == []
    assert L.awaiting([ret("R1", 20, 500.0)], {"R1": 499.0}, set(), 14, D0)


def test_claimed_by_hand_clears_it():
    assert L.awaiting([ret("R1", 20, 500.0)], {}, {"R1"}, 14, D0) == []


def test_oldest_first():
    rows = L.awaiting([ret("R1", 15, 1.0), ret("R2", 40, 1.0), ret("R3", 20, 1.0)], {}, set(), 14, D0)
    assert [r["name"] for r in rows] == ["R2", "R3", "R1"]


# ---------------------------------------------------------------- who sees a row (fixed guards first)
def viewer(**kw):
    v = {"owner": False, "fixed_out": False, "may_view": True, "sees_cost": True, "chain": True, "branches": set()}
    v.update(kw)
    return v


def test_owner_sees_everything():
    assert L.visible({"kind": "Price Change", "branch": None}, viewer(owner=True, sees_cost=False, chain=False))


def test_fixed_out_or_no_rule_sees_nothing():
    for v in (viewer(fixed_out=True), viewer(may_view=False)):
        assert not L.visible({"kind": "Awaiting Credit Note", "branch": "WA"}, v)


def test_price_rows_only_for_who_sees_cost():
    assert L.visible({"kind": "Price Change", "branch": "WA"}, viewer())
    assert not L.visible({"kind": "Price Change", "branch": "WA"}, viewer(sees_cost=False))
    assert not L.visible({"kind": "Landed Cost", "branch": "WA"}, viewer(sees_cost=False))
    assert L.visible({"kind": "Awaiting Credit Note", "branch": "WA"}, viewer(sees_cost=False))


def test_branch_restricted_sees_his_branches_only():
    v = viewer(sees_cost=False, chain=False, branches={"WA"})
    assert L.visible({"kind": "Awaiting Credit Note", "branch": "WA"}, v)
    assert not L.visible({"kind": "Awaiting Credit Note", "branch": "WB"}, v)
    assert not L.visible({"kind": "Awaiting Credit Note", "branch": None}, v)


def test_cost_kinds():
    assert L.COST_KINDS == ("Price Change", "Landed Cost") and L.RETURN_KIND == "Awaiting Credit Note"


# ---------------------------------------------------------------- messages: counts only (other staff can read pending WhatsApp messages)
def test_owner_messages_carry_no_figures():
    m = L.price_message("ACC-PINV-0001", 2, blocked=True)
    assert "ACC-PINV-0001" in m and "2" in m and "موافقة" in m
    m = L.credit_message(3, 14)
    assert "3" in m and "14" in m
    assert L.credit_message(0, 14) is None


def test_note_on_the_document():
    n = L.document_note([{"item_code": "A", "old_rate": 100.0, "new_rate": 110.0, "percent": 10.0, "basis": "item", "approved": False}], True)
    assert "A" in n and "100" in n and "110" in n and "+10.0%" in n and "موافقة" in n
    assert L.document_note([], True) == ""


def test_note_left_on_the_document_has_no_figure():
    # D-099: the document's own note is read by whoever reads the document: no price, no percent, no count
    f = [{"item_code": "A1", "old_rate": 100.0, "new_rate": 110.0, "percent": 10.0, "basis": "item", "approved": False}]
    for req in (True, False):
        n = L.flag_note(f * 3, req)
        assert n and not any(ch.isdigit() for ch in n)
    assert "موافقة" in L.flag_note(f, True) and "متوافق" in L.flag_note([dict(f[0], approved=True)], True)
    assert L.flag_note([], True) == ""


# ---------------------------------------------------------------- Fable review (11 Dec): written before the fixes
def test_return_lines_with_a_positive_quantity_are_checked():
    # ERPNext checks a return's lines only when return_against is set: a "return" with +qty is a purchase in disguise
    lines = [{"item_code": "A", "stock_qty": 2.0}, {"item_code": "B", "stock_qty": -3.0}, {"item_code": "", "stock_qty": 1.0},
             {"item_code": "C", "stock_qty": 0}]
    assert [ln["item_code"] for ln in L.lines_to_check(lines)] == ["A"]


def test_currency_switch_is_flagged_even_at_the_same_company_price():
    old = L.unit_costs(line(base_net_amount=1000.0, net_rate=100.0, currency="EGP"))
    new = L.unit_costs(line(base_net_amount=1000.0, net_rate=2.0, currency="USD"))
    f = L.finding(new, old, 5.0, 10.0)
    assert f and f["compared_in"] == L.CURRENCY_CHANGED and f["reason"] == "currency_changed"
    assert abs(f["old_rate"] - 100.0) < 1e-6 and abs(f["new_rate"] - 100.0) < 1e-6 and f["qty_impact"] == 0


def test_currency_switch_with_a_price_rise_keeps_the_price_figures():
    old = L.unit_costs(line(base_net_amount=1000.0, net_rate=100.0, currency="EGP"))
    new = L.unit_costs(line(base_net_amount=1200.0, net_rate=2.4, currency="USD"))
    f = L.finding(new, old, 5.0, 10.0)
    assert f and f["reason"] == "currency_changed" and abs(f["percent"] - 20.0) < 1e-6


def test_same_currency_close_price_no_finding_positive_control():
    old = L.unit_costs(line(base_net_amount=1000.0, net_rate=100.0))
    new = L.unit_costs(line(base_net_amount=1020.0, net_rate=102.0))
    assert L.finding(new, old, 5.0, 10.0) is None
    f = L.finding(L.unit_costs(line(base_net_amount=1200.0, net_rate=120.0)), old, 5.0, 10.0)
    assert f and f.get("reason") == "price_changed"


def jrow(**kw):
    r = {"account_type": "Payable", "party_type": "Supplier", "party": "S", "debit": 0.0, "credit": 0.0, "reference_type": None,
         "reference_name": None}
    r.update(kw)
    return r


def test_credit_note_journal_entry_net_debit_to_the_supplier():
    rows = [jrow(debit=100.0), jrow(account_type="", party_type=None, party=None, credit=100.0)]
    assert L.journal_credit(rows, "S") == (100.0, None)


def test_payment_journal_entry_is_no_credit_note():
    rows = [jrow(debit=100.0), jrow(account_type="Cash", party_type=None, party=None, credit=100.0)]
    amt, why = L.journal_credit(rows, "S")
    assert amt is None and why == "bank or cash leg"
    rows = [jrow(debit=100.0), jrow(account_type="Bank", party_type=None, party=None, credit=100.0)]
    assert L.journal_credit(rows, "S")[0] is None


def test_self_cancelling_journal_entry_gives_nothing_back():
    rows = [jrow(debit=100.0), jrow(credit=100.0)]
    amt, why = L.journal_credit(rows, "S")
    assert amt is None and why == "nothing given back"


def test_journal_entry_allocated_against_an_invoice_or_order_is_refused():
    for ref in ("Purchase Invoice", "Purchase Order"):
        rows = [jrow(debit=100.0, reference_type=ref, reference_name="X-1"), jrow(account_type="", party_type=None, party=None, credit=100.0)]
        amt, why = L.journal_credit(rows, "S")
        assert amt is None and why == "allocated against an invoice or order"


def test_journal_entry_for_another_supplier_gives_nothing():
    rows = [jrow(party="T", debit=100.0), jrow(account_type="", party_type=None, party=None, credit=100.0)]
    assert L.journal_credit(rows, "S")[0] is None


def test_non_valuation_charges_rise_is_flagged():
    f = L.charges_finding(new_charges=40.0, new_net=100.0, old_charges=0.0, old_net=100.0, percent=5.0)
    assert f and f["compared_in"] == L.CHARGES and abs(f["new_rate"] - 40.0) < 1e-6 and abs(f["old_rate"]) < 1e-6
    assert abs(f["qty_impact"] - 40.0) < 1e-6


def test_small_charges_change_not_flagged_positive_control():
    assert L.charges_finding(new_charges=2.0, new_net=100.0, old_charges=0.0, old_net=100.0, percent=5.0) is None
    assert L.charges_finding(new_charges=0.0, new_net=100.0, old_charges=30.0, old_net=100.0, percent=5.0) is None   # a fall is not a hidden rise
    assert L.charges_finding(new_charges=40.0, new_net=0.0, old_charges=0.0, old_net=100.0, percent=5.0) is None


def test_old_return_outside_the_window_is_never_resolved_as_cancelled():
    assert L.close_reason(in_window=False, submitted=True, covered=False) is None
    assert L.close_reason(in_window=False, submitted=False, covered=False) == "return cancelled"
    assert L.close_reason(in_window=True, submitted=True, covered=True) == "debit note made from the return"
    assert L.close_reason(in_window=True, submitted=True, covered=False) is None
