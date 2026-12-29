"""D-145 item 5 (owner, 26 Dec 2026, «آه، ابدأ فيهم»): THE CUSTOMER'S COPY SETTINGS ARE THE OWNER'S, AND THE TILL GETS THEM CHECKED.

What must hold (CHECK receipt <name>=PASS|FAIL): a System Manager who is not the owner, an accounts manager and a cashier are refused changing the
exchange-policy text, the logo or the paper width; the owner changes them with a fresh reason, and the change is logged before and after; a change
without a new reason is refused; the cashier's bootstrap carries the policy, the logo and the width; a private file, another site's address, a path
with '..' or a quote is never sent as the logo; an empty setting is 80 mm with no policy. Fake data only (TEST users, a TEST branch and profile).
Script shape: one raw string run by exec() in a fresh namespace."""
SRC = r'''
import re
import secrets

import frappe

SYS = "receipt"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)
ITEMS = []
SETTINGS_KEYS = ("owner_account", "receipt_policy", "receipt_logo", "receipt_width", "limit_change_reason")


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
    u = frappe.get_doc({"doctype": "User", "email": f"rcpt.{key}.{TAG}@example.com", "first_name": f"RCPT {key}", "send_welcome_email": 0,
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
    from paris_erp import owner as OW
    from paris_erp.api import pos as P

    ROLES_OWNER = ["System Manager", "Accounts Manager", "Sales Manager", "Sales Master Manager", "Stock Manager", "Purchase Manager",
                   "Purchase Master Manager", "Item Manager", "PARIS Owner"]
    had_owner = OW.owner_account()
    SYSM = make_user("sysm", ["System Manager"])
    ACCM = make_user("accm", ["Accounts Manager"])
    CA = make_user("cash", ["PARIS Cashier"])
    if not had_owner:
        owner = make_user("owner", ROLES_OWNER)
        frappe.db.commit()
        set_setting("owner_account", owner)
    frappe.db.commit()
    OWNER = OW.owner_account()
    for k in ("receipt_policy", "receipt_logo", "receipt_width"):
        set_setting(k, None)

    def change(user, values, reason=True):
        def go():
            s = frappe.get_single("PARIS Settings")
            for k, v in values.items():
                setattr(s, k, v)
            if reason:
                s.limit_change_reason = f"TEST RECEIPT run {TAG} the customer's copy settings {secrets.token_hex(3)}"
            s.save(ignore_permissions=True)
            return True
        return attempt(user, go)

    ok, r = change(SYSM, {"receipt_policy": "TEST policy by a system manager"})
    _out("system_manager_who_is_not_the_owner_refused", not ok and "OWNER_ONLY" in str(r), str(r)[:200])
    ok, r = change(ACCM, {"receipt_width": "58"})
    _out("accounts_manager_refused", not ok and ("OWNER_ONLY" in str(r) or "PermissionError" in str(r)), str(r)[:200])
    ok, r = change(CA, {"receipt_logo": "/files/x.png"})
    _out("cashier_refused", not ok and ("OWNER_ONLY" in str(r) or "PermissionError" in str(r)), str(r)[:200])
    POLICY = f"TEST الاستبدال خلال 14 يوم بالفاتورة {TAG}"
    LOGO = f"/files/TEST-logo-{TAG}.png"
    ok, r = change(OWNER, {"receipt_policy": POLICY, "receipt_logo": LOGO, "receipt_width": "58"})
    got = {k: frappe.db.get_single_value("PARIS Settings", k) for k in ("receipt_policy", "receipt_logo", "receipt_width")}
    _out("owner_changes_the_copy_with_a_reason", ok and got == {"receipt_policy": POLICY, "receipt_logo": LOGO, "receipt_width": "58"}, f"{r if not ok else ''} {got}")
    logged = frappe.get_all("PARIS Audit Log", filters={"reference_doctype": "PARIS Settings", "details": ["like", f"%{TAG}%"]}, fields=["details"], limit=5)
    _out("the_change_is_logged_before_and_after", any("receipt_policy" in (x.details or "") and "receipt_width" in (x.details or "") for x in logged), str(len(logged)))
    ok, r = change(OWNER, {"receipt_width": "80"}, reason=False)
    _out("owner_change_without_a_new_reason_refused", not ok and "REASON" in str(r), str(r)[:200])

    # the bootstrap sends the copy's settings to the till, checked
    comp = frappe.get_doc("Company", COMPANY)
    cur = comp.default_currency or "EGP"
    PL = frappe.get_doc({"doctype": "Price List", "price_list_name": f"TEST RCPT {TAG}", "selling": 1, "currency": cur}).insert(ignore_permissions=True).name
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    walkin = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST RCPT walkin {TAG}", "customer_type": "Individual",
                             "customer_group": base.customer_group, "territory": base.territory}).insert(ignore_permissions=True).name
    WA = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"RCPT WA {TAG}", "company": COMPANY}).insert(ignore_permissions=True).name
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")

    def make_profile():
        p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST RCPT PA {TAG}", "company": COMPANY, "customer": walkin, "warehouse": WA,
                            "currency": cur, "selling_price_list": PL, "write_off_account": comp.write_off_account,
                            "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 0,
                            "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                            "applicable_for_users": [{"user": CA, "default": 1}], "paris_cash_move_cap": 503,
                            "paris_max_discount_percent": 10, "paris_max_discount_percent_manager": 20,
                            "paris_limit_change_reason": f"TEST RCPT receipt settings profile for the runtime run {TAG}"})
        p.insert(ignore_permissions=True)
        return p.name
    PA = as_user(OWNER, make_profile)
    frappe.db.commit()
    ok, b = attempt(CA, lambda: P.bootstrap(PA))
    rc = (b or {}).get("receipt") if ok else b
    _out("bootstrap_sends_the_copy_settings", ok and rc == {"policy": POLICY, "logo": LOGO, "width": 58}, str(rc)[:200])
    for key, bad in (("private_file", f"/private/files/TEST-{TAG}.png"), ("other_site", "https://evil.example/x.png"), ("dots", "/files/../x.png"),
                     ("quote", '/files/x" onerror="alert(1).png')):
        set_setting("receipt_logo", bad)
        ok, b = attempt(CA, lambda: P.bootstrap(PA))
        _out(f"bootstrap_drops_a_logo_{key}", ok and (b.get("receipt") or {}).get("logo") == "", str((b or {}).get("receipt") if ok else b)[:160])
    set_setting("receipt_width", None)
    set_setting("receipt_policy", None)
    ok, b = attempt(CA, lambda: P.bootstrap(PA))
    _out("bootstrap_defaults_80mm_and_no_policy", ok and (b.get("receipt") or {}).get("width") == 80 and (b.get("receipt") or {}).get("policy") == "", str((b or {}).get("receipt") if ok else b)[:160])

try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_receipt_runtime", "exec"), {"__name__": "__paris_receipt__"})

print("INFO receipt end of script", flush=True)
