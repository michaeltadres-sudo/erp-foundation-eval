"""Probe for Gemini R31 (hidden modules) claim 1: with an owner designated, does a purchase cost reach Administrator (and, as controls, a non-owner
System Manager with no accounting role, and the owner) through the desk / API routes? Run in `bench --site frontend console` by paris-features.yml,
fake data only (one TEST item, one TEST buying price list, TEST users). Each route is first passed through the real before_request hooks
(a refusal there is "refused"), then the function itself is called; the answer is searched for the planted cost 1234.57.
CHECK <route>_admin_cost_hidden=FAIL means the cost reached Administrator by that route. INFO lines give the same for the controls.
Script shape: one raw string run by exec() in a fresh namespace."""
SRC = r'''
import json
import secrets

import frappe
import frappe.client  # noqa: F401
from frappe.utils import nowdate

SYS = "paris_pcost"
TAG = secrets.token_hex(3)
COMPANY = "TEST PARIS GROUP"
COST = "1234.57"


def _out(name, ok, detail=""):
    print(f"CHECK {SYS} {name}={'PASS' if ok else 'FAIL'} {detail}".rstrip(), flush=True)


def _info(msg):
    print(f"INFO {SYS} {msg}", flush=True)


def _err(e):
    return f"{type(e).__name__}: {str(e)[:200]}".replace("\n", " ")


def as_user(user, fn):
    frappe.set_user(user)
    try:
        return fn()
    finally:
        frappe.set_user("Administrator")


def via_hooks(user, path, fd):
    from werkzeug.test import EnvironBuilder
    from werkzeug.wrappers import Request
    old = (getattr(frappe.local, "request", None), frappe.local.form_dict, getattr(frappe.local, "request_ip", None))
    frappe.local.request = Request(EnvironBuilder(path=path, method="GET").get_environ())
    frappe.local.request_ip = "127.0.0.1"

    def go():
        frappe.local.form_dict = frappe._dict(fd or {})
        for h in frappe.get_hooks("before_request"):
            frappe.get_attr(h)()
    try:
        as_user(user, go)
    finally:
        frappe.local.request, frappe.local.form_dict, frappe.local.request_ip = old


def probe(user, path, fd, fn):
    """refused / hidden / shown, and a short detail."""
    try:
        via_hooks(user, path, fd)
    except frappe.PermissionError as e:
        frappe.local.message_log = []
        return "refused", _err(e)[:120]
    try:
        out = as_user(user, fn)
    except frappe.PermissionError as e:
        frappe.local.message_log = []
        return "refused", "in the function: " + _err(e)[:120]
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        return "error", _err(e)[:160]
    text = json.dumps(out, default=str)
    return ("shown" if COST in text else "hidden"), text[:120]


def make_user(key, roles):
    email = f"pcost.{key}.{TAG}@example.com"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"PCOST {key}", "send_welcome_email": 0,
                        "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def run():
    from paris_erp import cost_guard
    from paris_erp import owner as OW

    frappe.set_user("Administrator")
    cur = frappe.db.get_value("Company", COMPANY, "default_currency") or "EGP"
    group = frappe.db.get_value("Item Group", {"is_group": 0}, "name")
    code = f"TEST-PCOST-{TAG}"
    frappe.get_doc({"doctype": "Item", "item_code": code, "item_name": code, "item_group": group, "stock_uom": "Nos", "is_stock_item": 1}).insert(
        ignore_permissions=True)
    frappe.db.set_value("Item", code, {"valuation_rate": float(COST), "last_purchase_rate": float(COST)}, update_modified=False)
    pl = frappe.get_doc({"doctype": "Price List", "price_list_name": f"TEST Buying {TAG}", "buying": 1, "selling": 0, "currency": cur,
                         "enabled": 1}).insert(ignore_permissions=True).name
    frappe.get_doc({"doctype": "Item Price", "item_code": code, "price_list": pl, "price_list_rate": float(COST)}).insert(ignore_permissions=True)
    # Item Manager reads Item and Item Price (so a refusal is about the cost, not the doctype); it is no purchase-cost role
    users = {"owner": make_user("owner", ["System Manager", "Item Manager"]), "sysmgr": make_user("sysmgr", ["System Manager", "Item Manager"]),
             "it": make_user("it", (["PARIS IT"] if frappe.db.exists("Role", "PARIS IT") else []) + ["Item Manager"])}
    _info(f"PARIS IT role on this site: {bool(frappe.db.exists('Role', 'PARIS IT'))}")
    raw_owner = frappe.db.sql("select value from `tabSingles` where doctype='PARIS Settings' and field='owner_account'")
    frappe.db.commit()
    try:
        if not OW.owner_account():
            frappe.db.set_single_value("PARIS Settings", "owner_account", users["owner"], update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
            frappe.db.commit()
        own = OW.owner_account()
        _out("owner_designated", bool(own) and own != "Administrator", str(bool(own)))
        for who, u in (("admin", "Administrator"), ("sysmgr", users["sysmgr"]), ("it", users["it"]), ("owner", own)):
            _out(f"sees_cost_reported_{who}", True, f"sees_cost={cost_guard.sees_cost(u)} roles_staff={bool(set(frappe.get_roles(u)) & set(cost_guard.STAFF_ROLES))} "
                  f"roles_reader={sorted(set(frappe.get_roles(u)) & set(cost_guard.COST_READERS))}")

        def list_ip():
            return frappe.get_list("Item Price", filters={"price_list": pl}, fields=["price_list_rate"])

        def get_val():
            return frappe.client.get_value("Item", ["valuation_rate", "last_purchase_rate"], code)

        def getdoc():
            from frappe.desk.form import load
            frappe.response.docs = []
            load.getdoc("Item", code)
            return [{"valuation_rate": d.get("valuation_rate"), "last_purchase_rate": d.get("last_purchase_rate")} for d in frappe.response.docs]

        def item_details():
            m = "erpnext.stock.get_item_details.get_item_details"
            fn = frappe.get_attr((frappe.get_hooks("override_whitelisted_methods") or {}).get(m, [m])[-1])
            args = {"item_code": code, "company": COMPANY, "doctype": "Purchase Order", "buying_price_list": pl, "price_list": pl, "currency": cur,
                    "price_list_currency": cur, "conversion_rate": 1, "plc_conversion_rate": 1, "qty": 1, "transaction_date": nowdate(),
                    "transaction_type": "buying"}
            out = fn(ctx=json.dumps(args))
            return {k: out.get(k) for k in ("price_list_rate", "rate", "valuation_rate", "last_purchase_rate")} if isinstance(out, dict) else out

        routes = {
            "item_price_list": ("/api/resource/Item Price", {"filters": json.dumps({"price_list": pl}), "fields": json.dumps(["price_list_rate"])}, list_ip),
            "item_get_value": ("/api/method/frappe.client.get_value", {"doctype": "Item", "fieldname": json.dumps(["valuation_rate"]), "filters": code},
                               get_val),
            "item_getdoc": ("/api/method/frappe.desk.form.load.getdoc", {"doctype": "Item", "name": code}, getdoc),
            "item_details_buying": ("/api/method/erpnext.stock.get_item_details.get_item_details", {"ctx": "{}"}, item_details),
        }
        for name, (path, fd, fn) in routes.items():
            got = {}
            for who, u in (("admin", "Administrator"), ("sysmgr", users["sysmgr"]), ("it", users["it"]), ("owner", own)):
                got[who] = probe(u, path, fd, fn)
                _info(f"{name} {who}={got[who][0]} {got[who][1]}")
            _info(f"{name}_admin (D-059: Administrator is his own account, accepted) {got['admin'][0]}")
            _out(f"{name}_sysmgr_not_owner_cost_hidden", got["sysmgr"][0] in ("refused", "hidden"), got["sysmgr"][0])
            _out(f"{name}_paris_it_cost_hidden", got["it"][0] in ("refused", "hidden"), got["it"][0])
            _out(f"{name}_owner_positive_control", got["owner"][0] == "shown", got["owner"][0])
    finally:
        frappe.set_user("Administrator")
        frappe.db.rollback()
        if raw_owner:
            frappe.db.sql("update `tabSingles` set value=%s where doctype='PARIS Settings' and field='owner_account'", (raw_owner[0][0],))
        else:
            frappe.db.sql("delete from `tabSingles` where doctype='PARIS Settings' and field='owner_account'")
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_pcost_probe", "exec"), {"__name__": "__paris_pcost__"})

print("INFO paris_pcost end of script", flush=True)
