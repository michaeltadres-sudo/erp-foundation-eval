"""F20 morning owner summary: the pure part (paris_erp/morning_summary_logic.py, no Frappe).
Run: python3 -m pytest -q tests/paris/test_morning_summary_logic.py
Each check has a case that makes it refuse or fire and a case that passes (lesson of the F9 / F11 reviews)."""
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"))
from paris_erp import morning_summary_logic as L  # noqa: E402

DAY = "2026-12-12"
ALL = {
    "sales": {"total": 12000, "last_week": 10000, "branches": [{"branch": "Store A - TPG", "abbr": "TPG", "total": 7000, "last_week": 5000},
                                                              {"branch": "Store B - TPG", "abbr": "TPG", "total": 5000, "last_week": 5000}]},
    "cash_diff": {"closings": 3, "diff_count": 1, "short": 7, "over": 0},
    "anomalies": {"count": 3, "top": [("خصم مرتفع", 2), ("مرتجع سريع", 1)]},
    "overdue": {"total": 45000, "customers": 12},
    "cheques": {"in_count": 2, "in_total": 30000, "out_count": 1, "out_total": 5000},
    "dead_stock": {"items": 120, "value": 50000, "complete": True},
    "stocktake": {"count": 2, "short": 1200, "over": 300},
    "expenses": {"count": 4, "total": 2500},
}


def raw(**kw):
    d = {f: None for f in L.settings_fields()}
    d.update(kw)
    return d


# ---------------------------------------------------------------- settings
def test_defaults_pick_five_and_eight_oclock():
    s = L.norm_settings(raw())
    assert s == {"on": True, "hour": 8, "minute": 0, "picks": ["sales", "cash_diff", "overdue", "cheques", "expenses"]}
    assert len(s["picks"]) == L.MAX_PICKS


def test_settings_fields_are_the_metric_ticks_and_the_time():
    f = L.settings_fields()
    assert f[:3] == (L.ON_FIELD, L.HOUR_FIELD, L.MINUTE_FIELD) and len(f) == 3 + len(L.METRICS) and len(set(f)) == len(f)
    assert set(L.defaults()) == set(f)


def test_owner_picks_his_own_numbers():
    picks = {m[1]: 0 for m in L.METRICS}
    picks.update({"morning_summary_dead_stock": 1, "morning_summary_stocktake": 1})
    s = L.norm_settings(raw(**picks, morning_summary_hour=6, morning_summary_minute=45))
    assert s["picks"] == ["dead_stock", "stocktake"] and (s["hour"], s["minute"]) == (6, 45)


def test_six_picks_refused_five_accepted():
    six = {m[1]: 1 for m in L.METRICS[:6]}
    with pytest.raises(ValueError):
        L.norm_settings(raw(**six))
    five = dict(six, **{L.METRICS[5][1]: 0})
    five.update({m[1]: 0 for m in L.METRICS[6:]})
    assert len(L.norm_settings(raw(**five))["picks"]) == 5


def test_on_with_nothing_ticked_refused_off_accepted():
    none = {m[1]: 0 for m in L.METRICS}
    with pytest.raises(ValueError):
        L.norm_settings(raw(**none, morning_summary_on=1))
    assert L.norm_settings(raw(**none, morning_summary_on=0))["on"] is False


@pytest.mark.parametrize("hour,minute", [(24, 0), (-1, 0), (8, 60), (8, -5), ("x", 0), (7.5, 0)])
def test_bad_time_refused(hour, minute):
    with pytest.raises(ValueError):
        L.norm_settings(raw(morning_summary_hour=hour, morning_summary_minute=minute))


def test_good_time_edges():
    assert L.norm_settings(raw(morning_summary_hour=0, morning_summary_minute=0))["hour"] == 0
    assert L.norm_settings(raw(morning_summary_hour="23", morning_summary_minute="59"))["minute"] == 59


def test_is_due_from_the_owners_time_on():
    assert not L.is_due(7, 59, 8, 0)
    assert L.is_due(8, 0, 8, 0) and L.is_due(8, 1, 8, 0) and L.is_due(23, 0, 8, 0)


# ---------------------------------------------------------------- the message
def test_full_message_at_most_ten_lines_with_every_line():
    picks = ["sales", "cash_diff", "anomalies", "overdue", "expenses"]
    text, used, skipped = L.build_message(DAY, picks, ALL)
    lines = text.split("\n")
    assert len(lines) <= L.MAX_LINES and used == picks and skipped == []
    assert lines[0] == f"PARIS - ملخص صباح {DAY}"
    assert "12,000" in text and "10,000" in text and "+20%" in text
    assert "Store A 7,000 (+40%)" in text and "Store B 5,000 (0%)" in text
    assert "عجز 7" in text and "45,000 ج على 12 عميل" in text and "4 بـ 2,500" in text and "خصم مرتفع 2" in text


