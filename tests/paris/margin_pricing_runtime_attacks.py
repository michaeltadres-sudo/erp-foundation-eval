"""D-146 pricing by profit percentage. What must hold (CHECK margin_pricing <name>=PASS|FAIL): the owner sees cost, today's price and the
new price of a fake receipt; applying writes the selling price list with the price history and the audit log, and an unchanged price is left
alone; a reason is required; a System Manager who is not the owner and a branch manager are refused both reading and applying; a draft
receipt is refused. Fake data only."""
SRC = r'''
import re
import secrets

import frappe

SYS = "margin_pricing"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)
SETTINGS_KEYS = ("owner_account",)


def _clean(s, n=400):
    return re.sub(r"\s+", " ", str(s or "")).replace("=", ":").replace("Traceback", "Tb")[:n]


def _out(name, ok, detail=""):
    print(f"CHECK {SYS} {name}={'PASS' if ok else 'FAIL'} {_clean(detail)}".rstrip(), flush=True)


def _info(msg):
    print(f"INFO {SYS} {msg}", flush=True)


def _err(e):
    msg = str(e)
    if not msg.strip():
        log = [str(m.get("message") if isinstance(m, dict) else m) for m in (getattr(frappe.local, "message_log", None) or [])][-1:]
        msg = " ".join(log)
    return f"{type(e).__name__}: {msg[:300]}".replace("\n", " ")


def _code(text):
    m = re.search(r"\[([A-Z][A-Z0-9_]{2,})\]", text or "")
    return m.group(1) if m else None


def as_user(user, fn):
    from paris_erp import branch as B
    frappe.set_user(user)
    B.clear_cache()
    try:
        return fn()
    finally:
        frappe.set_user("Administrator")
        B.clear_cache()


def attempt(user, fn):
    """(ok, result or error text); the transaction is rolled back after a refusal."""
    try:
        r = as_user(user, fn)
        frappe.db.commit()
        return True, r
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        frappe.local.message_log = []
        return False, _err(e)


def make_user(key, roles):
    u = frappe.get_doc({"doctype": "User", "email": f"mrgp.{key}.{TAG}@example.com", "first_name": f"MRGP {key}", "send_welcome_email": 0,
                        "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return u.name


def set_setting(field, value):
    frappe.db.sql("delete from `tabSingles` where doctype='PARIS Settings' and field=%s", (field,))
    if value is not None:
        frappe.db.sql("insert into `tabSingles` (doctype, field, value) values ('PARIS Settings', %s, %s)", (field, str(value)))
    frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
    frappe.db.commit()


def run():
    frappe.set_user("Administrator")
    raw = {k: frappe.db.sql("select value from `tabSingles` where doctype='PARIS Settings' and field=%s", (k,)) for k in SETTINGS_KEYS}
    try:
        _run()
    finally:
        frappe.set_user("Administrator")
        frappe.db.rollback()
        for k, v in raw.items():
            set_setting(k, v[0][0] if v else None)
        _info("settings restored")


def _run():
    from frappe.utils import flt

    from paris_erp import margin_pricing as MP
    from paris_erp import owner as OW

    company = frappe.db.get_single_value("Global Defaults", "default_company") or frappe.get_all("Company", pluck="name")[0]
    cur = frappe.db.get_value("Company", company, "default_currency")
    wo, cc = frappe.db.get_value("Company", company, ["write_off_account", "cost_center"])
    mop = frappe.db.get_value("Mode of Payment", {"type": "Cash"}, "name") or frappe.db.get_value("Mode of Payment", {}, "name")
    grp = frappe.db.get_value("Item Group", {"is_group": 0}, "name")
    had_owner = OW.owner_account()
    if not had_owner:
        owner = make_user("owner", ["System Manager", "Accounts Manager", "Sales Manager", "PARIS Owner"])
        frappe.db.commit()
        set_setting("owner_account", owner)
    OWNER = OW.owner_account()
    sysm = make_user("sys", ["System Manager"])
    mgr = make_user("mgr", ["PARIS Branch Manager"])
    wh = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"MRGP {TAG}", "company": company}).insert(ignore_permissions=True).name
    sell = frappe.get_doc({"doctype": "Price List", "price_list_name": f"MRGP Sell {TAG}", "currency": cur, "selling": 1, "enabled": 1}).insert(ignore_permissions=True).name
    frappe.get_doc({"doctype": "POS Profile", "name": f"MRGP {TAG}", "company": company, "warehouse": wh, "currency": cur, "selling_price_list": sell,
                    "write_off_account": wo, "write_off_cost_center": cc, "payments": [{"mode_of_payment": mop, "default": 1}],
                    "applicable_for_users": [{"user": mgr, "default": 1}]}).insert(ignore_permissions=True)
    sup = frappe.get_doc({"doctype": "Supplier", "supplier_name": f"TEST MRGP SUPPLIER {TAG}", "supplier_group": frappe.db.get_value("Supplier Group", {}, "name")}).insert(ignore_permissions=True).name
    it = {}
    for k in ("a", "b"):
        it[k] = frappe.get_doc({"doctype": "Item", "item_code": f"MRGP-{k}-{TAG}", "item_name": f"MRGP {k} {TAG}", "item_group": grp, "stock_uom": "Nos",
                                "is_stock_item": 1}).insert(ignore_permissions=True).name
    frappe.get_doc({"doctype": "Item Price", "price_list": sell, "item_code": it["b"], "price_list_rate": 60}).insert(ignore_permissions=True)

    def receipt(submit=True):
        d = frappe.get_doc({"doctype": "Purchase Receipt", "supplier": sup, "company": company, "set_warehouse": wh, "posting_date": frappe.utils.today(),
                            "items": [{"item_code": it["a"], "qty": 2, "rate": 100, "warehouse": wh}, {"item_code": it["b"], "qty": 1, "rate": 40, "warehouse": wh}]})
        if frappe.db.exists("DocType", "PARIS Season"):          # F1 (D-079): every purchase line carries a season, as a real one does
            if not frappe.db.exists("PARIS Season", "Summer 2097"):
                frappe.get_doc({"doctype": "PARIS Season", "season_type": "Summer", "year": 2097, "season_name": "Summer 2097", "enabled": 1,
                                "start_date": str(frappe.utils.add_days(frappe.utils.today(), -60)),
                                "end_date": str(frappe.utils.add_days(frappe.utils.today(), 300))}).insert(ignore_permissions=True)
            for r in d.items:
                r.paris_season = "Summer 2097"
        d.insert(ignore_permissions=True)
        if submit:
            d.submit()
        return d.name

    pr, draft = receipt(), receipt(False)
    frappe.db.commit()
    ok, r = attempt(OWNER, lambda: MP.price_plan(pr, 50, 5))
    by = {x["item_code"]: x for x in (r.get("rows") or [])} if ok else {}
    _out("the_owner_sees_the_plan", ok and flt(by.get(it["a"], {}).get("cost")) == 100 and by[it["a"]]["new_price"] == 150 and by[it["a"]]["current_price"] is None, str(r)[:300])
    _out("an_unchanged_price_is_marked", ok and by.get(it["b"], {}).get("new_price") == 60 and not by[it["b"]]["changes"], str(by.get(it["b"]))[:200])
    ok, r = attempt(OWNER, lambda: MP.apply_price_plan(pr, 50, 5, reason=""))
    _out("a_reason_is_required", not ok, str(r)[:160])
    for who, u in (("system_manager", sysm), ("branch_manager", mgr)):
        ok, r = attempt(u, lambda: MP.price_plan(pr, 50, 5))
        _out(f"a_{who}_cannot_read_the_plan", not ok and "OWNER_ONLY" in str(r), str(r)[:160])
        ok, r = attempt(u, lambda: MP.apply_price_plan(pr, 50, 5, reason=f"TEST MRGP {TAG} attack on the prices of this receipt"))
        _out(f"a_{who}_cannot_apply", not ok and "OWNER_ONLY" in str(r), str(r)[:160])
    ok, r = attempt(OWNER, lambda: MP.price_plan(draft, 50, 5))
    _out("a_draft_receipt_is_refused", not ok and "NOT_SUBMITTED" in str(r), str(r)[:160])
    ok, r = attempt(OWNER, lambda: MP.apply_price_plan(pr, 50, 5, reason=f"TEST MRGP {TAG} new season prices at fifty percent"))
    _out("the_owner_applies", ok and r.get("changed") == 1, str(r)[:200])
    rate = frappe.db.get_value("Item Price", {"price_list": sell, "item_code": it["a"], "customer": ["is", "not set"]}, "price_list_rate")
    _out("the_price_list_has_the_new_price", flt(rate) == 150, str(rate))
    _out("the_unchanged_price_stays", flt(frappe.db.get_value("Item Price", {"price_list": sell, "item_code": it["b"]}, "price_list_rate")) == 60, "")
    _out("the_change_is_logged", bool(frappe.get_all("PARIS Audit Log", filters={"event": "price_by_margin", "reference_name": pr}, limit=1)), "")
    ok, r = attempt(OWNER, lambda: MP.apply_price_plan(pr, 60, 5, reason=f"TEST MRGP {TAG} prices again at sixty percent now"))
    hist = frappe.get_all("PARIS Price Change", filters={"item_code": it["a"]}, fields=["old_rate", "new_rate"]) if ok else []
    _out("a_second_change_keeps_the_price_history", ok and any(flt(h.old_rate) == 150 and flt(h.new_rate) == 160 for h in hist), str(hist)[:200])

try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_margin_pricing_runtime", "exec"), {"__name__": "__paris_margin_pricing__"})

print("INFO margin_pricing end of script", flush=True)
