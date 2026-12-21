"""PAI-1 "اسأل باريس" stage 1: the Arabic answer templates (pure Python, no Frappe)."""
import importlib.util
import os

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(HERE, "..", "..", "apps", "paris_erp", "paris_erp")
spec = importlib.util.spec_from_file_location("ask_logic", os.path.join(APP, "ask_logic.py"))
L = importlib.util.module_from_spec(spec)
spec.loader.exec_module(L)

LABELS = {"WH-A": "فرع أ", "WH-B": "فرع ب"}


def _keys(ans):
    return set(ans) == {"text", "figures"} and all(set(f) == {"label", "value"} for f in ans["figures"])


def test_fixed_question_list():
    # D-072 reason (18 Dec 2026): Michael added a tenth question, the sales comparison (today / week / month / year against the one before);
    # the nine stay as they were, in the same order.
    assert L.IDS == ("sales_today", "reorder", "overdue", "branch_rank", "dead_stock", "cashflow", "anomalies", "approvals", "margin", "sales_compare",
                     "where_now",      # D-072: Michael 19 Dec adds "إحنا فين دلوقتي؟" (the overall picture)
                     "avg_invoice", "cash_today",      # D-072: Michael 18-19 Dec adds avg_invoice and cash_today
                     "supplier_dues", "transfer_suggest", "top_sellers",      # D-072: Michael 18-19 Dec adds supplier_dues, transfer_suggest, top_sellers
                     "branch_target",      # D-072: Michael 18-19 Dec adds branch_target (the owner's branch target against what was achieved)
                     # D-072: D-136 (Michael 21 Dec) queues PAI-3: customer and supplier statements, items with stock and no sale, salespeople vs target
                     "customer_statement", "supplier_statement", "no_sales", "salesperson_target")
    assert len(set(L.IDS)) == len(L.IDS)
    for q in L.QUESTIONS:
        assert q[1] and isinstance(q[2], bool)
        assert q[3] is None or (q[3].startswith("/") and "//" not in q[3] and ":" not in q[3])
    assert L.question("cashflow")["needs_branch"] is False
    with pytest.raises(ValueError):
        L.question("anything_else")
    with pytest.raises(ValueError):
        L.question("sales_today; drop")


def test_money_format():
    assert L.format_money(12450) == "12,450 ج.م"
    assert L.format_money(12450.5) == "12,450.50 ج.م"
    assert L.format_money(-1200) == "-1,200 ج.م"
    assert L.format_money(None) == "0 ج.م"
    assert L.format_money("x") == "0 ج.م"
    assert L.format_money(float("nan")) == "0 ج.م"
    assert L.format_count(1234.4) == "1,234"
    assert L.format_pct(12.345) == "12.3%"


def test_sales_today():
    reps = [{"branch": "WH-A", "sales": {"count": 3, "net_total": 1000}}, {"branch": "WH-B", "sales": {"count": 2, "net_total": 2500.5}}]
    a = L.sales_today(reps, LABELS)
    assert _keys(a)
    assert "3,500.50 ج.م" in a["text"] and "5" in a["text"]
    assert {"label": "فرع أ", "value": "1,000 ج.م"} in a["figures"]
    assert L.text_matches_figures(a)
    one = L.sales_today(reps[:1], LABELS)
    assert "فرع أ" in one["text"] and L.text_matches_figures(one)
    assert L.sales_today([], LABELS)["figures"] == []


def test_reorder():
    a = L.reorder_chain([{"supplier": "S1", "lines": 2, "qty": 10, "amount": 500}, {"supplier": "S2", "lines": 1, "qty": 4, "amount": 100},
                         {"supplier": "S3", "lines": 0, "qty": 0}])
    assert "3" in a["text"] and "14" in a["text"] and "600 ج.م" in a["text"] and L.text_matches_figures(a)
    no_cost = L.reorder_chain([{"supplier": "S1", "lines": 2, "qty": 10}])
    assert "ج.م" not in no_cost["text"] and all("ج.م" not in f["value"] for f in no_cost["figures"])
    b = L.reorder_branches([{"item_code": "I1", "branch": "WH-A", "need": 3}, {"item_code": "I2", "branch": "WH-A", "need": 0}], LABELS)
    assert "1" in b["text"] and "3" in b["text"] and L.text_matches_figures(b)
    assert L.reorder_branches([], LABELS)["figures"] == []


def test_overdue_lists_top_three_only():
    rows = [{"customer": f"C{i}", "customer_name": f"عميل {i}", "overdue_amount": 100 * i, "max_days_overdue": 10 + i} for i in range(1, 6)]
    a = L.overdue(rows)
    assert "5" in a["text"] and "1,500 ج.م" in a["text"] and "15" in a["text"]
    names = [f["label"] for f in a["figures"] if f["label"].startswith("عميل")]
    assert names == ["عميل 5", "عميل 4", "عميل 3"]
    assert L.text_matches_figures(a)


def test_branch_rank_chain_and_own():
    rows = [{"branch": "WH-B", "position": 2, "n": 2}, {"branch": "WH-A", "position": 1, "n": 2}]
    a = L.branch_rank(rows, LABELS, chain=True)
    assert a["text"].index("فرع أ") < a["text"].index("فرع ب") and L.text_matches_figures(a)
    own = L.branch_rank(rows[:1], LABELS, chain=False)
    assert "المركز 2 من 2" in own["text"] and "فرع أ" not in own["text"]


