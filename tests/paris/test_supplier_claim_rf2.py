"""RF2 fixes (docs/reviews/RF2_suppl.md): tests first, written BEFORE the fixes (red commit precedes the green one). Rows are shaped like real ERPNext v16 Stock Ledger Entries
(Stock Reconciliation actual_qty 0 + absolute qty_after_transaction, UOM conversion, Stock Entry is_opening 'Yes'/'No' select, custom-named Stock Entry Types with a purpose,
internal sales target leg, returns without a detail link). Pure Python: python3 -m pytest tests/paris/test_supplier_claim_rf2.py"""
import ast
import pathlib
import sys

APP = pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"
sys.path.insert(0, str(APP))
from paris_erp import lot_ledger as LL  # noqa: E402

PI = dict(voucher_type="Purchase Invoice", item="M1", wh="Main", supplier="SUP-A", season="Summer 2027", is_return=0, internal_supplier=0, inter_company_ref=None)


def pi(seq, no, qty, rate, date="2027-03-01", cf=1, **kw):
    return dict(PI, seq=seq, voucher_no=no, detail="d" + no, qty=qty, net_rate=rate, conversion_factor=cf, posting_date=date, **kw)


def run(rows):
    ev = LL.events_from_ledger(rows)
    return LL.Ledger().apply(ev), ev


def sale(seq, no, qty, rate, wh="Main", cf=1, **kw):
    return dict(voucher_type="Sales Invoice", seq=seq, voucher_no=no, detail="s" + no, item="M1", wh=wh, qty=-qty, net_rate=rate, conversion_factor=cf, customer="C1",
                is_return=0, internal_customer=0, **kw)


# ---- B2: Stock Reconciliation
def test_B2_reconciliation_with_actual_qty_zero_does_not_crash_and_counts_the_difference():
    rows = [pi(1, "PI-A", 10, 200), dict(seq=2, voucher_type="Stock Reconciliation", voucher_no="SR-1", detail="r1", item="M1", wh="Main", qty=0, qty_after=7, purpose="Stock Reconciliation")]
    led, _ = run(rows)
    assert sum(n for _, n in led.stock("Main", "M1")) == 7
    assert led.shrinkage == [("PI-A", 3)]


def test_B2_reconciliation_equal_to_book_is_no_event_and_surplus_makes_a_lot():
    led, _ = run([pi(1, "PI-A", 10, 200), dict(seq=2, voucher_type="Stock Reconciliation", voucher_no="SR-1", item="M1", wh="Main", qty=0, qty_after=10, purpose="Stock Reconciliation")])
    assert led.shrinkage == [] and sum(n for _, n in led.stock("Main", "M1")) == 10
    led, _ = run([pi(1, "PI-A", 10, 200), dict(seq=2, voucher_type="Stock Reconciliation", voucher_no="SR-1", item="M1", wh="Main", qty=0, qty_after=12, purpose="Stock Reconciliation")])
    assert sum(n for _, n in led.stock("Main", "M1")) == 12 and ("COUNT-SURPLUS", 2) in [(led.lots[lot]["supplier"], n) for lot, n in led._q("M1", "Main")]


def test_B2_opening_stock_reconciliation_makes_unknown_opening_lots():
    led, _ = run([dict(seq=1, voucher_type="Stock Reconciliation", voucher_no="SR-0", item="M1", wh="Main", qty=0, qty_after=5, purpose="Opening Stock", net_rate=80, posting_date="2027-01-01")])
    (lot, n), = led._q("M1", "Main")
    assert n == 5 and led.lots[lot]["supplier"] == LL.UNKNOWN and led.lots[lot]["price"] == 80
    assert led.claim_rows("owner") == []


def test_B2_reconciliation_to_zero_empties_the_queue():
    led, _ = run([pi(1, "PI-A", 4, 200), dict(seq=2, voucher_type="Stock Reconciliation", voucher_no="SR-1", item="M1", wh="Main", qty=0, qty_after=0, purpose="Stock Reconciliation")])
    assert led.stock("Main", "M1") == [] and led.shrinkage == [("PI-A", 4)]


