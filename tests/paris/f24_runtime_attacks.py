"""F24 (D-085) weekly gross margin on a real site: piped into `bench --site frontend console` by paris-features.yml (fake data only, TEST users with
random passwords; only CHECK / INFO lines are printed; an unexpected error prints a FAIL line, never a traceback).
Checks: the margin from real documents (purchase receipts at known rates, sales with an invoice discount, a customer return, a sale below cost,
a sale below the owner's minimum) per item, branch, supplier and category, against the week before; month to date; the flags; season and
salesperson answer DIMENSION_NOT_AVAILABLE on a base without them; arguments; nothing is written (no price, stock or document); scope: the owner
sees everything; cashier, branch managers (even with a Grant), a plain user (even with a Grant), an accountant without a rule are refused with no
figure in the message; D-097 Grant (every branch) / Grant for one branch (that branch only, its totals only, the other branch refused) / Ask
([ASK_OWNER]) / Block; the owner's minimum margin (owner only, range, reason, logged); the weekly owner alert (no figure, once per week, Pending);
D-036 once an owner is designated (Administrator and a non-owner System Manager refused, even with a Grant).
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import secrets

import frappe
import frappe.client  # noqa: F401
from frappe.utils import add_days, flt, getdate, nowdate

SYS = "paris_f24"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)
FIELD = "margin_min_percent"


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
    email = f"f24.{key}.{TAG}@example.com"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"F24 {key}", "send_welcome_email": 0,
                        "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_warehouse(key):
    w = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"F24 {key} {TAG}", "company": COMPANY})
    w.insert(ignore_permissions=True)
    return w.name


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST F24 {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST F24 margin profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def buy(sup, wh, lines, day):
    pr = frappe.get_doc({"doctype": "Purchase Receipt", "supplier": sup, "company": COMPANY, "set_warehouse": wh, "set_posting_time": 1,
                         "posting_date": str(day), "posting_time": "09:00:00",
                         "items": [{"item_code": i, "qty": q, "rate": r, "price_list_rate": r, "warehouse": wh} for i, q, r in lines]})
    pr.insert(ignore_permissions=True)
    pr.submit()
    return pr.name


def sell(wh, lines, customer, day, discount=0, at="12:00:00"):
    d = {"doctype": "Sales Invoice", "customer": customer, "company": COMPANY, "update_stock": 1, "set_warehouse": wh,
         "set_posting_time": 1, "posting_date": str(day), "posting_time": at, "due_date": str(day),
         "selling_price_list": "TEST RETAIL", "items": [{"item_code": i, "qty": q, "rate": r, "warehouse": wh} for i, q, r in lines]}
    if discount:
        d.update({"apply_discount_on": "Net Total", "additional_discount_percentage": discount})
    si = frappe.get_doc(d)
    si.insert(ignore_permissions=True)
    si.submit()
    return si.name


def sell_return(si_name, item, qty, day):
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_sales_return
    ret = make_sales_return(si_name)
    ret.set_posting_time, ret.posting_date, ret.posting_time, ret.due_date = 1, str(day), "15:00:00", str(day)
    ret.set("items", [r for r in ret.items if r.item_code == item][:1])
    ret.items[0].qty = -qty
    ret.insert(ignore_permissions=True)
    ret.submit()
    return ret.name


def rule(owner_user, user, decision, branch=None):
    def mk():
        r = frappe.get_doc({"doctype": "PARIS Permission Rule", "user": user, "action": "MARGIN-VIEW", "decision": decision, "branch": branch,
                            "reason": f"TEST F24 rule for run {TAG} ({decision})"})
        r.insert(ignore_permissions=True)      # the role check aside: the rule's own owner-only check still runs
        return r.name
    return as_user(owner_user, mk)


def drop_rule(owner_user, name):
    as_user(owner_user, lambda: frappe.delete_doc("PARIS Permission Rule", name, ignore_permissions=True))


REASON_N = [0]


def save_settings(user, **values):
    def mk():
        REASON_N[0] += 1
        doc = frappe.get_doc("PARIS Settings")
        for k, v in values.items():
            doc.set(k, v)
        doc.limit_change_reason = f"TEST F24 margin settings change number {REASON_N[0]} for run {TAG}"
        doc.save()
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        return True
    return as_user(user, mk)


def rows_by(rep):
    return {r["key"]: r for r in rep["rows"]}


def near(a, b):
    return a is not None and b is not None and abs(flt(a) - flt(b)) < 0.011


def counts():
    return tuple(frappe.db.count(dt) for dt in ("Item Price", "Stock Ledger Entry", "Sales Invoice", "GL Entry", "Stock Entry", "Purchase Receipt"))


def run():
    from paris_erp import margin as M
    from paris_erp import owner as OW
    frappe.set_user("Administrator")
    _info(f"start run {TAG}")
    raw_had = frappe.db.sql("select value from `tabSingles` where doctype='PARIS Settings' and field=%s", (FIELD,))
    rules = []
    try:
        _run(M, OW, rules)
    finally:
        for n in rules:
            try:
                if frappe.db.exists("PARIS Permission Rule", n):
                    drop_rule(OW.owner_account() or "Administrator", n)
            except Exception as e:  # noqa: BLE001
                _info(f"rule {n} not removed: {_err(e)}")
        if raw_had:
            frappe.db.set_single_value("PARIS Settings", FIELD, raw_had[0][0], update_modified=False)
        else:
            frappe.db.sql("delete from `tabSingles` where doctype='PARIS Settings' and field=%s", (FIELD,))
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()
        _info("settings restored")


def _run(M, OW, rules):
    today = getdate(nowdate())
    def D(n):
        return add_days(today, -n)
    # ---------------------------------------------------------------- setup
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST F24 C {TAG}", "customer_type": "Individual", "customer_group": base.customer_group,
                           "territory": base.territory}).insert(ignore_permissions=True).name
    sg = frappe.get_all("Supplier Group", filters={"is_group": 0}, pluck="name", limit=1) or frappe.get_all("Supplier Group", pluck="name", limit=1)
    SA = frappe.get_doc({"doctype": "Supplier", "supplier_name": f"TEST F24 SA {TAG}", "supplier_group": sg[0]}).insert(ignore_permissions=True).name
    SB = frappe.get_doc({"doctype": "Supplier", "supplier_name": f"TEST F24 SB {TAG}", "supplier_group": sg[0]}).insert(ignore_permissions=True).name
    G = frappe.get_doc({"doctype": "Item Group", "item_group_name": f"F24 G {TAG}", "parent_item_group": "All Item Groups", "is_group": 0}).insert(ignore_permissions=True).name
    I = {}
    for key in ("A", "B", "C"):
        code = f"TEST-F24-{key}-{TAG}"
        frappe.get_doc({"doctype": "Item", "item_code": code, "item_name": code, "item_group": G, "stock_uom": "Nos", "is_stock_item": 1,
                        "valuation_rate": 999}).insert(ignore_permissions=True)
        I[key] = code
    W1, W2 = make_warehouse("W1"), make_warehouse("W2")
    U = {"mgr1": make_user("mgr1", ["PARIS Branch Manager"]), "mgr2": make_user("mgr2", ["PARIS Branch Manager"]),
         "cashier": make_user("cash", ["PARIS Cashier"]), "sysmgr": make_user("sys", ["System Manager"]), "plain": make_user("plain", []),
         "acct": make_user("acct", ["Accounts Manager"]), "acct2": make_user("acct2", ["Accounts User"]), "owner_t": make_user("ownr", ["System Manager"])}
    make_profile("P1", W1, [U["cashier"], U["mgr1"]], cust)
    make_profile("P2", W2, [U["mgr2"]], cust)
    OWNER = OW.owner_account() or "Administrator"
    frappe.db.set_single_value("PARIS Settings", FIELD, 0, update_modified=False)
    frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
    buy(SA, W1, [(I["A"], 10, 40)], D(12))
    buy(SA, W2, [(I["A"], 10, 40)], D(12))
    buy(SB, W1, [(I["B"], 5, 90), (I["C"], 5, 70)], D(12))
    sell(W1, [(I["A"], 1, 100)], cust, D(7))                                    # the week before: A margin 60
    si_disc = sell(W1, [(I["A"], 2, 100)], cust, today, discount=10)            # 180 net after the 10 % invoice discount, cost 80
    sell(W2, [(I["A"], 1, 100)], cust, today)                                   # 100, cost 40
    sell(W1, [(I["B"], 1, 80), (I["C"], 1, 80)], cust, today)                   # B below cost (80 vs 90); C 10 of 80 = 12.5 %
    sell_return(si_disc, I["A"], 1, today)                                      # one A back: -90 net, -40 cost
    frappe.db.commit()
    _info(f"branches {W1} {W2}; group {G}; owner={'designated' if OW.owner_account() else 'Administrator'}")
    before = counts()

    # ---------------------------------------------------------------- the figures, as the owner
    rep = as_user(OWNER, lambda: M.get_margin(period="week", dimension="item"))
    r = rows_by(rep)
    a, b, c = r.get(I["A"]), r.get(I["B"]), r.get(I["C"])
    check("item_a_net_of_discount_and_return", lambda: (a and near(a["sales"], 190) and near(a["cost"], 80) and near(a["margin"], 110) and near(a["qty"], 2), str(a)[:300]))
    check("item_a_against_last_week", lambda: (a and near(a["prev_margin"], 60) and near(a["margin_change"], 50), str(a)[:300]))
    check("item_b_sold_at_a_loss_flagged", lambda: (b and near(b["margin"], -10) and b["flags"] == ["LOSS", "LOSS_SALES"], str(b)[:300]))
    check("item_c_no_flag_while_minimum_off", lambda: (c and near(c["margin_pct"], 12.5) and c["flags"] == [], str(c)[:300]))
    check("flagged_list_has_b_not_a", lambda: ({f["item_code"] for f in rep["flagged"]} & set(I.values()) == {I["B"]}, str(rep["flagged"])[:200]))
    check("cost_from_stock_ledger_not_item_valuation", lambda: (a and near(a["cost"], 80) and not near(a["cost"], 999), ""))
    rb = as_user(OWNER, lambda: M.get_margin(dimension="branch"))
    br = rows_by(rb)
    check("per_branch", lambda: (near(br.get(W1, {}).get("margin"), 50) and near(br.get(W2, {}).get("margin"), 60) and near(br.get(W1, {}).get("sales"), 250),
                                 str({k: br.get(k) for k in (W1, W2)})[:300]))
    rs = rows_by(as_user(OWNER, lambda: M.get_margin(dimension="supplier")))
    check("per_supplier_from_latest_purchase", lambda: (near(rs.get(SA, {}).get("margin"), 110) and near(rs.get(SB, {}).get("margin"), 0), str({k: rs.get(k) for k in (SA, SB)})[:300]))
    rg = rows_by(as_user(OWNER, lambda: M.get_margin(dimension="item_group")))
    check("per_category", lambda: (near(rg.get(G, {}).get("margin"), 110) and near(rg.get(G, {}).get("sales"), 350), str(rg.get(G))[:200]))
    w1 = as_user(OWNER, lambda: M.get_margin(branch=W1, dimension="item"))
    check("branch_filter_positive_control", lambda: (near(w1["totals"]["sales"], 250) and near(w1["totals"]["margin"], 50) and w1["scope"] == [W1], str(w1["totals"])[:200]))
    mt = rows_by(as_user(OWNER, lambda: M.get_margin(period="mtd", dimension="item", branch=W2)))
    check("month_to_date", lambda: (near(mt.get(I["A"], {}).get("margin"), 60), str(mt.get(I["A"]))[:200]))
    lw = as_user(OWNER, lambda: M.get_margin(period="last_week", ref_date=str(add_days(today, 7)), branch=W1, dimension="item"))
    check("last_full_week", lambda: (near(rows_by(lw).get(I["B"], {}).get("margin"), -10) and lw["current"][0] <= str(today) <= lw["current"][1], str(lw["current"])))
    for dim in ("season", "sales_person"):
        has = frappe.get_meta("Item").has_field("paris_season") if dim == "season" else frappe.get_meta("Sales Invoice Item").has_field("paris_sales_person")
        rd = as_user(OWNER, lambda dim=dim: M.get_margin(dimension=dim, branch=W1))
        check(f"dimension_{dim}", lambda rd=rd, has=has: (("DIMENSION_NOT_AVAILABLE" in rd["notes"]) != bool(has) and near(rd["totals"]["margin"], 50), str(rd["notes"])))
    check("labels_arabic", lambda: (rep["labels"]["margin"] == "مجمل الربح", ""))
    check("nothing_written_by_reading", lambda: (counts() == before, f"{before} -> {counts()}"))

    # ---------------------------------------------------------------- arguments
    check("list_argument_refused", lambda: raises(lambda: as_user(OWNER, lambda: M.get_margin(branch=["like", "%"])), "BAD_PAYLOAD"))
    check("bad_dimension_refused", lambda: raises(lambda: as_user(OWNER, lambda: M.get_margin(dimension="valuation_rate")), "BAD_PAYLOAD"))
    check("bad_period_refused", lambda: raises(lambda: as_user(OWNER, lambda: M.get_margin(period="year")), "BAD_PAYLOAD"))
    check("sort_by_cost_refused", lambda: raises(lambda: as_user(OWNER, lambda: M.get_margin(sort="cost")), "BAD_PAYLOAD"))
    check("sort_weakest_first", lambda: (rows_by(as_user(OWNER, lambda: M.get_margin(branch=W1, sort="margin_pct"))) and
                                         as_user(OWNER, lambda: M.get_margin(branch=W1, sort="margin_pct"))["rows"][0]["key"] == I["B"], ""))

    # ---------------------------------------------------------------- the owner's minimum margin
    check("minimum_by_system_manager_refused", lambda: refused(lambda: save_settings(U["sysmgr"], **{FIELD: 5})))
    def sysmgr_direct():
        doc = frappe.get_doc("PARIS Settings")
        doc.set(FIELD, 5)
        return as_user(U["sysmgr"], lambda: refused(lambda: M.validate_settings(doc), "OWNER_ONLY"))
    check("minimum_refused_by_the_margin_guard_itself", sysmgr_direct)
    def acct_change():
        # Frappe drops a permission-level-1 value written by a user without level-1 write (CI 48996056439: the save went through, the value
        # did not): either outcome is accepted, the stored minimum must stay unchanged
        try:
            save_settings(U["acct"], **{FIELD: 5})
            how = "save accepted, level-1 value dropped by Frappe"
        except Exception as e:  # noqa: BLE001
            how = "refused: " + _err(e)[:120]
        return flt(M.threshold()) == 0, how
    check("minimum_by_accountant_not_changed", acct_change)
    check("minimum_out_of_range_refused", lambda: raises(lambda: save_settings(OWNER, **{FIELD: 150}), "BAD_PAYLOAD"))
    check("minimum_unchanged_after_refusals", lambda: (flt(M.threshold()) == 0, str(M.threshold())))
    check("minimum_set_by_owner", lambda: (save_settings(OWNER, **{FIELD: 20}) and flt(M.threshold()) == 20, str(M.threshold())))
    # Gemini trial (RF24, 14 Dec 2026), claim 1: "a non-numeric margin_min_percent, when the stored value is not 0, raises an uncaught
    # ValueError from flt() in validate_settings instead of [BAD_PAYLOAD]". Proven or disproven here; the stored minimum is 20 at this point.
    def outcome(fn):
        try:
            fn()
            return "accepted", ""
        except Exception as e:  # noqa: BLE001
            return type(e).__name__, _err(e)[:160]
    def g1_guard_non_owner():
        doc = frappe.get_doc("PARIS Settings")
        doc.set(FIELD, "not_a_number")
        kind, msg = as_user(U["sysmgr"], lambda: outcome(lambda: M.validate_settings(doc)))
        return kind != "ValueError" and "OWNER_ONLY" in msg, f"{kind} {msg}"
    check("gemini_c1_non_numeric_minimum_by_non_owner_guard_refuses_owner_only_no_valueerror", g1_guard_non_owner)
    def g1_guard_owner():
        doc = frappe.get_doc("PARIS Settings")
        doc.set(FIELD, "not_a_number")
        kind, msg = as_user(OWNER, lambda: outcome(lambda: M.validate_settings(doc)))
        return kind != "ValueError" and "BAD_PAYLOAD" in msg, f"{kind} {msg}"
    check("gemini_c1_non_numeric_minimum_by_owner_guard_answers_bad_payload_no_valueerror", g1_guard_owner)
    def g1_save_owner():
        kind, msg = outcome(lambda: save_settings(OWNER, **{FIELD: "not_a_number"}))
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        after = flt(M.threshold())
        _info(f"gemini_c1 owner save of a non-numeric minimum: {kind} {msg} stored after {after}")
        return kind != "ValueError" and after == 20, f"{kind} {msg} stored after {after}"
    check("gemini_c1_non_numeric_minimum_saved_by_owner_no_valueerror_minimum_unchanged", g1_save_owner)
    if flt(M.threshold()) != 20:
        save_settings(OWNER, **{FIELD: 20})          # put back for the checks below, whatever the outcome above
    frappe.db.commit()
    check("minimum_change_logged_with_reason", lambda: bool(frappe.get_all("PARIS Audit Log", filters={"event": "limit_change", "details": ["like", f"%{FIELD}%"],
                                                                                                       "reason": ["like", f"%{TAG}%"]}, limit=1)))
    rc = rows_by(as_user(OWNER, lambda: M.get_margin(branch=W1)))
    check("item_c_below_minimum_flagged", lambda: (rc.get(I["C"], {}).get("flags") == ["BELOW_MIN"] and rc.get(I["B"], {}).get("flags") == ["LOSS", "LOSS_SALES", "BELOW_MIN"],
                                                   str({k: rc.get(I[k], {}).get("flags") for k in "ABC"})))

    # ---------------------------------------------------------------- scope: who is refused (no figure in the message)
    figures = ("190", "110", "350", "250", "12.5")
    for key, code in (("cashier", "NOT_ALLOWED"), ("mgr1", "NOT_ALLOWED"), ("mgr2", "NOT_ALLOWED"), ("plain", "NOT_ALLOWED"), ("acct", "NOT_ALLOWED")):
        res = as_user(U[key], lambda: refused(lambda: M.get_margin(), code))
        check(f"{key}_refused_by_default", lambda res=res: (res[0] and not any(f in res[1] for f in figures), res[1][:200]))
    check("manager_own_branch_refused", lambda: as_user(U["mgr1"], lambda: refused(lambda: M.get_margin(branch=W1), "NOT_ALLOWED")))
    check("guest_refused", lambda: as_user("Guest", lambda: refused(lambda: M.get_margin())))
    # a Grant never opens cost to branch staff or to a person who reads no purchase cost (RA-15); the same Grant works for an accountant
    for key in ("mgr1", "cashier", "plain"):
        try:
            rules.append(rule(OWNER, U[key], "Grant"))
            check(f"{key}_with_grant_still_refused", lambda key=key: as_user(U[key], lambda: refused(lambda: M.get_margin(), "NOT_ALLOWED")))
        except Exception as e:  # noqa: BLE001
            _out(f"{key}_with_grant_still_refused", False, "rule not made: " + _err(e))
    g = rule(OWNER, U["acct"], "Grant")
    rules.append(g)
    ga = as_user(U["acct"], lambda: M.get_margin(dimension="branch"))
    check("accountant_with_grant_positive_control", lambda: (ga["scope"] == "chain" and near(rows_by(ga).get(W1, {}).get("margin"), 50), str(ga["scope"])[:60]))
    drop_rule(OWNER, g)
    check("rule_removed_closes_again", lambda: as_user(U["acct"], lambda: refused(lambda: M.get_margin(), "NOT_ALLOWED")))
    # a Grant for one branch: that branch, its totals only; the other branch refused
    g1 = rule(OWNER, U["acct"], "Grant", branch=W1)
    rules.append(g1)
    one = as_user(U["acct"], lambda: M.get_margin(dimension="branch"))
    check("branch_grant_sees_only_that_branch", lambda: (set(rows_by(one)) == {W1} and one["scope"] == [W1], str(one["scope"])))
    check("branch_grant_totals_are_that_branch", lambda: (near(one["totals"]["sales"], 250) and near(one["totals"]["margin"], 50), str(one["totals"])[:200]))
    check("branch_grant_other_branch_refused", lambda: as_user(U["acct"], lambda: refused(lambda: M.get_margin(branch=W2), "NOT_ALLOWED")))
    check("branch_grant_unknown_branch_refused", lambda: as_user(U["acct"], lambda: refused(lambda: M.get_margin(branch="No Such Branch " + TAG), "NOT_ALLOWED")))
    check("branch_grant_season_dimension_same_scope", lambda: (near(as_user(U["acct"], lambda: M.get_margin(dimension="season"))["totals"]["margin"], 50), ""))
    # Ask and Block
    ask = rule(OWNER, U["acct2"], "Ask")
    rules.append(ask)
    check("ask_rule_asks_the_owner", lambda: as_user(U["acct2"], lambda: refused(lambda: M.get_margin(), "ASK_OWNER")))
    blk = rule(OWNER, U["acct2"], "Block", branch=W1)
    rules.append(blk)
    check("block_for_branch_beats_general_ask", lambda: as_user(U["acct2"], lambda: refused(lambda: M.get_margin(branch=W1), "NOT_ALLOWED")))
    check("nobody_makes_a_rule_for_himself", lambda: refused(lambda: rule(U["acct"], U["acct"], "Grant"), "OWNER_ONLY"))
    check("non_owner_cannot_make_a_rule", lambda: refused(lambda: rule(U["sysmgr"], U["plain"], "Grant"), "OWNER_ONLY"))

    # ---------------------------------------------------------------- the weekly owner alert (no figure, once)
    wa = M.weekly_alert(day=add_days(today, 7))
    msg = frappe.db.get_value("PARIS WhatsApp Message", wa, ["status", "message"], as_dict=True) if wa else None
    check("weekly_alert_queued_pending", lambda: (bool(msg) and msg.status == "Pending", str(msg)[:200]))
    check("weekly_alert_has_no_figure_or_item", lambda: (bool(msg) and not any(ch.isdigit() for ch in msg.message.replace(str(M.L.periods("last_week", add_days(today, 7))["current"][0]), ""))
                                                         and TAG not in msg.message, (msg.message if msg else "")[:200]))
    check("weekly_alert_once_per_week", lambda: (M.weekly_alert(day=add_days(today, 7)) is None, ""))

    # ---------------------------------------------------------------- D-036: an owner designated
    had_owner = OW.owner_account()
    try:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        check("d036_owner_designated_for_this_block", lambda: bool(OW.owner_account()))
        check("d036_system_manager_refused", lambda: as_user(U["sysmgr"], lambda: refused(lambda: M.get_margin(), "COMPANY_FIGURES")))
        check("d036_administrator_refused", lambda: refused(lambda: M.get_margin(), "COMPANY_FIGURES"))
        if not had_owner:
            check("d036_owner_positive_control", lambda: near(rows_by(as_user(U["owner_t"], lambda: M.get_margin(branch=W1))).get(I["B"], {}).get("margin"), -10))
        OWN = OW.owner_account()
        for who in ("Administrator", U["sysmgr"]):
            try:
                rg2 = rule(OWN, who, "Grant")
            except Exception as e:  # noqa: BLE001
                _info(f"a Grant rule for {who} could not be made ({_err(e)[:160]})")
                rg2 = None
            if rg2:
                rules.append(rg2)
            key = "administrator" if who == "Administrator" else "system_manager"
            check(f"d036_grant_to_{key}_still_refused", lambda who=who: as_user(who, lambda: refused(lambda: M.get_margin(), "COMPANY_FIGURES")))
            if rg2:
                drop_rule(OWN, rg2)
        if not had_owner:
            check("d036_minimum_by_administrator_refused", lambda: refused(lambda: save_settings("Administrator", **{FIELD: 30})))
        for n in list(rules):
            if frappe.db.exists("PARIS Permission Rule", n):
                drop_rule(OWN, n)
            rules.remove(n)
    finally:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", None, update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
            frappe.db.commit()
    _info("done")


try:
    run()
except Exception as e:  # noqa: BLE001
    _out("script_error", False, _err(e))
'''
# ---- paris-lab merge (D-072 reason) -------------------------------------------------------------------------------------------------
# F1 (D-079, default on) makes a season mandatory on every purchase line, taken from the item. This suite's TEST items were made on a branch
# without F1 and carry none. As a real item does, each TEST item gets a season the moment it is bought (only items that have none, only in
# this test process); nothing this suite checks is about seasons, and F1's own suites test the rule itself.
import frappe as _paris_frappe  # noqa: E402
from frappe.model.document import Document as _ParisDoc  # noqa: E402

def _paris_test_season():
    n = "Summer 2097"
    if not _paris_frappe.db.exists("DocType", "PARIS Season"):
        return None
    if not _paris_frappe.db.exists("PARIS Season", n):
        _paris_frappe.get_doc({"doctype": "PARIS Season", "season_type": "Summer", "year": 2097, "season_name": n, "enabled": 1,
                               "start_date": str(_paris_frappe.utils.add_days(_paris_frappe.utils.today(), -400)),
                               "end_date": str(_paris_frappe.utils.add_days(_paris_frappe.utils.today(), 400))}).insert(ignore_permissions=True)
    return n

_paris_orig_insert = _ParisDoc.insert

def _paris_insert(self, *a, **k):
    if self.doctype in ("Purchase Receipt", "Purchase Invoice"):
        s = _paris_test_season()
        for r in self.get("items") or []:
            if s and r.get("item_code") and not _paris_frappe.db.get_value("Item", r.item_code, "paris_season"):
                _paris_frappe.db.set_value("Item", r.item_code, "paris_season", s, update_modified=False)
    return _paris_orig_insert(self, *a, **k)

_ParisDoc.insert = _paris_insert
try:
    exec(compile(SRC, "f24_runtime_attacks", "exec"), {"__name__": "__main__"})
finally:
    _ParisDoc.insert = _paris_orig_insert
