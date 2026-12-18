"""F5 (D-080, D-090/D-091, D-097): pure rules of the salesperson / monthly target / commission feature (paris_erp/sales_team_logic.py).
No Frappe: run with `python3 -m pytest -q tests/paris/test_sales_team_logic.py`."""
import datetime
import importlib.util
import pathlib

import pytest

_P = pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp" / "paris_erp" / "sales_team_logic.py"
_spec = importlib.util.spec_from_file_location("sales_team_logic", _P)
L = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(L)

D = datetime.date


def rule(sp, basis, rate, valid_from, created="2026-12-01 10:00:00"):
    return {"sales_person": sp, "basis": basis, "rate": rate, "valid_from": valid_from, "creation": created, "name": f"R-{sp}-{valid_from}-{rate}"}


def sale(sp, qty, net, day="2026-12-05", branch="WA", invoice="SI-1", row=None):
    return {"sales_person": sp, "branch": branch, "qty": qty, "net_amount": net, "posting_date": day, "invoice": invoice, "row": row or f"{invoice}-{sp}"}


def ret(sp, returned, orig_qty, orig_net, orig_day="2026-12-05", day="2026-12-10", branch="WA", invoice="RET-1"):
    return {"sales_person": sp, "branch": branch, "returned_qty": returned, "orig_qty": orig_qty, "orig_net": orig_net, "orig_date": orig_day,
            "posting_date": day, "invoice": invoice, "row": f"{invoice}-{sp}"}


# ---------------------------------------------------------------- rules
def test_rule_bases_and_default_is_per_piece():
    assert L.BASES == ("Per Piece", "Percent")
    assert L.DEFAULT_BASIS == "Per Piece"            # D-080: default = pieces x fixed amount per piece
    assert L.check_rule("Per Piece", "5") == ("Per Piece", 5.0)
    assert L.check_rule("Percent", 2.5) == ("Percent", 2.5)


@pytest.mark.parametrize("basis,rate", [("Percent", 101), ("Percent", -1), ("Per Piece", -0.01), ("Per Piece", 1e9), ("Bonus", 5),
                                        ("Per Piece", "abc"), ("Per Piece", None), ("Percent", float("nan")), ("Percent", float("inf"))])
def test_rule_out_of_range_refused(basis, rate):
    with pytest.raises(ValueError):
        L.check_rule(basis, rate)


def test_rule_at_picks_latest_valid_from_on_or_before_the_day():
    rules = [rule("A", "Per Piece", 5, "2026-11-01"), rule("A", "Percent", 3, "2026-12-10"), rule("B", "Per Piece", 9, "2026-01-01")]
    assert L.rule_at(rules, "A", "2026-12-09")["rate"] == 5
    assert L.rule_at(rules, "A", "2026-12-10")["rate"] == 3
    assert L.rule_at(rules, "A", "2026-10-31") is None
    assert L.rule_at(rules, "C", "2026-12-10") is None


def test_rule_at_same_day_newest_creation_wins():
    rules = [rule("A", "Per Piece", 5, "2026-12-01", "2026-12-01 09:00:00"), rule("A", "Per Piece", 7, "2026-12-01", "2026-12-01 11:00:00")]
    assert L.rule_at(rules, "A", "2026-12-02")["rate"] == 7
    assert L.rule_at(list(reversed(rules)), "A", "2026-12-02")["rate"] == 7


def test_valid_from_not_before_the_current_month():
    today = D(2026, 12, 12)
    assert L.check_valid_from("2026-12-01", today) == D(2026, 12, 1)
    assert L.check_valid_from(None, today) == today
    assert L.check_valid_from("2027-01-01", today) == D(2027, 1, 1)
    with pytest.raises(ValueError):
        L.check_valid_from("2026-11-30", today)      # a closed (possibly paid) month is never re-priced
    with pytest.raises(ValueError):
        L.check_valid_from("not a date", today)


# ---------------------------------------------------------------- commission per line
def test_line_commission_per_piece_and_percent():
    assert L.line_commission(rule("A", "Per Piece", 5, "2026-12-01"), 3, 1000) == 15.0
    assert L.line_commission(rule("A", "Percent", 2, "2026-12-01"), 3, 1000) == 20.0
    assert L.line_commission(None, 3, 1000) == 0.0
    assert L.line_commission(rule("A", "Percent", 1, "2026-12-01"), 1, 33.335) == 0.33


