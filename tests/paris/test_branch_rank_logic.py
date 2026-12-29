"""F33 (D-086) monthly branch ranking: the pure rules (paris_erp/branch_rank_logic.py, no Frappe).
Written before the code (tests first). Covers: the month argument (plain text, YYYY-MM, no future month, default = the last full month), the
month ranges (previous month, same month last year, short months), the cost of a line, the figures of a branch (sales net of returns, growth
against last month and the same month last year, gross margin with unknown cost kept out, average ticket, pieces per invoice, returns %,
stocktake / cash / expenses / dead stock / attendance only when their source exists), the ranking (each figure's direction, ties, a branch
without a figure, positions), what improved / worsened, the Arabic summary, the branch manager's card (no cost, no score, no other branch) and
the owner message without any figure."""
import datetime as dt
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"))

from paris_erp import branch_rank_logic as L  # noqa: E402

TODAY = dt.date(2026, 12, 12)


def raw(**kw):
    base = {"sales": 1000.0, "gross_sales": 1100.0, "returns": 100.0, "invoices": 10, "pieces": 25.0, "costed_sales": 1000.0, "cost": 600.0,
            "uncosted_sales": 0.0, "prev_sales": 800.0, "ly_sales": 500.0}
    base.update(kw)
    return base


# ---------------------------------------------------------------- the month
def test_month_default_is_last_full_month():
    assert L.parse_month(None, TODAY) == (2026, 11)
    assert L.parse_month(None, dt.date(2027, 1, 1)) == (2026, 12)


def test_month_text():
    assert L.parse_month("2026-07", TODAY) == (2026, 7)
    assert L.parse_month(" 2026-12 ", TODAY) == (2026, 12)          # the current month (to date)


@pytest.mark.parametrize("bad", ["2027-01", "2026-13", "2026-00", "26-11", "2026/11", "x", "2026-11-01", ["2026-11"], {"a": 1}, "1999-01"])
def test_month_refused(bad):
    with pytest.raises(ValueError):
        L.parse_month(bad, TODAY)


def test_month_ranges():
    assert L.month_range(2026, 2) == (dt.date(2026, 2, 1), dt.date(2026, 2, 28))
    assert L.month_range(2028, 2) == (dt.date(2028, 2, 1), dt.date(2028, 2, 29))
    assert L.shift(2026, 1, -1) == (2025, 12)
    assert L.shift(2026, 11, -12) == (2025, 11)
    assert L.shift(2026, 12, 1) == (2027, 1)


def test_current_month_compared_to_same_days():
    r = L.ranges(2026, 12, TODAY)
    assert r["current"] == (dt.date(2026, 12, 1), dt.date(2026, 12, 12))
    assert r["previous"] == (dt.date(2026, 11, 1), dt.date(2026, 11, 12))
    assert r["last_year"] == (dt.date(2025, 12, 1), dt.date(2025, 12, 12))
    assert r["partial"] is True
    full = L.ranges(2026, 3, TODAY)
    assert full["current"] == (dt.date(2026, 3, 1), dt.date(2026, 3, 31))
    assert full["previous"] == (dt.date(2026, 2, 1), dt.date(2026, 2, 28))
    assert full["partial"] is False


def test_scalar_arg():
    assert L.scalar_arg(None) is None
    assert L.scalar_arg("  ") is None
    with pytest.raises(ValueError):
        L.scalar_arg(["like", "%"])


# ---------------------------------------------------------------- the cost of a line
def test_line_cost():
    assert L.line_cost({"sle_value": -40, "qty": 1}) == 40
    assert L.line_cost({"sle_value": 40, "qty": -1}) == -40            # a return puts the cost back
    assert L.line_cost({"sle_value": None, "incoming_rate": 30, "qty": 2}) == 60
    assert L.line_cost({"sle_value": None, "incoming_rate": 0, "qty": 2}) is None


# ---------------------------------------------------------------- the figures of a branch
def test_figures_basic():
    f = L.figures(raw())
    assert f["sales"] == 1000
    assert f["growth_mom"] == 25.0
    assert f["growth_yoy"] == 100.0
    assert f["margin"] == 400 and f["margin_pct"] == 40.0
    assert f["avg_ticket"] == 110.0
    assert f["pieces_per_invoice"] == 2.5
    assert f["returns_pct"] == pytest.approx(9.09, abs=0.01)


def test_figures_without_last_period_have_no_growth():
    f = L.figures(raw(prev_sales=0, ly_sales=None))
    assert f["growth_mom"] is None and f["growth_yoy"] is None


def test_unknown_cost_kept_out_of_margin():
    f = L.figures(raw(costed_sales=600.0, cost=300.0, uncosted_sales=400.0))
    assert f["margin"] == 300 and f["margin_pct"] == 50.0 and f["uncosted_sales"] == 400


