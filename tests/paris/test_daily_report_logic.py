"""T3 daily branch report: the pure arithmetic of paris_erp/daily_report_logic.py (no Frappe).
Run: python3 -m pytest -q tests/paris/test_daily_report_logic.py
Each control check has a case that makes it fire and a case that keeps it quiet (lesson of the F9 / F11 reviews)."""
import datetime
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"))
from paris_erp import daily_report_logic as L  # noqa: E402

DAY = datetime.date(2026, 12, 12)


def inv(name, total, is_return=0, discount=0.0, rounded=None):
    return {"name": name, "grand_total": total, "rounded_total": total if rounded is None else rounded, "is_return": is_return,
            "discount_amount": discount}


def line(parent, code, qty, rate, plr=None, name=None):
    return {"parent": parent, "item_code": code, "item_name": (name or code), "qty": qty, "rate": rate,
            "price_list_rate": rate if plr is None else plr, "amount": qty * rate}


def closing(name, rows, user="c@example.com"):
    return {"name": name, "user": user, "rows": [{"mode_of_payment": m, "expected_amount": e, "closing_amount": c} for m, e, c in rows]}


def build(**kw):
    args = dict(branch="WH-A", day=DAY, invoices=[], items=[], payments=[], closings=[], open_shifts=[], out_of_stock=[], events={},
                pending_moves=0)
    args.update(kw)
    return L.build(**args)


def codes(report):
    return [a["code"] for a in report["alerts"]]


# ---------------------------------------------------------------- sales and returns
def test_sales_and_returns_are_separated():
    r = build(invoices=[inv("S1", 180), inv("S2", 50), inv("R1", -90, is_return=1)])
    s = r["sales"]
    assert (s["count"], s["total"], s["returns_count"], s["returns_total"], s["net_total"]) == (2, 230.0, 1, 90.0, 140.0)
    assert s["average"] == 115.0


def test_rounded_total_is_what_the_drawer_takes():
    r = build(invoices=[inv("S1", 99.6, rounded=100), inv("R1", -49.6, is_return=1, rounded=-50)])
    assert (r["sales"]["total"], r["sales"]["returns_total"], r["sales"]["net_total"]) == (100.0, 50.0, 50.0)


def test_no_sales_gives_zeros_and_an_info_alert():
    r = build()
    assert r["sales"] == {"count": 0, "total": 0.0, "returns_count": 0, "returns_total": 0.0, "net_total": 0.0, "average": 0.0}
    assert "NO_SALES" in codes(r)


def test_no_sales_alert_quiet_when_there_are_sales():
    assert "NO_SALES" not in codes(build(invoices=[inv("S1", 10)]))


# ---------------------------------------------------------------- discounts
def test_discounts_line_and_invoice_level_on_sales_only():
    invoices = [inv("S1", 180, discount=5), inv("S2", 50), inv("R1", -90, is_return=1, discount=3)]
    items = [line("S1", "A", 2, 90, plr=100), line("S2", "B", 1, 50), line("R1", "A", -1, 90, plr=100)]
    d = build(invoices=invoices, items=items)["discounts"]
    assert (d["lines"], d["invoice"], d["total"], d["invoices_with_discount"]) == (20.0, 5.0, 25.0, 1)


def test_price_above_list_is_not_a_negative_discount():
    d = build(invoices=[inv("S1", 120)], items=[line("S1", "A", 1, 120, plr=100)])["discounts"]
    assert d["total"] == 0.0 and d["invoices_with_discount"] == 0


# ---------------------------------------------------------------- payment methods
def test_payments_sorted_by_amount_with_total():
    p = build(payments=[{"mode_of_payment": "Cash", "amount": 140}, {"mode_of_payment": "Card", "amount": 300},
                        {"mode_of_payment": "Cash", "amount": 10}])["payments"]
    assert p["rows"] == [{"mode": "Card", "amount": 300.0}, {"mode": "Cash", "amount": 150.0}]
    assert p["total"] == 450.0


# ---------------------------------------------------------------- top items
def test_top_items_by_quantity_from_sales_only():
    invoices = [inv("S1", 0), inv("S2", 0), inv("R1", 0, is_return=1)]
    items = [line("S1", "A", 2, 10), line("S2", "A", 1, 10), line("S1", "B", 5, 1), line("S2", "C", 1, 99), line("R1", "C", -9, 99)]
    top = build(invoices=invoices, items=items)["top_items"]
    assert [t["item_code"] for t in top] == ["B", "A", "C"]
    assert top[1] == {"item_code": "A", "item_name": "A", "qty": 3.0, "amount": 30.0}