def test_dead_stock_cost_only_when_given():
    rows = [{"branch": "WH-A", "qty": 5}, {"branch": "WH-B", "qty": 7}]
    a = L.dead_stock(rows, LABELS)
    assert "12" in a["text"] and "ج.م" not in a["text"] and L.text_matches_figures(a)
    c = L.dead_stock([dict(r, fifo_value=10) for r in rows], LABELS)
    assert "20 ج.م" in c["text"]


def test_cashflow():
    a = L.cashflow([{"company": "TEST PARIS GROUP", "end_balance": 5000, "lowest": {"date": "2026-12-20", "balance": -300}, "below": True,
                     "first_below": "2026-12-19"}])
    assert "5,000 ج.م" in a["text"] and "-300 ج.م" in a["text"] and "2026-12-19" in a["text"]
    assert L.text_matches_figures(a)


def test_anomalies_never_name_the_actor():
    rows = [{"rule_label": "خصم كبير", "branch": "WH-A", "actor": "cashier@x.test", "evidence": "secret"},
            {"rule_label": "خصم كبير", "branch": "WH-A", "actor": "cashier@x.test"}, {"rule_label": "مرتجع", "branch": "WH-B", "actor": "m@x.test"}]
    a = L.anomalies(rows, LABELS)
    blob = a["text"] + str(a["figures"])
    assert "cashier@x.test" not in blob and "m@x.test" not in blob and "secret" not in blob
    assert "3" in a["text"] and "فرع أ" in a["text"] and L.text_matches_figures(a)


def test_approvals():
    a = L.approvals([{"label": "حركة نقدية", "amount": 100, "age_hours": 5}, {"label": "مرتجع", "age_hours": 30.4}])
    assert "2" in a["text"] and "30" in a["text"] and L.text_matches_figures(a)
    assert L.approvals([])["figures"] == []


def test_margin():
    rep = {"totals": {"sales": 10000, "margin": 2500, "margin_pct": 25}, "prev_totals": {"sales": 8000, "margin_pct": 20}, "flagged": [{}, {}]}
    a = L.margin(rep)
    assert "10,000 ج.م" in a["text"] and "25%" in a["text"] and "20%" in a["text"] and L.text_matches_figures(a)
    assert L.margin({"totals": {"sales": 0}})["figures"] == []


def test_no_cost_key_without_cost_input():
    """An answer for a viewer without cost data names no cost figure: the cost words never reach a label unless the feature gave them."""
    answers = [L.sales_today([{"branch": "WH-A", "sales": {"count": 1, "net_total": 5}}], LABELS), L.dead_stock([{"branch": "WH-A", "qty": 1}]),
               L.reorder_chain([{"supplier": "S", "lines": 1, "qty": 1}]), L.overdue([{"customer_name": "x", "overdue_amount": 1}])]
    for a in answers:
        assert "التكلفة" not in str(a) and "القيمة التقريبية" not in str(a)


def test_numbers_in():
    assert L.numbers_in("فيه 1,234 قطعة و 12.5% يوم 2026-12-20.") == ["1,234", "12.5", "2026", "12", "20"]
    assert L.text_matches_figures({"text": "عدد 7", "figures": [{"label": "x", "value": "8"}]}) is False


# ---------------------------------------------------------------- the tenth question (Michael, 18 Dec 2026): sales against the period before
import datetime as _dt  # noqa: E402


def _d(s):
    return _dt.date.fromisoformat(s)


def test_compare_periods_same_number_of_days_week_from_saturday():
    p = {x["key"]: x for x in L.compare_periods(_d("2026-12-18"))}        # a Friday
    # D-072 reason: Michael 19 Dec (queue PAI-1 item 16) adds today against the same weekday last week to this question
    assert [x["key"] for x in L.compare_periods(_d("2026-12-18"))] == ["day", "wday", "week", "month", "year"]
    assert p["wday"]["cur"] == (_d("2026-12-18"), _d("2026-12-18")) and p["wday"]["prev"] == (_d("2026-12-11"), _d("2026-12-11"))
    assert (p["day"]["cur"], p["day"]["prev"]) == ((_d("2026-12-18"), _d("2026-12-18")), (_d("2026-12-17"), _d("2026-12-17")))
    assert (p["week"]["cur"], p["week"]["prev"]) == ((_d("2026-12-12"), _d("2026-12-18")), (_d("2026-12-05"), _d("2026-12-11")))
    assert (p["month"]["cur"], p["month"]["prev"]) == ((_d("2026-12-01"), _d("2026-12-18")), (_d("2026-11-01"), _d("2026-11-18")))
    assert (p["year"]["cur"], p["year"]["prev"]) == ((_d("2026-01-01"), _d("2026-12-18")), (_d("2025-01-01"), _d("2025-12-18")))