def test_return_deducts_with_the_original_rule_net_of_line_discount():
    # original line: 4 pieces, net 360 after its 10 % discount (price 100); 1 returned
    r_pct = rule("A", "Percent", 10, "2026-12-01")
    assert L.return_commission(r_pct, 4, 360, 1) == 9.0       # 10 % of 90 (the line's net per piece), not of 100
    r_pc = rule("A", "Per Piece", 5, "2026-12-01")
    assert L.return_commission(r_pc, 4, 360, 1) == 5.0
    assert L.return_commission(r_pc, 4, 360, 4) == L.line_commission(r_pc, 4, 360)
    assert L.return_value(4, 360, 1) == 90.0
    assert L.return_commission(r_pct, 0, 0, 1) == 0.0          # a broken original line never divides by zero


# ---------------------------------------------------------------- resolving the salesperson of each line
def test_lines_take_the_invoice_salesperson_and_can_change():
    allowed = {"A", "B"}
    assert L.resolve_lines([None, "B", ""], "A", allowed, True) == ["A", "B", "A"]
    assert L.resolve_lines([None, None], None, allowed, False) == [None, None]


def test_unknown_or_other_branch_salesperson_refused():
    with pytest.raises(ValueError) as e:
        L.resolve_lines(["Z"], "A", {"A"}, True)
    assert e.value.args[0] == "BAD_SALESPERSON"
    with pytest.raises(ValueError) as e:
        L.resolve_lines([None], "Z", {"A"}, False)
    assert e.value.args[0] == "BAD_SALESPERSON"
    with pytest.raises(ValueError) as e:
        L.resolve_lines([{"x": 1}], None, {"A"}, False)
    assert e.value.args[0] == "BAD_SALESPERSON"


def test_salesperson_required_when_the_branch_has_salespeople():
    with pytest.raises(ValueError) as e:
        L.resolve_lines([None, "A"], None, {"A"}, True)
    assert e.value.args[0] == "SALESPERSON_REQUIRED"
    assert L.resolve_lines(["A"], None, {"A"}, True) == ["A"]


# ---------------------------------------------------------------- months and targets
def test_month_range():
    assert L.month_range("2026-12") == (D(2026, 12, 1), D(2026, 12, 31))
    assert L.month_range("2027-02") == (D(2027, 2, 1), D(2027, 2, 28))
    for bad in ("2026-13", "26-12", "2026/12", "", None, "2026-12-01x"):
        with pytest.raises(ValueError):
            L.month_range(bad)


def test_target_checks():
    assert L.check_target(120, None) == (120, None)
    assert L.check_target("80", "15000") == (80, 15000.0)
    assert L.check_target(50, "") == (50, None)
    for p, v in ((-1, None), (1.5, None), (10 ** 7, None), (10, -5), ("x", None), (10, float("nan"))):
        with pytest.raises(ValueError):
            L.check_target(p, v)


# ---------------------------------------------------------------- the report
def _rules():
    return [rule("A", "Per Piece", 5, "2026-12-01"), rule("B", "Percent", 10, "2026-12-01")]


def test_report_invoice_100_one_line_each_salesperson_share_one_invoice():
    sales = [sale("A", 3, 300, invoice="SI-1", row="r1"), sale("B", 2, 180, invoice="SI-1", row="r2")]
    rep = L.report(sales, [], _rules(), {("A", "WA"): {"target_pieces": 10, "target_value": None}})
    rows = {r["sales_person"]: r for r in rep["rows"]}
    assert rows["A"]["pieces_sold"] == 3 and rows["A"]["commission_due"] == 15.0
    assert rows["A"]["target_pieces"] == 10 and rows["A"]["pieces_pct"] == 30.0
    assert rows["B"]["pieces_sold"] == 2 and rows["B"]["commission_due"] == 18.0
    assert rows["B"]["target_pieces"] is None and rows["B"]["pieces_pct"] is None
    assert rep["totals"]["net_pieces"] == 5 and rep["totals"]["commission_due"] == 33.0


