"""F26 (D-085) 30-day cash flow forecast on a real site: piped into `bench --site frontend console` by paris-features.yml (fake data only, TEST
users with random passwords; only CHECK / INFO lines are printed; an unexpected error prints a FAIL line, never a traceback).
Checks, on a fresh TEST company made for this run (so every figure is known): today's Cash + Bank balance; supplier dues by payment schedule
(a partly paid schedule, an overdue due on day 1, a due after day 30 left out); customer dues at the on-time share and the overdue part at the
overdue collection share learnt from the company's own payments; the average sales money of the weekday (POS sales of the last 8 weeks); the
day-by-day balance, the lowest balance and the warning under the owner's threshold; one company's documents never in another's forecast;
arguments; sources on this base; nothing is written; the phone page (no figure in it; refused page for others); scope: cashier, branch
managers, a plain user, an accountant without a rule refused with no figure; D-097 Grant / Ask / Block / a branch rule (no effect); the
owner's minimum balance (owner only, range, reason, logged); D-036 once an owner is designated (Administrator and a non-owner System Manager
refused, even with a Grant; the page too).
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import secrets

import frappe
import frappe.client  # noqa: F401
from frappe.utils import add_days, flt, getdate, nowdate

SYS = "paris_f26"
MAIN = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)
FIELD = "cashflow_min_balance"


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
    email = f"f26.{key}.{TAG}@example.com"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"F26 {key}", "send_welcome_email": 0,
                        "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def near(a, b):
    return a is not None and b is not None and abs(flt(a) - flt(b)) < 0.011


def rule(owner_user, user, decision, branch=None):
    def mk():
        r = frappe.get_doc({"doctype": "PARIS Permission Rule", "user": user, "action": "CASHFLOW-VIEW", "decision": decision, "branch": branch,
                            "reason": f"TEST F26 rule for run {TAG} ({decision})"})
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
        doc.limit_change_reason = f"TEST F26 cash flow settings change number {REASON_N[0]} for run {TAG}"
        doc.save()
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        return True
    return as_user(user, mk)


COUNTED = ("GL Entry", "Payment Ledger Entry", "Payment Entry", "Journal Entry", "Sales Invoice", "Purchase Invoice", "Item Price",
           "PARIS WhatsApp Message", "Notification Log", "Stock Ledger Entry")


def counts():
    return tuple(frappe.db.count(dt) for dt in COUNTED)


# ---------------------------------------------------------------- a fresh company with known money
def setup(today):
    def D(n):
        return add_days(today, n)
    main = frappe.get_doc("Company", MAIN)
    abbr = "F26" + TAG[:3].upper()
    co = frappe.get_doc({"doctype": "Company", "company_name": f"TEST F26 CO {TAG}", "abbr": abbr, "default_currency": main.default_currency,
                         "country": main.country}).insert(ignore_permissions=True)
    co = frappe.get_doc("Company", co.name)
    CO = co.name
    cash = co.default_cash_account or frappe.get_all("Account", filters={"company": CO, "account_type": "Cash", "is_group": 0}, pluck="name", limit=1)[0]
    equity = frappe.get_all("Account", filters={"company": CO, "root_type": "Equity", "is_group": 0}, pluck="name", limit=1)[0]
    mop = frappe.get_doc("Mode of Payment", "Cash")
    if not any(r.company == CO for r in mop.accounts):
        mop.append("accounts", {"company": CO, "default_account": cash})
        mop.save(ignore_permissions=True)
    wh = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"F26 W {TAG}", "company": CO}).insert(ignore_permissions=True).name
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST F26 C {TAG}", "customer_type": "Individual", "customer_group": base.customer_group,
                           "territory": base.territory}).insert(ignore_permissions=True).name
    sg = frappe.get_all("Supplier Group", filters={"is_group": 0}, pluck="name", limit=1) or frappe.get_all("Supplier Group", pluck="name", limit=1)
    sup = frappe.get_doc({"doctype": "Supplier", "supplier_name": f"TEST F26 S {TAG}", "supplier_group": sg[0]}).insert(ignore_permissions=True).name
    ig = frappe.get_all("Item Group", filters={"is_group": 0}, pluck="name", limit=1)[0]
    item = f"TEST-F26-SVC-{TAG}"
    frappe.get_doc({"doctype": "Item", "item_code": item, "item_name": item, "item_group": ig, "stock_uom": "Nos", "is_stock_item": 0}).insert(ignore_permissions=True)
    prof = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST F26 P {TAG}", "company": CO, "customer": cust, "warehouse": wh,
                           "currency": co.default_currency, "selling_price_list": "TEST RETAIL", "write_off_account": co.write_off_account,
                           "write_off_cost_center": co.cost_center, "cost_center": co.cost_center, "allow_partial_payment": 1,
                           "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                           "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                           "paris_limit_change_reason": f"TEST F26 cash flow profile made for the runtime run {TAG}"})
    prof.insert(ignore_permissions=True)
    # today's money: 10000 opening, 1600 POS sales, 700 from the customer, 500 to the supplier
    je = frappe.get_doc({"doctype": "Journal Entry", "company": CO, "posting_date": str(D(-60)), "voucher_type": "Journal Entry",
                         "user_remark": f"TEST F26 opening {TAG}",
                         "accounts": [{"account": cash, "debit_in_account_currency": 10000, "cost_center": co.cost_center},
                                      {"account": equity, "credit_in_account_currency": 10000, "cost_center": co.cost_center}]})
    je.insert(ignore_permissions=True)
    je.submit()
    for n, amt in ((-14, 600), (-7, 1000)):
        pos_sale(CO, prof.name, wh, cust, item, amt, D(n), cash)

    def sinv(posting, due, amount):
        si = frappe.get_doc({"doctype": "Sales Invoice", "company": CO, "customer": cust, "set_posting_time": 1, "posting_date": str(posting),
                             "due_date": str(due), "update_stock": 0, "items": [{"item_code": item, "qty": 1, "rate": amount}]})
        si.insert(ignore_permissions=True)
        si.submit()
        return si.name

    def pinv(posting, amount, schedule=None, due=None):
        d = {"doctype": "Purchase Invoice", "company": CO, "supplier": sup, "set_posting_time": 1, "posting_date": str(posting),
             "due_date": str(due or schedule[-1][0]), "update_stock": 0, "items": [{"item_code": item, "qty": 1, "rate": amount}]}
        if schedule:
            d["payment_schedule"] = [{"due_date": str(x), "invoice_portion": 100.0 * a / amount, "payment_amount": a} for x, a in schedule]
        pi = frappe.get_doc(d)
        pi.insert(ignore_permissions=True)
        pi.submit()
        return pi.name

    def pay(dt, dn, amount, day):
        from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
        pe = get_payment_entry(dt, dn, party_amount=amount)
        pe.posting_date = str(day)
        if dt == "Sales Invoice":
            pe.paid_to = cash
        else:
            pe.paid_from = cash
        pe.paid_amount = pe.received_amount = amount
        pe.references[0].allocated_amount = amount
        pe.reference_no, pe.reference_date = f"F26-{TAG}", str(day)
        pe.insert(ignore_permissions=True)
        pe.submit()
        return pe.name

    # customers (due = posting + 30, the same with or without F7's credit days): X paid 400 on time, 300 ten days late, 300 still owed
    X = sinv(D(-100), D(-70), 1000)
    pay("Sales Invoice", X, 400, D(-80))
    pay("Sales Invoice", X, 300, D(-60))
    Y = sinv(D(-2), D(28), 600)
    # suppliers
    P1 = pinv(D(-5), 1000, [(D(5), 500), (D(20), 500)])
    P2 = pinv(D(-40), 300, due=D(-3))
    P3 = pinv(D(-10), 800, [(D(7), 400), (D(25), 400)])
    pay("Purchase Invoice", P3, 500, D(-1))
    P4 = pinv(D(-2), 250, due=D(45))
    frappe.db.commit()
    return frappe._dict(CO=CO, cash=cash, wh=wh, cust=cust, sup=sup, item=item, X=X, Y=Y, P=[P1, P2, P3, P4])


def pos_sale(CO, profile, wh, cust, item, amount, day, cash):
    from paris_erp import pos_guard
    d = frappe.get_doc({"doctype": "Sales Invoice", "company": CO, "customer": cust, "is_pos": 1, "pos_profile": profile, "update_stock": 0,
                        "set_posting_time": 1, "posting_date": str(day), "due_date": str(day), "set_warehouse": wh, "selling_price_list": "TEST RETAIL",
                        "ignore_pricing_rule": 1, "account_for_change_amount": cash,
                        "items": [{"item_code": item, "qty": 1, "rate": amount, "price_list_rate": amount, "warehouse": wh}],
                        "payments": [{"mode_of_payment": "Cash", "amount": 0, "account": cash}]})
    d.flags.ignore_permissions = True
    with pos_guard.cashier_api():
        d.insert()
        d.payments[0].amount = flt(d.rounded_total or d.grand_total)
        d.save()
        d.submit()
    return d.name


def expected(today, threshold):
    """The day-by-day balance worked out here, independently of the code under test."""
    out = {1: 300.0, 5: 500.0, 20: 500.0, 25: 300.0}
    inn = {28: 240.0}                               # 600 x the on-time share 0.4 (400 of 1000 paid by the due date)
    bal, rows = 11800.0, []
    for i in range(1, 31):
        d = getdate(add_days(today, i))
        sales = 800.0 if d.weekday() == getdate(today).weekday() else 0.0      # (600 + 1000) / 2 occurrences since the first sale
        bal = round(bal + sales + inn.get(i, 0.0) + 5.0 - out.get(i, 0.0), 2)   # 5 = 300 overdue x 0.5 / 30
        rows.append((str(d), bal))
    low = min(rows, key=lambda r: (r[1], r[0]))
    first = next((r[0] for r in rows if r[1] < threshold - 0.005), None)
    return rows, low, first


def run():
    from paris_erp import cashflow as M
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


def one(rep, co):
    return next((c for c in rep["companies"] if c["company"] == co), None)


def _run(M, OW, rules):
    today = getdate(nowdate())
    frappe.db.set_single_value("PARIS Settings", FIELD, 0, update_modified=False)
    frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
    S = setup(today)
    CO = S.CO
    U = {"mgr": make_user("mgr", ["PARIS Branch Manager"]), "cashier": make_user("cash", ["PARIS Cashier"]), "sysmgr": make_user("sys", ["System Manager"]),
         "plain": make_user("plain", []), "acct": make_user("acct", ["Accounts Manager"]), "acct2": make_user("acct2", ["Accounts User"]),
         "owner_t": make_user("ownr", ["System Manager"])}
    OWNER = OW.owner_account() or "Administrator"
    _info(f"company {CO}; owner={'designated' if OW.owner_account() else 'Administrator'}")
    before = counts()
    mod_before = {n: frappe.db.get_value(dt, n, "modified") for dt, n in [("Sales Invoice", S.X), ("Sales Invoice", S.Y)] + [("Purchase Invoice", p) for p in S.P]}

    # ---------------------------------------------------------------- the figures, as the owner
    rep = as_user(OWNER, lambda: M.get_forecast(company=CO))
    c = one(rep, CO)
    days = {i + 1: d for i, d in enumerate(c["days"])} if c else {}
    check("only_the_asked_company", lambda: ([x["company"] for x in rep["companies"]] == [CO], str([x["company"] for x in rep["companies"]])[:200]))
    check("thirty_days_from_tomorrow", lambda: (len(c["days"]) == 30 and c["days"][0]["date"] == str(add_days(today, 1)), c["days"][0]["date"]))
    check("opening_is_cash_and_bank_today", lambda: (near(c["opening"], 11800), str(c["opening"])))
    check("supplier_schedule_rows_on_their_days", lambda: (near(days[5]["out"]["suppliers"], 500) and near(days[20]["out"]["suppliers"], 500),
                                                           f"{days[5]['out']} {days[20]['out']}"))
    check("supplier_overdue_due_on_day_1", lambda: (near(days[1]["out"]["suppliers"], 300), str(days[1]["out"])))
    check("supplier_paid_part_consumes_earliest_row", lambda: (near(days[7]["out"]["suppliers"], 0) and near(days[25]["out"]["suppliers"], 300),
                                                               f"{days[7]['out']} {days[25]['out']}"))
    check("supplier_due_after_day_30_left_out", lambda: (near(c["totals"]["out"]["suppliers"], 1600) and near(c["beyond"], 250),
                                                         f"{c['totals']['out']} beyond={c['beyond']}"))
    check("collection_rates_from_own_payments", lambda: (near(c["rates"]["on_time"], 0.4) and near(c["rates"]["overdue"], 0.5) and c["rates"]["invoices"] == 1,
                                                         str(c["rates"])))
    check("customer_due_at_on_time_share", lambda: (near(days[28]["in"]["customers_due"], 240), str(days[28]["in"])))
    check("customer_overdue_spread_at_collection_share", lambda: (near(c["overdue_now"], 300) and all(near(d["in"]["customers_overdue"], 5) for d in c["days"]),
                                                                  str(days[3]["in"])))
    wd = [i for i in range(1, 31) if getdate(add_days(today, i)).weekday() == today.weekday()]
    check("weekday_sales_average", lambda: (all(near(days[i]["in"]["sales"], 800) for i in wd) and near(days[1]["in"]["sales"], 0) and len(wd) == 4,
                                            str([days[i]["in"]["sales"] for i in wd])))
    rows, low, first = expected(today, 0)
    check("balance_day_by_day", lambda: (all(near(days[i]["balance"], rows[i - 1][1]) for i in range(1, 31)),
                                         str([(d["date"], d["balance"]) for d in c["days"][:6]])[:300]))
    check("lowest_balance_and_day", lambda: (c["lowest"]["date"] == low[0] and near(c["lowest"]["balance"], low[1]), f"{c['lowest']} vs {low}"))
    check("no_warning_with_threshold_off", lambda: (c["below"] is False and c["first_below"] is None and c["warning"] == "", str(c["first_below"])))
    check("labels_arabic", lambda: (rep["labels"]["title"] == "توقع الكاش ٣٠ يوم", ""))
    src = rep["sources"]
    check("sources_reported", lambda: (src["cheques_f10"] == ("read" if frappe.db.exists("DocType", "PARIS Cheque") else "absent")
                                       and src["expenses_f12"] == ("read" if frappe.db.exists("DocType", "PARIS Branch Expense") else "absent")
                                       and set(src) >= {"advances", "payroll", "obligations"}, str(src)))
    # one company's documents never in another's forecast
    allc = as_user(OWNER, lambda: M.get_forecast())
    m = one(allc, MAIN)
    check("all_companies_listed", lambda: (m is not None and one(allc, CO) is not None, str([x["company"] for x in allc["companies"]])[:200]))

    def other_company_doc():
        m0 = one(as_user(OWNER, lambda: M.get_forecast(company=MAIN)), MAIN)["days"][7]["out"]["suppliers"]
        pi = frappe.get_doc({"doctype": "Purchase Invoice", "company": MAIN, "supplier": S.sup, "set_posting_time": 1, "posting_date": str(today),
                             "due_date": str(add_days(today, 8)), "update_stock": 0, "items": [{"item_code": S.item, "qty": 1, "rate": 777}]})
        pi.insert(ignore_permissions=True)
        pi.submit()
        frappe.db.commit()
        m1 = one(as_user(OWNER, lambda: M.get_forecast(company=MAIN)), MAIN)["days"][7]["out"]["suppliers"]
        c1 = one(as_user(OWNER, lambda: M.get_forecast(company=CO)), CO)["days"][7]["out"]["suppliers"]
        return near(m1 - m0, 777) and near(c1, 0), f"main {m0} -> {m1}; ours {c1}"
    check("company_separation", other_company_doc)
    before = counts()                       # the purchase invoice above is ours, made on purpose

    # ---------------------------------------------------------------- arguments
    check("list_argument_refused", lambda: raises(lambda: as_user(OWNER, lambda: M.get_forecast(company=["like", "%"])), "BAD_PAYLOAD"))
    check("unknown_company_refused", lambda: raises(lambda: as_user(OWNER, lambda: M.get_forecast(company=f"No Such Company {TAG}")), "BAD_PAYLOAD"))

    # ---------------------------------------------------------------- read only
    for _ in range(2):
        as_user(OWNER, lambda: M.get_forecast())
    check("nothing_written_by_reading", lambda: (counts() == before, f"{before} -> {counts()}"))
    check("invoices_untouched", lambda: (all(frappe.db.get_value(dt, n, "modified") == mod_before[n]
                                              for dt, n in [("Sales Invoice", S.X), ("Sales Invoice", S.Y)] + [("Purchase Invoice", p) for p in S.P]), ""))

    # ---------------------------------------------------------------- the phone page
    def page(user):
        def r():
            p = M.CashflowPage(path="paris-cashflow")
            resp = p.render()
            return resp.status_code, resp.get_data(as_text=True), resp.headers.get("Content-Security-Policy") or ""
        return as_user(user, r)
    st, body, csp = page(OWNER)
    check("page_for_owner_has_no_figure", lambda: (st == 200 and "get_forecast" in body and "11800" not in body and "11,800" not in body
                                                   and "nonce-" in csp and 'dir="rtl"' in body, f"{st} {csp[:60]}"))
    for key in ("cashier", "mgr", "plain", "acct"):
        st2, body2, _ = page(U[key])
        check(f"page_refused_{key}", lambda st2=st2, body2=body2: (st2 == 403 and "11800" not in body2 and "get_forecast" not in body2, str(st2)))
    st3, _b, _c = page("Guest")
    check("page_guest_to_login", lambda: (st3 == 302, str(st3)))
    check("page_route_only", lambda: (M.CashflowPage(path="paris-cashflow").can_render() and not M.CashflowPage(path="paris-cashflow2").can_render(), ""))

    # ---------------------------------------------------------------- the owner's minimum balance
    check("minimum_by_system_manager_refused", lambda: refused(lambda: save_settings(U["sysmgr"], **{FIELD: 5000})))
    def sysmgr_direct():
        doc = frappe.get_doc("PARIS Settings")
        doc.set(FIELD, 5000)
        return as_user(U["sysmgr"], lambda: refused(lambda: M.validate_settings(doc), "OWNER_ONLY"))
    check("minimum_refused_by_the_cashflow_guard_itself", sysmgr_direct)
    def acct_change():
        try:
            save_settings(U["acct"], **{FIELD: 5000})
            how = "save accepted, level-1 value dropped by Frappe"
        except Exception as e:  # noqa: BLE001
            how = "refused: " + _err(e)[:120]
        return flt(M.threshold()) == 0, how
    check("minimum_by_accountant_not_changed", acct_change)
    check("minimum_negative_refused", lambda: raises(lambda: save_settings(OWNER, **{FIELD: -5}), "BAD_PAYLOAD"))
    check("minimum_unchanged_after_refusals", lambda: (flt(M.threshold()) == 0, str(M.threshold())))
    check("minimum_set_by_owner", lambda: (save_settings(OWNER, **{FIELD: 11500}) and flt(M.threshold()) == 11500, str(M.threshold())))
    frappe.db.commit()
    check("minimum_change_logged_with_reason", lambda: bool(frappe.get_all("PARIS Audit Log", filters={"event": "limit_change", "details": ["like", f"%{FIELD}%"],
                                                                                                       "reason": ["like", f"%{TAG}%"]}, limit=1)))
    w = one(as_user(OWNER, lambda: M.get_forecast(company=CO)), CO)
    rows, low, first = expected(today, 11500)
    check("warning_under_threshold", lambda: (w["below"] is True and w["first_below"] == first and "هينزل تحت" in w["warning"]
                                              and [d["below"] for d in w["days"]] == [r[1] < 11500 - 0.005 for r in rows], f"{w['first_below']} vs {first}"))

    # ---------------------------------------------------------------- scope: who is refused (no figure in the message)
    figures = ("11800", "11,800", "1600", "240", "11500")
    for key in ("cashier", "mgr", "plain", "acct", "acct2", "sysmgr"):
        code = "COMPANY_FIGURES" if key == "sysmgr" and OW.owner_account() else "NOT_ALLOWED"
        res = as_user(U[key], lambda code=code: refused(lambda: M.get_forecast(), code))
        check(f"{key}_refused_by_default", lambda res=res: (res[0] and not any(f in res[1] for f in figures), res[1][:200]))
    check("guest_refused", lambda: as_user("Guest", lambda: refused(lambda: M.get_forecast())))
    for key in ("mgr", "cashier", "plain"):
        try:
            rules.append(rule(OWNER, U[key], "Grant"))
            check(f"{key}_with_grant_still_refused", lambda key=key: as_user(U[key], lambda: refused(lambda: M.get_forecast(company=CO), "NOT_ALLOWED")))
        except Exception as e:  # noqa: BLE001
            _out(f"{key}_with_grant_still_refused", False, "rule not made: " + _err(e))
    gb = rule(OWNER, U["acct"], "Grant", branch=S.wh)
    rules.append(gb)
    check("branch_rule_does_not_open_company_figures", lambda: as_user(U["acct"], lambda: refused(lambda: M.get_forecast(company=CO), "NOT_ALLOWED")))
    g = rule(OWNER, U["acct"], "Grant")
    rules.append(g)
    ga = as_user(U["acct"], lambda: one(M.get_forecast(company=CO), CO))
    check("accountant_with_grant_positive_control", lambda: (ga is not None and near(ga["opening"], 11800), ""))
    st4, _b, _c = page(U["acct"])
    check("page_for_granted_accountant", lambda: (st4 == 200, str(st4)))
    drop_rule(OWNER, g)
    check("rule_removed_closes_again", lambda: as_user(U["acct"], lambda: refused(lambda: M.get_forecast(), "NOT_ALLOWED")))
    ask = rule(OWNER, U["acct2"], "Ask")
    rules.append(ask)
    check("ask_rule_asks_the_owner", lambda: as_user(U["acct2"], lambda: refused(lambda: M.get_forecast(), "ASK_OWNER")))
    drop_rule(OWNER, ask)
    blk = rule(OWNER, U["acct2"], "Block")
    rules.append(blk)
    check("block_rule_refuses", lambda: as_user(U["acct2"], lambda: refused(lambda: M.get_forecast(), "NOT_ALLOWED")))
    check("nobody_makes_a_rule_for_himself", lambda: refused(lambda: rule(U["acct"], U["acct"], "Grant"), "OWNER_ONLY"))
    check("non_owner_cannot_make_a_rule", lambda: refused(lambda: rule(U["sysmgr"], U["plain"], "Grant"), "OWNER_ONLY"))

    # ---------------------------------------------------------------- D-036: an owner designated
    had_owner = OW.owner_account()
    try:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        check("d036_owner_designated_for_this_block", lambda: bool(OW.owner_account()))
        check("d036_system_manager_refused", lambda: as_user(U["sysmgr"], lambda: refused(lambda: M.get_forecast(), "COMPANY_FIGURES")))
        check("d036_administrator_refused", lambda: refused(lambda: M.get_forecast(), "COMPANY_FIGURES"))
        st5, body5, _c = page("Administrator")
        check("d036_administrator_page_refused", lambda: (st5 == 403 and "get_forecast" not in body5, str(st5)))
        if not had_owner:
            check("d036_owner_positive_control", lambda: near(one(as_user(U["owner_t"], lambda: M.get_forecast(company=CO)), CO)["opening"], 11800))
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
            check(f"d036_grant_to_{key}_still_refused", lambda who=who: as_user(who, lambda: refused(lambda: M.get_forecast(), "COMPANY_FIGURES")))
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
    exec(compile(SRC, "f26_runtime_attacks", "exec"), {"__name__": "__main__"})
finally:
    _ParisDoc.insert = _paris_orig_insert
