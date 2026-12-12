"""F6 / G11 / D-080 runtime checks on a real site (bench console, whole file as one module). FAKE data only. Prints CHECK f6 <name>=PASS|FAIL.
Covers: .xlsx upload with the Sahl template preset, mapping, preview, validation report (duplicates, negative stock, missing barcodes), dry run on a copy (nothing stays),
commit only after a clean dry run, items with variants / barcodes / prices, customers and suppliers with opening balances and credit limits, FIFO opening lots per branch (D-F10),
owner-only / setup-mode-only / go-live refusals, the audit log, and reversal (refused when the data was used since)."""
import base64
import json
import secrets
import traceback

import frappe

import paris_erp.owner as OW
from paris_erp import data_import as DI
from paris_erp import import_logic as L

TAG = secrets.token_hex(3).upper()
OWNER, SM, CASHIER = f"f6.owner.{TAG.lower()}@example.com", f"f6.sm.{TAG.lower()}@example.com", f"f6.cashier.{TAG.lower()}@example.com"
SETTINGS, RUN = "PARIS Settings", "PARIS Import Run"
RES = []


def check(name, ok):
    RES.append((name, bool(ok)))
    print(f"CHECK f6 {name}={'PASS' if ok else 'FAIL'}", flush=True)


def info(msg):
    print(f"INFO f6 {msg}", flush=True)


def b64(rows):
    return base64.b64encode(L.write_xlsx(rows)).decode()


def refused(fn, *a, **kw):
    """The code in [IMPORT_xxx] of the refusal, or None when the call went through."""
    try:
        fn(*a, **kw)
    except (frappe.PermissionError, frappe.ValidationError) as e:
        import re

        m = re.search(r"\[(IMPORT_[A-Z_]+|[A-Z_]{4,})\]", str(e))
        return m.group(1) if m else type(e).__name__
    return None


def user(email, role):
    if not frappe.db.exists("User", email):
        d = frappe.get_doc({"doctype": "User", "email": email, "first_name": "F6 " + role, "send_welcome_email": 0, "roles": [{"role": role}]})
        d.flags.ignore_permissions = True
        d.insert()
    frappe.db.commit()


def count(dt, filters=None):
    return frappe.db.count(dt, filters or {})


def party_balance(party_type, party):
    r = frappe.db.sql("select coalesce(sum(debit - credit), 0) from `tabGL Entry` where party_type = %s and party = %s and is_cancelled = 0", (party_type, party))
    return float(r[0][0])


def go(target, name, rows, preset="Sahl", mapping=None, **setkw):
    up = DI.upload(target, name, b64(rows), preset)
    if mapping is not None or setkw:
        DI.set_mapping(up["run"], mapping if mapping is not None else up["mapping"], **setkw)
    return up


def _listed():
    try:
        return frappe.get_list(RUN, limit_page_length=5)
    except frappe.PermissionError:
        return []


