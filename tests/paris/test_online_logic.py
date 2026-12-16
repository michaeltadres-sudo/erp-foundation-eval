"""F27 (D-085) online orders: the pure rules (no Frappe). paris_erp/online_logic.py holds them; online_orders.py is the Frappe side.
Status flow, reservation statuses, phone / tracking / amount parsing, the settlement sheet (untrusted: formulas, wrong columns, too many rows,
duplicates, another courier's rows) and its deterministic matching, the reports and the customer's queued message."""
import importlib.util
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("online_logic", ROOT / "apps/paris_erp/paris_erp/online_logic.py")
L = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(L)


# ---------------------------------------------------------------- status flow
def test_flow_forward_only():
    assert L.can_move("New", "Confirmed") and L.can_move("Confirmed", "Packed") and L.can_move("Packed", "Shipped")
    for end in ("Delivered", "Returned", "Refused"):
        assert L.can_move("Shipped", end)
    for s in ("New", "Confirmed", "Packed"):
        assert L.can_move(s, "Cancelled")


@pytest.mark.parametrize("a,b", [("New", "Shipped"), ("New", "Delivered"), ("Confirmed", "Delivered"), ("Packed", "Delivered"),
                                 ("Shipped", "Cancelled"), ("Delivered", "Returned"), ("Delivered", "Cancelled"), ("Returned", "Shipped"),
                                 ("Refused", "Delivered"), ("Cancelled", "New"), ("Shipped", "New"), ("New", "New"), ("New", "Bogus")])
def test_flow_refused_moves(a, b):
    assert not L.can_move(a, b)


def test_reserving_statuses():
    assert L.RESERVING == {"New", "Confirmed", "Packed", "Shipped"}
    # a delivered order's stock left through its invoice: it no longer reserves (no double count); the others released the piece
    for s in ("Delivered", "Returned", "Refused", "Cancelled"):
        assert s not in L.RESERVING and s in L.TERMINAL


def test_shipped_needs_courier_and_tracking():
    assert L.ship_problems(None, "AB123") == ["courier"]
    assert L.ship_problems("Bosta", "") == ["tracking_no"]
    assert L.ship_problems("Bosta", "=HYPERLINK(1)") == ["tracking_no"]
    assert L.ship_problems("Bosta", " ab-123 ") == []


def test_reason_needed_for_cancel_return_refuse():
    for s in ("Cancelled", "Returned", "Refused"):
        assert L.needs_reason(s)
    for s in ("Confirmed", "Packed", "Shipped", "Delivered"):
        assert not L.needs_reason(s)


# ---------------------------------------------------------------- order fields
@pytest.mark.parametrize("raw,norm", [("01012345678", "01012345678"), ("+201012345678", "01012345678"), ("00201112345678", "01112345678"),
                                      ("0122 345 6789", "01223456789"), ("010-1234-5678", "01012345678"), ("01512345678", "01512345678")])
def test_phone_ok(raw, norm):
    assert L.norm_phone(raw) == norm


@pytest.mark.parametrize("raw", ["", None, "0101234567", "010123456789", "01312345678", "=1+1", "abc01012345678", "0201012345678", "+1 555 0100"])
def test_phone_bad(raw):
    assert L.norm_phone(raw) is None


def test_governorates():
    assert len(L.GOVERNORATES) == 27 and "القاهرة" in L.GOVERNORATES and "الجيزة" in L.GOVERNORATES
    assert len(set(L.GOVERNORATES)) == 27


def test_channels():
    assert set(L.CHANNELS) >= {"Instagram", "Facebook", "TikTok"}


def test_order_problems():
    good = {"channel": "Instagram", "customer_name": "Test", "phone": "01012345678", "governorate": "القاهرة", "address": "12 Test St",
            "items": [{"item_code": "X", "qty": 1}]}
    assert L.order_problems(good) == []
    assert "channel" in L.order_problems(dict(good, channel="Snapchat"))
    assert "phone" in L.order_problems(dict(good, phone="123"))
    assert "governorate" in L.order_problems(dict(good, governorate="Paris"))
    assert "address" in L.order_problems(dict(good, address="  "))
    assert "customer_name" in L.order_problems(dict(good, customer_name=""))
    assert "items" in L.order_problems(dict(good, items=[]))
    assert "items" in L.order_problems(dict(good, items=[{"item_code": "X", "qty": 0}]))
    assert "items" in L.order_problems(dict(good, items=[{"item_code": "X", "qty": 1.5}]))
    assert "items" in L.order_problems(dict(good, items=[{"item_code": "X", "qty": -1}]))
    assert "items" in L.order_problems(dict(good, items=[{"item_code": "", "qty": 1}]))
    assert "items" in L.order_problems(dict(good, items=[{"item_code": "X", "qty": 1}] * (L.MAX_LINES + 1)))
    assert "campaign" in L.order_problems(dict(good, campaign="x" * 141))


