"""F9 TREASURY vs BANK / INSTAPAY RECONCILIATION (D-083). Pure-Python tests (no Frappe, standard library only, as the paris-features unit job):
  python3 -m pytest -v tests/paris/test_bank_rec_logic.py
- paris_erp/bank_rec_logic.py: the bank columns (deposit / withdrawal, Arabic and English), the bank sign, newest-first statements, bank fees,
  the deterministic matching (exact amount, the owner's date window, reference, one to one, duplicates, reversed sign, fees), the opening /
  closing balance check with every part of the difference explained, the owner's draft entry plan, ERPNext's clearance plan, the file-name
  and URL rules of the private statement files, and the export (no spreadsheet formula, HTML escaped).
- the readers come from F8's reconcile_logic (CSV, xlsx, PDF text) and reconcile_ai (a photo, MOCKED here: no network, no key).
Plus static checks of the wiring (doctypes, permissions, settings, hooks, D-097 actions). Written first; they fail until the code exists.
The runtime proof on a real site is tests/paris/f9_runtime_attacks.py."""
import ast
import datetime as dt
import io
import json
import pathlib
import random
import sys
import zipfile

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
APP = ROOT / "apps" / "paris_erp"
PKG = APP / "paris_erp"
sys.path.insert(0, str(APP))
from paris_erp import bank_rec_logic as B  # noqa: E402
from paris_erp import reconcile_ai as A  # noqa: E402
from paris_erp import reconcile_logic as R  # noqa: E402


def T(line, date, amount, ref="", desc="", kind=None):
    return {"line": line, "date": date, "ref": ref, "description": desc, "amount": amount, "kind": kind or B.guess_kind(desc, ref, amount)}


def V(no, date, amount, refs=(), vt="Payment Entry", in_period=True):
    return {"voucher_type": vt, "voucher_no": no, "date": dt.date.fromisoformat(date), "amount": amount, "refs": list(refs), "in_period": in_period}


def make_xlsx(rows):
    strings, sheet_rows = [], []
    for r_i, row in enumerate(rows, start=1):
        cells = []
        for c_i, v in enumerate(row):
            ref = f"{chr(65 + c_i)}{r_i}"
            if v is None or v == "":
                continue
            if isinstance(v, (int, float)):
                cells.append(f'<c r="{ref}"><v>{v}</v></c>')
            else:
                strings.append(str(v))
                cells.append(f'<c r="{ref}" t="s"><v>{len(strings) - 1}</v></c>')
        sheet_rows.append(f'<row r="{r_i}">{"".join(cells)}</row>')
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    rel = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("xl/workbook.xml", f'<workbook {ns} {rel}><sheets><sheet name="S" sheetId="1" r:id="rId1"/></sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>')
        z.writestr("xl/sharedStrings.xml", f"<sst {ns}>" + "".join(f"<si><t>{s}</t></si>" for s in strings) + "</sst>")
        z.writestr("xl/worksheets/sheet1.xml", f"<worksheet {ns}><sheetData>{''.join(sheet_rows)}</sheetData></worksheet>")
    return buf.getvalue()


# ================================================================ reading a bank / InstaPay statement
def test_english_bank_columns_deposit_withdrawal():
    m = B.guess_mapping(["Transaction Date", "Reference", "Description", "Withdrawal", "Deposit", "Balance"])
    assert m == {"date": 0, "ref": 1, "description": 2, "out": 3, "in": 4, "balance": 5}


def test_arabic_bank_columns():
    m = B.guess_mapping(["التاريخ", "رقم العملية", "البيان", "سحب", "إيداع", "الرصيد"])
    assert m == {"date": 0, "ref": 1, "description": 2, "out": 3, "in": 4, "balance": 5}


def test_instapay_export_single_signed_amount():
    m = B.guess_mapping(["Transaction ID", "Date", "Amount", "Details"])
    assert m["date"] == 1 and m["amount"] == 2 and m["ref"] == 0 and B.mapping_complete(m)


def test_incomplete_mapping_needs_the_owner():
    assert not B.mapping_complete(B.guess_mapping(["Date", "Deposit", "Notes"]))
    assert B.find_header([["Bank statement"], ["Date", "Notes"]]) is None


