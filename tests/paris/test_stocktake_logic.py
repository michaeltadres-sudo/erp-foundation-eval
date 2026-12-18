"""F4 MONTHLY STOCKTAKE (D-079, D-075, D-097, FIFO study O-8 / D-F6). Pure-Python tests (no Frappe, standard library only):
  python3 -m pytest -q tests/paris/test_stocktake_logic.py
- paris_erp/stocktake_logic.py: counted quantities, reasons, the owner's small-difference limits, totals per item (voided entries out), the
  second count for big differences (replaces the first for those items only), the difference lines (items with system stock that nobody
  counted are shortages), the D-079 tier (per item AND percent; stock moved during the count = Large), the postings (issue / receipt, never a
  reconciliation), the shrinkage report (by reason, season, branch; shortages and surpluses apart; values only when asked), the owner text.
Plus static checks of the wiring (doctypes not tracked, no system quantity on a count entry, D-097 actions, hooks, whitelisted functions gated).
Written first; they fail until the code exists. The runtime proof on a real site is tests/paris/f4_runtime_attacks.py."""
import ast
import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
APP = ROOT / "apps" / "paris_erp"
PKG = APP / "paris_erp"
DOCTYPES = PKG / "paris_erp" / "doctype"
sys.path.insert(0, str(APP))
from paris_erp import stocktake_logic as L  # noqa: E402


# ---------------------------------------------------------------- inputs
@pytest.mark.parametrize("q,ok", [(0, 0), (1, 1), ("7", 7), (3.0, 3), (100000, 100000)])
def test_qty_ok(q, ok):
    assert L.check_qty(q) == ok


@pytest.mark.parametrize("q", [-1, 1.5, "x", None, float("nan"), 100001, "1e9"])
def test_qty_refused(q):
    with pytest.raises(ValueError):
        L.check_qty(q)


def test_reasons():
    assert L.check_reason(" Theft ") == "Theft"
    for r in L.REASONS:
        assert r in L.REASON_AR
    for bad in ("", None, "theft", "Lost", "Surplus"):
        with pytest.raises(ValueError):
            L.check_reason(bad)


def test_text():
    assert L.check_text("  a real reason here ") == "a real reason here"
    with pytest.raises(ValueError):
        L.check_text("short")


def test_thresholds_defaults_and_bounds():
    assert L.thresholds() == (3, 1.0)
    assert L.thresholds("", None) == (3, 1.0)
    assert L.thresholds(0, 0) == (0, 0.0)          # the owner may say: nothing is small
    assert L.thresholds(5, 2.5) == (5, 2.5)
    for p, c in ((-1, 1), (1.5, 1), (3, -1), (3, 101), ("a", 1), (1001, 1)):
        with pytest.raises(ValueError):
            L.thresholds(p, c)


# ---------------------------------------------------------------- counting
E = [{"item_code": "A", "qty": 5, "round": 1}, {"item_code": "A", "qty": 3, "round": 1}, {"item_code": "B", "qty": 2, "round": 1},
     {"item_code": "B", "qty": 9, "round": 1, "voided": 1}, {"item_code": "A", "qty": 7, "round": 2}]


def test_totals_and_void():
    assert L.totals_by_item(E, 1) == {"A": 8, "B": 2}
    assert L.totals_by_item(E, 2) == {"A": 7}


def test_second_count_replaces_first_for_its_items_only():
    c = L.counted(E, ["A"])
    assert c == {"A": (7, 2), "B": (2, 1)}
    # an item sent to a second count that nobody counted again is 0 (not the first count)
    assert L.counted(E, ["A", "B"])["B"] == (0, 2)


def test_recount_list_is_above_the_per_item_limit():
    system = {"A": 10, "B": 2, "C": 4}
    first = {"A": 8, "B": 2}            # A: -2 (within 3), B: 0, C: nobody counted, -4 (above 3)
    assert L.recount_list(system, first, 3) == ["C"]
    assert L.recount_list(system, first, 1) == ["A", "C"]
    assert L.recount_list({"A": 1}, {"Z": 5}, 3) == ["Z"]     # a counted item with no system stock


def test_differences_include_uncounted_stock_and_zero_lines():
    lines = L.differences({"A": 10, "C": 4, "D": 0}, {"A": (8, 1), "B": (1, 1)})
    by = {x["item_code"]: x for x in lines}
    assert set(by) == {"A", "B", "C"}                     # D has no stock and was not counted
    assert by["A"]["diff_qty"] == -2 and by["B"]["diff_qty"] == 1 and by["C"]["diff_qty"] == -4
    assert by["C"]["counted_qty"] == 0
    lines = L.differences({"A": 2}, {"A": (2, 1)}, scope=["E"])
    assert {x["item_code"] for x in lines} == {"A", "E"}


def test_summary():
    s = L.summary(L.differences({"A": 10, "C": 4}, {"A": (8, 1), "B": (1, 1)}))
    assert s == {"counted_pieces": 9, "short_pieces": 6, "over_pieces": 1, "diff_lines": 3, "abs_diff": 7}


