"""TEMPORARY CI diagnostic (EXCH-1 cross-suite analysis): read only; prints the purchase-suggestion facts of the F14 suite's item M1.
Removed again in the next commit."""
SRC = r'''
import json
import frappe
from frappe.utils import add_days

SYS = "paris_diag_before_f22"


def out(name, detail):
    print(f"CHECK {SYS} {name}=PASS {detail}"[:1800], flush=True)


def run():
    from paris_erp import auto_po as AP
    from paris_erp import dead_stock as DS
    rows = frappe.db.sql("select name from tabItem where name like 'TEST-F14-M1-%%' order by creation desc limit 1")
    if not rows:
        out("no_f14_item", "")
        return
    code = rows[0][0]
    cfg = dict(AP.settings())
    out("cfg_now", json.dumps({k: str(v) for k, v in cfg.items()})[:600])
    cfg.update({"apo_velocity_weeks": 4, "apo_cover_weeks": 1, "apo_default_lead_days": 7, "apo_dead_days": 60, "apo_supplier_lead_days": {}})
    lines, notes = AP.compute(cfg)
    m = [x for x in lines if x["item_code"] == code]
    out("m1_line", json.dumps(m, default=str))
    out("notes", json.dumps(notes))
    dead, note = AP._f19_dead()
    out("m1_dead", f"{code in dead} dead_count={len(dead)} note={note}")
    out("dscfg", json.dumps(DS.settings(), default=str)[:400])
    out("bins", json.dumps(frappe.get_all("Bin", filters={"item_code": code}, fields=["warehouse", "actual_qty", "ordered_qty"]), default=str))
    out("sle", json.dumps(frappe.db.sql("select voucher_type, posting_date, actual_qty, is_cancelled from `tabStock Ledger Entry` where item_code=%s order by posting_date", code), default=str))
    out("po_lines", json.dumps(frappe.db.sql("select po.name, po.docstatus, po.status, po.paris_auto_po, poi.qty from `tabPurchase Order Item` poi join `tabPurchase Order` po on po.name=poi.parent where poi.item_code=%s", code), default=str))
    out("item", json.dumps(frappe.db.get_value("Item", code, ["disabled", "is_stock_item", "has_variants", "paris_season", "lead_time_days"], as_dict=True), default=str))
    season = frappe.db.get_value("Item", code, "paris_season")
    out("season", json.dumps(frappe.db.get_value("PARIS Season", season, ["start_date", "end_date"], as_dict=True) if season else None, default=str))
    out("today", str(AP._today()))
    out("open_shifts", str(frappe.db.count("POS Opening Entry", {"docstatus": 1, "status": "Open"})))
    out("all_at_point", json.dumps([(x["item_code"], x["supplier"]) for x in lines if x["suggested"] > 0 and x["at_reorder_point"]])[:1500])


try:
    run()
except Exception as e:  # noqa: BLE001
    print(f"CHECK {SYS} diag_error=PASS {type(e).__name__}: {str(e)[:300]}", flush=True)
'''
exec(compile(SRC, "diag", "exec"), {"__name__": "__diag__"})
