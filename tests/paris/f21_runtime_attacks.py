"""F21 (D-084) customer deposits and reservations on a real site: piped into `bench --site frontend console` by paris-features.yml (fake data only,
TEST users with random passwords, TEST items, warehouses, POS profiles, shifts and ledger accounts; only CHECK / INFO lines are printed; an
unexpected error prints a FAIL line).
Checks: taking a deposit at the counter (price list rate, never the client's; a native customer advance Payment Entry into the shift's cash; the
shift's expected cash), the reservation (never beyond the branch's free stock, released on cancel, a picked-up deposit's invoice takes the stock out
once), a counter sale cannot take reserved pieces, pickup (one Sales Invoice, the deposit applied once through ERPNext's advance allocation, the rest
paid into the shift; twice refused; another branch refused; the deposit's Payment Entry on another customer's or a desk invoice refused), the
ledger entries never cancelled on their own, cancel (own branch or the owner only; a reason; the owner's refund rule; never above the deposit, the
owner included; another amount needs DEP-REFUND-OVERRIDE; every cancel logged), the overdue alerts and the customer's reminder (queued Pending,
minimal text, once), the customer's phone (never in a list, a get, a table column or the Customer; read through contact() by who may, logged),
branch scope (lists, child lists), the owner-only settings, D-097 per-person rules, DocShare and Version guards, D-036.
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import json
import secrets

import frappe
import frappe.client  # noqa: F401
from frappe.utils import add_days, flt, nowdate

SYS = "paris_f21"
DT = "PARIS Deposit"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)
FIELDS = ("deposit_refund_rule", "deposit_keep_percent", "deposit_forfeit_account", "owner_account")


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
    email = f"f21.{key}.{TAG}@example.com"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"F21 {key}", "send_welcome_email": 0,
                        "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_warehouse(key):
    w = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"F21 {key} {TAG}", "company": COMPANY})
    w.insert(ignore_permissions=True)
    return w.name


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST F21 {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST F21 deposits profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def open_shift(user, profile):
    op = frappe.get_doc({"doctype": "POS Opening Entry", "period_start_date": frappe.utils.now(), "posting_date": nowdate(), "company": COMPANY,
                         "pos_profile": profile, "user": user, "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 500}]})
    op.insert(ignore_permissions=True)
    op.submit()
    return op.name


def make_item(key, group, price):
    code = f"TEST-F21-{key}-{TAG}"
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
    d = {"doctype": "Account", "account_name": f"TEST F21 {name} {TAG}", "parent_account": parent, "company": COMPANY, "is_group": 0}
    if account_type:
        d["account_type"] = account_type
    a = frappe.get_doc(d)
    a.insert(ignore_permissions=True)
    return a.name


def owner_rule(owner_user, user, action, decision, branch=None):
    def mk():
        r = frappe.get_doc({"doctype": "PARIS Permission Rule", "user": user, "action": action, "decision": decision, "branch": branch,
                            "reason": f"TEST F21 rule for run {TAG} ({action} {decision})"})
        r.insert(ignore_permissions=True)
        return r.name
    return as_user(owner_user, mk)


def balance(customer):
    from erpnext.accounts.utils import get_balance_on
    return flt(get_balance_on(party_type="Customer", party=customer, company=COMPANY))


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
    from paris_erp import deposits as DP
    from paris_erp import drawer
    from paris_erp import owner as OW
    from paris_erp import reservations as RV
    # ---------------------------------------------------------------- setup
    WA, WB = make_warehouse("A"), make_warehouse("B")
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    walkin = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST F21 WALKIN {TAG}", "customer_type": "Individual",
                             "customer_group": base.customer_group, "territory": base.territory}).insert(ignore_permissions=True).name
    other_cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST F21 OTHER {TAG}", "customer_type": "Individual",
                                 "customer_group": base.customer_group, "territory": base.territory}).insert(ignore_permissions=True).name
    group = frappe.get_all("Item Group", filters={"is_group": 0}, pluck="name", limit=1)[0]
    I1, I2, I3 = make_item("I1", group, 250), make_item("I2", group, 100), make_item("I3", group, 300)
    receive(WA, [(I1, 3), (I3, 6)])
    inc_parent = frappe.get_all("Account", filters={"company": COMPANY, "is_group": 1, "root_type": "Income"}, pluck="name", order_by="lft desc", limit=1)
    FORFEIT = make_account("Kept Deposits", inc_parent[0])
    U = {"cash_a": make_user("casha", ["PARIS Cashier"]), "mgr_a": make_user("mgra", ["PARIS Cashier", "PARIS Branch Manager"]),
         "mgr_b": make_user("mgrb", ["PARIS Cashier", "PARIS Branch Manager"]), "cash_b": make_user("cashb", ["PARIS Cashier"]),
         "acc": make_user("acc", ["Accounts Manager"]), "sysmgr": make_user("sys", ["System Manager"]), "owner_t": make_user("ownr", ["System Manager"])}
    PA = make_profile("A", WA, [U["cash_a"], U["mgr_a"]], walkin)
    PB = make_profile("B", WB, [U["mgr_b"], U["cash_b"]], walkin)
    SA = open_shift(U["cash_a"], PA)
    open_shift(U["mgr_b"], PB)
    frappe.db.set_single_value("PARIS Settings", "deposit_refund_rule", "Full refund", update_modified=False)
    frappe.db.set_single_value("PARIS Settings", "deposit_keep_percent", 0, update_modified=False)
    frappe.db.sql("delete from `tabSingles` where doctype='PARIS Settings' and field='deposit_forfeit_account'")
    frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
    frappe.db.commit()
    OWNER = OW.owner_account() or "Administrator"
    TODAY = nowdate()
    _info(f"branches A={WA} B={WB} owner={'designated' if OW.owner_account() else 'Administrator'}")
    PHONE = "010" + str(secrets.randbelow(10 ** 8)).zfill(8)
    cash0 = flt(drawer.drawer_extras(SA).get("Cash"))

    def take(user, items, profile=None, **kw):
        args = {"pos_profile": profile or PA, "customer_name": "TEST Mona " + TAG, "phone": PHONE, "items": json.dumps(items),
                "deposit_amount": 100, "pickup_date": str(add_days(TODAY, 10))}
        args.update(kw)
        return as_user(user, lambda: DP.take(**args))

    def get(name, f):
        return frappe.db.get_value(DT, name, f)

    # ---------------------------------------------------------------- taking a deposit and reserving
    r1 = take(U["cash_a"], [{"item_code": I1, "qty": 2, "rate": 1}], deposit_amount=200)
    D1, CUST = r1["name"], r1["customer"]
    PE1 = get(D1, "payment_entry")
    check("take_by_cashier_is_open", lambda: (get(D1, "status") == "Open", str(r1)))
    check("total_from_price_list_not_the_client", lambda: (abs(flt(get(D1, "total_amount")) - 500) < 0.01, str(get(D1, "total_amount"))))
    check("deposit_is_a_native_customer_advance", lambda: (lambda pe: (pe.docstatus == 1 and pe.payment_type == "Receive" and pe.party_type == "Customer"
                                                                       and pe.party == CUST and abs(flt(pe.unallocated_amount) - 200) < 0.01, str(pe)))(
        frappe.db.get_value("Payment Entry", PE1, ["docstatus", "payment_type", "party_type", "party", "unallocated_amount"], as_dict=True)))
    check("deposit_in_the_shift_cash", lambda: (abs(flt(drawer.drawer_extras(SA).get("Cash")) - cash0 - 200) < 0.01, str(drawer.drawer_extras(SA))))
    check("customer_owes_minus_deposit", lambda: (abs(balance(CUST) + 200) < 0.01, str(balance(CUST))))
    check("reservation_counts", lambda: (flt(RV.reserved_qty(I1, WA)) == 2, str(RV.reserved_qty(I1, WA))))
    check("reservation_never_beyond_stock", lambda: raises(lambda: take(U["cash_a"], [{"item_code": I1, "qty": 2}]), "NO_STOCK"))
    check("reservation_refused_item_without_stock", lambda: raises(lambda: take(U["cash_a"], [{"item_code": I2, "qty": 1}]), "NO_STOCK"))
    check("refused_take_reserved_nothing", lambda: (flt(RV.reserved_qty(I1, WA)) == 2, str(RV.reserved_qty(I1, WA))))
    D2 = take(U["cash_a"], [{"item_code": I1, "qty": 1}], customer_name="TEST Hoda " + TAG, phone="011" + str(secrets.randbelow(10 ** 8)).zfill(8))["name"]
    check("last_piece_reserved", lambda: (flt(RV.reserved_qty(I1, WA)) == 3, str(RV.reserved_qty(I1, WA))))
    check("deposit_above_total_refused", lambda: raises(lambda: take(U["cash_a"], [{"item_code": I3, "qty": 1}], deposit_amount=301), "DEP_AMOUNT"))
    check("deposit_zero_refused", lambda: raises(lambda: take(U["cash_a"], [{"item_code": I3, "qty": 1}], deposit_amount=0), "BAD_PAYLOAD"))
    check("pickup_date_past_refused", lambda: raises(lambda: take(U["cash_a"], [{"item_code": I3, "qty": 1}], pickup_date=str(add_days(TODAY, -1))), "BAD_PAYLOAD"))
    check("pickup_date_too_far_refused", lambda: raises(lambda: take(U["cash_a"], [{"item_code": I3, "qty": 1}], pickup_date=str(add_days(TODAY, 91))), "BAD_PAYLOAD"))
    check("bad_phone_refused", lambda: raises(lambda: take(U["cash_a"], [{"item_code": I3, "qty": 1}], phone="12345"), "BAD_PAYLOAD"))
    check("template_or_unknown_item_refused", lambda: raises(lambda: take(U["cash_a"], [{"item_code": "NOPE-" + TAG, "qty": 1}]), "BAD_PAYLOAD"))
    check("take_at_other_branch_profile_refused", lambda: raises(lambda: take(U["cash_a"], [{"item_code": I3, "qty": 1}], profile=PB), "PERMISSION"))
    check("take_without_own_shift_refused", lambda: raises(lambda: take(U["mgr_a"], [{"item_code": I3, "qty": 1}]), "NO_OPEN_SHIFT"))
    check("take_refused_accountant", lambda: raises(lambda: take(U["acc"], [{"item_code": I3, "qty": 1}])))
    check("direct_insert_refused", lambda: refused(lambda: as_user(U["mgr_a"], lambda: frappe.client.insert(
        {"doctype": DT, "customer_name": "x", "branch": WA, "status": "Picked Up", "deposit_amount": 1, "items": [{"item_code": I3, "qty": 1}]}))))
    check("direct_insert_refused_administrator", lambda: refused(lambda: frappe.get_doc(
        {"doctype": DT, "customer_name": "x", "branch": WA, "deposit_amount": 1, "items": [{"item_code": I3, "qty": 1}]}).insert(ignore_permissions=True), "DEP_LOCKED"))
    r3 = take(U["cash_a"], [{"item_code": I3, "qty": 1}], deposit_amount=120, customer_name="TEST Sara " + TAG, phone="012" + str(secrets.randbelow(10 ** 8)).zfill(8))
    D3, CUST3 = r3["name"], r3["customer"]
    check("three_deposits_in_the_shift_cash", lambda: (abs(flt(drawer.drawer_extras(SA).get("Cash")) - cash0 - 420) < 0.01, str(drawer.drawer_extras(SA))))

    # ---------------------------------------------------------------- a counter sale cannot take a reserved piece
    def sale(item):
        return frappe.get_doc({"doctype": "Sales Invoice", "customer": walkin, "company": COMPANY, "update_stock": 1, "set_warehouse": WA,
                               "selling_price_list": "TEST RETAIL", "items": [{"item_code": item, "qty": 1, "rate": 250, "warehouse": WA}]})
    check("sale_of_reserved_piece_refused", lambda: raises(lambda: sale(I1).insert(ignore_permissions=True), "RESERVED"))
    check("sale_guard_lets_free_piece_pass_positive", lambda: (DP.guard_sale(sale(I3)) is None, ""))
    check("sale_guard_refuses_reserved_in_memory", lambda: raises(lambda: DP.guard_sale(sale(I1)), "RESERVED"))

    # ---------------------------------------------------------------- the customer's phone
    def no_phone(rows):
        txt = str(rows)
        return PHONE not in txt, txt[:200]
    check("phone_not_in_list_manager", lambda: as_user(U["mgr_a"], lambda: no_phone(frappe.get_list(DT, filters={"name": D1}, fields=["name", "phone"]))))
    check("phone_not_in_list_accountant", lambda: as_user(U["acc"], lambda: no_phone(frappe.get_list(DT, filters={"name": D1}, fields=["*"]))))
    check("phone_not_in_get", lambda: as_user(U["mgr_a"], lambda: no_phone(frappe.client.get(DT, D1))))
    check("phone_not_in_get_administrator", lambda: no_phone(frappe.get_doc(DT, D1).as_dict()))
    check("phone_not_in_table_column", lambda: no_phone(frappe.db.sql("select * from `tabPARIS Deposit` where name=%s", (D1,), as_dict=True)))
    check("phone_not_copied_to_the_customer", lambda: no_phone(frappe.db.sql("select * from `tabCustomer` where name=%s", (CUST,), as_dict=True)))
    check("contact_for_branch_manager", lambda: as_user(U["mgr_a"], lambda: (DP.contact(D1)["phone"] == PHONE, "")))
    check("contact_read_logged", lambda: bool(frappe.get_all("PARIS Audit Log", filters={"event": "deposit_contact_read", "reference_name": D1}, limit=1)))
    check("contact_refused_cashier_by_default", lambda: as_user(U["cash_a"], lambda: refused(lambda: DP.contact(D1), "NOT_ALLOWED")))
    check("contact_refused_other_branch_manager", lambda: as_user(U["mgr_b"], lambda: refused(lambda: DP.contact(D1))))
    check("contact_refused_accountant_by_default", lambda: as_user(U["acc"], lambda: refused(lambda: DP.contact(D1), "NOT_ALLOWED")))

    # ---------------------------------------------------------------- scope and the open list
    def sees(user, dt=DT, name=D1, **kw):
        return as_user(user, lambda: name in frappe.get_list(dt, pluck="name", limit_page_length=0, **kw))
    check("scope_manager_sees_own_branch", lambda: sees(U["mgr_a"]))
    check("scope_cashier_sees_own_branch", lambda: sees(U["cash_a"]))
    check("scope_other_branch_manager_sees_nothing", lambda: not sees(U["mgr_b"]))
    check("scope_other_branch_cashier_sees_nothing", lambda: not sees(U["cash_b"]))
    check("scope_accountant_sees", lambda: sees(U["acc"]))
    check("scope_other_branch_get_refused", lambda: as_user(U["mgr_b"], lambda: refused(lambda: frappe.client.get(DT, D1))))
    check("scope_child_list_other_branch", lambda: as_user(U["mgr_b"], lambda: (not frappe.get_list("PARIS Deposit Item", filters={"parent": D1},
                                                                                                    fields=["name"], parent_doctype=DT), "")))
    check("scope_child_list_own_branch_positive", lambda: as_user(U["mgr_a"], lambda: bool(frappe.get_list("PARIS Deposit Item", filters={"parent": D1},
                                                                                                         fields=["name"], parent_doctype=DT))))
    check("open_list_with_age_own_branch", lambda: as_user(U["mgr_a"], lambda: (lambda rows: (any(x["name"] == D1 and x["age_days"] == 0 for x in rows), str(rows)[:200]))(
        DP.open_list()["rows"])))
    check("open_list_other_branch_empty", lambda: as_user(U["mgr_b"], lambda: (not any(x["name"] == D1 for x in DP.open_list()["rows"]), "")))
    check("edit_refused_manager", lambda: refused(lambda: as_user(U["mgr_a"], lambda: frappe.client.set_value(DT, D1, "deposit_amount", 1))))
    check("edit_branch_refused_administrator", lambda: refused(lambda: frappe.get_doc(DT, D1).update({"branch": WB}).save(ignore_permissions=True), "DEP_LOCKED"))
    check("status_write_refused_administrator", lambda: refused(lambda: frappe.get_doc(DT, D1).update({"status": "Picked Up"}).save(ignore_permissions=True), "DEP_LOCKED"))
    check("delete_refused", lambda: refused(lambda: frappe.delete_doc(DT, D1, ignore_permissions=True), "DEP_LOCKED"))
    check("rename_refused", lambda: refused(lambda: frappe.rename_doc(DT, D1, D1 + "X", force=True), "DEP_LOCKED"))

    # ---------------------------------------------------------------- the deposit's money cannot be used by another invoice
    def desk_invoice(customer):
        si = frappe.get_doc({"doctype": "Sales Invoice", "customer": customer, "company": COMPANY, "update_stock": 0, "selling_price_list": "TEST RETAIL",
                             "items": [{"item_code": I3, "qty": 1, "rate": 300}],
                             "advances": [{"reference_type": "Payment Entry", "reference_name": PE1, "advance_amount": 200, "allocated_amount": 200,
                                           "ref_exchange_rate": 1, "remarks": "TEST attack"}]})
        si.insert(ignore_permissions=True)
    check("deposit_on_another_customers_invoice_refused", lambda: refused(lambda: desk_invoice(other_cust), "DEP_API_ONLY"))
    check("deposit_on_a_desk_invoice_of_the_same_customer_refused", lambda: refused(lambda: desk_invoice(CUST), "DEP_API_ONLY"))
    check("deposit_payment_entry_cancel_refused", lambda: refused(lambda: frappe.get_doc("Payment Entry", PE1).cancel(), "DEP_LEDGER"))

    # ---------------------------------------------------------------- pickup
    check("pickup_in_another_branch_refused", lambda: as_user(U["mgr_b"], lambda: refused(lambda: DP.pickup(D1, PB), "DEP_OTHER_BRANCH")))
    check("pickup_refused_accountant", lambda: as_user(U["acc"], lambda: raises(lambda: DP.pickup(D1, PA))))
    rp = as_user(U["cash_a"], lambda: DP.pickup(D1, PA))
    SI1 = get(D1, "sales_invoice")
    check("pickup_makes_one_submitted_invoice", lambda: (bool(SI1) and frappe.db.get_value("Sales Invoice", SI1, "docstatus") == 1, str(rp)))
    check("pickup_invoice_customer_and_total", lambda: (lambda s: (s.customer == CUST and abs(flt(s.grand_total) - 500) < 0.01 and abs(flt(s.outstanding_amount)) < 0.01, str(s)))(
        frappe.db.get_value("Sales Invoice", SI1, ["customer", "grand_total", "outstanding_amount"], as_dict=True)))
    check("deposit_applied_once_natively", lambda: (abs(flt(frappe.db.get_value("Payment Entry", PE1, "unallocated_amount"))) < 0.01
                                                    and abs(sum(flt(a.allocated_amount) for a in frappe.get_all("Sales Invoice Advance", filters={"parent": SI1, "reference_name": PE1},
                                                                                                                  fields=["allocated_amount"])) - 200) < 0.01,
                                                    str(frappe.db.get_value("Payment Entry", PE1, "unallocated_amount"))))
    check("pickup_status", lambda: get(D1, "status") == "Picked Up")
    check("pickup_stock_out_once", lambda: (actual(I1, WA) == 1, str(actual(I1, WA))))
    check("pickup_no_longer_reserved", lambda: (flt(RV.reserved_qty(I1, WA)) == 1, str(RV.reserved_qty(I1, WA))))
    check("pickup_rest_paid_into_the_shift", lambda: (abs(flt(drawer.drawer_extras(SA).get("Cash")) - cash0 - 720) < 0.01, str(drawer.drawer_extras(SA))))
    check("pickup_customer_settled", lambda: (abs(balance(CUST)) < 0.01, str(balance(CUST))))
    check("pickup_twice_refused", lambda: as_user(U["cash_a"], lambda: raises(lambda: DP.pickup(D1, PA), "DEP_NOT_OPEN")))
    check("pickup_invoice_cancel_refused", lambda: refused(lambda: frappe.get_doc("Sales Invoice", SI1).cancel(), "DEP_LEDGER"))
    check("pickup_logged", lambda: bool(frappe.get_all("PARIS Audit Log", filters={"event": "deposit_picked_up", "reference_name": D1}, limit=1)))
    check("sale_of_the_last_reserved_piece_still_refused", lambda: raises(lambda: DP.guard_sale(sale(I1)), "RESERVED"))

    # ---------------------------------------------------------------- cancel and the owner's refund rule
    check("cancel_refused_other_branch_manager", lambda: as_user(U["mgr_b"], lambda: refused(lambda: DP.cancel(D3, "TEST customer changed her mind", pos_profile=PB))))
    check("cancel_refused_cashier_by_default", lambda: as_user(U["cash_a"], lambda: refused(lambda: DP.cancel(D3, "TEST customer changed her mind", pos_profile=PA), "NOT_ALLOWED")))
    rules.append(owner_rule(OWNER, U["acc"], "DEP-CANCEL", "Grant"))
    check("cancel_refused_chain_wide_non_owner_even_granted", lambda: as_user(U["acc"], lambda: refused(lambda: DP.cancel(D3, "TEST customer changed her mind", pos_profile=PA),
                                                                                                         "NOT_YOUR_BRANCH")))
    check("cancel_needs_a_reason", lambda: as_user(U["mgr_a"], lambda: raises(lambda: DP.cancel(D3, "no", pos_profile=PA), "REASON")))
    check("refund_above_deposit_refused", lambda: as_user(U["mgr_a"], lambda: raises(lambda: DP.cancel(D3, "TEST customer changed her mind", pos_profile=PA,
                                                                                                        refund_amount=121), "REFUND_ABOVE_DEPOSIT")))
    check("refund_above_deposit_refused_owner", lambda: as_user(OWNER, lambda: raises(lambda: DP.cancel(D3, "TEST customer changed her mind", pos_profile=PA,
                                                                                                         refund_amount=500), "REFUND_ABOVE_DEPOSIT")))
    check("refund_other_than_rule_needs_override", lambda: as_user(U["mgr_a"], lambda: refused(lambda: DP.cancel(D3, "TEST customer changed her mind", pos_profile=PA,
                                                                                                                  refund_amount=50), "NOT_ALLOWED")))
    check("still_open_after_refusals", lambda: get(D3, "status") == "Open")

    # the owner's settings
    def settings_change(**vals):
        def go():
            s = frappe.get_single("PARIS Settings")
            s.update(vals)
            s.limit_change_reason = f"TEST F21 run {TAG} refund rule {secrets.token_hex(2)}"
            s.save(ignore_permissions=True)
        return go
    check("non_owner_system_manager_cannot_change_refund_rule", lambda: as_user(U["sysmgr"], lambda: refused(settings_change(deposit_refund_rule="No refund"), "OWNER_ONLY")))
    check("accountant_cannot_change_refund_rule", lambda: as_user(U["acc"], lambda: refused(settings_change(deposit_keep_percent=50), "OWNER_ONLY")))
    check("owner_keep_percent_out_of_range_refused", lambda: as_user(OWNER, lambda: raises(settings_change(deposit_refund_rule="Keep a percentage", deposit_keep_percent=150),
                                                                                         "BAD_PAYLOAD")))
    check("owner_forfeit_account_must_be_income", lambda: as_user(OWNER, lambda: raises(settings_change(deposit_forfeit_account=frappe.db.get_value(
        "Account", {"company": COMPANY, "account_type": "Cash", "is_group": 0}, "name")), "BAD_PAYLOAD")))
    check("owner_keep_rule_without_account_refused_at_cancel", lambda: (
        as_user(OWNER, settings_change(deposit_refund_rule="Keep a percentage", deposit_keep_percent=25)) is None
        and as_user(U["mgr_a"], lambda: raises(lambda: DP.cancel(D3, "TEST customer changed her mind", pos_profile=PA), "DEP_SETUP"))[0], ""))
    check("owner_sets_forfeit_account", lambda: (as_user(OWNER, settings_change(deposit_forfeit_account=FORFEIT)) is None
                                                 and DP.settings()["forfeit_account"] == FORFEIT, str(DP.settings())))
    check("owner_settings_change_logged", lambda: bool(frappe.get_all("PARIS Audit Log", filters={"reference_doctype": "PARIS Settings",
                                                                                                    "details": ["like", f"%{FORFEIT}%"]}, limit=1)))
    frappe.db.commit()
    rc = as_user(U["mgr_a"], lambda: DP.cancel(D3, "TEST customer changed her mind", pos_profile=PA))
    check("cancel_follows_the_owner_rule", lambda: (abs(flt(rc["refund_amount"]) - 90) < 0.01 and abs(flt(rc["kept_amount"]) - 30) < 0.01, str(rc)))
    check("cancel_status_and_release", lambda: (get(D3, "status") == "Cancelled" and flt(RV.reserved_qty(I3, WA)) == 0, str(RV.reserved_qty(I3, WA))))
    check("cancel_refund_out_of_the_shift", lambda: (abs(flt(drawer.drawer_extras(SA).get("Cash")) - cash0 - 630) < 0.01, str(drawer.drawer_extras(SA))))
    check("cancel_kept_part_is_income", lambda: (lambda je: (bool(je) and frappe.db.get_value("Journal Entry", je, "docstatus") == 1
                                                             and abs(flt(frappe.db.get_value("GL Entry", {"voucher_no": je, "account": FORFEIT, "is_cancelled": 0}, "credit")) - 30) < 0.01,
                                                             str(je)))(get(D3, "forfeit_journal")))
    check("cancel_customer_settled", lambda: (abs(balance(CUST3)) < 0.01, str(balance(CUST3))))
    check("cancel_logged", lambda: bool(frappe.get_all("PARIS Audit Log", filters={"event": "deposit_cancelled", "reference_name": D3}, limit=1)))
    check("cancel_twice_refused", lambda: as_user(U["mgr_a"], lambda: raises(lambda: DP.cancel(D3, "TEST customer changed her mind", pos_profile=PA), "DEP_NOT_OPEN")))
    check("refund_entry_cancel_refused", lambda: refused(lambda: frappe.get_doc("Payment Entry", get(D3, "refund_entry")).cancel(), "DEP_LEDGER"))
    check("forfeit_journal_cancel_refused", lambda: refused(lambda: frappe.get_doc("Journal Entry", get(D3, "forfeit_journal")).cancel(), "DEP_LEDGER"))
    check("cancelled_deposit_money_not_usable", lambda: refused(lambda: frappe.get_doc({"doctype": "Sales Invoice", "customer": CUST3, "company": COMPANY,
        "selling_price_list": "TEST RETAIL", "items": [{"item_code": I3, "qty": 1, "rate": 300}], "advances": [{"reference_type": "Payment Entry",
        "reference_name": get(D3, "payment_entry"), "advance_amount": 120, "allocated_amount": 120, "ref_exchange_rate": 1}]}).insert(ignore_permissions=True), "DEP_API_ONLY"))
    # an override granted by the owner, within the deposit (D2: 100 of a 250 piece; the rule now keeps 25%)
    rules.append(owner_rule(OWNER, U["mgr_a"], "DEP-REFUND-OVERRIDE", "Grant"))
    rc2 = as_user(U["mgr_a"], lambda: DP.cancel(D2, "TEST shop could not deliver the size", pos_profile=PA, refund_amount=100))
    check("override_granted_full_refund", lambda: (abs(flt(rc2["refund_amount"]) - 100) < 0.01 and not rc2.get("forfeit_journal") and get(D2, "status") == "Cancelled", str(rc2)))
    check("override_logged_with_rule_amount", lambda: (lambda rows: (any("override" in (r.details or "") for r in rows), str(rows)[:200]))(
        frappe.get_all("PARIS Audit Log", filters={"event": "deposit_cancelled", "reference_name": D2}, fields=["details"])))

    # ---------------------------------------------------------------- overdue alerts and the customer's reminder
    PHONE4 = "015" + str(secrets.randbelow(10 ** 8)).zfill(8)
    D4 = take(U["cash_a"], [{"item_code": I3, "qty": 2}], deposit_amount=50, pickup_date=TODAY, customer_name="TEST Laila " + TAG, phone=PHONE4)["name"]
    later = add_days(TODAY, 3)
    ra = DP.run_overdue(later)
    msgs = frappe.get_all("PARIS WhatsApp Message", filters={"phone": PHONE4}, fields=["status", "message"])
    check("overdue_alerted", lambda: (D4 in ra["deposits"] and str(get(D4, "overdue_alerted_on")) == str(later), str(ra)))
    check("customer_reminder_queued_pending", lambda: (len(msgs) == 1 and msgs[0].status == "Pending" and D4 in msgs[0].message, str(msgs)[:200]))
    check("customer_reminder_minimal", lambda: (bool(msgs) and "Laila" not in msgs[0].message and PHONE4 not in msgs[0].message, msgs[0].message[:200] if msgs else ""))
    check("owner_alert_queued", lambda: bool(ra.get("whatsapp")))
    check("overdue_idempotent", lambda: (lambda r: (D4 not in r["deposits"] and len(frappe.get_all("PARIS WhatsApp Message", filters={"phone": PHONE4})) == 1, str(r)))(
        DP.run_overdue(later)))
    check("open_list_shows_overdue_days", lambda: as_user(U["mgr_a"], lambda: (lambda rows: (any(x["name"] == D4 for x in rows), str(rows)[:200]))(DP.open_list()["rows"])))

    # ---------------------------------------------------------------- D-097 per-person rules
    rules.append(owner_rule(OWNER, U["cash_a"], "DEP-CONTACT", "Grant"))
    check("rule_grant_cashier_contact", lambda: as_user(U["cash_a"], lambda: (DP.contact(D4)["phone"] == PHONE4, "")))
    rules.append(owner_rule(OWNER, U["cash_a"], "DEP-TAKE", "Ask"))
    check("rule_ask_refuses_take", lambda: raises(lambda: take(U["cash_a"], [{"item_code": I3, "qty": 1}]), "ASK_OWNER"))
    frappe.db.set_value("PARIS Permission Rule", rules[-1], "decision", "Block")
    check("rule_block_refuses_take", lambda: raises(lambda: take(U["cash_a"], [{"item_code": I3, "qty": 1}]), "NOT_ALLOWED"))
    check("rule_not_writable_by_manager", lambda: refused(lambda: owner_rule(U["mgr_a"], U["cash_a"], "DEP-TAKE", "Grant")))

    # ---------------------------------------------------------------- DocShare, Version
    check("share_refused", lambda: refused(lambda: frappe.share.add(DT, D4, U["mgr_b"], read=1, flags={"ignore_share_permission": 1}), "DEP_NO_SHARE"))
    v = frappe.get_doc({"doctype": "Version", "ref_doctype": DT, "docname": D4, "data": json.dumps({"changed": [["notes", "", "TEST"]]})})
    v.insert(ignore_permissions=True)
    check("version_hidden_from_system_manager", lambda: as_user(U["sysmgr"], lambda: (v.name not in frappe.get_list("Version", filters={"ref_doctype": DT}, pluck="name"), "")))
    check("version_visible_to_owner_positive", lambda: as_user(OWNER, lambda: v.name in frappe.get_all("Version", filters={"ref_doctype": DT}, pluck="name")))

    # ---------------------------------------------------------------- D-036
    had_owner = OW.owner_account()
    try:
        check("d036_system_manager_list_before_designation_positive", lambda: as_user(U["sysmgr"], lambda: isinstance(DP.open_list()["rows"], list)))
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        check("d036_owner_designated_for_this_block", lambda: bool(OW.owner_account()))
        check("d036_system_manager_refused_open_list", lambda: as_user(U["sysmgr"], lambda: refused(lambda: DP.open_list(), "COMPANY_FIGURES")))
        check("d036_system_manager_sees_no_deposit_rows", lambda: not sees(U["sysmgr"], name=D4))
        check("d036_owner_reads_open_list_positive", lambda: as_user(OW.owner_account(), lambda: any(x["name"] == D4 for x in DP.open_list()["rows"])))
        check("d036_route_guard_administrator", lambda: refused(lambda: DP.refuse_request("Administrator", "/api/resource/PARIS Deposit", {"doctype": DT}), "COMPANY_FIGURES"))
    finally:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", None, update_modified=False)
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
exec(compile(SRC, "paris_f21_runtime", "exec"), {"__name__": "__paris_f21__"})

print("INFO paris_f21 end of script", flush=True)
