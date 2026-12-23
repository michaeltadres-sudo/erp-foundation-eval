"""STK-PHONE (Michael 19 Dec 2026): the phone counting screen /stocktake on top of the F4 stocktake, on a real site. Run in
`bench --site frontend console` by paris-features.yml (fake data only: TEST users with random passwords, TEST warehouses and items; only CHECK /
INFO lines are printed; an unexpected error prints a FAIL line).
Checks: a scan sent twice with the same id is counted once (offline queue / lost answer), also after the count was submitted (the phone clears its
queue, nothing new is counted); a new id after submission is refused; a bad id is refused; another counter's id is his own; my_counts lists only the
counts the person is named on, never a quantity; the page: Guest to login, a named counter 200 with CSP nonce and camera on this origin only,
a cashier / a plain user / another branch's manager refused, D-036 (an owner designated: Administrator and a System Manager refused); over HTTP:
the page and a repeated scan.
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import secrets

import frappe
from frappe.utils import flt

SYS = "paris_stkphone"
DT = "PARIS Stocktake"
CDT = "PARIS Stocktake Count"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)
PW = {}


def _out(name, ok, detail=""):
    print(f"CHECK {SYS} {name}={'PASS' if ok else 'FAIL'} {detail}".rstrip(), flush=True)


def _info(msg):
    print(f"INFO {SYS} {msg}", flush=True)


def _err(e):
    msg = str(e)
    if not msg.strip():
        log = [str(m.get("message") if isinstance(m, dict) else m) for m in (getattr(frappe.local, "message_log", None) or [])][-1:]
        msg = " ".join(log)
    return f"{type(e).__name__}: {msg[:240]}".replace("\n", " ")


def check(name, fn):
    try:
        r = fn()
        ok, detail = (r if isinstance(r, tuple) else (r, ""))
        _out(name, bool(ok), detail)
    except Exception as e:  # noqa: BLE001
        _out(name, False, _err(e))


def refused(fn, code=None):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        return (code is None or code in str(e) or code in _err(e)), _err(e)[:160]
    frappe.db.rollback()
    return False, "not refused"


def as_user(user, fn):
    from paris_erp import branch as B
    from paris_erp import stocktake as S
    frappe.set_user(user)
    B.clear_cache()
    S._clear_counter_cache()
    try:
        return fn()
    finally:
        frappe.set_user("Administrator")
        B.clear_cache()
        S._clear_counter_cache()


def make_user(key, roles):
    email = f"stkp.{key}.{TAG}@example.com"
    pw = "T-" + secrets.token_hex(10) + "-Aa9!"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"STKP {key}", "send_welcome_email": 0, "new_password": pw})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    PW[email] = pw
    return email


def make_profile(key, wh, users, cust):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST STKP {key} {TAG}", "company": COMPANY, "customer": cust, "warehouse": wh,
                    "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                    "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                    "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                    "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                    "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                    "paris_limit_change_reason": f"TEST STKP phone stocktake profile {key} made for the runtime run {TAG}"}).insert(ignore_permissions=True)


def make_item(key, group, barcode):
    code = f"TEST-STKP-{key}-{TAG}"
    frappe.get_doc({"doctype": "Item", "item_code": code, "item_name": code, "item_group": group, "stock_uom": "Nos", "is_stock_item": 1,
                    "valuation_rate": 50, "barcodes": [{"barcode": barcode}]}).insert(ignore_permissions=True)
    return code


def entries(st, user=None):
    f = {"stocktake": st, "voided": 0}
    if user:
        f["counter"] = user
    return frappe.get_all(CDT, filters=f, fields=["name", "qty", "client_uuid", "counter"], limit_page_length=0)


def run():
    from paris_erp import owner as OW
    from paris_erp import stocktake as S
    from paris_erp import stocktake_page as P
    frappe.set_user("Administrator")
    had_owner = OW.owner_account()
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST STKP C {TAG}", "customer_type": "Individual", "customer_group": base.customer_group,
                           "territory": base.territory}).insert(ignore_permissions=True).name
    WA = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"STKP A {TAG}", "company": COMPANY}).insert(ignore_permissions=True).name
    WB = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"STKP B {TAG}", "company": COMPANY}).insert(ignore_permissions=True).name
    U = {"mgr_a": make_user("mgra", ["PARIS Branch Manager"]), "mgr_a2": make_user("mgra2", ["PARIS Branch Manager"]),
         "mgr_b": make_user("mgrb", ["PARIS Branch Manager"]), "cashier": make_user("cash", ["PARIS Cashier"]), "plain": make_user("plain", []),
         "sysmgr": make_user("sys", ["System Manager"]), "owner_t": make_user("ownr", ["System Manager"])}
    make_profile("A", WA, [U["cashier"], U["mgr_a"], U["mgr_a2"]], cust)
    make_profile("B", WB, [U["mgr_b"]], cust)
    group = frappe.get_all("Item Group", filters={"is_group": 0}, pluck="name", limit=1)[0]
    BC1, BC2 = f"63{secrets.randbelow(10 ** 11):011d}", f"64{secrets.randbelow(10 ** 11):011d}"
    I1, I2 = make_item("I1", group, BC1), make_item("I2", group, BC2)
    frappe.db.commit()
    try:
        ST = as_user(U["mgr_a"], lambda: S.open_count(WA, [U["mgr_a"], U["mgr_a2"]], note="TEST STKP phone count"))["name"]
        frappe.db.commit()

        # ---------------------------------------------------------------- my_counts
        def mine(user):
            return as_user(user, lambda: S.my_counts())
        m = mine(U["mgr_a"])
        check("my_counts_lists_the_named_counters_count", lambda: ([c["name"] for c in m["counts"]] == [ST] and m["counts"][0]["branch"] == WA
                                                                   and m["counts"][0]["status"] == "Counting", str(m)[:200]))
        check("my_counts_holds_no_quantity", lambda: (not {k for c in m["counts"] for k in c} & {"system_qty", "counted_qty", "diff_lines", "short_pieces",
                                                                                                  "over_pieces", "counted_pieces"}, ""))
        check("my_counts_other_branch_manager_sees_none", lambda: (mine(U["mgr_b"])["counts"] == [], ""))
        check("my_counts_refused_cashier", lambda: refused(lambda: mine(U["cashier"])))
        check("my_counts_refused_plain_user", lambda: refused(lambda: mine(U["plain"])))

        # ---------------------------------------------------------------- a scan sent twice is counted once
        uid = secrets.token_hex(12)
        a1 = as_user(U["mgr_a"], lambda: S.add_count(ST, None, barcode=BC1, client_uuid=uid))
        frappe.db.commit()
        a2 = as_user(U["mgr_a"], lambda: S.add_count(ST, None, barcode=BC1, client_uuid=uid))
        frappe.db.commit()
        check("same_scan_id_counted_once", lambda: (len(entries(ST, U["mgr_a"])) == 1 and a2.get("duplicate") == 1 and a2["entry"] == a1["entry"]
                                                    and a2["counted_total"] == 1, f"{a1} {a2}"))
        check("first_scan_not_marked_duplicate", lambda: (not a1.get("duplicate"), ""))
        a3 = as_user(U["mgr_a"], lambda: S.add_count(ST, 1, item_code=I2, client_uuid=secrets.token_hex(12)))
        frappe.db.commit()
        check("new_id_counts_again", lambda: (a3["counted_total"] == 1 and len(entries(ST, U["mgr_a"])) == 2, ""))
        b1 = as_user(U["mgr_a2"], lambda: S.add_count(ST, None, barcode=BC1, client_uuid=uid))
        frappe.db.commit()
        check("another_counters_same_id_is_his_own_entry", lambda: (not b1.get("duplicate") and b1["entry"] != a1["entry"]
                                                                    and len(entries(ST, U["mgr_a2"])) == 1, ""))
        check("no_id_still_counts_each_scan_control", lambda: (lambda r1, r2: (r1["entry"] != r2["entry"], ""))(
            as_user(U["mgr_a2"], lambda: S.add_count(ST, None, barcode=BC2)), as_user(U["mgr_a2"], lambda: S.add_count(ST, None, barcode=BC2))))
        frappe.db.commit()
        for bad in ("short", "x" * 65, "a b c d e f", "abc;drop--x"):
            check(f"bad_scan_id_refused_{len(bad)}", lambda bad=bad: refused(lambda: as_user(U["mgr_a"], lambda: S.add_count(ST, 1, item_code=I1, client_uuid=bad)),
                                                                              "BAD_PAYLOAD"))
        check("repeat_does_not_open_the_count_to_a_non_counter", lambda: refused(lambda: as_user(U["mgr_b"], lambda: S.add_count(ST, None, barcode=BC1,
                                                                                                                                 client_uuid=uid))))
        check("repeat_refused_cashier", lambda: refused(lambda: as_user(U["cashier"], lambda: S.add_count(ST, None, barcode=BC1, client_uuid=uid))))

        # ---------------------------------------------------------------- after submission: a queued repeat is answered, a new scan refused
        # (the counts stay within the 3-piece limit against an empty branch: I1 2 pieces, I2 3, so the submission makes the lines, no second count)
        as_user(U["mgr_a"], lambda: S.submit(ST))
        frappe.db.commit()
        st = frappe.db.get_value(DT, ST, "status")
        late = as_user(U["mgr_a"], lambda: S.add_count(ST, None, barcode=BC1, client_uuid=uid)) if st == "Submitted" else None
        check("queued_repeat_after_submission_answered_not_counted", lambda: (late is not None and late.get("duplicate") == 1
                                                                              and len(entries(ST, U["mgr_a"])) == 2, f"status={st} {late}"))
        check("repeat_after_submission_holds_no_quantity", lambda: (late is not None and "counted_total" not in late, str(late)[:160]))
        check("new_scan_after_submission_refused", lambda: refused(lambda: as_user(U["mgr_a"], lambda: S.add_count(ST, None, barcode=BC1,
                                                                                                                   client_uuid=secrets.token_hex(12))),
                                                                   "STK_CLOSED"))
        check("my_counts_drops_a_submitted_count", lambda: (mine(U["mgr_a"])["counts"] == [], ""))

        # ---------------------------------------------------------------- the page
        def page(user, path="stocktake"):
            return as_user(user, lambda: P.StocktakePage(path).render())

        ST2 = as_user(U["mgr_b"], lambda: S.open_count(WB, [U["mgr_b"]]))["name"]
        frappe.db.commit()

        def page_ok(r):
            body = r.get_data(as_text=True)
            csp = r.headers.get("Content-Security-Policy", "")
            return (r.status_code == 200 and 'dir="rtl"' in body and "{{NONCE}}" not in body and "nonce-" in csp and "frame-ancestors 'none'" in csp
                    and "camera=(self)" in r.headers.get("Permissions-Policy", "") and "no-store" in r.headers.get("Cache-Control", "")
                    and "paris_erp.stocktake.my_counts" in body), r.status_code
        check("page_branch_manager_200", lambda: page_ok(page(U["mgr_b"])))
        check("page_trailing_slash_same", lambda: (P.StocktakePage("/stocktake/").can_render() and not P.StocktakePage("stocktake-x").can_render(), ""))
        for key in ("cashier", "plain"):
            check(f"page_refused_{key}", lambda key=key: (lambda r: (r.status_code == 403 and "paris_erp.stocktake" not in r.get_data(as_text=True),
                                                                     r.status_code))(page(U[key])))
        check("page_guest_sent_to_login", lambda: (lambda r: (r.status_code == 302 and r.headers.get("Location") == "/login?redirect-to=/stocktake",
                                                              r.headers.get("Location")))(page("Guest")))
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
            frappe.db.commit()
        check("page_refused_administrator_d036", lambda: (lambda r: (r.status_code == 403, r.status_code))(page("Administrator")))
        check("page_refused_system_manager_d036", lambda: (lambda r: (r.status_code == 403, r.status_code))(page(U["sysmgr"])))
        check("my_counts_refused_system_manager_d036", lambda: refused(lambda: mine(U["sysmgr"])))
        http_checks(U, ST2)
        as_user(U["mgr_b"], lambda: S.cancel(ST2, "TEST STKP phone count cancelled at the end of the run"))
        frappe.db.commit()
    finally:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", None, update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()


def http_checks(U, ST2):
    try:
        import requests
    except ImportError:
        _info("NOT TESTED over HTTP: requests missing")
        return
    url = None
    for u in ("http://frontend:8080", "http://localhost:8000", "http://backend:8000", "http://localhost:8080"):
        try:
            if "pong" in requests.get(u + "/api/method/ping", timeout=10).text:
                url = u
                break
        except Exception:  # noqa: BLE001
            continue
    if not url:
        _info("NOT TESTED over HTTP: no web server reachable from the console")
        return
    g = requests.get(url + "/stocktake", allow_redirects=False, timeout=30)
    check("http_guest_page_redirected_to_login", lambda: (g.status_code in (301, 302) and "/login" in g.headers.get("Location", ""), g.status_code))
    s = requests.Session()
    s.post(url + "/api/method/login", data={"usr": U["mgr_b"], "pwd": PW[U["mgr_b"]]}, timeout=60)
    p = s.get(url + "/stocktake", allow_redirects=False, timeout=30)
    check("http_manager_page_200", lambda: (p.status_code == 200 and "camera=(self)" in p.headers.get("Permissions-Policy", ""), p.status_code))
    item = frappe.get_all("Item Barcode", filters={"parent": ["like", f"TEST-STKP-I2-{TAG}"]}, pluck="barcode")[0]
    import re
    tok = re.search(r'name="csrf-token" content="([A-Za-z0-9_-]*)"', p.text)          # the page hands its own session token to its script
    hdr = {"X-Frappe-CSRF-Token": tok.group(1) if tok else ""}
    check("http_page_carries_the_session_token", lambda: (bool(tok and tok.group(1)), ""))
    m = s.get(url + "/api/method/paris_erp.stocktake.my_counts", timeout=30)
    uid = secrets.token_hex(12)
    r1 = s.post(url + "/api/method/paris_erp.stocktake.add_count", data={"name": ST2, "barcode": item, "client_uuid": uid}, headers=hdr, timeout=60)
    r2 = s.post(url + "/api/method/paris_erp.stocktake.add_count", data={"name": ST2, "barcode": item, "client_uuid": uid}, headers=hdr, timeout=60)
    frappe.db.commit()          # a fresh read: the web worker wrote these rows in its own transaction
    n = frappe.db.count(CDT, {"stocktake": ST2, "voided": 0})
    check("http_same_scan_twice_counted_once", lambda: (r1.ok and r2.ok and n == 1 and r2.json()["message"].get("duplicate") == 1,
                                                        f"{r1.status_code} {r2.status_code} entries={n} {r2.text[:160]}"))
    check("http_my_counts_lists_the_count", lambda: (m.ok and [c["name"] for c in m.json()["message"]["counts"]] == [ST2], m.text[:160]))


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_stkphone_runtime", "exec"), {"__name__": "__paris_stkphone__"})

print("INFO paris_stkphone end of script", flush=True)