def test_top_items_limited():
    invoices = [inv("S1", 0)]
    items = [line("S1", f"I{n:02d}", n + 1, 1) for n in range(12)]
    assert len(build(invoices=invoices, items=items)["top_items"]) == L.TOP_N


def test_top_items_tie_is_stable():
    invoices = [inv("S1", 0)]
    items = [line("S1", "Z", 1, 5), line("S1", "Y", 1, 5)]
    assert [t["item_code"] for t in build(invoices=invoices, items=items)["top_items"]] == ["Y", "Z"]


# ---------------------------------------------------------------- the drawer: expected vs counted
def test_drawer_difference_recomputed_from_expected_and_counted():
    r = build(closings=[closing("CL1", [("Cash", 1000, 993), ("Card", 300, 300)])])
    d = r["drawer"]
    assert d["by_mode"]["Cash"] == {"expected": 1000.0, "counted": 993.0, "difference": -7.0}
    assert d["difference_total"] == -7.0
    assert d["closings"][0]["rows"][0] == {"mode": "Cash", "expected": 1000.0, "counted": 993.0, "difference": -7.0}


def test_drawer_difference_alert_fires_per_closing():
    r = build(closings=[closing("CL1", [("Cash", 1000, 993)]), closing("CL2", [("Cash", 50, 51)])])
    diffs = [a for a in r["alerts"] if a["code"] == "DRAWER_DIFF"]
    assert len(diffs) == 2 and diffs[0]["level"] == "red" and "CL1" in diffs[0]["text"] and "CL2" in diffs[1]["text"]


def test_drawer_alert_quiet_within_tolerance():
    r = build(closings=[closing("CL1", [("Cash", 1000, 1000.004)])])
    assert "DRAWER_DIFF" not in codes(r) and r["drawer"]["difference_total"] == 0.0


def test_two_closings_add_up_by_mode():
    r = build(closings=[closing("CL1", [("Cash", 100, 90)]), closing("CL2", [("Cash", 200, 205)])])
    assert r["drawer"]["by_mode"]["Cash"] == {"expected": 300.0, "counted": 295.0, "difference": -5.0}


# ---------------------------------------------------------------- open shifts
def test_open_shift_from_a_previous_day_is_red():
    r = build(open_shifts=[{"name": "OP1", "user": "c", "period_start_date": "2026-12-11 09:00:00"}])
    a = [x for x in r["alerts"] if x["code"] == "SHIFT_OPEN_OLD"]
    assert a and a[0]["level"] == "red" and r["drawer"]["open_shifts"][0]["from_previous_day"] is True


def test_open_shift_of_the_day_is_info_only():
    r = build(open_shifts=[{"name": "OP2", "user": "c", "period_start_date": "2026-12-12 09:00:00"}])
    assert "SHIFT_OPEN" in codes(r) and "SHIFT_OPEN_OLD" not in codes(r)


def test_shift_opened_after_the_day_is_not_listed():
    r = build(open_shifts=[{"name": "OP3", "user": "c", "period_start_date": "2026-12-13 09:00:00"}])
    assert r["drawer"]["open_shifts"] == [] and "SHIFT_OPEN" not in codes(r)


# ---------------------------------------------------------------- stock and other alerts
def test_out_of_stock_alert_and_list():
    r = build(out_of_stock=[{"item_code": "B", "item_name": "B", "actual_qty": 0}, {"item_code": "A", "item_name": "A", "actual_qty": -1}])
    assert [x["item_code"] for x in r["out_of_stock"]] == ["A", "B"] and "OUT_OF_STOCK" in codes(r)
    assert "OUT_OF_STOCK" not in codes(build())


def test_events_become_alerts_with_arabic_labels():
    r = build(events={"exceptional_discount": 2, "unknown_event": 1})
    a = [x for x in r["alerts"] if x["code"] == "EVENT_exceptional_discount"]
    assert a and "2" in a[0]["text"] and a[0]["text"] != "exceptional_discount"
    assert not any(x["code"] == "EVENT_unknown_event" for x in r["alerts"])


