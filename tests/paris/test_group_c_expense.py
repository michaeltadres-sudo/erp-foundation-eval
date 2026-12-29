"""Group C, D-145 item 6: a small expense without a photo, under an amount the owner sets (PARIS Settings expense_no_receipt_below).
The amount is his: the setting is empty (off) until he sets it, owner only, with a fresh reason, logged. Under it the photo may be left out; the
expense is marked (no_receipt, the server's field) and always waits for the owner, even under its category's auto-approve limit. Runtime checks:
tests/paris/f12_runtime_attacks.py (D-145 item 6 block)."""
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
APP = ROOT / "apps/paris_erp/paris_erp"
EXP = (APP / "expenses.py").read_text(encoding="utf-8")
LIMITS = (APP / "limits.py").read_text(encoding="utf-8")


def _json(p):
    return json.loads((APP / p).read_text(encoding="utf-8"))


def test_the_logic():
    import importlib.util
    spec = importlib.util.spec_from_file_location("expense_logic", APP / "expense_logic.py")
    L = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(L)
    assert L.receipt_needed(49, 50) is False
    assert L.receipt_needed(50, 50) is True
    assert L.receipt_needed(49, None) is True and L.receipt_needed(49, 0) is True and L.receipt_needed(49, "") is True
    assert L.receipt_needed(0, 50) is True and L.receipt_needed(-5, 50) is True


def test_the_setting_is_the_owners():
    f = {x["fieldname"]: x for x in _json("paris_erp/doctype/paris_settings/paris_settings.json")["fields"]}
    s = f["expense_no_receipt_below"]
    assert s["fieldtype"] == "Currency" and s.get("permlevel") == 1 and not s.get("default")
    assert "expense_no_receipt_below" in _json("paris_erp/doctype/paris_settings/paris_settings.json")["field_order"]
    assert '"expense_no_receipt_below"' in LIMITS[LIMITS.index("OWNER_SETTINGS_FIELDS = "):LIMITS.index("OWNER_SETTINGS_FIELDS = ") + 300]


def test_the_expense_field_and_its_rules():
    f = {x["fieldname"]: x for x in _json("paris_erp/doctype/paris_branch_expense/paris_branch_expense.json")["fields"]}
    assert f["no_receipt"]["fieldtype"] == "Check" and f["no_receipt"].get("read_only") == 1
    assert not f["receipt"].get("reqd")                 # the server decides (_check_receipt), not the form
    c = EXP[EXP.index("CONTROLLED = "):EXP.index(")", EXP.index("CONTROLLED = "))]
    assert '"no_receipt"' in c
    chk = EXP[EXP.index("def _check_receipt("):EXP.index("def _attach_receipt(")]
    assert "receipt_needed(" in chk and "RECEIPT_REQUIRED" in chk
    after = EXP[EXP.index("def after_insert("):EXP.index("def _month_auto_total(")]
    assert after.index("no_receipt") < after.index("L.auto_approved(")       # never approved by itself


def test_review_fixes_a_no_photo_expense_waits_for_the_owner_himself():
    """Review 29 Dec (group C, finding 5): someone the owner granted expense approval still never approves an expense with no receipt photo."""
    ap = EXP[EXP.index("def approve("):EXP.index("def reject(")]
    assert "cint(doc.no_receipt)" in ap and "OWNER_ONLY" in ap and ap.index("cint(doc.no_receipt)") < ap.index("_post(doc")
