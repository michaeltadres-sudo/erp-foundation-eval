"""F5 (D-080, D-091, D-097, D-036) salesperson per cashier line, monthly targets and commissions on a real site: run in `bench --site frontend
console` by paris-features.yml (fake data only: TEST users with random passwords, TEST warehouses, items, salespeople and POS profiles; only
CHECK / INFO lines are printed; an unexpected error prints a FAIL line).
Checks: setting up salespeople (who, which branch, linked login, no self-link, duplicates, the Sales Person form route); the cashier screen lists
the branch's salespeople only; a sale with the invoice's salesperson preselected on every line and one line changed; another branch's /
unknown / disabled salesperson refused; a missing one refused online (a branch without salespeople sells as before); offline sync: per line,
missing posted and logged, another branch's sent to review; a return carries the ORIGINAL line's salesperson and takes back its commission net
of that line's discount; the line's salesperson is locked after submit; commission rules (owner by default, D-097 Grant per branch / Ask /
Block, no self-grant, no backdating, ranges, logged, owner alerted, never written by hand); monthly targets (branch manager, own branch);
the report (owner all, accountant all, manager his branch, linked salesperson own rows, cashier-salesperson pieces only, manager selling
pieces only, totals control); list / document permission hooks, DocShare and Version rows; D-036.
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import json
import secrets
import uuid

import frappe
from frappe.utils import flt, now_datetime, nowdate

SYS = "paris_f5"
RULE = "PARIS Commission Rule"
TARGET = "PARIS Sales Target"
SP = "Sales Person"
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
    email = f"f5.{key}.{TAG}@example.com"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"F5 {key}", "send_welcome_email": 0,
                        "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_warehouse(key):
    w = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"F5 {key} {TAG}", "company": COMPANY})
    w.insert(ignore_permissions=True)
    return w.name


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST F5 {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST F5 sales team profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def make_item(key, group):
    code = f"TEST-F5-{key}-{TAG}"
    frappe.get_doc({"doctype": "Item", "item_code": code, "item_name": code, "item_group": group, "stock_uom": "Nos", "is_stock_item": 1,
                    "valuation_rate": 50}).insert(ignore_permissions=True)
    frappe.get_doc({"doctype": "Item Price", "item_code": code, "price_list": "TEST RETAIL", "price_list_rate": 100}).insert(ignore_permissions=True)
    return code


def receive(wh, lines):
    se = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Receipt", "purpose": "Material Receipt", "company": COMPANY,
                         "to_warehouse": wh, "items": [{"item_code": i, "qty": q, "t_warehouse": wh, "basic_rate": 50} for i, q in lines]})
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
                            "reason": f"TEST F5 rule for run {TAG} ({action} {decision})"})
        r.insert(ignore_permissions=True)
        return r.name
    n = as_user(owner_user, mk)
    frappe.db.commit()
    return n


def drop_rule(owner_user, name):
    as_user(owner_user, lambda: frappe.delete_doc("PARIS Permission Rule", name, ignore_permissions=True))


def audit_has(event, name):
    return bool(frappe.db.exists("PARIS Audit Log", {"event": event, "reference_name": name}))


def line_sp(invoice):
    return [(r.item_code, r.paris_sales_person) for r in frappe.get_all("Sales Invoice Item", filters={"parent": invoice, "parenttype": "Sales Invoice"},
                                                                         fields=["item_code", "paris_sales_person"], order_by="idx asc")]


def row_of(rep, sp):
    return next((r for r in rep["rows"] if r["sales_person"] == sp), None)


VALUE_KEYS = {"sales_value", "returns_value", "net_value", "commission_earned", "commission_reversed", "commission_due", "target_value", "value_pct",
              "net_amount", "commission", "rule"}


def has_values(rep):
    keys = set()
    for r in rep["rows"] + [rep["totals"]] + rep.get("lines", []):
        keys |= set(r)
    return bool(keys & VALUE_KEYS)


def run():
    from paris_erp import owner as OW
    frappe.set_user("Administrator")
    raw_owner = frappe.db.sql("select value from `tabSingles` where doctype='PARIS Settings' and field='owner_account'")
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
        if raw_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", raw_owner[0][0], update_modified=False)
        else:
            frappe.db.sql("delete from `tabSingles` where doctype='PARIS Settings' and field='owner_account'")
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()
        _info("owner setting restored")


def _run(rules):
    from paris_erp import owner as OW
    from paris_erp import pos_guard
    from paris_erp import sales_team as T
    from paris_erp.api import pos as P
    T0 = now_datetime()
    MONTH = nowdate()[:7]
    WHY = f"TEST F5 sales team change for run {TAG}"
    # ---------------------------------------------------------------- setup
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST F5 C {TAG}", "customer_type": "Individual", "customer_group": base.customer_group,
                           "territory": base.territory}).insert(ignore_permissions=True).name
    WA, WB = make_warehouse("WA"), make_warehouse("WB")
    U = {"acc": make_user("acc", ["Accounts Manager"]), "mgr_a": make_user("mgra", ["PARIS Branch Manager"]), "mgr_b": make_user("mgrb", ["PARIS Branch Manager"]),
         "cashier": make_user("cash", ["PARIS Cashier"]), "cashier2": make_user("cash2", ["PARIS Cashier"]), "cashier_b": make_user("cashb", ["PARIS Cashier"]),
         "sysmgr": make_user("sys", ["System Manager"]), "plain": make_user("plain", []), "spu": make_user("spu", []), "spu3": make_user("spu3", []),
         "owner_t": make_user("ownr", ["System Manager"])}
    PA = make_profile("PA", WA, [U["cashier"], U["mgr_a"], U["cashier2"]], cust)
    PB = make_profile("PB", WB, [U["cashier_b"], U["mgr_b"]], cust)
    group = frappe.get_all("Item Group", filters={"is_group": 0}, pluck="name", limit=1)[0]
    I1, I2, I3, I4 = make_item("I1", group), make_item("I2", group), make_item("I3", group), make_item("I4", group)
    receive(WA, [(I1, 10), (I2, 10), (I3, 10), (I4, 10)])
    receive(WB, [(I1, 10)])
    frappe.db.commit()
    OWNER = OW.owner_account() or "Administrator"
    _info(f"branches A={WA} B={WB} owner={'designated' if OW.owner_account() else 'Administrator'}")
    open_shift(U["cashier"], PA)
    open_shift(U["cashier_b"], PB)

    def sell(user, profile, items, pay, sp=None, **extra):
        payload = {"client_uuid": str(uuid.uuid4()), "pos_profile": profile, "items": items, "payments": [{"mode_of_payment": "Cash", "amount": pay}]}
        if sp is not None:
            payload["sales_person"] = sp
        payload.update(extra)
        return as_user(user, lambda: P.submit_invoice(json.dumps(payload)))

    def ln(item, qty=1, disc=0, sp=None):
        d = {"item_code": item, "qty": qty, "discount_percentage": disc}
        if sp is not None:
            d["sales_person"] = sp
        return d

    # ---------------------------------------------------------------- a branch without salespeople sells as before (existing POS behaviour)
    bootb = as_user(U["cashier_b"], lambda: P.bootstrap(PB))
    check("no_salespeople_branch_not_required", lambda: (bootb["profile"]["salesperson_required"] == 0 and bootb["sales_people"] == [], str(bootb["sales_people"])))
    r0 = sell(U["cashier_b"], PB, [ln(I1)], 100)
    frappe.db.commit()
    check("no_salespeople_branch_sale_unchanged", lambda: (r0["status"] == "created" and line_sp(r0["invoice"]) == [(I1, None)], str(line_sp(r0["invoice"]))))

    # ---------------------------------------------------------------- setting up salespeople
    def save(user, label, branch, login=None, name=None, enabled=1):
        return as_user(user, lambda: T.save_sales_person(label, branch, user=login, name=name, enabled=enabled))
    check("setup_refused_cashier", lambda: refused(lambda: save(U["cashier"], f"F5 X {TAG}", WA), "NOT_ALLOWED"))
    check("setup_refused_plain_user", lambda: refused(lambda: save(U["plain"], f"F5 X {TAG}", WA), "NOT_ALLOWED"))
    check("setup_other_branch_refused", lambda: refused(lambda: save(U["mgr_b"], f"F5 X {TAG}", WA), "NOT_YOUR_BRANCH"))
    check("setup_not_a_branch_refused", lambda: raises(lambda: save(U["mgr_a"], f"F5 X {TAG}", "No Such Warehouse"), "BAD_PAYLOAD"))
    check("setup_self_link_refused", lambda: refused(lambda: save(U["mgr_a"], f"F5 X {TAG}", WA, login=U["mgr_a"]), "SELF"))
    check("setup_owner_is_no_salesperson", lambda: raises(lambda: save(U["mgr_a"], f"F5 X {TAG}", WA, login=OWNER), "BAD_PAYLOAD"))
    SA1 = save(U["mgr_a"], f"F5 SA1 {TAG}", WA, login=U["spu"])["name"]
    SA2 = save(U["mgr_a"], f"F5 SA2 {TAG}", WA, login=U["cashier2"])["name"]
    SA3 = save(U["mgr_a"], f"F5 SA3 {TAG}", WA)["name"]
    SA4 = save(U["mgr_a"], f"F5 SA4 {TAG}", WA)["name"]
    SB1 = save(U["mgr_b"], f"F5 SB1 {TAG}", WB)["name"]
    frappe.db.commit()
    check("setup_positive", lambda: (frappe.db.get_value(SP, SA1, ["paris_branch", "paris_user", "enabled"]) == (WA, U["spu"], 1)
                                     and frappe.db.get_value(SP, SB1, "paris_branch") == WB, str(frappe.db.get_value(SP, SA1, ["paris_branch", "paris_user"]))))
    check("setup_logged", lambda: (audit_has("sales_person_saved", SA1), ""))
    check("setup_duplicate_login_refused", lambda: raises(lambda: save(U["mgr_a"], f"F5 SA3 {TAG}", WA, login=U["spu"], name=SA3), "DUPLICATE"))
    check("setup_move_to_other_branch_refused", lambda: refused(lambda: save(U["mgr_a"], f"F5 SA3 {TAG}", WB, name=SA3), "NOT_YOUR_BRANCH"))
    check("setup_other_branch_person_refused", lambda: refused(lambda: save(U["mgr_b"], f"F5 SA3 {TAG}", WB, name=SA3), "NOT_YOUR_BRANCH"))
    save(U["mgr_a"], f"F5 SA4 {TAG}", WA, name=SA4, enabled=0)
    frappe.db.commit()
    check("setup_disable_positive", lambda: (frappe.db.get_value(SP, SA4, "enabled") == 0, ""))

    def form_change(user, name, **values):
        def go():
            d = frappe.get_doc(SP, name)
            d.update(values)
            d.flags.ignore_permissions = True        # the route's own permission granted: the PARIS rule still decides
            d.save()
            return True
        return as_user(user, go)
    check("form_route_move_other_branch_refused", lambda: refused(lambda: form_change(U["mgr_b"], SA1, paris_branch=WB), "NOT_YOUR_BRANCH"))
    check("form_route_cashier_refused", lambda: refused(lambda: form_change(U["cashier"], SA3, paris_user=U["cashier"]), "NOT_ALLOWED"))
    check("form_route_self_link_refused", lambda: refused(lambda: form_change(U["mgr_a"], SA3, paris_user=U["mgr_a"]), "SELF"))
    check("form_route_manager_positive", lambda: (form_change(U["mgr_a"], SA3, paris_user=U["spu3"]) and frappe.db.get_value(SP, SA3, "paris_user") == U["spu3"], ""))
    frappe.db.commit()
    check("form_route_change_logged", lambda: (bool(frappe.db.exists("PARIS Audit Log", {"event": "sales_person_saved", "reference_name": SA3,
                                                                                            "creation": [">=", T0]})), ""))

    # ---------------------------------------------------------------- the cashier screen
    boot = as_user(U["cashier"], lambda: P.bootstrap(PA))
    listed = {x["sales_person"] for x in boot["sales_people"]}
    check("bootstrap_lists_branch_salespeople_only", lambda: (listed == {SA1, SA2, SA3} and boot["profile"]["salesperson_required"] == 1, str(sorted(listed))))
    bootb2 = as_user(U["cashier_b"], lambda: P.bootstrap(PB))
    check("bootstrap_other_branch_lists_its_own", lambda: ({x["sales_person"] for x in bootb2["sales_people"]} == {SB1}, ""))
    SA5 = save(OWNER, f"F5 SA5 {TAG}", WA, login=U["mgr_a"])["name"]        # the owner links the manager himself to a salesperson (self-grant tests)
    frappe.db.commit()

    # ---------------------------------------------------------------- commission rules (set before the sales: the rule of the sale's day applies)
    def set_rule(user, sp, basis, rate, why=WHY, valid_from=None):
        return as_user(user, lambda: T.set_commission_rule(sp, basis, rate, why, valid_from=valid_from))
    for who in ("mgr_a", "acc", "cashier", "sysmgr", "plain"):
        code = "COMPANY_FIGURES" if (who == "sysmgr" and OW.owner_account()) else "NOT_ALLOWED"      # D-036 refuses a System Manager first
        check(f"rule_refused_{who}", lambda who=who, code=code: refused(lambda: set_rule(U[who], SA1, "Per Piece", 5), code))
    check("rule_reason_required", lambda: raises(lambda: set_rule(OWNER, SA1, "Per Piece", 5, why="short"), "REASON_REQUIRED"))
    check("rule_negative_rate_refused", lambda: raises(lambda: set_rule(OWNER, SA1, "Per Piece", -1), "BAD_PAYLOAD"))
    check("rule_percent_over_100_refused", lambda: raises(lambda: set_rule(OWNER, SA1, "Percent", 150), "BAD_PAYLOAD"))
    check("rule_unknown_basis_refused", lambda: raises(lambda: set_rule(OWNER, SA1, "Per Smile", 5), "BAD_PAYLOAD"))
    check("rule_backdated_refused", lambda: raises(lambda: set_rule(OWNER, SA1, "Per Piece", 5, valid_from="2020-01-01"), "BAD_PAYLOAD"))
    check("rule_unknown_salesperson_refused", lambda: raises(lambda: set_rule(OWNER, "No Such Person", "Per Piece", 5), "BAD_SALESPERSON"))
    R1 = set_rule(OWNER, SA1, "Per Piece", 5)
    R2 = set_rule(OWNER, SA2, "Percent", 2)
    frappe.db.commit()
    check("rule_owner_positive", lambda: (R1["basis"] == "Per Piece" and R1["rate"] == 5 and R2["basis"] == "Percent"
                                          and frappe.db.get_value(RULE, R1["name"], "branch") == WA, str(R1)))
    check("rule_logged", lambda: (audit_has("commission_rule_set", R1["name"]), ""))
    rules.append(rule(OWNER, U["mgr_a"], "SALES-COMMISSION-SET", "Grant", WA))
    R3 = set_rule(U["mgr_a"], SA3, "Per Piece", 3)
    frappe.db.commit()
    check("rule_grant_own_branch_positive", lambda: (frappe.db.get_value(RULE, R3["name"], ["set_by", "rate"]) == (U["mgr_a"], 3), ""))
    check("rule_grant_other_branch_refused", lambda: refused(lambda: set_rule(U["mgr_a"], SB1, "Per Piece", 3), "NOT_ALLOWED"))
    check("rule_by_granted_person_alerts_owner", lambda: (bool(frappe.db.exists("Notification Log", {"subject": ["like", f"%commission {R3['name']}%"]}))
                                                          and bool(frappe.db.exists("PARIS WhatsApp Message", {"status": "Pending", "message": ["like", f"%{SA3}%"]})
                                                                   or frappe.db.exists("PARIS WhatsApp Message", {"status": "Pending",
                                                                                                                  "message": ["like", f"%F5 SA3 {TAG}%"]})), ""))
    rules.append(rule(OWNER, U["mgr_b"], "SALES-COMMISSION-SET", "Ask"))
    check("rule_ask_refused_with_ask_owner", lambda: refused(lambda: set_rule(U["mgr_b"], SB1, "Per Piece", 3), "ASK_OWNER"))
    check("rule_self_refused_even_with_grant", lambda: refused(lambda: set_rule(U["mgr_a"], SA5, "Per Piece", 50), "SELF"))
    R3b = set_rule(OWNER, SA3, "Per Piece", 4, why=WHY + " newer")
    frappe.db.commit()
    check("rule_newer_same_day_positive", lambda: (bool(R3b["name"]) and frappe.db.count(RULE, {"sales_person": SA3}) == 2, ""))
    rules.append(rule(OWNER, U["acc"], "SALES-COMMISSION-SET", "Block"))
    check("rule_block_rule_refused", lambda: refused(lambda: set_rule(U["acc"], SA3, "Per Piece", 3), "NOT_ALLOWED"))

    def direct_insert():
        frappe.get_doc({"doctype": RULE, "sales_person": SA1, "branch": WA, "basis": "Per Piece", "rate": 99, "valid_from": nowdate(),
                        "reason": WHY, "set_by": "Administrator"}).insert(ignore_permissions=True)
    check("rule_direct_insert_refused", lambda: refused(direct_insert, "SALES_LOCKED"))

    def direct_change():
        d = frappe.get_doc(RULE, R1["name"])
        d.rate = 99
        d.save(ignore_permissions=True)
    check("rule_direct_change_refused", lambda: refused(direct_change, "SALES_LOCKED"))
    check("rule_delete_refused", lambda: refused(lambda: frappe.delete_doc(RULE, R1["name"], ignore_permissions=True), "SALES_LOCKED"))
    check("rule_unchanged_after_refusals", lambda: (flt(frappe.db.get_value(RULE, R1["name"], "rate")) == 5 and frappe.db.count(RULE, {"sales_person": SA1}) == 1, ""))

    # ---------------------------------------------------------------- monthly targets
    def set_tg(user, sp, pieces, month=MONTH, value=None, why=WHY):
        return as_user(user, lambda: T.set_target(sp, month, pieces, why, target_value=value))
    check("target_refused_cashier", lambda: refused(lambda: set_tg(U["cashier"], SA1, 10), "NOT_ALLOWED"))
    check("target_refused_salesperson_himself", lambda: refused(lambda: set_tg(U["spu"], SA1, 10), "NOT_ALLOWED"))
    check("target_self_refused", lambda: refused(lambda: set_tg(U["mgr_a"], SA5, 10), "SELF"))
    check("target_other_branch_manager_refused", lambda: refused(lambda: set_tg(U["mgr_b"], SA1, 10), "NOT_YOUR_BRANCH"))
    check("target_past_month_refused", lambda: raises(lambda: set_tg(U["mgr_a"], SA1, 10, month="2020-01"), "BAD_PAYLOAD"))
    check("target_bad_month_refused", lambda: raises(lambda: set_tg(U["mgr_a"], SA1, 10, month="2026-13"), "BAD_PAYLOAD"))
    check("target_negative_refused", lambda: raises(lambda: set_tg(U["mgr_a"], SA1, -3), "BAD_PAYLOAD"))
    T1 = set_tg(U["mgr_a"], SA1, 8, value=1000)
    T1b = set_tg(U["mgr_a"], SA1, 10, value=2000, why=WHY + " raised")
    TB = set_tg(U["mgr_b"], SB1, 5)
    frappe.db.commit()
    check("target_manager_own_branch_positive", lambda: (T1["name"] == T1b["name"] and frappe.db.get_value(TARGET, T1["name"], ["target_pieces", "branch"]) == (10, WA)
                                                         and frappe.db.count(TARGET, {"sales_person": SA1, "month": MONTH}) == 1, str(T1b)))
    check("target_change_logged_before_after", lambda: (frappe.db.count("PARIS Audit Log", {"event": "sales_target_set", "reference_name": T1["name"]}) >= 2, ""))
    check("target_other_branch_positive_control", lambda: (frappe.db.get_value(TARGET, TB["name"], "branch") == WB, ""))

    # ---------------------------------------------------------------- sales: per line (D-091)
    r1 = sell(U["cashier"], PA, [ln(I1, 2), ln(I2, sp=SA2), ln(I3, disc=10, sp=SA1)], 390, sp=SA1)
    frappe.db.commit()
    S1 = r1["invoice"]
    check("sale_invoice_salesperson_preselected_line_changed", lambda: (line_sp(S1) == [(I1, SA1), (I2, SA2), (I3, SA1)], str(line_sp(S1))))
    r2 = sell(U["cashier"], PA, [ln(I4)], 100, sp=SA3)
    frappe.db.commit()
    check("sale_second_invoice_positive", lambda: (line_sp(r2["invoice"]) == [(I4, SA3)], ""))
    n0 = frappe.db.count("Sales Invoice", {"pos_profile": PA, "docstatus": 1})
    check("sale_no_salesperson_refused", lambda: raises(lambda: sell(U["cashier"], PA, [ln(I1)], 100), "SALESPERSON_REQUIRED"))
    check("sale_one_line_without_salesperson_refused", lambda: raises(lambda: sell(U["cashier"], PA, [ln(I1, sp=SA1), ln(I2)], 200), "SALESPERSON_REQUIRED"))
    check("sale_online_marked_offline_still_required", lambda: raises(lambda: sell(U["cashier"], PA, [ln(I1)], 100, offline=1,
                                                                               offline_created_at=str(now_datetime())[:19]), "SALESPERSON_REQUIRED"))
    check("sale_other_branch_salesperson_refused", lambda: raises(lambda: sell(U["cashier"], PA, [ln(I1, sp=SB1)], 100, sp=SA1), "BAD_SALESPERSON"))
    check("sale_other_branch_invoice_salesperson_refused", lambda: raises(lambda: sell(U["cashier"], PA, [ln(I1)], 100, sp=SB1), "BAD_SALESPERSON"))
    check("sale_unknown_salesperson_refused", lambda: raises(lambda: sell(U["cashier"], PA, [ln(I1, sp="No Such Person " + TAG)], 100), "BAD_SALESPERSON"))
    check("sale_disabled_salesperson_refused", lambda: raises(lambda: sell(U["cashier"], PA, [ln(I1, sp=SA4)], 100), "BAD_SALESPERSON"))
    check("sale_salesperson_not_a_string_refused", lambda: raises(lambda: sell(U["cashier"], PA, [ln(I1, sp={"name": SA1})], 100), "BAD_SALESPERSON"))
    check("sale_refusals_posted_nothing", lambda: (frappe.db.count("Sales Invoice", {"pos_profile": PA, "docstatus": 1}) == n0, ""))
    rb = sell(U["cashier_b"], PB, [ln(I1, sp=SB1)], 100)
    frappe.db.commit()
    check("sale_other_branch_own_salesperson_positive", lambda: (line_sp(rb["invoice"]) == [(I1, SB1)], ""))

    # ---------------------------------------------------------------- offline sync
    def off(items, sp=None):
        e = {"client_uuid": str(uuid.uuid4()), "pos_profile": PA, "offline": 1, "offline_created_at": str(now_datetime())[:19], "items": items,
             "payments": [{"mode_of_payment": "Cash", "amount": 100 * len(items)}]}
        if sp is not None:
            e["sales_person"] = sp
        return e
    batch = [off([ln(I1)], sp=SA2), off([ln(I2)]), off([ln(I1, sp=SB1)]), off([ln(I2, sp=SA4)])]
    res = as_user(U["cashier"], lambda: P.sync_offline(json.dumps(batch)))["results"]
    frappe.db.commit()
    st = [(x["status"], x.get("code")) for x in res]
    _info(f"offline results {st}")
    check("offline_per_line_created", lambda: (res[0]["status"] == "created" and line_sp(res[0]["invoice"]) == [(I1, SA2)], str(st)))
    check("offline_missing_salesperson_posted", lambda: (res[1]["status"] == "created" and line_sp(res[1]["invoice"]) == [(I2, None)], str(st)))
    check("offline_missing_salesperson_logged", lambda: (audit_has("salesperson_missing_offline", res[1]["invoice"]), ""))
    check("offline_logged_control_complete_sale_not_logged", lambda: (not audit_has("salesperson_missing_offline", res[0]["invoice"]), ""))
    check("offline_other_branch_salesperson_to_review", lambda: (res[2]["status"] == "review" and res[2]["code"] == "BAD_SALESPERSON"
                                                                and (not res[2]["invoice"] or frappe.db.get_value("Sales Invoice", res[2]["invoice"], "docstatus") == 0)
                                                                and SB1 not in [s for _i, s in line_sp(res[2]["invoice"] or "-")], str(st)))
    check("offline_salesperson_disabled_since_counts", lambda: (res[3]["status"] == "created" and line_sp(res[3]["invoice"]) == [(I2, SA4)], str(st)))

    # ---------------------------------------------------------------- the line's salesperson is locked after submit
    def relabel():
        d = frappe.get_doc("Sales Invoice", S1)
        d.items[0].paris_sales_person = SA3
        d.save(ignore_permissions=True)
    check("line_salesperson_locked_after_submit", lambda: raises(relabel))
    check("line_salesperson_unchanged", lambda: (line_sp(S1)[0] == (I1, SA1), ""))

    # ---------------------------------------------------------------- a return takes back from the ORIGINAL line's salesperson
    row3 = frappe.get_all("Sales Invoice Item", filters={"parent": S1, "item_code": I3}, pluck="name")[0]
    rp = {"client_uuid": str(uuid.uuid4()), "pos_profile": PA, "original_invoice": S1, "lines": [{"row": row3, "qty": 1}], "refund_mode": "Cash",
          "sales_person": SA3}
    rr = as_user(U["cashier"], lambda: P.submit_return(json.dumps(rp)))
    frappe.db.commit()
    RET = rr.get("return_invoice")
    check("return_carries_original_line_salesperson", lambda: (line_sp(RET) == [(I3, SA1)], str(line_sp(RET))))

    # ---------------------------------------------------------------- the report
    rep_o = as_user(OWNER, lambda: T.sales_team_report(MONTH, detail=1))
    a1, a2, a3, a4, b1 = (row_of(rep_o, x) for x in (SA1, SA2, SA3, SA4, SB1))
    check("report_sa1_pieces_and_target", lambda: (a1 and (a1["pieces_sold"], a1["pieces_returned"], a1["net_pieces"], a1["target_pieces"]) == (3, 1, 2, 10), str(a1)[:300]))
    check("report_sa1_values_return_net_of_line_discount", lambda: (a1 and (a1["sales_value"], a1["returns_value"], a1["net_value"]) == (290.0, 90.0, 200.0), str(a1)[:300]))
    check("report_sa1_commission_per_piece_returns_netted", lambda: (a1 and (a1["commission_earned"], a1["commission_reversed"], a1["commission_due"]) == (15.0, 5.0, 10.0), str(a1)[:300]))
    check("report_sa2_percent_commission", lambda: (a2 and (a2["pieces_sold"], a2["sales_value"], a2["commission_due"]) == (2, 200.0, 4.0), str(a2)[:300]))
    check("report_sa3_newest_rule_applies", lambda: (a3 and a3["commission_due"] == 4.0 and a3["rule"]["rate"] == 4.0, str(a3)[:300]))
    check("report_no_rule_flagged", lambda: (a4 and a4["no_rule"] and a4["commission_due"] == 0.0 and b1 and b1["no_rule"], str(a4)[:200]))
    pieces_a = sum(r["pieces_sold"] for r in rep_o["rows"] if r["branch"] == WA)
    check("report_sale_without_salesperson_not_counted", lambda: (pieces_a == 7 and all(r["sales_person"] for r in rep_o["rows"]), f"branch A pieces {pieces_a}"))
    check("report_other_branch_row_separate", lambda: (b1 and b1["branch"] == WB and b1["pieces_sold"] == 1 and b1["target_pieces"] == 5, str(b1)[:200]))
    from paris_erp import sales_team_logic as L
    check("report_totals_match_rows", lambda: (L.totals_match(rep_o), str(rep_o["totals"])[:200]))
    check("report_detail_lines_present", lambda: (any(x["kind"] == "return" and x["sales_person"] == SA1 for x in rep_o["lines"]), ""))
    rep_acc = as_user(U["acc"], lambda: T.sales_team_report(MONTH))
    check("report_accountant_all_branches_with_values", lambda: ({SA1, SB1} <= {r["sales_person"] for r in rep_acc["rows"]} and has_values(rep_acc), ""))
    rep_a = as_user(U["mgr_a"], lambda: T.sales_team_report(MONTH))
    check("report_manager_his_branch_only", lambda: (rep_a["rows"] and all(r["branch"] == WA for r in rep_a["rows"]) and SB1 not in {r["sales_person"] for r in rep_a["rows"]}, ""))
    check("report_manager_not_selling_sees_values", lambda: (has_values(rep_a), ""))
    rep_b = as_user(U["mgr_b"], lambda: T.sales_team_report(MONTH))
    check("report_other_manager_sees_none_of_a", lambda: ({r["sales_person"] for r in rep_b["rows"]} == {SB1}, str([r["sales_person"] for r in rep_b["rows"]])))
    check("report_other_branch_filter_refused", lambda: refused(lambda: as_user(U["mgr_b"], lambda: T.sales_team_report(MONTH, branch=WA)), "NOT_YOUR_BRANCH"))
    check("report_other_person_filter_shows_nothing", lambda: (not as_user(U["mgr_b"], lambda: T.sales_team_report(MONTH, sales_person=SA1))["rows"], ""))
    rep_s = as_user(U["spu"], lambda: T.sales_team_report(MONTH))
    check("report_salesperson_own_rows_only", lambda: ({r["sales_person"] for r in rep_s["rows"]} == {SA1} and rep_s["scope"] == "own", str(rep_s.get("scope"))))
    my = as_user(U["spu"], lambda: T.my_sales(MONTH, detail=1))
    # a salesperson's login is a branch user (deny by default): the blind drawer rule closes money to him, pieces and target stay
    check("my_sales_own_pieces_and_target", lambda: ({r["sales_person"] for r in my["rows"]} == {SA1} and (my["rows"][0]["net_pieces"], my["rows"][0]["target_pieces"]) == (2, 10)
                                                     and all(x["sales_person"] == SA1 for x in my["lines"]) and not has_values(my), str(my["rows"])[:200]))
    my2 = as_user(U["cashier2"], lambda: T.my_sales(MONTH, detail=1))
    check("my_sales_cashier_salesperson_pieces_only", lambda: ({r["sales_person"] for r in my2["rows"]} == {SA2} and my2["rows"][0]["pieces_sold"] == 2
                                                               and not has_values(my2) and my2["values_shown"] is False, str(my2["rows"])[:200]))
    check("my_sales_cashier_salesperson_values_control", lambda: (a2["commission_due"] == 4.0, "the owner sees them"))
    check("my_sales_not_linked_refused", lambda: refused(lambda: as_user(U["cashier"], lambda: T.my_sales(MONTH)), "NOT_A_SALESPERSON"))
    check("report_refused_cashier", lambda: refused(lambda: as_user(U["cashier"], lambda: T.sales_team_report(MONTH)), "NOT_ALLOWED"))
    check("report_refused_plain_user", lambda: refused(lambda: as_user(U["plain"], lambda: T.sales_team_report(MONTH)), "NOT_ALLOWED"))
    check("report_bad_month_refused", lambda: raises(lambda: as_user(U["acc"], lambda: T.sales_team_report("2026-13")), "BAD_PAYLOAD"))
    rules.append(rule(OWNER, U["mgr_b"], "SALES-REPORT", "Block"))
    check("report_block_rule_refuses_manager", lambda: refused(lambda: as_user(U["mgr_b"], lambda: T.sales_team_report(MONTH)), "NOT_ALLOWED"))
    lst_a = as_user(U["mgr_a"], lambda: T.list_sales_people())
    check("list_people_manager_own_branch", lambda: ({x["sales_person"] for x in lst_a["sales_people"]} == {SA1, SA2, SA3, SA4, SA5}, ""))
    lst_s = as_user(U["spu"], lambda: T.list_sales_people())
    check("list_people_salesperson_himself_only", lambda: ({x["sales_person"] for x in lst_s["sales_people"]} == {SA1}
                                                           and all(x["user"] is None for x in lst_s["sales_people"]), ""))
    lr_s = as_user(U["spu"], lambda: T.list_rules())
    check("list_rules_salesperson_own_only", lambda: ({x["sales_person"] for x in lr_s["rules"]} == {SA1}, ""))
    lr_a = as_user(U["mgr_a"], lambda: T.list_rules())
    check("list_rules_manager_rates_control", lambda: (any(x["sales_person"] == SA1 and x["rate"] == 5 for x in lr_a["rules"])
                                                       and not any(x["sales_person"] == SB1 for x in lr_a["rules"]), ""))
    lr_c = as_user(U["cashier2"], lambda: T.list_rules())
    check("list_rules_cashier_salesperson_no_rates", lambda: (lr_c["rules"] and all(x["rate"] is None for x in lr_c["rules"]), ""))

    # ---------------------------------------------------------------- document hooks: lists, single documents, shares, versions
    check("get_list_rules_other_branch_hidden", lambda: empty_or_refused(lambda: as_user(U["mgr_b"], lambda: frappe.get_list(RULE, filters={"branch": WA}, pluck="name"))))
    check("get_list_rules_own_branch_positive", lambda: (R1["name"] in as_user(U["mgr_a"], lambda: frappe.get_list(RULE, pluck="name")), ""))
    check("get_list_targets_cashier_empty", lambda: empty_or_refused(lambda: as_user(U["cashier"], lambda: frappe.get_list(TARGET, pluck="name"))))
    check("q_rule_cashier_salesperson_closed", lambda: (T.q_rule(U["cashier2"]) == "1=0", T.q_rule(U["cashier2"])))
    check("q_target_salesperson_own", lambda: (SA1 in T.q_target(U["spu"]) and SA2 not in T.q_target(U["spu"]), T.q_target(U["spu"])))
    tdoc = frappe.get_doc(TARGET, T1["name"])
    check("doc_permission_other_branch_refused", lambda: (T.doc_permission(tdoc, "read", U["mgr_b"]) is False, ""))
    check("doc_permission_own_branch_positive", lambda: (T.doc_permission(tdoc, "read", U["mgr_a"]) is True, ""))
    check("doc_permission_write_refused_even_own_branch", lambda: (T.doc_permission(tdoc, "write", U["mgr_a"]) is False, ""))
    check("doc_permission_salesperson_own_target", lambda: (T.doc_permission(tdoc, "read", U["spu"]) is True and T.doc_permission(tdoc, "read", U["spu3"]) is False, ""))

    def share():
        frappe.get_doc({"doctype": "DocShare", "share_doctype": RULE, "share_name": R1["name"], "user": U["mgr_b"], "read": 1}).insert(ignore_permissions=True)
    check("docshare_refused", lambda: refused(share, "SALES_NO_SHARE"))
    check("docshare_guard_control_other_doctype", lambda: (T.guard_share(frappe._dict(share_doctype="ToDo", share_name="x")) is None, ""))
    check("version_rows_hidden_from_non_owner", lambda: ("PARIS Commission Rule" in T.q_version(U["acc"]) and T.q_version(OWNER) == "", ""))
    check("version_permission", lambda: (T.version_permission(frappe._dict(ref_doctype=RULE), "read", U["acc"]) is False
                                         and T.version_permission(frappe._dict(ref_doctype=RULE), "read", OWNER) is True
                                         and T.version_permission(frappe._dict(ref_doctype="ToDo"), "read", U["acc"]) is True, ""))
    check("no_version_rows_kept", lambda: (frappe.db.count("Version", {"ref_doctype": ["in", [RULE, TARGET]], "creation": [">=", T0]}) == 0, ""))

    # ---------------------------------------------------------------- the «fast» invoice: two salespeople on the SAME item (design 24 Dec 2026)
    # the screen keeps one line per salesperson; the server takes the two rows of one item: stock down by 2, each row its salesperson, each
    # salesperson his own piece and commission (SA1 per piece 5, SA3 per piece 4: the rules above)
    rep_before = as_user(U["acc"], lambda: T.sales_team_report(MONTH))
    st_before = flt(frappe.db.get_value("Bin", {"item_code": I4, "warehouse": WA}, "actual_qty"))
    r_two = sell(U["cashier"], PA, [ln(I4, sp=SA1), ln(I4, sp=SA3)], 200, sp=SA1)
    frappe.db.commit()
    rep_after = as_user(U["acc"], lambda: T.sales_team_report(MONTH))

    def delta(sp, key):
        a, b = row_of(rep_after, sp), row_of(rep_before, sp)
        return round(flt((a or {}).get(key)) - flt((b or {}).get(key)), 2)
    check("two_salespeople_same_item_two_rows", lambda: (line_sp(r_two["invoice"]) == [(I4, SA1), (I4, SA3)], str(line_sp(r_two["invoice"]))))
    check("two_salespeople_same_item_stock_down_by_two",
          lambda: (st_before - flt(frappe.db.get_value("Bin", {"item_code": I4, "warehouse": WA}, "actual_qty")) == 2, str(st_before)))
    check("two_salespeople_same_item_each_his_piece_and_commission",
          lambda: ((delta(SA1, "pieces_sold"), delta(SA1, "commission_earned"), delta(SA3, "pieces_sold"), delta(SA3, "commission_earned")) == (1, 5.0, 1, 4.0),
                   str((delta(SA1, "pieces_sold"), delta(SA1, "commission_earned"), delta(SA3, "pieces_sold"), delta(SA3, "commission_earned")))))

    # ---------------------------------------------------------------- a manager selling himself sees pieces only (blind drawer rule)
    try:
        PA2 = make_profile("PA2", WA, [U["mgr_a"]], cust)
        frappe.db.commit()
        op2 = open_shift(U["mgr_a"], PA2)
        rep_sell = as_user(U["mgr_a"], lambda: T.sales_team_report(MONTH))
        check("report_manager_selling_pieces_only", lambda: (rep_sell["rows"] and not has_values(rep_sell) and rep_sell["values_shown"] is False, ""))
        check("report_manager_selling_rule_rates_closed", lambda: (T.q_rule(U["mgr_a"]) == "1=0", ""))
        try:
            with pos_guard.cashier_api():
                frappe.get_doc("POS Opening Entry", op2).cancel()
            frappe.db.commit()
        except Exception as e:  # noqa: BLE001
            frappe.db.rollback()
            _info(f"manager's test shift not cancelled: {_err(e)}")
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _out("manager_selling_setup", False, _err(e))

    # ---------------------------------------------------------------- an owner designated: D-036
    had_owner = OW.owner_account()
    try:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()
        OWN = OW.owner_account()
        check("d036_owner_designated_for_this_block", lambda: bool(OWN))
        check("d036_system_manager_refused", lambda: refused(lambda: as_user(U["sysmgr"], lambda: T.sales_team_report(MONTH)), "COMPANY_FIGURES"))
        check("d036_administrator_report_refused", lambda: refused(lambda: T.sales_team_report(MONTH), "COMPANY_FIGURES"))
        check("d036_administrator_rule_refused", lambda: refused(lambda: T.set_commission_rule(SA1, "Per Piece", 7, WHY + " admin"), "COMPANY_FIGURES"))
        check("d036_administrator_list_hook_closed", lambda: (T.q_rule("Administrator") == "1=0" and T.q_target(U["sysmgr"]) == "1=0", ""))
        for label, path, fd in (("rest", f"/api/resource/{RULE}", {}), ("client_get_list", "/api/method/frappe.client.get_list", {"doctype": TARGET}),
                                ("reportview", "/api/method/frappe.desk.reportview.get", {"doctype": RULE})):
            check(f"d036_administrator_route_{label}_refused", lambda path=path, fd=fd: refused(lambda: T.refuse_request("Administrator", path, fd), "COMPANY_FIGURES"))
            check(f"d036_system_manager_route_{label}_refused", lambda path=path, fd=fd: refused(lambda: T.refuse_request(U["sysmgr"], path, fd), "COMPANY_FIGURES"))
        check("d036_owner_route_positive", lambda: (T.refuse_request(OWN, f"/api/resource/{RULE}", {}) is None, ""))
        check("d036_accountant_route_positive", lambda: (T.refuse_request(U["acc"], f"/api/resource/{RULE}", {}) is None, ""))
        check("d036_owner_report_positive", lambda: (bool(as_user(OWN, lambda: T.sales_team_report(MONTH))["rows"]), ""))
        check("d036_accountant_report_positive", lambda: (bool(as_user(U["acc"], lambda: T.sales_team_report(MONTH))["rows"]), ""))
        check("version_route_refused", lambda: refused(lambda: T.refuse_request(U["acc"], "/api/resource/Version", {"filters": json.dumps({"ref_doctype": RULE})}),
                                                         "PERMISSION"))
        check("version_route_control", lambda: (T.refuse_request(U["acc"], "/api/resource/Version", {}) is None, ""))
        check("route_guard_registered", lambda: ("paris_erp.sales_team.before_request" in frappe.get_hooks("before_request")
                                                 and "paris_erp.sales_team.after_auth" in frappe.get_hooks("auth_hooks"), ""))
        frappe.db.rollback()
    finally:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", None, update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()
    _info(f"sales {S1} {r2['invoice']} return {RET}; started {T0}")


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_f5_runtime", "exec"), {"__name__": "__paris_f5__"})

print("INFO paris_f5 end of script", flush=True)