def section(name, fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        check(f"{name}_crashed_{type(e).__name__}", False)
        info(f"{name}: {type(e).__name__}: {str(e)[:400]}")
        info(traceback.format_exc()[-900:])


orig_owner = OW.owner_account
mode_before = frappe.db.get_single_value(SETTINGS, "setup_load_mode"), frappe.db.get_single_value(SETTINGS, "setup_load_mode_expires")
S = {}
try:
    frappe.set_user("Administrator")
    user(OWNER, "System Manager")
    _o = frappe.get_doc("User", OWNER)
    for _r in ("Item Manager", "Stock Manager", "Accounts Manager", "Sales Manager", "Purchase Manager"):       # the owner's ERPNext roles for the documents the import creates
        if frappe.db.exists("Role", _r) and _r not in [x.role for x in _o.roles]:
            _o.append("roles", {"role": _r})
    _o.flags.ignore_permissions = True
    _o.save()
    user(SM, "System Manager")
    user(CASHIER, "Sales User")
    OW.owner_account = lambda: OWNER
    frappe.db.set_single_value(SETTINGS, "setup_load_mode", 1)
    frappe.db.set_single_value(SETTINGS, "setup_load_mode_expires", frappe.utils.add_days(frappe.utils.nowdate(), 5))
    frappe.db.commit()
    from paris_erp import limits as _lim
    info(f"setup mode on={frappe.db.get_single_value(SETTINGS, 'setup_load_mode')} ends={frappe.db.get_single_value(SETTINGS, 'setup_load_mode_expires')} active={_lim.setup_load_mode()} owner_is={OW.is_owner(OWNER)}")
    company = DI._company()
    abbr = frappe.db.get_value("Company", company, "abbr")
    for n in (1, 2):
        if not frappe.db.exists("Warehouse", f"F6 Branch {n} - {abbr}"):
            frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"F6 Branch {n}", "company": company}).insert(ignore_permissions=True)
    frappe.db.commit()
    W1, W2 = f"F6 Branch 1 - {abbr}", f"F6 Branch 2 - {abbr}"
    frappe.set_user(OWNER)

    # ---------------------------------------------------------------- Sahl preset and files
    def t_preset():
        p = L.PRESETS["Sahl"]
        check("sahl_preset_marked_unconfirmed", p["confirmed"] is False and "confirmed against a real Sahl export" in p["note"])
        listed = {x["preset_name"]: x for x in DI.presets()}
        check("presets_list_has_sahl_unconfirmed", "Sahl" in listed and listed["Sahl"]["confirmed"] is False)
        n = f"F6 my preset {TAG}"
        DI.save_preset(n, "customer", {"customer_name": "Name", "opening_balance": "Bal"}, "mine")
        check("preset_saved_and_listed", n in {x["preset_name"] for x in DI.presets("customer")})
        up = DI.upload("customer", "c.csv", base64.b64encode(b"Name,Bal,Other\nAli,5,x\n").decode(), n)
        check("saved_preset_maps_the_columns_on_a_new_file", up["mapping"] == {"customer_name": "Name", "opening_balance": "Bal"} and not up["problems"])
        check("builtin_preset_name_cannot_be_overwritten", refused(DI.save_preset, "Sahl", "item", {"item_code": "a"}) is not None)

    section("preset", t_preset)

    # ---------------------------------------------------------------- items: xlsx in Arabic Sahl headings, variants, barcodes, prices
    ic = lambda s: f"F6{TAG}-{s}"  # noqa: E731
    bc = lambda n: f"9{int(TAG, 16):08d}{n}"  # noqa: E731
    ITEMS = [["كود الصنف", "اسم الصنف", "الباركود", "سعر البيع", "الموسم", "المقاس", "اللون", "كود الموديل"],
             [ic("T1-S"), "F6 Tee S", bc(1), 150, "Summer 2026", "S", "Red", ic("T1")],
             [ic("T1-M"), "F6 Tee M", bc(2), 150, "Summer 2026", "M", "Red", ic("T1")],
             [ic("J2"), "F6 Jacket", bc(3), 900, "Winter 2026", "", "", ""],
             [ic("P3"), "F6 Plain no barcode", "", 50, "", "", "", ""]]

    def t_items():
        before = count("Item")
        up = go("item", "items.xlsx", ITEMS)
        r = up["run"]
        check("xlsx_arabic_headings_auto_mapped_by_sahl_preset", up["mapping"].get("item_code") == "كود الصنف" and up["mapping"].get("variant_of") == "كود الموديل" and not up["problems"])
        pv = DI.preview(r)
        check("preview_shows_rows_and_warns_missing_barcode", len(pv["records"]) == 4 and any(w["code"] == "MISSING_BARCODE" for w in pv["report"]["warnings"]) and pv["report"]["ok"])
        check("commit_without_dry_run_refused", refused(DI.commit, r) == "IMPORT_NOT_DRY_RUN")
        d = DI.dry_run(r)
        info(f"items dry run errors: {json.dumps(d['report']['errors'][:4], ensure_ascii=False)[:600]}")
        check("dry_run_ok_and_says_what_it_would_create", d["ok"] and d["would_create"].get("Item", 0) == 5)
        check("dry_run_on_a_copy_leaves_nothing", count("Item") == before and not frappe.db.exists("Item", ic("J2")) and not frappe.db.exists("Item Barcode", {"barcode": bc(3)}))
        c = DI.commit(r)
        S["items_run"] = r
        check("commit_creates_template_variants_and_simple_items", c["created"].get("Item") == 5 and frappe.db.get_value("Item", ic("T1"), "has_variants") == 1
              and frappe.db.get_value("Item", ic("T1-S"), "variant_of") == ic("T1"))
        check("variant_has_size_and_colour_attributes", {(a.attribute, a.attribute_value) for a in frappe.get_doc("Item", ic("T1-S")).attributes} == {("PARIS Size", "S"), ("PARIS Color", "Red")})
        check("barcode_and_price_imported", frappe.db.exists("Item Barcode", {"parent": ic("J2"), "barcode": bc(3)}) and
              frappe.db.get_value("Item Price", {"item_code": ic("J2"), "selling": 1}, "price_list_rate") == 900)
        check("fifo_valuation_set_on_items", frappe.db.get_value("Item", ic("J2"), "valuation_method") == "FIFO")
        row = frappe.get_doc(RUN, r)
        check("run_is_committed_logged_and_file_cleared", row.status == "Committed" and not row.file_b64 and len(json.loads(row.created_docs)) >= 9
              and frappe.db.exists("PARIS Audit Log", {"event": "data_import", "reference_name": r, "reason": "committed"}))
        again = refused(DI.commit, r)
        check("committing_twice_refused", again is not None)

    section("items", t_items)

    def t_validation():
        rows = [["Item Code", "Item Name", "Barcode", "Selling Price"], [ic("J2"), "dup of existing", bc(3), 10], [ic("N1"), "ok", bc(7), 10], [ic("N1"), "dup in file", bc(7), -1],
                [ic("N2"), '=HYPERLINK("http://x")', "", ""]]
        up = go("item", "bad.xlsx", rows)
        d = DI.dry_run(up["run"])
        codes = {e["code"] for e in d["report"]["errors"]}
        check("report_finds_duplicates_existing_barcodes_negative_price_formula", {"DUPLICATE_EXISTING", "BARCODE_EXISTS", "DUPLICATE_IN_FILE", "DUPLICATE_BARCODE", "NEGATIVE_PRICE", "FORMULA_TEXT"} <= codes and not d["ok"])
        check("run_with_errors_cannot_be_committed", refused(DI.commit, up["run"]) is not None and not frappe.db.exists("Item", ic("N1")))
        check("wrong_file_type_refused", refused(DI.upload, "item", "x.exe", base64.b64encode(b"a,b\n1,2\n").decode(), None) == "IMPORT_BAD_FILE")
        check("not_an_xlsx_refused", refused(DI.upload, "item", "x.xlsx", base64.b64encode(b"this is not a zip").decode(), None) == "IMPORT_BAD_FILE")

    section("validation", t_validation)

    # ---------------------------------------------------------------- customers and suppliers
    def t_parties():
        cname, sname = f"F6 Customer {TAG}", f"F6 Supplier {TAG}"
        up = go("customer", "customers.xlsx", [["Customer Name", "Mobile", "Balance", "Credit Limit"], [cname, 1000000001, 250, 1000], [cname + " 2", "01000000002", 0, 500]])
        DI.dry_run(up["run"])
        check("customer_dry_run_left_nothing", not frappe.db.exists("Customer", {"customer_name": cname}))
        DI.commit(up["run"])
        S["cust_run"], S["cust"] = up["run"], frappe.db.get_value("Customer", {"customer_name": cname}, "name")
        cust = frappe.get_doc("Customer", S["cust"])
        check("customer_credit_limit_imported", [(c.company, c.credit_limit) for c in cust.credit_limits] == [(company, 1000)])
        check("customer_opening_balance_is_an_opening_journal_entry", party_balance("Customer", S["cust"]) == 250 and
              frappe.db.exists("Journal Entry", {"voucher_type": "Opening Entry", "is_opening": "Yes", "user_remark": ["like", f"%{up['run']}%"], "docstatus": 1}))
        check("customer_mobile_kept_with_leading_zero_in_a_contact", frappe.db.exists("Contact Phone", {"phone": "01000000001"}) is not None)
        up = go("supplier", "suppliers.xlsx", [["اسم المورد", "الرصيد"], [sname, 5000]])
        DI.dry_run(up["run"])
        DI.commit(up["run"])
        S["supp_run"], S["supp"] = up["run"], frappe.db.get_value("Supplier", {"supplier_name": sname}, "name")
        check("supplier_opening_balance_is_a_credit_we_owe", party_balance("Supplier", S["supp"]) == -5000)
        dup = go("customer", "dup.xlsx", [["Customer Name"], [cname], ["f6 customer " + TAG.lower() + " "]])
        d = DI.dry_run(dup["run"])
        check("customer_duplicates_found_against_site_and_inside_file", {"DUPLICATE_EXISTING", "DUPLICATE_IN_FILE"} <= {e["code"] for e in d["report"]["errors"]})

    section("parties", t_parties)

    # ---------------------------------------------------------------- opening stock = FIFO opening lots per branch
    def t_stock():
        code = ic("J2")
        lines = go("purchase_lines", "lines.xlsx", [["Item Code", "Supplier", "Invoice No", "Invoice Date", "Qty", "Rate"], [code, "F6 Supp", "I1", "2026-01-01", 8, 50], [code, "F6 Supp", "I2", "2026-02-01", 9, 60]])
        d = DI.dry_run(lines["run"])
        info(f"lines dry run errors: {json.dumps(d['report']['errors'][:4])[:500]}")
        check("invoice_lines_dry_run_ok", d["ok"])
        DI.commit(lines["run"])
        bad = go("opening_stock", "bad_stock.xlsx", [["Item Code", "Branch", "Qty", "Cost"], [code, "F6 Branch 1", -3, 80], [code, "Nowhere", 1, 80], [code, "F6 Branch 1", 2, 80], [ic("T1-S"), "F6 Branch 1", 1.5, 1]])
        d = DI.dry_run(bad["run"])
        check("stock_report_finds_negative_unknown_branch_duplicate_fraction", {"NEGATIVE_STOCK", "UNKNOWN_BRANCH", "DUPLICATE_IN_FILE", "FRACTIONAL_QTY"} <= {e["code"] for e in d["report"]["errors"]} and not d["ok"])
        up = go("opening_stock", "stock.xlsx", [["Item Code", "Branch", "Qty", "Cost"], [code, "F6 Branch 1", 10, 80], [code, "F6 Branch 2", 5, 80]], cutover_date=frappe.utils.nowdate(), lines_run=lines["run"])
        before = frappe.db.count("Stock Entry")
        d = DI.dry_run(up["run"])
        info(f"stock dry run: ok={d['ok']} errors={json.dumps(d['report']['errors'][:3])[:700]} would={d['would_create']} lots={json.dumps(d['lots'], default=str)[:300]}")
        check("stock_dry_run_ok_with_lots_newest_invoice_first", d["ok"] and d["lots"] and d["lots"][0]["invoice_no"] == "I2" and d["would_create"].get("Stock Entry") == 2)
        check("stock_dry_run_left_no_stock", frappe.db.count("Stock Entry") == before and not frappe.db.get_value("Bin", {"item_code": code, "warehouse": W1}, "actual_qty"))
        DI.commit(up["run"])
        S["stock_run"] = up["run"]
        q = lambda w: float(frappe.db.get_value("Bin", {"item_code": code, "warehouse": w}, "actual_qty") or 0)  # noqa: E731
        check("each_branch_has_exactly_its_counted_quantity", (q(W1), q(W2)) == (10, 5))
        rates = sorted(float(x[0]) for x in frappe.db.sql("select incoming_rate from `tabStock Ledger Entry` where item_code = %s and warehouse = %s and is_cancelled = 0", (code, W1)))
        check("branch_stock_is_two_fifo_lots_at_the_supplier_prices", rates == [50.0, 60.0])
        check("branch_stock_value_is_the_lot_cost", abs(float(frappe.db.get_value("Bin", {"item_code": code, "warehouse": W1}, "stock_value")) - 560) < 0.01)
        lots = json.loads(frappe.db.get_value(RUN, up["run"], "lots"))
        check("lots_recorded_on_the_run_for_the_claim_report", sum(x["qty"] for x in lots) == 15 and {x["invoice_no"] for x in lots} == {"I1", "I2"})
        again = go("opening_stock", "stock2.xlsx", [["Item Code", "Branch", "Qty"], [code, "F6 Branch 1", 1]])
        check("opening_stock_on_an_item_that_already_has_stock_refused", "ITEM_HAS_STOCK" in {e["code"] for e in DI.dry_run(again["run"])["report"]["errors"]})

    section("stock", t_stock)

    # ---------------------------------------------------------------- who may, and when
    def t_access():
        up = go("customer", "a.xlsx", [["Customer Name"], [f"F6 Access {TAG}"]])
        r = up["run"]
        for who, label in ((SM, "system_manager_not_owner"), (CASHIER, "cashier")):
            frappe.set_user(who)
            check(f"{label}_cannot_upload", refused(DI.upload, "customer", "a.csv", base64.b64encode(b"Customer Name\nX\n").decode(), None) is not None)
            check(f"{label}_cannot_dry_run_or_commit", refused(DI.dry_run, r) is not None and refused(DI.commit, r) is not None)
            check(f"{label}_cannot_read_import_records", not frappe.has_permission(RUN, "read", doc=r, user=who) and not _listed())
        frappe.set_user(OWNER)
        check("owner_can_read_import_records", frappe.has_permission(RUN, "read", doc=r, user=OWNER) and bool(frappe.get_list(RUN, limit_page_length=5)))
        frappe.db.set_single_value(SETTINGS, "setup_load_mode", 0)
        check("import_refused_after_go_live_setup_mode_off", refused(DI.upload, "customer", "a.csv", base64.b64encode(b"Customer Name\nX\n").decode(), None) == "IMPORT_AFTER_GO_LIVE")
        check("dry_run_and_commit_refused_after_go_live", refused(DI.dry_run, r) == "IMPORT_AFTER_GO_LIVE" and refused(DI.commit, r) == "IMPORT_AFTER_GO_LIVE")
        check("reverse_refused_after_go_live", refused(DI.reverse, S["cust_run"], f"Trying to undo after go live {TAG} alpha") == "IMPORT_AFTER_GO_LIVE" and frappe.db.exists("Customer", S["cust"]))
        frappe.db.set_single_value(SETTINGS, "setup_load_mode", 1)

    section("access", t_access)

    # ---------------------------------------------------------------- reversal
    def t_reverse():
        # a document made after the import and touching the imported supplier blocks its reversal
        DI._opening_je([], "F6 manual", "Supplier", S["supp"], 7, company, frappe.utils.nowdate())
        check("reverse_refused_when_data_was_used_after_the_import", refused(DI.reverse, S["supp_run"], f"Trying to undo the supplier load {TAG} one") == "IMPORT_USED_AFTER_IMPORT")
        check("reverse_needs_a_real_reason", refused(DI.reverse, S["cust_run"], "x") is not None and frappe.db.exists("Customer", S["cust"]))
        out = DI.reverse(S["stock_run"], f"Undoing the fake opening stock {TAG} two")
        code = ic("J2")
        check("stock_reversed_branches_back_to_zero", float(frappe.db.get_value("Bin", {"item_code": code, "warehouse": W1}, "actual_qty") or 0) == 0 and frappe.db.get_value(RUN, S["stock_run"], "status") == "Reversed" and out["reversed"].get("Stock Entry") == 2)
        DI.reverse(S["cust_run"], f"Undoing the fake customer load {TAG} three")
        gone = (not frappe.db.exists("Customer", S["cust"])) or frappe.db.get_value("Customer", S["cust"], "disabled") == 1
        check("customers_reversed_balance_zero_and_gone_or_disabled", gone and party_balance("Customer", S["cust"]) == 0)
        DI.reverse(S["items_run"], f"Undoing the fake item load {TAG} four")
        gone = (not frappe.db.exists("Item", ic("J2"))) or frappe.db.get_value("Item", ic("J2"), "disabled") == 1
        check("items_reversed_gone_or_disabled", gone)
        check("reversing_twice_refused", refused(DI.reverse, S["items_run"], f"Undoing the fake item load {TAG} five again") == "IMPORT_NOT_COMMITTED")
        log = [r["status"] for r in DI.runs() if r["name"] in (S["items_run"], S["cust_run"], S["stock_run"])]
        check("import_log_lists_runs_with_status", log.count("Reversed") == 3)

    section("reverse", t_reverse)
finally:
    frappe.set_user("Administrator")
    OW.owner_account = orig_owner
    frappe.db.set_single_value(SETTINGS, "setup_load_mode", mode_before[0] or 0)
    frappe.db.set_single_value(SETTINGS, "setup_load_mode_expires", mode_before[1])
    frappe.db.commit()
    print(f"INFO f6 {sum(1 for _, ok in RES if ok)}/{len(RES)} checks passed", flush=True)
