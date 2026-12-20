"""MIG-1: FAKE Sahl-like export files for trials on a COPY (never real data). The same bytes are kept in tests/fixtures/mig1 (regenerate with
`python3 -m paris_erp.migration.fake_sahl tests/fixtures/mig1` from apps/paris_erp, or `python3 apps/paris_erp/paris_erp/migration/fake_sahl.py <folder>`).

Two branches, BR1 and BR2, each with its own Sahl (as in the shops: every branch runs its own separate Sahl). The files cover: codes with leading
zeros, Arabic names, a model with sizes and colours, seasons, retail / wholesale / cost prices, a duplicate code, a bad number, an unknown season,
the same item in two branches (identical once, different once), customers with a debit and a credit balance (one file with a signed balance, one
with debit / credit columns), a formula-looking name, suppliers with a negative balance and a bad number, negative / zero / unknown / duplicate stock
rows, a Sahl value that disagrees with qty x cost, and open invoices with a return, a draft, a cancelled invoice and an unknown status.

`suffix` (runtime trials only) is appended to every code, model, party name and invoice number (and, without its dash, to barcodes) so the trial can
run again on the same copy; it is appended at the END, so leading zeros stay leading."""
import csv
import io
import os
import sys

FAKE_CONFIG = {
    "batch": "FAKE-MIG1",
    "cutover_date": "2026-12-31",
    "sources": {"BR1": {"warehouse": "MIG1 BR1 - T", "label": "فرع تجربة 1"}, "BR2": {"warehouse": "MIG1 BR2 - T", "label": "فرع تجربة 2"}},
    "price_lists": {"retail": "Standard Selling", "wholesale": "PARIS Wholesale"},
    "create_missing_price_lists": False,
    "uom_map": {"قطعة": "Nos"},
    "default_uom": "Nos",
    "season_map": {},
}

ITEM_HEAD = ["كود الصنف", "اسم الصنف", "كود الموديل", "المقاس", "اللون", "الموسم", "المجموعة", "الوحدة", "الباركود", "سعر البيع", "سعر الجملة", "سعر التكلفة"]


def _csv(rows):
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\r\n")
    for r in rows:
        w.writerow(r)
    return out.getvalue().encode("utf-8-sig")


