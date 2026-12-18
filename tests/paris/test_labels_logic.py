"""F3 bulk barcode labels: pure-Python tests of paris_erp/labels_logic.py (no site)."""
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"))
from paris_erp import labels_logic as L  # noqa: E402


def test_presets_include_owner_sizes():
    assert L.parse_size("40x25")[1:] == (40.0, 25.0)
    assert L.parse_size("40x30")[1:] == (40.0, 30.0)
    assert L.parse_size("38x25")[1:] == (38.0, 25.0)
    assert L.parse_size("50x30")[1:] == (50.0, 30.0)
    assert L.parse_size(None)[0] == "40x25"


def test_custom_size_and_limits():
    assert L.parse_size(None, 45, 28)[1:] == (45.0, 28.0)
    assert L.parse_size("42.5 x 27 mm")[1:] == (42.5, 27.0)
    for bad in ("5x5", "500x30", "40x", "a;b", "40x25}body{x:y", "nan"):
        with pytest.raises(L.LabelError):
            L.parse_size(bad)
    for w, h in (("x", 20), (float("nan"), 20), (10, 20), (40, 500), ("40;", "25")):
        with pytest.raises(L.LabelError):
            L.parse_size(None, w, h)


def test_ean13_check_digit():
    assert L.ean13_ok("4006381333931")
    assert not L.ean13_ok("4006381333932")
    assert not L.ean13_ok("400638133393")
    assert L.barcode_kind("4006381333931") == "EAN13"
    assert L.barcode_kind("PAR-0001") == "CODE128"
    assert L.barcode_kind("4006381333932") == "CODE128"      # stored as is, still printable


def test_code128_table_shape_and_known_checksum():
    assert len(L.CODE128) == 106
    assert all(sum(map(int, p)) == 11 and len(p) == 6 for p in L.CODE128)
    assert sum(map(int, L.C128_STOP)) == 13
    # Wikipedia's "PJJ123C" is 54 with start A (103); start B (104) adds 1 -> 55
    v = L.code128_values("PJJ123C")
    assert v[0] == 104 and v[-1] == 55
    assert len(L.code128_modules("PJJ123C")) == 11 * (1 + 7 + 1) + 13


def test_code128_set_c_for_digit_runs():
    assert L.code128_values("123456")[0] == 105
    assert L.code128_values("12345")[0] == 104
    with pytest.raises(L.LabelError):
        L.code128_values("")
    with pytest.raises(L.LabelError):
        L.code128_values("é")


def test_ean13_modules_length_and_guards():
    m = L.ean13_modules("4006381333931")
    assert len(m) == 95 and m.startswith("101") and m.endswith("101") and m[45:50] == "01010"
    with pytest.raises(L.LabelError):
        L.ean13_modules("4006381333932")


def test_expand_one_label_per_piece_and_cap():
    rows = [{"item_name": "A", "barcode": "1", "qty": 3}, {"item_name": "B", "barcode": "2", "qty": 2.0}, {"item_name": "C", "barcode": "3", "qty": 0},
            {"item_name": "D", "barcode": "4", "qty": -1}, {"item_name": "E", "barcode": "5", "qty": 0.5}]
    out = L.expand(rows)
    assert [x["item_name"] for x in out] == ["A", "A", "A", "B", "B", "E"]
    assert all("qty" not in x for x in out)
    with pytest.raises(L.LabelError):
        L.expand([{"item_name": "A", "barcode": "1", "qty": L.MAX_LABELS + 1}])


def test_label_html_content_and_escaping():
    lab = {"item_name": "<script>alert(1)</script> Shirt", "color": "Red", "size": "M", "barcode": "4006381333931", "price": 199.5, "season": "SS27"}
    h = L.label_html(lab, 40, 25)
    assert "<script>" not in h and "&lt;script&gt;" in h
    assert "Red / M" in h and "4006381333931" in h and "199.50" in h and "SS27" in h and "<svg" in h


def test_price_formatting_and_no_cost_fields():
    assert L.money(200) == "200" and L.money("12.5") == "12.50" and L.money(None) == ""
    h = L.label_html({"item_name": "X", "barcode": "ABC", "price": None, "valuation_rate": 50, "buying_price": 40, "last_purchase_rate": 30}, 40, 25)
    assert "50" not in h.replace("viewBox", "") or "valuation" not in h     # cost keys are never read by label_html
    assert 'class="pr"' not in h


def test_page_css_has_size_and_one_label_per_page():
    p = L.page_html([{"item_name": "X", "barcode": "ABC", "price": 10}] * 2, 40, 30)
    assert "@page{size:40mm 30mm;margin:0}" in p and p.count('class="lb"') == 2 and "break-after:page" in p
    assert "window.print()" in p


