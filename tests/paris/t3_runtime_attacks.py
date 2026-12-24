"""T3 daily branch report on a real site: piped into `bench --site frontend console` by paris-features.yml (fake data only, TEST users with
random passwords, TEST items; only CHECK / INFO lines are printed; an unexpected error prints a FAIL line, never a traceback).
A real day in branch A through the cashier API (two sales, one with a discount, one return, a shift closed with a counted shortage), then:
the figures of the report (sales, returns, discounts, payment methods, drawer expected vs counted, top items, out of stock, alerts) as deltas;
scope (cashier and an ordinary user nothing, a branch manager his branch only, another branch refused whatever the parameter, a manager
selling himself is blind); D-097 per-person rules (Block / Ask / Grant, a rule never opens another branch, an accountant only with the owner's
grant); D-036 (Administrator and a non-owner System Manager see no figures once an owner is designated); no cost anywhere; the desk page.
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import json
import secrets
import uuid

import frappe
from frappe.utils import add_days, flt, getdate

SYS = "paris_t3"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)
PAGE = "paris-daily-report"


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
    email = f"t3.{key}.{TAG}@example.com"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"T3 {key}", "send_welcome_email": 0,
                        "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST T3 {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 0,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST T3 daily report profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def make_item(key, rate, warehouse, qty, cost):
    base = frappe.get_all("Item", filters={"is_stock_item": 1, "has_variants": 0, "disabled": 0}, fields=["item_group", "stock_uom"], limit=1)[0]
    code = f"TEST-T3-{key}-{TAG}"
    frappe.get_doc({"doctype": "Item", "item_code": code, "item_name": f"TEST T3 {key} {TAG}", "item_group": base.item_group,
                    "stock_uom": base.stock_uom, "is_stock_item": 1, "include_item_in_manufacturing": 0}).insert(ignore_permissions=True)
    frappe.get_doc({"doctype": "Item Price", "price_list": "TEST RETAIL", "item_code": code, "price_list_rate": rate}).insert(ignore_permissions=True)
    cc = frappe.get_cached_value("Company", COMPANY, "cost_center")
    se = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Receipt", "company": COMPANY,
                         "items": [{"item_code": code, "qty": qty, "t_warehouse": warehouse, "basic_rate": cost, "cost_center": cc}]})
    se.insert(ignore_permissions=True)
    se.submit()
    return code


def rep(user, branch=None, day=None):
    from paris_erp import daily_report as DR
    return as_user(user, lambda: DR.get_daily_report(day=day, branch=branch))


def one(res, wh):
    for b in res.get("branches") or []:
        if b.get("branch") == wh:
            return b
    return None


def alert_codes(b):
    return [a.get("code") for a in (b or {}).get("alerts") or []]


def keys_of(x, out=None):
    out = set() if out is None else out
    if isinstance(x, dict):
        for k, v in x.items():
            out.add(str(k).lower())
            keys_of(v, out)
    elif isinstance(x, (list, tuple)):
        for v in x:
            keys_of(v, out)
    return out


def owner_rule(owner_user, user, action, decision, branch=None):
    def mk():
        r = frappe.get_doc({"doctype": "PARIS Permission Rule", "user": user, "action": action, "decision": decision, "branch": branch,
                            "reason": f"TEST T3 rule for run {TAG} ({action} {decision})"})
        r.insert()
        return r.name
    return as_user(owner_user, mk)


def drop_rule(owner_user, name):
    try:
        as_user(owner_user, lambda: frappe.delete_doc("PARIS Permission Rule", name))
    except Exception as e:  # noqa: BLE001
        _info(f"rule {name} not removed: {_err(e)}")
    frappe.db.commit()


def run():
    from paris_erp import audit_log
    from paris_erp import clock
    from paris_erp import daily_report as DR
    from paris_erp import owner as OW
    from paris_erp import pos_guard
    from paris_erp.api import pos as POS
    TODAY = clock.today()
    frappe.set_user("Administrator")
    # ---------------------------------------------------------------- setup
    whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0, "name": ["like", "TEST-WH-BR%"]}, pluck="name", order_by="name asc")
    if len(whs) < 2:
        whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0}, pluck="name", order_by="name asc")
    wa, wb = whs[-2], whs[-1]
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST T3 C {TAG}", "customer_type": "Individual", "customer_group": base.customer_group,
                           "territory": base.territory}).insert(ignore_permissions=True).name
    U = {"acc": make_user("acc", ["Accounts Manager"]), "mgr_a": make_user("mgra", ["PARIS Branch Manager"]), "mgr_b": make_user("mgrb", ["PARIS Branch Manager"]),
         "cashier": make_user("cash", ["PARIS Cashier"]), "plain": make_user("plain", []), "sysmgr": make_user("sys", ["System Manager"]),
         "owner_t": make_user("ownr", ["System Manager"]),
         # R3-1: a branch manager who also holds an accountant role is chain-wide for documents, but the report's default role opens only his own branch
         "mgracc_a": make_user("mgacca", ["PARIS Branch Manager", "Accounts User"]), "mgracc_x": make_user("mgaccx", ["PARIS Branch Manager", "Accounts Manager"])}
    PA = make_profile("A", wa, [U["cashier"], U["mgr_a"], U["mgracc_a"]], cust)
    PB = make_profile("B", wb, [U["mgr_b"]], cust)
    I1 = make_item("A", 100, wa, 5, 40)
    I2 = make_item("B", 50, wa, 1, 21)
    had_type = frappe.db.get_single_value("POS Settings", "invoice_type")
    if had_type and had_type != "Sales Invoice":
        frappe.db.set_single_value("POS Settings", "invoice_type", "Sales Invoice")
    frappe.db.commit()
    OWNER = OW.owner_account() or "Administrator"
    _info(f"branches A={wa} B={wb} profiles={PA},{PB} owner={'designated' if OW.owner_account() else 'Administrator'} today={TODAY}")

    # ---------------------------------------------------------------- the page and the gate exist
    check("page_installed", lambda: (bool(frappe.db.exists("Page", PAGE)), PAGE))
    def whitelisted():
        frappe.is_whitelisted(frappe.get_attr("paris_erp.daily_report.get_daily_report"))      # raises when not whitelisted
        return True
    check("method_is_whitelisted", whitelisted)

    before = one(rep(OWNER, wa), wa)
    check("owner_baseline_report_for_branch_a", lambda: (before is not None and before["branch"] == wa, str((before or {}).get("sales"))))

    # ---------------------------------------------------------------- a real day in branch A through the cashier API
    inv1 = inv2 = ret = closing = None
    counted = expected = None
    try:
        op = frappe.get_doc({"doctype": "POS Opening Entry", "period_start_date": frappe.utils.now(), "posting_date": TODAY, "company": COMPANY,
                             "pos_profile": PA, "user": U["cashier"], "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 500}]})
        op.insert(ignore_permissions=True)
        op.submit()
        frappe.db.commit()

        def sell(items, pay):
            payload = {"client_uuid": str(uuid.uuid4()), "pos_profile": PA, "items": items, "payments": [{"mode_of_payment": "Cash", "amount": pay}]}
            return as_user(U["cashier"], lambda: POS.submit_invoice(json.dumps(payload)))["invoice"]

        inv1 = sell([{"item_code": I1, "qty": 2, "discount_percentage": 10}], 500)
        inv2 = sell([{"item_code": I2, "qty": 1, "discount_percentage": 0}], 200)
        frappe.db.commit()
        row1 = frappe.get_all("Sales Invoice Item", filters={"parent": inv1, "item_code": I1}, pluck="name")[0]
        rp = {"client_uuid": str(uuid.uuid4()), "pos_profile": PA, "original_invoice": inv1, "lines": [{"row": row1, "qty": 1}]}
        rr = as_user(U["cashier"], lambda: POS.submit_return(json.dumps(rp)))
        ret = rr.get("invoice") or rr.get("return_invoice") or rr.get("name")
        frappe.db.commit()
        _info(f"sales {inv1} {inv2} return {ret}")
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _out("setup_day_in_branch_a", False, _err(e))

    def drawer_total(names):
        return sum(flt(frappe.db.get_value("Sales Invoice", n, "rounded_total")) or flt(frappe.db.get_value("Sales Invoice", n, "grand_total")) for n in names if n)

    mid = one(rep(OWNER, wa), wa)
    check("open_shift_shown_while_selling", lambda: ("SHIFT_OPEN" in alert_codes(mid) and any(s["user"] == U["cashier"] for s in mid["drawer"]["open_shifts"]),
                                                     str(alert_codes(mid))))
    check("cashier_selling_is_refused", lambda: refused(lambda: rep(U["cashier"], wa), "BLIND_COUNT"))
    try:
        expected = 500 + drawer_total([inv1, inv2, ret])
        counted = flt(expected - 7, 2)
        r = as_user(U["cashier"], lambda: POS.close_shift(PA, counted=json.dumps({"Cash": counted})))
        closing = r["closing"]
        frappe.db.commit()
        _info(f"closing {closing} expected {r.get('expected')} counted {r.get('counted')} differences {r.get('differences')}")
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _out("setup_closing_with_shortage", False, _err(e))

    after = one(rep(OWNER, wa), wa)

    def delta(path):
        a, b = after, before
        for k in path:
            a, b = a[k], b[k]
        return flt(a) - flt(b)

    t1, t2, tr = (drawer_total([n]) for n in (inv1, inv2, ret))
    check("sales_count_and_total", lambda: (delta(("sales", "count")) == 2 and abs(delta(("sales", "total")) - (t1 + t2)) < 0.01,
                                            f"count +{delta(('sales', 'count'))} total +{delta(('sales', 'total'))} want {t1 + t2}"))
    check("returns_count_and_total", lambda: (delta(("sales", "returns_count")) == 1 and abs(delta(("sales", "returns_total")) - abs(tr)) < 0.01,
                                              f"+{delta(('sales', 'returns_count'))} +{delta(('sales', 'returns_total'))} want {abs(tr)}"))
    check("net_total_is_sales_minus_returns", lambda: (abs(delta(("sales", "net_total")) - (t1 + t2 + tr)) < 0.01, str(after["sales"])))
    check("discount_of_the_sale", lambda: (abs(delta(("discounts", "total")) - 20) < 0.02 and delta(("discounts", "invoices_with_discount")) == 1,
                                           str(after["discounts"])))

    def cash_of(b):
        return sum(r["amount"] for r in b["payments"]["rows"] if r["mode"] == "Cash")

    check("cash_payments_net_of_change_and_refund", lambda: (abs((cash_of(after) - cash_of(before)) - (t1 + t2 + tr)) < 0.02,
                                                             f"{cash_of(before)} -> {cash_of(after)} want +{t1 + t2 + tr}"))
    check("top_items_has_the_sold_item", lambda: (any(t["item_code"] == I1 and t["qty"] >= 2 for t in after["top_items"]), str(after["top_items"][:5])))
    check("out_of_stock_lists_the_sold_out_item", lambda: (any(x["item_code"] == I2 for x in after["out_of_stock"]) and "OUT_OF_STOCK" in alert_codes(after),
                                                          str([x["item_code"] for x in after["out_of_stock"]][:10])))
    check("in_stock_item_not_listed_as_out", lambda: (not any(x["item_code"] == I1 for x in after["out_of_stock"]), ""))

    def drawer_row():
        for c in after["drawer"]["closings"]:
            if c["name"] == closing:
                return [r for r in c["rows"] if r["mode"] == "Cash"][0]
        return None

    def drawer_matches_closing():
        row = drawer_row()
        stored = frappe.get_all("POS Closing Entry Detail", filters={"parent": closing, "mode_of_payment": "Cash"},
                                fields=["expected_amount", "closing_amount"])[0]
        ok = (row is not None and abs(row["expected"] - flt(stored.expected_amount)) < 0.01 and abs(row["counted"] - flt(stored.closing_amount)) < 0.01
              and abs(row["difference"] - (flt(stored.closing_amount) - flt(stored.expected_amount))) < 0.01)
        return ok, f"report {row} stored {stored}"

    check("drawer_expected_vs_counted_from_the_closing", drawer_matches_closing)
    check("drawer_shortage_is_minus_seven", lambda: (drawer_row() is not None and abs(drawer_row()["difference"] + 7) < 0.02, str(drawer_row())))
    check("drawer_difference_alert", lambda: (any(a["code"] == "DRAWER_DIFF" and (closing or "no-closing") in a["text"] for a in after["alerts"]), str(alert_codes(after))))
    check("closed_shift_no_longer_open", lambda: (not any(s["user"] == U["cashier"] for s in after["drawer"]["open_shifts"]), str(after["drawer"]["open_shifts"])))
    check("returns_alert", lambda: ("RETURNS" in alert_codes(after), ""))

    # ---------------------------------------------------------------- no cost anywhere
    bad = {"cost", "valuation", "margin", "profit", "incoming", "buying"}
    check("owner_report_has_no_cost_field", lambda: (not [k for k in keys_of(after) if any(w in k for w in bad)], ""))

    # ---------------------------------------------------------------- scope: branch manager, other branch, cashier, ordinary user
    ra = rep(U["mgr_a"])
    check("manager_a_sees_his_branch_only", lambda: ([b["branch"] for b in ra["branches"]] == [wa] and ra["allowed_branches"] == [wa], str(ra["allowed_branches"])))
    check("manager_a_same_figures_as_owner", lambda: (one(ra, wa)["sales"] == after["sales"] and one(ra, wa)["drawer"] == after["drawer"], ""))
    check("manager_a_report_has_no_cost_field", lambda: (not [k for k in keys_of(ra) if any(w in k for w in bad)], ""))
    check("manager_a_chain_totals_hidden", lambda: (ra.get("chain") is None, str(ra.get("chain"))))
    rb = rep(U["mgr_b"])
    check("manager_b_never_sees_branch_a", lambda: (one(rb, wa) is None and [b["branch"] for b in rb["branches"]] == [wb]
                                                   and (closing or "no-closing") not in json.dumps(rb, default=str) and (inv1 or "x") not in json.dumps(rb, default=str),
                                                   str(rb["allowed_branches"])))
    check("manager_b_refused_branch_a", lambda: refused(lambda: rep(U["mgr_b"], wa), "NOT_YOUR_BRANCH"))
    for i, junk in enumerate([[wa], {"name": wa}, f"{wa}' or '1'='1", wa.lower() + " ", "%"]):
        check(f"manager_b_refused_odd_branch_{i}", lambda junk=junk: refused(lambda: rep(U["mgr_b"], junk), "NOT_YOUR_BRANCH"))
    check("manager_b_own_branch_positive", lambda: (one(rep(U["mgr_b"], wb), wb) is not None, ""))
    check("cashier_refused_after_closing", lambda: refused(lambda: rep(U["cashier"]), "BLIND_COUNT"))
    check("cashier_refused_named_branch", lambda: refused(lambda: rep(U["cashier"], wa)))
    check("ordinary_user_refused", lambda: refused(lambda: rep(U["plain"])))
    check("guest_refused", lambda: refused(lambda: rep("Guest")))
    check("accountant_refused_by_default", lambda: refused(lambda: rep(U["acc"]), "NOT_ALLOWED"))
    # R3-1 (review R3): the default role opens the branches of the user's own POS Profiles only; every other branch needs the owner's rule
    rma = rep(U["mgracc_a"])
    check("r3_manager_accountant_reads_only_his_branch", lambda: (rma["allowed_branches"] == [wa] and one(rma, wb) is None and rma.get("chain") is None,
                                                                 str(rma["allowed_branches"])))
    check("r3_manager_accountant_refused_other_branch", lambda: refused(lambda: rep(U["mgracc_a"], wb), "NOT_ALLOWED"))
    check("r3_manager_accountant_without_branch_refused", lambda: refused(lambda: rep(U["mgracc_x"]), "NOT_ALLOWED"))
    check("r3_manager_accountant_without_branch_refused_named", lambda: refused(lambda: rep(U["mgracc_x"], wb), "NOT_ALLOWED"))
    if not OW.owner_account():
        check("non_owner_system_manager_refused_by_default", lambda: refused(lambda: rep(U["sysmgr"]), "NOT_ALLOWED"))
    def refusal_logged():
        # in bench console there is no request: audit_log.defer hands the row to a background worker. For a deterministic check the refusal is
        # repeated with the request path (rows kept for flush_deferred, as after_request does), then written and read back.
        frappe.flags.in_test = True
        try:
            r = refused(lambda: rep(U["mgr_b"], wa), "NOT_YOUR_BRANCH")
            audit_log.flush_deferred()
        finally:
            frappe.flags.in_test = False
        frappe.db.commit()
        rows = frappe.get_all("PARIS Audit Log", filters={"event": "permission_refused", "user": U["mgr_b"]}, fields=["details"], limit=5)
        return r[0] and any("NOT_YOUR_BRANCH" in (x.details or "") for x in rows), f"{r[1]} rows={len(rows)}"
    check("refusal_logged", refusal_logged)

    # ---------------------------------------------------------------- day parameter
    check("future_day_refused", lambda: raises(lambda: rep(U["mgr_a"], wa, str(add_days(TODAY, 1))), "BAD_PAYLOAD"))
    check("garbage_day_refused", lambda: raises(lambda: rep(U["mgr_a"], wa, "yesterday"), "BAD_PAYLOAD"))
    y = one(rep(U["mgr_a"], wa, str(add_days(TODAY, -1))), wa)
    check("yesterday_does_not_hold_todays_sales", lambda: (y is not None and (closing or "no-closing") not in json.dumps(y, default=str) and y["day"] == str(add_days(TODAY, -1)),
                                                           str((y or {}).get("sales"))))

    # ---------------------------------------------------------------- the desk page: roles
    from frappe.desk import desk_page
    check("page_refused_to_cashier", lambda: as_user(U["cashier"], lambda: refused(lambda: desk_page.get(PAGE))))
    check("page_opens_for_manager_positive", lambda: as_user(U["mgr_a"], lambda: bool(desk_page.get(PAGE))))

    # ---------------------------------------------------------------- D-097 per-person rules
    rules = []
    try:
        rules.append(owner_rule(OWNER, U["mgr_a"], DR.ACTION, "Block", branch=wa))
        check("rule_block_refuses_own_branch", lambda: refused(lambda: rep(U["mgr_a"], wa), "NOT_ALLOWED"))
        check("rule_block_refuses_without_branch", lambda: refused(lambda: rep(U["mgr_a"])))
        drop_rule(OWNER, rules.pop())
        check("rule_removed_access_back_positive", lambda: (one(rep(U["mgr_a"], wa), wa) is not None, ""))
        rules.append(owner_rule(OWNER, U["mgr_a"], DR.ACTION, "Ask"))
        check("rule_ask_refuses_with_ask_owner", lambda: refused(lambda: rep(U["mgr_a"], wa), "ASK_OWNER"))
        drop_rule(OWNER, rules.pop())
        rules.append(owner_rule(OWNER, U["mgr_b"], DR.ACTION, "Grant", branch=wa))
        check("rule_never_opens_another_branch", lambda: refused(lambda: rep(U["mgr_b"], wa), "NOT_YOUR_BRANCH"))
        check("rule_never_opens_another_branch_in_list", lambda: (one(rep(U["mgr_b"]), wa) is None, ""))
        drop_rule(OWNER, rules.pop())
        rules.append(owner_rule(OWNER, U["cashier"], DR.ACTION, "Grant"))
        check("rule_never_opens_the_report_to_a_cashier", lambda: refused(lambda: rep(U["cashier"]), "BLIND_COUNT"))
        drop_rule(OWNER, rules.pop())
        rules.append(owner_rule(OWNER, U["acc"], DR.ACTION, "Grant"))
        racc = rep(U["acc"])
        check("accountant_with_owner_grant_sees_the_chain", lambda: ({wa, wb} <= set(racc["allowed_branches"]) and racc.get("chain") is not None,
                                                                    str(racc["allowed_branches"])))
        drop_rule(OWNER, rules.pop())
        rules.append(owner_rule(OWNER, U["mgracc_x"], DR.ACTION, "Grant"))
        rmx = rep(U["mgracc_x"])
        check("r3_manager_accountant_with_owner_grant_sees_the_chain_positive", lambda: ({wa, wb} <= set(rmx["allowed_branches"]), str(rmx["allowed_branches"])))
        drop_rule(OWNER, rules.pop())
        check("nobody_grants_himself", lambda: raises(lambda: owner_rule(U["mgr_a"], U["mgr_a"], DR.ACTION, "Grant")))
        check("manager_cannot_grant_another", lambda: refused(lambda: owner_rule(U["mgr_a"], U["mgr_b"], DR.ACTION, "Grant", branch=wa)))      # refused by the role permissions before the owner-only check
    finally:
        for n in rules:
            drop_rule(OWNER, n)

    # ---------------------------------------------------------------- the owner sees every branch, with chain totals
    ro = rep(OWNER)
    check("owner_sees_all_branches", lambda: ({wa, wb} <= set(ro["allowed_branches"]) and one(ro, wa) is not None and one(ro, wb) is not None,
                                              str(ro["allowed_branches"])))
    check("owner_chain_totals", lambda: (ro.get("chain") is not None and abs(ro["chain"]["total"] - sum(b["sales"]["total"] for b in ro["branches"])) < 0.01,
                                         str(ro.get("chain"))))

    # ---------------------------------------------------------------- D-036: a non-owner System Manager / Administrator once an owner is designated
    had_owner = OW.owner_account()
    try:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        check("d036_owner_designated_for_this_block", lambda: bool(OW.owner_account()))
        check("d036_system_manager_refused", lambda: refused(lambda: rep(U["sysmgr"]), "COMPANY_FIGURES"))
        check("d036_system_manager_refused_named_branch", lambda: refused(lambda: rep(U["sysmgr"], wa), "COMPANY_FIGURES"))
        check("d036_administrator_refused", lambda: refused(lambda: rep("Administrator", wa), "COMPANY_FIGURES"))
        check("d036_owner_reads_positive", lambda: (one(rep(OW.owner_account(), wa), wa) is not None, ""))
        check("d036_manager_still_reads_his_branch_positive", lambda: (one(rep(U["mgr_a"]), wa) is not None, ""))
        # R3-2 (review R3): the rule doctype's own owner-only guard, against a role that has write rights on it (a non-owner System Manager)
        own = OW.owner_account()
        kept = []
        try:
            kept.append(owner_rule(own, U["mgr_b"], DR.ACTION, "Block", branch=wb))
            frappe.db.commit()
            check("r3_system_manager_cannot_make_a_rule", lambda: refused(lambda: owner_rule(U["sysmgr"], U["mgr_b"], DR.ACTION, "Grant", branch=wa), "[OWNER_ONLY]"))
            def sm_change():
                d = frappe.get_doc("PARIS Permission Rule", kept[0])
                d.decision = "Grant"
                d.save()
            check("r3_system_manager_cannot_change_a_rule", lambda: as_user(U["sysmgr"], lambda: refused(sm_change, "[OWNER_ONLY]")))
            check("r3_system_manager_cannot_delete_a_rule", lambda: as_user(U["sysmgr"], lambda: refused(lambda: frappe.delete_doc("PARIS Permission Rule", kept[0]), "[OWNER_ONLY]")))
            frappe.db.rollback()
            check("r3_rule_unchanged_after_the_attempts", lambda: (frappe.db.get_value("PARIS Permission Rule", kept[0], "decision") == "Block",
                                                                  str(frappe.db.get_value("PARIS Permission Rule", kept[0], "decision"))))
        finally:
            for n in kept:
                drop_rule(own, n)
    finally:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", None, update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()

    # ---------------------------------------------------------------- a branch manager selling himself is blind (D-032 / D-034)
    try:
        PC = make_profile("C", wa, [U["mgr_a"]], cust)
        op2 = frappe.get_doc({"doctype": "POS Opening Entry", "period_start_date": frappe.utils.now(), "posting_date": TODAY, "company": COMPANY,
                              "pos_profile": PC, "user": U["mgr_a"], "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 100}]})
        op2.insert(ignore_permissions=True)
        op2.submit()
        frappe.db.commit()
        check("manager_selling_himself_is_blind", lambda: refused(lambda: rep(U["mgr_a"], wa), "BLIND_COUNT"))
        try:
            with pos_guard.cashier_api():
                frappe.get_doc("POS Opening Entry", op2.name).cancel()
            frappe.db.commit()
        except Exception as e:  # noqa: BLE001
            frappe.db.rollback()
            _info(f"manager's test shift not cancelled: {_err(e)}")
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _out("setup_manager_shift", False, _err(e))
    if had_type and had_type != "Sales Invoice":
        frappe.db.set_single_value("POS Settings", "invoice_type", had_type)
        frappe.db.commit()


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_t3_runtime", "exec"), {"__name__": "__paris_t3__"})

print("INFO paris_t3 end of script", flush=True)