@pytest.mark.parametrize("mid", L.METRIC_IDS)
def test_every_metric_has_a_line_and_an_empty_line(mid):
    text, used, _ = L.build_message(DAY, [mid], ALL)
    assert used == [mid] and len(text.split("\n")) >= 2
    empty = {"sales": {"total": 0, "last_week": 0, "branches": []}, "cash_diff": {"closings": 0, "diff_count": 0},
             "anomalies": {"count": 0}, "overdue": {"customers": 0, "total": 0}, "cheques": {}, "dead_stock": {"items": 0},
             "stocktake": {"count": 0}, "expenses": {"count": 0}}[mid]
    t2, used2, _ = L.build_message(DAY, [mid], {mid: empty})
    assert used2 == [mid] and t2 != text


def test_missing_feature_is_skipped_cleanly():
    text, used, skipped = L.build_message(DAY, ["sales", "overdue", "cheques"], {"sales": ALL["sales"], "overdue": None})
    assert used == ["sales"] and skipped == ["overdue", "cheques"]
    assert "مديونيات" not in text and "شيكات" not in text and "المبيعات" in text


def test_nothing_available_says_so():
    text, used, skipped = L.build_message(DAY, ["overdue"], {})
    assert used == [] and skipped == ["overdue"] and "لا توجد أرقام متاحة" in text


def test_no_sales_last_week_no_division_by_zero():
    text, _, _ = L.build_message(DAY, ["sales"], {"sales": {"total": 500, "last_week": 0, "branches": [{"branch": "X", "total": 500, "last_week": 0}]}})
    assert "لا مبيعات الأسبوع الماضي" in text and "%" not in text
    assert L.pct(500, 0) is None and L.pct(50, 100) == -50 and L.pct(150, 100) == 50


def test_many_branches_are_counted_not_listed():
    br = [{"branch": f"B{i}", "total": 100 * i, "last_week": 100} for i in range(1, 9)]
    text, _, _ = L.build_message(DAY, ["sales"], {"sales": {"total": 3600, "last_week": 800, "branches": br}})
    assert "B8" in text and "B6" in text and "B5" not in text and "و5 فروع أخرى" in text and len(text.split("\n")) == 3


def test_dead_stock_value_missing_or_partial():
    assert "غير متاحة" in L.build_message(DAY, ["dead_stock"], {"dead_stock": {"items": 3, "value": None}})[0]
    assert "تقريبية" in L.build_message(DAY, ["dead_stock"], {"dead_stock": {"items": 3, "value": 10, "complete": False}})[0]
    assert "تقريبية" not in L.build_message(DAY, ["dead_stock"], {"dead_stock": {"items": 3, "value": 10, "complete": True}})[0]


def test_cash_handover_difference_shown_with_drawers():
    t = L.build_message(DAY, ["cash_diff"], {"cash_diff": {"closings": 2, "diff_count": 0, "handover_count": 1, "handover_diff": -50}})[0]
    assert "الأدراج مضبوطة" in t and "فرق تسليم نقدية -50 (1)" in t


def test_worst_case_message_fits_ten_lines():
    picks = list(L.METRIC_IDS[:5])
    big = dict(ALL, sales=dict(ALL["sales"], branches=[{"branch": f"Branch {i}", "total": i, "last_week": 1} for i in range(40)]))
    assert len(L.build_message(DAY, picks, big)[0].split("\n")) <= L.MAX_LINES


def test_too_many_lines_refused():
    with pytest.raises(ValueError):
        L.build_message(DAY, ["sales"] * 6, ALL)


# ---------------------------------------------------------------- no personal data
def test_phone_number_refused():
    with pytest.raises(ValueError):
        L.assert_no_personal("call 01012345678")
    with pytest.raises(ValueError):
        L.build_message(DAY, ["sales"], {"sales": {"total": 1, "last_week": 1, "branches": [{"branch": "01012345678", "total": 1, "last_week": 1}]}})


def test_email_refused():
    with pytest.raises(ValueError):
        L.assert_no_personal("x a.b@example.com y")


def test_known_names_refused_and_unrelated_text_passes():
    with pytest.raises(ValueError):
        L.build_message(DAY, ["anomalies"], {"anomalies": {"count": 1, "top": [("Mona Customer", 1)]}}, names=["mona customer"])
    assert L.build_message(DAY, ["anomalies"], ALL, names=["Mona Customer"])[0]


def test_big_amounts_are_grouped_so_they_never_look_like_a_phone():
    assert L.money(12345678.4) == "12,345,678"
    text = L.build_message(DAY, ["overdue"], {"overdue": {"total": 12345678, "customers": 3}})[0]
    assert "12,345,678" in text and L.assert_no_personal(text)


def test_short_branch():
    assert L.short_branch("Main Store - TPG", "TPG") == "Main Store"
    assert L.short_branch("Main  Store\n- X") == "Main Store"
    assert len(L.short_branch("A" * 60)) == 24 and L.short_branch("") == "?"
