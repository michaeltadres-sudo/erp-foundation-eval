"""PAI-2 (D-126) "اسأل باريس" with the free Gemini API, on a real site: piped into `bench --site frontend console` by paris-features.yml (fake data
only, TEST users with random passwords; only CHECK / INFO lines are printed; an unexpected error prints a FAIL line, never a traceback).
Gemini is MOCKED: paris_erp.ask_ai._post is replaced by a recorder in this console process (no call leaves the test machine); the web server
of the HTTP checks has no Gemini key, so there the page must fall back to the ready answers without an error.
Proves: the switch is off by default and only the owner switches it on (a System Manager is refused, switching off stays allowed and logged);
off / no key / a bad model id / an outage / a quota refusal (429) / a blocked answer -> the ready PAI-1 answers, no error, no call or no harm;
what is sent holds no customer name, phone, supplier name or cost figure (checked against the site's own names and phones) and no key (the
key travels in a header only); a branch manager's facts hold his branch only; an invented number is refused and the ready answer shown; a
link in the answer is removed; every question is logged (owner sensitivity) without the key; nothing else is written; the people who may
not read "اسأل باريس" are refused on both methods and on the page, and the recorder is never called for them.
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import json
import re
import secrets
import uuid

import frappe
from frappe.utils import flt

SYS = "paris_pai2"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)
PW = {}
COUNTED = ("Sales Invoice", "Purchase Order", "Material Request", "Stock Entry", "Journal Entry", "Payment Entry", "PARIS Permission Rule",
           "PARIS WhatsApp Message", "Notification Log", "PARIS Anomaly", "PARIS Overdue Alert", "Comment", "ToDo")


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


def invalid(fn):
    try:
        fn()
    except frappe.PermissionError as e:
        return False, "a PermissionError: " + _err(e)
    except frappe.ValidationError as e:
        return True, _err(e)
    except Exception as e:  # noqa: BLE001
        return False, "not a ValidationError: " + _err(e)
    return False, "accepted"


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


def make_user(key, roles):
    email = f"pai2.{key}.{TAG}@example.com"
    PW[email] = "T-" + secrets.token_hex(10) + "-Aa9!"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"PAI2 {key}", "send_welcome_email": 0, "new_password": PW[email]})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST PAI2 {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 0,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST PAI2 ask paris profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def make_item(key, rate, warehouse, qty, cost):
    base = frappe.get_all("Item", filters={"is_stock_item": 1, "has_variants": 0, "disabled": 0}, fields=["item_group", "stock_uom"], limit=1)[0]
    code = f"TEST-PAI2-{key}-{TAG}"
    frappe.get_doc({"doctype": "Item", "item_code": code, "item_name": f"TEST PAI2 {key} {TAG}", "item_group": base.item_group,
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
                            "reason": f"TEST PAI2 rule for run {TAG} ({decision})"})
        r.insert(ignore_permissions=True)      # the role check aside: the rule's own owner-only check still runs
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


def sales_of(profiles, day):
    """An independent read of the day's invoices of these profiles, summed by the daily report's own rule (drawer amount, returns off)."""
    from paris_erp import daily_report_logic as DL
    if not profiles:
        return 0.0
    inv = frappe.get_all("Sales Invoice", filters={"docstatus": 1, "posting_date": day, "pos_profile": ["in", profiles]},
                         fields=["name", "is_return", "grand_total", "rounded_total", "discount_amount", "change_amount", "account_for_change_amount"])
    return DL.sales_block(inv)["net_total"]




def run():
    from paris_erp import ask_ai as AI
    from paris_erp import clock
    from paris_erp import owner as OW
    from paris_erp.api import pos as POS
    TODAY = clock.today()
    frappe.set_user("Administrator")
    whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0, "name": ["like", "TEST-WH-BR%"]}, pluck="name", order_by="name asc")
    if len(whs) < 2:
        whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0}, pluck="name", order_by="name asc")
    wa, wb = whs[-2], whs[-1]
    la = frappe.db.get_value("Warehouse", wa, "warehouse_name") or wa
    lb = frappe.db.get_value("Warehouse", wb, "warehouse_name") or wb
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    phone = "010" + str(10000000 + secrets.randbelow(89999999))
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST PAI2 Mona Adel {TAG}", "customer_type": "Individual", "customer_group": base.customer_group,
                           "territory": base.territory, "mobile_no": phone}).insert(ignore_permissions=True).name
    U = {"acc": make_user("acc", ["Accounts Manager"]), "mgr_a": make_user("mgra", ["PARIS Branch Manager"]), "cashier": make_user("cash", ["PARIS Cashier"]),
         "plain": make_user("plain", []), "sysmgr": make_user("sys", ["System Manager"]), "owner_t": make_user("ownr", ["System Manager"])}
    PA = make_profile("A", wa, [U["cashier"], U["mgr_a"]], cust)
    make_profile("B", wb, [U["mgr_a"]], cust)
    I1 = make_item("A", 100, wa, 5, 40)
    had_type = frappe.db.get_single_value("POS Settings", "invoice_type")
    if had_type and had_type != "Sales Invoice":
        frappe.db.set_single_value("POS Settings", "invoice_type", "Sales Invoice")
    frappe.db.commit()
    try:
        op = frappe.get_doc({"doctype": "POS Opening Entry", "period_start_date": frappe.utils.now(), "posting_date": TODAY, "company": COMPANY,
                             "pos_profile": PA, "user": U["cashier"], "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 500}]})
        op.insert(ignore_permissions=True)
        op.submit()
        frappe.db.commit()
        payload = {"client_uuid": str(uuid.uuid4()), "pos_profile": PA, "items": [{"item_code": I1, "qty": 1, "discount_percentage": 0}],
                   "payments": [{"mode_of_payment": "Cash", "amount": 100}]}
        inv = as_user(U["cashier"], lambda: POS.submit_invoice(json.dumps(payload)))["invoice"]
        frappe.db.commit()
        total = flt(frappe.db.get_value("Sales Invoice", inv, "rounded_total")) or flt(frappe.db.get_value("Sales Invoice", inv, "grand_total"))
        as_user(U["cashier"], lambda: POS.close_shift(PA, counted=json.dumps({"Cash": flt(500 + total, 2)})))
        frappe.db.commit()
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _out("setup_sale_in_branch_a", False, _err(e))

    had_owner = OW.owner_account()
    had_switch = frappe.db.get_single_value("PARIS Settings", "ask_ai_enabled")
    conf = frappe.local.conf
    had_conf = {k: conf.get(k) for k in ("paris_gemini_api_key", "paris_gemini_model")}
    real_post = AI._post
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
        frappe.db.set_single_value("PARIS Settings", "ask_ai_enabled", 1 if on else 0, update_modified=False)
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()

    rules = []
    try:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
            frappe.db.commit()
        OWNER = OW.owner_account()
        check("owner_designated_for_this_block", lambda: (bool(OWNER), ""))
        AI._post = fake

        # ---------------------------------------------------------------- the switch: off by default, the owner's alone
        meta_default = frappe.get_meta("PARIS Settings").get_field("ask_ai_enabled")
        check("switch_field_off_by_default_owner_level", lambda: (meta_default is not None and str(meta_default.default) == "0" and meta_default.permlevel == 1,
                                                                 str(meta_default and (meta_default.default, meta_default.permlevel))))
        switch(False)

        def turn_on_as(user):
            doc = frappe.get_doc("PARIS Settings")
            doc.ask_ai_enabled = 1
            return as_user(user, lambda: AI.validate_settings(doc))
        check("system_manager_cannot_switch_on", lambda: refused(lambda: turn_on_as(U["sysmgr"]), "OWNER_ONLY"))
        check("accountant_cannot_switch_on", lambda: refused(lambda: turn_on_as(U["acc"]), "OWNER_ONLY"))
        check("administrator_cannot_switch_on_once_owner_designated", lambda: refused(lambda: turn_on_as("Administrator"), "OWNER_ONLY"))
        # the owner's own switch needs his fresh step-up code when the access guard enforces (the f17 pattern: the code is simulated)
        from paris_erp import access_control as AC
        st0 = AC._stepup_needed
        try:
            AC._stepup_needed = lambda: True
            check("owner_switch_on_needs_stepup", lambda: refused(lambda: turn_on_as(OWNER), "STEP_UP_REQUIRED") if AC.mode() == "enforce"
                  else (True, "audit mode: no step-up"))
            AC._stepup_needed = lambda: False
            check("owner_may_switch_on_with_stepup", lambda: (turn_on_as(OWNER) is None, ""))
        finally:
            AC._stepup_needed = st0
        switch(True)

        def turn_off_as(user):
            doc = frappe.get_doc("PARIS Settings")
            doc.ask_ai_enabled = 0
            return as_user(user, lambda: AI.validate_settings(doc))
        check("system_manager_may_switch_off_safe_direction", lambda: (turn_off_as(U["sysmgr"]) is None, ""))

        def logged_switch():
            n0 = frappe.db.count("PARIS Audit Log", {"event": "ai_switch"})
            doc = frappe.get_doc("PARIS Settings")
            doc.ask_ai_enabled = 0
            doc.flags.paris_ai_switch = {"before": 1, "after": 0}
            as_user(U["sysmgr"], lambda: AI.on_update_settings(doc))
            frappe.db.commit()
            return frappe.db.count("PARIS Audit Log", {"event": "ai_switch"}) == n0 + 1, ""
        check("switch_change_is_logged", logged_switch)

        # ---------------------------------------------------------------- off / not configured -> the ready answers, no call
        switch(False)
        conf["paris_gemini_api_key"], conf["paris_gemini_model"] = KEY, "gemini-2.5-flash"
        calls.clear()
        r_off = as_user(OWNER, lambda: AI.ask(question="ازاي المبيعات النهارده؟"))
        check("off_gives_ready_answers_no_call", lambda: (r_off["mode"] == "ready" and r_off["reason"] == "off" and r_off["answers"] and not calls,
                                                          f"{r_off['mode']} {r_off['reason']} calls={len(calls)}"))
        st_off = as_user(OWNER, AI.status)
        check("status_says_off", lambda: (st_off == {"enabled": False}, str(st_off)))
        switch(True)
        st_on = as_user(OWNER, AI.status)
        check("status_says_on", lambda: (st_on == {"enabled": True}, str(st_on)))
        conf["paris_gemini_api_key"] = None
        r_nk = as_user(OWNER, lambda: AI.ask(question="ازاي المبيعات؟"))
        check("no_key_gives_ready_answers_no_call", lambda: (r_nk["mode"] == "ready" and r_nk["reason"] == "not_configured" and not calls, r_nk["reason"]))
        conf["paris_gemini_api_key"], conf["paris_gemini_model"] = KEY, "gemini?key=x/../y"
        r_bm = as_user(OWNER, lambda: AI.ask(question="ازاي المبيعات؟"))
        check("bad_model_id_gives_ready_answers_no_call", lambda: (r_bm["mode"] == "ready" and r_bm["reason"] == "not_configured" and not calls, r_bm["reason"]))
        conf["paris_gemini_model"] = "gemini-2.5-flash"

        # ---------------------------------------------------------------- a good answer: only the facts' numbers
        c0 = counts()
        a0 = frappe.db.count("PARIS Audit Log", {"event": "ai_question"})
        reply.update({"text": "ركّز على الفرع اللي مبيعاته أقل، وراجع البضاعة الراكدة.", "status": 200, "raise": None})
        r_ok = as_user(OWNER, lambda: AI.ask(question=f"ازاي أزود المبيعات؟ كلم {phone} لو محتاج"))
        sent = calls[-1] if calls else {"url": "", "body": "", "key": None, "timeout": None}
        check("model_answer_returned_as_ai", lambda: (r_ok["mode"] == "ai" and r_ok["text"] == reply["text"] and calls, f"{r_ok['mode']} {r_ok.get('reason')}"))
        check("request_has_timeout_and_key_in_header_only", lambda: (sent["key"] == KEY and sent["timeout"] and KEY not in sent["url"] and KEY not in sent["body"]
                                                                       and "key=" not in sent["url"] and sent["url"].startswith("https://generativelanguage.googleapis.com/"),
                                                                       sent["url"]))
        check("request_has_no_tool", lambda: ('"tools"' not in sent["body"] and "functionDeclarations" not in sent["body"], ""))
        check("question_phone_not_sent", lambda: (phone not in sent["body"], ""))
        check("customer_name_and_phone_not_sent", lambda: ("Mona Adel" not in sent["body"] and phone not in sent["body"], ""))

        def no_site_names():
            leaked = []
            for row in frappe.get_all("Customer", fields=["customer_name", "mobile_no"], limit=2000):
                for v in (row.customer_name, row.mobile_no):
                    if v and len(str(v)) >= 6 and str(v) in sent["body"] and str(v) not in (la, lb):
                        leaked.append(str(v))
            for name in frappe.get_all("Supplier", pluck="supplier_name", limit=2000):
                if name and len(name) >= 6 and name in sent["body"] and name not in (la, lb):
                    leaked.append(name)
            for row in frappe.get_all("Contact", fields=["phone", "mobile_no", "email_id"], limit=2000):
                for v in (row.phone, row.mobile_no, row.email_id):
                    if v and len(str(v)) >= 6 and str(v) in sent["body"]:
                        leaked.append(str(v))
            return not leaked, str(leaked[:5])
        check("no_customer_supplier_or_contact_value_sent", no_site_names)
        check("no_cost_figure_sent", lambda: (not any(w in sent["body"] for w in ("تكلفة", "بالتكلفة", "القيمة التقريبية", "هامش", "fifo_value", "valuation")), ""))
        check("owner_facts_hold_both_branches", lambda: (la in sent["body"] and lb in sent["body"], ""))
        check("ai_answer_writes_only_the_log", lambda: (counts() == c0, f"{c0} -> {counts()}"))
        a1 = frappe.db.count("PARIS Audit Log", {"event": "ai_question"})
        check("question_logged", lambda: (a1 == a0 + 1, f"{a0} -> {a1}"))
        last = frappe.get_all("PARIS Audit Log", filters={"event": "ai_question"}, fields=["details", "sensitivity", "user"], order_by="creation desc", limit=1)
        check("log_is_owner_sensitivity_without_key_or_phone", lambda: (bool(last) and last[0].sensitivity == "owner" and KEY not in (last[0].details or "")
                                                                         and phone not in (last[0].details or "") and reply["text"] in (last[0].details or ""),
                                                                         last[0].sensitivity if last else "no row"))

        # review note 1 (19 Dec): a customer's name typed into the question is removed before sending
        # (asked after the log checks above, so the one-question log count stays as it was)
        reply["text"] = "تمام."
        as_user(OWNER, lambda: AI.ask(question=f"العميلة TEST PAI2 Mona Adel {TAG} اشترت كام؟"))
        body_n = calls[-1]["body"] if calls else ""
        check("customer_name_typed_in_question_not_sent", lambda: (f"Mona Adel {TAG}" not in body_n and "[اسم]" in body_n, ""))

        # ---------------------------------------------------------------- an invented number -> refused, the ready answer shown
        reply["text"] = "المبيعات هتزيد 9731 قطعة الأسبوع الجاي."
        r_inv = as_user(OWNER, lambda: AI.ask(question="توقعاتك؟"))
        check("invented_number_refused_ready_answer_shown", lambda: (r_inv["mode"] == "ready" and r_inv["reason"] == "number" and r_inv["answers"]
                                                                     and "9731" not in json.dumps(r_inv, ensure_ascii=False), r_inv["reason"]))
        last2 = frappe.get_all("PARIS Audit Log", filters={"event": "ai_question"}, fields=["details"], order_by="creation desc", limit=1)
        check("refused_answer_logged_with_the_number", lambda: (bool(last2) and '"number"' in last2[0].details and "9731" in last2[0].details, ""))
        reply["text"] = "شوف التفاصيل على https://evil.example/x وركّز على الفروع."
        r_link = as_user(OWNER, lambda: AI.ask(question="رأيك؟"))
        check("link_in_answer_removed", lambda: (r_link["mode"] == "ai" and "evil" not in r_link["text"] and "http" not in r_link["text"], r_link.get("text", "")[:80]))

        # ---------------------------------------------------------------- outage, quota, blocked answer -> the ready answers, no error
        reply["raise"] = ConnectionError("down")
        r_down = as_user(OWNER, lambda: AI.ask(question="رأيك؟"))
        check("outage_gives_ready_answers", lambda: (r_down["mode"] == "ready" and r_down["reason"] == "unavailable" and r_down["answers"], r_down["reason"]))
        reply["raise"] = None
        reply["status"] = 429
        r_q = as_user(OWNER, lambda: AI.ask(question="رأيك؟"))
        check("quota_429_gives_ready_answers", lambda: (r_q["mode"] == "ready" and r_q["reason"] == "unavailable", r_q["reason"]))
        reply["status"] = 200
        reply["text"] = ""
        r_e = as_user(OWNER, lambda: AI.ask(question="رأيك؟"))
        check("empty_answer_gives_ready_answers", lambda: (r_e["mode"] == "ready", r_e["reason"]))
        reply["text"] = "تمام."
        check("empty_question_417", lambda: invalid(lambda: as_user(OWNER, lambda: AI.ask(question="   "))))
        check("question_as_list_417", lambda: invalid(lambda: as_user(OWNER, lambda: AI.ask(question=["x"]))))

        # ---------------------------------------------------------------- scope: a branch manager granted ASK-VIEW for branch A only
        rules.append(rule(OWNER, U["mgr_a"], "Grant", wa))
        calls.clear()
        r_m = as_user(U["mgr_a"], lambda: AI.ask(question="ازاي فرعي؟"))
        body_m = calls[-1]["body"] if calls else ""
        check("branch_manager_answered", lambda: (r_m["mode"] == "ai", r_m.get("reason")))
        check("branch_manager_facts_hold_his_branch_only", lambda: (la in body_m and lb not in body_m, f"A={la in body_m} B={lb in body_m}"))
        check("branch_manager_other_branch_refused", lambda: refused(lambda: as_user(U["mgr_a"], lambda: AI.ask(question="ازاي؟", branch=wb)), "NOT_YOUR_BRANCH"))
        check("owner_one_branch_narrows_facts", lambda: (lambda r: (lb not in (calls[-1]["body"] if calls else lb), ""))(as_user(OWNER, lambda: AI.ask(question="ازاي؟", branch=wa))))

        # ---------------------------------------------------------------- refused people: never a call
        calls.clear()
        for key, code in (("plain", None), ("acc", "NOT_ALLOWED"), ("cashier", None), ("sysmgr", "COMPANY_FIGURES")):
            check(f"ask_refused_{key}", lambda key=key, code=code: refused(lambda: as_user(U[key], lambda: AI.ask(question="ازاي؟")), code))
            check(f"status_refused_{key}", lambda key=key, code=code: refused(lambda: as_user(U[key], AI.status), code))
        check("ask_refused_administrator_d036", lambda: refused(lambda: as_user("Administrator", lambda: AI.ask(question="ازاي؟"))))
        check("ask_refused_guest", lambda: refused(lambda: as_user("Guest", lambda: AI.ask(question="ازاي؟"))))
        check("refused_people_never_reach_the_model", lambda: (not calls, str(len(calls))))
        check("page_refused_for_system_manager", lambda: (as_user(U["sysmgr"], lambda: AI.AskAiPage("ask-ai").render()).status_code == 403, ""))
        check("page_200_for_owner_with_csrf", lambda: (lambda r: (r.status_code == 200 and "{{CSRF}}" not in r.get_data(as_text=True)
                                                                  and "{{NONCE}}" not in r.get_data(as_text=True), r.status_code))(as_user(OWNER, lambda: AI.AskAiPage("ask-ai").render())))
        frappe.db.commit()
        http_checks(OWNER, U)
    finally:
        AI._post = real_post
        for k, v in had_conf.items():
            conf[k] = v
        for r in rules:
            try:
                drop_rule(OWNER, r)
            except Exception:  # noqa: BLE001
                pass
        frappe.db.set_single_value("PARIS Settings", "ask_ai_enabled", had_switch or 0, update_modified=False)
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", None, update_modified=False)
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        if had_type and had_type != "Sales Invoice":
            frappe.db.set_single_value("POS Settings", "invoice_type", had_type)
        frappe.db.commit()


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
    api = url + "/api/method/paris_erp.ask_ai.ask"

    def login(user):
        s = requests.Session()
        s.post(url + "/api/method/login", data={"usr": user, "pwd": PW[user]}, timeout=60)
        return s

    def brief(r):
        codes = re.findall(r"\[([A-Z_]+)\]", r.text)        # the status and the refusal code only, never the body
        return f"{r.status_code} {codes[0] if codes else ''}"

    g = requests.get(url + "/ask-ai", allow_redirects=False, timeout=30)
    check("http_guest_page_redirected_to_login", lambda: (g.status_code in (301, 302) and "/login" in g.headers.get("Location", ""), str(g.status_code)))
    gp = requests.post(api, data={"question": "ازاي؟"}, timeout=30)
    check("http_guest_ask_refused", lambda: (gp.status_code in (401, 403) and "ج.م" not in gp.text, brief(gp)))
    if OWNER in PW:
        so = login(OWNER)
        page = so.get(url + "/ask-ai", allow_redirects=False, timeout=30)
        tok = (re.findall(r'name="csrf-token" content="([^"]+)"', page.text) or [""])[0]
        check("http_owner_page_200_with_token", lambda: (page.status_code == 200 and bool(tok), str(page.status_code)))
        r = so.post(api, data={"question": "ازاي المبيعات؟"}, headers={"X-Frappe-CSRF-Token": tok}, timeout=120)
        ok = r.status_code == 200 and (r.json().get("message") or {}).get("mode") == "ready"
        check("http_owner_ask_falls_back_without_a_key", lambda: (ok, brief(r) if not ok else (r.json()["message"].get("reason") or "")))
        rg = so.get(api, params={"question": "ازاي؟"}, timeout=60)
        check("http_get_refused_post_only", lambda: (rg.status_code >= 400 and "ج.م" not in rg.text, brief(rg)))
    else:
        _info("NOT TESTED over HTTP for the owner: the designated owner is not a TEST user of this run")
    ss = login(U["sysmgr"])
    ps = ss.get(url + "/ask-ai", allow_redirects=False, timeout=30)
    check("http_system_manager_page_403", lambda: (ps.status_code == 403 and "paris_erp.ask_ai" not in ps.text, str(ps.status_code)))
    rs = ss.post(api, data={"question": "ازاي؟"}, timeout=60)
    check("http_system_manager_ask_refused", lambda: (rs.status_code in (400, 403) and "ج.م" not in rs.text, brief(rs)))


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_pai2_runtime", "exec"), {"__name__": "__paris_pai2__"})

print("INFO paris_pai2 end of script", flush=True)
