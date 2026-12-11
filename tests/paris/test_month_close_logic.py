"""F17 PRE-MONTH-CLOSE CHECKLIST (D-083, D-094). Pure-Python tests on paris_erp/month_close_logic.py (no Frappe):
  python3 -m pytest -v tests/paris/test_month_close_logic.py
plus static checks of the wiring (hooks, settings, page, permission rules) read from the files.
Written first; they fail until month_close_logic.py and the wiring exist. The runtime proof is tests/paris/f17_runtime_attacks.py.
Design: the checklist lines are counted per company and branch; a line whose feature is missing (F7/F9/F10/F12/F13/F4/F1 not merged) is
skipped cleanly; a line whose source fails counts as open (fail closed). Closing a month creates (or re-enables) an ERPNext Accounting Period
for that company and month that closes every period-closing doctype, with no exempted role; reopening disables it. Both are the owner's,
with step-up; every blocking line still open must be waived with a written reason."""
import ast
import datetime as dt
import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
APP = ROOT / "apps" / "paris_erp"
PKG = APP / "paris_erp"
sys.path.insert(0, str(APP))
from paris_erp import month_close_logic as M  # noqa: E402

D = dt.date


# ---- the month
def test_month_bounds_normal_and_leap():
    assert M.month_bounds("2026-11", D(2026, 12, 11)) == (D(2026, 11, 1), D(2026, 11, 30))
    assert M.month_bounds("2024-02", D(2026, 12, 11)) == (D(2024, 2, 1), D(2024, 2, 29))
    assert M.month_bounds("2025-12", D(2026, 1, 1)) == (D(2025, 12, 1), D(2025, 12, 31))


@pytest.mark.parametrize("text", ["2026-13", "2026-0", "26-11", "2026/11", "", None, "2026-11-01", "abcd-ef", "1999-01", " 2026-11; drop"])
def test_month_bounds_bad_text(text):
    with pytest.raises(ValueError):
        M.month_bounds(text, D(2026, 12, 11))


@pytest.mark.parametrize("text,today", [("2026-12", D(2026, 12, 11)), ("2026-12", D(2026, 12, 31)), ("2027-01", D(2026, 12, 11))])
def test_month_not_ended_cannot_be_closed(text, today):
    with pytest.raises(ValueError):
        M.month_bounds(text, today)


def test_month_ended_yesterday_can_be_closed():
    assert M.month_bounds("2026-11", D(2026, 12, 1)) == (D(2026, 11, 1), D(2026, 11, 30))


def test_month_bounds_for_viewing_allows_the_current_month():
    assert M.month_bounds("2026-12", D(2026, 12, 11), ended=False) == (D(2026, 12, 1), D(2026, 12, 31))


def test_period_name_is_ours_and_stable():
    n = M.period_name("TPG", D(2026, 11, 1))
    assert n == "PARIS MCL TPG 2026-11"
    assert M.is_ours(n) and not M.is_ours("FY 2026 Q4") and not M.is_ours(None) and not M.is_ours("paris mcl x")


# ---- the lines and the owner's choice of which ones block
def test_every_line_from_the_spec_is_present():
    for k in ("drafts", "open_shifts", "cash_diff", "bank_unreconciled", "cheques_due", "cheques_bounced", "expenses_pending",
              "returns_no_credit", "stocktake_pending", "negative_stock", "no_season", "overdue_customers"):
        assert k in M.LINES, k
        assert M.LINES[k]["ar"] and M.LINES[k]["en"]
    assert tuple(M.LINES) == M.LINE_IDS


def test_feature_sources_named():
    assert M.LINES["bank_unreconciled"]["source"] == "F9"
    assert M.LINES["cheques_due"]["source"] == M.LINES["cheques_bounced"]["source"] == "F10"
    assert M.LINES["expenses_pending"]["source"] == "F12"
    assert M.LINES["returns_no_credit"]["source"] == "F13"
    assert M.LINES["overdue_customers"]["source"] == "F7"
    assert M.LINES["no_season"]["source"] == "F1"
    for k in ("drafts", "open_shifts", "cash_diff", "negative_stock", "stocktake_pending"):
        assert M.LINES[k]["source"] is None, k        # ERPNext's own data: always there
    for src in ("F1", "F4", "F7", "F9", "F10", "F12", "F13"):
        assert src in M.SOURCES


