"""WA-FREE (D-140): the pure part of the internal WhatsApp alerts (paris_erp/wa_free_logic.py, no Frappe).
Run: python3 -m pytest -q tests/paris/test_wa_free_logic.py
Each rule has a case that refuses and a case that passes."""
import datetime
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"))
from paris_erp import wa_free_logic as L  # noqa: E402

NOW = datetime.datetime(2026, 12, 23, 10, 0, 0)


def test_egypt_mobile_normalised():
    assert L.normalize_phone("01012345678") == "201012345678"
    assert L.normalize_phone("+20 101 234 5678") == "201012345678"
    assert L.normalize_phone("0020-1012345678") == "201012345678"
    assert L.normalize_phone("٠١٠١٢٣٤٥٦٧٨") == "201012345678"


@pytest.mark.parametrize("bad", ["", None, "12345", "0201234567", "+1 202 555 0100", "01312345678", "01012345678x", "0101234567"])
def test_not_an_egypt_mobile_refused(bad):
    with pytest.raises(ValueError):
        L.normalize_phone(bad)


def test_settings_defaults_are_off_and_safe():
    s = L.settings({})
    assert s["on"] is False and s["provider"] == "" and s["link_only"] is False
    assert s["daily_cap"] == L.DEFAULT_CAP


@pytest.mark.parametrize("cap", [0, -1, 1000, "x"])
def test_bad_cap_refused(cap):
    with pytest.raises(ValueError):
        L.settings({"wa_free_daily_cap": cap})


def test_unknown_provider_refused():
    with pytest.raises(ValueError):
        L.settings({"wa_free_provider": "green-api-unconfirmed"})
    assert L.settings({"wa_free_provider": "mock"})["provider"] == "mock"


def _rec(**kw):
    r = {"phone": "201012345678", "consent_on": NOW - datetime.timedelta(days=1), "stopped_on": None}
    r.update(kw)
    return r


def test_decide_sends_only_with_everything_in_place():
    s = L.settings({"wa_free_on": 1, "wa_free_provider": "mock"})
    assert L.decide(s, _rec(), sent_today=0) == ("send", "")


@pytest.mark.parametrize("case,expect", [
    ({"wa_free_on": 0, "wa_free_provider": "mock"}, "off"),
    ({"wa_free_on": 1, "wa_free_provider": ""}, "no_provider"),
])
def test_decide_off_or_no_provider_holds(case, expect):
    assert L.decide(L.settings(case), _rec(), sent_today=0) == ("hold", expect)


def test_decide_refuses_without_consent_or_after_stop():
    s = L.settings({"wa_free_on": 1, "wa_free_provider": "mock"})
    assert L.decide(s, None, 0) == ("skip", "no_recipient")
    assert L.decide(s, _rec(consent_on=None), 0) == ("skip", "no_consent")
    assert L.decide(s, _rec(stopped_on=NOW), 0) == ("skip", "stopped")
    assert L.decide(s, _rec(phone="12"), 0) == ("skip", "bad_phone")


def test_decide_holds_at_the_daily_cap():
    s = L.settings({"wa_free_on": 1, "wa_free_provider": "mock", "wa_free_daily_cap": 3})
    assert L.decide(s, _rec(), sent_today=2)[0] == "send"
    assert L.decide(s, _rec(), sent_today=3) == ("hold", "cap")


def test_retry_schedule_then_give_up():
    waits = [L.retry_after(n) for n in range(1, L.MAX_TRIES)]
    assert waits == sorted(waits) and waits[0] >= datetime.timedelta(minutes=1)
    assert L.retry_after(L.MAX_TRIES) is None


def test_text_is_capped_and_carries_the_stop_line():
    t = L.outgoing_text("x" * 5000, link_only=False, stop_url="https://e.example/s/abc")
    assert len(t) <= L.MAX_CHARS and t.endswith("https://e.example/s/abc")
    assert L.STOP_AR in t


def test_link_only_text_has_no_content():
    t = L.outgoing_text("عجز 500 جنيه في فرع ب", link_only=True, stop_url="https://e.example/s/abc", open_url="https://e.example/app")
    assert "500" not in t and "فرع" not in t and "https://e.example/app" in t and L.STOP_AR in t


def test_dedup_key_is_stable_and_short():
    a = L.dedup_key("f20", "2026-12-23", "owner@x.example")
    assert a == L.dedup_key("f20", "2026-12-23", "owner@x.example") and len(a) <= 64
    assert a != L.dedup_key("f20", "2026-12-24", "owner@x.example")


def test_stop_key_hash_is_one_way():
    k = L.new_stop_key()
    assert len(k) >= 32 and L.stop_hash(k) != k and L.stop_hash(k) == L.stop_hash(k)
    assert L.stop_hash(k + "x") != L.stop_hash(k)


def test_risk_note_names_the_risks_in_arabic():
    for w in ("يتقفل", "شركة", "رقم"):
        assert w in L.RISKS_AR
