"""D-146 (owner, 26 Dec 2026, «حطهم»): A MONTHLY EXPENSE BUDGET PER BRANCH (PARIS Expense Budget, owner only).
The owner sets a branch's monthly budget (and when to be told, 80% by default), with a reason, logged before / after. Every expense recorded
in that branch is weighed against what the month already holds (posted and still waiting: a split while one waits is caught):
- past the budget: it is never approved by itself; it waits for the owner, who is told (desk);
- crossing the alert share: the owner is told once (desk), the expense goes on as before;
- the owner's own expense is his own decision and is not held.
No budget = as before. Runtime: tests/paris/f12_runtime_attacks.py (D-146 budget block)."""
import importlib.util
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
APP = ROOT / "apps/paris_erp/paris_erp"
EXP = (APP / "expenses.py").read_text(encoding="utf-8")
DT = APP / "paris_erp/doctype/paris_expense_budget"


def _logic():
    s = importlib.util.spec_from_file_location("el", APP / "expense_logic.py")
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


def test_the_budget_state():
    L = _logic()
    assert L.budget_state(0, 100, 0, 80) == "none" and L.budget_state(0, 100, None, 80) == "none"
    assert L.budget_state(900, 150, 1000, 80) == "over"
    assert L.budget_state(900, 100, 1000, 80) == "ok"                 # exactly at the budget is within it
    assert L.budget_state(700, 150, 1000, 80) == "crossed"            # 70% -> 85%: told once
    assert L.budget_state(850, 50, 1000, 80) == "ok"                  # already past the share: not told again
    assert L.budget_state(100, 50, 1000, 0) == "ok"                   # 0 = never told before the budget itself


def test_the_doctype_is_the_owners():
    meta = json.loads((DT / "paris_expense_budget.json").read_text(encoding="utf-8"))
    f = {x["fieldname"]: x for x in meta["fields"]}
    assert f["branch"]["fieldtype"] == "Link" and f["branch"]["options"] == "Warehouse" and f["branch"].get("unique") == 1 and f["branch"].get("reqd") == 1
    assert f["monthly_budget"]["fieldtype"] == "Currency" and f["monthly_budget"].get("reqd") == 1
    assert f["alert_percent"]["fieldtype"] == "Int" and str(f["alert_percent"].get("default")) == "80"
    assert f["reason"].get("reqd") == 1 and f["set_by"].get("read_only") == 1
    py = (DT / "paris_expense_budget.py").read_text(encoding="utf-8")
    assert "OWNER_ONLY" in py and "def on_trash" in py and "audit_log.log(" in py and "before" in py


def test_the_expense_is_weighed_against_the_budget():
    ai = EXP[EXP.index("def after_insert("):EXP.index("def _month_auto_total(")]
    assert ai.index("_owner_view(doc.recorded_by)") < ai.index("_budget_state(doc)") < ai.index("L.auto_approved(")
    assert '"over"' in ai and '"crossed"' in ai
    b = EXP[EXP.index("def _budget_state("):]
    b = b[:b.index("\n\n\n")]
    assert "for update" in b and "'Pending Approval'" in b and "'Posted'" in b and "budget_state(" in b
