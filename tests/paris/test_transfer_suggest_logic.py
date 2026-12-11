"""F18 (D-084) smart branch transfer suggestions: the pure rules (no Frappe). Run: python3 -m pytest -q tests/paris/test_transfer_suggest_logic.py"""
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"))

from paris_erp import transfer_suggest_logic as L  # noqa: E402

CFG = L.norm_settings({})


def row(item, branch, actual=0, sold=0, reserved=0, draft_out=0, draft_in=0):
    return {"item_code": item, "branch": branch, "actual": actual, "sold": sold, "reserved": reserved, "draft_out": draft_out, "draft_in": draft_in}


def cfg(**kw):
    raw = dict(kw)
    return L.norm_settings(raw)


# ---------------------------------------------------------------- settings
def test_defaults():
    assert CFG["trs_weeks"] == 4 and CFG["trs_min_qty"] == 3 and CFG["trs_enabled"] == 1
    assert CFG["trs_min_cover_weeks"] <= CFG["trs_target_cover_weeks"] <= CFG["trs_max_cover_weeks"]
    assert CFG["trs_excluded_branches"] == [] and CFG["trs_current_season"] is None


def test_blank_is_default_not_zero():
    assert L.norm_settings({"trs_weeks": "", "trs_min_qty": None})["trs_weeks"] == 4


@pytest.mark.parametrize("raw", [{"trs_weeks": 0}, {"trs_weeks": 27}, {"trs_weeks": 2.5}, {"trs_min_qty": 0}, {"trs_run_weekday": 7},
                                 {"trs_min_cover_weeks": 5, "trs_target_cover_weeks": 4}, {"trs_max_cover_weeks": 3},
                                 {"trs_min_velocity": 0}, {"trs_enabled": 2}, {"trs_weeks": "abc"}, {"trs_weeks": "nan"},
                                 {"trs_season_only": 1}, {"trs_min_cover_weeks": 0.1}])
def test_bad_settings_refused(raw):
    with pytest.raises(ValueError):
        L.norm_settings(raw)


def test_season_only_needs_a_season():
    assert L.norm_settings({"trs_season_only": 1, "trs_current_season": "Winter 2026"})["trs_season_only"] == 1


def test_parse_branches():
    assert L.parse_branches(" A \n\nB, C\nA ") == ["A", "B", "C"]
    assert L.parse_branches(None) == []


# ---------------------------------------------------------------- velocity, free stock, thresholds
def test_velocity():
    assert L.velocity(12, 4) == 3.0
    assert L.velocity(-5, 4) == 0.0           # more returns than sales: never negative
    with pytest.raises(ValueError):
        L.velocity(1, 0)


def test_free_stock_minus_reserved_and_in_transit():
    assert L.free_stock(10, 2, 3) == 5
    assert L.free_stock(3, 2, 3) == 0          # never below 0


def test_need_short_branch():
    # sells 3 / week, 1 available: short (below 2 weeks), fill to 4 weeks = 12 -> needs 11
    assert L.need_of(1, 3.0, CFG) == 11
    assert L.need_of(6, 3.0, CFG) == 0         # exactly 2 weeks: not short
    assert L.need_of(0, 0.4, CFG) == 0         # does not sell enough to count


def test_surplus_slow_and_overstock():
    assert L.surplus_of(60, 0.0, CFG) == 60    # nothing sells: all of it
    assert L.surplus_of(60, 0.25, CFG) == 59   # slow (below 0.5 / week): keeps its own target cover (1)
    assert L.surplus_of(30, 3.0, CFG) == 18    # 30 > 8 weeks x 3 = 24: overstocked, keeps 12
    assert L.surplus_of(24, 3.0, CFG) == 0     # exactly 8 weeks: not overstocked
    assert L.surplus_of(0, 0.0, CFG) == 0


def test_short_and_surplus_are_disjoint():
    for free in range(0, 60):
        for vel in (0.0, 0.25, 0.5, 1.0, 3.0, 7.5):
            assert not (L.need_of(free, vel, CFG) > 0 and L.surplus_of(free, vel, CFG) > 0)


# ---------------------------------------------------------------- suggestions
def test_basic_suggestion_from_slow_to_selling_branch():
    lines = L.suggest([row("I1", "W1", actual=60), row("I1", "W2", actual=1, sold=12)], CFG)
    assert len(lines) == 1
    ln = lines[0]
    assert (ln["item_code"], ln["from_branch"], ln["to_branch"], ln["qty"]) == ("I1", "W1", "W2", 11)
    assert ln["reason_code"] == "slow" and ln["reason"]
    assert ln["expected_extra_units"] == 11.0
    assert ln["tgt_cover_before"] == 0.3 and ln["tgt_cover_after"] == 4.0 and ln["src_cover_before"] is None


