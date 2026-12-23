"""TEAM-1 T4 (D-139, design 2.9, 2.12 L5 to L8, S6, S10 to S12, S18, S19): the morning message and the urgent notices, queued only. Pure rules."""
import datetime as dt
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp" / "paris_erp"
sys.path.insert(0, str(ROOT.parent))
from paris_erp import team_logic as L  # noqa: E402

S = {"team_urgent_on": 1, "team_urgent_cap": 5, "team_quiet_start": 0, "team_quiet_end": 8, "team_text_level": 1}


def card(cid="FI1", sev="High", amount=0, manager=None, headline="عجز 250 في درج فرع أ", name=None, is_cost=0, figures=(), age=0):
    return {"name": name or f"{cid}-{sev}-{amount}-{headline}", "check_id": cid, "severity": sev, "amount": amount, "age": age,
            "manager": manager or L.CHECKS[cid]["manager"], "headline": headline, "is_cost": is_cost, "figures": list(figures)}


# ---------------------------------------------------------------- L6: quiet hours and the urgent cap
def at(h, m=0):
    return dt.datetime(2026, 12, 23, h, m)


@pytest.mark.parametrize("now,quiet", [(at(23, 59), False), (at(0, 0), True), (at(7, 59), True), (at(8, 0), False), (at(14), False)])
def test_quiet_hours_edges(now, quiet):
    assert L.in_quiet(S, now) is quiet


def test_quiet_hours_across_midnight_and_none():
    s = dict(S, team_quiet_start=22, team_quiet_end=7)
    assert L.in_quiet(s, at(22)) and L.in_quiet(s, at(3)) and not L.in_quiet(s, at(7)) and not L.in_quiet(s, at(21, 59))
    assert not any(L.in_quiet(dict(S, team_quiet_start=5, team_quiet_end=5), at(h)) for h in range(24))


# the full table of the design: {ST1, Critical, High, Medium} x {quiet, day} x {cap free, cap used}
TABLE = {
    ("ST1", "quiet", "free"): "held", ("ST1", "quiet", "used"): "held", ("ST1", "day", "free"): "send", ("ST1", "day", "used"): "send",
    ("Critical", "quiet", "free"): "send", ("Critical", "quiet", "used"): "send", ("Critical", "day", "free"): "send",
    ("Critical", "day", "used"): "send",
    ("High", "quiet", "free"): "held", ("High", "quiet", "used"): "held", ("High", "day", "free"): "send", ("High", "day", "used"): "merged",
    ("Medium", "quiet", "free"): "none", ("Medium", "quiet", "used"): "none", ("Medium", "day", "free"): "none", ("Medium", "day", "used"): "none",
}


@pytest.mark.parametrize("key", sorted(TABLE))
def test_urgent_table(key):
    who, when, cap = key
    c = card("ST1", "Medium") if who == "ST1" else card("FI1", who)
    now = at(3) if when == "quiet" else at(15)
    assert L.urgent_decision(c, S, now, 5 if cap == "used" else 2) == TABLE[key]


def test_the_sixth_urgent_is_merged_and_st1_and_critical_stay_outside_the_cap():
    assert L.urgent_decision(card("FI1", "High"), S, at(15), 4) == "send"
    assert L.urgent_decision(card("FI1", "High"), S, at(15), 5) == "merged"
    assert L.counts_in_cap(card("FI1", "High")) and L.counts_in_cap(card("FI1", "Critical"))
    assert not L.counts_in_cap(card("ST1", "High"))


def test_urgent_off_holds_everything_for_the_morning():
    # review (23 Dec): with urgent off the sweep does not run at all, so Critical waits for the morning message too (written in this piece)
    s = dict(S, team_urgent_on=0)
    assert L.urgent_decision(card("FI1", "High"), s, at(15), 0) == "held"
    assert L.urgent_decision(card("ST1", "High"), s, at(15), 0) == "held"
    assert L.urgent_decision(card("FI1", "Critical"), s, at(15), 0) == "held"


# ---------------------------------------------------------------- L5: ranking for the message
def test_ranking_two_per_manager_and_critical_st1_never_pushed_out():
    cs = [card("FI1", "High", 900, headline="a"), card("FI2", "High", 800, headline="b"), card("FI3", "High", 700, headline="c"),
          card("ST2", "Medium", 50, headline="d")]
    shown, rest = L.pick_for_message(cs, 3)
    assert [c["headline"] for c in shown] == ["a", "b", "d"] and rest == 1
    cs = [card("FI1", "Critical", 1, headline="x"), card("FI2", "Critical", 1, headline="y"), card("FI3", "Critical", 1, headline="z"),
          card("ST1", "High", 1, headline="s")]
    shown, rest = L.pick_for_message(cs, 3)
    assert {c["headline"] for c in shown} == {"x", "y", "z", "s"} and rest == 0       # Critical and ST1 are never pushed out, even past 3


