"""F37b (owner decision D-120) pure rules of back-office / wholesale discounts (paris_erp/discount_logic.py, no Frappe): a Sales Invoice made
outside the cashier API is measured against the server's price (never the price typed on the invoice), its document discount and write-off count
as invoice discount, the caps of a person beat the caps of his roles (roles add up: the most generous one), no cap row = no discount without an
approval, and the approval is bound to the invoice content (fingerprint). Plus the row the F15 anomaly feed reads."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "apps", "paris_erp"))

from paris_erp import discount_logic as D  # noqa: E402


def row(ref, qty=1, rate=None, net=None, item="A"):
    rate = ref if rate is None else rate
    return {"item_code": item, "ref": ref, "qty": qty, "rate": rate, "net_rate": rate if net is None else net}


NO_CAPS = {"line_pct": 0, "inv_pct": 0, "line_amt": None, "inv_amt": None}


# ---------------------------------------------------------------- measuring a desk invoice
def test_B01_no_discount():
    p = D.desk_plan([row(100, 2)])
    assert p["has_discount"] is False and p["total_discount"] == 0.0 and p["net"] == 200.0 and D.cap_errors(p, NO_CAPS) == []


def test_B02_line_discount_is_reference_minus_rate():
    p = D.desk_plan([row(100, 2, rate=95)])
    assert p["lines"][0]["unit_line"] == 5.0 and p["lines"][0]["line_discount"] == 10.0 and p["total_discount"] == 10.0 and p["net"] == 190.0


def test_B03_document_discount_is_invoice_discount():
    p = D.desk_plan([row(100, 2, rate=100, net=97)])
    assert p["invoice_discount"] == 6.0 and p["lines"][0]["unit_inv"] == 3.0 and p["lines"][0]["rate"] == 97.0 and p["total_discount"] == 6.0


def test_B04_write_off_counts_as_invoice_discount():
    p = D.desk_plan([row(100, 1)], write_off=7)
    assert p["invoice_discount"] == 7.0 and p["total_discount"] == 7.0 and p["has_discount"] is True


def test_B05_rate_above_reference_is_no_discount_and_no_negative():
    p = D.desk_plan([row(100, 1, rate=110)])
    assert p["lines"][0]["unit_line"] == 0.0 and p["total_discount"] == 0.0 and p["gross"] == 110.0


def test_B06_zero_or_negative_quantity_refused():
    for q in (0, -1):
        with pytest.raises(D.DiscountError) as e:
            D.desk_plan([row(100, 2, rate=90), row(100, q, rate=100, item="B")])
        assert e.value.code == "BAD_PAYLOAD"


def test_B07_not_a_number_refused():
    with pytest.raises(D.DiscountError) as e:
        D.desk_plan([{"item_code": "A", "ref": "x", "qty": 1, "rate": 1, "net_rate": 1}])
    assert e.value.code == "BAD_PAYLOAD"


# ---------------------------------------------------------------- caps on a desk invoice (the F37 cap rules)
def test_B10_any_discount_over_no_caps():
    p = D.desk_plan([row(100, 1, rate=99.5)])
    assert D.cap_errors(p, NO_CAPS)


def test_B11_within_and_over_percent_cap():
    caps = {"line_pct": 10, "inv_pct": 10, "line_amt": None, "inv_amt": None}
    assert D.cap_errors(D.desk_plan([row(100, 3, rate=92)]), caps) == []
    assert D.cap_errors(D.desk_plan([row(100, 3, rate=88)]), caps)


def test_B12_line_and_document_discount_add_up():
    caps = {"line_pct": 5, "inv_pct": 5, "line_amt": None, "inv_amt": None}
    p = D.desk_plan([row(100, 1, rate=95, net=90.25)])       # 5 % on the line, then 5 % on the invoice = 9.75 %
    assert D.cap_errors(p, caps)


def test_B13_split_lines_of_one_item_counted_together():
    caps = {"line_pct": 10, "inv_pct": 10, "line_amt": 15, "inv_amt": None}
    p = D.desk_plan([row(100, 1, rate=91), row(100, 1, rate=91)])       # 9 + 9 = 18 on one item: above 15 per item
    assert any("per item" in e for e in D.cap_errors(p, caps))
    assert D.cap_errors(D.desk_plan([row(100, 1, rate=91)]), caps) == []


def test_B14_invoice_amount_cap():
    caps = {"line_pct": 10, "inv_pct": 10, "line_amt": None, "inv_amt": 500}
    assert D.cap_errors(D.desk_plan([row(100, 62, rate=92)]), caps) == []          # 496
    assert D.cap_errors(D.desk_plan([row(100, 70, rate=92)]), caps)                # 560


def test_B15_floor_uses_the_net_price():
    p = D.desk_plan([row(100, 1, rate=95, net=90)])
    assert D.floor_lines(p, [92]) == [1] and D.floor_lines(p, [90]) == []


# ---------------------------------------------------------------- whose caps
def test_B20_no_rows_means_no_discount_without_approval():
    assert D.backoffice_caps(None, []) == {"line_pct": 0.0, "inv_pct": 0.0, "line_amt": None, "inv_amt": None}


def test_B21_person_row_beats_roles():
    person = {"line_pct": 3, "inv_pct": 0, "line_amt": 0, "inv_amt": 100}
    roles = [{"line_pct": 20, "inv_pct": 20, "line_amt": 0, "inv_amt": 0}]
    assert D.backoffice_caps(person, roles) == {"line_pct": 3.0, "inv_pct": 3.0, "line_amt": None, "inv_amt": 100.0}


def test_B22_roles_add_up_to_the_most_generous():
    roles = [{"line_pct": 4, "inv_pct": 6, "line_amt": 50, "inv_amt": 300}, {"line_pct": 8, "inv_pct": 0, "line_amt": 20, "inv_amt": 400}]
    assert D.backoffice_caps(None, roles) == {"line_pct": 8.0, "inv_pct": 8.0, "line_amt": 50.0, "inv_amt": 400.0}


def test_B23_a_role_without_amount_limit_lifts_the_amount_limit():
    roles = [{"line_pct": 4, "inv_pct": 4, "line_amt": 50, "inv_amt": 300}, {"line_pct": 2, "inv_pct": 2, "line_amt": 0, "inv_amt": 0}]
    c = D.backoffice_caps(None, roles)
    assert c["line_amt"] is None and c["inv_amt"] is None and c["line_pct"] == 4.0


def test_B24_bad_values_never_widen():
    c = D.backoffice_caps({"line_pct": -5, "inv_pct": None, "line_amt": -1, "inv_amt": "x"}, [])
    assert c["line_pct"] == 0.0 and c["inv_pct"] == 0.0


# ---------------------------------------------------------------- the approval is bound to the invoice content
HEAD = {"company": "C", "customer": "K", "selling_price_list": "P", "currency": "EGP", "pos_profile": None, "discount_amount": 0,
        "additional_discount_percentage": 0, "apply_discount_on": "Grand Total", "write_off_amount": 0, "is_return": 0}
LINES = [{"item_code": "A", "qty": 2, "uom": "Nos", "conversion_factor": 1, "rate": 95, "net_rate": 95, "ref": 100}]


def test_B30_fingerprint_stable():
    assert D.invoice_fingerprint(HEAD, LINES) == D.invoice_fingerprint(dict(HEAD), [dict(LINES[0])])
    assert D.invoice_fingerprint(HEAD, [dict(LINES[0], qty=2.0000001)]) == D.invoice_fingerprint(HEAD, LINES)


@pytest.mark.parametrize("change", [("qty", 3), ("rate", 94), ("net_rate", 94), ("item_code", "B"), ("ref", 101), ("uom", "Box")])
def test_B31_fingerprint_changes_with_any_line(change):
    assert D.invoice_fingerprint(HEAD, [dict(LINES[0], **{change[0]: change[1]})]) != D.invoice_fingerprint(HEAD, LINES)


@pytest.mark.parametrize("change", [("customer", "K2"), ("discount_amount", 1), ("additional_discount_percentage", 1), ("write_off_amount", 1),
                                    ("selling_price_list", "P2"), ("company", "C2")])
def test_B32_fingerprint_changes_with_the_header(change):
    assert D.invoice_fingerprint(dict(HEAD, **{change[0]: change[1]}), LINES) != D.invoice_fingerprint(HEAD, LINES)


def test_B33_fingerprint_line_order_matters():
    two = LINES + [dict(LINES[0], item_code="B")]
    assert D.invoice_fingerprint(HEAD, two) != D.invoice_fingerprint(HEAD, list(reversed(two)))


# ---------------------------------------------------------------- the F15 anomaly feed row
def test_B40_anomaly_row_shape():
    p = D.desk_plan([row(100, 2, rate=92, net=90)])
    r = D.anomaly_row({"name": "SINV-1", "customer": "K", "owner": "u", "modified_by": "u", "docstatus": 1, "branch": None, "grand_total": 180,
                       "created": "2026-12-16 10:00:00"}, p)
    assert r["name"] == "SINV-1" and r["list_total"] == 200.0 and r["after_discount"] == 180.0 and r["walk_in"] is False
    assert r["line_discounts"] == [8.0] and r["additional_discount_percentage"] == 0 and r["is_return"] == 0 and r["items"] == [("A", 2.0)]
    assert r["channel"] == "back office"