def test_compare_periods_edges():
    sat = {x["key"]: x for x in L.compare_periods(_d("2026-12-19"))}       # a Saturday: the week is that one day
    assert sat["week"]["cur"] == (_d("2026-12-19"), _d("2026-12-19")) and sat["week"]["prev"] == (_d("2026-12-12"), _d("2026-12-12"))
    m = {x["key"]: x for x in L.compare_periods(_d("2026-03-31"))}
    assert m["month"]["prev"] == (_d("2026-02-01"), _d("2026-02-28"))        # February has no 29, 30, 31
    jan = {x["key"]: x for x in L.compare_periods(_d("2027-01-15"))}
    assert jan["month"]["prev"] == (_d("2026-12-01"), _d("2026-12-15"))
    leap = {x["key"]: x for x in L.compare_periods(_d("2028-02-29"))}
    assert leap["year"]["prev"] == (_d("2027-01-01"), _d("2027-02-28"))
    first = {x["key"]: x for x in L.compare_periods(_d("2027-01-01"))}
    assert first["day"]["prev"] == (_d("2026-12-31"), _d("2026-12-31"))


def test_change_text():
    assert L.change_text(120, 100) == "+20%"
    assert L.change_text(75, 100) == "-25%"
    assert L.change_text(100, 100) == "+0%"
    assert L.change_text(50, 0) == "جديد"
    assert L.change_text(0, 0) == "-"


def test_sales_compare_answer():
    totals = {"day": (1200, 1000), "week": (5000, 6000), "month": (20000, 0), "year": (90000, 80000.5)}
    per = {"WH-A": {"day": (700, 500), "week": (3000, 3000), "month": (12000, 0), "year": (50000, 40000)},
           "WH-B": {"day": (500, 500), "week": (2000, 3000), "month": (8000, 0), "year": (40000, 40000.5)}}
    a = L.sales_compare(totals, per, LABELS)
    assert _keys(a) and L.text_matches_figures(a)
    assert "1,200 ج.م" in a["text"] and "1,000 ج.م" in a["text"] and "+20%" in a["text"] and "-16.7%" in a["text"]
    assert {"label": "النهارده", "value": "1,200 ج.م"} in a["figures"]
    assert {"label": "امبارح", "value": "1,000 ج.م"} in a["figures"]
    rows = {f["label"]: f["value"] for f in a["figures"]}
    assert "فرع أ" in rows and "فرع ب" in rows and "+40%" in rows["فرع أ"]
    assert "جديد" in a["text"]                                  # the month before had no sales


def test_sales_compare_one_branch_has_no_branch_lines():
    a = L.sales_compare({"day": (0, 0), "week": (0, 0), "month": (0, 0), "year": (0, 0)}, {"WH-A": {}}, LABELS)
    assert _keys(a) and L.text_matches_figures(a)
    assert not [f for f in a["figures"] if f["label"] in ("فرع أ", "فرع ب")]


def test_sales_compare_same_weekday_last_week_and_unique_labels():
    totals = {"day": (1200, 1000), "wday": (1200, 1500), "week": (5000, 6000), "month": (20000, 18000), "year": (90000, 80000)}
    per = {"WH-A": {"day": (700, 500), "wday": (700, 700)}, "WH-B": {"day": (500, 500), "wday": (500, 800)}}
    a = L.sales_compare(totals, per, LABELS)
    assert _keys(a) and L.text_matches_figures(a)
    assert {"label": "نفس اليوم الأسبوع اللي فات", "value": "1,500 ج.م"} in a["figures"]
    assert "1,500 ج.م" in a["text"] and "-20%" in a["text"]
    labels = [f["label"] for f in a["figures"]]
    assert len(labels) == len(set(labels))
    assert "نفس اليوم" in {f["label"]: f["value"] for f in a["figures"]}["فرع ب"]


# ---------------------------------------------------------------- "إحنا فين دلوقتي؟" (Michael, 19 Dec): the overall picture, read only
def test_where_now_question_is_listed():
    assert "where_now" in L.IDS and L.question("where_now")["title"] == "إحنا فين دلوقتي؟"


def test_branch_status_rules():
    assert L.branch_status({"week": (100, 100), "shortages": 0, "dead": 0, "anomalies": 0, "approvals": 0, "overdue": 0})[0] == "good"
    assert L.branch_status({"week": (90, 100), "shortages": 0})[0] == "watch"          # a little down
    assert L.branch_status({"week": (100, 100), "shortages": 4})[0] == "watch"
    assert L.branch_status({"week": (79, 100)})[0] == "problem"                        # 20% or more down
    assert L.branch_status({"week": (100, 100), "anomalies": 3})[0] == "problem"
    assert L.branch_status({})[0] == "good"                                            # nothing known against it
    st, reasons = L.branch_status({"week": (80, 100), "shortages": 5, "anomalies": 1, "approvals": 2, "overdue": 4, "dead": 7})
    assert st == "problem" and "-20%" in reasons[0] and any("5" in r for r in reasons)


def test_where_now_owner_with_money():
    br = {"WH-A": {"week": (1200, 1000), "shortages": 0, "dead": 0, "anomalies": 0, "approvals": 0, "overdue": 0},
          "WH-B": {"week": (700, 1000), "shortages": 3, "anomalies": 0}}
    money = {"sales": 50000, "purchases": 30000, "profit": 8000, "cash": 12000, "receivable": 5000, "payable": 20000, "stock": 90000.5}
    a = L.where_now(br, money, LABELS)
    assert _keys(a) and L.text_matches_figures(a)
    figs = {f["label"]: f["value"] for f in a["figures"]}
    assert figs["فرع أ"] == "كويس" and figs["فرع ب"].startswith("فيه مشكلة")
    assert figs["المبيعات (الشهر ده)"] == "50,000 ج.م" and figs["البضاعة اللي عندنا (بالتكلفة)"] == "90,000.50 ج.م"
    assert "كسبانين" in a["text"] and "8,000 ج.م" in a["text"]
    assert "اللي علينا أكتر من اللي معانا" in a["text"]           # 20,000 owed > 12,000 cash


