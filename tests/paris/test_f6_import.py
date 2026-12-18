"""F6 / G11 / D-080: data import (Sahl or any program). Pure-Python tests of paris_erp/import_logic.py (no Frappe, no third-party package).
FAKE data only. Run: python3 -m pytest -q tests/paris/test_f6_import.py"""
import io
import pathlib
import sys
import zipfile

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"))
from paris_erp import import_logic as L  # noqa: E402


# ---------------------------------------------------------------- reading files
def test_xlsx_roundtrip_text_numbers_arabic_and_xml_chars():
    data = L.write_xlsx([["code", "name", "price"], ["A1", "قميص <b> & \"x\"", 12.5], ["A2", "Shirt", 7]])
    headers, rows = L.read_table(data, "stock.xlsx")
    assert headers == ["code", "name", "price"]
    assert rows == [["A1", 'قميص <b> & "x"', "12.5"], ["A2", "Shirt", "7"]]


def test_xlsx_reads_shared_strings_and_inline_strings_like_excel_writes_them():
    z = io.BytesIO()
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("[Content_Types].xml", "<Types/>")
        f.writestr("xl/workbook.xml", '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="S" sheetId="1" r:id="rId1"/></sheets></workbook>')
        f.writestr("xl/_rels/workbook.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>')
        f.writestr("xl/sharedStrings.xml", '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><si><t>code</t></si><si><r><t>Rich </t></r><r><t>text</t></r></si></sst>')
        f.writestr("xl/worksheets/sheet1.xml", '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
                   '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="C1" t="inlineStr"><is><t>third</t></is></c></row>'
                   '<row r="2"><c r="A2" t="s"><v>1</v></c><c r="B2"><v>3.0</v></c><c r="C2"><v>1E-2</v></c></row></sheetData></worksheet>')
    headers, rows = L.read_table(z.getvalue(), "x.xlsx")
    assert headers == ["code", "", "third"]            # a gap column keeps its place
    assert rows == [["Rich text", "3", "0.01"]]


def test_csv_utf8_bom_and_semicolon_and_cp1256():
    assert L.read_table("﻿code,name\nA1,قميص\n".encode("utf-8"), "a.csv") == (["code", "name"], [["A1", "قميص"]])
    assert L.read_table(b"code;name\nA1;x\n", "a.csv") == (["code", "name"], [["A1", "x"]])
    h, r = L.read_table("code,name\nA1,قميص\n".encode("cp1256"), "a.csv")
    assert r == [["A1", "قميص"]]


def test_blank_rows_dropped_and_duplicate_headers_refused():
    h, r = L.read_table(b"a,b\n1,2\n,\n\n3,4\n", "a.csv")
    assert r == [["1", "2"], ["3", "4"]]
    with pytest.raises(L.ImportFileError):
        L.read_table(b"a,a\n1,2\n", "a.csv")


def test_bad_files_refused():
    for data, name in ((b"", "a.csv"), (b"x", "a.xls"), (b"not a zip", "a.xlsx"), (b"a,b\n1,2\n", "a.exe")):
        with pytest.raises(L.ImportFileError):
            L.read_table(data, name)


def test_xlsx_entity_bomb_and_zip_bomb_refused():
    z = io.BytesIO()
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("xl/workbook.xml", '<!DOCTYPE x [<!ENTITY a "aaaa">]><workbook/>')
    with pytest.raises(L.ImportFileError):
        L.read_table(z.getvalue(), "x.xlsx")
    z = io.BytesIO()
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as f:
        f.writestr("xl/worksheets/sheet1.xml", "<worksheet>" + " " * (L.MAX_XML_BYTES + 10) + "</worksheet>")
    with pytest.raises(L.ImportFileError):
        L.read_table(z.getvalue(), "x.xlsx")


def test_row_limit():
    big = "a\n" + "1\n" * (L.MAX_ROWS + 1)
    with pytest.raises(L.ImportFileError):
        L.read_table(big.encode(), "a.csv")


# ---------------------------------------------------------------- values
@pytest.mark.parametrize("text,value", [("12", 12.0), ("1,234.50", 1234.5), ("1.234,50", 1234.5), ("12,5", 12.5), ("1,234", 1234.0), ("١٢٣٫٥", 123.5),
                                         ("  7 ", 7.0), ("-3", -3.0), ("1E2", 100.0), ("", None), (" ", None)])
def test_parse_number(text, value):
    assert L.parse_number(text) == value


@pytest.mark.parametrize("bad", ["abc", "1.2.3", "nan", "inf", "-inf", "1e999", "12 EGP"])
def test_parse_number_rejects(bad):
    with pytest.raises(ValueError):
        L.parse_number(bad)


def test_parse_date():
    assert L.parse_date("2026-03-09") == "2026-03-09"
    assert L.parse_date("09/03/2026") == "2026-03-09"          # day first (Egypt)
    assert L.parse_date("46090") == "2026-03-09"               # Excel serial (test fixed: my first expected value was a miscount; 1899-12-30 + 46090 days)
    assert L.parse_date("") is None
    with pytest.raises(ValueError):
        L.parse_date("31/02/2026")


# ---------------------------------------------------------------- mapping and presets
def test_targets_cover_the_owner_list():
    assert set(L.TARGETS) == {"item", "customer", "supplier", "opening_stock", "purchase_lines"}
    assert {"barcode", "variant_of", "size", "color", "season", "selling_price"} <= set(L.TARGETS["item"]["fields"])
    assert {"opening_balance", "credit_limit"} <= set(L.TARGETS["customer"]["fields"])
    assert "opening_balance" in L.TARGETS["supplier"]["fields"]
    assert {"item_code", "branch", "qty"} <= set(L.TARGETS["opening_stock"]["required"])


def test_sahl_preset_is_marked_unconfirmed_and_maps_typical_columns():
    p = L.PRESETS["Sahl"]
    assert p["confirmed"] is False and "confirmed against a real Sahl export" in p["note"]
    m = L.auto_map("item", ["كود الصنف", "اسم الصنف", "الباركود", "سعر البيع", "الموسم"], p)
    assert m["item_code"] == "كود الصنف" and m["barcode"] == "الباركود" and m["selling_price"] == "سعر البيع" and m["season"] == "الموسم"
    m = L.auto_map("customer", ["Customer Name", "Mobile", "Balance", "Credit Limit"], p)
    assert m == {"customer_name": "Customer Name", "mobile": "Mobile", "opening_balance": "Balance", "credit_limit": "Credit Limit"}


def test_auto_map_ignores_case_spaces_underscores_and_never_maps_one_header_twice():
    m = L.auto_map("item", ["ITEM CODE", "item_name", "Barcode"], L.PRESETS["Sahl"])
    assert m["item_code"] == "ITEM CODE" and m["item_name"] == "item_name"
    assert len(set(m.values())) == len(m)


def test_check_mapping():
    h = ["code", "name", "qty"]
    assert L.check_mapping("opening_stock", {"item_code": "code", "qty": "qty", "branch": "nope"}, h) == [
        ("branch", "HEADER_NOT_IN_FILE")]
    errs = dict(L.check_mapping("item", {"item_name": "name"}, h))
    assert errs["item_code"] == "REQUIRED_NOT_MAPPED"
    assert ("zzz", "UNKNOWN_FIELD") in L.check_mapping("item", {"item_code": "code", "item_name": "name", "zzz": "qty"}, h)
    assert L.check_mapping("item", {"item_code": "code", "item_name": "name"}, h) == []
    assert ("item_name", "HEADER_USED_TWICE") in L.check_mapping("item", {"item_code": "code", "item_name": "code"}, h)


def test_apply_mapping_gives_numbered_records_and_reports_bad_values():
    headers = ["code", "name", "price", "qty"]
    rows = [["A1", "Shirt", "10", "5"], ["A2", "Pants", "x", "2"]]
    recs, errs = L.apply_mapping("item", headers, rows, {"item_code": "code", "item_name": "name", "selling_price": "price"})
    assert recs[0]["_row"] == 2 and recs[0]["selling_price"] == 10.0 and recs[1]["_row"] == 3
    assert [(e["row"], e["field"], e["code"]) for e in errs] == [(3, "selling_price", "BAD_NUMBER")]
    assert "qty" not in recs[0]                                     # unmapped columns are not imported


def test_formula_like_text_is_refused_in_text_fields():
    recs, errs = L.apply_mapping("customer", ["n"], [["=HYPERLINK(\"http://x\")"], ["+20100"], ["@SUM(A1)"], ["Ali"]], {"customer_name": "n"})
    assert sorted(e["row"] for e in errs if e["code"] == "FORMULA_TEXT") == [2, 3, 4]
    assert [r["customer_name"] for r in recs if "customer_name" in r and not r.get("_bad")] == ["Ali"]


def test_phone_and_codes_accept_a_leading_plus_digit_or_zero():
    recs, errs = L.apply_mapping("customer", ["n", "m"], [["Ali", "+201001234567"], ["Sara", "01001234567"]], {"customer_name": "n", "mobile": "m"})
    assert not errs and recs[0]["mobile"] == "+201001234567"


# ---------------------------------------------------------------- validation report
def item(row, code, name="N", **kw):
    return dict({"_row": row, "item_code": code, "item_name": name}, **kw)


def codes(rep, level="errors"):
    return sorted((e["code"], e["row"]) for e in rep[level])


def test_items_duplicates_missing_barcodes_and_existing():
    recs = [item(2, "A1", barcode="111"), item(3, "A1", barcode="222"), item(4, "A2"), item(5, "A3", barcode="111"), item(6, "A4", barcode="999")]
    rep = L.validate("item", recs, existing={"item_code": {"A4"}, "barcode": {"999"}})
    assert ("DUPLICATE_IN_FILE", 3) in codes(rep)
    assert ("DUPLICATE_BARCODE", 5) in codes(rep)
    assert ("DUPLICATE_EXISTING", 6) in codes(rep)
    assert ("BARCODE_EXISTS", 6) in codes(rep)
    assert ("MISSING_BARCODE", 4) in codes(rep, "warnings")
    assert rep["ok"] is False and rep["counts"]["rows"] == 5


def test_item_multiple_barcodes_split_and_checked():
    rep = L.validate("item", [item(2, "A1", barcode="111; 222"), item(3, "A2", barcode="222")], existing={})
    assert ("DUPLICATE_BARCODE", 3) in codes(rep)
    assert L.split_barcodes("111; 222,333 ") == ["111", "222", "333"]
    assert ("BAD_BARCODE", 2) in codes(L.validate("item", [item(2, "A1", barcode="12 3<")], existing={}))


def test_item_prices_and_variants():
    rep = L.validate("item", [item(2, "A1", selling_price=-1), item(3, "A1-S", variant_of="A1", size="S"), item(4, "A1-X", variant_of="A1")], existing={})
    assert ("NEGATIVE_PRICE", 2) in codes(rep)
    assert ("VARIANT_NEEDS_ATTRIBUTE", 4) in codes(rep)
    assert not [e for e in rep["errors"] if e["row"] == 3]         # template A1 is in the file; variant row 3 is fine


def test_a_clean_item_file_is_ok():
    rep = L.validate("item", [item(2, "A1", barcode="111"), item(3, "A2", barcode="222")], existing={})
    assert rep["ok"] is True and rep["errors"] == [] and rep["warnings"] == []


def test_customers_and_suppliers_balances_and_limits():
    c = [{"_row": 2, "customer_name": "Ali", "opening_balance": 100.0, "credit_limit": 500.0},
         {"_row": 3, "customer_name": "ali ", "credit_limit": -5.0},
         {"_row": 4, "customer_name": "Bo", "opening_balance": -40.0},
         {"_row": 5, "customer_name": "Cy", "opening_balance": 900.0, "credit_limit": 500.0}]
    rep = L.validate("customer", c, existing={"customer_name": {"cy"}})
    assert ("DUPLICATE_IN_FILE", 3) in codes(rep)                  # names compare case-insensitively, trimmed
    assert ("NEGATIVE_CREDIT_LIMIT", 3) in codes(rep)
    assert ("DUPLICATE_EXISTING", 5) in codes(rep)
    assert ("NEGATIVE_BALANCE", 4) in codes(rep, "warnings")       # a credit balance in the customer's favour: shown, not blocked
    assert ("OVER_CREDIT_LIMIT", 5) in codes(rep, "warnings")
    rep = L.validate("supplier", [{"_row": 2, "supplier_name": "S1", "opening_balance": 5.0}, {"_row": 3, "supplier_name": "S1"}], existing={})
    assert ("DUPLICATE_IN_FILE", 3) in codes(rep)


def test_opening_stock_negative_fraction_unknown_branch_and_unknown_item():
    recs = [{"_row": 2, "item_code": "A1", "branch": "B1", "qty": -2.0},
            {"_row": 3, "item_code": "A1", "branch": "B9", "qty": 1.0},
            {"_row": 4, "item_code": "ZZ", "branch": "B1", "qty": 1.0},
            {"_row": 5, "item_code": "A1", "branch": "B1", "qty": 1.5},
            {"_row": 6, "item_code": "A1", "branch": "B1", "qty": 2.0}]
    rep = L.validate("opening_stock", recs, existing={"item_code": {"A1"}, "branch": {"B1"}})
    c = codes(rep)
    assert ("NEGATIVE_STOCK", 2) in c and ("UNKNOWN_BRANCH", 3) in c and ("UNKNOWN_ITEM", 4) in c and ("FRACTIONAL_QTY", 5) in c
    assert ("DUPLICATE_IN_FILE", 6) in c                           # same item + branch twice
    assert rep["ok"] is False


def test_opening_stock_item_defined_in_the_same_import_is_known():
    recs = [{"_row": 2, "item_code": "NEW", "branch": "B1", "qty": 1.0}]
    assert L.validate("opening_stock", recs, existing={"item_code": set(), "branch": {"B1"}}, also_importing={"NEW"})["ok"]


def test_zero_stock_row_is_a_warning_only():
    rep = L.validate("opening_stock", [{"_row": 2, "item_code": "A1", "branch": "B1", "qty": 0.0}], existing={"item_code": {"A1"}, "branch": {"B1"}})
    assert rep["ok"] and ("ZERO_QTY", 2) in codes(rep, "warnings")


def test_report_is_capped_but_counts_stay_exact():
    recs = [item(i + 2, "A1") for i in range(L.MAX_REPORT_LINES + 50)]
    rep = L.validate("item", recs, existing={})
    assert len(rep["errors"]) == L.MAX_REPORT_LINES and rep["counts"]["errors"] == L.MAX_REPORT_LINES + 49 and rep["truncated"] is True


# ---------------------------------------------------------------- FIFO opening lots (D-F10)
def stock(item, branch, qty, cost=None):
    return {"item_code": item, "branch": branch, "qty": float(qty), "cost": cost}


def inv(item, no, date, qty, rate, supplier="S1", season=None):
    return {"item_code": item, "invoice_no": no, "invoice_date": date, "qty": float(qty), "rate": rate, "supplier": supplier, "season": season}


def per(lots, key):
    out = {}
    for lot in lots:
        out[key(lot)] = out.get(key(lot), 0) + lot["qty"]
    return out


def test_lots_walk_invoices_newest_first_and_stop_when_covered():
    lots = L.plan_opening_lots([stock("A1", "B1", 10)], [inv("A1", "I1", "2026-01-01", 8, 50), inv("A1", "I2", "2026-02-01", 6, 60), inv("A1", "I3", "2026-03-01", 5, 70)])
    assert [(x["invoice_no"], x["qty"], x["rate"]) for x in lots] == [("I3", 5.0, 70), ("I2", 5.0, 60)]     # I2 only partly: 5 of 6
    assert not any(x["unknown"] for x in lots)


def test_lots_keep_branch_totals_exact_with_pro_rata_split_in_whole_pieces():
    s = [stock("A1", "B1", 7), stock("A1", "B2", 5), stock("A1", "B3", 3)]
    lots = L.plan_opening_lots(s, [inv("A1", "I1", "2026-01-01", 9, 10), inv("A1", "I2", "2026-02-01", 4, 20), inv("A1", "I3", "2026-03-01", 4, 30)])
    assert per(lots, lambda x: x["branch"]) == {"B1": 7, "B2": 5, "B3": 3}
    assert per(lots, lambda x: x["invoice_no"]) == {"I3": 4, "I2": 4, "I1": 7}
    assert all(x["qty"] == int(x["qty"]) and x["qty"] > 0 for x in lots)
    # deterministic: the same input gives the same lots
    assert lots == L.plan_opening_lots(s, [inv("A1", "I1", "2026-01-01", 9, 10), inv("A1", "I2", "2026-02-01", 4, 20), inv("A1", "I3", "2026-03-01", 4, 30)])


def test_not_enough_invoices_leaves_an_unknown_lot_excluded_from_claims():
    lots = L.plan_opening_lots([stock("A1", "B1", 6, cost=40.0)], [inv("A1", "I1", "2026-01-01", 4, 50)])
    unknown = [x for x in lots if x["unknown"]]
    assert len(unknown) == 1 and unknown[0]["qty"] == 2 and unknown[0]["supplier"] == "UNKNOWN" and unknown[0]["rate"] == 40.0 and unknown[0]["claimable"] is False
    assert [x for x in lots if not x["unknown"]][0]["claimable"] is True


def test_no_invoices_at_all_one_unknown_lot_per_branch_and_zero_rate_when_no_cost():
    lots = L.plan_opening_lots([stock("A1", "B1", 3), stock("A1", "B2", 2)], [])
    assert sorted((x["branch"], x["qty"], x["rate"], x["unknown"]) for x in lots) == [("B1", 3, 0.0, True), ("B2", 2, 0.0, True)]


def test_more_invoice_quantity_than_stock_and_other_items_are_untouched():
    lots = L.plan_opening_lots([stock("A1", "B1", 2)], [inv("A1", "I1", "2026-01-01", 50, 5), inv("A2", "X", "2026-01-01", 50, 5)])
    assert [(x["item_code"], x["qty"]) for x in lots] == [("A1", 2)]


def test_zero_and_negative_stock_make_no_lot():
    assert L.plan_opening_lots([stock("A1", "B1", 0), stock("A2", "B1", -3)], []) == []


def test_lot_invariant_checker():
    s = [stock("A1", "B1", 4), stock("A1", "B2", 1)]
    lots = L.plan_opening_lots(s, [inv("A1", "I1", "2026-01-01", 5, 9)])
    assert L.lots_match_counts(s, lots) == []
    lots[0]["qty"] += 1
    assert L.lots_match_counts(s, lots)


# ---------------------------------------------------------------- items with variants
def test_plan_items_makes_templates_for_variants_and_collects_attributes():
    recs = [item(2, "T1-S", "Tee S", variant_of="T1", size="S", color="Red"), item(3, "T1-M", "Tee M", variant_of="T1", size="M", color="Red"), item(4, "P1", "Plain")]
    plan = L.plan_items(recs)
    assert [t["item_code"] for t in plan["templates"]] == ["T1"] and plan["templates"][0]["attributes"] == ["Size", "Color"]
    assert plan["attribute_values"] == {"Size": ["S", "M"], "Color": ["Red"]}
    assert [i["item_code"] for i in plan["variants"]] == ["T1-S", "T1-M"] and [i["item_code"] for i in plan["simple"]] == ["P1"]


def test_plan_items_uses_template_row_when_the_file_has_one():
    recs = [item(2, "T1", "Tee", season="Summer 2026"), item(3, "T1-S", "Tee S", variant_of="T1", size="S")]
    plan = L.plan_items(recs)
    assert plan["templates"][0]["item_name"] == "Tee" and [i["item_code"] for i in plan["simple"]] == []


# ---------------------------------------------------------------- run safety rules
def test_may_import_rules():
    ok = dict(is_owner=True, setup_mode=True, capability=True, go_live=False)
    assert L.may_import(**ok) == (True, None)
    assert L.may_import(**dict(ok, is_owner=False, capability=False))[1] == "NOT_OWNER"
    assert L.may_import(**dict(ok, setup_mode=False))[1] == "NOT_SETUP_MODE"
    assert L.may_import(**dict(ok, go_live=True))[1] == "AFTER_GO_LIVE"
    assert L.may_import(**dict(ok, capability=False))[1] == "NO_CAPABILITY"


def test_can_reverse_only_before_go_live_and_only_once():
    assert L.can_reverse({"status": "Committed"}, go_live=False) == (True, None)
    assert L.can_reverse({"status": "Committed"}, go_live=True)[1] == "AFTER_GO_LIVE"
    assert L.can_reverse({"status": "Reversed"}, go_live=False)[1] == "NOT_COMMITTED"
    assert L.can_reverse({"status": "Dry run"}, go_live=False)[1] == "NOT_COMMITTED"


def test_commit_needs_a_clean_fresh_dry_run_of_the_same_file():
    h = L.file_hash(b"abc", {"item_code": "code"})
    run = {"status": "Dry run", "file_hash": h, "errors": 0}
    assert L.commit_blocker(run, h) is None
    assert L.commit_blocker(dict(run, errors=2), h) == "ERRORS_IN_REPORT"
    assert L.commit_blocker(dict(run, status="Committed"), h) == "NOT_DRY_RUN"
    assert L.commit_blocker(run, L.file_hash(b"abd", {"item_code": "code"})) == "FILE_CHANGED"
    assert L.commit_blocker(run, L.file_hash(b"abc", {"item_code": "other"})) == "FILE_CHANGED"      # mapping is part of the hash
    assert L.commit_blocker(None, h) == "NO_DRY_RUN"


def test_fake_sample_files_exist_and_validate():
    d = pathlib.Path(__file__).parent / "fixtures_f6"
    for name in ("sample_items.csv", "sample_customers.csv", "sample_suppliers.csv", "sample_stock.csv"):
        assert (d / name).exists(), name
    h, rows = L.read_table((d / "sample_items.csv").read_bytes(), "sample_items.csv")
    m = L.auto_map("item", h, L.PRESETS["Sahl"])
    assert not L.check_mapping("item", m, h)
    recs, errs = L.apply_mapping("item", h, rows, m)
    assert not errs and L.validate("item", recs, existing={})["ok"]
