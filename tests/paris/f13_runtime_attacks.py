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
    # D-072: was "the old and new price in the note on the document"; Michael's decision D-099 keeps the figures off the document (the note there
    # carries no figure) and shows them through SW.price_note to the people the owner allows (SUP-PRICE-NOTE). Same figures checked, read there.
    check("flag_and_note_on_the_document", lambda: (lambda d, n: (d.paris_price_alert == 1 and bool(d.paris_price_alert_note)
                                                                  and not any(ch.isdigit() for ch in d.paris_price_alert_note)
                                                                  and "100" in n and "110" in n, f"{d.paris_price_alert_note} / {n}"))(
        frappe.get_doc(PI, p3.name), SW.price_note(PI, p3.name)["note"]))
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
    # Fable review B3 (D-072): a credit note is a debit to the supplier against the goods account, never against Cash (that is a payment);
    # this helper credited Cash before the review and now credits a non-cash account
    cc = frappe.get_cached_value("Company", COMPANY, "cost_center")
    back_acc = frappe.get_cached_value("Company", COMPANY, "stock_received_but_not_billed") or frappe.get_all("Account", filters={
        "company": COMPANY, "is_group": 0, "root_type": "Liability", "account_type": ["not in", ["Bank", "Cash", "Payable", "Receivable"]]},
        pluck="name", limit=1)[0]
    def je(party, amount):
        d = frappe.get_doc({"doctype": "Journal Entry", "company": COMPANY, "posting_date": str(TODAY), "voucher_type": "Debit Note",
                            "accounts": [{"account": payable, "party_type": "Supplier", "party": party, "debit_in_account_currency": amount},
                                         {"account": back_acc, "credit_in_account_currency": amount, "cost_center": cc}],
                            "user_remark": f"TEST F13 credit note {TAG}"})
        d.insert(ignore_permissions=True)
        d.submit()
        return d.name
    j1, j_other = je(S2, 180), je(S, 180)
    frappe.db.commit()
    check("match_needs_a_reason", lambda: as_user(U["acc"], lambda: raises(lambda: SW.match_credit_note(rb.name, "Journal Entry", j1, "x"), "REASON")))
    check("match_another_suppliers_note_refused", lambda: as_user(U["acc"], lambda: raises(lambda: SW.match_credit_note(
        rb.name, "Journal Entry", j_other, f"TEST F13 wrong supplier credit note {TAG}"), "BAD_VOUCHER")))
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
        rf2.name, "Journal Entry", f"NO-SUCH-{TAG}", f"TEST F13 unknown voucher number given {TAG}"), "BAD_VOUCHER")))
    frappe.db.rollback()
    check("run_now_refused_to_cashier", lambda: as_user(U["cashier"], lambda: refused(lambda: SW.run_credit_check())))
    check("run_now_by_accountant_positive_control", lambda: as_user(U["acc"], lambda: (lambda r: (r.get("done") is True and "new" not in r, str(r)))(
        SW.run_credit_check())))
    frappe.db.commit()
    review(dict(U=U, OWNER=OWNER, S2=S2, wa=wa, wb=wb, group=group, sg=sg[0], pi=pi, receipt=receipt, give_back=give_back, live=live, seen=seen,
                payable=payable, cash=cash, back_acc=back_acc, cc=cc, je=je, RA=RA, C=C))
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
        def http_shaped(user, path, fd):
            def inner():
                frappe.local.request = frappe._dict(method="GET", path=path, headers={})
                frappe.local.form_dict = frappe._dict(fd)          # after set_user (it clears form_dict)
                return refused(lambda: SW.before_request(), "PERMISSION")
            try:
                return as_user(user, inner)
            finally:
                frappe.local.request = None
                frappe.local.form_dict = frappe._dict()
        check("review_d036_http_administrator_rest_refused", lambda: http_shaped("Administrator", f"/api/resource/{DT}/{R1}", {}))
        check("review_d036_http_system_manager_report_view_refused", lambda: http_shaped(
            U["sysmgr"], "/api/method/frappe.desk.reportview.get", {"cmd": "frappe.desk.reportview.get", "doctype": DT}))
        check("review_d036_http_system_manager_get_list_refused", lambda: http_shaped(
            U["sysmgr"], "/api/method/frappe.client.get_list", {"doctype": DT, "fields": json.dumps(["name", "value"])}))
        def http_accountant():
            frappe.local.request = frappe._dict(method="GET", path=f"/api/resource/{DT}/{R1}", headers={})
            frappe.local.form_dict = frappe._dict()
            try:
                return as_user(U["acc"], lambda: SW.before_request() is None)
            finally:
                frappe.local.request = None
                frappe.local.form_dict = frappe._dict()
        check("review_d036_http_accountant_passes_positive_control", http_accountant)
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


