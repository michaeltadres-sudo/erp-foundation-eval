"""PAI-2 (D-126) "اسأل باريس" with the free Gemini API: the pure part (ask_ai_logic.py). Written before the code.

Michael's rules (D-126): read only; only figures the program already computed (never names, phones, purchase cost or price, documents); every
number in the model's answer must be in the facts, else the answer is refused and the ready PAI-1 answer shown; text only; scoped per user;
logged; quota / terms / outage -> the ready answers."""
import importlib.util
import json
import os
from decimal import Decimal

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


# ---------------------------------------------------------------- digits and numbers
def test_arabic_digits_and_marks_become_latin():
    assert X.to_latin("١٢٬٥٠٠٫٥ ٪") == "12,500.5 %"
    assert X.to_latin("۱۲۳") == "123"          # Persian digits too


@pytest.mark.parametrize("text,want", [
    ("12,500 ج.م", [Decimal("12500")]),
    ("١٢٬٥٠٠ ج.م", [Decimal("12500")]),
    ("12500.00", [Decimal("12500")]),
    ("نسبة 23.5% و٧٪", [Decimal("23.5"), Decimal("7")]),
    ("عجز -1,200", [Decimal("1200")]),
    ("يوم 2026-12-20 الساعة 10:30", [Decimal("2026"), Decimal("12"), Decimal("20"), Decimal("10"), Decimal("30")]),
    ("مفيش أرقام", []),
])
def test_numbers_read_every_form(text, want):
    assert X.numbers(text) == want


def test_list_markers_at_line_start_are_not_numbers():
    assert X.numbers("1. زوّد البضاعة\n2) راجع الفرع\n- 3,000 ج.م") == [Decimal("3000")]


# ---------------------------------------------------------------- the validator
FACTS = [{"question": "مبيعات النهارده", "as_of": "2026-12-18 10:30",
          "figures": [{"label": "الإجمالي", "value": "12,500 ج.م"}, {"label": "فرع المعادي", "value": "7,500.50 ج.م"},
                      {"label": "عدد الفواتير", "value": "41"}, {"label": "نسبة", "value": "23.5%"}]}]


def test_answer_with_only_fact_numbers_passes():
    ok, bad = X.check_answer("المبيعات ١٢٬٥٠٠ ج.م منها 7,500.5 في المعادي من 41 فاتورة (23.5%).", FACTS)
    assert ok and bad == []


def test_invented_number_is_refused():
    ok, bad = X.check_answer("المبيعات 12,500 ج.م وهتزيد 15% بكرة.", FACTS)
    assert not ok and bad == ["15"]


def test_a_close_but_different_number_is_refused():
    assert not X.check_answer("المعادي 7,500.05 ج.م", FACTS)[0]
    assert not X.check_answer("الإجمالي 125 ج.م", FACTS)[0]
    assert not X.check_answer("الإجمالي 1250 ج.م", FACTS)[0]


def test_answer_without_numbers_passes():
    assert X.check_answer("ركّز على الفرع الأضعف وراجع البضاعة الراكدة.", FACTS) == (True, [])


def test_empty_or_odd_answer_is_refused():
    assert X.check_answer("", FACTS)[0] is False
    assert X.check_answer(None, FACTS)[0] is False
    assert X.check_answer(["12,500"], FACTS)[0] is False