def test_where_now_loss_missing_figures_and_no_money_for_others():
    a = L.where_now({"WH-A": {}}, {"sales": 1000, "purchases": None, "profit": -300, "cash": None, "receivable": 0, "payable": 0, "stock": None}, LABELS)
    assert _keys(a) and L.text_matches_figures(a)
    figs = {f["label"]: f["value"] for f in a["figures"]}
    assert figs["المشتريات (الشهر ده)"] == "مش متاح" and figs["الفلوس اللي معانا (خزن وبنوك)"] == "مش متاح"
    assert "خسرانين" in a["text"] and "300 ج.م" in a["text"]
    b = L.where_now({"WH-A": {"week": (1, 1)}}, None, LABELS)
    assert _keys(b) and L.text_matches_figures(b)
    assert not [f for f in b["figures"] if "ج.م" in f["value"]]          # a branch manager: no money figure at all
    assert "صاحب الشغل" in b["text"]


def test_where_now_branch_count_is_its_own_figure():
    """CI 19 Dec: the count of branches in the sentence was in no figure (it matched another figure by chance on one site, not on another)."""
    br = {f"WH-{i}": ({"anomalies": 3} if i < 3 else {}) for i in range(7)}       # 4 good, 3 with a problem: no other figure holds a 7
    a = L.where_now(br, None, {})
    assert {"label": "عدد الفروع", "value": "7"} in a["figures"]
    blob = " ".join(f"{f['label']} {f['value']}" for f in a["figures"] if f["label"] != "عدد الفروع")
    assert "7" not in blob                       # without its own figure the 7 of the sentence would be unbacked
    assert L.text_matches_figures(a)


# ---------------------------------------------------------------- PAI-3 (D-072: Michael 18-19 Dec adds avg_invoice and cash_today)
def test_new_questions_listed():
    a, c = L.question("avg_invoice"), L.question("cash_today")
    assert a == {"id": "avg_invoice", "title": "متوسط الفاتورة والقطع في الفاتورة", "needs_branch": True, "link": "/app/paris-daily-report"}
    assert c == {"id": "cash_today", "title": "الخزنة والمصروفات النهارده", "needs_branch": True, "link": None}


def test_format_ratio():
    assert L.format_ratio(2.5) == "2.5"
    assert L.format_ratio(3) == "3"
    assert L.format_ratio(1.666) == "1.7"
    assert L.format_ratio(None) == "0" and L.format_ratio("x") == "0" and L.format_ratio(float("nan")) == "0"
    assert L.format_ratio(1234.25) == "1,234.2" or L.format_ratio(1234.25) == "1,234.3"
    assert "%" not in L.format_ratio(2.5)


def _rep(branch, count, total, sold):
    return {"branch": branch, "sales": {"count": count, "total": total, "average": round(total / count, 2) if count else 0.0, "net_total": total},
            "pieces": {"sold": sold, "per_invoice": round(sold / count, 2) if count else 0.0}}


def test_avg_invoice_chain_is_total_over_count_not_average_of_averages():
    reps = [_rep("WH-A", 3, 900, 9), _rep("WH-B", 1, 500, 1)]
    a = L.avg_invoice(reps, LABELS)
    assert _keys(a) and L.text_matches_figures(a)
    figs = {f["label"]: f["value"] for f in a["figures"]}
    assert figs["متوسط الفاتورة (كل الفروع)"] == "350 ج.م"            # 1,400 / 4, not (300 + 500) / 2
    assert figs["قطع في الفاتورة (كل الفروع)"] == "2.5"              # 10 / 4
    assert figs["عدد الفواتير"] == "4" and figs["عدد القطع"] == "10" and figs["عدد الفروع"] == "2"
    assert figs["فرع أ: متوسط الفاتورة"] == "300 ج.م" and figs["فرع أ: قطع في الفاتورة"] == "3"
    assert figs["فرع ب: متوسط الفاتورة"] == "500 ج.م" and figs["فرع ب: قطع في الفاتورة"] == "1"
    assert "350 ج.م" in a["text"] and "2.5" in a["text"]
    labels = [f["label"] for f in a["figures"]]
    assert len(labels) == len(set(labels))


def test_avg_invoice_one_branch_and_no_sales():
    one = L.avg_invoice([_rep("WH-A", 3, 1000, 7)], LABELS)
    assert _keys(one) and L.text_matches_figures(one)
    figs = {f["label"]: f["value"] for f in one["figures"]}
    assert figs["متوسط الفاتورة"] == "333.33 ج.م" and figs["قطع في الفاتورة"] == "2.3" and "فرع أ" in one["text"]
    assert not [f for f in one["figures"] if f["label"].startswith("فرع")]
    none = L.avg_invoice([_rep("WH-A", 0, 0, 0)], LABELS)
    assert _keys(none) and none["figures"] == [] and L.text_matches_figures(none)
    assert L.avg_invoice([], LABELS)["figures"] == []
    # a branch without a pieces block (an older report) counts no pieces, never fails
    old = L.avg_invoice([{"branch": "WH-A", "sales": {"count": 2, "total": 100}}], LABELS)
    assert {f["label"]: f["value"] for f in old["figures"]}["قطع في الفاتورة"] == "0" and L.text_matches_figures(old)


