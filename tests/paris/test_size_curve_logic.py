"""F23 SIZE CURVE PER BRANCH (D-085). Pure-Python tests on paris_erp/size_curve_logic.py (no Frappe):
  python3 -m pytest -q tests/paris/test_size_curve_logic.py
Written first (D-094): they fail until size_curve_logic.py exists. Fake data only."""
import json
import pathlib
import sys
from datetime import date, timedelta

import pytest

APP = pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"
PKG = APP / "paris_erp"
sys.path.insert(0, str(APP))
from paris_erp import size_curve_logic as L  # noqa: E402

D0 = date(2026, 3, 1)


def d(n):
    return D0 + timedelta(days=n)


ITEMS = {
    "S-BLK": {"group": "Shirts", "season": "Summer 2026", "size": "S", "colour": "BLK", "model": "SH1"},
    "M-BLK": {"group": "Shirts", "season": "Summer 2026", "size": "M", "colour": "BLK", "model": "SH1"},
    "M-WHT": {"group": "Shirts", "season": "Summer 2026", "size": "M", "colour": "WHT", "model": "SH1"},
    "L-BLK": {"group": "Shirts", "season": "Summer 2026", "size": "L", "colour": "BLK", "model": "SH1"},
}


def ev(item, br, day, qty, vt="Stock Entry", purpose="Material Receipt", after=None, seq=0):
    return {"item_code": item, "branch": br, "date": d(day), "seq": seq, "actual_qty": qty, "voucher_type": vt, "purpose": purpose,
            "qty_after": after}


def sale(item, br, day, qty, seq=0):
    return ev(item, br, day, -qty, "Sales Invoice", None, seq=seq)


def ret(item, br, day, qty):
    return ev(item, br, day, qty, "Sales Invoice", None)


def tr(item, src, tgt, day, qty):
    return [ev(item, src, day, -qty, "Stock Entry", "Material Transfer"), ev(item, tgt, day, qty, "Stock Entry", "Material Transfer")]


def rows_by(out, branch, key):
    r = [x for x in out if x["branch"] == branch and x["key"] == key]
    assert len(r) == 1, (branch, key, out)
    return r[0]


def scenario():
    """W1: S/M/L 10 each (M = 6 BLK + 4 WHT) on day 0; M sells out on day 5; S and L keep selling afterwards; 2 L go to W2 on day 10."""
    rows = [ev("S-BLK", "W1", 0, 10), ev("M-BLK", "W1", 0, 6), ev("M-WHT", "W1", 0, 4), ev("L-BLK", "W1", 0, 10),
            ev("S-BLK", "W2", 0, 5), ev("M-BLK", "W2", 0, 5), ev("L-BLK", "W2", 0, 5),
            sale("S-BLK", "W1", 5, 2), sale("M-BLK", "W1", 5, 6), sale("M-WHT", "W1", 5, 4),
            sale("S-BLK", "W1", 10, 3), sale("L-BLK", "W1", 10, 1),
            sale("M-BLK", "W2", 5, 2)]
    rows += tr("L-BLK", "W1", "W2", 10, 2)
    return rows


# ---------------------------------------------------------------- size and colour from the variant attributes
def test_size_and_colour_from_attributes_default_keywords():
    sk, ck = L.keywords(L.TEXT_DEFAULTS["szc_size_attributes"]), L.keywords(L.TEXT_DEFAULTS["szc_colour_attributes"])
    assert L.size_colour([("TEST Size", "XL"), ("TEST Color", "NVY")], sk, ck) == ("XL", "NVY")
    assert L.size_colour([("اللون", "أحمر"), ("المقاس", "42")], sk, ck) == ("42", "أحمر")
    assert L.size_colour([("Colour", "RED")], sk, ck) == (L.NO_SIZE, "RED")
    assert L.size_colour([], sk, ck) == (L.NO_SIZE, L.NO_COLOUR)
    assert L.size_colour([("Fabric", "Cotton")], sk, ck) == (L.NO_SIZE, L.NO_COLOUR)


def test_keywords_case_and_blank_lines():
    assert L.keywords(" Size \n\nمقاس\n") == ["size", "مقاس"]
    assert L.size_colour([("SIZE", "m")], ["size"], ["color"]) == ("m", L.NO_COLOUR)


def test_size_order_known_numbers_then_alpha():
    order = sorted(["XL", "S", "2XL", "M", "38", "36", L.NO_SIZE, "Free", "XS", "L"], key=lambda s: L.size_rank(s))
    assert order[:6] == ["XS", "S", "M", "L", "XL", "2XL"]
    assert order[6:8] == ["36", "38"]
    assert order[-1] == L.NO_SIZE
    # the attribute's own value order wins when given
    assert sorted(["S", "M", "L"], key=lambda s: L.size_rank(s, {"L": 0, "M": 1, "S": 2})) == ["L", "M", "S"]


