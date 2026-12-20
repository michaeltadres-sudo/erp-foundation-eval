"""MIG-1 (D-133 (1)): moving the data from Sahl into PARIS ERP. Pure-Python tests of paris_erp/migration/sahl_logic.py and fake_sahl.py
(no Frappe). FAKE Sahl-like files only (tests/fixtures/mig1). Run: python3 -m pytest -q tests/paris/test_mig1_sahl.py

The rules of 2 Dec under test: never clean or change the original data (codes stay text with their leading zeros, every raw cell is kept),
keep returns and negative balances, put drafts and cancelled rows apart, infer nothing (no size / colour / season / party merge guessed)."""
import copy
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps" / "paris_erp"))
from paris_erp import import_logic as IL  # noqa: E402
from paris_erp.migration import fake_sahl as F  # noqa: E402
from paris_erp.migration import sahl_logic as S  # noqa: E402

FIX = ROOT / "tests" / "fixtures" / "mig1"


def plan_of(files=None, config=None):
    files = files if files is not None else F.make_files()
    results = [S.read_file(name, data) for name, data in sorted(files.items())]
    return S.build_plan(results, config or F.FAKE_CONFIG), results


def held(plan, kind=None, code=None, problem=None, source=None):
    out = []
    for h in plan["held"]:
        if kind and h["kind"] != kind:
            continue
        if source and h["source"] != source:
            continue
        if code is not None and h["raw"].get("code") != code:
            continue
        if problem and problem not in [p["code"] for p in h["problems"]]:
            continue
        out.append(h)
    return out


# ---------------------------------------------------------------- the fake files
def test_fixture_files_on_disk_are_exactly_the_generator_output():
    files = F.make_files()
    on_disk = {p.name: p.read_bytes() for p in FIX.iterdir() if p.is_file() and p.suffix in (".csv", ".xlsx")}
    assert set(on_disk) == set(files), "regenerate with: python3 -m paris_erp.migration.fake_sahl tests/fixtures/mig1"
    for name, data in files.items():
        assert on_disk[name] == data, name


def test_fake_files_cover_every_case_the_task_asks_for():
    text = b"".join(F.make_files().values()).decode("utf-8-sig", "replace")
    for needle in ("00123", "فستان", "M-0450", "أسود", "-2", "-250", "00777", "١٢abc", "ملغاة", "مسودة", "مرتجع بيع"):
        assert needle in text, needle


def test_filename_gives_kind_and_branch_and_refuses_anything_else():
    assert S.parse_filename("items__BR1.csv") == ("items", "BR1")
    assert S.parse_filename("open_invoices__BR2.xlsx") == ("open_invoices", "BR2")
    for bad in ("items.csv", "items__br 1.csv", "salaries__BR1.csv", "items__BR1.xls", "../items__BR1.csv", "stock__BR1.csv.exe"):
        with pytest.raises(ValueError):
            S.parse_filename(bad)


# ---------------------------------------------------------------- reading: faithful, codes as text
def test_codes_keep_leading_zeros_as_text():
    r = S.read_file("items__BR1.csv", F.make_files()["items__BR1.csv"])
    codes = [rec["raw"]["code"] for rec in r["records"]]
    assert "00123" in codes and "0100" in codes
    assert all(isinstance(c, str) for c in codes)


def test_arabic_headers_are_mapped_and_a_missing_required_column_stops_the_file():
    r = S.read_file("items__BR1.csv", F.make_files()["items__BR1.csv"])
    assert r["mapping"]["code"] == "كود الصنف" and r["mapping"]["name"] == "اسم الصنف" and r["mapping"]["retail_price"] == "سعر البيع"
    bad = "اسم الصنف,سعر البيع\nبلوزة,100\n".encode("utf-8-sig")
    r2 = S.read_file("items__BR9.csv", bad)
    assert [p["code"] for p in r2["problems"]] == ["REQUIRED_COLUMN_MISSING"] and r2["records"] == []