# ---------------------------------------------------------------- what may be sent (facts)
def test_margin_question_is_never_sent():
    assert "margin" not in X.AI_QUESTIONS
    # D-072 reason (19 Dec): "إحنا فين دلوقتي؟" (PAI-1 Q11) carries purchases, profit and stock at cost: it is never sent either
    assert "where_now" not in X.AI_QUESTIONS
    # D-072 reason (19 Dec, PAI-3): the two new PAI-1 questions are not sent to the model either until Michael decides: cash_today carries the
    # treasury balance, avg_invoice stays with it (nothing new leaves the server)
    assert "cash_today" not in X.AI_QUESTIONS and "avg_invoice" not in X.AI_QUESTIONS
    # D-072: Michael 18-19 Dec adds supplier_dues, transfer_suggest, top_sellers (PAI-4); not sent to the model either until Michael decides:
    # supplier_dues names suppliers and what the company owes them, the other two stay with it (nothing new leaves the server)
    assert not {"supplier_dues", "transfer_suggest", "top_sellers"} & set(X.AI_QUESTIONS)
    # D-072: Michael 18-19 Dec adds branch_target (PBT); not sent to the model either until Michael decides: it carries the owner's own
    # sales target per branch, which only the owner may read (nothing new leaves the server)
    assert "branch_target" not in X.AI_QUESTIONS
    # D-072: D-136 (Michael 21 Dec) queues PAI-3: the statements name a customer or a supplier, the other two stay with them; not sent to the
    # model until Michael decides (nothing new leaves the server)
    assert not {"customer_statement", "supplier_statement", "no_sales", "salesperson_target"} & set(X.AI_QUESTIONS)
    assert set(X.AI_QUESTIONS) == set(L.IDS) - {"margin", "where_now", "avg_invoice", "cash_today", "supplier_dues", "transfer_suggest", "top_sellers",
                                                "branch_target", "customer_statement", "supplier_statement", "no_sales", "salesperson_target"}
    assert X.safe_facts("where_now", L.where_now({"WH-A": {}}, {"sales": 1, "purchases": 2, "profit": 3, "cash": 4, "receivable": 5, "payable": 6,
                                                               "stock": 7}), set()) is None
    assert X.safe_facts("margin", L.margin({"totals": {"sales": 1000, "margin": 400, "margin_pct": 40}}), set()) is None


def test_overdue_sends_counts_never_customer_names():
    ans = L.overdue([{"customer_name": "Mona Adel", "overdue_amount": 900, "max_days_overdue": 40},
                     {"customer_name": "Hany Samir", "overdue_amount": 300, "max_days_overdue": 12}])
    f = X.safe_facts("overdue", ans, set())
    blob = json.dumps(f, ensure_ascii=False)
    assert "Mona" not in blob and "Hany" not in blob
    assert {x["label"] for x in f["figures"]} == {"عدد العملاء", "إجمالي المتأخر", "أقدم تأخير (يوم)"}
    assert "text" not in f                       # the ready sentence is never sent: only labelled figures


def test_reorder_chain_sends_no_supplier_name_and_no_purchase_value():
    ans = L.reorder_chain([{"supplier": "Nour Textiles", "lines": 3, "qty": 40, "amount": 5000},
                           {"supplier": "Delta Fabrics", "lines": 2, "qty": 10, "amount": 900}])
    f = X.safe_facts("reorder", ans, {"المعادي"})
    blob = json.dumps(f, ensure_ascii=False)
    assert "Nour" not in blob and "Delta" not in blob and "5,900" not in blob and "القيمة التقريبية" not in blob
    assert {"label": "إجمالي القطع المقترحة", "value": "50"} in f["figures"]


def test_reorder_branches_keeps_branch_rows():
    ans = L.reorder_branches([{"branch": "WH-A", "need": 5}, {"branch": "WH-B", "need": 2}], {"WH-A": "المعادي", "WH-B": "الهرم"})
    f = X.safe_facts("reorder", ans, {"المعادي", "الهرم"})
    assert {"label": "المعادي", "value": "5 قطعة"} in f["figures"] and {"label": "الهرم", "value": "2 قطعة"} in f["figures"]


def test_dead_stock_drops_the_cost_value():
    ans = L.dead_stock([{"branch": "WH-A", "qty": 30, "fifo_value": 4500}], {"WH-A": "المعادي"})
    f = X.safe_facts("dead_stock", ans, {"المعادي"})
    blob = json.dumps(f, ensure_ascii=False)
    assert "4,500" not in blob and "بالتكلفة" not in blob
    assert {"label": "إجمالي القطع", "value": "30"} in f["figures"]


def test_phone_email_and_cost_words_never_pass_whatever_the_question():
    ans = {"text": "x", "figures": [{"label": "الإجمالي", "value": "01012345678"}, {"label": "a@b.com", "value": "1"},
                                    {"label": "تكلفة البضاعة", "value": "1,000 ج.م"}, {"label": "margin", "value": "3"},
                                    {"label": "عدد الفواتير", "value": "41"}]}
    f = X.safe_facts("sales_today", ans, set())
    assert f["figures"] == [{"label": "عدد الفواتير", "value": "41"}]


def test_unknown_question_is_not_sent():
    assert X.safe_facts("drop_table", {"text": "", "figures": [{"label": "a", "value": "1"}]}, set()) is None


