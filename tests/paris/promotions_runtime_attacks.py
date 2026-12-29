"""D-146 automatic promotions at the till on a real site (fake data only; only CHECK / INFO lines). What must hold (CHECK paris_promotions
<name>=PASS|FAIL): only the owner makes a promotion (with a reason, logged); the till's prices are the promotion's on its days, in its branch
only, the biggest of several; a sale is charged it without any approval though it is above the cashier's cap, and the line keeps the
promotion and the regular price; a cashier discount on top is measured on the promotion price; an item whose promotion price is under its
floor stays at its regular price; a started promotion is locked, never deleted, and ends by its last day (not before today); a promotion that
has not started yet does not apply. Script shape: one raw string run by exec() in a fresh namespace."""
SRC = r'''
import json
import secrets
import uuid

import frappe
import frappe.client  # noqa: F401
from frappe.utils import add_days, flt, nowdate

SYS = "paris_promotions"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)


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


PASSWORDS = {}      # the manager's password is kept for setting his approval PIN (fixture only; nothing printed)


def make_user(key, roles):
    email = f"prm.{key}.{TAG}@example.com"
    pwd = "T-" + secrets.token_hex(10) + "-Aa9!"
    PASSWORDS[email] = pwd
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"PRM {key}", "send_welcome_email": 0, "new_password": pwd})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_warehouse(key):
    w = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"PRM {key} {TAG}", "company": COMPANY})
    w.insert(ignore_permissions=True)
    return w.name


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST PRM {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST PRM campaigns profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def make_group(key):
    parent = frappe.get_all("Item Group", filters={"is_group": 1}, pluck="name", order_by="lft asc", limit=1)[0]
    g = frappe.get_doc({"doctype": "Item Group", "item_group_name": f"TEST PRM {key} {TAG}", "parent_item_group": parent, "is_group": 0})
    g.insert(ignore_permissions=True)
    return g.name


def make_item(key, group, price=100, cost=50):
    code = f"TEST-PRM-{key}-{TAG}"
    frappe.get_doc({"doctype": "Item", "item_code": code, "item_name": code, "item_group": group, "stock_uom": "Nos", "is_stock_item": 1,
                    "valuation_rate": cost}).insert(ignore_permissions=True)
    frappe.get_doc({"doctype": "Item Price", "item_code": code, "price_list": "TEST RETAIL", "price_list_rate": price}).insert(ignore_permissions=True)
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


def phone():
    return "010" + "".join(str(secrets.randbelow(10)) for _ in range(8))


def make_customer(key, base, mobile=None, opt_out=0, birthday=None):
    c = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST PRM {key} {TAG}", "customer_type": "Individual", "customer_group": base.customer_group,
                        "territory": base.territory, "paris_mobile": mobile or phone(), "paris_marketing_opt_out": opt_out, "paris_birthday": birthday})
    c.insert(ignore_permissions=True)
    return c.name


def history(customer, item, wh, days_ago=5, qty=1, rate=100):
    day = add_days(nowdate(), -days_ago)
    si = frappe.get_doc({"doctype": "Sales Invoice", "company": COMPANY, "customer": customer, "set_posting_time": 1, "posting_date": day, "due_date": day,
                         "selling_price_list": "TEST RETAIL", "update_stock": 0, "set_warehouse": wh,
                         "items": [{"item_code": item, "qty": qty, "rate": rate, "price_list_rate": rate, "warehouse": wh}]})
    from paris_erp import pos_guard
    with pos_guard.cashier_api():
        si.insert(ignore_permissions=True)
        si.submit()
    return si.name


def rule(owner_user, user, action, decision, branch=None):
    def mk():
        r = frappe.get_doc({"doctype": "PARIS Permission Rule", "user": user, "action": action, "decision": decision, "branch": branch,
                            "reason": f"TEST PRM rule for run {TAG} ({action} {decision})"})
        try:
            r.insert(ignore_permissions=True)
        except Exception as e:  # noqa: BLE001
            if not branch or "NOT_HIS_BRANCH" not in str(e):
                raise
            # paris-lab merge (D-072 reason): D-118 (Michael, 15 Dec) refuses a rule for a branch the person does not work in. The refusal is
            # recorded as a check; the row is then written directly, as one made before D-118 would exist, so every check below still proves
            # that such a rule opens nothing (defence in depth, unchanged).
            _out(f"d118_refused_{action}_{branch}".replace(" ", "_"), True, str(e)[:90])
            if not r.name:
                r.name = frappe.generate_hash(length=10)
            r.db_insert()
        return r.name
    n = as_user(owner_user, mk)
    frappe.db.commit()
    return n


def drop_rule(owner_user, name):
    as_user(owner_user, lambda: frappe.delete_doc("PARIS Permission Rule", name, ignore_permissions=True))
    frappe.db.commit()


def _floor_setting(value):
    frappe.db.sql("delete from `tabSingles` where doctype='PARIS Settings' and field='discount_floor_cost_percent'")
    if value is not None:
        frappe.db.sql("insert into `tabSingles` (doctype, field, value) values ('PARIS Settings', 'discount_floor_cost_percent', %s)", (str(value),))
    frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
    frappe.db.commit()


def run():
    from paris_erp import access_control as AC
    st0 = AC._stepup_needed
    raw = frappe.db.sql("select value from `tabSingles` where doctype='PARIS Settings' and field='discount_floor_cost_percent'")
    _floor_setting(100)                 # the floor is the cost itself for this run (review 29 Dec, finding 13); restored below
    try:
        _run()
    finally:
        frappe.db.rollback()
        frappe.set_user("Administrator")
        AC._stepup_needed = st0
        _floor_setting(raw[0][0] if raw else None)
        _info("floor setting restored")


def _run():
    from paris_erp import access_control as AC
    from paris_erp import owner as OW
    from paris_erp.api import pos as P
    frappe.set_user("Administrator")
    AC._stepup_needed = lambda: False          # the owner's step-up code is entered
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    walk = make_customer("WALKIN", base)
    WA, WB = make_warehouse("WA"), make_warehouse("WB")
    U = {"cashier": make_user("cash", ["PARIS Cashier"]), "cashier_b": make_user("cashb", ["PARIS Cashier"]), "sysmgr": make_user("sys", ["System Manager"])}
    OWNER = OW.owner_account() or "Administrator"
    PA = as_user(OWNER, lambda: make_profile("PA", WA, [U["cashier"]], walk))
    # D-072: D-032 refuses a System Manager on a till's user list, so the second till gets its own cashier; the System Manager stays off the tills
    as_user(OWNER, lambda: make_profile("PB", WB, [U["cashier_b"]], walk))
    G1, G2 = make_group("JACKETS"), make_group("DRESSES")
    I1, I2, I3, IF = make_item("I1", G1), make_item("I2", G2), make_item("I3", G2), make_item("IF", G1, price=100, cost=95)
    receive(WA, [(I1, 20), (I2, 20), (I3, 20)])
    receive(WA, [(IF, 10)], cost=95)
    open_shift(U["cashier"], PA)
    frappe.db.commit()
    today = nowdate()

    def promo(user, **kw):
        v = {"doctype": "PARIS Promotion", "title": f"TEST PRM {TAG} {secrets.token_hex(2)}", "enabled": 1, "percent": 30, "valid_from": today,
             "valid_until": str(add_days(today, 7)), "reason": f"TEST PRM {TAG} a winter offer for the run {secrets.token_hex(2)}"}
        v.update(kw)
        return as_user(user, lambda: frappe.get_doc(v).insert().name)

    before_any = frappe.utils.now()
    check("a_system_manager_cannot_make_a_promotion", lambda: refused(lambda: promo(U["sysmgr"], item_groups=[{"item_group": G1}]), "OWNER_ONLY"))
    PJ = promo(OWNER, item_groups=[{"item_group": G1}], branch=WA)
    PI = promo(OWNER, percent=40, items=[{"item_code": I2}])
    promo(OWNER, percent=50, items=[{"item_code": I3}], branch=WB)
    PL = promo(OWNER, percent=60, items=[{"item_code": I3}], valid_from=str(add_days(today, 1)), valid_until=str(add_days(today, 3)))
    frappe.db.commit()
    check("the_promotion_is_logged", lambda: bool(frappe.get_all("PARIS Audit Log", filters={"event": "promotion_change", "reference_name": PJ}, limit=1)))
    boot = as_user(U["cashier"], lambda: P.bootstrap(PA))
    by = {r["item_code"]: r for r in boot["items"]}
    check("the_till_shows_the_promotion_price", lambda: (by[I1]["price"] == 70 and by[I1]["regular_price"] == 100 and by[I1]["promotion"] == PJ, str(by.get(I1))[:200]))
    check("the_item_promotion_applies", lambda: (by[I2]["price"] == 60 and by[I2]["promotion"] == PI, str(by.get(I2))[:160]))
    check("another_branchs_and_a_later_promotion_do_not_apply", lambda: (by[I3]["price"] == 100 and not by[I3].get("promotion"), str(by.get(I3))[:160]))
    check("under_the_floor_the_regular_price_stays", lambda: (by[IF]["price"] == 100 and not by[IF].get("promotion"), str(by.get(IF))[:160]))
    check("the_floor_is_not_sent", lambda: ("95" not in json.dumps(by[IF]) and "floor" not in json.dumps(boot["items"][:5]).lower(), ""))
    prof = frappe.get_doc("POS Profile", PA)
    from paris_erp import promotions as PROMO
    then = PROMO.apply(prof, {I2: 100.0}, today, as_of=before_any)[0]
    check("an_offline_sale_made_before_a_promotion_existed_keeps_the_regular_price", lambda: (then.get(I2) == 100, str(then)))
    ch = PROMO.changed_codes(prof, before_any)
    check("a_till_reading_since_before_sees_the_promoted_items_again", lambda: (I1 in ch and I2 in ch and IF not in ch, str(sorted(ch))[:200]))
    got = as_user(U["sysmgr"], lambda: frappe.client.get("PARIS Promotion", PJ))
    # as_dict() keeps every field's key with no value for a field he may not read (second review, finding 3)
    check("nobody_reads_the_fixed_list_or_the_floor_note", lambda: (not got.get("eligible") and not got.get("under_floor_note"),
                                                                    f"{bool(got.get('eligible'))} {bool(got.get('under_floor_note'))}"))
    PJ2 = promo(OWNER, percent=35, items=[{"item_code": I1}])
    frappe.db.commit()
    by2 = {r["item_code"]: r for r in as_user(U["cashier"], lambda: P.bootstrap(PA))["items"]}
    check("the_biggest_promotion_only", lambda: (by2[I1]["price"] == 65 and by2[I1]["promotion"] == PJ2, str(by2.get(I1))[:160]))

    def sell(item, pay, disc=0):
        p = {"client_uuid": str(uuid.uuid4()), "pos_profile": PA, "items": [{"item_code": item, "qty": 1, "discount_percentage": disc}],
             "payments": [{"mode_of_payment": "Cash", "amount": pay}]}
        return as_user(U["cashier"], lambda: P.submit_invoice(json.dumps(p)))

    def sell_shown(item, shown, pay):
        p = {"client_uuid": str(uuid.uuid4()), "pos_profile": PA, "items": [{"item_code": item, "qty": 1, "discount_percentage": 0, "price": shown}],
             "payments": [{"mode_of_payment": "Cash", "amount": pay}]}
        return as_user(U["cashier"], lambda: P.submit_invoice(json.dumps(p)))

    check("a_screen_still_showing_the_regular_price_is_told_to_read_again", lambda: raises(lambda: sell_shown(I2, 100, 100), "PROMO_PRICE_CHANGED"))
    frappe.db.rollback()
    r = sell(I2, 60)
    name = r["invoice"]
    line = frappe.get_all("Sales Invoice Item", filters={"parent": name}, fields=["rate", "price_list_rate", "paris_promotion", "paris_regular_price"])
    head = frappe.db.get_value("Sales Invoice", name, ["grand_total", "paris_discount_approval"], as_dict=True)
    check("a_40_percent_promotion_sells_without_approval_above_the_15_percent_cap", lambda: (flt(head.grand_total) == 60 and not head.paris_discount_approval, str(head)))
    check("the_line_keeps_the_promotion_and_the_regular_price", lambda: (line and flt(line[0].rate) == 60 and line[0].paris_promotion == PI
                                                                         and flt(line[0].paris_regular_price) == 100, str(line)[:200]))
    r = sell(I2, 54, disc=10)
    nm = r["invoice"]
    check("a_cashier_discount_on_top_is_measured_on_the_promotion_price", lambda: (flt(frappe.db.get_value("Sales Invoice", nm, "grand_total")) == 54, str(r)[:160]))
    frappe.db.commit()

    def change(name, **kw):
        def go():
            d = frappe.get_doc("PARIS Promotion", name)
            d.update(kw)
            d.reason = f"TEST PRM {TAG} change of the offer {secrets.token_hex(2)}"
            d.save()
        return as_user(OWNER, go)

    check("a_started_promotion_is_locked", lambda: raises(lambda: change(PI, percent=10), "PROMO_LOCKED"))
    check("it_cannot_end_before_today", lambda: raises(lambda: change(PI, valid_until=str(add_days(today, -1))), "PROMO_PAST"))
    check("it_ends_tonight", lambda: (change(PI, valid_until=today) is None, ""))
    check("a_started_promotion_is_never_deleted", lambda: raises(lambda: as_user(OWNER, lambda: frappe.delete_doc("PARIS Promotion", PJ)), "PROMO_STARTED"))
    check("a_later_promotion_can_still_change", lambda: (change(PL, percent=20) is None, ""))
    check("a_non_owner_cannot_change_one", lambda: refused(lambda: as_user(U["sysmgr"], lambda: frappe.get_doc("PARIS Promotion", PL).save()), "OWNER_ONLY"))
    frappe.db.commit()

try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_promotions_runtime", "exec"), {"__name__": "__paris_promotions__"})

print("INFO paris_promotions end of script", flush=True)
