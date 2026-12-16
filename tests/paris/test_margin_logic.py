"""F24 (D-085) weekly gross margin: the pure rules (paris_erp/margin_logic.py, no Frappe).
Written before the code (tests first). Covers: the periods (week from Saturday, last full week, month to date against the same days of the last
month, short months), plain-text arguments, the owner's minimum margin (default off, range), the cost of a line (stock ledger first, then the
line's incoming rate, else unknown and kept out of the margin), returns and discounts (net amounts), aggregation per dimension, the flags (loss,
lines sold below cost, below the owner's minimum), the comparison with the last period, the totals, sorting, the item flags whatever the
dimension, and the owner message without any figure."""
import datetime as dt
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"))

from paris_erp import margin_logic as L  # noqa: E402


def line(item="A", net=100.0, cost=60.0, qty=1, is_return=False, **dims):
    out = {"item_code": item, "item_group": dims.get("item_group", "G1"), "supplier": dims.get("supplier", "S1"), "season": dims.get("season"),
           "branch": dims.get("branch", "W1"), "sales_person": dims.get("sales_person"), "net": net, "qty": qty, "is_return": is_return}
    out["cost"] = cost
    return out


# ---------------------------------------------------------------- periods
def test_week_starts_on_saturday():
    assert L.week_start(dt.date(2026, 12, 12)) == dt.date(2026, 12, 12)      # a Saturday
    assert L.week_start(dt.date(2026, 12, 18)) == dt.date(2026, 12, 12)      # the Friday after
    assert L.week_start(dt.date(2026, 12, 11)) == dt.date(2026, 12, 5)


def test_week_to_date_against_same_days_last_week():
    p = L.periods("week", dt.date(2026, 12, 15))
    assert p["current"] == (dt.date(2026, 12, 12), dt.date(2026, 12, 15))
    assert p["previous"] == (dt.date(2026, 12, 5), dt.date(2026, 12, 8))


def test_last_full_week():
    p = L.periods("last_week", dt.date(2026, 12, 15))
    assert p["current"] == (dt.date(2026, 12, 5), dt.date(2026, 12, 11))
    assert p["previous"] == (dt.date(2026, 11, 28), dt.date(2026, 12, 4))


def test_month_to_date_against_same_days_last_month():
    p = L.periods("mtd", dt.date(2026, 12, 15))
    assert p["current"] == (dt.date(2026, 12, 1), dt.date(2026, 12, 15))
    assert p["previous"] == (dt.date(2026, 11, 1), dt.date(2026, 11, 15))


def test_month_to_date_short_previous_month():
    p = L.periods("mtd", dt.date(2027, 3, 31))
    assert p["previous"] == (dt.date(2027, 2, 1), dt.date(2027, 2, 28))
    p = L.periods("mtd", dt.date(2027, 1, 10))
    assert p["previous"] == (dt.date(2026, 12, 1), dt.date(2026, 12, 10))


def test_unknown_period_refused():
    with pytest.raises(ValueError):
        L.periods("year", dt.date(2026, 12, 15))


# ---------------------------------------------------------------- arguments and settings
@pytest.mark.parametrize("v", [["like", "%"], {"a": 1}, ("x",), {1}])
def test_scalar_arg_refuses_lists_and_dicts(v):
    with pytest.raises(ValueError):
        L.scalar_arg(v)


def test_scalar_arg_keeps_text():
    assert L.scalar_arg(" W1 ") == "W1"
    assert L.scalar_arg("") is None and L.scalar_arg(None) is None
    assert L.scalar_arg(5) == "5"


def test_dimension_and_sort_checked():
    assert L.check_dimension("branch") == "branch"
    assert L.check_dimension(None) == "item"
    with pytest.raises(ValueError):
        L.check_dimension("valuation_rate")
    assert L.check_sort(None) == "sales"
    with pytest.raises(ValueError):
        L.check_sort("cost")       # sorting by the cost itself is not offered


def test_threshold_default_off_and_range():
    assert L.norm_threshold(None) == 0.0 and L.norm_threshold("") == 0.0
    assert L.norm_threshold("25") == 25.0
    for bad in (-1, 101, "abc"):
        with pytest.raises(ValueError):
            L.norm_threshold(bad)
    assert L.DEFAULTS == {"margin_min_percent": 0}


# ---------------------------------------------------------------- cost of a line
def test_line_cost_prefers_stock_ledger():
    assert L.line_cost({"sle_value": -60.0, "incoming_rate": 99, "qty": 1}) == 60.0
    assert L.line_cost({"sle_value": 40.0, "incoming_rate": 0, "qty": -1}) == -40.0           # a return puts the cost back
    assert L.line_cost({"sle_value": None, "incoming_rate": 30, "qty": 2}) == 60.0
    assert L.line_cost({"sle_value": None, "incoming_rate": 0, "qty": 2}) is None


