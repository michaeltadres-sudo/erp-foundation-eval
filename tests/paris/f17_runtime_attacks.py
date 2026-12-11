"""F17 (D-083) pre-month-close checklist on a real site: piped into `bench --site frontend console` by paris-features.yml (fake data only, TEST users with
random passwords; only CHECK / INFO lines are printed; an unexpected error prints a FAIL line, never a traceback).
Checks: scope (a cashier and an ordinary user see nothing; a branch manager sees his branches' lines only, never another branch's; an accountant sees the
chain); D-036 (Administrator / a non-accountant System Manager refused once an owner is designated); feature detection (a missing feature is shown as
not available, no crash; a simulated feature is counted; a failing source counts as open, fail closed); the cash difference explanation (own branch
only, once, not in a closed month); closing (owner only: a Grant rule cannot hand it over, Ask asks the owner; step-up and the owner's own session in
enforce mode; a written waiver per open blocking line; logged; idempotent); the proof: after closing, a Sales Invoice, Payment Entry, Journal Entry and
Stock Entry dated in the closed month are refused (an accountant, Administrator and the owner alike: no exempted role), and a draft made before cannot be
submitted; positive controls dated today; the lock cannot be edited, disabled, renamed or deleted outside the page (Administrator included); reopening
(owner, reason, logged) lets posting in the month go through again; the owner-only setting.
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import json
import secrets

import frappe
from frappe.utils import add_days, flt, getdate

SYS = "paris_f17"
COMPANY = "TEST PARIS GROUP"
AP = "Accounting Period"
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
        return (code is None or code in str(e) or code == type(e).__name__), _err(e)
    return False, "not refused"


def closed_refused(fn):
    """ERPNext's own refusal of a closed Accounting Period (ClosedAccountingPeriod), nothing else."""
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        return type(e).__name__ == "ClosedAccountingPeriod", _err(e)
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
    email = f"f17.{key}.{TAG}@example.com"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"F17 {key}", "send_welcome_email": 0,
                        "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST F17 {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                        "account_for_change_amount": CASH, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST F17 month close profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def owner_rule(owner_user, user, action, decision):
    def mk():
        r = frappe.get_doc({"doctype": "PARIS Permission Rule", "user": user, "action": action, "decision": decision,
                            "reason": f"TEST F17 rule for run {TAG} ({action} {decision})"})
        r.insert()
        return r.name
    return as_user(owner_user, mk)


def ensure_fy(d):
    from erpnext.accounts.utils import get_fiscal_year
    try:
        get_fiscal_year(d, company=COMPANY)
        return
    except Exception:  # noqa: BLE001
        pass
    y = getdate(d).year
    fy = frappe.get_doc({"doctype": "Fiscal Year", "year": f"TEST F17 {y} {TAG}", "year_start_date": f"{y}-01-01", "year_end_date": f"{y}-12-31",
                         "companies": [{"company": COMPANY}]})
    fy.insert(ignore_permissions=True)
    _info(f"fiscal year {fy.name} made for {d}")


# ---------------------------------------------------------------- the four documents of the proof (drafts: the lock refuses them at their first save)
def si(d):
    from paris_erp import pos_guard
    x = frappe.get_doc({"doctype": "Sales Invoice", "company": COMPANY, "customer": CUST, "set_posting_time": 1, "posting_date": d, "due_date": d,
                        "selling_price_list": "TEST RETAIL", "is_pos": 0, "update_stock": 0,
                        "items": [{"item_code": ITEM, "qty": 1, "rate": RATE, "price_list_rate": RATE}]})
    with pos_guard.cashier_api():
        x.insert(ignore_permissions=True)
    return x


def pe(d):
    x = frappe.get_doc({"doctype": "Payment Entry", "payment_type": "Receive", "company": COMPANY, "posting_date": d, "mode_of_payment": "Cash",
                        "party_type": "Customer", "party": CUST, "paid_from": DEBTORS, "paid_to": CASH, "paid_amount": 11, "received_amount": 11,
                        "source_exchange_rate": 1, "target_exchange_rate": 1, "reference_no": f"F17-{TAG}", "reference_date": d})
    x.insert(ignore_permissions=True)
    return x