# ---------------------------------------------------------------- D-079 tier
def _lines(pairs):
    return [{"item_code": f"I{i}", "system_qty": s, "counted_qty": c, "diff_qty": c - s} for i, (s, c) in enumerate(pairs)]


def test_tier_no_difference_is_small():
    assert L.tier(_lines([(10, 10)]), 3, 1) == "Small"
    assert L.tier([], 3, 1) == "Small"


def test_tier_small_needs_both_limits():
    many = [(100, 100)] * 9 + [(100, 99)]                  # 1000 pieces counted... 999 + 1 short: 1 piece, 0.1 %
    assert L.tier(_lines(many), 3, 1) == "Small"
    assert L.tier(_lines([(100, 96)]), 3, 1) == "Large"     # 4 pieces on one item: above 3 per item
    assert L.tier(_lines([(50, 48)]), 3, 1) == "Large"      # 2 pieces of 48 counted: 4 % > 1 %
    assert L.tier(_lines([(300, 298)]), 3, 1) == "Small"    # 2 of 298 = 0.67 %


def test_tier_surplus_counts_like_a_shortage():
    assert L.tier(_lines([(100, 103)]), 3, 1) == "Large"


def test_tier_zero_counted_is_large():
    assert L.tier(_lines([(1, 0)]), 3, 1) == "Large"


def test_tier_moved_during_count_is_large():
    assert L.tier(_lines([(300, 299)]), 3, 1, moved_during_count=True) == "Large"
    assert L.tier(_lines([(300, 300)]), 3, 1, moved_during_count=True) == "Small"   # nothing to approve


def test_tier_owner_zero_limits():
    assert L.tier(_lines([(1000, 999)]), 0, 0) == "Large"


def test_approve_action_and_reasons():
    assert L.approve_action("Small") == "STK-APPROVE-SMALL" and L.approve_action("Large") == "STK-APPROVE-LARGE"
    lines = _lines([(5, 4), (5, 5), (5, 6)])
    lines[0]["reason"] = "Theft"
    assert L.missing_reasons(lines) == ["I2"]
    lines[2]["reason"] = "Lost"
    assert L.missing_reasons(lines) == ["I2"]
    lines[2]["reason"] = "Error"
    assert L.missing_reasons(lines) == []


def test_postings_never_a_reconciliation():
    issue, receipt = L.postings(_lines([(5, 3), (5, 5), (2, 4)]))
    assert issue == [("I0", 2)] and receipt == [("I2", 2)]


def test_moves():
    assert L.can_move("Counting", "Recount") and L.can_move("Counting", "Submitted") and L.can_move("Recount", "Submitted")
    assert L.can_move("Submitted", "Posted") and L.can_move("Submitted", "Rejected")
    for a, b in (("Recount", "Recount"), ("Submitted", "Counting"), ("Posted", "Rejected"), ("Rejected", "Posted"), ("Cancelled", "Counting"),
                 ("Submitted", "Cancelled"), ("Counting", "Posted")):
        assert not L.can_move(a, b)


# ---------------------------------------------------------------- report
REP = [{"branch": "BA", "reason": "Theft", "season": "Summer 2026", "diff_qty": -3, "value": -150},
       {"branch": "BA", "reason": "Error", "season": None, "diff_qty": 2, "value": 100},
       {"branch": "BB", "reason": "Theft", "season": "Summer 2026", "diff_qty": -1, "value": -40},
       {"branch": "BB", "reason": "Damage", "season": "Winter 2026", "diff_qty": 0, "value": 0}]


def test_report_by_reason_season_branch():
    r = L.report(REP, False)
    by_reason = {b["key"]: b for b in r["by_reason"]}
    assert by_reason["Theft"]["short_pieces"] == 4 and by_reason["Theft"]["label"] == "سرقة"
    assert by_reason["Error"]["over_pieces"] == 2 and "Damage" not in by_reason      # a zero line is no shrinkage
    by_season = {b["key"]: b for b in r["by_season"]}
    assert by_season["Summer 2026"]["short_pieces"] == 4 and by_season[L.NO_SEASON]["over_pieces"] == 2
    assert {b["key"] for b in r["by_branch"]} == {"BA", "BB"}
    assert not any("short_value" in b for k in ("by_reason", "by_season", "by_branch") for b in r[k])
    assert r["values_shown"] is False


def test_report_values_only_when_asked():
    r = L.report(REP, True)
    by_reason = {b["key"]: b for b in r["by_reason"]}
    assert by_reason["Theft"]["short_value"] == 190 and by_reason["Error"]["over_value"] == 100


def test_owner_message_has_pieces_no_value():
    s = {"short_pieces": 4, "over_pieces": 1, "diff_lines": 2}
    m = L.owner_message("STK-00001", "Branch A", s, "Small", "approved")
    assert "STK-00001" in m and "4" in m and "Branch A" in m and "EGP" not in m and "جنيه" not in m