def test_never_more_than_free_stock_minus_reserved_and_in_transit():
    lines = L.suggest([row("I1", "W1", actual=60, reserved=10, draft_out=45), row("I1", "W2", actual=1, sold=12)], CFG)
    assert [ln["qty"] for ln in lines] == [5]


def test_in_transit_in_counts_for_the_target():
    # 8 already coming in a draft: avail 9 -> 3 weeks: not short
    assert L.suggest([row("I1", "W1", actual=60), row("I1", "W2", actual=1, sold=12, draft_in=8)], CFG) == []


def test_minimum_quantity_per_transfer():
    assert L.suggest([row("I1", "W1", actual=2), row("I1", "W2", actual=1, sold=12)], CFG) == []
    assert L.suggest([row("I1", "W1", actual=2), row("I1", "W2", actual=1, sold=12)], cfg(trs_min_qty=2))[0]["qty"] == 2


def test_excluded_branch_never_used():
    rows = [row("I1", "W1", actual=60), row("I1", "W2", actual=1, sold=12)]
    assert L.suggest(rows, CFG, excluded={"W1"}) == []
    assert L.suggest(rows, cfg(trs_excluded_branches="W2")) == []
    assert L.suggest(rows, CFG, excluded={"W9"})        # positive control


def test_never_same_branch():
    # one branch can't be both short and surplus, and a forged duplicate row is merged, never paired with itself
    assert L.suggest([row("I1", "W1", actual=60), row("I1", "W1", actual=1, sold=12)], CFG) == []


def test_open_transfer_for_the_same_pair_skipped():
    rows = [row("I1", "W1", actual=60), row("I1", "W2", actual=1, sold=12), row("I1", "W3", actual=30)]
    lines = L.suggest(rows, CFG, open_pairs={("I1", "W1", "W2")})
    assert [(ln["from_branch"], ln["to_branch"]) for ln in lines] == [("W3", "W2")]
    assert L.suggest(rows, CFG, open_pairs={("I1", "W1", "W2"), ("I1", "W3", "W2")}) == []
    # another item's open transfer for the pair does not hide this one
    assert L.suggest(rows, CFG, open_pairs={("I2", "W1", "W2")})[0]["from_branch"] == "W1"


def test_season():
    rows = [row("I1", "W1", actual=60), row("I1", "W2", actual=1, sold=12)]
    on = cfg(trs_season_only=1, trs_current_season="Winter 2026")
    assert L.suggest(rows, on, seasons={"I1": "Summer 2026"}) == []
    assert L.suggest(rows, on, seasons={"I1": "Winter 2026"})
    assert L.suggest(rows, on, seasons={})                      # no season: all-season item
    assert L.suggest(rows, CFG, seasons={"I1": "Summer 2026"})   # rule off
    assert L.season_ok(None, "Winter 2026", 1) and not L.season_ok("Summer 2026", "Winter 2026", 1)


def test_split_over_two_sources_and_ties_by_branch_name():
    rows = [row("I1", "WB", actual=6), row("I1", "WA", actual=6), row("I1", "WT", actual=0, sold=12)]
    lines = L.suggest(rows, CFG)
    srcs = sorted((ln["from_branch"], ln["qty"]) for ln in lines)
    assert srcs == [("WA", 6), ("WB", 6)]
    again = L.suggest(list(reversed(rows)), CFG)
    assert [(ln["from_branch"], ln["to_branch"], ln["qty"]) for ln in again] == [(ln["from_branch"], ln["to_branch"], ln["qty"]) for ln in lines]


def test_tie_between_two_short_branches_is_deterministic():
    rows = [row("I1", "W1", actual=11), row("I1", "WY", actual=1, sold=12), row("I1", "WX", actual=1, sold=12)]
    a = L.suggest(rows, CFG)
    b = L.suggest(list(reversed(rows)), CFG)
    assert a == b and a[0]["to_branch"] == "WX" and a[0]["qty"] == 11


def test_largest_surplus_used_first():
    rows = [row("I1", "W1", actual=5), row("I1", "W3", actual=40), row("I1", "W2", actual=1, sold=12)]
    assert [(ln["from_branch"], ln["qty"]) for ln in L.suggest(rows, CFG)] == [("W3", 11)]


def test_overstocked_source_keeps_its_own_cover():
    rows = [row("I1", "W1", actual=30, sold=12), row("I1", "W2", actual=1, sold=12)]
    ln = L.suggest(rows, CFG)[0]
    assert ln["reason_code"] == "overstock" and ln["qty"] == 11 and 30 - ln["qty"] >= 12