def test_default_blocking_set():
    assert M.DEFAULT_BLOCKING == frozenset({"drafts", "open_shifts", "cash_diff", "bank_unreconciled", "expenses_pending", "stocktake_pending",
                                            "negative_stock"})
    assert M.parse_blocking(None) == M.DEFAULT_BLOCKING
    assert M.parse_blocking("") == M.DEFAULT_BLOCKING
    assert M.parse_blocking("  ") == M.DEFAULT_BLOCKING


def test_parse_blocking_owner_choice():
    assert M.parse_blocking("drafts, negative_stock") == frozenset({"drafts", "negative_stock"})
    assert M.parse_blocking("drafts\noverdue_customers") == frozenset({"drafts", "overdue_customers"})
    assert M.parse_blocking("none") == frozenset()
    assert M.format_blocking(frozenset({"negative_stock", "drafts"})) == "drafts, negative_stock"      # stored in line order
    assert M.format_blocking(frozenset()) == "none"


@pytest.mark.parametrize("text", ["drafts, nonsense", "DROP TABLE", "drafts;open_shifts", "none, drafts"])
def test_parse_blocking_refuses_unknown(text):
    with pytest.raises(ValueError):
        M.parse_blocking(text)


# ---- feature detection
def test_missing_features_skipped_cleanly():
    av = M.available_lines(lambda src: False)
    for k, line in M.LINES.items():
        assert av[k] is (line["source"] is None), k


def test_present_feature_detected():
    av = M.available_lines(lambda src: src in ("F10", "F9"))
    assert av["cheques_due"] and av["cheques_bounced"] and av["bank_unreconciled"]
    assert not av["expenses_pending"] and not av["overdue_customers"]


def test_a_probe_that_fails_means_missing_not_a_crash():
    def probe(src):
        raise RuntimeError("table missing")
    av = M.available_lines(probe)
    assert av["drafts"] and not av["cheques_due"]


def test_registry_can_be_replaced(monkeypatch):
    monkeypatch.setitem(M.LINES, "cheques_due", dict(M.LINES["cheques_due"], source="FX"))
    monkeypatch.setitem(M.SOURCES, "FX", ("doctype", "PARIS Something"))
    assert M.available_lines(lambda src: src == "FX")["cheques_due"]
    assert not M.available_lines(lambda src: src == "F10")["cheques_due"]


# ---- counting, scope and the summary
ROWS = [
    {"line": "drafts", "company": "C1", "branch": "WH-A", "count": 2},
    {"line": "drafts", "company": "C1", "branch": None, "count": 3},          # a Journal Entry draft: company level
    {"line": "drafts", "company": "C1", "branch": "WH-B", "count": 1},
    {"line": "negative_stock", "company": "C1", "branch": "WH-B", "count": 4},
    {"line": "overdue_customers", "company": "C1", "branch": "WH-A", "count": 5},
    {"line": "drafts", "company": "C2", "branch": "WH-Z", "count": 9},
    {"line": "drafts", "company": "C1", "branch": "WH-A", "count": 0},
]


def test_scope_rows_branch_manager_sees_only_his_branches():
    mine = M.scope_rows(ROWS, ["WH-A"])
    assert {r["branch"] for r in mine} == {"WH-A"}
    assert all(r["branch"] is not None for r in mine)        # company-level lines are not a branch's
    assert M.scope_rows(ROWS, []) == []
    assert M.scope_rows(ROWS, None) == ROWS                  # chain-wide reader


