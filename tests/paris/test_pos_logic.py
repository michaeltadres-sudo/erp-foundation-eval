"""Unit tests PU1-PU12 on paris_erp/pos_logic.py (pure rules of the cashier API, docs/PARIS_POS_API.md).
pos_logic is pure Python, so these run without Frappe:  python3 -m pytest -v tests/paris/test_pos_logic.py"""
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"))
from paris_erp import pos_logic as L  # noqa: E402


def pay(mode, amount, kind="Cash"):
    return {"mode_of_payment": mode, "type": kind, "amount": amount}


@pytest.mark.parametrize("phone", ["01012345678", "01112345678", "01212345678", "01512345678"])
def test_PU1_valid_egyptian_mobiles(phone):
    assert L.valid_phone(phone)


@pytest.mark.parametrize("phone", ["", None, "0101234567", "010123456789", "01312345678", "02012345678",
                                   "+201012345678", "0101234567a", "1012345678"])
def test_PU2_invalid_phones(phone):
    assert not L.valid_phone(phone)


def test_PU3_normalize_spaces_dashes_and_arabic_digits():
    assert L.normalize_phone(" 010-1234 5678 ") == "01012345678"
    assert L.normalize_phone("٠١٠١٢٣٤٥٦٧٨") == "01012345678"
    assert L.normalize_phone(None) == ""


def test_PU4_discount_within_limit_ok():
    assert L.discount_errors([10, 0], 0, 1000, 950, 15) == []


def test_PU5_line_discount_over_limit():
    errs = L.discount_errors([20], 0, 100, 80, 15)
    assert len(errs) == 1 and "line 1" in errs[0]


def test_PU6_invoice_discount_over_limit():
    errs = L.discount_errors([0], 16, 100, 84, 15)
    assert errs and "invoice" in errs[0]


def test_PU7_combined_effective_discount_over_limit():
    # 10 % on the line and 10 % on the invoice is 19 % of the list total
    errs = L.discount_errors([10], 10, 100, 81, 15)
    assert errs and "total" in errs[-1]


def test_PU8_no_limit_set_means_zero():
    assert L.discount_errors([1], 0, 100, 99, None)
    assert L.discount_errors([0], 0, 100, 100, None) == []


def test_PU9_split_payment_with_cash_change():
    r = L.settle(450, [pay("TEST Card", 100, "Bank"), pay("Cash", 400)])
    assert (r["paid"], r["change"], r["unpaid"], r["code"]) == (500.0, 50.0, 0.0, None)


def test_PU10_change_only_from_cash():
    r = L.settle(450, [pay("TEST Card", 500, "Bank")])
    assert r["code"] == "PAYMENT_TOO_HIGH"


def test_PU11_unpaid_is_credit_and_extra_paid_counts():
    r = L.settle(500, [pay("Cash", 100)], extra_paid=150)
    assert (r["paid"], r["change"], r["unpaid"], r["code"]) == (250.0, 0.0, 250.0, None)


def test_PU12_negative_payment_refused():
    assert L.settle(100, [pay("Cash", -1)])["code"] == "BAD_PAYLOAD"


def test_PU13_returnable_qty():
    assert L.returnable_qty(3, 1) == 2
    assert L.returnable_qty(1, 1) == 0
    assert L.return_error(1, 0, 2) and L.return_error(2, 1, 1) is None and L.return_error(1, 0, 0)


def test_PU14_rounding_half_up():
    assert L.money(2.675) == 2.68 and L.money(19.996000000001) == 20.0


# ---- review finding 1: a return refunds each payment share to where it came from ----
def test_PU15_full_return_refund_split():
    r = L.refund_split(orig_total=440, gift_paid=100, points_redeemed=10, conversion=1, prev_returned=0, prev_gift=0, prev_points=0,
                       this_total=440)
    assert (r["gift"], r["points"], r["loyalty"], r["rest"]) == (100.0, 10, 10.0, 330.0)


def test_PU16_two_half_returns_add_up():
    a = L.refund_split(440, 100, 10, 1, 0, 0, 0, 220)
    b = L.refund_split(440, 100, 10, 1, 220, a["gift"], a["points"], 220)
    assert (a["gift"], a["points"], a["rest"]) == (50.0, 5, 165.0)
    assert (a["gift"] + b["gift"], a["points"] + b["points"], a["rest"] + b["rest"]) == (100.0, 10, 330.0)


