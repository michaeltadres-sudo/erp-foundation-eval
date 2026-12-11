"""F15 (D-083) anomalies on a real site: piped into `bench --site frontend console` by paris-features.yml (fake data only, TEST users with
random passwords; only CHECK / INFO lines are printed; an unexpected error prints a FAIL line, never a traceback).
Data: two POS Profiles on two TEST branches; POS sales (is_pos) made under the cashier API flag: a duplicate pair, a high discount on each
branch (one made by the branch manager himself), a price edited at the till (made by the cashier), a return without an original invoice,
three sales cancelled by one manager, a stock receipt and a sale below its cost.
Checks: the run writes one row per finding (rules, branches, people), a rerun adds nothing; who sees which row (branch managers only their branch,
nobody the rows about himself, cost rows only for who sees cost, the cashier nothing, a non-owner System Manager nothing once an owner is designated:
D-036); the rows cannot be changed or deleted, not even by Administrator; the child rows are scoped; the owner's settings (non-owner refused,
reason required, logged); D-097 per-person rules (Block, Ask, a Grant cannot open a fixed guard); run_now bounds; the owner's WhatsApp summary
is queued Pending and holds no document, customer or figure; the daily report's counts for the owner only.
Script shape: bench console is an EMBEDDED IPython shell; in IPython 8 a function defined there cannot see the
shell's own top-level names, so the whole script is one raw string run by exec() in a fresh namespace (blank lines are then safe)."""
SRC = r'''
import json
import secrets

import frappe
import frappe.client  # noqa: F401  (frappe.client.get / set_value / delete check the caller's permissions)
from frappe.utils import cint, flt

SYS = "paris_f15"
DT = "PARIS Anomaly"
PERSON = "PARIS Anomaly Person"
SI = "Sales Invoice"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)


def _out(name, ok, detail=""):
    print(f"CHECK {SYS} {name}={'PASS' if ok else 'FAIL'} {detail}".rstrip(), flush=True)


def _info(msg):
    print(f"INFO {SYS} {msg}", flush=True)


def _err(e):
    msg = str(e)
    if not msg.strip():          # a bare PermissionError keeps its reason in the message log: show it (diagnostics only)
        import traceback
        log = [str(m.get("message") if isinstance(m, dict) else m) for m in (getattr(frappe.local, "message_log", None) or [])][-1:]
        where = [f"{f.name}:{f.lineno}" for f in traceback.extract_tb(e.__traceback__)[-4:]]
        msg = f"{' '.join(log)} at {' < '.join(reversed(where))}"
    return f"{type(e).__name__}: {msg[:300]}".replace("\n", " ")


def check(name, fn):
    """Runs one check; any unexpected error is a FAIL line with the error text (the console must never print a traceback)."""
    try:
        r = fn()
        ok, detail = (r if isinstance(r, tuple) else (r, ""))
        _out(name, bool(ok), detail)
        return bool(ok)
    except Exception as e:  # noqa: BLE001
        _out(name, False, _err(e))
        return False


def refused(fn, code=None):
    """True ONLY when the call raises PermissionError (and, when given, the message carries the PARIS code). An empty result is no refusal."""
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
    email = f"f15.{key}.{TAG}@example.com"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"F15 {key}", "send_welcome_email": 0,
                        "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_customer(key, base):
    c = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST F15 {key} {TAG}", "customer_type": "Individual",
                        "customer_group": base.customer_group, "territory": base.territory})
    c.insert(ignore_permissions=True)
    return c.name


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST F15 {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                        "account_for_change_amount": CASH, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST F15 anomaly profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def sale(profile, wh, customer, lines, user=None, discount=0, is_return=False, update_stock=0):
    """A POS sale (is_pos) as the cashier API makes it (its request flag), by `user` (default Administrator); paid in cash in full."""
    from paris_erp import pos_guard

    def mk():
        sign = -1 if is_return else 1
        d = frappe.get_doc({"doctype": SI, "company": COMPANY, "customer": customer, "is_pos": 1, "pos_profile": profile, "update_stock": update_stock,
                            "set_warehouse": wh, "selling_price_list": "TEST RETAIL", "ignore_pricing_rule": 1, "is_return": 1 if is_return else 0,
                            "additional_discount_percentage": discount, "account_for_change_amount": CASH,
                            "items": [{"item_code": it, "qty": sign * q, "rate": r, "price_list_rate": plr, "warehouse": wh} for it, q, r, plr in lines],
                            "payments": [{"mode_of_payment": "Cash", "amount": 0, "account": CASH}]})
        d.flags.ignore_permissions = True
        with pos_guard.cashier_api():
            d.insert()
            d.payments[0].amount = flt(d.rounded_total or d.grand_total)
            d.save()
            d.submit()
        return d.name
    return as_user(user, mk) if user else mk()


def cancel_as(user, name):
    from paris_erp import pos_guard

    def go():
        d = frappe.get_doc(SI, name)
        d.flags.ignore_permissions = True
        with pos_guard.cashier_api():
            d.cancel()
    as_user(user, go)


def rows_of(names):
    """Every anomaly row (read as Administrator, no permission) whose documents name one of `names`."""
    out = {}
    for r in frappe.get_all(DT, fields=["name", "rule", "branch", "actor", "cost_rule", "documents", "figures", "evidence"], limit_page_length=0):
        docs = {d[1] for d in json.loads(r.documents or "[]")}
        if docs & set(names):
            out[r.name] = r
    return out


def one(rows, rule, doc):
    hits = [r for r in rows.values() if r.rule == rule and doc in {d[1] for d in json.loads(r.documents or "[]")}]
    return hits[0].name if len(hits) == 1 else None


def seen(user, names):
    """The rows of `names` the user's list shows; 'refused' when the list itself is refused."""
    def go():
        try:
            return set(frappe.get_list(DT, filters={"name": ["in", list(names)]}, pluck="name", limit_page_length=0))
        except frappe.PermissionError:
            return "refused"
    return as_user(user, go)


def run():
    global TODAY, CASH
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    from paris_erp import anomaly
    from paris_erp import clock
    from paris_erp import cost_guard
    from paris_erp import owner as OW
    from paris_erp import permission_rules as PR
    TODAY = clock.today()
    STARTED = frappe.utils.now_datetime()
    frappe.set_user("Administrator")
    CASH = get_bank_cash_account("Cash", COMPANY).get("account")
    # ---------------------------------------------------------------- setup
    whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0, "name": ["like", "TEST-WH-BR%"]}, pluck="name", order_by="name asc")
    if len(whs) < 3:
        whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0}, pluck="name", order_by="name asc")
    wa, wb = whs[-2], whs[-1]
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    priced = frappe.get_all("Item Price", filters={"price_list": "TEST RETAIL", "price_list_rate": [">", 0]}, fields=["item_code", "price_list_rate"],
                            order_by="item_code asc", limit_page_length=200)
    ok_items = [p for p in priced if frappe.db.get_value("Item", p.item_code, ["has_variants", "disabled"]) == (0, 0)]
    stock_items = [p for p in ok_items if cint(frappe.db.get_value("Item", p.item_code, "is_stock_item"))
                   and not frappe.db.exists("Stock Ledger Entry", {"item_code": p.item_code, "warehouse": wa, "is_cancelled": 0})]
    item, RATE = ok_items[0].item_code, flt(ok_items[0].price_list_rate)
    item2 = ok_items[1].item_code
    citem = stock_items[0] if stock_items else None
    if not citem:           # every priced item already has stock in branch A on this site: a fresh fake item gives a known cost
        try:
            src = frappe.get_doc("Item", item)
            code = f"TEST-F15-COST-{TAG}"
            frappe.get_doc({"doctype": "Item", "item_code": code, "item_name": f"TEST F15 cost item {TAG}", "item_group": src.item_group,
                            "stock_uom": src.stock_uom, "is_stock_item": 1, "include_item_in_manufacturing": 0}).insert(ignore_permissions=True)
            frappe.get_doc({"doctype": "Item Price", "price_list": "TEST RETAIL", "item_code": code, "price_list_rate": 100}).insert(ignore_permissions=True)
            frappe.db.commit()
            citem = frappe._dict(item_code=code, price_list_rate=100)
        except Exception as e:  # noqa: BLE001
            frappe.db.rollback()
            _info(f"fake cost item not made: {_err(e)}")
    U = {"cashier_a": make_user("cashier", ["PARIS Cashier"]), "mgr_a": make_user("mgra", ["PARIS Branch Manager"]),
         "mgr_b": make_user("mgrb", ["PARIS Branch Manager"]), "acc": make_user("acc", ["Accounts Manager"]),
         "acc2": make_user("acc2", ["Accounts Manager"]), "sysmgr": make_user("sys", ["System Manager"]), "owner_t": make_user("ownr", ["System Manager"])}
    CW = {k: make_customer(f"walkin {k}", base) for k in ("A", "B")}
    CA, CB = make_customer("A", base), make_customer("B", base)
    PA = make_profile("A", wa, [U["cashier_a"], U["mgr_a"]], CW["A"])
    PB = make_profile("B", wb, [U["mgr_b"]], CW["B"])
    frappe.db.commit()
    _info(f"branches A={wa} B={wb} item={item} cost item={citem and citem.item_code} today={TODAY}")
    S = {}
    check("setup_duplicate_pair", lambda: bool(S.update(D1=sale(PA, wa, CA, [(item, 1, RATE, RATE), (item2, 1, RATE, RATE)]),
                                                        D2=sale(PA, wa, CA, [(item, 1, RATE, RATE), (item2, 1, RATE, RATE)])) or True))
    check("setup_high_discount_branch_b", lambda: bool(S.update(H1=sale(PB, wb, CB, [(item, 2, RATE, RATE)], discount=40)) or True))
    def by_manager_a():
        # ERPNext refuses a branch manager the read of the receivable account when he makes the invoice himself on this test site
        # (check_account_permission); the sale is made here and recorded as his, which is what the rule reads (owner, modified_by).
        S["M1"] = sale(PA, wa, CA, [(item, 3, RATE, RATE)], discount=50)
        frappe.db.set_value(SI, S["M1"], {"owner": U["mgr_a"], "modified_by": U["mgr_a"]}, update_modified=False)
        return True
    check("setup_high_discount_by_manager_a_himself", by_manager_a)
    check("setup_price_edited_by_cashier", lambda: bool(S.update(P1=sale(PA, wa, CA, [(item2, 1, round(RATE / 2, 2), RATE)], user=U["cashier_a"])) or True))
    check("setup_return_without_original", lambda: bool(S.update(R1=sale(PB, wb, CB, [(item, 1, RATE, RATE)], is_return=True)) or True))
    def cancels():
        for k in ("C1", "C2", "C3"):
            S[k] = sale(PB, wb, CB, [(item2, 4 + int(k[1]), RATE, RATE)])
            cancel_as(U["mgr_b"], S[k])
        return all(frappe.db.get_value(SI, S[k], "docstatus") == 2 for k in ("C1", "C2", "C3"))
    check("setup_three_cancels_by_manager_b", cancels)
    def below_cost():
        if not citem:
            return False, "no stock item without stock in branch A"
        cost = round(flt(citem.price_list_rate) * 3, 2)
        se = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Receipt", "company": COMPANY,
                             "items": [{"item_code": citem.item_code, "qty": 5, "basic_rate": cost, "t_warehouse": wa}]})
        se.insert(ignore_permissions=True)
        se.submit()
        S["SE"] = se.name
        S["BC"] = sale(PA, wa, CA, [(citem.item_code, 1, flt(citem.price_list_rate), flt(citem.price_list_rate))], update_stock=1)
        inc = flt(frappe.db.get_value("Sales Invoice Item", {"parent": S["BC"]}, "incoming_rate"))
        return inc > flt(citem.price_list_rate), f"incoming {inc} price {citem.price_list_rate}"
    check("setup_stock_receipt_and_sale_below_cost", below_cost)
    frappe.db.commit()
    mine = list(S.values())
    # ---------------------------------------------------------------- the run
    new = anomaly.run(TODAY)
    frappe.db.commit()
    rows = rows_of(mine)
    _info(f"run new={len(new)} mine={len(rows)} {sorted((r.rule, r.branch) for r in rows.values())}")
    R = {"dup": one(rows, "dup_invoice", S.get("D2")), "h1": one(rows, "high_discount", S.get("H1")), "m1": one(rows, "high_discount", S.get("M1")),
         "p1": one(rows, "price_edited", S.get("P1")), "r1": one(rows, "return_no_original", S.get("R1")), "cx": one(rows, "many_cancels", S.get("C1")),
         "bc": one(rows, "below_cost", S.get("BC")), "se": one(rows, "stock_adjust", S.get("SE"))}
    get = lambda k: rows.get(R[k]) if R[k] else None  # noqa: E731
    check("run_duplicate_found_on_branch_a", lambda: (bool(get("dup")) and get("dup").branch == wa, str(R)))
    check("run_high_discount_each_branch", lambda: (bool(get("h1")) and get("h1").branch == wb and bool(get("m1")) and get("m1").branch == wa, str(R)))
    check("run_manager_named_as_actor", lambda: (get("m1") and get("m1").actor == U["mgr_a"], str(get("m1") and get("m1").actor)))
    check("run_price_edited_found", lambda: (bool(get("p1")) and get("p1").actor == U["cashier_a"], str(R["p1"])))
    check("run_return_without_original_found", lambda: (bool(get("r1")) and get("r1").branch == wb, str(R["r1"])))
    check("run_three_cancels_found_with_the_canceller", lambda: (bool(get("cx")) and get("cx").actor == U["mgr_b"], str(get("cx") and get("cx").actor)))
    check("run_below_cost_found_as_cost_row", lambda: (bool(get("bc")) and cint(get("bc").cost_rule) == 1, str(R["bc"])))
    from paris_erp import limits
    SETUP = bool(limits.setup_load_mode())          # in setup mode the stock load is not listed (the rule's own exemption)
    if SETUP:
        check("run_stock_receipt_not_listed_in_setup_mode", lambda: (not get("se"), f"setup mode on, row={R['se']}"))
    else:
        check("run_stock_receipt_listed_as_cost_row", lambda: (bool(get("se")) and cint(get("se").cost_rule) == 1, str(R["se"])))
    check("run_no_finding_for_a_normal_sale_pair_on_two_branches", lambda: not one(rows, "dup_invoice", S.get("H1")))
    def people_m1():
        users = set(frappe.get_all(PERSON, filters={"parent": R["m1"], "parenttype": DT}, pluck="user"))
        return U["mgr_a"] in users, str(users)
    check("run_people_hold_the_manager", people_m1)
    again = anomaly.run(TODAY)
    frappe.db.commit()
    check("rerun_adds_nothing", lambda: (len(again) == 0 and len(rows_of(mine)) == len(rows), f"new={len(again)}"))
    # the owner's WhatsApp summary: Pending, a count only
    def wa_ok():
        log = frappe.get_all("PARIS Audit Log", filters={"event": "anomaly_run"}, fields=["details"], order_by="creation desc", limit_page_length=5)
        names = [json.loads(x.details or "{}").get("whatsapp") for x in log]
        name = next((n for n in names if n), None)
        m = frappe.db.get_value("PARIS WhatsApp Message", name, ["status", "message", "sales_invoice"], as_dict=True) if name else None
        leak = [x for x in mine + [CA, CB, item, item2, str(RATE)] if m and x and x in (m.message or "")]
        return bool(m) and m.status == "Pending" and not m.sales_invoice and not leak, f"name={name} leak={leak}"
    check("owner_whatsapp_pending_count_only", wa_ok)
    check("owner_alert_in_the_app", lambda: bool(frappe.get_all("Notification Log", filters={"document_type": DT, "subject": ["like", "PARIS:%"],
                                                                                         "creation": [">=", STARTED]}, limit=1)))
    # ---------------------------------------------------------------- who sees what (no owner designated: Administrator is the owner)
    ids = [v for v in R.values() if v]
    vis = {k: seen(U[k], ids) for k in ("mgr_a", "mgr_b", "acc", "cashier_a")}
    _info("seen " + json.dumps({k: (sorted(x for x in R if R[x] in v) if isinstance(v, set) else v) for k, v in vis.items()}))
    check("manager_a_sees_his_branch_rows", lambda: (isinstance(vis["mgr_a"], set) and {R["dup"], R["p1"]} <= vis["mgr_a"], str(vis["mgr_a"])))
    check("manager_a_never_sees_the_row_about_himself", lambda: (isinstance(vis["mgr_a"], set) and R["m1"] not in vis["mgr_a"], str(R["m1"])))
    check("manager_a_never_sees_branch_b", lambda: (isinstance(vis["mgr_a"], set) and not {R["h1"], R["r1"], R["cx"]} & vis["mgr_a"], ""))
    check("manager_a_never_sees_cost_rows", lambda: (isinstance(vis["mgr_a"], set) and not {R["bc"], R["se"]} & vis["mgr_a"], ""))
    check("manager_b_sees_branch_b_only", lambda: (isinstance(vis["mgr_b"], set) and {R["h1"], R["r1"]} <= vis["mgr_b"]
                                                   and not {R["dup"], R["p1"], R["m1"]} & vis["mgr_b"], str(vis["mgr_b"])))
    check("manager_b_never_sees_his_own_cancels", lambda: (isinstance(vis["mgr_b"], set) and R["cx"] not in vis["mgr_b"], str(R["cx"])))
    def acc_all():
        want = {R[k] for k in ("dup", "h1", "m1", "p1", "r1", "cx")}
        if cost_guard.sees_cost(U["acc"]):
            want |= {R["bc"], R["se"]} - {None}
        return isinstance(vis["acc"], set) and want <= vis["acc"], f"missing={want - vis['acc'] if isinstance(vis['acc'], set) else vis['acc']}"
    check("accountant_sees_all_branches_positive_control", acc_all)
    check("cashier_sees_nothing", lambda: (vis["cashier_a"] == "refused" or not vis["cashier_a"], str(vis["cashier_a"])))
    check("manager_a_refused_row_about_himself_by_name", lambda: as_user(U["mgr_a"], lambda: refused(lambda: frappe.client.get(DT, R["m1"]))))
    check("manager_a_refused_branch_b_row_by_name", lambda: as_user(U["mgr_a"], lambda: refused(lambda: frappe.client.get(DT, R["h1"]))))
    check("manager_a_refused_cost_row_by_name", lambda: as_user(U["mgr_a"], lambda: refused(lambda: frappe.client.get(DT, R["se"] or R["bc"]))))
    check("manager_a_count_of_hidden_rows_zero", lambda: as_user(U["mgr_a"], lambda: frappe.client.get_count(DT, filters={"name": ["in", [R["m1"], R["h1"], R["se"]]]}) == 0))
    check("manager_a_reads_his_branch_row_positive_control", lambda: as_user(U["mgr_a"], lambda: frappe.client.get(DT, R["dup"]).get("rule") == "dup_invoice"))
    def person_rows():
        try:
            got = frappe.get_list(PERSON, filters={"parent": ["in", [R["m1"], R["cx"]]]}, fields=["user"], parent_doctype=DT, limit_page_length=0)
        except frappe.PermissionError as e:
            return True, _err(e)
        return not got, str(got)
    check("manager_a_child_rows_of_hidden_rows_empty", lambda: as_user(U["mgr_a"], person_rows))
    def acc_person_rows():
        got = frappe.get_list(PERSON, filters={"parent": R["m1"]}, fields=["user"], parent_doctype=DT, limit_page_length=0)
        return U["mgr_a"] in {g.user for g in got}, str(got)
    check("accountant_reads_child_rows_positive_control", lambda: as_user(U["acc"], acc_person_rows))
    # review F15 #4: a lookup by conditions would tell a manager whether a row about him exists ('hidden' against 'missing')
    q = {"doctype": DT, "filters": json.dumps({"rule": "high_discount", "actor": U["mgr_a"]})}
    check("manager_a_refused_lookup_by_filters_rest", lambda: as_user(U["mgr_a"], lambda: refused(
        lambda: anomaly.refuse_request(U["mgr_a"], "/api/method/frappe.client.get_value", dict(q, fieldname="name")), "PERMISSION")))
    check("manager_a_refused_lookup_by_filters_cmd", lambda: as_user(U["mgr_a"], lambda: refused(
        lambda: anomaly.refuse_request(U["mgr_a"], "/", dict(q, cmd="frappe.client.get")), "PERMISSION")))
    check("manager_a_lookup_by_name_passes_the_guard_positive_control", lambda: as_user(U["mgr_a"], lambda: anomaly.refuse_request(
        U["mgr_a"], "/api/method/frappe.client.get", {"doctype": DT, "name": R["dup"]}) is None))
    check("cashier_refused_anomaly_list", lambda: as_user(U["cashier_a"], lambda: refused(lambda: anomaly.anomaly_list())))
    check("cashier_refused_row_by_name", lambda: as_user(U["cashier_a"], lambda: refused(lambda: frappe.client.get(DT, R["p1"]))))
    def mgr_list():
        got = anomaly.anomaly_list()
        names = {r["name"] for r in got}
        return R["dup"] in names and R["m1"] not in names and all("figures" not in r for r in got), f"rows={len(got)}"
    check("manager_a_list_screen_scoped_and_without_figures", lambda: as_user(U["mgr_a"], mgr_list))
    check("accountant_list_screen_has_figures", lambda: as_user(U["acc"], lambda: any(r["name"] == R["dup"] and "figures" in r for r in anomaly.anomaly_list())))
    # ---------------------------------------------------------------- the rows are written by the run only, never changed or deleted
    check("accountant_cannot_change_row", lambda: as_user(U["acc"], lambda: refused(lambda: frappe.client.set_value(DT, R["dup"], "evidence", "x"))))
    check("manager_cannot_delete_row", lambda: as_user(U["mgr_a"], lambda: refused(lambda: frappe.client.delete(DT, R["dup"]))))
    def admin_edit():
        d = frappe.get_doc(DT, R["m1"])
        d.people = []
        return d.save(ignore_permissions=True)
    check("administrator_cannot_change_row", lambda: refused(admin_edit, "ANOMALY_LOCKED"))
    check("administrator_cannot_delete_row", lambda: refused(lambda: frappe.delete_doc(DT, R["m1"], force=True, ignore_permissions=True), "ANOMALY_LOCKED"))
    check("administrator_cannot_insert_row_by_hand", lambda: refused(lambda: frappe.get_doc({
        "doctype": DT, "rule": "dup_invoice", "day": TODAY, "anomaly_key": f"fake:{TAG}", "evidence": "x"}).insert(ignore_permissions=True), "ANOMALY_LOCKED"))
    check("row_people_unchanged", lambda: U["mgr_a"] in set(frappe.get_all(PERSON, filters={"parent": R["m1"]}, pluck="user")))
    frappe.db.rollback()
    # ---------------------------------------------------------------- run_now
    check("run_now_refused_to_branch_manager", lambda: as_user(U["mgr_a"], lambda: refused(lambda: anomaly.run_now(str(TODAY)))))
    check("run_now_refuses_a_future_day", lambda: raises(lambda: anomaly.run_now(str(frappe.utils.add_days(TODAY, 3))), "BAD_PAYLOAD"))
    check("run_now_by_accountant_positive_control", lambda: as_user(U["acc"], lambda: (lambda r: (r.get("done") is True and "new" not in r, str(r)))(
        anomaly.run_now(str(TODAY)))))
    check("run_now_by_owner_gets_the_count", lambda: as_user(OW.owner_account() or "Administrator", lambda: (lambda r: (r.get("new") == 0, str(r)))(
        anomaly.run_now(str(TODAY)))))
    frappe.db.commit()
    # ---------------------------------------------------------------- the owner's settings
    OWNER = OW.owner_account() or "Administrator"
    def change(field, value, reason=True):
        s = frappe.get_single("PARIS Settings")
        s.set(field, value)
        if reason:
            s.limit_change_reason = f"TEST F15 run {TAG} sets {field} to {value} at {secrets.token_hex(2)}"
        s.save(ignore_permissions=True)
    check("non_owner_system_manager_cannot_change_anomaly_rules", lambda: as_user(U["sysmgr"], lambda: refused(lambda: change("anomaly_high_discount_threshold", 90))))
    check("accountant_cannot_change_anomaly_rules", lambda: as_user(U["acc"], lambda: refused(lambda: change("anomaly_dup_invoice_on", 0))))
    # review F15 #1: a blank is stored as 0 and switches a rule off, so it is a change like any other
    check("accountant_cannot_blank_a_rule", lambda: as_user(U["acc"], lambda: refused(lambda: change("anomaly_dup_invoice_on", None))))
    check("accountant_cannot_blank_a_threshold", lambda: as_user(U["acc"], lambda: refused(lambda: change("anomaly_high_discount_threshold", ""))))
    check("anomaly_rules_unchanged_after_refusals", lambda: (lambda t, on: (flt(t) == 20 and on in (1, "1"), f"threshold={t} on={on}"))(
        frappe.db.get_single_value("PARIS Settings", "anomaly_high_discount_threshold"), frappe.db.get_single_value("PARIS Settings", "anomaly_dup_invoice_on")))
    check("owner_change_needs_a_fresh_reason", lambda: raises(lambda: as_user(OWNER, lambda: change(
        "anomaly_high_discount_threshold", 30, reason=False)), "REASON"))
    frappe.db.rollback()
    def owner_change():
        change("anomaly_high_discount_threshold", 30)
        logged = frappe.get_all("PARIS Audit Log", filters={"event": "limit_change", "reference_doctype": "PARIS Settings"}, fields=["details"],
                                order_by="creation desc", limit_page_length=1)
        ok = flt(frappe.db.get_single_value("PARIS Settings", "anomaly_high_discount_threshold")) == 30 and bool(logged) \
            and "anomaly_high_discount_threshold" in (logged[0].details or "")
        change("anomaly_high_discount_threshold", 20)
        return ok, f"logged={bool(logged)}"
    check("owner_changes_threshold_with_reason_logged", lambda: as_user(OWNER, owner_change))
    check("work_hours_out_of_range_refused", lambda: raises(lambda: as_user(OWNER, lambda: change("anomaly_work_end", 5000)), "BAD_PAYLOAD"))
    frappe.db.rollback()
    frappe.db.commit()
    # ---------------------------------------------------------------- D-097: the owner's per-person rules over the defaults

    def owner_rule(user, action, decision):
        def mk():
            r = frappe.get_doc({"doctype": "PARIS Permission Rule", "user": user, "action": action, "decision": decision,
                                "reason": f"TEST F15 rule for run {TAG} ({action} {decision})"})
            r.insert()
            return r.name
        return as_user(OWNER, mk)
    rules = []
    try:
        rules.append(owner_rule(U["acc"], "ANM-VIEW", "Block"))
        rules.append(owner_rule(U["acc"], "ANM-RUN", "Block"))
        rules.append(owner_rule(U["acc2"], "ANM-VIEW", "Ask"))
        rules.append(owner_rule(U["cashier_a"], "ANM-VIEW", "Grant"))
        frappe.db.commit()
        try:
            cash_acc = make_user("cashacc", ["PARIS Cashier", "Accounts User"])
            frappe.db.commit()
        except Exception as e:  # noqa: BLE001  the role guard may refuse the combination itself: then nobody holds it
            frappe.db.rollback()
            cash_acc, why = None, _err(e)
        if cash_acc:
            rules.append(owner_rule(cash_acc, "ANM-VIEW", "Grant"))
        frappe.db.commit()
        check("d097_block_closes_the_list_screen", lambda: as_user(U["acc"], lambda: refused(lambda: anomaly.anomaly_list(), "PERMISSION")))
        check("d097_block_closes_the_rows", lambda: (seen(U["acc"], ids) in ("refused", set()), str(seen(U["acc"], ids))))
        check("d097_block_stops_run_now", lambda: as_user(U["acc"], lambda: refused(lambda: anomaly.run_now(str(TODAY)), "PERMISSION")))
        check("d097_grant_cannot_open_the_fixed_cashier_guard", lambda: as_user(U["cashier_a"], lambda: refused(lambda: anomaly.anomaly_list())))
        check("d097_grant_cashier_still_sees_no_row", lambda: (seen(U["cashier_a"], ids) in ("refused", set()), str(seen(U["cashier_a"], ids))))
        if cash_acc:
            check("d097_grant_cashier_with_viewer_role_refused_list", lambda: as_user(cash_acc, lambda: refused(lambda: anomaly.anomaly_list())))
            check("d097_grant_cashier_with_viewer_role_sees_no_row", lambda: (seen(cash_acc, ids) in ("refused", set()), str(seen(cash_acc, ids))))
        else:
            check("d097_cashier_with_viewer_role_cannot_exist", lambda: (True, why))
        frappe.flags.in_test = True          # the owner's alert is written at the end of a request; flushed by hand here
        try:
            check("d097_ask_refuses_and_says_so", lambda: as_user(U["acc2"], lambda: refused(lambda: anomaly.anomaly_list(), "ASK_OWNER")))
            PR.flush_asks()
            check("d097_ask_alerts_the_owner", lambda: bool(frappe.get_all("Notification Log", filters={
                "for_user": OWNER, "subject": ["like", f"%{U['acc2']} ANM-VIEW%"]}, limit=1)))
        finally:
            frappe.flags.in_test = False
        check("d097_ask_rows_stay_closed", lambda: (seen(U["acc2"], ids) in ("refused", set()), str(seen(U["acc2"], ids))))
    finally:
        for n in rules:
            try:
                as_user(OWNER, lambda n=n: frappe.delete_doc("PARIS Permission Rule", n))
            except Exception as e:  # noqa: BLE001
                _info(f"rule {n} not removed: {_err(e)}")
        frappe.db.commit()
    check("d097_rule_removed_accountant_sees_again", lambda: (isinstance(seen(U["acc"], ids), set) and R["dup"] in seen(U["acc"], ids), ""))
    # ---------------------------------------------------------------- D-036: with an owner designated
    had_owner = frappe.db.get_single_value("PARIS Settings", "owner_account")
    try:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)     # for this block only
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        owner_now = OW.owner_account()
        check("d036_owner_designated_for_this_block", lambda: (bool(owner_now), str(owner_now)))
        check("d036_system_manager_refused_list_screen", lambda: as_user(U["sysmgr"], lambda: refused(lambda: anomaly.anomaly_list(), "PERMISSION")))
        check("d036_system_manager_sees_no_row", lambda: (seen(U["sysmgr"], ids) in ("refused", set()), str(seen(U["sysmgr"], ids))))
        check("d036_system_manager_refused_row_by_name", lambda: as_user(U["sysmgr"], lambda: refused(lambda: frappe.client.get(DT, R["dup"]))))
        check("d036_administrator_is_no_owner_now", lambda: refused(lambda: anomaly.anomaly_list(), "PERMISSION"))
        # review F15 #3: Frappe skips has_permission hooks for Administrator, so every route that names the doctypes is refused before it runs
        for label, path, fd in (("rest", f"/api/resource/{DT}/{R['dup']}", {}),
                                ("client_get", "/api/method/frappe.client.get", {"doctype": DT, "name": R["dup"]}),
                                ("form_load", "/api/method/frappe.desk.form.load.getdoc", {"doctype": DT, "name": R["dup"]}),
                                ("printview", "/printview", {"doctype": DT, "name": R["dup"]}),
                                ("child_rows", "/api/method/frappe.client.get_list", {"doctype": PERSON, "parent": DT})):
            check(f"d036_administrator_refused_route_{label}", lambda path=path, fd=fd: refused(lambda: anomaly.refuse_request("Administrator", path, fd),
                                                                                                "PERMISSION"))
            check(f"d036_system_manager_refused_route_{label}", lambda path=path, fd=fd: refused(lambda: anomaly.refuse_request(U["sysmgr"], path, fd),
                                                                                                 "PERMISSION"))
        if owner_now == U["owner_t"]:
            check("d036_owner_passes_the_route_guard_positive_control", lambda: anomaly.refuse_request(
                U["owner_t"], f"/api/resource/{DT}/{R['dup']}", {}) is None)
        if owner_now == U["owner_t"]:
            check("d036_owner_sees_every_row_with_figures", lambda: as_user(U["owner_t"], lambda: (lambda got: (
                set(ids) <= {r["name"] for r in got} and all("figures" in r for r in got), f"rows={len(got)}"))(anomaly.anomaly_list(days=2))))
            check("d036_owner_gets_counts_in_daily_report", lambda: as_user(U["owner_t"], lambda: (lambda c: (bool(c) and c["count"] >= len(ids), str(c)))(
                anomaly.owner_counts(TODAY))))
        check("d036_accountant_gets_no_counts", lambda: as_user(U["acc"], lambda: anomaly.owner_counts(TODAY) is None))
        check("d036_system_manager_gets_no_counts", lambda: as_user(U["sysmgr"], lambda: anomaly.owner_counts(TODAY) is None))
    finally:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", None, update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()


TODAY = None
CASH = None
try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_f15_runtime", "exec"), {"__name__": "__paris_f15__"})

print("INFO paris_f15 end of script", flush=True)
