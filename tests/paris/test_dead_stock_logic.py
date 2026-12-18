"""F19 (D-084) dead / slow stock alert: the pure rules (paris_erp/dead_stock_logic.py, no Frappe).
Written before the code (tests first). Covers: the owner's settings (defaults, ranges, a damaged row), plain-text arguments, size / colour,
the movement kinds, days since the last sale (or since the first arrival when never sold), the season sell-through (opening + received in the
season), the no-sale and slow rules and their boundaries, pending POS invoices counted as sales, a customer return, the suggested action
(transfer to the branch where it sells, return to an allowed supplier, bundle for a few odd pieces, markdown and the deeper markdown), chain rows,
the FIFO value of what is left (oldest lots first, pending POS consumed first, an incomplete ledger flagged), the view (no cost for a non-cost
reader, the other branch hidden from a branch-scoped person, no chain rows for him), the week key and the mark rules (no mark after Done)."""
import datetime as dt
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"))

from paris_erp import dead_stock_logic as L  # noqa: E402

TODAY = dt.date(2026, 12, 12)


def d(n):
    return TODAY - dt.timedelta(days=n)


def mv(item, branch, days_ago, qty, vt="Sales Invoice", purpose=None):
    return {"item_code": item, "branch": branch, "date": d(days_ago), "actual_qty": qty, "voucher_type": vt, "purpose": purpose}


CFG = L.norm_settings({})


# ---------------------------------------------------------------- settings
def test_defaults_are_the_documented_ones():
    assert L.DEFAULTS["dsa_no_sale_days"] == 60
    assert CFG["dsa_no_sale_days"] == 60 and CFG["dsa_sell_through_pct"] == 20 and CFG["dsa_markdown_pct"] == 20
    assert CFG["dsa_return_suppliers"] == []


def test_settings_missing_or_blank_is_the_default_never_zero():
    cfg = L.norm_settings({"dsa_no_sale_days": None, "dsa_sell_through_pct": ""})
    assert cfg["dsa_no_sale_days"] == 60 and cfg["dsa_sell_through_pct"] == 20


@pytest.mark.parametrize("field,value", [("dsa_no_sale_days", 0), ("dsa_no_sale_days", 6), ("dsa_no_sale_days", 400), ("dsa_no_sale_days", 10.5),
                                         ("dsa_sell_through_pct", -1), ("dsa_sell_through_pct", 101), ("dsa_min_age_days", -1),
                                         ("dsa_markdown_pct", 0), ("dsa_markdown_pct", 91), ("dsa_bundle_max_qty", -1), ("dsa_no_sale_days", "abc")])
def test_settings_out_of_range_refused(field, value):
    with pytest.raises(ValueError):
        L.norm_settings({field: value})


def test_return_suppliers_one_per_line():
    cfg = L.norm_settings({"dsa_return_suppliers": " Sup A \n\nSup B\r\nSup A"})
    assert cfg["dsa_return_suppliers"] == ["Sup A", "Sup B"]


@pytest.mark.parametrize("v", [["like", "%"], {"a": 1}, True, ("x",)])
def test_scalar_arg_refuses_lists_and_objects(v):
    with pytest.raises(ValueError):
        L.scalar_arg(v)


def test_scalar_arg_plain():
    assert L.scalar_arg("  W1 ") == "W1" and L.scalar_arg("") is None and L.scalar_arg(None) is None and L.scalar_arg(5) == "5"


def test_size_colour_from_attributes():
    assert L.size_colour([("T Size", "M"), ("T Colour", "BLK")]) == ("M", "BLK")
    assert L.size_colour([("مقاس", "40"), ("لون", "أحمر")]) == ("40", "أحمر")
    assert L.size_colour([]) == (None, None)