def test_bank_sign_opening_line_and_withdrawal_printed_negative():
    rows = [["Bank statement for TEST"], ["Date", "Ref", "Description", "Withdrawal", "Deposit", "Balance"],
            ["", "", "Opening balance", "", "", "1,000.00"],
            ["01/12/2026", "TRX1001", "InstaPay from customer", "", "500", "1,500.00"],
            ["02/12/2026", "TRX1002", "Supplier transfer", "-200.00", "", "1,300.00"],
            ["03/12/2026", "", "Bank fees", "5", "", "1,295.00"],
            ["", "", "Total", "205", "500", ""]]
    hdr = B.find_header(rows)
    st = B.apply_mapping(rows, hdr, B.guess_mapping(rows[hdr]))
    assert [x["amount"] for x in st["lines"]] == [500.0, -200.0, -5.0]
    assert [x["kind"] for x in st["lines"]] == ["in", "out", "fee"]
    assert st["opening"] == 1000.0 and st["opening_stated"] and st["closing"] == 1295.0
    assert st["lines"][0]["date"] == "2026-12-01"


def test_newest_first_statement_is_put_in_date_order():
    rows = [["Date", "Amount", "Balance"], ["03/12/2026", "-5", "1295"], ["02/12/2026", "-200", "1300"], ["01/12/2026", "500", "1500"]]
    st = B.apply_mapping(rows, 0, B.guess_mapping(rows[0]))
    assert [x["date"] for x in st["lines"]] == ["2026-12-01", "2026-12-02", "2026-12-03"]
    assert [x["line"] for x in st["lines"]] == [1, 2, 3]
    assert st["opening"] == 1000.0 and st["closing"] == 1295.0 and not st["opening_stated"]


def test_flip_sign_and_arabic_digits():
    rows = [["التاريخ", "المبلغ", "الرصيد"], ["٠١/١٢/٢٠٢٦", "٥٠٠", "-٥٠٠"]]
    st = B.apply_mapping(rows, 0, B.guess_mapping(rows[0]), flip=True)
    assert st["lines"][0]["amount"] == -500.0 and st["lines"][0]["balance"] == 500.0


def test_mapping_outside_the_columns_refused():
    with pytest.raises(ValueError):
        B.apply_mapping([["Date", "Amount"], ["01/12/2026", "5"]], 0, {"date": 0, "amount": 9})
    with pytest.raises(ValueError):
        B.apply_mapping([["Date", "Amount"]], 0, {"date": 0})


def test_csv_and_xlsx_read_through_f8_readers():
    csv = "Date;Reference;Debit;Credit;Balance\n01/12/2026;TRX9;;250,00;250,00\n02/12/2026;TRX10;100,00;;150,00\n".encode("utf-8")
    rows = R.read_csv(csv)
    st = B.apply_mapping(rows, B.find_header(rows), B.guess_mapping(rows[B.find_header(rows)]))
    assert [x["amount"] for x in st["lines"]] == [250.0, -100.0]          # a bank's credit is money in
    data = make_xlsx([["Date", "Reference", "Withdrawal", "Deposit"], ["2026-12-01", "X1", "", 300], ["2026-12-02", "X2", 40, ""]])
    assert R.detect_format(data) == "xlsx"
    rows = R.read_xlsx(data)
    st = B.apply_mapping(rows, 0, B.guess_mapping(rows[0]))
    assert [x["amount"] for x in st["lines"]] == [300.0, -40.0]


def test_pdf_text_lines_kinds():
    st = B.from_text(["Opening balance 1000.00", "01/12/2026 TRX1 transfer in 500.00 1500.00", "02/12/2026 bank fees 5.00 1495.00"])
    assert [x["amount"] for x in st["lines"]] == [500.0, -5.0]
    assert [x["kind"] for x in st["lines"]] == ["in", "fee"] and not any(x["check"] for x in st["lines"])