def test_debit_credit_columns_give_the_balance_and_both_raw_values_are_kept():
    r = S.read_file("customers__BR2.csv", F.make_files()["customers__BR2.csv"])
    rec = {x["raw"]["code"]: x for x in r["records"]}
    assert rec["0001"]["val"]["balance"] == 300 and rec["0005"]["val"]["balance"] == -75
    assert rec["0005"]["raw"]["debit"] == "0" and rec["0005"]["raw"]["credit"] == "75"


def test_supplier_balance_from_debit_credit_is_credit_minus_debit():
    data = "كود المورد,اسم المورد,مدين,دائن\n01,مورد,100,400\n".encode("utf-8-sig")
    r = S.read_file("suppliers__BR3.csv", data)
    assert r["records"][0]["val"]["balance"] == 300


def test_xlsx_numeric_code_cells_are_flagged_because_excel_may_have_dropped_leading_zeros():
    data = IL.write_xlsx([["كود الصنف", "اسم الصنف"], ["00123", "بلوزة"], [123, "قميص"]])
    r = S.read_file("items__BR1.xlsx", data)
    by = {rec["row"]: rec for rec in r["records"]}
    assert "CODE_IS_NUMBER_IN_EXCEL" not in [w["code"] for w in by[2]["warnings"]]
    assert "CODE_IS_NUMBER_IN_EXCEL" in [w["code"] for w in by[3]["warnings"]]
    assert by[2]["raw"]["code"] == "00123"


def test_reading_never_changes_the_bytes_or_the_raw_cells():
    files = F.make_files()
    before = copy.deepcopy(files)
    plan, results = plan_of(files)
    assert files == before
    raw_before = copy.deepcopy([[rec["raw"] for rec in r["records"]] for r in results])
    S.build_plan(results, F.FAKE_CONFIG)
    assert [[rec["raw"] for rec in r["records"]] for r in results] == raw_before


# ---------------------------------------------------------------- problem rows held apart with a reason
def test_duplicate_code_in_one_file_holds_both_rows_apart():
    plan, _ = plan_of()
    rows = held(plan, "items", "00777", "DUPLICATE_CODE_IN_FILE")
    assert len(rows) == 2 and {r["raw"]["name"] for r in rows} == {"جاكيت جينز", "جاكيت جلد"}
    assert "00777" not in [i["item_code"] for i in plan["items"]["simple"]]


def test_bad_number_row_is_held_with_its_raw_text():
    plan, _ = plan_of()
    rows = held(plan, "items", "00888", "BAD_NUMBER")
    assert len(rows) == 1 and rows[0]["raw"]["retail_price"] == "١٢abc"


def test_formula_looking_text_is_held_apart_not_loaded():
    plan, _ = plan_of()
    assert held(plan, "customers", "0004", "FORMULA_TEXT")
    assert S.party_name("customers", "BR1", "0004") not in plan["expected"]["receivables"]


def test_same_code_in_two_branches_identical_is_one_item_different_is_held():
    plan, _ = plan_of()
    simple = [i for i in plan["items"]["simple"] if i["item_code"] == "00123"]
    assert len(simple) == 1 and simple[0]["sources"] == ["BR1", "BR2"]
    assert len(held(plan, "items", "00999", "CODE_CONFLICT_BETWEEN_BRANCHES")) == 2


def test_stock_of_a_held_or_unknown_item_is_held():
    plan, _ = plan_of()
    assert held(plan, "stock", "00777", "ITEM_HELD_APART", "BR1")
    assert held(plan, "stock", "05555", "UNKNOWN_ITEM", "BR1")
    assert held(plan, "stock", "00999", "ITEM_HELD_APART", "BR2")


def test_duplicate_item_in_one_stock_file_holds_both():
    plan, _ = plan_of()
    assert len(held(plan, "stock", "0100", "DUPLICATE_CODE_IN_FILE", "BR2")) == 2


