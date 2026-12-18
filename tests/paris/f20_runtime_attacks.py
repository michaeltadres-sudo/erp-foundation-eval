"""F20 morning owner summary on a real site: piped into `bench --site frontend console` by paris-features.yml (fake data only, TEST users with
random passwords, TEST items; only CHECK / INFO lines are printed; an unexpected error prints a FAIL line, never a traceback).
A real day in branch A through the cashier API (two sales, a return, a shift closed 7 short), then: the figures the summary reads (sales per
branch, drawer differences) as deltas; features not installed on this branch skipped cleanly; the queue (owner's time, once a day, at most ten
lines, no customer data, the owner's own number); the queued row is the owner's alone (lists, by name, edit, re-address, unmark, forge, delete,
share, history, every route; Administrator and a non-owner System Manager once an owner is designated, D-036); the settings are the owner's
(reason, logged, at most five numbers, valid time); the preview and the desk page.
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import datetime
import json
import re
import secrets
import uuid

import frappe
import frappe.client
from frappe.utils import add_days, flt, getdate

SYS = "paris_f20"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)
PAGE = "paris-morning-summary"
WA = "PARIS WhatsApp Message"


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


def make_user(key, roles, mobile=None):
    email = f"f20.{key}.{TAG}@example.com"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"F20 {key}", "send_welcome_email": 0,
                        "new_password": "T-" + secrets.token_hex(10) + "-Aa9!", "mobile_no": mobile})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST F20 {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 0,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST F20 morning summary profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def make_item(key, rate, warehouse, qty, cost):
    base = frappe.get_all("Item", filters={"is_stock_item": 1, "has_variants": 0, "disabled": 0}, fields=["item_group", "stock_uom"], limit=1)[0]
    code = f"TEST-F20-{key}-{TAG}"
    frappe.get_doc({"doctype": "Item", "item_code": code, "item_name": f"TEST F20 {key} {TAG}", "item_group": base.item_group,
                    "stock_uom": base.stock_uom, "is_stock_item": 1, "include_item_in_manufacturing": 0}).insert(ignore_permissions=True)
    frappe.get_doc({"doctype": "Item Price", "price_list": "TEST RETAIL", "item_code": code, "price_list_rate": rate}).insert(ignore_permissions=True)
    cc = frappe.get_cached_value("Company", COMPANY, "cost_center")
    se = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Receipt", "company": COMPANY,
                         "items": [{"item_code": code, "qty": qty, "t_warehouse": warehouse, "basic_rate": cost, "cost_center": cc}]})
    se.insert(ignore_permissions=True)
    se.submit()
    return code


def branch_total(f, wh):
    for b in f["branches"]:
        if b["branch"] == wh:
            return flt(b["total"])
    return None


def listed(user, name):
    """True when the row comes back in the user's list; a user without any read permission on the doctype lists nothing."""
    try:
        return name in as_user(user, lambda: frappe.get_list(WA, filters={"name": name}, pluck="name"))
    except frappe.PermissionError:
        return False


def save_settings(user, values, reason):
    def go():
        d = frappe.get_doc("PARIS Settings")
        d.update(values)
        d.limit_change_reason = reason
        d.save()
    return as_user(user, go)


def normal_row(phone):
    # paris-lab merge (D-072 reason): F7's D-036 rule (Fable review) lets a non-owner Administrator / System Manager read only the CUSTOMERS'
    # invoice messages (a message tied to no invoice is addressed to the owner). The normal row of the positive control is therefore an invoice
    # message, as a real normal row is; the owner-only checks are unchanged.
    si = (frappe.get_all("Sales Invoice", filters={"docstatus": 1}, pluck="name", limit=1) or [f"TEST-SI-{TAG}"])[0]
    m = frappe.get_doc({"doctype": WA, "status": "Pending", "phone": phone, "customer_name": "TEST F20 normal", "message": f"TEST F20 normal {TAG}",
                        "sales_invoice": si})
    m.flags.ignore_permissions = m.flags.ignore_mandatory = m.flags.ignore_links = True
    m.insert()
    frappe.db.commit()
    return m.name


