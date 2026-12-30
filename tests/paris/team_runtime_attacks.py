"""TEAM-1 «فريقك» build step 1 on a real site (fake data only: TEST users with random passwords, TEST warehouses, profiles and items;
only CHECK / INFO lines are printed). The master switch off: the */15 job does nothing. A round as the owner: an old open shift (EX2), a
stocktake difference (ST1), negative stock (ST4) and an open sync issue (RI4) each make ONE card; a second round updates them (no second card);
once each is put right, the next round closes the standing ones as solved; the stocktake card cannot be dismissed, snoozed, called wrong or
closed by hand and closes only once the stocktake is decided AND the owner saw it; a failing check is «failed» and closes nothing; two taps:
the second gets the card as it is; reasons and snooze days are checked. Who: the owner only (a System Manager, a branch manager and a
cashier read no card, no run, by any route; Administrator refused at the route once an owner is designated); the records are written by
the team only and never deleted. Nothing is sent: no WhatsApp row appears.
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import json
import secrets

import frappe
import frappe.client  # noqa: F401
from frappe.utils import add_days, nowdate

SYS = "paris_team"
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
    email = f"team.{key}.{TAG}@example.com"
    pwd = "T-" + secrets.token_hex(10) + "-Aa9!"
    PASSWORDS[email] = pwd
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"TEAM {key}", "send_welcome_email": 0, "new_password": pwd})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_warehouse(key):
    w = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"TEAM {key} {TAG}", "company": COMPANY})
    w.insert(ignore_permissions=True)
    return w.name


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST TEAM {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST TEAM campaigns profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def make_group(key):
    parent = frappe.get_all("Item Group", filters={"is_group": 1}, pluck="name", order_by="lft asc", limit=1)[0]
    g = frappe.get_doc({"doctype": "Item Group", "item_group_name": f"TEST TEAM {key} {TAG}", "parent_item_group": parent, "is_group": 0})
    g.insert(ignore_permissions=True)
    return g.name


def make_item(key, group, price=100, cost=50):
    code = f"TEST-TEAM-{key}-{TAG}"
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




def run():
    from paris_erp import access_control as AC
    st0 = AC._stepup_needed
    try:
        _run()
    finally:
        frappe.db.rollback()
        frappe.set_user("Administrator")
        AC._stepup_needed = st0
        frappe.db.commit()


def _run():
    from paris_erp import access_control as AC
    from paris_erp import owner as OW
    from paris_erp import team as T
    from paris_erp import team_checks as TC

    AC._stepup_needed = lambda *a, **k: False
    # review 1 #6: a TEST owner is designated for this run (restored after), so Administrator is a D-036 account here and every route is tried
    OWNER = make_user("owner", ["System Manager", "Accounts Manager"])
    oa0 = OW.owner_account
    OW.owner_account = lambda: OWNER
    try:
        _body(OWNER, OW, T, TC)
    finally:
        OW.owner_account = oa0


def _body(OWNER, OW, T, TC):
    U = {"sysmgr": make_user("sysmgr", ["System Manager"]), "mgr": make_user("mgr", ["PARIS Branch Manager"]),
         "cashier": make_user("cashier", ["PARIS Cashier"])}
    WA = make_warehouse("A")
    walk = frappe.get_all("Customer", pluck="name", limit=1)[0]
    PA = as_user(OWNER, lambda: make_profile("A", WA, [U["cashier"], U["mgr"]], walk))
    G = make_group("ALL")
    I1 = make_item("I1", G)
    receive(WA, [(I1, 1)])
    frappe.db.commit()
    wa_ = frappe.db.count("PARIS WhatsApp Message") if frappe.db.exists("DocType", "PARIS WhatsApp Message") else 0
    wa_since = frappe.utils.now()

    # the switch off: the job does nothing
    runs0 = frappe.db.count("PARIS Team Run")
    frappe.db.set_single_value("PARIS Settings", "team_enabled", 0)
    T.scheduled()
    check("the_switch_off_does_nothing", lambda: (frappe.db.count("PARIS Team Run") == runs0, ""))

    # the facts
    open_shift(U["cashier"], PA)
    sh = frappe.get_all("POS Opening Entry", filters={"pos_profile": PA, "status": "Open"}, pluck="name")[0]
    frappe.db.set_value("POS Opening Entry", sh, "period_start_date", add_days(nowdate(), -2) + " 09:00:00", update_modified=False)
    stk = frappe.get_doc({"doctype": "PARIS Stocktake", "company": COMPANY, "branch": WA, "status": "Posted", "diff_lines": 2, "tier": "Small",
                          "submitted_on": frappe.utils.now(), "submitted_by": U["mgr"]})
    stk.name = f"TEST-TEAM-STK-{TAG}"
    stk.db_insert()
    frappe.db.set_value("Bin", {"item_code": I1, "warehouse": WA}, "actual_qty", -1, update_modified=False)
    an = frappe.get_doc({"doctype": "PARIS Anomaly", "rule": "price_edited", "rule_label": "سعر اتعدل على الكاشير / Price edited at the till", "day": nowdate(),
                         "branch": WA, "actor": U["cashier"], "anomaly_key": f"TEST-TEAM-{TAG}", "evidence": "TEST", "documents": "[]", "figures": "{}"})
    an.name = f"TEST-TEAM-ANM-{TAG}"
    an.db_insert()
    ts = frappe.get_doc({"doctype": "PARIS Transfer Suggestion", "status": "Open", "item_code": I1, "from_branch": WA, "to_branch": WA, "qty": 1,
                         "reason_code": "TEST", "run_id": f"TEST-{TAG}"})
    ts.name = f"TEST-TEAM-TRS-{TAG}"
    ts.db_insert()          # superseded again at the end of the script (review 1 #8: later transfer checks see no stray Open row)
    # step 4: a closing short by 250 (FI1 High), an issued cheque due tomorrow (FI3 High), a late rent (FI6 High), an old automatic draft order (PU4)
    sup = frappe.get_all("Supplier", pluck="name", limit=1)
    cl = frappe.get_doc({"doctype": "POS Closing Entry", "company": COMPANY, "pos_profile": PA, "user": U["cashier"], "posting_date": nowdate(),
                         "period_start_date": nowdate() + " 09:00:00", "period_end_date": nowdate() + " 21:00:00", "docstatus": 1, "status": "Submitted"})
    cl.name = f"TEST-TEAM-CL-{TAG}"
    cl.db_insert()
    det = frappe.get_doc({"doctype": "POS Closing Entry Detail", "parent": cl.name, "parenttype": "POS Closing Entry", "parentfield": "payment_reconciliation",
                          "idx": 1, "mode_of_payment": "Cash", "opening_amount": 0, "expected_amount": 1000, "closing_amount": 750})
    det.creation = det.modified = cl.creation          # a real child row carries its parent's stamp (daily_report._trusted_children checks it)
    det.db_insert()
    cq = frappe.get_doc({"doctype": "PARIS Cheque", "direction": "Issued", "party_type": "Supplier", "party": sup[0] if sup else "TEST", "company": COMPANY,
                         "branch": WA, "amount": 1500, "cheque_no": f"T{TAG}", "bank_name": "TEST BANK", "cheque_date": str(add_days(nowdate(), 1)),
                         "status": "In Hand"})
    cq.name = f"TEST-TEAM-CQ-{TAG}"
    cq.db_insert()
    ob = frappe.get_doc({"doctype": "PARIS Obligation", "title": f"TEST TEAM rent {TAG}", "kind": "Rent", "company": COMPANY, "branch": WA,
                         "due_date": str(add_days(nowdate(), -1)), "amount": 3000, "status": "Open", "recurrence": "None"})
    ob.name = f"TEST-TEAM-OB-{TAG}"
    ob.db_insert()
    po = None
    if sup and frappe.db.has_column("Purchase Order", "paris_auto_po"):
        pod = frappe.get_doc({"doctype": "Purchase Order", "supplier": sup[0], "company": COMPANY, "transaction_date": nowdate(),
                              "schedule_date": str(add_days(nowdate(), 7)), "set_warehouse": WA, "paris_auto_po": f"TEST-{TAG}",
                              "items": [{"item_code": I1, "qty": 1, "rate": 10, "warehouse": WA, "schedule_date": str(add_days(nowdate(), 7))}]})
        pod.flags.ignore_permissions = True
        from paris_erp import auto_po as AP
        AP._SANCTIONED.add(id(pod))          # as the feature's own draft does (auto_po._draft; t29 the same)
        try:
            pod.insert()
        finally:
            AP._SANCTIONED.discard(id(pod))
        po = pod.name
        frappe.db.sql("update `tabPurchase Order` set `creation` = %s where `name` = %s", (add_days(nowdate(), -3) + " 09:00:00", po))
    # step 6: a handover sent 3 days ago and not confirmed (FI2), a reservation past its pickup day (CU1)
    ho = frappe.get_doc({"doctype": "PARIS Cash Handover", "branch": WA, "company": COMPANY, "from_user": U["mgr"], "to_kind": "Owner", "amount": 800,
                         "status": "Pending", "sent_on": add_days(nowdate(), -3) + " 10:00:00"})
    ho.name = f"TEST-TEAM-HO-{TAG}"
    ho.db_insert()
    dep = frappe.get_doc({"doctype": "PARIS Deposit", "status": "Open", "customer_name": f"TEST TEAM {TAG}", "phone": "0100000000", "branch": WA,
                          "company": COMPANY, "pickup_date": str(add_days(nowdate(), -2)), "deposit_amount": 100, "total_amount": 400})
    dep.name = f"TEST-TEAM-DEP-{TAG}"
    dep.db_insert()
    si = frappe.get_doc({"doctype": "PARIS Sync Issue", "issue_type": "Error", "status": "Open", "pos_profile": PA, "message": f"TEST TEAM {TAG}"})
    si.name = f"TEST-TEAM-SYNC-{TAG}"
    si.db_insert()
    # step 7: an open price rise and a return waiting for its credit note in branch A (the supplier alerts' own rows)
    sa_names = []
    for i, extra in enumerate(({"kind": "Price Change", "old_rate": 100, "new_rate": 112, "difference": 12, "difference_percent": 12, "qty_impact": 240},
                               {"kind": "Awaiting Credit Note", "return_date": frappe.utils.add_days(frappe.utils.today(), -9), "remaining": 750,
                                "value": 750, "age_days": 9})):
        sa = frappe.get_doc(dict({"doctype": "PARIS Supplier Alert", "status": "Open", "supplier": sup[0] if sup else None, "item_code": I1,
                                  "branch": WA}, **extra))
        sa.name = f"TEST-TEAM-SA-{TAG}-{i}"
        sa.db_insert()
        sa_names.append(sa.name)
    frappe.db.commit()

    def mine(check_id, state=None):
        f = {"check_id": check_id, "branch": WA}
        if state:
            f["state"] = state
        return frappe.get_all("PARIS Team Card", filters=f, fields=["name", "state", "occurrences", "close_reason", "kind", "severity"])

    r1 = as_user(OWNER, lambda: T.run_now())
    # D-072: step 3 adds ST3 (weekly, run when he asks), RI1 and RI5 to the built checks; the set grows, nothing else changes
    check("a_round_runs_every_built_check", lambda: ({x["check_id"] for x in r1["results"]} == {"EX1", "EX2", "ST1", "ST4", "RI3", "RI4", "ST3", "RI1", "RI5",
                                                                                                "FI1", "FI3", "FI4", "FI6", "PU4", "SA1", "SA2",
                                                                                                "ST5", "ST6", "FI2", "CU1", "PU2", "PU3", "FI9", "HR1", "PU1", "ST2", "FI7"},
                                                     str(r1)[:300]))
    # step 7 (D-072: the round's set above grows by PU2, PU3, FI9, HR1)
    check("a_price_rise_makes_one_card_with_its_alert", lambda: (len([c for c in mine("PU2") if frappe.db.get_value("PARIS Team Card", c.name, "evidence")
                                                                       and sa_names[0] in frappe.db.get_value("PARIS Team Card", c.name, "evidence")]) == 1, str(mine("PU2"))))
    check("a_return_waiting_for_its_credit_note_makes_one_card", lambda: (len([c for c in mine("PU3") if sa_names[1] in (frappe.db.get_value(
        "PARIS Team Card", c.name, "evidence") or "")]) == 1, str(mine("PU3"))))
    from paris_erp import month_close as MCL
    from paris_erp import team_logic as TL
    # review 7 #1: one card per month due since the switch-on that the company has not closed
    started9 = frappe.db.get_single_value("PARIS Settings", "team_started_on")
    want9 = sorted(m for m in TL.months_to_close(frappe.utils.getdate(), frappe.utils.getdate(started9) if started9 else None)
                   if not MCL.is_locked(COMPANY, frappe.utils.getdate(f"{m}-01")))
    got9 = frappe.get_all("PARIS Team Card", filters={"check_id": "FI9", "company": COMPANY, "state": ["!=", "closed"]}, fields=["name", "headline"])
    check("each_unclosed_month_due_makes_one_card", lambda: (len(got9) == len(want9) and all(any(m in g.headline for g in got9) for m in want9),
                                                             f"{want9} {got9}"))
    # step 8: both read their screen's own calculator; with the lab's data they must run, cards or not
    for c8 in ("PU1", "ST2", "FI7"):
        # review 8 #10: ran and was installed (not_installed is no pass); complete or not, by the calculator's own notes
        check(f"{c8.lower()}_runs", lambda c8=c8: (next(x for x in r1["results"] if x["check_id"] == c8)["outcome"] in ("ok", "cards"),
                                                   str(next(x for x in r1["results"] if x["check_id"] == c8))))
    check("the_attendance_check_runs", lambda: (next(x for x in r1["results"] if x["check_id"] == "HR1")["outcome"] != "failed", ""))
    check("a_short_closing_makes_one_high_card", lambda: (len(mine("FI1")) == 1 and mine("FI1")[0].severity == "High", str(mine("FI1"))))
    check("an_issued_cheque_due_makes_a_high_card", lambda: (len(mine("FI3")) == 1 and mine("FI3")[0].severity == "High", str(mine("FI3"))))
    check("a_late_obligation_makes_a_high_card", lambda: (len(mine("FI6")) == 1 and mine("FI6")[0].severity == "High", str(mine("FI6"))))
    if po:
        check("an_old_draft_order_makes_a_card", lambda: (len(frappe.get_all("PARIS Team Card", filters={"check_id": "PU4", "state": ["!=", "closed"],
                                                                                                         "evidence": ["like", f"%{po}%"]})) == 1, po))
    check("a_late_handover_makes_a_card_with_its_company", lambda: (len(mine("FI2")) == 1 and frappe.db.get_value("PARIS Team Card", mine("FI2")[0].name, "company")
                                                                    == COMPANY, str(mine("FI2"))))
    cu = mine("CU1")
    check("a_late_reservation_makes_a_count_card_without_the_customer", lambda: (len(cu) == 1 and f"TEST TEAM {TAG}" not in (frappe.db.get_value(
        "PARIS Team Card", cu[0].name, "headline") or "") and "0100000000" not in (frappe.db.get_value("PARIS Team Card", cu[0].name, "headline") or ""), str(cu)))
    check("a_learning_managers_card_is_not_counted_as_waiting_for_him", lambda: (
        all(c["learning"] for c in as_user(OWNER, lambda: T.overview())["cards"] if c["check_id"] == "CU1"), ""))
    check("an_unusual_case_makes_one_card_per_branch_rule_and_day", lambda: (len(mine("RI1")) == 1 and mine("RI1")[0].severity == "High", str(mine("RI1"))))
    check("open_transfer_suggestions_make_one_card", lambda: (len(frappe.get_all("PARIS Team Card", filters={"check_id": "ST3", "state": ["!=", "closed"]})) == 1, ""))
    # D-072 (review 1 #1): with PARIS backup on, its own record decides (newest successful run within 26 h); with it off, the files
    from paris_erp import backup as BK
    if BK.settings().get("enabled"):
        last = frappe.db.sql("select max(`finished_at`) from `tabPARIS Backup Run` where `kind` = 'Backup' and `status` = 'Success'")[0][0]
        bk = {"ok": bool(last) and (frappe.utils.now_datetime() - frappe.utils.get_datetime(last)).total_seconds() <= 26 * 3600, "paris": 1}
    else:
        bk = __import__("paris_erp.owner_home", fromlist=["_backup"])._backup()
    r5 = frappe.get_all("PARIS Team Card", filters={"check_id": "RI5", "state": ["!=", "closed"], "headline": ["not like", "%فشلت%"]}, fields=["name", "severity"])
    check("an_old_or_missing_backup_makes_a_critical_card", lambda: ((len(r5) == 1 and r5[0].severity == "Critical") if not bk["ok"] else not r5, f"{bk} {r5}"))
    if r5:
        check("the_backup_card_cannot_be_dismissed", lambda: raises(lambda: as_user(OWNER, lambda: T.act(r5[0].name, "dismiss", "new", "TEST reason text here")), "TEAM_STATE"))
        frappe.db.rollback()
    check("an_old_open_shift_makes_one_card", lambda: (len(mine("EX2")) == 1 and mine("EX2")[0].severity == "High", str(mine("EX2"))))
    check("a_stocktake_difference_makes_one_card", lambda: (len(mine("ST1")) == 1 and mine("ST1")[0].kind == "O", str(mine("ST1"))))
    check("negative_stock_makes_one_card", lambda: (len(mine("ST4")) == 1, str(mine("ST4"))))
    check("an_open_sync_issue_makes_one_card", lambda: (len(mine("RI4")) == 1, str(mine("RI4"))))
    check("run_now_twice_is_refused", lambda: raises(lambda: as_user(OWNER, lambda: T.run_now()), "TOO_SOON"))
    as_user(OWNER, lambda: T.run_round("now", force=True))
    frappe.db.commit()
    check("a_second_round_updates_the_card_and_makes_no_second", lambda: (len(mine("EX2")) == 1 and mine("EX2")[0].occurrences == 2 and len(mine("ST1")) == 1,
                                                                           str(mine("EX2"))))

    # the owner's screen and his actions
    ov = as_user(OWNER, lambda: T.overview())
    check("the_owner_sees_the_cards_ranked", lambda: (ov["needs_you"] >= 4 and any(c["check_id"] == "ST1" for c in ov["cards"]) and len(ov["managers"]) == 11, str(ov)[:200]))
    # step 2 (the phone screen): reading changes nothing (A9), the evidence is our own links, the home badge counts the same cards
    ev_n = frappe.db.count("PARIS Team Card Event")
    mod = {c["name"]: frappe.db.get_value("PARIS Team Card", c["name"], "modified") for c in ov["cards"]}
    ov2 = as_user(OWNER, lambda: T.overview())
    check("reading_the_screen_changes_nothing", lambda: (frappe.db.count("PARIS Team Card Event") == ev_n and all(
        frappe.db.get_value("PARIS Team Card", n, "modified") == m for n, m in mod.items()) and {c["name"]: c["state"] for c in ov2["cards"]} == {
        c["name"]: c["state"] for c in ov["cards"]}, ""))
    links = [e for c in ov2["cards"] for e in c.get("evidence", [])]
    check("the_evidence_is_our_own_links", lambda: (bool(links) and all(e["url"].startswith("/app/") and "//" not in e["url"][1:] for e in links), str(links[:3])))
    hc = as_user(OWNER, lambda: T.owner_home_card())
    check("the_home_badge_counts_the_screens_cards", lambda: (hc["n"] == ov2["needs_you"] and hc["urgent"] == ov2["urgent"] and "amount" not in hc, str(hc)))
    check("the_home_shows_the_badge", lambda: (as_user(OWNER, lambda: __import__("paris_erp.owner_home", fromlist=["build"]).build()).get("team", {}).get("n")
                                                == ov2["needs_you"], ""))
    check("a_manager_not_built_says_so", lambda: (next(m for m in ov["managers"] if m["id"] == "production")["status"] == "waiting", ""))
    c_st = mine("ST1")[0].name
    for a in ("dismiss", "snooze", "wrong", "close"):
        check(f"a_stocktake_card_cannot_{a}", lambda a=a: raises(lambda: as_user(OWNER, lambda: T.act(c_st, a, "new", "TEST reason text here", 1)), "TEAM_STATE"))
    frappe.db.rollback()
    c_ex = mine("EX2")[0].name
    check("a_dismissal_needs_a_reason", lambda: raises(lambda: as_user(OWNER, lambda: T.act(c_ex, "dismiss", "new", "")), "REASON_REQUIRED"))
    check("a_snooze_is_1_3_or_7_days", lambda: raises(lambda: as_user(OWNER, lambda: T.act(c_ex, "snooze", "new", None, 2)), "BAD_PAYLOAD"))
    frappe.db.rollback()
    a1 = as_user(OWNER, lambda: T.act(c_ex, "seen", "new"))
    a2 = as_user(OWNER, lambda: T.act(c_ex, "mine", "new"))          # the second tap saw the old state
    frappe.db.commit()
    check("two_taps_the_second_gets_the_card_as_it_is", lambda: (a1["changed"] and not a2["changed"] and a2["card"]["state"] == "seen", f"{a1} {a2}"))
    c_ri = mine("RI4")[0].name
    as_user(OWNER, lambda: T.act(c_ri, "snooze", "new", None, 1))
    frappe.db.commit()
    check("a_snoozed_card_leaves_the_screen_until_its_day", lambda: (c_ri not in [c["name"] for c in as_user(OWNER, lambda: T.overview())["cards"]], ""))
    check("each_change_is_in_the_history", lambda: (bool(frappe.get_all("PARIS Team Card Event", filters={"card": c_ex, "event": "seen"})), ""))

    # one failing check: failed, closes nothing, hides nothing
    orig = TC.CHECKS["ST4"]
    TC.CHECKS["ST4"] = lambda ctx: 1 / 0
    try:
        frappe.db.set_value("Bin", {"item_code": I1, "warehouse": WA}, "actual_qty", 1, update_modified=False)
        r3 = as_user(OWNER, lambda: T.run_round("now", force=True))
    finally:
        TC.CHECKS["ST4"] = orig
    frappe.db.commit()
    st4 = next(x for x in r3["results"] if x["check_id"] == "ST4")
    check("a_failing_check_is_failed_and_closes_nothing", lambda: (st4["outcome"] == "failed" and mine("ST4")[0].state != "closed", f"{st4} {mine('ST4')}"))
    check("the_others_still_ran", lambda: (all(x["outcome"] != "failed" for x in r3["results"] if x["check_id"] != "ST4"), str(r3["results"])[:300]))
    check("a_failed_round_is_never_all_fine", lambda: (r3["state"] != "all_fine", r3["state"]))

    # put right: the standing cards close as solved; the stocktake card waits for the decision AND his look
    frappe.db.set_value("POS Opening Entry", sh, "status", "Closed", update_modified=False)
    frappe.db.set_value("PARIS Sync Issue", si.name, "status", "Resolved", update_modified=False)
    for n in sa_names:                                       # review 7 #6: an alert put right closes its card
        frappe.db.set_value("PARIS Supplier Alert", n, "status", "Resolved", update_modified=False)
    as_user(OWNER, lambda: T.run_round("now", force=True))
    frappe.db.commit()
    for cid in ("EX2", "ST4", "RI4", "PU2", "PU3"):
        check(f"{cid.lower()}_closes_when_put_right", lambda cid=cid: (mine(cid)[0].state == "closed" and "اتحل" in (mine(cid)[0].close_reason or ""), str(mine(cid))))
    check("the_stocktake_card_waits_while_not_decided", lambda: (mine("ST1")[0].state != "closed", str(mine("ST1"))))
    frappe.db.set_value("PARIS Stocktake", stk.name, "decided_on", frappe.utils.now(), update_modified=False)
    as_user(OWNER, lambda: T.run_round("now", force=True))
    frappe.db.commit()
    check("decided_but_not_seen_stays_open", lambda: (mine("ST1")[0].state != "closed", str(mine("ST1"))))
    as_user(OWNER, lambda: T.act(c_st, "seen", mine("ST1")[0].state))
    frappe.db.commit()
    check("decided_and_seen_closes", lambda: (mine("ST1")[0].state == "closed", str(mine("ST1"))))
    as_user(OWNER, lambda: T.run_round("now", force=True))
    frappe.db.commit()
    check("a_closed_one_off_fact_never_comes_back", lambda: (len(mine("ST1")) == 1, str(mine("ST1"))))

    # who
    morning = T.run_round("morning")
    again = T.run_round("morning")
    frappe.db.commit()
    check("the_morning_round_runs_once_a_day", lambda: (again.get("skipped") == "done" and frappe.db.count("PARIS Team Run", {"round": "morning",
                                                        "day": frappe.utils.getdate(), "check_id": "_round"}) == 1, f"{morning.get('state')} {again}"))
    def _no_card(user):
        seen = []
        for dt in ("PARIS Team Card", "PARIS Team Run"):
            try:
                seen += as_user(user, lambda dt=dt: frappe.get_list(dt, pluck="name"))
            except frappe.PermissionError:
                pass                            # refused outright: nothing read
        return (not seen, str(seen[:3]))
    for who in ("sysmgr", "mgr", "cashier"):
        # D-072 (CI 52624335499): the desk may answer an empty list or refuse outright; both mean no card is read
        check(f"{who}_reads_no_card", lambda who=who: _no_card(U[who]))
        check(f"{who}_gets_no_home_badge", lambda who=who: refused(lambda: as_user(U[who], lambda: T.owner_home_card()), "OWNER_ONLY"))
        check(f"{who}_gets_no_overview", lambda who=who: refused(lambda: as_user(U[who], lambda: T.overview()), "OWNER_ONLY"))
        check(f"{who}_cannot_act", lambda who=who: refused(lambda: as_user(U[who], lambda: T.act(c_ex, "close", "seen", "TEST closing it now"))))
    check("a_card_by_hand_is_refused", lambda: raises(lambda: frappe.get_doc({"doctype": "PARIS Team Card", "check_id": "EX1", "headline": "x",
                                                                                "open_key": f"x{TAG}"}).insert(ignore_permissions=True), "TEAM_LOCKED"))
    check("a_card_is_never_deleted", lambda: raises(lambda: frappe.get_doc("PARIS Team Card", c_ex).run_method("on_trash"), "TEAM_LOCKED"))
    routes = [(f"/api/resource/PARIS Team Card/{c_ex}", {}), ("/api/resource/PARIS Team Run", {}), ("/api/method/paris_erp.team.overview", {}),
              ("/api/method/frappe.client.get_list", {"doctype": "PARIS Team Card"}), ("/api/method/frappe.client.get", {"doctype": "PARIS Team Card", "name": c_ex}),
              ("/api/method/frappe.desk.reportview.get", {"doctype": "PARIS Team Card Event"}),
              ("/api/method/frappe.desk.reportview.export_query", {"doctype": "PARIS Team Card"}), ("/app/paris-team", {})]
    for path, fd in routes:
        check("d036_administrator_refused_" + path.split("/")[-1].replace(".", "_").replace(" ", "_")[:40],
              lambda path=path, fd=fd: refused(lambda: T.refuse_request("Administrator", path, fd), "COMPANY_FIGURES"))
    check("the_owner_passes_the_route", lambda: (T.refuse_request(OWNER, "/api/method/paris_erp.team.overview", {}) is None, ""))
    check("a_d036_system_manager_cannot_overview", lambda: refused(lambda: as_user("Administrator", lambda: T.overview()), "OWNER_ONLY"))
    # D-072 (CI 52635514593): the old fake set a "get" key, but a _dict answers .get with dict.get, so 06:00 never reached the check
    # step 10: the morning message preview: the owner's, reads only, queues and sends nothing
    wa_before = frappe.db.count("PARIS WhatsApp Message") if frappe.db.exists("DocType", "PARIS WhatsApp Message") else 0
    pv = as_user(OWNER, lambda: T.morning_preview())
    wa_after = frappe.db.count("PARIS WhatsApp Message") if frappe.db.exists("DocType", "PARIS WhatsApp Message") else 0
    check("the_morning_preview_is_text_under_1000_and_queues_nothing", lambda: (pv["queued"] is False and 0 < len(pv["text"]) < 1000
                                                                                and wa_before == wa_after, f"{len(pv['text'])} {wa_before} {wa_after} {pv['push']}"))
    check("the_morning_preview_counts_his_cards", lambda: (pv["shown"] + pv["rest"] == as_user(OWNER, lambda: T.overview())["needs_you"],
                                                           f"{pv['shown']} {pv['rest']}"))
    for who in ("sysmgr", "mgr", "cashier"):
        check(f"{who}_cannot_preview_the_morning_message", lambda who=who: refused(lambda: as_user(U[who], lambda: T.morning_preview())))
    check("d036_administrator_refused_at_the_route_for_the_preview", lambda: refused(lambda: T.refuse_request(
        "Administrator", "/api/method/paris_erp.team.morning_preview", {}), "COMPANY_FIGURES"))
    check("a_d036_administrator_cannot_preview_the_morning_message", lambda: refused(lambda: as_user("Administrator", lambda: T.morning_preview()), "OWNER_ONLY"))
    check("the_morning_time_is_checked", lambda: raises(lambda: T.validate_settings(frappe._dict(team_round_time="06:00", team_enabled=0, get_doc_before_save=lambda: None)), "BAD_PAYLOAD"))
    # D-072 (CI 52665936973): the lab's background jobs from earlier suites may queue their own messages while this script runs, so the whole
    # count can grow; what is checked is that no message row made since the start carries the team's words (the team writes none at all)
    def _team_rows():
        if not frappe.db.exists("DocType", "PARIS WhatsApp Message"):
            return [], 0
        new = frappe.get_all("PARIS WhatsApp Message", filters={"creation": [">=", wa_since]}, fields=["name", "message", "owner"], limit_page_length=0)
        return [r.name for r in new if "فريق" in (r.message or "") or "PARIS Team" in (r.message or "")], new
    team_rows, new_rows = _team_rows()
    _info(json.dumps({"whatsapp_rows_made_during_the_script": len(new_rows), "before": wa_,
                      "starts": sorted({(r.message or "")[:24] for r in new_rows})[:5]}, ensure_ascii=False))
    check("nothing_is_sent", lambda: (not team_rows, str(team_rows[:5])))
    _info(json.dumps({"cards": frappe.db.count("PARIS Team Card", {"branch": WA})}))


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
    try:
        # the test's own facts leave nothing open for the suites after it (review 1 #5): its cheque, obligation, closing and draft order
        frappe.db.sql("update `tabPARIS Cheque` set `status` = 'Cancelled' where `name` like 'TEST-TEAM-CQ-%%'")
        frappe.db.sql("update `tabPARIS Cash Handover` set `status` = 'Rejected' where `name` like 'TEST-TEAM-HO-%%'")
        frappe.db.sql("update `tabPARIS Deposit` set `status` = 'Cancelled' where `name` like 'TEST-TEAM-DEP-%%'")
        frappe.db.sql("update `tabPARIS Obligation` set `status` = 'Cancelled' where `name` like 'TEST-TEAM-OB-%%'")
        frappe.db.sql("update `tabPOS Closing Entry` set `docstatus` = 2, `status` = 'Cancelled' where `name` like 'TEST-TEAM-CL-%%'")
        for n in frappe.get_all("Purchase Order", filters={"docstatus": 0, "paris_auto_po": ["like", "TEST-%"]}, pluck="name"):
            frappe.db.sql("delete from `tabPurchase Order Item` where `parent` = %s", (n,))
            frappe.db.sql("delete from `tabPurchase Order` where `name` = %s", (n,))
        frappe.db.sql("update `tabPARIS Supplier Alert` set `status` = 'Cancelled' where `name` like 'TEST-TEAM-SA-%%'")
        frappe.db.sql("update `tabPARIS Transfer Suggestion` set `status` = 'Superseded' where `run_id` like 'TEST-%%' and `status` = 'Open'")
        frappe.db.commit()
    except Exception:  # noqa: BLE001
        frappe.db.rollback()
'''
exec(compile(SRC, "paris_team_runtime", "exec"), {"__name__": "__paris_team__"})
