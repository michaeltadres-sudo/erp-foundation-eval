"""EXCH-1 (D-130 / D-131, Michael 20 Dec 2026): the exchange rules, pure Python (no Frappe)."""
import importlib.util
import os

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(HERE, "..", "..", "apps", "paris_erp", "paris_erp")
spec = importlib.util.spec_from_file_location("exchange_logic", os.path.join(APP, "exchange_logic.py"))
X = importlib.util.module_from_spec(spec)
spec.loader.exec_module(X)

SOLD = [{"row": "r1", "item_code": "A", "qty": 2, "rate": 90, "amount": 180, "net_amount": 180},
        {"row": "r2", "item_code": "B", "qty": 1, "rate": 200, "amount": 200, "net_amount": 200},
        {"row": "r3", "item_code": "A", "qty": 1, "rate": 100, "amount": 100, "net_amount": 100}]


def code(fn):
    with pytest.raises(X.ExchangeError) as e:
        fn()
    return e.value.code


def test_ids_link_both_invoices_and_fit_the_invoice_client_id():
    r, s = X.ids("abc")
    assert (r, s) == ("abc:XR", "abc:XS")
    assert X.exchange_of(r) == X.exchange_of(s) == "abc"
    assert X.exchange_of("abc") is None and X.exchange_of(":XR") is None
    assert len(X.ids("x" * X.MAX_ID)[0]) <= 64
    for bad in ("", None, "x" * (X.MAX_ID + 1), "a:b", "   "):
        assert code(lambda: X.ids(bad)) == "BAD_PAYLOAD"


def test_piece_paid_counts_the_discounts():
    # a 10 % line discount: 2 pieces for 180 -> 90 each, not the list price 100
    assert X.piece_paid({"qty": 2, "rate": 90, "net_amount": 180}) == 90
    # an invoice discount folded into the line (net_amount below amount): the net amount wins
    assert X.piece_paid({"qty": 3, "rate": 100, "amount": 300, "net_amount": 255}) == 85
    assert X.piece_paid({"qty": 1, "rate": 77.5}) == 77.5
    assert code(lambda: X.piece_paid({"qty": 0, "rate": 1})) == "BAD_PAYLOAD"


def test_bind_lines_by_row_and_by_item():
    b = X.bind_lines(SOLD, {}, [{"row": "r2", "qty": 1}])
    assert b == [{"row": "r2", "item_code": "B", "qty": 1.0, "piece": 200.0}]
    # by item code: the first line of that item first, then the next one
    b = X.bind_lines(SOLD, {}, [{"item_code": "A", "qty": 3}])
    assert [(x["row"], x["qty"], x["piece"]) for x in b] == [("r1", 2.0, 90.0), ("r3", 1.0, 100.0)]
    assert X.returned_value(b) == 280


def test_item_not_on_invoice():
    assert code(lambda: X.bind_lines(SOLD, {}, [{"item_code": "Z", "qty": 1}])) == "ITEM_NOT_ON_INVOICE"
    assert code(lambda: X.bind_lines(SOLD, {}, [{"row": "r9", "qty": 1}])) == "ITEM_NOT_ON_INVOICE"
    assert code(lambda: X.bind_lines(SOLD, {}, [{"row": ["r1"], "qty": 1}])) == "ITEM_NOT_ON_INVOICE"


def test_already_returned_or_exchanged_any_branch():
    # r2 already went back (a return or an exchange, in any branch): nothing left
    assert code(lambda: X.bind_lines(SOLD, {"r2": 1}, [{"row": "r2", "qty": 1}])) == "ALREADY_RETURNED"
    # returned quantities are stored negative on returns: the absolute value counts
    assert code(lambda: X.bind_lines(SOLD, {"r1": -2}, [{"row": "r1", "qty": 1}])) == "ALREADY_RETURNED"
    # the same line asked twice in one payload cannot take more than is left
    assert code(lambda: X.bind_lines(SOLD, {}, [{"row": "r2", "qty": 1}, {"row": "r2", "qty": 1}])) == "ALREADY_RETURNED"
    assert X.bind_lines(SOLD, {"r1": 1}, [{"row": "r1", "qty": 1}])[0]["qty"] == 1


def test_bad_quantities():
    for q in (0, -1, "x", None, True, float("nan"), 1e9):
        assert code(lambda: X.bind_lines(SOLD, {}, [{"row": "r1", "qty": q}])) == "BAD_PAYLOAD"
    for asked in ([], None, "r1", [1]):
        assert code(lambda: X.bind_lines(SOLD, {}, asked)) == "BAD_PAYLOAD"


def test_plan_equal_and_higher_never_pay_out():
    p = X.plan(200, 200, offline=False)
    assert p["direction"] == "equal" and p["pay_in"] == 0 and p["cash_back"] == 0 and p["credit"] == 0
    assert p["card_in"] == p["card_out"] == 200
    p = X.plan(200, 260, offline=True)
    assert p["direction"] == "pay_in" and p["pay_in"] == 60 and p["cash_back"] == 0 and p["credit"] == 0
    # a cash settle on an equal-or-higher exchange is refused (nothing goes back)
    assert code(lambda: X.plan(200, 260, offline=False, settle="cash")) == "BAD_PAYLOAD"


def test_plan_lower_offline_refused():
    assert code(lambda: X.plan(200, 150, offline=True)) == "EXCHANGE_LOWER_OFFLINE"
    assert code(lambda: X.plan(200, 150, offline=True, settle="cash")) == "EXCHANGE_LOWER_OFFLINE"


