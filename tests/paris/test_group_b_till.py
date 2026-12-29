"""Group B of the pre-opening items (D-145 items 4 and 5, D-150 order), the cashier screen and the customer's copy:
  4. a scan right after a sale starts the next invoice with that piece; the last salesperson stays on the next invoice (while still listed);
     the card is paid in one tap (a card chip on the screen's own untouched cash line takes its place for the whole amount; a «حصّل كارت»
     button opens the payment that way); the invoice number printed on a copy can be scanned into the return and exchange boxes, and a
     scan of it on the bare screen offers a return or an exchange;
  5. the copy: the shop's name, address and phone (the legal line, 24 Dec), the owner's exchange-policy text (empty prints nothing: the text
     is his), the invoice number as a Code 128 barcode, the copies of returns and exchanges (already printed), the logo (a file of this site
     only), and 58 mm paper beside 80 mm.
The receipt settings are the owner's alone (permission level 1, a fresh reason, logged before and after, like every PARIS limit).
NOT TESTED here: a real printer and a real scanner reading the printed barcode (the bars follow the Code 128 table, checked below)."""
import json
import pathlib
import re

from pos_pure_js import css, js, page, run

ROOT = pathlib.Path(__file__).resolve().parents[2]
APP = ROOT / "apps/paris_erp/paris_erp"
POS = (APP / "api/pos.py").read_text(encoding="utf-8")
LIMITS = (APP / "limits.py").read_text(encoding="utf-8")
SETTINGS = json.loads((APP / "paris_erp/doctype/paris_settings/paris_settings.json").read_text(encoding="utf-8"))
RECEIPT_FIELDS = ("receipt_policy", "receipt_logo", "receipt_width")


def _fn(name, src=None):
    s = src or page()
    i = s.index(f"function {name}(")
    return s[i:s.find("\n\t}\n", i)]


def _py(name):
    i = POS.index(f"def {name}(")
    j = POS.find("\n\n\n", i)
    return POS[i:j]


# ---------------------------------------------------------------- the barcode (Code 128, code set B)
def test_the_code128_table_is_whole_and_well_formed():
    t = run("C128")
    assert len(t) == 107 and len(set(t)) == 107
    for v, p in enumerate(t[:106]):
        w = [int(x) for x in p]
        assert len(w) == 6 and sum(w) == 11, (v, p)               # three bars, three spaces, eleven modules
        assert sum(w[0::2]) % 2 == 0, (v, p)                      # the bars of a Code 128 symbol add up to an even width
    assert t[106] == "2331112" and t[104] == "211214" and t[0] == "212222"


def test_the_checksum_and_the_symbols():
    text = "2026-00012"
    vals = [104] + [ord(c) - 32 for c in text]
    check = sum(v * (i or 1) for i, v in enumerate(vals)) % 103
    out = run(f"code128({js(text)})")
    assert out["values"] == vals + [check, 106]
    t = run("C128")
    assert out["widths"] == "".join(t[v] for v in vals + [check, 106])


def test_only_printable_text_becomes_a_barcode():
    for bad in ("", None, "فاتورة", "a\nb", "x" * 41):
        assert run(f"code128({js(bad)})") is None, bad
        assert run(f"barcodeSvg({js(bad)})") == "", bad


def test_the_svg_draws_one_rect_per_bar():
    svg = run("barcodeSvg('2026-00012')")
    widths = run("code128('2026-00012').widths")
    assert svg.startswith("<svg") and svg.count("<rect") == len(widths[0::2])
    assert "javascript" not in svg and "<script" not in svg


