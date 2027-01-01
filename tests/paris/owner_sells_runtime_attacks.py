"""D-148 (26 Dec 2026, his words «المفروض انت كمالك يبقي لي كل الصلاحيات ممكن تفتحلي فاتوره بيع وتسجل الحركات باسمي»): THE OWNER SELLS FROM HIS
OWN ACCOUNT, IN HIS OWN DRAWER AND SHIFT, AND EVERYTHING CARRIES HIS NAME.

What must hold (CHECK owner_sells <name>=PASS|FAIL):
  - only the designated owner, signed in as himself, makes his drawer for a branch (a copy of the branch's cashier profile, the owner its ONLY user,
    marked paris_owner_drawer); a cashier or a System Manager who is not the owner cannot, and nobody else sets the mark; a cashier cannot be added;
  - the owner opens no shift in a cashier's drawer (OWNER_USE_OWN_DRAWER) and sells in no cashier's shift; a cashier opens and sells in no owner drawer;
  - the owner opens, sells and closes his own shift in his drawer while the cashier's shift stays open and his; the sale carries the owner's name
    and drawer; his drawer needs no salesperson; the opening and the closing are logged as done and approved by the owner himself.
Fake data only, as the other runtime scripts (TEST users with random passwords, TEST price list, warehouse, item, POS profile; a TEST owner when the
site has none). Script shape: one raw string run by exec() in a fresh namespace."""
SRC = r'''
import json
import re
import secrets
import uuid

import frappe
from frappe.utils import cint

SYS = "owner_sells"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)
ITEMS = []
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
    u = frappe.get_doc({"doctype": "User", "email": f"ows.{key}.{TAG}@example.com", "first_name": f"OWS {key}", "send_welcome_email": 0,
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
        try:
            for code in ITEMS:
                frappe.db.set_value("Item", code, "disabled", 1, update_modified=False)
            frappe.db.commit()
        except Exception as e:  # noqa: BLE001
            frappe.db.rollback()
            _info(f"items not disabled: {_err(e)}")
        _info("settings restored, items disabled")


def _run():
    from paris_erp import owner as OW
    from paris_erp import owner_till as OT
    from paris_erp import shift_guard
    from paris_erp.api import pos as P

    ROLES_OWNER = ["System Manager", "Accounts Manager", "Sales Manager", "Sales Master Manager", "Stock Manager", "Purchase Manager",
                   "Purchase Master Manager", "Item Manager", "PARIS Owner"]
    had_owner = OW.owner_account()
    CA = make_user("cash", ["PARIS Cashier"])
    SM = make_user("sm", ["System Manager"])
    if not had_owner:
        owner = make_user("owner", ROLES_OWNER)
        frappe.db.commit()
        set_setting("owner_account", owner)
    frappe.db.commit()
    OWNER = OW.owner_account()
    _info(f"owner holds PARIS Cashier: {'PARIS Cashier' in frappe.get_roles(OWNER)}")

    comp = frappe.get_doc("Company", COMPANY)
    cur = comp.default_currency or "EGP"
    PL = frappe.get_doc({"doctype": "Price List", "price_list_name": f"TEST OWS {TAG}", "selling": 1, "currency": cur}).insert(ignore_permissions=True).name
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    walkin = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST OWS walkin {TAG}", "customer_type": "Individual",
                             "customer_group": base.customer_group, "territory": base.territory}).insert(ignore_permissions=True).name
    WA = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"OWS WA {TAG}", "company": COMPANY}).insert(ignore_permissions=True).name
    group = frappe.get_all("Item Group", filters={"is_group": 0}, pluck="name", limit=1)[0]
    ITEM = f"TEST-OWS-I1-{TAG}"
    frappe.get_doc({"doctype": "Item", "item_code": ITEM, "item_name": ITEM, "item_group": group, "stock_uom": "Nos", "is_stock_item": 1,
                    "valuation_rate": 50}).insert(ignore_permissions=True)
    ITEMS.append(ITEM)
    frappe.get_doc({"doctype": "Item Price", "item_code": ITEM, "price_list": PL, "price_list_rate": 100}).insert(ignore_permissions=True)
    se = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Receipt", "purpose": "Material Receipt", "company": COMPANY,
                         "to_warehouse": WA, "items": [{"item_code": ITEM, "qty": 50, "t_warehouse": WA, "basic_rate": 50}]})
    se.insert(ignore_permissions=True)
    se.submit()
    frappe.db.commit()
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")

    def make_profile():
        p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST OWS PA {TAG}", "company": COMPANY, "customer": walkin, "warehouse": WA,
                            "currency": cur, "selling_price_list": PL, "write_off_account": comp.write_off_account,
                            "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 0,
                            "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                            "applicable_for_users": [{"user": CA, "default": 1}], "paris_cash_move_cap": 503,
                            "paris_max_discount_percent": 10, "paris_max_discount_percent_manager": 20,
                            "paris_limit_change_reason": f"TEST OWS owner sells profile made for the runtime run {TAG}"})
        p.insert(ignore_permissions=True)
        return p.name
    PA = as_user(OWNER, make_profile)
    frappe.db.commit()
    # review: the branch has a salesperson, so a cashier's sale needs one and the owner's does not
    parent_sp = frappe.get_all("Sales Person", filters={"is_group": 1}, pluck="name", limit=1)
    # D-072 (29 Dec, run 52534463500): made by the owner; Administrator is refused the sales team once an owner is designated (D-036)
    SP = as_user(OWNER, lambda: frappe.get_doc({"doctype": "Sales Person", "sales_person_name": f"TEST OWS SP {TAG}", "is_group": 0, "enabled": 1,
                                                "paris_branch": WA, "parent_sales_person": parent_sp[0] if parent_sp else None}).insert(ignore_permissions=True).name)
    WB = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"OWS WB {TAG}", "company": COMPANY}).insert(ignore_permissions=True).name
    def make_profile_b():
        p = frappe.copy_doc(frappe.get_doc("POS Profile", PA))
        p.set("__newname", f"TEST OWS PB {TAG}")
        p.warehouse = WB
        p.set("applicable_for_users", [{"user": CA, "default": 0}])
        p.paris_limit_change_reason = f"TEST OWS second branch profile for the runtime run {TAG}"
        p.insert(ignore_permissions=True)
        return p.name
    as_user(OWNER, make_profile_b)
    frappe.db.commit()

    def sale(profile):
        return json.dumps({"client_uuid": str(uuid.uuid4()), "pos_profile": profile, "items": [{"item_code": ITEM, "qty": 1}],
                           "payments": [{"mode_of_payment": "Cash", "amount": 100}]})

    # ---------------------------------------------------------------- who sees / makes an owner drawer
    ok, r = attempt(CA, lambda: OT.my_drawers())
    _out("my_drawers_tells_a_cashier_nothing", ok and r == {"owner": 0}, f"{r}")
    ok, r = attempt(CA, lambda: OT.make_drawer(WA))
    _out("cashier_cannot_make_an_owner_drawer", not ok and "OWNER_ONLY" in str(r), str(r))
    ok, r = attempt(SM, lambda: OT.make_drawer(WA))
    _out("system_manager_who_is_not_the_owner_cannot_make_one", not ok and "OWNER_ONLY" in str(r), str(r))
    ok, r = attempt(OWNER, lambda: OT.my_drawers())
    _out("owner_sees_the_branch_without_a_drawer", ok and r.get("owner") == 1 and WA in (r.get("branches_without") or []), f"{r if not ok else r.get('branches_without')}")

    # ---------------------------------------------------------------- the owner on the CASHIER's drawer: refused with its own code
    ok, r = attempt(OWNER, lambda: P.open_shift(PA, 100))
    _out("owner_cannot_open_a_shift_in_the_cashier_drawer", not ok and "OWNER_USE_OWN_DRAWER" in str(r), str(r))

    ok, r = attempt(OWNER, lambda: OT.make_drawer(WA))
    OD = r.get("pos_profile") if ok and isinstance(r, dict) else None
    _out("owner_makes_his_drawer", ok and bool(OD) and r.get("made") == 1, f"{r}")
    if not OD:
        return
    d = frappe.get_doc("POS Profile", OD)
    _out("drawer_is_marked_lists_the_owner_alone_and_shares_the_branch", cint(d.get("paris_owner_drawer")) == 1 and [u.user for u in d.applicable_for_users] == [OWNER]
         and d.warehouse == WA, f"users={[u.user for u in d.applicable_for_users]} warehouse={d.warehouse}")
    ok, r = attempt(OWNER, lambda: OT.make_drawer(WA))
    _out("second_make_returns_the_same_drawer", ok and r.get("pos_profile") == OD and r.get("made") == 0, f"{r}")
    _out("drawer_made_is_logged", bool(frappe.get_all("PARIS Audit Log", filters={"event": "owner_drawer_made", "reference_name": OD}, limit=1)), "")

    def add_cashier():
        doc = frappe.get_doc("POS Profile", OD)
        doc.append("applicable_for_users", {"user": CA, "default": 0})
        doc.save()
    ok, r = attempt(OWNER, add_cashier)
    _out("a_cashier_cannot_be_added_to_the_owner_drawer", not ok and "OWNER_DRAWER" in str(r), str(r))

    def mark_cashier_profile():
        doc = frappe.get_doc("POS Profile", PA)
        doc.paris_owner_drawer = 1
        doc.save()
    ok, r = attempt(SM, mark_cashier_profile)
    _out("nobody_but_the_owner_sets_the_mark", not ok and "OWNER_ONLY" in str(r), str(r))

    # ---------------------------------------------------------------- two drawers, two shifts, two names
    ok, r = attempt(CA, lambda: P.open_shift(PA, 300))
    _out("cashier_opens_his_shift", ok, r if not ok else r.get("name"))
    ok, r = attempt(OWNER, lambda: P.open_shift(OD, 200))
    OS = r.get("name") if ok and isinstance(r, dict) else None
    _out("owner_opens_his_own_shift_in_his_drawer", ok and bool(OS), str(r) if not ok else OS)
    _out("owner_shift_is_in_his_name", bool(OS) and frappe.db.get_value("POS Opening Entry", OS, "user") == OWNER, "")
    _out("owner_shift_opened_is_logged", bool(OS) and bool(frappe.get_all("PARIS Audit Log", filters={"event": "owner_shift_opened", "reference_name": OS}, limit=1)), "")
    ok, r = attempt(CA, lambda: P.open_shift(OD, 50))
    _out("cashier_cannot_open_in_the_owner_drawer", not ok, str(r) if not ok else r.get("name"))
    ok, r = attempt(CA, lambda: P.submit_invoice(sale(OD)))
    _out("cashier_cannot_sell_in_the_owner_drawer", not ok, str(r) if not ok else r.get("invoice"))
    ok, r = attempt(OWNER, lambda: P.submit_invoice(sale(PA)))
    _out("owner_cannot_sell_in_the_cashier_shift", not ok and _code(str(r)) == "NO_OPEN_SHIFT", str(r) if not ok else r.get("invoice"))

    ok, r = attempt(OWNER, lambda: P.bootstrap(OD))
    req_owner = (r.get("profile") or {}).get("salesperson_required") if ok and isinstance(r, dict) else None
    ok2, r2 = attempt(CA, lambda: P.bootstrap(PA))
    req_cash = (r2.get("profile") or {}).get("salesperson_required") if ok2 and isinstance(r2, dict) else None
    _out("cashier_drawer_needs_a_salesperson_owner_drawer_does_not", req_cash == 1 and req_owner == 0, f"cashier={req_cash} owner={req_owner}")
    ok, r = attempt(CA, lambda: P.submit_invoice(sale(PA)))
    _out("cashier_sale_without_salesperson_refused", not ok and _code(str(r)) == "SALESPERSON_REQUIRED", str(r) if not ok else r.get("invoice"))
    ok, r = attempt(OWNER, lambda: P.submit_invoice(sale(OD)))
    inv = r.get("invoice") if ok and isinstance(r, dict) else None
    _out("owner_sells_in_his_drawer", ok and bool(inv), str(r) if not ok else inv)
    if inv:
        si = frappe.db.get_value("Sales Invoice", inv, ["owner", "pos_profile", "docstatus"], as_dict=True)
        _out("owner_sale_carries_his_name_and_drawer", si.owner == OWNER and si.pos_profile == OD and si.docstatus == 1, f"{si}")
    def sale_sp(profile):
        d = json.loads(sale(profile))
        d["sales_person"] = SP
        return json.dumps(d)
    ok, r = attempt(CA, lambda: P.submit_invoice(sale_sp(PA)))
    _out("cashier_still_sells_in_his_own_shift", ok, str(r) if not ok else r.get("invoice"))
    ok, r = attempt(SM, lambda: P.submit_invoice(sale(OD)))
    # Gemini review of group A part 1 (1 Jan 2027), claim 2: any refusal passed. The refusal must be the shift's own person check (the owner's
    # shift belongs to him), not some other stop; D-072: this test was written this month and only its pass condition is narrowed.
    _out("a_system_manager_who_is_not_the_owner_cannot_sell_in_his_drawer", not ok and _code(str(r)) == "NO_OPEN_SHIFT" and "belongs to" in str(r)
         and OWNER in str(r), str(r) if not ok else r.get("invoice"))
    # the second lock of the same path: the owner's NAME in an impersonated session (or a token) does not sell in his drawer (owner_himself)

    def sell_impersonated():
        old = frappe.session.data
        frappe.session.data = frappe._dict(old or {}, impersonated_by=f"impersonator.{TAG}@example.com")
        try:
            return P.submit_invoice(sale(OD))
        finally:
            frappe.session.data = old
    ok, r = attempt(OWNER, sell_impersonated)
    _out("an_impersonated_owner_cannot_sell_in_his_drawer", not ok and _code(str(r)) == "OWNER_ONLY", str(r) if not ok else r.get("invoice"))

    def disable_drawer():
        doc = frappe.get_doc("POS Profile", OD)
        doc.disabled = 1
        doc.save()
    ok, r = attempt(SM, disable_drawer)
    _out("nobody_else_changes_the_owner_drawer", not ok and "OWNER_ONLY" in str(r), str(r))
    ok, r = attempt(SM, lambda: frappe.delete_doc("POS Profile", OD))
    # D-072 (run 52551692542): the desk's delete permission check refuses him first (a PermissionError), before the drawer's own guard
    _out("nobody_else_deletes_the_owner_drawer", not ok and ("OWNER_ONLY" in str(r) or str(r).startswith("PermissionError")) and frappe.db.exists("POS Profile", OD),
         str(r))
    ok, r = attempt(OWNER, lambda: OT.make_drawer(WB))
    _out("owner_makes_a_drawer_in_a_second_branch", ok and r.get("made") == 1 and r.get("pos_profile") != OD, str(r))

    ok, r = attempt(OWNER, lambda: P.close_shift(OD, json.dumps({"Cash": 300})))
    closing = r.get("closing") if ok and isinstance(r, dict) else None
    _out("owner_closes_his_own_shift", ok and bool(closing), str(r) if not ok else closing)
    rows = frappe.get_all("PARIS Audit Log", filters={"event": "owner_shift_closed", "reference_name": closing}, fields=["details", "user"]) if closing else []
    _out("owner_shift_closed_is_logged_as_approved_by_himself", len(rows) == 1 and rows[0].user == OWNER and "owner himself" in (rows[0].details or ""), f"rows={len(rows)}")
    _out("cashier_shift_is_still_open_and_his", [s.user for s in shift_guard.open_shifts(pos_profile=PA)] == [CA], "")
    attempt(CA, lambda: P.close_shift(PA, json.dumps({"Cash": 400})))

try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_owner_sells_runtime", "exec"), {"__name__": "__paris_owner_sells__"})

print("INFO owner_sells end of script", flush=True)
