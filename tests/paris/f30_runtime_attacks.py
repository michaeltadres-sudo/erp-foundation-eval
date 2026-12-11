"""F30 (D-086) supplier scorecard on a real site: run by paris-features.yml as one module in `bench --site frontend console` (fake data only,
TEST users with random passwords; only CHECK / INFO lines are printed; an unexpected error prints a FAIL line, never a traceback).
Checks: every number of the scorecard against real ERPNext documents (Purchase Orders and their Receipts on time and late, a cancelled receipt
and its amendment, a return to the supplier, a Purchase Invoice and a part payment for the open balance, sales above and below cost for the
margin and the F2 claim, a second supplier with no PO and no sales); numerators / denominators; "no data" never a fake 0; F13 / F31 absent
-> "غير متاح"; the score formula and the ranking; nothing written by a read (GL, stock, payments, prices, WhatsApp); scope (cashier, plain
user, branch manager even with a Grant, System Manager and accounts manager by default, the owner's Grant / Ask / Block for SSC-VIEW and
SSC-MARGIN, D-099: the margin is a per-person choice); bad arguments; owner-only settings with a reason, step-up; D-036 with an owner designated.
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import json
import secrets

import frappe
from frappe.utils import add_days, flt, getdate, nowdate

SYS = "paris_f30"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)
COST_WORDS = ("margin", "revenue", "cost", "balance", "claims")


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
    email = f"f30.{key}.{TAG}@example.com"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"F30 {key}", "send_welcome_email": 0,
                        "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_warehouse(key):
    w = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"F30 {key} {TAG}", "company": COMPANY})
    w.insert(ignore_permissions=True)
    return w.name


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST F30 {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST F30 supplier scorecard profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def no_tax(doc):
    doc.taxes_and_charges = None
    doc.set("taxes", [])
    return doc


def order(sup, wh, item, qty, rate, ordered, due):
    po = frappe.get_doc({"doctype": "Purchase Order", "supplier": sup, "company": COMPANY, "transaction_date": str(ordered), "schedule_date": str(due),
                         "set_warehouse": wh, "items": [{"item_code": item, "qty": qty, "rate": rate, "price_list_rate": rate, "warehouse": wh,
                                                         "schedule_date": str(due)}]})
    no_tax(po).insert(ignore_permissions=True)
    po.submit()
    return po


def receipt_from_order(po, day, season, submit=True):
    try:
        from erpnext.buying.doctype.purchase_order.mapper import make_purchase_receipt
    except ImportError:
        from erpnext.buying.doctype.purchase_order.purchase_order import make_purchase_receipt
    pr = make_purchase_receipt(po.name)
    pr.set_posting_time = 1
    pr.posting_date = str(day)
    for it in pr.items:
        it.paris_season = season
    no_tax(pr).insert(ignore_permissions=True)
    if submit:
        pr.submit()
    return pr


def receipt(sup, wh, lines, day, season):
    pr = frappe.get_doc({"doctype": "Purchase Receipt", "supplier": sup, "company": COMPANY, "set_warehouse": wh, "set_posting_time": 1,
                         "posting_date": str(day), "items": [{"item_code": i, "qty": q, "rate": r, "price_list_rate": r, "warehouse": wh,
                                                              "paris_season": season} for i, q, r in lines]})
    no_tax(pr).insert(ignore_permissions=True)
    pr.submit()
    return pr


def return_receipt(pr_name, qty, day):
    from erpnext.controllers.sales_and_purchase_return import make_return_doc
    r = make_return_doc("Purchase Receipt", pr_name)
    for it in r.items:
        it.qty = -qty
        it.received_qty = -qty
        it.rejected_qty = 0
    r.set_posting_time = 1
    r.posting_date = str(day)
    no_tax(r).insert(ignore_permissions=True)
    r.submit()
    return r


def invoice_from_receipt(pr_name, day):
    try:
        from erpnext.stock.doctype.purchase_receipt.mapper import make_purchase_invoice
    except ImportError:
        from erpnext.stock.doctype.purchase_receipt.purchase_receipt import make_purchase_invoice
    pi = make_purchase_invoice(pr_name)
    pi.set_posting_time = 1
    pi.posting_date = str(day)
    pi.due_date = str(day)
    no_tax(pi).insert(ignore_permissions=True)
    pi.submit()
    return pi


def payment(pi_name, amount, day):
    from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
    pe = get_payment_entry("Purchase Invoice", pi_name, party_amount=amount)
    pe.set("references", [])
    pe.paid_amount = amount
    pe.received_amount = amount
    pe.posting_date = str(day)
    pe.reference_no = f"F30-{TAG}-{secrets.token_hex(2)}"
    pe.reference_date = str(day)
    pe.insert(ignore_permissions=True)
    pe.submit()
    return pe


def sell(wh, lines, customer, day):
    si = frappe.get_doc({"doctype": "Sales Invoice", "customer": customer, "company": COMPANY, "update_stock": 1, "set_warehouse": wh,
                         "set_posting_time": 1, "posting_date": str(day), "posting_time": "12:00:00", "due_date": str(day),
                         "selling_price_list": "TEST RETAIL", "items": [{"item_code": i, "qty": q, "rate": r, "warehouse": wh} for i, q, r in lines]})
    si.insert(ignore_permissions=True)
    si.submit()
    return si.name


def gl_balance(sup):
    r = frappe.db.sql("select ifnull(sum(credit - debit), 0) from `tabGL Entry` where party_type='Supplier' and party=%s and company=%s and is_cancelled=0",
                      (sup, COMPANY))
    return round(flt(r[0][0]), 2)


def rule(owner_user, user, action, decision, branch=None):
    def mk():
        r = frappe.get_doc({"doctype": "PARIS Permission Rule", "user": user, "action": action, "decision": decision, "branch": branch,
                            "reason": f"TEST F30 rule for run {TAG} ({action} {decision})"})
        r.insert(ignore_permissions=True)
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
        doc.limit_change_reason = f"TEST F30 supplier scorecard settings change number {REASON_N[0]} for run {TAG}"
        doc.save()
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        return True
    return as_user(user, mk)


SSC_FIELDS = ("ssc_w_sell", "ssc_w_margin", "ssc_w_return", "ssc_w_ontime", "ssc_w_defect", "ssc_margin_target", "ssc_return_cap", "ssc_grace_days")
COUNTED = ("GL Entry", "Stock Ledger Entry", "Payment Entry", "Journal Entry", "PARIS WhatsApp Message", "Purchase Invoice", "Purchase Receipt",
           "Item Price", "PARIS Price Change", "Notification Log")


def counts():
    return {dt: frappe.db.count(dt) for dt in COUNTED}


def money_free(answer):
    text = json.dumps(answer.get("rows"), ensure_ascii=False, default=str)
    hits = [w for w in COST_WORDS if f'"{w}"' in text]
    return not hits, ",".join(hits)


def row_of(answer, sup, season):
    got = [r for r in answer["rows"] if r["supplier"] == sup and r["season"] == season]
    return got[0] if got else None


def run():
    from paris_erp import owner as OW
    from paris_erp import supplier_score as SS
    frappe.set_user("Administrator")
    _info(f"start run {TAG}")
    raw_had = {f: frappe.db.sql("select value from `tabSingles` where doctype='PARIS Settings' and field=%s", (f,)) for f in SSC_FIELDS}
    rules = []
    try:
        _run(SS, OW, rules)
    finally:
        for n in rules:
            try:
                drop_rule(OW.owner_account() or "Administrator", n)
            except Exception as e:  # noqa: BLE001
                _info(f"rule {n} not removed: {_err(e)}")
        for f in SSC_FIELDS:
            if raw_had[f]:
                frappe.db.set_single_value("PARIS Settings", f, raw_had[f][0][0], update_modified=False)
            else:
                frappe.db.sql("delete from `tabSingles` where doctype='PARIS Settings' and field=%s", (f,))
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()
        _info("settings restored")


def _run(SS, OW, rules):
    from paris_erp import supplier_score_logic as L
    today = getdate(nowdate())
    OWNER = OW.owner_account() or "Administrator"
    # ---------------------------------------------------------------- setup
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST F30 C {TAG}", "customer_type": "Individual", "customer_group": base.customer_group,
                           "territory": base.territory}).insert(ignore_permissions=True).name
    sg = frappe.get_all("Supplier Group", filters={"is_group": 0}, pluck="name", limit=1) or frappe.get_all("Supplier Group", pluck="name", limit=1)
    SA = frappe.get_doc({"doctype": "Supplier", "supplier_name": f"TEST F30 SA {TAG}", "supplier_group": sg[0]}).insert(ignore_permissions=True).name
    SB = frappe.get_doc({"doctype": "Supplier", "supplier_name": f"TEST F30 SB {TAG}", "supplier_group": sg[0]}).insert(ignore_permissions=True).name
    season = None
    for _i in range(40):
        y = 2050 + secrets.randbelow(49)
        if not frappe.db.exists("PARIS Season", f"Summer {y}"):
            season = frappe.get_doc({"doctype": "PARIS Season", "season_type": "Summer", "year": y, "season_name": f"Summer {y}",
                                     "start_date": str(add_days(today, -60)), "end_date": str(add_days(today, 30)), "enabled": 1}).insert(ignore_permissions=True).name
            break
    grp = frappe.get_all("Item Group", filters={"is_group": 0}, pluck="name", limit=1)[0]
    I = {}
    for k in ("M1", "M2", "M3"):
        code = f"TEST-F30-{k}-{TAG}"
        frappe.get_doc({"doctype": "Item", "item_code": code, "item_name": code, "item_group": grp, "stock_uom": "Nos", "is_stock_item": 1,
                        "valuation_rate": 100, "paris_season": season}).insert(ignore_permissions=True)
        I[k] = code
    W1, W2 = make_warehouse("W1"), make_warehouse("W2")
    U = {"mgr1": make_user("mgr1", ["PARIS Branch Manager"]), "cashier": make_user("cash", ["PARIS Cashier"]),
         "sysmgr": make_user("sys", ["System Manager"]), "plain": make_user("plain", []), "plain2": make_user("plain2", []),
         "acct": make_user("acct", ["Accounts Manager"]), "acct2": make_user("acct2", ["Accounts User"]),
         "acct3": make_user("acct3", ["Accounts User"]), "owner_t": make_user("ownr", ["System Manager"])}
    make_profile("P1", W1, [U["cashier"], U["mgr1"]], cust)
    frappe.db.commit()
    check("setup_season_made", lambda: (bool(season), str(season)))

    # ---------------------------------------------------------------- the documents (supplier A: orders, receipts, a return, sales; B: no order, no sale)
    po1 = order(SA, W1, I["M1"], 10, 100, add_days(today, -45), add_days(today, -20))
    pr1 = receipt_from_order(po1, add_days(today, -20), season)                         # on the PO date: on time
    po2 = order(SA, W1, I["M2"], 10, 100, add_days(today, -45), add_days(today, -30))
    receipt_from_order(po2, add_days(today, -25), season)                               # 5 days late
    po3 = order(SA, W1, I["M1"], 5, 100, add_days(today, -45), add_days(today, -10))
    pr3 = receipt_from_order(po3, add_days(today, -2), season)                          # 8 days late, then cancelled
    pr3.cancel()
    pr3a = frappe.copy_doc(pr3)                                                          # its amendment, posted on time
    pr3a.amended_from = pr3.name
    pr3a.docstatus = 0
    pr3a.set_posting_time = 1
    pr3a.posting_date = str(add_days(today, -12))
    no_tax(pr3a).insert(ignore_permissions=True)
    pr3a.submit()
    pi1 = invoice_from_receipt(pr1.name, add_days(today, -19))                          # 10 x 100 = 1000 owed
    payment(pi1.name, 300, add_days(today, -15))                                         # 300 paid: open 700
    sell(W1, [(I["M1"], 4, 250)], cust, add_days(today, -8))                             # above cost
    return_receipt(pr1.name, 2, add_days(today, -7))                                     # 2 back to supplier A
    sell(W1, [(I["M2"], 10, 90)], cust, add_days(today, -6))                             # below cost: claim 10 x 10
    receipt(SB, W2, [(I["M3"], 5, 50)], add_days(today, -9), season)                     # supplier B: no PO, nothing sold
    frappe.db.commit()
    _info(f"suppliers {SA} {SB}; season {season}; owner={'designated' if OW.owner_account() else 'Administrator'}")

    # ---------------------------------------------------------------- the numbers (owner)
    before = counts()
    ans = as_user(OWNER, lambda: SS.get_scorecard(season=season))
    check("read_writes_nothing", lambda: (counts() == before, str({k: (before[k], v) for k, v in counts().items() if before[k] != v})))
    a = row_of(ans, SA, season)
    b = row_of(ans, SB, season)
    check("owner_sees_both_suppliers_of_the_season", lambda: (a is not None and b is not None and len(ans["rows"]) == 2, str([r["supplier"] for r in ans["rows"]])))
    m = (a or {}).get("metrics", {})
    check("received_returned_sold", lambda: ((a["received"], a["returned"], a["sold"]) == (25, 2, 14), str((a["received"], a["returned"], a["sold"]))))
    check("sell_through_num_den", lambda: ((m["sell_through"]["num"], m["sell_through"]["den"]) == (14, 23) and abs(m["sell_through"]["value"] - round(14 / 23, 4)) < 1e-9,
                                         str(m["sell_through"])))
    check("return_rate_num_den", lambda: ((m["return_rate"]["num"], m["return_rate"]["den"]) == (2, 25), str(m["return_rate"])))
    check("margin_num_den", lambda: (flt(m["margin"]["num"]) == 500 and flt(m["margin"]["den"]) == 1900, str(m["margin"])))
    check("on_time_cancelled_excluded_amendment_counted", lambda: ((m["on_time"]["num"], m["on_time"]["den"]) == (2, 3), str(m["on_time"])))
    check("open_balance_from_gl", lambda: (flt(a["balance"]) == 700 and gl_balance(SA) == 700, f"{a['balance']} gl {gl_balance(SA)}"))
    check("claims_from_f2", lambda: (flt(a["claims"]) == 100, str(a["claims"])))
    f13, f31 = ans["f13"], ans["f31"]
    _info(f"f13 {f13} f31 {f31}")
    check("price_changes_not_available_without_f13", lambda: ((m["price_changes"]["status"] == "not_available" and m["price_changes"]["label"] == "غير متاح")
                                                              if not f13 else m["price_changes"]["status"] == "ok", str(m["price_changes"])))
    check("defect_rate_not_available_without_f31", lambda: ((m["defect_rate"]["status"] == "not_available" and m["defect_rate"]["label"] == "غير متاح")
                                                            if not f31 else m["defect_rate"]["status"] == "ok", str(m["defect_rate"])))
    mb = (b or {}).get("metrics", {})
    check("supplier_without_po_has_no_on_time_data_not_zero", lambda: (mb["on_time"]["status"] == "no_data" and mb["on_time"]["value"] is None, str(mb["on_time"])))
    check("supplier_without_sales_margin_no_data", lambda: (mb["margin"]["value"] is None and mb["sell_through"]["value"] == 0, str(mb)[:200]))
    check("supplier_without_gl_balance_is_no_data", lambda: (b["balance"] is None, str(b["balance"])))
    cfg = SS.settings()
    def formula():
        used = {"sell_through": m["sell_through"]["value"], "margin": m["margin"]["value"], "return_rate": m["return_rate"]["value"], "on_time": m["on_time"]["value"]}
        if f31:
            used["defect_rate"] = m["defect_rate"]["value"]
        num = sum(cfg[L.WEIGHTS[k]] * L.goodness(k, v, cfg) for k, v in used.items())
        den = sum(cfg[L.WEIGHTS[k]] for k in used)
        return abs(a["score"]["value"] - round(100 * num / den, 1)) < 1e-9 and a["score"]["basis"] == "with_margin", f"{a['score']} expect {round(100 * num / den, 1)}"
    check("score_formula", formula)
    check("ranking_score_order", lambda: (a["rank"] == 1 and b["rank"] == 2 and a["score"]["value"] > b["score"]["value"], f"{a['rank']} {b['rank']}"))
    check("supplier_filter", lambda: [r["supplier"] for r in as_user(OWNER, lambda: SS.get_scorecard(season=season, supplier=SB))["rows"]] == [SB])
    check("owner_without_cost_on_request", lambda: money_free(as_user(OWNER, lambda: SS.get_scorecard(season=season, with_cost="0"))))

    # ---------------------------------------------------------------- bad arguments
    check("list_argument_refused", lambda: raises(lambda: as_user(OWNER, lambda: SS.get_scorecard(season=json.dumps([season]))), "BAD_PAYLOAD"))
    check("with_cost_value_refused", lambda: raises(lambda: as_user(OWNER, lambda: SS.get_scorecard(season=season, with_cost="2")), "BAD_PAYLOAD"))
    check("unknown_company_refused", lambda: raises(lambda: as_user(OWNER, lambda: SS.get_scorecard(company=f"NO SUCH CO {TAG}")), "BAD_PAYLOAD"))

    # ---------------------------------------------------------------- who sees what (defaults)
    sc = lambda **kw: SS.get_scorecard(season=season, **kw)  # noqa: E731
    check("guest_refused", lambda: as_user("Guest", lambda: refused(sc, "NOT_ALLOWED")))
    check("cashier_refused", lambda: as_user(U["cashier"], lambda: refused(sc, "NOT_ALLOWED")))
    check("plain_user_refused_by_default", lambda: as_user(U["plain"], lambda: refused(sc, "NOT_ALLOWED")))
    check("branch_manager_refused", lambda: as_user(U["mgr1"], lambda: refused(sc, "NOT_ALLOWED")))
    check("accounts_manager_refused_by_default", lambda: as_user(U["acct"], lambda: refused(sc, "NOT_ALLOWED")))
    if not OW.owner_account():
        check("system_manager_refused_by_default", lambda: as_user(U["sysmgr"], lambda: refused(sc, "NOT_ALLOWED")))

    # ---------------------------------------------------------------- the owner's rules (D-097, D-099)
    for who in ("acct", "acct2", "plain", "cashier", "mgr1"):
        rules.append(rule(OWNER, U[who], "SSC-VIEW", "Grant"))
    def acct_view():
        r = as_user(U["acct"], sc)
        x = row_of(r, SA, season)
        return r["with_cost"] and x is not None and flt(x["metrics"]["margin"]["num"]) == 500 and flt(x["balance"]) == 700, str(r["basis"])
    check("granted_accountant_sees_margin_by_default_cost_reader", acct_view)
    # D-072 record (CI 48895276540): a Grant does not open the chain-wide scorecard to a plain user: the base's deny-by-default branch rule
    # (branch.is_restricted, review 2 Q06) makes every user outside the chain-wide roles branch-scoped. The non-cost view is tested below on
    # an accounts user whose margin the owner blocked (acct2), and the per-person margin choice (D-099) on two accounts users.
    check("granted_plain_user_still_refused_branch_scoped", lambda: as_user(U["plain"], lambda: refused(sc, "NOT_ALLOWED")))
    check("granted_plain_user_asks_cost_refused", lambda: as_user(U["plain"], lambda: refused(lambda: sc(with_cost="1"), "NOT_ALLOWED")))
    rb2 = rule(OWNER, U["acct2"], "SSC-MARGIN", "Block")
    rules.append(rb2)
    def acct2_view():
        r = as_user(U["acct2"], sc)
        x = row_of(r, SA, season)
        ok, hits = money_free(r)
        return ok and not r["with_cost"] and x is not None and x["score"]["basis"] == "without_margin" and x["metrics"]["sell_through"]["num"] == 14, hits
    check("d099_margin_blocked_for_one_person_sees_no_money", acct2_view)
    def no_margin_in_score():
        x = row_of(as_user(U["acct2"], sc), SA, season)
        return "margin" not in [u["metric"] for u in x["score"]["used"]], str(x["score"])
    check("score_of_non_cost_viewer_leaves_margin_out", no_margin_in_score)
    check("d099_same_role_other_person_keeps_margin", acct_view)
    check("cashier_with_grant_still_refused", lambda: as_user(U["cashier"], lambda: refused(sc, "NOT_ALLOWED")))
    check("branch_manager_with_grant_still_refused", lambda: as_user(U["mgr1"], lambda: refused(sc, "NOT_ALLOWED")))
    rules.append(rule(OWNER, U["cashier"], "SSC-MARGIN", "Grant"))
    check("cashier_with_margin_grant_still_refused", lambda: as_user(U["cashier"], lambda: refused(lambda: sc(with_cost="1"), "NOT_ALLOWED")))
    drop_rule(OWNER, rb2)
    rules.remove(rb2)
    check("d099_owner_gives_margin_back", lambda: as_user(U["acct2"], lambda: (lambda r: (r["with_cost"] and flt(row_of(r, SA, season)["metrics"]["margin"]["num"]) == 500, r["basis"]))(sc())))
    check("d099_other_plain_user_still_refused", lambda: as_user(U["plain2"], lambda: refused(sc, "NOT_ALLOWED")))
    rb = rule(OWNER, U["acct"], "SSC-MARGIN", "Block")
    rules.append(rb)
    check("owner_blocks_margin_for_a_cost_reader", lambda: as_user(U["acct"], lambda: money_free(sc())))
    check("blocked_margin_asked_refused", lambda: as_user(U["acct"], lambda: refused(lambda: sc(with_cost="1"), "NOT_ALLOWED")))
    drop_rule(OWNER, rb)
    rules.remove(rb)
    ra = rule(OWNER, U["acct"], "SSC-MARGIN", "Ask")
    rules.append(ra)
    check("ask_margin_sends_the_request_to_the_owner", lambda: as_user(U["acct"], lambda: refused(lambda: sc(with_cost="1"), "ASK_OWNER")))
    check("ask_margin_default_view_has_no_money", lambda: as_user(U["acct"], lambda: money_free(sc())))
    drop_rule(OWNER, ra)
    rules.remove(ra)
    rv = rule(OWNER, U["acct3"], "SSC-VIEW", "Ask")
    rules.append(rv)
    check("ask_view_sends_the_request_to_the_owner", lambda: as_user(U["acct3"], lambda: refused(sc, "ASK_OWNER")))
    check("nobody_sets_a_rule_but_the_owner", lambda: refused(lambda: rule(U["sysmgr"], U["plain2"], "SSC-VIEW", "Grant"), "OWNER_ONLY"))
    check("nobody_gives_himself_a_rule", lambda: raises(lambda: rule(OWNER, OWNER, "SSC-VIEW", "Grant"), "BAD_PAYLOAD"))
    frappe.db.commit()

    # ---------------------------------------------------------------- the owner's settings
    check("system_manager_cannot_change_settings", lambda: refused(lambda: save_settings(U["sysmgr"], ssc_w_ontime=0)))
    def sysmgr_direct():
        doc = frappe.get_doc("PARIS Settings")
        doc.ssc_w_ontime = 0
        return as_user(U["sysmgr"], lambda: refused(lambda: SS.validate_settings(doc), "OWNER_ONLY"))
    check("system_manager_refused_by_the_ssc_guard_itself", sysmgr_direct)
    check("bad_weight_refused", lambda: raises(lambda: save_settings(OWNER, ssc_w_sell=-5), "BAD_PAYLOAD"))
    check("bad_cap_refused", lambda: raises(lambda: save_settings(OWNER, ssc_return_cap=0), "BAD_PAYLOAD"))
    frappe.db.rollback()
    check("owner_changes_a_weight", lambda: save_settings(OWNER, ssc_w_ontime=0))
    frappe.db.commit()
    check("settings_change_logged_with_reason", lambda: bool(frappe.get_all("PARIS Audit Log", filters={"event": "limit_change", "details": ["like", "%ssc_w_ontime%"],
                                                                                                         "reason": ["like", f"%{TAG}%"]}, limit=1)))
    def weight_used():
        x = row_of(as_user(OWNER, lambda: SS.get_scorecard(season=season)), SA, season)
        return "on_time" not in [u["metric"] for u in x["score"]["used"]] and x["metrics"]["on_time"]["den"] == 3, str(x["score"]["used"])
    check("zero_weight_leaves_on_time_out_of_the_score", weight_used)
    check("owner_restores_the_weight", lambda: save_settings(OWNER, ssc_w_ontime=15))
    frappe.db.commit()

    # ---------------------------------------------------------------- D-036: an owner designated
    had_owner = OW.owner_account()
    try:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        OWN = OW.owner_account()
        check("d036_owner_designated_for_this_block", lambda: bool(OWN))
        check("d036_administrator_refused", lambda: refused(sc, "COMPANY_FIGURES"))
        check("d036_system_manager_refused", lambda: as_user(U["sysmgr"], lambda: refused(sc, "COMPANY_FIGURES")))
        try:
            rg = rule(OWN, U["sysmgr"], "SSC-VIEW", "Grant")
            rules.append(rg)
            check("d036_grant_to_system_manager_still_refused", lambda: as_user(U["sysmgr"], lambda: refused(sc, "COMPANY_FIGURES")))
        except Exception as e:  # noqa: BLE001
            _info(f"a Grant rule for the System Manager could not be made ({_err(e)[:160]})")
        check("d036_owner_positive_control", lambda: as_user(OWN, lambda: (lambda r: (r["with_cost"] and row_of(r, SA, season) is not None, r["basis"]))(sc())))
        from paris_erp import access_control as AC
        from paris_erp import audit_log as ALOG
        from paris_erp import stepup as STU
        am0, need0 = ALOG.auth_method, STU.needed
        def owner_validate(impersonated=False):
            doc = frappe.get_doc("PARIS Settings")
            doc.ssc_w_sell = 30
            doc.limit_change_reason = f"TEST F30 step-up check for run {TAG}"
            def go():
                if impersonated:
                    frappe.session.data = frappe._dict(frappe.session.data or {}, impersonated_by=f"impersonator.{TAG}@example.com")
                return SS.validate_settings(doc)
            return as_user(OWN, go)
        try:
            if AC.mode() == "enforce":
                ALOG.auth_method, STU.needed = (lambda: "cookie"), (lambda: True)
                check("settings_owner_without_stepup_refused", lambda: refused(owner_validate, "STEP_UP_REQUIRED"))
                STU.needed = lambda: False
                check("settings_impersonated_owner_refused", lambda: refused(lambda: owner_validate(True), "OWNER_ONLY"))
            else:
                _out("settings_stepup_needs_enforce_mode", False, f"mode {AC.mode()}")
        finally:
            ALOG.auth_method, STU.needed = am0, need0
            frappe.db.rollback()
        check("settings_owner_himself_positive_control", lambda: save_settings(OWN, ssc_w_sell=30))
        frappe.db.commit()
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
exec(compile(SRC, "paris_f30_runtime", "exec"), {"__name__": "__paris_f30__"})

print("INFO paris_f30 end of script", flush=True)