def test_need_by_item_merges_lines():
    assert L.need_by_item([{"item_code": "A", "qty": 1}, {"item_code": "B", "qty": 2}, {"item_code": "A", "qty": 3}]) == {"A": 4, "B": 2}


def test_shortages():
    # available = actual - reserved by other open orders; a shortage is never covered by stock that is not there
    assert L.shortages({"A": 2}, {"A": 5}, {"A": 3}) == {}
    assert L.shortages({"A": 3}, {"A": 5}, {"A": 3}) == {"A": 1}
    assert L.shortages({"A": 1}, {}, {}) == {"A": 1}
    assert L.shortages({"A": 1}, {"A": -2}, {}) == {"A": 1}


# ---------------------------------------------------------------- text safety
@pytest.mark.parametrize("raw,out", [("=cmd|' /C calc'!A0", "'=cmd|' /C calc'!A0"), ("+1", "'+1"), ("-1", "'-1"), ("@SUM(A1)", "'@SUM(A1)"),
                                     ("\tx", "x"), ("ok", "ok"), (None, ""), ("a\x00b\x07c", "abc")])
def test_safe_text(raw, out):
    assert L.safe_text(raw) == out


def test_safe_text_cut():
    assert len(L.safe_text("x" * 500)) == 140


@pytest.mark.parametrize("raw,norm", [(" ab-123 ", "AB-123"), ("AWB 55 66", "AWB5566"), ("x1", None), ("=A1", None), ("A" * 41, None), (None, None),
                                      (123456, "123456"), (123456.0, "123456")])
def test_tracking(raw, norm):
    assert L.norm_tracking(raw) == norm


@pytest.mark.parametrize("raw,val", [(100, 100.0), (99.5, 99.5), ("1250", 1250.0), ("1,250.50", 1250.5), ("1250.5", 1250.5), ("0", 0.0),
                                     (" 300 ", 300.0)])
def test_amount_ok(raw, val):
    assert L.parse_amount(raw) == val


@pytest.mark.parametrize("raw", ["=100", "+100", "-5", -5, "abc", "", None, True, "1.234", "1e5", float("nan"), float("inf"), 10 ** 10, "12,34"])
def test_amount_bad(raw):
    assert L.parse_amount(raw) is None


# ---------------------------------------------------------------- the settlement sheet
def sheet(*rows, header=("Tracking No", "Amount", "Fee")):
    return [list(header)] + [list(r) for r in rows]


def test_columns_found_with_aliases():
    cols = L.find_columns(["  رقم الشحنة ", "المبلغ المحصل", "مصاريف الشحن", "شركة الشحن"])
    assert cols["tracking"] == 0 and cols["amount"] == 1 and cols["fee"] == 2 and cols["courier"] == 3


def test_wrong_columns_refused():
    with pytest.raises(ValueError) as e:
        L.find_columns(["Name", "Phone", "Total"])
    assert "tracking" in str(e.value) and "amount" in str(e.value)


def test_parse_sheet_rows():
    lines = L.parse_sheet(sheet(["AB123", 300, 20], ["", "", ""], ["=HYPERLINK(\"x\")", 300, 0], ["AB124", "=300", 0], ["AB125", 100, 150],
                                ["AB126", 50, None]))
    assert [x["row_no"] for x in lines] == [2, 4, 5, 6, 7]                # the empty row is skipped; row numbers are the sheet's
    assert lines[0]["error"] is None and lines[0]["tracking_no"] == "AB123" and lines[0]["amount"] == 300 and lines[0]["fee"] == 20
    assert lines[1]["error"] == "tracking_no" and lines[1]["tracking_no"].startswith("'=")    # kept as safe text for the reviewer
    assert lines[2]["error"] == "amount"
    assert lines[3]["error"] == "fee"                                     # a fee above the amount collected
    assert lines[4]["error"] is None and lines[4]["fee"] == 0


