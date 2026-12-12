"""F37 (D-091, D-097, D-036) POS discounts on a real site: run in `bench --site frontend console` by paris-features.yml (fake data only: TEST users
with random passwords, TEST warehouses, items and POS profiles; only CHECK / INFO lines are printed; an unexpected error prints a FAIL line).
Checks: line discount as % and as a fixed amount, invoice discount as % and as an amount spread over the lines (one net price per piece, no ERPNext
document discount), a return refunds the piece's net price and ignores a discount in its payload; caps per role (% and amount, per line and per
invoice), the split-lines attack, offline sync (over the cap to review, within it posted); approval at the till by a manager's PIN (password to
set it, wrong PIN, lock after 5 wrong PINs, reason from the owner's list), approval by request (pending, other branch's manager, cashier, edit
after approval, another cashier, another till, single use, decided twice), no self-approval, the approver's own cap; the price floor (cost)
refused with a code that shows no cost, only the owner (or whom he allows: DISC-FLOOR-APPROVE) lifts it; D-097 DISC-GIVE Block / Ask; the owner's
reasons list and caps and floor (owner only, with a reason); direct writes to approvals and PINs; the daily report (branch scope, money shown or
not); list / document hooks, DocShare, Version rows; D-036 (Administrator / System Manager routes once an owner is designated).
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import json
import secrets
import uuid

import frappe
from frappe.utils import flt, now_datetime, nowdate

SYS = "paris_f37"
APPROVAL = "PARIS Discount Approval"
REASON = "PARIS Discount Reason"
PIN = "PARIS Approval PIN"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)
PASSWORDS = {}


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
        frappe.db.rollback()
        _out(name, False, _err(e))
        return False


def refused(fn, code=None):
    try:
        fn()
    except frappe.PermissionError as e:
        frappe.db.rollback()
        return (code is None or code in str(e)), _err(e)
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        return False, "not a PermissionError: " + _err(e)
    frappe.db.rollback()
    return False, "not refused"


def raises(fn, code=None):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        return (code is None or code in str(e)), _err(e)
    frappe.db.rollback()
    return False, "not refused"


def empty_or_refused(fn):
    try:
        r = fn()
    except frappe.PermissionError as e:
        frappe.db.rollback()
        return True, "refused: " + _err(e)[:80]
    return (not r), f"rows={len(r or [])}"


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
    email = f"f37.{key}.{TAG}@example.com"
    pwd = "T-" + secrets.token_hex(10) + "-Aa9!"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"F37 {key}", "send_welcome_email": 0, "new_password": pwd})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    PASSWORDS[email] = pwd
    return email


def make_warehouse(key):
    w = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"F37 {key} {TAG}", "company": COMPANY})
    w.insert(ignore_permissions=True)
    return w.name


CAPS = {"paris_max_discount_percent": 10, "paris_max_discount_percent_manager": 20, "paris_max_discount_amount_line": 15,
        "paris_max_discount_amount_line_manager": 60, "paris_max_discount_amount_invoice": 40, "paris_max_discount_amount_invoice_manager": 150}


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    doc = {"doctype": "POS Profile", "__newname": f"TEST F37 {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
           "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
           "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
           "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
           "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)], "paris_cash_move_cap": 503,
           "paris_limit_change_reason": f"TEST F37 discount profile {key} made for the runtime run {TAG}"}
    doc.update(CAPS)
    p = frappe.get_doc(doc)
    p.insert(ignore_permissions=True)
    return p.name


def make_item(key, group, price=100, cost=50):
    code = f"TEST-F37-{key}-{TAG}"
    frappe.get_doc({"doctype": "Item", "item_code": code, "item_name": code, "item_group": group, "stock_uom": "Nos", "is_stock_item": 1,
                    "valuation_rate": cost}).insert(ignore_permissions=True)
    frappe.get_doc({"doctype": "Item Price", "item_code": code, "price_list": "TEST RETAIL", "price_list_rate": price}).insert(ignore_permissions=True)
    return code


def receive(wh, lines, cost=50):
    se = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Receipt", "purpose": "Material Receipt", "company": COMPANY,
                         "to_warehouse": wh, "items": [{"item_code": i, "qty": q, "t_warehouse": wh, "basic_rate": cost} for i, q in lines]})
    se.insert(ignore_permissions=True)
    se.submit()
    return se.name


def open_shift(user, profile):
    op = frappe.get_doc({"doctype": "POS Opening Entry", "period_start_date": frappe.utils.now(), "posting_date": nowdate(), "company": COMPANY,
                         "pos_profile": profile, "user": user, "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 500}]})
    op.insert(ignore_permissions=True)
    op.submit()
    frappe.db.commit()
    return op.name


def rule(owner_user, user, action, decision, branch=None):
    def mk():
        r = frappe.get_doc({"doctype": "PARIS Permission Rule", "user": user, "action": action, "decision": decision, "branch": branch,
                            "reason": f"TEST F37 rule for run {TAG} ({action} {decision})"})
        r.insert(ignore_permissions=True)
        return r.name
    n = as_user(owner_user, mk)
    frappe.db.commit()
    return n


def drop_rule(owner_user, name):
    as_user(owner_user, lambda: frappe.delete_doc("PARIS Permission Rule", name, ignore_permissions=True))
    frappe.db.commit()


def inv(name):
    return frappe.get_doc("Sales Invoice", name)


def run():
    from paris_erp import owner as OW
    frappe.set_user("Administrator")
    raw_owner = frappe.db.sql("select value from `tabSingles` where doctype='PARIS Settings' and field='owner_account'")
    raw_floor = frappe.db.sql("select value from `tabSingles` where doctype='PARIS Settings' and field='discount_floor_cost_percent'")
    rules = []
    try:
        _run(rules)
    finally:
        frappe.db.rollback()
        for n in rules:
            try:
                drop_rule(OW.owner_account() or "Administrator", n)
            except Exception as e:  # noqa: BLE001
                _info(f"rule {n} not removed: {_err(e)}")
        for field, raw in (("owner_account", raw_owner), ("discount_floor_cost_percent", raw_floor)):
            if raw:
                frappe.db.set_single_value("PARIS Settings", field, raw[0][0], update_modified=False)
            else:
                frappe.db.sql("delete from `tabSingles` where doctype='PARIS Settings' and field=%s", (field,))
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.flags.in_test = False
        frappe.db.commit()
        _info("owner and floor settings restored")


def _run(rules):
    from paris_erp import audit_log
    from paris_erp import discounts as DS
    from paris_erp import owner as OW
    from paris_erp.api import pos as P
    T0 = now_datetime()
    # ---------------------------------------------------------------- setup
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST F37 C {TAG}", "customer_type": "Individual", "customer_group": base.customer_group,
                           "territory": base.territory}).insert(ignore_permissions=True).name
    WA, WB = make_warehouse("WA"), make_warehouse("WB")
    U = {"acc": make_user("acc", ["Accounts Manager"]), "mgr_a": make_user("mgra", ["PARIS Cashier", "PARIS Branch Manager"]),
         "mgr_a2": make_user("mgra2", ["PARIS Cashier", "PARIS Branch Manager"]), "mgr_b": make_user("mgrb", ["PARIS Cashier", "PARIS Branch Manager"]),
         "cashier": make_user("cash", ["PARIS Cashier"]), "cashier2": make_user("cash2", ["PARIS Cashier"]), "cashier_b": make_user("cashb", ["PARIS Cashier"]),
         "sysmgr": make_user("sys", ["System Manager"]), "owner_t": make_user("ownr", ["System Manager"])}
    OWNER = OW.owner_account() or "Administrator"
    frappe.db.set_single_value("PARIS Settings", "discount_floor_cost_percent", 100, update_modified=False)      # the documented default (restored at the end)
    PA = as_user(OWNER, lambda: make_profile("PA", WA, [U["cashier"], U["mgr_a"], U["cashier2"], U["mgr_a2"]], cust))
    PB = as_user(OWNER, lambda: make_profile("PB", WB, [U["cashier_b"], U["mgr_b"]], cust))
    group = frappe.get_all("Item Group", filters={"is_group": 0}, pluck="name", limit=1)[0]
    I1, I2, I3 = make_item("I1", group), make_item("I2", group), make_item("I3", group)
    IF = make_item("IF", group, price=100, cost=95)            # cost 95: an 8 % discount goes below the floor (cost)
    receive(WA, [(I1, 40), (I2, 40), (I3, 40)])
    receive(WA, [(IF, 20)], cost=95)
    receive(WB, [(I1, 10)])
    R1 = as_user(OWNER, lambda: frappe.get_doc({"doctype": REASON, "reason_name": f"TEST F37 damaged piece {TAG}"}).insert(ignore_permissions=True).name)
    R_OFF = as_user(OWNER, lambda: frappe.get_doc({"doctype": REASON, "reason_name": f"TEST F37 retired reason {TAG}", "enabled": 0}).insert(ignore_permissions=True).name)
    frappe.db.commit()
    _info(f"branches A={WA} B={WB} owner={'designated' if OW.owner_account() else 'Administrator'}")
    open_shift(U["cashier"], PA)
    open_shift(U["cashier_b"], PB)
    PAD = frappe.get_doc("POS Profile", PA)

    def ln(item, qty=1, pct=0, amt=0):
        d = {"item_code": item, "qty": qty, "discount_percentage": pct}
        if amt:
            d["discount_amount"] = amt
        return d

    def payload(items, pay, profile=None, **extra):
        p = {"client_uuid": str(uuid.uuid4()), "pos_profile": profile or PA, "items": items, "payments": [{"mode_of_payment": "Cash", "amount": pay}]}
        p.update(extra)
        return p

    def sell(user, p):
        return as_user(user, lambda: P.submit_invoice(json.dumps(p)))

    def evaluate(user, p):
        lines = [{"item_code": x["item_code"], "price": 100.0, "qty": x["qty"], "pct": x.get("discount_percentage") or 0, "amt": x.get("discount_amount") or 0}
                 for x in p["items"]]
        return as_user(user, lambda: DS.evaluate(PAD, p, lines))

    # ---------------------------------------------------------------- the cashier screen
    boot = as_user(U["cashier"], lambda: P.bootstrap(PA))
    bd = boot["profile"]["discounts"]
    check("bootstrap_caps_and_reasons", lambda: (bd["caps_for_me"]["line_pct"] == 10 and bd["caps_for_me"]["line_amt"] == 15 and R1 in bd["reasons"]
                                                  and R_OFF not in bd["reasons"] and bd["allowed"] == 1, str(bd)[:200]))
    check("bootstrap_never_sends_the_floor_or_cost", lambda: ("floor" not in json.dumps(bd) and "valuation" not in json.dumps(bd), ""))
    bm = as_user(U["mgr_a"], lambda: P.bootstrap(PA))["profile"]["discounts"]["caps_for_me"]
    check("bootstrap_manager_caps", lambda: (bm["line_pct"] == 20 and bm["inv_amt"] == 150, str(bm)))

    # ---------------------------------------------------------------- discounts within the cashier's caps
    r = sell(U["cashier"], payload([ln(I1, 1, pct=10)], 90))
    frappe.db.commit()
    d = inv(r["invoice"])
    check("line_percent_within_cap", lambda: (r["status"] == "created" and flt(d.grand_total) == 90 and flt(d.items[0].rate) == 90
                                              and flt(d.items[0].paris_line_discount) == 10, f"{d.grand_total} {d.items[0].rate}"))
    r = sell(U["cashier"], payload([ln(I1, 1, amt=8)], 92))
    frappe.db.commit()
    d = inv(r["invoice"])
    check("line_fixed_amount_within_cap", lambda: (flt(d.grand_total) == 92 and flt(d.items[0].rate) == 92 and flt(d.items[0].price_list_rate) == 100
                                                   and flt(d.items[0].paris_line_discount) == 8, f"{d.grand_total} {d.items[0].rate}"))
    r = sell(U["cashier"], payload([ln(I1, 1), ln(I2, 2)], 270, discount_amount=30))
    frappe.db.commit()
    SPREAD = r["invoice"]
    d = inv(SPREAD)
    check("invoice_amount_spread_over_lines", lambda: (flt(d.grand_total) == 270 and [flt(x.rate) for x in d.items] == [90, 90]
                                                       and [flt(x.paris_invoice_discount_share) for x in d.items] == [10, 10], f"{d.grand_total} {[x.rate for x in d.items]}"))
    check("invoice_discount_is_no_erpnext_document_discount", lambda: (flt(d.discount_amount) == 0 and flt(d.additional_discount_percentage) == 0,
                                                                       f"{d.discount_amount} {d.additional_discount_percentage}"))
    r = sell(U["cashier"], payload([ln(I1, 1)], 90, discount_percentage=10))
    frappe.db.commit()
    check("invoice_percent_spread", lambda: (flt(inv(r["invoice"]).items[0].rate) == 90 and flt(inv(r["invoice"]).grand_total) == 90, ""))

    # ---------------------------------------------------------------- a return refunds the piece's net price, whatever its payload says
    row2 = [x.name for x in d.items if x.item_code == I2][0]
    rr = as_user(U["cashier"], lambda: P.submit_return(json.dumps({"client_uuid": str(uuid.uuid4()), "pos_profile": PA, "original_invoice": SPREAD,
                                                                     "lines": [{"row": row2, "qty": 1}], "refund_mode": "Cash",
                                                                     "discount_percentage": 50, "discount_amount": 40})))
    frappe.db.commit()
    ret = inv(rr["return_invoice"])
    check("return_refunds_net_price_after_discount", lambda: (abs(flt(ret.grand_total)) == 90 and abs(flt(ret.items[0].rate)) == 90, f"{ret.grand_total}"))
    check("return_payload_discount_ignored", lambda: (flt(ret.discount_amount) == 0 and abs(sum(flt(p.amount) for p in ret.payments)) == 90, ""))

    # ---------------------------------------------------------------- above the caps
    check("over_line_percent_cap_refused", lambda: raises(lambda: sell(U["cashier"], payload([ln(I1, 1, pct=15)], 85)), "DISCOUNT_OVER_LIMIT"))
    check("split_lines_attack_refused", lambda: raises(lambda: sell(U["cashier"], payload([ln(I1, 1, amt=9), ln(I1, 1, amt=9)], 182)), "DISCOUNT_OVER_LIMIT"))
    check("split_lines_control_one_line", lambda: (sell(U["cashier"], payload([ln(I1, 1, amt=9)], 91))["status"] == "created", ""))
    frappe.db.commit()
    check("invoice_amount_cap_refused", lambda: raises(lambda: sell(U["cashier"], payload([ln(I1, 5)], 455, discount_amount=45)), "DISCOUNT_OVER_LIMIT"))
    check("invoice_percent_over_cap_refused", lambda: raises(lambda: sell(U["cashier"], payload([ln(I1, 1)], 85, discount_percentage=15)), "DISCOUNT_OVER_LIMIT"))
    check("negative_amount_refused", lambda: raises(lambda: sell(U["cashier"], payload([ln(I1, 1, amt=-5)], 105)), "BAD_PAYLOAD"))
    check("amount_above_price_refused", lambda: raises(lambda: sell(U["cashier"], payload([ln(I1, 1, amt=150)], 100)), "BAD_PAYLOAD"))
    check("reason_text_does_not_lift_cashier_cap", lambda: raises(lambda: sell(U["cashier"], payload([ln(I1, 1, pct=15)], 85,
                                                                  discount_reason="TEST F37 the customer is a very good friend")), "DISCOUNT_OVER_LIMIT"))

    # ---------------------------------------------------------------- offline sync
    def sync(p):
        p = dict(p, offline=1, offline_created_at=frappe.utils.now())
        res = as_user(U["cashier"], lambda: P.sync_offline(json.dumps([p])))["results"][0]
        frappe.db.commit()
        return res
    s1 = sync(payload([ln(I1, 1, pct=15)], 85))
    check("offline_over_cap_to_review", lambda: (s1["status"] == "review" and s1.get("code") == "DISCOUNT_OVER_LIMIT", str(s1)[:200]))
    s2 = sync(payload([ln(I1, 1, amt=8)], 92))
    check("offline_amount_within_cap_created", lambda: (s2["status"] == "created" and flt(inv(s2["invoice"]).grand_total) == 92, str(s2)[:200]))
    s3 = sync(payload([ln(I1, 1, pct=15)], 85, approval_pin={"user": U["mgr_a"], "pin": "4826"}, discount_reason_code=R1))
    check("offline_approval_not_taken_to_review", lambda: (s3["status"] == "review", str(s3)[:200]))

    # ---------------------------------------------------------------- the manager's PIN
    def set_pin(user, pin, pwd=None):
        return as_user(user, lambda: DS.set_approval_pin(pin, pwd if pwd is not None else PASSWORDS[user]))
    check("pin_set_refused_cashier", lambda: refused(lambda: set_pin(U["cashier"], "4826"), "NOT_ALLOWED"))
    check("pin_set_wrong_password_refused", lambda: refused(lambda: set_pin(U["mgr_a"], "4826", pwd="wrong-password"), "PIN_PASSWORD"))
    check("pin_set_weak_refused", lambda: raises(lambda: set_pin(U["mgr_a"], "1111"), "BAD_PAYLOAD"))
    check("pin_set_positive", lambda: set_pin(U["mgr_a"], "4826")["ok"] == 1)
    set_pin(U["mgr_a2"], "7351")
    set_pin(U["mgr_b"], "6193")
    frappe.db.commit()
    check("pin_stored_as_hash_only", lambda: (frappe.db.get_value(PIN, U["mgr_a"], "pin_hash").startswith("pbkdf2_sha256$")
                                              and "4826" not in frappe.db.get_value(PIN, U["mgr_a"], "pin_hash"), ""))
    PINA = {"user": U["mgr_a"], "pin": "4826"}
    check("pin_without_reason_refused", lambda: raises(lambda: sell(U["cashier"], payload([ln(I1, 1, pct=15)], 85, approval_pin=PINA)), "DISCOUNT_REASON_REQUIRED"))
    check("pin_disabled_reason_refused", lambda: raises(lambda: sell(U["cashier"], payload([ln(I1, 1, pct=15)], 85, approval_pin=PINA,
                                                                                         discount_reason_code=R_OFF)), "DISCOUNT_REASON_REQUIRED"))
    check("pin_wrong_refused", lambda: raises(lambda: sell(U["cashier"], payload([ln(I1, 1, pct=15)], 85, approval_pin={"user": U["mgr_a"], "pin": "9999"},
                                                                                discount_reason_code=R1)), "PIN_INVALID"))
    check("pin_other_branch_manager_refused", lambda: raises(lambda: sell(U["cashier"], payload([ln(I1, 1, pct=15)], 85, approval_pin={"user": U["mgr_b"], "pin": "6193"},
                                                                                               discount_reason_code=R1)), "NOT_YOUR_BRANCH"))
    check("pin_above_approver_cap_refused", lambda: raises(lambda: sell(U["cashier"], payload([ln(I1, 1, pct=25)], 75, approval_pin=PINA,
                                                                                            discount_reason_code=R1)), "APPROVER_CAP"))
    check("pin_self_approval_refused", lambda: raises(lambda: evaluate(U["mgr_a"], payload([ln(I1, 1, pct=25)], 75, approval_pin=PINA, discount_reason_code=R1)),
                                                      "APPROVAL_SELF"))
    r = sell(U["cashier"], payload([ln(I1, 1, pct=15)], 85, approval_pin=PINA, discount_reason_code=R1))
    frappe.db.commit()
    d = inv(r["invoice"])
    check("pin_approval_positive", lambda: (r["status"] == "created" and flt(d.grand_total) == 85 and d.paris_discount_approved_by == U["mgr_a"]
                                            and d.paris_discount_reason_code == R1, f"{d.grand_total} {d.paris_discount_approved_by}"))
    check("pin_approval_recorded_used", lambda: (frappe.db.get_value(APPROVAL, d.paris_discount_approval, ["status", "method", "sales_invoice", "decided_by"])
                                                 == ("Used", "PIN", d.name, U["mgr_a"]), ""))
    check("pin_approval_logged", lambda: bool(frappe.db.exists("PARIS Audit Log", {"event": "discount_approved", "reference_name": d.name})))

    # ---------------------------------------------------------------- the approvals inbox (request -> decision -> the same sale)
    def request(user, p):
        return as_user(user, lambda: DS.request_discount_approval(json.dumps(p)))

    def decide(user, name, approve=1):
        return as_user(user, lambda: DS.decide_discount_approval(name, approve, "TEST F37 decision"))
    check("request_within_limits_refused", lambda: raises(lambda: request(U["cashier"], payload([ln(I1, 1, pct=5)], 95, discount_reason_code=R1)), "NO_APPROVAL_NEEDED"))
    check("request_without_reason_refused", lambda: raises(lambda: request(U["cashier"], payload([ln(I1, 1, pct=15)], 85)), "DISCOUNT_REASON_REQUIRED"))
    SALE = payload([ln(I2, 1, pct=15)], 85, discount_reason_code=R1, discount_reason="TEST F37 small stain on the sleeve")
    q = request(U["cashier"], SALE)
    frappe.db.commit()
    Q = q["approval"]
    check("request_pending", lambda: (q["status"] == "Pending" and frappe.db.get_value(APPROVAL, Q, "status") == "Pending", str(q)))
    check("request_submit_while_pending_refused", lambda: raises(lambda: sell(U["cashier"], dict(SALE, client_uuid=str(uuid.uuid4()), discount_approval=Q)),
                                                                 "APPROVAL_REQUIRED"))
    inbox_a = as_user(U["mgr_a"], lambda: DS.discount_approvals("Pending"))
    check("inbox_manager_sees_his_branch", lambda: (Q in [x["approval"] for x in inbox_a], ""))
    check("inbox_other_branch_manager_empty", lambda: (Q not in [x["approval"] for x in as_user(U["mgr_b"], lambda: DS.discount_approvals("Pending"))], ""))
    check("inbox_cashier_refused", lambda: refused(lambda: as_user(U["cashier"], lambda: DS.discount_approvals("Pending")), "NOT_ALLOWED"))
    check("inbox_cashier_own_requests_positive", lambda: (Q in [x["approval"] for x in as_user(U["cashier"], lambda: DS.discount_approvals("Pending", PA))], ""))
    check("decide_other_branch_manager_refused", lambda: refused(lambda: decide(U["mgr_b"], Q), "NOT_YOUR_BRANCH"))
    check("decide_cashier_refused", lambda: refused(lambda: decide(U["cashier2"], Q), "NOT_ALLOWED"))
    check("decide_positive", lambda: decide(U["mgr_a"], Q)["status"] == "Approved")
    frappe.db.commit()
    check("decide_twice_refused", lambda: raises(lambda: decide(U["mgr_a2"], Q, 0), "APPROVAL_DECIDED"))
    check("edit_after_approval_refused", lambda: raises(lambda: sell(U["cashier"], dict(SALE, client_uuid=str(uuid.uuid4()), discount_approval=Q,
                                                                                         items=[ln(I2, 2, pct=15)])), "APPROVAL_MISMATCH"))
    check("edit_after_approval_bigger_discount_refused", lambda: raises(lambda: sell(U["cashier"], dict(SALE, client_uuid=str(uuid.uuid4()), discount_approval=Q,
                                                                                                        items=[ln(I2, 1, pct=18)])), "APPROVAL_MISMATCH"))
    check("approval_other_cashier_refused", lambda: raises(lambda: evaluate(U["cashier2"], dict(SALE, discount_approval=Q)), "APPROVAL_INVALID"))
    check("approval_other_till_refused", lambda: raises(lambda: sell(U["cashier_b"], dict(SALE, client_uuid=str(uuid.uuid4()), pos_profile=PB,
                                                                                          discount_approval=Q)), "APPROVAL_INVALID"))
    check("approval_with_pin_and_request_refused", lambda: raises(lambda: evaluate(U["cashier"], dict(SALE, discount_approval=Q, approval_pin=PINA)), "BAD_PAYLOAD"))

    def tamper():
        a = frappe.get_doc(APPROVAL, Q)
        a.fingerprint = "0" * 64
        a.save(ignore_permissions=True)
    check("approval_direct_edit_refused", lambda: refused(lambda: as_user(U["cashier"], tamper), "DISCOUNT_LOCKED"))
    check("approval_direct_edit_refused_admin", lambda: refused(tamper, "DISCOUNT_LOCKED"))
    r = sell(U["cashier"], dict(SALE, client_uuid=str(uuid.uuid4()), discount_approval=Q))
    frappe.db.commit()
    check("request_approval_positive", lambda: (r["status"] == "created" and inv(r["invoice"]).paris_discount_approved_by == U["mgr_a"]
                                                and frappe.db.get_value(APPROVAL, Q, "status") == "Used", str(r)[:120]))
    check("approval_reuse_refused", lambda: raises(lambda: sell(U["cashier"], dict(SALE, client_uuid=str(uuid.uuid4()), discount_approval=Q)), "APPROVAL_USED"))
    q2 = request(U["mgr_a"], payload([ln(I1, 1, pct=25)], 75, discount_reason_code=R1))
    frappe.db.commit()
    check("request_self_decision_refused", lambda: refused(lambda: decide(U["mgr_a"], q2["approval"]), "APPROVAL_SELF"))
    q3 = request(U["cashier"], payload([ln(I1, 1, pct=25)], 75, discount_reason_code=R1))
    frappe.db.commit()
    check("request_above_manager_cap_manager_refused", lambda: refused(lambda: decide(U["mgr_a"], q3["approval"]), "APPROVER_CAP"))
    check("request_above_manager_cap_owner_positive", lambda: decide(OWNER, q3["approval"])["status"] == "Approved")
    frappe.db.commit()
    r = sell(U["cashier"], payload([ln(I1, 1, pct=25)], 75, discount_reason_code=R1, discount_approval=q3["approval"]))
    frappe.db.commit()
    check("owner_approved_sale_positive", lambda: (r["status"] == "created" and flt(inv(r["invoice"]).grand_total) == 75, ""))
    q4 = request(U["cashier"], payload([ln(I3, 1, pct=15)], 85, discount_reason_code=R1))
    frappe.db.commit()
    check("reject_positive", lambda: decide(U["mgr_a"], q4["approval"], 0)["status"] == "Rejected")
    frappe.db.commit()
    check("rejected_approval_refused", lambda: raises(lambda: sell(U["cashier"], payload([ln(I3, 1, pct=15)], 85, discount_reason_code=R1,
                                                                                         discount_approval=q4["approval"])), "APPROVAL_REQUIRED"))

    # ---------------------------------------------------------------- the price floor (cost): code only, owner approval
    def below():
        sell(U["cashier"], payload([ln(IF, 1, pct=8)], 92))
    fl = raises(below, "DISCOUNT_BELOW_FLOOR")
    check("floor_refused_with_code", lambda: fl)
    check("floor_refusal_shows_no_cost", lambda: ("95" not in fl[1].split("]", 1)[-1] and "cost" not in fl[1].lower(), fl[1][:160]))
    check("floor_control_above_cost", lambda: (sell(U["cashier"], payload([ln(IF, 1, pct=4)], 96))["status"] == "created", ""))
    frappe.db.commit()
    check("floor_manager_pin_refused", lambda: raises(lambda: sell(U["cashier"], payload([ln(IF, 1, pct=8)], 92, approval_pin=PINA, discount_reason_code=R1)),
                                                      "DISCOUNT_BELOW_FLOOR"))
    qf = request(U["cashier"], payload([ln(IF, 1, pct=8)], 92, discount_reason_code=R1))
    frappe.db.commit()
    summ = frappe.db.get_value(APPROVAL, qf["approval"], "summary") or ""
    check("floor_request_needs_owner_no_cost_in_summary", lambda: (qf["needs_owner"] == 1 and "95.0" not in summ and ": 95," not in summ and "valuation" not in summ, summ[:160]))
    check("floor_request_manager_decision_refused", lambda: refused(lambda: decide(U["mgr_a"], qf["approval"]), "DISCOUNT_BELOW_FLOOR"))
    check("floor_request_owner_positive", lambda: decide(OWNER, qf["approval"])["status"] == "Approved")
    frappe.db.commit()
    r = sell(U["cashier"], payload([ln(IF, 1, pct=8)], 92, discount_reason_code=R1, discount_approval=qf["approval"]))
    frappe.db.commit()
    check("floor_owner_approved_sale_positive", lambda: (r["status"] == "created" and flt(inv(r["invoice"]).grand_total) == 92, ""))
    rules.append(rule(OWNER, U["mgr_a"], "DISC-FLOOR-APPROVE", "Grant"))
    r = sell(U["cashier"], payload([ln(IF, 1, pct=8)], 92, approval_pin=PINA, discount_reason_code=R1))
    frappe.db.commit()
    check("floor_d097_grant_lets_manager_approve", lambda: (r["status"] == "created", ""))
    check("floor_d097_grant_not_for_other_manager", lambda: raises(lambda: sell(U["cashier"], payload([ln(IF, 1, pct=8)], 92, approval_pin={"user": U["mgr_a2"], "pin": "7351"},
                                                                                                    discount_reason_code=R1)), "DISCOUNT_BELOW_FLOOR"))

    # ---------------------------------------------------------------- D-097 DISC-GIVE
    rb = rule(OWNER, U["cashier2"], "DISC-GIVE", "Block")
    rules.append(rb)
    check("give_block_refused", lambda: raises(lambda: evaluate(U["cashier2"], payload([ln(I1, 1, pct=5)], 95)), "DISCOUNT_NOT_ALLOWED"))
    check("give_block_even_approved", lambda: raises(lambda: evaluate(U["cashier2"], payload([ln(I1, 1, pct=5)], 95, approval_pin=PINA, discount_reason_code=R1)),
                                                     "DISCOUNT_NOT_ALLOWED"))
    check("give_block_control_no_discount", lambda: (evaluate(U["cashier2"], payload([ln(I1, 1)], 100))["approval"] is None, ""))
    drop_rule(OWNER, rb)
    rules.remove(rb)
    ra = rule(OWNER, U["cashier2"], "DISC-GIVE", "Ask")
    rules.append(ra)
    check("give_ask_needs_approval", lambda: raises(lambda: evaluate(U["cashier2"], payload([ln(I1, 1, pct=5)], 95)), "DISCOUNT_OVER_LIMIT"))
    check("give_ask_with_pin_positive", lambda: (evaluate(U["cashier2"], payload([ln(I1, 1, pct=5)], 95, approval_pin=PINA, discount_reason_code=R1))["approval"]["by"]
                                                 == U["mgr_a"], ""))
    frappe.db.rollback()
    check("give_default_cashier_positive", lambda: (evaluate(U["cashier"], payload([ln(I1, 1, pct=5)], 95))["approval"] is None, ""))

    # ---------------------------------------------------------------- the owner's settings: reasons, caps, floor
    def add_reason(user):
        return as_user(user, lambda: frappe.get_doc({"doctype": REASON, "reason_name": f"TEST F37 x {TAG}"}).insert(ignore_permissions=True))
    check("reason_add_refused_system_manager", lambda: refused(lambda: add_reason(U["sysmgr"]), "OWNER_ONLY"))
    check("reason_add_refused_manager", lambda: refused(lambda: add_reason(U["mgr_a"]), "OWNER_ONLY"))
    check("reason_delete_refused_manager", lambda: refused(lambda: as_user(U["mgr_a"], lambda: frappe.delete_doc(REASON, R1, ignore_permissions=True)), "OWNER_ONLY"))
    check("reason_owner_positive", lambda: (bool(add_reason(OWNER).name), ""))
    frappe.db.rollback()

    def set_cap(user, value, why=None):
        def go():
            p = frappe.get_doc("POS Profile", PA)
            p.paris_max_discount_amount_line = value
            p.paris_limit_change_reason = why if why is not None else f"TEST F37 cap change {value} for run {TAG}"
            p.save(ignore_permissions=True)
        return as_user(user, go)
    check("cap_change_refused_system_manager", lambda: refused(lambda: set_cap(U["sysmgr"], 500)))
    check("cap_change_refused_manager", lambda: refused(lambda: set_cap(U["mgr_a"], 500)))
    check("cap_change_owner_needs_reason", lambda: raises(lambda: set_cap(OWNER, 16, why=""), "LIMIT_REASON_REQUIRED"))
    check("cap_change_owner_positive", lambda: (set_cap(OWNER, 16) is None and frappe.db.get_value("POS Profile", PA, "paris_max_discount_amount_line") == 16, ""))
    check("cap_change_logged", lambda: bool(frappe.db.exists("PARIS Audit Log", {"event": "limit_change", "reference_name": PA, "creation": [">=", T0]})))
    frappe.db.rollback()

    def set_floor(user, value):
        def go():
            s = frappe.get_doc("PARIS Settings")
            s.discount_floor_cost_percent = value
            s.limit_change_reason = f"TEST F37 floor change to {value} for run {TAG}"
            s.save(ignore_permissions=True)
        return as_user(user, go)
    check("floor_change_refused_system_manager", lambda: refused(lambda: set_floor(U["sysmgr"], 0)))
    check("floor_unchanged_after_refusal", lambda: (DS.floor_percent() == 100, str(DS.floor_percent())))
    check("floor_change_owner_positive", lambda: (set_floor(OWNER, 90) is None and DS.floor_percent() == 90, str(DS.floor_percent())))
    check("floor_lowered_lets_the_sale_through", lambda: (DS.floors(PAD, [IF])[IF] == 85.5, str(DS.floors(PAD, [IF]))))
    frappe.db.rollback()

    # ---------------------------------------------------------------- direct writes
    def insert_approval():
        frappe.get_doc({"doctype": APPROVAL, "status": "Approved", "method": "PIN", "pos_profile": PA, "requested_by": U["cashier"], "decided_by": U["mgr_a"]}
                       ).insert(ignore_permissions=True)
    check("approval_insert_refused_cashier", lambda: refused(lambda: as_user(U["cashier"], insert_approval), "DISCOUNT_LOCKED"))
    check("approval_insert_refused_admin", lambda: refused(insert_approval, "DISCOUNT_LOCKED"))
    check("approval_delete_refused", lambda: refused(lambda: frappe.delete_doc(APPROVAL, q4["approval"], ignore_permissions=True), "DISCOUNT_LOCKED"))

    def write_pin():
        frappe.get_doc({"doctype": PIN, "user": U["cashier"], "pin_hash": "x"}).insert(ignore_permissions=True)
    check("pin_insert_refused", lambda: refused(lambda: as_user(U["cashier"], write_pin), "DISCOUNT_LOCKED"))

    def overwrite_pin():
        p = frappe.get_doc(PIN, U["mgr_a"])
        p.pin_hash = "x"
        p.save(ignore_permissions=True)
    check("pin_overwrite_refused", lambda: refused(lambda: as_user(U["mgr_a"], overwrite_pin), "DISCOUNT_LOCKED"))

    # ---------------------------------------------------------------- list / document hooks, shares, versions
    check("pin_list_closed_manager", lambda: empty_or_refused(lambda: as_user(U["mgr_a"], lambda: frappe.get_list(PIN, pluck="name"))))
    check("pin_list_closed_accountant", lambda: empty_or_refused(lambda: as_user(U["acc"], lambda: frappe.get_list(PIN, pluck="name"))))
    check("pin_permission_owner_only", lambda: (DS.pin_permission(None, "read", U["acc"]) is False and DS.pin_permission(None, "read", OWNER) is True, ""))
    check("approval_list_other_branch_hidden", lambda: empty_or_refused(lambda: as_user(U["mgr_b"], lambda: frappe.get_list(APPROVAL, filters={"branch": WA}, pluck="name"))))
    check("approval_list_own_branch_positive", lambda: (Q in as_user(U["mgr_a"], lambda: frappe.get_list(APPROVAL, pluck="name")), ""))
    check("approval_list_cashier_closed", lambda: empty_or_refused(lambda: as_user(U["cashier"], lambda: frappe.get_list(APPROVAL, filters={"requested_by": U["mgr_a"]},
                                                                                                                      pluck="name"))))
    adoc = frappe.get_doc(APPROVAL, Q)
    check("approval_permission_other_branch_refused", lambda: (DS.approval_permission(adoc, "read", U["mgr_b"]) is False, ""))
    check("approval_permission_write_refused", lambda: (DS.approval_permission(adoc, "write", U["mgr_a"]) is False, ""))
    check("approval_permission_own_branch_positive", lambda: (DS.approval_permission(adoc, "read", U["mgr_a"]) is True, ""))

    def share():
        frappe.get_doc({"doctype": "DocShare", "share_doctype": APPROVAL, "share_name": Q, "user": U["mgr_b"], "read": 1}).insert(ignore_permissions=True)
    check("docshare_refused", lambda: refused(share, "DISCOUNT_NO_SHARE"))
    check("docshare_guard_control_other_doctype", lambda: (DS.guard_share(frappe._dict(share_doctype="ToDo", share_name="x")) is None, ""))
    check("version_rows_hidden_from_non_owner", lambda: (APPROVAL in DS.q_version(U["acc"]) and DS.q_version(OWNER) == "", ""))
    check("no_version_rows_kept", lambda: (frappe.db.count("Version", {"ref_doctype": ["in", [APPROVAL, PIN]], "creation": [">=", T0]}) == 0, ""))
    check("version_get_list_empty", lambda: empty_or_refused(lambda: as_user(U["acc"], lambda: frappe.get_list("Version", filters={"ref_doctype": APPROVAL}, pluck="name"))))

    # ---------------------------------------------------------------- the daily report
    rep_a = as_user(U["mgr_a"], lambda: DS.discount_report(nowdate(), WA))
    check("report_manager_own_branch", lambda: (rep_a["totals"]["invoices"] >= 5 and all(x["branch"] == WA for x in rep_a["rows"]), str(rep_a["totals"])))
    check("report_other_branch_refused", lambda: refused(lambda: as_user(U["mgr_b"], lambda: DS.discount_report(nowdate(), WA)), "NOT_YOUR_BRANCH"))
    check("report_cashier_refused", lambda: refused(lambda: as_user(U["cashier"], lambda: DS.discount_report(nowdate(), WA)), "NOT_ALLOWED"))
    rep_acc = as_user(U["acc"], lambda: DS.discount_report(nowdate(), WA))
    check("report_accountant_money", lambda: (rep_acc["money"] == 1 and rep_acc["totals"]["discount"] > 0 and rep_acc["totals"]["approved_invoices"] >= 3,
                                              str(rep_acc["totals"])))
    check("report_counts_cashier", lambda: (any(x["cashier"] == U["cashier"] for x in rep_acc["rows"]), ""))
    check("report_manager_money_follows_d034", lambda: (rep_a["money"] in (0, 1) and (rep_a["money"] == 1) == ("discount" in rep_a["totals"]), str(rep_a["money"])))

    # ---------------------------------------------------------------- the PIN lock (5 wrong PINs in 15 minutes)
    frappe.flags.in_test = True          # the deferred records of a refusal are written at the end of a request; here we flush by hand
    try:
        for _n in range(5):
            raises(lambda: sell(U["cashier"], payload([ln(I1, 1, pct=15)], 85, approval_pin={"user": U["mgr_a2"], "pin": "0000"}, discount_reason_code=R1)), "PIN_INVALID")
            audit_log.flush_deferred()
        check("pin_failures_logged", lambda: (frappe.db.count("PARIS Audit Log", {"event": "discount_pin_failed", "target_user": U["mgr_a2"]}) >= 5, ""))
        check("pin_locked_after_5_wrong", lambda: raises(lambda: sell(U["cashier"], payload([ln(I1, 1, pct=15)], 85, approval_pin={"user": U["mgr_a2"], "pin": "7351"},
                                                                                           discount_reason_code=R1)), "PIN_LOCKED"))
        audit_log.flush_deferred()
        check("pin_lock_is_per_manager", lambda: (sell(U["cashier"], payload([ln(I1, 1, pct=15)], 85, approval_pin=PINA, discount_reason_code=R1))["status"] == "created", ""))
        frappe.db.commit()
    finally:
        frappe.flags.in_test = False

    # ---------------------------------------------------------------- an owner designated: D-036
    had_owner = OW.owner_account()
    try:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()
        OWN = OW.owner_account()
        check("d036_owner_designated_for_this_block", lambda: bool(OWN))
        check("d036_system_manager_report_refused", lambda: refused(lambda: as_user(U["sysmgr"], lambda: DS.discount_report(nowdate())), "COMPANY_FIGURES"))
        check("d036_administrator_report_refused", lambda: refused(lambda: DS.discount_report(nowdate()), "COMPANY_FIGURES"))
        check("d036_administrator_list_hook_closed", lambda: (DS.q_approval("Administrator") == "1=0" and DS.q_pin("Administrator") == "1=0", ""))
        for label, path, fd in (("rest", f"/api/resource/{APPROVAL}", {}), ("client_get_list", "/api/method/frappe.client.get_list", {"doctype": APPROVAL}),
                                ("reportview", "/api/method/frappe.desk.reportview.get", {"doctype": APPROVAL})):
            check(f"d036_administrator_route_{label}_refused", lambda path=path, fd=fd: refused(lambda: DS.refuse_request("Administrator", path, fd), "COMPANY_FIGURES"))
            check(f"d036_system_manager_route_{label}_refused", lambda path=path, fd=fd: refused(lambda: DS.refuse_request(U["sysmgr"], path, fd), "COMPANY_FIGURES"))
        check("pin_route_refused_accountant", lambda: refused(lambda: DS.refuse_request(U["acc"], f"/api/resource/{PIN}", {}), "PERMISSION"))
        check("d036_owner_route_positive", lambda: (DS.refuse_request(OWN, f"/api/resource/{PIN}", {}) is None, ""))
        check("d036_accountant_route_positive", lambda: (DS.refuse_request(U["acc"], f"/api/resource/{APPROVAL}", {}) is None, ""))
        check("d036_owner_report_positive", lambda: (as_user(OWN, lambda: DS.discount_report(nowdate(), WA))["totals"]["invoices"] >= 5, ""))
        check("version_route_refused", lambda: refused(lambda: DS.refuse_request(U["acc"], "/api/resource/Version", {"filters": json.dumps({"ref_doctype": APPROVAL})}),
                                                         "PERMISSION"))
        check("version_route_control", lambda: (DS.refuse_request(U["acc"], "/api/resource/Version", {}) is None, ""))
        check("route_guard_registered", lambda: ("paris_erp.discounts.before_request" in frappe.get_hooks("before_request")
                                                 and "paris_erp.discounts.after_auth" in frappe.get_hooks("auth_hooks"), ""))
        frappe.db.rollback()
    finally:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", None, update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()
    _info(f"spread sale {SPREAD} return {rr['return_invoice']} approval {Q}; started {T0}")


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_f37_runtime", "exec"), {"__name__": "__paris_f37__"})

print("INFO paris_f37 end of script", flush=True)
