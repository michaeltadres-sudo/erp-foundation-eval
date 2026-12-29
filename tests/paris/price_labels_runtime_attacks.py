"""D-146 a new label when a price changes. What must hold (CHECK price_labels <name>=PASS|FAIL): a branch manager prints his own branch's
changed prices, one label per piece in stock at today's price; an item whose price did not change, or that the branch does not hold, gets
none; no buying price in the answer or the page; another branch, and a branch that does not exist, get the same refusal; a plain user and a
Block are refused. Fake data only (own warehouses, items, price lists, users)."""
SRC = r'''
import re
import secrets

import frappe

SYS = "price_labels"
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
    u = frappe.get_doc({"doctype": "User", "email": f"prlb.{key}.{TAG}@example.com", "first_name": f"PRLB {key}", "send_welcome_email": 0,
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
    from erpnext.stock.doctype.stock_entry.stock_entry_utils import make_stock_entry
    from frappe.utils import add_days, getdate

    from paris_erp import capabilities as CAP
    from paris_erp import price_labels as PL

    company = frappe.db.get_single_value("Global Defaults", "default_company") or frappe.get_all("Company", pluck="name")[0]
    cur = frappe.db.get_value("Company", company, "default_currency")
    wo, cc = frappe.db.get_value("Company", company, ["write_off_account", "cost_center"])
    mop = frappe.db.get_value("Mode of Payment", {"type": "Cash"}, "name") or frappe.db.get_value("Mode of Payment", {}, "name")
    grp = frappe.db.get_value("Item Group", {"is_group": 0}, "name")
    wh = {}
    for k in ("A", "B"):
        wh[k] = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"PRLB {k} {TAG}", "company": company}).insert(ignore_permissions=True).name
    sell = frappe.get_doc({"doctype": "Price List", "price_list_name": f"PRLB Sell {TAG}", "currency": cur, "selling": 1, "enabled": 1}).insert(ignore_permissions=True).name
    buy = frappe.get_doc({"doctype": "Price List", "price_list_name": f"PRLB Buy {TAG}", "currency": cur, "buying": 1, "enabled": 1}).insert(ignore_permissions=True).name
    mgr = make_user("mgr", ["PARIS Branch Manager"])
    plain = make_user("plain", [])
    for k in ("A", "B"):
        frappe.get_doc({"doctype": "POS Profile", "name": f"PRLB {k} {TAG}", "company": company, "warehouse": wh[k], "currency": cur, "selling_price_list": sell,
                        "write_off_account": wo, "write_off_cost_center": cc, "payments": [{"mode_of_payment": mop, "default": 1}],
                        "applicable_for_users": [{"user": mgr, "default": 1}] if k == "A" else []}).insert(ignore_permissions=True)
    items = {}
    for k, bar in (("new", "PRLB-NEW-" + TAG), ("old", "PRLB-OLD-" + TAG), ("none", "PRLB-NONE-" + TAG)):
        items[k] = frappe.get_doc({"doctype": "Item", "item_code": f"PRLB-{k}-{TAG}", "item_name": f"PRLB {k} {TAG}", "item_group": grp, "stock_uom": "Nos",
                                   "is_stock_item": 1, "barcodes": [{"barcode": bar}]}).insert(ignore_permissions=True).name
    for k, qty in (("new", 3), ("old", 2)):
        make_stock_entry(item_code=items[k], qty=qty, to_warehouse=wh["A"], rate=11.11, company=company)
    for k, rate in (("new", 250), ("old", 120), ("none", 90)):
        frappe.get_doc({"doctype": "Item Price", "price_list": sell, "item_code": items[k], "price_list_rate": rate}).insert(ignore_permissions=True)
    frappe.get_doc({"doctype": "Item Price", "price_list": buy, "item_code": items["new"], "price_list_rate": 7.77}).insert(ignore_permissions=True)
    old = frappe.db.get_value("Item Price", {"price_list": sell, "item_code": items["old"]})
    long_ago = str(add_days(getdate(), -40)) + " 10:00:00"
    frappe.db.sql("update `tabItem Price` set creation = %s, modified = %s, valid_from = %s where name = %s",
                  (long_ago, long_ago, long_ago[:10], old))   # test fixture: a price set 40 days ago (ERPNext fills valid_from with that day)
    frappe.db.commit()

    ok, r = attempt(mgr, lambda: PL.price_change_rows(wh["A"]))
    codes = {i["item_code"]: i for i in (r.get("items") or [])} if ok else {}
    _out("the_manager_sees_his_changed_price", ok and items["new"] in codes and codes[items["new"]]["pieces"] == 3 and codes[items["new"]]["price"] == 250, str(r)[:300])
    _out("an_unchanged_price_has_no_label", ok and items["old"] not in codes, str(list(codes))[:200])
    _out("an_item_not_in_stock_has_no_label", ok and items["none"] not in codes, "")
    _out("one_label_per_piece", ok and r.get("labels") == 3, str(r.get("labels")))
    _out("no_buying_price", ok and "7.77" not in str(r) and "11.11" not in str(r), "")
    ok, r = attempt(mgr, lambda: PL.price_change_rows(wh["A"], str(add_days(getdate(), -60))))
    _out("a_longer_range_finds_the_older_change", ok and items["old"] in {i["item_code"] for i in r.get("items") or []}, str(r)[:200])
    ok, page = attempt(mgr, lambda: (PL.print_price_change(wh["A"]), str(frappe.local.message or ""))[1])
    _out("the_print_page_has_the_labels", ok and page.count('class="lb"') == 3 and "7.77" not in page and "11.11" not in page, str(page)[:200])
    ok, other = attempt(mgr, lambda: PL.price_change_rows(wh["B"]))
    ok2, missing = attempt(mgr, lambda: PL.price_change_rows(f"PRLB NOPE {TAG}"))
    _out("another_branch_is_refused", not ok and "own branch" in str(other), str(other)[:160])
    _out("a_missing_branch_gets_the_same_refusal", not ok2 and _clean(other)[:60] == _clean(missing)[:60], f"{_clean(other)[:80]} | {_clean(missing)[:80]}")
    ok, r = attempt(plain, lambda: PL.price_change_rows(wh["A"]))
    _out("a_plain_user_is_refused", not ok and "permission" in str(r).lower(), str(r)[:160])
    CAP.set_decision(mgr, "STK-LABELS", "block")
    frappe.db.commit()
    try:
        ok, r = attempt(mgr, lambda: PL.price_change_rows(wh["A"]))
        _out("a_block_is_refused", not ok and "permission" in str(r).lower(), str(r)[:160])
    finally:
        CAP.set_decision(mgr, "STK-LABELS", None)
        frappe.db.commit()
    ok, r = attempt(mgr, lambda: PL.price_change_rows(wh["A"], str(add_days(getdate(), 1))))
    _out("a_bad_day_is_refused", not ok, str(r)[:160])

try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_price_labels_runtime", "exec"), {"__name__": "__paris_price_labels__"})

print("INFO price_labels end of script", flush=True)