def test_report_return_deducts_from_the_original_salesperson_with_the_original_rule():
    # the rate of A changed after the sale: the return still uses the rule of the sale day
    rules = _rules() + [rule("A", "Per Piece", 50, "2026-12-08")]
    sales = [sale("A", 4, 360, day="2026-12-05")]
    rets = [ret("A", 1, 4, 360, orig_day="2026-12-05", day="2026-12-10")]
    rep = L.report(sales, rets, rules, {})
    r = rep["rows"][0]
    assert (r["pieces_sold"], r["pieces_returned"], r["net_pieces"]) == (4, 1, 3)
    assert r["commission_earned"] == 20.0 and r["commission_reversed"] == 5.0 and r["commission_due"] == 15.0
    assert r["sales_value"] == 360.0 and r["returns_value"] == 90.0 and r["net_value"] == 270.0
    assert r["rule"] == {"basis": "Per Piece", "rate": 50.0, "valid_from": "2026-12-08"}     # the rule in force now, shown for information


def test_report_return_of_last_month_sale_lowers_this_month():
    rep = L.report([], [ret("A", 2, 2, 200, orig_day="2026-11-28", day="2026-12-02")], [rule("A", "Per Piece", 5, "2026-11-01")], {})
    r = rep["rows"][0]
    assert r["net_pieces"] == -2 and r["commission_due"] == -10.0


def test_report_value_target_optional():
    rep = L.report([sale("A", 10, 1000)], [], _rules(), {("A", "WA"): {"target_pieces": 20, "target_value": 4000}})
    r = rep["rows"][0]
    assert r["pieces_pct"] == 50.0 and r["value_pct"] == 25.0


def test_report_target_without_sales_is_listed():
    rep = L.report([], [], _rules(), {("C", "WB"): {"target_pieces": 15, "target_value": None}})
    assert rep["rows"][0]["sales_person"] == "C" and rep["rows"][0]["net_pieces"] == 0 and rep["rows"][0]["pieces_pct"] == 0.0


def test_report_no_rule_is_flagged_not_guessed():
    rep = L.report([sale("Z", 2, 200)], [], _rules(), {})
    r = rep["rows"][0]
    assert r["commission_due"] == 0.0 and r["no_rule"] is True


def test_report_lines_without_salesperson_are_ignored():
    rep = L.report([sale(None, 2, 200)], [ret(None, 1, 2, 200)], _rules(), {})
    assert rep["rows"] == []


def test_report_same_salesperson_two_branches_kept_apart():
    rep = L.report([sale("A", 1, 100, branch="WA"), sale("A", 2, 200, branch="WB")], [], _rules(), {})
    assert sorted((r["branch"], r["net_pieces"]) for r in rep["rows"]) == [("WA", 1), ("WB", 2)]


def test_report_control_totals_equal_the_sum_of_rows_and_fail_when_a_row_is_dropped():
    sales = [sale("A", 3, 300), sale("B", 2, 180)]
    rep = L.report(sales, [], _rules(), {})
    assert L.totals_match(rep)
    rep["rows"] = rep["rows"][:1]          # a hidden row must break the control
    assert not L.totals_match(rep)


def test_detail_lines():
    rep = L.report([sale("A", 3, 300, invoice="SI-9", row="x")], [ret("A", 1, 3, 300, invoice="RET-9")], _rules(), {}, detail=True)
    kinds = [(d["kind"], d["invoice"], d["qty"], d["commission"]) for d in rep["lines"]]
    assert kinds == [("sale", "SI-9", 3, 15.0), ("return", "RET-9", -1, -5.0)]


def test_strip_values_keeps_pieces_only():
    rep = L.report([sale("A", 3, 300, invoice="SI-9")], [], _rules(), {("A", "WA"): {"target_pieces": 10, "target_value": 900}}, detail=True)
    blind = L.strip_values(rep)
    for r in blind["rows"]:
        assert not set(r) & set(L.VALUE_KEYS)
        assert r["net_pieces"] == 3 and r["pieces_pct"] == 30.0
    assert not set(blind["totals"]) & set(L.VALUE_KEYS)
    assert all(not set(d) & set(L.VALUE_KEYS) for d in blind["lines"])
    assert blind["values_shown"] is False
    # the input is not changed (the caller may still need it)
    assert "commission_due" in rep["rows"][0]