# ---------------------------------------------------------------- negatives, returns, drafts, cancelled
def test_negative_stock_is_kept_in_its_own_register_never_zeroed():
    plan, _ = plan_of()
    neg = plan["negative_stock"]
    assert [(n["source"], n["raw"]["code"], n["val"]["qty"]) for n in neg] == [("BR1", "00450-L", -2)]
    assert all(r["item_code"] != "00450-L" for r in plan["stock"]["BR1"])
    t = plan["expected"]["stock_sahl_total"]["BR1"]
    assert t["pieces"] == 10 + 3 + 5 - 2 + 4 + 0 + 1 and t["negative_pieces"] == -2


def test_negative_customer_and_supplier_balances_are_kept():
    plan, _ = plan_of()
    rec = plan["expected"]["receivables"]
    pay = plan["expected"]["payables"]
    assert rec[S.party_name("customers", "BR1", "0002")] == -250
    assert rec[S.party_name("customers", "BR2", "0005")] == -75
    assert pay[S.party_name("suppliers", "BR1", "002")] == -1200


def test_drafts_and_cancelled_are_apart_and_never_counted_returns_reduce():
    plan, _ = plan_of()
    oi = plan["open_invoices"]
    assert [d["raw"]["number"] for d in oi["drafts"]] == ["S-1003"]
    assert [d["raw"]["number"] for d in oi["cancelled"]] == ["S-1004"]
    assert oi["posted_by_party"][S.party_name("customers", "BR1", "0001")] == 1000 + 700 - 200
    assert held(plan, "open_invoices", None, "STATUS_UNKNOWN")


def test_open_invoices_cross_check_reports_differences_with_the_balance_file():
    plan, _ = plan_of()
    diffs = {(d["key"], d["area"]): d for d in plan["open_invoices"]["cross_check"]}
    assert (S.party_name("customers", "BR1", "0001"), "receivables") not in diffs
    d = diffs[(S.party_name("suppliers", "BR1", "001"), "payables")]
    assert d["balance_file"] == 25000 and d["open_invoices"] == 26000


# ---------------------------------------------------------------- infer nothing
def test_variants_only_from_an_explicit_model_code():
    plan, _ = plan_of()
    t = {x["item_code"]: x for x in plan["items"]["templates"]}
    assert set(t) == {"M-0450"} and t["M-0450"]["attributes"] == ["Size", "Color"]
    assert t["M-0450"]["item_name"] == "M-0450"
    v = sorted(x["item_code"] for x in plan["items"]["variants"])
    assert v == ["00450-L", "00450-M", "00450-S"]
    # a name that mentions a size is NOT turned into a variant
    names = {x["item_code"]: x for x in plan["items"]["simple"]}
    assert "0100" in names and not names["0100"].get("variant_of")


def test_variant_without_size_or_colour_is_held_and_mixed_attributes_hold_the_model():
    data = ("كود الصنف,اسم الصنف,كود الموديل,المقاس,اللون\n"
            "A1,x,MOD1,S,\nA2,y,MOD1,,أحمر\nB1,z,MOD2,,\n").encode("utf-8-sig")
    plan = S.build_plan([S.read_file("items__BR1.csv", data)], F.FAKE_CONFIG)
    assert held(plan, "items", "B1", "VARIANT_NEEDS_SIZE_OR_COLOUR")
    assert len(held(plan, "items", None, "MIXED_ATTRIBUTES")) == 2
    assert plan["items"]["templates"] == []


def test_duplicate_variant_attributes_hold_both():
    data = "كود الصنف,اسم الصنف,كود الموديل,المقاس\nA1,x,MOD1,S\nA2,y,MOD1,S\n".encode("utf-8-sig")
    plan = S.build_plan([S.read_file("items__BR1.csv", data)], F.FAKE_CONFIG)
    assert len(held(plan, "items", None, "DUPLICATE_VARIANT")) == 2