def test_plan_lower_online_store_credit_is_the_default():
    p = X.plan(200, 150, offline=False)
    assert p["direction"] == "lower" and p["credit"] == 50 and p["cash_back"] == 0
    assert p["card_in"] == 200 and p["card_out"] == 150          # 50 stays on the customer's card
    assert X.SETTLES[0] == "store_credit"


def test_plan_lower_online_cash_and_the_limit():
    p = X.plan(200, 150, offline=False, settle="cash", cash_limit=500)
    assert p["cash_back"] == 50 and p["credit"] == 0 and p["card_in"] == p["card_out"] == 150 and not p["needs_approval"]
    p = X.plan(2000, 900, offline=False, settle="cash", cash_limit=500)
    assert p["cash_back"] == 1100 and p["needs_approval"]
    assert not X.plan(1000, 500, offline=False, settle="cash", cash_limit=500)["needs_approval"]
    assert code(lambda: X.plan(200, 150, offline=False, settle="gift")) == "BAD_PAYLOAD"


def test_plan_needs_both_sides():
    assert code(lambda: X.plan(0, 100, offline=False)) == "BAD_PAYLOAD"
    assert code(lambda: X.plan(100, 0, offline=False)) == "BAD_PAYLOAD"


def test_no_cash_out_path():
    X.no_cash_out([{"mode_of_payment": "Cash", "amount": 50}], offline=True, data={})
    assert code(lambda: X.no_cash_out([{"mode_of_payment": "Cash", "amount": -50}], offline=False)) == "NO_CASH_OUT"
    assert code(lambda: X.no_cash_out([{"mode_of_payment": "Cash", "amount": "x"}], offline=False)) == "BAD_PAYLOAD"
    # a forged offline payload asking for cash back / store credit / an approval
    for k, v in (("settle", "cash"), ("settle", "store_credit"), ("cash_back", 20), ("refund_mode", "Cash"), ("approval", "X")):
        assert code(lambda: X.no_cash_out([], offline=True, data={k: v})) == "NO_CASH_OUT_OFFLINE"
    X.no_cash_out([], offline=False, data={"settle": "cash"})       # online the settle is judged by plan()


def test_lower_refusal_keeps_the_return_rules():
    assert X.lower_refusal(False, False, True, "cash") is None
    assert X.lower_refusal(False, False, False, "store_credit") is None
    assert X.lower_refusal(True, False, True, "store_credit")[0] == "EXCHANGE_LOWER_NOT_ALLOWED"
    assert X.lower_refusal(False, True, True, "cash")[0] == "EXCHANGE_LOWER_NOT_ALLOWED"
    assert X.lower_refusal(False, False, False, "cash")[0] == "EXCHANGE_CASH_NOT_CASH_SALE"


def test_window():
    assert X.window_problem("2026-12-01", "2026-12-15", 14) is None
    assert "14 days" in X.window_problem("2026-12-01", "2026-12-16", 14)
    assert X.window_problem("2026-12-20", "2026-12-20", 14) is None
    assert X.window_problem(None, "2026-12-20", 14) == "the dates are not known"


def test_offline_limit_per_shift():
    assert X.offline_limit_problem(4, 5) is None
    assert "limit 5" in X.offline_limit_problem(5, 5)
    assert X.offline_limit_problem(4, None) is None and X.offline_limit_problem(5, 0) is not None    # default 5
    assert X.offline_limit_problem(1, 2) is None and X.offline_limit_problem(2, 2) is not None


def test_setting_defaults():
    assert X.setting(None, 14) == 14 and X.setting(0, 14) == 14 and X.setting("x", 5) == 5 and X.setting(30, 14) == 30
    assert X.DEFAULT_OFFLINE_LIMIT == 5


# ---------------------------------------------------------------- the owner's exceptions rows (N03 / H02): reason, before and after never empty
def test_log_reason_is_never_empty():
    for direction in ("equal", "pay_in", "lower"):
        r = X.log_reason(None, "ex1", "SINV-1", direction)
        assert r.strip() and "ex1" in r and "SINV-1" in r
    assert X.log_reason("  the customer changed his mind  ", "ex1", "SINV-1", "equal") == "the customer changed his mind"
    assert X.log_reason("", "ex1", "SINV-1", "unknown").strip()


def test_log_reason_of_a_cash_back_names_the_approval_or_the_limit():
    within = X.log_reason(None, "ex1", "SINV-1", "lower", 90, 500, None)
    assert "90" in within and "500" in within
    approved = X.log_reason(None, "ex1", "SINV-1", "lower", 90, 50, "الزبونة عايزة فلوسها")
    assert "الزبونة عايزة فلوسها" in approved and "90" in approved
    assert len(X.log_reason("x" * 3000, "e", "s", "lower", 1, 1, "y" * 3000)) <= 2000


def test_flag_states_before_after_and_reason_never_empty():
    for code, msg, draft in (("EXCHANGE_WINDOW", "[EXCHANGE_WINDOW] past", "SINV-9"), ("NO_CASH_OUT", "", None), (None, None, None)):
        before, after, reason = X.flag_states(code, msg, draft)
        assert before and after and reason.strip()
        assert after["review_draft"] == (draft or None) and after["code"]
        assert len(reason) <= 300
