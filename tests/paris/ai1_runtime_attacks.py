"""AI-1 (D-127 (1), D-126 rules, D-136) the AI morning brief, on a real site: piped into `bench --site frontend console` by paris-features.yml
(fake data only, TEST users with random passwords; only CHECK / INFO lines are printed; an unexpected error prints a FAIL line, never a traceback).
The model is MOCKED: paris_erp.ai_brief._post is replaced by a recorder in this console process (no call leaves the test machine, no key exists;
a made-up test key is set in this process's site config only). The web server of the HTTP checks has no key: there the brief falls back.
Proves: the facts (sales vs the same weekday last week per branch, drawer differences, returns and discounts, items about to run out, unusual
cases) equal independent reads; what is sent holds no customer, supplier or cashier name, no phone or e-mail, no cost, and no key (header only);
cashiers go by a pseudonym and their names are put back after the check; at most 3 actions; an invented number is refused and the brief goes out
without the AI part; off by default, the owner alone switches it on (logged); switched off, the F20 message is exactly the old one; a branch
manager's brief covers his branch only, other people are refused and never reach the model; nothing is sent, the F20 row is only queued
(Pending, owner only); every call is logged (owner sensitivity) without the key.
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import datetime
import json
import re
import secrets
import uuid

import frappe
from frappe.utils import add_days, flt, getdate

SYS = "paris_ai1"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)
PW = {}
WA = "PARIS WhatsApp Message"
COUNTED = ("Sales Invoice", "Purchase Order", "Material Request", "Stock Entry", "Journal Entry", "Payment Entry", "PARIS Permission Rule",
           "PARIS WhatsApp Message", "Notification Log", "PARIS Anomaly", "Comment", "ToDo", "Email Queue")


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


def as_user(user, fn):
    from paris_erp import branch as B
    frappe.set_user(user)
    B.clear_cache()
    frappe.local.message_log = []
    try:
        return fn()
    finally:
        frappe.set_user("Administrator")
        B.clear_cache()


def make_user(key, roles, first=None, last=None):
    email = f"ai1.{key}.{TAG}@example.com"
    PW[email] = "T-" + secrets.token_hex(10) + "-Aa9!"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": first or f"AI1 {key}", "last_name": last, "send_welcome_email": 0,
                        "new_password": PW[email]})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST AI1 {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 0,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST AI1 morning brief profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def make_item(key, rate, warehouse, qty, cost):
    base = frappe.get_all("Item", filters={"is_stock_item": 1, "has_variants": 0, "disabled": 0}, fields=["item_group", "stock_uom"], limit=1)[0]
    code = f"TEST-AI1-{key}-{TAG}"
    frappe.get_doc({"doctype": "Item", "item_code": code, "item_name": f"TEST AI1 {key} {TAG}", "item_group": base.item_group,
                    "stock_uom": base.stock_uom, "is_stock_item": 1, "include_item_in_manufacturing": 0}).insert(ignore_permissions=True)
    frappe.get_doc({"doctype": "Item Price", "price_list": "TEST RETAIL", "item_code": code, "price_list_rate": rate}).insert(ignore_permissions=True)
    cc = frappe.get_cached_value("Company", COMPANY, "cost_center")
    se = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Receipt", "company": COMPANY,
                         "items": [{"item_code": code, "qty": qty, "t_warehouse": warehouse, "basic_rate": cost, "cost_center": cc}]})
    se.insert(ignore_permissions=True)
    se.submit()
    return code


def rule(owner_user, user, decision, branch=None):
    def mk():
        r = frappe.get_doc({"doctype": "PARIS Permission Rule", "user": user, "action": "ASK-VIEW", "decision": decision, "branch": branch,
                            "reason": f"TEST AI1 rule for run {TAG} ({decision})"})
        r.insert(ignore_permissions=True)
        return r.name
    name = as_user(owner_user, mk)
    frappe.db.commit()
    return name


def drop_rule(owner_user, name):
    as_user(owner_user, lambda: frappe.delete_doc("PARIS Permission Rule", name, ignore_permissions=True))
    frappe.db.commit()


def counts():
    out = []
    for dt in COUNTED:
        try:
            out.append(frappe.db.count(dt))
        except Exception:  # noqa: BLE001
            out.append(None)
    return tuple(out)


# ---------------------------------------------------------------- independent reads (not the module's own functions)
# D-072: the tests-first version read the run's own POS profile only; other suites sell and close shifts in the same TEST warehouses on the same
# day, and the brief is per branch (warehouse), so the independent reads now cover every POS profile of the warehouse (enabled ones for sales and
# returns, as F20 and the daily report count them; all of them for the drawers). The cashier check still reads this run's own profile.
def ind_profiles(warehouse, enabled_only=True):
    f = {"warehouse": warehouse}
    if enabled_only:
        f["disabled"] = 0
    return frappe.get_all("POS Profile", filters=f, pluck="name")


def ind_invoices(profiles, day):
    if not profiles:
        return []
    return frappe.get_all("Sales Invoice", filters={"docstatus": 1, "posting_date": day, "pos_profile": ["in", profiles]},
                          fields=["name", "is_return", "grand_total", "rounded_total"], limit_page_length=0)


def ind_sales(warehouse, day):
    tot = 0.0
    for i in ind_invoices(ind_profiles(warehouse), day):
        amt = flt(i.rounded_total) or flt(i.grand_total)
        tot += -abs(amt) if i.is_return else amt
    return round(tot)


def ind_drawer(profiles, day):
    heads = [h.name for h in frappe.get_all("POS Closing Entry", filters={"docstatus": 1, "posting_date": day, "pos_profile": ["in", profiles or [""]]},
                                            fields=["name", "status"]) if (h.status or "") != "Failed"]
    if not heads:
        return 0.0
    rows = frappe.get_all("POS Closing Entry Detail", filters={"parent": ["in", heads], "parenttype": "POS Closing Entry"},
                          fields=["closing_amount", "expected_amount"], limit_page_length=0)
    return round(sum(flt(r.closing_amount) - flt(r.expected_amount) for r in rows), 2)


def ind_returns(warehouse, day):
    return len([i for i in ind_invoices(ind_profiles(warehouse), day) if i.is_return])


def run():
    from paris_erp import ai_brief as AB
    from paris_erp import ai_brief_logic as BL
    from paris_erp import clock
    from paris_erp import morning_summary as MS
    from paris_erp import owner as OW
    from paris_erp.api import pos as POS
    TODAY = clock.today()
    TOMORROW = add_days(TODAY, 1)
    frappe.set_user("Administrator")
    whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0, "name": ["like", "TEST-WH-BR%"]}, pluck="name", order_by="name asc")
    if len(whs) < 2:
        whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0}, pluck="name", order_by="name asc")
    wa, wb = whs[-2], whs[-1]
    la = frappe.db.get_value("Warehouse", wa, "warehouse_name") or wa
    lb = frappe.db.get_value("Warehouse", wb, "warehouse_name") or wb
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    phone = "010" + str(10000000 + secrets.randbelow(89999999))
    cname = f"TEST AI1 Mona Adel {TAG}"
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": cname, "customer_type": "Individual", "customer_group": base.customer_group,
                           "territory": base.territory, "mobile_no": phone}).insert(ignore_permissions=True).name
    CASHIER_LAST = f"Samiraname{TAG}"
    U = {"acc": make_user("acc", ["Accounts Manager"]), "mgr_a": make_user("mgra", ["PARIS Branch Manager"]),
         "cashier": make_user("cash", ["PARIS Cashier"], first="Samira", last=CASHIER_LAST),
         "plain": make_user("plain", []), "sysmgr": make_user("sys", ["System Manager"]), "owner_t": make_user("ownr", ["System Manager"])}
    cashier_full = frappe.db.get_value("User", U["cashier"], "full_name")
    PA = make_profile("A", wa, [U["cashier"], U["mgr_a"]], cust)
    make_profile("B", wb, [U["mgr_a"]], cust)
    I1 = make_item("A", 100, wa, 5, 40)
    I2 = make_item("B", 100, wa, 1, 40)           # one piece: sold below, then out of stock (about to run out)
    had_type = frappe.db.get_single_value("POS Settings", "invoice_type")
    if had_type and had_type != "Sales Invoice":
        frappe.db.set_single_value("POS Settings", "invoice_type", "Sales Invoice")
    frappe.db.commit()
    SHORT = 777                                   # large, so this cashier stays among the brief's top cash differences in a busy CI site
    try:
        op = frappe.get_doc({"doctype": "POS Opening Entry", "period_start_date": frappe.utils.now(), "posting_date": TODAY, "company": COMPANY,
                             "pos_profile": PA, "user": U["cashier"], "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 1000}]})
        op.insert(ignore_permissions=True)
        op.submit()
        frappe.db.commit()
        payload = {"client_uuid": str(uuid.uuid4()), "pos_profile": PA, "items": [{"item_code": I1, "qty": 1, "discount_percentage": 0},
                                                                                   {"item_code": I2, "qty": 1, "discount_percentage": 0}],
                   "payments": [{"mode_of_payment": "Cash", "amount": 200}]}
        inv = as_user(U["cashier"], lambda: POS.submit_invoice(json.dumps(payload)))["invoice"]
        frappe.db.commit()
        total = flt(frappe.db.get_value("Sales Invoice", inv, "rounded_total")) or flt(frappe.db.get_value("Sales Invoice", inv, "grand_total"))
        as_user(U["cashier"], lambda: POS.close_shift(PA, counted=json.dumps({"Cash": flt(1000 + total - SHORT, 2)})))
        frappe.db.commit()
        _out("setup_sale_and_short_close_in_branch_a", True)
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _out("setup_sale_and_short_close_in_branch_a", False, _err(e))
    try:
        frappe.flags.paris_anomaly_writer = True
        an = frappe.get_doc({"doctype": "PARIS Anomaly", "rule": "high_discount", "rule_label": f"TEST خصم عالي {TAG}", "day": TODAY, "branch": wa,
                             "actor": U["cashier"], "anomaly_key": f"TEST-AI1-{TAG}", "evidence": "TEST", "figures": ""})
        an.flags.ignore_mandatory = an.flags.ignore_links = True
        an.insert(ignore_permissions=True)
        frappe.db.commit()
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _info(f"anomaly row not made ({_err(e)}); the anomaly fact check reads what exists")
    finally:
        frappe.flags.paris_anomaly_writer = False

    had_owner = OW.owner_account()
    had_switch = frappe.db.get_single_value("PARIS Settings", "ai_brief_enabled")
    had_ms_on = frappe.db.get_single_value("PARIS Settings", "morning_summary_on")
    conf = frappe.local.conf
    had_conf = {k: conf.get(k) for k in ("paris_gemini_api_key", "paris_gemini_model")}
    real_post = AB._post
    KEY = "TEST-GEMINI-KEY-" + secrets.token_hex(8)
    calls = []
    reply = {"text": None, "status": 200, "raise": None}

    def fake(url, body, key, timeout):
        calls.append({"url": url, "body": json.dumps(body, ensure_ascii=False), "key": key, "timeout": timeout})
        if reply["raise"]:
            raise reply["raise"]
        if reply["status"] != 200:
            return reply["status"], {"error": {"code": reply["status"], "message": "quota"}}
        return 200, {"candidates": [{"content": {"parts": [{"text": reply["text"]}]}, "finishReason": "STOP"}]}

    def switch(on):
        frappe.db.set_single_value("PARIS Settings", "ai_brief_enabled", 1 if on else 0, update_modified=False)
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()

    rules = []
    try:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
            frappe.db.commit()
        if not had_ms_on:
            frappe.db.set_single_value("PARIS Settings", "morning_summary_on", 1, update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
            frappe.db.commit()
        OWNER = OW.owner_account()
        check("owner_designated_for_this_block", lambda: (bool(OWNER), ""))
        AB._post = fake

        # ---------------------------------------------------------------- the switch: off by default, the owner's alone, logged
        meta = frappe.get_meta("PARIS Settings").get_field("ai_brief_enabled")
        check("switch_field_off_by_default_owner_level", lambda: (meta is not None and str(meta.default) == "0" and meta.permlevel == 1,
                                                                 str(meta and (meta.default, meta.permlevel))))
        switch(False)

        def turn(user, on):
            doc = frappe.get_doc("PARIS Settings")
            doc.ai_brief_enabled = 1 if on else 0
            return as_user(user, lambda: AB.validate_settings(doc))
        check("system_manager_cannot_switch_on", lambda: refused(lambda: turn(U["sysmgr"], True), "OWNER_ONLY"))
        check("accountant_cannot_switch_on", lambda: refused(lambda: turn(U["acc"], True), "OWNER_ONLY"))
        check("branch_manager_cannot_switch_on", lambda: refused(lambda: turn(U["mgr_a"], True), "OWNER_ONLY"))
        check("administrator_cannot_switch_on_once_owner_designated", lambda: refused(lambda: turn("Administrator", True), "OWNER_ONLY"))
        from paris_erp import access_control as AC
        st0 = AC._stepup_needed
        try:
            AC._stepup_needed = lambda: True
            check("owner_switch_on_needs_stepup", lambda: refused(lambda: turn(OWNER, True), "STEP") if AC.mode() == "enforce"
                  else (True, "audit mode: no step-up"))
            AC._stepup_needed = lambda: False
            check("owner_may_switch_on_with_stepup", lambda: (turn(OWNER, True) is None, ""))
        finally:
            AC._stepup_needed = st0
        switch(True)
        check("system_manager_may_switch_off_safe_direction", lambda: (turn(U["sysmgr"], False) is None, ""))

        def logged_switch():
            n0 = frappe.db.count("PARIS Audit Log", {"event": "ai_brief_switch"})
            doc = frappe.get_doc("PARIS Settings")
            doc.ai_brief_enabled = 0
            doc.flags.paris_ai_brief_switch = {"before": 1, "after": 0}
            as_user(U["sysmgr"], lambda: AB.on_update_settings(doc))
            frappe.db.commit()
            return frappe.db.count("PARIS Audit Log", {"event": "ai_brief_switch"}) == n0 + 1, ""
        check("switch_change_is_logged", logged_switch)

        # ---------------------------------------------------------------- the facts against independent reads ("yesterday" = today, seen from tomorrow)
        raw = AB.collect([wa, wb], TOMORROW)
        ra = [r for r in raw["branches"] if r["branch"] == wa]
        check("facts_sales_branch_a_match_independent_read", lambda: (bool(ra) and round(ra[0]["sales"]) == ind_sales(wa, TODAY) and ind_sales(wa, TODAY) >= 200,
                                                                     f"{ra and ra[0]['sales']} vs {ind_sales(wa, TODAY)}"))
        check("facts_sales_last_week_match_independent_read", lambda: (bool(ra) and round(ra[0]["last_week"]) == ind_sales(wa, add_days(TODAY, -7)), ""))
        check("facts_drawer_difference_matches_independent_read", lambda: (bool(ra) and round(ra[0]["drawer_diff"], 2) == ind_drawer(ind_profiles(wa, False), TODAY),
                                                                          f"{ra and ra[0]['drawer_diff']} vs {ind_drawer(ind_profiles(wa, False), TODAY)}"))
        check("facts_returns_match_independent_read", lambda: (bool(ra) and ra[0]["returns_count"] == ind_returns(wa, TODAY), ""))
        check("facts_cashier_difference_is_the_short_close", lambda: (any(c["user"] == U["cashier"] and round(c["diff"], 2) == ind_drawer([PA], TODAY)
                                                                          and abs(c["diff"] + SHORT) < 0.01 for c in raw["cashiers"]),
                                                                     str([(c["branch"] == wa, c["diff"]) for c in raw["cashiers"]][:3])))
        check("facts_runout_holds_the_sold_out_item", lambda: (any(r["item_code"] == I2 and r["branch"] == wa for r in BL.runout(raw["runout"] or [])),
                                                              "F22 not installed" if raw["runout"] is None else ""))
        facts, pseud = AB.facts_for([wa, wb], TOMORROW)
        fs = json.dumps(facts, ensure_ascii=False)
        check("facts_hold_a_pseudonym_not_the_cashier", lambda: (U["cashier"] in pseud and pseud[U["cashier"]] in fs and U["cashier"] not in fs
                                                                and CASHIER_LAST not in fs, ""))
        check("facts_anomaly_by_pseudonym", lambda: (f"TEST خصم عالي {TAG}" in fs and any(a.get("الكاشير") == pseud.get(U["cashier"])
                                                                                        for a in facts["حالات غير معتادة أمس"]), ""))
        check("facts_scope_a_only_hold_branch_a", lambda: (lambda f: (la in f and lb not in f, ""))(json.dumps(AB.facts_for([wa], TOMORROW)[0], ensure_ascii=False)))

        # ---------------------------------------------------------------- switched off: F20 exactly as before, no call
        day = add_days(TODAY, 100 + secrets.randbelow(200))
        at = lambda d, h, m: datetime.datetime.combine(getdate(d), datetime.time(h, m))
        switch(False)
        conf["paris_gemini_api_key"], conf["paris_gemini_model"] = KEY, "gemini-2.5-flash"
        calls.clear()
        old = MS.build(day, MS.settings())["text"][:1000]
        n_off = MS.run(now=at(day, 23, 50), force_time=True)
        frappe.db.commit()
        msg_off = frappe.db.get_value(WA, n_off, "message") if n_off else None
        check("switch_off_f20_message_unchanged_no_call", lambda: (bool(n_off) and msg_off == old and not calls, f"calls={len(calls)}"))
        r_off = AB.brief(OWNER, TOMORROW)
        check("switch_off_brief_is_fallback_off", lambda: (r_off["mode"] == "fallback" and r_off["reason"] == "off" and not r_off["section"] and not calls,
                                                           r_off["reason"]))
        switch(True)
        conf["paris_gemini_api_key"] = None
        r_nk = AB.brief(OWNER, TOMORROW)
        check("no_key_fallback_no_call", lambda: (r_nk["mode"] == "fallback" and r_nk["reason"] == "not_configured" and not calls, r_nk["reason"]))
        conf["paris_gemini_api_key"] = KEY

        # ---------------------------------------------------------------- a good answer: at most 3 actions, the cashier's name put back
        # D-072: the pseudonym is read from the OWNER's facts (every branch): the letters depend on the people in the brief's own scope
        from paris_erp import ask as A
        _of, opseud = AB.facts_for(A.all_branches(), TOMORROW)
        P = opseud.get(U["cashier"], "كاشير-؟")
        reply.update({"text": f"- راجع درج {P} في {la}\n- اطلب الأصناف اللي قربت تخلص\n- ركز على {lb}\n- رابعة زيادة\n- خامسة زيادة", "status": 200,
                      "raise": None})
        c0 = counts()
        a0 = frappe.db.count("PARIS Audit Log", {"event": "ai_brief"})
        r_ok = AB.brief(OWNER, TOMORROW)
        sent = calls[-1] if calls else {"url": "", "body": "", "key": None, "timeout": None}
        check("model_answer_used", lambda: (r_ok["mode"] == "ai" and r_ok["reason"] == "ok", f"{r_ok['mode']} {r_ok['reason']} calls={len(calls)}"))
        check("at_most_three_actions", lambda: (len(r_ok["actions"]) == 3 and "رابعة" not in r_ok["section"] and "خامسة" not in r_ok["section"],
                                                str(len(r_ok["actions"]))))
        check("cashier_name_put_back_after_check", lambda: (cashier_full in r_ok["section"] and P not in r_ok["section"], ""))
        check("request_key_in_header_only", lambda: (sent["key"] == KEY and sent["timeout"] and KEY not in sent["url"] and KEY not in sent["body"]
                                                     and "key=" not in sent["url"] and sent["url"].startswith("https://generativelanguage.googleapis.com/"), ""))
        check("request_has_no_tool", lambda: ('"tools"' not in sent["body"] and "functionDeclarations" not in sent["body"], ""))
        check("request_holds_the_pseudonym_not_the_cashier", lambda: (P in sent["body"] and U["cashier"] not in sent["body"] and CASHIER_LAST not in sent["body"]
                                                                      and "Samira" not in sent["body"], ""))
        check("request_holds_no_customer_name_or_phone", lambda: (cname not in sent["body"] and "Mona Adel" not in sent["body"] and phone not in sent["body"], ""))

        def no_site_names():
            leaked = []
            for row in frappe.get_all("Customer", fields=["customer_name", "mobile_no", "email_id"], limit=5000):
                for v in (row.customer_name, row.mobile_no, row.email_id):
                    if v and len(str(v)) >= 6 and str(v) in sent["body"] and str(v) not in (la, lb):
                        leaked.append(str(v))
            for name in frappe.get_all("Supplier", pluck="supplier_name", limit=5000):
                if name and len(name) >= 6 and name in sent["body"] and name not in (la, lb):
                    leaked.append(name)
            for row in frappe.get_all("User", fields=["name", "full_name", "mobile_no"], limit=5000):
                for v in (row.name, row.full_name, row.mobile_no):
                    if v and len(str(v)) >= 6 and str(v) in sent["body"] and str(v) not in (la, lb):
                        leaked.append(str(v))
            return not leaked, str(leaked[:5])
        check("request_holds_no_customer_supplier_or_user_value", no_site_names)
        check("request_holds_no_cost", lambda: (not any(w in sent["body"] for w in ("تكلفة", "التكلفة", "هامش", "valuation", "fifo", "basic_rate", "incoming_rate")), ""))
        check("request_facts_hold_both_branches_for_owner", lambda: (la in sent["body"] and lb in sent["body"], ""))
        check("brief_writes_only_the_log", lambda: (counts() == c0, f"{c0} -> {counts()}"))
        a1 = frappe.db.count("PARIS Audit Log", {"event": "ai_brief"})
        check("brief_call_logged", lambda: (a1 == a0 + 1, f"{a0} -> {a1}"))
        last = frappe.get_all("PARIS Audit Log", filters={"event": "ai_brief"}, fields=["details", "sensitivity"], order_by="creation desc", limit=1)
        check("log_owner_sensitivity_without_key", lambda: (bool(last) and last[0].sensitivity == "owner" and KEY not in (last[0].details or "")
                                                           and '"ok"' in (last[0].details or ""), last[0].sensitivity if last else "no row"))

        # ---------------------------------------------------------------- an invented number: refused, the brief goes out without the AI part
        reply["text"] = "- هتبيع 9731 قطعة بكرة\n- راجع الدرج"
        r_inv = AB.brief(OWNER, TOMORROW)
        check("invented_number_refused_fallback", lambda: (r_inv["mode"] == "fallback" and r_inv["reason"] == "number" and not r_inv["section"]
                                                           and "9731" not in json.dumps(r_inv, ensure_ascii=False), r_inv["reason"]))
        last2 = frappe.get_all("PARIS Audit Log", filters={"event": "ai_brief"}, fields=["details"], order_by="creation desc", limit=1)
        check("refused_answer_logged_with_the_number", lambda: (bool(last2) and '"number"' in last2[0].details and "9731" in last2[0].details, ""))
        day2 = add_days(day, 1)
        old2 = MS.build(day2, MS.settings())["text"][:1000]
        n_inv = MS.run(now=at(day2, 23, 50), force_time=True)
        frappe.db.commit()
        msg_inv = frappe.db.get_value(WA, n_inv, "message") if n_inv else None
        check("queued_without_ai_part_on_invented_number", lambda: (bool(n_inv) and msg_inv == old2, ""))

        # ---------------------------------------------------------------- outage, quota, blocked: no AI part, no error
        reply["raise"] = ConnectionError("down")
        r_down = AB.brief(OWNER, TOMORROW)
        check("outage_fallback", lambda: (r_down["mode"] == "fallback" and r_down["reason"] == "unavailable" and not r_down["section"], r_down["reason"]))
        reply["raise"] = None
        reply["status"] = 429
        r_q = AB.brief(OWNER, TOMORROW)
        check("quota_429_fallback", lambda: (r_q["mode"] == "fallback" and r_q["reason"] == "unavailable", r_q["reason"]))
        reply["status"] = 200
        reply["text"] = ""
        r_e = AB.brief(OWNER, TOMORROW)
        check("empty_answer_fallback", lambda: (r_e["mode"] == "fallback", r_e["reason"]))

        # ---------------------------------------------------------------- queued with the AI part: Pending, owner only, never sent
        # D-072: a far day has no facts of this run, so the queued reply names no cashier (the name put back is proven on brief() above)
        reply["text"] = "- اطلب الأصناف اللي قربت تخلص\n- راجع الأدراج"
        day3 = add_days(day, 2)
        old3 = MS.build(day3, MS.settings())["text"][:1000]
        n_on = MS.run(now=at(day3, 23, 50), force_time=True)
        frappe.db.commit()
        row = frappe.db.get_value(WA, n_on, ["status", "owner_only", "message"], as_dict=True) if n_on else frappe._dict()
        check("queued_with_ai_part_pending_owner_only", lambda: (bool(n_on) and row.status == "Pending" and row.owner_only == 1
                                                                 and (row.message or "").startswith(old3) and "اطلب الأصناف" in (row.message or ""), ""))
        check("queued_ai_part_holds_no_pseudonym_or_key", lambda: ("كاشير-" not in (row.message or "") and KEY not in (row.message or ""), ""))
        check("second_run_same_day_queues_nothing", lambda: (MS.run(now=at(day3, 23, 55), force_time=True) is None, ""))
        mine = [n for n in (n_off, n_inv, n_on) if n]
        check("nothing_sent_only_queued", lambda: (all(frappe.db.get_value(WA, n, "status") == "Pending" for n in mine) and len(mine) == 3, str(len(mine))))
        check("queued_audit_row_holds_no_figure", lambda: ("اطلب" not in (frappe.db.get_value("PARIS Audit Log", {"event": MS.EVENT, "reason": str(day3)}, "details") or ""), ""))

        # ---------------------------------------------------------------- scope: a branch manager granted ASK-VIEW for branch A only
        rules.append(rule(OWNER, U["mgr_a"], "Grant", wa))
        reply["text"] = "- راجع فرعك"
        calls.clear()
        r_m = as_user(U["mgr_a"], lambda: AB.my_brief())
        body_m = calls[-1]["body"] if calls else ""
        check("branch_manager_brief_answered", lambda: (r_m["mode"] == "ai", r_m.get("reason")))
        check("branch_manager_brief_holds_his_branch_only", lambda: (la in body_m and lb not in body_m, f"A={la in body_m} B={lb in body_m}"))
        check("branch_manager_other_branch_refused", lambda: refused(lambda: as_user(U["mgr_a"], lambda: AB.my_brief(branch=wb)), "NOT_YOUR_BRANCH"))
        check("owner_one_branch_narrows_facts", lambda: (lambda r: (lb not in (calls[-1]["body"] if calls else lb), ""))(as_user(OWNER, lambda: AB.my_brief(branch=wa))))
        calls.clear()
        for key, code in (("plain", None), ("acc", None), ("cashier", None), ("sysmgr", "COMPANY_FIGURES")):
            check(f"brief_refused_{key}", lambda key=key, code=code: refused(lambda: as_user(U[key], lambda: AB.my_brief()), code))
        check("brief_refused_administrator_d036", lambda: refused(lambda: as_user("Administrator", lambda: AB.my_brief())))
        check("brief_refused_guest", lambda: refused(lambda: as_user("Guest", lambda: AB.my_brief())))
        check("refused_people_never_reach_the_model", lambda: (not calls, str(len(calls))))
        frappe.db.commit()
        http_checks(OWNER, U)
    finally:
        AB._post = real_post
        for k, v in had_conf.items():
            conf[k] = v
        for r in rules:
            try:
                drop_rule(OWNER, r)
            except Exception:  # noqa: BLE001
                pass
        frappe.db.set_single_value("PARIS Settings", "ai_brief_enabled", had_switch or 0, update_modified=False)
        if not had_ms_on:
            frappe.db.set_single_value("PARIS Settings", "morning_summary_on", had_ms_on or 0, update_modified=False)
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", None, update_modified=False)
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        if had_type and had_type != "Sales Invoice":
            frappe.db.set_single_value("POS Settings", "invoice_type", had_type)
        # like exch1 / pilotgate: this run's TEST items never become "the first priced item" that f7, f8, f11, f15 and f17 pick by item
        # code (CI 51070524001: f17 took TEST-AI1-A, which has no valuation rate in its warehouses, and its amend check failed)
        frappe.db.sql("update `tabItem` set `disabled` = 1 where `item_code` like %s", (f"TEST-AI1-%-{TAG}",))
        frappe.db.commit()
        check("cleanup_no_ai1_item_is_the_first_priced_item", lambda: (not frappe.db.exists("Item", {"item_code": ["like", f"TEST-AI1-%-{TAG}"], "disabled": 0}), ""))


def http_checks(OWNER, U):
    try:
        import requests
    except ImportError:
        _info("NOT TESTED over HTTP: requests missing")
        return
    url = None
    for u in ("http://frontend:8080", "http://localhost:8000", "http://backend:8000"):
        try:
            if "pong" in requests.get(u + "/api/method/ping", timeout=10).text:
                url = u
                break
        except Exception:  # noqa: BLE001
            continue
    if not url:
        _info("NOT TESTED over HTTP: no web server reachable from the console")
        return
    api = url + "/api/method/paris_erp.ai_brief.my_brief"

    def login(user):
        s = requests.Session()
        s.post(url + "/api/method/login", data={"usr": user, "pwd": PW[user]}, timeout=60)
        tok = ""
        for page in ("/app", "/ask-ai", "/ask"):
            try:
                t = s.get(url + page, allow_redirects=False, timeout=30).text
            except Exception:  # noqa: BLE001
                continue
            m = re.findall(r'csrf_token\s*=\s*"([^"]+)"', t) or re.findall(r'name="csrf-token" content="([^"]+)"', t)
            if m and m[0] not in ("None", "{{CSRF}}"):
                tok = m[0]
                break
        s.headers["X-Frappe-CSRF-Token"] = tok
        s.paris_token = tok
        return s

    def brief(r):
        codes = re.findall(r"\[([A-Z_]+)\]", r.text)
        return f"{r.status_code} {codes[0] if codes else ''}"

    gp = requests.post(api, timeout=30)
    check("http_guest_brief_refused", lambda: (gp.status_code in (401, 403) and "ج" not in gp.text, brief(gp)))
    for key in ("sysmgr", "cashier", "plain"):
        sx = login(U[key])
        if not sx.paris_token:
            _info(f"NOT TESTED over HTTP for {key}: no CSRF token on a page this person may open")
            continue
        rx = sx.post(api, timeout=60)
        check(f"http_{key}_brief_refused", lambda rx=rx: (rx.status_code == 403 and "كاشير" not in rx.text, brief(rx)))
    if OWNER in PW:
        so = login(OWNER)
        if not so.paris_token:
            _info("NOT TESTED over HTTP for the owner: no CSRF token")
            return
        r = so.post(api, timeout=120)
        ok = r.status_code == 200 and (r.json().get("message") or {}).get("mode") == "fallback"
        check("http_owner_brief_falls_back_without_a_key", lambda: (ok, brief(r) if not ok else (r.json()["message"].get("reason") or "")))
        rg = so.get(api, timeout=60)
        check("http_get_refused_post_only", lambda: (rg.status_code >= 400, brief(rg)))
    else:
        _info("NOT TESTED over HTTP for the owner: the designated owner is not a TEST user of this run")


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_ai1_runtime", "exec"), {"__name__": "__paris_ai1__"})

print("INFO paris_ai1 end of script", flush=True)