def test_model_code_that_is_also_an_item_holds_the_model():
    data = "كود الصنف,اسم الصنف,كود الموديل,المقاس\nMOD1,x,,\nA2,y,MOD1,S\n".encode("utf-8-sig")
    plan = S.build_plan([S.read_file("items__BR1.csv", data)], F.FAKE_CONFIG)
    assert held(plan, "items", "A2", "MODEL_CODE_IS_AN_ITEM")


def test_season_only_from_exact_forms_unknown_is_kept_raw_and_flagged():
    assert S.season_of("صيفي 2026") == ("Summer 2026", None)
    assert S.season_of("شتوي 2025") == ("Winter 2025", None)
    assert S.season_of("Winter 2026") == ("Winter 2026", None)
    assert S.season_of("") == (None, None)
    assert S.season_of("خريف") == (None, "SEASON_UNKNOWN")
    assert S.season_of("صيف 26") == (None, "SEASON_UNKNOWN")
    assert S.season_of("خريف", {"خريف": "Winter 2026"}) == ("Winter 2026", None)
    plan, _ = plan_of()
    w = [x for x in plan["warnings"] if x["code"] == "SEASON_UNKNOWN"]
    assert w == [] or all(x["raw"] for x in w)


def test_same_party_name_in_two_branches_is_not_merged():
    plan, _ = plan_of()
    a, b = S.party_name("customers", "BR1", "0001"), S.party_name("customers", "BR2", "0001")
    assert a != b and a in plan["expected"]["receivables"] and b in plan["expected"]["receivables"]
    assert [w for w in plan["warnings"] if w["code"] == "SAME_NAME_OTHER_BRANCH"]


def test_party_name_keeps_the_code_as_text():
    assert S.party_name("customers", "BR1", "0001") == "SAHL-BR1-C-0001"
    assert S.party_name("suppliers", "BR2", "007") == "SAHL-BR2-S-007"


def test_unknown_unit_holds_the_item_and_the_unit_map_is_used():
    data = "كود الصنف,اسم الصنف,الوحدة\nA1,x,دستة\nA2,y,قطعة\n".encode("utf-8-sig")
    plan = S.build_plan([S.read_file("items__BR1.csv", data)], F.FAKE_CONFIG)
    assert held(plan, "items", "A1", "UOM_UNKNOWN")
    a2 = [i for i in plan["items"]["simple"] if i["item_code"] == "A2"][0]
    assert a2["uom"] == F.FAKE_CONFIG["uom_map"]["قطعة"]


# ---------------------------------------------------------------- expected totals and reconciliation
def test_expected_loaded_stock_totals():
    plan, _ = plan_of()
    e = plan["expected"]["stock"]
    assert e["BR1"]["pieces"] == 18 and abs(e["BR1"]["value"] - 7600) < 0.001
    assert e["BR2"]["pieces"] == 8 and abs(e["BR2"]["value"] - 2100) < 0.001


def test_sahl_value_column_that_disagrees_with_qty_times_cost_is_reported():
    plan, _ = plan_of()
    assert [w for w in plan["warnings"] if w["code"] == "VALUE_MISMATCH" and w["raw"].get("code") == "00450-S" and w["source"] == "BR2"]


def actual_from(plan, tweak=None):
    act = {"stock": {}, "receivables": dict(plan["expected"]["receivables"]), "payables": dict(plan["expected"]["payables"])}
    for src, rows in plan["stock"].items():
        act["stock"][src] = {r["item_code"]: (r["qty"], r["qty"] * r["rate"]) for r in rows}
    if tweak:
        tweak(act)
    return act


def test_reconcile_matching_site_has_no_unexplained_difference():
    plan, _ = plan_of()
    rep = S.reconcile(plan, actual_from(plan))
    assert rep["unexplained"] == 0
    # what was held apart is still listed, so the full Sahl total is explained
    assert any(d["reason"] == "NEGATIVE_STOCK" for d in rep["explained"])
    assert any(d["reason"] == "FORMULA_TEXT" for d in rep["explained"])