def test_avg_invoice_multi_branch_with_one_empty_branch():
    a = L.avg_invoice([_rep("WH-A", 2, 300, 4), _rep("WH-B", 0, 0, 0)], LABELS)
    assert _keys(a) and L.text_matches_figures(a)
    figs = {f["label"]: f["value"] for f in a["figures"]}
    assert figs["متوسط الفاتورة (كل الفروع)"] == "150 ج.م" and figs["فرع ب: متوسط الفاتورة"] == "0 ج.م"


def test_cash_today_owner_sees_cash_and_expenses():
    rows = [{"branch": "WH-A", "cash": 12500, "spent": 300, "spent_count": 2, "pending": 1},
            {"branch": "WH-B", "cash": -40.5, "spent": 0, "spent_count": 0, "pending": 0}]
    a = L.cash_today(rows, LABELS, cash_total=12459.5)
    assert _keys(a) and L.text_matches_figures(a)
    figs = {f["label"]: f["value"] for f in a["figures"]}
    assert figs["إجمالي الخزنة دلوقتي"] == "12,459.50 ج.م" and figs["إجمالي مصروفات النهارده"] == "300 ج.م"
    assert figs["فرع أ: الخزنة دلوقتي"] == "12,500 ج.م" and figs["فرع ب: الخزنة دلوقتي"] == "-40.50 ج.م"
    assert figs["عدد المصروفات"] == "2" and figs["مصروفات مستنية موافقة"] == "1" and figs["عدد الفروع"] == "2"
    assert "12,459.50 ج.م" in a["text"] and "300 ج.م" in a["text"]
    labels = [f["label"] for f in a["figures"]]
    assert len(labels) == len(set(labels))


def test_cash_today_chain_cash_total_is_the_given_one():
    """Two branches sharing one cash account: the reader gives the total of the distinct accounts (not the sum of the branch lines)."""
    rows = [{"branch": "WH-A", "cash": 1000, "spent": 0, "spent_count": 0, "pending": 0}, {"branch": "WH-B", "cash": 1000, "spent": 0, "spent_count": 0, "pending": 0}]
    a = L.cash_today(rows, LABELS, cash_total=1000)
    assert {f["label"]: f["value"] for f in a["figures"]}["إجمالي الخزنة دلوقتي"] == "1,000 ج.م" and L.text_matches_figures(a)
    b = L.cash_today(rows, LABELS)
    assert {f["label"]: f["value"] for f in b["figures"]}["إجمالي الخزنة دلوقتي"] == "2,000 ج.م"


def test_cash_today_without_cash_never_names_the_treasury_figure():
    rows = [{"branch": "WH-A", "spent": 250, "spent_count": 1, "pending": 2}]
    a = L.cash_today(rows, LABELS)
    assert _keys(a) and L.text_matches_figures(a)
    figs = {f["label"]: f["value"] for f in a["figures"]}
    assert not [k for k in figs if "الخزنة" in k]
    assert figs["مصروفات النهارده"] == "250 ج.م" and figs["مصروفات مستنية موافقة"] == "2"
    assert "250 ج.م" in a["text"] and "صاحب الشغل" in a["text"]
    # cash given for one row only (never happens): treated as not shown, nothing leaks
    mixed = L.cash_today([dict(rows[0], cash=None), {"branch": "WH-B", "spent": 0, "spent_count": 0, "pending": 0}], LABELS)
    assert not [f for f in mixed["figures"] if "الخزنة" in f["label"]] and L.text_matches_figures(mixed)


def test_cash_today_one_branch_owner_and_empty():
    a = L.cash_today([{"branch": "WH-A", "cash": 800, "spent": 0, "spent_count": 0, "pending": 0}], LABELS)
    assert _keys(a) and L.text_matches_figures(a) and "فرع أ" in a["text"] and "800 ج.م" in a["text"]
    figs = {f["label"]: f["value"] for f in a["figures"]}
    assert figs["الخزنة دلوقتي"] == "800 ج.م" and "مصروفات مستنية موافقة" in figs
    assert L.cash_today([], LABELS)["figures"] == []


# ---------------------------------------------------------------- PAI-4 (D-072: Michael 18-19 Dec adds supplier_dues, transfer_suggest, top_sellers)
def test_pai4_questions_listed():
    assert L.question("supplier_dues") == {"id": "supplier_dues", "title": "مستحقات الموردين الأسبوع ده", "needs_branch": False, "link": None}
    assert L.question("transfer_suggest") == {"id": "transfer_suggest", "title": "اقتراحات التحويل بين الفروع", "needs_branch": True, "link": None}
    assert L.question("top_sellers") == {"id": "top_sellers", "title": "الأكتر والأقل مبيعًا", "needs_branch": True, "link": None}
    # D-072: Michael 18-19 Dec adds branch_target after them (PBT), so the three are now the three before the last
    assert L.IDS[13:16] == ("supplier_dues", "transfer_suggest", "top_sellers")