def test_returns_and_bad_rows_ignored():
    assert L.suggest([{"item_code": None, "branch": "W1", "actual": 9}, row("I1", None, actual=9)], CFG) == []


def test_no_money_in_a_line():
    ln = L.suggest([row("I1", "W1", actual=60), row("I1", "W2", actual=1, sold=12)], CFG)[0]
    for k in ln:
        assert not any(w in k for w in ("rate", "cost", "amount", "price", "margin", "valuation", "value"))


# ---------------------------------------------------------------- visibility and approval
LINE = {"item_code": "I1", "from_branch": "W1", "to_branch": "W2", "qty": 11, "src_free": 60, "src_velocity": 0, "src_cover_before": None,
        "src_cover_after": None, "tgt_free": 1, "tgt_velocity": 3, "tgt_cover_before": 0.3, "tgt_cover_after": 4, "reason": "x", "status": "Open"}


def test_visibility():
    assert L.may_see(LINE, {"chain": True})
    assert L.may_see(LINE, {"chain": False, "branches": {"W2"}})
    assert not L.may_see(LINE, {"chain": False, "branches": {"W3"}})
    assert not L.may_see(LINE, {"chain": False, "branches": set()})
    assert not L.may_see(LINE, None)


def test_branch_view_hides_the_other_branch():
    v = L.view_of(LINE, {"chain": False, "branches": {"W2"}})
    assert "src_free" not in v and "src_velocity" not in v and "reason" not in v
    assert v["tgt_free"] == 1 and v["qty"] == 11
    full = L.view_of(LINE, {"chain": True})
    assert full["src_free"] == 60 and full["reason"] == "x"
    assert L.view_of(LINE, {"chain": False, "branches": {"W9"}}) is None


def test_approval_scope():
    assert L.may_approve(LINE, {"chain": True})
    assert not L.may_approve(LINE, {"chain": False, "branches": {"W2"}})
    assert L.may_approve(LINE, {"chain": False, "branches": {"W1", "W2"}})


def test_approval_problems():
    assert L.approval_problem(LINE, True, False, 60) is None
    assert L.approval_problem(dict(LINE, status="Approved"), True, False, 60) == "TRS_NOT_OPEN"
    assert L.approval_problem(dict(LINE, stock_entry="MAT-STE-1"), True, False, 60) == "TRS_NOT_OPEN"
    assert L.approval_problem(dict(LINE, status="Superseded"), True, False, 60) == "TRS_NOT_OPEN"
    assert L.approval_problem(LINE, False, False, 60) == "TRS_TAMPERED"
    assert L.approval_problem(dict(LINE, to_branch="W1"), True, False, 60) == "TRS_TAMPERED"
    assert L.approval_problem(dict(LINE, qty=0), True, False, 60) == "TRS_TAMPERED"
    assert L.approval_problem(LINE, True, True, 60) == "TRS_OPEN_TRANSFER"
    assert L.approval_problem(LINE, True, False, 10) == "TRS_STOCK_CHANGED"


def test_group_by_pair():
    g = L.group_by_pair([dict(LINE), dict(LINE, item_code="I2", qty=4), dict(LINE, qty=2), dict(LINE, to_branch="W3", qty=5)])
    assert g == {("W1", "W2"): [{"item_code": "I1", "qty": 13}, {"item_code": "I2", "qty": 4}], ("W1", "W3"): [{"item_code": "I1", "qty": 5}]}


def test_seal():
    ln = dict(LINE, run_id="R1", reason_code="slow", expected_extra_units=11.0)
    ln["seal"] = L.compute_seal("k", ln)
    assert L.seal_ok("k", ln)
    assert not L.seal_ok("other", ln)
    assert not L.seal_ok("k", dict(ln, qty=50))
    assert not L.seal_ok("k", dict(ln, from_branch="W3"))
    assert not L.seal_ok("k", dict(ln, seal=""))
    assert L.seal_ok("k", dict(ln, qty=11.0))          # the same number read back as a float


def test_due():
    assert L.due(CFG, 5) and not L.due(CFG, 4)
    assert not L.due(dict(CFG, trs_enabled=0), 5)


