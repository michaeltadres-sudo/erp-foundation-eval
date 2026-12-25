"""The «fast» sales invoice, part 5: the customer's copy (80 mm paper and the view on the screen) and the legal line at its foot (design
paris-erp/invoice-design.md, decided 24 Dec 2026). The legal values come from settings (tax number and commercial register per company,
address and phone per branch); the lab gets clearly invented TEST values; an empty setting prints nothing; never a real value in the repo."""
import json
import pathlib
import re

from pos_pure_js import js, page, run

ROOT = pathlib.Path(__file__).resolve().parents[2]
APP = ROOT / "apps/paris_erp/paris_erp"
POS = (APP / "api/pos.py").read_text(encoding="utf-8")


def _fn(name, src=None):
    s = src or page()
    i = s.index(f"function {name}(")
    return s[i:s.find("\n\t}\n", i)]


def _py(name):
    i = POS.index(f"def {name}(")
    j = POS.find("\n\n\n", i)
    return POS[i:j]


IT = {"item_code": "TEST-M01-BLK-S", "item_name": "TEST-M01-BLK-S", "attributes": {"TEST Colour": "Black", "TEST Size": "S"}}
LEGAL = {"tax_number": "TEST-000-000-000", "commercial_register": "TEST-CR-00000", "address": "TEST عنوان تجريبي", "phone": "000-0000-000"}
RC = {"number": "فاتورة رقم X", "date": "2026-12-25 12:00", "customer": {"name": "سارة", "phone": "01000000001", "address": "شارع النخيل"},
      "lines": [{"title": "بلوزة ساتان — كحلي، مقاس M", "qty": 1, "price": 450, "unit": 432, "discText": "خصم 4%", "sp": "منى"},
                {"title": "بنطلون جينز — أزرق، مقاس 40", "qty": 1, "price": 620, "unit": 600, "sp": "أحمد"},
                {"title": "طرحة — بيج", "qty": 2, "price": 120, "unit": 120, "sp": "منى"}],
      "total": 1250, "payments": [{"label": "كاش", "amount": 700}, {"label": "فيزا", "amount": 550}], "change": 0, "unpaid": 0, "legal": LEGAL}


def test_piece_by_model_name_colour_and_size_not_the_code():
    assert run(f"itemTitle({js(IT)}, 'TEST Model 01')") == "TEST Model 01 — Black، مقاس S"
    assert run("itemTitle({item_code: 'X', item_name: 'طرحة', attributes: {'لون': 'بيج'}}, null)") == "طرحة — بيج"
    assert run("itemTitle({item_code: 'X'}, null)") == "X"


def test_the_copy_holds_everything_the_design_lists():
    rc = dict(RC, sums=run("rcTotals([{price: 450, unit: 432, qty: 1}, {price: 620, unit: 600, qty: 1}, {price: 120, unit: 120, qty: 2}], 1250, 1250)"))
    html = run(f"receiptHtml({js(rc)})")
    for x in ("سارة", "01000000001", "شارع النخيل", "بلوزة ساتان — كحلي، مقاس M", "<s>450</s>", "432", "خصم 4%", "قبل الخصم", "1,310",
              "خصم القطع", "-38", "خصم الفاتورة", "-22", "1,250", "كاش", "700", "فيزا", "550", "البيّاع: منى", "البيّاع: أحمد",
              "رقم التسجيل الضريبي TEST-000-000-000", "سجل تجاري TEST-CR-00000", "TEST عنوان تجريبي", "تليفون 000-0000-000"):
        assert x in html, x
    assert "TEST-M01" not in html and "تقريب" not in html
    assert html.index("rc-legal") > html.index("rc-foot")                                    # one small line at the foot


def test_change_and_credit_on_the_copy():
    html = run(f"receiptHtml({js(dict(RC, change=50, payments=[{'label': 'كاش', 'amount': 1300}]))})")
    assert "الباقي للعميل" in html and "50" in html
    html = run(f"receiptHtml({js(dict(RC, unpaid=250, payments=[{'label': 'كاش', 'amount': 1000}]))})")
    assert "المتبقي آجل على العميل" in html and "250" in html


def test_an_empty_legal_setting_prints_nothing():
    assert run("legalParts({})") == [] and run("legalParts(null)") == []
    assert run("legalParts({tax_number: ' ', phone: '000-0000-000'})") == ["تليفون 000-0000-000"]
    html = run(f"receiptHtml({js(dict(RC, legal={}))})")
    assert "rc-legal" not in html and "رقم التسجيل الضريبي" not in html and "سجل تجاري" not in html


