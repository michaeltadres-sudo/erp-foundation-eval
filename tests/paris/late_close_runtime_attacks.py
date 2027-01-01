"""Group A item 1 (owner decision D-145 (1), 26 Dec 2026): YESTERDAY'S SHIFT IS CLOSED NORMALLY FROM THE CASHIER SCREEN AFTER MIDNIGHT, AND THE OWNER
SEES THAT IT WAS LATE.

Found on 26 Dec: paris_erp.api.pos._open_shift refused a shift opened on another day for EVERY call, close_shift included, while open_shift refuses
a new shift as long as one is open on the profile. A cashier who forgot to close at night therefore could not close the next morning and could not
open a new shift either: the branch could not sell.

What must hold (CHECK late_close <name>=PASS|FAIL):
  - the cashier of a shift opened on an earlier day sees its close preview and closes it, with the server's expected amounts, as on the same day;
  - the closing leaves one PARIS Audit Log row "shift_closed_late" naming the shift, the day it was opened and the days late (the owner's daily
    exceptions report lists every log row); a same-day closing leaves none;
  - the old shift still sells nothing (a sale needs today's shift), and another cashier of the same branch still cannot close it;
  - after the late closing the cashier opens a new shift and sells;
  - (closing_reason_*) the reason field of a submitted closing is written only by an exception user (the owner, Accounts Manager, System Manager),
    no longer by a cashier (found by ROLES-1 step 1).
Fake data only: TEST users with random passwords, a TEST price list, warehouse, item and POS profile made by this run; a TEST owner is designated
for the run when the site has none and the setting is put back. The shift's start is moved to the day before through the database (the only way to
make yesterday on a lab site). Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import json
import re
import secrets
import uuid

import frappe
from frappe.utils import add_days, cint, get_datetime, nowdate

SYS = "late_close"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)
ITEMS = []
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
    u = frappe.get_doc({"doctype": "User", "email": f"lcl.{key}.{TAG}@example.com", "first_name": f"LCL {key}", "send_welcome_email": 0,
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
        try:
            for code in ITEMS:
                frappe.db.set_value("Item", code, "disabled", 1, update_modified=False)
            frappe.db.commit()
        except Exception as e:  # noqa: BLE001
            frappe.db.rollback()
            _info(f"items not disabled: {_err(e)}")
        _info("settings restored, items disabled")


def _run():
    from paris_erp import owner as OW
    from paris_erp import shift_guard
    from paris_erp.api import pos as P

    ROLES_OWNER = ["System Manager", "Accounts Manager", "Sales Manager", "Sales Master Manager", "Stock Manager", "Purchase Manager",
                   "Purchase Master Manager", "Item Manager", "PARIS Owner"]
    had_owner = OW.owner_account()
    CA = make_user("cash", ["PARIS Cashier"])
    CB = make_user("cash2", ["PARIS Cashier"])
    if not had_owner:
        owner = make_user("owner", ROLES_OWNER)
        frappe.db.commit()
        set_setting("owner_account", owner)
    frappe.db.commit()
    OWNER = OW.owner_account()

    comp = frappe.get_doc("Company", COMPANY)
    cur = comp.default_currency or "EGP"
    PL = frappe.get_doc({"doctype": "Price List", "price_list_name": f"TEST LCL {TAG}", "selling": 1, "currency": cur}).insert(ignore_permissions=True).name
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    walkin = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST LCL walkin {TAG}", "customer_type": "Individual",
                             "customer_group": base.customer_group, "territory": base.territory}).insert(ignore_permissions=True).name
    WA = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"LCL WA {TAG}", "company": COMPANY}).insert(ignore_permissions=True).name
    group = frappe.get_all("Item Group", filters={"is_group": 0}, pluck="name", limit=1)[0]
    ITEM = f"TEST-LCL-I1-{TAG}"
    frappe.get_doc({"doctype": "Item", "item_code": ITEM, "item_name": ITEM, "item_group": group, "stock_uom": "Nos", "is_stock_item": 1,
                    "valuation_rate": 50}).insert(ignore_permissions=True)
    ITEMS.append(ITEM)
    frappe.get_doc({"doctype": "Item Price", "item_code": ITEM, "price_list": PL, "price_list_rate": 100}).insert(ignore_permissions=True)
    se = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Receipt", "purpose": "Material Receipt", "company": COMPANY,
                         "to_warehouse": WA, "items": [{"item_code": ITEM, "qty": 50, "t_warehouse": WA, "basic_rate": 50}]})
    se.insert(ignore_permissions=True)
    se.submit()
    frappe.db.commit()
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")

    def make_profile():
        p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST LCL PA {TAG}", "company": COMPANY, "customer": walkin, "warehouse": WA,
                            "currency": cur, "selling_price_list": PL, "write_off_account": comp.write_off_account,
                            "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 0,
                            "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                            "applicable_for_users": [{"user": CA, "default": 1}, {"user": CB, "default": 0}], "paris_cash_move_cap": 503,
                            "paris_max_discount_percent": 10, "paris_max_discount_percent_manager": 20,
                            "paris_limit_change_reason": f"TEST LCL late close profile made for the runtime run {TAG}"})
        p.insert(ignore_permissions=True)
        return p.name
    PA = as_user(OWNER, make_profile)
    frappe.db.commit()

    def sale_payload():
        return json.dumps({"client_uuid": str(uuid.uuid4()), "pos_profile": PA, "items": [{"item_code": ITEM, "qty": 1}],
                           "payments": [{"mode_of_payment": "Cash", "amount": 100}]})

    def late_rows(ref):
        return frappe.get_all("PARIS Audit Log", filters={"event": "shift_closed_late", "reference_name": ref}, fields=["name", "details", "user"])

    # ---------------------------------------------------------------- a same-day shift closed the same day: no late row
    ok, r = attempt(CA, lambda: P.open_shift(PA, 300))
    _out("fixture_same_day_shift_opens", ok, r if not ok else r.get("name"))
    if not ok:
        return
    ok, r = attempt(CA, lambda: P.submit_invoice(sale_payload()))
    _out("fixture_same_day_sale", ok, r if not ok else r.get("invoice"))
    ok, r = attempt(CA, lambda: P.close_shift(PA, json.dumps({"Cash": 400})))
    same = r.get("closing") if ok and isinstance(r, dict) else None
    _out("same_day_close_still_works", ok and bool(same), r if not ok else same)
    _out("same_day_close_leaves_no_late_row", bool(same) and not late_rows(same), f"rows={len(late_rows(same)) if same else '-'}")

    # ---------------------------------------------------------------- a shift opened "yesterday" and left open
    ok, r = attempt(CA, lambda: P.open_shift(PA, 500))
    if not ok:
        _out("fixture_old_shift_opens", False, r)
        return
    shift = r["name"]
    ok, r = attempt(CA, lambda: P.submit_invoice(sale_payload()))
    _out("fixture_old_shift_sale", ok, r if not ok else r.get("invoice"))
    yesterday = add_days(nowdate(), -1)
    start = get_datetime(f"{yesterday} 10:00:00")
    frappe.db.set_value("POS Opening Entry", shift, {"period_start_date": start, "posting_date": yesterday}, update_modified=False)
    frappe.db.commit()
    still = [s.name for s in shift_guard.open_shifts(pos_profile=PA)]
    _out("fixture_old_shift_is_open_and_dated_yesterday", still == [shift] and str(frappe.db.get_value("POS Opening Entry", shift, "period_start_date"))[:10] == str(yesterday),
         f"open={still}")

    ok, r = attempt(CA, lambda: P.submit_invoice(sale_payload()))
    _out("old_shift_sells_nothing", not ok and _code(str(r)) == "NO_OPEN_SHIFT", f"ok={ok} {r if not ok else r.get('invoice')}")
    ok, r = attempt(CA, lambda: P.open_shift(PA, 100))
    _out("no_second_shift_while_the_old_one_is_open", not ok, f"ok={ok} {r if not ok else r.get('name')}")
    ok, r = attempt(CB, lambda: P.close_shift(PA, json.dumps({"Cash": 600})))
    _out("another_cashier_cannot_close_it", not ok and _code(str(r)) == "NO_OPEN_SHIFT", f"ok={ok} {r if not ok else r.get('closing')}")

    ok, r = attempt(CA, lambda: P.close_shift(PA, None, 1))
    _out("late_close_preview_works", ok and isinstance(r, dict) and r.get("shift") == shift, r if not ok else f"shift={r.get('shift')} blind={r.get('blind')}")
    _out("late_close_preview_is_still_blind_for_the_cashier", ok and isinstance(r, dict) and cint(r.get("blind")) == 1, f"blind={r.get('blind') if ok and isinstance(r, dict) else '-'}")
    ok, r = attempt(CA, lambda: P.close_shift(PA, json.dumps({"Cash": 600})))
    closing = r.get("closing") if ok and isinstance(r, dict) else None
    _out("late_close_works", ok and r.get("status") == "closed" and bool(closing), r if not ok else f"{closing} differences={r.get('differences')}")
    _out("late_close_uses_the_server_expected_amount", ok and abs(float((r.get("expected") or {}).get("Cash", -1)) - 600) < 0.01,
         f"expected={(r.get('expected') if ok and isinstance(r, dict) else '-')}")
    _out("old_shift_is_closed_after", not shift_guard.open_shifts(pos_profile=PA), f"open={[s.name for s in shift_guard.open_shifts(pos_profile=PA)]}")
    rows = late_rows(closing) if closing else []
    det = {}
    if rows:
        try:
            det = json.loads(rows[0].details or "{}")
        except ValueError:
            det = {}
    _out("late_close_leaves_one_audit_row", len(rows) == 1, f"rows={len(rows)}")
    _out("late_row_names_the_shift_day_and_days_late", bool(rows) and det.get("shift") == shift and str(det.get("opened_on")) == str(yesterday)
         and cint(det.get("days_late")) == 1 and rows[0].user == CA, f"details={det}")
    try:
        from paris_erp import exceptions_report as X
        listed = as_user(OWNER, lambda: X.daily_exceptions(nowdate()))
        shown = [x for x in listed.get("rows", []) if x.get("event") == "shift_closed_late" and x.get("reference_name") == closing]
        _out("owner_daily_report_lists_the_late_close", len(shown) == 1 and "late" in (shown[0].get("action") or "").lower(), f"shown={len(shown)} action={shown[0].get('action') if shown else '-'}")
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _out("owner_daily_report_lists_the_late_close", False, _err(e))

    # ---------------------------------------------------------------- the reason field of a SUBMITTED closing (found by ROLES-1 step 1, 26 Dec)
    # paris_exception_reason is allow-on-submit on a closing so the owner (an exception user) can write it and then cancel from the desk; a cashier
    # or a branch manager could save it too. Only an exception user (Accounts Manager / System Manager) may write it; every attempt is rolled back.
    from paris_erp import pos_guard as G

    def write_reason(user, name):
        def go():
            doc = frappe.get_doc("POS Closing Entry", name)
            doc.set(G.REASON_FIELD, f"TEST closing reason written by {user} for the runtime run {TAG}")
            doc.save()
        try:
            as_user(user, go)
            ok = True
            detail = "saved"
        except Exception as e:  # noqa: BLE001
            ok, detail = False, _err(e)
        frappe.db.rollback()
        frappe.local.message_log = []
        return ok, detail
    target = closing or same
    if target:
        ok, d = write_reason(CA, target)
        _out("closing_reason_cashier_cannot_write_it_after_submit", not ok and "SHIFT_STATE" in d, d)
        ok, d = write_reason(OWNER, target)
        _out("closing_reason_owner_still_writes_it_after_submit", ok, d)
        # D-072 (29 Dec, run 52534463500): a plain Accounts Manager has no ERPNext role permission on POS Closing Entry at all (only System
        # Manager and Sales Manager), so the check asked for something the desk never allowed. What the guard must do: let an exception role
        # through (Accounts Manager with Sales Manager, who has the doctype), and refuse a Sales Manager alone (the doctype, no exception role).
        AM = make_user("am", ["Accounts Manager", "Sales Manager"])
        SM = make_user("sm", ["Sales Manager"])
        frappe.db.commit()
        ok, d = write_reason(AM, target)
        _out("closing_reason_accounts_manager_still_writes_it_after_submit", ok, d)
        ok, d = write_reason(SM, target)
        # D-072 (run 52551692542): the document's own permission check refuses him before the shift guard; refused either way
        _out("closing_reason_sales_manager_without_an_exception_role_refused", not ok and ("SHIFT_STATE" in d or d.startswith("PermissionError")), d)
        # Gemini review of group A part 1 (1 Jan 2027), claim 1: the check above is refused by the document's own permission check first, so it
        # would still pass with the shift guard's reason check removed. This one calls the shift guard itself as the same Sales Manager, on the
        # stored closing with only the reason changed: it must refuse with SHIFT_STATE (and an exception user must get through it).
        from paris_erp import shift_guard as SG

        def guard_only(user):
            def go():
                doc = frappe.get_doc("POS Closing Entry", target)
                doc.set(G.REASON_FIELD, f"TEST closing reason through the guard alone by {user} for the runtime run {TAG}")
                SG.before_update_after_submit(doc)
            try:
                as_user(user, go)
                res = (True, "passed the guard")
            except Exception as e:  # noqa: BLE001
                res = (False, _err(e))
            frappe.db.rollback()
            frappe.local.message_log = []
            return res
        ok, d = guard_only(SM)
        _out("closing_reason_guard_itself_refuses_a_sales_manager", not ok and _code(d) == "SHIFT_STATE" and G.REASON_FIELD in d, d)
        ok, d = guard_only(AM)
        _out("closing_reason_guard_itself_lets_an_exception_role_through", ok, d)
        stored = frappe.db.get_value("POS Closing Entry", target, G.REASON_FIELD)
        _out("closing_reason_nothing_stored_by_the_attempts", not (stored or "").startswith("TEST closing reason"), f"stored={_clean(stored, 80)}")

    ok, r = attempt(CA, lambda: P.open_shift(PA, 200))
    _out("new_shift_opens_after_the_late_close", ok, r if not ok else r.get("name"))
    if ok:
        ok, r = attempt(CA, lambda: P.submit_invoice(sale_payload()))
        _out("new_shift_sells", ok, r if not ok else r.get("invoice"))
        attempt(CA, lambda: P.close_shift(PA, json.dumps({"Cash": 300})))


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_late_close_runtime", "exec"), {"__name__": "__paris_late_close__"})

print("INFO late_close end of script", flush=True)