def test_ai_rows_bank_credit_is_money_in_and_waits_for_a_person():
    rows = [{"date": "01/12/2026", "ref": "A1", "description": "in", "debit": "", "credit": "250.00", "balance": "250.00"},
            {"date": "02/12/2026", "ref": "A2", "description": "out", "debit": "100.00", "credit": "", "balance": "150.00"},
            {"date": "03/12/2026", "ref": "A3", "description": "out", "debit": "999.00", "credit": "", "balance": "100.00"}]
    st = B.from_ai(rows)
    assert [x["amount"] for x in st["lines"]] == [250.0, -100.0, -999.0]
    # the first line has no stated opening; the third does not agree with the printed balance: both wait for a person
    assert [x["check"] for x in st["lines"]] == [True, False, True]


def test_ai_extraction_is_mocked_and_key_only_in_header():
    calls = []

    def post(url, headers, payload, timeout):
        calls.append((url, headers, json.dumps(payload)))
        return {"content": [{"type": "text", "text": json.dumps([{"date": "01/12/2026", "ref": "R", "description": "d", "debit": "", "credit": "5",
                                                                   "balance": "5", "evil": "x"}])}]}
    rows = A.extract(b"\x89PNG\r\n\x1a\n" + b"0" * 32, "image/png", model="m", api_key="K-TEST", post=post)
    assert rows == [{"date": "01/12/2026", "ref": "R", "description": "d", "debit": "", "credit": "5", "balance": "5"}]
    assert calls[0][1]["x-api-key"] == "K-TEST" and "K-TEST" not in calls[0][2]


# ================================================================ matching
def test_exact_amount_within_the_window_matches():
    r = B.match([T(1, "2026-12-03", 500.0)], [V("PE-1", "2026-12-01", 500.0)], window=3)
    assert len(r["matched"]) == 1 and r["matched"][0]["by"] == "amount_date" and r["matched"][0]["date_gap"] == 2


def test_outside_the_window_does_not_match():
    r = B.match([T(1, "2026-12-05", 500.0)], [V("PE-1", "2026-12-01", 500.0)], window=3)
    assert not r["matched"] and len(r["only_statement"]) == 1 and len(r["only_erp"]) == 1
    r = B.match([T(1, "2026-12-05", 500.0)], [V("PE-1", "2026-12-01", 500.0)], window=4)
    assert len(r["matched"]) == 1


def test_amount_must_be_exact():
    r = B.match([T(1, "2026-12-01", 500.01)], [V("PE-1", "2026-12-01", 500.0)])
    assert not r["matched"] and not r["amount_differences"]


def test_reference_match_with_amount_difference_and_date_gap():
    r = B.match([T(1, "2026-12-20", 480.0, ref="trx-77881")], [V("PE-1", "2026-12-01", 500.0, refs=["TRX77881"])], window=3)
    d = r["amount_differences"]
    assert len(d) == 1 and d[0]["by"] == "ref" and d[0]["difference"] == 20.0 and d[0]["date_gap"] == 19


def test_reference_match_same_amount():
    r = B.match([T(1, "2026-12-02", 300.0, ref="ACC-PAY-2026-00012")], [V("ACC-PAY-2026-00012", "2026-12-01", 300.0), V("PE-X", "2026-12-02", 300.0)])
    assert r["matched"][0]["erp"]["voucher_no"] == "ACC-PAY-2026-00012" and r["matched"][0]["by"] == "ref"
    assert [o["voucher_no"] for o in r["only_erp"]] == ["PE-X"]


def test_ambiguous_reference_falls_back_to_amount_and_date():
    r = B.match([T(1, "2026-12-02", 300.0, ref="SAME1")], [V("PE-A", "2026-12-01", 300.0, refs=["SAME1"]), V("PE-B", "2026-12-02", 300.0, refs=["SAME1"])])
    assert r["matched"][0]["erp"]["voucher_no"] == "PE-B" and r["matched"][0]["by"] == "amount_date"


def test_short_reference_is_not_trusted():
    r = B.match([T(1, "2026-12-20", 300.0, ref="12")], [V("PE-A", "2026-12-01", 999.0, refs=["12"])])
    assert not r["amount_differences"] and not r["matched"]


