"""TEAM-1, the owner's decision 3 (D-142, 23 Dec 2026): the morning message at 10:00 and a second message after the branches close.
Run: python3 -m pytest -q tests/paris/test_team_d142_logic.py"""
import datetime
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"))
from paris_erp import team_logic as L  # noqa: E402

DAY = datetime.date(2026, 12, 23)


def at(h, m=0):
    return datetime.datetime(2026, 12, 23, h, m)


def test_closing_waits_until_every_branch_that_sold_has_closed():
    assert not L.closing_due(at(21), {"A", "B"}, {"A"})
    assert L.closing_due(at(21), {"A", "B"}, {"A", "B", "C"})


def test_closing_goes_at_2330_even_if_a_branch_did_not_close():
    assert not L.closing_due(at(23, 29), {"A", "B"}, {"A"})
    assert L.closing_due(at(23, 30), {"A", "B"}, {"A"})
    assert L.closing_due(at(23, 30), set(), set())             # a day with no sales still gets its line at 23:30


def test_closing_never_before_noon_and_never_with_no_sales_before_the_deadline():
    assert not L.closing_due(at(11, 59), {"A"}, {"A"})
    assert not L.closing_due(at(20), set(), set())


def test_closing_text_names_the_day_and_the_branches_not_closed():
    t = L.closing_text(new_open=2, cards=[], not_closed=["Store B"], level=1)
    assert "اتقفل" in t["text"] and "Store B" in t["text"] and "2" in t["text"] and not t["notice_only"]


def test_closing_text_at_level_3_is_a_notice_only():
    t = L.closing_text(new_open=2, cards=[], not_closed=["Store B"], level=3)
    assert t["notice_only"] and "Store B" not in t["text"] and t["text"] == L.PUSH_AR["closing"]


def test_closing_text_all_quiet():
    t = L.closing_text(new_open=0, cards=[], not_closed=[], level=1)
    assert L.CLOSING_QUIET_AR in t["text"]


def test_closing_is_a_message_kind_with_its_push_text_and_expiry():
    assert "closing" in L.MSG_KINDS and L.push_text("closing", "cards") == L.PUSH_AR["closing"]
    assert L.expires_at("closing", at(23, 30), DAY) == datetime.datetime(2026, 12, 24, 10, 0)


def test_closing_setting_is_a_switch():
    import pytest

    assert L.clean_settings({"team_closing_on": 0})["team_closing_on"] == 0
    with pytest.raises(L.TeamError):
        L.clean_settings({"team_closing_on": 2})