def _figs(a):
    return {f["label"]: f["value"] for f in a["figures"]}


def test_supplier_dues_largest_first_top3_rest_counted():
    rows = [{"supplier": "Nile Tex", "overdue": 1000, "week": 500}, {"supplier": "Delta 2", "overdue": 0, "week": 4000},
            {"supplier": "Cairo Yarn", "overdue": 200, "week": 0}, {"supplier": "Alex Buttons", "overdue": 0, "week": 100},
            {"supplier": "Giza Zip", "overdue": 50, "week": 25}, {"supplier": "Paid Off", "overdue": 0, "week": 0}]
    a = L.supplier_dues(rows)
    assert _keys(a) and L.text_matches_figures(a)
    f = _figs(a)
    assert f["مستحق خلال أسبوع"] == "4,625 ج.م" and f["متأخر عن ميعاده"] == "1,250 ج.م" and f["إجمالي المستحق"] == "5,875 ج.م"
    assert f["عدد الموردين"] == "5"                     # a supplier with nothing due is not counted
    names = [x["label"] for x in a["figures"] if x["label"] in ("Nile Tex", "Delta 2", "Cairo Yarn", "Alex Buttons", "Giza Zip")]
    assert names == ["Delta 2", "Nile Tex", "Cairo Yarn"]            # largest first, three by name
    assert f["Delta 2"] == "4,000 ج.م" and f["Nile Tex"] == "1,500 ج.م (منها 1,000 ج.م متأخر)"
    assert f["موردين تانيين"] == "2"
    assert "Delta 2" in a["text"] and "Alex Buttons" not in a["text"] and "Giza Zip" not in a["text"]
    assert "4,625 ج.م" in a["text"] and "1,250 ج.م" in a["text"]
    labels = [x["label"] for x in a["figures"]]
    assert len(labels) == len(set(labels))


def test_supplier_dues_none_and_ties_and_bad_values():
    n = L.supplier_dues([])
    assert _keys(n) and n["figures"] == [] and L.text_matches_figures(n)
    z = L.supplier_dues([{"supplier": "X", "overdue": 0, "week": 0}, {"supplier": "Y", "overdue": None, "week": "bad"}])
    assert z["figures"] == [] and L.text_matches_figures(z)
    t = L.supplier_dues([{"supplier": "B", "week": 100}, {"supplier": "A", "week": 100}])
    assert [x["label"] for x in t["figures"] if x["label"] in ("A", "B")] == ["A", "B"]       # a tie: by name
    one = L.supplier_dues([{"supplier": "Only 1", "overdue": 0, "week": 300}])
    assert L.text_matches_figures(one) and "موردين تانيين" not in _figs(one) and _figs(one)["عدد الموردين"] == "1"


def test_supplier_dues_same_name_twice_is_one_supplier():
    a = L.supplier_dues([{"supplier": "S", "overdue": 10, "week": 0}, {"supplier": "S", "overdue": 0, "week": 5}])
    assert _figs(a)["عدد الموردين"] == "1" and _figs(a)["S"] == "15 ج.م (منها 10 ج.م متأخر)" and L.text_matches_figures(a)


def _ln(item, src, dst, qty, name=None):
    return {"item_code": item, "item_name": name or item, "from_branch": src, "to_branch": dst, "qty": qty}


def test_transfer_suggest_keeps_the_feature_order_top3_rest_counted():
    lines = [_ln("I-1", "WH-A", "WH-B", 4, "Shirt 7"), _ln("I-2", "WH-B", "WH-A", 10), _ln("I-3", "WH-A", "WH-B", 2), _ln("I-4", "WH-B", "WH-A", 1),
             _ln("I-5", "WH-A", "WH-B", 0)]
    a = L.transfer_suggest(lines, LABELS)
    assert _keys(a) and L.text_matches_figures(a)
    f = _figs(a)
    assert f["عدد الاقتراحات"] == "4" and f["إجمالي القطع"] == "17" and f["اقتراحات تانية"] == "1"      # a line of 0 pieces is no suggestion
    tops = [x for x in a["figures"] if ": من " in x["label"]]
    assert [x["label"] for x in tops] == ["Shirt 7: من فرع أ لـ فرع ب", "I-2: من فرع ب لـ فرع أ", "I-3: من فرع أ لـ فرع ب"]   # the feature's order
    assert [x["value"] for x in tops] == ["4 قطعة", "10 قطعة", "2 قطعة"]
    assert "Shirt 7" in a["text"] and "I-4" not in a["text"]
    assert not [x for x in a["figures"] if any(w in x["label"].lower() for w in L.COST_WORDS)]