def test_the_printed_code_is_short_and_scans_back_to_the_invoice():
    assert run("barcodeText('ACC-SINV-2026-00012')") == "2026-00012"
    assert run("barcodeText('ACC-SINV-RET-2026-00003')") == "RET-2026-00003"
    assert run("barcodeText('OTHER-0001')") == "OTHER-0001"         # another naming: printed whole
    assert run("invoiceFromScan('2026-00012')") == "ACC-SINV-2026-00012"
    assert run("invoiceFromScan('RET-2026-00003')") == "ACC-SINV-RET-2026-00003"
    assert run("invoiceFromScan('ACC-SINV-2026-00012')") == "ACC-SINV-2026-00012"
    assert run("invoiceFromScan('OTHER-0001')") == "OTHER-0001"
    assert run("invoiceFromScan(' <b>x</b> ')") is None                 # never a code that is not an invoice name
    assert run("invoiceFromScan('')") is None


# ---------------------------------------------------------------- the copy
RC = {"number": "فاتورة رقم ACC-SINV-2026-00012", "invoice": "ACC-SINV-2026-00012", "date": "2026-12-29 12:00",
      "lines": [{"title": "بلوزة — كحلي، مقاس M", "qty": 1, "price": 450, "unit": 450}], "total": 450,
      "payments": [{"label": "كاش", "amount": 450}], "legal": {"address": "TEST عنوان", "phone": "000-0000-000"}}


def test_the_copy_prints_the_policy_logo_and_barcode():
    rc = dict(RC, receipt={"policy": "TEST الاستبدال خلال 14 يوم\nبالفاتورة <b>", "logo": "/files/test-logo.png", "width": 58})
    html = run(f"receiptHtml({js(rc)})")
    assert "TEST الاستبدال خلال 14 يوم<br>بالفاتورة &lt;b&gt;" in html
    assert '<img class="rc-logo" src="/files/test-logo.png"' in html
    assert "<svg" in html and "2026-00012" in html
    assert html.index("rc-policy") > html.index("rc-foot") and html.index("rc-bc") < html.index("rc-foot")
    assert "TEST عنوان" in html and "تليفون 000-0000-000" in html       # address and phone of the branch (the legal line)


def test_an_empty_policy_and_no_logo_print_nothing():
    html = run(f"receiptHtml({js(dict(RC, receipt={'policy': '', 'logo': '', 'width': 80}))})")
    assert "rc-policy" not in html and "rc-logo" not in html
    html = run(f"receiptHtml({js(RC)})")
    assert "rc-policy" not in html and "rc-logo" not in html and "<svg" in html


def test_a_logo_from_another_site_is_never_drawn():
    for bad in ("https://evil.example/x.png", "/private/files/x.png", "/files/../x.png", 'x" onerror="alert(1)', "javascript:alert(1)", "//evil/x.png"):
        html = run(f"receiptHtml({js(dict(RC, receipt={'logo': bad}))})")
        assert "rc-logo" not in html, bad


def test_no_barcode_without_a_posted_invoice():
    html = run(f"receiptHtml({js(dict(RC, invoice=None, number='فاتورة غير مُرحّلة — رقم مؤقت 1234abcd'))})")
    assert "<svg" not in html


def test_58mm_paper_in_print():
    c = css()
    assert re.search(r"#pp-receipt\.rc-58\s*\{[^}]*width:\s*5\dmm", c)
    f = _fn("fillReceipt")
    assert "rc-58" in f and "receipt" in f
    p = _fn("printReceipt")
    assert "pp-page-size" in p and "58mm" in p


def test_the_screen_and_the_paper_get_the_receipt_settings():
    assert "receipt: (S.boot && S.boot.receipt) || {}" in _fn("fillReceipt")
    assert "receipt: (S.boot && S.boot.receipt) || {}" in _fn("showDone")