# ---------------------------------------------------------------- kinds
@pytest.mark.parametrize("vt,qty,purpose,kind", [
    ("Sales Invoice", -2, None, "sale"), ("POS Invoice", -1, None, "sale"), ("Delivery Note", -3, None, "sale"),
    ("Sales Invoice", 1, None, "sale_return"), ("Purchase Receipt", 5, None, "arrival"), ("Purchase Invoice", 5, None, "arrival"),
    ("Purchase Receipt", -2, None, "out"), ("Stock Entry", 4, "Material Transfer", "arrival"), ("Stock Entry", -4, "Material Transfer", "out"),
    ("Stock Entry", 4, "Material Receipt", "arrival"), ("Stock Reconciliation", 3, None, "adjust_in"), ("Stock Reconciliation", -3, None, "out")])
def test_classify(vt, qty, purpose, kind):
    assert L.classify({"voucher_type": vt, "actual_qty": qty, "purpose": purpose})[0] == kind


# ---------------------------------------------------------------- stats and rules
def base_moves():
    return [
        mv("A", "W1", 100, 10, "Purchase Receipt"),        # A in W1: arrived 100 days ago, sold once 80 days ago -> no sale for 80 days
        mv("A", "W1", 80, -2),
        mv("A", "W2", 100, 10, "Purchase Receipt"),        # A in W2: sells well (recently)
        mv("A", "W2", 10, -4), mv("A", "W2", 3, -3),
        mv("B", "W1", 50, 20, "Purchase Receipt"),        # B in W1: sold 2 of 20 in the season (10%), last sale 5 days ago -> slow
        mv("B", "W1", 5, -2),
        mv("C", "W1", 10, 10, "Purchase Receipt"),        # C in W1: new, not sold yet: neither dead nor slow (too young)
    ]


WIN = {"A": (d(120), TODAY), "B": (d(60), TODAY), "C": (d(60), TODAY)}
ONHAND = {("A", "W1"): 8, ("A", "W2"): 3, ("B", "W1"): 18, ("C", "W1"): 10}
ITEMS = {k: {"model": k + "-T", "size": "M", "colour": "BLK", "item_group": "G", "season": "Summer 2026"} for k in "ABC"}


def run(moves=None, onhand=None, cfg=CFG, suppliers=None, pending=None, windows=WIN, values=None):
    st = L.stats(moves if moves is not None else base_moves(), TODAY, windows, recent_days=cfg["dsa_no_sale_days"], pending=pending or [])
    return L.analyse(st, onhand or ONHAND, ITEMS, cfg, TODAY, suppliers=suppliers or {}, values=values)


def find(rows, item, branch):
    r = [x for x in rows if x["item_code"] == item and x["branch"] == branch]
    return r[0] if len(r) == 1 else None


def test_no_sale_for_n_days_is_dead():
    a1 = find(run(), "A", "W1")
    assert a1 and a1["reason"] == "NO_SALE" and a1["days_since_last_sale"] == 80 and a1["last_sale"] == str(d(80)) and a1["qty"] == 8


def test_selling_branch_is_not_listed():
    assert find(run(), "A", "W2") is None


def test_slow_sell_through_in_the_season():
    b1 = find(run(), "B", "W1")
    assert b1 and b1["reason"] == "SLOW" and b1["received"] == 20 and b1["sold"] == 2 and abs(b1["sell_through"] - 0.10) < 1e-9


def test_young_stock_is_not_slow():
    assert find(run(), "C", "W1") is None


def test_never_sold_counts_from_the_first_arrival():
    rows = run(moves=[mv("C", "W1", 70, 10, "Purchase Receipt")], onhand={("C", "W1"): 10})
    c1 = find(rows, "C", "W1")
    assert c1 and c1["reason"] == "NO_SALE" and c1["last_sale"] is None and c1["days_since_last_sale"] == 70


def test_boundary_exactly_n_days_is_dead_one_less_is_not():
    for days, dead in ((60, True), (59, False)):
        rows = run(moves=[mv("C", "W1", 90, 10, "Purchase Receipt"), mv("C", "W1", days, -9)], onhand={("C", "W1"): 1},
                   windows={"C": None})
        assert (find(rows, "C", "W1") is not None) == dead, days