def run():
    from paris_erp import clock
    from paris_erp import morning_summary as MS
    from paris_erp import morning_summary_logic as L
    from paris_erp import owner as OW
    from paris_erp import pos_guard
    from paris_erp.api import pos as POS
    TODAY = clock.today()
    frappe.set_user("Administrator")
    # ---------------------------------------------------------------- setup
    whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0, "name": ["like", "TEST-WH-BR%"]}, pluck="name", order_by="name asc")
    if len(whs) < 2:
        whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0}, pluck="name", order_by="name asc")
    wa, wb = whs[-2], whs[-1]
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    cname = f"TEST F20 Mona Secret {TAG}"
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": cname, "customer_type": "Individual", "customer_group": base.customer_group,
                           "territory": base.territory, "mobile_no": "01012345678"}).insert(ignore_permissions=True).name
    U = {"acc": make_user("acc", ["Accounts Manager"]), "mgr_a": make_user("mgra", ["PARIS Branch Manager"]), "cashier": make_user("cash", ["PARIS Cashier"]),
         "plain": make_user("plain", []), "salesm": make_user("salesm", ["Sales Manager"]), "sysmgr": make_user("sys", ["System Manager"]),
         "owner_t": make_user("ownr", ["System Manager"], mobile="+201000000777")}
    PA = make_profile("A", wa, [U["cashier"], U["mgr_a"]], cust)
    make_profile("B", wb, [], cust)
    I1 = make_item("A", 100, wa, 5, 40)
    had_type = frappe.db.get_single_value("POS Settings", "invoice_type")
    if had_type and had_type != "Sales Invoice":
        frappe.db.set_single_value("POS Settings", "invoice_type", "Sales Invoice")
    frappe.db.commit()
    OWNER = OW.owner_account() or "Administrator"
    _info(f"branches A={wa} B={wb} owner={'designated' if OW.owner_account() else 'Administrator'} today={TODAY}")

    check("page_installed", lambda: (bool(frappe.db.exists("Page", PAGE)), PAGE))
    check("owner_only_field_installed", lambda: frappe.get_meta(WA).has_field("owner_only"))
    check("settings_default_five_numbers", lambda: (len(MS.settings()["picks"]) <= L.MAX_PICKS and MS.settings()["picks"] != [], str(MS.settings())))
    check("scheduled_every_15_minutes", lambda: "paris_erp.morning_summary.scheduled" in (frappe.get_hooks("scheduler_events").get("cron", {}).get("*/15 * * * *") or []))

    # ---------------------------------------------------------------- the figures, as deltas (T3's reading: yesterday = TODAY seen from tomorrow)
    s0, c0 = MS.f_sales(TODAY), MS.f_cash(TODAY)
    inv = []
    closing = None
    try:
        op = frappe.get_doc({"doctype": "POS Opening Entry", "period_start_date": frappe.utils.now(), "posting_date": TODAY, "company": COMPANY,
                             "pos_profile": PA, "user": U["cashier"], "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 500}]})
        op.insert(ignore_permissions=True)
        op.submit()
        frappe.db.commit()

        def sell(qty, pay):
            payload = {"client_uuid": str(uuid.uuid4()), "pos_profile": PA, "items": [{"item_code": I1, "qty": qty, "discount_percentage": 0}],
                       "payments": [{"mode_of_payment": "Cash", "amount": pay}]}
            return as_user(U["cashier"], lambda: POS.submit_invoice(json.dumps(payload)))["invoice"]

        inv += [sell(2, 200), sell(1, 100)]
        frappe.db.commit()
        row1 = frappe.get_all("Sales Invoice Item", filters={"parent": inv[0], "item_code": I1}, pluck="name")[0]
        rp = {"client_uuid": str(uuid.uuid4()), "pos_profile": PA, "original_invoice": inv[0], "lines": [{"row": row1, "qty": 1}]}
        rr = as_user(U["cashier"], lambda: POS.submit_return(json.dumps(rp)))
        inv.append(rr.get("invoice") or rr.get("return_invoice") or rr.get("name"))
        frappe.db.commit()
        tot = sum(flt(frappe.db.get_value("Sales Invoice", n, "rounded_total")) or flt(frappe.db.get_value("Sales Invoice", n, "grand_total")) for n in inv if n)
        r = as_user(U["cashier"], lambda: POS.close_shift(PA, counted=json.dumps({"Cash": flt(500 + tot - 7, 2)})))
        closing = r["closing"]
        frappe.db.commit()
        _info(f"invoices {inv} closing {closing} net {tot}")
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _out("setup_day_in_branch_a", False, _err(e))
        tot = 0
    s1, c1 = MS.f_sales(TODAY), MS.f_cash(TODAY)
    check("sales_of_branch_a_delta", lambda: (abs(branch_total(s1, wa) - branch_total(s0, wa) - tot) < 0.02 and tot > 0,
                                             f"{branch_total(s0, wa)} -> {branch_total(s1, wa)} want +{tot}"))
    check("sales_of_branch_b_unchanged", lambda: (abs(branch_total(s1, wb) - branch_total(s0, wb)) < 0.01, ""))
    check("sales_chain_total_is_sum_of_branches", lambda: (abs(s1["total"] - sum(b["total"] for b in s1["branches"])) < 0.02, ""))
    def last_week():
        f = MS.f_sales(add_days(TODAY, 7))
        lw = [b["last_week"] for b in f["branches"] if b["branch"] == wa]
        return bool(lw) and abs(lw[0] - branch_total(s1, wa)) < 0.02, str(lw)
    check("sales_last_week_is_seven_days_back", last_week)
    check("drawer_shortage_delta_seven", lambda: (c1["diff_count"] - c0["diff_count"] == 1 and abs(c1["short"] - c0["short"] - 7) < 0.02, f"{c0} -> {c1}"))

    # ---------------------------------------------------------------- features not on this branch: skipped cleanly (no error, nothing in the text)
    for mid, dt in (("anomalies", "PARIS Anomaly"), ("cheques", "PARIS Cheque"), ("stocktake", "PARIS Stocktake"), ("expenses", "PARIS Branch Expense")):
        if not frappe.db.exists("DocType", dt):
            check(f"absent_{mid}_is_none", lambda mid=mid: MS.facts([mid], TODAY)[mid] is None)
        else:
            check(f"present_{mid}_reads", lambda mid=mid: (MS.facts([mid], TODAY)[mid] is not None, dt))
    for mid, mod in (("overdue", "paris_erp.overdue"), ("dead_stock", "paris_erp.dead_stock")):
        if not MS._has_module(mod):
            check(f"absent_{mid}_is_none", lambda mid=mid: MS.facts([mid], TODAY)[mid] is None)
    cfg_all = {"on": True, "hour": 0, "minute": 0, "picks": ["sales", "cash_diff", "overdue", "cheques", "expenses"]}
    b = MS.build(add_days(TODAY, 1), cfg_all)
    check("message_from_tomorrow_shows_todays_sales", lambda: ("المبيعات أمس" in b["text"] and "sales" in b["used"], b["text"][:200]))
    check("message_at_most_ten_lines", lambda: (len(b["text"].split("\n")) <= L.MAX_LINES, str(len(b["text"].split("\n")))))
    check("message_has_no_customer_name_or_phone", lambda: (cname.lower() not in b["text"].lower() and "Mona" not in b["text"] and not re.search(r"[0-9]{7,}", b["text"]), ""))
    check("absent_features_named_skipped_not_shown", lambda: (all((m in b["skipped"]) == (MS.facts([m], TODAY)[m] is None) for m in ("overdue", "cheques", "expenses")), str(b["skipped"])))

    # ---------------------------------------------------------------- the queue: owner's time, once a day, owner's own number
    day = add_days(TODAY, 100 + secrets.randbelow(200))
    at = lambda h, m: datetime.datetime.combine(getdate(day), datetime.time(h, m))
    cfg = MS.settings()
    if cfg["on"]:
        early = at(cfg["hour"], cfg["minute"]) - datetime.timedelta(minutes=1)
        check("not_queued_before_the_owners_time", lambda: (early.date() != getdate(day)) or MS.run(now=early) is None)
    name = MS.run(now=at(23, 50), force_time=True)
    frappe.db.commit()
    check("queued_once", lambda: (bool(name) and frappe.db.get_value(WA, name, "status") == "Pending", str(name)))
    check("second_run_same_day_queues_nothing", lambda: MS.run(now=at(23, 55), force_time=True) is None)
    check("one_row_for_the_day", lambda: (MS.queued_on(day) == name, str(MS.queued_on(day))))
    row = frappe.db.get_value(WA, name, ["owner_only", "phone", "customer_name", "sales_invoice", "message"], as_dict=True) if name else frappe._dict()
    own_phone = (frappe.db.get_value("User", OWNER, "mobile_no") or "").strip() or "(no phone on file)"
    check("row_is_owner_only", lambda: row.get("owner_only") == 1)
    check("recipient_is_the_owners_own_number", lambda: (row.get("phone") == own_phone and row.get("customer_name") == OWNER and not row.get("sales_invoice"), str(row.get("customer_name"))))
    check("queued_text_no_customer_data", lambda: (cname.lower() not in (row.get("message") or "").lower() and "01012345678" not in (row.get("message") or "")
                                                   and len((row.get("message") or "").split("\n")) <= L.MAX_LINES, ""))
    check("audit_row_holds_no_figure", lambda: (frappe.db.exists("PARIS Audit Log", {"event": MS.EVENT, "reason": str(day)})
                                                and "ملخص" not in (frappe.db.get_value("PARIS Audit Log", {"event": MS.EVENT, "reason": str(day)}, "details") or ""), ""))
    check("no_version_row_of_the_summary", lambda: not frappe.get_all("Version", filters={"ref_doctype": WA, "docname": name}))
    normal = normal_row(f"TEST-{TAG}")

    # ---------------------------------------------------------------- the row is the owner's alone (owner = Administrator while none is designated)
    check("owner_lists_the_row_positive", lambda: listed(OWNER, name))
    for k in ("sysmgr", "acc", "salesm", "mgr_a", "cashier", "plain"):
        check(f"{k}_does_not_list_the_row", lambda k=k: not listed(U[k], name))
    check("sysmgr_lists_a_normal_row_positive", lambda: listed(U["sysmgr"], normal))
    check("acc_lists_a_normal_row_positive", lambda: listed(U["acc"], normal))
    check("acc_by_name_refused", lambda: refused(lambda: as_user(U["acc"], lambda: frappe.get_doc(WA, name).check_permission("read"))))
    check("salesm_by_name_refused", lambda: refused(lambda: as_user(U["salesm"], lambda: frappe.get_doc(WA, name).check_permission("read"))))
    check("acc_frappe_client_get_refused", lambda: refused(lambda: as_user(U["acc"], lambda: frappe.client.get(WA, name))))
    check("acc_get_value_by_filters_empty", lambda: (not as_user(U["acc"], lambda: frappe.client.get_value(WA, "message", {"name": name})), ""))
    check("acc_normal_row_by_name_positive", lambda: as_user(U["acc"], lambda: frappe.get_doc(WA, normal).check_permission("read") or True))

    def edit(user, **values):
        def go():
            d = frappe.get_doc(WA, name)
            d.update(values)
            d.flags.ignore_mandatory = True
            d.save()
        return as_user(user, go)
    check("acc_readdress_refused", lambda: refused(lambda: edit(U["acc"], phone="+201099999999")))
    check("owner_readdress_refused_too", lambda: refused(lambda: edit("Administrator", phone="+201099999999"), "OWNER_ONLY"))
    check("rewrite_message_refused", lambda: refused(lambda: edit("Administrator", message="x"), "OWNER_ONLY"))
    check("unmark_refused", lambda: refused(lambda: edit("Administrator", owner_only=0), "OWNER_ONLY"))
    check("mark_as_sent_by_hand_refused", lambda: refused(lambda: edit("Administrator", status="Sent"), "OWNER_ONLY"))

    def forge(user):
        def go():
            m = frappe.get_doc({"doctype": WA, "status": "Pending", "phone": "+201011111111", "customer_name": "x", "message": "fake summary", "owner_only": 1})
            m.flags.ignore_mandatory = True
            m.insert()
        return as_user(user, go)
    check("sysmgr_forge_refused", lambda: refused(lambda: forge(U["sysmgr"])))
    check("console_forge_refused", lambda: refused(lambda: forge("Administrator"), "OWNER_ONLY"))
    def mark_normal():
        d = frappe.get_doc(WA, normal)
        d.owner_only = 1
        d.flags.ignore_mandatory = True
        d.save()
    check("mark_normal_row_owner_only_refused", lambda: refused(lambda: as_user("Administrator", mark_normal), "OWNER_ONLY"))
    def edit_normal():
        d = frappe.get_doc(WA, normal)
        d.error = "TEST F20 edited"
        d.flags.ignore_mandatory = True
        d.save()
        return frappe.db.get_value(WA, normal, "error") == "TEST F20 edited"
    check("normal_row_edit_positive", lambda: as_user("Administrator", edit_normal))
    check("delete_refused", lambda: refused(lambda: as_user("Administrator", lambda: frappe.delete_doc(WA, name)), "OWNER_ONLY"))
    check("sysmgr_delete_refused", lambda: refused(lambda: as_user(U["sysmgr"], lambda: frappe.delete_doc(WA, name))))
    check("row_still_there_after_attacks", lambda: (frappe.db.get_value(WA, name, ["phone", "owner_only", "status"]) == (own_phone, 1, "Pending"),
                                                    str(frappe.db.get_value(WA, name, ["phone", "owner_only", "status"]))))
    from frappe.share import add as share_add
    check("share_refused", lambda: refused(lambda: share_add(WA, name, U["acc"], read=1, flags={"ignore_share_permission": 1}), "OWNER_ONLY"))
    check("share_normal_row_positive", lambda: (bool(share_add(WA, normal, U["acc"], read=1, flags={"ignore_share_permission": 1})), ""))
    frappe.db.rollback()

    def sender():
        frappe.flags.paris_whatsapp_sender = True
        try:
            d = frappe.get_doc(WA, name)
            d.status = "Sent"
            d.flags.ignore_mandatory = True
            d.save(ignore_permissions=True)
        finally:
            frappe.flags.paris_whatsapp_sender = False
    def sender_readdress():
        frappe.flags.paris_whatsapp_sender = True
        try:
            d = frappe.get_doc(WA, name)
            d.phone = "+201088888888"
            d.flags.ignore_mandatory = True
            d.save(ignore_permissions=True)
        finally:
            frappe.flags.paris_whatsapp_sender = False
    check("sender_cannot_readdress", lambda: refused(sender_readdress, "OWNER_ONLY"))
    check("sender_marks_sent_positive", lambda: (sender() is None and frappe.db.get_value(WA, name, "status") == "Sent", ""))
    check("no_version_row_after_status_change", lambda: not frappe.get_all("Version", filters={"ref_doctype": WA, "docname": name}))
    frappe.db.rollback()

    # ---------------------------------------------------------------- every route (request shapes, as before_request sees them)
    def route(user, path, fd):
        return as_user(user, lambda: MS.refuse_request(user, path, frappe._dict(fd)))
    shapes = [("/api/resource/" + WA + "/" + name, {}), ("/api/method/frappe.client.get", {"cmd": "frappe.client.get", "doctype": WA, "name": name}),
              ("/api/method/frappe.client.get_value", {"doctype": WA, "filters": name, "fieldname": "message"}),
              ("/api/method/frappe.desk.form.load.getdoc", {"doctype": WA, "name": name}), ("/printview", {"doctype": WA, "name": name}),
              ("/api/v2/document/" + WA + "/" + name, {}), ("/api/method/frappe.share.add", {"doctype": WA, "name": name, "user": U["acc"]}),
              ("/api/method/frappe.client.get", {"doctype": WA, "filters": json.dumps({"name": name})})]
    for i, (p, fd) in enumerate(shapes):
        check(f"route_{i}_refused_to_sysmgr", lambda p=p, fd=fd: refused(lambda: route(U["sysmgr"], p, fd), "OWNER_ONLY"))
    check("route_normal_row_positive", lambda: route(U["sysmgr"], "/api/resource/" + WA + "/" + normal, {}) is None)
    check("route_owner_positive", lambda: route(OWNER, "/api/resource/" + WA + "/" + name, {}) is None)

    # ---------------------------------------------------------------- the preview and the page
    check("preview_owner_positive", lambda: (as_user(OWNER, MS.preview)["text"].startswith("PARIS"), ""))
    for k in ("acc", "mgr_a", "cashier", "plain"):
        check(f"preview_refused_to_{k}", lambda k=k: refused(lambda: as_user(U[k], MS.preview), "OWNER_ONLY"))
    check("preview_refused_to_guest", lambda: refused(lambda: as_user("Guest", MS.preview)))
    from frappe.desk import desk_page
    check("page_refused_to_cashier", lambda: as_user(U["cashier"], lambda: refused(lambda: desk_page.get(PAGE))))

    # ---------------------------------------------------------------- the settings: the owner's (reason, logged, five numbers, valid time)
    if not OW.owner_account():
        cur = MS.settings()
        h2 = (cur["hour"] + 1) % 24
        check("sysmgr_change_refused", lambda: refused(lambda: save_settings(U["sysmgr"], {L.HOUR_FIELD: h2}, f"TEST F20 sysmgr tries the time {TAG}"), "OWNER_ONLY"))
        check("acc_change_dropped", lambda: (raises(lambda: save_settings(U["acc"], {L.HOUR_FIELD: h2}, f"TEST F20 accountant tries {TAG}"))[0]
                                             or MS.settings()["hour"] == cur["hour"], str(MS.settings()["hour"])))
        check("owner_change_needs_a_reason", lambda: raises(lambda: save_settings("Administrator", {L.HOUR_FIELD: h2}, ""), "REASON"))
        six = {m[1]: 1 for m in L.METRICS[:6]}
        # paris-lab merge (D-072 reason): a merged reason-quality rule refuses a 4-word filler reason first (REASON_QUALITY); a real reason reaches
        # the payload check this test is about (BAD_PAYLOAD), unchanged
        check("six_numbers_refused", lambda: raises(lambda: save_settings("Administrator", six, f"TEST F20 owner tries to choose six numbers for the morning summary, more than the five allowed {TAG}"), "BAD_PAYLOAD"))
        check("hour_25_refused", lambda: raises(lambda: save_settings("Administrator", {L.HOUR_FIELD: 25}, f"TEST F20 owner tries an impossible hour of twenty five for the summary {TAG}"), "BAD_PAYLOAD"))
        picks = {m[1]: 0 for m in L.METRICS}
        picks.update({"morning_summary_sales": 1, "morning_summary_dead_stock": 1})
        def owner_saves():
            save_settings("Administrator", dict(picks, **{L.HOUR_FIELD: h2}), f"TEST F20 owner picks two numbers {TAG}")
            frappe.db.commit()
            return MS.settings()["picks"] == ["sales", "dead_stock"] and MS.settings()["hour"] == h2
        check("owner_change_positive", owner_saves)
        check("owner_change_logged_before_after", lambda: any("morning_summary_hour" in (r.details or "") for r in frappe.get_all(
            "PARIS Audit Log", filters={"event": "limit_change", "reason": ["like", f"%{TAG}%"]}, fields=["details"])))
        restore = {m[1]: (1 if m[0] in cur["picks"] else 0) for m in L.METRICS}
        restore.update({L.HOUR_FIELD: cur["hour"], L.MINUTE_FIELD: cur["minute"], L.ON_FIELD: 1 if cur["on"] else 0})
        check("owner_restores_settings", lambda: save_settings("Administrator", restore, f"TEST F20 restore the settings {TAG}") is None and MS.settings() == cur)
        frappe.db.commit()

    # ---------------------------------------------------------------- D-036: once an owner is designated
    had_owner = OW.owner_account()
    try:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
            frappe.db.commit()
        own = OW.owner_account()
        check("d036_owner_designated_for_this_block", lambda: bool(own))
        check("d036_owner_lists_the_row_positive", lambda: listed(own, name))
        check("d036_administrator_does_not_list_the_row", lambda: not listed("Administrator", name))
        check("d036_sysmgr_does_not_list_the_row", lambda: not listed(U["sysmgr"], name))
        check("d036_administrator_route_refused", lambda: refused(lambda: route("Administrator", "/api/resource/" + WA + "/" + name, {}), "OWNER_ONLY"))
        check("d036_administrator_getdoc_route_refused", lambda: refused(lambda: route("Administrator", "/api/method/frappe.desk.form.load.getdoc",
                                                                                     {"doctype": WA, "name": name}), "OWNER_ONLY"))
        check("d036_administrator_normal_row_positive", lambda: listed("Administrator", normal))
        check("d036_preview_administrator_refused", lambda: refused(lambda: as_user("Administrator", MS.preview), "COMPANY_FIGURES"))
        check("d036_preview_sysmgr_refused", lambda: refused(lambda: as_user(U["sysmgr"], MS.preview), "COMPANY_FIGURES"))
        check("d036_preview_owner_positive", lambda: as_user(own, MS.preview)["text"].startswith("PARIS"))
        day2 = add_days(day, 1)
        n2 = MS.run(now=datetime.datetime.combine(getdate(day2), datetime.time(23, 50)), force_time=True)
        frappe.db.commit()
        want = (frappe.db.get_value("User", own, "mobile_no") or "").strip() or "(no phone on file)"
        check("d036_recipient_is_the_designated_owners_number", lambda: (frappe.db.get_value(WA, n2, ["phone", "customer_name"]) == (want, own),
                                                                         str(frappe.db.get_value(WA, n2, "customer_name"))))
        check("d036_administrator_settings_change_refused", lambda: refused(lambda: save_settings("Administrator", {L.MINUTE_FIELD: (MS.settings()["minute"] + 1) % 60},
                                                                                                 f"TEST F20 admin after designation {TAG}")))
    finally:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", None, update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()
    if had_type and had_type != "Sales Invoice":
        frappe.db.set_single_value("POS Settings", "invoice_type", had_type)
        frappe.db.commit()
    _ = pos_guard


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_f20_runtime", "exec"), {"__name__": "__paris_f20__"})

print("INFO paris_f20 end of script", flush=True)