def test_summary_counts_per_company_and_branch():
    av = M.available_lines(lambda s: s == "F7")
    s = M.summarize(ROWS, "C1", M.DEFAULT_BLOCKING, av)
    assert s["drafts"]["total"] == 6 and s["drafts"]["by_branch"] == {"WH-A": 2, "": 3, "WH-B": 1}
    assert s["drafts"]["blocking"] and s["drafts"]["available"]
    assert s["negative_stock"]["total"] == 4
    assert s["overdue_customers"]["total"] == 5 and not s["overdue_customers"]["blocking"]
    assert s["cheques_due"]["available"] is False and s["cheques_due"]["total"] == 0
    assert s["open_shifts"]["total"] == 0


def test_open_blocking_and_errors_fail_closed():
    av = M.available_lines(lambda s: True)
    s = M.summarize(ROWS, "C1", M.DEFAULT_BLOCKING, av, errors={"bank_unreconciled": "boom", "overdue_customers": "boom"})
    ob = M.open_blocking(s)
    assert ob["drafts"] == 6 and ob["negative_stock"] == 4
    assert "bank_unreconciled" in ob                          # a blocking line that could not be counted is open
    assert "overdue_customers" not in ob                      # a warning that could not be counted stays a warning
    assert "open_shifts" not in ob                            # zero: nothing to settle
    assert s["bank_unreconciled"]["error"]


def test_unavailable_line_never_blocks():
    av = M.available_lines(lambda s: False)
    s = M.summarize(ROWS, "C1", frozenset({"drafts", "bank_unreconciled"}), av)
    assert "bank_unreconciled" not in M.open_blocking(s)


# ---- waivers
def test_waivers_required_for_every_open_blocking_line():
    clean, errors = M.check_waivers({"drafts": 6, "negative_stock": 4}, {"drafts": "TEST drafts kept for next month on purpose"})
    assert errors == ["missing:negative_stock"]


def test_waiver_reason_must_be_written():
    clean, errors = M.check_waivers({"drafts": 6}, {"drafts": "   ok    "})
    assert errors == ["short:drafts"]


def test_waiver_of_unknown_line_refused():
    clean, errors = M.check_waivers({}, {"nonsense": "a long enough reason here"})
    assert errors == ["unknown:nonsense"]


def test_waivers_clean_and_extra_waivers_dropped():
    clean, errors = M.check_waivers({"drafts": 6}, {"drafts": "  TEST drafts kept for next month  ", "open_shifts": "not open anyway, fine"})
    assert errors == [] and clean == {"drafts": "TEST drafts kept for next month"}


def test_no_open_blocking_line_needs_no_waiver():
    assert M.check_waivers({}, None) == ({}, [])
    assert M.check_waivers({}, {}) == ({}, [])


def test_waivers_must_be_a_mapping():
    with pytest.raises(ValueError):
        M.check_waivers({"drafts": 1}, ["drafts"])


# ---- the lock: create, re-enable, nothing, refuse
REQ = frozenset({"Sales Invoice", "Payment Entry", "Journal Entry", "Stock Entry"})


def per(name, start, end, disabled=0, closed=REQ, pname=None):
    return {"name": name, "period_name": pname or name, "start_date": start, "end_date": end, "disabled": disabled, "closed": set(closed)}


S, E = D(2026, 11, 1), D(2026, 11, 30)


def test_plan_close_creates_when_nothing_there():
    assert M.plan_close([], S, E, REQ) == ("create", None)


def test_plan_close_is_idempotent():
    p = per("PARIS MCL TPG 2026-11", S, E)
    assert M.plan_close([p], S, E, REQ) == ("noop", "PARIS MCL TPG 2026-11")


def test_plan_close_reenables_our_reopened_period():
    p = per("PARIS MCL TPG 2026-11", S, E, disabled=1)
    assert M.plan_close([p], S, E, REQ) == ("enable", "PARIS MCL TPG 2026-11")


def test_plan_close_completes_our_period_missing_a_doctype():
    p = per("PARIS MCL TPG 2026-11", S, E, closed={"Sales Invoice"})
    assert M.plan_close([p], S, E, REQ) == ("enable", "PARIS MCL TPG 2026-11")


