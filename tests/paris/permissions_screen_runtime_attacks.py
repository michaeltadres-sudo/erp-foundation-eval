"""D-145 item 7 (owner, 26 Dec 2026, «آه، ابدأ فيهم»): THE OWNER'S PERMISSIONS SCREEN ON THE PHONE.

What must hold (CHECK permissions_screen <name>=PASS|FAIL): every call is the owner's (a non-owner System Manager, a branch manager and a
cashier are refused OWNER_ONLY); the catalogue's actions are the program's; the people list holds the staff, not the owner; a person's page
shows each action's default from his job and what holds now; a change is a PARIS Permission Rule the program's own check then follows
(block, ask, allow; for every branch or one he works in; with an end date); back to the default removes the rule; a bad action, decision,
duration, branch he does not work in, or a short reason is refused; «إيقاف كل صلاحياته» blocks every action. Fake data only."""
SRC = r'''
import re
import secrets

import frappe

SYS = "permissions_screen"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)
SETTINGS_KEYS = ("owner_account",)


def _clean(s, n=400):
    return re.sub(r"\s+", " ", str(s or "")).replace("=", ":").replace("Traceback", "Tb")[:n]


def _out(name, ok, detail=""):
    print(f"CHECK {SYS} {name}={'PASS' if ok else 'FAIL'} {_clean(detail)}".rstrip(), flush=True)


def _info(msg):
    print(f"INFO {SYS} {msg}", flush=True)


def _err(e):
    msg = str(e)
    if not msg.strip():
        log = [str(m.get("message") if isinstance(m, dict) else m) for m in (getattr(frappe.local, "message_log", None) or [])][-1:]
        msg = " ".join(log)
    return f"{type(e).__name__}: {msg[:300]}".replace("\n", " ")


def _code(text):
    m = re.search(r"\[([A-Z][A-Z0-9_]{2,})\]", text or "")
    return m.group(1) if m else None


def as_user(user, fn):
    from paris_erp import branch as B
    frappe.set_user(user)
    B.clear_cache()
    try:
        return fn()
    finally:
        frappe.set_user("Administrator")
        B.clear_cache()


def attempt(user, fn):
    """(ok, result or error text); the transaction is rolled back after a refusal."""
    try:
        r = as_user(user, fn)
        frappe.db.commit()
        return True, r
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        frappe.local.message_log = []
        return False, _err(e)


def make_user(key, roles):
    u = frappe.get_doc({"doctype": "User", "email": f"prms.{key}.{TAG}@example.com", "first_name": f"PRMS {key}", "send_welcome_email": 0,
                        "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return u.name


def set_setting(field, value):
    frappe.db.sql("delete from `tabSingles` where doctype='PARIS Settings' and field=%s", (field,))
    if value is not None:
        frappe.db.sql("insert into `tabSingles` (doctype, field, value) values ('PARIS Settings', %s, %s)", (field, str(value)))
    frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
    frappe.db.commit()


def run():
    frappe.set_user("Administrator")
    raw = {k: frappe.db.sql("select value from `tabSingles` where doctype='PARIS Settings' and field=%s", (k,)) for k in SETTINGS_KEYS}
    try:
        _run()
    finally:
        frappe.set_user("Administrator")
        frappe.db.rollback()
        for k, v in raw.items():
            set_setting(k, v[0][0] if v else None)
        _info("settings restored")


def _run():
    from frappe.utils import add_days, getdate

    from paris_erp import owner as OW
    from paris_erp import permission_rules as PR
    from paris_erp import permissions_screen as PS

    ROLES_OWNER = ["System Manager", "Accounts Manager", "Sales Manager", "Sales Master Manager", "Stock Manager", "PARIS Owner"]
    had_owner = OW.owner_account()
    BMA = make_user("bma", ["PARIS Branch Manager", "PARIS Cashier"])
    CA = make_user("cash", ["PARIS Cashier"])
    SYSM = make_user("sysm", ["System Manager"])
    if not had_owner:
        owner = make_user("owner", ROLES_OWNER)
        frappe.db.commit()
        set_setting("owner_account", owner)
    frappe.db.commit()
    OWNER = OW.owner_account()
    comp = frappe.get_doc("Company", COMPANY)
    cur = comp.default_currency or "EGP"
    PL = frappe.get_doc({"doctype": "Price List", "price_list_name": f"TEST PRMS {TAG}", "selling": 1, "currency": cur}).insert(ignore_permissions=True).name
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    walkin = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST PRMS walkin {TAG}", "customer_type": "Individual",
                             "customer_group": base.customer_group, "territory": base.territory}).insert(ignore_permissions=True).name
    WA = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"PRMS WA {TAG}", "company": COMPANY}).insert(ignore_permissions=True).name
    WB = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"PRMS WB {TAG}", "company": COMPANY}).insert(ignore_permissions=True).name
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")

    def go():
        p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST PRMS PA {TAG}", "company": COMPANY, "customer": walkin, "warehouse": WA,
                            "currency": cur, "selling_price_list": PL, "write_off_account": comp.write_off_account,
                            "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 0,
                            "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                            "applicable_for_users": [{"user": u, "default": 0} for u in (CA, BMA)], "paris_cash_move_cap": 503,
                            "paris_max_discount_percent": 10, "paris_max_discount_percent_manager": 20,
                            "paris_limit_change_reason": f"TEST PRMS permissions screen profile for the runtime run {TAG}"})
        p.insert(ignore_permissions=True)
        return p.name
    as_user(OWNER, go)
    frappe.db.commit()
    WHY = f"TEST PRMS runtime check {TAG} reason"

    for who, key in ((SYSM, "system_manager"), (BMA, "branch_manager"), (CA, "cashier")):
        for fn, args in (("catalogue", ()), ("people", ()), ("person", (CA,)), ("set_rule", (CA, "EXP-VIEW", "Block", WHY)),
                         ("stop_all", (CA, WHY))):
            ok, r = attempt(who, lambda fn=fn, args=args: getattr(PS, fn)(*args))
            _out(f"{key}_refused_{fn}", not ok and "OWNER_ONLY" in str(r), str(r)[:140])
    ok, cat = attempt(OWNER, PS.catalogue)
    acts = {a["action"] for g in (cat or {}).get("groups", []) for a in g["actions"]} if ok else set()
    _out("the_catalogue_holds_the_programs_actions", ok and {"EXP-VIEW", "STK-OPEN", "DISC-GIVE", "HO-SEND"} <= acts and len(acts) > 100, str(len(acts)))
    ok, ppl = attempt(OWNER, PS.people)
    users = {p["user"] for p in (ppl or {}).get("people", [])} if ok else set()
    _out("the_people_list_holds_the_staff_not_the_owner", ok and {CA, BMA} <= users and OWNER not in users, str(sorted(users))[:200])
    ok, per = attempt(OWNER, lambda: PS.person(BMA))
    rows = {a["action"]: a for g in (per or {}).get("groups", []) for a in g["actions"]} if ok else {}
    _out("a_person_shows_each_actions_default_and_what_holds", ok and rows.get("EXP-VIEW", {}).get("default") in ("Grant", "Block")
         and rows.get("EXP-VIEW", {}).get("now") == PR.decide(BMA, "EXP-VIEW", PS._defaults().get("EXP-VIEW", ())), str(rows.get("EXP-VIEW"))[:200])

    ok, r = attempt(OWNER, lambda: PS.set_rule(BMA, "EXP-VIEW", "Block", WHY))
    _out("block_is_a_rule_the_program_follows", ok and PR.decide(BMA, "EXP-VIEW", ("PARIS Branch Manager",)) == "Block", str(r)[:200])
    ok, r = attempt(OWNER, lambda: PS.set_rule(BMA, "EXP-VIEW", "Ask", WHY, None, "week"))
    vu = frappe.db.get_value("PARIS Permission Rule", {"user": BMA, "action": "EXP-VIEW"}, "valid_until")
    _out("ask_for_a_week_changes_the_same_rule", ok and PR.decide(BMA, "EXP-VIEW", ("PARIS Branch Manager",)) == "Ask"
         and str(vu) == str(add_days(getdate(), 7)) and frappe.db.count("PARIS Permission Rule", {"user": BMA, "action": "EXP-VIEW"}) == 1, f"{r} {vu}")
    ok, r = attempt(OWNER, lambda: PS.set_rule(BMA, "EXP-VIEW", "Default", WHY))
    _out("back_to_the_default_removes_the_rule", ok and not frappe.db.exists("PARIS Permission Rule", {"user": BMA, "action": "EXP-VIEW"}), str(r)[:200])
    ok, r = attempt(OWNER, lambda: PS.set_rule(CA, "DISC-GIVE", "Grant", WHY, WA, "month"))
    _out("a_rule_for_his_branch", ok and PR.decide(CA, "DISC-GIVE", (), WA) == "Grant", str(r)[:200])
    ok, r = attempt(OWNER, lambda: PS.set_rule(CA, "DISC-GIVE", "Grant", WHY, WB))
    _out("a_branch_he_does_not_work_in_is_refused", not ok and "NOT_HIS_BRANCH" in str(r), str(r)[:200])
    ok, r = attempt(OWNER, lambda: PS.set_rule(CA, "DISC-GIVE", "Default", WHY, WB))
    _out("default_for_a_branch_with_no_rule_is_fine", ok, str(r)[:160])
    for label, args in (("unknown_action", (CA, "NOPE-ACTION", "Block", WHY)), ("bad_decision", (CA, "EXP-VIEW", "Maybe", WHY)),
                        ("bad_duration", (CA, "EXP-VIEW", "Block", WHY, None, "forever")), ("past_date", (CA, "EXP-VIEW", "Block", WHY, None, "2020-01-01")),
                        ("short_reason", (CA, "EXP-VIEW", "Block", "short")), ("the_owner_himself", (OWNER, "EXP-VIEW", "Block", WHY))):
        ok, r = attempt(OWNER, lambda args=args: PS.set_rule(*args))
        _out(f"refused_{label}", not ok and ("BAD_PAYLOAD" in str(r) or "NOT_A_PERSON" in str(r)), str(r)[:160])
    ok, r = attempt(OWNER, lambda: PS.stop_all(CA, WHY))
    n = frappe.db.count("PARIS Permission Rule", {"user": CA, "decision": "Block", "branch": ["is", "not set"]})
    _out("stop_all_blocks_every_action", ok and n == len(acts) and PR.decide(CA, "EXP-RECORD", ("PARIS Cashier", "PARIS Branch Manager")) == "Block", f"{r} {n}/{len(acts)}")
    _out("stop_all_also_blocks_his_branch_rule", PR.decide(CA, "DISC-GIVE", (), WA) == "Block", PR.decide(CA, "DISC-GIVE", (), WA))
    ok, per = attempt(OWNER, lambda: PS.person(CA))
    rows = {a["action"]: a for g in (per or {}).get("groups", []) for a in g["actions"]} if ok else {}
    _out("the_exchange_default_is_his_own_roles", ok and rows.get("EXC-EXCHANGE", {}).get("default") == "Grant" and "MSUM-OWNER" not in rows,
         str(rows.get("EXC-EXCHANGE"))[:160])
    logged = frappe.get_all("PARIS Audit Log", filters={"event": "permission_rule", "target_user": CA}, limit=1)
    _out("each_change_is_in_the_log", bool(logged), str(logged))
    for u in (CA, BMA):
        for n in frappe.get_all("PARIS Permission Rule", filters={"user": u}, pluck="name"):
            as_user(OWNER, lambda n=n: frappe.delete_doc("PARIS Permission Rule", n))
    frappe.db.commit()

try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_permissions_screen_runtime", "exec"), {"__name__": "__paris_permissions_screen__"})

print("INFO permissions_screen end of script", flush=True)
