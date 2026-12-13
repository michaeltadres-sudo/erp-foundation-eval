"""F28 (D-085) seasonal customer campaigns: pure rules (paris_erp/campaign_logic.py), no Frappe."""
import importlib.util
import pathlib
from datetime import date

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("campaign_logic", ROOT / "apps/paris_erp/paris_erp/campaign_logic.py")
C = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(C)

TODAY = date(2026, 12, 20)


def cust(i, **kw):
    base = {"customer": f"C{i:03d}", "name": f"Customer {i}", "phone": f"0100000{i:04d}", "opted_out": 0, "branch": "BR1", "spend": 1000,
            "last_purchase": "2026-12-01", "categories": ["Men"], "sizes": ["L"], "birthday": None}
    base.update(kw)
    return base


# ---------------------------------------------------------------- opt-out always wins
def test_opted_out_customer_never_included_whatever_the_rules():
    inc, exc = C.segment([cust(1, opted_out=1), cust(2)], {}, TODAY)
    assert [c["customer"] for c in inc] == ["C002"]
    assert ("C001", "opted_out") in exc


def test_opted_out_phone_blocks_a_duplicate_customer_record():
    # the same person registered twice: one record opted out, the other not; written differently
    inc, exc = C.segment([cust(1, phone="+20 100 000 0001"), cust(2)], {}, TODAY, opted_out_phones=["01000000001"])
    assert [c["customer"] for c in inc] == ["C002"]
    assert ("C001", "phone_opted_out") in exc


def test_one_message_per_phone():
    inc, exc = C.segment([cust(1), cust(2, phone="0100-000-0001")], {}, TODAY)
    assert len(inc) == 1 and ("C002", "same_phone") in exc


def test_no_valid_mobile_left_out():
    inc, exc = C.segment([cust(1, phone="12345"), cust(2, phone=None)], {}, TODAY)
    assert inc == [] and {r for _, r in exc} == {"no_mobile"}


def test_arabic_digits_and_country_code_are_one_phone():
    assert C.canonical_phone("٠١٠٠٠٠٠٠٠٠١") == "01000000001"
    assert C.canonical_phone("00201000000001") == "01000000001"
    assert C.canonical_phone("201000000001") == "01000000001"
    assert C.valid_mobile("+201000000001") and not C.valid_mobile("01300000001")


# ---------------------------------------------------------------- segment rules
def test_segment_by_branch_category_size_spend():
    cs = [cust(1), cust(2, branch="BR2"), cust(3, categories=["Women"]), cust(4, sizes=["XL"]), cust(5, spend=100)]
    inc, exc = C.segment(cs, {"branch": "BR1", "item_group": "Men", "size": "l", "min_spend": 500}, TODAY)
    assert [c["customer"] for c in inc] == ["C001"]
    assert dict(exc) == {"C002": "branch", "C003": "category", "C004": "size", "C005": "spend"}


def test_win_back_four_weeks_dm35():
    cs = [cust(1, last_purchase="2026-11-22"), cust(2, last_purchase="2026-11-23"), cust(3, last_purchase=None)]
    inc, exc = C.segment(cs, {"lapsed_weeks": 4}, TODAY)
    assert [c["customer"] for c in inc] == ["C001"]          # 28 days exactly = lapsed; 27 days = not yet; never bought = not a win-back
    assert C.defaults_for("Win-back")["seg_lapsed_weeks"] == 4 == C.WIN_BACK_WEEKS


def test_birthday_within_days_wraps_the_year_and_feb_29():
    assert C.birthday_within("1990-12-25", TODAY, 7)
    assert not C.birthday_within("1990-12-28", TODAY, 7)
    assert C.birthday_within("1990-01-02", date(2026, 12, 28), 7)          # next year
    assert C.birthday_within("2000-02-29", date(2027, 2, 25), 7)           # 28 Feb in 2027
    assert not C.birthday_within(None, TODAY, 7)
    inc, _ = C.segment([cust(1, birthday="1990-12-22"), cust(2, birthday=None)], {"birthday_days": 7}, TODAY)
    assert [c["customer"] for c in inc] == ["C001"]


# ---------------------------------------------------------------- template
def test_template_closed_placeholders_and_no_format_tricks():
    assert C.template_problems("أهلا {name}", has_code=False) == []
    bad = C.template_problems("{name.__class__} {0} {customer.phone}", has_code=False)
    assert len(bad) == 3
    assert C.template_problems("خصم {percent}% بالكود {code}", has_code=False)          # code placeholders need a code
    assert C.template_problems("", has_code=False) == ["the message text is empty"]
    assert C.template_problems("x" * (C.MAX_TEMPLATE + 1), has_code=False)
    assert C.render("يا {name} {code} {other} {name.x}", {"name": "منى", "code": "EID26"}) == "يا منى EID26 {other} {name.x}"


def test_every_default_template_is_valid():
    for occ, t in C.DEFAULT_TEMPLATES.items():
        assert occ in C.OCCASIONS
        assert C.template_problems(t, has_code=True) == [], occ


# ---------------------------------------------------------------- approval fingerprint
def _camp(**kw):
    c = {"title": "عيد", "occasion": "Eid al-Fitr", "template": "يا {name} {code}", "discount_code": "EID26", "discount_percent": 10,
         "max_uses_per_customer": 1, "max_uses_total": 100, "valid_from": "2026-12-20", "valid_until": "2026-12-31",
         "starts_on": "2026-12-20", "ends_on": "2026-12-31", "seg_spend_days": 365}
    c.update(kw)
    return c