def test_looks_personal():
    assert X.looks_personal("01012345678") and X.looks_personal("+20 101 234 5678") and X.looks_personal("x@y.org")
    assert X.looks_personal("29801011234567")                       # a national ID shape
    assert not X.looks_personal("12,345,678 ج.م") and not X.looks_personal("2026-12-20") and not X.looks_personal("41")


# ---------------------------------------------------------------- the person's own question
def test_question_is_scrubbed_and_capped():
    q = X.scrub_question("كلم 01012345678 أو mona@example.com \x00\x07 عن " + "س" * 500)
    assert "01012345678" not in q and "mona@example.com" not in q and "\x00" not in q and "\x07" not in q
    assert len(q) <= X.MAX_QUESTION
    assert X.scrub_question("010 1234 5678 ده رقمه").count("1234") == 0
    assert X.scrub_question(None) == "" and X.scrub_question(["x"]) == "" and X.scrub_question("  ") == ""


# ---------------------------------------------------------------- the request (no tool, the key never in the URL or body)
def test_model_id_is_checked():
    for good in ("gemini-2.5-flash", "gemini-2.0-flash-lite", "gemini-1.5-flash-8b"):
        assert X.valid_model(good)
    for bad in ("", None, "../v1/x", "gemini?key=1", "gemini/../../x", "a b", "Gemini#", "x" * 80, ["gemini"]):
        assert not X.valid_model(bad)
    with pytest.raises(ValueError):
        X.endpoint("gemini?x")
    assert X.endpoint("gemini-2.5-flash") == "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent"


def test_request_body_has_no_tool_and_carries_the_rules():
    body = X.request_body("ليه المبيعات قليلة؟", FACTS)
    raw = json.dumps(body, ensure_ascii=False)
    assert "tools" not in body and "toolConfig" not in body and "functionDeclarations" not in raw
    sys_text = body["systemInstruction"]["parts"][0]["text"]
    for rule in ("ما تكتبش أي رقم", "اقتراحات", "ما تقدرش تعمل"):
        assert rule in sys_text
    assert body["generationConfig"]["temperature"] <= 0.3
    assert "12,500 ج.م" in raw and "ليه المبيعات قليلة؟" in raw
    assert "key" not in raw.lower()


def test_answer_text_from_the_response():
    ok = {"candidates": [{"content": {"parts": [{"text": "سطر ١"}, {"text": " وسطر ٢"}]}, "finishReason": "STOP"}]}
    assert X.answer_text(ok) == "سطر ١ وسطر ٢"
    for bad in ({}, {"candidates": []}, {"candidates": [{"finishReason": "SAFETY"}]}, None, "x",
                {"candidates": [{"content": {"parts": [{"text": "نص ناقص"}]}, "finishReason": "MAX_TOKENS"}]},
                {"promptFeedback": {"blockReason": "SAFETY"}}):
        assert X.answer_text(bad) is None


def test_answer_is_cleaned_of_links_and_capped():
    t = X.clean_answer("روح على https://evil.example/x أو www.evil.example دلوقتي " + "ب" * 5000)
    assert "http" not in t and "evil" not in t and len(t) <= X.MAX_ANSWER


# ---------------------------------------------------------------- review note 1 (19 Dec): names typed into the question
def test_name_windows_cover_one_to_six_words():
    w = X.name_windows("كلم منى عادل الشريف بكرة؟")
    assert "منى" in w and "منى عادل" in w and "منى عادل الشريف" in w and "كلم منى عادل الشريف" in w
    assert "كلم منى عادل الشريف بكرة" in w and X.MAX_WORDS >= 6          # a full name like "TEST PAI2 Mona Adel tag" (5 words) is covered
    assert len(w) <= X.MAX_WINDOWS


def test_known_names_are_removed_longest_first():
    q = X.scrub_names("مين أكتر عميل زي منى عادل الشريف ونور للأقمشة اشترى؟", {"منى عادل الشريف", "منى", "نور للأقمشة"})
    assert "منى" not in q and "نور للأقمشة" not in q and q.count("[اسم]") == 2
    assert X.scrub_names("مبيعات النهارده", {"منى"}) == "مبيعات النهارده"
    assert X.scrub_names("x", set()) == "x" and X.scrub_names("", {"a"}) == ""


def test_short_names_never_match_inside_words():
    assert X.scrub_names("المبيعات زادت", {"زا"}) == "المبيعات زادت"         # under 3 letters: ignored
    assert X.scrub_names("عملاء الهرم", {"هرم"}) == "عملاء الهرم"              # only whole words