def make_files(suffix=""):
    """{file name: bytes}. File names follow the documented layout <kind>__<BRANCH>.csv."""
    s = suffix or ""
    b = s.replace("-", "")

    def c(x):
        return x + s if x else x

    def bc(x):
        return x + b if x else x

    def item(code, name, model, size, color, season, group, uom, barcode, retail, wholesale, cost):
        return [c(code), name, c(model), size, color, season, group, uom, bc(barcode), retail, wholesale, cost]

    items_br1 = [ITEM_HEAD,
                 item("00123", "بلوزة قطن سادة", "", "", "", "صيفي 2026", "بلوزات", "قطعة", "6221000001230", "350", "280", "200"),
                 item("00450-S", "فستان سهرة أسود مقاس S", "M-0450", "S", "أسود", "شتوي 2026", "فساتين", "قطعة", "6221000004501", "1200", "950", "700"),
                 item("00450-M", "فستان سهرة أسود مقاس M", "M-0450", "M", "أسود", "شتوي 2026", "فساتين", "قطعة", "6221000004502", "1200", "950", "700"),
                 item("00450-L", "فستان سهرة أسود مقاس L", "M-0450", "L", "أسود", "شتوي 2026", "فساتين", "قطعة", "6221000004503", "1200", "950", "700"),
                 item("00777", "جاكيت جينز", "", "", "", "شتوي 2025", "جواكت", "قطعة", "6221000007770", "900", "700", "500"),
                 item("00777", "جاكيت جلد", "", "", "", "شتوي 2025", "جواكت", "قطعة", "6221000007771", "1500", "1200", "900"),
                 item("00888", "طرحة شيفون", "", "", "", "خريف", "اكسسوار", "قطعة", "", "١٢abc", "50", "30"),
                 item("00999", "شنطة يد", "", "", "", "صيفي 2026", "اكسسوار", "قطعة", "6221000009990", "450", "380", "250"),
                 item("0100", "بنطلون قماش مقاس 40", "", "", "", "", "بناطيل", "قطعة", "6221000001000", "400", "320", "220")]
    items_br2 = [ITEM_HEAD,
                 item("00123", "بلوزة قطن سادة", "", "", "", "صيفي 2026", "بلوزات", "قطعة", "6221000001230", "350", "280", "200"),
                 item("00999", "شنطة يد", "", "", "", "صيفي 2026", "اكسسوار", "قطعة", "6221000009990", "470", "380", "250")]
    customers_br1 = [["كود العميل", "اسم العميل", "الموبايل", "الرصيد", "حد الائتمان"],
                     [c("0001"), "عميل جملة - مدام سعاد" + s, "01001234567", "1500", "5000"],
                     [c("0002"), "عميلة - هبة" + s, "01112223334", "-250", ""],
                     [c("0003"), "عميل محل الحسين" + s, "", "0", ""],
                     [c("0004"), '=HYPERLINK("http://example.invalid")' + s, "", "10", ""]]
    customers_br2 = [["كود العميل", "اسم العميل", "مدين", "دائن"],
                     [c("0001"), "عميل جملة - مدام سعاد" + s, "300", "0"],
                     [c("0005"), "عميل نقدي" + s, "0", "75"]]
    suppliers_br1 = [["كود المورد", "اسم المورد", "الموبايل", "الرصيد"],
                     [c("001"), "مصنع بيلا" + s, "01000000001", "25000"],
                     [c("002"), "مورد خامات" + s, "", "-1200"],
                     [c("003"), "مورد اكسسوار" + s, "", "abc"]]
    stock_head = ["كود الصنف", "اسم الصنف", "الكمية", "سعر التكلفة", "القيمة"]
    stock_br1 = [stock_head,
                 [c("00123"), "بلوزة قطن سادة", "10", "200", "2000"],
                 [c("00450-S"), "فستان سهرة أسود مقاس S", "3", "700", "2100"],
                 [c("00450-M"), "فستان سهرة أسود مقاس M", "5", "700", "3500"],
                 [c("00450-L"), "فستان سهرة أسود مقاس L", "-2", "700", "-1400"],
                 [c("00777"), "جاكيت جينز", "4", "500", "2000"],
                 [c("0100"), "بنطلون قماش مقاس 40", "0", "220", "0"],
                 [c("05555"), "صنف غير معروف", "1", "100", "100"]]
    stock_br2 = [stock_head,
                 [c("00123"), "بلوزة قطن سادة", "7", "200", "1400"],
                 [c("0100"), "بنطلون قماش مقاس 40", "6", "220", "1320"],
                 [c("0100"), "بنطلون قماش مقاس 40", "2", "220", "440"],
                 [c("00999"), "شنطة يد", "3", "250", "750"],
                 [c("00450-S"), "فستان سهرة أسود مقاس S", "1", "700", "650"]]
    open_br1 = [["رقم الفاتورة", "النوع", "الحالة", "كود الطرف", "التاريخ", "الباقي"],
                [c("S-1001"), "بيع", "مرحلة", c("0001"), "20/11/2026", "1000"],
                [c("S-1002"), "بيع", "مرحلة", c("0001"), "01/12/2026", "700"],
                [c("SR-0005"), "مرتجع بيع", "مرحلة", c("0001"), "05/12/2026", "200"],
                [c("S-1003"), "بيع", "مسودة", c("0002"), "06/12/2026", "500"],
                [c("S-1004"), "بيع", "ملغاة", c("0001"), "07/12/2026", "900"],
                [c("P-2001"), "شراء", "مرحلة", c("001"), "10/12/2026", "26000"],
                [c("S-1005"), "بيع", "معلقة؟", c("0003"), "11/12/2026", "50"]]
    return {"items__BR1.csv": _csv(items_br1), "items__BR2.csv": _csv(items_br2),
            "customers__BR1.csv": _csv(customers_br1), "customers__BR2.csv": _csv(customers_br2),
            "suppliers__BR1.csv": _csv(suppliers_br1),
            "stock__BR1.csv": _csv(stock_br1), "stock__BR2.csv": _csv(stock_br2),
            "open_invoices__BR1.csv": _csv(open_br1)}


def write_fixtures(folder):
    os.makedirs(folder, exist_ok=True)
    for name, data in make_files().items():
        with open(os.path.join(folder, name), "wb") as f:
            f.write(data)


if __name__ == "__main__":
    write_fixtures(sys.argv[1] if len(sys.argv) > 1 else "tests/fixtures/mig1")