# ---------------------------------------------------------------- Fable review of F18 (11 Dec): tests first
def test_excluded_or_no_longer_a_branch_refused_at_approval():
    # BLOCKER 1: a branch excluded (or no longer a branch) after the run is refused at approval, whatever the line says
    assert L.branch_problem(LINE, {"W1", "W2", "W3"}, []) is None
    assert L.branch_problem(LINE, {"W1", "W2", "W3"}, ["W2"]) == "TRS_EXCLUDED"
    assert L.branch_problem(LINE, {"W1", "W2", "W3"}, ["W1"]) == "TRS_EXCLUDED"
    assert L.branch_problem(LINE, {"W2", "W3"}, []) == "TRS_EXCLUDED"          # the sending warehouse is no longer a branch
    assert L.branch_problem(LINE, {"W1", "W3"}, []) == "TRS_EXCLUDED"          # the receiving warehouse is no longer a branch
    assert L.approval_problem(LINE, True, False, 60, excluded=True) == "TRS_EXCLUDED"
    assert L.approval_problem(LINE, True, False, 60, excluded=False) is None
    # the order: a closed or changed line says so first; an excluded branch comes before stock and open transfers
    assert L.approval_problem(dict(LINE, status="Approved"), True, False, 60, excluded=True) == "TRS_NOT_OPEN"
    assert L.approval_problem(LINE, False, False, 60, excluded=True) == "TRS_TAMPERED"
    assert L.approval_problem(LINE, True, True, 0, excluded=True) == "TRS_EXCLUDED"


def test_duplicate_lines_in_one_call_refused():
    # SHOULD-FIX 3: two lines of the same item and the same pair are never summed into one draft
    a = dict(LINE, name="A")
    assert L.duplicate_lines([a, dict(LINE, name="B", item_code="I2"), dict(LINE, name="C", to_branch="W3")]) == []
    assert L.duplicate_lines([a, dict(LINE, name="B", qty=4)]) == ["A", "B"]
    assert L.duplicate_lines([dict(LINE, name="Z"), dict(LINE, name="B", item_code="I2"), dict(LINE, name="A")]) == ["A", "Z"]


def test_one_sided_view_strips_the_other_branch():
    # SHOULD-FIX 7: a viewer of one side only never gets what describes the other branch, nor who ran / decided / why
    ln = dict(LINE, name="N1", run_id="R1", reason_code="slow", expected_extra_units=11.0, decided_by="boss@x", decided_on="2026-12-11",
              decision_note="note", run_by="boss@x", run_on="2026-12-11", stock_entry="MAT-STE-1", item_name="Item 1", seal="s")
    tgt = L.view_of(ln, {"chain": False, "branches": {"W2"}})
    for f in ("src_free", "src_velocity", "src_cover_before", "src_cover_after", "reason", "reason_code", "decided_by", "decision_note", "run_by", "seal"):
        assert f not in tgt, f
    assert tgt["expected_extra_units"] == 11.0 and tgt["tgt_free"] == 1 and tgt["qty"] == 11 and tgt["status"] == "Open"
    src = L.view_of(ln, {"chain": False, "branches": {"W1"}})
    for f in ("tgt_free", "tgt_velocity", "tgt_cover_before", "tgt_cover_after", "expected_extra_units", "reason", "decided_by", "decision_note",
              "run_by", "seal"):
        assert f not in src, f
    assert src["src_free"] == 60 and src["reason_code"] == "slow" and src["item_code"] == "I1"
    both = L.view_of(ln, {"chain": False, "branches": {"W1", "W2"}})
    assert both["reason"] == "x" and both["decided_by"] == "boss@x" and "seal" not in both
    # an unknown future column is not shown to a one-sided viewer (a keep-list, not a drop-list)
    assert "new_figure" not in L.view_of(dict(ln, new_figure=5), {"chain": False, "branches": {"W2"}})


def test_seal_covers_name_status_and_the_decision():
    # SHOULD-FIX 8: a copy under another name, a reset to Open, a removed draft link or decider break the seal
    ln = dict(LINE, name="N1", run_id="R1", reason_code="slow", expected_extra_units=11.0, status="Approved", stock_entry="MAT-STE-1",
              decided_by="boss@x")
    ln["seal"] = L.compute_seal("k", ln)
    assert L.seal_ok("k", ln)
    assert not L.seal_ok("k", dict(ln, name="N2"))
    assert not L.seal_ok("k", dict(ln, status="Open"))
    assert not L.seal_ok("k", dict(ln, stock_entry=None))
    assert not L.seal_ok("k", dict(ln, decided_by=None))
    for f in ("name", "status", "stock_entry", "decided_by"):
        assert f in L.SEAL_FIELDS


def test_season_only_without_a_season_field_is_a_setup_error():
    # SHOULD-FIX 5: "this season only" never runs open when the items carry no season
    on = cfg(trs_season_only=1, trs_current_season="SS26")
    assert L.season_problem(on, False) == "TRS_SETUP"
    assert L.season_problem(on, True) is None
    assert L.season_problem(CFG, False) is None


def test_draft_deleted_is_a_status():
    # SHOULD-FIX 1: an approved line whose draft was deleted is marked, never Open again
    assert "Draft Deleted" in L.STATUSES
    assert L.approval_problem(dict(LINE, status="Draft Deleted"), True, False, 60) == "TRS_NOT_OPEN"