def je(d):
    x = frappe.get_doc({"doctype": "Journal Entry", "company": COMPANY, "posting_date": d, "voucher_type": "Journal Entry",
                        "user_remark": f"TEST F17 {TAG}",
                        "accounts": [{"account": CASH, "debit_in_account_currency": 13, "cost_center": CC},
                                     {"account": OTHER, "credit_in_account_currency": 13, "cost_center": CC}]})
    x.insert(ignore_permissions=True)
    return x


def se(d):
    x = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Receipt", "company": COMPANY, "posting_date": d, "set_posting_time": 1,
                        "items": [{"item_code": ITEM, "qty": 1, "t_warehouse": WA, "basic_rate": RATE or 10, "cost_center": CC}]})
    x.insert(ignore_permissions=True)
    return x


def made_then_dropped(fn, d, user):
    """Positive control: the document is accepted; it is removed again (a draft)."""
    x = as_user(user, lambda: fn(d))
    ok = bool(x.name) and x.docstatus == 0 and bool(frappe.db.exists(x.doctype, x.name))
    frappe.db.rollback()
    return ok, f"{x.doctype} {x.name} {d}"


def line(res, company, lid):
    for c in res["companies"]:
        if c["company"] == company:
            for x in c["lines"]:
                if x["id"] == lid:
                    return x
    return None


def comp(res, company):
    return next((c for c in res["companies"] if c["company"] == company), None)


def logs(event, name):
    return frappe.db.count("PARIS Audit Log", {"event": event, "reference_doctype": AP, "reference_name": name})