def test_totals_of_the_copy_add_up():
    t = run("rcTotals([{price: 450, unit: 432, qty: 1}, {price: 620, unit: 600, qty: 1}, {price: 120, unit: 120, qty: 2}], 1250, 1250)")
    assert t == {"list": 1310, "lineDisc": 38, "invDisc": 22, "rounding": 0, "total": 1250}
    t = run("rcTotals([{price: 333, unit: 319.68, qty: 1}], 319.68, 320)")
    assert t == {"list": 333, "lineDisc": 13.32, "invDisc": 0, "rounding": 0.32, "total": 320}


def test_optional_address_field_on_the_sale_our_side_only():
    fx = json.loads((APP / "fixtures/custom_field.json").read_text(encoding="utf-8"))
    f = {(x["dt"], x["fieldname"]): x for x in fx}
    a = f[("Sales Invoice", "paris_customer_address")]
    assert a["fieldtype"] == "Small Text" and a["module"] == "PARIS ERP" and not a.get("reqd")
    cr = f[("Company", "paris_commercial_register")]
    assert cr["fieldtype"] == "Data" and cr["module"] == "PARIS ERP"
    bs = _py("_build_and_submit")
    assert '"paris_customer_address": _address(data)' in bs
    assert '"paris_customer_address": _address(entry)' in _py("_review_draft")
    ad = _py("_address")
    assert "[:300]" in ad and "strip()" in ad
    assert "customer_address" in _fn("buildPayload")
    oc = _fn("openCustomer")
    assert "pp-cust-addr" in oc and "اختياري" in oc


def test_legal_values_come_from_settings_and_go_offline_with_the_bootstrap():
    bs = _py("bootstrap")
    assert '"legal": _legal(profile)' in bs
    lg = _py("_legal")
    for x in ('"Company"', '"tax_id"', '"paris_commercial_register"', '"Warehouse"', "address_line_1", "phone_no", "has_field"):
        assert x in lg, x
    s = page()
    assert "S.boot.legal" in _fn("fillReceipt") or "legal: (S.boot && S.boot.legal)" in s
    # the bootstrap is cached in IndexedDB (applyBoot / DB.set): the legal line is there offline too
    assert "DB.set(S.cacheKey, { saved_at: nowStr(), data: fresh })" in s


def test_lab_values_are_clearly_invented():
    seed = (ROOT / "lab/lab_seed.py").read_text(encoding="utf-8")
    ls = seed[seed.index("def legal_settings("):seed.index("\n\n\n", seed.index("def legal_settings("))]
    for v in re.findall(r'"(TEST[^"]*)"', ls):
        assert v.startswith("TEST")
    assert "tax_id" in ls and "paris_commercial_register" in ls and "address_line_1" in ls and "phone_no" in ls
    assert re.search(r"^\s+legal_settings\(\)", seed, re.M)
    phones = re.findall(r'phone_no["\']?\s*[:=]\s*f?"([^"]+)"', ls)
    assert phones and all(p.startswith("000-") for p in phones), phones      # not a number anybody could own


def test_receipt_equals_the_saved_invoice_online():
    rs = _py("_response")
    for x in ('"items"', '"payments"', '"rounding_adjustment"', '"net_grand_total"', '"customer_address"', "paris_line_discount", "paris_sales_person"):
        assert x in rs, x
    rf = _fn("rcFromSale")
    assert "res.items" in rf and "rcTotals(" in rf and "res.net_grand_total" in rf


def test_return_exchange_copies_and_reprints():
    s = page()
    assert 'id="pp-ret-print"' in s and 'id="pp-ex-print"' in s and 'id="pp-reprint-btn"' in s
    assert "lastReceiptKey" in s and "printReceipt(" in _fn("openReturn") and "printReceipt(" in s[s.index("async function afterExchange("):]
    fr = _fn("fillReceipt")
    assert "receiptHtml(" in fr


def test_receipt_view_on_the_screen():
    sd = _fn("showDone")
    assert "pp-done-view" in sd and "receiptHtml(" in sd


def test_whatsapp_still_only_queues():
    assert "def _queue_whatsapp(" in POS and "requests." not in POS and "urllib" not in POS
