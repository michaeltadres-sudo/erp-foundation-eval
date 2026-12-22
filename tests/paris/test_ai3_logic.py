"""AI-3 (D-127 (3), D-126 rules): the dead-stock action plan, pure part. No Frappe."""
import pathlib
import sys

APP = pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"
sys.path.insert(0, str(APP))
from paris_erp import ai_deadstock_logic as L  # noqa: E402


def row(item, branch, qty, days, action, **kw):
    r = {"item_code": item, "model": item, "branch": branch, "qty": qty, "days_since_last_sale": days, "action": action, "chain": False,
         "supplier": "SUP SECRET", "fifo_value": 999.5, "target": None, "target_hidden": False, "markdown_pct": None, "action_qty": qty}
    r.update(kw)
    return r


LABELS = {"W1": "باريس", "W2": "مول باريس"}


def test_chain_rows_and_empty_rows_left_out_and_order():
    rows = [row("A", "W1", 2, 70, "Bundle"), row("B", "W1", 10, 90, "Markdown", markdown_pct=20), row("C", "__CHAIN__", 50, 200, "Markdown", chain=True),
            row("D", "W2", 0, 300, "Keep")]
    assert [r["item_code"] for r in L.pick_rows(rows)] == ["B", "A"]


def test_at_most_five():
    assert len(L.pick_rows([row(str(i), "W1", 5, 80, "Keep") for i in range(9)])) == 5


def test_facts_hold_no_supplier_no_cost_and_text_values():
    f = L.build_facts([row("B", "W1", 10, 90, "Markdown", markdown_pct=20, size="M")], LABELS, {("B", "W1"): True})
    item = f["الأصناف"][0]
    assert item["الصنف"] == "B M" and item["الفرع"] == "باريس" and item["القطع"] == "10" and item["نسبة التخفيض"] == "20%"
    flat = str(f)
    assert "SUP SECRET" not in flat and "999" not in flat
    assert all(isinstance(v, str) for v in item.values())


def test_markdown_below_the_floor_is_never_suggested():
    f = L.build_facts([row("B", "W1", 10, 90, "Markdown", markdown_pct=40)], LABELS, {("B", "W1"): False})
    item = f["الأصناف"][0]
    assert "نسبة التخفيض" not in item and item["اقتراح البرنامج"] != L.ACTION_AR["Markdown"] and "التخفيض" in item


def test_markdown_allowed():
    assert L.markdown_allowed(100, 70, 20) is True
    assert L.markdown_allowed(100, 85, 20) is False
    # Gemini R30 feature 5 claim 1 (D-072 reason: this line asserted the opposite): an unknown floor (cost not known) FAILS CLOSED, because
    # the owner's rule is never below cost (Michael, 16 Dec, Paris dead stock); no markdown is suggested and the plan says the cost is unknown
    assert L.markdown_allowed(100, None, 20) is False and L.markdown_allowed(100, "", 20) is False
    assert L.markdown_allowed(0, None, 20) is False


def test_markdown_check_names_why():
    assert L.markdown_check(100, 70, 20) == "ok" and L.markdown_check(100, 85, 20) == "below"
    assert L.markdown_check(100, None, 20) == "unknown" and L.markdown_check(None, 70, 20) == "unknown"


def test_unknown_cost_is_said_and_no_markdown_reaches_the_model():
    f = L.build_facts([row("B", "W1", 10, 90, "Markdown", markdown_pct=20)], LABELS, {("B", "W1"): "unknown"})
    item = f["الأصناف"][0]
    assert "نسبة التخفيض" not in item and item["اقتراح البرنامج"] != L.ACTION_AR["Markdown"] and "مش معروفة" in item["التخفيض"]
    line = L.ready_lines(f)[0]
    assert "خفّض" not in line and "مش معروفة" in line


def test_below_the_floor_line_still_says_below():
    f = L.build_facts([row("B", "W1", 10, 90, "Markdown", markdown_pct=40)], LABELS, {("B", "W1"): "below"})
    assert "تحت الحد" in L.ready_lines(f)[0]


def test_transfer_target_hidden_for_branch_people():
    f = L.build_facts([row("X", "W1", 7, 80, "Transfer", target=None, target_hidden=True, action_qty=7)], LABELS, {})
    assert "الفرع اللي بيبيعه" not in f["الأصناف"][0] and f["الأصناف"][0]["قطع النقل"] == "7"
    g = L.build_facts([row("X", "W1", 7, 80, "Transfer", target="W2", action_qty=7)], LABELS, {})
    assert g["الأصناف"][0]["الفرع اللي بيبيعه"] == "مول باريس"


def test_assert_safe():
    L.assert_safe({"الأصناف": [{"الصنف": "جاكت M"}]}, names=["Ahmed Supplier"])
    for bad in ({"x": "01012345678"}, {"x": "a@b.co"}, {"x": "التكلفة 40"}, {"x": "ahmed supplier"}):
        try:
            L.assert_safe(bad, names=["Ahmed Supplier"])
        except ValueError:
            continue
        raise AssertionError(bad)


def test_numbers_validator():
    f = L.build_facts([row("B", "W1", 10, 90, "Markdown", markdown_pct=20)], LABELS, {("B", "W1"): True})
    assert L.check(["- B في باريس: 10 قطع من 90 يوم، خفّض 20%"], f) == (True, [])
    ok, bad = L.check(["- B: خفّض 35%"], f)
    assert not ok and bad == ["35"]
    assert L.check([], f) == (False, [])


def test_parse_lines():
    assert L.parse_lines("- a\n\n1. b\n• c\nd\ne\nf\ng") == ["a", "b", "c", "d", "e"]
    assert L.parse_lines(None) == []


def test_ready_lines_use_only_fact_numbers():
    rows = [row("X", "W1", 7, 80, "Transfer", target="W2", action_qty=4), row("B", "W1", 10, 90, "Markdown", markdown_pct=20),
            row("Q", "W2", 2, 130, "Bundle"), row("R", "W2", 6, 100, "Return")]
    f = L.build_facts(rows, LABELS, {("B", "W1"): True})
    lines = L.ready_lines(f)
    assert len(lines) == 4 and "انقل 4 قطعة لـمول باريس" in lines[0] and "20%" in lines[1]
    assert L.check(lines, f)[0]


def test_request_body_has_no_tools():
    b = L.request_body({"الأصناف": []})
    assert "tools" not in b and b["generationConfig"]["temperature"] <= 0.3