def test_plan_close_noop_when_a_wider_period_already_closes_everything():
    p = per("FY26", D(2026, 1, 1), D(2026, 12, 31))
    assert M.plan_close([p], S, E, REQ) == ("noop", "FY26")


def test_plan_close_refuses_a_foreign_overlap():
    p = per("Q4 partial", D(2026, 11, 15), D(2026, 12, 15), closed={"Sales Invoice"})
    assert M.plan_close([p], S, E, REQ) == ("overlap", "Q4 partial")


def test_plan_close_ignores_disabled_foreign_and_other_months():
    ps = [per("old", D(2026, 10, 1), D(2026, 10, 31)), per("off", S, E, disabled=1, pname="someone's")]
    assert M.plan_close(ps, S, E, REQ) == ("create", None)


def test_plan_reopen():
    ours = per("PARIS MCL TPG 2026-11", S, E)
    assert M.plan_reopen([ours], S, E) == ("disable", "PARIS MCL TPG 2026-11")
    assert M.plan_reopen([dict(ours, disabled=1)], S, E) == ("noop", None)
    assert M.plan_reopen([], S, E) == ("noop", None)
    assert M.plan_reopen([per("FY26", D(2026, 1, 1), D(2026, 12, 31))], S, E) == ("foreign", "FY26")


def test_required_doctypes_always_closed():
    assert {"Sales Invoice", "Payment Entry", "Journal Entry", "Stock Entry", "Purchase Invoice"} <= set(M.closed_doctypes(["Dunning"]))
    assert "Dunning" in M.closed_doctypes(["Dunning"])


# ---- the wiring (read from the files)
def _src(p):
    return (PKG / p).read_text(encoding="utf-8")


def _actions():
    tree = ast.parse(_src("month_close.py"))
    for n in ast.walk(tree):
        if isinstance(n, ast.Assign) and any(getattr(t, "id", None) == "ACTIONS" for t in n.targets):
            return {k.value: [e.value if isinstance(e, ast.Constant) else getattr(e, "attr", None) for e in v.elts] for k, v in zip(n.value.keys, n.value.values)}
    raise AssertionError("ACTIONS not found")


def test_actions_and_defaults():
    a = _actions()
    assert set(a) == {"MCL-VIEW", "MCL-EXPLAIN", "MCL-CLOSE", "MCL-REOPEN"}
    assert a["MCL-CLOSE"] == [] and a["MCL-REOPEN"] == []          # the owner only (he is always Grant)
    assert "PARIS Cashier" not in a["MCL-VIEW"] and "MANAGER_ROLE" in a["MCL-VIEW"]


def test_permission_rules_present():
    assert (PKG / "permission_rules.py").exists()
    assert (PKG / "paris_erp" / "doctype" / "paris_permission_rule" / "paris_permission_rule.json").exists()


def test_hooks_wired():
    hooks = _src("hooks.py")
    assert "paris_erp.month_close.guard_period" in hooks and '"Accounting Period"' in hooks
    assert "paris_erp.permission_rules.flush_asks" in hooks
    assert "paris_erp.month_close.validate_settings" in hooks


def test_settings_field_owner_only():
    d = json.loads(_src("paris_erp/doctype/paris_settings/paris_settings.json"))
    f = [x for x in d["fields"] if x["fieldname"] == "month_close_blocking"]
    assert f and f[0]["permlevel"] == 1
    assert "month_close_blocking" in _src("limits.py")


def test_page_exists_for_the_right_roles():
    d = json.loads(_src("paris_erp/page/paris_month_close/paris_month_close.json"))
    roles = {r["role"] for r in d["roles"]}
    assert "PARIS Cashier" not in roles and "PARIS Branch Manager" in roles
    js = _src("paris_erp/page/paris_month_close/paris_month_close.js")
    assert "paris_erp.month_close.checklist" in js and "paris_erp.month_close.close_month" in js


def test_no_core_change_and_no_frozen_date_written():
    src = _src("month_close.py")
    assert "accounts_frozen_till_date" not in src and "role_allowed_for_frozen_entries" not in src
    assert "exempted_role" in src             # set empty on purpose: nobody posts in a closed month