def test_PU17_plain_cash_sale_refunds_all_as_rest():
    r = L.refund_split(300, 0, 0, 1, 0, 0, 0, 100)
    assert (r["gift"], r["points"], r["loyalty"], r["rest"]) == (0.0, 0, 0.0, 100.0)


def test_PU18_thirds_never_drift():
    prev_ret, prev_gift, gifts = 0, 0, []
    for _ in range(3):
        r = L.refund_split(300, 100, 0, 1, prev_ret, prev_gift, 0, 100)
        gifts.append(r["gift"])
        prev_ret, prev_gift = prev_ret + 100, prev_gift + r["gift"]
    assert round(sum(gifts), 2) == 100.0 and all(g >= 0 for g in gifts)


# ---- review finding 2: offline_created_at must be plausible ----
def test_PU19_offline_time_checks():
    now = "2026-11-28 12:00:00"
    start = "2026-11-28 09:00:00"
    assert L.offline_time_problem("2026-11-28 11:00:00", now, start) is None
    assert L.offline_time_problem("2026-11-28 12:30:00", now, start) == "future"
    assert L.offline_time_problem("2026-11-28 08:59:00", now, start) == "before_shift"
    assert L.offline_time_problem("2026-11-27 23:00:00", now, None) == "other_day"
    assert L.offline_time_problem(None, now, start) == "missing"
    assert L.offline_time_problem("not a date", now, start) == "missing"


def test_PU20_refund_goes_back_to_the_original_modes_in_proportion():
    """Owner decision D-025 #4: card 100 + cash 200 refunded in three parts gives back exactly 100 by card, 200 cash."""
    paid = {"Card": 100, "Cash": 200}
    done = {}
    for amount in (100, 100, 100):
        part = L.refund_by_mode(paid, done, amount)
        assert round(sum(part.values()), 2) == amount
        for m, v in part.items():
            done[m] = round(done.get(m, 0) + v, 2)
    assert done == {"Card": 100.0, "Cash": 200.0}


def test_PU21_refund_by_mode_never_exceeds_what_a_mode_paid():
    assert L.refund_by_mode({"Card": 100}, {}, 40) == {"Card": 40.0}
    assert L.refund_by_mode({"Card": 100, "Cash": 200}, {"Cash": 200}, 100) == {"Card": 100.0}
    assert L.refund_by_mode({"Card": 100, "Cash": 50}, {}, 0) == {}
    assert L.refund_by_mode({}, {}, 10) == {}
    # above what every mode can give back (should not happen): the rest goes to the largest payment, nothing is lost
    assert L.refund_by_mode({"Card": 30, "Cash": 10}, {"Card": 30, "Cash": 10}, 5) == {"Card": 5.0}


def test_PU22_approval_binds_lines_qty_and_amount():
    """Review 2 #8 / D-027 A: a return under an approval stays within the approved lines, quantities and amount."""
    approved = {"r1": 1.0, "r2": 2.0}
    assert L.approval_violation(approved, {"r1": 1.0}, 100.0, 100.0) is None
    assert L.approval_violation(approved, {"r2": 2.0, "r1": 1.0}, 300.0, 300.0) is None
    assert L.approval_violation(approved, {"r3": 1.0}, 10.0, 300.0)[0] == "APPROVAL_LINES"
    assert L.approval_violation(approved, {"r2": 2.5}, 10.0, 300.0)[0] == "APPROVAL_LINES"
    assert L.approval_violation(approved, {"r1": 1.0}, 100.02, 100.0)[0] == "APPROVAL_AMOUNT"
    assert L.approval_violation(approved, {"r1": 1.0}, 100.005, 100.0) is None


# D-027 B: reason quality and the day of the exceptions report (paris_erp/reason_rules.py, pure)
def _rules():
    from paris_erp import reason_rules
    return reason_rules


@pytest.mark.parametrize("text", ["aaaaaaaaaa", "..........", "abababababab", "abcabcabcabc", "test test test", "TEST TEST!!!!!",
                                  "no reason!!", "n/a n/a n/a", "1234567890", "cancellation", "تجربة تجربة", "-- xxx -- xxx --"])