# ---------------------------------------------------------------- what a stock movement is
def test_classify_movements():
    assert L.classify("Sales Invoice", None, -2) == "sale"
    assert L.classify("POS Invoice", None, -1) == "sale"
    assert L.classify("Delivery Note", None, -1) == "sale"
    assert L.classify("Sales Invoice", None, 1) == "return"
    assert L.classify("Purchase Receipt", None, 5) == "receipt"
    assert L.classify("Purchase Invoice", None, -1) == "receipt"          # a purchase return lowers what was received
    assert L.classify("Stock Entry", "Material Receipt", 5) == "receipt"
    assert L.classify("Stock Entry", "Material Transfer", 5) == "transfer_in"
    assert L.classify("Stock Entry", "Material Transfer", -5) == "transfer_out"
    assert L.classify("Stock Entry", "Send to Warehouse", -5) == "transfer_out"
    assert L.classify("Stock Entry", "Receive at Warehouse", 5) == "transfer_in"
    assert L.classify("Stock Entry", "Material Issue", -1) == "adjust"
    assert L.classify("Stock Reconciliation", None, 0) == "adjust"
    assert L.classify("Something New", None, 3) == "adjust"


# ---------------------------------------------------------------- the curve
def test_curve_shares_sold_vs_received_per_branch():
    out = L.curve(scenario(), ITEMS, d(0), d(20))
    s, m, lg = rows_by(out, "W1", "S"), rows_by(out, "W1", "M"), rows_by(out, "W1", "L")
    assert (s["received"], s["sold"], s["closing"], s["available"]) == (10, 5, 5, 10)
    assert (m["received"], m["sold"], m["closing"]) == (10, 10, 0)
    assert (lg["received"], lg["transfer_out"], lg["sold"], lg["closing"], lg["available"]) == (10, 2, 1, 7, 8)
    assert s["share_sold"] == pytest.approx(5 / 16) and m["share_sold"] == pytest.approx(10 / 16) and lg["share_sold"] == pytest.approx(1 / 16)
    assert s["share_available"] == pytest.approx(10 / 28) and lg["share_available"] == pytest.approx(8 / 28)
    assert m["sell_through"] == pytest.approx(1.0) and lg["sell_through"] == pytest.approx(1 / 8)


def test_transfer_counted_as_received_by_the_other_branch():
    out = L.curve(scenario(), ITEMS, d(0), d(20))
    w2 = rows_by(out, "W2", "L")
    assert (w2["received"], w2["transfer_in"], w2["transfer_out"], w2["available"], w2["closing"]) == (5, 2, 0, 7, 7)
    # chain-wide the transfer is neither received nor sent: it moves stock between branches
    ch = L.curve(scenario(), ITEMS, d(0), d(20), chain=True)
    c = rows_by(ch, L.CHAIN, "L")
    assert (c["received"], c["available"], c["sold"], c["closing"]) == (15, 15, 1, 14)
    assert c["transfer_in"] == c["transfer_out"] == 2


def test_size_that_ran_out_early_while_others_kept_selling():
    out = L.curve(scenario(), ITEMS, d(0), d(20))
    m = rows_by(out, "W1", "M")
    assert m["stockout_date"] == d(5).isoformat()
    assert m["days_out"] == 16                     # day 5 to day 20, end of day stock 0
    assert m["others_sold_while_out"] == 4         # S 3 and L 1 on day 10
    assert m["flag"] == "early_out"
    assert m["days_in_stock"] == 5                 # days 0..4
    # Fable review finding 1 (D-072 record): the estimate was 10 / 5 x 16 = 32 (uncapped); it is now capped at the units sold
    assert m["lost_estimate"] == pytest.approx(min(10 / 5 * 16, 10))
    assert m["demand"] == pytest.approx(10 + 10)


def test_no_early_flag_when_nothing_else_sold_after_the_stockout():
    rows = [ev("S-BLK", "W1", 0, 2), ev("M-BLK", "W1", 0, 5), sale("S-BLK", "W1", 3, 2), sale("M-BLK", "W1", 3, 1)]
    out = L.curve(rows, ITEMS, d(0), d(10))
    s = rows_by(out, "W1", "S")
    assert s["stockout_date"] == d(3).isoformat() and s["others_sold_while_out"] == 0 and s["flag"] != "early_out"


def test_sales_on_the_stockout_day_itself_do_not_count_as_while_out():
    rows = [ev("S-BLK", "W1", 0, 1), ev("M-BLK", "W1", 0, 5), sale("S-BLK", "W1", 2, 1), sale("M-BLK", "W1", 2, 2)]
    s = rows_by(L.curve(rows, ITEMS, d(0), d(5)), "W1", "S")
    assert s["stockout_date"] == d(2).isoformat() and s["others_sold_while_out"] == 0


