"""F13 (D-083) supplier price change alert + supplier returns awaiting a credit note, on a real site: piped into `bench --site frontend console`
by paris-features.yml (fake data only: TEST suppliers, items and users made here with a random tag; only CHECK / INFO lines are printed; an
unexpected error prints a FAIL line, never a traceback).
Checks: (a) a line whose price per stock unit (company currency, net of discounts) differs from the last purchase from that supplier by more
than the owner's percent is flagged on the document and listed; same item, same supplier code, same style; a different unit or conversion
factor, a discount on the line, a lowered exchange rate do not hide it; posting is never blocked while 'require approval' is off; with it on,
no route submits an unapproved line (submit, frappe.client.submit, insert as submitted, an edit after the approval, an amendment, a rename,
a landed cost voucher); only the owner approves by default, with a reason, logged; (b) a return to a supplier without a debit note after N
days is listed with value and age, a debit note made from it clears it, a credit note matched by hand clears it once and only once; scope
(cashier nothing, a branch manager only his branches and never a price, D-036), the rows locked (Administrator included), no share, no
Version rows; the owner-only settings; D-097 rules (Grant / Ask / Block over the defaults, never opening a fixed guard).
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import json
import secrets

import frappe
import frappe.client  # noqa: F401
from frappe.utils import add_days, flt, getdate

SYS = "paris_f13"
DT = "PARIS Supplier Alert"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)
PI, PR = "Purchase Invoice", "Purchase Receipt"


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
    email = f"f13.{key}.{TAG}@example.com"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"F13 {key}", "send_welcome_email": 0,
                        "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST F13 {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST F13 supplier watch profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def make_item(code, group, uoms=None, part_no=None, supplier=None):
    d = {"doctype": "Item", "item_code": code, "item_name": code, "item_group": group, "stock_uom": "Nos", "is_stock_item": 1,
         "include_item_in_manufacturing": 0}
    if uoms:
        d["uoms"] = [{"uom": "Nos", "conversion_factor": 1}] + [{"uom": u, "conversion_factor": cf} for u, cf in uoms]
    if part_no:
        d["supplier_items"] = [{"supplier": supplier, "supplier_part_no": part_no}]
    return frappe.get_doc(d).insert(ignore_permissions=True).name


def alerts(docname, status=None, kind=None):
    f = {"document_name": docname}
    if status:
        f["status"] = status
    if kind:
        f["kind"] = kind
    return frappe.get_all(DT, filters=f, fields=["name", "kind", "status", "item_code", "basis", "old_rate", "new_rate", "difference",
                                                  "difference_percent", "qty_impact", "compared_in", "fingerprint", "posted", "approved_by"],
                          order_by="creation asc")


def set_setting(field, value):
    frappe.db.set_single_value("PARIS Settings", field, value, update_modified=False)
    frappe.clear_document_cache("PARIS Settings", "PARIS Settings")


def run():
    global TODAY
    from paris_erp import audit_log
    from paris_erp import clock
    from paris_erp import owner as OW
    from paris_erp import permission_rules as PRM
    from paris_erp import supplier_watch as SW
    TODAY = clock.today()
    frappe.set_user("Administrator")
    # ---------------------------------------------------------------- setup (fake data)
    whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0, "name": ["like", "TEST-WH-BR%"]}, pluck="name", order_by="name asc")
    if len(whs) < 2:
        whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0}, pluck="name", order_by="name asc")
    wa, wb = whs[-2], whs[-1]
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST F13 C {TAG}", "customer_type": "Individual", "customer_group": base.customer_group,
                           "territory": base.territory}).insert(ignore_permissions=True).name
    sg = frappe.get_all("Supplier Group", filters={"is_group": 0}, pluck="name", limit=1) or frappe.get_all("Supplier Group", pluck="name", limit=1)
    S = frappe.get_doc({"doctype": "Supplier", "supplier_name": f"TEST F13 S {TAG}", "supplier_group": sg[0]}).insert(ignore_permissions=True).name
    S2 = frappe.get_doc({"doctype": "Supplier", "supplier_name": f"TEST F13 T {TAG}", "supplier_group": sg[0]}).insert(ignore_permissions=True).name
    group = frappe.get_all("Item Group", filters={"is_group": 0}, pluck="name", limit=1)[0]
    uom = f"TEST F13 BOX {TAG}"
    frappe.get_doc({"doctype": "UOM", "uom_name": uom, "must_be_whole_number": 0}).insert(ignore_permissions=True)
    A = make_item(f"TEST-F13-A-{TAG}", group, uoms=[(uom, 12)], part_no=f"F13CODE{TAG}", supplier=S)
    B2 = make_item(f"TEST-F13-B-{TAG}", group, part_no=f"F13CODE{TAG}", supplier=S)
    C = make_item(f"TEST-F13-C-{TAG}", group)
    tmpl = frappe.db.sql("select `variant_of` from `tabItem` where `variant_of` like %s group by `variant_of` having count(*) >= 2 limit 1", ("TEST-M%",))
    V1 = V2 = None
    if tmpl:
        V1, V2 = frappe.get_all("Item", filters={"variant_of": tmpl[0][0]}, pluck="name", order_by="name asc", limit=2)
    U = {"acc": make_user("acc", ["Accounts Manager"]), "acc2": make_user("acc2", ["Accounts Manager"]), "accu": make_user("accu", ["Accounts User"]),
         "mgr_a": make_user("mgra", ["PARIS Branch Manager"]), "mgr_b": make_user("mgrb", ["PARIS Branch Manager"]),
         "cashier": make_user("cash", ["PARIS Cashier"]), "sysmgr": make_user("sys", ["System Manager"]), "owner_t": make_user("ownr", ["System Manager"])}
    make_profile("A", wa, [U["cashier"], U["mgr_a"]], cust)
    make_profile("B", wb, [U["mgr_b"]], cust)
    had = {f: frappe.db.sql("select `value` from `tabSingles` where `doctype` = 'PARIS Settings' and `field` = %s", (f,))
           for f in ("supplier_price_alert_percent", "supplier_price_require_approval", "supplier_credit_note_days")}
    set_setting("supplier_price_alert_percent", 5)
    set_setting("supplier_price_require_approval", 0)
    set_setting("supplier_credit_note_days", 14)
    frappe.db.commit()
    OWNER = OW.owner_account() or "Administrator"
    _info(f"branches A={wa} B={wb} supplier={S} items={A},{B2},{C} variants={V1},{V2} owner={'designated' if OW.owner_account() else 'Administrator'}")

    def pi(lines, submit=False, supplier=None, currency=None, conv=None, posting=None, **kw):
        items = []
        for ln in lines:
            row = {"item_code": ln[0], "qty": ln[1], "rate": ln[2], "price_list_rate": ln[2]}
            if len(ln) > 3:
                row.update(ln[3])
            items.append(row)
        d = {"doctype": PI, "supplier": supplier or S, "company": COMPANY, "items": items, "set_posting_time": 1,
             "posting_date": str(posting or TODAY), "bill_no": f"F13-{secrets.token_hex(3)}"}
        if currency:
            d.update({"currency": currency, "conversion_rate": conv})
        d.update(kw)
        doc = frappe.get_doc(d)
        doc.insert(ignore_permissions=True)
        if submit:
            doc.submit()
        return doc

    # ---------------------------------------------------------------- (a) the price alert, require approval off
    p1 = pi([(A, 10, 100)], submit=True)
    check("first_purchase_no_alert", lambda: (not alerts(p1.name) and not p1.get("paris_price_alert"), str(alerts(p1.name))))
    p2 = pi([(A, 10, 103)])
    check("change_within_threshold_not_flagged_positive_control", lambda: (not alerts(p2.name) and not frappe.db.get_value(PI, p2.name, "paris_price_alert"), ""))
    p3 = pi([(A, 7, 110)])
    def flagged_p3():
        rows = alerts(p3.name, "Open")
        r = rows[0] if rows else {}
        ok = (len(rows) == 1 and r.kind == "Price Change" and r.basis == "item" and abs(flt(r.old_rate) - 100) < 0.01 and abs(flt(r.new_rate) - 110) < 0.01
              and abs(flt(r.difference) - 10) < 0.01 and abs(flt(r.difference_percent) - 10) < 0.01 and abs(flt(r.qty_impact) - 70) < 0.01)
        return ok, str(rows)
    check("price_change_flagged_with_old_new_difference_qty_impact", flagged_p3)
    check("flag_and_note_on_the_document", lambda: (lambda d: (d.paris_price_alert == 1 and "100" in (d.paris_price_alert_note or "")
                                                               and "110" in (d.paris_price_alert_note or ""), d.paris_price_alert_note))(
        frappe.get_doc(PI, p3.name)))
    frappe.db.commit()
    def never_blocks():
        p3.reload()
        p3.submit()
        return p3.docstatus == 1 and alerts(p3.name)[0].posted == 1, f"docstatus={p3.docstatus}"
    check("posting_never_blocked_while_require_approval_off", never_blocks)
    def owner_told_count_only():
        n = frappe.get_all("Notification Log", filters={"for_user": OWNER, "subject": ["like", f"%{p3.name}%"]}, limit=1)
        m = frappe.get_all("PARIS WhatsApp Message", filters={"message": ["like", f"%{p3.name}%"]}, fields=["status", "message"], limit=1)
        ok = bool(n) and bool(m) and m[0].status == "Pending" and "110" not in m[0].message and "100" not in m[0].message
        return ok, str(m[:1])
    check("owner_alerted_whatsapp_pending_without_figures", owner_told_count_only)
    frappe.db.commit()
    # like with like: unit, conversion factor, discount (last price of A is now 110)
    p4 = pi([(A, 1, 12 * 110, {"uom": uom, "conversion_factor": 12})])
    check("box_of_twelve_at_the_same_unit_price_not_flagged_positive_control", lambda: (not alerts(p4.name), str(alerts(p4.name))))
    p5 = pi([(A, 1, 1400, {"uom": uom, "conversion_factor": 12})])
    check("box_of_twelve_at_a_higher_unit_price_flagged", lambda: (lambda r: (bool(r) and abs(flt(r[0].new_rate) - 1400 / 12) < 0.01, str(r)))(alerts(p5.name)))
    p6 = pi([(A, 5, 117, {"price_list_rate": 130, "discount_percentage": 10})])
    check("line_discount_compared_net_flagged", lambda: (lambda r: (bool(r) and abs(flt(r[0].new_rate) - 117) < 0.05, str(r)))(alerts(p6.name)))
    p7 = pi([(A, 5, 108, {"price_list_rate": 120, "discount_percentage": 10})])
    check("high_list_price_with_discount_to_a_close_price_not_flagged", lambda: (not alerts(p7.name), str(alerts(p7.name))))
    p8 = pi([(B2, 3, 125)])
    check("same_supplier_code_compared", lambda: (lambda r: (bool(r) and r[0].basis == "supplier code" and abs(flt(r[0].old_rate) - 110) < 0.01, str(r)))(
        alerts(p8.name)))
    if V1:
        pi([(V1, 2, 100)], submit=True)
        p9 = pi([(V2, 2, 120)])
        check("same_style_compared", lambda: (lambda r: (bool(r) and r[0].basis == "style" and abs(flt(r[0].old_rate) - 100) < 0.01, str(r)))(alerts(p9.name)))
    else:
        _info("no TEST-M template with two variants in this dataset: the style case is covered by the unit tests only")
    p10 = pi([(A, 2, 150)], supplier=S2)
    check("another_supplier_has_its_own_history", lambda: (not alerts(p10.name), str(alerts(p10.name))))
    def edit_lowers_back():
        d = frappe.get_doc(PI, p5.name)
        d.items[0].rate = d.items[0].price_list_rate = 12 * 110
        d.save(ignore_permissions=True)
        rows = alerts(p5.name)
        return (not [r for r in rows if r.status == "Open"] and all(r.status == "Superseded" for r in rows)
                and not frappe.db.get_value(PI, p5.name, "paris_price_alert")), str(rows)
    check("edit_back_to_the_old_price_clears_the_open_alert", edit_lowers_back)
    frappe.db.commit()
    for d in (p2, p4, p5, p6, p7, p8, p10):
        try:
            frappe.delete_doc(PI, d.name, ignore_permissions=True)
        except Exception as e:  # noqa: BLE001
            _info(f"draft {d.name} not removed: {_err(e)}")
    frappe.db.commit()
    check("deleted_draft_alerts_cancelled", lambda: (all(r.status in ("Cancelled", "Superseded") for r in alerts(p6.name)), str(alerts(p6.name))))
    # ---------------------------------------------------------------- the rows: written by the server only
    R1 = alerts(p3.name)[0].name
    check("accountant_cannot_write_a_row", lambda: as_user(U["acc"], lambda: refused(lambda: frappe.client.set_value(DT, R1, "status", "Approved"))))
    check("administrator_cannot_write_a_row", lambda: raises(lambda: frappe.client.set_value(DT, R1, "new_rate", 1), "SUPPLIER_ALERT_LOCKED"))
    check("administrator_cannot_delete_a_row", lambda: raises(lambda: frappe.delete_doc(DT, R1), "SUPPLIER_ALERT_LOCKED"))
    check("row_cannot_be_renamed", lambda: raises(lambda: frappe.rename_doc(DT, R1, f"F13X{TAG}")))
    check("row_cannot_be_inserted_by_hand", lambda: raises(lambda: frappe.get_doc({"doctype": DT, "kind": "Price Change", "status": "Approved",
                                                                                   "alert_key": f"x{TAG}"}).insert(ignore_permissions=True), "SUPPLIER_ALERT_LOCKED"))
    frappe.db.rollback()
    check("row_cannot_be_shared", lambda: raises(lambda: frappe.get_doc({"doctype": "DocShare", "share_doctype": DT, "share_name": R1, "user": U["mgr_a"],
                                                                         "read": 1}).insert(ignore_permissions=True), "SUPPLIER_NO_SHARE"))
    check("row_cannot_be_shared_with_everyone", lambda: raises(lambda: frappe.get_doc({"doctype": "DocShare", "share_doctype": DT, "share_name": R1,
                                                                                       "everyone": 1, "read": 1}).insert(ignore_permissions=True),
                                                           "SUPPLIER_NO_SHARE"))
    frappe.db.rollback()
    check("no_version_rows_for_the_alerts", lambda: (not frappe.get_all("Version", filters={"ref_doctype": DT}, limit=1), ""))
    # ---------------------------------------------------------------- scope of the price rows
    def seen(user):
        try:
            return as_user(user, lambda: {r.name for r in frappe.get_list(DT, fields=["name"], limit_page_length=0)})
        except frappe.PermissionError:
            return "refused"
    check("accountant_sees_price_rows_positive_control", lambda: (isinstance(seen(U["acc"]), set) and R1 in seen(U["acc"]), ""))
    check("accountant_list_screen_positive_control", lambda: as_user(U["acc"], lambda: (lambda rows: (R1 in {r["name"] for r in rows}, f"{len(rows)} rows"))(
        SW.supplier_alerts())))
    check("cashier_sees_no_row", lambda: (seen(U["cashier"]) in ("refused", set()), str(seen(U["cashier"]))))
    check("cashier_refused_list_screen", lambda: as_user(U["cashier"], lambda: refused(lambda: SW.supplier_alerts())))
    check("cashier_refused_row_by_name", lambda: as_user(U["cashier"], lambda: refused(lambda: frappe.client.get(DT, R1))))
    check("branch_manager_without_rule_refused_list", lambda: as_user(U["mgr_a"], lambda: refused(lambda: SW.supplier_alerts())))
    check("branch_manager_sees_no_price_row", lambda: (R1 not in (seen(U["mgr_a"]) if isinstance(seen(U["mgr_a"]), set) else set()), str(seen(U["mgr_a"]))))
    check("accounts_user_not_in_default_refused", lambda: as_user(U["accu"], lambda: refused(lambda: SW.supplier_alerts())))
    # ---------------------------------------------------------------- require approval on: no route posts an unapproved line
    set_setting("supplier_price_require_approval", 1)
    frappe.db.commit()
    q1 = pi([(A, 4, 130)])
    frappe.db.commit()
    frappe.flags.in_test = True          # the blocked attempt's rows and owner alert are written at the end of a request: flushed by hand here
    try:
        check("require_on_doc_submit_refused", lambda: raises(lambda: frappe.get_doc(PI, q1.name).submit(), "SUP_PRICE_APPROVAL"))
        frappe.db.rollback()
        SW.flush_pending()
        frappe.db.commit()
        check("require_on_client_submit_refused", lambda: raises(lambda: frappe.client.submit(frappe.get_doc(PI, q1.name).as_dict()), "SUP_PRICE_APPROVAL"))
        frappe.db.rollback()
        SW.flush_pending()
        frappe.db.commit()
        check("require_on_still_draft", lambda: (frappe.db.get_value(PI, q1.name, "docstatus") == 0, ""))
        def insert_submitted():
            d = {"doctype": PI, "supplier": S, "company": COMPANY, "docstatus": 1, "bill_no": f"F13-{TAG}-direct",
                 "items": [{"item_code": A, "qty": 2, "rate": 140, "price_list_rate": 140}]}
            r = raises(lambda: frappe.client.insert(d), "SUP_PRICE_APPROVAL")
            frappe.db.rollback()
            SW.flush_pending()
            frappe.db.commit()
            kept = frappe.get_all(DT, filters={"kind": "Price Change", "status": "Open", "item_code": A, "document_type": PI,
                                               "new_rate": [">", 139.9]}, limit=1)
            return r[0] and not frappe.get_all(PI, filters={"bill_no": f"F13-{TAG}-direct", "docstatus": 1}, limit=1) and bool(kept), f"{r[1]} kept={kept}"
        check("require_on_insert_as_submitted_refused_and_recorded", insert_submitted)
        check("blocked_submit_alerts_the_owner", lambda: bool(frappe.get_all("Notification Log", filters={"for_user": OWNER, "subject": ["like", f"%{q1.name}%"]},
                                                                            limit=1)))
    finally:
        frappe.flags.in_test = False
    Q1 = alerts(q1.name, "Open")[0].name
    check("accountant_cannot_approve_owner_only_default", lambda: as_user(U["acc"], lambda: refused(lambda: SW.approve_price(Q1, f"TEST F13 approve {TAG} by acc"))))
    check("branch_manager_cannot_approve", lambda: as_user(U["mgr_a"], lambda: refused(lambda: SW.approve_price(Q1, f"TEST F13 approve {TAG} by mgr"))))
    check("cashier_cannot_approve", lambda: as_user(U["cashier"], lambda: refused(lambda: SW.approve_price(Q1, f"TEST F13 approve {TAG} by cashier"))))
    check("system_manager_cannot_change_status_directly", lambda: as_user(U["sysmgr"], lambda: refused(lambda: frappe.client.set_value(DT, Q1, "status", "Approved"))))
    frappe.db.rollback()
    check("owner_approval_needs_a_reason", lambda: as_user(OWNER, lambda: raises(lambda: SW.approve_price(Q1, "ok"), "REASON")))
    frappe.db.rollback()
    def owner_approves():
        as_user(OWNER, lambda: SW.approve_price(Q1, f"TEST F13 owner approves the new price for run {TAG}"))
        r = frappe.db.get_value(DT, Q1, ["status", "approved_by"], as_dict=True)
        logged = frappe.get_all("PARIS Audit Log", filters={"event": "supplier_price_approved", "reference_name": Q1}, limit=1)
        return r.status == "Approved" and bool(logged), str(r)
    check("owner_approves_with_reason_logged", owner_approves)
    frappe.db.commit()
    def edit_after_approval():
        d = frappe.get_doc(PI, q1.name)
        d.items[0].rate = d.items[0].price_list_rate = 131
        d.save(ignore_permissions=True)
        frappe.db.commit()
        return raises(lambda: frappe.get_doc(PI, q1.name).submit(), "SUP_PRICE_APPROVAL")
    check("edit_after_approval_needs_a_new_approval", edit_after_approval)
    frappe.db.rollback()
    def qty_edit_after_approval():
        d = frappe.get_doc(PI, q1.name)
        d.items[0].rate = d.items[0].price_list_rate = 130
        d.save(ignore_permissions=True)
        frappe.db.commit()
        back = frappe.get_doc(PI, q1.name)
        back.items[0].qty = 40
        back.save(ignore_permissions=True)
        frappe.db.commit()
        return raises(lambda: frappe.get_doc(PI, q1.name).submit(), "SUP_PRICE_APPROVAL")
    check("quantity_edit_after_approval_needs_a_new_approval", qty_edit_after_approval)
    frappe.db.rollback()
    def approve_current_and_submit():
        d = frappe.get_doc(PI, q1.name)
        d.items[0].qty = 4
        d.save(ignore_permissions=True)
        frappe.db.commit()
        rows = alerts(q1.name)
        state = {(r.status, round(flt(r.new_rate))) for r in rows}
        d = frappe.get_doc(PI, q1.name)
        d.submit()
        return d.docstatus == 1, str(state)
    check("back_to_the_approved_figures_submits_positive_control", approve_current_and_submit)
    frappe.db.commit()
    check("stale_approval_refused", lambda: as_user(OWNER, lambda: raises(lambda: SW.approve_price(
        [r.name for r in alerts(q1.name) if r.status == "Superseded"][0], f"TEST F13 stale approval for run {TAG}"), "STALE")))
    frappe.db.rollback()
    def amend():
        d = frappe.get_doc(PI, q1.name)
        d.cancel()
        frappe.db.commit()
        a = frappe.copy_doc(d)
        a.amended_from = d.name
        a.docstatus = 0
        a.insert(ignore_permissions=True)
        frappe.db.commit()
        return raises(lambda: frappe.get_doc(PI, a.name).submit(), "SUP_PRICE_APPROVAL")
    check("amendment_needs_its_own_approval", amend)
    frappe.db.rollback()
    check("cancelled_document_alerts_closed", lambda: (all(r.status != "Open" for r in alerts(q1.name)), str({r.status for r in alerts(q1.name)})))
    q2 = pi([(A, 3, 150)])
    frappe.db.commit()
    as_user(OWNER, lambda: SW.approve_price(alerts(q2.name, "Open")[0].name, f"TEST F13 owner approves before rename {TAG}"))
    frappe.db.commit()
    def rename_then_submit():
        try:
            new = frappe.rename_doc(PI, q2.name, f"F13-REN-{TAG}", force=True)
            frappe.db.commit()
        except Exception as e:  # noqa: BLE001
            frappe.db.rollback()
            return True, f"rename refused: {_err(e)}"
        return raises(lambda: frappe.get_doc(PI, new).submit(), "SUP_PRICE_APPROVAL")
    check("rename_after_approval_does_not_carry_it", rename_then_submit)
    frappe.db.rollback()
    # a lowered exchange rate: the supplier's dollar price rose 10 %, the pound price typed to look the same
    try:
        u1 = pi([(A, 2, 3.0)], currency="USD", conv=50, submit=False)
        frappe.db.commit()
        u1_rows = alerts(u1.name, "Open")
        if u1_rows:
            as_user(OWNER, lambda: SW.approve_price(u1_rows[0].name, f"TEST F13 approves the first dollar purchase {TAG}"))
        u1 = frappe.get_doc(PI, u1.name)
        u1.submit()
        frappe.db.commit()
        u2 = pi([(A, 2, 3.3)], currency="USD", conv=50 * 3.0 / 3.3)
        frappe.db.commit()
        check("lowered_exchange_rate_does_not_hide_a_dollar_rise", lambda: (lambda r: (bool(r) and r[0].compared_in == "USD", str(r)))(alerts(u2.name, "Open")))
        check("foreign_currency_submit_refused", lambda: raises(lambda: frappe.get_doc(PI, u2.name).submit(), "SUP_PRICE_APPROVAL"))
        frappe.db.rollback()
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _info(f"a dollar purchase could not be made on this site ({_err(e)}): the currency case is covered by the unit tests only")
    # landed cost: freight added after the receipt counts as a price change while approval is required
    try:
        last = alerts(q1.name)
        r1 = frappe.get_doc({"doctype": PR, "supplier": S, "company": COMPANY, "set_warehouse": wa, "set_posting_time": 1, "posting_date": str(TODAY),
                             "items": [{"item_code": C, "qty": 10, "rate": 50, "price_list_rate": 50, "warehouse": wa}]}).insert(ignore_permissions=True)
        r1.submit()
        frappe.db.commit()
        exp = frappe.get_cached_value("Company", COMPANY, "expenses_included_in_valuation") or frappe.get_all(
            "Account", filters={"company": COMPANY, "is_group": 0, "root_type": "Expense"}, pluck="name", limit=1)[0]
        def lcv(amount):
            v = frappe.get_doc({"doctype": "Landed Cost Voucher", "company": COMPANY, "distribute_charges_based_on": "Qty",
                                "purchase_receipts": [{"receipt_document_type": PR, "receipt_document": r1.name, "supplier": S}],
                                "taxes": [{"expense_account": exp, "description": "TEST F13 freight", "amount": amount}]})
            v.get_items_from_purchase_receipts()
            v.insert(ignore_permissions=True)
            return v
        small = lcv(10)
        check("small_landed_cost_submits_positive_control", lambda: (small.submit() or True) and small.docstatus == 1)
        frappe.db.commit()
        big = lcv(200)
        frappe.db.commit()
        check("landed_cost_above_threshold_refused_without_approval", lambda: raises(lambda: frappe.get_doc("Landed Cost Voucher", big.name).submit(),
                                                                                     "SUP_PRICE_APPROVAL"))
        frappe.db.rollback()
        _info(f"landed cost rows {[(r.kind, r.status) for r in alerts(big.name)]} last={len(last)}")
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _out("landed_cost_case_could_run", False, _err(e))
    def non_owner_cannot_switch_off():
        def change():
            s = frappe.get_single("PARIS Settings")
            s.supplier_price_require_approval = 0
            s.limit_change_reason = f"TEST F13 run {TAG} switches the approval off {secrets.token_hex(2)}"
            s.save(ignore_permissions=True)
        r = as_user(U["acc"], lambda: refused(change))
        frappe.db.rollback()
        return r[0] and frappe.db.get_single_value("PARIS Settings", "supplier_price_require_approval") in (1, "1"), r[1]
    check("accountant_cannot_switch_require_approval_off", non_owner_cannot_switch_off)
    set_setting("supplier_price_require_approval", 0)
    frappe.db.commit()
    # ---------------------------------------------------------------- (b) returns awaiting a credit note
    def receipt(item, wh, qty, rate, days_ago, supplier=None):
        d = frappe.get_doc({"doctype": PR, "supplier": supplier or S2, "company": COMPANY, "set_warehouse": wh, "set_posting_time": 1,
                            "posting_date": str(add_days(TODAY, -days_ago)), "items": [{"item_code": item, "qty": qty, "rate": rate, "price_list_rate": rate,
                                                                                        "warehouse": wh}]}).insert(ignore_permissions=True)
        d.submit()
        return d
    def give_back(pr, days_ago):
        from erpnext.controllers.sales_and_purchase_return import make_return_doc
        r = make_return_doc(PR, pr.name)
        r.set_posting_time = 1
        r.posting_date = str(add_days(TODAY, -days_ago))
        r.insert(ignore_permissions=True)
        r.submit()
        return r
    ra = give_back(receipt(C, wa, 2, 60, 30), 20)
    rb = give_back(receipt(C, wb, 3, 60, 30), 20)
    rf = give_back(receipt(C, wa, 1, 60, 10), 3)
    frappe.db.commit()
    def live(user=None):
        return {r["return_receipt"]: r for r in (as_user(user, lambda: SW.awaiting_credit_notes()) if user else SW.awaiting_credit_notes())["rows"]}
    check("return_without_debit_note_listed_with_value_and_age", lambda: (lambda rows: (
        ra.name in rows and abs(rows[ra.name]["value"] - 120) < 0.01 and rows[ra.name]["age"] == 20 and rb.name in rows, str(rows.get(ra.name))))(live()))
    check("fresh_return_not_listed_before_n_days", lambda: (rf.name not in live(), ""))
    def run_check():
        new = SW.check_credit_notes()
        frappe.db.commit()
        rows = {r.return_receipt: r for r in frappe.get_all(DT, filters={"kind": "Awaiting Credit Note", "return_receipt": ["in", [ra.name, rb.name, rf.name]]},
                                                            fields=["name", "return_receipt", "status", "value", "age_days", "branch"])}
        ok = ra.name in rows and rb.name in rows and rf.name not in rows and rows[ra.name].status == "Open" and rows[ra.name].branch == wa
        return ok, f"new={len(new)} rows={list(rows)}"
    check("daily_check_writes_alert_rows", run_check)
    check("daily_check_queues_whatsapp_count_pending", lambda: bool(frappe.get_all("PARIS WhatsApp Message", filters={
        "status": "Pending", "message": ["like", "%مرتجع%"]}, limit=1)))
    check("daily_check_rerun_adds_nothing", lambda: (lambda n: (n == [], str(n)))(SW.check_credit_notes()))
    frappe.db.commit()
    RA = frappe.get_all(DT, filters={"kind": "Awaiting Credit Note", "return_receipt": ra.name}, pluck="name")[0]
    RB = frappe.get_all(DT, filters={"kind": "Awaiting Credit Note", "return_receipt": rb.name}, pluck="name")[0]
    # scope: a branch manager with the owner's Grant sees his branch only, without value, never a price row
    rules = []
    try:
        def owner_rule(user, action, decision):
            def mk():
                r = frappe.get_doc({"doctype": "PARIS Permission Rule", "user": user, "action": action, "decision": decision,
                                    "reason": f"TEST F13 rule for run {TAG} ({action} {decision})"})
                r.insert()
                return r.name
            return as_user(OWNER, mk)
        rules.append(owner_rule(U["mgr_a"], "SUP-ALERT-VIEW", "Grant"))
        rules.append(owner_rule(U["mgr_b"], "SUP-ALERT-VIEW", "Grant"))
        rules.append(owner_rule(U["cashier"], "SUP-ALERT-VIEW", "Grant"))
        rules.append(owner_rule(U["acc2"], "SUP-ALERT-VIEW", "Ask"))
        rules.append(owner_rule(U["acc"], "SUP-MATCH-CREDIT", "Block"))
        frappe.db.commit()
        check("granted_branch_manager_sees_own_branch_return_positive_control", lambda: (RA in (seen(U["mgr_a"]) or set()), str(seen(U["mgr_a"]))))
        check("granted_branch_manager_never_sees_other_branch", lambda: (RB not in (seen(U["mgr_a"]) or set()), ""))
        check("other_branch_manager_sees_his_own_positive_control", lambda: (RB in (seen(U["mgr_b"]) or set()) and RA not in (seen(U["mgr_b"]) or set()), ""))
        check("granted_branch_manager_still_no_price_row", lambda: (R1 not in (seen(U["mgr_a"]) or set()), ""))
        check("granted_branch_manager_refused_other_branch_row_by_name", lambda: as_user(U["mgr_a"], lambda: refused(lambda: frappe.client.get(DT, RB))))
        check("granted_branch_manager_reads_own_row_without_value", lambda: as_user(U["mgr_a"], lambda: (lambda d: (
            d.get("name") == RA and not d.get("value") and not d.get("remaining"), str({k: d.get(k) for k in ("value", "remaining", "branch")})))(
            frappe.client.get(DT, RA))))
        check("granted_branch_manager_live_list_own_branch_no_value", lambda: (lambda rows: (
            ra.name in rows and rb.name not in rows and "value" not in rows[ra.name], str(rows.get(ra.name))))(live(U["mgr_a"])))
        check("granted_branch_manager_list_screen_no_price", lambda: as_user(U["mgr_a"], lambda: (lambda rows: (
            all(r["kind"] == "Awaiting Credit Note" for r in rows) and RA in {r["name"] for r in rows} and RB not in {r["name"] for r in rows}
            and all("value" not in r for r in rows), f"{len(rows)} rows"))(SW.supplier_alerts())))
        check("granted_branch_manager_cannot_match_a_credit_note", lambda: as_user(U["mgr_a"], lambda: refused(lambda: SW.match_credit_note(
            ra.name, "Journal Entry", "X", f"TEST F13 match by a manager {TAG}"))))
        check("granted_cashier_still_refused_fixed_guard", lambda: as_user(U["cashier"], lambda: refused(lambda: SW.supplier_alerts())))
        check("granted_cashier_sees_no_row", lambda: (seen(U["cashier"]) in ("refused", set()), str(seen(U["cashier"]))))
        check("block_rule_stops_matching", lambda: as_user(U["acc"], lambda: refused(lambda: SW.match_credit_note(
            rb.name, "Journal Entry", "X", f"TEST F13 match under a block {TAG}"))))
        frappe.flags.in_test = True
        try:
            check("ask_rule_refuses_and_says_so", lambda: as_user(U["acc2"], lambda: refused(lambda: SW.supplier_alerts(), "ASK_OWNER")))
            PRM.flush_asks()
            check("ask_rule_alerts_the_owner", lambda: bool(frappe.get_all("Notification Log", filters={
                "for_user": OWNER, "subject": ["like", f"%{U['acc2']} SUP-ALERT-VIEW%"]}, limit=1)))
        finally:
            frappe.flags.in_test = False
        check("nobody_writes_a_rule_for_himself", lambda: as_user(U["acc"], lambda: raises(lambda: frappe.get_doc({
            "doctype": "PARIS Permission Rule", "user": U["acc"], "action": "SUP-APPROVE-PRICE", "decision": "Grant",
            "reason": "TEST F13 self grant attempt"}).insert())))
        frappe.db.rollback()
    finally:
        for n in rules:
            try:
                as_user(OWNER, lambda n=n: frappe.delete_doc("PARIS Permission Rule", n))
            except Exception as e:  # noqa: BLE001
                _info(f"rule {n} not removed: {_err(e)}")
        frappe.db.commit()
    check("rule_removed_branch_manager_refused_again", lambda: as_user(U["mgr_a"], lambda: refused(lambda: SW.awaiting_credit_notes())))
    # a debit note made from the return clears it
    def debit_note():
        from erpnext.stock.doctype.purchase_receipt.purchase_receipt import make_purchase_invoice
        d = make_purchase_invoice(ra.name)
        d.is_return = 1
        d.bill_no = f"F13-DN-{TAG}"
        d.insert(ignore_permissions=True)
        d.submit()
        frappe.db.commit()
        SW.check_credit_notes()
        frappe.db.commit()
        st = frappe.db.get_value(DT, RA, "status")
        return st == "Resolved" and ra.name not in live(), f"{d.name} linked={[i.purchase_receipt for i in d.items]} status={st}"
    check("debit_note_from_the_return_clears_it", debit_note)
    # a credit note matched by hand: once, same supplier, a debit to the supplier
    payable = frappe.get_cached_value("Company", COMPANY, "default_payable_account")
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    def je(party, amount):
        d = frappe.get_doc({"doctype": "Journal Entry", "company": COMPANY, "posting_date": str(TODAY), "voucher_type": "Debit Note",
                            "accounts": [{"account": payable, "party_type": "Supplier", "party": party, "debit_in_account_currency": amount},
                                         {"account": cash, "credit_in_account_currency": amount}], "user_remark": f"TEST F13 credit note {TAG}"})
        d.insert(ignore_permissions=True)
        d.submit()
        return d.name
    j1, j_other = je(S2, 180), je(S, 180)
    frappe.db.commit()
    check("match_needs_a_reason", lambda: as_user(U["acc"], lambda: raises(lambda: SW.match_credit_note(rb.name, "Journal Entry", j1, "x"), "REASON")))
    check("match_another_suppliers_note_refused", lambda: as_user(U["acc"], lambda: raises(lambda: SW.match_credit_note(
        rb.name, "Journal Entry", j_other, f"TEST F13 wrong supplier {TAG}"), "BAD_VOUCHER")))
    frappe.db.rollback()
    def match():
        as_user(U["acc"], lambda: SW.match_credit_note(rb.name, "Journal Entry", j1, f"TEST F13 credit note received by mail {TAG}"))
        frappe.db.commit()
        st = frappe.db.get_value(DT, RB, ["status", "credit_voucher_name"], as_dict=True)
        logged = frappe.get_all("PARIS Audit Log", filters={"event": "supplier_credit_matched", "reference_name": RB}, limit=1)
        return st.status == "Resolved" and st.credit_voucher_name == j1 and rb.name not in live() and bool(logged), str(st)
    check("accountant_matches_a_credit_note_by_hand", match)
    rf2 = give_back(receipt(C, wa, 1, 60, 40), 20)
    frappe.db.commit()
    check("same_credit_note_cannot_clear_a_second_return", lambda: as_user(U["acc"], lambda: raises(lambda: SW.match_credit_note(
        rf2.name, "Journal Entry", j1, f"TEST F13 second claim of the same note {TAG}"), "ALREADY_MATCHED")))
    frappe.db.rollback()
    check("second_return_still_awaiting", lambda: (rf2.name in live(), ""))
    check("draft_or_unknown_voucher_refused", lambda: as_user(U["acc"], lambda: raises(lambda: SW.match_credit_note(
        rf2.name, "Journal Entry", f"NO-SUCH-{TAG}", f"TEST F13 unknown voucher {TAG}"), "BAD_VOUCHER")))
    frappe.db.rollback()
    check("run_now_refused_to_cashier", lambda: as_user(U["cashier"], lambda: refused(lambda: SW.run_credit_check())))
    check("run_now_by_accountant_positive_control", lambda: as_user(U["acc"], lambda: (lambda r: (r.get("done") is True and "new" not in r, str(r)))(
        SW.run_credit_check())))
    frappe.db.commit()
    # ---------------------------------------------------------------- the owner's settings
    def change(field, value, reason=True):
        s = frappe.get_single("PARIS Settings")
        s.set(field, value)
        if reason:
            s.limit_change_reason = f"TEST F13 run {TAG} sets {field} to {value} at {secrets.token_hex(2)}"
        s.save(ignore_permissions=True)
    check("system_manager_cannot_change_the_percent", lambda: as_user(U["sysmgr"], lambda: refused(lambda: change("supplier_price_alert_percent", 50))))
    frappe.db.rollback()
    check("accountant_cannot_change_the_days", lambda: as_user(U["acc"], lambda: refused(lambda: change("supplier_credit_note_days", 90))))
    frappe.db.rollback()
    check("accountant_cannot_blank_the_percent", lambda: as_user(U["acc"], lambda: refused(lambda: change("supplier_price_alert_percent", None))))
    frappe.db.rollback()
    check("settings_unchanged_after_refusals", lambda: (lambda p, d: (flt(p) == 5 and int(flt(d)) == 14, f"percent={p} days={d}"))(
        frappe.db.get_single_value("PARIS Settings", "supplier_price_alert_percent"), frappe.db.get_single_value("PARIS Settings", "supplier_credit_note_days")))
    check("owner_change_needs_a_fresh_reason", lambda: as_user(OWNER, lambda: raises(lambda: change("supplier_price_alert_percent", 8, reason=False), "REASON")))
    frappe.db.rollback()
    def owner_change():
        change("supplier_price_alert_percent", 8)
        logged = frappe.get_all("PARIS Audit Log", filters={"event": "limit_change", "reference_doctype": "PARIS Settings"}, fields=["details"],
                                order_by="creation desc", limit_page_length=1)
        ok = flt(frappe.db.get_single_value("PARIS Settings", "supplier_price_alert_percent")) == 8 and bool(logged) \
            and "supplier_price_alert_percent" in (logged[0].details or "")
        change("supplier_price_alert_percent", 5)
        return ok, f"logged={bool(logged)}"
    check("owner_changes_percent_with_reason_logged", lambda: as_user(OWNER, owner_change))
    check("percent_out_of_range_refused", lambda: as_user(OWNER, lambda: raises(lambda: change("supplier_price_alert_percent", 500), "BAD_PAYLOAD")))
    frappe.db.rollback()
    check("days_out_of_range_refused", lambda: as_user(OWNER, lambda: raises(lambda: change("supplier_credit_note_days", 0), "BAD_PAYLOAD")))
    frappe.db.rollback()
    frappe.db.commit()
    # ---------------------------------------------------------------- D-036: with an owner designated
    had_owner = frappe.db.get_single_value("PARIS Settings", "owner_account")
    try:
        if not had_owner:
            set_setting("owner_account", U["owner_t"])
        owner_now = OW.owner_account()
        check("d036_owner_designated_for_this_block", lambda: (bool(owner_now), str(owner_now)))
        check("d036_system_manager_refused_list_screen", lambda: as_user(U["sysmgr"], lambda: refused(lambda: SW.supplier_alerts())))
        check("d036_system_manager_refused_awaiting_list", lambda: as_user(U["sysmgr"], lambda: refused(lambda: SW.awaiting_credit_notes())))
        check("d036_system_manager_sees_no_row", lambda: (seen(U["sysmgr"]) in ("refused", set()), str(seen(U["sysmgr"]))))
        check("d036_system_manager_refused_row_by_name", lambda: as_user(U["sysmgr"], lambda: refused(lambda: frappe.client.get(DT, R1))))
        check("d036_administrator_is_no_owner_now", lambda: refused(lambda: SW.supplier_alerts()))
        for label, path, fd in (("rest", f"/api/resource/{DT}/{R1}", {}),
                                ("client_get", "/api/method/frappe.client.get", {"doctype": DT, "name": R1}),
                                ("form_load", "/api/method/frappe.desk.form.load.getdoc", {"doctype": DT, "name": R1}),
                                ("printview", "/printview", {"doctype": DT, "name": R1}),
                                ("report_view", "/api/method/frappe.desk.reportview.get", {"doctype": DT})):
            check(f"d036_administrator_refused_route_{label}", lambda path=path, fd=fd: refused(lambda: SW.refuse_request("Administrator", path, fd),
                                                                                                "PERMISSION"))
            check(f"d036_system_manager_refused_route_{label}", lambda path=path, fd=fd: refused(lambda: SW.refuse_request(U["sysmgr"], path, fd),
                                                                                                 "PERMISSION"))
        check("d036_accountant_passes_the_route_guard_positive_control", lambda: SW.refuse_request(U["acc"], f"/api/resource/{DT}/{R1}", {}) is None)
        if owner_now == U["owner_t"]:
            check("d036_owner_passes_the_route_guard_positive_control", lambda: SW.refuse_request(U["owner_t"], f"/api/resource/{DT}/{R1}", {}) is None)
            check("d036_owner_sees_everything_with_figures", lambda: as_user(U["owner_t"], lambda: (lambda rows: (
                R1 in {r["name"] for r in rows} and all("old_rate" in r for r in rows if r["kind"] == "Price Change"), f"{len(rows)} rows"))(
                SW.supplier_alerts())))
            check("d036_owner_alone_approves_now", lambda: as_user(U["sysmgr"], lambda: refused(lambda: SW.approve_price(R1, f"TEST F13 sys approves {TAG}"))))
    finally:
        if not had_owner:
            set_setting("owner_account", None)
        for f, v in had.items():
            if v:
                set_setting(f, v[0][0])
            else:
                frappe.db.sql("delete from `tabSingles` where `doctype` = 'PARIS Settings' and `field` = %s", (f,))
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()
    audit_log.flush_deferred()
    frappe.db.commit()


TODAY = None
try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_f13_runtime", "exec"), {"__name__": "__paris_f13__"})

print("INFO paris_f13 end of script", flush=True)
