"""MIG-1 (D-133 (1)) runtime checks on a real site: moving Sahl data into PARIS ERP with paris_erp/migration/sahl_import.py.
Run as Administrator in `bench --site <copy> console` (whole file as one module). FAKE Sahl-like files only (paris_erp/migration/fake_sahl.py, the same
files as tests/fixtures/mig1 with a per-run suffix on every code so the script can run again on the same copy). Prints CHECK paris_mig1 <name>=PASS|FAIL.

Covers: dry run on the copy leaves nothing; problem rows held apart with their reason; codes kept as text with leading zeros; variants only from an
explicit model code; seasons D-079; retail and wholesale price lists; opening balances incl. credit balances; opening stock per branch at Sahl cost
(FIFO); negative stock kept apart (never zeroed); drafts / cancelled apart; commit refused without a dry run of the same files, without an approval
text, outside the setup load mode and for anyone but Administrator; second commit creates nothing (idempotent); reconciliation by independent
reads (stock pieces and value per branch, receivables per customer, payables per supplier) finds a planted difference; a failing file is rolled
back whole; the difference report is written."""
import json
import os
import secrets
import traceback

import frappe

from paris_erp import limits as _lim
from paris_erp.migration import fake_sahl as F
from paris_erp.migration import sahl_import as M
from paris_erp.migration import sahl_logic as S

TAG = secrets.token_hex(2).upper()
SUF = "-T" + TAG
SETTINGS = "PARIS Settings"
RES = []


def check(name, ok, note=""):
    RES.append((name, bool(ok)))
    print(f"CHECK paris_mig1 {name}={'PASS' if ok else 'FAIL'}" + (f"  # {note}" if note and not ok else ""), flush=True)


def info(msg):
    print(f"INFO paris_mig1 {msg}", flush=True)


def refused(fn, *a, **kw):
    try:
        fn(*a, **kw)
    except (frappe.PermissionError, frappe.ValidationError) as e:
        import re

        m = re.search(r"\[MIG1_([A-Z_]+)\]", str(e))
        return m.group(1) if m else type(e).__name__
    return None


def code(c):
    return c + SUF


def gl(party_type, party):
    sign = "debit - credit" if party_type == "Customer" else "credit - debit"
    r = frappe.db.sql(f"select coalesce(sum({sign}), 0) from `tabGL Entry` where party_type = %s and party = %s and is_cancelled = 0", (party_type, party))
    return float(r[0][0])


def wh_stock(warehouse, items):
    if not items:
        return 0.0, 0.0
    r = frappe.db.sql("select coalesce(sum(actual_qty), 0), coalesce(sum(stock_value_difference), 0) from `tabStock Ledger Entry` "
                      "where warehouse = %s and is_cancelled = 0 and item_code in %s", (warehouse, tuple(items)))
    return float(r[0][0]), float(r[0][1])


def ensure_season(stype, year):
    name = f"{stype} {year}"
    if not frappe.db.exists("PARIS Season", name):
        start, end = (f"{year}-03-01", f"{year}-08-31") if stype == "Summer" else (f"{year}-09-01", f"{year + 1}-02-28")
        frappe.get_doc({"doctype": "PARIS Season", "season_type": stype, "year": year, "season_name": name, "start_date": start, "end_date": end,
                        "enabled": 1}).insert(ignore_permissions=True)


