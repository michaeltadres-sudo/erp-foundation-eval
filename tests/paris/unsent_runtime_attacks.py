"""D-145 item 8 (owner, 26 Dec 2026, «آه، ابدأ فيهم»; the study of 20 Dec, points 3 and 4): SALES NOT SENT FROM A DEVICE.

What must hold (CHECK unsent <name>=PASS|FAIL): a till of the cashier's own profile that still holds a sale unsent for two hours or more
alerts the owner and the branch's manager once (desk notification, audit row), never twice for the same oldest sale; a younger one alerts no
one; a till of another profile is refused (NOT_YOUR_PROFILE); a bad report is refused (BAD_PAYLOAD); a sale that reached the server two hours
late alerts them ("late"), and a broken batch never fails the sync. Fake data only. Script shape: one raw string run by exec()."""
SRC = r'''
import re
import secrets

import frappe

SYS = "unsent"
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
    u = frappe.get_doc({"doctype": "User", "email": f"unst.{key}.{TAG}@example.com", "first_name": f"UNST {key}", "send_welcome_email": 0,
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
    from frappe.utils import add_to_date, now_datetime

    from paris_erp import owner as OW
    from paris_erp import unsent_alert as UA

    ROLES_OWNER = ["System Manager", "Accounts Manager", "Sales Manager", "Sales Master Manager", "Stock Manager", "PARIS Owner"]
    had_owner = OW.owner_account()
    BMA = make_user("bma", ["PARIS Branch Manager", "PARIS Cashier"])
    CA = make_user("cash", ["PARIS Cashier"])
    CB = make_user("cashb", ["PARIS Cashier"])
    if not had_owner:
        owner = make_user("owner", ROLES_OWNER)
        frappe.db.commit()
        set_setting("owner_account", owner)
    frappe.db.commit()
    OWNER = OW.owner_account()
    comp = frappe.get_doc("Company", COMPANY)
    cur = comp.default_currency or "EGP"
    PL = frappe.get_doc({"doctype": "Price List", "price_list_name": f"TEST UNST {TAG}", "selling": 1, "currency": cur}).insert(ignore_permissions=True).name
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    walkin = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST UNST walkin {TAG}", "customer_type": "Individual",
                             "customer_group": base.customer_group, "territory": base.territory}).insert(ignore_permissions=True).name
    WA = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"UNST WA {TAG}", "company": COMPANY}).insert(ignore_permissions=True).name
    WB = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"UNST WB {TAG}", "company": COMPANY}).insert(ignore_permissions=True).name
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")

    def make_profile(key, wh, users):
        def go():
            p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST UNST {key} {TAG}", "company": COMPANY, "customer": walkin, "warehouse": wh,
                                "currency": cur, "selling_price_list": PL, "write_off_account": comp.write_off_account,
                                "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 0,
                                "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                                "applicable_for_users": [{"user": u, "default": 0} for u in users], "paris_cash_move_cap": 503,
                                "paris_max_discount_percent": 10, "paris_max_discount_percent_manager": 20,
                                "paris_limit_change_reason": f"TEST UNST unsent sales profile {key} for the runtime run {TAG}"})
            p.insert(ignore_permissions=True)
            return p.name
        return as_user(OWNER, go)
    PA = make_profile("PA", WA, [CA, BMA])
    PB = make_profile("PB", WB, [CB])
    frappe.db.commit()

    def notes(user, word):
        return frappe.get_all("Notification Log", filters={"for_user": user, "subject": ["like", f"%{word}%"]}, pluck="name")
    old = str(add_to_date(now_datetime(), hours=-3))[:19]
    ok, r = attempt(CA, lambda: UA.report(PA, 3, old))
    _out("a_sale_unsent_for_two_hours_alerts", ok and (r or {}).get("alerted") is True, str(r)[:200])
    _out("the_owner_is_told", bool(notes(OWNER, PA)), str(notes(OWNER, PA)))
    _out("the_branch_manager_is_told", bool(notes(BMA, PA)), str(notes(BMA, PA)))
    _out("the_other_branch_cashier_is_not_told", not notes(CB, PA), str(notes(CB, PA)))
    logged = frappe.get_all("PARIS Audit Log", filters={"event": "unsent_sales_alert", "reference_name": PA}, limit=1)
    _out("the_alert_is_logged", bool(logged), str(logged))
    before = len(notes(OWNER, PA))
    ok, r = attempt(CA, lambda: UA.report(PA, 4, old))
    _out("the_same_oldest_sale_alerts_once", ok and (r or {}).get("alerted") is False and len(notes(OWNER, PA)) == before, f"{r} {len(notes(OWNER, PA))}")
    young = str(add_to_date(now_datetime(), minutes=-30))[:19]
    older = str(add_to_date(now_datetime(), hours=-4))[:19]
    ok, r = attempt(BMA, lambda: UA.report(PA, 4, older))
    _out("another_time_or_person_on_the_same_till_alerts_once", ok and (r or {}).get("alerted") is False and len(notes(OWNER, PA)) == before,
         f"{r} {len(notes(OWNER, PA))}")
    ok, r = attempt(BMA, lambda: UA.report(PA, 1, young))
    _out("a_younger_sale_alerts_no_one", ok and (r or {}).get("alerted") is False, str(r)[:200])
    ok, r = attempt(CA, lambda: UA.report(PB, 3, old))
    _out("a_till_of_another_profile_is_refused", not ok and "NOT_YOUR_PROFILE" in str(r), str(r)[:200])
    future = str(add_to_date(now_datetime(), hours=3))[:19]
    for label, args in (("negative", (PA, -1, old)), ("future", (PA, 1, future)), ("not_a_date", (PA, 1, "yesterday")), ("huge", (PA, 10 ** 7, old))):
        ok, r = attempt(CA, lambda args=args: UA.report(*args))
        _out(f"a_bad_report_is_refused_{label}", not ok and "BAD_PAYLOAD" in str(r), str(r)[:160])
    ok, r = attempt(CA, lambda: UA.report(PA, 0, None))
    _out("nothing_pending_is_fine", ok and (r or {}).get("alerted") is False, str(r)[:160])
    late = str(add_to_date(now_datetime(), hours=-5))[:19]
    uid = f"unst-{TAG}"
    ok, r = attempt(CA, lambda: UA.late_arrivals([{"client_uuid": uid, "pos_profile": PA, "offline_created_at": late}],
                                                 [{"client_uuid": uid, "status": "created", "invoice": "X"}]))
    _out("a_sale_that_arrived_late_alerts", ok and bool(notes(OWNER, "متأخر")) and bool(notes(BMA, "متأخر")), f"{r} {notes(OWNER, 'متأخر')}")
    uid2 = f"unst2-{TAG}"
    ok, r = attempt(CA, lambda: UA.late_arrivals([{"client_uuid": uid2, "pos_profile": PA, "offline_created_at": late},
                                                  {"client_uuid": uid2, "pos_profile": PB, "offline_created_at": late}],
                                                 [{"client_uuid": uid2, "status": "created"}, {"client_uuid": uid2, "status": "duplicate"}]))
    _out("a_late_sale_never_alerts_a_till_he_does_not_work_on", ok and not notes(CB, "متأخر") and
         not frappe.get_all("PARIS Audit Log", filters={"event": "unsent_sales_alert", "reference_name": PB}, limit=1), f"{r} {notes(CB, 'متأخر')}")
    ok, r = attempt(CA, lambda: UA.late_arrivals([None, {"client_uuid": 5}], "not a list"))
    _out("a_broken_batch_never_fails_the_sync", ok, str(r)[:160])
    ok, r = attempt(CA, lambda: UA.late_arrivals([{"client_uuid": "y", "pos_profile": PA, "offline_created_at": young}],
                                                 [{"client_uuid": "y", "status": "created"}]))
    _out("a_sale_on_time_alerts_no_one", ok and (r or 0) == 0, str(r))
    for n in frappe.get_all("Notification Log", filters={"subject": ["like", f"%{TAG}%"]}, pluck="name"):
        frappe.delete_doc("Notification Log", n, ignore_permissions=True, force=True)
    frappe.db.commit()

try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_unsent_runtime", "exec"), {"__name__": "__paris_unsent__"})

print("INFO unsent end of script", flush=True)