def test_owner_setting_changes_the_days():
    cfg = L.norm_settings({"dsa_no_sale_days": 90})
    assert find(run(cfg=cfg), "A", "W1") is None
    cfg = L.norm_settings({"dsa_no_sale_days": 30})
    assert find(run(cfg=cfg), "A", "W1")["reason"] == "NO_SALE"


def test_slow_threshold_boundary():
    # 4 of 20 = 20%: not below 20% -> not slow; at 25% threshold it is
    moves = [mv("B", "W1", 50, 20, "Purchase Receipt"), mv("B", "W1", 5, -4)]
    assert find(run(moves=moves, onhand={("B", "W1"): 16}), "B", "W1") is None
    cfg = L.norm_settings({"dsa_sell_through_pct": 25})
    assert find(run(moves=moves, onhand={("B", "W1"): 16}, cfg=cfg), "B", "W1")["reason"] == "SLOW"


def test_season_opening_counts_as_available():
    moves = [mv("B", "W1", 200, 30, "Purchase Receipt"), mv("B", "W1", 150, -10), mv("B", "W1", 50, 10, "Purchase Receipt"), mv("B", "W1", 5, -3)]
    b1 = find(run(moves=moves, onhand={("B", "W1"): 27}), "B", "W1")
    assert b1["opening"] == 20 and b1["received"] == 10 and b1["available"] == 30 and b1["sold"] == 3 and b1["reason"] == "SLOW"


def test_no_season_no_sell_through_rule():
    rows = run(moves=[mv("B", "W1", 50, 20, "Purchase Receipt"), mv("B", "W1", 5, -2)], onhand={("B", "W1"): 18}, windows={"B": None})
    assert find(rows, "B", "W1") is None


def test_customer_return_lowers_sold_and_is_not_a_sale():
    moves = [mv("B", "W1", 50, 20, "Purchase Receipt"), mv("B", "W1", 40, -6), mv("B", "W1", 3, 3)]
    b1 = find(run(moves=moves, onhand={("B", "W1"): 17}), "B", "W1")
    assert b1["sold"] == 3 and b1["last_sale"] == str(d(40)) and b1["reason"] == "SLOW"


def test_pending_pos_invoice_is_a_sale():
    pend = [{"item_code": "A", "branch": "W1", "date": d(2), "qty": 1}]
    assert find(run(pending=pend), "A", "W1") is None


def test_transfer_in_is_an_arrival_and_transfer_out_not_a_sale():
    moves = [mv("C", "W2", 90, 10, "Purchase Receipt"), mv("C", "W2", 70, -10, "Stock Entry", "Material Transfer"),
             mv("C", "W1", 70, 10, "Stock Entry", "Material Transfer")]
    rows = run(moves=moves, onhand={("C", "W1"): 10}, windows={"C": None})
    c1 = find(rows, "C", "W1")
    assert c1 and c1["days_since_last_sale"] == 70 and c1["first_arrival"] == str(d(70)) and find(rows, "C", "W2") is None


def test_zero_or_negative_stock_not_listed():
    assert find(run(onhand={("A", "W1"): 0, ("A", "W2"): 3}), "A", "W1") is None


# ---------------------------------------------------------------- suggested action
def test_transfer_to_the_branch_where_it_sells():
    a1 = find(run(), "A", "W1")
    assert a1["action"] == "Transfer" and a1["target"] == "W2" and 1 <= a1["action_qty"] <= 8


def test_return_to_an_allowed_supplier():
    cfg = L.norm_settings({"dsa_return_suppliers": "Sup B"})
    b1 = find(run(cfg=cfg, suppliers={("B", "W1"): "Sup B"}), "B", "W1")
    assert b1["action"] == "Return" and b1["supplier"] == "Sup B"