def test_transfer_suggest_hides_a_branch_outside_the_viewer_scope():
    lines = [_ln("I-1", "WH-A", "WH-B", 3), _ln("I-2", "WH-C", "WH-A", 2)]
    a = L.transfer_suggest(lines, {"WH-A": "فرع أ", "WH-B": "فرع ب", "WH-C": "فرع ج"}, visible={"WH-A"})
    blob = a["text"] + " ".join(x["label"] + x["value"] for x in a["figures"])
    assert "فرع ب" not in blob and "فرع ج" not in blob and "WH-B" not in blob and "WH-C" not in blob
    assert "I-1: من فرع أ لـ فرع تاني" in _figs(a) and "I-2: من فرع تاني لـ فرع أ" in _figs(a) and L.text_matches_figures(a)
    # two lines that read the same once hidden keep distinct labels
    b = L.transfer_suggest([_ln("I-1", "WH-A", "WH-B", 3), _ln("I-1", "WH-A", "WH-C", 2)], LABELS, visible={"WH-A"})
    labels = [x["label"] for x in b["figures"]]
    assert len(labels) == len(set(labels)) and L.text_matches_figures(b)
    full = L.transfer_suggest(lines, {"WH-A": "فرع أ", "WH-B": "فرع ب", "WH-C": "فرع ج"})
    assert "فرع ج" in full["text"]


def test_transfer_suggest_none():
    a = L.transfer_suggest([], LABELS)
    assert _keys(a) and a["figures"] == [] and L.text_matches_figures(a) and a["text"]


def _it(code, qty, size=None, colour=None, name=None):
    return {"item_code": code, "item_name": name or code, "qty": qty, "size": size, "colour": colour}


def test_top_sellers_best_and_slowest_with_size_and_colour():
    rows = [_it("M01-BLK-S", 9, "S", "BLK", "Shirt"), _it("M01-RED-M", 2, "M", "RED", "Shirt"), _it("CAP", 5), _it("M02-BLU-L", 9, "L", "BLU", "Pant"),
            _it("SOCK", 1, None, "WHT"), _it("BELT", 3, "90", None), _it("TIE", 0)]
    a = L.top_sellers(rows, ["WH-A"], LABELS)
    assert _keys(a) and L.text_matches_figures(a)
    f = _figs(a)
    assert f["عدد الأصناف اللي اتباعت"] == "6" and f["إجمالي القطع"] == "29" and f["الفرع"] == "فرع أ"
    best = [x for x in a["figures"] if x["label"].startswith("الأكتر مبيعًا: ")]
    slow = [x for x in a["figures"] if x["label"].startswith("الأقل مبيعًا: ")]
    assert [x["label"] for x in best] == ["الأكتر مبيعًا: Shirt (مقاس S، لون BLK)", "الأكتر مبيعًا: Pant (مقاس L، لون BLU)", "الأكتر مبيعًا: CAP"]
    assert [x["value"] for x in best] == ["9 قطعة", "9 قطعة", "5 قطعة"]
    assert [x["label"] for x in slow] == ["الأقل مبيعًا: SOCK (لون WHT)", "الأقل مبيعًا: Shirt (مقاس M، لون RED)", "الأقل مبيعًا: BELT (مقاس 90)"]
    assert "مقاس S، لون BLK" in a["text"] and "فرع أ" in a["text"]
    assert not [x for x in a["figures"] if any(w in x["label"].lower() for w in L.COST_WORDS)]


def test_top_sellers_few_items_never_repeat_and_no_size_marker():
    a = L.top_sellers([_it("A1", 3), _it("B2", 1, "(no size)", "(no colour)"), _it("C3", 2)], ["WH-A", "WH-B"], LABELS)
    f = _figs(a)
    assert L.text_matches_figures(a) and f["عدد الفروع"] == "2"
    best = [x["label"] for x in a["figures"] if x["label"].startswith("الأكتر")]
    slow = [x["label"] for x in a["figures"] if x["label"].startswith("الأقل")]
    assert len(best) == 3 and slow == [] and "(no size)" not in a["text"] and "no colour" not in a["text"]
    b = L.top_sellers([_it("A1", 3), _it("B2", 1), _it("C3", 2), _it("D4", 7), _it("E5", 4)], ["WH-A"], LABELS)
    slow = [x["label"] for x in b["figures"] if x["label"].startswith("الأقل")]
    assert slow == ["الأقل مبيعًا: B2", "الأقل مبيعًا: C3"]            # only what is not already among the best
    none = L.top_sellers([], ["WH-A"], LABELS)
    assert _keys(none) and none["figures"] == [] and L.text_matches_figures(none)
    nob = L.top_sellers([], [], LABELS)
    assert nob["figures"] == [] and nob["text"]


def test_top_sellers_same_description_twice_stays_distinct():
    a = L.top_sellers([_it("X-1", 5, "S", None, "Dress"), _it("X-2", 4, "S", None, "Dress")], ["WH-A"], LABELS)
    labels = [x["label"] for x in a["figures"]]
    assert len(labels) == len(set(labels)) and L.text_matches_figures(a)


# ---------------------------------------------------------------- PBT (D-072: Michael 18-19 Dec adds branch_target: the owner's branch target)
import datetime  # noqa: E402

TODAY = datetime.date(2026, 12, 19)


def _t(branch="WH-A", occasion="عيد", start="2026-12-10", end="2027-01-06", target=100000, got=45000, tp=0, pieces=None):
    return {"branch": branch, "occasion": occasion, "from_date": datetime.date.fromisoformat(start), "to_date": datetime.date.fromisoformat(end),
            "target_value": target, "achieved": got, "target_pieces": tp, "pieces": pieces}