def review(c):
    """The Fable review of 11 Dec (static, not run): each finding proven or disproven on a real site. Names start with review_."""
    import re
    from frappe.desk.doctype.bulk_update.bulk_update import submit_cancel_or_update_docs
    from paris_erp import supplier_watch as SW
    U, OWNER, S2, wa, group = c["U"], c["OWNER"], c["S2"], c["wa"], c["group"]
    pi, receipt, give_back, live, je = c["pi"], c["receipt"], c["give_back"], c["live"], c["je"]
    JE = "Journal Entry"
    SR = frappe.get_doc({"doctype": "Supplier", "supplier_name": f"TEST F13 R {TAG}", "supplier_group": c["sg"]}).insert(ignore_permissions=True).name
    IR = make_item(f"TEST-F13-R-{TAG}", group)
    IZ = make_item(f"TEST-F13-Z-{TAG}", group)
    IS = make_item(f"TEST-F13-D-{TAG}", group)
    IA = make_item(f"TEST-F13-HA-{TAG}", group, part_no=f"F13H{TAG}", supplier=SR)
    IB = make_item(f"TEST-F13-HB-{TAG}", group, part_no=f"F13H{TAG}", supplier=SR)
    U["acc3"] = make_user("acc3", ["Accounts Manager"])
    U["ed1"] = make_user("ed1", ["Accounts Manager", "Purchase User"])         # edits a purchase invoice (an Accounts Manager alone reads no Item)
    U["ed2"] = make_user("ed2", ["Accounts Manager", "Purchase User"])
    U["pu"] = make_user("pu", ["Purchase User", "Accounts User"])     # a purchasing clerk (a Purchase User alone is branch staff: no stock document)
    U["stk"] = make_user("stk", ["Stock User"])
    rules = []

    def why():
        return f"TEST F13 review run {TAG} reason {secrets.token_hex(4)} for this one"          # a reason is never repeated (REASON_REPEATED)

    def rule(user, action, decision):
        def mk():
            r = frappe.get_doc({"doctype": "PARIS Permission Rule", "user": user, "action": action, "decision": decision,
                                "reason": f"TEST F13 review rule {TAG} ({action} {decision})"})
            r.insert()
            return r.name
        rules.append(as_user(OWNER, mk))

    def no_digits(r):
        return r[0] and not re.search(r"[0-9]", r[1]), r[1]

    def flush():
        frappe.db.rollback()
        SW.flush_pending()
        frappe.db.commit()

    pi([(IR, 10, 100)], submit=True, supplier=SR)
    rr = receipt(IR, wa, 2, 100, 0, supplier=SR)
    frappe.db.commit()
    try:
        # ------------------------------------------------ permission before BAD_PAYLOAD (no oracle on names)
        check("review_approve_unknown_alert_branch_manager_permission_first", lambda: as_user(U["mgr_a"], lambda: refused(
            lambda: SW.approve_price(f"NO-SUCH-{TAG}", why()))))
        check("review_approve_unknown_alert_accountant_without_rule_permission_first", lambda: as_user(U["acc2"], lambda: refused(
            lambda: SW.approve_price(f"NO-SUCH-{TAG}", why()))))
        check("review_match_unknown_return_branch_manager_permission_first", lambda: as_user(U["mgr_b"], lambda: refused(
            lambda: SW.match_credit_note(f"NO-SUCH-{TAG}", JE, "X", why()))))
        check("review_owner_unknown_alert_bad_payload_positive_control", lambda: as_user(OWNER, lambda: raises(
            lambda: SW.approve_price(f"NO-SUCH-{TAG}", why()), "BAD_PAYLOAD")))
        frappe.db.rollback()
        # ------------------------------------------------ B1: a "return" with a positive quantity and no return_against
        # first CI run (2b37361): ERPNext refuses a Purchase INVOICE return with +qty at validate ("quantity must be negative number")
        # although return_against is empty: disproved for invoices, kept as a test
        def ret_plus(dt):
            def make():
                if dt == PI:
                    return pi([(IR, 2, 140)], supplier=SR, is_return=1)
                return frappe.get_doc({"doctype": PR, "supplier": SR, "company": COMPANY, "is_return": 1, "set_warehouse": wa, "set_posting_time": 1,
                                       "posting_date": str(TODAY), "items": [{"item_code": IR, "qty": 2, "rate": 140, "price_list_rate": 140,
                                                                              "warehouse": wa}]}).insert(ignore_permissions=True)
            r = raises(make, "must be negative")
            frappe.db.rollback()
            left = frappe.get_all(dt, filters={"supplier": SR, "is_return": 1, "docstatus": ["<", 2]}, limit=1)
            return r[0] and not left, f"{r[1]} left={left}"
        check("review_b1_disproved_invoice_return_with_positive_qty_refused_by_erpnext", lambda: ret_plus(PI))
        # second CI run (251ee46): a Purchase RECEIPT return with +qty and no return_against IS accepted by ERPNext: B1 stands for receipts
        def pr_plus():
            return frappe.get_doc({"doctype": PR, "supplier": SR, "company": COMPANY, "is_return": 1, "set_warehouse": wa, "set_posting_time": 1,
                                   "posting_date": str(TODAY), "items": [{"item_code": IR, "qty": 2, "rate": 140, "price_list_rate": 140,
                                                                          "warehouse": wa}]}).insert(ignore_permissions=True)
        def pr_plus_flagged():
            d = pr_plus()
            frappe.db.commit()
            rows = alerts(d.name, "Open")
            return bool(rows) and abs(flt(rows[0].new_rate) - 140) < 0.01, f"{d.name} rows={len(rows)}"
        check("review_b1_receipt_return_with_positive_qty_flagged_on_save", pr_plus_flagged)
        # third CI run (5cf3fd9): ERPNext refuses to SUBMIT that receipt ("quantity must be negative number"): only a draft is possible,
        # so B1 is disproved for posting on both doctypes; the draft is now flagged and the approval gate runs before ERPNext's refusal
        def pr_plus_route():
            d = pr_plus()
            frappe.db.commit()
            r = raises(lambda: frappe.get_doc(PR, d.name).submit(), "must be negative")
            frappe.db.rollback()
            st = frappe.db.get_value(PR, d.name, "docstatus")
            return r[0] and st == 0, f"{r[1]} docstatus={st} (require approval off)"
        check("review_b1_disproved_receipt_return_with_positive_qty_refused_at_submit_by_erpnext", pr_plus_route)
        # ------------------------------------------------ the reference: per basis, same day, zero rate
        pi([(IA, 1, 100)], supplier=SR, submit=True, posting=add_days(TODAY, -3))
        for _k in range(3):
            pi([(IB, 1, 200)], supplier=SR, submit=True, posting=add_days(TODAY, -2))
        frappe.db.commit()
        def own_item_first():
            d = pi([(IA, 1, 200)], supplier=SR)
            r = alerts(d.name, "Open")
            return bool(r) and r[0].basis == "item" and abs(flt(r[0].old_rate) - 100) < 0.01, str([(x.basis, x.old_rate) for x in r])
        check("review_reference_is_the_items_own_older_purchase_not_newer_code_siblings", own_item_first)
        check("review_code_sibling_own_price_not_flagged_positive_control", lambda: (lambda d: (not alerts(d.name), str(alerts(d.name))))(
            pi([(IB, 1, 200)], supplier=SR)))
        pi([(IS, 1, 200)], supplier=SR, submit=True, posting_time="18:00:00")
        pi([(IS, 1, 100)], supplier=SR, submit=True, posting_time="09:00:00")
        frappe.db.commit()
        check("review_same_day_last_purchase_is_the_later_time", lambda: (lambda d: (lambda r: (
            bool(r) and abs(flt(r[0].old_rate) - 200) < 0.01, str([x.old_rate for x in r])))(alerts(d.name)))(pi([(IS, 1, 100)], supplier=SR)))
        check("review_same_day_later_price_not_flagged_positive_control", lambda: (lambda d: (not alerts(d.name), str(alerts(d.name))))(
            pi([(IS, 1, 200)], supplier=SR)))
        pi([(IZ, 1, 0)], supplier=SR, submit=True)
        frappe.db.commit()
        check("review_zero_rate_last_purchase_then_a_price_flagged", lambda: (lambda d: (lambda r: (
            bool(r) and abs(flt(r[0].old_rate)) < 0.01 and abs(flt(r[0].new_rate) - 50) < 0.01, str([(x.old_rate, x.new_rate) for x in r])))(
            alerts(d.name)))(pi([(IZ, 1, 50)], supplier=SR)))
        check("review_zero_after_zero_not_flagged_positive_control", lambda: (lambda d: (not alerts(d.name), str(alerts(d.name))))(
            pi([(IZ, 1, 0)], supplier=SR)))
        frappe.db.commit()
        # ------------------------------------------------ four eyes: whoever set the figures does not approve them
        rule(U["ed1"], "SUP-APPROVE-PRICE", "Grant")
        rule(U["acc3"], "SUP-APPROVE-PRICE", "Grant")
        frappe.db.commit()
        fe = pi([(IR, 3, 100)], supplier=SR)
        frappe.db.commit()
        def x_sets_price():
            d = frappe.get_doc(PI, fe.name)
            d.items[0].rate = d.items[0].price_list_rate = 150
            d.flags.ignore_permissions = True
            d.save()
        def edits():
            as_user(U["ed1"], x_sets_price)
            frappe.db.commit()
            as_user(U["ed2"], lambda: frappe.get_doc(PI, fe.name).save(ignore_permissions=True))
            frappe.db.commit()
            return True
        check("review_four_eyes_edits_made", edits)
        fe_rows = alerts(fe.name, "Open")
        FE = fe_rows[0].name if fe_rows else f"NONE-{TAG}"
        check("review_four_eyes_setup_flagged_and_last_saved_by_a_colleague", lambda: (bool(fe_rows) and frappe.db.get_value(
            PI, fe.name, "modified_by") == U["ed2"], f"rows={len(fe_rows)} by={frappe.db.get_value(PI, fe.name, 'modified_by')}"))
        check("review_four_eyes_who_set_the_price_cannot_approve_after_a_colleague_resave", lambda: as_user(U["ed1"], lambda: refused(
            lambda: SW.approve_price(FE, why()))))
        frappe.db.rollback()
        check("review_four_eyes_untouched_colleague_approves_positive_control", lambda: as_user(U["acc3"], lambda: (
            SW.approve_price(FE, why()).get("status") == "Approved", "")))
        frappe.db.commit()
        # ------------------------------------------------ a background job gets the document's name, never its figures
        def job_args():
            got = []
            real = frappe.enqueue
            frappe.enqueue = lambda *a, **k: got.append(k)
            try:
                SW._defer({"doctype": PI, "name": fe.name, "count": 1, "payloads": [{"old_rate": 100.0, "new_rate": 150.0, "alert_key": "x"}]})
            finally:
                frappe.enqueue = real
            text = json.dumps(got, default=str)
            return bool(got) and not any(k in text for k in ("old_rate", "new_rate", "payloads", "alert_key")), text[:240]
        check("review_job_arguments_carry_no_rates", job_args)
        def job_runs():
            SW.write_pending([{"doctype": PI, "name": fe.name, "count": 1}])
            frappe.db.commit()
            return bool(alerts(fe.name)), str(len(alerts(fe.name)))
        check("review_job_recomputes_from_the_document_positive_control", job_runs)
        # ------------------------------------------------ require approval on
        set_setting("supplier_price_require_approval", 1)
        frappe.db.commit()
        frappe.flags.in_test = True
        try:
            def real_return():
                r = give_back(rr, 0)
                frappe.db.commit()
                return r.docstatus == 1 and not alerts(r.name), r.name
            check("review_b1_real_return_negative_qty_posts_positive_control", real_return)
            def pr_plus_refused():
                d = pr_plus()
                frappe.db.commit()
                r = raises(lambda: frappe.get_doc(PR, d.name).submit(), "SUP_PRICE_APPROVAL")
                flush()
                rows = alerts(d.name, "Open")
                return r[0] and bool(rows) and frappe.db.get_value(PR, d.name, "docstatus") == 0, f"{r[1]} rows={len(rows)}"
            check("review_b1_receipt_return_with_positive_qty_needs_approval", pr_plus_refused)
            # a switch of currency at the same company price
            def currency_switch():
                d = pi([(IR, 2, 2.0)], supplier=SR, currency="USD", conv=50)
                frappe.db.commit()
                rows = alerts(d.name, "Open")
                r = raises(lambda: frappe.get_doc(PI, d.name).submit(), "SUP_PRICE_APPROVAL")
                flush()
                return bool(rows) and rows[0].compared_in == "currency changed" and r[0], f"{[x.compared_in for x in rows]} {r[1]}"
            check("review_currency_switch_flagged_and_needs_approval", currency_switch)
            # non-valuation charges (category Total) carrying a price rise
            exp = [a.name for a in frappe.get_all("Account", filters={"company": COMPANY, "is_group": 0, "root_type": "Expense"},
                                                  fields=["name", "account_type"], order_by="name asc")
                   if (a.account_type or "") in ("", "Chargeable", "Expense Account")][0]
            def charged(amount):
                return pi([(IR, 2, 100)], supplier=SR, taxes=[{"charge_type": "Actual", "category": "Total", "add_deduct_tax": "Add",
                                                                "account_head": exp, "cost_center": c["cc"], "description": "TEST F13 handling",
                                                                "tax_amount": amount}])
            def charges_rise():
                d = charged(80)
                frappe.db.commit()
                rows = alerts(d.name, "Open")
                r = raises(lambda: frappe.get_doc(PI, d.name).submit(), "SUP_PRICE_APPROVAL")
                flush()
                return bool(rows) and r[0], f"{[(x.compared_in, x.new_rate) for x in rows]} {r[1]}"
            check("review_non_valuation_charge_rise_flagged_and_needs_approval", charges_rise)
            def small_charge():
                d = charged(2)
                frappe.db.commit()
                return not alerts(d.name), str([(x.compared_in, x.new_rate) for x in alerts(d.name)])
            check("review_small_non_valuation_charge_not_flagged_positive_control", small_charge)
            # a Purchase User, not Administrator
            def pu_receipt(rate):
                return frappe.get_doc({"doctype": PR, "supplier": SR, "company": COMPANY, "set_warehouse": wa, "set_posting_time": 1,
                                       "posting_date": str(TODAY), "items": [{"item_code": IR, "qty": 1, "rate": rate, "price_list_rate": rate,
                                                                              "warehouse": wa}]}).insert(ignore_permissions=True)
            pu_flagged = pu_receipt(160)
            pu_clean = pu_receipt(100)
            frappe.db.commit()
            def pu_submit(name):
                d = frappe.get_doc(PR, name)
                d.flags.ignore_permissions = True
                d.submit()
            check("review_purchase_user_submit_refused", lambda: as_user(U["pu"], lambda: raises(lambda: pu_submit(pu_flagged.name), "SUP_PRICE_APPROVAL")))
            flush()
            check("review_purchase_user_submit_clean_receipt_positive_control", lambda: (as_user(U["pu"], lambda: pu_submit(pu_clean.name)) or True)
                  and frappe.db.get_value(PR, pu_clean.name, "docstatus") == 1)
            frappe.db.commit()
            # bulk submit (the desk list's Submit action)
            bk = pi([(IR, 1, 170)], supplier=SR)
            bk_clean = pi([(IR, 1, 100)], supplier=SR)
            frappe.db.commit()
            def bulk(name):
                failed = submit_cancel_or_update_docs(PI, json.dumps([name]), "submit")
                frappe.db.commit()
                return failed
            check("review_bulk_submit_refused", lambda: (lambda f: (frappe.db.get_value(PI, bk.name, "docstatus") == 0, f"failed={f}"))(bulk(bk.name)))
            flush()
            check("review_bulk_submit_clean_invoice_positive_control", lambda: (lambda f: (frappe.db.get_value(PI, bk_clean.name, "docstatus") == 1,
                                                                                            f"failed={f}"))(bulk(bk_clean.name)))
            # D-072: this check proved the old open question (a Stock User read the old price in the note on the document). Michael decided (D-099):
            # the old / new price is shown only to people allowed to see cost, by the owner's D-097 rule SUP-PRICE-NOTE. It now proves the refusal.
            PFN = pu_flagged.name
            def has_figure(v):
                return any(ch.isdigit() for ch in str(v or ""))
            def stock_user_refused_note():
                d = as_user(U["stk"], lambda: frappe.client.get(PR, PFN))
                r = as_user(U["stk"], lambda: refused(lambda: SW.price_note(PR, PFN), "PRICE_NOTE"))
                return (d.get("paris_price_alert") == 1 and bool(d.get("paris_price_alert_note")) and not has_figure(d.get("paris_price_alert_note")) and r[0],
                        f"field={d.get('paris_price_alert_note')} {r[1]}")
            check("review_open_question_stock_user_reads_the_price_note_today", stock_user_refused_note)
            def note_of(user):
                return as_user(user, lambda: SW.price_note(PR, PFN)["note"])
            check("d099_owner_sees_the_price_note", lambda: (lambda n: ("100" in n and "160" in n, n))(note_of(OWNER)))
            check("d099_cost_reader_sees_the_price_note_by_default", lambda: (lambda n: ("100" in n and "160" in n, n))(note_of(U["pu"])))
            # the stored values: the document field, its Version rows and its list / report routes hold no figure (so no route can show one)
            check("d099_stored_field_holds_no_figure", lambda: (lambda v: (bool(v) and not any(ch.isdigit() for ch in v), v))(
                frappe.db.get_value(PR, PFN, "paris_price_alert_note")))
            def version_notes():
                vals = []
                for x in frappe.get_all("Version", filters={"ref_doctype": PR, "docname": PFN}, fields=["data"]):
                    for ch in (json.loads(x.data or "{}").get("changed") or []):
                        if ch and ch[0] == "paris_price_alert_note":
                            vals += [ch[1], ch[2]]
                return not any(has_figure(v) for v in vals), f"{len(vals)} note values in versions"
            check("d099_version_rows_hold_no_figure", version_notes)
            def stock_user_routes():
                from frappe.desk.form.load import getdoc
                from frappe.desk.reportview import get as rv_get
                def run():
                    getdoc(PR, PFN)
                    a = frappe.response.docs
                    b = frappe.get_list(PR, filters={"name": PFN}, fields=["name", "paris_price_alert_note"])
                    frappe.local.form_dict = frappe._dict(doctype=PR, fields=json.dumps(["paris_price_alert_note"]),
                                                          filters=json.dumps({"name": PFN}))
                    try:
                        c = rv_get()
                    finally:
                        frappe.local.form_dict = frappe._dict()
                    return a, b, c
                a, b, c = as_user(U["stk"], run)
                notes = ([x.get("paris_price_alert_note") for x in a if x.get("name") == PFN] + [x.get("paris_price_alert_note") for x in b]
                         + [r[list((c or {}).get("keys") or []).index("paris_price_alert_note")] for r in ((c or {}).get("values") or [])])
                return len(notes) >= 3 and all(n and not has_figure(n) for n in notes), f"{len(notes)} notes"
            check("d099_stock_user_routes_show_no_figure", stock_user_routes)
            rule(U["pu"], "SUP-PRICE-NOTE", "Block")
            check("d099_block_rule_hides_the_note_from_a_cost_reader", lambda: as_user(U["pu"], lambda: refused(lambda: SW.price_note(PR, PFN), "PRICE_NOTE")))
            rule(U["stk"], "SUP-PRICE-NOTE", "Grant")
            check("d099_grant_rule_shows_the_note_to_a_named_stock_user", lambda: (lambda n: ("100" in n and "160" in n, n))(note_of(U["stk"])))
            rule(U["cashier"], "SUP-PRICE-NOTE", "Grant")
            rule(U["mgr_a"], "SUP-PRICE-NOTE", "Grant")
            check("d099_grant_to_a_cashier_still_refused", lambda: as_user(U["cashier"], lambda: refused(lambda: SW.price_note(PR, PFN), "PRICE_NOTE")))
            check("d099_grant_to_a_branch_manager_still_refused", lambda: as_user(U["mgr_a"], lambda: refused(lambda: SW.price_note(PR, PFN), "PRICE_NOTE")))
            check("d099_viewer_flag_follows_the_rules", lambda: (SW.sees_price_note(U["stk"]) and not SW.sees_price_note(U["pu"])
                                                                and not SW.sees_price_note(U["cashier"]) and SW.sees_price_note(U["accu"]), ""))
            check("d099_only_purchase_documents", lambda: raises(lambda: SW.price_note("Sales Invoice", PFN), "BAD_DOCTYPE"))
        finally:
            frappe.flags.in_test = False
            set_setting("supplier_price_require_approval", 0)
            frappe.db.commit()
        # ------------------------------------------------ returns: a credit note is a real debit note, re-read every day
        def other_company_je(amount):
            j = je(S2, amount)
            other = frappe.get_all("Company", filters={"name": ["!=", COMPANY]}, pluck="name", limit=1)
            frappe.db.set_value(JE, j, "company", other[0] if other else f"TEST F13 OTHER {TAG}", update_modified=False)
            return j, "real other company" if other else "company field changed"
        def payment_je(amount):
            d = frappe.get_doc({"doctype": JE, "company": COMPANY, "posting_date": str(TODAY), "voucher_type": "Bank Entry", "cheque_no": f"F13{TAG}",
                                "cheque_date": str(TODAY), "accounts": [
                                    {"account": c["payable"], "party_type": "Supplier", "party": S2, "debit_in_account_currency": amount},
                                    {"account": c["cash"], "credit_in_account_currency": amount}], "user_remark": f"TEST F13 payment {TAG}"})
            d.insert(ignore_permissions=True)
            d.submit()
            return d.name
        def self_je(amount):
            d = frappe.get_doc({"doctype": JE, "company": COMPANY, "posting_date": str(TODAY), "voucher_type": "Journal Entry", "accounts": [
                {"account": c["payable"], "party_type": "Supplier", "party": S2, "debit_in_account_currency": amount},
                {"account": c["payable"], "party_type": "Supplier", "party": S2, "credit_in_account_currency": amount}],
                "user_remark": f"TEST F13 self cancelling {TAG}"})
            d.insert(ignore_permissions=True)
            d.submit()
            return d.name
        rd = give_back(receipt(c["C"], wa, 1, 60, 40), 20)
        frappe.db.commit()
        for label, maker in (("payment", payment_je), ("self_cancelling", self_je), ("other_company", other_company_je)):
            def bad(maker=maker):
                made = maker(60)
                j, how = made if isinstance(made, tuple) else (made, "")
                frappe.db.commit()
                r = as_user(U["acc"], lambda: raises(lambda: SW.match_credit_note(rd.name, JE, j, why()), "BAD_VOUCHER"))
                frappe.db.rollback()
                return r[0], f"{how} {r[1]}"
            check(f"review_b3_{label}_journal_entry_refused", bad)
        check("review_b3_return_still_awaiting_after_bad_vouchers", lambda: (rd.name in live(), ""))
        small = je(S2, 10)
        frappe.db.commit()
        check("review_shortfall_message_carries_no_figures", lambda: as_user(U["acc"], lambda: no_digits(raises(
            lambda: SW.match_credit_note(rd.name, JE, small, why()), "BAD_VOUCHER"))))
        frappe.db.rollback()
        rule(U["mgr_a"], "SUP-MATCH-CREDIT", "Grant")
        frappe.db.commit()
        check("review_granted_branch_manager_never_matches_and_sees_no_figures", lambda: as_user(U["mgr_a"], lambda: no_digits(refused(
            lambda: SW.match_credit_note(rd.name, JE, small, why())))))
        frappe.db.rollback()
        jd = je(S2, 60)
        frappe.db.commit()
        def real_note():
            as_user(U["acc"], lambda: SW.match_credit_note(rd.name, JE, jd, why()))
            frappe.db.commit()
            return rd.name not in live(), ""
        check("review_b3_real_debit_note_accepted_positive_control", real_note)
        # B2: a matched credit note cancelled -> the return is awaiting again
        def cancel_reopens():
            frappe.get_doc(JE, jd).cancel()
            frappe.db.commit()
            row = frappe.db.get_value(DT, {"kind": "Awaiting Credit Note", "return_receipt": rd.name}, ["status", "claim_key"], as_dict=True)
            return row.status == "Open" and not row.claim_key and rd.name in live(), str(row)
        check("review_b2_cancelled_credit_note_reopens_the_return", cancel_reopens)
        re2 = give_back(receipt(c["C"], wa, 1, 60, 40), 20)
        frappe.db.commit()
        je2 = je(S2, 60)
        frappe.db.commit()
        as_user(U["acc"], lambda: SW.match_credit_note(re2.name, JE, je2, why()))
        frappe.db.commit()
        def silent_cancel_reopens():
            frappe.db.set_value(JE, je2, "docstatus", 2, update_modified=False)      # a voucher no longer posted, whatever the route
            frappe.db.commit()
            SW.check_credit_notes()
            frappe.db.commit()
            row = frappe.db.get_value(DT, {"kind": "Awaiting Credit Note", "return_receipt": re2.name}, ["status", "claim_key"], as_dict=True)
            return row.status == "Open" and not row.claim_key and re2.name in live(), str(row)
        check("review_b2_daily_check_drops_a_claim_whose_voucher_is_not_posted", silent_cancel_reopens)
        def pi_note_cancel():
            r3 = give_back(receipt(c["C"], wa, 1, 60, 40), 20)
            dn = pi([(c["C"], -1, 60)], supplier=S2, is_return=1, submit=True)
            frappe.db.commit()
            as_user(U["acc"], lambda: SW.match_credit_note(r3.name, PI, dn.name, why()))
            frappe.db.commit()
            before = r3.name in live()
            frappe.get_doc(PI, dn.name).cancel()
            frappe.db.commit()
            return (not before) and r3.name in live(), f"listed before cancel={before}"
        check("review_b2_cancelled_debit_note_invoice_reopens_the_return", pi_note_cancel)
        # an old return is never "resolved, return cancelled"
        def old_return():
            ro = give_back(receipt(c["C"], wa, 1, 60, 40), 20)
            frappe.db.commit()
            SW.check_credit_notes()
            frappe.db.commit()
            frappe.db.set_value(PR, ro.name, "posting_date", add_days(TODAY, -800), update_modified=False)   # older than the 730-day window
            frappe.db.commit()
            SW.check_credit_notes()
            frappe.db.commit()
            row = frappe.db.get_value(DT, {"kind": "Awaiting Credit Note", "return_receipt": ro.name}, ["status", "resolution_reason"], as_dict=True)
            return row.status != "Resolved" and row.resolution_reason != "return cancelled", str(row)
        check("review_old_return_not_resolved_as_cancelled", old_return)
        def cancelled_return():
            rx = give_back(receipt(c["C"], wa, 1, 60, 40), 20)
            frappe.db.commit()
            SW.check_credit_notes()
            frappe.db.commit()
            frappe.get_doc(PR, rx.name).cancel()
            frappe.db.commit()
            SW.check_credit_notes()
            frappe.db.commit()
            st = frappe.db.get_value(DT, {"kind": "Awaiting Credit Note", "return_receipt": rx.name}, "status")
            return st in ("Resolved", "Cancelled") and rx.name not in live(), str(st)
        check("review_cancelled_return_closed_positive_control", cancelled_return)
        # a partial debit note, then a second one
        rp = give_back(receipt(c["C"], wa, 3, 60, 40), 20)
        frappe.db.commit()
        def debit_from(qty):
            from erpnext.stock.doctype.purchase_receipt.purchase_receipt import make_purchase_invoice
            d = make_purchase_invoice(rp.name)
            d.is_return = 1
            d.bill_no = f"F13-DNP-{secrets.token_hex(3)}"
            d.items = d.items[:1]
            d.items[0].qty = -qty
            d.insert(ignore_permissions=True)
            d.submit()
            frappe.db.commit()
            SW.check_credit_notes()
            frappe.db.commit()
            return d
        def partial():
            debit_from(1)
            row = live().get(rp.name)
            return bool(row) and abs(row["remaining"] - 120) < 0.01 and abs(row["matched"] - 60) < 0.01, str(row)
        check("review_partial_debit_note_leaves_the_rest_awaiting", partial)
        def second():
            debit_from(2)
            st = frappe.db.get_value(DT, {"kind": "Awaiting Credit Note", "return_receipt": rp.name}, "status")
            return rp.name not in live() and st in (None, "Resolved"), str(st)
        check("review_two_debit_notes_clear_one_return", second)
        # REST get_list of a figure as a branch manager with the view rule
        rule(U["mgr_a"], "SUP-ALERT-VIEW", "Grant")
        frappe.db.commit()
        def rest_value(fields):
            try:
                rows = as_user(U["mgr_a"], lambda: frappe.client.get_list(DT, fields=fields, limit_page_length=0))
            except frappe.PermissionError as e:
                return True, "refused " + _err(e)
            except Exception as e:  # noqa: BLE001
                return True, "refused " + _err(e)
            leaked = [r for r in rows if any(flt(v) for k, v in r.items() if k != "name")]
            return bool(rows) and not leaked, f"{len(rows)} rows leaked={leaked[:2]}"
        check("review_rest_get_list_value_hidden_from_branch_manager", lambda: rest_value(["name", "value", "remaining"]))
        check("review_rest_get_list_sum_of_value_hidden_from_branch_manager", lambda: rest_value(["sum(value) as total"]))
        check("review_rest_get_list_own_return_positive_control", lambda: as_user(U["mgr_a"], lambda: (
            c["RA"] in {r["name"] for r in frappe.client.get_list(DT, fields=["name"], limit_page_length=0)}, "")))
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _out("review_completed", False, _err(e))
    finally:
        frappe.flags.in_test = False
        set_setting("supplier_price_require_approval", 0)
        for n in rules:
            try:
                as_user(OWNER, lambda n=n: frappe.delete_doc("PARIS Permission Rule", n))
            except Exception as e:  # noqa: BLE001
                _info(f"rule {n} not removed: {_err(e)}")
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
# ---- paris-lab merge (D-072 reason) -------------------------------------------------------------------------------------------------
# F1 (D-079, default on) makes a season mandatory on every purchase line, taken from the item. This suite's TEST items were made on a branch
# without F1 and carry none. As a real item does, each TEST item gets a season the moment it is bought (only items that have none, only in
# this test process); nothing this suite checks is about seasons, and F1's own suites test the rule itself.
import frappe as _paris_frappe  # noqa: E402
from frappe.model.document import Document as _ParisDoc  # noqa: E402