def test_PU23_trivial_reasons_are_refused(text):
    assert _rules().problem(text, 10)[0] == "REASON_QUALITY", text


@pytest.mark.parametrize("text", ["", "   ", "short", "wrong it"])
def test_PU23b_short_reasons_are_refused(text):
    assert _rules().problem(text, 10)[0] == "REASON_REQUIRED", text


@pytest.mark.parametrize("text", ["customer paid twice, sale cancelled", "TEST accountant review of an offline sale",
                                  "card terminal down, refund in cash", "العميل دفع مرتين والفاتورة ملغاة", "wrong size, BR5 sale"])
def test_PU24_real_reasons_pass_and_compare_as_the_same(text):
    R = _rules()
    assert R.problem(text, 10) is None, text
    assert R.normalize(text.upper() + "  .") == R.normalize(text)


def test_PU25_one_day_is_midnight_to_midnight():
    R = _rules()
    assert R.day_bounds("2026-11-28") == ("2026-11-28 00:00:00", "2026-11-29 00:00:00")
    assert R.day_bounds("2026-12-31") == ("2026-12-31 00:00:00", "2027-01-01 00:00:00")
    assert R.in_day("2026-11-28 00:00:00", "2026-11-28") and R.in_day("2026-11-28 23:59:59.999999", "2026-11-28")
    assert not R.in_day("2026-11-29 00:00:00", "2026-11-28") and not R.in_day("2026-11-27 23:59:59", "2026-11-28")


@pytest.mark.parametrize("text", ["lorem ipsum dolor", "aa bb cc dd ee", "тest test test", "бدون سبب واضح",
                                  "a​a​a​a​a​a​a​a​a​a", "     ok ok   ", "sdfg hjkl qwer",
                                  "no clear reason here", "ｔｅｓｔ ｔｅｓｔ ｔｅｓｔ", "wrong size"])
def test_PU26_filler_homoglyphs_keyboard_runs_and_two_words_are_refused(text):
    """Review 3 F4: NFKC + look-alike letters, filler words / phrases (English and Arabic), keyboard runs, and at least
    three real words. (Residual risk: three real but meaningless words pass; the owner's daily review stays the control.)"""
    assert _rules().problem(text, 5)[0] in ("REASON_QUALITY", "REASON_REQUIRED"), text


@pytest.mark.parametrize("text", ["customer changed mind 1", "last piece, small stain on the sleeve", "العميل دفع مرتين والفاتورة ملغاة"])
def test_PU26b_real_reasons_still_pass(text):
    assert _rules().problem(text, 5) is None, text


@pytest.mark.parametrize("text", ["ab cd ef gh", "ضصث شسي ئءؤ", "مش عارف ليه بقى",
                                  "اي حاجة وخلاص", "i dont know why"])
def test_PU27_two_letter_pieces_arabic_keyboard_and_arabic_no_reason_phrases(text):
    """Review 5 F4: reasons made only of 1-2 letter pieces, Arabic keyboard runs and Arabic / English 'I don't know'
    phrases are refused. (Residual: three real but empty words still pass; the owner's daily review is the control.)"""
    assert _rules().problem(text, 5)[0] in ("REASON_QUALITY", "REASON_REQUIRED"), text


@pytest.mark.parametrize("text", ["لا يوجد مكان في المخزن للبضاعة",
                                  "customer brought the receipt and the tag is still on"])
def test_PU27b_real_reasons_with_common_words_pass(text):
    assert _rules().problem(text, 5) is None, text


@pytest.mark.parametrize("text", ["مـش عـارف لـيـه",
                                  "مُش عَارِف ليه بقى"])
def test_PU28_tatweel_and_diacritics_do_not_hide_a_filler(text):
    """Review 6 R6-3: tatweel (U+0640) and Arabic diacritics (U+064B-U+065F, U+0670) are removed before the rules."""
    R = _rules()
    assert R.problem(text, 5)[0] == "REASON_QUALITY", text
    assert "ـ" not in R.normalize(text) and not any("ً" <= c <= "ٟ" or c == "ٰ" for c in R.normalize(text))


