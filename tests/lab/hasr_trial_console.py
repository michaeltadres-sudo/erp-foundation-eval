"""OPS-2 / owner request 19 Dec: a lab trial of the third-party stock-count app "hasr" (github.com/mohammedsafaaxp/Hasr, GPL-3.0) on
ERPNext 16.60.0 next to paris_erp, fake data only. Run in `bench --site frontend console` on a site where both apps are installed
(it is NOT a *_runtime_attacks.py: the CI site does not have hasr). Prints CHECK lines only; each states what was seen.
What is tested, against the owner's stocktake rules (FIFO valuation, every difference shown to him, branch scope, D-036):
  install facts; the count is blind to the counter; what the approval posts and what it does to the FIFO lots (compared with the PARIS
  stocktake on the same stock); an opening count of an empty branch; whether the owner hears of a one-piece difference; whether a
  supervisor of one branch reads another branch's count and its values; whether a System Manager who is not the owner reads them;
  whether a PARIS branch manager can approve (PARIS refuses Stock Reconciliation to branch staff)."""
SRC = r'''
import json
import secrets

import frappe
from frappe.utils import flt

SYS = "hasr_trial"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)


def out(name, ok, detail=""):
    print(f"CHECK {SYS} {name}={'PASS' if ok else 'FAIL'} {detail}".rstrip(), flush=True)


def err(e):
    log = [str(m.get("message") if isinstance(m, dict) else m) for m in (getattr(frappe.local, "message_log", None) or [])][-1:]
    return f"{type(e).__name__}: {(str(e) or ' '.join(log))[:240]}".replace("\n", " ")


def check(name, fn):
    try:
        r = fn()
        ok, detail = (r if isinstance(r, tuple) else (r, ""))
        out(name, bool(ok), detail)
    except Exception as e:  # noqa: BLE001
        out(name, False, err(e))


def attempt(fn):
    """(True, result) or (False, error text)."""
    try:
        return True, fn()
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        return False, err(e)


def as_user(user, fn):
    from paris_erp import branch as B
    frappe.set_user(user)
    B.clear_cache()
    try:
        return fn()
    finally:
        frappe.set_user("Administrator")
        B.clear_cache()


def user(key, roles):
    email = f"hasr.{key}.{TAG}@example.com"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"HASR {key}", "send_welcome_email": 0,
                        "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def profile(key, wh, users, cust):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST HASR {key} {TAG}", "company": COMPANY, "customer": cust, "warehouse": wh,
                    "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                    "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                    "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                    "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                    "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                    "paris_limit_change_reason": f"TEST HASR trial profile {key} made for the lab run {TAG}"}).insert(ignore_permissions=True)


def item(key, group, rate):
    code = f"TEST-HASR-{key}-{TAG}"
    frappe.get_doc({"doctype": "Item", "item_code": code, "item_name": code, "item_group": group, "stock_uom": "Nos", "is_stock_item": 1,
                    "valuation_rate": rate, "valuation_method": "FIFO", "barcodes": [{"barcode": f"77{secrets.randbelow(10 ** 11):011d}"}]}
                   ).insert(ignore_permissions=True)
    return code


def receive(wh, code, qty, rate):
    se = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Receipt", "purpose": "Material Receipt", "company": COMPANY,
                         "items": [{"item_code": code, "qty": qty, "t_warehouse": wh, "basic_rate": rate}]})
    se.insert(ignore_permissions=True)
    se.submit()


def queue(code, wh):
    sle = frappe.get_all("Stock Ledger Entry", filters={"item_code": code, "warehouse": wh, "is_cancelled": 0},
                         fields=["stock_queue", "qty_after_transaction", "stock_value", "voucher_type"],
                         order_by="posting_datetime desc, creation desc", limit=1)[0]
    return json.loads(sle.stock_queue or "[]"), flt(sle.qty_after_transaction), flt(sle.stock_value), sle.voucher_type


def run():
    from hasr.api import counting as HC
    from paris_erp import owner as OW
    from paris_erp import stocktake as S
    frappe.set_user("Administrator")
    check("installed_apps", lambda: ("hasr" in frappe.get_installed_apps(), " ".join(f"{a}={getattr(__import__(a), '__version__', '?')}"
                                                                                    for a in ("frappe", "erpnext", "hasr", "paris_erp"))))
    hk = frappe.get_hooks(app_name="hasr")
    check("no_core_override", lambda: (not hk.get("override_doctype_class") and not hk.get("override_whitelisted_methods")
                                       and not hk.get("doctype_class_override"),
                                       f"doc_events={sorted(hk.get('doc_events', {}).keys())}"))
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"]}, limit=1)[0]
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST HASR C {TAG}", "customer_type": "Individual",
                           "customer_group": base.customer_group, "territory": base.territory}).insert(ignore_permissions=True).name
    WA = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"TEST HASR A {TAG}", "company": COMPANY}).insert(ignore_permissions=True).name
    WB = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"TEST HASR B {TAG}", "company": COMPANY}).insert(ignore_permissions=True).name
    frappe.db.commit()
    # PARIS D-032: a user on a sales screen (POS Profile) may hold only the PARIS cashier / manager roles: can a branch manager be a hasr supervisor?
    mgr_try = user("mgrtry", ["PARIS Branch Manager"])
    okr, er = attempt(lambda: (profile("T", WA, [mgr_try], cust), frappe.get_doc("User", mgr_try).add_roles("Hasr Supervisor")))
    out("branch_manager_can_hold_a_hasr_role", okr, "" if okr else er)
    frappe.db.rollback()
    # so hasr users are kept off the sales screens; hasr limits them to warehouses by ERPNext User Permission (none = every warehouse)
    U = {"counter_a": user("cnta", ["Hasr Counter"]), "sup_a": user("supa", ["Hasr Supervisor"]), "sup_b": user("supb", ["Hasr Supervisor"]),
         "sysmgr": user("sys", ["System Manager"]), "mgr_a2": user("mgra2", ["PARIS Branch Manager"]), "cnt2": user("cnt2", ["Hasr Counter"])}
    for u, w in ((U["counter_a"], WA), (U["sup_a"], WA), (U["cnt2"], WA)):
        frappe.get_doc({"doctype": "User Permission", "user": u, "allow": "Warehouse", "for_value": w}).insert(ignore_permissions=True)
    profile("A", WA, [U["mgr_a2"]], cust)
    group = frappe.get_all("Item Group", filters={"is_group": 0}, pluck="name", limit=1)[0]
    F1, F2, OP = item("FIFO1", group, 60), item("FIFO2", group, 60), item("OPEN", group, 80)
    for code in (F1, F2):
        receive(WA, code, 10, 50)
        receive(WA, code, 10, 70)
    receive(WB, F1, 5, 50)
    frappe.db.commit()
    OWNER = OW.owner_account() or "Administrator"
    check("fifo_lots_before", lambda: (queue(F1, WA)[0] == [[10.0, 50.0], [10.0, 70.0]], str(queue(F1, WA))))

    def new_count(wh, items, counter, sup):
        doc = as_user(sup, lambda: frappe.get_doc({"doctype": "Hasr Count Session", "warehouse": wh, "count_type": "Cycle", "entry_method": "Scan",
                                                   "scope_type": "Items", "scope_items": [{"item_code": i} for i in items],
                                                   "zones": [{"zone_name": "Shelf", "counter": counter}]}).insert())
        as_user(sup, lambda: HC.start(doc.name))
        frappe.db.commit()
        return doc.name

    # ---------------------------------------------------------------- blind count, approval, FIFO
    ok, C1 = attempt(lambda: new_count(WA, [F1], U["counter_a"], U["sup_a"]))
    out("count_opened_by_branch_supervisor", ok, "" if ok else C1)
    if ok:
        payload = as_user(U["counter_a"], lambda: HC.get_count(C1))
        txt = json.dumps(payload, default=str)
        check("counter_is_blind", lambda: (not any(w in txt for w in ("system_qty", "valuation", "variance", "actual_qty")), ""))
        as_user(U["counter_a"], lambda: HC.set_count(C1, F1, 18, client_uuid=secrets.token_hex(10)))
        as_user(U["counter_a"], lambda: HC.hand_over(C1))
        frappe.db.commit()
        r = as_user(U["sup_a"], lambda: HC.close_counting(C1))
        frappe.db.commit()
        out("close_counting", True, f"status={r.get('status')}")
        # recount by someone else if outside tolerance
        if r.get("status") == "Recount":
            as_user(U["sup_a"], lambda: HC.assign_recount(C1, U["cnt2"]))
            frappe.db.commit()
            as_user(U["cnt2"], lambda: HC.set_count(C1, F1, 18, client_uuid=secrets.token_hex(10)))
            frappe.db.commit()
            r = as_user(U["sup_a"], lambda: HC.finish_review(C1))
            frappe.db.commit()
        rv = as_user(U["sup_a"], lambda: HC.review(C1))
        ln = next(x for x in rv["lines"] if x["item_code"] == F1)
        as_user(U["sup_a"], lambda: HC.set_reasons(C1, {ln["name"]: {"reason": "Unknown"}}))
        frappe.db.commit()
        # scope: a supervisor of branch B reads branch A's count and its values; a System Manager who is not the owner too
        okb, rb = attempt(lambda: as_user(U["sup_b"], lambda: HC.review(C1)))
        out("other_branch_supervisor_reads_count", okb, (f"sees system_qty={next(x for x in rb['lines'])['system_qty']} "
                                                         f"value={next(x for x in rb['lines'])['variance_value']}") if okb else rb)
        oks, rs = attempt(lambda: as_user(U["sysmgr"], lambda: HC.review(C1)))
        out("system_manager_reads_count_values", oks, (f"sees value={next(x for x in rs['lines'])['variance_value']}" if oks else rs))
        # D-036: once an owner is designated, a System Manager who is not the owner reaches no company figures
        had = frappe.db.get_single_value("PARIS Settings", "owner_account")
        own = user("owner", ["System Manager"])
        frappe.db.set_single_value("PARIS Settings", "owner_account", own, update_modified=False)
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()
        try:
            okd, rd = attempt(lambda: as_user(U["sysmgr"], lambda: HC.review(C1)))
            out("d036_system_manager_reads_hasr_values_with_owner_designated", okd,
                (f"sees system_qty={next(x for x in rd['lines'])['system_qty']} value={next(x for x in rd['lines'])['variance_value']}" if okd else rd))
            okd2, rd2 = attempt(lambda: as_user("Administrator", lambda: HC.review(C1)))
            out("d036_administrator_reads_hasr_values_with_owner_designated", okd2, "" if okd2 else rd2)
        finally:
            frappe.db.set_single_value("PARIS Settings", "owner_account", had, update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
            frappe.db.commit()
        # approval: a PARIS branch manager (Hasr Supervisor) of the branch, then the owner
        oka, ea = attempt(lambda: as_user(U["sup_b"], lambda: HC.approve(C1, submit=1)))
        out("branch_manager_approval", oka, "approved" if oka else ea)
        if not oka:
            okc, ec = attempt(lambda: as_user(OWNER, lambda: HC.approve(C1, submit=1)))
            out("owner_approval", okc, "approved" if okc else ec)
        frappe.db.commit()
        sr = frappe.db.get_value("Hasr Count Session", C1, "stock_reconciliation")
        q = queue(F1, WA)
        out("posted_as", bool(sr), f"Stock Reconciliation {sr} docstatus={frappe.db.get_value('Stock Reconciliation', sr, 'docstatus') if sr else None}")
        # FIFO kept would be [[8, 50], [10, 70]] (two pieces out of the oldest lot), stock value 1100
        check("fifo_lots_kept_after_hasr_count", lambda: (q[0] == [[8.0, 50.0], [10.0, 70.0]], f"queue={q[0]} qty={q[1]} value={q[2]} via={q[3]}"))
        n = frappe.db.count("PARIS WhatsApp Message", {"message": ["like", "%" + C1 + "%"]}) + frappe.db.count("Notification Log", {"document_name": C1})
        check("owner_hears_of_the_difference", lambda: (n > 0, f"owner alerts={n}"))

    # ---------------------------------------------------------------- the same count with the PARIS stocktake, for comparison
    def paris_count():
        st = as_user(U["mgr_a2"], lambda: S.open_count(WA, [U["mgr_a2"]]))["name"]
        as_user(U["mgr_a2"], lambda: S.add_count(st, 18, item_code=F2))
        as_user(U["mgr_a2"], lambda: S.add_count(st, 18, item_code=F1))      # a PARIS count is of the whole branch: F1 counted as it now is
        as_user(U["mgr_a2"], lambda: S.submit(st))
        as_user(U["mgr_a2"], lambda: S.set_reason(st, F2, "Unknown"))
        as_user(OWNER, lambda: S.approve(st))         # 2 of 36 pieces is over the owner's 1 %: a LARGE count, the owner approves
        frappe.db.commit()
        return st
    okp, st = attempt(paris_count)
    check("paris_stocktake_keeps_fifo_lots", lambda: (okp and queue(F2, WA)[0] == [[8.0, 50.0], [10.0, 70.0]], f"{st if not okp else ''} queue={queue(F2, WA)}"))

    # ---------------------------------------------------------------- opening count of an empty branch
    def opening():
        c = new_count(WB, [OP], U["sup_b"], U["sup_b"])
        as_user(U["sup_b"], lambda: HC.set_count(c, OP, 6, client_uuid=secrets.token_hex(10)))
        as_user(U["sup_b"], lambda: HC.hand_over(c))
        r = as_user(U["sup_b"], lambda: HC.close_counting(c))
        frappe.db.commit()
        if r.get("status") == "Recount":                  # 6 against 0: outside any tolerance, so a second person counts again
            cnt3 = user("cnt3", ["Hasr Counter"])
            frappe.db.commit()
            as_user(U["sup_b"], lambda: HC.assign_recount(c, cnt3))
            as_user(cnt3, lambda: HC.set_count(c, OP, 6, client_uuid=secrets.token_hex(10)))
            frappe.db.commit()
            as_user(U["sup_b"], lambda: HC.finish_review(c))
            frappe.db.commit()
        rv = as_user("Administrator", lambda: HC.review(c))
        ln = next(x for x in rv["lines"] if x["item_code"] == OP)
        as_user(U["sup_b"], lambda: HC.set_reasons(c, {ln["name"]: {"reason": "Other", "note": "opening stock"}}))
        frappe.db.commit()
        as_user(OWNER, lambda: HC.approve(c, submit=1))
        frappe.db.commit()
        return c, r.get("status")
    oko, co = attempt(opening)
    out("opening_count_of_empty_branch", oko and queue(OP, WB)[1] == 6,
        (f"status_after_close={co[1]} queue={queue(OP, WB)}") if oko else co)
    pw = "Lab-" + secrets.token_hex(8) + "-Aa9!"
    http_user = user("http", ["System Manager"])
    d = frappe.get_doc("User", http_user)
    d.new_password = pw
    d.save(ignore_permissions=True)
    frappe.db.commit()
    open("/tmp/hasr_http.json", "w").write(json.dumps({"user": http_user, "pw": pw, "count": C1 if ok else None}))
    print(f"CHECK {SYS} done=PASS tag={TAG}", flush=True)


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    out("script_completed", False, err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "hasr_trial", "exec"), {"__name__": "__hasr_trial__"})