def run():
    global TODAY, CUST, ITEM, RATE, CASH, DEBTORS, OTHER, CC, WA
    from paris_erp import access_control as AC
    from paris_erp import audit_log
    from paris_erp import clock
    from paris_erp import month_close as MC
    from paris_erp import month_close_logic as M
    from paris_erp import owner as OW
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    TODAY = clock.today()
    frappe.set_user("Administrator")
    # ---------------------------------------------------------------- setup
    whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0, "name": ["like", "TEST-WH-BR%"]}, pluck="name", order_by="name asc")
    if len(whs) < 2:
        whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0}, pluck="name", order_by="name asc")
    WA, wb = whs[-2], whs[-1]
    company = frappe.get_doc("Company", COMPANY)
    CASH = get_bank_cash_account("Cash", COMPANY).get("account")
    DEBTORS, OTHER, CC = company.default_receivable_account, company.write_off_account, company.cost_center
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    CUST = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST F17 C {TAG}", "customer_type": "Individual", "customer_group": base.customer_group,
                           "territory": base.territory}).insert(ignore_permissions=True).name
    items = frappe.get_all("Item Price", filters={"price_list": "TEST RETAIL", "price_list_rate": [">", 0]}, pluck="item_code", order_by="item_code asc", limit=20)
    ITEM = [i for i in items if frappe.db.get_value("Item", i, "has_variants") == 0 and not frappe.db.get_value("Item", i, "disabled")][0]
    RATE = flt(frappe.db.get_value("Item Price", {"price_list": "TEST RETAIL", "item_code": ITEM}, "price_list_rate"))
    U = {"acc": make_user("acc", ["Accounts Manager"]), "accu": make_user("accu", ["Accounts User"]), "mgr_a": make_user("mgra", ["PARIS Branch Manager"]),
         "mgr_b": make_user("mgrb", ["PARIS Branch Manager"]), "cashier": make_user("cash", ["PARIS Cashier"]), "plain": make_user("plain", []),
         "sysmgr": make_user("sys", ["System Manager"]), "owner_t": make_user("ownr", ["System Manager"]),
         # the proof's poster: an accountant who may also sell, buy and move stock (an Accounts Manager alone may not read Item here)
         "poster": make_user("post", ["Accounts Manager", "Sales User", "Purchase User", "Stock User"])}
    PA = make_profile("A", WA, [U["cashier"], U["mgr_a"]], CUST)
    make_profile("B", wb, [U["mgr_b"]], CUST)
    frappe.db.commit()
    prev = add_days(TODAY.replace(day=1), -1)
    PM, PS = f"{prev:%Y-%m}", prev.replace(day=1)
    ensure_fy(PS)
    ensure_fy(TODAY)
    OWNER = OW.owner_account() or "Administrator"
    had_blk = frappe.db.get_single_value("PARIS Settings", "month_close_blocking")
    _info(f"branches A={WA} B={wb} month={PM} owner={'designated' if OW.owner_account() else 'Administrator'}")

    # ---------------------------------------------------------------- a shift with a cash difference in branch A (the real close_shift)
    closing = None
    try:
        from paris_erp.api import pos as POS
        op = frappe.get_doc({"doctype": "POS Opening Entry", "period_start_date": frappe.utils.now(), "posting_date": TODAY, "company": COMPANY,
                             "pos_profile": PA, "user": U["cashier"], "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 500}]})
        op.insert(ignore_permissions=True)
        op.submit()
        r = as_user(U["cashier"], lambda: POS.close_shift(PA, counted=json.dumps({"Cash": 493})))
        closing = r["closing"]
        frappe.db.commit()
        _info(f"closing {closing} differences {r.get('differences')}")
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _out("setup_closing_with_difference", False, _err(e))

    # ---------------------------------------------------------------- scope of the checklist (this month, not ended: viewing is allowed)
    MONTH = f"{TODAY:%Y-%m}"
    check("cashier_refused", lambda: as_user(U["cashier"], lambda: refused(lambda: MC.checklist(MONTH), "NOT_ALLOWED")))
    check("ordinary_user_refused", lambda: as_user(U["plain"], lambda: refused(lambda: MC.checklist(MONTH), "NOT_ALLOWED")))
    ra = as_user(U["mgr_a"], lambda: MC.checklist(MONTH))
    rb = as_user(U["mgr_b"], lambda: MC.checklist(MONTH))
    racc = as_user(U["acc"], lambda: MC.checklist(MONTH))

    def branches_seen(res):
        return {b["branch"] for c in res["companies"] for x in c["lines"] for b in x["by_branch"]}

    check("manager_a_scope_is_branches", lambda: (ra["scope"] == "branches" and branches_seen(ra) <= {WA}, str(branches_seen(ra))))
    check("manager_b_never_sees_branch_a", lambda: (WA not in branches_seen(rb) and not any(closing in v for c in rb["companies"] for x in c["lines"]
                                                                                            for v in (x.get("closings") or {}).values()), str(branches_seen(rb))))
    check("manager_a_sees_his_cash_difference_positive", lambda: (bool(closing) and closing in (line(ra, COMPANY, "cash_diff") or {}).get("closings", {}).get(WA, []),
                                                                  str((line(ra, COMPANY, "cash_diff") or {}).get("by_branch"))))
    check("accountant_sees_the_chain", lambda: (racc["scope"] == "chain" and closing in (line(racc, COMPANY, "cash_diff") or {}).get("closings", {}).get(WA, []),
                                                str((line(racc, COMPANY, "cash_diff") or {}).get("by_branch"))))
    check("manager_a_cannot_pick_another_company", lambda: as_user(U["mgr_a"], lambda: refused(lambda: MC.checklist(MONTH, company=f"NOT {COMPANY}"), "NOT_YOUR_BRANCH")))
    def counts_only():
        keys = {k for c in racc["companies"] for x in c["lines"] for k in x} | {k for c in racc["companies"] for x in c["lines"] for b in x["by_branch"] for k in b}
        want = {"id", "ar", "en", "source", "available", "blocking", "error", "total", "by_branch", "links", "closings", "branch", "count"}
        return keys <= want, ",".join(sorted(keys - want)) or "counts only"
    check("no_amount_in_the_answer", counts_only)

    # ---------------------------------------------------------------- feature detection: missing features are skipped cleanly
    def missing_ok():
        bad = []
        for k in M.LINE_IDS:
            src = M.LINES[k]["source"]
            if not src:
                continue
            kind = M.SOURCES[src]
            present = bool(frappe.db.exists("DocType", kind[1])) and (kind[0] != "field" or frappe.get_meta(kind[1]).has_field(kind[2]))
            x = line(racc, COMPANY, k)
            if x["available"] != present or (not present and (x["total"] or x["error"])):
                bad.append(f"{k}:{x['available']}/{present}")
        return not bad, ",".join(bad) or "every missing feature skipped"
    check("missing_features_skipped", missing_ok)
    absent = [k for k in M.LINE_IDS if M.LINES[k]["source"] and not line(racc, COMPANY, k)["available"]]
    _info(f"lines skipped here (feature not installed): {absent}")
    probe0, counters0 = MC.probe, dict(MC.COUNTERS)
    try:
        MC.probe = lambda src: True if src in ("F9", "F10") else probe0(src)
        MC.COUNTERS["cheques_due"] = lambda companies, start, end: [{"line": "cheques_due", "company": COMPANY, "branch": WA, "count": 3, "names": []},
                                                                    {"line": "cheques_bounced", "company": COMPANY, "branch": wb, "count": 2, "names": []}]

        def boom(companies, start, end):
            raise RuntimeError("TEST F17 a source that fails")
        MC.COUNTERS["bank_unreconciled"] = boom
        sim = as_user(U["acc"], lambda: MC.checklist(MONTH))
        sima = as_user(U["mgr_a"], lambda: MC.checklist(MONTH))
        check("simulated_feature_counted", lambda: (line(sim, COMPANY, "cheques_due")["total"] == 3 and line(sim, COMPANY, "cheques_bounced")["total"] == 2,
                                                    str(line(sim, COMPANY, "cheques_due")["by_branch"])))
        check("simulated_feature_scoped_for_manager", lambda: (line(sima, COMPANY, "cheques_due")["total"] == 3 and line(sima, COMPANY, "cheques_bounced")["total"] == 0,
                                                               str(line(sima, COMPANY, "cheques_bounced")["by_branch"])))
        check("failing_source_is_open_fail_closed", lambda: (bool(line(sim, COMPANY, "bank_unreconciled")["error"])
                                                             and "bank_unreconciled" in comp(sim, COMPANY)["open_blocking"]
                                                             and comp(sim, COMPANY)["open_blocking"]["bank_unreconciled"] is None,
                                                             str(comp(sim, COMPANY)["open_blocking"])))
    finally:
        MC.probe = probe0
        MC.COUNTERS.clear()
        MC.COUNTERS.update(counters0)

    # ---------------------------------------------------------------- explaining a cash difference
    if closing:
        check("explain_other_branch_refused", lambda: as_user(U["mgr_b"], lambda: refused(lambda: MC.explain_cash_difference(closing, "TEST F17 not my branch at all"),
                                                                                           "NOT_YOUR_BRANCH")))
        check("explain_cashier_refused", lambda: as_user(U["cashier"], lambda: refused(lambda: MC.explain_cash_difference(closing, "TEST F17 the cashier explains"),
                                                                                         "NOT_ALLOWED")))
        check("explain_short_refused", lambda: as_user(U["mgr_a"], lambda: raises(lambda: MC.explain_cash_difference(closing, "short"), "REASON_REQUIRED")))
        frappe.db.rollback()
        lock = None
        try:
            lock = frappe.get_doc({"doctype": AP, "period_name": f"TEST F17 LOCK {TAG}", "company": COMPANY, "start_date": TODAY, "end_date": TODAY,
                                   "closed_documents": [{"document_type": "Dunning", "closed": 1}]}).insert(ignore_permissions=True)
            check("explain_in_closed_month_refused", lambda: as_user(U["mgr_a"], lambda: refused(
                lambda: MC.explain_cash_difference(closing, f"TEST F17 counted short by seven {TAG}"), "MONTH_CLOSED")))
        finally:
            if lock:
                frappe.delete_doc(AP, lock.name, force=1, ignore_permissions=True)
                check("foreign_period_deleted_positive_control", lambda: not frappe.db.exists(AP, lock.name))
            frappe.db.commit()
        check("explain_own_branch_positive", lambda: as_user(U["mgr_a"], lambda: MC.explain_cash_difference(closing, f"TEST F17 counted short by seven {TAG}")["explained"]))
        frappe.db.commit()
        check("explanation_logged", lambda: frappe.db.count("PARIS Audit Log", {"event": "cash_difference_explained", "reference_name": closing}) == 1)
        check("explain_twice_refused", lambda: as_user(U["mgr_a"], lambda: raises(lambda: MC.explain_cash_difference(closing, f"TEST F17 another story {TAG}"),
                                                                                   "ALREADY_EXPLAINED")))
        frappe.db.rollback()
        check("explained_difference_leaves_the_list", lambda: closing not in (line(as_user(U["acc"], lambda: MC.checklist(MONTH)), COMPANY, "cash_diff")
                                                                               .get("closings", {}).get(WA, [])))

    # ---------------------------------------------------------------- the owner-only setting
    def save_setting(user, value, reason=True):
        def go():
            s = frappe.get_single("PARIS Settings")
            s.month_close_blocking = value
            if reason:
                s.limit_change_reason = f"TEST F17 run {TAG} sets the month close lines {secrets.token_hex(2)}"
            s.save()
            return frappe.db.get_single_value("PARIS Settings", "month_close_blocking")
        return as_user(user, go)
    check("setting_non_owner_refused", lambda: refused(lambda: save_setting(U["sysmgr"], "none"), "OWNER_ONLY"))
    frappe.db.rollback()
    check("setting_unknown_line_refused", lambda: raises(lambda: save_setting(OWNER, "drafts, bogus"), "BAD_PAYLOAD"))
    frappe.db.rollback()
    check("setting_owner_positive", lambda: (save_setting(OWNER, "drafts, open_shifts") == "drafts, open_shifts", "saved"))
    check("setting_read_back", lambda: (MC.blocking() == frozenset({"drafts", "open_shifts"}), str(sorted(MC.blocking()))))
    save_setting(OWNER, had_blk or "")
    frappe.db.commit()
    check("setting_restored", lambda: (MC.blocking() == M.parse_blocking(had_blk), str(sorted(MC.blocking()))))

    # ---------------------------------------------------------------- closing the previous month: who may
    J0 = je(PS).name                    # a draft made before the close: it can no longer be submitted after it
    frappe.db.commit()
    for k in ("acc", "accu", "mgr_a", "cashier", "sysmgr"):
        check(f"close_refused_{k}", lambda k=k: as_user(U[k], lambda: refused(lambda: MC.close_month(PM, COMPANY, "{}"), "NOT_ALLOWED")))
    owner_rule(OWNER, U["acc"], "MCL-CLOSE", "Grant")
    owner_rule(OWNER, U["accu"], "MCL-CLOSE", "Ask")
    frappe.db.commit()
    check("close_grant_rule_cannot_hand_it_over", lambda: as_user(U["acc"], lambda: refused(lambda: MC.close_month(PM, COMPANY, "{}"), "OWNER_STEPUP")))
    check("close_ask_rule_asks_the_owner", lambda: as_user(U["accu"], lambda: refused(lambda: MC.close_month(PM, COMPANY, "{}"), "ASK_OWNER")))
    frappe.db.rollback()
    check("nothing_closed_yet", lambda: not MC.is_locked(COMPANY, PS))
    # ---------------------------------------------------------------- waivers
    pre = as_user(OWNER, lambda: MC.checklist(PM, COMPANY))
    open_blk = comp(pre, COMPANY)["open_blocking"]
    _info(f"open blocking lines in {PM}: {open_blk}")
    check("draft_counted_as_blocking", lambda: ("drafts" in open_blk, str(open_blk)))
    check("close_without_waiver_refused", lambda: as_user(OWNER, lambda: raises(lambda: MC.close_month(PM, COMPANY, "{}"), "WAIVER_REQUIRED")))
    short = json.dumps({k: "short" for k in open_blk})
    check("close_short_waiver_refused", lambda: as_user(OWNER, lambda: raises(lambda: MC.close_month(PM, COMPANY, short), "WAIVER_REQUIRED")))
    check("close_unknown_waiver_refused", lambda: as_user(OWNER, lambda: raises(lambda: MC.close_month(PM, COMPANY, json.dumps(dict(
        {k: f"TEST F17 waiver for {k} in run {TAG}" for k in open_blk}, bogus="TEST F17 a line that does not exist")), "WAIVER_REQUIRED"))))
    frappe.db.rollback()
    check("still_not_closed", lambda: not MC.is_locked(COMPANY, PS))
    waivers = json.dumps({k: f"TEST F17 waiver for {k} in run {TAG}" for k in open_blk})
    res = as_user(OWNER, lambda: MC.close_month(PM, COMPANY, waivers))
    frappe.db.commit()
    PER = res.get("period")
    check("owner_closes_the_month", lambda: (res["status"] == "closed" and MC.is_locked(COMPANY, PS), str(res)))
    apd = frappe.get_doc(AP, PER)
    check("lock_is_an_accounting_period_without_exempted_role", lambda: (not apd.exempted_role and not apd.disabled and getdate(apd.start_date) == PS
                                                                          and getdate(apd.end_date) == prev, f"{apd.name} {apd.start_date}..{apd.end_date}"))
    closed_dts = {r.document_type for r in apd.closed_documents if r.closed}
    check("lock_closes_the_required_doctypes", lambda: (set(M.REQUIRED_CLOSED) <= closed_dts, ",".join(sorted(closed_dts))))
    check("close_logged", lambda: logs("month_closed", PER) == 1)
    check("waivers_logged", lambda: logs("month_close_waiver", PER) == len(open_blk))
    n_ap, n_log = frappe.db.count(AP, {"company": COMPANY}), logs("month_closed", PER)
    again = as_user(OWNER, lambda: MC.close_month(PM, COMPANY, "{}"))
    check("close_again_does_nothing", lambda: (again["status"] == "already_closed" and frappe.db.count(AP, {"company": COMPANY}) == n_ap
                                               and logs("month_closed", PER) == n_log, str(again)))
    check("checklist_shows_closed", lambda: comp(as_user(U["acc"], lambda: MC.checklist(PM, COMPANY)), COMPANY)["closed"])

    # ---------------------------------------------------------------- the proof: nothing posts in the closed month
    for fn in (si, pe, je, se):
        nm = fn.__name__
        check(f"closed_month_{nm}_refused_accountant", lambda fn=fn: closed_refused(lambda: as_user(U["poster"], lambda: fn(PS))))
        check(f"closed_month_{nm}_refused_last_day", lambda fn=fn: closed_refused(lambda: as_user(U["poster"], lambda: fn(prev))))
        check(f"today_{nm}_accepted_positive", lambda fn=fn: made_then_dropped(fn, TODAY, U["poster"]))
    check("closed_month_refused_administrator", lambda: closed_refused(lambda: je(PS)))
    check("closed_month_refused_owner", lambda: closed_refused(lambda: as_user(OWNER, lambda: pe(PS))))
    check("draft_from_before_cannot_be_submitted", lambda: closed_refused(lambda: frappe.get_doc("Journal Entry", J0).submit()))
    check("draft_still_a_draft", lambda: frappe.db.get_value("Journal Entry", J0, "docstatus") == 0)
    frappe.db.commit()

    # ---------------------------------------------------------------- the lock is changed only by the page
    def edit(field, value):
        d = frappe.get_doc(AP, PER)
        d.set(field, value)
        d.save(ignore_permissions=True)
    check("lock_disable_refused_accountant", lambda: as_user(U["acc"], lambda: refused(lambda: edit("disabled", 1), "MONTH_LOCK")))
    check("lock_disable_refused_administrator", lambda: refused(lambda: edit("disabled", 1), "MONTH_LOCK"))
    check("lock_exempted_role_refused", lambda: refused(lambda: edit("exempted_role", "Accounts Manager"), "MONTH_LOCK"))
    check("lock_dates_refused", lambda: refused(lambda: edit("end_date", add_days(PS, 3)), "MONTH_LOCK"))
    check("lock_delete_refused", lambda: refused(lambda: frappe.delete_doc(AP, PER, ignore_permissions=True), "MONTH_LOCK"))
    check("lock_rename_refused", lambda: (raises(lambda: frappe.rename_doc(AP, PER, f"TEST F17 RENAMED {TAG}", force=True))[0] and bool(frappe.db.exists(AP, PER)),
                                          raises(lambda: frappe.rename_doc(AP, PER, f"TEST F17 RENAMED {TAG}", force=True))[1]))
    check("lock_by_hand_refused", lambda: refused(lambda: frappe.get_doc({"doctype": AP, "period_name": f"{M.PREFIX}X 2001-01", "company": COMPANY,
                                                                          "start_date": "2001-01-01", "end_date": "2001-01-31",
                                                                          "closed_documents": [{"document_type": "Journal Entry", "closed": 1}]}).insert(ignore_permissions=True),
                                                  "MONTH_LOCK"))
    frappe.db.rollback()
    check("lock_unchanged", lambda: (frappe.db.get_value(AP, PER, ["disabled", "exempted_role"]) in ((0, None), (0, "")), str(frappe.db.get_value(AP, PER, ["disabled", "exempted_role"]))))

    # ---------------------------------------------------------------- reopening
    check("reopen_refused_accountant", lambda: as_user(U["acc"], lambda: refused(lambda: MC.reopen_month(PM, COMPANY, f"TEST F17 reopen {TAG}"), "NOT_ALLOWED")))
    check("reopen_refused_manager", lambda: as_user(U["mgr_a"], lambda: refused(lambda: MC.reopen_month(PM, COMPANY, f"TEST F17 reopen {TAG}"), "NOT_ALLOWED")))
    check("reopen_short_reason_refused", lambda: as_user(OWNER, lambda: raises(lambda: MC.reopen_month(PM, COMPANY, "short"), "REASON_REQUIRED")))
    frappe.db.rollback()
    ro = as_user(OWNER, lambda: MC.reopen_month(PM, COMPANY, f"TEST F17 run {TAG} reopens the month for the proof"))
    frappe.db.commit()
    check("owner_reopens", lambda: (ro["status"] == "reopened" and not MC.is_locked(COMPANY, PS) and frappe.db.get_value(AP, PER, "disabled") == 1, str(ro)))
    check("reopen_logged", lambda: logs("month_reopened", PER) == 1)
    check("reopened_month_accepts_posting", lambda: made_then_dropped(je, PS, U["poster"]))
    check("reopen_again_does_nothing", lambda: as_user(OWNER, lambda: MC.reopen_month(PM, COMPANY, f"TEST F17 run {TAG} reopens again")["status"] == "not_closed"))
    # closing again re-enables the same lock (never a second period)
    res2 = as_user(OWNER, lambda: MC.close_month(PM, COMPANY, waivers))
    frappe.db.commit()
    check("reclose_enables_the_same_lock", lambda: (res2["status"] == "closed" and res2["period"] == PER and frappe.db.count(AP, {"company": COMPANY}) == n_ap
                                                    and MC.is_locked(COMPANY, PS), str(res2)))
    as_user(OWNER, lambda: MC.reopen_month(PM, COMPANY, f"TEST F17 run {TAG} reopens after the re-close"))
    frappe.db.commit()

    # ---------------------------------------------------------------- an owner designated: D-036, his own session, his step-up
    had_owner = OW.owner_account()
    st0, am0 = AC._stepup_needed, audit_log.auth_method
    try:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        OWN = OW.owner_account()
        check("d036_owner_designated_for_this_block", lambda: bool(OWN))
        check("d036_system_manager_refused", lambda: as_user(U["sysmgr"], lambda: refused(lambda: MC.checklist(PM), "COMPANY_FIGURES")))
        check("d036_administrator_refused", lambda: refused(lambda: MC.checklist(PM), "COMPANY_FIGURES"))
        check("d036_accountant_positive", lambda: as_user(U["acc"], lambda: bool(MC.checklist(PM)["companies"])))
        check("d036_owner_positive", lambda: as_user(OWN, lambda: bool(MC.checklist(PM)["companies"])))
        check("administrator_cannot_close_once_owner_designated", lambda: refused(lambda: MC.close_month(PM, COMPANY, waivers), "NOT_ALLOWED"))
        AC._stepup_needed = lambda: True
        check("owner_close_needs_stepup", lambda: as_user(OWN, lambda: refused(lambda: MC.close_month(PM, COMPANY, waivers), "STEP_UP_REQUIRED")))
        check("owner_reopen_needs_stepup", lambda: as_user(OWN, lambda: refused(lambda: MC.reopen_month(PM, COMPANY, f"TEST F17 {TAG} reopen"), "STEP_UP_REQUIRED")))
        check("owner_setting_needs_stepup", lambda: refused(lambda: save_setting(OWN, "none"), "STEP_UP_REQUIRED"))
        frappe.db.rollback()
        AC._stepup_needed = lambda: False
        audit_log.auth_method = lambda: "token"
        check("owner_close_with_api_key_refused", lambda: as_user(OWN, lambda: refused(lambda: MC.close_month(PM, COMPANY, waivers), "OWNER_ONLY")))
        frappe.db.rollback()
        audit_log.auth_method = am0
        check("still_open_after_refusals", lambda: not MC.is_locked(COMPANY, PS))
        r3 = as_user(OWN, lambda: MC.close_month(PM, COMPANY, waivers))
        frappe.db.commit()                  # the refused posting below rolls back its own transaction
        check("owner_with_stepup_closes_positive", lambda: (r3["status"] == "closed" and MC.is_locked(COMPANY, PS), str(r3)))
        check("closed_month_refused_designated_owner", lambda: closed_refused(lambda: as_user(OWN, lambda: je(PS))))
        r4 = as_user(OWN, lambda: MC.reopen_month(PM, COMPANY, f"TEST F17 run {TAG} the owner reopens"))
        check("owner_with_stepup_reopens_positive", lambda: (r4["status"] == "reopened" and not MC.is_locked(COMPANY, PS), str(r4)))
        frappe.db.commit()
    finally:
        AC._stepup_needed, audit_log.auth_method = st0, am0
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", None, update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()
    # ---------------------------------------------------------------- clean up: the month is left open; the draft is removed
    if MC.is_locked(COMPANY, PS) and frappe.db.get_value(AP, PER, "disabled") == 0:
        frappe.db.set_value(AP, PER, "disabled", 1, update_modified=False)
    try:
        if frappe.db.exists("Journal Entry", J0):
            frappe.delete_doc("Journal Entry", J0, force=1, ignore_permissions=True)
        frappe.db.commit()
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _info(f"draft {J0} left in place: {_err(e)}")
    check("month_left_open", lambda: not MC.is_locked(COMPANY, PS))


TODAY = CUST = ITEM = CASH = DEBTORS = OTHER = CC = WA = None
RATE = 0.0
try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_f17_runtime", "exec"), {"__name__": "__paris_f17__"})

print("INFO paris_f17 end of script", flush=True)