def _paris_test_season():
    n = "Summer 2097"
    if not _paris_frappe.db.exists("DocType", "PARIS Season"):
        return None
    if not _paris_frappe.db.exists("PARIS Season", n):
        _paris_frappe.get_doc({"doctype": "PARIS Season", "season_type": "Summer", "year": 2097, "season_name": n, "enabled": 1,
                               "start_date": str(_paris_frappe.utils.add_days(_paris_frappe.utils.today(), -400)),
                               "end_date": str(_paris_frappe.utils.add_days(_paris_frappe.utils.today(), 400))}).insert(ignore_permissions=True)
    return n

_paris_orig_insert = _ParisDoc.insert

def _paris_insert(self, *a, **k):
    if self.doctype in ("Purchase Receipt", "Purchase Invoice"):
        s = _paris_test_season()
        for r in self.get("items") or []:
            if s and r.get("item_code") and not _paris_frappe.db.get_value("Item", r.item_code, "paris_season"):
                _paris_frappe.db.set_value("Item", r.item_code, "paris_season", s, update_modified=False)
    return _paris_orig_insert(self, *a, **k)

_ParisDoc.insert = _paris_insert
try:
    exec(compile(SRC, "paris_f13_runtime", "exec"), {"__name__": "__paris_f13__"})
finally:
    _ParisDoc.insert = _paris_orig_insert

print("INFO paris_f13 end of script", flush=True)