def test_ranking_ties_are_stable():
    cs = [card("FI1", "High", 10, headline=h) for h in ("b", "a")]
    assert [c["headline"] for c in L.pick_for_message(cs, 3)[0]] == [c["headline"] for c in L.pick_for_message(list(reversed(cs)), 3)[0]]


# ---------------------------------------------------------------- L7: the message
F20 = "PARIS - ملخص صباح 2026-12-23\n• المبيعات أمس: 41,300 ج (الأسبوع الماضي 38,900، +6%)"


def results(*outcomes):
    return [{"check_id": c, "outcome": o, "complete": o in ("ok", "cards")} for c, o in outcomes]


def test_message_with_no_card_says_all_is_well_only_when_everything_ran():
    m = L.morning_text(F20, [], results(("FI1", "ok"), ("ST1", "ok")), level=1)
    assert L.ALL_CLEAR_AR in m["text"] and m["shown"] == [] and m["rest"] == 0
    for bad in ("failed", "incomplete", "not_installed"):
        m = L.morning_text(F20, [], results(("FI1", "ok"), ("ST1", bad)), level=1)
        assert L.ALL_CLEAR_AR not in m["text"] and "ما قدرتش أراجع" in m["text"], bad


def test_message_with_one_three_and_sixty_cards():
    one = L.morning_text(F20, [card("FI1", "High")], results(("FI1", "cards")), level=1)
    assert "محتاجينك في 1" in one["text"] and "1. عاجل، الحسابات: عجز 250 في درج فرع أ" in one["text"] and one["rest"] == 0
    three = [card("FI1", "High", 3, headline="a"), card("ST2", "Medium", 2, headline="b"), card("PU1", "Medium", 1, headline="c")]
    m = L.morning_text(F20, three, results(("FI1", "cards")), level=1)
    assert "محتاجينك في 3" in m["text"] and m["rest"] == 0 and "أقل أهمية" not in m["text"]
    sixty = [card("SA1" if i % 2 else "ST2", "Medium", i, headline=f"حاجة رقم {i} " + "ط" * 80) for i in range(60)]
    m = L.morning_text(F20, sixty, results(("ST2", "cards")), level=1)
    assert len(m["text"]) < 1000 and len(m["shown"]) + m["rest"] == 60
    assert f"وفي {m['rest']} حاجات أقل أهمية على الشاشة" in m["text"]


def test_long_lines_drop_cards_from_the_end_and_correct_the_count():
    cs = [card("FI1", "High", 9, headline="أ" * 110), card("ST2", "High", 8, headline="ب" * 110), card("PU1", "High", 7, headline="ج" * 110)]
    long20 = F20 + "\n" + "\n".join("• " + "د" * 95 for _ in range(6))
    m = L.morning_text(long20, cs, results(("FI1", "cards")), level=1)
    assert len(m["text"]) < 1000 and len(m["shown"]) + m["rest"] == 3 and m["rest"] >= 1
    assert all(line in long20.split("\n") or not line.startswith("• ") for line in m["text"].split("\n"))     # no F20 line is cut


def test_incomplete_checks_are_named_in_the_message():
    m = L.morning_text(F20, [], results(("FI1", "ok"), ("SA1", "failed"), ("FI5", "incomplete")), level=1)
    assert L.CHECKS["SA1"]["label"] in m["text"] and L.CHECKS["FI5"]["label"] in m["text"]


# ---------------------------------------------------------------- L8, S10: forbidden content, notice-only fallback
@pytest.mark.parametrize("bad", ["01012345678", "٠١٠١٢٣٤٥٦٧٨", "010 1234 5678", "+20-10-1234-5678", "x@y.com", "شركة الأمل للتجارة",
                                 "(02) 2345-6789", "010.1234.5678", "٠١٠/١٢٣٤/٥٦٧٨", "+20 (10) 1234 5678", "23456789"])
def test_forbidden_content_anywhere_sends_the_notice_only_text(bad):
    names = ["شركة الأمل للتجارة"]
    m = L.morning_text(F20, [card("FI1", "High", headline=f"رسالة {bad}")], results(("FI1", "cards")), level=1, names=names)
    assert m["notice_only"] and m["reason"] == "FI1" and bad not in m["text"] and m["text"] == L.notice_text("morning", "cards")
    m = L.morning_text(F20 + f"\n• {bad}", [], results(("FI1", "ok")), level=2, names=names)
    assert m["notice_only"] and m["reason"] == "f20"


def test_amounts_and_dates_are_not_taken_for_phones():
    assert L.forbidden("المبيعات 1,234,567 ج يوم 2026-12-23 الساعة 10:30") is None
    assert L.forbidden("عجز 250 و 3 قطع") is None


def test_f20_that_refused_its_own_text_falls_back_to_the_notice():
    m = L.morning_text(None, [card("FI1", "High")], results(("FI1", "cards")), level=1, f20_failed=True)
    assert "محتاجينك في 1" in m["text"] and not m["notice_only"]          # F20 missing: the team part alone
    m = L.morning_text(None, [], results(("FI1", "ok")), level=1, f20_refused=True)
    assert m["notice_only"] and m["reason"] == "f20"


