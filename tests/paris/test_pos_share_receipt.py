"""Selling from the phone, step 2: printing from the phone (owner 26 Dec). A phone has no receipt printer plugged into it, so the customer's
copy also becomes a PICTURE drawn on the phone itself (a canvas, no library, offline too) that the cashier sends with the phone's own share
sheet: to the customer on WhatsApp, or to the printer's own app (most small Bluetooth receipt printers take a picture from the share sheet).
Nothing is sent by the program: the cashier picks where it goes. The picture holds what the paper copy holds (receiptRows, the same rc),
at the paper's width (80 mm = 576 dots, 58 mm = 384). A phone that cannot share files saves the picture instead."""
import json

from pos_pure_js import page, run

RC = {"shop": "PARIS Beni Mazar", "kindLabel": "فاتورة بيع", "number": "ACC-SINV-2026-00042", "date": "2026-12-29 20:10", "cashier": "Mona",
      "invoice": "ACC-SINV-2026-00042", "customer": {"name": "Sara", "phone": "01000000000"},
      "lines": [{"title": "جاكيت أسود L", "qty": 1, "price": 500, "unit": 450, "discText": "خصم 10%", "sp": "Hoda"},
                {"title": "بلوزة", "qty": 2, "price": 200, "unit": 200, "sp": "Hoda"}],
      "sums": {"list": 900, "lineDisc": 50}, "total": 850, "totalLabel": "الإجمالي",
      "payments": [{"label": "نقدي", "amount": 900}], "change": 50,
      "receipt": {"width": "80", "policy": "الاستبدال خلال 14 يوم"}, "legal": {"tax_number": "123"}}


def rows(rc):
    return run(f"receiptRows({json.dumps(rc, ensure_ascii=False)})")


def test_the_picture_holds_what_the_paper_holds():
    r = rows(RC)
    text = json.dumps(r, ensure_ascii=False)
    for want in ("PARIS", "PARIS Beni Mazar", "فاتورة بيع", "ACC-SINV-2026-00042", "Sara", "جاكيت أسود L", "خصم 10%", "بلوزة", "الإجمالي", "850",
                 "نقدي", "900", "الباقي للعميل", "50", "البيّاع: Hoda", "شكرًا لزيارتكم", "الاستبدال خلال 14 يوم",
                 "رقم التسجيل الضريبي 123", "بدل 500"):
        assert want in text, want
    bc = [x for x in r if x.get("kind") == "barcode"]
    assert bc and bc[0]["text"] == "2026-00042"        # the same code the paper prints (the series' fixed start left out)


def test_lines_and_totals_are_pairs():
    r = rows(RC)
    pairs = [(x["a"], x["b"]) for x in r if x.get("kind") == "pair"]
    assert ("الإجمالي", "850") in pairs and ("الباقي للعميل", "50") in pairs
    assert any(a.startswith("جاكيت أسود L") and "450" in b for a, b in pairs)


def test_the_paper_width():
    assert run(f"receiptPictureWidth({json.dumps(RC['receipt'])})") == 576
    assert run('receiptPictureWidth({"width": "58"})') == 384


def test_sharing_is_the_cashiers_choice_and_works_offline():
    js = page()
    f = js[js.index("async function shareReceipt("):]
    f = f[:f.index("\n\t}\n") + 3]
    assert "navigator.canShare" in f and "navigator.share(" in f and "new File(" in f and "image/png" in f
    assert 'direction = "rtl"' in js[js.index("function drawReceipt("):]
    assert "download" in f                                   # a phone that cannot share files saves the picture
    assert "pos(" not in f and "frappe.call" not in f and "frappe.xcall" not in f      # drawn and shared on the phone: no server call
    assert "AbortError" in f                                 # the cashier closing the share sheet is no error
    for b in ("pp-done-share", "pp-ret-share", "pp-ex-share"):
        assert f'id="{b}"' in js, b


def test_the_browser_check_draws_the_picture():
    import pathlib
    e2e = (pathlib.Path(__file__).resolve().parent / "pos_ui_e2e.py").read_text(encoding="utf-8")
    assert "U18h_receipt_picture" in e2e and "receiptPicture" in page()


def _fn(js, sig):
    f = js[js.index(sig):]
    return f[:f.index("\n\t}\n") + 3]


def test_review_1_fixes():
    js = page()
    # 1: the picture gets what the paper gets from the settings (shop, legal line, paper width, policy), for a sale, a return and an exchange
    pr = _fn(js, "function paperRc(")
    assert "S.boot.receipt" in pr and "S.boot.legal" in pr and "S.boot.profile" in pr
    assert "paperRc(rc)" in _fn(js, "function fillReceipt(") and "paperRc(rc)" in _fn(js, "async function shareReceipt(")
    # 2: an amount too wide for the line goes under the name; a word wider than the line is split
    d = _fn(js, "function drawReceipt(")
    assert "measureText(r.b)" in d and "under" in d and "splitWord" in d
    # 3: bars of at least 2 dots, with their quiet zones, or the number alone
    assert "m >= 2" in d and "10 * m" in d
    # 4: a second tap shares the picture already made (iOS Safari wants share() straight in the tap)
    sh = _fn(js, "async function shareReceipt(")
    assert "S.sharePic" in sh and "NotAllowedError" in sh
    # 8: the saved picture's link lives long enough, the canvas is freed
    assert "60000" in sh and "cv.width = 0" in sh


def test_a_phone_alone_and_a_return_line_read_like_the_paper():
    r = rows(dict(RC, customer={"phone": "01000000000"}, lines=[{"title": "بلوزة", "qty": 1, "price": 200, "unit": 200, "back": 1}]))
    text = json.dumps(r, ensure_ascii=False)
    assert "العميل:" not in text and "01000000000" in text and "مرتجع" in text