def test_not_allowed_supplier_is_no_return():
    cfg = L.norm_settings({"dsa_return_suppliers": "Sup X"})
    b1 = find(run(cfg=cfg, suppliers={("B", "W1"): "Sup B"}), "B", "W1")
    assert b1["action"] == "Markdown"


def test_bundle_for_a_few_odd_pieces():
    rows = run(moves=[mv("C", "W1", 90, 10, "Purchase Receipt"), mv("C", "W1", 70, -8)], onhand={("C", "W1"): 2}, windows={"C": None})
    assert find(rows, "C", "W1")["action"] == "Bundle"


def test_markdown_and_deeper_markdown_when_twice_as_old():
    b1 = find(run(), "B", "W1")
    assert b1["action"] == "Markdown" and b1["markdown_pct"] == 20
    rows = run(moves=[mv("C", "W1", 200, 10, "Purchase Receipt"), mv("C", "W1", 130, -2)], onhand={("C", "W1"): 8}, windows={"C": None})
    assert find(rows, "C", "W1")["markdown_pct"] == 40


def test_markdown_cap():
    cfg = L.norm_settings({"dsa_markdown_pct": 60})
    rows = run(moves=[mv("C", "W1", 200, 10, "Purchase Receipt"), mv("C", "W1", 130, -2)], onhand={("C", "W1"): 8}, windows={"C": None}, cfg=cfg)
    assert find(rows, "C", "W1")["markdown_pct"] == L.MAX_MARKDOWN


# ---------------------------------------------------------------- chain rows
def test_chain_row_sums_the_branches_and_is_not_dead_when_one_branch_sells():
    rows = run()
    assert find(rows, "A", L.CHAIN) is None              # A sells in W2: chain-wide it is not dead
    b = find(rows, "B", L.CHAIN)
    assert b and b["chain"] and b["qty"] == 18 and b["reason"] == "SLOW" and b["action"] in ("Markdown", "Return", "Bundle")


def test_chain_dead_when_no_branch_sells():
    moves = [mv("C", "W1", 90, 5, "Purchase Receipt"), mv("C", "W2", 90, 5, "Purchase Receipt"), mv("C", "W2", 75, -1)]
    rows = run(moves=moves, onhand={("C", "W1"): 5, ("C", "W2"): 4}, windows={"C": None})
    c = find(rows, "C", L.CHAIN)
    assert c and c["qty"] == 9 and c["days_since_last_sale"] == 75 and c["reason"] == "NO_SALE"


# ---------------------------------------------------------------- FIFO value
def test_fifo_value_oldest_lots_first_after_pending_pos():
    # lots oldest first: 2 @ 40, 5 @ 60; one piece sold on a POS invoice not yet consolidated
    v, complete = L.fifo_value([(2, 40), (5, 60)], pending_qty=1, on_hand=6)
    assert v == 40 + 5 * 60 and complete


def test_fifo_value_incomplete_when_the_ledger_has_fewer_pieces():
    v, complete = L.fifo_value([(2, 40)], pending_qty=0, on_hand=5)
    assert v == 80 and not complete


def test_fifo_value_more_pieces_in_the_ledger_values_the_oldest_kept():
    v, complete = L.fifo_value([(2, 40), (5, 60)], pending_qty=0, on_hand=3)
    assert v == 2 * 40 + 60 and not complete


def test_fifo_value_in_the_row_and_chain_sum():
    rows = run(values={("A", "W1"): (400, True), ("B", "W1"): (900, True), ("C", "W1"): (500, False)})
    assert find(rows, "A", "W1")["fifo_value"] == 400
    assert find(rows, "B", L.CHAIN)["fifo_value"] == 900


# ---------------------------------------------------------------- the view
def owner_v():
    return {"chain": True, "branches": set(), "cost": True}


def mgr_v():
    return {"chain": False, "branches": {"W1"}, "cost": False}