def test_pending_cash_moves_alert():
    assert "PENDING_MOVES" in codes(build(pending_moves=2))
    assert "PENDING_MOVES" not in codes(build(pending_moves=0))


def test_returns_info_alert_only_with_returns():
    assert "RETURNS" in codes(build(invoices=[inv("S1", 10), inv("R1", -5, is_return=1)]))
    assert "RETURNS" not in codes(build(invoices=[inv("S1", 10)]))


def test_red_alerts_come_first():
    r = build(invoices=[inv("S1", 10), inv("R1", -5, is_return=1)], closings=[closing("CL1", [("Cash", 10, 1)])])
    levels = [a["level"] for a in r["alerts"]]
    assert levels == sorted(levels, key=L.LEVEL_ORDER.index)


# ---------------------------------------------------------------- managers never see cost
def test_report_has_no_cost_key():
    items = [dict(line("S1", "A", 1, 10), valuation_rate=4, incoming_rate=4)]
    r = build(invoices=[inv("S1", 10)], items=items, out_of_stock=[{"item_code": "A", "item_name": "A", "actual_qty": 0, "valuation_rate": 4}])
    L.assert_no_cost(r)
    assert "valuation" not in repr(r) and "incoming" not in repr(r)


def test_assert_no_cost_fires_on_a_cost_key():
    with pytest.raises(ValueError):
        L.assert_no_cost({"branches": [{"top_items": [{"item_code": "A", "valuation_rate": 4}]}]})
    with pytest.raises(ValueError):
        L.assert_no_cost({"gross_profit": 1})


def test_chain_totals_add_branches():
    a = build(invoices=[inv("S1", 100)], closings=[closing("CL1", [("Cash", 100, 95)])])
    b = build(branch="WH-B", invoices=[inv("S2", 40), inv("R2", -10, is_return=1)])
    t = L.chain_totals([a, b])
    assert (t["count"], t["total"], t["returns_total"], t["net_total"], t["difference_total"], t["branches"]) == (2, 140.0, 10.0, 130.0, -5.0, 2)


def test_parse_day():
    assert L.parse_day("2026-12-01", DAY) == datetime.date(2026, 12, 1)
    assert L.parse_day(None, DAY) == DAY
    for bad in ("2026-12-13", "not a date", 12, ["2026-12-01"], "2026-02-30"):
        with pytest.raises(ValueError):
            L.parse_day(bad, DAY)
    with pytest.raises(ValueError):
        L.parse_day("2020-01-01", DAY)          # older than MAX_DAYS_BACK


# ---------------------------------------------------------------- pieces sold (PAI-3, Michael 18-19 Dec 2026: average invoice and pieces per invoice)
# A new top-level key report["pieces"]; report["sales"] stays exactly as test_no_sales_gives_zeros_and_an_info_alert asserts it.
def test_pieces_count_sales_only_and_per_invoice():
    invoices = [inv("S1", 0), inv("S2", 0), inv("R1", 0, is_return=1)]
    items = [line("S1", "A", 2, 10), line("S1", "B", 1, 10), line("S2", "A", 3, 10), line("R1", "A", -1, 10), line("X9", "A", 50, 1)]
    r = build(invoices=invoices, items=items)
    assert r["pieces"] == {"sold": 6.0, "per_invoice": 3.0}       # the return and the line of an unknown invoice are not counted


def test_pieces_with_no_sales_are_zero():
    assert build()["pieces"] == {"sold": 0.0, "per_invoice": 0.0}
    assert build(invoices=[inv("R1", -5, is_return=1)], items=[line("R1", "A", -1, 5)])["pieces"] == {"sold": 0.0, "per_invoice": 0.0}


def test_pieces_per_invoice_rounded_and_sales_block_untouched():
    invoices = [inv("S1", 30), inv("S2", 20), inv("S3", 10)]
    items = [line("S1", "A", 2, 10), line("S2", "A", 1, 10), line("S2", "B", 1, 10), line("S3", "A", 1, 10)]
    r = build(invoices=invoices, items=items)
    assert r["pieces"] == {"sold": 5.0, "per_invoice": 1.67}
    assert set(r["sales"]) == {"count", "total", "returns_count", "returns_total", "net_total", "average"}
    assert L.pieces_block(invoices, items) == r["pieces"]
    L.assert_no_cost(r)