def test_branch_target_question_listed():
    assert L.question("branch_target") == {"id": "branch_target", "title": "هدف الفرع قصاد المحقق", "needs_branch": True,
                                           "link": "/app/paris-branch-target"}
    # D-072: D-136 (Michael 21 Dec) queues PAI-3 after it: branch_target keeps its place (the 17th), the four new questions follow
    assert L.IDS[16] == "branch_target" and L.IDS.index("branch_target") == 16


def test_branch_target_running_percent_remaining_days_and_per_day():
    a = L.branch_target([_t()], ["WH-A"], LABELS, TODAY)
    assert _keys(a) and L.text_matches_figures(a)
    f = _figs(a)
    h = "فرع أ، عيد"
    assert f[f"{h}: الفترة"] == "2026-12-10 لـ 2027-01-06" and f[f"{h}: الهدف"] == "100,000 ج.م" and f[f"{h}: المحقق"] == "45,000 ج.م"
    assert f[f"{h}: نسبة التحقيق"] == "45%" and f[f"{h}: الباقي"] == "55,000 ج.م"
    assert f[f"{h}: الأيام الباقية"] == "19"                   # 19 Dec to 6 Jan, today counted
    assert f[f"{h}: المطلوب في اليوم"] == "2,894.74 ج.م"        # 55,000 / 19
    assert "فاضل 55,000 ج.م في 19 يوم" in a["text"] and "45%" in a["text"]
    assert not [x for x in a["figures"] if "قطع" in x["label"]]           # no pieces target: no pieces figure
    assert not [x for x in a["figures"] if any(w in x["label"].lower() for w in L.COST_WORDS)]


def test_branch_target_reached_and_last_day():
    a = L.branch_target([_t(got=120000)], ["WH-A"], LABELS, TODAY)
    f = _figs(a)
    assert f["فرع أ، عيد: نسبة التحقيق"] == "120%" and "فرع أ، عيد: الباقي" not in f and "فرع أ، عيد: المطلوب في اليوم" not in f
    assert "الهدف اتحقق" in a["text"] and L.text_matches_figures(a)
    last = L.branch_target([_t(end="2026-12-19")], ["WH-A"], LABELS, TODAY)
    assert _figs(last)["فرع أ، عيد: الأيام الباقية"] == "1" and _figs(last)["فرع أ، عيد: المطلوب في اليوم"] == "55,000 ج.م"


def test_branch_target_ended_shows_what_was_missing_no_days():
    a = L.branch_target([_t(start="2026-11-20", end="2026-12-16", got=80000)], ["WH-A"], LABELS, TODAY)
    f = _figs(a)
    assert f["فرع أ، عيد: الباقي"] == "20,000 ج.م" and "فرع أ، عيد: الأيام الباقية" not in f and "فرع أ، عيد: المطلوب في اليوم" not in f
    assert "خلصت" in a["text"] and L.text_matches_figures(a)


def test_branch_target_pieces_when_set():
    a = L.branch_target([_t(tp=500, pieces=200)], ["WH-A"], LABELS, TODAY)
    f = _figs(a)
    assert f["فرع أ، عيد: هدف القطع"] == "500" and f["فرع أ، عيد: القطع المتباعة"] == "200" and f["فرع أ، عيد: نسبة القطع"] == "40%"
    assert f["فرع أ، عيد: القطع الباقية"] == "300" and f["فرع أ، عيد: القطع المطلوبة في اليوم"] == "15.8"        # 300 / 19
    assert L.text_matches_figures(a)
    done = L.branch_target([_t(tp=500, pieces=650)], ["WH-A"], LABELS, TODAY)
    assert "فرع أ، عيد: القطع الباقية" not in _figs(done) and L.text_matches_figures(done)


def test_branch_target_none_names_no_figure():
    one = L.branch_target([], ["WH-A"], {"WH-A": "فرع 7"}, TODAY)
    assert _keys(one) and one["figures"] == [] and not L.numbers_in(one["text"]) and one["text"]
    many = L.branch_target([], ["WH-A", "WH-B"], LABELS, TODAY)
    assert many["figures"] == [] and not L.numbers_in(many["text"]) and many["text"] != one["text"]


def test_branch_target_branches_without_a_target_are_counted_never_named():
    a = L.branch_target([_t()], ["WH-A", "WH-B", "WH-C"], {"WH-A": "فرع أ", "WH-B": "فرع ب", "WH-C": "فرع ج"}, TODAY)
    assert _figs(a)["فروع من غير هدف"] == "2" and "فرع ب" not in a["text"] and "فرع ج" not in a["text"] and L.text_matches_figures(a)


def test_branch_target_digits_in_names_and_two_targets_of_one_branch():
    labels = {"WH-A": "فرع 12 مول 3"}
    a = L.branch_target([_t(occasion="عيد 2027"), _t(occasion="عيد 2027", start="2026-11-01", end="2026-12-14", got=10)], ["WH-A"], labels, TODAY)
    labels_seen = [x["label"] for x in a["figures"]]
    assert len(labels_seen) == len(set(labels_seen)) and L.text_matches_figures(a)
    assert a["text"].index("2026-11-01") < a["text"].index("2026-12-10")          # by start


def test_branch_target_bad_values_do_not_break():
    a = L.branch_target([_t(target=0, got=None), _t(branch="WH-B", target="x", got="y", tp="z")], ["WH-A", "WH-B"], LABELS, TODAY)
    assert _keys(a) and L.text_matches_figures(a)