# ---- M1: UOM
def test_M1_purchase_by_the_dozen_prices_per_piece():
    led, ev = run([pi(1, "PI-A", 24, 1200, cf=12), sale(2, "SI-1", 2, 150)])      # SLE qty is in stock UOM (24 pieces); rate is per dozen
    assert ev[0]["price"] == 100
    assert led.claim_rows("owner") == []                                         # 150 > 100: no claim
    assert led.lots[led._q("M1", "Main")[0][0]]["price"] == 100


def test_M1_sale_by_the_dozen_prices_per_piece():
    led, ev = run([pi(1, "PI-A", 24, 100), sale(2, "SI-1", 12, 1200, cf=12)])      # sold 12 pieces = 1 dozen at 1200 per dozen = 100 per piece
    assert ev[1]["price"] == 100
    assert sum(r["claim"] for r in led.claim_rows("owner")) == 0            # equal price: a zero-difference row, no money
    led, _ = run([pi(1, "PI-A", 24, 100), sale(2, "SI-1", 12, 840, cf=12)])         # 70 per piece
    r = led.claim_rows("owner")
    assert len(r) == 1 and (r[0]["qty"], r[0]["difference"], r[0]["claim"]) == (12, 30, 360)


# ---- M2: stock entries
def test_M2_is_opening_no_is_not_opening():
    rows = [dict(seq=1, voucher_type="Stock Entry", voucher_no="SE-9", item="M1", wh="Main", qty=2, purpose="Material Receipt", se_type="Material Receipt", is_opening="No")]
    ev = LL.events_from_ledger(rows)
    assert [e["type"] for e in ev] == ["count"]
    rows[0]["is_opening"] = "Yes"
    assert LL.events_from_ledger(rows)[0]["type"] == "purchase"


def test_M2_custom_named_transfer_type_is_a_transfer_by_purpose():
    rows = [pi(1, "PI-A", 5, 200),
            dict(seq=2, voucher_type="Stock Entry", voucher_no="SE-7", detail="t1", item="M1", wh="Main", qty=-2, se_type="Branch Transfer", purpose="Material Transfer", s_warehouse="Main", t_warehouse="BR1"),
            dict(seq=3, voucher_type="Stock Entry", voucher_no="SE-7", detail="t1", item="M1", wh="BR1", qty=2, se_type="Branch Transfer", purpose="Material Transfer", s_warehouse="Main", t_warehouse="BR1"),
            sale(4, "SI-1", 2, 100, wh="BR1")]
    led, ev = run(rows)
    assert [e["type"] for e in ev] == ["purchase", "transfer", "sale"]
    assert led.problems == [] and [r["lot"] is not None for r in led.cons] == [True]
    assert len(led.claim_rows("owner")) == 1


def test_M2_unsupported_movements_are_listed_never_silent():
    rows = [pi(1, "PI-A", 5, 200), dict(seq=2, voucher_type="Stock Entry", voucher_no="SE-5", detail="x", item="M1", wh="Main", qty=-1, se_type="Repack", purpose="Repack"),
            dict(seq=3, voucher_type="Subcontracting Receipt", voucher_no="SC-1", detail="y", item="M1", wh="Main", qty=3)]
    led, ev = run(rows)
    assert [e["type"] for e in ev] == ["purchase", "unsupported", "unsupported"]
    assert [(p[0], p[1]) for p in led.problems] == [("unsupported movement", "Stock Entry / Repack / SE-5"), ("unsupported movement", "Subcontracting Receipt / SC-1")]


