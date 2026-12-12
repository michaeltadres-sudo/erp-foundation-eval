"""F27 (D-085) online orders on a real site: piped into `bench --site frontend console` by paris-features.yml (fake data only, TEST users with random
passwords, TEST items, warehouses, couriers and ledger accounts; only CHECK / INFO lines are printed; an unexpected error prints a FAIL line).
Checks: registration (price list rate, never the client's), stock reservation (never beyond the branch's stock, released on cancel / refuse /
return, a delivered order's invoice takes the stock out once), the status flow and its locks, the customer's phone and address (never in a list,
a get, a report; read only through customer_contact by who may, logged), the customer's WhatsApp notice (queued Pending, minimal text), a POS or
Sales Invoice cannot sell reserved pieces, the courier settlement sheet (untrusted: formulas, wrong columns, oversize, duplicates, other courier,
unknown, not delivered, already settled; deterministic matching), posting only the matched rows after review (four eyes; one Journal Entry,
balanced, never cancelled on its own), the reports by channel / campaign and unpaid COD by courier, branch scope (lists, child lists, reports),
D-097 per-person rules, DocShare and Version guards, D-036 for a non-owner System Manager and Administrator's routes.
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import base64
import io
import secrets

import frappe
import frappe.client  # noqa: F401
from frappe.utils import flt

SYS = "paris_f27"
DT = "PARIS Online Order"
ST = "PARIS COD Settlement"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)
FIELDS = ("online_order_customer", "cod_receipt_account", "cod_fee_account", "owner_account")


def _out(name, ok, detail=""):
    print(f"CHECK {SYS} {name}={'PASS' if ok else 'FAIL'} {detail}".rstrip(), flush=True)


def _info(msg):
    print(f"INFO {SYS} {msg}", flush=True)


def _err(e):
    msg = str(e)
    if not msg.strip():
        import traceback
        log = [str(m.get("message") if isinstance(m, dict) else m) for m in (getattr(frappe.local, "message_log", None) or [])][-1:]
        where = [f"{f.name}:{f.lineno}" for f in traceback.extract_tb(e.__traceback__)[-4:]]
        msg = f"{' '.join(log)} at {' < '.join(reversed(where))}"
    return f"{type(e).__name__}: {msg[:300]}".replace("\n", " ")


def check(name, fn):
    try:
        r = fn()
        ok, detail = (r if isinstance(r, tuple) else (r, ""))
        _out(name, bool(ok), detail)
        return bool(ok)
    except Exception as e:  # noqa: BLE001
        _out(name, False, _err(e))
        return False


def refused(fn, code=None):
    try:
        fn()
    except frappe.PermissionError as e:
        return (code is None or code in str(e)), _err(e)
    except Exception as e:  # noqa: BLE001
        return False, "not a PermissionError: " + _err(e)
    return False, "not refused"


def raises(fn, code=None):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        return (code is None or code in str(e)), _err(e)
    return False, "not refused"


def as_user(user, fn):
    from paris_erp import branch as B
    frappe.set_user(user)
    B.clear_cache()
    try:
        return fn()
    finally:
        frappe.set_user("Administrator")
        B.clear_cache()


def make_user(key, roles):
    email = f"f27.{key}.{TAG}@example.com"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"F27 {key}", "send_welcome_email": 0,
                        "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_warehouse(key):
    w = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"F27 {key} {TAG}", "company": COMPANY})
    w.insert(ignore_permissions=True)
    return w.name


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST F27 {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST F27 online orders profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def make_item(key, group, price):
    code = f"TEST-F27-{key}-{TAG}"
    frappe.get_doc({"doctype": "Item", "item_code": code, "item_name": code, "item_group": group, "stock_uom": "Nos", "is_stock_item": 1,
                    "valuation_rate": 50}).insert(ignore_permissions=True)
    frappe.get_doc({"doctype": "Item Price", "item_code": code, "price_list": "TEST RETAIL", "price_list_rate": price}).insert(ignore_permissions=True)
    return code


def receive(wh, lines):
    se = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Receipt", "purpose": "Material Receipt", "company": COMPANY,
                         "to_warehouse": wh, "items": [{"item_code": i, "qty": q, "t_warehouse": wh, "basic_rate": 50} for i, q in lines]})
    se.insert(ignore_permissions=True)
    se.submit()
    return se.name


def actual(item, wh):
    return flt(frappe.db.get_value("Bin", {"item_code": item, "warehouse": wh}, "actual_qty"))


def make_account(name, parent, account_type=None):
    d = {"doctype": "Account", "account_name": f"TEST F27 {name} {TAG}", "parent_account": parent, "company": COMPANY, "is_group": 0}
    if account_type:
        d["account_type"] = account_type
    a = frappe.get_doc(d)
    a.insert(ignore_permissions=True)
    return a.name


def xlsx(rows):
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    for r in rows:
        ws.append(list(r))
    bio = io.BytesIO()
    wb.save(bio)
    return base64.b64encode(bio.getvalue()).decode()


def owner_rule(owner_user, user, action, decision, branch=None):
    def mk():
        r = frappe.get_doc({"doctype": "PARIS Permission Rule", "user": user, "action": action, "decision": decision, "branch": branch,
                            "reason": f"TEST F27 rule for run {TAG} ({action} {decision})"})
        r.insert(ignore_permissions=True)      # past the role permissions, so the owner-only guard itself is what refuses (as in F10)
        return r.name
    return as_user(owner_user, mk)


def run():
    from paris_erp import owner as OW
    frappe.set_user("Administrator")
    raw_had = {f: frappe.db.sql("select value from `tabSingles` where doctype='PARIS Settings' and field=%s", (f,)) for f in FIELDS}
    rules = []
    try:
        _run(rules)
    finally:
        frappe.db.rollback()
        for n in rules:
            try:
                as_user(OW.owner_account() or "Administrator", lambda n=n: frappe.delete_doc("PARIS Permission Rule", n))
            except Exception as e:  # noqa: BLE001
                _info(f"rule {n} not removed: {_err(e)}")
        for f in FIELDS:
            if raw_had[f]:
                frappe.db.set_single_value("PARIS Settings", f, raw_had[f][0][0], update_modified=False)
            else:
                frappe.db.sql("delete from `tabSingles` where doctype='PARIS Settings' and field=%s", (f,))
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()
        _info("settings restored")


def _run(rules):
    from paris_erp import online_orders as OO
    from paris_erp import owner as OW
    # ---------------------------------------------------------------- setup
    WA, WB = make_warehouse("A"), make_warehouse("B")
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    pos_cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST F27 POS {TAG}", "customer_type": "Individual", "customer_group": base.customer_group,
                               "territory": base.territory}).insert(ignore_permissions=True).name
    online_cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST F27 ONLINE {TAG}", "customer_type": "Company",
                                  "customer_group": base.customer_group, "territory": base.territory}).insert(ignore_permissions=True).name
    sg = frappe.get_all("Supplier Group", filters={"is_group": 0}, pluck="name", limit=1) or frappe.get_all("Supplier Group", pluck="name", limit=1)
    C1 = frappe.get_doc({"doctype": "Supplier", "supplier_name": f"TEST F27 COURIER ONE {TAG}", "supplier_group": sg[0]}).insert(ignore_permissions=True).name
    C2 = frappe.get_doc({"doctype": "Supplier", "supplier_name": f"TEST F27 COURIER TWO {TAG}", "supplier_group": sg[0]}).insert(ignore_permissions=True).name
    group = frappe.get_all("Item Group", filters={"is_group": 0}, pluck="name", limit=1)[0]
    I1, I2, I3 = make_item("I1", group, 250), make_item("I2", group, 100), make_item("I3", group, 300)
    receive(WA, [(I1, 3), (I3, 6)])
    bank_parent = frappe.get_all("Account", filters={"company": COMPANY, "is_group": 1, "account_type": "Bank"}, pluck="name", limit=1) \
        or frappe.get_all("Account", filters={"company": COMPANY, "is_group": 1, "root_type": "Asset"}, pluck="name", order_by="lft desc", limit=1)
    exp_parent = frappe.get_all("Account", filters={"company": COMPANY, "is_group": 1, "root_type": "Expense"}, pluck="name", order_by="lft desc", limit=1)
    RECEIPT = make_account("COD Receipts", bank_parent[0], "Bank")
    FEE = make_account("Courier Fees", exp_parent[0])
    # a branch manager also sells at the counter (PARIS Cashier), as in the other suites: ERPNext's sale validation needs its Account select
    U = {"mgr_a": make_user("mgra", ["PARIS Cashier", "PARIS Branch Manager"]), "mgr_b": make_user("mgrb", ["PARIS Cashier", "PARIS Branch Manager"]),
         "cashier": make_user("cash", ["PARIS Cashier"]), "acc": make_user("acc", ["Accounts Manager"]), "acc2": make_user("acc2", ["Accounts Manager"]),
         "accu": make_user("accu", ["Accounts User"]), "sysmgr": make_user("sys", ["System Manager"]), "owner_t": make_user("ownr", ["System Manager"]),
         "mgr_only": make_user("mgro", ["PARIS Branch Manager"])}
    make_profile("A", WA, [U["cashier"], U["mgr_a"], U["mgr_only"]], pos_cust)
    make_profile("B", WB, [U["mgr_b"]], pos_cust)
    frappe.db.set_single_value("PARIS Settings", "online_order_customer", online_cust, update_modified=False)     # the owner's setup, for this run
    frappe.db.set_single_value("PARIS Settings", "cod_receipt_account", RECEIPT, update_modified=False)
    frappe.db.set_single_value("PARIS Settings", "cod_fee_account", FEE, update_modified=False)
    frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
    frappe.db.commit()
    OWNER = OW.owner_account() or "Administrator"
    _info(f"branches A={WA} B={WB} owner={'designated' if OW.owner_account() else 'Administrator'}")
    PHONE, ADDRESS = "01012345678", f"TEST street {TAG} building 7"

    def reg(user, items, branch=None, **kw):
        args = {"channel": "Instagram", "campaign": "EID-" + TAG, "customer_name": "TEST Buyer " + TAG, "phone": PHONE, "governorate": "القاهرة",
                "address": ADDRESS, "branch": branch or WA, "items": items}
        args.update(kw)
        return as_user(user, lambda: OO.register(**args))

    def move(user, name, status, **kw):
        return as_user(user, lambda: OO.set_status(name, status, **kw))

    def get(name, f):
        return frappe.db.get_value(DT, name, f)

    # ---------------------------------------------------------------- registration and reservation
    r1 = reg(U["mgr_a"], [{"item_code": I1, "qty": 2, "rate": 1}])
    O1 = r1["name"]
    check("register_by_branch_manager_is_new", lambda: (get(O1, "status") == "New", str(r1)))
    check("price_from_price_list_not_the_client", lambda: (abs(flt(get(O1, "cod_amount")) - 500) < 0.01, str(get(O1, "cod_amount"))))
    check("reservation_counts", lambda: (flt(OO.reserved_qty(I1, WA)) == 2, str(OO.reserved_qty(I1, WA))))
    check("reservation_never_beyond_stock", lambda: raises(lambda: reg(U["mgr_a"], [{"item_code": I1, "qty": 2}]), "NO_STOCK"))
    check("reservation_refused_for_item_without_stock", lambda: raises(lambda: reg(U["mgr_a"], [{"item_code": I2, "qty": 1}]), "NO_STOCK"))
    check("reservation_refused_in_branch_without_stock", lambda: raises(lambda: reg(U["mgr_b"], [{"item_code": I1, "qty": 1}], branch=WB), "NO_STOCK"))
    check("refused_order_reserved_nothing", lambda: (flt(OO.reserved_qty(I1, WA)) == 2, str(OO.reserved_qty(I1, WA))))
    O2 = reg(U["mgr_a"], [{"item_code": I1, "qty": 1}])["name"]
    check("last_piece_reserved", lambda: (flt(OO.reserved_qty(I1, WA)) == 3, ""))
    check("manager_refused_other_branch", lambda: refused(lambda: reg(U["mgr_a"], [{"item_code": I3, "qty": 1}], branch=WB), "NOT_YOUR_BRANCH"))
    check("cashier_refused_by_default", lambda: refused(lambda: reg(U["cashier"], [{"item_code": I3, "qty": 1}]), "NOT_ALLOWED"))
    check("accountant_refused_register_by_default", lambda: refused(lambda: reg(U["acc"], [{"item_code": I3, "qty": 1}]), "NOT_ALLOWED"))
    check("bad_phone_refused", lambda: raises(lambda: reg(U["mgr_a"], [{"item_code": I3, "qty": 1}], phone="12345"), "BAD_PAYLOAD"))
    check("bad_governorate_refused", lambda: raises(lambda: reg(U["mgr_a"], [{"item_code": I3, "qty": 1}], governorate="Paris"), "BAD_PAYLOAD"))
    check("bad_channel_refused", lambda: raises(lambda: reg(U["mgr_a"], [{"item_code": I3, "qty": 1}], channel="Snapchat"), "BAD_PAYLOAD"))
    check("direct_insert_refused", lambda: refused(lambda: as_user(U["mgr_a"], lambda: frappe.client.insert(
        {"doctype": DT, "channel": "Instagram", "customer_name": "x", "phone": PHONE, "governorate": "القاهرة", "address": "x", "branch": WA,
         "status": "Delivered", "items": [{"item_code": I3, "qty": 1}]}))))
    check("direct_insert_refused_administrator", lambda: refused(lambda: frappe.get_doc(
        {"doctype": DT, "channel": "Instagram", "customer_name": "x", "phone": PHONE, "governorate": "القاهرة", "address": "x", "branch": WA,
         "items": [{"item_code": I3, "qty": 1}]}).insert(ignore_permissions=True), "OO_LOCKED"))

    # ---------------------------------------------------------------- the customer's phone and address
    def no_phone(rows):
        txt = str(rows)
        return PHONE not in txt and ADDRESS not in txt, txt[:200]
    check("phone_not_in_list_manager", lambda: as_user(U["mgr_a"], lambda: no_phone(frappe.get_list(DT, filters={"name": O1}, fields=["name", "phone", "address"]))))
    check("phone_not_in_list_accountant", lambda: as_user(U["acc"], lambda: no_phone(frappe.get_list(DT, filters={"name": O1}, fields=["*"]))))
    check("phone_not_in_get", lambda: as_user(U["mgr_a"], lambda: no_phone(frappe.client.get(DT, O1))))
    check("phone_not_in_get_administrator", lambda: no_phone(frappe.get_doc(DT, O1).as_dict()))
    check("phone_not_in_table_column", lambda: no_phone(frappe.db.sql("select * from `tabPARIS Online Order` where name=%s", (O1,), as_dict=True)))
    check("contact_for_branch_manager", lambda: as_user(U["mgr_a"], lambda: (OO.customer_contact(O1)["phone"] == PHONE, "")))
    check("contact_read_logged", lambda: bool(frappe.get_all("PARIS Audit Log", filters={"event": "online_contact_read", "reference_name": O1}, limit=1)))
    check("contact_refused_accountant_by_default", lambda: as_user(U["acc"], lambda: refused(lambda: OO.customer_contact(O1), "NOT_ALLOWED")))
    check("contact_refused_other_branch_manager", lambda: as_user(U["mgr_b"], lambda: refused(lambda: OO.customer_contact(O1))))
    check("contact_refused_cashier", lambda: as_user(U["cashier"], lambda: refused(lambda: OO.customer_contact(O1))))

    # ---------------------------------------------------------------- scope
    def sees(user, dt=DT, name=O1, **kw):
        return as_user(user, lambda: name in frappe.get_list(dt, pluck="name", limit_page_length=0, **kw))
    check("scope_manager_sees_own_branch", lambda: sees(U["mgr_a"]))
    check("scope_other_branch_manager_sees_nothing", lambda: not sees(U["mgr_b"]))
    check("scope_cashier_sees_nothing", lambda: not sees(U["cashier"]))
    check("scope_accountant_sees", lambda: sees(U["acc"]))
    check("scope_other_branch_get_refused", lambda: as_user(U["mgr_b"], lambda: refused(lambda: frappe.client.get(DT, O1))))
    check("scope_child_list_other_branch", lambda: as_user(U["mgr_b"], lambda: (not frappe.get_list("PARIS Online Order Item", filters={"parent": O1},
                                                                                                    fields=["name"], parent_doctype=DT), "")))
    check("scope_child_list_own_branch_positive", lambda: as_user(U["mgr_a"], lambda: bool(frappe.get_list("PARIS Online Order Item", filters={"parent": O1},
                                                                                                         fields=["name"], parent_doctype=DT))))

    # ---------------------------------------------------------------- status flow
    T1 = f"T1{TAG}".upper()
    check("skip_to_delivered_refused", lambda: raises(lambda: move(U["mgr_a"], O1, "Delivered"), "BAD_MOVE"))
    move(U["mgr_a"], O1, "Confirmed")
    check("edit_after_confirm_refused", lambda: refused(lambda: as_user(U["mgr_a"], lambda: frappe.client.set_value(DT, O1, "cod_amount", 1))))
    check("edit_branch_refused_administrator", lambda: refused(lambda: frappe.get_doc(DT, O1).update({"branch": WB}).save(ignore_permissions=True), "OO_LOCKED"))
    check("status_write_refused_administrator", lambda: refused(lambda: frappe.get_doc(DT, O1).update({"status": "Delivered"}).save(ignore_permissions=True), "OO_LOCKED"))
    check("item_qty_edit_refused", lambda: refused(lambda: _edit_qty(O1), "OO_LOCKED"))
    move(U["mgr_a"], O1, "Packed")
    check("ship_without_tracking_refused", lambda: raises(lambda: move(U["mgr_a"], O1, "Shipped", courier=C1), "BAD_PAYLOAD"))
    check("ship_with_formula_tracking_refused", lambda: raises(lambda: move(U["mgr_a"], O1, "Shipped", courier=C1, tracking_no="=1+1"), "BAD_PAYLOAD"))
    wa0 = frappe.db.count("PARIS WhatsApp Message")
    move(U["mgr_a"], O1, "Shipped", courier=C1, tracking_no=T1, notify_customer=1)
    msgs = frappe.get_all("PARIS WhatsApp Message", filters={"phone": PHONE, "message": ["like", f"%{T1}%"]}, fields=["status", "message"])
    check("customer_notice_queued_pending", lambda: (len(msgs) == 1 and msgs[0].status == "Pending", str(msgs)[:200]))
    check("customer_notice_has_no_address", lambda: (bool(msgs) and ADDRESS not in msgs[0].message and "TEST Buyer" not in msgs[0].message, ""))
    check("still_reserved_while_shipped", lambda: (flt(OO.reserved_qty(I1, WA)) == 3 and actual(I1, WA) == 3, f"{OO.reserved_qty(I1, WA)} {actual(I1, WA)}"))
    check("deliver_refused_cashier", lambda: refused(lambda: move(U["cashier"], O1, "Delivered")))
    check("deliver_refused_other_branch", lambda: refused(lambda: move(U["mgr_b"], O1, "Delivered")))
    r = move(U["mgr_a"], O1, "Delivered")
    SI1 = get(O1, "sales_invoice")
    check("delivered_invoice_submitted", lambda: (bool(SI1) and frappe.db.get_value("Sales Invoice", SI1, "docstatus") == 1, str(r)))
    check("delivered_invoice_total_and_customer", lambda: (abs(flt(frappe.db.get_value("Sales Invoice", SI1, "grand_total")) - 500) < 0.01
                                                           and frappe.db.get_value("Sales Invoice", SI1, "customer") == online_cust, ""))
    check("delivered_stock_out_once", lambda: (actual(I1, WA) == 1, str(actual(I1, WA))))
    check("delivered_no_longer_reserved", lambda: (flt(OO.reserved_qty(I1, WA)) == 1, str(OO.reserved_qty(I1, WA))))
    check("delivered_cod_unpaid", lambda: get(O1, "cod_status") == "Unpaid")
    check("deliver_twice_refused", lambda: raises(lambda: move(U["mgr_a"], O1, "Delivered"), "BAD_MOVE"))
    check("order_invoice_cancel_refused", lambda: refused(lambda: frappe.get_doc("Sales Invoice", SI1).cancel(), "OO_LEDGER"))
    check("order_delete_refused", lambda: refused(lambda: frappe.delete_doc(DT, O1, ignore_permissions=True), "OO_LOCKED"))
    check("order_rename_refused", lambda: refused(lambda: frappe.rename_doc(DT, O1, O1 + "X", force=True), "OO_LOCKED"))

    # ---------------------------------------------------------------- a counter sale cannot take a reserved piece
    def draft_sale():
        si = frappe.get_doc({"doctype": "Sales Invoice", "customer": pos_cust, "company": COMPANY, "update_stock": 1, "set_warehouse": WA,
                             "selling_price_list": "TEST RETAIL", "items": [{"item_code": I1, "qty": 1, "rate": 250, "warehouse": WA}]})
        si.insert(ignore_permissions=True)
        return si
    check("sale_of_reserved_piece_refused", lambda: raises(draft_sale, "RESERVED"))
    check("cancel_needs_reason", lambda: raises(lambda: move(U["mgr_a"], O2, "Cancelled", reason="no"), "REASON_REQUIRED"))
    move(U["mgr_a"], O2, "Cancelled", reason="TEST customer cancelled the order by phone")
    check("cancel_releases_reservation", lambda: (flt(OO.reserved_qty(I1, WA)) == 0, str(OO.reserved_qty(I1, WA))))
    check("cancel_moves_no_stock", lambda: (actual(I1, WA) == 1, str(actual(I1, WA))))

    def sale_ok():
        si = draft_sale()
        frappe.delete_doc("Sales Invoice", si.name, ignore_permissions=True, force=True)
        return True
    check("sale_after_release_positive_control", sale_ok)

    # ---------------------------------------------------------------- refused and returned shipments
    def to_shipped(items, courier, tracking):
        n = reg(U["mgr_a"], items)["name"]
        for s in ("Confirmed", "Packed"):
            move(U["mgr_a"], n, s)
        move(U["mgr_a"], n, "Shipped", courier=courier, tracking_no=tracking, notify_customer=0)
        return n
    T3, T4, T5, T6 = (f"T{i}{TAG}".upper() for i in (3, 4, 5, 6))
    O3 = to_shipped([{"item_code": I3, "qty": 1}], C1, T3)
    O4 = to_shipped([{"item_code": I3, "qty": 1}], C1, T4)
    check("refuse_and_return_need_reason", lambda: raises(lambda: move(U["mgr_a"], O3, "Refused"), "REASON_REQUIRED"))
    move(U["mgr_a"], O3, "Refused", reason="TEST customer refused at the door")
    move(U["mgr_a"], O4, "Returned", reason="TEST courier returned the parcel")
    check("refused_and_returned_release", lambda: (flt(OO.reserved_qty(I3, WA)) == 0 and actual(I3, WA) == 6, f"{OO.reserved_qty(I3, WA)} {actual(I3, WA)}"))
    check("refused_order_has_no_invoice", lambda: not get(O3, "sales_invoice") and not get(O4, "sales_invoice"))
    O5 = to_shipped([{"item_code": I3, "qty": 2}], C1, T5)
    O6 = to_shipped([{"item_code": I3, "qty": 1}], C2, T6)
    check("accountant_refused_deliver_by_default", lambda: refused(lambda: move(U["acc"], O5, "Delivered"), "NOT_ALLOWED"))
    move(U["mgr_a"], O5, "Delivered")
    move(U["mgr_a"], O6, "Delivered")
    check("manager_delivers_by_default", lambda: get(O5, "status") == "Delivered")
    check("stock_after_two_deliveries", lambda: (actual(I3, WA) == 3 and flt(OO.reserved_qty(I3, WA)) == 0, f"{actual(I3, WA)}"))
    # failing case of the selling-permission check: a manager without PARIS Cashier cannot make the sale, and nothing is written
    O7 = to_shipped([{"item_code": I3, "qty": 1}], C1, f"T7{TAG}".upper())
    check("deliver_refused_without_selling_permissions", lambda: refused(lambda: move(U["mgr_only"], O7, "Delivered"), "OO_SETUP"))
    check("deliver_refused_left_order_shipped", lambda: (get(O7, "status") == "Shipped" and not get(O7, "sales_invoice"), get(O7, "status")))
    move(U["mgr_a"], O7, "Returned", reason="TEST parcel back after the refused delivery")

    # ---------------------------------------------------------------- reports
    def unpaid(user):
        return {r["courier"]: r for r in as_user(user, lambda: OO.unpaid_cod())["rows"]}
    check("unpaid_cod_by_courier", lambda: (abs(flt(unpaid(U["acc"]).get(C1, {}).get("amount")) - 1100) < 0.01
                                            and abs(flt(unpaid(U["acc"]).get(C2, {}).get("amount")) - 300) < 0.01, str(unpaid(U["acc"]))[:300]))
    check("unpaid_cod_manager_own_branch_positive", lambda: C1 in unpaid(U["mgr_a"]))
    check("unpaid_cod_other_branch_manager_sees_none", lambda: (C1 not in unpaid(U["mgr_b"]), str(unpaid(U["mgr_b"]))[:200]))
    check("unpaid_cod_cashier_refused", lambda: as_user(U["cashier"], lambda: refused(lambda: OO.unpaid_cod())))

    def chan(user):
        return {(r["channel"], r["campaign"]): r for r in as_user(user, lambda: OO.channel_report())["rows"]}
    check("channel_report_counts", lambda: (lambda r: (r["orders"] >= 6 and r["returned"] >= 1 and r["refused"] >= 1 and r["return_rate"] > 0, str(r)))(
        chan(U["acc"])[("Instagram", "EID-" + TAG)]))
    check("channel_report_other_branch_manager_sees_none", lambda: ("Instagram", "EID-" + TAG) not in chan(U["mgr_b"]))
    check("channel_report_cashier_refused", lambda: as_user(U["cashier"], lambda: refused(lambda: OO.channel_report())))

    # ---------------------------------------------------------------- the courier's settlement sheet
    head = ["Tracking No", "Amount", "Fee", "Courier"]
    rows = [head, [T1, 500, 30, ""], [T5, 550, 20, ""], ["TX9" + TAG, 100, 0, ""], ["tx9" + TAG, 100, 0, ""], ["ZZUNKNOWN" + TAG, 100, 0, ""],
            ['=HYPERLINK("http://example.com")', 100, 0, ""], [T6, 300, 0, ""], ["T7X" + TAG, 100, 0, "Other Express"], [T3, 300, 0, ""]]
    up = lambda user, content, courier=C1: as_user(user, lambda: OO.upload_settlement(courier, f"f27-{TAG}.xlsx", content))  # noqa: E731
    sheet = xlsx(rows)
    check("upload_refused_branch_manager", lambda: refused(lambda: up(U["mgr_a"], sheet), "NOT_ALLOWED"))
    check("upload_refused_cashier", lambda: refused(lambda: up(U["cashier"], sheet)))
    check("upload_wrong_columns_refused", lambda: raises(lambda: up(U["acc"], xlsx([["Name", "Phone", "Total"], ["x", "y", 1]])), "BAD_SHEET"))
    check("upload_not_a_spreadsheet_refused", lambda: raises(lambda: up(U["acc"], base64.b64encode(b"hello world").decode()), "BAD_SHEET"))
    check("upload_oversize_refused", lambda: raises(lambda: up(U["acc"], base64.b64encode(secrets.token_bytes(OO.MAX_BYTES + 10)).decode()), "TOO_BIG"))
    res = up(U["acc"], sheet)
    S1 = res["name"]
    lines = {ln.row_no: ln for ln in frappe.get_all("PARIS COD Settlement Line", filters={"parent": S1},
                                                    fields=["row_no", "tracking_no", "result", "online_order", "difference"])}
    exp = {2: "Matched", 3: "Amount Mismatch", 4: "Duplicate", 5: "Duplicate", 6: "Unknown", 7: "Bad Row", 8: "Other Courier", 9: "Other Courier",
           10: "Not Delivered"}
    for rn, want in exp.items():
        check(f"sheet_row_{rn}_{want.lower().replace(' ', '_')}", lambda rn=rn, want=want: (lines.get(rn) is not None and lines[rn].result == want,
                                                                                              str(lines.get(rn))))
    check("sheet_mismatch_difference", lambda: (abs(flt(lines[3].difference) + 50) < 0.01, str(lines[3].difference)))
    check("sheet_formula_kept_as_text", lambda: (str(lines[7].tracking_no).startswith("'="), str(lines[7].tracking_no)))
    check("sheet_matched_totals", lambda: (abs(flt(frappe.db.get_value(ST, S1, "matched_amount")) - 500) < 0.01
                                           and abs(flt(frappe.db.get_value(ST, S1, "matched_net")) - 470) < 0.01, str(res)[:200]))
    check("upload_touches_no_ledger", lambda: (not frappe.db.get_value(ST, S1, "journal_entry") and get(O1, "cod_status") == "Unpaid", ""))
    check("same_file_twice_refused", lambda: raises(lambda: up(U["acc2"], sheet), "DUPLICATE"))
    check("settlement_hidden_from_branch_manager", lambda: not sees(U["mgr_a"], ST, S1))
    check("settlement_lines_hidden_from_branch_manager", lambda: as_user(U["mgr_a"], lambda: (not frappe.get_list(
        "PARIS COD Settlement Line", filters={"parent": S1}, fields=["name"], parent_doctype=ST), "")))
    check("settlement_visible_to_accountant", lambda: sees(U["acc2"], ST, S1))
    check("post_four_eyes", lambda: refused(lambda: as_user(U["acc"], lambda: OO.post_settlement(S1)), "FOUR_EYES"))
    check("post_refused_accounts_user_by_default", lambda: refused(lambda: as_user(U["accu"], lambda: OO.post_settlement(S1)), "NOT_ALLOWED"))
    bal0 = _bal(online_cust)
    p = as_user(U["acc2"], lambda: OO.post_settlement(S1))
    JE = frappe.db.get_value(ST, S1, "journal_entry")
    check("post_makes_one_balanced_journal", lambda: (bool(JE) and frappe.db.get_value("Journal Entry", JE, "docstatus") == 1
                                                      and abs(flt(frappe.db.get_value("Journal Entry", JE, "total_debit")) - 500) < 0.01, str(p)[:200]))
    check("post_fee_to_fee_account", lambda: abs(flt(frappe.db.get_value("Journal Entry Account", {"parent": JE, "account": FEE}, "debit_in_account_currency")) - 30) < 0.01)
    check("post_net_to_receipt_account", lambda: abs(flt(frappe.db.get_value("Journal Entry Account", {"parent": JE, "account": RECEIPT}, "debit_in_account_currency")) - 470) < 0.01)
    check("post_customer_balance_down", lambda: (abs((bal0 - _bal(online_cust)) - 500) < 0.01, f"{bal0} -> {_bal(online_cust)}"))
    check("post_matched_order_collected", lambda: get(O1, "cod_status") == "Collected" and get(O1, "settlement") == S1)
    check("post_mismatch_stays_unpaid", lambda: get(O5, "cod_status") == "Unpaid" and not get(O5, "settlement"))
    check("unpaid_after_post", lambda: (abs(flt(unpaid(U["acc"]).get(C1, {}).get("amount")) - 600) < 0.01, str(unpaid(U["acc"]).get(C1))))
    check("post_twice_refused", lambda: raises(lambda: as_user(U["acc2"], lambda: OO.post_settlement(S1)), "BAD_MOVE"))
    check("settlement_journal_cancel_refused", lambda: refused(lambda: frappe.get_doc("Journal Entry", JE).cancel(), "OO_LEDGER"))
    S2 = up(U["acc2"], xlsx([head, [T1, 500, 0, ""]]))["name"]
    check("second_sheet_already_settled", lambda: frappe.db.get_value("PARIS COD Settlement Line", {"parent": S2}, "result") == "Already Settled")
    check("nothing_to_post_refused", lambda: raises(lambda: as_user(U["acc"], lambda: OO.post_settlement(S2)), "NOTHING_TO_POST"))
    check("settlement_line_edit_refused", lambda: refused(lambda: _edit_line(S1), "OO_LOCKED"))
    check("settlement_delete_refused", lambda: refused(lambda: frappe.delete_doc(ST, S1, ignore_permissions=True), "OO_LOCKED"))

    # ---------------------------------------------------------------- shares and history
    check("share_refused", lambda: refused(lambda: frappe.share.add(DT, O1, U["mgr_b"], read=1, flags={"ignore_share_permission": True}), "OO_NO_SHARE"))
    check("share_settlement_refused", lambda: refused(lambda: frappe.share.add(ST, S1, U["mgr_b"], read=1, flags={"ignore_share_permission": True}), "OO_NO_SHARE"))
    check("no_version_rows", lambda: (frappe.db.count("Version", {"ref_doctype": ["in", [DT, ST]], "docname": ["in", [O1, S1]]}) == 0, ""))

    # ---------------------------------------------------------------- owner settings
    def set_setting(user, f, v):
        def go():
            s = frappe.get_single("PARIS Settings")
            s.set(f, v)
            s.limit_change_reason = f"TEST F27 run {TAG} setting change attempt {secrets.token_hex(2)}"
            s.save(ignore_permissions=True)
        return as_user(user, go)
    check("setting_refused_system_manager", lambda: refused(lambda: set_setting(U["sysmgr"], "online_order_customer", pos_cust), "OWNER_ONLY"))
    check("setting_refused_accountant", lambda: refused(lambda: set_setting(U["acc"], "online_order_customer", pos_cust), "OWNER_ONLY"))
    check("setting_receipt_account_type_checked", lambda: raises(lambda: set_setting(OWNER, "cod_receipt_account", FEE), "BAD_PAYLOAD"))

    # ---------------------------------------------------------------- D-097: per-person rules
    check("rule_only_by_owner", lambda: refused(lambda: owner_rule(U["acc"], U["cashier"], "OO-REGISTER", "Grant"), "OWNER_ONLY"))
    check("rule_only_by_owner_system_manager", lambda: refused(lambda: owner_rule(U["sysmgr"], U["cashier"], "OO-REGISTER", "Grant"), "OWNER_ONLY"))
    rules.append(owner_rule(OWNER, U["cashier"], "OO-REGISTER", "Grant"))
    rules.append(owner_rule(OWNER, U["cashier"], "OO-VIEW", "Grant"))
    check("rule_grant_cashier_registers_own_branch", lambda: as_user(U["cashier"], lambda: (bool(OO.register(
        channel="TikTok", customer_name="TEST R " + TAG, phone="01112345678", governorate="الجيزة", address="TEST rule address", branch=WA,
        items=[{"item_code": I3, "qty": 1}])["name"]), "")))
    check("rule_grant_never_opens_other_branch", lambda: refused(lambda: reg(U["cashier"], [{"item_code": I3, "qty": 1}], branch=WB), "NOT_YOUR_BRANCH"))
    rules.append(owner_rule(OWNER, U["mgr_a"], "OO-CONTACT", "Block"))
    check("rule_block_contact", lambda: as_user(U["mgr_a"], lambda: refused(lambda: OO.customer_contact(O1), "NOT_ALLOWED")))
    rules.append(owner_rule(OWNER, U["acc"], "OO-CONTACT", "Ask"))
    check("rule_ask_contact", lambda: as_user(U["acc"], lambda: refused(lambda: OO.customer_contact(O1), "ASK_OWNER")))
    frappe.db.commit()

    # ---------------------------------------------------------------- D-036: a non-owner System Manager, Administrator's routes
    had_owner = OW.owner_account()
    try:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        check("d036_owner_designated_for_this_block", lambda: bool(OW.owner_account()))
        check("d036_system_manager_sees_no_order", lambda: not sees(U["sysmgr"]))
        check("d036_system_manager_refused_reports", lambda: as_user(U["sysmgr"], lambda: refused(lambda: OO.channel_report(), "COMPANY_FIGURES")))
        check("d036_system_manager_refused_unpaid", lambda: as_user(U["sysmgr"], lambda: refused(lambda: OO.unpaid_cod(), "COMPANY_FIGURES")))
        check("d036_administrator_route_refused", lambda: refused(lambda: OO.refuse_request("Administrator", "/api/resource/" + DT, {}), "COMPANY_FIGURES"))
        check("d036_administrator_method_route_refused", lambda: refused(lambda: OO.refuse_request(
            "Administrator", "/api/method/frappe.client.get_list", {"doctype": ST}), "COMPANY_FIGURES"))
        check("d036_version_route_refused", lambda: refused(lambda: OO.refuse_request(
            U["sysmgr"], "/api/method/frappe.client.get_list", {"doctype": "Version", "filters": '{"ref_doctype": "PARIS Online Order"}'})))
        check("d036_owner_route_positive_control", lambda: OO.refuse_request(OW.owner_account(), "/api/resource/" + DT, {}) is None)
        check("d036_owner_reads_reports_positive_control", lambda: as_user(OW.owner_account(), lambda: isinstance(OO.channel_report()["rows"], list)))
    finally:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", None, update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()


def _bal(customer):
    from erpnext.accounts.utils import get_balance_on
    return flt(get_balance_on(party_type="Customer", party=customer, company=COMPANY))


def _edit_qty(name):
    d = frappe.get_doc(DT, name)
    d.items[0].qty = 1
    d.save(ignore_permissions=True)


def _edit_line(name):
    d = frappe.get_doc(ST, name)
    d.lines[1].result = "Matched"
    d.save(ignore_permissions=True)


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_f27_runtime", "exec"), {"__name__": "__paris_f27__"})

print("INFO paris_f27 end of script", flush=True)
