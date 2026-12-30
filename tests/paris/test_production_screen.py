"""PIECE-2: the factory's phone screen for the day's pieces («قطع العمال اليومية», /desk/paris-production). A supervisor (PROD-RECORD) picks a
worker paid by the piece this month, a stage, a model if any, the day and the good and defective pieces; someone who decides (PROD-APPROVE, or
the owner) sees the days waiting for him (never his own entries, never days about himself) and approves or rejects with a reason. No money on
the screen: no rate, no pay. Server: payroll.production_form (GET), then the existing record_production / decide_production (POST)."""
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
APP = ROOT / "apps/paris_erp/paris_erp"
PY = (APP / "payroll.py").read_text(encoding="utf-8")
PAGE = APP / "paris_erp/page/paris_production"


def _fn(name):
    s = PY[PY.index(f"def {name}("):]
    return s[:s.index("\n\n\n")] if "\n\n\n" in s else s


def test_the_form_reads_no_money_and_follows_the_rights():
    assert '@frappe.whitelist(methods=["GET"])\ndef production_form(' in PY
    f = _fn("production_form")
    assert "_d036(" in f and '"PROD-RECORD"' in f and '"PROD-APPROVE"' in f and "NOT_ALLOWED" in f
    for word in ("rate", "monthly_salary", "piece_pay", "amount"):
        assert word not in f.replace("piece_rate", ""), word
    # the workers: only those paid by the piece this month, only for who may record; the waiting days: only for who may decide, never his own
    # review 1 #1: a few queries in all (the latest pay mode of everybody at once, the logins of the listed workers at once), never a loop of queries
    assert '"Piece"' in f and '"status": "Pending"' in f and "stored_name(" in f and "casefold()" in f and "paris_user" in f and "user_id" in f
    assert "_pay_mode(" not in f and "_emp_users(" not in f and "more_waiting" in f and "oldest_day" in f


def test_the_page():
    js = (PAGE / "paris_production.js").read_text(encoding="utf-8")
    meta = json.loads((PAGE / "paris_production.json").read_text(encoding="utf-8"))
    assert meta["name"] == "paris-production" and {r["role"] for r in meta["roles"]} == {"System Manager", "PARIS Owner", "Manufacturing Manager", "Manufacturing User"}
    assert 'dir="rtl"' in js and "frappe.utils.escape_html" in js
    assert '"paris_erp.payroll.production_form", {}, "GET")' in js
    assert "paris_erp.payroll.record_production" in js and "paris_erp.payroll.decide_production" in js
    assert "innerHTML" not in js and "function html(" not in js          # review 1 #7: .html() of text built with esc only
    # review 1 #2 #3 #5 #6: the server's own reason is shown (no silent call, no guessed reason); the model from a list; a day not before
    # last month; one tap at a time on a decision
    assert "silent" not in js and 'fieldtype: "Link"' in js and 'options: "Item"' in js and "form.oldest_day" in js and "deciding" in js
    for word in ("piece_rate", "Piece Rate", "monthly_salary", "piece_pay", "monthly_sheet", "salary"):
        assert word not in js, word
    assert "سبب الرفض" in js and "قطع سليمة" in js and "قطع بايظة" in js


def test_the_menu_and_the_sidebar():
    menu = (APP / "menu_logic.py").read_text(encoding="utf-8")
    assert '"page", "paris-production", "قطع العمال اليومية"' in menu