def test_M2_internal_delivery_target_leg_moves_the_lot_not_a_return():
    rows = [pi(1, "PI-A", 5, 200),
            dict(sale(2, "DN-1", 3, 150), voucher_type="Delivery Note", internal_customer=1),
            dict(seq=3, voucher_type="Delivery Note", voucher_no="DN-1", detail="sDN-1", item="M1", wh="BR1", qty=3, net_rate=150, is_return=0, internal_customer=1)]
    led, _ = run(rows)
    assert led.problems == []
    assert [(led.lots[lot]["invoice"], n) for lot, n in led._q("M1", "BR1")] == [("PI-A", 3)]


def test_M2_internal_purchase_receipt_after_target_leg_does_not_double_the_lots_or_break_on_its_from_leg():
    rows = [pi(1, "PI-A", 5, 200),
            dict(sale(2, "DN-1", 3, 150), voucher_type="Delivery Note", internal_customer=1),
            dict(seq=3, voucher_type="Delivery Note", voucher_no="DN-1", detail="sDN-1", item="M1", wh="Transit", qty=3, net_rate=150, is_return=0, internal_customer=1),
            dict(seq=4, voucher_type="Purchase Receipt", voucher_no="PR-1", detail="p1", item="M1", wh="Transit", qty=-3, net_rate=150, is_return=0, internal_supplier=1, inter_company_ref="DN-1"),
            dict(seq=5, voucher_type="Purchase Receipt", voucher_no="PR-1", detail="p1", item="M1", wh="BR1", qty=3, net_rate=150, is_return=0, internal_supplier=1, inter_company_ref="DN-1", supplier="INT")]
    led, _ = run(rows)
    assert led.problems == []
    assert led.stock("BR1", "M1") == [("PI-A", 3)] and led.stock("Transit", "M1") == []


def test_M2_return_without_detail_link_matches_by_voucher_and_item_oldest_first():
    rows = [pi(1, "PI-A", 10, 200), sale(2, "SI-1", 4, 100),
            dict(seq=3, voucher_type="Sales Invoice", voucher_no="SI-R", detail="r1", item="M1", wh="Main", qty=3, is_return=1, return_against="SI-1", against_detail=None, customer="C1", net_rate=100)]
    led, _ = run(rows)
    assert led.problems == []
    assert sum(n for _, n in led.stock("Main", "M1")) == 9
    assert led.claim_rows("owner")[0]["qty"] == 1


def test_M2_return_with_no_link_at_all_is_listed_as_a_problem():
    rows = [pi(1, "PI-A", 10, 200), sale(2, "SI-1", 4, 100),
            dict(seq=3, voucher_type="Sales Invoice", voucher_no="SI-R", detail="r1", item="M1", wh="Main", qty=3, is_return=1, return_against=None, against_detail=None, customer="C1")]
    led, _ = run(rows)
    assert [p[0] for p in led.problems] == ["return beyond sold"]


# ---- B1: static SQL in the season report (the paris-audit gate no_sql_built_from_variable_text)
def test_B1_season_report_sql_is_constant_text():
    f = APP / "paris_erp" / "paris_erp" / "report" / "paris_season_sell_through" / "paris_season_sell_through.py"
    tree = ast.parse(f.read_text())
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "sql"]
    assert len(calls) == 2
    for c in calls:
        assert isinstance(c.args[0], ast.Constant) and isinstance(c.args[0].value, str), "frappe.db.sql query must be a constant string"


# ---- m4: price-drops view honours the season filter
def test_m4_drops_view_filters_by_season():
    src = (APP / "paris_erp" / "paris_erp" / "report" / "paris_supplier_claim" / "paris_supplier_claim.py").read_text()
    assert 'filters.get("season")' in src.split('view == "Price drops"')[1].split('view == "Supplier"')[0]


# ---- RF2r1 (docs/reviews/RF2_suppl_r1.md): N1, n1, n2, N2 (written BEFORE the fixes)
def _dn(seq, no, wh, q, ret=0, det="l1", ra=None, ad=None):
    return dict(voucher_type="Delivery Note", seq=seq, voucher_no=no, detail=det, item="M1", wh=wh, qty=q, net_rate=150, conversion_factor=1, customer="BR", is_return=ret,
                internal_customer=1, return_against=ra, against_detail=ad)