def test_fingerprint_changes_with_any_content_field():
    base = C.fingerprint(_camp())
    assert base == C.fingerprint(_camp(discount_percent="10.0", seg_spend_days="365"))      # same values, other spelling
    for f, v in (("template", "يا {name}"), ("seg_branch", "BR2"), ("discount_percent", 11), ("max_uses_total", 101), ("valid_until", "2027-01-01"),
                 ("seg_size", "XL"), ("seg_min_spend", 1)):
        assert C.fingerprint(_camp(**{f: v})) != base, f


def test_campaign_problems():
    assert C.campaign_problems(_camp()) == []
    assert C.campaign_problems(_camp(discount_percent=60))
    assert C.campaign_problems(_camp(discount_percent=0))
    assert C.campaign_problems(_camp(max_uses_per_customer=0))
    assert C.campaign_problems(_camp(valid_until="2026-12-01"))
    assert C.campaign_problems(_camp(valid_until="2027-06-01"))
    assert C.campaign_problems(_camp(discount_code="E!"))
    assert C.campaign_problems(_camp(discount_code=None, discount_percent=10, template="يا {name}"))
    assert C.campaign_problems(_camp(occasion="Halloween"))
    assert C.campaign_problems(_camp(occasion="Birthday", seg_birthday_days=0))
    assert C.campaign_problems(_camp(occasion="Win-back", seg_lapsed_weeks=0))
    assert C.campaign_problems(_camp(ends_on="2026-12-01"))
    assert C.check_code_format(" eid-26 ") == "EID26"
    with pytest.raises(C.CampaignError):
        C.check_code_format("AB")


# ---------------------------------------------------------------- the code at the till
def test_use_problem_limits_and_dates():
    ok = dict(today=TODAY, valid_from="2026-12-20", valid_until="2026-12-31", used_by_customer=0, used_total=0, per_customer=1, total=10,
              walk_in=False, recipient=True, other_discount=False)
    assert C.use_problem(**ok) is None
    assert C.use_problem(**dict(ok, used_by_customer=1)) == "CODE_USED_UP_CUSTOMER"
    assert C.use_problem(**dict(ok, used_total=10)) == "CODE_USED_UP"
    assert C.use_problem(**dict(ok, total=0, used_total=999)) is None                    # 0 = no total limit
    assert C.use_problem(**dict(ok, today=date(2027, 1, 1))) == "CODE_EXPIRED"
    assert C.use_problem(**dict(ok, today=date(2026, 12, 19))) == "CODE_EXPIRED"
    assert C.use_problem(**dict(ok, walk_in=True)) == "CODE_NEEDS_CUSTOMER"
    assert C.use_problem(**dict(ok, recipient=False)) == "CODE_NOT_FOR_CUSTOMER"
    assert C.use_problem(**dict(ok, other_discount=True)) == "CODE_WITH_OTHER_DISCOUNT"
    assert C.use_problem(**dict(ok, per_customer=0)) == "CODE_USED_UP_CUSTOMER"


def test_code_never_goes_below_the_floor():
    lines = [{"item_code": "A", "rate": 100}, {"item_code": "B", "rate": 100}, {"item_code": "C", "rate": 90}]
    assert C.floor_lines(lines, 10, [90, 91, None]) == [2]
    assert C.floor_lines(lines, 10, [None, None, None]) == []
    assert C.floor_lines(lines, 0, [100, 100, 90]) == []


# ---------------------------------------------------------------- the report
def test_report_reached_vs_bought():
    rec = [{"customer": "C1", "branch": "BR1"}, {"customer": "C2", "branch": "BR1"}, {"customer": "C3", "branch": "BR2"},
           {"customer": "C4", "branch": "BR2", "status": "Opted Out"}]
    pur = [{"customer": "C1", "net": 100}, {"customer": "C1", "net": 50}, {"customer": "C3", "net": 70}, {"customer": "C9", "net": 1000},
           {"customer": "C4", "net": 5}]
    r = C.report(rec, pur, [{"customer": "C1"}, {"customer": "C9"}])
    assert r["total"] == {"reached": 3, "bought": 2, "used_code": 1, "sales": 220.0, "conversion": 66.7}
    br = {x["branch"]: x for x in r["branches"]}
    assert br["BR1"]["reached"] == 2 and br["BR1"]["bought"] == 1 and br["BR1"]["sales"] == 150.0
    assert br["BR2"]["reached"] == 1 and br["BR2"]["conversion"] == 100.0
    assert C.report([], [], [])["total"]["conversion"] == 0.0


# ---------------------------------------------------------------- D-110: every campaign message carries a way to stop
def test_d110_every_message_ends_with_the_stop_line():
    out = C.message_text("عيد سعيد يا {name}", {"name": "منى"})
    assert out.startswith("عيد سعيد يا منى")
    assert out.endswith(C.STOP_LINE)
    assert "وقف" in C.STOP_LINE


def test_d110_stop_line_kept_even_when_the_text_is_at_its_longest():
    out = C.message_text("x" * 5000, {})
    assert len(out) <= 1000
    assert out.endswith(C.STOP_LINE)


def test_d110_stop_line_not_doubled_when_the_owner_already_wrote_it():
    out = C.message_text("خصم 10% \n" + C.STOP_LINE, {})
    assert out.count(C.STOP_LINE) == 1


def test_d110_every_default_template_message_has_the_stop_line():
    for occ, t in C.DEFAULT_TEMPLATES.items():
        assert C.message_text(t, {"name": "x", "branch": "y", "code": "C", "percent": "10", "until": "2027-01-01"}).endswith(C.STOP_LINE), occ