MONEY = ("rate", "cost", "amount", "price", "margin", "valuation", "value")


def money_keys(rows):
    return sorted({k for r in rows for k in r if any(w in k.lower() for w in MONEY)})


def test_owner_view_keeps_cost_and_target():
    rows = run(values={("A", "W1"): (400, True)})
    v = L.view_rows(rows, owner_v())
    a1 = find(v, "A", "W1")
    assert a1["fifo_value"] == 400 and a1["target"] == "W2" and find(v, "B", L.CHAIN)


def test_manager_view_no_cost_no_other_branch_no_chain():
    rows = run(values={("A", "W1"): (400, True)})
    v = L.view_rows(rows, mgr_v())
    assert not money_keys(v), money_keys(v)
    assert {r["branch"] for r in v} == {"W1"}
    a1 = find(v, "A", "W1")
    assert a1["action"] == "Transfer" and a1["target"] is None and a1["target_hidden"]


def test_cost_reader_without_chain_never_sees_another_branch():
    v = L.view_rows(run(), {"chain": False, "branches": {"W2"}, "cost": True})
    assert all(r["branch"] == "W2" for r in v)


# ---------------------------------------------------------------- week and marks
def test_week_key():
    assert L.week_key(dt.date(2026, 12, 12)) == "2026-W50" and L.week_key(dt.date(2027, 1, 1)) == "2026-W53"


def test_mark_rules():
    ok = dict(action="Markdown", markdown_pct=20, target=None, source="W1", branches={"W1", "W2"}, in_list=True, state=None)
    assert L.mark_problem(**ok) is None
    assert L.mark_problem(**dict(ok, action="Delete")) == "BAD_PAYLOAD"
    assert L.mark_problem(**dict(ok, markdown_pct=None)) == "BAD_PAYLOAD"
    assert L.mark_problem(**dict(ok, markdown_pct=95)) == "BAD_PAYLOAD"
    assert L.mark_problem(**dict(ok, action="Transfer", target=None)) == "BAD_PAYLOAD"
    assert L.mark_problem(**dict(ok, action="Transfer", target="W1")) == "BAD_PAYLOAD"
    assert L.mark_problem(**dict(ok, action="Transfer", target="W9")) == "BAD_PAYLOAD"
    assert L.mark_problem(**dict(ok, action="Transfer", target="W2", markdown_pct=None)) is None
    assert L.mark_problem(**dict(ok, in_list=False)) == "DSA_NOT_IN_LIST"
    assert L.mark_problem(**dict(ok, state="Marked")) is None             # a new mark replaces an open one
    assert L.mark_problem(**dict(ok, state="Done")) == "DSA_CLOSED"
    assert L.mark_problem(**dict(ok, state="Dropped")) == "DSA_CLOSED"


def test_mark_state_latest_wins():
    marks = [{"branch": "W1", "item_code": "A", "status": "Marked", "seq": 1}, {"branch": "W1", "item_code": "A", "status": "Done", "seq": 2},
             {"branch": "W2", "item_code": "A", "status": "Marked", "seq": 3}]
    st = L.mark_states(marks)
    assert st[("W1", "A")]["status"] == "Done" and st[("W2", "A")]["status"] == "Marked"


def test_close_rules():
    assert L.close_problem("Done", None) == "DSA_NO_MARK"
    assert L.close_problem("Done", "Marked") is None
    assert L.close_problem("Done", "Done") == "DSA_CLOSED"
    assert L.close_problem("Maybe", "Marked") == "BAD_PAYLOAD"


def test_owner_message_has_no_figures():
    msg = L.owner_message("2026-W50")
    assert "2026-W50" in msg and all(w not in msg for w in ("EGP", "جنيه"))


def test_labels_arabic():
    assert L.LABELS_AR["title"] and L.LABELS_AR["Transfer"] and L.LABELS_AR["Markdown"]
