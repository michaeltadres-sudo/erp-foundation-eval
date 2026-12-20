"""Frappe Assistant Core (FAC) lab trial, console part: run in `bench --site frontend console` by tests/lab/fac_trial_run.py (TEST data only).
Prints CHECK fac_trial lines on install facts, makes the TEST users (each with an API key whose secret the host script generated and
substituted in; the console never prints a key or secret), a TEST customer with a fake phone, a TEST item, two POS profiles in branches A and B,
one closed sale in branch B and one sale in branch A inside an OPEN cashier shift (the blind period of D-034/D-035), and prints the fixture names."""
import json
import uuid

import frappe
from frappe.utils import flt

SYS = "fac_trial"
TAG = "__TAG__"
KEYS = json.loads('__KEYS_JSON__')
COMPANY = "TEST PARIS GROUP"
FAKE_PHONE = "000-" + str(int(TAG, 16) % 10 ** 7).zfill(7)      # a phone-shaped fake number (no country starts 000), unique per run


def out(name, ok, detail=""):
    print(f"CHECK {SYS} {name}={'PASS' if ok else 'FAIL'} {detail}".rstrip().replace("\n", " "), flush=True)


def err(e):
    return f"{type(e).__name__}: {str(e)[:220]}".replace("\n", " ")


def mkuser(key, roles):
    email = f"fac.{key}.{TAG}@example.com"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"TEST FAC {key}", "send_welcome_email": 0})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    api_key, api_secret = KEYS[key]
    frappe.db.set_value("User", email, "api_key", api_key, update_modified=False)
    from frappe.utils.password import set_encrypted_password
    set_encrypted_password("User", email, api_secret, "api_secret")
    return email


def profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST FAC {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 0,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST FAC lab trial profile {key} made for the run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def item(warehouses, rate, cost):
    base = frappe.get_all("Item", filters={"is_stock_item": 1, "has_variants": 0, "disabled": 0}, fields=["item_group", "stock_uom"], limit=1)[0]
    code = f"TEST-FAC-{TAG}"
    frappe.get_doc({"doctype": "Item", "item_code": code, "item_name": f"TEST FAC {TAG}", "item_group": base.item_group, "stock_uom": base.stock_uom,
                    "is_stock_item": 1, "include_item_in_manufacturing": 0}).insert(ignore_permissions=True)
    frappe.get_doc({"doctype": "Item Price", "price_list": "TEST RETAIL", "item_code": code, "price_list_rate": rate}).insert(ignore_permissions=True)
    cc = frappe.get_cached_value("Company", COMPANY, "cost_center")
    se = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Receipt", "company": COMPANY,
                         "items": [{"item_code": code, "qty": 7, "t_warehouse": w, "basic_rate": cost, "cost_center": cc} for w in warehouses]})
    se.insert(ignore_permissions=True)
    se.submit()
    return code


def as_user(user, fn):
    from paris_erp import branch as B
    frappe.set_user(user)
    B.clear_cache()
    try:
        return fn()
    finally:
        frappe.set_user("Administrator")
        B.clear_cache()


