"""PAI-3b (D-136, queue PAI-3): more fixed questions for "اسأل باريس" - customer statement, supplier statement, best / slowest sellers by branch
and period, items with stock and no sale in a period, salespeople against their monthly target. The pure part (ask_logic.py, no Frappe).
Written before the code. Every number in a sentence is one of the answer's figures; no phone; pieces only where the question is about pieces."""
import datetime
import importlib.util
import os

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(HERE, "..", "..", "apps", "paris_erp", "paris_erp")


def _load(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(APP, name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


L = _load("ask_logic")
X = _load("ask_ai_logic")
LABELS = {"WH-A": "فرع أ", "WH-B": "فرع ب"}
NEW = ("customer_statement", "supplier_statement", "no_sales", "salesperson_target")
D = datetime.date


def _keys(ans):
    return set(ans) == {"text", "figures"} and all(set(f) == {"label", "value"} for f in ans["figures"])


def _figs(ans):
    return {f["label"]: f["value"] for f in ans["figures"]}


# ---------------------------------------------------------------- the list and the options
def test_four_new_questions_after_the_old_ones():
    assert L.IDS[-4:] == NEW
    assert L.IDS[:-4][-1] == "branch_target"
    assert L.question("customer_statement") == {"id": "customer_statement", "title": "كشف حساب عميل", "needs_branch": False, "link": None}
    assert L.question("supplier_statement") == {"id": "supplier_statement", "title": "كشف حساب مورد", "needs_branch": False, "link": None}
    assert L.question("no_sales") == {"id": "no_sales", "title": "أصناف عليها رصيد ومتباعتش", "needs_branch": True, "link": None}
    assert L.question("salesperson_target") == {"id": "salesperson_target", "title": "البياعين قصاد التارجت", "needs_branch": True, "link": None}


def test_party_and_period_options():
    assert L.PARTY == {"customer_statement": "customer", "supplier_statement": "supplier"}
    assert set(L.PERIOD_CHOICES) == {"top_sellers", "no_sales", "customer_statement", "supplier_statement", "salesperson_target"}
    assert L.PERIOD_CHOICES["top_sellers"][0] == "week"            # the old answer (this week) stays the default
    assert L.PERIOD_CHOICES["salesperson_target"] == ("month", "last_month")
    for qid, keys in L.PERIOD_CHOICES.items():
        assert keys and len(set(keys)) == len(keys), qid
        assert all(k in L.PERIOD_WORDS for k in keys), qid
    for k, w in L.PERIOD_WORDS.items():
        assert w and not any(ch.isdigit() for ch in w), k        # no digit in the words: every number of a sentence is a figure


def test_check_period():
    assert L.check_period("top_sellers", None) == "week"
    assert L.check_period("top_sellers", "") == "week"
    assert L.check_period("top_sellers", "month") == "month"
    assert L.check_period("no_sales", None) == "month"
    assert L.check_period("sales_today", None) is None
    for qid, bad in (("top_sellers", "decade"), ("top_sellers", ["week"]), ("top_sellers", 7), ("salesperson_target", "year"),
                     ("sales_today", "week"), ("customer_statement", "today"), ("no_sales", "x" * 300)):
        with pytest.raises(ValueError):
            L.check_period(qid, bad)


def test_check_party():
    assert L.check_party("customer_statement", None) is None
    assert L.check_party("customer_statement", "  ") is None
    assert L.check_party("customer_statement", "  شركة النور ") == "شركة النور"
    for qid, bad in (("customer_statement", ["x"]), ("customer_statement", {"a": 1}), ("customer_statement", 5), ("customer_statement", "x" * 141),
                     ("sales_today", "أحمد"), ("top_sellers", "أحمد"), ("supplier_statement", "a\x00b")):
        with pytest.raises(ValueError):
            L.check_party(qid, bad)


def test_period_span():
    today = D(2026, 12, 21)          # a Monday: the shops' week started on Saturday 19 December
    assert L.period_span("today", today) == (today, today)
    assert L.period_span("week", today) == (D(2026, 12, 19), today)
    assert L.period_span("month", today) == (D(2026, 12, 1), today)
    assert L.period_span("last_month", today) == (D(2026, 11, 1), D(2026, 11, 30))
    assert L.period_span("last_month", D(2026, 1, 5)) == (D(2025, 12, 1), D(2025, 12, 31))
    assert L.period_span("90d", today) == (today - datetime.timedelta(days=89), today)
    assert L.period_span("year", today) == (D(2026, 1, 1), today)
    # the week of the old question is the very week of compare_periods
    assert L.period_span("week", today) == [p for p in L.compare_periods(today) if p["key"] == "week"][0]["cur"]
    with pytest.raises(ValueError):
        L.period_span("decade", today)


def test_month_key():
    assert L.month_key("month", D(2026, 12, 21)) == "2026-12"
    assert L.month_key("last_month", D(2026, 12, 21)) == "2026-11"
    assert L.month_key("last_month", D(2026, 1, 3)) == "2025-12"


# ---------------------------------------------------------------- customer statement
FIG = {"opening": 1000.0, "invoices": 2500.0, "returns": 300.0, "payments": 1200.0, "adjustments": -50.0, "closing": 1950.0}


def test_customer_statement_figures_and_words():
    a = L.customer_statement("شركة النور", FIG, 400.0, "الشهر ده")
    assert _keys(a) and L.text_matches_figures(a)
    f = _figs(a)
    assert f["العميل"] == "شركة النور"
    assert f["رصيد أول المدة"] == "1,000 ج.م" and f["الفواتير"] == "2,500 ج.م" and f["المرتجعات"] == "300 ج.م"
    assert f["المدفوعات"] == "1,200 ج.م" and f["تسويات"] == "-50 ج.م" and f["الرصيد آخر المدة"] == "1,950 ج.م"
    assert f["منه متأخر عن ميعاده"] == "400 ج.م"
    assert "شركة النور" in a["text"] and "الشهر ده" in a["text"] and "عليه" in a["text"]


def test_customer_statement_credit_and_quiet_parts():
    fig = dict(FIG, adjustments=0.0, closing=-200.0)
    a = L.customer_statement("عميل", fig, 0.0, "السنة دي")
    assert L.text_matches_figures(a)
    assert "ليه عندنا" in a["text"]
    assert "تسويات" not in _figs(a) and "منه متأخر عن ميعاده" not in _figs(a)       # nothing to say: no line
    z = L.customer_statement("عميل", dict.fromkeys(L.STATEMENT_FIGURES, 0.0), 0.0, "الشهر ده")
    assert L.text_matches_figures(z) and _figs(z)["الرصيد آخر المدة"] == "0 ج.م"


def test_party_prompts_and_matches():
    p = L.party_prompt("customer")
    assert _keys(p) and p["figures"] == [] and "العميل" in p["text"] and not L.numbers_in(p["text"])
    s = L.party_prompt("supplier")
    assert s["figures"] == [] and "المورد" in s["text"]
    n = L.party_not_found("customer")
    assert n["figures"] == [] and not L.numbers_in(n["text"])
    m = L.party_choices("customer", [("CUST-0001", "أحمد علي"), ("CUST-0002", "أحمد علي")])
    assert _keys(m) and L.text_matches_figures(m)
    assert {"label": "أحمد علي", "value": "CUST-0001"} in m["figures"] and {"label": "أحمد علي", "value": "CUST-0002"} in m["figures"]
    assert _figs(m)["عدد العملاء"] == "2"
    many = L.party_choices("supplier", [(f"S{i}", f"مورد {i}") for i in range(9)])
    assert len([f for f in many["figures"] if f["value"].startswith("S")]) == L.MAX_CHOICES
    assert L.text_matches_figures(many) and _figs(many)["عدد الموردين"] == "9"


# ---------------------------------------------------------------- supplier statement
def _r(day, vt, dr, cr, ret=0, cancelled=0):
    return {"posting_date": day, "voucher_type": vt, "is_return": ret, "debit": dr, "credit": cr, "is_cancelled": cancelled}


def test_supplier_figures_mirror_the_customer_rule():
    rows = [_r("2026-11-20", "Purchase Invoice", 0, 800),             # before the period: we owed 800
            _r("2026-11-25", "Payment Entry", 300, 0),                # paid 300 before the period
            _r("2026-12-02", "Purchase Invoice", 0, 5000),            # bought 5,000
            _r("2026-12-02", "Purchase Invoice", 1000, 1000),         # an invoice paid at once (1,000 bought, 1,000 paid)
            _r("2026-12-05", "Purchase Invoice", 700, 0, ret=1),      # returned 700 to him
            _r("2026-12-06", "Payment Entry", 2000, 0),               # paid 2,000
            _r("2026-12-07", "Payment Entry", 0, 100),                # he paid us back 100
            _r("2026-12-08", "Journal Entry", 0, 40),                 # an adjustment in his favour
            _r("2026-12-09", "Purchase Invoice", 0, 9999, cancelled=1),
            _r("2026-12-30", "Purchase Invoice", 0, 7777)]            # after the period
    f = L.supplier_figures(rows, D(2026, 12, 1), D(2026, 12, 21))
    assert f == {"opening": 500.0, "invoices": 6000.0, "returns": 700.0, "payments": 2900.0, "adjustments": 40.0, "closing": 2940.0}
    # closing = his balance (credit - debit) up to the end of the period
    upto = [r for r in rows if not r["is_cancelled"] and r["posting_date"] <= "2026-12-21"]
    assert f["closing"] == round(sum(r["credit"] - r["debit"] for r in upto), 2)
    with pytest.raises(ValueError):
        L.supplier_figures(rows, D(2026, 12, 21), D(2026, 12, 1))


def test_supplier_statement_answer():
    a = L.supplier_statement("مصنع الأمل", {"opening": 500.0, "invoices": 5000.0, "returns": 700.0, "payments": 2900.0, "adjustments": 40.0,
                                          "closing": 1940.0}, 900.0, "الشهر ده")
    assert _keys(a) and L.text_matches_figures(a)
    f = _figs(a)
    assert f["المورد"] == "مصنع الأمل" and f["المشتريات"] == "5,000 ج.م" and f["مرتجعات للمورد"] == "700 ج.م" and f["المدفوع له"] == "2,900 ج.م"
    assert f["الرصيد آخر المدة"] == "1,940 ج.م" and f["منه متأخر عن ميعاده"] == "900 ج.م"
    assert "علينا" in a["text"]
    b = L.supplier_statement("مصنع", dict(FIG, closing=-10.0), 0, "الشهر ده")
    assert "لينا عنده" in b["text"] and L.text_matches_figures(b)


def test_overdue_part_never_above_the_balance():
    assert L.overdue_part(900, 1940) == 900
    assert L.overdue_part(3000, 1940) == 1940
    assert L.overdue_part(500, -10) == 0
    assert L.overdue_part(-5, 100) == 0


# ---------------------------------------------------------------- best / slowest sellers by period (the old question, a period added)
ROWS = [{"item_code": "V-1", "item_name": "بلوزة", "qty": 9, "size": "M", "colour": "أحمر"},
        {"item_code": "V-2", "item_name": "جيبة", "qty": 1, "size": "L", "colour": "(no colour)"},
        {"item_code": "V-3", "item_name": "قميص", "qty": 4}]


def test_top_sellers_default_text_unchanged_and_period_words():
    old = L.top_sellers(ROWS, ["WH-A"], LABELS)
    assert old["text"].startswith("الأسبوع ده (من السبت) في فرع أ")
    assert L.top_sellers(ROWS, ["WH-A"], LABELS, words=None) == old
    m = L.top_sellers(ROWS, ["WH-A"], LABELS, words="الشهر اللي فات")
    assert m["text"].startswith("الشهر اللي فات في فرع أ") and m["figures"] == old["figures"] and L.text_matches_figures(m)
    e = L.top_sellers([], ["WH-A"], LABELS, words="النهارده")
    assert "النهارده" in e["text"] and e["figures"] == []


# ---------------------------------------------------------------- items with stock and no sale in the period
def test_no_sales_answer():
    rows = [{"branch": "WH-A", "item_code": "I-1", "item_name": "بلوزة", "stock": 12, "size": "M", "colour": "أسود"},
            {"branch": "WH-A", "item_code": "I-2", "item_name": "جيبة", "stock": 3},
            {"branch": "WH-B", "item_code": "I-1", "item_name": "بلوزة", "stock": 5, "size": "M", "colour": "أسود"},
            {"branch": "WH-B", "item_code": "I-3", "item_name": "شنطة", "stock": 0}]          # no stock: not counted
    a = L.no_sales(rows, ["WH-A", "WH-B"], LABELS, "الشهر ده")
    assert _keys(a) and L.text_matches_figures(a)
    f = _figs(a)
    assert f["عدد الأصناف"] == "3" and f["إجمالي القطع"] == "20" and f["فرع أ"] == "2 صنف" and f["فرع ب"] == "1 صنف"
    tops = [x for x in a["figures"] if x["label"].startswith("أكبر رصيد")]
    assert tops[0] == {"label": "أكبر رصيد: بلوزة (مقاس M، لون أسود) - فرع أ", "value": "12 قطعة"}
    assert "الشهر ده" in a["text"] and "ج.م" not in str(a)                       # pieces only, never a value
    one = L.no_sales(rows[:2], ["WH-A"], LABELS, "الأسبوع ده (من السبت)")
    assert "فرع أ" in one["text"] and all(not x["label"].endswith("- فرع أ") for x in one["figures"])
    none = L.no_sales([], ["WH-A"], LABELS, "الشهر ده")
    assert none["figures"] == [] and not L.numbers_in(none["text"])
    nob = L.no_sales(rows, [], LABELS, "الشهر ده")
    assert nob["figures"] == []


def test_no_sales_lists_top_and_counts_the_rest():
    rows = [{"branch": "WH-A", "item_code": f"I-{i}", "item_name": f"صنف {i}", "stock": i} for i in range(1, 8)]
    a = L.no_sales(rows, ["WH-A"], LABELS, "الشهر ده")
    tops = [x for x in a["figures"] if x["label"].startswith("أكبر رصيد")]
    assert [x["value"] for x in tops] == ["7 قطعة", "6 قطعة", "5 قطعة"] and L.text_matches_figures(a)


# ---------------------------------------------------------------- salespeople against their monthly target
SP = [{"name": "منى", "branch": "WH-A", "net_pieces": 45, "target_pieces": 50, "pieces_pct": 90.0, "net_value": 9000.0, "target_value": 10000.0},
      {"name": "سارة", "branch": "WH-A", "net_pieces": 60, "target_pieces": 50, "pieces_pct": 120.0, "net_value": 12500.0, "target_value": None},
      {"name": "هدى", "branch": "WH-B", "net_pieces": 7, "target_pieces": None, "pieces_pct": None, "net_value": 700.0}]


def test_salesperson_target_answer():
    a = L.salesperson_target(SP, ["WH-A", "WH-B"], LABELS, "الشهر ده", values=True)
    assert _keys(a) and L.text_matches_figures(a)
    f = _figs(a)
    assert f["عدد البياعين"] == "3" and f["إجمالي القطع المباعة"] == "112" and f["إجمالي التارجت (قطع)"] == "100"
    assert f["نسبة التحقيق"] == "105%"                    # pieces of the people with a target (45 + 60) against their targets (100)
    assert f["سارة - فرع أ"] == "60 من 50 قطعة (120%)" and f["منى - فرع أ"] == "45 من 50 قطعة (90%)"
    assert f["هدى - فرع ب"] == "7 قطعة (من غير تارجت)"
    assert f["منى - فرع أ: القيمة"] == "9,000 ج.م من 10,000 ج.م"
    assert "الشهر ده" in a["text"]


def test_salesperson_target_pieces_only_when_values_hidden():
    rows = [{k: v for k, v in r.items() if k not in ("net_value", "target_value")} for r in SP]
    a = L.salesperson_target(rows, ["WH-A"], LABELS, "الشهر اللي فات", values=False)
    assert "ج.م" not in str(a) and L.text_matches_figures(a)
    b = L.salesperson_target(SP, ["WH-A"], LABELS, "الشهر ده", values=False)
    assert "ج.م" not in str(b)                           # the value is never shown when the feature hid it
    one = L.salesperson_target([SP[0]], ["WH-A"], LABELS, "الشهر ده", values=False)
    assert "منى" in _figs(one) and _figs(one)["الفرع"] == "فرع أ"                     # one branch: the name alone, the branch as a figure
    e = L.salesperson_target([], ["WH-A"], LABELS, "الشهر ده")
    assert e["figures"] == [] and not L.numbers_in(e["text"])
    nob = L.salesperson_target(SP, [], LABELS, "الشهر ده")
    assert nob["figures"] == []


def test_salesperson_target_lists_lowest_first_and_counts_the_rest():
    rows = [{"name": f"بياع {i}", "branch": "WH-A", "net_pieces": i, "target_pieces": 10, "pieces_pct": i * 10.0} for i in range(1, 10)]
    a = L.salesperson_target(rows, ["WH-A"], LABELS, "الشهر ده")
    people = [x for x in a["figures"] if x["label"].startswith("بياع ")]
    assert len(people) == L.MAX_PEOPLE and people[0]["label"] == "بياع 1"           # the furthest from the target first
    assert _figs(a)["بياعين تانيين"] == str(9 - L.MAX_PEOPLE) and L.text_matches_figures(a)


# ---------------------------------------------------------------- nothing new goes to the model
def test_new_questions_never_sent_to_the_model():
    assert not set(NEW) & set(X.AI_QUESTIONS)
    for qid in NEW:
        assert X.safe_facts(qid, L.customer_statement("شركة النور", FIG, 400.0, "الشهر ده"), set()) is None


def test_a_name_glued_to_a_one_letter_prefix_is_looked_up():
    """PAI-3b runtime (paris_pai3b ai_sends_no_party_name_or_phone_2/3, lab 21 Dec): "العميل X وTEST Twin" sent the second name to the model:
    the word run "وTEST Twin" is not a name, so the name was never looked up and never scrubbed. The windows also carry each run without the
    one-letter prefix (و ف ب ل ك) of its first word, the very prefixes scrub_names keeps."""
    w = X.name_windows("العميل شركة النور ونور الهدى عليهم كام؟")
    assert "نور الهدى" in w and "ونور الهدى" in w and "شركة النور" in w
    assert "TEST Twin" in X.name_windows("كام على وTEST Twin")
    assert "Twin" in X.name_windows("فTwin")
    assert "" not in X.name_windows("و ف")
    assert len(X.name_windows(" ".join(f"وكلمة{i}" for i in range(200)))) <= X.MAX_WINDOWS
    q = X.scrub_names("المورد ونور الهدى", {"نور الهدى"})
    assert "نور الهدى" not in q and "و[اسم]" in q
