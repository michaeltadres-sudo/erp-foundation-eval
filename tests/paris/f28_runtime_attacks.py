"""F28 (D-085) seasonal customer campaigns on a real site: piped into `bench --site frontend console` by paris-features.yml (fake data only, TEST
users with random passwords, TEST customers with random mobiles; only CHECK / INFO lines are printed; an unexpected error prints a FAIL line).
Checks: preparing (owner, CAMP-PREPARE Grant / Ask / Block, D-036), the template's closed placeholders, the segment (category, opt-out by customer
and by mobile, win-back after 4 weeks DM-35, birthdays), approval of exactly what was previewed (fingerprint), no edit after approval, queueing
(Pending only, once per customer per campaign: re-run, forced re-run, duplicates), opt-out after queueing (messages withdrawn, never set back to
Pending, opt-in owner-only), locked rows and messages, branch scope (CAMP-VIEW-BRANCH per branch, never another branch, no export, no share),
the discount code at the till (limits per customer and total, walk-in, not reached, another discount, the price floor, closed campaign), the report
(reached vs bought), step-up and D-036 with an owner designated.
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import json
import secrets
import uuid

import frappe
import frappe.client  # noqa: F401
from frappe.utils import add_days, add_years, flt, nowdate

SYS = "paris_f28"
DT = "PARIS Campaign"
REC = "PARIS Campaign Recipient"
RED = "PARIS Campaign Redemption"
PWA = "PARIS WhatsApp Message"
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


PASSWORDS = {}      # X28: the manager's password is kept for setting his approval PIN (fixture only; nothing printed)


def make_user(key, roles):
    email = f"f28.{key}.{TAG}@example.com"
    pwd = "T-" + secrets.token_hex(10) + "-Aa9!"
    PASSWORDS[email] = pwd
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"F28 {key}", "send_welcome_email": 0, "new_password": pwd})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_warehouse(key):
    w = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"F28 {key} {TAG}", "company": COMPANY})
    w.insert(ignore_permissions=True)
    return w.name


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST F28 {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST F28 campaigns profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def make_group(key):
    parent = frappe.get_all("Item Group", filters={"is_group": 1}, pluck="name", order_by="lft asc", limit=1)[0]
    g = frappe.get_doc({"doctype": "Item Group", "item_group_name": f"TEST F28 {key} {TAG}", "parent_item_group": parent, "is_group": 0})
    g.insert(ignore_permissions=True)
    return g.name


def make_item(key, group, price=100, cost=50):
    code = f"TEST-F28-{key}-{TAG}"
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


def phone():
    return "010" + "".join(str(secrets.randbelow(10)) for _ in range(8))


def make_customer(key, base, mobile=None, opt_out=0, birthday=None):
    # D-072 reason (D-134 (3), 21 Dec: campaigns are opt-in only): every TEST customer of this suite records the customer's consent, so the
    # checks below keep testing what they tested (segments, opt-out winning, queueing once, codes); the opt-in rule has its own checks in
    # tests/paris/pilotgate_runtime_attacks.py and test_pg_campaign_optin.py
    consent = {"paris_marketing_consent": 1} if frappe.get_meta("Customer").has_field("paris_marketing_consent") else {}
    c = frappe.get_doc(dict({"doctype": "Customer", "customer_name": f"TEST F28 {key} {TAG}", "customer_type": "Individual", "customer_group": base.customer_group,
                             "territory": base.territory, "paris_mobile": mobile or phone(), "paris_marketing_opt_out": opt_out, "paris_birthday": birthday},
                            **consent))
    c.insert(ignore_permissions=True)
    return c.name


def history(customer, item, wh, days_ago=5, qty=1, rate=100):
    day = add_days(nowdate(), -days_ago)
    si = frappe.get_doc({"doctype": "Sales Invoice", "company": COMPANY, "customer": customer, "set_posting_time": 1, "posting_date": day, "due_date": day,
                         "selling_price_list": "TEST RETAIL", "update_stock": 0, "set_warehouse": wh,
                         "items": [{"item_code": item, "qty": qty, "rate": rate, "price_list_rate": rate, "warehouse": wh}]})
    from paris_erp import pos_guard
    with pos_guard.cashier_api():
        si.insert(ignore_permissions=True)
        si.submit()
    return si.name


def rule(owner_user, user, action, decision, branch=None):
    def mk():
        r = frappe.get_doc({"doctype": "PARIS Permission Rule", "user": user, "action": action, "decision": decision, "branch": branch,
                            "reason": f"TEST F28 rule for run {TAG} ({action} {decision})"})
        try:
            r.insert(ignore_permissions=True)
        except Exception as e:  # noqa: BLE001
            if not branch or "NOT_HIS_BRANCH" not in str(e):
                raise
            # paris-lab merge (D-072 reason): D-118 (Michael, 15 Dec) refuses a rule for a branch the person does not work in. The refusal is
            # recorded as a check; the row is then written directly, as one made before D-118 would exist, so every check below still proves
            # that such a rule opens nothing (defence in depth, unchanged).
            _out(f"d118_refused_{action}_{branch}".replace(" ", "_"), True, str(e)[:90])
            if not r.name:
                r.name = frappe.generate_hash(length=10)
            r.db_insert()
        return r.name
    n = as_user(owner_user, mk)
    frappe.db.commit()
    return n


def drop_rule(owner_user, name):
    as_user(owner_user, lambda: frappe.delete_doc("PARIS Permission Rule", name, ignore_permissions=True))
    frappe.db.commit()


def run():
    from paris_erp import access_control as AC
    from paris_erp import owner as OW
    raw_owner = frappe.db.sql("select value from `tabSingles` where doctype='PARIS Settings' and field='owner_account'")
    st0 = AC._stepup_needed
    rules = []
    try:
        _run(rules)
    finally:
        frappe.db.rollback()
        frappe.set_user("Administrator")
        AC._stepup_needed = lambda: False          # the rules are removed by the owner (with his step-up entered), then the real check comes back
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
        frappe.flags.in_test = False
        frappe.db.commit()
        AC._stepup_needed = st0
        _info("owner setting restored")


def _run(rules):
    from paris_erp import access_control as AC
    from paris_erp import campaigns as CA
    from paris_erp import campaign_logic as CL
    from paris_erp import owner as OW
    from paris_erp.api import pos as P
    frappe.set_user("Administrator")
    AC._stepup_needed = lambda: False          # the owner's step-up code is entered (its refusal is checked in the D-036 block below)
    # ---------------------------------------------------------------- setup
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    walk = make_customer("WALKIN", base)
    WA, WB = make_warehouse("WA"), make_warehouse("WB")
    U = {"mgr_a": make_user("mgra", ["PARIS Cashier", "PARIS Branch Manager"]), "mgr_b": make_user("mgrb", ["PARIS Cashier", "PARIS Branch Manager"]),
         "cashier": make_user("cash", ["PARIS Cashier"]), "sysmgr": make_user("sys", ["System Manager"]), "sales": make_user("sales", ["Sales Manager"]),
         "acc": make_user("acc", ["Accounts Manager"]), "owner_t": make_user("ownr", ["System Manager"])}
    OWNER = OW.owner_account() or "Administrator"
    PA = as_user(OWNER, lambda: make_profile("PA", WA, [U["cashier"], U["mgr_a"]], walk))
    as_user(OWNER, lambda: make_profile("PB", WB, [U["mgr_b"]], walk))
    G1, G2 = make_group("MEN"), make_group("WOMEN")
    I1, I2, IF = make_item("I1", G1), make_item("I2", G2), make_item("IF", G1, price=100, cost=95)
    receive(WA, [(I1, 40), (I2, 10)])
    receive(WA, [(IF, 10)], cost=95)
    OPT_PHONE = phone()
    C = {"c1": make_customer("C1", base), "c2": make_customer("C2", base), "c7": make_customer("C7", base),
         "c3": make_customer("C3 OPTED OUT", base, mobile=OPT_PHONE, opt_out=1), "c4": make_customer("C4 SAME PHONE", base, mobile="+2" + OPT_PHONE),
         "c5": make_customer("C5 LAPSED", base), "w": make_customer("W WOMEN", base),
         "b1": make_customer("B1 BIRTHDAY SOON", base, birthday=str(add_years(add_days(nowdate(), 3), -30))),
         "b2": make_customer("B2 BIRTHDAY LATER", base, birthday=str(add_years(add_days(nowdate(), 20), -30)))}
    history(C["c1"], I1, WA)
    history(C["c2"], I1, WB)
    history(C["c7"], I1, WA)
    history(C["c3"], I1, WA)
    history(C["c4"], I1, WA)
    history(C["c5"], I1, WA, days_ago=40)
    history(C["w"], I2, WA)
    frappe.db.commit()
    open_shift(U["cashier"], PA)
    frappe.db.commit()
    _info(f"branches A={WA} B={WB} owner={'designated' if OW.owner_account() else 'Administrator'} mode={AC.mode()}")

    def save(user, **values):
        return as_user(user, lambda: CA.save_campaign(json.dumps(values)))

    def eid(**kw):
        v = {"title": f"TEST F28 Eid {TAG}", "occasion": "Eid al-Fitr", "seg_item_group": G1, "discount_code": f"EID{TAG}".upper(), "discount_percent": 10,
             "max_uses_per_customer": 1, "max_uses_total": 1, "valid_from": nowdate(), "valid_until": str(add_days(nowdate(), 10)),
             "starts_on": nowdate(), "ends_on": str(add_days(nowdate(), 10))}
        v.update(kw)
        return v

    def sell(user, customer, code=None, item=None, inv_disc=0, pay=90):
        p = {"client_uuid": str(uuid.uuid4()), "pos_profile": PA, "items": [{"item_code": item or I1, "qty": 1, "discount_percentage": 0}],
             "payments": [{"mode_of_payment": "Cash", "amount": pay}], "discount_percentage": inv_disc}
        if customer:
            p["customer"] = customer
        if code:
            p["campaign_code"] = code
        return as_user(user, lambda: P.submit_invoice(json.dumps(p)))

    # ---------------------------------------------------------------- who prepares
    scr = as_user(OWNER, lambda: CA.screen())
    check("owner_screen_lists_occasions_in_arabic", lambda: (scr["owner"] == 1 and any(o["value"] == "Eid al-Fitr" and o["ar"] == "عيد الفطر" for o in scr["occasions"]),
                                                             str(scr["occasions"][:2])))
    check("system_manager_cannot_prepare", lambda: refused(lambda: save(U["sysmgr"], **eid(discount_code=None, discount_percent=0, title="x"))))
    check("sales_manager_cannot_prepare_by_default", lambda: refused(lambda: save(U["sales"], **eid(discount_code=None, discount_percent=0)), "NOT_ALLOWED"))
    check("cashier_cannot_read_campaigns", lambda: as_user(U["cashier"], lambda: refused(lambda: CA.screen())))
    rules.append(rule(OWNER, U["sales"], "CAMP-PREPARE", "Grant"))
    SD = save(U["sales"], **eid(title=f"TEST F28 sales draft {TAG}", discount_code=f"SAL{TAG}".upper()))
    check("granted_preparer_saves_a_draft", lambda: (SD["status"] == "Draft", str(SD)))
    pv = as_user(U["sales"], lambda: CA.preview(SD["name"]))
    check("preparer_preview_shows_counts_not_names", lambda: ("(اسم العميل)" in pv["sample"] and "TEST F28 C" not in pv["sample"] and pv["count"] >= 1, pv["sample"][:80]))
    check("preparer_cannot_approve", lambda: refused(lambda: as_user(U["sales"], lambda: CA.approve(SD["name"], pv["fingerprint"])), "OWNER_STEPUP"))
    check("preparer_cannot_queue", lambda: refused(lambda: as_user(U["sales"], lambda: CA.queue_messages(SD["name"])), "OWNER_STEPUP"))
    check("template_format_trick_refused", lambda: raises(lambda: save(OWNER, **eid(title="t", discount_code=f"TRK{TAG}".upper(), template="يا {name.__class__}")),
                                                          "BAD_PAYLOAD"))
    check("duplicate_code_refused", lambda: raises(lambda: save(OWNER, **eid(title="dup", discount_code=f"SAL{TAG}".upper())), "DUPLICATE"))
    frappe.db.rollback()
    # ---------------------------------------------------------------- the owner's Eid campaign
    E = save(OWNER, **eid())["name"]
    frappe.db.commit()
    check("new_campaign_gets_the_default_arabic_text", lambda: ("{code}" in frappe.db.get_value(DT, E, "template"), frappe.db.get_value(DT, E, "template")[:60]))
    pv = as_user(OWNER, lambda: CA.preview(E))
    check("segment_category_and_opt_out", lambda: (pv["count"] == 4 and pv["left_out"].get("opted_out", 0) >= 1 and pv["left_out"].get("phone_opted_out", 0) >= 1,
                                                    str({k: pv[k] for k in ("count", "left_out", "by_branch")})))
    check("approve_needs_the_previewed_fingerprint", lambda: raises(lambda: as_user(OWNER, lambda: CA.approve(E, "0" * 64)), "CAMPAIGN_CHANGED"))
    check("owner_approves", lambda: as_user(OWNER, lambda: CA.approve(E, pv["fingerprint"]))["status"] == "Approved")
    frappe.db.commit()
    check("approved_campaign_not_edited", lambda: refused(lambda: save(OWNER, name=E, template="يا {name} جديد"), "CAMPAIGN_LOCKED"))
    check("approved_segment_not_changed", lambda: refused(lambda: save(OWNER, name=E, seg_item_group=G2), "CAMPAIGN_LOCKED"))
    check("status_direct_write_refused", lambda: refused(lambda: frappe.client.set_value(DT, E, "status", "Queued"), "CAMPAIGN_LOCKED"))
    check("code_direct_write_refused", lambda: refused(lambda: frappe.client.set_value(DT, E, "discount_percent", 40), "CAMPAIGN_LOCKED"))
    frappe.db.rollback()
    check("reopen_needs_a_reason", lambda: raises(lambda: as_user(OWNER, lambda: CA.reopen(E, "x")), "BAD_PAYLOAD"))
    check("owner_reopens_before_queueing", lambda: as_user(OWNER, lambda: CA.reopen(E, f"TEST F28 {TAG} change the date"))["status"] == "Draft")
    save(OWNER, name=E, ends_on=str(add_days(nowdate(), 12)))
    check("old_fingerprint_dead_after_edit", lambda: raises(lambda: as_user(OWNER, lambda: CA.approve(E, pv["fingerprint"])), "CAMPAIGN_CHANGED"))
    pv = as_user(OWNER, lambda: CA.preview(E))
    as_user(OWNER, lambda: CA.approve(E, pv["fingerprint"]))
    frappe.db.commit()
    check("code_not_live_before_queueing", lambda: raises(lambda: sell(U["cashier"], C["c2"], code=f"EID{TAG}".upper()), "CODE_UNKNOWN"))
    frappe.db.rollback()
    # ---------------------------------------------------------------- queueing
    check("non_owner_cannot_queue", lambda: refused(lambda: as_user(U["sysmgr"], lambda: CA.queue_messages(E))))
    q = as_user(OWNER, lambda: CA.queue_messages(E))
    frappe.db.commit()
    msgs = frappe.get_all(PWA, filters={"paris_campaign": E}, fields=["name", "status", "phone", "paris_campaign_customer", "message"])
    got = {m.paris_campaign_customer for m in msgs}
    check("queued_pending_only", lambda: (q["queued"] == 4 and len(msgs) == 4 and {m.status for m in msgs} == {"Pending"}, f"{q} {[m.status for m in msgs]}"))
    check("queued_the_segment", lambda: (got == {C["c1"], C["c2"], C["c7"], C["c5"]}, str(got)))
    check("opted_out_customer_gets_no_message", lambda: (C["c3"] not in got and not frappe.get_all(PWA, filters={"phone": OPT_PHONE, "paris_campaign": E}), ""))
    check("same_phone_as_opted_out_gets_no_message", lambda: (C["c4"] not in got, ""))
    check("message_text_rendered", lambda: (lambda m: (f"EID{TAG}".upper() in m.message and "TEST F28 C2" in m.message and "{" not in m.message, m.message[:90]))(
        [m for m in msgs if m.paris_campaign_customer == C["c2"]][0]))
    # D-110 (Michael, 13 Dec): every customer is reached until he says stop, so every queued message tells him how to stop.
    check("d110_every_queued_message_ends_with_the_stop_line", lambda: (all((m.message or "").endswith(CL.STOP_LINE) for m in msgs) and bool(msgs),
                                                                         str([(m.message or "")[-40:] for m in msgs][:2])))
    check("queue_again_refused", lambda: raises(lambda: as_user(OWNER, lambda: CA.queue_messages(E)), "CAMPAIGN_STATE"))
    def forced_rerun():
        frappe.db.set_value(DT, E, "status", "Approved", update_modified=False)          # an attacker with database access re-opens the run
        r = as_user(OWNER, lambda: CA.queue_messages(E))
        n = frappe.db.count(PWA, {"paris_campaign": E})
        return r["queued"] == 0 and n == 4 and frappe.db.count(REC, {"campaign": E}) == 4, f"{r} messages={n}"
    check("forced_rerun_queues_nobody_twice", forced_rerun)
    frappe.db.commit()
    check("recipient_rows_unique_in_the_database", lambda: raises(lambda: frappe.db.sql(
        "insert into `tabPARIS Campaign Recipient` (name, campaign, customer, unique_key, creation, modified) values (%s, %s, %s, %s, now(), now())",
        (f"x{TAG}", E, C["c1"], f"{E}::{C['c1']}")), "Duplicate"))
    frappe.db.rollback()
    check("queued_segment_not_changed", lambda: refused(lambda: save(OWNER, name=E, seg_item_group=G2), "CAMPAIGN_LOCKED"))
    # ---------------------------------------------------------------- rows and messages are locked
    m1 = [m for m in msgs if m.paris_campaign_customer == C["c1"]][0].name
    r1 = frappe.db.get_value(REC, {"campaign": E, "customer": C["c1"]}, "name")
    check("message_phone_locked", lambda: refused(lambda: frappe.client.set_value(PWA, m1, "phone", OPT_PHONE), "CAMPAIGN_LOCKED"))
    check("message_never_deleted", lambda: refused(lambda: frappe.delete_doc(PWA, m1), "CAMPAIGN_LOCKED"))
    check("message_forged_by_hand_refused", lambda: refused(lambda: frappe.get_doc({"doctype": PWA, "status": "Pending", "phone": OPT_PHONE, "message": "x",
                                                                                     "paris_campaign": E, "paris_campaign_customer": C["c3"]}).insert(ignore_permissions=True),
                                                           "CAMPAIGN_LOCKED"))
    check("recipient_customer_locked", lambda: refused(lambda: frappe.client.set_value(REC, r1, "customer", C["c3"]), "CAMPAIGN_LOCKED"))
    check("recipient_never_deleted", lambda: refused(lambda: frappe.delete_doc(REC, r1), "CAMPAIGN_LOCKED"))
    check("recipient_by_hand_refused", lambda: refused(lambda: frappe.get_doc({"doctype": REC, "campaign": E, "customer": C["c3"], "unique_key": f"hand{TAG}"}).insert(
        ignore_permissions=True), "CAMPAIGN_LOCKED"))
    check("queued_campaign_never_deleted", lambda: refused(lambda: frappe.delete_doc(DT, E), "CAMPAIGN_LOCKED"))
    frappe.db.rollback()
    # ---------------------------------------------------------------- opt-out after queueing
    check("cashier_ticks_opt_out", lambda: as_user(U["cashier"], lambda: CA.set_opt_out(C["c1"], 1))["opted_out"] == 1)
    frappe.db.commit()
    check("opt_out_withdraws_the_pending_message", lambda: (frappe.db.get_value(PWA, m1, ["status", "error"]) == ("Failed", "OPTED_OUT: the customer asked not to get offers")
                                                            and frappe.db.get_value(REC, r1, "status") == "Opted Out", str(frappe.db.get_value(PWA, m1, ["status", "error"]))))
    def back_to_pending():
        d = frappe.get_doc(PWA, m1)
        d.status = "Pending"
        d.save(ignore_permissions=True)
    check("opted_out_message_never_set_back_to_pending", lambda: refused(back_to_pending, "CAMPAIGN_LOCKED"))
    check("cashier_cannot_clear_opt_out", lambda: refused(lambda: as_user(U["cashier"], lambda: CA.set_opt_out(C["c1"], 0, "TEST customer asked again")), "NOT_ALLOWED"))
    check("manager_cannot_clear_opt_out", lambda: refused(lambda: as_user(U["mgr_a"], lambda: CA.set_opt_out(C["c1"], 0, "TEST customer asked again")), "NOT_ALLOWED"))
    def desk_clear():
        d = frappe.get_doc("Customer", C["c1"])
        d.paris_marketing_opt_out = 0
        d.save()
    check("desk_edit_cannot_clear_opt_out", lambda: as_user(U["mgr_a"], lambda: refused(desk_clear, "NOT_ALLOWED")))
    frappe.db.rollback()
    check("opted_out_customer_stays_withdrawn_after_refusals", lambda: frappe.db.get_value(PWA, m1, "status") == "Failed")
    # ---------------------------------------------------------------- branch scope of the customers
    def rows_seen(user):
        def go():
            try:
                return {r.customer for r in frappe.get_list(REC, filters={"campaign": E}, fields=["customer"])}
            except frappe.PermissionError:
                return set()                   # no read right on the rows at all (the cashier): nothing seen
        return as_user(user, go)
    check("manager_without_grant_sees_no_customer", lambda: (rows_seen(U["mgr_a"]) == set(), ""))
    check("manager_without_grant_no_report", lambda: as_user(U["mgr_a"], lambda: refused(lambda: CA.campaign_report(E))))
    rules.append(rule(OWNER, U["mgr_a"], "CAMP-VIEW-BRANCH", "Grant"))
    rules.append(rule(OWNER, U["mgr_a"], "CAMP-VIEW-BRANCH", "Grant", branch=WB))
    seen = rows_seen(U["mgr_a"])
    check("granted_manager_sees_his_branch_customers_only", lambda: (seen == {C["c1"], C["c7"], C["c5"]}, str(seen)))
    r2 = frappe.db.get_value(REC, {"campaign": E, "customer": C["c2"]}, "name")
    check("granted_manager_cannot_open_other_branch_row", lambda: as_user(U["mgr_a"], lambda: refused(lambda: frappe.client.get(REC, r2))))
    check("rule_for_another_branch_opens_nothing", lambda: (C["c2"] not in seen, ""))
    check("other_branch_manager_sees_nothing", lambda: (rows_seen(U["mgr_b"]) == set(), ""))
    check("cashier_sees_no_customer", lambda: (rows_seen(U["cashier"]) == set(), ""))
    def pwa_seen(user):
        def go():
            try:
                return frappe.get_list(PWA, filters={"paris_campaign": E}, pluck="name")
            except frappe.PermissionError:
                return []
        return as_user(user, go)
    check("granted_manager_cannot_read_campaign_messages", lambda: (pwa_seen(U["mgr_a"]) == [], ""))
    check("accountant_cannot_read_campaign_messages", lambda: (pwa_seen(U["acc"]) == [], ""))
    check("sales_manager_cannot_read_campaign_messages", lambda: (pwa_seen(U["sales"]) == [], ""))
    check("accountant_cannot_open_a_campaign_message", lambda: as_user(U["acc"], lambda: refused(lambda: frappe.client.get(PWA, m1))))
    check("owner_reads_campaign_messages_positive", lambda: len(pwa_seen(OWNER)) == 4)
    check("no_export_of_customers", lambda: (not frappe.has_permission(REC, "export", user=U["mgr_a"]) and not frappe.has_permission(DT, "export", user=U["sales"]), ""))
    check("no_print_of_customers", lambda: (not as_user(U["mgr_a"], lambda: frappe.has_permission(REC, "print", doc=frappe.get_doc(REC, r1))), ""))
    check("share_of_a_campaign_refused", lambda: refused(lambda: frappe.share.add(DT, E, U["cashier"]), "CAMPAIGN_LOCKED"))
    check("share_of_a_recipient_refused", lambda: refused(lambda: frappe.share.add(REC, r1, U["cashier"]), "CAMPAIGN_LOCKED"))
    check("share_of_a_campaign_message_refused", lambda: refused(lambda: frappe.share.add(PWA, m1, U["cashier"]), "CAMPAIGN_LOCKED"))
    frappe.db.rollback()

    # ---------------------------------------------------------------- the code at the till
    CODE = f"EID{TAG}".upper()
    check("code_refused_for_walk_in", lambda: raises(lambda: sell(U["cashier"], None, CODE), "CODE_NEEDS_CUSTOMER"))
    frappe.db.rollback()
    check("code_refused_for_customer_not_reached", lambda: raises(lambda: sell(U["cashier"], C["w"], CODE), "CODE_NOT_FOR_CUSTOMER"))
    frappe.db.rollback()
    check("code_refused_for_opted_out_not_reached", lambda: raises(lambda: sell(U["cashier"], C["c3"], CODE), "CODE_NOT_FOR_CUSTOMER"))
    frappe.db.rollback()
    check("code_not_added_to_another_discount", lambda: raises(lambda: sell(U["cashier"], C["c2"], CODE, inv_disc=5, pay=85), "CODE_WITH_OTHER_DISCOUNT"))
    frappe.db.rollback()
    check("code_never_below_the_floor", lambda: raises(lambda: sell(U["cashier"], C["c2"], CODE, item=IF), "CODE_BELOW_FLOOR"))
    frappe.db.rollback()
    check("unknown_code_refused", lambda: raises(lambda: sell(U["cashier"], C["c2"], "NOPE" + TAG.upper()), "CODE_UNKNOWN"))
    frappe.db.rollback()
    # X28 (D-072 reason): since F37 (D-091) the invoice discount is folded into each line's net price and the ERPNext document discount
    # (additional_discount_percentage) is always 0 (F37's own check invoice_discount_is_no_erpnext_document_discount). The old second condition
    # (additional_discount_percentage == 10) could therefore never hold on the merged branch; it is replaced by the same proof in F37's form: the
    # line's invoice-discount share is 10 and its net price 90, the customer owes 90 and nothing is left unpaid. The sale itself now runs inside a
    # check (a refusal such as the merge defect's CREDIT_LIMIT was a script crash that hid every check after it).
    try:
        r = sell(U["cashier"], C["c2"], CODE.lower())
        frappe.db.commit()
        inv = frappe.get_doc("Sales Invoice", r["invoice"])
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _out("code_gives_the_approved_discount", False, "sale refused: " + _err(e))
        inv = None                              # the checks that read this sale fail below; the script goes on to the X28 block
    if inv is not None:
        check("code_gives_the_approved_discount", lambda: (flt(inv.grand_total) == 90 and flt(inv.outstanding_amount) == 0
                                                       and [flt(x.paris_invoice_discount_share) for x in inv.items] == [10] and [flt(x.rate) for x in inv.items] == [90],
                                                       f"grand={inv.grand_total} outstanding={inv.outstanding_amount} share={[x.paris_invoice_discount_share for x in inv.items]} "
                                                       f"rate={[x.rate for x in inv.items]}"))
    check("code_use_recorded", lambda: frappe.db.get_value(RED, {"sales_invoice": inv.name}, "customer") == C["c2"])
    check("code_second_use_by_same_customer_refused", lambda: raises(lambda: sell(U["cashier"], C["c2"], CODE), "CODE_USED_UP_CUSTOMER"))
    frappe.db.rollback()
    check("code_total_limit_refused", lambda: raises(lambda: sell(U["cashier"], C["c7"], CODE), "CODE_USED_UP"))
    frappe.db.rollback()
    check("redemption_row_locked", lambda: refused(lambda: frappe.client.set_value(RED, frappe.db.get_value(RED, {"sales_invoice": inv.name}), "customer", C["c7"]),
                                                   "CAMPAIGN_LOCKED"))
    frappe.db.rollback()
    # ---------------------------------------------------------------- the report
    rep = as_user(OWNER, lambda: CA.campaign_report(E))
    check("report_reached_vs_bought", lambda: (rep["total"]["reached"] == 3 and rep["total"]["bought"] == 1 and rep["total"]["used_code"] == 1
                                               and rep["total"]["sales"] > 0, str(rep["total"])))
    mrep = as_user(U["mgr_a"], lambda: CA.campaign_report(E))
    check("granted_manager_report_his_branch_without_sales", lambda: ({b["branch"] for b in mrep["branches"]} == {WA} and "sales" not in mrep["total"]
                                                                     and mrep["total"]["reached"] == 2, str(mrep["total"])))
    # ---------------------------------------------------------------- win-back (DM-35) and birthdays
    WBK = save(OWNER, title=f"TEST F28 winback {TAG}", occasion="Win-back", seg_item_group=G1, discount_code=f"WB{TAG}".upper(), discount_percent=15,
               max_uses_per_customer=1, max_uses_total=0, valid_from=nowdate(), valid_until=str(add_days(nowdate(), 14)), starts_on=nowdate(),
               ends_on=str(add_days(nowdate(), 14)))["name"]
    check("win_back_defaults_to_four_weeks", lambda: frappe.db.get_value(DT, WBK, "seg_lapsed_weeks") == 4)
    pvw = as_user(OWNER, lambda: CA.preview(WBK))
    as_user(OWNER, lambda: CA.approve(WBK, pvw["fingerprint"]))
    as_user(OWNER, lambda: CA.queue_messages(WBK))
    check("win_back_reaches_the_lapsed_only", lambda: (set(frappe.get_all(REC, filters={"campaign": WBK}, pluck="customer")) == {C["c5"]},
                                                       str(frappe.get_all(REC, filters={"campaign": WBK}, pluck="customer"))))
    BD = save(OWNER, title=f"TEST F28 birthday {TAG}", occasion="Birthday", seg_birthday_days=7, starts_on=nowdate(), ends_on=str(add_days(nowdate(), 7)),
              template="كل سنة وانت طيب يا {name}")["name"]
    pvb = as_user(OWNER, lambda: CA.preview(BD))
    as_user(OWNER, lambda: CA.approve(BD, pvb["fingerprint"]))
    as_user(OWNER, lambda: CA.queue_messages(BD))
    bset = set(frappe.get_all(REC, filters={"campaign": BD}, pluck="customer"))
    check("birthday_reaches_the_recorded_birthdays_within_days", lambda: (C["b1"] in bset and C["b2"] not in bset and C["c1"] not in bset, str(len(bset))))
    frappe.db.commit()
    # ---------------------------------------------------------------- opt-in is the owner's, with a reason; ask decision
    check("owner_clears_opt_out_with_reason", lambda: as_user(OWNER, lambda: CA.set_opt_out(C["c1"], 0, f"TEST F28 {TAG} asked again in the shop"))["opted_out"] == 0)
    check("opt_in_does_not_requeue_anything", lambda: frappe.db.get_value(PWA, m1, "status") == "Failed")
    frappe.db.commit()
    rules.append(rule(OWNER, U["mgr_b"], "CAMP-PREPARE", "Ask"))
    frappe.flags.in_test = True
    check("ask_rule_refuses_with_ask_owner", lambda: refused(lambda: save(U["mgr_b"], **eid(title="ask", discount_code=f"ASK{TAG}".upper())), "ASK_OWNER"))
    frappe.flags.in_test = False
    frappe.db.rollback()
    # ---------------------------------------------------------------- closing
    as_user(OWNER, lambda: CA.close(WBK))
    frappe.db.commit()
    check("closed_campaign_code_dead", lambda: raises(lambda: sell(U["cashier"], C["c5"], f"WB{TAG}".upper(), pay=85), "CODE_UNKNOWN"))
    frappe.db.rollback()
    # ---------------------------------------------------------------- X28: the campaign code goes through F37's discount plan
    x28(U, OWNER, PA, WA, WB, base, save, rules)
    # ---------------------------------------------------------------- D-036 and step-up with an owner designated
    had_owner = OW.owner_account()
    if not had_owner:
        frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
    OWN = OW.owner_account()
    check("d036_owner_designated_for_this_block", lambda: bool(OWN))
    check("d036_system_manager_sees_no_campaign", lambda: (as_user(U["sysmgr"], lambda: frappe.get_list(DT, filters={"name": E})) == [], ""))
    check("d036_system_manager_refused_report", lambda: as_user(U["sysmgr"], lambda: refused(lambda: CA.campaign_report(E))))
    rules.append(rule(OWN, U["sysmgr"], "CAMP-PREPARE", "Grant"))
    check("d036_system_manager_granted_still_out", lambda: as_user(U["sysmgr"], lambda: refused(lambda: CA.screen())))
    check("d036_administrator_refused_on_every_route", lambda: refused(lambda: CA.refuse_request("Administrator", "/api/resource/PARIS Campaign Recipient", {}),
                                                                       "COMPANY_FIGURES"))
    check("d036_administrator_refused_report_method", lambda: refused(lambda: CA.refuse_request("Administrator", "/api/method/paris_erp.campaigns.campaign_report",
                                                                                                {"name": E}), "COMPANY_FIGURES"))
    check("d036_administrator_campaign_messages_hidden", lambda: (frappe.get_list(PWA, filters={"paris_campaign": E}) == [], ""))
    check("d036_owner_not_refused_positive", lambda: (CA.refuse_request(OWN, "/api/resource/PARIS Campaign Recipient", {}) is None, ""))
    check("d036_owner_reads_report_positive", lambda: as_user(OWN, lambda: CA.campaign_report(E))["total"]["reached"] == 3)
    if AC.mode() == "enforce":
        AC._stepup_needed = lambda: True
        X = save(OWN, **eid(title=f"TEST F28 stepup {TAG}", discount_code=f"STP{TAG}".upper()))["name"]
        fpx = as_user(OWN, lambda: CA.preview(X))["fingerprint"]
        check("owner_approval_needs_stepup", lambda: as_user(OWN, lambda: refused(lambda: CA.approve(X, fpx), "STEP_UP_REQUIRED")))
        AC._stepup_needed = lambda: False
        check("owner_with_stepup_approves_positive", lambda: as_user(OWN, lambda: CA.approve(X, fpx))["status"] == "Approved")
    else:
        _info(f"access guard mode {AC.mode()}: the step-up refusal is checked only in enforce mode (CI runs enforce)")
    frappe.db.rollback()


def x28(U, OWNER, PA, WA, WB, base, save, rules):
    """X28 (merge defect, money): the code's percent reaches the invoice through F37's plan; D-122 (owner, 16 Dec 2026): the campaign's own percent
    is not measured against the cashier's cap, any other discount on the sale keeps every F37 cap, the floor still holds; a typed discount and a code
    never stack; an unknown / expired / other campaign's code gives no discount and its refusal names no campaign, no other customer, no figures."""
    from paris_erp import discounts as DS
    from paris_erp.api import pos as P
    G3 = make_group("X28")
    I3 = make_item("X3", G3)
    receive(WA, [(I3, 30)])
    X = {"x1": make_customer("X1", base), "x2": make_customer("X2", base), "x8": make_customer("X8 BRANCH B", base)}
    history(X["x1"], I3, WA)
    history(X["x2"], I3, WA)
    history(X["x8"], I3, WB)
    R1 = as_user(OWNER, lambda: frappe.get_doc({"doctype": "PARIS Discount Reason", "reason_name": f"TEST X28 campaign above cap {TAG}"}).insert(
        ignore_permissions=True).name)
    frappe.db.commit()

    def camp(key, pct, **kw):
        v = {"title": f"TEST X28 {key} {TAG}", "occasion": "Eid al-Fitr", "seg_item_group": G3, "discount_code": f"{key}{TAG}".upper(), "discount_percent": pct,
             "max_uses_per_customer": 20, "max_uses_total": 0, "valid_from": nowdate(), "valid_until": str(add_days(nowdate(), 10)),
             "starts_on": nowdate(), "ends_on": str(add_days(nowdate(), 10))}
        v.update(kw)
        n = save(OWNER, **v)["name"]
        fp = as_user(OWNER, lambda: CA_preview(n))["fingerprint"]
        as_user(OWNER, lambda: CA_approve(n, fp))
        as_user(OWNER, lambda: CA_queue(n))
        frappe.db.commit()
        return n, f"{key}{TAG}".upper()

    from paris_erp import campaigns as CA
    CA_preview, CA_approve, CA_queue = CA.preview, CA.approve, CA.queue_messages
    XS, XS_CODE = camp("XS", 10)                     # within the cashier's cap (15 %)
    XB, XB_CODE = camp("XB", 20)                     # above the cashier's cap (15 %), within the manager's (25 %)
    XW, XW_CODE = camp("XW", 10, seg_branch=WB)      # a campaign for branch B's customers only
    recips = {n: set(frappe.get_all(REC, filters={"campaign": n}, pluck="customer")) for n in (XS, XB, XW)}
    check("x28_fixture_recipients", lambda: (recips[XS] == set(X.values()) and recips[XB] == set(X.values()) and recips[XW] == {X["x8"]},
                                             str({k: len(v) for k, v in recips.items()})))

    def pay(p, amount):
        p["payments"] = [{"mode_of_payment": "Cash", "amount": amount}]
        return p

    def sale(customer, code=None, items=None, amount=100, **extra):
        p = {"client_uuid": str(uuid.uuid4()), "pos_profile": PA, "customer": customer,
             "items": items or [{"item_code": I3, "qty": 1, "discount_percentage": 0}]}
        if code:
            p["campaign_code"] = code
        p.update(extra)
        return pay(p, amount)

    def sell_p(user, p):
        return as_user(user, lambda: P.submit_invoice(json.dumps(p)))

    def sold(user, p):
        r = sell_p(user, p)
        frappe.db.commit()
        return frappe.get_doc("Sales Invoice", r["invoice"])

    def code_of(fn):
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            m = str(e)
            return (m.split("]")[0].lstrip("[").split("[")[-1] if "[" in m else type(e).__name__), m
        return None, "not refused"

    # (a) a valid code's percent reaches the invoice: the customer owes 90 for a 100 sale with a 10 % code, paid in full, nothing outstanding
    def a_valid():
        d = sold(U["cashier"], sale(X["x1"], XS_CODE, amount=90))
        return (flt(d.grand_total) == 90 and flt(d.outstanding_amount) == 0 and flt(d.items[0].rate) == 90
                and flt(d.items[0].paris_invoice_discount_share) == 10 and not d.paris_discount_approval,
                f"grand={d.grand_total} outstanding={d.outstanding_amount} rate={d.items[0].rate} share={d.items[0].paris_invoice_discount_share}")
    ok_a = check("x28_code_percent_reaches_the_invoice", a_valid)
    if ok_a:
        inv_a = frappe.get_all("Sales Invoice", filters={"customer": X["x1"], "docstatus": 1, "is_pos": 1}, pluck="name", order_by="creation desc", limit=1)[0]
        check("x28_code_redemption_records_the_given_discount", lambda: (flt(frappe.db.get_value(RED, {"sales_invoice": inv_a}, "discount_amount")) == 10,
                                                                         str(frappe.db.get_value(RED, {"sales_invoice": inv_a}, ["campaign", "discount_amount"]))))
    else:
        _out("x28_code_redemption_records_the_given_discount", False, "no sale to read (x28_code_percent_reaches_the_invoice failed)")
    from erpnext.selling.doctype.customer.customer import get_customer_outstanding
    ob = flt(get_customer_outstanding(X["x1"], COMPANY))
    short = code_of(lambda: sell_p(U["cashier"], sale(X["x1"], XS_CODE, amount=80)))      # 80 paid for a total of 90: 10 would be on credit (no limit)
    frappe.db.rollback()
    check("x28_code_short_payment_owes_the_discounted_rest", lambda: (short[0] == "CREDIT_LIMIT" and f"would owe {ob + 10:g})" in short[1], f"before={ob:g} " + short[1][:160]))

    # (b) D-122 (owner, 16 Dec 2026, option A): the campaign's percent is owner-approved, so it is NOT measured against the cashier's discount cap
    # (F37); every F28 condition, the price floor and every F37 cap of any OTHER discount on the same sale stay, all on the server.
    # D-072 reason: X28 first encoded the stricter path while the owner had not decided (x28_code_above_cashier_cap_takes_the_stricter_path,
    # x28_code_above_cap_reason_text_does_not_lift_it, x28_code_above_cap_with_manager_pin_applied_positive and the old fixture of
    # x28_line_discount_plus_code_capped_by_the_plan measured the code's own percent against the cap). Michael decided D-122 on 16 Dec 2026 18:43
    # Cairo; those checks are replaced by the D-122 checks below. Nothing else is weakened: the manual-percent control, the extra discount's cap,
    # the floor, offline, no stacking, scope and no-use-on-refusal checks are kept or added, each with its positive control.
    manual = code_of(lambda: sell_p(U["cashier"], sale(X["x2"], None, amount=80, discount_percentage=20)))
    frappe.db.rollback()
    check("x28_manual_percent_above_cashier_cap_refused_control", lambda: (manual[0] == "DISCOUNT_OVER_LIMIT", manual[1][:160]))

    def b_accepted():
        d = sold(U["cashier"], sale(X["x2"], XB_CODE, amount=80))        # 20 % code, cashier's cap 15 %: no PIN, no request, no reason text
        red = frappe.get_all(RED, filters={"sales_invoice": d.name}, fields=["campaign", "customer", "discount_amount"])
        return (flt(d.grand_total) == 80 and flt(d.outstanding_amount) == 0 and flt(d.items[0].rate) == 80
                and flt(d.items[0].paris_invoice_discount_share) == 20 and not d.paris_discount_approval
                and len(red) == 1 and red[0].campaign == XB and red[0].customer == X["x2"] and flt(red[0].discount_amount) == 20,
                f"grand={d.grand_total} outstanding={d.outstanding_amount} approval={d.paris_discount_approval} red={[tuple(r.values()) for r in red]}")
    check("x28_code_above_cashier_cap_accepted_by_owner_campaign", b_accepted)

    # the extra (non-campaign) line discount keeps every F37 cap: 16 % is above the cashier's 15 % (within the manager's 25 %)
    as_user(U["mgr_a"], lambda: DS.set_approval_pin("4826", PASSWORDS[U["mgr_a"]]))
    frappe.db.commit()
    PINA = {"user": U["mgr_a"], "pin": "4826"}
    extra = [{"item_code": I3, "qty": 1, "discount_percentage": 16}]
    red_xb = frappe.db.count(RED, {"campaign": XB})
    no_pin = code_of(lambda: sell_p(U["cashier"], sale(X["x2"], XB_CODE, amount=67.2, items=extra)))
    frappe.db.rollback()
    reason_only = code_of(lambda: sell_p(U["cashier"], sale(X["x2"], XB_CODE, amount=67.2, items=extra,
                                                            discount_reason="TEST X28 the customer has the campaign code and asks for more")))
    frappe.db.rollback()
    check("x28_code_plus_extra_line_discount_above_cap_needs_approval", lambda: (
        no_pin[0] == "DISCOUNT_OVER_LIMIT" and "line discount 16.00%" in no_pin[1] and "invoice discount" not in no_pin[1]
        and "total discount" not in no_pin[1] and reason_only[0] == "DISCOUNT_OVER_LIMIT", f"{no_pin[1][:160]} | reason: {reason_only[0]}"))
    check("x28_code_above_cap_never_used_up_by_a_refusal", lambda: (frappe.db.count(RED, {"campaign": XB}) == red_xb,
                                                                    f"{red_xb} -> {frappe.db.count(RED, {'campaign': XB})}"))

    def b_pin():
        # positive control: the manager's PIN approves the extra 16 %; his own cap (25 %) measures the extra discount only, not the code's 20 %
        d = sold(U["cashier"], sale(X["x2"], XB_CODE, amount=67.2, items=extra, approval_pin=PINA, discount_reason_code=R1))
        return (flt(d.grand_total) == 67.2 and flt(d.outstanding_amount) == 0 and bool(d.paris_discount_approval) and d.paris_discount_approved_by == U["mgr_a"]
                and flt(frappe.db.get_value(RED, {"campaign": XB, "sales_invoice": d.name}, "discount_amount")) == 16.8,
                f"grand={d.grand_total} approval={d.paris_discount_approval} by={d.paris_discount_approved_by}")
    check("x28_code_plus_extra_line_discount_with_manager_pin_positive", b_pin)

    def b_not_blocked():
        # the code part is not blocked by the cap: a 10 % line discount (within the cashier's 15 %) + the 20 % code = 28 % in all, above even the
        # manager's 25 %, is applied with no approval (only the line discount is measured against the caps)
        d = sold(U["cashier"], sale(X["x2"], XB_CODE, amount=72, items=[{"item_code": I3, "qty": 1, "discount_percentage": 10}]))
        return (flt(d.grand_total) == 72 and flt(d.outstanding_amount) == 0 and not d.paris_discount_approval
                and flt(frappe.db.get_value(RED, {"campaign": XB, "sales_invoice": d.name}, "discount_amount")) == 18,
                f"grand={d.grand_total} approval={d.paris_discount_approval}")
    check("x28_code_plus_line_discount_within_cap_not_blocked_by_the_code", b_not_blocked)

    # positive control: a code within the cap is applied with no approval (x28_code_percent_reaches_the_invoice above, and again for x2)
    def b_within():
        d = sold(U["cashier"], sale(X["x2"], XS_CODE, amount=90))
        return flt(d.grand_total) == 90 and not d.paris_discount_approval, f"grand={d.grand_total} approval={d.paris_discount_approval}"
    check("x28_code_within_cap_no_approval_positive", b_within)

    # the price floor still holds for a code (D-122: never below the floor; the floor needs the owner): XF costs 95, the floor is the cost
    XF = make_item("XF", G3, price=100, cost=95)
    receive(WA, [(XF, 5)], cost=95)
    frappe.db.commit()
    red_xs = frappe.db.count(RED, {"campaign": XS})
    inv_x2 = frappe.db.count("Sales Invoice", {"customer": X["x2"]})
    floor_items = [{"item_code": XF, "qty": 1, "discount_percentage": 0}]
    below = code_of(lambda: sell_p(U["cashier"], sale(X["x2"], XS_CODE, amount=90, items=floor_items)))
    frappe.db.rollback()
    below_pin = code_of(lambda: sell_p(U["cashier"], sale(X["x2"], XS_CODE, amount=90, items=floor_items, approval_pin=PINA, discount_reason_code=R1)))
    frappe.db.rollback()
    check("x28_code_below_price_floor_refused", lambda: (
        below[0] == "CODE_BELOW_FLOOR" and frappe.db.count(RED, {"campaign": XS}) == red_xs and frappe.db.count("Sales Invoice", {"customer": X["x2"]}) == inv_x2
        and "95" not in below[1], f"{below[1][:160]} red {red_xs}->{frappe.db.count(RED, {'campaign': XS})}"))
    check("x28_code_below_floor_manager_pin_does_not_lift_it", lambda: (below_pin[0] in ("CODE_BELOW_FLOOR", "DISCOUNT_BELOW_FLOOR"), below_pin[1][:160]))
    check("x28_floor_item_without_code_sells_positive", lambda: (lambda d: (flt(d.grand_total) == 100 and not d.paris_discount_approval, f"grand={d.grand_total}"))(
        sold(U["cashier"], sale(X["x2"], None, amount=100, items=floor_items))))

    # offline: a code is never taken offline (and never reaches the plan there)
    def off():
        p = sale(X["x2"], XS_CODE, amount=90, offline=1, offline_created_at=frappe.utils.now())
        res = as_user(U["cashier"], lambda: P.sync_offline(json.dumps([p])))["results"][0]
        frappe.db.rollback()
        return res["status"] == "review" and res.get("code") == "CODE_OFFLINE", str(res)[:160]
    check("x28_code_offline_refused", off)

    # (c) a typed invoice discount and a code never stack; a line discount + the code: the line discount stays inside the F37 caps
    check("x28_typed_percent_plus_code_refused", lambda: (code_of(lambda: sell_p(U["cashier"], sale(X["x2"], XS_CODE, amount=85, discount_percentage=5)))[0]
                                                          == "CODE_WITH_OTHER_DISCOUNT", ""))
    frappe.db.rollback()
    stack_amt = code_of(lambda: sell_p(U["cashier"], sale(X["x2"], XS_CODE, amount=85, discount_amount=5)))
    frappe.db.rollback()
    check("x28_typed_amount_plus_code_refused", lambda: (stack_amt[0] == "CODE_WITH_OTHER_DISCOUNT", stack_amt[1][:160]))
    # D-072 reason (D-122): the old fixture (10 % line + 10 % code = 19 % in all, refused) measured the code's own percent against the cap; under
    # D-122 the code is not measured, so this check now gives the LINE discount above the cashier's cap (16 %) with the 10 % code: still refused.
    over = code_of(lambda: sell_p(U["cashier"], sale(X["x2"], XS_CODE, amount=75.6, items=[{"item_code": I3, "qty": 1, "discount_percentage": 16}])))
    frappe.db.rollback()
    check("x28_line_discount_plus_code_capped_by_the_plan", lambda: (over[0] == "DISCOUNT_OVER_LIMIT" and "line discount" in over[1], over[1][:160]))

    def c_within():
        d = sold(U["cashier"], sale(X["x2"], XS_CODE, amount=171, items=[{"item_code": I3, "qty": 2, "discount_percentage": 5}]))
        return (flt(d.grand_total) == 171 and flt(d.outstanding_amount) == 0 and [flt(x.rate) for x in d.items] == [85.5],
                f"grand={d.grand_total} rates={[x.rate for x in d.items]}")
    check("x28_line_discount_plus_code_within_the_plan_positive", c_within)

    # (d) an unknown / expired / other campaign's code: no discount, no sale, and the refusal names no campaign, no customer, no figures
    secret = [XS, XB, XW, "TEST X28", "TEST F28 X"]       # the campaigns' ids and titles, the customers' names

    def refused_clean(label, p, want):
        before = frappe.db.count("Sales Invoice", {"customer": p["customer"]})
        c, m = code_of(lambda: sell_p(U["cashier"], p))
        after = frappe.db.count("Sales Invoice", {"customer": p["customer"]})
        frappe.db.rollback()
        leak = [x for x in secret if x in m]
        return c == want and before == after and not leak, f"{c} leak={leak} {m[:120]}"
    check("x28_unknown_code_no_discount_no_leak", lambda: refused_clean("unknown", sale(X["x2"], "ZZ" + TAG.upper() + "Q", amount=90), "CODE_UNKNOWN"))
    check("x28_other_branch_campaign_code_no_discount_no_leak", lambda: refused_clean("other", sale(X["x1"], XW_CODE, amount=90), "CODE_NOT_FOR_CUSTOMER"))

    def expired():
        frappe.db.set_value(DT, XS, {"valid_from": str(add_days(nowdate(), -20)), "valid_until": str(add_days(nowdate(), -1))}, update_modified=False)
        return refused_clean("expired", sale(X["x2"], XS_CODE, amount=90), "CODE_EXPIRED")
    check("x28_expired_code_no_discount_no_leak", expired)
    frappe.db.rollback()
    check("x28_other_branch_campaign_control_its_recipient_gets_it", lambda: (lambda d: (flt(d.grand_total) == 90, f"grand={d.grand_total}"))(
        sold(U["cashier"], sale(X["x8"], XW_CODE, amount=90))))


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_f28_runtime", "exec"), {"__name__": "__paris_f28__"})

print("INFO paris_f28 end of script", flush=True)