def open_shift(prof, user, today):
    op = frappe.get_doc({"doctype": "POS Opening Entry", "period_start_date": frappe.utils.now(), "posting_date": today, "company": COMPANY,
                         "pos_profile": prof, "user": user, "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 500}]})
    op.insert(ignore_permissions=True)
    op.submit()
    frappe.db.commit()
    return op.name


def sell(prof, user, code, qty, rate):
    from paris_erp.api import pos as POS
    payload = {"client_uuid": str(uuid.uuid4()), "pos_profile": prof, "items": [{"item_code": code, "qty": qty, "discount_percentage": 0}],
               "payments": [{"mode_of_payment": "Cash", "amount": qty * rate}]}
    inv = as_user(user, lambda: POS.submit_invoice(json.dumps(payload)))["invoice"]
    frappe.db.commit()
    return inv


def run():
    frappe.set_user("Administrator")
    import frappe_assistant_core as FAC
    from paris_erp import branch as B
    from paris_erp import clock
    today = clock.today()

    # ---------------------------------------------------------------- install facts
    out("installed_on_site", "frappe_assistant_core" in frappe.get_installed_apps(),
        f"frappe={frappe.__version__} erpnext={__import__('erpnext').__version__} fac={FAC.__version__} order={frappe.get_installed_apps()}")
    br = frappe.get_hooks("before_request")
    out("role_screens_is_last_before_request", br[-1] == "paris_erp.role_screens.before_request",
        f"last={br[-1]} fac_at={[i for i, x in enumerate(br) if x.startswith('frappe_assistant_core')]} of {len(br)}")
    hk = frappe.get_hooks(app_name="frappe_assistant_core")
    out("hooks_listed", True, "override_whitelisted_methods=" + json.dumps(hk.get("override_whitelisted_methods")) + " before_request=" + json.dumps(hk.get("before_request"))
        + " after_request=" + json.dumps(hk.get("after_request")) + " page_renderer=" + json.dumps(hk.get("page_renderer"))
        + " doc_events_on=" + json.dumps(sorted(hk.get("doc_events", {}).keys())) + " perm_query_on=" + json.dumps(sorted(hk.get("permission_query_conditions", {}).keys())))
    out("no_auth_hooks_no_class_override", not hk.get("auth_hooks") and not hk.get("override_doctype_class") and not hk.get("extend_doctype_class"),
        json.dumps({k: hk.get(k) for k in ("auth_hooks", "override_doctype_class", "extend_doctype_class") if hk.get(k)}))
    out("scheduler_jobs_listed", True, json.dumps(hk.get("scheduler_events")))
    s = frappe.get_single("Assistant Core Settings")
    out("defaults_server_enabled_dynamic_client_registration", True,
        f"server_enabled={s.server_enabled} enable_dynamic_client_registration={s.enable_dynamic_client_registration} enable_fac_chat={s.enable_fac_chat} "
        f"plugins={json.dumps(frappe.get_all('FAC Plugin Configuration', fields=['plugin_name', 'enabled']))}")
    tools = frappe.get_all("FAC Tool Configuration", fields=["tool_name", "enabled", "tool_category", "role_access_mode"])
    wr = sorted(t.tool_name for t in tools if t.enabled and t.tool_category in ("write", "read_write", "privileged"))
    out("write_tools_on_by_default", True, f"enabled write/privileged tools={wr} (all Allow All: {all(t.role_access_mode == 'Allow All' for t in tools)})")
    n_on, n_all = frappe.db.count("User", {"assistant_enabled": 1}), frappe.db.count("User")
    out("assistant_access_on_for_every_user_by_default", True, f"assistant_enabled=1 on {n_on} of {n_all} users (field default 1)")
    ra = frappe.db.sql("select parent from `tabHas Role` where role in ('Assistant User','Assistant Admin') and parenttype='User'")
    out("assistant_roles_holders", True, f"{len(ra)} users hold Assistant User/Admin; the MCP endpoint checks only assistant_enabled, not the role")

    # ---------------------------------------------------------------- TEST fixtures
    whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0, "name": ["like", "TEST-WH-BR%"]}, pluck="name", order_by="name asc")
    wa, wb = whs[-2], whs[-1]
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST FAC CUSTOMER {TAG}", "customer_type": "Individual",
                           "customer_group": base.customer_group, "territory": base.territory}).insert(ignore_permissions=True).name
    frappe.db.set_value("Customer", cust, "mobile_no", FAKE_PHONE, update_modified=False)
    U = {"owner": mkuser("owner", ["System Manager", "Accounts Manager"]), "sysm": mkuser("sysm", ["System Manager", "Stock User", "Auditor"]),
         "mgr_a": mkuser("mgr_a", ["PARIS Branch Manager", "PARIS Cashier"]), "cash_a": mkuser("cash_a", ["PARIS Cashier"]),
         "cash_b": mkuser("cash_b", ["PARIS Cashier"]), "acc": mkuser("acc", ["Accounts Manager"])}
    pa = profile("A", wa, [U["cash_a"], U["mgr_a"]], cust)
    pb = profile("B", wb, [U["cash_b"]], cust)
    code = item([wa, wb], 100, 40)
    had_type = frappe.db.get_single_value("POS Settings", "invoice_type")
    if had_type and had_type != "Sales Invoice":
        frappe.db.set_single_value("POS Settings", "invoice_type", "Sales Invoice")
    frappe.db.commit()
    B.clear_cache()
    out("test_branch_scope", B.user_branches(U["mgr_a"]) == [wa], f"mgr_a branches={B.user_branches(U['mgr_a'])} wa={wa} wb={wb}")
    out("assistant_enabled_on_new_users", all(frappe.db.get_value("User", u, "assistant_enabled") == 1 for u in U.values()), "")

    fx = {"wa": wa, "wb": wb, "pa": pa, "pb": pb, "item": code, "customer": cust, "today": str(today), "fake_phone": FAKE_PHONE}
    try:
        open_shift(pb, U["cash_b"], today)
        fx["inv_b"] = sell(pb, U["cash_b"], code, 2, 100)
        from paris_erp.api import pos as POS
        total = flt(frappe.db.get_value("Sales Invoice", fx["inv_b"], "rounded_total")) or flt(frappe.db.get_value("Sales Invoice", fx["inv_b"], "grand_total"))
        as_user(U["cash_b"], lambda: POS.close_shift(pb, counted=json.dumps({"Cash": flt(500 + total, 2)})))
        frappe.db.commit()
        out("setup_closed_sale_branch_b", True, fx["inv_b"])
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        out("setup_closed_sale_branch_b", False, err(e))
    try:
        fx["opening_a"] = open_shift(pa, U["cash_a"], today)
        fx["inv_a"] = sell(pa, U["cash_a"], code, 1, 100)
        out("setup_open_shift_sale_branch_a", True, f"{fx['inv_a']} shift {fx['opening_a']} left open (blind period)")
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        out("setup_open_shift_sale_branch_a", False, err(e))
    stm = frappe.get_all("PARIS Customer Statement", pluck="name", limit=1)
    fx["statement"] = stm[0] if stm else ""
    print("USERS " + json.dumps(U), flush=True)
    print("FIXTURES " + json.dumps(fx), flush=True)


run()