def test_size_left_over():
    out = L.curve(scenario(), ITEMS, d(0), d(20), leftover_ratio=0.5)
    assert rows_by(out, "W1", "L")["flag"] == "leftover"      # 1/8 sold against 16/28 for the category
    assert rows_by(out, "W1", "S")["flag"] == ""
    out = L.curve(scenario(), ITEMS, d(0), d(20), leftover_ratio=0.1)
    assert rows_by(out, "W1", "L")["flag"] == ""             # the owner's ratio decides


def test_nothing_sold_no_leftover_flags_and_no_division_by_zero():
    rows = [ev("S-BLK", "W1", 0, 3), ev("M-BLK", "W1", 0, 3)]
    out = L.curve(rows, ITEMS, d(0), d(5))
    for r in out:
        assert r["share_sold"] == 0 and r["flag"] == "" and r["sell_through"] == 0


def test_empty_input_gives_no_rows():
    assert L.curve([], ITEMS, d(0), d(5)) == []
    assert L.curve([], {}, d(0), d(5), chain=True) == []


def test_one_size_only():
    rows = [ev("S-BLK", "W1", 0, 4), sale("S-BLK", "W1", 1, 1)]
    out = L.curve(rows, ITEMS, d(0), d(5))
    assert len(out) == 1 and out[0]["share_sold"] == 1 and out[0]["share_available"] == 1 and out[0]["flag"] == ""


def test_customer_returns_lower_sold():
    rows = [ev("S-BLK", "W1", 0, 5), sale("S-BLK", "W1", 1, 3), ret("S-BLK", "W1", 2, 1)]
    s = rows_by(L.curve(rows, ITEMS, d(0), d(5)), "W1", "S")
    assert (s["sales"], s["returned"], s["sold"], s["closing"]) == (3, 1, 2, 3)
    # a return of an earlier season's sale never makes sold negative
    rows = [ev("S-BLK", "W1", 0, 5), sale("S-BLK", "W1", 1, 3), ret("S-BLK", "W1", 8, 2)]
    s = rows_by(L.curve(rows, ITEMS, d(5), d(10)), "W1", "S")
    assert s["sold"] == 0 and s["returned"] == 2


def test_season_boundaries_opening_and_period():
    out = L.curve(scenario(), ITEMS, d(10), d(20))
    s = rows_by(out, "W1", "S")
    assert (s["opening"], s["received"], s["sold"], s["available"]) == (8, 0, 3, 8)
    m = rows_by(out, "W1", "M")
    assert m["opening"] == 0 and m["sold"] == 0 and m["stockout_date"] is None   # it ran out before the period
    assert m["days_out"] == 11                                                    # but it was out for the whole period
    # movements after the end are ignored
    out = L.curve(scenario(), ITEMS, d(0), d(4))
    assert rows_by(out, "W1", "M")["sold"] == 0 and rows_by(out, "W1", "M")["closing"] == 10


def test_never_stocked_size_is_not_a_stockout():
    rows = [ev("S-BLK", "W1", 0, 3), sale("S-BLK", "W1", 1, 1), sale("M-BLK", "W1", 1, 0)]
    out = L.curve(rows, ITEMS, d(0), d(5))
    for r in out:
        if r["key"] == "M":
            assert r["stockout_date"] is None and r["days_out"] == 0


def test_stock_reconciliation_sets_the_balance():
    rows = [ev("S-BLK", "W1", 0, 5), sale("S-BLK", "W1", 1, 1),
            ev("S-BLK", "W1", 2, 0, "Stock Reconciliation", None, after=0), sale("M-BLK", "W1", 4, 0)]
    s = rows_by(L.curve(rows, ITEMS, d(0), d(5)), "W1", "S")
    assert s["closing"] == 0 and s["adjust"] == -4 and s["stockout_date"] == d(2).isoformat()


def test_qty_after_is_read_only_for_stock_reconciliation():
    # a stale qty_after on a sale (a backdated entry not yet reposted) must not change the balance
    rows = [ev("S-BLK", "W1", 0, 5), dict(sale("S-BLK", "W1", 1, 1), qty_after=99)]
    assert rows_by(L.curve(rows, ITEMS, d(0), d(5)), "W1", "S")["closing"] == 4


def test_colour_and_size_colour_dimensions():
    out = L.curve(scenario(), ITEMS, d(0), d(20), dim="colour")
    blk, wht = rows_by(out, "W1", "BLK"), rows_by(out, "W1", "WHT")
    assert (blk["sold"], wht["sold"]) == (12, 4)
    out = L.curve(scenario(), ITEMS, d(0), d(20), dim="size_colour")
    assert rows_by(out, "W1", "M / WHT")["sold"] == 4
    with pytest.raises(ValueError):
        L.curve(scenario(), ITEMS, d(0), d(20), dim="price")