def test_parse_sheet_limits():
    with pytest.raises(ValueError):
        L.parse_sheet([])
    with pytest.raises(ValueError):
        L.parse_sheet(sheet(*[[f"AB{i:05d}", 1, 0] for i in range(L.MAX_ROWS + 1)]))
    assert len(L.parse_sheet(sheet(*[[f"AB{i:05d}", 1, 0] for i in range(L.MAX_ROWS)]))) == L.MAX_ROWS


def test_header_may_follow_blank_rows():
    lines = L.parse_sheet([[], [None, None], ["AWB", "COD"], ["ZZ999", 10]])
    assert lines[0]["tracking_no"] == "ZZ999" and lines[0]["row_no"] == 4


def order(tracking, amount=300.0, courier="C1", status="Delivered", cod="Unpaid", name=None):
    return {"name": name or f"O-{tracking}", "tracking_no": tracking, "cod_amount": amount, "courier": courier, "status": status, "cod_status": cod}


def match(rows, orders, courier="C1", names=("C1", "Courier One")):
    lines = L.parse_sheet(sheet(*rows, header=("Tracking No", "Amount", "Fee", "Courier")))
    by = {}
    for o in orders:
        by.setdefault(o["tracking_no"], []).append(o)
    return L.match(lines, by, courier, names)


def test_match_exact():
    out = match([["AB1", 300, 20, "Courier One"]], [order("AB1")])
    assert out[0]["result"] == "Matched" and out[0]["online_order"] == "O-AB1" and out[0]["difference"] == 0


def test_match_amount_mismatch_is_flagged_not_matched():
    out = match([["AB1", 250, 20, ""]], [order("AB1")])
    assert out[0]["result"] == "Amount Mismatch" and out[0]["difference"] == -50 and out[0]["online_order"] == "O-AB1"


def test_match_unknown_tracking():
    assert match([["ZZ1", 300, 0, ""]], [order("AB1")])[0]["result"] == "Unknown"


def test_match_row_of_another_courier_by_column():
    out = match([["AB1", 300, 0, "Other Express"]], [order("AB1")])
    assert out[0]["result"] == "Other Courier"


def test_match_order_of_another_courier():
    out = match([["AB1", 300, 0, ""]], [order("AB1", courier="C2")])
    assert out[0]["result"] == "Other Courier" and out[0]["online_order"] is None


def test_match_duplicate_rows_all_flagged():
    out = match([["AB1", 300, 0, ""], ["ab1", 300, 0, ""], ["AB2", 300, 0, ""]], [order("AB1"), order("AB2")])
    assert [x["result"] for x in out] == ["Duplicate", "Duplicate", "Matched"]


def test_match_two_orders_same_tracking_same_courier_is_ambiguous():
    out = match([["AB1", 300, 0, ""]], [order("AB1", name="O1"), order("AB1", name="O2")])
    assert out[0]["result"] == "Duplicate"


def test_match_already_settled_and_not_delivered():
    out = match([["AB1", 300, 0, ""], ["AB2", 300, 0, ""], ["AB3", 300, 0, ""]],
                [order("AB1", cod="Collected"), order("AB2", status="Shipped"), order("AB3", status="Returned")])
    assert [x["result"] for x in out] == ["Already Settled", "Not Delivered", "Not Delivered"]


def test_match_bad_row():
    assert match([["AB1", "=1+1", 0, ""]], [order("AB1")])[0]["result"] == "Bad Row"


def test_match_is_deterministic():
    rows = [["AB1", 300, 0, ""], ["AB2", 200, 0, ""], ["AB3", 300, 0, ""]]
    orders = [order("AB1"), order("AB2"), order("AB3", courier="C2")]
    assert match(rows, orders) == match(rows, list(reversed(orders)))


def test_summary():
    out = match([["AB1", 300, 20, ""], ["AB2", 250, 10, ""], ["ZZ9", 5, 0, ""]], [order("AB1"), order("AB2")])
    s = L.summary(out)
    assert s["Matched"] == 1 and s["Amount Mismatch"] == 1 and s["Unknown"] == 1
    assert s["matched_amount"] == 300 and s["matched_fee"] == 20 and s["matched_net"] == 280 and s["rows"] == 3 and s["to_review"] == 2


