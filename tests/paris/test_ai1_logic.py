"""AI-1 (D-127 (1), D-126 rules, D-136): the AI morning brief - the pure part (ai_brief_logic.py). Written before the code.

On top of the F20 morning summary the model writes at most 3 actions for today from facts the program computed itself (sales vs the same
day last week per branch, items about to run out, unusual discounts / returns / cash differences). Aggregates only: never a customer or
supplier name, a phone, a purchase cost; cashiers by a pseudonym only (their names are put back after the check). Every number of the answer
must be one of the facts' numbers, otherwise the answer is refused and the brief goes out without the AI part."""
import importlib.util
import json
import os

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(HERE, "..", "..", "apps", "paris_erp", "paris_erp")


def _load(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(APP, name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


B = _load("ai_brief_logic")


def _branches():
    return [
        {"branch": "WH-A - TPG", "sales": 12500.0, "last_week": 10000.0, "returns_count": 3, "returns_total": 900.0, "returns_avg": 100.0,
         "discount_total": 450.0, "discount_avg": 400.0, "drawer_diff": -75.0},
        {"branch": "WH-B - TPG", "sales": 0.0, "last_week": 0.0, "returns_count": 0, "returns_total": 0.0, "returns_avg": 0.0,
         "discount_total": 0.0, "discount_avg": 0.0, "drawer_diff": 0.0},
    ]


LABELS = {"WH-A - TPG": "فرع المعادي", "WH-B - TPG": "فرع الهرم"}
RUNOUT = [
    {"item_code": "SKU-1", "model": "جاكيت جلد", "size": "L", "colour": "أسود", "branch": "WH-A - TPG", "sold": 8.0, "velocity": 2.0,
     "on_hand": 1.0, "need": 7},
    {"item_code": "SKU-2", "model": "فستان", "size": "M", "colour": "أحمر", "branch": "WH-A - TPG", "sold": 4.0, "velocity": 1.0,
     "on_hand": 9.0, "need": 0},                               # 9 weeks of cover: not about to run out
    {"item_code": "SKU-3", "model": None, "size": None, "colour": None, "branch": "WH-B - TPG", "sold": 0.0, "velocity": 0.0,
     "on_hand": 0.0, "need": 0},                                # never sold: not about to run out
]
CASHIERS = [{"user": "mona.cashier@example.com", "branch": "WH-A - TPG", "diff": -75.0}]
ANOMALIES = [{"branch": "WH-A - TPG", "rule_label": "خصم عالي", "actor": "mona.cashier@example.com"},
             {"branch": "WH-A - TPG", "rule_label": "خصم عالي", "actor": "mona.cashier@example.com"}]


def _facts():
    return B.build_facts(_branches(), RUNOUT, CASHIERS, ANOMALIES, LABELS)


# ---------------------------------------------------------------- pseudonyms
def test_pseudonyms_are_stable_and_hold_no_name_or_digit():
    p = B.pseudonyms(["z@example.com", "a@example.com", "a@example.com", None, ""])
    assert set(p) == {"a@example.com", "z@example.com"}
    assert p["a@example.com"] != p["z@example.com"]
    assert B.pseudonyms(["z@example.com", "a@example.com"]) == p
    for v in p.values():
        assert "@" not in v and not any(ch.isdigit() for ch in v)


def test_many_pseudonyms_stay_unique():
    users = [f"u{i}@example.com" for i in range(70)]
    p = B.pseudonyms(users)
    assert len(set(p.values())) == 70


def test_unmask_puts_names_back_longest_first():
    p = B.pseudonyms([f"u{i}@example.com" for i in range(30)])
    inv = {v: k for k, v in p.items()}
    long_ = max(p.values(), key=len)
    short = [v for v in p.values() if long_.startswith(v) and v != long_]
    names = {u: f"Name {u.split('@')[0]}" for u in p}
    text = f"راجع {long_} و{short[0] if short else long_}"
    out = B.unmask(text, p, names)
    assert names[inv[long_]] in out
    assert long_ not in out


# ---------------------------------------------------------------- facts
def test_facts_hold_branches_with_sales_against_last_week():
    f = _facts()
    a = [r for r in f["الفروع"] if r["الفرع"] == "فرع المعادي"][0]
    assert a["مبيعات أمس"] == "12,500"
    assert a["نفس اليوم الأسبوع اللي فات"] == "10,000"
    assert a["التغيير"] == "+25%"
    b = [r for r in f["الفروع"] if r["الفرع"] == "فرع الهرم"][0]
    assert b["التغيير"] == "لا مبيعات الأسبوع اللي فات"


def test_facts_flag_unusual_returns_and_discounts():
    a = [r for r in _facts()["الفروع"] if r["الفرع"] == "فرع المعادي"][0]
    assert a["مرتجعات غير معتادة"] == "نعم"           # 900 against a daily average of 100
    assert a["خصومات غير معتادة"] == "لا"             # 450 against 400
    assert a["فرق الأدراج أمس"] == "عجز 75"


def test_unusual_rule():
    assert B.unusual(0, 0) is False
    assert B.unusual(10, 0) is True
    assert B.unusual(201, 100) is True
    assert B.unusual(200, 100) is False


def test_runout_keeps_items_with_a_week_of_cover_or_less():
    rows = B.runout(RUNOUT)
    assert [r["item_code"] for r in rows] == ["SKU-1"]
    f = _facts()
    items = f["أصناف قربت تخلص"]
    assert len(items) == 1 and items[0]["الصنف"] == "جاكيت جلد L أسود" and items[0]["الرصيد"] == "1"
    a = [r for r in f["الفروع"] if r["الفرع"] == "فرع المعادي"][0]
    assert a["عدد الأصناف اللي قربت تخلص"] == "1"


def test_runout_list_is_capped():
    rows = [dict(RUNOUT[0], item_code=f"SKU-{i}", model=f"M{i}") for i in range(20)]
    assert len(B.build_facts(_branches(), rows, [], [], LABELS)["أصناف قربت تخلص"]) == B.RUNOUT_TOP


def test_cashiers_and_anomalies_by_pseudonym_only():
    f = _facts()
    s = json.dumps(f, ensure_ascii=False)
    assert "mona" not in s and "@" not in s
    cash = f["الكاشيرية"]
    assert len(cash) == 1 and cash[0]["الكاشير"].startswith("كاشير") and cash[0]["فرق الدرج أمس"] == "عجز 75"
    an = f["حالات غير معتادة أمس"]
    assert an == [{"الفرع": "فرع المعادي", "النوع": "خصم عالي", "العدد": "2", "الكاشير": cash[0]["الكاشير"]}]
    assert B.pseudonym_map(f) == {"mona.cashier@example.com": cash[0]["الكاشير"]}


def test_cost_anomaly_and_cost_fields_never_in_facts():
    rows = [dict(RUNOUT[0], valuation_rate=40.0, rate=40.0, fifo_value=40.0)]
    an = [{"branch": "WH-A - TPG", "rule_label": "بيع تحت التكلفة", "actor": None}]
    f = B.build_facts([], rows, [], an, LABELS)
    s = json.dumps(f, ensure_ascii=False)
    assert "تكلفة" not in s and "40" not in s
    assert f["حالات غير معتادة أمس"] == []


def test_facts_without_branches_are_empty():
    assert B.has_figures(B.build_facts([], [], [], [], {})) is False
    assert B.has_figures(_facts()) is True


def test_assert_safe_refuses_names_phones_emails_and_cost():
    f = _facts()
    B.assert_safe(f, names=["Mona Adel"], allow=LABELS.values())
    with pytest.raises(ValueError):
        B.assert_safe({"x": [{"الفرع": "Mona Adel"}]}, names=["Mona Adel"])
    with pytest.raises(ValueError):
        B.assert_safe({"x": "01012345678"})
    with pytest.raises(ValueError):
        B.assert_safe({"x": "a@b.com"})
    with pytest.raises(ValueError):
        B.assert_safe({"x": "التكلفة 40"})
    # a branch label that happens to be a name is allowed (it is the branch)
    B.assert_safe({"x": [{"الفرع": "فرع المعادي"}]}, names=["فرع المعادي"], allow=["فرع المعادي"])


# ---------------------------------------------------------------- the request
def test_request_body_has_no_tool_and_holds_the_facts():
    body = B.request_body(_facts())
    s = json.dumps(body, ensure_ascii=False)
    assert "tools" not in body and "functionDeclarations" not in s
    assert "12,500" in s and "فرع المعادي" in s
    assert body["generationConfig"]["temperature"] <= 0.3
    assert "3" in B.SYSTEM_RULES or "تلات" in B.SYSTEM_RULES


# ---------------------------------------------------------------- the answer
def test_parse_actions_at_most_three_without_markers():
    text = "- راجع المرتجعات\n2. اطلب جاكيت\n• شوف الدرج\n- رابعة\n* خامسة"
    acts = B.parse_actions(text)
    assert acts == ["راجع المرتجعات", "اطلب جاكيت", "شوف الدرج"]


def test_parse_actions_drops_links_blank_lines_and_long_text():
    acts = B.parse_actions("\n\n- شوف https://evil.example/x المرتجعات\n- " + "ا" * 500)
    assert acts[0] == "شوف المرتجعات"
    assert len(acts[1]) <= B.MAX_ACTION_CHARS
    assert B.parse_actions("") == [] and B.parse_actions(None) == []


def test_check_accepts_only_fact_numbers():
    f = _facts()
    ok, bad = B.check(["مبيعات المعادي 12,500 زادت +25%", "راجع عجز 75"], f)
    assert ok and bad == []
    ok, bad = B.check(["هتبيع ٩٧٣١ قطعة"], f)
    assert not ok and bad == ["9731"]
    assert B.check([], f) == (False, [])


def test_section_text():
    s = B.section(["راجع المرتجعات", "اطلب جاكيت"])
    lines = s.split("\n")
    assert len(lines) == 3 and lines[0].startswith("•") and all(x.startswith("  - ") for x in lines[1:])
    assert B.section([]) == ""


def test_scope_of_viewer():
    assert B.scope_of({"chain": True, "branches": set()}, ["A", "B"]) == ["A", "B"]
    assert B.scope_of({"chain": False, "branches": {"B"}}, ["A", "B"]) == ["B"]
    assert B.scope_of({"chain": False, "branches": {"Z"}}, ["A", "B"]) == []
    assert B.scope_of({"chain": True, "branches": set()}, ["A", "B"], one="A") == ["A"]
    with pytest.raises(ValueError):
        B.scope_of({"chain": False, "branches": {"B"}}, ["A", "B"], one="A")


def test_assert_safe_name_is_a_whole_word():
    B.assert_safe({"x": [{"الصنف": "Alice dress"}]}, names=["Ali"])
    with pytest.raises(ValueError):
        B.assert_safe({"x": [{"الصنف": "dress for Ali"}]}, names=["Ali"])