def test_unknown_items_are_ignored_and_order_is_deterministic():
    rows = scenario() + [ev("OTHER", "W1", 0, 9)]
    a = L.curve(rows, ITEMS, d(0), d(20))
    b = L.curve(list(reversed(rows)), dict(reversed(list(ITEMS.items()))), d(0), d(20))
    assert a == b
    assert [(r["branch"], r["key"]) for r in a] == [("W1", "S"), ("W1", "M"), ("W1", "L"), ("W2", "S"), ("W2", "M"), ("W2", "L")]


def test_groups_by_category_and_season():
    items = dict(ITEMS, **{"P-S": {"group": "Pants", "season": "Summer 2026", "size": "S", "colour": "BLK", "model": "P1"}})
    rows = scenario() + [ev("P-S", "W1", 0, 4), sale("P-S", "W1", 1, 4)]
    out = L.curve(rows, items, d(0), d(20))
    p = [r for r in out if r["group"] == "Pants"]
    assert len(p) == 1 and p[0]["share_sold"] == 1                 # its own category: shares never mix categories
    assert rows_by([r for r in out if r["group"] == "Shirts"], "W1", "S")["share_sold"] == pytest.approx(5 / 16)


def test_no_money_in_the_curve():
    for r in L.curve(scenario(), ITEMS, d(0), d(20), chain=True):
        assert not [k for k in r if any(w in k for w in L.MONEY_WORDS)]


# ---------------------------------------------------------------- who sees which rows
def test_view_rows_branch_scope():
    out = L.curve(scenario(), ITEMS, d(0), d(20)) + L.curve(scenario(), ITEMS, d(0), d(20), chain=True)
    mine = L.view_rows(out, {"chain": False, "branches": {"W1"}})
    assert mine and {r["branch"] for r in mine} == {"W1"}
    assert L.view_rows(out, {"chain": False, "branches": set()}) == []
    assert {r["branch"] for r in L.view_rows(out, {"chain": True, "branches": set()})} == {"W1", "W2", L.CHAIN}


# ---------------------------------------------------------------- the split of a new receipt
def test_split_proportional_whole_pieces_never_more_than_received():
    a = L.split_line(9, {"W1": 5, "W2": 4}, 1)
    assert a == {"W1": 5, "W2": 4}
    a = L.split_line(10.7, {"W1": 1, "W2": 1, "W3": 1}, 1)
    assert sum(a.values()) == 10 and all(isinstance(v, int) for v in a.values())
    assert a == {"W1": 4, "W2": 3, "W3": 3}            # tie on the remainder: the bigger weight, then the branch name


def test_split_minimum_per_branch():
    assert L.split_line(3, {"W1": 1, "W2": 1}, 2) == {"W1": 3}       # W2 would get 1 < 2: dropped, W1 takes all
    assert L.split_line(3, {"W1": 2, "W2": 1}, 2) == {"W1": 3}
    a = L.split_line(10, {"W1": 6, "W2": 3, "W3": 1}, 2)
    assert a == {"W1": 7, "W2": 3}                                     # W3 (1 piece) dropped, its piece goes by weight
    assert all(v >= 2 for v in a.values())
    # the whole quantity below the minimum: it all goes to the branch with the biggest demand
    assert L.split_line(1, {"W1": 1, "W2": 5}, 3) == {"W2": 1}


def test_split_edge_cases():
    assert L.split_line(0, {"W1": 1}, 1) == {}
    assert L.split_line(0.9, {"W1": 1}, 1) == {}
    assert L.split_line(5, {}, 1) == {}
    assert L.split_line(4, {"W1": 0, "W2": 0}, 1) == {"W1": 2, "W2": 2}      # no demand anywhere: equal
    assert L.split_line(5, {"W2": 0, "W1": 0}, 1) == {"W1": 3, "W2": 2}      # deterministic tie: branch name
    with pytest.raises(ValueError):
        L.split_line(-1, {"W1": 1}, 1)


def test_split_deterministic_whatever_the_order():
    w = {"B": 1.0, "A": 1.0, "C": 1.0}
    assert L.split_line(4, w, 1) == L.split_line(4, dict(reversed(list(w.items()))), 1) == {"A": 2, "B": 1, "C": 1}


def test_weights_fall_back_from_size_to_category_to_equal():
    cur = L.curve(scenario(), ITEMS, d(0), d(20))
    w, basis = L.weights_for({"group": "Shirts", "season": "Summer 2026", "size": "S"}, cur, ["W1", "W2", "W3"])
    assert basis == "size" and w["W1"] == pytest.approx(5) and w.get("W2", 0) == 0
    w, basis = L.weights_for({"group": "Shirts", "season": "Winter 2027", "size": "M"}, cur, ["W1", "W2", "W3"])
    # Fable review finding 1 (D-072 record): W1's M demand was 42 (10 sold + 32 uncapped); with the cap it is 10 + 10
    assert basis == "size_any_season" and w["W1"] == pytest.approx(20) and w["W2"] == pytest.approx(2)
    w, basis = L.weights_for({"group": "Shirts", "season": "Summer 2026", "size": "4XL"}, cur, ["W1", "W2"])
    assert basis == "category" and w["W1"] == pytest.approx(5 + 20 + 1)
    w, basis = L.weights_for({"group": "Coats", "season": "Summer 2026", "size": "M"}, cur, ["W1", "W2"])
    assert basis == "equal" and w == {"W1": 1, "W2": 1}