def test_no_costed_sales_no_margin():
    f = L.figures(raw(costed_sales=0.0, cost=0.0, uncosted_sales=1000.0))
    assert f["margin"] is None and f["margin_pct"] is None


def test_no_invoice_no_ticket():
    f = L.figures(raw(sales=0, gross_sales=0, returns=0, invoices=0, pieces=0, costed_sales=0, cost=0))
    assert f["avg_ticket"] is None and f["pieces_per_invoice"] is None and f["returns_pct"] is None and f["expenses_pct"] is None


def test_optional_sources_absent_are_none():
    f = L.figures(raw())
    for k in ("stocktake_short_pieces", "stocktake_over_pieces", "stocktake_diff_pieces", "stocktake_value", "cash_diff", "expenses",
              "expenses_pct", "dead_stock_pieces", "dead_stock_value", "attendance_pct"):
        assert f[k] is None, k


def test_optional_sources_present():
    f = L.figures(raw(stocktake={"short_pieces": 3, "over_pieces": 1, "short_value": 120.0, "over_value": 20.0}, cash_diff=55.5,
                      expenses=50.0, dead={"pieces": 12, "value": 480.0}, attendance_pct=92.5))
    assert f["stocktake_diff_pieces"] == 4 and f["stocktake_value"] == 100.0
    assert f["cash_diff"] == 55.5
    assert f["expenses"] == 50 and f["expenses_pct"] == 5.0
    assert f["dead_stock_pieces"] == 12 and f["dead_stock_value"] == 480
    assert f["attendance_pct"] == 92.5


def test_source_present_but_nothing_this_month_is_zero():
    f = L.figures(raw(stocktake={"short_pieces": 0, "over_pieces": 0, "short_value": 0, "over_value": 0}, cash_diff=0, expenses=0))
    assert f["stocktake_diff_pieces"] == 0 and f["cash_diff"] == 0 and f["expenses_pct"] == 0


# ---------------------------------------------------------------- the ranking
def test_rank_directions_and_positions():
    cards = {"W1": L.figures(raw(sales=2000, gross_sales=2000, returns=0, prev_sales=1000)),
             "W2": L.figures(raw()),
             "W3": L.figures(raw(sales=500, gross_sales=700, returns=200, prev_sales=1000, cost=500))}
    r = L.rank(cards)
    assert [b for b, _ in sorted(r.items(), key=lambda x: x[1]["position"])] == ["W1", "W2", "W3"]
    assert r["W1"]["points"]["sales"] == 100 and r["W3"]["points"]["sales"] == 0
    assert r["W1"]["points"]["returns_pct"] == 100            # lower is better
    assert r["W3"]["points"]["returns_pct"] == 0


def test_rank_ties_share_points_and_position():
    a = L.figures(raw())
    r = L.rank({"W1": a, "W2": dict(a), "W3": L.figures(raw(sales=10, gross_sales=10, returns=0, invoices=1, pieces=1, cost=9, costed_sales=10))})
    assert r["W1"]["points"]["sales"] == r["W2"]["points"]["sales"] == 100
    assert r["W1"]["position"] == r["W2"]["position"] == 1
    assert r["W3"]["position"] == 3


def test_rank_skips_a_figure_a_branch_lacks():
    a = L.figures(raw(cash_diff=10))
    b = L.figures(raw())                    # no cash figure: not ranked on it, not punished
    r = L.rank({"W1": a, "W2": b})
    assert "cash_diff" not in r["W1"]["points"] and "cash_diff" not in r["W2"]["points"]


def test_rank_single_branch():
    r = L.rank({"W1": L.figures(raw())})
    assert r["W1"]["position"] == 1 and r["W1"]["score"] is None


def test_rank_empty_branch_last():
    empty = L.figures({"sales": 0, "gross_sales": 0, "returns": 0, "invoices": 0, "pieces": 0, "costed_sales": 0, "cost": 0, "uncosted_sales": 0,
                       "prev_sales": 0, "ly_sales": 0})
    r = L.rank({"W1": L.figures(raw()), "W2": empty})
    assert r["W1"]["position"] == 1 and r["W2"]["position"] == 2


def test_cash_difference_ranks_by_size_lower_better():
    r = L.rank({"W1": L.figures(raw(cash_diff=5)), "W2": L.figures(raw(cash_diff=500))})
    assert r["W1"]["points"]["cash_diff"] == 100 and r["W2"]["points"]["cash_diff"] == 0


# ---------------------------------------------------------------- improved / worsened and the summary
def test_compare():
    cur = L.figures(raw(sales=1200, returns=50, cash_diff=100))
    prev = L.figures(raw(cash_diff=10))
    up, down = L.compare(cur, prev)
    assert "sales" in up and "returns_pct" in up
    assert "cash_diff" in down
    assert "growth_mom" not in up + down