def test_month_range():
    import datetime
    assert L.month_range("2026-12") == (datetime.date(2026, 12, 1), datetime.date(2026, 12, 31))
    assert L.month_range("2026-02")[1] == datetime.date(2026, 2, 28)
    with pytest.raises(ValueError):
        L.month_range("12/2026")


def test_season_of():
    assert L.season_of(None) == L.NO_SEASON and L.season_of(" ") == L.NO_SEASON and L.season_of("Summer 2026") == "Summer 2026"


# ---------------------------------------------------------------- wiring (static)
def _dt(name):
    return json.loads((DOCTYPES / name / f"{name}.json").read_text())


def test_doctypes_untracked_and_unsubmittable():
    for n in ("paris_stocktake", "paris_stocktake_count", "paris_stocktake_line"):
        d = _dt(n)
        assert d["track_changes"] == 0, n                  # no Version rows (they would hold the document)
        assert not d.get("is_submittable") and not d.get("istable"), n
        assert not any(p.get("write") or p.get("create") or p.get("delete") for p in d["permissions"]), n     # written by the module only


def test_count_entry_holds_no_system_quantity():
    fields = {f["fieldname"] for f in _dt("paris_stocktake_count")["fields"]}
    assert "qty" in fields
    assert not fields & {"system_qty", "diff_qty", "actual_qty", "expected_qty", "valuation_rate", "value"}


def test_values_are_permlevel_1():
    for n in ("paris_stocktake", "paris_stocktake_line"):
        for f in _dt(n)["fields"]:
            if "value" in f["fieldname"] or f["fieldname"] == "valuation_rate":
                assert f.get("permlevel") == 1, (n, f["fieldname"])


def test_settings_fields():
    d = json.loads((DOCTYPES / "paris_settings" / "paris_settings.json").read_text())
    by = {f["fieldname"]: f for f in d["fields"]}
    for f in ("stocktake_small_max_pieces", "stocktake_small_max_percent"):
        assert by[f]["permlevel"] == 1 and f in d["field_order"]
    inst = (PKG / "install.py").read_text()
    assert "stocktake_small_max_pieces" in inst and "stocktake_small_max_percent" in inst


def test_actions_declared():
    src = (PKG / "stocktake.py").read_text()
    tree = ast.parse(src)
    names = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Assign) and any(getattr(t, "id", None) == "ACTIONS" for t in n.targets):
            names = {k.value for k in n.value.keys}
    assert {"STK-OPEN", "STK-COUNT", "STK-SUBMIT", "STK-VIEW", "STK-REPORT", "STK-APPROVE-SMALL", "STK-APPROVE-LARGE"} <= names
    assert "PR.decide" in src or "PR.require" in src


def test_whitelisted_methods_gated():
    tree = ast.parse((PKG / "stocktake.py").read_text())
    found = 0
    for n in ast.walk(tree):
        if isinstance(n, ast.FunctionDef) and any("whitelist" in ast.unparse(d) for d in n.decorator_list):
            found += 1
            body = ast.unparse(n)
            assert "has_permission(" in body, n.name
            assert "allow_guest" not in " ".join(ast.unparse(d) for d in n.decorator_list), n.name
    assert found >= 10


def test_hooks_wired():
    h = (PKG / "hooks.py").read_text()
    for s in ("paris_erp.stocktake.q_stocktake", "paris_erp.stocktake.stocktake_permission", "paris_erp.stocktake.q_count",
              "paris_erp.stocktake.q_line", "paris_erp.stocktake.guard_share", "paris_erp.stocktake.q_version",
              "paris_erp.stocktake.version_permission", "paris_erp.stocktake.guard_ledger", "paris_erp.stocktake.before_request",
              "paris_erp.stocktake.after_auth", "paris_erp.stocktake.validate_settings", "paris_erp.permission_rules.flush_asks"):
        assert s in h, s
    b = (PKG / "branch.py").read_text()
    assert "stocktake.sanctioned" in b


def test_pos_hides_stock_from_a_counter():
    src = (PKG / "api" / "pos.py").read_text()
    assert "stocktake" in src and "blind_warehouse" in src


# ---------------------------------------------------------------- V4 (Gemini claim 3, 13 Dec): a JSON true / false is not a number of pieces
# Python's bool is an int (True == 1): a request body {"qty": true} or {"max_pieces": true} must be refused, never read as 1 / 0.
@pytest.mark.parametrize("q", [True, False])
def test_v4_qty_refuses_json_booleans(q):
    with pytest.raises(ValueError):
        L.check_qty(q)


@pytest.mark.parametrize("p,c", [(True, 1), (False, 1), (3, True), (3, False), (True, False)])
def test_v4_thresholds_refuse_json_booleans(p, c):
    with pytest.raises(ValueError):
        L.thresholds(p, c)


def test_v4_numbers_still_accepted_control():
    assert L.check_qty(1) == 1 and L.check_qty(0) == 0 and L.check_qty("1") == 1
    assert L.thresholds(1, 0) == (1, 0.0) and L.thresholds("1", "0") == (1, 0.0)