def test_plan_respects_excluded_branches_and_source():
    cur = L.curve(scenario(), ITEMS, d(0), d(20))
    lines = [{"item_code": "S-BLK", "qty": 9, "warehouse": "CENTRAL", "group": "Shirts", "season": "Summer 2026", "size": "S"},
             {"item_code": "M-BLK", "qty": 7, "warehouse": "CENTRAL", "group": "Shirts", "season": "Summer 2026", "size": "M"}]
    plan = L.plan_split("PR-1", lines, cur, ["W1", "W2", "W3"], excluded=[], min_per_branch=1)
    by = {ln["item_code"]: ln for ln in plan["lines"]}
    # Fable review finding 1 (D-072 record): M-BLK was {"W1": 7} with W1's uncapped demand 42 : 2; capped it is 20 : 2, so 6 / 1
    assert by["S-BLK"]["alloc"] == {"W1": 9} and by["M-BLK"]["alloc"] == {"W1": 6, "W2": 1}
    tot = {}
    for t in plan["transfers"]:
        assert t["from"] == "CENTRAL"
        for it in t["items"]:
            tot[it["item_code"]] = tot.get(it["item_code"], 0) + it["qty"]
    assert tot == {"S-BLK": 9, "M-BLK": 7}
    plan = L.plan_split("PR-1", lines, cur, ["W1", "W2", "W3"], excluded=["W1"], min_per_branch=1)
    assert all("W1" not in ln["alloc"] for ln in plan["lines"])
    assert {ln["item_code"]: ln for ln in plan["lines"]}["S-BLK"]["alloc"] == {"W2": 9}            # equal / other branches only, never the excluded one
    assert all(t["to"] != "W1" for t in plan["transfers"])


def test_plan_source_branch_keeps_its_share_without_a_transfer():
    cur = L.curve(scenario(), ITEMS, d(0), d(20))
    lines = [{"item_code": "M-BLK", "qty": 44, "warehouse": "W2", "group": "Shirts", "season": "Summer 2026", "size": "M"}]
    plan = L.plan_split("PR-2", lines, cur, ["W1", "W2"], excluded=[], min_per_branch=1)
    # Fable review findings 1 and 5 (D-072 record): the weights were 42 : 2 (uncapped lost sales), now 20 : 2, so 44 pieces split 40 / 4;
    # each transfer now also says whether its source is a branch (D-075 makes drafts only between branches)
    assert plan["lines"][0]["alloc"] == {"W1": 40, "W2": 4}
    assert plan["transfers"] == [{"from": "W2", "to": "W1", "items": [{"item_code": "M-BLK", "qty": 40}], "source_is_branch": True}]


def test_plan_hash_changes_with_the_plan():
    cur = L.curve(scenario(), ITEMS, d(0), d(20))
    lines = [{"item_code": "S-BLK", "qty": 9, "warehouse": "CENTRAL", "group": "Shirts", "season": "Summer 2026", "size": "S"}]
    p1 = L.plan_split("PR-1", lines, cur, ["W1", "W2"], excluded=[], min_per_branch=1)
    p2 = L.plan_split("PR-1", [dict(lines[0], qty=10)], cur, ["W1", "W2"], excluded=[], min_per_branch=1)
    assert L.plan_hash(p1) == L.plan_hash(json.loads(json.dumps(p1))) and L.plan_hash(p1) != L.plan_hash(p2)


# ---------------------------------------------------------------- approval (D-075 drafts) simulated with a registry
class Registry:
    def __init__(self):
        self.drafts = []

    def make_draft_transfer(self, src, tgt, items, remarks=None):
        self.drafts.append({"from": src, "to": tgt, "items": items, "remarks": remarks})
        return f"SE-{len(self.drafts)}"


def _plan():
    cur = L.curve(scenario(), ITEMS, d(0), d(20))
    lines = [{"item_code": "S-BLK", "qty": 9, "warehouse": "CENTRAL", "group": "Shirts", "season": "Summer 2026", "size": "S"},
             {"item_code": "M-BLK", "qty": 7, "warehouse": "CENTRAL", "group": "Shirts", "season": "Summer 2026", "size": "M"}]
    return L.plan_split("PR-1", lines, cur, ["W1", "W2"], excluded=[], min_per_branch=1)


def test_approval_refused_cleanly_without_d075():
    p = _plan()
    assert L.approval_problem(p, L.plan_hash(p), done=False, source_free={"S-BLK": 9, "M-BLK": 7}, maker_available=False) == "NOT_AVAILABLE"