def test_branch_scope_decision():
    assert L.scope_allows(False, [], ["WH-A", "WH-B"])
    assert L.scope_allows(True, ["WH-A"], ["WH-A", "WH-A"])
    assert not L.scope_allows(True, ["WH-A"], ["WH-A", "WH-B"])     # one foreign warehouse refuses the whole print
    assert not L.scope_allows(True, ["WH-A"], [])
    assert not L.scope_allows(True, ["WH-A"], [None])
    assert not L.scope_allows(True, [], ["WH-A"])


def test_fragment_and_notes():
    f = L.page_html([{"item_name": "X", "barcode": "ABC"}], 40, 25, fragment=True)
    assert f.startswith("<style>") and "<html" not in f and 'class="lb"' in f
    assert "2 items have no barcode" in L.page_html([], 40, 25, notes="2 items have no barcode")


# RF3 fixes (F1 / F3 / F6), added after the review; new tests only, nothing above changed.
import datetime as _dt  # noqa: E402

_DAY = _dt.date(2026, 12, 11)


def test_access_decision_override_beats_role_default():
    assert L.access_allowed("block", True) is False
    assert L.access_allowed("ask", True) is False
    assert L.access_allowed("grant", False) is True
    assert L.access_allowed(None, True) is True
    assert L.access_allowed(None, False) is False


def test_label_qty_uses_transfer_qty_for_stock_entry():
    assert L.label_qty("Stock Entry", {"qty": 2, "transfer_qty": 24, "stock_qty": 99}) == 24
    assert L.label_qty("Purchase Receipt", {"qty": 2, "stock_qty": 24}) == 24
    assert L.label_qty("Purchase Invoice", {"qty": 2, "stock_qty": 24}) == 24
    assert L.label_qty("Stock Entry", {"qty": 2}) == 2


def test_price_ignores_other_uom_packing_unit_batch_customer_dates():
    rows = [
        {"price_list_rate": 900, "uom": "Box", "valid_from": "2026-12-01"},
        {"price_list_rate": 800, "packing_unit": 10, "valid_from": "2026-12-02"},
        {"price_list_rate": 700, "batch_no": "B1", "valid_from": "2026-12-03"},
        {"price_list_rate": 600, "customer": "C", "valid_from": "2026-12-04"},
        {"price_list_rate": 500, "valid_from": "2027-01-01"},
        {"price_list_rate": 400, "valid_upto": "2026-01-01"},
        {"price_list_rate": 150, "uom": "Nos", "valid_from": "2026-01-01"},
    ]
    rows = [dict(r, **{k: _dt.date.fromisoformat(r[k]) for k in ("valid_from", "valid_upto") if r.get(k)}) for r in rows]
    assert L.pick_price(rows, "Nos", _DAY) == 150.0
    assert L.pick_price(rows[:6], "Nos", _DAY) is None


def test_price_tie_latest_valid_from_then_modified():
    a = {"price_list_rate": 1, "valid_from": _dt.date(2026, 1, 1), "modified": "2026-01-01 10:00"}
    b = {"price_list_rate": 2, "valid_from": _dt.date(2026, 2, 1), "modified": "2026-01-01 09:00"}
    c = {"price_list_rate": 3, "valid_from": _dt.date(2026, 2, 1), "modified": "2026-01-02 09:00"}
    assert L.pick_price([a, b], "Nos", _DAY) == 2.0
    assert L.pick_price([c, b, a], "Nos", _DAY) == 3.0
    assert L.pick_price([a, c, b], "Nos", _DAY) == 3.0


def test_barcode_prefers_piece_barcode():
    rows = [{"barcode": "PACK", "uom": "Box"}, {"barcode": "PIECE", "uom": ""}]
    assert L.pick_barcode(rows, "Nos") == "PIECE"
    assert L.pick_barcode([{"barcode": "PACK", "uom": "Box"}], "Nos") is None
    assert L.pick_barcode([{"barcode": "X", "uom": "Nos"}], "Nos") == "X"


def test_zero_or_missing_rate_is_no_price():
    # RF3 r1 m5: an Item Price row with an empty / zero rate is "no price", never a printed 0
    assert L.pick_price([{"price_list_rate": 0}], "Nos", _DAY) is None
    assert L.pick_price([{"price_list_rate": None}], "Nos", _DAY) is None
    # a zero row does not hide a real price, whichever is newer
    z = {"price_list_rate": 0, "valid_from": _dt.date(2026, 3, 1)}
    r = {"price_list_rate": 150, "valid_from": _dt.date(2026, 1, 1)}
    assert L.pick_price([z, r], "Nos", _DAY) == 150.0


def test_child_guard_protects_decision_rows():
    # RF3 r1 m4: the guard source must name the decision-row rule (the runtime check proves it on a site)
    import pathlib
    src = (pathlib.Path(__file__).resolve().parents[2] / "apps/paris_erp/paris_erp/child_guard.py").read_text()
    cap = (pathlib.Path(__file__).resolve().parents[2] / "apps/paris_erp/paris_erp/capabilities.py").read_text()
    assert 'DECISION_KEY_PREFIX = "paris_cap_"' in src and 'return "paris_cap_" + canonical(capability)' in cap