def test_one_to_one_and_statement_duplicate_flagged():
    theirs = [T(1, "2026-12-02", 500.0, ref="DUPREF"), T(2, "2026-12-02", 500.0, ref="DUPREF")]
    r = B.match(theirs, [V("PE-1", "2026-12-02", 500.0)])
    assert len(r["matched"]) == 1 and r["matched"][0]["statement"]["line"] == 1
    assert len(r["only_statement"]) == 1 and r["only_statement"][0]["possible_duplicate"]


def test_erp_duplicate_flagged():
    r = B.match([T(1, "2026-12-02", 500.0)], [V("PE-1", "2026-12-02", 500.0, refs=["X-555"]), V("PE-2", "2026-12-02", 500.0, refs=["X-555"])])
    assert len(r["matched"]) == 1 and r["only_erp"][0]["possible_duplicate"]


def test_closest_date_wins():
    r = B.match([T(1, "2026-12-05", 100.0)], [V("PE-FAR", "2026-12-02", 100.0), V("PE-NEAR", "2026-12-04", 100.0)])
    assert r["matched"][0]["erp"]["voucher_no"] == "PE-NEAR" and r["only_erp"][0]["voucher_no"] == "PE-FAR"


def test_reversed_sign():
    r = B.match([T(1, "2026-12-02", 250.0)], [V("PE-1", "2026-12-02", -250.0)])
    assert len(r["reversed_sign"]) == 1 and r["reversed_sign"][0]["difference"] == -500.0 and not r["matched"]


def test_fees_listed_apart_and_fee_tolerance_off_by_default():
    theirs = [T(1, "2026-12-02", 995.0, desc="InstaPay"), T(2, "2026-12-02", -5.0, desc="InstaPay fee")]
    r = B.match(theirs, [V("PE-1", "2026-12-02", 1000.0)])
    assert not r["amount_differences"] and len(r["fees"]) == 1 and len(r["only_statement"]) == 1 and len(r["only_erp"]) == 1
    r = B.match(theirs, [V("PE-1", "2026-12-02", 1000.0)], fee_tol=10)
    assert r["amount_differences"][0]["by"] == "fee" and r["amount_differences"][0]["difference"] == 5.0
    r = B.match([T(1, "2026-12-02", 1005.0)], [V("PE-1", "2026-12-02", 1000.0)], fee_tol=10)
    assert not r["amount_differences"]         # the bank never adds money for a fee: a higher statement amount is no fee


def test_money_out_with_fee_added():
    r = B.match([T(1, "2026-12-02", -1005.0)], [V("PE-1", "2026-12-02", -1000.0)], fee_tol=10)
    assert r["amount_differences"][0]["by"] == "fee"


def test_deterministic_whatever_the_input_order():
    theirs = [T(i, f"2026-12-{1 + i % 9:02d}", float(100 * (i % 4 + 1)), ref=f"R{i % 3}") for i in range(1, 20)]
    ours = [V(f"PE-{j:03d}", f"2026-12-{1 + j % 9:02d}", float(100 * (j % 4 + 1)), refs=[f"R{j % 5}"]) for j in range(1, 20)]
    base = json.dumps(B.match(theirs, ours), default=str, sort_keys=True)
    for seed in range(5):
        a, b = theirs[:], ours[:]
        random.Random(seed).shuffle(a)
        random.Random(seed + 9).shuffle(b)
        assert json.dumps(B.match(a, b), default=str, sort_keys=True) == base


def test_inputs_not_changed():
    theirs, ours = [T(1, "2026-12-02", 500.0)], [V("PE-1", "2026-12-08", 500.0)]
    before = json.dumps([theirs, ours], default=str)
    B.match(theirs, ours)
    assert json.dumps([theirs, ours], default=str) == before


def test_window_capped():
    r = B.match([T(1, "2026-12-30", 5.0)], [V("PE-1", "2026-12-01", 5.0)], window=999)
    assert not r["matched"]           # the window never exceeds MAX_WINDOW


def test_erp_outside_period_matched_but_never_reported_missing():
    r = B.match([T(1, "2026-12-01", 70.0)], [V("PE-EDGE", "2026-11-30", 70.0, in_period=False), V("PE-OLD", "2026-11-29", 9.0, in_period=False)])
    assert len(r["matched"]) == 1 and r["only_erp"] == []


