"""D-146 (owner, 26 Dec 2026, «حطهم»): A NEW LABEL WHEN A PRICE CHANGES («ملصقات السعر الجديد», /desk/paris-price-labels).
For one branch and the days since a date (7 by default, at most 90, never after today): every item whose selling price in the branch's own
price list was added or changed in those days and that the branch holds in stock gets one label per piece in stock, at today's price, the
same drawing as the F3 labels. The gate is F3's own: STK-LABELS (owner's Grant / Ask / Block, else the print roles) and the fixed branch
isolation (a branch-scoped person prints his own branches only; a branch that is not his and one that does not exist get the same refusal).
Never a buying price. Runtime: tests/paris/price_labels_runtime_attacks.py."""
import datetime as dt
import importlib.util
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
APP = ROOT / "apps/paris_erp/paris_erp"
PY = (APP / "price_labels.py").read_text(encoding="utf-8") if (APP / "price_labels.py").exists() else ""
PAGE = APP / "paris_erp/page/paris_price_labels"


def _logic():
    s = importlib.util.spec_from_file_location("ll", APP / "labels_logic.py")
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


def test_which_prices_changed():
    L = _logic()
    d = dt.date
    since, today = d(2026, 12, 20), d(2026, 12, 29)
    rows = [{"item_code": "A", "creation": "2026-12-01 10:00:00", "modified": "2026-12-22 09:00:00"},          # changed in the days
            {"item_code": "B", "creation": "2026-12-25 10:00:00", "modified": "2026-12-25 10:00:00"},          # new price row
            {"item_code": "C", "creation": "2026-11-01 10:00:00", "modified": "2026-11-02 10:00:00"},          # old
            {"item_code": "D", "creation": "2026-11-01", "modified": "2026-11-02", "valid_from": "2026-12-28"},  # starts in the days
            {"item_code": "E", "creation": "2026-12-21", "modified": "2026-12-21", "customer": "X"},           # a customer's price: not a label
            {"item_code": "F", "creation": "2026-11-01", "modified": "2026-11-02", "valid_from": "2027-01-05"}]  # starts later: not yet
    assert L.price_changed_codes(rows, since, today) == {"A", "B", "D"}


def test_the_days():
    L = _logic()
    today = dt.date(2026, 12, 29)
    assert L.price_since(None, today) == dt.date(2026, 12, 22)
    assert L.price_since("2026-10-01", today) == dt.date(2026, 10, 1)
    for bad in ("2026-12-30", "2026-09-29", "x", "2026-13-01"):
        try:
            L.price_since(bad, today)
        except L.LabelError:
            continue
        raise AssertionError(bad)


def test_the_server_keeps_f3s_gate_and_reads_no_buying_price():
    for m in ("price_change_rows", "print_price_change", "branches"):
        assert f'@frappe.whitelist(methods=["GET"])\ndef {m}(' in PY, m
    g = PY[PY.index("def _gate("):]
    g = g[:g.index("\n\n\n")]
    assert "C.decision(" in g and "STK-LABELS" in PY and "L.access_allowed(" in g and "B.is_restricted(" in g and "B.user_branches(" in g
    assert g.index("L.access_allowed(") < g.index("frappe.db.exists(")           # who first, then whether the branch exists (no oracle)
    assert "LB._prices(" in PY and "LB._price_list_of_warehouse(" in PY and "`tabBin`" in PY and "actual_qty" in PY
    for bad in ("valuation", "incoming_rate", "buying", "last_purchase_rate"):
        assert bad not in PY.lower(), bad


def test_the_page_and_the_menu():
    meta = json.loads((PAGE / "paris_price_labels.json").read_text(encoding="utf-8"))
    assert meta["name"] == "paris-price-labels" and {r["role"] for r in meta["roles"]} >= {"System Manager", "PARIS Branch Manager"}
    js = (PAGE / "paris_price_labels.js").read_text(encoding="utf-8")
    assert 'frappe.xcall("paris_erp.price_labels.price_change_rows"' in js and '"GET"' in js and "escape_html" in js
    assert "/api/method/paris_erp.price_labels.print_price_change?" in js and "encodeURIComponent" in js
    menu = (APP / "menu_logic.py").read_text(encoding="utf-8")
    line = [x for x in menu.splitlines() if '"paris-price-labels"' in x][0]
    assert '"stock", None' in line and "(O, M)" in line


def test_a_counter_of_an_open_count_reads_no_stock_here():
    # review 29 Dec (D-146, finding 5): one label per piece in stock is the stock count; refused while he counts that branch (blind count)
    g = PY[PY.index("def collect("):]
    assert "stocktake.blind_warehouse(" in g and g.index("stocktake.blind_warehouse(") < g.index("`tabBin`")
