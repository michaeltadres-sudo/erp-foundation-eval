"""PILOT-GATE (D-134, 21 Dec 2026) on a real site: piped into `bench --site frontend console` (fake data only: TEST users with random
passwords, TEST warehouses, POS profiles, shifts, items, customers, suppliers and ledger accounts; only CHECK / INFO lines are printed).
Each check proves one Branch 1 blocker of the two outside reviews (docs/reviews/PILOT_GATE_assessment.md); written BEFORE the fixes, each
failed on the unfixed code:
- F12  an expense never credits the POS drawer cash account; it is paid from the branch petty cash account, the drawer's expected cash unchanged;
- F21  a cancelled deposit's refund counts in the shift's cash-out cap (D-026 #1); above it the branch manager; a pickup is always in its shift;
- F10  a received cheque not yet Cleared still counts against the customer's credit limit;
- EXCH the offline exchange basis carries the PAID piece price (never today's list price), only past days of the caller's own branch;
- F13  a supplier return settled with replacement goods (an unbilled receipt) is closed against that receipt;
- F14  a SUP-PL claim deducted in an approved season pack is read back as settled;
- D-134 (3) campaigns reach only customers with a recorded consent; an opt-out still wins.
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import json
import secrets
import struct
import uuid
import zlib

import frappe
from frappe.utils import add_days, flt, nowdate

SYS = "paris_pilotgate"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)
TODAY = nowdate()
FIELDS = ("deposit_refund_rule", "deposit_keep_percent", "campaign_consent_by_number")


def _out(name, ok, detail=""):
    print(f"CHECK {SYS} {name}={'PASS' if ok else 'FAIL'} {detail}".rstrip(), flush=True)


def _info(msg):
    print(f"INFO {SYS} {msg}", flush=True)


def _err(e):
    return f"{type(e).__name__}: {str(e)[:300]}".replace("\n", " ")


def check(name, fn):
    try:
        r = fn()
        ok, detail = (r if isinstance(r, tuple) else (r, ""))
        _out(name, bool(ok), detail)
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _out(name, False, _err(e))


def raises(fn, code=None):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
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
    email = f"pg.{key}.{TAG}@example.com"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"PG {key}", "send_welcome_email": 0,
                        "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_account(name, parent, account_type=None):
    d = {"doctype": "Account", "account_name": f"TEST PG {name} {TAG}", "parent_account": parent, "company": COMPANY, "is_group": 0}
    if account_type:
        d["account_type"] = account_type
    return frappe.get_doc(d).insert(ignore_permissions=True).name


def make_item(key, group, price):
    code = f"TEST-PG-{key}-{TAG}"
    frappe.get_doc({"doctype": "Item", "item_code": code, "item_name": code, "item_group": group, "stock_uom": "Nos", "is_stock_item": 1,
                    "valuation_rate": 50}).insert(ignore_permissions=True)
    frappe.get_doc({"doctype": "Item Price", "item_code": code, "price_list": "TEST RETAIL", "price_list_rate": price}).insert(ignore_permissions=True)
    return code


def receive(wh, lines):
    se = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Receipt", "purpose": "Material Receipt", "company": COMPANY,
                         "to_warehouse": wh, "items": [{"item_code": i, "qty": q, "t_warehouse": wh, "basic_rate": 50} for i, q in lines]})
    se.insert(ignore_permissions=True)
    se.submit()


def make_profile(key, warehouse, users, customer, cash, petty=None):
    comp = frappe.get_doc("Company", COMPANY)
    d = {"doctype": "POS Profile", "__newname": f"TEST PG {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
         "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
         "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
         "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
         "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
         "paris_max_discount_percent": 25, "paris_max_discount_percent_manager": 30, "paris_cash_move_cap": 503,
         "paris_limit_change_reason": f"TEST PG pilot gate profile {key} made for the runtime run {TAG}"}
    if petty and frappe.get_meta("POS Profile").has_field("paris_petty_cash_account"):
        d["paris_petty_cash_account"] = petty
    return frappe.get_doc(d).insert(ignore_permissions=True).name


def open_shift(user, profile):
    op = frappe.get_doc({"doctype": "POS Opening Entry", "period_start_date": frappe.utils.now(), "posting_date": TODAY, "company": COMPANY,
                         "pos_profile": profile, "user": user, "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 500}]})
    op.insert(ignore_permissions=True)
    op.submit()
    frappe.db.commit()
    return op.name


def owner_rule(user, action, decision="Grant"):
    from paris_erp import owner as OW
    def mk():
        return frappe.get_doc({"doctype": "PARIS Permission Rule", "user": user, "action": action, "decision": decision,
                               "reason": f"TEST PG rule for run {TAG} ({action} {decision})"}).insert(ignore_permissions=True).name
    return as_user(OW.owner_account() or "Administrator", mk)


def png():
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00"))
            + chunk(b"tEXt", b"t\x00" + secrets.token_hex(12).encode()) + chunk(b"IEND", b""))


def upload(user):
    def go():
        return frappe.get_doc({"doctype": "File", "file_name": f"pg-{TAG}-{secrets.token_hex(4)}.png", "is_private": 1,
                               "content": png()}).insert(ignore_permissions=True).file_url
    return as_user(user, go)


class Ctx:
    pass


def run():
    frappe.set_user("Administrator")
    _info(f"run {TAG}")
    raw_had = {f: frappe.db.sql("select value from `tabSingles` where doctype='PARIS Settings' and field=%s", (f,)) for f in FIELDS}
    rules = []
    try:
        C = setup(rules)
        for part in (f12, f21, f10, exch, f13, f14, campaigns):
            try:
                part(C)
            except Exception as e:  # noqa: BLE001
                frappe.db.rollback()
                _out(f"{part.__name__}_section_completed", False, _err(e))
    finally:
        frappe.db.rollback()
        # like exch1: this run's TEST items never become "the first priced item" another suite picks by item code
        frappe.db.sql("update `tabItem` set `disabled` = 1 where `item_code` like %s", (f"TEST-PG-%-{TAG}",))
        frappe.db.commit()
        from paris_erp import owner as OW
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


def setup(rules):
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    from paris_erp import owner as OW

    C = Ctx()
    C.rules = rules
    C.owner = OW.owner_account() or "Administrator"
    C.wa = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"PG A {TAG}", "company": COMPANY}).insert(ignore_permissions=True).name
    C.wb = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"PG B {TAG}", "company": COMPANY}).insert(ignore_permissions=True).name
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    C.base = base
    C.walkin = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST PG WALKIN {TAG}", "customer_type": "Individual",
                               "customer_group": base.customer_group, "territory": base.territory}).insert(ignore_permissions=True).name
    C.group = frappe.get_all("Item Group", filters={"is_group": 0}, pluck="name", limit=1)[0]
    C.cash = get_bank_cash_account("Cash", COMPANY).get("account")
    cash_parent = frappe.db.get_value("Account", C.cash, "parent_account")
    C.petty_a = make_account("Petty A", cash_parent, "Cash")
    C.petty_b = make_account("Petty B", cash_parent, "Cash")
    C.cash_b = make_account("Till B", cash_parent, "Cash")
    exp_parent = frappe.get_all("Account", filters={"company": COMPANY, "is_group": 1, "root_type": "Expense"}, pluck="name", order_by="lft desc", limit=1)[0]
    C.exp = make_account("Branch Expense", exp_parent, "Expense Account")
    C.U = {"cash_a": make_user("casha", ["PARIS Cashier"]), "mgr_a": make_user("mgra", ["PARIS Cashier", "PARIS Branch Manager"]),
           "cash_b": make_user("cashb", ["PARIS Cashier"]), "acc": make_user("acc", ["Accounts Manager", "Accounts User"])}
    C.pa = make_profile("A", C.wa, [C.U["cash_a"], C.U["mgr_a"]], C.walkin, C.cash, C.petty_a)
    C.pb = make_profile("B", C.wb, [C.U["cash_b"]], C.walkin, C.cash_b, C.petty_b)
    C.sa = open_shift(C.U["cash_a"], C.pa)
    C.sb = open_shift(C.U["cash_b"], C.pb)
    frappe.db.commit()
    _info(f"branches A={C.wa} B={C.wb} owner={'designated' if OW.owner_account() else 'Administrator'}")
    return C


# ---------------------------------------------------------------- F12: petty cash, never the drawer
def f12(C):
    from paris_erp import drawer
    from paris_erp import expenses as X

    def cat():
        return frappe.get_doc({"doctype": "PARIS Expense Category", "category_name": f"TEST PG category {TAG}", "enabled": 1, "expense_account": C.exp,
                               "auto_approve_limit": 500, "monthly_auto_cap": 0, "change_reason": f"TEST PG category for the run {TAG}"}).insert().name
    category = as_user(C.owner, cat)
    frappe.db.commit()

    def rec(**kw):
        args = {"branch": C.wa, "category": category, "amount": 100, "expense_date": TODAY, "note": f"TEST PG expense {TAG}"}
        args.update(kw)
        args["receipt"] = upload(C.U["mgr_a"])
        return as_user(C.U["mgr_a"], lambda: X.record(**args))

    check("f12_branch_accounts_are_petty_cash_not_the_drawer", lambda: (X.branch_accounts(C.wa) == [C.petty_a], str(X.branch_accounts(C.wa))))
    check("f12_expense_on_the_drawer_account_refused", lambda: raises(lambda: rec(cash_account=C.cash), "DRAWER_ACCOUNT"))
    before = dict(drawer.drawer_extras(C.sa))

    def posted():
        r = rec()
        frappe.db.commit()
        d = frappe.db.get_value("PARIS Branch Expense", r["name"], ["status", "cash_account", "journal_entry"], as_dict=True)
        rows = {(a.account, flt(a.credit_in_account_currency)) for a in frappe.get_doc("Journal Entry", d.journal_entry).accounts} if d.journal_entry else set()
        ok = d.cash_account == C.petty_a and (C.petty_a, 100.0) in rows and not any(a == C.cash for a, _c in rows)
        return ok and dict(drawer.drawer_extras(C.sa)) == before, f"{d} {rows}"
    check("f12_expense_posts_to_petty_cash_and_drawer_expected_unchanged", posted)


# ---------------------------------------------------------------- F21: deposit refunds inside the shift cash-out cap; pickups in the shift
def f21(C):
    from paris_erp import deposits as DP
    from paris_erp import drawer

    I1, I2 = make_item("D1", C.group, 1000), make_item("D2", C.group, 200)
    receive(C.wa, [(I1, 4), (I2, 2)])
    frappe.db.set_value("POS Profile", C.pa, "paris_cash_out_shift_cap", 300, update_modified=False)
    frappe.db.set_single_value("PARIS Settings", "deposit_refund_rule", "Full refund", update_modified=False)
    frappe.db.set_single_value("PARIS Settings", "deposit_keep_percent", 0, update_modified=False)
    frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
    frappe.db.commit()

    def take(item, amount):
        phone = "010" + str(secrets.randbelow(10 ** 8)).zfill(8)
        r = as_user(C.U["cash_a"], lambda: DP.take(pos_profile=C.pa, customer_name="TEST PG Mona " + TAG, phone=phone,
                                                   items=json.dumps([{"item_code": item, "qty": 1}]), deposit_amount=amount,
                                                   pickup_date=str(add_days(TODAY, 10))))
        frappe.db.commit()
        return r["name"]

    d1 = take(I1, 500)
    taken0 = drawer.shift_cash_out(C.sa)

    def mgr_cancel():
        as_user(C.U["mgr_a"], lambda: DP.cancel(d1, reason=f"TEST PG the customer changed her mind about it {TAG}", pos_profile=C.pa))
        frappe.db.commit()
        return abs(drawer.shift_cash_out(C.sa) - taken0 - 500) < 0.01, f"shift cash out {taken0} -> {drawer.shift_cash_out(C.sa)}"
    check("f21_refund_counts_in_the_shift_cash_out", mgr_cancel)
    d2 = take(I1, 200)
    C.rules.append(owner_rule(C.U["cash_a"], "DEP-CANCEL"))
    frappe.db.commit()
    check("f21_refund_above_the_cap_needs_the_branch_manager", lambda: raises(
        lambda: as_user(C.U["cash_a"], lambda: DP.cancel(d2, reason=f"TEST PG the customer changed her mind again {TAG}", pos_profile=C.pa)), "APPROVAL_REQUIRED"))
    check("f21_refused_refund_left_the_deposit_open", lambda: (frappe.db.get_value("PARIS Deposit", d2, "status") == "Open", ""))
    d3 = take(I2, 200)          # the whole price paid up front: nothing left at pickup

    def pickup():
        as_user(C.U["cash_a"], lambda: DP.pickup(d3, pos_profile=C.pa))
        frappe.db.commit()
        shift = frappe.db.get_value("PARIS Deposit", d3, "pickup_opening_entry")
        listed = [m for m in drawer.shift_moves(C.sa) if m.get("entry_type") == "pickup_sale" and m.get("name") == d3]
        return shift == C.sa and len(listed) == 1, f"shift={shift} listed={listed}"
    check("f21_pickup_with_nothing_left_is_in_the_shift", pickup)


# ---------------------------------------------------------------- F10: uncleared cheques and the credit limit
def f10(C):
    from paris_erp import pos_guard

    I3 = make_item("C1", C.group, 500)
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST PG CREDIT {TAG}", "customer_type": "Company", "customer_group": C.base.customer_group,
                           "territory": C.base.territory, "credit_limits": [{"company": COMPANY, "credit_limit": 1000}],
                           "paris_credit_limit_reason": f"TEST PG credit limit for the pilot gate run {TAG}"}).insert(ignore_permissions=True).name
    chq = frappe.get_doc({"doctype": "PARIS Cheque", "direction": "Received", "party_type": "Customer", "party": cust, "amount": 900,
                          "cheque_no": f"PG{TAG}".upper(), "bank_name": "TEST BANK", "cheque_date": str(add_days(TODAY, 60)), "company": COMPANY,
                          "branch": C.wa, "status": "In Hand"})
    chq.name = f"TEST-PG-CHQ-{TAG}"
    chq.db_insert()
    frappe.db.commit()

    def sale():
        d = frappe.get_doc({"doctype": "Sales Invoice", "company": COMPANY, "customer": cust, "set_posting_time": 1, "posting_date": TODAY, "due_date": TODAY,
                            "selling_price_list": "TEST RETAIL", "is_pos": 0, "update_stock": 0,
                            "items": [{"item_code": I3, "qty": 1, "rate": 500, "price_list_rate": 500}]})
        with pos_guard.cashier_api():
            d.insert(ignore_permissions=True)
            d.submit()
        frappe.db.commit()
        return d.name
    check("f10_uncleared_cheque_counts_against_the_credit_limit", lambda: raises(sale, "CREDIT_LIMIT_UNCLEARED"))
    frappe.db.set_value("PARIS Cheque", chq.name, "status", "Cleared", update_modified=False)
    frappe.db.commit()
    check("f10_cleared_cheque_frees_the_limit", lambda: (bool(sale()), "sold after the cheque cleared"))


# ---------------------------------------------------------------- EXCH-1: the offline exchange basis
def exch(C):
    from paris_erp import exchange as EX
    from paris_erp.api import pos as P

    I4 = make_item("X1", C.group, 100)
    receive(C.wa, [(I4, 4)])
    frappe.db.commit()

    def sell():
        p = {"client_uuid": str(uuid.uuid4()), "pos_profile": C.pa, "items": [{"item_code": I4, "qty": 1, "discount_percentage": 20}],
             "payments": [{"mode_of_payment": "Cash", "amount": 80}]}
        r = as_user(C.U["cash_a"], lambda: P.submit_invoice(json.dumps(p)))
        frappe.db.commit()
        return r["invoice"]
    old, new = sell(), sell()
    frappe.db.set_value("Sales Invoice", old, "posting_date", add_days(TODAY, -2), update_modified=False)      # fake data: a sale of two days ago
    frappe.db.commit()
    basis = as_user(C.U["cash_a"], lambda: EX.exchange_basis(C.pa))
    inv = (basis.get("invoices") or {})
    check("exch_basis_carries_the_paid_piece_price", lambda: (
        old in inv and [round(x["piece"], 2) for x in inv[old]["lines"]] == [80.0], str(inv.get(old))))
    check("exch_basis_leaves_out_today", lambda: (new not in inv, ""))
    check("exch_basis_other_branch_sees_nothing_of_branch_a", lambda: (
        old not in (as_user(C.U["cash_b"], lambda: EX.exchange_basis(C.pb)).get("invoices") or {}), ""))
    def routes():
        import frappe.handler  # noqa: F401
        bad = []
        for m in ("exchange_lookup", "submit_exchange", "request_exchange_cash_approval", "exchange_basis"):
            try:
                frappe.get_attr("paris_erp.api.pos." + m)
                bad.append("api.pos." + m + " exists")
            except Exception:  # noqa: BLE001  - the path the page used before the fix: not a method (every online exchange failed)
                pass
            if frappe.get_attr("paris_erp.exchange." + m) not in frappe.whitelisted:
                bad.append("exchange." + m + " not whitelisted")
        return not bad, str(bad)
    check("exch_page_routes_are_the_exchange_module", routes)
    check("exch_basis_other_branch_profile_refused", lambda: raises(lambda: as_user(C.U["cash_b"], lambda: EX.exchange_basis(C.pa))))


# ---------------------------------------------------------------- F13: replacement goods close a supplier return
def f13(C):
    from erpnext.controllers.sales_and_purchase_return import make_return_doc
    from paris_erp import supplier_watch as SW

    sg = frappe.get_all("Supplier Group", filters={"is_group": 0}, pluck="name", limit=1) or frappe.get_all("Supplier Group", pluck="name", limit=1)
    S = frappe.get_doc({"doctype": "Supplier", "supplier_name": f"TEST PG S {TAG}", "supplier_group": sg[0]}).insert(ignore_permissions=True).name
    S2 = frappe.get_doc({"doctype": "Supplier", "supplier_name": f"TEST PG T {TAG}", "supplier_group": sg[0]}).insert(ignore_permissions=True).name
    I5 = make_item("R1", C.group, 200)
    if frappe.db.exists("DocType", "PARIS Season"):          # F1 (D-079): every purchase line carries the item's season
        n = "Summer 2097"
        if not frappe.db.exists("PARIS Season", n):
            frappe.get_doc({"doctype": "PARIS Season", "season_type": "Summer", "year": 2097, "season_name": n, "enabled": 1,
                            "start_date": str(add_days(TODAY, -400)), "end_date": str(add_days(TODAY, 400))}).insert(ignore_permissions=True)
        frappe.db.set_value("Item", I5, "paris_season", n, update_modified=False)

    def receipt(qty, supplier=S, days_ago=0):
        d = frappe.get_doc({"doctype": "Purchase Receipt", "supplier": supplier, "company": COMPANY, "set_warehouse": C.wa, "set_posting_time": 1,
                            "posting_date": str(add_days(TODAY, -days_ago)),
                            "items": [{"item_code": I5, "qty": qty, "rate": 100, "price_list_rate": 100, "warehouse": C.wa}]}).insert(ignore_permissions=True)
        d.submit()
        return d.name
    first = receipt(5, days_ago=20)
    r = make_return_doc("Purchase Receipt", first)
    r.set_posting_time = 1
    r.posting_date = str(add_days(TODAY, -15))
    r.items[0].qty = -2
    r.insert(ignore_permissions=True)
    r.submit()
    repl, foreign = receipt(2), receipt(2, supplier=S2)
    frappe.db.commit()
    match = lambda v, why=f"TEST PG replacement goods arrived from the supplier {TAG}": as_user(  # noqa: E731
        C.owner, lambda: SW.match_credit_note(r.name, "Purchase Receipt", v, why))
    check("f13_other_supplier_receipt_refused", lambda: raises(lambda: match(foreign), "BAD_VOUCHER"))

    def ok():
        out = match(repl)
        frappe.db.commit()
        row = frappe.db.get_value("PARIS Supplier Alert", out["name"], ["status", "credit_voucher_type", "credit_voucher_name"], as_dict=True)
        return row.status == "Resolved" and row.credit_voucher_type == "Purchase Receipt" and row.credit_voucher_name == repl, str(row)
    check("f13_replacement_receipt_closes_the_return", ok)
    check("f13_same_receipt_never_clears_twice", lambda: raises(lambda: match(repl, f"TEST PG the same replacement receipt offered a second time {TAG}"),
                                                                "ALREADY_MATCHED"))


# ---------------------------------------------------------------- F14: settled SUP-PL claims are read back
def f14(C):
    from paris_erp import season_pack as SP
    from paris_erp import season_pack_logic as L

    line = {"model": "M", "item": "PG-I", "size": "S", "colour": "Red", "season": f"PG {TAG}", "invoice": f"PINV-PG-{TAG}", "invoice_date": TODAY,
            "qty": 2.0, "purchase_price": 300.0, "sale_price": 250.0, "difference": 50.0, "claim": 100.0}
    sup = f"TEST PG SUPPLIER {TAG}"
    for status, n in (("Approved", 1), ("Draft", 2)):
        d = frappe.get_doc({"doctype": "PARIS Season Pack", "supplier": sup, "season": f"PG {TAG}", "company": COMPANY, "status": status,
                            "data_json": json.dumps({"claims": {"lines": [line] * n}})})
        d.name = f"TEST-PG-SPK-{n}-{TAG}"
        d.db_insert()
    frappe.db.commit()
    idx = SP._settled_claims(sup, f"PG {TAG}", COMPANY)
    check("f14_approved_pack_claims_read_as_settled_draft_ignored", lambda: (
        idx.get(L.claim_key(line), {}).get("claim") == 100.0 and idx[L.claim_key(line)]["packs"] == [f"TEST-PG-SPK-1-{TAG}"], str(idx)))


# ---------------------------------------------------------------- D-134 (3): campaigns opt-in only
def campaigns(C):
    from paris_erp import campaigns as CP

    # D-072 (22 Dec 2026, D-138): the default basis is now "a number left is a consent"; this section proves the recorded-consent basis of
    # D-134 (3), which stays as the owner's other choice, so it switches that basis on for itself (restored at the end). No check changed.
    frappe.db.set_single_value("PARIS Settings", "campaign_consent_by_number", 0, update_modified=False)
    frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
    frappe.db.commit()
    check("campaign_consent_fields_installed", lambda: (frappe.get_meta("Customer").has_field("paris_marketing_consent"), ""))

    def cust(key, consent):
        d = {"doctype": "Customer", "customer_name": f"TEST PG {key} {TAG}", "customer_type": "Individual", "customer_group": C.base.customer_group,
             "territory": C.base.territory, "paris_mobile": "012" + str(secrets.randbelow(10 ** 8)).zfill(8)}
        if consent:
            d["paris_marketing_consent"] = 1
        return frappe.get_doc(d).insert(ignore_permissions=True).name
    yes, no = cust("YES", 1), cust("NO", 0)
    frappe.db.commit()
    seg = frappe._dict(seg_spend_days=365, seg_branch=None, seg_item_group=None, seg_size=None, seg_min_spend=0, seg_lapsed_weeks=0, seg_birthday_days=0)
    inc, exc = CP._segment(seg)
    names = {c["customer"] for c in inc}
    check("campaign_customer_without_consent_left_out", lambda: (no not in names and (no, "no_consent") in exc, ""))
    check("campaign_customer_with_consent_included", lambda: (yes in names, ""))
    check("campaign_consent_time_recorded", lambda: (bool(frappe.db.get_value("Customer", yes, "paris_consent_on")), ""))

    def by_cashier():
        as_user(C.U["cash_a"], lambda: CP.set_consent(no, 1, reason="TEST PG the customer agreed at the counter"))
        frappe.db.commit()
        return frappe.db.get_value("Customer", no, "paris_marketing_consent") in (1, "1"), ""
    check("campaign_cashier_records_consent", by_cashier)
    nobody = make_user("nobody", [])
    check("campaign_user_without_the_right_cannot_record_consent", lambda: raises(
        lambda: as_user(nobody, lambda: CP.set_consent(yes, 1, reason="TEST PG somebody without the right tries"))))

    def opt_out_wins():
        d = frappe.get_doc("Customer", yes)
        d.paris_marketing_opt_out = 1
        d.save(ignore_permissions=True)
        frappe.db.commit()
        inc2, exc2 = CP._segment(seg)
        return yes not in {c["customer"] for c in inc2} and (yes, "opted_out") in exc2, ""
    check("campaign_opt_out_wins_over_consent", opt_out_wins)


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_pilotgate_runtime", "exec"), {"__name__": "__paris_pilotgate__"})

print("INFO paris_pilotgate end of script", flush=True)