mode_before = frappe.db.get_single_value(SETTINGS, "setup_load_mode"), frappe.db.get_single_value(SETTINGS, "setup_load_mode_expires")
try:
    frappe.set_user("Administrator")
    frappe.db.set_single_value(SETTINGS, "setup_load_mode", 1)
    frappe.db.set_single_value(SETTINGS, "setup_load_mode_expires", frappe.utils.add_days(frappe.utils.nowdate(), 5))
    company = M._company()
    abbr = frappe.db.get_value("Company", company, "abbr")
    W = {}
    for src in ("BR1", "BR2"):
        wn = f"MIG1 {src} {TAG}"
        if not frappe.db.exists("Warehouse", f"{wn} - {abbr}"):
            frappe.get_doc({"doctype": "Warehouse", "warehouse_name": wn, "company": company}).insert(ignore_permissions=True)
        W[src] = f"{wn} - {abbr}"
    for st, y in (("Summer", 2026), ("Winter", 2026), ("Winter", 2025)):
        ensure_season(st, y)
    frappe.db.commit()
    info(f"tag={TAG} company={company} warehouses={W} setup_mode={_lim.setup_load_mode()}")

    files = F.make_files(suffix=SUF)
    cfg = dict(F.FAKE_CONFIG, batch=f"TEST-MIG1-{TAG}", cutover_date=frappe.utils.nowdate(),
               sources={s: {"warehouse": W[s], "label": f"فرع تجربة {s}"} for s in W},
               price_lists={"retail": "Standard Selling", "wholesale": f"MIG1 Wholesale {TAG}"}, create_missing_price_lists=True)
    all_codes = [code(c) for c in ("00123", "00450-S", "00450-M", "00450-L", "00777", "00888", "00999", "0100", "M-0450")]

    # ------------------------------------------------------------ the module is not reachable from the web
    check("not_whitelisted", not any(getattr(M, f) in frappe.whitelisted for f in ("dry_run", "commit", "reconcile_site")))

    # ------------------------------------------------------------ dry run on the copy: report, nothing stays
    se_before, je_before, item_before = frappe.db.count("Stock Entry"), frappe.db.count("Journal Entry"), frappe.db.count("Item")
    dr = M.dry_run(files=files, config=cfg)
    check("dry_run_ok", dr["ok"], json.dumps(dr.get("steps"), ensure_ascii=False)[:600])
    check("dry_run_left_nothing", frappe.db.count("Stock Entry") == se_before and frappe.db.count("Journal Entry") == je_before
          and frappe.db.count("Item") == item_before and not frappe.db.exists("Customer", S.party_name("customers", "BR1", code("0001"))))
    wc = dr["created"]
    check("dry_run_says_what_would_be_created", wc.get("Item", 0) >= 6 and wc.get("Customer", 0) == 5 and wc.get("Supplier", 0) == 2
          and wc.get("Stock Entry", 0) == 2, json.dumps(wc))
    check("dry_run_reconciles_inside_the_copy", dr["reconcile"]["unexplained"] == 0, json.dumps(dr["reconcile"]["unexplained_rows"], ensure_ascii=False)[:600])
    reasons = {(h["kind"], h["raw"].get("code"), p["code"]) for h in dr["plan"]["held"] for p in h["problems"]}
    check("held_duplicate_code", ("items", code("00777"), "DUPLICATE_CODE_IN_FILE") in reasons)
    check("held_bad_row", ("items", code("00888"), "BAD_NUMBER") in reasons)
    check("held_formula_text", ("customers", code("0004"), "FORMULA_TEXT") in reasons)
    check("negative_stock_register", [(n["source"], n["raw"]["code"], n["val"]["qty"]) for n in dr["plan"]["negative_stock"]] == [("BR1", code("00450-L"), -2.0)])
    oi = dr["plan"]["open_invoices"]
    check("draft_and_cancelled_apart", [d["raw"]["number"] for d in oi["cancelled"]] == [code("S-1004")] and [d["raw"]["number"] for d in oi["drafts"]] == [code("S-1003")])

    # ------------------------------------------------------------ commit guards
    check("commit_without_approval_refused", refused(M.commit, files=files, config=cfg, approved_by="") == "NO_APPROVAL")
    other = dict(files)
    other["items__BR1.csv"] = files["items__BR1.csv"] + b"\n"
    check("commit_without_dry_run_of_same_files_refused", refused(M.commit, files=other, config=cfg, approved_by="TEST copy, fake data") == "NO_DRY_RUN")
    frappe.db.set_single_value(SETTINGS, "setup_load_mode", 0)
    check("commit_outside_setup_mode_refused", refused(M.commit, files=files, config=cfg, approved_by="TEST copy, fake data") == "NOT_SETUP_MODE")
    frappe.db.set_single_value(SETTINGS, "setup_load_mode", 1)
    stranger = f"mig1.stranger.{TAG.lower()}@example.com"
    if not frappe.db.exists("User", stranger):
        u = frappe.get_doc({"doctype": "User", "email": stranger, "first_name": "MIG1 SM", "send_welcome_email": 0, "roles": [{"role": "System Manager"}]})
        u.flags.ignore_permissions = True
        u.insert()
    frappe.set_user(stranger)
    r1, r2 = refused(M.commit, files=files, config=cfg, approved_by="x"), refused(M.dry_run, files=files, config=cfg)
    frappe.set_user("Administrator")
    check("system_manager_not_administrator_refused", r1 == "NOT_ADMINISTRATOR" and r2 == "NOT_ADMINISTRATOR", f"{r1} {r2}")

    # ------------------------------------------------------------ commit (fake data, test copy)
    c1 = M.commit(files=files, config=cfg, approved_by="TEST copy, fake data (MIG-1 runtime)")
    check("commit_ok", c1["ok"], json.dumps(c1.get("steps"), ensure_ascii=False)[:600])
    check("leading_zero_code_kept_as_item_name", frappe.db.exists("Item", code("00123")) == code("00123") and frappe.db.exists("Item", code("0100")) == code("0100"))
    v = frappe.get_doc("Item", code("00450-S"))
    attrs = {a.attribute: a.attribute_value for a in v.attributes}
    check("variant_from_model_code", v.variant_of == code("M-0450") and attrs == {"PARIS Size": "S", "PARIS Color": "أسود"}, f"{v.variant_of} {attrs}")
    check("template_has_variants", frappe.db.get_value("Item", code("M-0450"), "has_variants") == 1)
    check("season_d079_on_item", frappe.db.get_value("Item", code("00123"), "paris_season") == "Summer 2026" and frappe.db.get_value("Item", code("00450-S"), "paris_season") == "Winter 2026")
    check("fifo_valuation", frappe.db.get_value("Item", code("00123"), "valuation_method") == "FIFO")
    pr = {p.price_list: float(p.price_list_rate) for p in frappe.get_all("Item Price", filters={"item_code": code("00123")}, fields=["price_list", "price_list_rate"])}
    check("retail_and_wholesale_prices", pr == {"Standard Selling": 350.0, f"MIG1 Wholesale {TAG}": 280.0}, json.dumps(pr))
    check("barcode_kept", frappe.db.get_value("Item Barcode", {"parent": code("00123")}, "barcode") == "6221000001230" + SUF.replace("-", ""))
    check("held_items_not_created", not frappe.db.exists("Item", code("00777")) and not frappe.db.exists("Item", code("00888")) and not frappe.db.exists("Item", code("00999")))
    c0002 = S.party_name("customers", "BR1", code("0002"))
    check("customer_credit_balance_kept", abs(gl("Customer", c0002) - (-250)) < 0.01, gl("Customer", c0002))
    check("customer_debit_balance", abs(gl("Customer", S.party_name("customers", "BR1", code("0001"))) - 1500) < 0.01)
    check("customer_name_exact", frappe.db.get_value("Customer", c0002, "customer_name") == "عميلة - هبة" + SUF)
    check("supplier_balances", abs(gl("Supplier", S.party_name("suppliers", "BR1", code("001"))) - 25000) < 0.01
          and abs(gl("Supplier", S.party_name("suppliers", "BR1", code("002"))) - (-1200)) < 0.01)
    check("credit_limit", [float(x.credit_limit) for x in frappe.get_doc("Customer", S.party_name("customers", "BR1", code("0001"))).credit_limits] == [5000.0])
    q1, v1 = wh_stock(W["BR1"], all_codes)
    q2, v2 = wh_stock(W["BR2"], all_codes)
    check("branch1_stock_pieces_and_value", (q1, round(v1, 2)) == (18.0, 7600.0), f"{q1} {v1}")
    check("branch2_stock_pieces_and_value", (q2, round(v2, 2)) == (8.0, 2100.0), f"{q2} {v2}")
    check("negative_stock_not_loaded_not_zeroed_away", wh_stock(W["BR1"], [code("00450-L")])[0] == 0.0
          and any(d["reason"] == "NEGATIVE_STOCK" for d in c1["reconcile"]["explained"]))
    check("commit_reconciles", c1["reconcile"]["unexplained"] == 0, json.dumps(c1["reconcile"]["unexplained_rows"], ensure_ascii=False)[:600])
    check("audit_logged", frappe.db.exists("PARIS Audit Log", {"event": "sahl_migration", "reason": ["like", f"%{cfg['batch']}%"]}) is not None)
    paths = c1.get("report_files") or {}
    check("report_written", all(os.path.exists(p) for p in paths.values()) and len(paths) == 2, json.dumps(paths))

    # ------------------------------------------------------------ idempotent: a second run creates nothing
    n_items, n_je, n_se = frappe.db.count("Item"), frappe.db.count("Journal Entry"), frappe.db.count("Stock Entry")
    M.dry_run(files=files, config=cfg)
    c2 = M.commit(files=files, config=cfg, approved_by="TEST copy, fake data (MIG-1 runtime, again)")
    check("second_commit_creates_nothing", sum(c2["created"].values()) == 0 and (frappe.db.count("Item"), frappe.db.count("Journal Entry"), frappe.db.count("Stock Entry")) == (n_items, n_je, n_se),
          json.dumps(c2["created"]))
    check("second_commit_still_reconciles", c2["reconcile"]["unexplained"] == 0)
    check("second_commit_lists_existing_same", c2["existing"].get("same", 0) > 0 and c2["existing"].get("different", 0) == 0, json.dumps(c2["existing"]))

    # ------------------------------------------------------------ independent reads find a planted difference
    se = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Receipt", "purpose": "Material Receipt", "company": company, "to_warehouse": W["BR1"],
                         "items": [{"item_code": code("00123"), "qty": 1, "basic_rate": 200, "t_warehouse": W["BR1"]}]})
    se.insert(ignore_permissions=True)
    se.submit()
    rp = M.reconcile_site(files=files, config=cfg)
    keys = {(d["area"], d["key"]) for d in rp["unexplained_rows"]}
    check("planted_stock_difference_found", ("stock_pieces", f"BR1/{code('00123')}") in keys and ("stock_value", f"BR1/{code('00123')}") in keys, json.dumps(sorted(keys)))
    se.cancel()
    check("difference_gone_after_cancel", M.reconcile_site(files=files, config=cfg)["unexplained"] == 0)

    # ------------------------------------------------------------ a file that fails is rolled back whole; stock that needs it is skipped
    SUF2 = SUF + "B"
    files2 = F.make_files(suffix=SUF2)
    cfg2 = dict(cfg, batch=f"TEST-MIG1-{TAG}-B", uom_map={"قطعة": f"No Such UOM {TAG}"})
    plan2 = M.plan_files(files2, cfg2)
    out2 = M.apply_plan(plan2, cfg2, dry=False)
    steps = {s["step"]: s["status"] for s in out2["steps"]}
    check("failing_items_file_rolled_back_whole", steps.get("items") == "FAILED" and not frappe.db.exists("Item", "00123" + SUF2)
          and not frappe.db.exists("Item", "M-0450" + SUF2), json.dumps(steps))
    check("stock_skipped_when_items_failed", steps.get("stock BR1") == "SKIPPED" and steps.get("stock BR2") == "SKIPPED", json.dumps(steps))
    frappe.db.rollback()
except Exception:
    traceback.print_exc()
    check("script_completed", False)
finally:
    frappe.set_user("Administrator")
    frappe.db.set_single_value(SETTINGS, "setup_load_mode", mode_before[0] or 0)
    frappe.db.set_single_value(SETTINGS, "setup_load_mode_expires", mode_before[1])
    frappe.db.commit()

info(f"{sum(ok for _n, ok in RES)} of {len(RES)} checks passed")
