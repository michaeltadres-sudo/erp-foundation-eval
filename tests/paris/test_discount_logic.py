"""F37 (D-091) pure rules of POS discounts (paris_erp/discount_logic.py, no Frappe): line and invoice discounts as a percentage or a fixed
amount, the invoice discount spread over the lines (exact to the piastre where the quantities allow), the caps per role (% and amount, per
line and per invoice) that a split of lines cannot get round, the floor, the approval fingerprint and the approval PIN."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "apps", "paris_erp"))

from paris_erp import discount_logic as D  # noqa: E402


def ln(price, qty=1, pct=0, amt=0, item="A"):
    return {"item_code": item, "price": price, "qty": qty, "pct": pct, "amt": amt}


def rates(p):
    return [x["rate"] for x in p["lines"]]


# ---------------------------------------------------------------- line discounts
def test_D01_no_discount():
    p = D.plan([ln(100, 2)])
    assert rates(p) == [100.0] and p["net"] == 200.0 and p["total_discount"] == 0.0 and p["has_discount"] is False


def test_D02_line_percent_as_before():
    p = D.plan([ln(100, 1, pct=10)])
    assert rates(p) == [90.0] and p["net"] == 90.0 and p["lines"][0]["unit_line"] == 10.0


def test_D03_line_amount_is_per_piece():
    p = D.plan([ln(100, 3, amt=15)])
    assert rates(p) == [85.0] and p["net"] == 255.0 and p["lines"][0]["line_discount"] == 45.0


def test_D04_line_amount_above_price_refused():
    with pytest.raises(D.DiscountError) as e:
        D.plan([ln(100, 1, amt=100.01)])
    assert e.value.code == "BAD_PAYLOAD"


def test_D05_percent_and_amount_on_one_line_refused():
    with pytest.raises(D.DiscountError):
        D.plan([ln(100, 1, pct=5, amt=5)])


@pytest.mark.parametrize("bad", [-1, 100.5, float("nan")])
def test_D06_line_percent_out_of_range(bad):
    with pytest.raises(D.DiscountError):
        D.plan([ln(100, 1, pct=bad)])


def test_D07_negative_amount_refused():
    with pytest.raises(D.DiscountError):
        D.plan([ln(100, 1, amt=-5)])


# ---------------------------------------------------------------- invoice discounts and their spread over the lines
def test_D10_invoice_percent_same_total_as_erpnext():
    p = D.plan([ln(100), ln(50)], inv_pct=10)
    assert p["net"] == 135.0 and p["invoice_discount"] == 15.0 and rates(p) == [90.0, 45.0]


def test_D11_invoice_amount_spread_proportionally():
    p = D.plan([ln(300), ln(100)], inv_amt=40)
    assert rates(p) == [270.0, 90.0] and p["invoice_discount"] == 40.0 and p["leftover"] == 0.0


def test_D12_invoice_amount_exact_to_the_piastre_with_a_single_piece_line():
    p = D.plan([ln(100, 3), ln(77)], inv_amt=10)
    total_share = sum(x["inv_share"] for x in p["lines"])
    assert abs(total_share - 10.0) < 1e-9 and p["leftover"] == 0.0 and abs(p["net"] - (377 - 10)) < 1e-9


def test_D13_rounding_leftover_never_overcharges():
    p = D.plan([ln(100, 3)], inv_amt=10)     # 10 over 3 pieces: 3.33 each, one piastre cannot be given
    assert p["invoice_discount"] == 9.99 and p["leftover"] == 0.01 and rates(p) == [96.67]


def test_D14_invoice_amount_above_total_refused():
    with pytest.raises(D.DiscountError) as e:
        D.plan([ln(100)], inv_amt=100.01)
    assert e.value.code == "BAD_PAYLOAD"


def test_D15_invoice_percent_and_amount_together_refused():
    with pytest.raises(D.DiscountError):
        D.plan([ln(100)], inv_pct=5, inv_amt=5)


def test_D16_invoice_discount_after_line_discounts():
    p = D.plan([ln(100, pct=10), ln(100)], inv_amt=19)       # after lines 90 + 100 = 190; 19 = 10 %
    assert rates(p) == [81.0, 90.0] and p["net"] == 171.0


def test_D17_full_invoice_discount_reaches_zero_never_negative():
    p = D.plan([ln(100, 2), ln(30)], inv_pct=100)
    assert rates(p) == [0.0, 0.0] and p["net"] == 0.0 and all(x["rate"] >= 0 for x in p["lines"])


def test_D18_every_line_net_sums_to_invoice_net():
    p = D.plan([ln(99.99, 7, pct=3), ln(12.5, 4, amt=0.75), ln(1500, 1)], inv_amt=123.45)
    assert abs(sum(x["net_amount"] for x in p["lines"]) - p["net"]) < 1e-9
    assert abs(p["gross"] - p["total_discount"] - p["net"]) < 1e-9


def test_D19_returned_piece_refunds_its_net_price():
    p = D.plan([ln(200, 2), ln(100)], inv_amt=30)
    one = p["lines"][0]
    assert D.refund_of(one, 1) == one["rate"] and D.refund_of(one, 2) == one["net_amount"]


# ---------------------------------------------------------------- caps (per role) and the split attack
CAPS = {"line_pct": 10, "inv_pct": 10, "line_amt": 50, "inv_amt": 80}


def test_D20_within_caps():
    assert D.cap_errors(D.plan([ln(100, pct=10), ln(100)], inv_amt=5), CAPS) == []


def test_D21_line_percent_over_cap():
    assert D.cap_errors(D.plan([ln(100, pct=11)]), CAPS)


def test_D22_line_fixed_amount_checked_against_the_percent_cap_too():
    assert D.cap_errors(D.plan([ln(100, amt=11)]), CAPS)       # 11 EGP off 100 = 11 % > 10 %


def test_D23_line_amount_cap_per_item_cannot_be_split_over_lines():
    one = D.plan([ln(1000, 1, amt=50, item="X")])
    split = D.plan([ln(1000, 1, amt=50, item="X"), ln(1000, 1, amt=50, item="X")])
    assert D.cap_errors(one, CAPS) == [] and D.cap_errors(split, CAPS)


def test_D24_invoice_amount_cap_counts_line_and_invoice_discounts():
    p = D.plan([ln(1000, 1, amt=50, item="X"), ln(1000, 1, amt=50, item="Y")])
    assert D.cap_errors(p, CAPS)                               # 100 EGP in all > 80


def test_D25_effective_total_over_cap():
    assert D.cap_errors(D.plan([ln(100, pct=10)], inv_pct=10), CAPS)       # 19 %


def test_D26_no_cap_means_no_discount():
    assert D.cap_errors(D.plan([ln(100, pct=1)]), {"line_pct": None})
    assert D.cap_errors(D.plan([ln(100)]), {"line_pct": None}) == []


def test_D27_amount_caps_empty_mean_only_percent_limits():
    assert D.cap_errors(D.plan([ln(10000, pct=10)]), {"line_pct": 10}) == []


def test_D28_invoice_percent_cap_defaults_to_line_cap():
    assert D.cap_errors(D.plan([ln(100)], inv_pct=10), {"line_pct": 10}) == []
    assert D.cap_errors(D.plan([ln(100)], inv_pct=11), {"line_pct": 10})


def test_D29_existing_rule_rounding_tolerance_kept():
    assert D.cap_errors(D.plan([ln(33.33, 3, pct=15)]), {"line_pct": 15}) == []


# ---------------------------------------------------------------- floor (e.g. cost): which lines, never the value
def test_D30_floor_lines():
    p = D.plan([ln(100, pct=10), ln(100, pct=60)])
    assert D.floor_lines(p, [50, 50]) == [2]
    assert D.floor_lines(p, [None, 0]) == []


def test_D31_floor_message_has_no_number():
    p = D.plan([ln(100, pct=60)])
    msg = D.floor_message(D.floor_lines(p, [55.37]))
    assert "55" not in msg and "line 1" in msg


# ---------------------------------------------------------------- approval fingerprint
def test_D40_fingerprint_stable_and_sensitive():
    base = {"pos_profile": "P", "items": [{"item_code": "A", "qty": 1, "discount_percentage": 20}], "discount_amount": 0}
    same = {"pos_profile": "P", "items": [{"item_code": "A", "qty": 1.0, "discount_percentage": 20.0, "note": "x", "price": 1}],
            "payments": [{"mode_of_payment": "Cash", "amount": 80}], "client_uuid": "u2"}
    assert D.fingerprint(base) == D.fingerprint(same)
    for change in ({"items": [{"item_code": "A", "qty": 2, "discount_percentage": 20}]},
                   {"items": [{"item_code": "A", "qty": 1, "discount_percentage": 21}]},
                   {"items": [{"item_code": "A", "qty": 1, "discount_amount": 20}]},
                   {"items": [{"item_code": "B", "qty": 1, "discount_percentage": 20}]},
                   {"discount_percentage": 1}, {"discount_amount": 1}, {"pos_profile": "Q"}):
        assert D.fingerprint(dict(base, **change)) != D.fingerprint(base), change


# ---------------------------------------------------------------- approval PIN
def test_D50_pin_hash_and_verify():
    h = D.pin_hash("4826")
    assert D.pin_ok("4826", h) and not D.pin_ok("4827", h) and "4826" not in h
    assert D.pin_hash("4826") != h                              # salted


@pytest.mark.parametrize("bad", ["", "123", "123456789", "12a4", "1111", None])
def test_D51_pin_rules(bad):
    assert D.pin_problem(bad)


def test_D52_pin_good():
    assert D.pin_problem("2580") is None and not D.pin_ok("2580", "") and not D.pin_ok("2580", "junk$x$y")


# ---------------------------------------------------------------- daily report grouping
def test_D60_summary_groups_and_totals():
    rows = [{"branch": "B1", "cashier": "c1", "sales_person": "s1", "invoice": "I1", "qty": 1, "gross": 100, "line_discount": 10, "invoice_discount": 5,
             "approved": 1},
            {"branch": "B1", "cashier": "c1", "sales_person": "s1", "invoice": "I1", "qty": 2, "gross": 200, "line_discount": 0, "invoice_discount": 10,
             "approved": 1},
            {"branch": "B1", "cashier": "c2", "sales_person": None, "invoice": "I2", "qty": 1, "gross": 50, "line_discount": 5, "invoice_discount": 0,
             "approved": 0}]
    s = D.summarize(rows)
    g = {(r["branch"], r["cashier"], r["sales_person"]): r for r in s["rows"]}
    assert g[("B1", "c1", "s1")]["invoices"] == 1 and g[("B1", "c1", "s1")]["discount"] == 25.0 and g[("B1", "c1", "s1")]["approved_invoices"] == 1
    assert g[("B1", "c2", None)]["pieces"] == 1 and s["totals"]["discount"] == 30.0 and s["totals"]["gross"] == 350.0
    assert D.summarize(rows, money=False)["totals"].get("discount") is None