# ---------------------------------------------------------------- item 4: the scan after a sale, the salesperson, the card, the invoice scan
def test_scan_route():
    def r(**k):
        base = {"done": False, "ret": False, "exch": False, "exchOff": False, "grid": False, "other": False, "item": True, "invoice": None, "lines": 0}
        base.update(k)
        return run(f"scanRoute({js(base)})")
    assert r() == "add"
    assert r(done=True) == "new_then_add"                          # a scan right after a sale starts the next invoice with that piece
    assert r(done=True, item=False, invoice="ACC-SINV-2026-00012") == "new_then_invoice"
    assert r(ret=True, item=False, invoice="ACC-SINV-2026-00012") == "return_box"
    assert r(ret=True) == "return_box_item"                         # a piece scanned in the return box is not added to the cart
    assert r(exch=True, item=False, invoice="ACC-SINV-2026-00012") == "exchange_box"
    assert r(exch=True, exchOff=True) == "exchange_piece"
    assert r(exch=True) == "add"                                   # the exchange's new pieces are the cart: scanned as usual
    assert r(grid=True) == "add"
    assert r(other=True) == "refuse"
    assert r(item=False, invoice="ACC-SINV-2026-00012") == "invoice"
    assert r(item=False) == "not_found"


def test_the_last_salesperson_stays_only_while_listed():
    people = [{"sales_person": "SP-A", "name": "منى"}, {"sales_person": "SP-B", "name": "أحمد"}]
    assert run(f"keepSp('SP-A', {js(people)})") == "SP-A"
    assert run(f"keepSp('SP-X', {js(people)})") is None
    assert run(f"keepSp(null, {js(people)})") is None
    assert run("keepSp('SP-A', [])") is None


def test_card_in_one_tap():
    cash = {"mode": "Cash", "type": "Cash", "amount": 450, "auto": True}
    out = run(f"oneTapRows([{js(cash)}], 'Card', 'Bank', 450)")
    assert out == [{"mode": "Card", "type": "Bank", "amount": 450, "auto": False}]
    typed = dict(cash, auto=False)
    assert run(f"oneTapRows([{js(typed)}], 'Card', 'Bank', 450)") is None         # the cashier's typed cash stays: a second way is added
    assert run(f"oneTapRows([{js(cash)}, {js(cash)}], 'Card', 'Bank', 450)") is None
    assert run(f"oneTapRows([{js(cash)}], 'Cash 2', 'Cash', 450)") is None        # cash for cash: the usual way
    assert run(f"oneTapRows([{js(cash)}], 'Card', 'Bank', 0)") is None


def test_the_screen_uses_them():
    p = page()
    on = _fn("onScan")
    assert "scanRoute(" in on and "invoiceFromScan(" in on and "newInvoice(" in on
    assert "oneTapRows(" in _fn("addWay")
    assert "keepSp(" in _fn("newInvoice")
    assert 'id="pp-pay-card"' in p and "openPayCard" in p
    assert "S.lastSp = " in _fn("afterSale")
    assert "newInvoice(" in _fn("showDone")


# ---------------------------------------------------------------- the receipt settings: the owner's, sent with the bootstrap
def test_the_receipt_settings_fields():
    f = {x["fieldname"]: x for x in SETTINGS["fields"]}
    for k in RECEIPT_FIELDS:
        assert k in f and f[k].get("permlevel") == 1, k
    assert f["receipt_policy"]["fieldtype"] in ("Small Text", "Text")
    assert f["receipt_logo"]["fieldtype"] == "Attach Image"
    assert f["receipt_width"]["fieldtype"] == "Select" and f["receipt_width"]["options"].split("\n") == ["80", "58"] and str(f["receipt_width"]["default"]) == "80"


def test_the_receipt_settings_are_the_owners_alone():
    m = re.search(r"RECEIPT_OWNER_FIELDS = \(([^)]*)\)", LIMITS)
    assert m and all(f'"{k}"' in m.group(1) for k in RECEIPT_FIELDS)
    i = LIMITS.index("for f in RECEIPT_OWNER_FIELDS")
    body = LIMITS[i:i + 900]
    assert "is_owner(frappe.session.user)" in body and "_owner_himself()" in body and "out[f] = [a, b]" in body
    assert "RECEIPT_OWNER_FIELDS" in LIMITS[LIMITS.index("def validate_settings"):LIMITS.index("def on_update_settings")]


def test_the_bootstrap_sends_them_checked():
    assert '"receipt": _receipt()' in POS
    r = _py("_receipt")
    assert "/files/" in r and ".." in r and "58" in r