# ---------------------------------------------------------------- S11: cost at level (a)
def test_level_a_strips_the_f20_value_lines_and_cost_figures():
    f20 = F20 + "\n• بضاعة راكدة: 12 صنف بقيمة 45,000 ج\n• جرد ينتظر قرارك: 2 (عجز 1,200 | زيادة 300)"
    a = L.morning_text(f20, [card("FI7", "Medium", is_cost=1, headline="هامش صنف نزل"),
                             card("PU1", "Medium", figures=[{"label": "قيمة", "value": 999, "cost": True}], headline="6 أصناف هتخلص")],
                       results(("FI7", "cards")), level=1)
    t = a["text"]
    assert "45,000" not in t and "1,200" not in t and "زيادة 300" not in t and "999" not in t and "هامش صنف نزل" not in t
    assert "• بضاعة راكدة: 12 صنف" in t and "• جرد ينتظر قرارك: 2" in t
    b = L.morning_text(f20, [card("PU1", "Medium", figures=[{"label": "قيمة", "value": 999, "cost": True}], headline="6 أصناف هتخلص")],
                       results(("PU1", "cards")), level=2)
    assert f20 in b["text"] and "999" in b["text"]          # level (b): the F20 part is its preview as it is


def test_level_c_is_the_notice_only():
    m = L.morning_text(F20, [card("FI1", "High")], results(("FI1", "cards")), level=3)
    assert m["text"] == L.notice_text("morning", "cards") and m["notice_only"] and m["reason"] == "level"


# ---------------------------------------------------------------- S19, S21: push and notice texts
def test_the_three_morning_push_texts_and_the_urgent_one():
    assert L.push_text("morning", "cards") == "فريقك راجع: في حاجات محتاجاك"
    assert L.push_text("morning", "all_clear") == "فريقك راجع: كله تمام"
    assert L.push_text("morning", "doubt") == "فريقك راجع، وفي حاجة ما قدرش يراجعها"
    for k in ("urgent", "merged", "stock"):
        assert L.push_text(k, "cards") == "فريقك: حاجة عاجلة محتاجاك"


def test_notice_and_push_texts_hold_no_digit_name_or_branch():
    for kind in ("morning", "urgent", "merged", "stock"):
        for s in ("cards", "all_clear", "doubt"):
            for t in (L.push_text(kind, s), L.notice_text(kind, s)):
                assert not any(ch.isdigit() for ch in t) and "فرع" not in t and L.forbidden(t) is None


# ---------------------------------------------------------------- urgent texts, dedup, expiry (S6)
def test_urgent_texts():
    assert L.urgent_text(card("FI1", "High"), 1) == "عاجل، الحسابات: عجز 250 في درج فرع أ"
    assert L.urgent_text(card("FI7", "Critical", is_cost=1, headline="هامش"), 1) == "عاجل، الحسابات: حاجة عن التكلفة، على الشاشة"
    assert L.merged_text(3) == "وفي 3 حاجات عاجلة تانية النهارده، على الشاشة"


def test_dedup_keys():
    assert L.dedup("morning", "2026-12-23", "o@x") == "morning|2026-12-23|o@x"
    assert L.dedup("urgent", "C1", 2, "o@x") == "urgent|C1|2|o@x"
    assert L.dedup("stock", "ST-1", "o@x") == "stock|ST-1|o@x"


def test_expiry():
    assert L.expires_at("urgent", at(9), dt.date(2026, 12, 23)) == at(15)
    assert L.expires_at("merged", at(9), dt.date(2026, 12, 23)) == at(15)
    assert L.expires_at("morning", at(8), dt.date(2026, 12, 23)) == at(22)
    assert L.expired(at(22), at(22)) and not L.expired(at(22), at(21, 59))


# ---------------------------------------------------------------- review fixes (23 Dec)
def test_a_snoozed_or_dismissed_card_still_open_is_not_all_clear():
    m = L.morning_text(F20, [], results(("FI1", "ok")), level=1, open_count=1)
    assert L.ALL_CLEAR_AR not in m["text"] and m["state"] != "all_clear"


def test_no_line_says_zero_cards():
    cs = [card("FI1", "High", 9, headline="أ" * 110), card("ST2", "High", 8, headline="ب" * 110)]
    m = L.morning_text(F20 + "\n" + "\n".join("• " + "د" * 110 for _ in range(7)), cs, results(("FI1", "cards")), level=1)
    assert "محتاجينك في 0" not in m["text"]
    if not m["notice_only"] and not m["shown"]:
        assert f"فيه {m['rest']} حاجات على الشاشة" in m["text"]


def test_a_missing_f20_part_is_named_and_is_never_all_clear():
    m = L.morning_text(None, [], results(("FI1", "ok")), level=1, f20_failed=True)
    assert L.ALL_CLEAR_AR not in m["text"] and "ملخص الصبح" in m["text"] and m["state"] == "doubt"