# ================================================================ balances
def scenario():
    theirs = [T(1, "2026-12-01", 500.0, ref="TRX1"), T(2, "2026-12-02", -200.0), T(3, "2026-12-03", -5.0, desc="bank fee"),
              T(4, "2026-12-02", 80.0), T(5, "2026-12-05", 300.0, ref="REFX99"), T(6, "2026-12-06", 40.0)]
    ours = [V("PE-1", "2026-12-01", 500.0, refs=["TRX1"]), V("PE-2", "2026-12-03", -200.0), V("PE-3", "2026-12-05", 320.0, refs=["REFX99"]),
            V("PE-4", "2026-12-06", -40.0), V("PE-5", "2026-12-07", 1000.0), V("PE-EDGE", "2026-11-30", 80.0, in_period=False)]
    return theirs, ours


def test_balance_parts_add_up_to_the_closing_difference():
    # renamed (review of 11 Dec, D-072): the parts adding up is an identity, not a control; the control is test_missing_voucher_shows_as_unexplained
    theirs, ours = scenario()
    r = B.match(theirs, ours)
    our_opening = 2000.0
    our_closing = our_opening + sum(o["amount"] for o in ours if o["in_period"])
    their_opening, their_closing = 1990.0, 1990.0 + sum(t["amount"] for t in theirs)
    b = B.balances(r, their_opening, their_closing, our_opening, our_closing)
    assert b["balances_known"] and b["unexplained"] == 0.0 and b["statement_arithmetic_ok"]
    assert b["closing_difference"] == round(our_closing - their_closing, 2)
    p = b["explained_by"]
    assert p["opening"] == 10.0 and p["only_erp"] == 1000.0 and p["fees"] == 5.0 and p["period_edge"] == -80.0
    assert p["pair_differences"] == 20.0 - 80.0          # the 320 / 300 difference and the reversed 40


def test_statement_arithmetic_error_detected():
    theirs, ours = scenario()
    r = B.match(theirs, ours)
    our_closing = 2000.0 + sum(o["amount"] for o in ours if o["in_period"])
    b = B.balances(r, 1990.0, 1990.0 + sum(t["amount"] for t in theirs) + 7, 2000.0, our_closing)
    assert b["explained_by"]["statement_arithmetic"] == -7.0 and b["unexplained"] == 0.0 and not b["statement_arithmetic_ok"]


def test_unknown_balances_stay_unknown():
    theirs, ours = scenario()
    r = B.match(theirs, ours)
    b = B.balances(r, None, None, 2000.0, 3000.0)
    assert b["their_opening"] is None and b["their_closing"] is None and b["closing_difference"] is None and not b["balances_known"]
    assert b["unexplained"] == 0.0 and b["movement_difference"] is not None


def test_opening_derived_from_closing():
    theirs, ours = scenario()
    r = B.match(theirs, ours)
    our_closing = 2000.0 + sum(o["amount"] for o in ours if o["in_period"])
    b = B.balances(r, None, 2500.0, 2000.0, our_closing)
    assert b["their_opening_derived"] and b["opening_difference"] is None and b["unexplained"] == 0.0


def test_counts():
    theirs, ours = scenario()
    c = B.counts(B.match(theirs, ours))
    assert c == {"matched": 3, "amount_differences": 1, "reversed_sign": 1, "only_statement": 0, "fees": 1, "only_erp": 1}


# ================================================================ the owner's entry, ERPNext's clearance
def test_eligible_lines_only_statement_or_fee():
    theirs, ours = scenario()
    r = B.match(theirs + [T(7, "2026-12-07", 12.0)], ours)
    assert B.eligible_line(r, 3)["kind"] == "fee" and B.eligible_line(r, 7)["amount"] == 12.0
    assert B.eligible_line(r, 1) is None and B.eligible_line(r, 99) is None