def test_journal_lines_balance_and_fee():
    lines = L.settlement_journal([{"invoice": "SI1", "amount": 300, "fee": 20}, {"invoice": "SI2", "amount": 200, "fee": 0}],
                                 receipt="CASH", fee_account="FEE", receivable="DEBT", customer="ONLINE")
    dr = round(sum(x["debit"] for x in lines), 2)
    cr = round(sum(x["credit"] for x in lines), 2)
    assert dr == cr == 500
    assert {"account": "CASH", "debit": 480, "credit": 0} in [{k: x[k] for k in ("account", "debit", "credit")} for x in lines]
    assert {"account": "FEE", "debit": 20, "credit": 0} in [{k: x[k] for k in ("account", "debit", "credit")} for x in lines]
    credits = [x for x in lines if x["credit"]]
    assert all(x["party"] == "ONLINE" and x["account"] == "DEBT" and x["reference_type"] == "Sales Invoice" for x in credits)
    assert sorted((x["reference_name"], x["credit"]) for x in credits) == [("SI1", 300), ("SI2", 200)]


def test_journal_lines_no_fee_line_when_zero():
    lines = L.settlement_journal([{"invoice": "SI1", "amount": 300, "fee": 0}], receipt="CASH", fee_account=None, receivable="DEBT", customer="C")
    assert [x["account"] for x in lines] == ["CASH", "DEBT"]


def test_journal_lines_fee_needs_account():
    with pytest.raises(ValueError):
        L.settlement_journal([{"invoice": "SI1", "amount": 300, "fee": 5}], receipt="CASH", fee_account=None, receivable="DEBT", customer="C")


def test_journal_lines_nothing_to_post():
    with pytest.raises(ValueError):
        L.settlement_journal([], receipt="CASH", fee_account="FEE", receivable="DEBT", customer="C")


# ---------------------------------------------------------------- reports
def test_report_by_channel_and_campaign():
    rows = [{"channel": "Instagram", "campaign": "EID", "status": s, "cod_amount": 100} for s in ("Delivered", "Delivered", "Returned", "New")] + \
           [{"channel": "TikTok", "campaign": "", "status": s, "cod_amount": 50} for s in ("Refused", "Delivered", "Cancelled")]
    rep = {(r["channel"], r["campaign"]): r for r in L.channel_report(rows)}
    ig = rep[("Instagram", "EID")]
    assert ig["orders"] == 4 and ig["delivered"] == 2 and ig["returned"] == 1 and ig["refused"] == 0 and ig["open"] == 1
    assert ig["return_rate"] == 33.3 and ig["delivered_amount"] == 200
    tk = rep[("TikTok", "(none)")]
    assert tk["return_rate"] == 50.0 and tk["cancelled"] == 1


def test_report_return_rate_zero_when_nothing_closed():
    assert L.channel_report([{"channel": "Facebook", "campaign": "A", "status": "New", "cod_amount": 1}])[0]["return_rate"] == 0


def test_unpaid_by_courier():
    import datetime as dt
    today = dt.date(2026, 12, 12)
    rows = [{"courier": "C1", "status": "Delivered", "cod_status": "Unpaid", "cod_amount": 300, "delivered_on": dt.date(2026, 12, 2)},
            {"courier": "C1", "status": "Delivered", "cod_status": "Unpaid", "cod_amount": 200, "delivered_on": dt.date(2026, 12, 10)},
            {"courier": "C1", "status": "Delivered", "cod_status": "Collected", "cod_amount": 999, "delivered_on": dt.date(2026, 12, 1)},
            {"courier": "C2", "status": "Shipped", "cod_status": "Unpaid", "cod_amount": 999, "delivered_on": None},
            {"courier": "C2", "status": "Delivered", "cod_status": "Unpaid", "cod_amount": 50, "delivered_on": dt.date(2026, 12, 12)}]
    rep = {r["courier"]: r for r in L.unpaid_by_courier(rows, today)}
    assert rep["C1"]["orders"] == 2 and rep["C1"]["amount"] == 500 and rep["C1"]["oldest_days"] == 10
    assert rep["C2"]["orders"] == 1 and rep["C2"]["amount"] == 50 and rep["C2"]["oldest_days"] == 0
    assert [r["courier"] for r in L.unpaid_by_courier(rows, today)] == ["C1", "C2"]       # largest amount first


# ---------------------------------------------------------------- the customer's message (queued only)
def test_customer_message_minimal():
    t = L.customer_message("OO-00012", "Bosta Express", "AB123", 450)
    assert "OO-00012" in t and "AB123" in t and "450" in t and "Bosta Express" in t
    assert len(t) < 300


def test_customer_message_never_carries_address_or_phone_fields():
    import inspect
    params = list(inspect.signature(L.customer_message).parameters)
    assert params == ["order_no", "courier_name", "tracking_no", "amount"]
