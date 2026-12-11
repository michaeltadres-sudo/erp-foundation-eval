"""F7 (D-082) overdue receivables on a real site: piped into `bench --site frontend console` by paris-features.yml (fake data only, TEST users with
random passwords; only CHECK / INFO lines are printed; an unexpected error prints a FAIL line, never a traceback).
Data: two POS Profiles on two TEST branches, five TEST customers with 5 credit days, backdated credit invoices (one per aging bucket),
a partial payment, a credit note, a wholesale invoice with no POS Profile.
Checks: due date fixed on submit; the overdue list and its amounts (payments and credit notes counted); the alert job (rows, notifications,
ONE owner WhatsApp queued Pending, idempotent per day); scope attacks (cashier refused everywhere, branch manager sees only his branch and
never the wholesale rows, the chain-wide report refused to branch staff); D-036 (non-owner System Manager refused the chain-wide total when an
owner is designated); read-only alerts (no write, no delete, not even by Administrator); credit-days changes (non-manager refused, reason
required, range checked, logged); the optional block of new credit sales (refused when on, offline sync posted and logged, off by default).
Script shape: bench console is an EMBEDDED IPython shell; in IPython 8 a function defined there cannot see the
shell's own top-level names, so the whole script is one raw string run by exec() in a fresh namespace (blank lines are then safe)."""
SRC = r'''
import json
import secrets

import frappe
import frappe.client  # noqa: F401  (frappe.client.get / set_value / delete check the caller's permissions)
from frappe.utils import add_days, cint, flt, getdate

SYS = "paris_f7"
ALERT = "PARIS Overdue Alert"
SI = "Sales Invoice"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)
DAYS = 5


def _out(name, ok, detail=""):
    print(f"CHECK {SYS} {name}={'PASS' if ok else 'FAIL'} {detail}".rstrip(), flush=True)


def _info(msg):
    print(f"INFO {SYS} {msg}", flush=True)


def _err(e):
    return f"{type(e).__name__}: {str(e)[:220]}".replace("\n", " ")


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
    email = f"f7.{key}.{TAG}@example.com"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"F7 {key}", "send_welcome_email": 0,
                        "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST F7 {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST F7 overdue profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def make_customer(key, base):
    c = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST F7 {key} {TAG}", "customer_type": "Individual",
                        "customer_group": base.customer_group, "territory": base.territory, "paris_credit_days": DAYS,
                        "paris_credit_limit_reason": f"TEST F7 customer {key} gets five credit days for run {TAG}"})
    c.insert(ignore_permissions=True)
    return c.name


def make_invoice(customer, days_ago, item, profile=None, submit=True, offline=False):
    from paris_erp import pos_guard
    posting = add_days(TODAY, -days_ago)
    d = frappe.get_doc({"doctype": SI, "company": COMPANY, "customer": customer, "set_posting_time": 1, "posting_date": posting, "due_date": posting,
                        "selling_price_list": "TEST RETAIL", "pos_profile": profile, "is_pos": 0, "update_stock": 0,
                        "items": [{"item_code": item, "qty": 1, "rate": RATE, "price_list_rate": RATE}]})
    with pos_guard.cashier_api():
        d.insert(ignore_permissions=True)
        if offline:
            d.flags.paris_offline_sync = True
        if submit:
            d.submit()
    return d


def outstanding(name):
    return flt(frappe.db.get_value(SI, name, "outstanding_amount"))


def set_block(on, threshold=0):
    """The owner's setting, changed the proper way (a fresh reason, logged); a refusal is reported and the raw value set for the test only."""
    s = frappe.get_single("PARIS Settings")
    s.overdue_block_credit_sales = 1 if on else 0
    s.overdue_block_threshold = threshold
    s.limit_change_reason = f"TEST F7 run {TAG} switches the overdue block {'on' if on else 'off'} at {secrets.token_hex(2)}"
    try:
        s.save(ignore_permissions=True)
        return True
    except Exception as e:  # noqa: BLE001
        _info(f"settings save refused ({_err(e)}); raw value set for the test only")
        frappe.db.set_single_value("PARIS Settings", "overdue_block_credit_sales", 1 if on else 0)
        frappe.db.set_single_value("PARIS Settings", "overdue_block_threshold", threshold)
        return False


def my_alerts(customers):
    return frappe.get_all(ALERT, filters={"customer": ["in", customers]}, fields=["name", "customer", "branch", "overdue_amount", "run_date"])


def run():
    global TODAY, RATE
    from paris_erp import clock
    from paris_erp import overdue
    from paris_erp import owner as OW
    TODAY = clock.today()
    frappe.set_user("Administrator")
    # ---------------------------------------------------------------- setup
    whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0, "name": ["like", "TEST-WH-BR%"]}, pluck="name", order_by="name asc")
    if len(whs) < 3:
        whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0}, pluck="name", order_by="name asc")
    wa, wb = whs[-2], whs[-1]
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    items = frappe.get_all("Item Price", filters={"price_list": "TEST RETAIL", "price_list_rate": [">", 0]}, pluck="item_code", order_by="item_code asc", limit=20)
    item = [i for i in items if frappe.db.get_value("Item", i, "has_variants") == 0 and not frappe.db.get_value("Item", i, "disabled")][0]
    # the dataset's Item Prices are valid from the day they were loaded (today in CI), so a backdated invoice would get rate 0: give the rate
    RATE = flt(frappe.db.get_value("Item Price", {"price_list": "TEST RETAIL", "item_code": item}, "price_list_rate"))
    U = {"cashier_a": make_user("cashier", ["PARIS Cashier"]), "manager_a": make_user("mgra", ["PARIS Branch Manager"]),
         "manager_b": make_user("mgrb", ["PARIS Branch Manager"]), "accounts": make_user("acc", ["Accounts Manager"]),
         "sysmgr": make_user("sys", ["System Manager"]), "sales_mgr": make_user("salesmgr", ["Sales Master Manager"]),
         "acc_writer": make_user("accw", ["Accounts Manager", "Sales Master Manager"]),
         "sys_writer": make_user("sysw", ["System Manager", "Sales Master Manager"]), "owner_t": make_user("ownr", ["System Manager"])}
    C = {k: make_customer(k, base) for k in ("A", "B", "V", "W", "Z")}
    PA = make_profile("A", wa, [U["cashier_a"], U["manager_a"]], C["A"])
    PB = make_profile("B", wb, [U["manager_b"]], C["B"])
    _info(f"branches A={wa} B={wb} item={item} today={TODAY}")
    INV = {}
    INV["A10"] = make_invoice(C["A"], 15, item, PA).name
    INV["A45"] = make_invoice(C["A"], 50, item, PA).name
    INV["A80"] = make_invoice(C["A"], 85, item, PA).name
    INV["A105"] = make_invoice(C["A"], 110, item, PA).name
    INV["A_not_due"] = make_invoice(C["A"], 2, item, PA).name
    INV["B35"] = make_invoice(C["B"], 40, item, PB).name
    INV["V25"] = make_invoice(C["V"], 30, item).name
    INV["W25"] = make_invoice(C["W"], 30, item).name
    frappe.db.commit()
    paid = round(outstanding(INV["A105"]) / 2, 2)
    try:
        from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
        pe = get_payment_entry(SI, INV["A105"], party_amount=paid)
        pe.posting_date = TODAY
        pe.paid_amount = pe.received_amount = paid
        pe.references[0].allocated_amount = paid
        pe.reference_no = pe.reference_no or f"TEST-F7-{TAG}"
        pe.reference_date = pe.reference_date or TODAY
        pe.insert(ignore_permissions=True)
        pe.submit()
        _info(f"partial payment {pe.name} {paid}")
    except Exception as e:  # noqa: BLE001
        paid = None
        _out("setup_partial_payment", False, _err(e))
    credit_note = None
    try:
        from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_sales_return
        rn = make_sales_return(INV["W25"])
        rn.set_posting_time = 1
        rn.posting_date = TODAY
        rn.insert(ignore_permissions=True)
        rn.submit()
        credit_note = rn.name
        _info(f"credit note {rn.name}")
    except Exception as e:  # noqa: BLE001
        _out("setup_credit_note", False, _err(e))
    frappe.db.commit()
    # ---------------------------------------------------------------- the due date
    def due_ok():
        bad = []
        for k, n in INV.items():
            pd, due, native = frappe.db.get_value(SI, n, ["posting_date", "paris_due_date", "due_date"])
            if getdate(due) != getdate(add_days(pd, DAYS)) or getdate(native) != getdate(pd):
                bad.append((k, str(pd), str(due), str(native)))
        return not bad, str(bad)
    check("due_date_is_posting_plus_customer_credit_days", due_ok)
    def due_locked():
        before = frappe.db.get_value(SI, INV["A10"], "paris_due_date")
        r = as_user(U["accounts"], lambda: raises(lambda: frappe.client.set_value(SI, INV["A10"], "paris_due_date", str(add_days(TODAY, 300)))))
        return r[0] and frappe.db.get_value(SI, INV["A10"], "paris_due_date") == before, r[1]
    check("due_date_cannot_be_changed_after_submit", due_locked)
    # ---------------------------------------------------------------- the overdue list (chain-wide: Accounts Manager)
    rows = as_user(U["accounts"], lambda: overdue.overdue_list())
    mine = {(r["customer"], r["branch"]): r for r in rows["rows"] if r["customer"] in C.values()}
    ra = mine.get((C["A"], wa))
    def amounts_a():
        exp = {k: outstanding(INV[k]) for k in ("A10", "A45", "A80", "A105")}
        want = {"overdue_amount": round(sum(exp.values()), 2), "b_1_30": exp["A10"], "b_31_60": exp["A45"], "b_61_90": exp["A80"], "b_90_plus": exp["A105"],
                "invoice_count": 4, "max_days_overdue": 105}
        got = {k: ra.get(k) for k in want} if ra else None
        ok = bool(ra) and all(abs(flt(got[k]) - flt(v)) < 0.01 for k, v in want.items())
        ok = ok and INV["A_not_due"] not in ra["invoices"] and ra["invoices"][0] == INV["A105"]
        return ok, f"want={want} got={got}"
    check("list_amounts_buckets_days_per_customer_and_branch", amounts_a)
    check("list_partial_payment_counted_and_last_payment_date",
          lambda: (paid is not None and ra and abs(outstanding(INV["A105"]) - (flt(frappe.db.get_value(SI, INV["A105"], "grand_total")) - paid)) < 0.01
                   and ra["last_payment_date"] == str(TODAY), f"row={ra and ra.get('last_payment_date')} paid={paid}"))
    check("list_credit_note_clears_the_invoice", lambda: (credit_note is not None and not any(c == C["W"] for c, _b in mine), f"credit_note={credit_note}"))
    check("list_wholesale_invoice_has_no_branch", lambda: ((C["V"], None) in mine, str(list(mine))))
    check("list_branch_b_row", lambda: ((C["B"], wb) in mine and mine[(C["B"], wb)]["b_31_60"] > 0, str(mine.get((C["B"], wb)))))
    check("list_not_yet_due_customer_absent", lambda: not any(c == C["Z"] for c, _b in mine))
    # money paid ON ACCOUNT (not yet set against the invoice) also clears the overdue amount (Fable review, 11 Dec)
    CP = make_customer("P", base)
    inv_p = make_invoice(CP, 40, item, PA)
    def on_account():
        recv = frappe.get_cached_value("Company", COMPANY, "default_receivable_account")
        cash = frappe.get_cached_value("Company", COMPANY, "default_cash_account") or frappe.db.get_value(
            "Account", {"company": COMPANY, "account_type": "Cash", "is_group": 0}, "name")
        amt = outstanding(inv_p.name)
        je = frappe.get_doc({"doctype": "Journal Entry", "company": COMPANY, "posting_date": TODAY, "voucher_type": "Journal Entry",
                             "user_remark": f"TEST F7 payment on account {TAG}", "accounts": [
                                 {"account": recv, "party_type": "Customer", "party": CP, "credit_in_account_currency": amt},
                                 {"account": cash, "debit_in_account_currency": amt}]})
        je.insert(ignore_permissions=True)
        je.submit()
        before = flt(frappe.db.get_value(SI, inv_p.name, "outstanding_amount"))
        rows_p = overdue.overdue_rows(customers=[CP])
        half = overdue.overdue_rows(customers=[C["A"]])
        return before > 0 and not rows_p and bool(half), f"invoice still open {before}, rows={rows_p}"
    check("list_payment_on_account_clears_the_overdue", on_account)
    # ---------------------------------------------------------------- the alert job
    res = overdue.run_alerts(TODAY)
    _info(f"run_alerts {json.dumps({k: v for k, v in res.items() if k != 'managers_notified'})} managers={len(res['managers_notified'])}")
    alerts = my_alerts(list(C.values()))
    by = {(a.customer, a.branch): a for a in alerts}
    alert_a_name = by[(C["A"], wa)].name if (C["A"], wa) in by else None
    check("job_one_alert_row_per_overdue_customer_and_branch",
          lambda: (set(by) == {(C["A"], wa), (C["B"], wb), (C["V"], None)} and abs(flt(by[(C["A"], wa)].overdue_amount) - flt(ra["overdue_amount"])) < 0.01, str(set(by))))
    check("job_managers_of_each_branch_notified", lambda: (U["manager_a"] in res["managers_notified"] and U["manager_b"] in res["managers_notified"]
                                                          and U["cashier_a"] not in res["managers_notified"], str(res["managers_notified"])))
    check("job_manager_a_notification_names_only_his_branch", lambda: (all(
        frappe.db.get_value(ALERT, n.document_name, "branch") == wa for n in frappe.get_all(
            "Notification Log", filters={"for_user": U["manager_a"]}, fields=["document_name"]) if n.document_name), "manager A notifications"))
    def wa_ok():
        m = frappe.db.get_value("PARIS WhatsApp Message", res["whatsapp"], ["status", "sales_invoice", "message"], as_dict=True)
        return bool(m) and m.status == "Pending" and not m.sales_invoice and "PARIS" in (m.message or ""), str({k: v for k, v in (m or {}).items() if k != "message"})
    check("job_owner_whatsapp_queued_pending_never_sent", wa_ok)
    check("job_owner_whatsapp_invisible_to_branch_manager", lambda: as_user(U["manager_a"], lambda: (lambda r: (r[0] or r[1] == "not refused" and not frappe.get_list(
        "PARIS WhatsApp Message", filters={"name": res["whatsapp"]}), r[1]))(refused(lambda: frappe.client.get("PARIS WhatsApp Message", res["whatsapp"])))))
    # D-036: with an owner designated, a System Manager who is no accountant reads neither the alert rows nor the owner's summary message
    had_owner = frappe.db.get_single_value("PARIS Settings", "owner_account")
    if had_owner:
        _info(f"owner already designated on this site: {had_owner}")
    try:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)     # for this block only
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        check("d036_owner_designated_for_this_block", lambda: (bool(OW.owner_account()), str(OW.owner_account())))
        check("d036_system_manager_refused_chain_wide_list", lambda: as_user(U["sysmgr"], lambda: refused(lambda: overdue.overdue_list(), "COMPANY_FIGURES")))
        check("d036_system_manager_sees_no_alert_rows", lambda: as_user(U["sysmgr"], lambda: (lambda r: (r[0] or (r[1] == "not refused" and not frappe.get_list(
            ALERT, filters={"customer": ["in", list(C.values())]})), r[1]))(refused(lambda: frappe.get_list(ALERT)))))
        check("d036_system_manager_refused_alert_row", lambda: as_user(U["sysmgr"], lambda: refused(lambda: frappe.client.get(ALERT, alert_a_name))))
        check("d036_system_manager_cannot_read_owner_whatsapp", lambda: as_user(U["sysmgr"], lambda: (lambda r: (r[0] or (r[1] == "not refused" and not frappe.get_list(
            "PARIS WhatsApp Message", filters={"name": res["whatsapp"]})), r[1]))(refused(lambda: frappe.client.get("PARIS WhatsApp Message", res["whatsapp"])))))
        check("d036_owner_still_reads_the_list_positive_control", lambda: as_user(U["owner_t"], lambda: bool(overdue.overdue_list()["rows"])))
    finally:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", None, update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()
    res2 = overdue.run_alerts(TODAY)
    check("job_idempotent_same_day", lambda: (len(my_alerts(list(C.values()))) == len(alerts) and res2["alerts"] == 0 and not res2["whatsapp"], str(res2)))
    frappe.db.commit()
    alert_a, alert_b, alert_v = by.get((C["A"], wa)), by.get((C["B"], wb)), by.get((C["V"], None))
    # ---------------------------------------------------------------- scope: the branch manager
    def mgr_list():
        r = overdue.overdue_list()
        branches = {x["branch"] for x in r["rows"]}
        return branches <= {wa} and any(x["customer"] == C["A"] for x in r["rows"]), f"branches={branches} total={r['total']}"
    check("manager_a_overdue_list_only_his_branch", lambda: as_user(U["manager_a"], mgr_list))
    check("manager_a_overdue_list_filter_other_customer_empty", lambda: as_user(U["manager_a"], lambda: not overdue.overdue_list(customer=C["B"])["rows"]))
    check("manager_a_alert_list_only_his_branch", lambda: as_user(U["manager_a"], lambda: (lambda l: (
        {x.branch for x in l} <= {wa} and any(x.name == alert_a.name for x in l), str({x.branch for x in l})))(
        frappe.get_list(ALERT, fields=["name", "branch"], limit_page_length=0))))
    check("manager_a_reads_own_alert_positive_control", lambda: as_user(U["manager_a"], lambda: frappe.client.get(ALERT, alert_a.name).get("customer") == C["A"]))
    check("manager_a_refused_branch_b_alert", lambda: as_user(U["manager_a"], lambda: refused(lambda: frappe.client.get(ALERT, alert_b.name))))
    check("manager_a_refused_wholesale_alert", lambda: as_user(U["manager_a"], lambda: refused(lambda: frappe.client.get(ALERT, alert_v.name))))
    check("manager_a_count_of_branch_b_alerts_zero", lambda: as_user(U["manager_a"], lambda: frappe.client.get_count(ALERT, filters={"name": alert_b.name}) == 0))
    check("manager_a_refused_chain_wide_report", lambda: as_user(U["manager_a"], lambda: refused(
        lambda: frappe.get_attr("frappe.desk.query_report.run")("PARIS Overdue Receivables", filters=json.dumps({})))))
    check("manager_b_sees_branch_b_not_a", lambda: as_user(U["manager_b"], lambda: (lambda r: (
        {x["branch"] for x in r["rows"]} <= {wb} and any(x["customer"] == C["B"] for x in r["rows"]), str({x["branch"] for x in r["rows"]})))(overdue.overdue_list())))
    # ---------------------------------------------------------------- scope: the cashier (refused everywhere)
    check("cashier_refused_overdue_list", lambda: as_user(U["cashier_a"], lambda: refused(lambda: overdue.overdue_list())))
    check("cashier_refused_alert_of_own_branch", lambda: as_user(U["cashier_a"], lambda: refused(lambda: frappe.client.get(ALERT, alert_a.name))))
    check("cashier_alert_list_refused_or_empty", lambda: as_user(U["cashier_a"], lambda: (lambda r: (r[0] or (r[1] == "not refused" and not frappe.get_list(ALERT)), r[1]))(
        refused(lambda: frappe.get_list(ALERT)))))
    check("cashier_refused_report_run", lambda: as_user(U["cashier_a"], lambda: refused(
        lambda: frappe.get_attr("frappe.desk.query_report.run")("PARIS Overdue Receivables", filters=json.dumps({})))))
    def cashier_execute():
        import paris_erp.paris_erp.report.paris_overdue_receivables.paris_overdue_receivables as R
        return refused(lambda: R.execute({}))
    check("cashier_refused_report_execute", lambda: as_user(U["cashier_a"], cashier_execute))
    # ---------------------------------------------------------------- the chain-wide report: positive control and D-036
    check("accounts_manager_report_positive_control", lambda: as_user(U["accounts"], lambda: (lambda r: (
        any(d.get("customer") == C["A"] for d in r["result"] if isinstance(d, dict)), f"rows={len(r['result'])}"))(
        frappe.get_attr("frappe.desk.query_report.run")("PARIS Overdue Receivables", filters=json.dumps({})))))
    owner_set = bool(OW.owner_account())
    if owner_set:
        check("d036_non_owner_system_manager_refused_chain_wide_total", lambda: as_user(U["sysmgr"], lambda: refused(lambda: overdue.overdue_list(), "COMPANY_FIGURES")))
    else:
        _info("D-036 NOT TESTED here: no owner is designated on this site, so Administrator is the owner and nothing is closed to a System Manager")
    # ---------------------------------------------------------------- the alert rows are read-only for everyone
    check("accounts_manager_cannot_change_alert", lambda: as_user(U["accounts"], lambda: refused(lambda: frappe.client.set_value(ALERT, alert_a.name, "overdue_amount", 1))))
    check("manager_cannot_delete_alert", lambda: as_user(U["manager_a"], lambda: refused(lambda: frappe.client.delete(ALERT, alert_a.name))))
    def admin_edit():
        d = frappe.get_doc(ALERT, alert_a.name)
        d.overdue_amount = 1
        return d.save()
    check("administrator_cannot_change_alert", lambda: refused(admin_edit, "OVERDUE_ALERT_READ_ONLY"))
    check("administrator_cannot_delete_alert", lambda: refused(lambda: frappe.delete_doc(ALERT, alert_a.name, force=True), "OVERDUE_ALERT_READ_ONLY"))
    check("administrator_cannot_insert_alert_by_hand", lambda: refused(lambda: frappe.get_doc({"doctype": ALERT, "run_date": TODAY, "customer": C["Z"],
                                                                                                  "overdue_amount": 1}).insert(ignore_permissions=True), "OVERDUE_ALERT_READ_ONLY"))
    check("alert_amount_unchanged", lambda: abs(flt(frappe.db.get_value(ALERT, alert_a.name, "overdue_amount")) - flt(alert_a.overdue_amount)) < 0.01)
    # ---------------------------------------------------------------- the customer's credit days
    # ERPNext gives Accounts Manager and Sales Manager only READ on Customer, so a save by them is refused before the PARIS guard runs.
    # The guard is tested on users who MAY write a Customer: Sales Master Manager alone (not a manager role: the PARIS refusal) and an
    # Accounts Manager who also holds Sales Master Manager (a manager role: reason required, range checked, logged).
    def change_days(days, reason=None):
        c = frappe.get_doc("Customer", C["Z"])
        c.paris_credit_days = days
        if reason:
            c.paris_credit_limit_reason = reason
        c.save()
    check("sales_manager_refused_credit_days_change", lambda: as_user(U["sales_mgr"], lambda: refused(lambda: change_days(90, f"TEST F7 sales manager tries ninety days {TAG}"), "[PERMISSION]")))
    check("credit_days_change_without_new_reason_refused", lambda: as_user(U["acc_writer"], lambda: raises(lambda: change_days(60), "REASON_REQUIRED")))
    check("credit_days_out_of_range_refused", lambda: as_user(U["acc_writer"], lambda: raises(lambda: change_days(400, f"TEST F7 four hundred days is too long {TAG}"), "BAD_PAYLOAD")))
    check("credit_days_unchanged_after_refusals", lambda: frappe.db.get_value("Customer", C["Z"], "paris_credit_days") == DAYS)
    def accounts_change():
        change_days(10, f"TEST F7 accountant gives ten days after review {TAG}")
        log = frappe.get_all("PARIS Audit Log", filters={"event": "credit_terms_change", "reference_name": C["Z"], "user": U["acc_writer"]}, pluck="name")
        return frappe.db.get_value("Customer", C["Z"], "paris_credit_days") == 10 and bool(log), f"logged={len(log)}"
    check("accounts_manager_changes_credit_days_with_reason_logged", lambda: as_user(U["acc_writer"], accounts_change))
    # the alert interval decides when the OWNER hears about a customer: not a non-accountant System Manager's (nor a branch manager's) to change
    def change_alert_days(days, reason):
        c = frappe.get_doc("Customer", C["Z"])
        c.paris_overdue_alert_days = days
        c.paris_credit_limit_reason = reason
        c.save()
    check("non_accountant_cannot_silence_owner_alerts", lambda: as_user(U["sys_writer"], lambda: refused(
        lambda: change_alert_days(365, f"TEST F7 system manager silences the alerts {TAG}"), "[PERMISSION]")))
    check("accountant_sets_alert_interval_positive_control", lambda: as_user(U["acc_writer"], lambda: (
        change_alert_days(14, f"TEST F7 accountant sets fourteen days {TAG}") or frappe.db.get_value("Customer", C["Z"], "paris_overdue_alert_days") == 14)))
    # ---------------------------------------------------------------- D-097: the owner's per-person rules (Grant / Ask / Block) over the defaults
    from paris_erp import permission_rules as PR
    OWNER = OW.owner_account() or "Administrator"

    def owner_rule(user, action, decision):
        def mk():
            r = frappe.get_doc({"doctype": "PARIS Permission Rule", "user": user, "action": action, "decision": decision,
                                "reason": f"TEST F7 rule for run {TAG} ({action} {decision})"})
            r.insert()
            return r.name
        return as_user(OWNER, mk)
    rules = []
    try:
        check("d097_non_owner_cannot_write_a_rule", lambda: as_user(U["sysmgr"], lambda: refused(lambda: frappe.get_doc({
            "doctype": "PARIS Permission Rule", "user": U["sales_mgr"], "action": "OVD-TERMS", "decision": "Grant",
            "reason": f"TEST F7 rule attack for run {TAG}"}).insert(ignore_permissions=True), "OWNER_ONLY")))
        rules.append(owner_rule(U["sales_mgr"], "OVD-TERMS", "Grant"))
        rules.append(owner_rule(U["acc_writer"], "OVD-TERMS", "Block"))
        rules.append(owner_rule(U["accounts"], "OVD-VIEW", "Block"))
        frappe.db.commit()
        check("d097_grant_lets_a_non_manager_set_credit_days", lambda: as_user(U["sales_mgr"], lambda: (
            change_days(20, f"TEST F7 owner granted this person credit terms {TAG}") or frappe.db.get_value("Customer", C["Z"], "paris_credit_days") == 20)))
        check("d097_block_stops_an_accountant", lambda: as_user(U["acc_writer"], lambda: refused(
            lambda: change_days(25, f"TEST F7 owner blocked this accountant {TAG}"), "[PERMISSION]")))
        check("d097_block_closes_the_overdue_list", lambda: as_user(U["accounts"], lambda: refused(lambda: overdue.overdue_list(), "[PERMISSION]")))
        check("d097_block_closes_the_alert_rows", lambda: as_user(U["accounts"], lambda: (overdue.q_alert(U["accounts"]) == "1=0", overdue.q_alert(U["accounts"]))))
        check("d097_rule_logged", lambda: bool(frappe.get_all("PARIS Audit Log", filters={"event": "permission_rule", "reference_name": rules[0]}, limit=1)))
        frappe.flags.in_test = True          # the owner's alert is written at the end of a request; flushed by hand here
        try:
            as_user(OWNER, lambda: frappe.delete_doc("PARIS Permission Rule", rules.pop(1)))
            rules.append(owner_rule(U["acc_writer"], "OVD-ALERT-DAYS", "Ask"))
            frappe.db.commit()
            check("d097_ask_refuses_and_says_so", lambda: as_user(U["acc_writer"], lambda: refused(
                lambda: change_alert_days(30, f"TEST F7 accountant asks the owner first {TAG}"), "ASK_OWNER")))
            PR.flush_asks()
            check("d097_ask_alerts_the_owner", lambda: bool(frappe.get_all("Notification Log", filters={
                "for_user": OWNER, "subject": ["like", f"%{U['acc_writer']} OVD-ALERT-DAYS%"]}, limit=1)))
        finally:
            frappe.flags.in_test = False
        check("d097_alert_days_unchanged_after_ask", lambda: frappe.db.get_value("Customer", C["Z"], "paris_overdue_alert_days") == 14)
    finally:
        for n in rules:
            try:
                as_user(OWNER, lambda n=n: frappe.delete_doc("PARIS Permission Rule", n))
            except Exception as e:  # noqa: BLE001
                _info(f"rule {n} not removed: {_err(e)}")
        frappe.db.commit()
    def sys_changes_block():
        s = frappe.get_single("PARIS Settings")
        s.overdue_block_credit_sales = 0 if cint(s.overdue_block_credit_sales) else 1
        s.limit_change_reason = f"TEST F7 system manager tries the overdue block {TAG}"
        s.save()
    # PARIS Settings is also a protected doctype (access_control): either layer may refuse first; the detail shows which
    check("non_owner_system_manager_cannot_change_overdue_settings", lambda: as_user(U["sysmgr"], lambda: refused(sys_changes_block)))
    frappe.db.commit()
    # ---------------------------------------------------------------- the optional block of new credit sales
    check("block_off_by_default_credit_sale_allowed", lambda: (make_invoice(C["A"], 0, item, PA).docstatus == 1, "credit sale to an overdue customer with the block off"))
    proper = set_block(True, 0)
    _info(f"block switched on through a logged settings change: {proper}")
    check("block_on_api_refuses_overdue_customer", lambda: (bool(overdue.block_reason(C["A"])), str(overdue.block_reason(C["A"]))))
    check("block_on_api_allows_customer_without_overdue", lambda: overdue.block_reason(C["Z"]) is None)
    check("block_message_shows_the_cashier_no_amount", lambda: (lambda w: (bool(w) and not any(ch.isdigit() for ch in w), w))(overdue.block_reason(C["A"])))
    check("block_on_credit_sale_refused", lambda: raises(lambda: make_invoice(C["A"], 0, item, PA), "OVERDUE_BLOCK"))
    def offline_sale():
        d = make_invoice(C["A"], 0, item, PA, offline=True)
        log = frappe.get_all("PARIS Audit Log", filters={"event": "overdue_block_offline", "reference_name": d.name}, pluck="name")
        return d.docstatus == 1 and bool(log), f"logged={len(log)}"
    check("block_on_offline_sync_posted_and_logged", offline_sale)
    check("block_on_customer_without_overdue_allowed", lambda: make_invoice(C["Z"], 0, item, PA).docstatus == 1)
    set_block(True, 10 ** 9)
    check("block_above_threshold_only", lambda: make_invoice(C["A"], 0, item, PA).docstatus == 1)
    set_block(False, 0)
    check("block_off_again_credit_sale_allowed", lambda: make_invoice(C["A"], 0, item, PA).docstatus == 1)
    frappe.db.commit()


TODAY = None
RATE = 0.0
try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_f7_runtime", "exec"), {"__name__": "__paris_f7__"})

print("INFO paris_f7 end of script", flush=True)