def test_approval_problems():
    p = _plan()
    h = L.plan_hash(p)
    free = {"S-BLK": 9, "M-BLK": 7}
    assert L.approval_problem(p, h, done=False, source_free=free, maker_available=True) is None
    assert L.approval_problem(p, h, done=True, source_free=free, maker_available=True) == "SZC_DONE"
    assert L.approval_problem(p, "0" * 64, done=False, source_free=free, maker_available=True) == "SZC_STALE"
    assert L.approval_problem(p, h, done=False, source_free={"S-BLK": 8, "M-BLK": 7}, maker_available=True) == "SZC_STOCK"
    empty = dict(p, transfers=[])
    assert L.approval_problem(empty, L.plan_hash(empty), done=False, source_free=free, maker_available=True) == "SZC_EMPTY"


def test_approval_makes_one_draft_per_branch_through_d075_and_only_once():
    p = _plan()
    reg = Registry()
    made = L.run_approval(p, reg.make_draft_transfer, remarks="TEST")
    # Fable review finding 1 (D-072 record): with the capped estimate W2 now gets 1 M-BLK, so the plan has two branches: still one
    # draft per branch (was one draft of 16 pieces to W1)
    assert [m["stock_entry"] for m in made] == ["SE-1", "SE-2"] and [x["to"] for x in reg.drafts] == ["W1", "W2"]
    assert sum(i["qty"] for i in reg.drafts[0]["items"]) == 15 and sum(i["qty"] for i in reg.drafts[1]["items"]) == 1
    # recorded as done: a second approval (or one after the plan changed) is refused before any draft is made
    assert L.approval_problem(p, L.plan_hash(p), done=True, source_free={"S-BLK": 9, "M-BLK": 7}, maker_available=True) == "SZC_DONE"


def test_edit_after_approval_detected_by_the_hash():
    p = _plan()
    h = L.plan_hash(p)
    p["transfers"][0]["items"][0]["qty"] += 1                 # the plan changed after the owner looked at it
    assert L.approval_problem(p, h, done=False, source_free={"S-BLK": 99, "M-BLK": 99}, maker_available=True) == "SZC_STALE"


# ---------------------------------------------------------------- the owner's settings
def test_settings_defaults_and_ranges():
    s = L.norm_settings({})
    assert s["szc_weeks"] == 12 and s["szc_min_per_branch"] == 2 and s["szc_leftover_ratio"] == 0.5
    assert s["szc_excluded_branches"] == [] and "size" in s["szc_size_attributes"]
    assert L.norm_settings({"szc_size_attributes": "  "})["szc_size_attributes"] == L.keywords(L.TEXT_DEFAULTS["szc_size_attributes"])
    assert L.norm_settings({"szc_excluded_branches": "W2\nW1\nW2"})["szc_excluded_branches"] == ["W1", "W2"]
    for bad in ({"szc_weeks": 0}, {"szc_weeks": 53}, {"szc_weeks": 2.5}, {"szc_min_per_branch": 0}, {"szc_leftover_ratio": 0},
                {"szc_leftover_ratio": 1.5}, {"szc_weeks": "x"}):
        with pytest.raises(ValueError):
            L.norm_settings(bad)


# ---------------------------------------------------------------- the wiring (read from the files)
def test_d097_files_are_the_f10_copies():
    assert (PKG / "permission_rules.py").exists()
    assert (PKG / "paris_erp" / "doctype" / "paris_permission_rule" / "paris_permission_rule.json").exists()


def test_settings_fields_are_owner_level():
    meta = json.loads((PKG / "paris_erp" / "doctype" / "paris_settings" / "paris_settings.json").read_text())
    fields = {f["fieldname"]: f for f in meta["fields"]}
    for f in list(L.NUMERIC_FIELDS) + list(L.TEXT_FIELDS):
        assert f in fields and fields[f].get("permlevel") == 1 and f in meta["field_order"], f


def test_hooks_wired():
    src = (PKG / "hooks.py").read_text()
    assert "paris_erp.size_curve.validate_settings" in src
    assert "paris_erp.permission_rules.flush_asks" in src


def test_whitelisted_reads_only_and_no_price_fields():
    src = (PKG / "size_curve.py").read_text()
    for word in ("valuation_rate", "incoming_rate", "stock_value", "base_net_rate", "price_list_rate"):
        assert word not in src, word
    assert "ignore_permissions" not in src.split("def approve_split")[0]     # the reads write nothing


# ---------------------------------------------------------------- Fable review of F23 (11 Dec): findings 1-8
MODEL_ITEMS = {
    "A-S": {"group": "Shirts", "season": "Summer 2026", "size": "S", "colour": "BLK", "model": "A"},
    "A-M": {"group": "Shirts", "season": "Summer 2026", "size": "M", "colour": "BLK", "model": "A"},
    "A-L": {"group": "Shirts", "season": "Summer 2026", "size": "L", "colour": "BLK", "model": "A"},
    "B-S": {"group": "Shirts", "season": "Summer 2026", "size": "S", "colour": "BLK", "model": "B"},
    "B-M": {"group": "Shirts", "season": "Summer 2026", "size": "M", "colour": "BLK", "model": "B"},
}


