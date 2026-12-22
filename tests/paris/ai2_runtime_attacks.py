"""AI-2 (D-127 (2), D-126 rules) the AI cashier pattern watch on a real site: run by paris-features.yml in `bench --site frontend console`
(fake data only, TEST users with random passwords; only CHECK / INFO lines are printed). The model is MOCKED: paris_erp.ai_cashier._post is a
recorder in this console process (no call leaves the test machine; the key is a fake one set in memory for this run only). Fake invoice rows:
TEST invoices are submitted normally, then some are flagged as returns or cancelled directly in the table (the watch only reads the flags).
Checks: the switch (off by default, owner level, owner's alone); the owner alone sees the watch (branch manager, cashier, accountant, non-owner
System Manager, Administrator once an owner is designated, Guest refused, and refused people never reach the model); the lead (returns far
above the other cashiers of the branch); off / no key = the ready lines with the name put back, no call; the facts sent hold no name, e-mail or
phone (pseudonyms only); an invented number or an accusing word = the ready lines, logged; nothing written but the log.
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import json
import secrets

import frappe
import frappe.client  # noqa: F401
from frappe.utils import add_days, flt, getdate, nowdate

SYS = "paris_ai2"
COMPANY = "TEST PARIS GROUP"
TAG = "".join(secrets.choice("abcdefghjkmnpqrstuvwxyz") for _ in range(6))      # letters only: a six-digit tag in a branch name reads as a phone number (CI 51179430952)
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


def make_user(key, roles, first=None, last=None):
    email = f"ai2.{key}.{TAG}@example.com"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": first or f"AI2 {key}", "last_name": last, "send_welcome_email": 0,
                        "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_warehouse(key):
    w = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"AI2 {key} {TAG}", "company": COMPANY})
    w.insert(ignore_permissions=True)
    return w.name


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST AI2 {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST AI2 dead stock profile {key} made for the runtime run {TAG}"})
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
                            "reason": f"TEST AI2 rule for run {TAG} ({action} {decision})"})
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
        doc.limit_change_reason = f"TEST AI2 dead stock settings change number {REASON_N[0]} for run {TAG}"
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
    from paris_erp import ai_cashier as A2
    from paris_erp import owner as OW
    frappe.set_user("Administrator")
    _info(f"start run {TAG}")
    raw_had = {f: frappe.db.sql("select value from `tabSingles` where doctype='PARIS Settings' and field=%s", (f,)) for f in ("ai_cashier_watch_enabled", "owner_account")}
    conf = frappe.local.conf
    had_conf = {k: conf.get(k) for k in ("paris_gemini_api_key", "paris_gemini_model")}
    real_post = A2._post
    try:
        _run(A2, OW, conf)
    finally:
        A2._post = real_post
        for k, v in had_conf.items():
            conf[k] = v
        frappe.db.sql("update `tabItem` set `disabled` = 1 where `item_code` like %s", (f"TEST-AI2-%-{TAG}",))
        for f, had in raw_had.items():
            if had:
                frappe.db.set_single_value("PARIS Settings", f, had[0][0], update_modified=False)
            else:
                frappe.db.sql("delete from `tabSingles` where doctype='PARIS Settings' and field=%s", (f,))
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()
        check("cleanup_no_ai2_item_is_the_first_priced_item", lambda: (not frappe.db.exists("Item", {"item_code": ["like", f"TEST-AI2-%-{TAG}"], "disabled": 0}), ""))
        _info("settings restored")


def _run(A2, OW, conf):
    today = getdate(nowdate())
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST AI2 Customer {TAG}", "customer_type": "Individual",
                           "customer_group": base.customer_group, "territory": base.territory}).insert(ignore_permissions=True).name
    grp = frappe.get_all("Item Group", filters={"is_group": 0}, pluck="name", limit=1)[0]
    item = f"TEST-AI2-A-{TAG}"
    frappe.get_doc({"doctype": "Item", "item_code": item, "item_name": item, "item_group": grp, "stock_uom": "Nos", "is_stock_item": 0}).insert(ignore_permissions=True)
    W1 = make_warehouse("W1")
    LAST = f"Samiraname{TAG}"
    U = {"a": make_user("a", ["PARIS Cashier"], first="Samira", last=LAST), "b": make_user("b", ["PARIS Cashier"]), "c": make_user("c", ["PARIS Cashier"]),
         "mgr": make_user("mgr", ["PARIS Branch Manager"]), "acc": make_user("acc", ["Accounts Manager"]), "sysmgr": make_user("sys", ["System Manager"]),
         "owner_t": make_user("ownr", ["System Manager"])}
    P1 = make_profile("P1", W1, [U["a"], U["b"], U["c"], U["mgr"]], cust)
    if not OW.owner_account():
        frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)
    frappe.db.set_single_value("PARIS Settings", "ai_cashier_watch_enabled", 0, update_modified=False)
    frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
    frappe.db.commit()
    OWNER = OW.owner_account()
    a_full = frappe.db.get_value("User", U["a"], "full_name")

    def sale(user, n, returns=0):
        made = []
        for _i in range(n):
            si = frappe.get_doc({"doctype": "Sales Invoice", "customer": cust, "company": COMPANY, "posting_date": str(today), "due_date": str(today),
                                 "pos_profile": P1, "selling_price_list": "TEST RETAIL", "items": [{"item_code": item, "qty": 1, "rate": 100, "price_list_rate": 100}],
                                 # pos_guard: a POS sale made outside the cashier screen is a logged exception and needs its reason (CI 51156703307)
                                 # and a new reason for each document (REASON_REPEATED, CI 51167667852)
                                 "paris_exception_reason": f"TEST AI2 fake sale number {len(made) + 1} of {user} for the cashier pattern watch run {TAG}"})
            si.insert(ignore_permissions=True)
            si.submit()
            made.append(si.name)
        frappe.db.sql("update `tabSales Invoice` set `owner` = %s where `name` in %s", (user, tuple(made)))
        if returns:
            frappe.db.sql("update `tabSales Invoice` set `is_return` = 1 where `name` in %s", (tuple(made[:returns]),))
        frappe.db.commit()
    sale(U["a"], 20, returns=8)
    sale(U["b"], 12)
    sale(U["c"], 12, returns=1)
    check("setup_owner_designated", lambda: (bool(OWNER), ""))

    KEY = "TEST-GEMINI-KEY-" + secrets.token_hex(8)
    calls = []
    reply = {"text": None, "status": 200}

    def fake(url, body, key, timeout):
        calls.append({"url": url, "body": json.dumps(body, ensure_ascii=False), "key": key})
        if reply["status"] != 200:
            return reply["status"], {"error": {"code": reply["status"]}}
        return 200, {"candidates": [{"content": {"parts": [{"text": reply["text"]}]}, "finishReason": "STOP"}]}
    A2._post = fake

    meta = frappe.get_meta("PARIS Settings").get_field("ai_cashier_watch_enabled")
    check("switch_field_off_by_default_owner_level", lambda: (meta is not None and str(meta.default) == "0" and meta.permlevel == 1, ""))

    def turn(user, on):
        doc = frappe.get_doc("PARIS Settings")
        doc.ai_cashier_watch_enabled = 1 if on else 0
        return as_user(user, lambda: A2.validate_settings(doc))
    check("system_manager_cannot_switch_on", lambda: refused(lambda: turn(U["sysmgr"], True), "OWNER_ONLY"))
    check("administrator_cannot_switch_on_once_owner_designated", lambda: refused(lambda: turn("Administrator", True), "OWNER_ONLY"))

    # ---------------------------------------------------------------- who
    for key in ("mgr", "a", "acc", "sysmgr"):
        check(f"watch_refused_{key}", lambda key=key: refused(lambda: as_user(U[key], lambda: A2.watch()), "NOT_ALLOWED"))
    check("watch_refused_administrator_once_owner_designated", lambda: refused(lambda: as_user("Administrator", lambda: A2.watch()), "NOT_ALLOWED"))
    check("watch_refused_guest", lambda: refused(lambda: as_user("Guest", lambda: A2.watch())))
    check("refused_people_never_reach_the_model", lambda: (not calls, str(len(calls))))

    # ---------------------------------------------------------------- off: the ready lines with the name
    conf["paris_gemini_api_key"], conf["paris_gemini_model"] = KEY, "gemini-2.5-flash"
    n_si = frappe.db.count("Sales Invoice")
    r_off = as_user(OWNER, lambda: A2.watch())
    mine = [ln for ln in r_off["lines"] if a_full in ln]
    _info(f"ready lines {r_off['lines']}")
    check("lead_found_for_the_many_returns", lambda: (r_off["mode"] == "fallback" and r_off["reason"] == "switched_off" and len(mine) == 1 and "8" in mine[0], str(r_off)[:300]))
    check("other_cashiers_not_listed", lambda: (not any(frappe.db.get_value("User", U[k], "full_name") in ln for k in ("b", "c") for ln in r_off["lines"]), ""))
    check("switch_off_no_call", lambda: (not calls, str(len(calls))))
    check("lead_is_check_this_not_an_accusation", lambda: ("مش اتهام" in r_off["note"] and all(ln.startswith("راجع") for ln in r_off["lines"]), ""))

    # ---------------------------------------------------------------- on
    frappe.db.set_single_value("PARIS Settings", "ai_cashier_watch_enabled", 1, update_modified=False)
    frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
    frappe.db.commit()
    conf["paris_gemini_api_key"] = None
    check("no_key_ready_lines_no_call", lambda: (as_user(OWNER, lambda: A2.watch())["reason"] == "no_key" and not calls, ""))
    conf["paris_gemini_api_key"] = KEY
    reply["text"] = "- كاشير-أ: المرتجعات 8، راجع فواتير المرتجع معاه"          # D-072: the average is per 100 invoices now (Gemini R30 claim 4); the answer keeps a number of the facts only
    r_ok = as_user(OWNER, lambda: A2.watch())
    sent = calls[-1]["body"] if calls else ""
    check("model_answer_used", lambda: (r_ok["mode"] == "ai" and any(a_full in ln for ln in r_ok["lines"]), str(r_ok)[:300]))
    check("names_never_sent", lambda: (bool(sent) and "Samira" not in sent and LAST not in sent and "@" not in sent and "كاشير-" in sent, sent[:200]))
    check("key_in_header_only", lambda: (bool(calls) and calls[-1]["key"] == KEY and KEY not in sent, ""))
    reply["text"] = "- كاشير-أ: المرتجعات 9"
    r_bad = as_user(OWNER, lambda: A2.watch())
    check("invented_number_ready_lines", lambda: (r_bad["mode"] == "fallback" and r_bad["reason"] == "number", r_bad["reason"]))
    reply["text"] = "- كاشير-أ سرق من الدرج"
    r_acc = as_user(OWNER, lambda: A2.watch())
    check("accusing_answer_refused", lambda: (r_acc["mode"] == "fallback" and r_acc["reason"] == "accusing", r_acc["reason"]))
    check("refusals_logged", lambda: frappe.db.count("PARIS Audit Log", {"event": "ai_cashier_watch"}) >= 3)
    reply["status"] = 429
    check("quota_ready_lines", lambda: (as_user(OWNER, lambda: A2.watch())["reason"] == "quota", ""))
    check("nothing_written_but_the_log", lambda: (frappe.db.count("Sales Invoice") == n_si and not frappe.db.exists("PARIS WhatsApp Message", {"message": ["like", f"%{LAST}%"]}), ""))

try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_ai2_runtime", "exec"), {"__name__": "__paris_ai2__"})

print("INFO paris_ai2 end of script", flush=True)