# ---- D-115 (owner decision 15 Dec 2026): the device sends its own clock at sync; a large gap to the server's clock means review ----
RECV = "2026-12-15 15:00:00"        # server clock when the sync request arrived


def test_PU29_honest_late_sync_with_a_correct_clock_is_not_a_clock_problem():
    """A sale made at 10:00 on a device with a correct clock and synced at 15:00: the gap is the sale's age, not a clock error."""
    assert L.device_clock_problem("2026-12-15 15:00:02", RECV, "2026-12-15 10:00:00") == (None, 2)
    assert L.device_clock_problem("2026-12-15 14:59:30", RECV, "2026-12-14 10:00:00") == (None, -30)   # the day check is not this rule's


def test_PU29b_clock_set_back_or_forward_beyond_the_tolerance_is_skew():
    assert L.device_clock_problem("2026-12-15 14:50:00", RECV, "2026-12-15 14:45:00") == ("skew", -600)      # set back 10 min
    assert L.device_clock_problem("2026-12-15 17:00:00", RECV, "2026-12-15 16:30:00") == ("skew", 7200)      # set forward 2 h
    assert L.device_clock_problem("2026-12-15 13:00:00", RECV, None) == ("skew", -7200)                      # the sale time is not needed


def test_PU29c_tolerance_is_inclusive_and_configurable():
    assert L.device_clock_problem("2026-12-15 14:55:00", RECV, "2026-12-15 14:00:00") == (None, -300)       # exactly 5 min: kept
    assert L.device_clock_problem("2026-12-15 14:54:59", RECV, "2026-12-15 14:00:00") == ("skew", -301)
    assert L.device_clock_problem("2026-12-15 15:02:00", RECV, "2026-12-15 14:00:00", 60) == ("skew", 120)
    assert L.device_clock_problem("2026-12-15 15:02:00", RECV, "2026-12-15 14:00:00", 180) == (None, 120)
    # a missing / zero / negative / garbage tolerance falls back to the safe default (5 minutes), never to "no check"
    for tol in (None, 0, -5, "x", float("nan")):
        assert L.device_clock_problem("2026-12-15 15:06:00", RECV, "2026-12-15 14:00:00", tol) == ("skew", 360)
        assert L.device_clock_problem("2026-12-15 15:04:00", RECV, "2026-12-15 14:00:00", tol) == (None, 240)


@pytest.mark.parametrize("value", [None, "", "   ", "not a time", "2026-13-45 99:99:99", "2026-12-15", "15:00:00", 12345, 1734270000000,
                                   1.5, True, ["2026-12-15 15:00:00"], {"t": "2026-12-15 15:00:00"}, "2026-12-15 15:00:00 junk",
                                   "2026-12-15 15:00:00\n", "0000-00-00 00:00:00", "nan", "inf", float("nan")])
def test_PU29d_missing_or_garbage_device_clock_is_missing_never_an_exception(value):
    assert L.device_clock_problem(value, RECV, "2026-12-15 14:00:00") == ("missing", None)


def test_PU29e_iso_t_and_fractional_seconds_are_accepted():
    assert L.device_clock_problem("2026-12-15T15:00:01", RECV, "2026-12-15 14:00:00") == (None, 1)
    assert L.device_clock_problem("2026-12-15 15:00:01.250", RECV, "2026-12-15 14:00:00") == (None, 1)


def test_PU29f_device_clock_that_ran_backwards_since_the_sale_is_review():
    """The device's clock at sync is earlier than the time it gave the sale, by more than the tolerance: its clock was wrong at
    one of the two moments (set forward at the sale, or set back since), even though the gap to the server is small now."""
    assert L.device_clock_problem("2026-12-15 14:56:00", RECV, "2026-12-15 15:02:00") == ("backwards", -240)
    assert L.device_clock_problem("2026-12-15 15:00:00", RECV, "2026-12-15 15:04:00") == (None, 0)          # 4 min: within
    assert L.device_clock_problem("2026-12-15 15:00:00", RECV, "not a time") == (None, 0)                   # the sale's own time: other rule


def test_PU29g_unreadable_server_time_is_missing_not_an_exception():
    assert L.device_clock_problem("2026-12-15 15:00:00", None, "2026-12-15 14:00:00") == ("missing", None)