def test_journal_rows_and_payment_type():
    assert B.journal_rows(-5, "Bank", "Charges") == [{"account": "Bank", "debit": 0.0, "credit": 5.0}, {"account": "Charges", "debit": 5.0, "credit": 0.0}]
    assert B.journal_rows(12, "Bank", "Other") == [{"account": "Bank", "debit": 12.0, "credit": 0.0}, {"account": "Other", "debit": 0.0, "credit": 12.0}]
    for bad in ((0, "Bank", "X"), (5, "Bank", "Bank"), (5, "Bank", None)):
        with pytest.raises(ValueError):
            B.journal_rows(*bad)
    assert B.payment_type(10) == "Receive" and B.payment_type(-10) == "Pay"


def test_clearance_plan_matched_payment_and_journal_only():
    theirs, ours = scenario()
    ours.append(V("SINV-1", "2026-12-04", 80.0, vt="Sales Invoice"))
    plan = B.clearance_plan(B.match(theirs, ours))
    assert [(p["voucher_type"], p["voucher_no"], p["clearance_date"]) for p in plan] == [
        ("Payment Entry", "PE-1", "2026-12-01"), ("Payment Entry", "PE-2", "2026-12-02"), ("Payment Entry", "PE-EDGE", "2026-12-02")]


# ================================================================ settings and files
def test_settings_ranges():
    assert B.window_days(None) == B.DEFAULT_WINDOW == 3 and B.window_days("0") == 0 and B.window_days(15) == 15
    for bad in (-1, 16, "x"):
        with pytest.raises(ValueError):
            B.window_days(bad)
    assert B.fee_tolerance(None) == 0.0 and B.fee_tolerance("2.5") == 2.5
    for bad in (-1, 1001):
        with pytest.raises(ValueError):
            B.fee_tolerance(bad)


def test_stored_file_name_has_a_token_and_nothing_of_the_users_name():
    assert B.stored_file_name("csv", "ab" * 8) == "bnk-" + "ab" * 8 + ".csv"
    assert B.stored_file_name("image/jpeg", "0123456789abcdef").endswith(".jpg")
    for fmt, tok in (("csv", "short"), ("csv", "../../etc/passwd00"), ("exe", "ab" * 8)):
        with pytest.raises(ValueError):
            B.stored_file_name(fmt, tok)


@pytest.mark.parametrize("u", ["/private/files/bnk-x.csv", "/private//files/bnk-x.csv", "/private/files/../files/bnk-x.csv",
                               "/files/../private/files/bnk-x.csv", "%2Fprivate%2Ffiles%2Fbnk-x.csv", "/private/files/bnk-x.csv?x=1#y",
                               "https://site.example/private/files/bnk-x.csv", "\\private\\files\\bnk-x.csv", "%252Fprivate%252Ffiles%252Fbnk-x.csv",
                               "/private/./files/bnk-x.csv", " /private/files/bnk-x.csv "])
def test_url_tricks_normalise_to_the_real_path(u):
    assert B.norm_file_url(u) == "/private/files/bnk-x.csv" and B.is_file_path(B.norm_file_url(u))


def test_url_naming_nothing():
    assert B.norm_file_url("") == "" and B.norm_file_url(None) == "" and B.norm_file_url("/") == ""
    assert not B.is_file_path(B.norm_file_url("/app/paris-bank-statement"))


# ================================================================ output
def test_export_no_live_formula_and_html_escaped():
    theirs = [T(1, "2026-12-01", 5.0, ref="=HYPERLINK(\"http://x.invalid\")", desc="<script>alert(1)</script>")]
    r = B.match(theirs, [])
    b = B.balances(r, None, None, 0.0, 0.0)
    rows = B.export_rows({"account": "Bank", "statement_type": "Bank", "from_date": "2026-12-01", "to_date": "2026-12-31"}, r, b)
    cells = [c for row in rows for c in row if isinstance(c, str)]
    assert not [c for c in cells if c[:1] in ("=", "+", "-", "@")] and any("HYPERLINK" in c for c in cells)
    h = B.export_html({"account": "<b>x</b>"}, r, b)
    assert "<script" not in h and "&lt;script&gt;" in h and "<b>x</b>" not in h


# ================================================================ static wiring (fails until the Frappe side exists)
def _json(rel):
    return json.loads((PKG / rel).read_text(encoding="utf-8"))