def test_reconcile_reports_every_real_difference():
    plan, _ = plan_of()

    def tweak(a):
        q, v = a["stock"]["BR1"]["00123"]
        a["stock"]["BR1"]["00123"] = (q - 1, v - 200)
        a["receivables"][S.party_name("customers", "BR1", "0001")] = 1499.5
        a["payables"].pop(S.party_name("suppliers", "BR1", "001"))

    rep = S.reconcile(plan, actual_from(plan, tweak))
    keys = {(d["area"], d["key"]) for d in rep["unexplained_rows"]}
    assert ("stock_pieces", "BR1/00123") in keys and ("stock_value", "BR1/00123") in keys
    assert ("receivables", S.party_name("customers", "BR1", "0001")) in keys
    assert ("payables", S.party_name("suppliers", "BR1", "001")) in keys
    assert rep["unexplained"] == len(rep["unexplained_rows"]) >= 4
    totals = {t["key"]: t for t in rep["totals"] if t["area"] == "stock_pieces"}
    assert totals["BR1"]["sahl_loaded"] == 18 and totals["BR1"]["paris"] == 17


def test_reconcile_finds_stock_the_site_has_but_sahl_did_not_give():
    plan, _ = plan_of()
    rep = S.reconcile(plan, actual_from(plan, lambda a: a["stock"]["BR1"].__setitem__("ZZZ", (1, 5))))
    assert ("stock_pieces", "BR1/ZZZ") in {(d["area"], d["key"]) for d in rep["unexplained_rows"]}


def test_markdown_report_is_arabic_and_lists_every_difference():
    plan, _ = plan_of()
    rep = S.reconcile(plan, actual_from(plan, lambda a: a["receivables"].__setitem__(S.party_name("customers", "BR1", "0001"), 1)))
    md = S.render_markdown({"mode": "dry_run", "plan": plan, "reconcile": rep, "created": {}, "steps": []})
    assert "تقرير" in md and "فروق" in md and S.party_name("customers", "BR1", "0001") in md
    assert "00450-L" in md and "S-1004" in md and "S-1003" in md


# ---------------------------------------------------------------- idempotency and safety
def test_markers_are_stable_and_distinct():
    a = S.marker("B1", "opening", "SAHL-BR1-C-0001")
    assert a == S.marker("B1", "opening", "SAHL-BR1-C-0001") and a != S.marker("B2", "opening", "SAHL-BR1-C-0001")
    assert a.startswith("MIG1 ")


def test_files_hash_changes_with_any_byte_or_the_config():
    files = F.make_files()
    h = S.files_hash(files, F.FAKE_CONFIG)
    f2 = dict(files)
    f2["items__BR1.csv"] = files["items__BR1.csv"] + b" "
    assert S.files_hash(f2, F.FAKE_CONFIG) != h
    assert S.files_hash(files, dict(F.FAKE_CONFIG, cutover_date="2027-01-01")) != h
    assert S.files_hash(dict(reversed(list(files.items()))), F.FAKE_CONFIG) == h


@pytest.mark.parametrize("args,code", [
    (("Guest", True, "x", True), "NOT_ADMINISTRATOR"),
    (("someone@example.com", True, "x", True), "NOT_ADMINISTRATOR"),
    (("Administrator", False, "x", True), "NOT_SETUP_MODE"),
    (("Administrator", True, "", True), "NO_APPROVAL"),
    (("Administrator", True, "   ", True), "NO_APPROVAL"),
    (("Administrator", True, "x", False), "NO_DRY_RUN"),
    (("Administrator", True, "x", True), None),
])
def test_may_commit(args, code):
    ok, got = S.may_commit(*args)
    assert got == code and ok == (code is None)


def test_config_is_checked():
    assert S.check_config(F.FAKE_CONFIG) == []
    bad = dict(F.FAKE_CONFIG, batch="", cutover_date="31/12")
    assert set(S.check_config(bad)) >= {"BATCH_MISSING", "CUTOVER_DATE_BAD"}
