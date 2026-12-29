"""D-146 sales by hour (read only): the gate is the daily report's. What must hold (CHECK sales_hours <name>=PASS|FAIL): the owner reads the
lab's own fake sales by hour; a cashier is refused (blind count); a manager is refused another branch; a bad range is refused; no answer
holds a cost. Creates only fake users."""
SRC = r'''
import re
import secrets

import frappe

SYS = "sales_hours"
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
    u = frappe.get_doc({"doctype": "User", "email": f"slhr.{key}.{TAG}@example.com", "first_name": f"SLHR {key}", "send_welcome_email": 0,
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
    from paris_erp import sales_hours as SH

    had_owner = OW.owner_account()
    CA = make_user("cash", ["PARIS Cashier"])
    if not had_owner:
        owner = make_user("owner", ["System Manager", "Accounts Manager", "Sales Manager", "PARIS Owner"])
        frappe.db.commit()
        set_setting("owner_account", owner)
    frappe.db.commit()
    OWNER = OW.owner_account()
    today = getdate()
    ok, r = attempt(OWNER, lambda: SH.get_sales_by_hour(str(add_days(today, -30)), str(today)))
    _out("the_owner_reads_the_hours", ok and len(r.get("hours", [])) == 24 and len(r.get("days", [])) == 31, str(r)[:200])
    _out("no_cost_in_the_answer", ok and not any(w in str(r).lower() for w in ("valuation", "incoming_rate", "margin", "cost")), "")
    total = sum(h["net"] for h in r.get("hours", [])) if ok else None
    days = sum(d["net"] for d in r.get("days", [])) if ok else None
    _out("the_hours_and_the_days_add_up_to_the_same", ok and abs(total - days) < 0.01, f"{total} {days}")
    ok, r = attempt(CA, lambda: SH.get_sales_by_hour(None, None))
    _out("a_cashier_is_refused", not ok and ("BLIND_COUNT" in str(r) or "NOT_ALLOWED" in str(r)), str(r)[:160])
    for label, args in (("reversed", (str(today), str(add_days(today, -3)))), ("future", (str(today), str(add_days(today, 2)))),
                        ("too_long", (str(add_days(today, -90)), str(today)))):
        ok, r = attempt(OWNER, lambda args=args: SH.get_sales_by_hour(*args))
        _out(f"a_bad_range_is_refused_{label}", not ok and "BAD_PAYLOAD" in str(r), str(r)[:160])
    other = frappe.db.sql("select name from `tabWarehouse` where is_group = 0 limit 1")
    if other:
        ok, r = attempt(CA, lambda: SH.get_sales_by_hour(None, None, other[0][0]))
        _out("a_cashier_is_refused_a_branch_too", not ok, str(r)[:160])

try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_sales_hours_runtime", "exec"), {"__name__": "__paris_sales_hours__"})

print("INFO sales_hours end of script", flush=True)