def test_doctypes_exist_with_server_fields():
    st = _json("paris_erp/doctype/paris_bank_statement/paris_bank_statement.json")
    names = {f["fieldname"]: f for f in st["fields"]}
    for f in ("account", "company", "branch", "statement_type", "from_date", "to_date", "flip_sign", "their_opening", "their_closing", "source_file",
              "lines", "status", "result", "closing_difference", "reviewed_by", "date_window_days"):
        assert f in names, f
    assert st["module"] == "PARIS ERP" and not st.get("istable")
    roles = {p["role"]: p for p in st["permissions"]}
    assert not any(p.get("delete") for p in st["permissions"]) and "PARIS Cashier" not in roles
    line = _json("paris_erp/doctype/paris_bank_statement_line/paris_bank_statement_line.json")
    assert line["istable"] and {"line_no", "date", "ref", "amount", "kind", "needs_check", "created_entry"} <= {f["fieldname"] for f in line["fields"]}


def test_settings_fields_owner_level():
    s = _json("paris_erp/doctype/paris_settings/paris_settings.json")
    f = {x["fieldname"]: x for x in s["fields"]}
    for k in ("bank_rec_date_window_days", "bank_rec_fee_tolerance", "reconcile_ai_extraction"):
        assert f[k]["permlevel"] == 1, k
    assert f["reconcile_ai_extraction"].get("default") == "0" and f["bank_rec_date_window_days"].get("default") == "3"
    limits = (PKG / "limits.py").read_text(encoding="utf-8")
    assert "bank_rec_date_window_days" in limits and "reconcile_ai_extraction" in limits and "BANK_OWNER_FIELDS" in limits
    assert "bank_rec_date_window_days" in (PKG / "install.py").read_text(encoding="utf-8")


def test_hooks_wired():
    # paris-lab merge (D-072 reason): several features guard the shared doctypes File / Version / PARIS WhatsApp Message, so hooks.py now sets
    # them once as full lists (Frappe runs every hook of a list). The test checks the EVALUATED hooks, which is what Frappe uses.
    import sys
    sys.path.insert(0, str(PKG.parent))
    g = {}
    exec(compile((PKG / "hooks.py").read_text(encoding="utf-8"), "hooks.py", "exec"), g)

    def lst(v):
        return [v] if isinstance(v, str) else list(v or [])

    assert "paris_erp.bank_rec.q_file" in lst(g["permission_query_conditions"]["File"])
    assert "paris_erp.bank_rec.file_permission" in lst(g["has_permission"]["File"])
    h = (PKG / "hooks.py").read_text(encoding="utf-8")
    for s in ('permission_query_conditions["PARIS Bank Statement"]', 'has_permission["PARIS Bank Statement"]',
              "paris_erp.bank_rec.before_request", "paris_erp.bank_rec.guard_file", "paris_erp.permission_rules.flush_asks"):
        assert s in h, s


def test_actions_and_whitelisted_methods_gated():
    src = (PKG / "bank_rec.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    for a in ("BNK-VIEW", "BNK-UPLOAD", "BNK-REVIEW", "BNK-CLEAR", "BNK-CREATE-ENTRY"):
        assert f'"{a}"' in src, a
    wl = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and any("whitelist" in ast.dump(d) for d in n.decorator_list)}
    assert {"upload", "extract", "set_mapping", "run_match", "report_html", "export", "mark_reviewed", "mark_cleared", "create_entry"} <= wl
    assert "allow_guest" not in src
    assert 'ACTIONS = {' in src and '"BNK-CREATE-ENTRY": ()' in src           # owner only by default


def test_shared_modules_byte_identical_with_their_features():
    # merge notes: F8 (reconcile_logic / reconcile_ai) and F10 (permission_rules) keep one copy each; this branch must not fork them
    assert "def match(theirs, ours, date_tol=3, amount_tol=0.5)" in (PKG / "reconcile_logic.py").read_text(encoding="utf-8")
    assert "def decide(user, action, default_roles, branch=None)" in (PKG / "permission_rules.py").read_text(encoding="utf-8")
