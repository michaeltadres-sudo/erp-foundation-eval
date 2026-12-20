"""EXCH-1 (D-130 / D-131, Michael 20 Dec 2026): the exchange ("استبدال") at the till on a real site, online and offline. Run in
`bench --site frontend console` by paris-features.yml (fake data only: TEST users with random passwords, TEST warehouses, items, customers and POS
profiles; only CHECK / INFO lines are printed; an unexpected error prints a FAIL line).
Checks: the returned piece at the price paid (a line discount counted); equal, higher (paid in) and cheaper (store credit by default, or cash
under the return rules) exchanges; one exchange id links the return and the sale; a retry is idempotent; stock in / out and the ledger read
independently after each kind; refused at once online: unknown invoice, item not on the invoice, already exchanged / returned, another branch,
past the window, cash back above the limit without the branch manager's approval (four eyes, single use), cash back of a sale not paid in cash,
a cheaper exchange of a credit sale, store credit for a walk-in; store credit used on a later sale, not twice and not by another customer; a
forged negative payment; the owner's floor and the discount caps still hold on the new pieces; D-097 Block; offline: two devices exchanging the
same piece, one batch synced twice, a cheaper or cash-out offline exchange (also forged), an unknown invoice and a past window are flagged (Sync
Issue "Exchange", review draft, audit row on the branch manager's daily report and the owner's exceptions), the limit per shift; the cashier
stays blind (no stock, drawer or cost figure; no gift card list) and gains no role.
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import json
import secrets
import uuid

import frappe
from frappe.utils import add_days, flt, now_datetime, nowdate

SYS = "paris_exch1"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)
PASSWORDS = {}
ITEMS = []      # this run's own TEST items: disabled at the end (see run())
SETTINGS_KEYS = ("owner_account", "discount_floor_cost_percent", "exchange_window_days", "exchange_offline_limit", "exchange_cash_limit")


def _out(name, ok, detail=""):
    print(f"CHECK {SYS} {name}={'PASS' if ok else 'FAIL'} {detail}".rstrip(), flush=True)


def _info(msg):
    print(f"INFO {SYS} {msg}", flush=True)


def _err(e):
    msg = str(e)
    if not msg.strip():
        log = [str(m.get("message") if isinstance(m, dict) else m) for m in (getattr(frappe.local, "message_log", None) or [])][-1:]
        msg = " ".join(log)
    return f"{type(e).__name__}: {msg[:300]}".replace("\n", " ")


def check(name, fn):
    try:
        r = fn()
        ok, detail = (r if isinstance(r, tuple) else (r, ""))
        _out(name, bool(ok), detail)
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _out(name, False, _err(e))


def refused(fn, code=None):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        return (code is None or code in str(e) or code in _err(e)), _err(e)[:200]
    frappe.db.rollback()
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
    email = f"exch1.{key}.{TAG}@example.com"
    pwd = "T-" + secrets.token_hex(10) + "-Aa9!"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"EXCH1 {key}", "send_welcome_email": 0, "new_password": pwd})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    PASSWORDS[email] = pwd
    return email


def make_warehouse(key):
    return frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"EXCH1 {key} {TAG}", "company": COMPANY}).insert(ignore_permissions=True).name


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST EXCH1 {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}, {"mode_of_payment": "Gift Card"}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)], "paris_cash_move_cap": 503,
                        "paris_max_discount_percent": 10, "paris_max_discount_percent_manager": 20,
                        "paris_limit_change_reason": f"TEST EXCH1 exchange profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def make_item(key, group, price, cost=50):
    code = f"TEST-EXCH1-{key}-{TAG}"
    frappe.get_doc({"doctype": "Item", "item_code": code, "item_name": code, "item_group": group, "stock_uom": "Nos", "is_stock_item": 1,
                    "valuation_rate": cost}).insert(ignore_permissions=True)
    frappe.get_doc({"doctype": "Item Price", "item_code": code, "price_list": "TEST RETAIL", "price_list_rate": price}).insert(ignore_permissions=True)
    ITEMS.append(code)
    return code


def receive(wh, lines, cost=50):
    se = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Receipt", "purpose": "Material Receipt", "company": COMPANY,
                         "to_warehouse": wh, "items": [{"item_code": i, "qty": q, "t_warehouse": wh, "basic_rate": cost} for i, q in lines]})
    se.insert(ignore_permissions=True)
    se.submit()


def open_shift(user, profile):
    op = frappe.get_doc({"doctype": "POS Opening Entry", "period_start_date": frappe.utils.now(), "posting_date": nowdate(), "company": COMPANY,
                         "pos_profile": profile, "user": user, "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 500}]})
    op.insert(ignore_permissions=True)
    op.submit()
    frappe.db.commit()
    return op.name


def ensure_gift_card_mode():
    """The Gift Card payment method and its liability account (the store-credit card's ledger), as the POS API suites make them."""
    abbr = frappe.get_cached_value("Company", COMPANY, "abbr")
    acc = f"TEST Gift Card Liability - {abbr}"
    if not frappe.db.exists("Account", acc):
        parent = frappe.db.get_value("Account", {"company": COMPANY, "is_group": 1, "account_name": "Current Liabilities"}) or \
            frappe.db.get_value("Account", {"company": COMPANY, "is_group": 1, "root_type": "Liability"})
        frappe.get_doc({"doctype": "Account", "account_name": "TEST Gift Card Liability", "parent_account": parent, "company": COMPANY,
                        "account_type": "Bank"}).insert(ignore_permissions=True)
    if not frappe.db.exists("Mode of Payment", "Gift Card"):
        frappe.get_doc({"doctype": "Mode of Payment", "mode_of_payment": "Gift Card", "type": "General",
                        "accounts": [{"company": COMPANY, "default_account": acc}]}).insert(ignore_permissions=True)
    elif not frappe.db.exists("Mode of Payment Account", {"parent": "Gift Card", "company": COMPANY}):
        m = frappe.get_doc("Mode of Payment", "Gift Card")
        m.append("accounts", {"company": COMPANY, "default_account": acc})
        m.save(ignore_permissions=True)
    frappe.db.commit()


def set_setting(field, value):
    frappe.db.sql("delete from `tabSingles` where doctype='PARIS Settings' and field=%s", (field,))
    if value is not None:
        frappe.db.sql("insert into `tabSingles` (doctype, field, value) values ('PARIS Settings', %s, %s)", (field, str(value)))
    frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
    frappe.db.commit()


def run():
    from paris_erp import owner as OW
    frappe.set_user("Administrator")
    raw = {k: frappe.db.sql("select value from `tabSingles` where doctype='PARIS Settings' and field=%s", (k,)) for k in SETTINGS_KEYS}
    rules = []
    try:
        _run(rules)
    finally:
        frappe.db.rollback()
        for n in rules:
            try:
                as_user(OW.owner_account() or "Administrator", lambda: frappe.delete_doc("PARIS Permission Rule", n, ignore_permissions=True))
            except Exception as e:  # noqa: BLE001
                _info(f"rule {n} not removed: {_err(e)}")
        for k, v in raw.items():
            set_setting(k, v[0][0] if v else None)
        frappe.db.commit()
        _info("settings restored")
        _leave_no_item_first()


def _leave_no_item_first():
    """Cross-suite hygiene (CI run 50584258107, f22 daily_run_once_per_day): several later suites (f7, f8, f11, f15, f17) take "the first enabled
    item with a TEST RETAIL price, by item code"; this suite's items (TEST-EXCH1-...) sort before the others' and were taken instead, which changed
    what those suites did to the site (f17 no longer stocked the F14 suite's item, so f22's daily purchase run found it at its reorder point).
    This run's own TEST items are disabled once its checks are done (their documents, stock and prices stay), so a later suite picks what it picks
    without this suite. Only TEST-EXCH1 items of this run; nothing of the owner's."""
    try:
        for code in ITEMS:
            frappe.db.set_value("Item", code, "disabled", 1, update_modified=False)
        frappe.db.commit()
        first = [i for i in frappe.get_all("Item Price", filters={"price_list": "TEST RETAIL", "price_list_rate": [">", 0]}, pluck="item_code",
                                           order_by="item_code asc", limit=20)
                 if frappe.db.get_value("Item", i, "has_variants") == 0 and not frappe.db.get_value("Item", i, "disabled")][:1]
        _out("cleanup_no_exch1_item_is_the_first_priced_item", bool(ITEMS) and not any(i in ITEMS for i in first),
             f"{len(ITEMS)} disabled; first priced item now {first}")
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _out("cleanup_no_exch1_item_is_the_first_priced_item", False, _err(e))


def _run(rules):
    from paris_erp import exceptions_report as XR
    from paris_erp import exchange as EX
    from paris_erp import owner as OW
    from paris_erp.api import pos as P
    from paris_erp.daily_report import get_daily_report
    T0 = now_datetime()
    # ---------------------------------------------------------------- setup
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]

    def customer(key, phone=None):
        d = {"doctype": "Customer", "customer_name": f"TEST EXCH1 {key} {TAG}", "customer_type": "Individual", "customer_group": base.customer_group,
             "territory": base.territory}
        if phone:
            d["paris_mobile"] = d["mobile_no"] = phone
        return frappe.get_doc(d).insert(ignore_permissions=True).name
    walkin = customer("walkin")
    PHONE = "010" + str(secrets.randbelow(10 ** 8)).zfill(8)
    PHONE2 = "011" + str(secrets.randbelow(10 ** 8)).zfill(8)
    C = customer("C", PHONE)
    C2 = customer("C2", PHONE2)
    WA, WB = make_warehouse("WA"), make_warehouse("WB")
    U = {"cashier": make_user("cash", ["PARIS Cashier"]), "cashier2": make_user("cash2", ["PARIS Cashier"]), "cashier_b": make_user("cashb", ["PARIS Cashier"]),
         "mgr_a": make_user("mgra", ["PARIS Cashier", "PARIS Branch Manager"])}
    OWNER = OW.owner_account() or "Administrator"
    ensure_gift_card_mode()
    set_setting("discount_floor_cost_percent", 100)
    for k in ("exchange_window_days", "exchange_offline_limit", "exchange_cash_limit"):
        set_setting(k, None)            # the defaults: 14 days, 5 per shift, 500
    PA = as_user(OWNER, lambda: make_profile("PA", WA, [U["cashier"], U["cashier2"], U["mgr_a"]], walkin))
    PB = as_user(OWNER, lambda: make_profile("PB", WB, [U["cashier_b"]], walkin))
    group = frappe.get_all("Item Group", filters={"is_group": 0}, pluck="name", limit=1)[0]
    I1, I2, I3, I4, I5 = make_item("I1", group, 100), make_item("I2", group, 150), make_item("I3", group, 60), make_item("I4", group, 90), make_item("I5", group, 120)
    IF = make_item("IF", group, 100, cost=95)
    receive(WA, [(I1, 40), (I2, 60), (I3, 40), (I4, 40), (I5, 20)])
    receive(WA, [(IF, 20)], cost=95)
    receive(WB, [(I1, 10)])
    frappe.db.commit()
    SH = open_shift(U["cashier"], PA)
    open_shift(U["cashier_b"], PB)
    GC = P._payment_account("Gift Card", COMPANY)
    CASH = P._payment_account("Cash", COMPANY)
    roles_before = sorted(frappe.get_roles(U["cashier"]))
    _info(f"branches A={WA} B={WB} owner={'designated' if OW.owner_account() else 'Administrator'} shift={SH}")

    def ln(item, qty=1, pct=0):
        return {"item_code": item, "qty": qty, "discount_percentage": pct}

    def sell(items, pay, profile=None, user=None, cust=None, gift=None, pay_mode="Cash"):
        p = {"client_uuid": str(uuid.uuid4()), "pos_profile": profile or PA, "items": items,
             "payments": [{"mode_of_payment": pay_mode, "amount": pay}] if pay is not None else []}
        if cust:
            p["customer"] = cust
        if gift:
            p["gift_card"] = gift
        r = as_user(user or U["cashier"], lambda: P.submit_invoice(json.dumps(p)))
        frappe.db.commit()
        return r["invoice"]

    def rows(inv):
        return frappe.get_all("Sales Invoice Item", filters={"parent": inv}, fields=["name", "item_code", "qty", "rate", "net_amount"], order_by="idx asc")

    def exch(orig, back, items, pay=None, user=None, profile=None, xid=None, **extra):
        p = {"client_uuid": xid or str(uuid.uuid4()), "pos_profile": profile or PA, "original_invoice": orig, "return_lines": back, "items": items,
             "payments": [{"mode_of_payment": "Cash", "amount": pay}] if pay else []}
        p.update(extra)
        r = as_user(user or U["cashier"], lambda: EX.submit_exchange(json.dumps(p)))
        frappe.db.commit()
        return r

    def offline_entry(orig, back, items, pay=None, **extra):
        e = {"kind": "exchange", "offline": 1, "offline_created_at": str(now_datetime())[:19], "client_uuid": str(uuid.uuid4()), "pos_profile": PA,
             "original_invoice": orig, "return_lines": back, "items": items, "payments": [{"mode_of_payment": "Cash", "amount": pay}] if pay else []}
        e.update(extra)
        return e

    def sync(entries):
        r = as_user(U["cashier"], lambda: P.sync_offline(json.dumps(entries)))
        frappe.db.commit()
        return {x["client_uuid"]: x for x in r["results"]}

    def sle(voucher):
        return {(r[0], r[1]): flt(r[2]) for r in frappe.db.sql("""select item_code, warehouse, sum(actual_qty) from `tabStock Ledger Entry`
            where voucher_no=%s and is_cancelled=0 group by item_code, warehouse""", (voucher,))}

    def gl(vouchers):
        out = {}
        for acc, dr, cr in frappe.db.sql("""select account, sum(debit), sum(credit) from `tabGL Entry` where voucher_no in %s and is_cancelled=0
                                          group by account""", (tuple(vouchers),)):
            out[acc] = flt(flt(dr) - flt(cr), 2)
        return out

    def balanced(voucher):
        d, c = frappe.db.sql("select sum(debit), sum(credit) from `tabGL Entry` where voucher_no=%s and is_cancelled=0", (voucher,))[0]
        return abs(flt(d) - flt(c)) < 0.01 and flt(d) > 0

    def pays(inv):
        return {p.mode_of_payment: flt(p.amount) for p in frappe.get_all("Sales Invoice Payment", filters={"parent": inv}, fields=["mode_of_payment", "amount"])}

    def card_balance(cust):
        rows_ = frappe.db.sql("select balance from `tabPARIS Gift Card` where customer=%s and name like 'SC-%%'", (cust,))
        return flt(rows_[0][0]) if rows_ else 0.0

    def returns_of(inv):
        return frappe.get_all("Sales Invoice", filters={"return_against": inv, "docstatus": 1}, pluck="name")

    # ---------------------------------------------------------------- A: equal exchange, the piece at the price paid (line discount 10 %)
    S1 = sell([ln(I1, 2, pct=10)], 180, cust=C)
    r1 = rows(S1)[0]
    XA = str(uuid.uuid4())
    ra = exch(S1, [{"row": r1.name, "qty": 1}], [ln(I4)], xid=XA)
    check("discount_on_original_counted", lambda: (ra["returned_value"] == 90 and ra["new_total"] == 90 and ra["paid_in"] == 0, json.dumps(ra)[:300]))
    check("equal_linked_by_one_exchange_id", lambda: (frappe.db.get_value("Sales Invoice", ra["return_invoice"], "paris_client_uuid") == XA + ":XR"
                                                      and frappe.db.get_value("Sales Invoice", ra["sale_invoice"], "paris_client_uuid") == XA + ":XS"
                                                      and frappe.db.get_value("Sales Invoice", ra["return_invoice"], "return_against") == S1, ""))
    check("equal_stock_in_and_out", lambda: (sle(ra["return_invoice"]) == {(I1, WA): 1.0} and sle(ra["sale_invoice"]) == {(I4, WA): -1.0},
                                             f"{sle(ra['return_invoice'])} {sle(ra['sale_invoice'])}"))
    g = gl([ra["return_invoice"], ra["sale_invoice"]])
    check("equal_ledger_card_nets_zero_no_cash", lambda: (abs(g.get(GC, 0)) < 0.01 and CASH not in g and balanced(ra["return_invoice"]) and balanced(ra["sale_invoice"]),
                                                         json.dumps(g)))
    check("equal_no_money_out", lambda: (pays(ra["return_invoice"]) == {"Gift Card": -90.0} and pays(ra["sale_invoice"]).get("Gift Card") == 90
                                         and all(v >= 0 for v in pays(ra["sale_invoice"]).values()), f"{pays(ra['return_invoice'])} {pays(ra['sale_invoice'])}"))
    check("exchange_logged", lambda: bool(frappe.db.exists("PARIS Audit Log", {"event": "exchange", "reference_name": ra["sale_invoice"], "creation": [">=", T0]})))
    check("online_retry_idempotent", lambda: (lambda r: (r["status"] == "duplicate" and r["return_invoice"] == ra["return_invoice"] and r["sale_invoice"] == ra["sale_invoice"]
                                                         and frappe.db.count("Sales Invoice", {"paris_client_uuid": ["like", XA + "%"]}) == 2, r["status"]))(
        exch(S1, [{"row": r1.name, "qty": 1}], [ln(I4)], xid=XA)))
    check("cashier_blind_in_answer", lambda: (not [k for k in json.dumps(ra).lower().split('"') if any(w in k for w in ("stock", "expected", "cost", "valuation"))], ""))

    # ---------------------------------------------------------------- B: higher, the difference paid in
    rb = exch(S1, [{"row": r1.name, "qty": 1}], [ln(I2)], pay=60)
    check("higher_difference_paid_in", lambda: (rb["paid_in"] == 60 and pays(rb["sale_invoice"]) == {"Gift Card": 90.0, "Cash": 60.0}
                                                and pays(rb["return_invoice"]) == {"Gift Card": -90.0}, f"{rb} {pays(rb['sale_invoice'])}"))
    check("higher_ledger", lambda: (lambda g2: (abs(g2.get(GC, 0)) < 0.01 and abs(g2.get(CASH, 0) - 60) < 0.01, json.dumps(g2)))(gl([rb["return_invoice"], rb["sale_invoice"]])))
    S2 = sell([ln(I2)], 150, cust=C)
    check("higher_underpaid_refused", lambda: refused(lambda: exch(S2, [{"item_code": I2, "qty": 1}], [ln(I2), ln(I3)], pay=20)))
    check("higher_underpaid_nothing_posted", lambda: (returns_of(S2) == [], str(returns_of(S2))))

    # ---------------------------------------------------------------- C..G: refused at once online
    check("already_exchanged_refused", lambda: refused(lambda: exch(S1, [{"row": r1.name, "qty": 1}], [ln(I4)]), "ALREADY_RETURNED"))
    check("return_after_exchange_refused", lambda: refused(lambda: as_user(U["cashier"], lambda: P.submit_return(json.dumps(
        {"client_uuid": str(uuid.uuid4()), "pos_profile": PA, "original_invoice": S1, "lines": [{"row": r1.name, "qty": 1}]}))), "RETURN_QTY"))
    check("unknown_invoice_refused", lambda: refused(lambda: exch("ACC-SINV-NOPE-" + TAG, [{"item_code": I1, "qty": 1}], [ln(I4)]), "EXCHANGE_UNKNOWN_INVOICE"))
    check("item_not_on_invoice_refused", lambda: refused(lambda: exch(S2, [{"item_code": I1, "qty": 1}], [ln(I2)]), "ITEM_NOT_ON_INVOICE"))
    check("row_of_another_invoice_refused", lambda: refused(lambda: exch(S2, [{"row": r1.name, "qty": 1}], [ln(I2)]), "ITEM_NOT_ON_INVOICE"))
    SB = sell([ln(I1)], 100, profile=PB, user=U["cashier_b"])
    check("other_branch_sale_refused", lambda: refused(lambda: exch(SB, [{"item_code": I1, "qty": 1}], [ln(I1)]), "EXCHANGE_OTHER_BRANCH"))
    check("other_branch_till_refused", lambda: refused(lambda: exch(S2, [{"item_code": I2, "qty": 1}], [ln(I2)], user=U["cashier_b"]), "PERMISSION"))
    S3 = sell([ln(I2)], 150, cust=C)
    frappe.db.set_value("Sales Invoice", S3, "posting_date", add_days(nowdate(), -20), update_modified=False)
    frappe.db.commit()
    check("past_window_refused", lambda: refused(lambda: exch(S3, [{"item_code": I2, "qty": 1}], [ln(I2)]), "EXCHANGE_WINDOW"))
    check("past_window_lookup", lambda: (as_user(U["cashier"], lambda: EX.exchange_lookup(PA, S3))["within_window"] is False, ""))
    look = as_user(U["cashier"], lambda: EX.exchange_lookup(PA, S2))
    check("lookup_blind", lambda: (all(set(x) == {"row", "item_code", "item_name", "qty", "returnable_qty", "piece"} for x in look["lines"]) and look["lines"][0]["piece"] == 150,
                                   json.dumps(look)[:200]))
    check("forged_negative_payment_refused", lambda: refused(lambda: as_user(U["cashier"], lambda: EX.submit_exchange(json.dumps(
        {"client_uuid": str(uuid.uuid4()), "pos_profile": PA, "original_invoice": S2, "return_lines": [{"item_code": I2, "qty": 1}], "items": [ln(I3)],
         "payments": [{"mode_of_payment": "Cash", "amount": -90}]}))), "NO_CASH_OUT"))

    # ---------------------------------------------------------------- M: the owner's floor and the caps hold on the new pieces
    check("floor_holds_on_new_lines", lambda: refused(lambda: exch(S2, [{"item_code": I2, "qty": 1}], [ln(IF, 2, pct=10)], pay=30), "DISCOUNT_BELOW_FLOOR"))
    check("discount_cap_holds_on_new_lines", lambda: (lambda r: (r[0] and any(c in r[1] for c in ("DISCOUNT_OVER_LIMIT", "APPROVAL_NEEDED", "DISCOUNT_REASON_REQUIRED")), r[1]))(
        refused(lambda: exch(S2, [{"item_code": I2, "qty": 1}], [ln(I5, 2, pct=40)]))))
    check("refusals_left_nothing", lambda: (returns_of(S2) == [], str(returns_of(S2))))

    # ---------------------------------------------------------------- H: cheaper, store credit (the default)
    rh = exch(S2, [{"item_code": I2, "qty": 1}], [ln(I3)])
    check("lower_store_credit_default", lambda: (rh["store_credit"] == 90 and rh["cash_back"] == 0 and rh["store_credit_balance"] == 90 and card_balance(C) == 90,
                                                 json.dumps(rh)[:300]))
    check("lower_store_credit_ledger", lambda: (lambda g3: (abs(g3.get(GC, 0) + 90) < 0.01 and CASH not in g3, json.dumps(g3)))(gl([rh["return_invoice"], rh["sale_invoice"]])))
    check("lower_stock_in_and_out", lambda: (sle(rh["return_invoice"]) == {(I2, WA): 1.0} and sle(rh["sale_invoice"]) == {(I3, WA): -1.0}, ""))
    SC = rh["store_credit_card"]
    check("store_credit_balance_by_phone", lambda: (as_user(U["cashier"], lambda: EX.store_credit_balance(PA, PHONE)) == {"card_code": SC, "balance": 90.0}, ""))
    s_used = sell([ln(I3)], None, cust=C, gift={"card_code": SC, "amount": 60})
    check("store_credit_used_on_a_later_sale", lambda: (pays(s_used).get("Gift Card") == 60 and card_balance(C) == 30, f"{pays(s_used)} {card_balance(C)}"))
    check("store_credit_not_twice", lambda: refused(lambda: sell([ln(I3)], None, cust=C, gift={"card_code": SC, "amount": 60}), "GIFT_CARD_BALANCE"))
    check("store_credit_other_customer_refused", lambda: refused(lambda: sell([ln(I3)], 30, cust=C2, gift={"card_code": SC, "amount": 30}), "STORE_CREDIT_OTHER_CUSTOMER"))
    S5 = sell([ln(I2)], 150)
    check("store_credit_walkin_needs_phone", lambda: refused(lambda: exch(S5, [{"item_code": I2, "qty": 1}], [ln(I3)]), "STORE_CREDIT_PHONE_REQUIRED"))

    # ---------------------------------------------------------------- I, J: cheaper, cash under the return rules
    S6 = sell([ln(I2)], 150, cust=C)
    ri = exch(S6, [{"item_code": I2, "qty": 1}], [ln(I3)], settle="cash")
    check("cash_back_within_limit", lambda: (ri["cash_back"] == 90 and pays(ri["return_invoice"]) == {"Gift Card": -60.0, "Cash": -90.0} and card_balance(C) == 30,
                                             f"{ri} {pays(ri['return_invoice'])}"))
    check("cash_back_ledger_and_stock", lambda: (lambda g5: (abs(g5.get(CASH, 0) + 90) < 0.01 and abs(g5.get(GC, 0)) < 0.01 and sle(ri["return_invoice"]) == {(I2, WA): 1.0}
                                                             and sle(ri["sale_invoice"]) == {(I3, WA): -1.0}, json.dumps(g5)))(gl([ri["return_invoice"], ri["sale_invoice"]])))
    check("cash_back_logged", lambda: bool(frappe.db.exists("PARIS Audit Log", {"event": "exchange_cash_back", "reference_name": ri["return_invoice"]})))
    set_setting("exchange_cash_limit", 50)
    S7 = sell([ln(I2)], 150, cust=C)
    r7 = rows(S7)[0]
    check("cash_back_above_limit_needs_manager", lambda: refused(lambda: exch(S7, [{"row": r7.name, "qty": 1}], [ln(I3)], settle="cash"), "EXCHANGE_APPROVAL_REQUIRED"))
    ap = as_user(U["cashier"], lambda: EX.request_exchange_cash_approval(PA, S7, json.dumps([{"row": r7.name, "qty": 1}]), 90,
                                                                        "the customer wants cash, the new piece is cheaper"))
    frappe.db.commit()
    check("cashier_cannot_approve", lambda: refused(lambda: as_user(U["cashier"], lambda: P.decide_return_approval(ap["approval"], 1)), "PERMISSION"))
    check("pending_approval_refused", lambda: refused(lambda: exch(S7, [{"row": r7.name, "qty": 1}], [ln(I3)], settle="cash", approval=ap["approval"]), "APPROVAL_REQUIRED"))
    as_user(U["mgr_a"], lambda: P.decide_return_approval(ap["approval"], 1))
    frappe.db.commit()
    rj = exch(S7, [{"row": r7.name, "qty": 1}], [ln(I3)], settle="cash", approval=ap["approval"])
    check("cash_back_with_manager_approval", lambda: (rj["cash_back"] == 90 and frappe.db.get_value("PARIS Return Approval", ap["approval"], "status") == "Used", json.dumps(rj)[:200]))
    check("approval_single_use", lambda: refused(lambda: as_user(U["cashier"], lambda: P.submit_return(json.dumps(
        {"client_uuid": str(uuid.uuid4()), "pos_profile": PA, "original_invoice": S7, "lines": [{"row": r7.name, "qty": 1}], "approval": ap["approval"]}))), "APPROVAL_USED"))
    S8 = sell([ln(I2)], 150, cust=C)
    r8 = rows(S8)[0]
    ap8 = as_user(U["cashier"], lambda: EX.request_exchange_cash_approval(PA, S8, json.dumps([{"row": r8.name, "qty": 1}]), 90, "customer asks for the money back in cash"))
    frappe.db.commit()
    as_user(U["mgr_a"], lambda: P.decide_return_approval(ap8["approval"], 1))
    frappe.db.commit()
    check("exchange_approval_is_not_a_return_approval", lambda: refused(lambda: as_user(U["cashier"], lambda: P.submit_return(json.dumps(
        {"client_uuid": str(uuid.uuid4()), "pos_profile": PA, "original_invoice": S8, "lines": [{"row": r8.name, "qty": 1}], "approval": ap8["approval"],
         "refund_mode": "Cash"})))))
    S16 = sell([ln(I2)], 150, cust=C)
    check("approval_bound_to_its_sale", lambda: refused(lambda: exch(S16, [{"item_code": I2, "qty": 1}], [ln(I3)], settle="cash", approval=ap8["approval"]), "APPROVAL_INVALID"))
    set_setting("exchange_cash_limit", None)
    S9 = sell([ln(I2)], 120, cust=C, gift={"card_code": SC, "amount": 30})
    check("cash_back_of_a_card_paid_sale_refused", lambda: refused(lambda: exch(S9, [{"item_code": I2, "qty": 1}], [ln(I3)], settle="cash"), "EXCHANGE_CASH_NOT_CASH_SALE"))
    cl = frappe.get_doc("Customer", C)
    cl.append("credit_limits", {"company": COMPANY, "credit_limit": 5000})
    cl.paris_credit_limit_reason = f"TEST EXCH1 credit limit for the credit-sale exchange check of run {TAG}"
    cl.save(ignore_permissions=True)
    frappe.db.commit()
    S10 = sell([ln(I2)], 0, cust=C)
    # with a credit limit the sale path would accept an unpaid difference as credit: an exchange still refuses it (no credit on an exchange)
    check("higher_underpaid_credit_customer_refused", lambda: refused(lambda: exch(S16, [{"item_code": I2, "qty": 1}], [ln(I2), ln(I3)], pay=20), "EXCHANGE_UNPAID"))
    check("lower_on_a_credit_sale_refused", lambda: refused(lambda: exch(S10, [{"item_code": I2, "qty": 1}], [ln(I3)]), "EXCHANGE_LOWER_NOT_ALLOWED"))

    # ---------------------------------------------------------------- O: D-097 the owner's per-person rule
    def mk_rule():
        return frappe.get_doc({"doctype": "PARIS Permission Rule", "user": U["cashier2"], "action": "EXC-EXCHANGE", "decision": "Block",
                               "reason": f"TEST EXCH1 rule for run {TAG}"}).insert(ignore_permissions=True).name
    rn = as_user(OWNER, mk_rule)
    frappe.db.commit()
    rules.append(rn)
    check("owner_block_rule_holds", lambda: refused(lambda: exch(S8, [{"item_code": I2, "qty": 1}], [ln(I2)], user=U["cashier2"]), "PERMISSION"))

    # ---------------------------------------------------------------- P: offline
    S11 = sell([ln(I2)], 150, cust=C)
    E1 = offline_entry(S11, [{"item_code": I2, "qty": 1}], [ln(I2)])
    E2 = offline_entry(S11, [{"item_code": I2, "qty": 1}], [ln(I2)])      # a second device, the same piece
    res = sync([E1, E2])
    check("offline_two_devices_one_posted", lambda: (res[E1["client_uuid"]]["status"] == "created" and res[E2["client_uuid"]]["status"] == "review"
                                                     and res[E2["client_uuid"]]["code"] == "ALREADY_RETURNED" and len(returns_of(S11)) == 1, json.dumps(res)[:400]))
    i2 = res[E2["client_uuid"]]["issue"]
    check("offline_flagged_issue", lambda: (frappe.db.get_value("PARIS Sync Issue", i2, "issue_type") == "Exchange" and frappe.db.get_value("PARIS Sync Issue", i2, "status") == "Open", i2))
    check("offline_flagged_review_draft", lambda: (lambda d: (bool(d) and frappe.db.get_value("Sales Invoice", d, "docstatus") == 0, str(d)))(res[E2["client_uuid"]]["invoice"]))
    check("offline_flagged_logged_for_branch", lambda: bool(frappe.db.exists("PARIS Audit Log", {"event": "exchange_sync_flagged", "reference_name": i2, "branch": WA})))
    res2 = sync([E1, E2])
    check("offline_sync_twice_idempotent", lambda: (res2[E1["client_uuid"]]["status"] == "duplicate" and res2[E1["client_uuid"]]["invoice"] == res[E1["client_uuid"]]["invoice"]
                                                    and res2[E2["client_uuid"]]["issue"] == i2 and len(returns_of(S11)) == 1
                                                    and frappe.db.count("PARIS Sync Issue", {"client_uuid": E2["client_uuid"]}) == 1, json.dumps(res2)[:300]))
    e1r = res[E1["client_uuid"]]
    check("offline_stock_in_and_out", lambda: (sle(e1r["return_invoice"]) == {(I2, WA): 1.0} and sle(e1r["invoice"]) == {(I2, WA): -1.0}, ""))
    check("offline_ledger_card_nets_zero", lambda: (lambda g4: (abs(g4.get(GC, 0)) < 0.01 and CASH not in g4, json.dumps(g4)))(gl([e1r["return_invoice"], e1r["invoice"]])))
    S12 = sell([ln(I2)], 150, cust=C)
    E3 = offline_entry(S12, [{"item_code": I2, "qty": 1}], [ln(I3)])
    E4 = offline_entry(S12, [{"item_code": I2, "qty": 1}], [ln(I2)], settle="cash")
    E5 = offline_entry(S12, [{"item_code": I2, "qty": 1}], [ln(I3)])
    E5["payments"] = [{"mode_of_payment": "Cash", "amount": -90}]
    E6 = offline_entry("ACC-SINV-NOPE-" + TAG, [{"item_code": I2, "qty": 1}], [ln(I2)])
    E7 = offline_entry(S3, [{"item_code": I2, "qty": 1}], [ln(I2)])
    res3 = sync([E3, E4, E5, E6, E7])
    for key, e, want in (("offline_lower_flagged", E3, "EXCHANGE_LOWER_OFFLINE"), ("offline_forged_cash_back_flagged", E4, "NO_CASH_OUT_OFFLINE"),
                         ("offline_forged_negative_payment_flagged", E5, "NO_CASH_OUT"), ("offline_unknown_invoice_flagged", E6, "EXCHANGE_UNKNOWN_INVOICE"),
                         ("offline_past_window_flagged", E7, "EXCHANGE_WINDOW")):
        check(key, lambda e=e, want=want: (res3[e["client_uuid"]]["status"] == "review" and res3[e["client_uuid"]]["code"] == want
                                           and bool(frappe.db.exists("PARIS Sync Issue", {"client_uuid": e["client_uuid"], "issue_type": "Exchange"})),
                                           json.dumps(res3[e["client_uuid"]])[:200]))
    check("offline_no_cash_out_anywhere", lambda: (returns_of(S12) == [] and not frappe.db.sql("""select p.name from `tabSales Invoice Payment` p
        join `tabSales Invoice` s on s.name=p.parent where s.docstatus=1 and s.is_return=0 and p.amount < 0 and s.pos_profile=%s""", (PA,)), str(returns_of(S12))))
    # the limit per shift: one offline exchange is posted so far (E1); a limit of 2 lets one more through
    set_setting("exchange_offline_limit", 2)
    S13 = sell([ln(I2, 2)], 300, cust=C)
    E8 = offline_entry(S13, [{"item_code": I2, "qty": 1}], [ln(I2)])
    E9 = offline_entry(S13, [{"item_code": I2, "qty": 1}], [ln(I2)])
    res4 = sync([E8, E9])
    check("offline_limit_per_shift", lambda: (res4[E8["client_uuid"]]["status"] == "created" and res4[E9["client_uuid"]]["code"] == "EXCHANGE_OFFLINE_LIMIT", json.dumps(res4)[:300]))
    set_setting("exchange_offline_limit", None)
    check("offline_limit_default_5", lambda: (EX.settings()["offline_limit"] == 5 and EX.settings()["window_days"] == 14 and EX.settings()["cash_limit"] == 500, json.dumps(EX.settings())))
    # an online exchange that says "offline" is still judged online (only sync_offline posts an offline exchange)
    S15 = sell([ln(I2)], 150, cust=C)
    r15 = exch(S15, [{"item_code": I2, "qty": 1}], [ln(I3)], settle="cash", offline=1, offline_created_at="2020-01-01 00:00:00")
    check("online_payload_offline_flag_ignored", lambda: (r15["cash_back"] == 90 and not frappe.db.get_value("Sales Invoice", r15["return_invoice"], "paris_offline_created_at"),
                                                          json.dumps(r15)[:200]))
    # a gift card in an exchange payload is ignored: the new sale is paid only by the exchange value and the payments
    S14 = sell([ln(I2)], 150, cust=C)
    bal14 = card_balance(C)
    r14 = exch(S14, [{"item_code": I2, "qty": 1}], [ln(I2), ln(I3)], pay=60, gift_card={"card_code": SC, "amount": 60})
    check("forged_gift_card_in_payload_ignored", lambda: (pays(r14["sale_invoice"]) == {"Gift Card": 150.0, "Cash": 60.0} and card_balance(C) == bal14,
                                                          f"{pays(r14['sale_invoice'])} {card_balance(C)} {bal14}"))

    # ---------------------------------------------------------------- two devices at the SAME moment over HTTP (row lock), and one batch sent twice at once
    base_url = _find_base()
    if not base_url:
        _out("http_concurrency", False, "no HTTP route to the site from the console")
    else:
        import threading
        set_setting("exchange_offline_limit", 50)

        def race(entries):
            sessions = [_web(base_url, U["cashier"]) for _ in entries]
            gate, out = threading.Barrier(len(entries)), [None] * len(entries)

            def go(i):
                gate.wait()
                r = sessions[i].post(base_url + "/api/method/paris_erp.api.pos.sync_offline", data={"batch": json.dumps([entries[i]])}, timeout=180)
                try:
                    out[i] = (r.json().get("message") or {}).get("results", [{}])[0]
                except Exception:  # noqa: BLE001
                    out[i] = {"status": f"http {r.status_code}", "text": r.text[:200]}
            ts = [threading.Thread(target=go, args=(i,)) for i in range(len(entries))]
            [t.start() for t in ts]
            [t.join() for t in ts]
            frappe.db.commit()
            return out
        S17 = sell([ln(I2)], 150, cust=C)
        got = race([offline_entry(S17, [{"item_code": I2, "qty": 1}], [ln(I2)]), offline_entry(S17, [{"item_code": I2, "qty": 1}], [ln(I2)])])
        st = sorted(x.get("status") for x in got)
        check("http_two_devices_same_piece_at_once", lambda: (len(returns_of(S17)) == 1 and st.count("created") == 1 and any(x in st for x in ("review", "retry")),
                                                              str([(x.get("status"), x.get("code")) for x in got])))
        S18 = sell([ln(I2)], 150, cust=C)
        same = offline_entry(S18, [{"item_code": I2, "qty": 1}], [ln(I2)])
        got2 = race([same, same])
        st2 = sorted(x.get("status") for x in got2)
        check("http_same_exchange_twice_at_once", lambda: (len(returns_of(S18)) == 1 and st2.count("created") == 1 and all(x in ("created", "duplicate", "retry") for x in st2)
                                                           and frappe.db.count("Sales Invoice", {"paris_client_uuid": ["like", same["client_uuid"] + "%"], "docstatus": 1}) == 2,
                                                           str([(x.get("status"), x.get("code"), x.get("invoice"), x.get("return_invoice"), (x.get("exchange") or {}).get("status")) for x in got2])))
        set_setting("exchange_offline_limit", None)

    # ---------------------------------------------------------------- the branch manager's review list and the owner's exceptions
    rep = as_user(U["mgr_a"], lambda: get_daily_report(nowdate(), WA))
    codes = [a["code"] for b in rep["branches"] for a in b["alerts"]]
    check("branch_manager_daily_report_shows_flagged", lambda: ("EVENT_exchange_sync_flagged" in codes, str(codes)[:200]))
    mine = as_user(U["mgr_a"], lambda: frappe.get_list("PARIS Sync Issue", filters={"client_uuid": E2["client_uuid"]}, pluck="name"))
    check("branch_manager_sees_the_issue", lambda: (mine == [i2], str(mine)))
    # the owner's exceptions of the day, which also hold today's permission_rule row ("after" is the decision text): EXCH-1 found that such a
    # row made the whole report fail (AttributeError); fixed in exceptions_report._after_amount
    check("owner_exceptions_show_flagged", lambda: (lambda rows_: (len(rows_) >= 6, str(len(rows_))))(
        [r for r in XR.collect(nowdate()) if r.get("event") == "exchange_sync_flagged"]))
    check("owner_exceptions_survive_a_permission_rule_row", lambda: (lambda rows_: (bool(rows_) and rows_[0]["amount"] is None, str(rows_[:1])[:160]))(
        [r for r in XR.collect(nowdate()) if r.get("event") == "permission_rule" and r.get("reference_name") == rn]))

    # every audit row EXCH-1 wrote in this run is a complete row of the owner's exceptions report (review 5 N03 / audit H02): employee,
    # branch, transaction, action, before, after, reason and timestamp, for each of its events (exchange, exchange_cash_back, exchange_sync_flagged)
    EV = ("exchange", "exchange_cash_back", "exchange_sync_flagged")
    mine = set(frappe.get_all("PARIS Audit Log", filters={"event": ["in", EV], "creation": [">=", T0], "user": ["in", list(U.values())]}, pluck="name"))
    xrows = [r for r in XR.collect(nowdate()) if r.get("log") in mine]
    need = ("employee", "event", "action", "transaction", "before", "after", "timestamp", "reason", "branch")
    gaps = [(r["event"], r["log"], [k for k in need if r.get(k) in (None, "", {})]) for r in xrows]
    gaps = [g for g in gaps if g[2]]
    check("owner_report_has_every_exch1_row", lambda: (len(xrows) == len(mine) and {r["event"] for r in xrows} == set(EV), f"{len(xrows)}/{len(mine)} {sorted({r['event'] for r in xrows})}"))
    check("owner_report_exch1_rows_complete", lambda: (bool(xrows) and not gaps, str(gaps[:6])[:400]))

    # ---------------------------------------------------------------- the cashier stays blind and gains nothing
    def gift_list():
        return frappe.get_list("PARIS Gift Card", pluck="name")
    check("cashier_cannot_list_store_credit", lambda: (lambda r: (r[0] or r[1] == "[]", r[1]))(_list_or_refused(lambda: as_user(U["cashier"], gift_list))))
    check("cashier_roles_unchanged", lambda: (sorted(frappe.get_roles(U["cashier"])) == roles_before, str(frappe.get_roles(U["cashier"]))))
    boot = as_user(U["cashier"], lambda: P.bootstrap(PA))
    check("bootstrap_exchange_info", lambda: (boot["profile"]["exchange"] == {"window_days": 14, "offline_limit": 5, "settles": ["store_credit", "cash"]},
                                              json.dumps(boot["profile"]["exchange"])))
    _info(f"sales {S1} {S2} {S11}; exchanges {ra['sale_invoice']} {rh['sale_invoice']}; started {T0}")


def _find_base():
    import requests
    hdr = {"X-Frappe-Site-Name": frappe.local.site, "Host": frappe.local.site}
    for b in ("http://127.0.0.1:8000", "http://backend:8000", "http://frontend:8080", "http://localhost:8080"):
        try:
            r = requests.get(b + "/api/method/ping", headers=hdr, timeout=15)
            if r.status_code == 200 and "pong" in r.text:
                return b
        except Exception:  # noqa: BLE001
            continue
    return None


def _web(base, user):
    import requests
    s = requests.Session()
    s.headers.update({"X-Frappe-Site-Name": frappe.local.site, "Host": frappe.local.site, "Accept": "application/json"})
    s.post(base + "/api/method/login", data={"usr": user, "pwd": PASSWORDS[user]}, timeout=60)
    return s


def _list_or_refused(fn):
    try:
        r = fn()
    except frappe.PermissionError as e:
        frappe.db.rollback()
        return True, _err(e)[:120]
    return False, json.dumps(r)


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_exch1_runtime", "exec"), {"__name__": "__paris_exch1__"})

print("INFO paris_exch1 end of script", flush=True)