def test_f1_lost_estimate_is_capped_at_the_units_sold():
    """A branch that sold 10 in 2 days and then sat empty 82 days had demand 420 against a steady branch's 83."""
    rows = [ev("S-BLK", "W1", 0, 10), sale("S-BLK", "W1", 1, 5), sale("S-BLK", "W1", 2, 5), ev("S-BLK", "W2", 0, 100)]
    rows += [sale("S-BLK", "W2", n, 1) for n in range(1, 84)]
    out = L.curve(rows, ITEMS, d(0), d(83))
    a, b = rows_by(out, "W1", "S"), rows_by(out, "W2", "S")
    assert (a["sold"], a["days_in_stock"], a["days_out"]) == (10, 2, 82)
    assert a["lost_estimate"] == 10 and a["demand"] == 20            # uncapped: 10 / 2 x 82 = 410, demand 420
    assert b["lost_estimate"] == 0 and b["demand"] == 83
    for r in L.curve(scenario(), ITEMS, d(0), d(20)) + out:
        assert r["lost_estimate"] <= r["sold"] + 1e-9 and r["demand"] <= 2 * r["sold"] + 1e-9
    w, _basis = L.weights_for({"group": "Shirts", "season": "Summer 2026", "size": "S"}, out, ["W1", "W2"])
    alloc = L.split_line(20, w, 2)
    assert alloc["W2"] > alloc["W1"], alloc                         # the steady branch gets more


def test_f2_received_and_sold_out_the_same_day_is_a_stockout():
    rows = [ev("A-S", "W1", 0, 5), ev("A-L", "W1", 2, 3, seq=1), sale("A-L", "W1", 2, 3, seq=2), sale("A-S", "W1", 4, 1)]
    out = L.curve(rows, MODEL_ITEMS, d(0), d(10))
    lg = rows_by(out, "W1", "L")
    assert lg["stockout_date"] == d(2).isoformat(), lg
    assert lg["days_out"] == 9 and lg["others_sold_while_out"] == 1 and lg["flag"] == "early_out"
    assert lg["lost_estimate"] == 3 and lg["demand"] == 6                # its rate (3 a day, one day) capped at the 3 sold
    # positive control: a size received and NOT sold out that day is no stock-out
    rows2 = [ev("A-S", "W1", 0, 5), ev("A-L", "W1", 2, 3, seq=1), sale("A-L", "W1", 2, 2, seq=2), sale("A-S", "W1", 4, 1)]
    lg2 = rows_by(L.curve(rows2, MODEL_ITEMS, d(0), d(10)), "W1", "L")
    assert lg2["stockout_date"] is None and lg2["flag"] != "early_out" and lg2["lost_estimate"] == 0


def test_f3_stockout_tracked_per_model_and_size():
    """Model A size M sold out while model B size M stayed unsold: the size row still shows A's stock-out."""
    rows = [ev("A-S", "W1", 0, 5), ev("A-M", "W1", 0, 2), ev("B-M", "W1", 0, 5),
            sale("A-M", "W1", 1, 2), sale("A-S", "W1", 3, 1), sale("B-M", "W1", 3, 1)]
    out = L.curve(rows, MODEL_ITEMS, d(0), d(10))
    m = rows_by(out, "W1", "M")
    assert m["closing"] == 4 and m["sold"] == 3
    assert m["stockout_date"] == d(1).isoformat() and m["flag"] == "early_out"
    assert m["others_sold_while_out"] == 1          # A-S only: a sale of model B (same size) is not "another size of the model"
    # A-M: 2 sold in 1 day in stock, out 10 days -> capped at 2; B-M never ran out
    assert m["lost_estimate"] == 2 and m["demand"] == 5
    w, basis = L.weights_for({"group": "Shirts", "season": "Summer 2026", "size": "M"}, out, ["W1"])
    assert basis == "size" and w["W1"] == pytest.approx(5)          # the split's category curve counts model A's lost sales
    # the chain rows track models too
    c = rows_by(L.curve(rows, MODEL_ITEMS, d(0), d(10), chain=True), L.CHAIN, "M")
    assert c["stockout_date"] == d(1).isoformat() and c["lost_estimate"] == 2


def test_f3_one_model_out_in_one_branch_only():
    rows = [ev("A-M", "W1", 0, 1), ev("A-M", "W2", 0, 5), sale("A-M", "W1", 1, 1), ev("A-S", "W1", 0, 3), sale("A-S", "W1", 2, 1)]
    ch = rows_by(L.curve(rows, MODEL_ITEMS, d(0), d(5), chain=True), L.CHAIN, "M")
    assert ch["stockout_date"] is None                                # chain-wide model A size M never ran out (W2 had 5)
    assert rows_by(L.curve(rows, MODEL_ITEMS, d(0), d(5)), "W1", "M")["flag"] == "early_out"