def test_N1_internal_delivery_return_moves_the_lots_back_target_leg_first():
    rows = [pi(1, "PI-A", 5, 200), _dn(2, "DN-1", "Main", -3), _dn(3, "DN-1", "BR1", 3),
            _dn(4, "DN-R", "BR1", -3, 1, "l2", "DN-1", "l1"), _dn(5, "DN-R", "Main", 3, 1, "l2", "DN-1", "l1")]
    led, _ = run(rows)
    assert sum(n for _, n in led.stock("Main", "M1")) == 5
    assert led.stock("BR1", "M1") == []
    assert led.problems == []


def test_N1_internal_return_source_leg_first_also_ok():
    rows = [pi(1, "PI-A", 5, 200), _dn(2, "DN-1", "Main", -3), _dn(3, "DN-1", "BR1", 3),
            _dn(4, "DN-R", "Main", 3, 1, "l2", "DN-1", "l1"), _dn(5, "DN-R", "BR1", -3, 1, "l2", "DN-1", "l1")]
    led, _ = run(rows)
    assert sum(n for _, n in led.stock("Main", "M1")) == 5 and led.stock("BR1", "M1") == [] and led.problems == []


def test_N1_lone_negative_return_leg_is_listed_never_abs():
    led, ev = run([pi(1, "PI-A", 5, 200), _dn(2, "DN-R", "BR1", -3, 1, "l2", "DN-1", "l1")])
    assert sum(n for _, n in led.stock("Main", "M1")) == 5 and sum(n for _, n in led.stock("BR1", "M1")) == 0
    assert any(e["type"] == "unsupported" for e in ev) and any(p[0] == "unsupported movement" for p in led.problems)


def test_N1_plain_customer_return_still_returns_to_stock():
    rows = [pi(1, "PI-A", 5, 200), sale(2, "SI-1", 3, 300), dict(sale(3, "SI-R", 1, 300), qty=1, is_return=1, return_against="SI-1", against_detail="sSI-1")]
    led, _ = run(rows)
    assert sum(n for _, n in led.stock("Main", "M1")) == 3


def test_n1_problem_note_counts_only_unsupported_movements():
    probs = [("unsupported movement", "x", 1), ("negative stock", "s", 2), ("return beyond sold", "l", 1)]
    s = LL.problem_summary(probs)
    assert s["unsupported"] == 1 and s["other"] == 2


def test_n2_batch_reconciliation_legs_use_the_final_balance():
    rows = [pi(1, "PI-A", 10, 200),
            dict(seq=2, voucher_type="Stock Reconciliation", voucher_no="SR-1", detail="r1", item="M1", wh="Main", qty=-10, qty_after=0, purpose="Stock Reconciliation"),
            dict(seq=3, voucher_type="Stock Reconciliation", voucher_no="SR-1", detail="r1", item="M1", wh="Main", qty=9, qty_after=9, purpose="Stock Reconciliation")]
    led, _ = run(rows)
    assert sum(n for _, n in led.stock("Main", "M1")) == 9
    assert led.shrinkage == [("PI-A", 1)]


def test_N2_runtime_script_is_strict():
    src = (pathlib.Path(__file__).parent / "f2_runtime_attacks.py").read_text()
    assert "paris_erp.paris_erp.report.paris_supplier_claim.paris_supplier_claim" in src
    assert "from paris_erp.report" not in src
    tree = ast.parse(src)
    refused = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_refused")
    seg = ast.get_source_segment(src, refused)
    assert "PermissionError" in seg and "return not res" not in seg      # "no rows" must never count as refused
    assert "positive_control" in src and "frappe.response" in src         # owner gets rows; export leaves no file content
