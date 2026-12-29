"""D-146 (owner, 26 Dec 2026, «حطهم»): PRICING BY PROFIT PERCENTAGE («تسعير بنسبة ربح», /desk/paris-margin-pricing). Owner only.
For one submitted purchase receipt the owner picks a profit percentage ON THE COST (what is usual in his shops: 50% on a piece bought at 100 is
150) and a rounding (up to the next 1, 5 or 10): each item's new selling price = its cost on that receipt (valuation per piece, the weighted
average when the item is on several lines) × (1 + percentage), rounded UP. He sees cost, today's price and the new one before anything changes;
applying writes the branch's selling price list (Item Price, so the price history and the new-price labels follow) with a reason, logged.
Unchanged prices are left alone. Nobody else (not a System Manager, not a branch manager) reads this screen, since it shows the cost.
Runtime: tests/paris/margin_pricing_runtime_attacks.py."""
import importlib.util
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
APP = ROOT / "apps/paris_erp/paris_erp"
PY = (APP / "margin_pricing.py").read_text(encoding="utf-8") if (APP / "margin_pricing.py").exists() else ""
PAGE = APP / "paris_erp/page/paris_margin_pricing"


def _logic():
    s = importlib.util.spec_from_file_location("mpl", APP / "margin_pricing_logic.py")
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


def test_the_price_is_the_cost_plus_the_percentage_rounded_up():
    L = _logic()
    assert L.price_for(100, 50, 5) == 150
    assert L.price_for(83.2, 50, 5) == 125          # 124.8 -> 125
    assert L.price_for(83.2, 50, 10) == 130
    assert L.price_for(83.2, 50, 1) == 125
    assert L.price_for(100, 0, 5) == 100            # never under the cost
    assert L.price_for(0, 50, 5) is None            # no cost known: no price


def test_the_choices_are_checked():
    L = _logic()
    for p in (-1, 501, "x", None):
        try:
            L.check(p, 5)
        except ValueError:
            continue
        raise AssertionError(p)
    try:
        L.check(50, 3)
    except ValueError:
        pass
    else:
        raise AssertionError("round 3")
    assert L.check("40", "10") == (40.0, 10)


def test_the_plan():
    L = _logic()
    lines = [{"item_code": "A", "qty": 2, "cost": 100}, {"item_code": "A", "qty": 1, "cost": 130}, {"item_code": "B", "qty": 1, "cost": 0},
             {"item_code": "C", "qty": 3, "cost": 40}]
    rows = L.plan(lines, {"A": 120, "C": 60}, 50, 5)
    by = {r["item_code"]: r for r in rows}
    assert by["A"]["cost"] == 110 and by["A"]["new_price"] == 165 and by["A"]["current_price"] == 120 and by["A"]["changes"]
    assert by["B"]["new_price"] is None and not by["B"]["changes"]
    assert by["C"]["new_price"] == 60 and not by["C"]["changes"]      # the same as today: left alone


def test_the_server_is_owner_only_and_logs():
    for m in ("price_plan", "receipts"):
        assert f'@frappe.whitelist(methods=["GET"])\ndef {m}(' in PY, m
    assert '@frappe.whitelist(methods=["POST"])\ndef apply_price_plan(' in PY
    for m in ("price_plan", "receipts", "apply_price_plan"):
        body = PY[PY.index(f"def {m}("):]
        body = body[:body.index("\n\n\n")] if "\n\n\n" in body else body
        assert "_owner_only()" in body.split("\n", 2)[1] + body.split("\n", 3)[2], m        # the first thing it does
    a = PY[PY.index("def apply_price_plan("):]
    assert "RQ.check(" in a and "audit_log.log(" in a and '"Item Price"' in a and "_owner_session(" in a
    assert "docstatus" in PY and "is_return" in PY and "valuation_rate" in PY


def test_the_page_and_the_menu():
    meta = json.loads((PAGE / "paris_margin_pricing.json").read_text(encoding="utf-8"))
    assert meta["name"] == "paris-margin-pricing" and {r["role"] for r in meta["roles"]} == {"System Manager"}
    js = (PAGE / "paris_margin_pricing.js").read_text(encoding="utf-8")
    assert 'frappe.xcall("paris_erp.margin_pricing.price_plan", args, "GET")' in js
    assert 'frappe.xcall("paris_erp.margin_pricing.apply_price_plan"' in js and "escape_html" in js and "frappe.confirm(" in js
    menu = (APP / "menu_logic.py").read_text(encoding="utf-8")
    line = [x for x in menu.splitlines() if '"paris-margin-pricing"' in x][0]
    assert '"stock", None' in line and "(O,)" in line


def test_only_the_price_valid_today_is_changed():
    # review 29 Dec (D-146, finding 12): a future or an expired price row is left alone; a new row is made when none is valid today
    a = PY[PY.index("def apply_price_plan("):]
    assert "valid_from" in a and "valid_upto" in a