def test_f4_available_counts_reconciliation_and_adjustments():
    rows = [ev("S-BLK", "W1", 1, 0, "Stock Reconciliation", None, after=6), sale("S-BLK", "W1", 2, 2),
            ev("S-BLK", "W1", 3, -1, "Stock Entry", "Material Issue")]
    s = rows_by(L.curve(rows, ITEMS, d(0), d(5)), "W1", "S")
    assert (s["adjust_in"], s["adjust_out"], s["adjust"]) == (6, 1, 5)
    assert s["available"] == 5 and s["closing"] == 3 and s["sell_through"] == pytest.approx(2 / 5)
    assert s["share_available"] == 1
    # a reconciliation before the period is the opening (unchanged)
    s = rows_by(L.curve(rows, ITEMS, d(2), d(5)), "W1", "S")
    assert s["opening"] == 6 and s["adjust_in"] == 0 and s["available"] == 5


def test_f5_split_flags_a_source_that_is_not_a_branch():
    cur = L.curve(scenario(), ITEMS, d(0), d(20))
    lines = [{"item_code": "S-BLK", "qty": 9, "warehouse": "CENTRAL", "group": "Shirts", "season": "Summer 2026", "size": "S"}]
    plan = L.plan_split("PR-1", lines, cur, ["W1", "W2"], excluded=[], min_per_branch=1)
    assert plan["transfers"] and all(t["source_is_branch"] is False for t in plan["transfers"])
    assert "SZC_SOURCE_NOT_BRANCH" in plan["notes"]
    h, free = L.plan_hash(plan), {"S-BLK": 9}
    assert L.approval_problem(plan, h, False, free, True, require_branch_source=True) == "SZC_SOURCE"
    # positive control: a receipt into a branch (even an excluded one) is a branch source
    lines = [dict(lines[0], warehouse="W2")]
    plan = L.plan_split("PR-1", lines, cur, ["W1", "W2"], excluded=["W2"], min_per_branch=1)
    assert plan["transfers"] and all(t["source_is_branch"] is True for t in plan["transfers"]) and plan["notes"] == []
    assert L.approval_problem(plan, L.plan_hash(plan), False, {"S-BLK": 9}, True, require_branch_source=True) is None


def test_f7_scalar_arguments_only():
    assert L.scalar_arg(None) is None and L.scalar_arg("") is None and L.scalar_arg("  ") is None
    assert L.scalar_arg(" Shirts ") == "Shirts" and L.scalar_arg(5) == "5"
    for bad in (["like", "%"], ("in", ["a"]), {"a": 1}, {"x"}, True):
        with pytest.raises(ValueError):
            L.scalar_arg(bad)


def test_f8_pending_pos_invoices_are_sales_until_consolidated():
    pos = [{"item_code": "S-BLK", "branch": "W1", "date": d(2), "seq": 1, "stock_qty": 2, "consolidated_invoice": None, "update_stock": 1},
           {"item_code": "S-BLK", "branch": "W1", "date": d(3), "seq": 1, "stock_qty": -1, "consolidated_invoice": "", "update_stock": 1},
           {"item_code": "S-BLK", "branch": "W1", "date": d(2), "seq": 1, "stock_qty": 5, "consolidated_invoice": "SINV-1", "update_stock": 1},
           {"item_code": "S-BLK", "branch": "W1", "date": d(2), "seq": 1, "stock_qty": 7, "consolidated_invoice": None, "update_stock": 0}]
    mv = L.pending_pos_movements(pos)
    assert [(m["voucher_type"], m["actual_qty"]) for m in mv] == [("POS Invoice", -2), ("POS Invoice", 1)]
    s = rows_by(L.curve([ev("S-BLK", "W1", 0, 10)] + mv, ITEMS, d(0), d(5)), "W1", "S")
    assert (s["sales"], s["returned"], s["sold"], s["closing"]) == (2, 1, 1, 9)


def test_f6_f7_size_curve_wiring():
    src = (PKG / "size_curve.py").read_text()
    items_src = src.split("def _items")[1].split("\ndef ")[0]
    assert '"disabled": 0' not in items_src                          # disabled old-season items keep their history
    tree_src = src.split("def _group_tree")[1].split("\ndef ")[0]
    assert "_group_tree(" in items_src and '"lft"' in tree_src and '"rgt"' in tree_src      # the Item Group tree
    assert "limit_start" in items_src                                  # paged, not refused at 5,000
    assert "scalar_arg" in src.split("def get_curve")[1]
    assert "tabPOS Invoice Item" in src and "consolidated_invoice" in src