# ---------------------------------------------------------------- aggregation, flags
def test_margin_per_item_with_return_and_discount():
    lines = [line("A", 100, 60), line("A", 80, 60), line("A", -100, -60, qty=-1, is_return=True), line("B", 50, 20)]
    rep = L.report(lines, [], "item", 0)
    a = {r["key"]: r for r in rep["rows"]}["A"]
    assert a["sales"] == 80 and a["cost"] == 60 and a["margin"] == 20 and a["margin_pct"] == 25.0 and a["qty"] == 1
    assert rep["totals"]["sales"] == 130 and rep["totals"]["margin"] == 50


def test_loss_and_loss_lines_and_below_min():
    lines = [line("A", 50, 60), line("B", 100, 90), line("B", 100, 40), line("C", 100, 50)]
    rep = L.report(lines, [], "item", 30)
    rows = {r["key"]: r for r in rep["rows"]}
    assert rows["A"]["flags"] == ["LOSS", "LOSS_SALES", "BELOW_MIN"]
    assert rows["B"]["flags"] == []                         # 35 % overall, no line below its cost
    assert rows["C"]["flags"] == []
    rep = L.report([line("B", 100, 110), line("B", 100, 40)], [], "item", 0)
    assert rep["rows"][0]["flags"] == ["LOSS_SALES"]         # one piece sold below cost, the item still earns


def test_threshold_zero_means_only_losses():
    rep = L.report([line("A", 100, 99)], [], "item", 0)
    assert rep["rows"][0]["flags"] == []


def test_unknown_cost_kept_out_of_margin():
    rep = L.report([line("A", 100, 60), line("A", 70, None)], [], "item", 0)
    a = rep["rows"][0]
    assert a["sales"] == 170 and a["costed_sales"] == 100 and a["uncosted_sales"] == 70
    assert a["margin"] == 40 and a["margin_pct"] == 40.0


def test_no_sales_no_percent():
    rep = L.report([line("A", 100, 60), line("A", -100, -60, qty=-1, is_return=True)], [], "item", 10)
    a = rep["rows"][0]
    assert a["margin_pct"] is None and "BELOW_MIN" not in a["flags"]


@pytest.mark.parametrize("dim,expect", [("branch", {"W1": 40, "W2": 10}), ("supplier", {"S1": 40, "S2": 10}),
                                        ("item_group", {"G1": 50}), ("season", {"": 40, "Winter 2026": 10}),
                                        ("sales_person", {"SP1": 50})])
def test_dimensions(dim, expect):
    lines = [line("A", 100, 60, branch="W1", sales_person="SP1"),
             line("B", 30, 20, branch="W2", supplier="S2", season="Winter 2026", sales_person="SP1")]
    rep = L.report(lines, [], dim, 0)
    assert {r["key"]: r["margin"] for r in rep["rows"]} == expect


def test_item_flags_whatever_the_dimension():
    lines = [line("A", 50, 60, branch="W1"), line("B", 100, 10, branch="W1")]
    rep = L.report(lines, [], "branch", 20)
    assert [f["item_code"] for f in rep["flagged"]] == ["A"]
    assert rep["flagged"][0]["flags"] == ["LOSS", "LOSS_SALES", "BELOW_MIN"]
    assert rep["rows"][0]["flags"] == ["LOSS_SALES"]        # the branch as a whole earns 80 of 150: no LOSS, no BELOW_MIN


def test_compare_with_previous_period():
    cur = [line("A", 100, 60), line("B", 100, 80)]
    prev = [line("A", 100, 70), line("C", 50, 20)]
    rep = L.report(cur, prev, "item", 0)
    rows = {r["key"]: r for r in rep["rows"]}
    assert rows["A"]["prev_margin"] == 30 and rows["A"]["margin_change"] == 10 and rows["A"]["pct_change"] == 10.0
    assert rows["B"]["prev_margin"] is None and rows["B"]["margin_change"] is None
    assert "C" in rows and rows["C"]["sales"] == 0 and rows["C"]["prev_margin"] == 30      # sold last period only: still listed
    assert rep["prev_totals"]["margin"] == 60 and rep["totals"]["margin"] == 60


def test_sorting():
    lines = [line("A", 100, 10), line("B", 300, 290), line("C", 200, 100)]
    keys = lambda s: [r["key"] for r in L.report(lines, [], "item", 0, sort=s)["rows"]]  # noqa: E731
    assert keys("sales") == ["B", "C", "A"]
    assert keys("margin") == ["C", "A", "B"]
    assert keys("margin_pct") == ["B", "C", "A"]            # the weakest first


def test_limit_keeps_totals_of_everything():
    lines = [line(f"I{i}", 100, 50) for i in range(10)]
    rep = L.report(lines, [], "item", 0, limit=3)
    assert len(rep["rows"]) == 3 and rep["totals"]["sales"] == 1000 and rep["row_count"] == 10


def test_owner_message_has_no_figure():
    msg = L.owner_message("2026-12-05")
    assert "هامش" in msg and not any(ch.isdigit() for ch in msg.replace("2026-12-05", ""))


def test_labels_arabic():
    for k in ("sales", "cost", "margin", "margin_pct", "LOSS", "LOSS_SALES", "BELOW_MIN", "week", "last_week", "mtd"):
        assert L.LABELS_AR.get(k)
