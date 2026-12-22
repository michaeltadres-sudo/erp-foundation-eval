"""AI-3 (D-127 (3), D-126 rules) the AI dead-stock action plan on a real site: run by paris-features.yml in `bench --site frontend console`
(fake data only, TEST users with random passwords; only CHECK / INFO lines are printed). The model is MOCKED: paris_erp.ai_deadstock._post is
replaced by a recorder in this console process (no call leaves the test machine; the key is a fake one set in memory for this run only).
Checks: the switch (off by default, permission level 1, the owner's alone, logged); off / no key = the ready lines, no call; the facts sent
(no supplier, customer, cost, value or FIFO; a markdown % only when the price stays at or above the owner's floor); the numbers validator (an
invented number = the ready lines, logged); quota and outage = the ready lines; scope (owner every branch; a branch manager his branch only,
never the branch a transfer would go to; another branch refused; cashier, plain user, non-owner System Manager and Guest refused, and
refused people never reach the model); nothing written but the log (no stock entry, no price change, no F19 mark).
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import json
import secrets

import frappe
import frappe.client  # noqa: F401
from frappe.utils import add_days, flt, getdate, nowdate

SYS = "paris_ai3"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)
MONEY = ("rate", "cost", "amount", "price", "margin", "valuation", "value")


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
    email = f"ai3.{key}.{TAG}@example.com"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"AI3 {key}", "send_welcome_email": 0,
                        "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_warehouse(key):
    w = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"AI3 {key} {TAG}", "company": COMPANY})
    w.insert(ignore_permissions=True)
    return w.name


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST AI3 {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST AI3 dead stock profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def buy(sup, wh, lines, day, season):
    pr = frappe.get_doc({"doctype": "Purchase Receipt", "supplier": sup, "company": COMPANY, "set_warehouse": wh, "set_posting_time": 1,
                         "posting_date": str(day), "posting_time": "09:00:00",
                         "items": [{"item_code": i, "qty": q, "rate": r, "price_list_rate": r, "warehouse": wh, "paris_season": season} for i, q, r in lines]})
    pr.insert(ignore_permissions=True)
    pr.submit()
    return pr.name


def sell(wh, lines, customer, day):
    si = frappe.get_doc({"doctype": "Sales Invoice", "customer": customer, "company": COMPANY, "update_stock": 1, "set_warehouse": wh,
                         "set_posting_time": 1, "posting_date": str(day), "posting_time": "12:00:00", "due_date": str(day),
                         "selling_price_list": "TEST RETAIL", "items": [{"item_code": i, "qty": q, "rate": 100, "warehouse": wh} for i, q in lines]})
    si.insert(ignore_permissions=True)
    si.submit()
    return si.name


def rule(owner_user, user, action, decision, branch=None):
    def mk():
        r = frappe.get_doc({"doctype": "PARIS Permission Rule", "user": user, "action": action, "decision": decision, "branch": branch,
                            "reason": f"TEST AI3 rule for run {TAG} ({action} {decision})"})
        try:
            r.insert(ignore_permissions=True)      # the role check aside: the rule's own owner-only check still runs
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
        doc.limit_change_reason = f"TEST AI3 dead stock settings change number {REASON_N[0]} for run {TAG}"
        doc.save()
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        return True
    return as_user(user, mk)


DSA_FIELDS = ("dsa_no_sale_days", "dsa_sell_through_pct", "dsa_min_age_days", "dsa_markdown_pct", "dsa_bundle_max_qty", "dsa_return_suppliers")


def find(rows, branch, item):
    r = [x for x in rows if x["branch"] == branch and x["item_code"] == item]
    return r[0] if len(r) == 1 else None


def money_keys(obj):
    found = set()
    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if any(w in str(k).lower() for w in MONEY):
                    found.add(k)
                walk(v)
        elif isinstance(o, (list, tuple)):
            for v in o:
                walk(v)
    walk(obj)
    return sorted(found)



def run():
    from paris_erp import ai_deadstock as A3
    from paris_erp import owner as OW
    frappe.set_user("Administrator")
    _info(f"start run {TAG}")
    raw_had = {f: frappe.db.sql("select value from `tabSingles` where doctype='PARIS Settings' and field=%s", (f,))
               for f in DSA_FIELDS + ("ai_deadstock_enabled", "owner_account")}
    conf = frappe.local.conf
    had_conf = {k: conf.get(k) for k in ("paris_gemini_api_key", "paris_gemini_model")}
    real_post = A3._post
    rules = []
    try:
        _run(A3, OW, rules, conf)
    finally:
        A3._post = real_post
        for k, v in had_conf.items():
            conf[k] = v
        for n in rules:
            try:
                drop_rule(OW.owner_account() or "Administrator", n)
            except Exception as e:  # noqa: BLE001
                _info(f"rule {n} not removed: {_err(e)}")
        frappe.db.sql("update `tabItem` set `disabled` = 1 where `item_code` like %s", (f"TEST-AI3-%-{TAG}",))
        for f, had in raw_had.items():
            if had:
                frappe.db.set_single_value("PARIS Settings", f, had[0][0], update_modified=False)
            else:
                frappe.db.sql("delete from `tabSingles` where doctype='PARIS Settings' and field=%s", (f,))
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()
        check("cleanup_no_ai3_item_is_the_first_priced_item", lambda: (not frappe.db.exists("Item", {"item_code": ["like", f"TEST-AI3-%-{TAG}"], "disabled": 0}), ""))
        _info("settings restored")


def _run(A3, OW, rules, conf):
    today = getdate(nowdate())

    def D(n):
        return add_days(today, -n)
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST AI3 Customer Hoda {TAG}", "customer_type": "Individual",
                           "customer_group": base.customer_group, "territory": base.territory}).insert(ignore_permissions=True).name
    sg = frappe.get_all("Supplier Group", filters={"is_group": 0}, pluck="name", limit=1) or frappe.get_all("Supplier Group", pluck="name", limit=1)
    SUP_NAME = f"TEST AI3 Supplier Karim {TAG}"
    SA = frappe.get_doc({"doctype": "Supplier", "supplier_name": SUP_NAME, "supplier_group": sg[0]}).insert(ignore_permissions=True).name
    G = frappe.get_doc({"doctype": "Item Group", "item_group_name": f"AI3 G {TAG}", "parent_item_group": "All Item Groups", "is_group": 0}).insert(ignore_permissions=True).name
    season = None
    for _i in range(40):
        y = 2050 + secrets.randbelow(49)
        if not frappe.db.exists("PARIS Season", f"Summer {y}"):
            season = frappe.get_doc({"doctype": "PARIS Season", "season_type": "Summer", "year": y, "season_name": f"Summer {y}",
                                     "start_date": str(D(150)), "end_date": str(add_days(today, 30)), "enabled": 1}).insert(ignore_permissions=True).name
            break
    I = {}
    for key, price in (("X", 100), ("Y", 100), ("Z", 45)):
        code = f"TEST-AI3-{key}-{TAG}"
        frappe.get_doc({"doctype": "Item", "item_code": code, "item_name": f"جاكت تجربة {key} {TAG}", "item_group": G, "stock_uom": "Nos",
                        "is_stock_item": 1, "paris_season": season}).insert(ignore_permissions=True)
        frappe.get_doc({"doctype": "Item Price", "item_code": code, "price_list": "TEST RETAIL", "price_list_rate": price}).insert(ignore_permissions=True)
        I[key] = code
    W1, W2 = make_warehouse("W1"), make_warehouse("W2")
    U = {"mgr1": make_user("mgr1", ["PARIS Branch Manager"]), "cashier": make_user("cash", ["PARIS Cashier"]), "sysmgr": make_user("sys", ["System Manager"]),
         "plain": make_user("plain", []), "owner_t": make_user("ownr", ["System Manager"])}
    make_profile("P1", W1, [U["cashier"], U["mgr1"]], cust)
    make_profile("P2", W2, [make_user("cash2", ["PARIS Cashier"])], cust)
    for f, v in (("dsa_no_sale_days", 60), ("dsa_sell_through_pct", 20), ("dsa_min_age_days", 30), ("dsa_markdown_pct", 20),
                 ("dsa_bundle_max_qty", 2), ("dsa_return_suppliers", "")):
        frappe.db.set_single_value("PARIS Settings", f, v, update_modified=False)
    if not OW.owner_account():
        frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)
    frappe.db.set_single_value("PARIS Settings", "ai_deadstock_enabled", 0, update_modified=False)
    frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
    frappe.db.commit()
    OWNER = OW.owner_account()
    # X: 10 in W1 and 10 in W2 long ago, sells in W2 lately, not in W1 -> transfer W1 -> W2; Y: 10 in W1 never sold (price 100, cost 40) ->
    # markdown within the floor; Z: 10 in W1 never sold (price 45, cost 40) -> a markdown would go below the floor
    buy(SA, W1, [(I["X"], 10, 40), (I["Y"], 10, 40), (I["Z"], 10, 40)], D(100), season)
    buy(SA, W2, [(I["X"], 10, 40)], D(100), season)
    sell(W2, [(I["X"], 4)], cust, D(10))
    frappe.db.commit()
    check("setup_season_made", lambda: (bool(season), str(season)))
    check("owner_designated_for_this_run", lambda: (bool(OWNER), ""))

    KEY = "TEST-GEMINI-KEY-" + secrets.token_hex(8)
    calls = []
    reply = {"text": None, "status": 200, "raise": None}

    def fake(url, body, key, timeout):
        calls.append({"url": url, "body": json.dumps(body, ensure_ascii=False), "key": key})
        if reply["raise"]:
            raise reply["raise"]
        if reply["status"] != 200:
            return reply["status"], {"error": {"code": reply["status"], "message": "quota"}}
        return 200, {"candidates": [{"content": {"parts": [{"text": reply["text"]}]}, "finishReason": "STOP"}]}
    A3._post = fake

    def mine(lines):
        return [ln for ln in lines if TAG in ln]

    def counts():
        return (frappe.db.count("Stock Entry"), frappe.db.count("Item Price"), frappe.db.count("PARIS Audit Log", {"event": "dead_stock_mark"}))

    # ---------------------------------------------------------------- the switch
    meta = frappe.get_meta("PARIS Settings").get_field("ai_deadstock_enabled")
    check("switch_field_off_by_default_owner_level", lambda: (meta is not None and str(meta.default) == "0" and meta.permlevel == 1, ""))

    def turn(user, on):
        doc = frappe.get_doc("PARIS Settings")
        doc.ai_deadstock_enabled = 1 if on else 0
        return as_user(user, lambda: A3.validate_settings(doc))
    check("system_manager_cannot_switch_on", lambda: refused(lambda: turn(U["sysmgr"], True), "OWNER_ONLY"))
    check("administrator_cannot_switch_on_once_owner_designated", lambda: refused(lambda: turn("Administrator", True), "OWNER_ONLY"))
    check("branch_manager_cannot_switch_on", lambda: refused(lambda: turn(U["mgr1"], True), "OWNER_ONLY"))

    # ---------------------------------------------------------------- off: the ready lines, no call
    conf["paris_gemini_api_key"], conf["paris_gemini_model"] = KEY, "gemini-2.5-flash"
    before = counts()
    r_off = as_user(OWNER, lambda: A3.plan(branch=W1))
    lines_off = mine(r_off["lines"])
    _info(f"ready lines {lines_off}")
    check("switch_off_ready_lines_no_call", lambda: (r_off["mode"] == "fallback" and r_off["reason"] == "switched_off" and not calls and len(lines_off) == 3,
                                                    f"{r_off['mode']} {r_off['reason']} calls={len(calls)} n={len(lines_off)}"))
    check("transfer_line_names_the_selling_branch", lambda: (any("انقل 4" in ln and f"AI3 W2 {TAG}" in ln for ln in lines_off), str(lines_off)[:300]))
    check("markdown_line_within_the_floor", lambda: (any("خفّض" in ln and f"-Y-{TAG}" in ln for ln in lines_off), ""))
    check("no_markdown_below_the_floor", lambda: (any(f"-Z-{TAG}" in ln and "خفّض" not in ln and "تحت الحد" in ln for ln in lines_off), str(lines_off)[:300]))

    # ---------------------------------------------------------------- on: the model's lines, checked
    frappe.db.set_single_value("PARIS Settings", "ai_deadstock_enabled", 1, update_modified=False)
    frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
    frappe.db.commit()
    conf["paris_gemini_api_key"] = None
    r_nk = as_user(OWNER, lambda: A3.plan(branch=W1))
    check("no_key_ready_lines_no_call", lambda: (r_nk["mode"] == "fallback" and r_nk["reason"] == "no_key" and not calls, r_nk["reason"]))
    conf["paris_gemini_api_key"] = KEY
    reply["text"] = f"- جاكت تجربة Y {TAG}: 10 قطع من غير بيع، خفّض 20% ونزّله في الواجهة\n- جاكت تجربة X {TAG}: انقل 4 قطع لمول باريس"
    r_ok = as_user(OWNER, lambda: A3.plan(branch=W1))
    sent = calls[-1]["body"] if calls else ""
    check("model_answer_used", lambda: (r_ok["mode"] == "ai" and r_ok["reason"] == "ok" and len(r_ok["lines"]) == 2, f"{r_ok['mode']} {r_ok['reason']} calls={len(calls)}"))
    check("key_in_header_only_never_in_body", lambda: (bool(calls) and calls[-1]["key"] == KEY and KEY not in sent and KEY not in calls[-1]["url"], ""))
    check("facts_hold_no_supplier_no_customer", lambda: (bool(sent) and SUP_NAME not in sent and "Hoda" not in sent and "Karim" not in sent, ""))
    check("facts_hold_no_cost_or_value", lambda: (bool(sent) and not any(w in sent.lower() for w in ("cost", "fifo", "valuation", "تكلفة", "التكلفة", "قيمة")), ""))
    check("facts_hold_no_markdown_below_the_floor", lambda: ("تحت الحد" in sent and sent.count("%") >= 1, ""))
    reply["text"] = f"- جاكت تجربة Y {TAG}: خفّض 35%"
    r_bad = as_user(OWNER, lambda: A3.plan(branch=W1))
    check("invented_number_ready_lines", lambda: (r_bad["mode"] == "fallback" and r_bad["reason"] == "number" and len(mine(r_bad["lines"])) == 3, r_bad["reason"]))
    check("invented_number_logged", lambda: bool(frappe.db.sql("""select name from `tabPARIS Audit Log` where event='ai_deadstock' and details like %s limit 1""",
                                                               ("%invented_numbers%35%",))))
    reply["status"] = 429
    check("quota_ready_lines", lambda: (as_user(OWNER, lambda: A3.plan(branch=W1))["reason"] == "quota", ""))
    reply["status"], reply["raise"] = 200, RuntimeError("network down")
    check("outage_ready_lines", lambda: (as_user(OWNER, lambda: A3.plan(branch=W1))["reason"] == "outage", ""))
    reply["raise"] = None

    # ---------------------------------------------------------------- scope
    n_calls = len(calls)
    reply["text"] = "- مفيش حاجة"
    r_m = as_user(U["mgr1"], lambda: A3.plan())
    m_body = calls[-1]["body"] if len(calls) > n_calls else ""
    check("branch_manager_sees_his_branch_only", lambda: (r_m["items"] >= 1 and f"AI3 W2 {TAG}" not in m_body and f"AI3 W2 {TAG}" not in str(r_m), str(r_m)[:200]))
    check("branch_manager_other_branch_refused", lambda: refused(lambda: as_user(U["mgr1"], lambda: A3.plan(branch=W2))))
    n_calls = len(calls)
    for key, code in (("cashier", None), ("plain", None), ("sysmgr", "COMPANY_FIGURES")):
        check(f"plan_refused_{key}", lambda key=key, code=code: refused(lambda: as_user(U[key], lambda: A3.plan()), code))
    check("plan_refused_guest", lambda: refused(lambda: as_user("Guest", lambda: A3.plan())))
    check("refused_people_never_reach_the_model", lambda: (len(calls) == n_calls, str(len(calls) - n_calls)))
    check("nothing_written_but_the_log", lambda: (counts() == before, f"{before} -> {counts()}"))

try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_ai3_runtime", "exec"), {"__name__": "__paris_ai3__"})

print("INFO paris_ai3 end of script", flush=True)