def test_compare_respects_visible_keys():
    cur = L.figures(raw(cost=100))
    prev = L.figures(raw(cost=900))
    up, _ = L.compare(cur, prev, keys=L.MANAGER_KEYS)
    assert "margin_pct" not in up
    up2, _ = L.compare(cur, prev)
    assert "margin_pct" in up2


def test_summary_arabic():
    s = L.summary_ar(2, 5, 4, ["sales", "avg_ticket"], ["cash_diff"])
    assert "المركز 2 من 5" in s and "تقدم" in s and "المبيعات" in s and "فروق الخزنة" in s
    assert "تحسن" in s and "تراجع" in s
    s2 = L.summary_ar(3, 3, None, [], [])
    assert "المركز 3 من 3" in s2


def test_chain_summary_names_first_and_last():
    rk = {"W1": {"position": 1}, "W2": {"position": 2}, "W3": {"position": 3}}
    s = L.chain_summary_ar(rk, {"W1": {"position": 2}, "W2": {"position": 1}, "W3": {"position": 3}}, {"W1": (["sales"], []), "W2": ([], ["sales"]), "W3": ([], [])})
    assert "W1" in s and "W3" in s and "الأول" in s and "الأخير" in s


# ---------------------------------------------------------------- the branch manager's card
def test_manager_card_has_no_cost_and_no_ranking_internals():
    card = dict(L.figures(raw(stocktake={"short_pieces": 1, "over_pieces": 0, "short_value": 50, "over_value": 0}, dead={"pieces": 2, "value": 90})))
    card.update({"branch": "W1", "position": 2, "n": 3, "score": 55.0, "points": {"sales": 50}, "summary": "x", "prev_position": 1})
    m = L.for_manager(card)
    for k in L.COST_KEYS + ("score", "points"):
        assert k not in m, k
    assert m["position"] == 2 and m["n"] == 3 and m["sales"] == 1000 and m["dead_stock_pieces"] == 2 and m["stocktake_diff_pieces"] == 1


def test_cost_keys_cover_every_cost_figure():
    # D-072 (29 Dec 2026): D-146 branch profit (margin less expenses) is worked out from purchase cost, so it joins the cost figures: the set
    # only grows (stricter), nothing that was hidden from a branch manager is shown.
    assert set(L.COST_KEYS) == {"cost", "margin", "margin_pct", "costed_sales", "uncosted_sales", "stocktake_value", "dead_stock_value",
                                "profit", "profit_pct"}
    assert not set(L.COST_KEYS) & set(L.MANAGER_KEYS)


def test_labels_arabic():
    assert L.LABELS_AR["sales"] == "صافي المبيعات" and L.LABELS_AR["margin_pct"] == "نسبة مجمل الربح ٪"
    for k in L.SCORE_KEYS:
        assert k in L.LABELS_AR


def test_owner_message_has_no_figure():
    m = L.owner_message("2026-11")
    assert "ترتيب الفروع" in m
    assert not any(ch.isdigit() for ch in m.replace("2026-11", ""))


# ---------------------------------------------------------------- D-146 branch profit (owner, 26 Dec 2026, «حطهم»)
def test_branch_profit_is_the_margin_less_the_expenses():
    f = L.figures(raw(expenses=150.0))
    assert f["margin"] == 400 and f["profit"] == 250 and f["profit_pct"] == 25.0
    f = L.figures(raw(expenses=600.0))
    assert f["profit"] == -200 and f["profit_pct"] == -20.0          # a loss shows as a loss


def test_no_branch_profit_without_a_margin_or_the_expenses_feature():
    assert L.figures(raw())["profit"] is None                          # no expenses feature: unknown, never the margin alone
    f = L.figures(raw(costed_sales=0.0, cost=0.0, uncosted_sales=1000.0, expenses=10.0))
    assert f["profit"] is None and f["profit_pct"] is None


def test_branch_profit_is_hidden_from_a_branch_manager_and_labelled():
    m = L.for_manager(dict(L.figures(raw(expenses=150.0)), position=1, n=2, score=1, points={}))
    assert "profit" not in m and "profit_pct" not in m
    assert L.LABELS_AR["profit"] == "ربح الفرع بعد المصروفات" and "profit" not in L.SCORE_KEYS
    import pathlib
    js = (pathlib.Path(__file__).resolve().parents[2] / "apps/paris_erp/paris_erp/paris_erp/page/paris_branch_rank/paris_branch_rank.js").read_text(encoding="utf-8")
    assert '["profit", 2]' in js and '["profit_pct", 1, "%"]' in js
