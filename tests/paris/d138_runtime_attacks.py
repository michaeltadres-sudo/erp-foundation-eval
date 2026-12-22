"""D-138 (Michael, 22 Dec 2026) on a real site: piped into `bench --site frontend console` (fake data only: TEST users with random
passwords, TEST warehouses, POS profiles, items, customers and ledger accounts; only CHECK / INFO lines are printed). Written BEFORE the code:
- (1) each cashier's expense allowance, set by the owner alone (PARIS Settings > PARIS Expense Allowance, permission level 1, a fresh
  reason, logged); a cashier's expense is posted at once only within the category rule AND his allowance; with no allowance it waits for
  the owner; a branch manager without an allowance is unchanged; an allowance can be a percent of his own sales of the month;
- (2) a customer who left his number counts as agreeing to offers (owner setting campaign_consent_by_number, on by default; off = D-134);
- (3) a WhatsApp stop message or leaving the group, reported by the gateway account (PARIS WhatsApp Gateway, POST, never Guest), marks every
  customer with that mobile as opted out; anything else changes nothing; nobody else may report one.
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import json
import secrets
import struct
import uuid
import zlib

import frappe
from frappe.utils import add_days, flt, nowdate

SYS = "paris_d138"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)
TODAY = nowdate()
FIELDS = ("campaign_consent_by_number", "limit_change_reason")


def _out(name, ok, detail=""):
    print(f"CHECK {SYS} {name}={'PASS' if ok else 'FAIL'} {detail}".rstrip(), flush=True)


def _info(msg):
    print(f"INFO {SYS} {msg}", flush=True)


def _err(e):
    msg = str(e)
    if not msg.strip():            # a bare PermissionError: say where it came from
        import traceback
        msg = " < ".join(f"{f.name}:{f.lineno}" for f in reversed(traceback.extract_tb(e.__traceback__)[-6:]))
    return f"{type(e).__name__}: {msg[:300]}".replace("\n", " ")


def check(name, fn):
    try:
        r = fn()
        ok, detail = (r if isinstance(r, tuple) else (r, ""))
        _out(name, bool(ok), detail)
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _out(name, False, _err(e))


def raises(fn, code=None):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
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
    email = f"d138.{key}.{TAG}@example.com"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"PG {key}", "send_welcome_email": 0,
                        "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_account(name, parent, account_type=None):
    d = {"doctype": "Account", "account_name": f"TEST D138 {name} {TAG}", "parent_account": parent, "company": COMPANY, "is_group": 0}
    if account_type:
        d["account_type"] = account_type
    return frappe.get_doc(d).insert(ignore_permissions=True).name


def make_item(key, group, price):
    code = f"TEST-PG-{key}-{TAG}"
    frappe.get_doc({"doctype": "Item", "item_code": code, "item_name": code, "item_group": group, "stock_uom": "Nos", "is_stock_item": 1,
                    "valuation_rate": 50}).insert(ignore_permissions=True)
    frappe.get_doc({"doctype": "Item Price", "item_code": code, "price_list": "TEST RETAIL", "price_list_rate": price}).insert(ignore_permissions=True)
    return code


def receive(wh, lines):
    se = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Receipt", "purpose": "Material Receipt", "company": COMPANY,
                         "to_warehouse": wh, "items": [{"item_code": i, "qty": q, "t_warehouse": wh, "basic_rate": 50} for i, q in lines]})
    se.insert(ignore_permissions=True)
    se.submit()


def make_profile(key, warehouse, users, customer, cash, petty=None):
    comp = frappe.get_doc("Company", COMPANY)
    d = {"doctype": "POS Profile", "__newname": f"TEST D138 {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
         "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
         "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
         "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
         "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
         "paris_max_discount_percent": 25, "paris_max_discount_percent_manager": 30, "paris_cash_move_cap": 503,
         "paris_limit_change_reason": f"TEST D138 pilot gate profile {key} made for the runtime run {TAG}"}
    if petty and frappe.get_meta("POS Profile").has_field("paris_petty_cash_account"):
        d["paris_petty_cash_account"] = petty
    return frappe.get_doc(d).insert(ignore_permissions=True).name


def open_shift(user, profile):
    op = frappe.get_doc({"doctype": "POS Opening Entry", "period_start_date": frappe.utils.now(), "posting_date": TODAY, "company": COMPANY,
                         "pos_profile": profile, "user": user, "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 500}]})
    op.insert(ignore_permissions=True)
    op.submit()
    frappe.db.commit()
    return op.name


def owner_rule(user, action, decision="Grant"):
    from paris_erp import owner as OW
    def mk():
        return frappe.get_doc({"doctype": "PARIS Permission Rule", "user": user, "action": action, "decision": decision,
                               "reason": f"TEST D138 rule for run {TAG} ({action} {decision})"}).insert(ignore_permissions=True).name
    return as_user(OW.owner_account() or "Administrator", mk)


def png():
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00"))
            + chunk(b"tEXt", b"t\x00" + secrets.token_hex(12).encode()) + chunk(b"IEND", b""))


def upload(user):
    def go():
        return frappe.get_doc({"doctype": "File", "file_name": f"pg-{TAG}-{secrets.token_hex(4)}.png", "is_private": 1,
                               "content": png()}).insert(ignore_permissions=True).file_url
    return as_user(user, go)


class Ctx:
    pass


def run():
    frappe.set_user("Administrator")
    _info(f"run {TAG}")
    raw_had = {f: frappe.db.sql("select value from `tabSingles` where doctype='PARIS Settings' and field=%s", (f,)) for f in FIELDS}
    rules = []
    try:
        C = setup(rules)
        for part in (allowance, consent, inbound):
            try:
                part(C)
            except Exception as e:  # noqa: BLE001
                frappe.db.rollback()
                _out(f"{part.__name__}_section_completed", False, _err(e))
    finally:
        frappe.db.rollback()
        # like exch1: this run's TEST items never become "the first priced item" another suite picks by item code
        frappe.db.sql("update `tabItem` set `disabled` = 1 where `item_code` like %s", (f"TEST-PG-%-{TAG}",))
        if frappe.db.table_exists("PARIS Expense Allowance"):
            frappe.db.sql("delete from `tabPARIS Expense Allowance` where `user` like %s", (f"%.{TAG}@example.com",))
        frappe.db.commit()
        from paris_erp import owner as OW
        for n in rules:
            try:
                as_user(OW.owner_account() or "Administrator", lambda n=n: frappe.delete_doc("PARIS Permission Rule", n))
            except Exception as e:  # noqa: BLE001
                _info(f"rule {n} not removed: {_err(e)}")
        for f in FIELDS:
            if raw_had[f]:
                frappe.db.set_single_value("PARIS Settings", f, raw_had[f][0][0], update_modified=False)
            else:
                frappe.db.sql("delete from `tabSingles` where doctype='PARIS Settings' and field=%s", (f,))
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()
        _info("settings restored")


def setup(rules):
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    from paris_erp import owner as OW

    C = Ctx()
    C.rules = rules
    C.owner = OW.owner_account() or "Administrator"
    C.wa = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"PG A {TAG}", "company": COMPANY}).insert(ignore_permissions=True).name
    C.wb = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"PG B {TAG}", "company": COMPANY}).insert(ignore_permissions=True).name
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    C.base = base
    C.walkin = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST D138 WALKIN {TAG}", "customer_type": "Individual",
                               "customer_group": base.customer_group, "territory": base.territory}).insert(ignore_permissions=True).name
    C.group = frappe.get_all("Item Group", filters={"is_group": 0}, pluck="name", limit=1)[0]
    C.cash = get_bank_cash_account("Cash", COMPANY).get("account")
    cash_parent = frappe.db.get_value("Account", C.cash, "parent_account")
    C.petty_a = make_account("Petty A", cash_parent, "Cash")
    C.petty_b = make_account("Petty B", cash_parent, "Cash")
    C.cash_b = make_account("Till B", cash_parent, "Cash")
    exp_parent = frappe.get_all("Account", filters={"company": COMPANY, "is_group": 1, "root_type": "Expense"}, pluck="name", order_by="lft desc", limit=1)[0]
    C.exp = make_account("Branch Expense", exp_parent, "Expense Account")
    C.U = {"cash_a": make_user("casha", ["PARIS Cashier"]), "mgr_a": make_user("mgra", ["PARIS Cashier", "PARIS Branch Manager"]),
           "cash_b": make_user("cashb", ["PARIS Cashier"]), "acc": make_user("acc", ["Accounts Manager", "Accounts User"])}
    C.pa = make_profile("A", C.wa, [C.U["cash_a"], C.U["mgr_a"]], C.walkin, C.cash, C.petty_a)
    C.pb = make_profile("B", C.wb, [C.U["cash_b"]], C.walkin, C.cash_b, C.petty_b)
    frappe.db.commit()
    _info(f"branches A={C.wa} B={C.wb} owner={'designated' if OW.owner_account() else 'Administrator'}")
    return C


def set_settings(user, values=None, rows=None, why=None):
    def go():
        s = frappe.get_doc("PARIS Settings")
        for k, v in (values or {}).items():
            s.set(k, v)
        if rows is not None:
            s.set("expense_allowances", [])
            for r in rows:
                s.append("expense_allowances", r)
        s.limit_change_reason = (f"TEST D138 owner change for the run {TAG} {secrets.token_hex(3)}" if why is None else why)
        s.save(ignore_permissions=True)
        frappe.db.commit()
    return as_user(user, go)


def allowance_rows():
    return frappe.get_all("PARIS Expense Allowance", filters={"parent": "PARIS Settings", "user": ["like", f"%.{TAG}@example.com"]},
                          fields=["user", "branch", "kind", "value", "enabled"])


# ---------------------------------------------------------------- D-138 (1): each cashier's expense allowance
def allowance(C):
    from paris_erp import expenses as X

    check("allowance_table_installed", lambda: (frappe.db.table_exists("PARIS Expense Allowance")
                                                and frappe.get_meta("PARIS Settings").has_field("expense_allowances"), ""))
    sysmgr = make_user("sys", ["System Manager"])

    def cat():
        return frappe.get_doc({"doctype": "PARIS Expense Category", "category_name": f"TEST D138 category {TAG}", "enabled": 1, "expense_account": C.exp,
                               "auto_approve_limit": 500, "monthly_auto_cap": 0, "change_reason": f"TEST D138 category for the run {TAG}"}).insert().name
    category = as_user(C.owner, cat)
    C.rules.append(owner_rule(C.U["cash_a"], "EXP-RECORD"))
    C.rules.append(owner_rule(C.U["cash_b"], "EXP-RECORD"))
    frappe.db.commit()

    def rec(user, branch, amount):
        args = {"branch": branch, "category": category, "amount": amount, "expense_date": TODAY, "note": f"TEST D138 expense {TAG}",
                "receipt": upload(user)}
        r = as_user(user, lambda: X.record(**args))
        frappe.db.commit()
        return frappe.db.get_value("PARIS Branch Expense", r["name"], "status")

    row_a = {"user": C.U["cash_a"], "branch": C.wa, "kind": "Amount per month", "value": 150, "enabled": 1}
    # before any allowance: a cashier's small expense waits for the owner; a branch manager's is posted as before (positive control)
    check("cashier_without_allowance_waits_for_owner", lambda: (rec(C.U["cash_a"], C.wa, 20) == "Pending Approval", ""))
    check("manager_without_allowance_unchanged_positive_control", lambda: (rec(C.U["mgr_a"], C.wa, 20) == "Posted", ""))
    # who may set an allowance
    check("allowance_set_refused_system_manager", lambda: raises(lambda: set_settings(sysmgr, rows=[row_a])))
    check("allowance_set_refused_cashier", lambda: raises(lambda: set_settings(C.U["cash_a"], rows=[row_a])))
    check("allowance_set_refused_manager", lambda: raises(lambda: set_settings(C.U["mgr_a"], rows=[row_a])))
    check("allowance_unchanged_after_refusals", lambda: (allowance_rows() == [], str(allowance_rows())))
    check("allowance_owner_needs_reason", lambda: raises(lambda: set_settings(C.owner, rows=[row_a], why=""), "LIMIT_REASON_REQUIRED"))
    check("allowance_bad_percent_refused", lambda: raises(lambda: set_settings(C.owner, rows=[dict(row_a, kind="Percent of own sales", value=150)])))
    T0 = frappe.utils.now()
    check("allowance_owner_positive", lambda: (set_settings(C.owner, rows=[row_a]) is None and len(allowance_rows()) == 1, str(allowance_rows())))
    check("allowance_change_logged", lambda: bool(frappe.db.exists("PARIS Audit Log", {"event": "limit_change", "creation": [">=", T0],
                                                                                    "details": ["like", "%expense_allowances%"]})))
    # held to it: 100 posted, then 60 waits (160 > 150), then 50 posted (150)
    check("within_allowance_posted", lambda: (rec(C.U["cash_a"], C.wa, 100) == "Posted", ""))
    check("above_allowance_waits_for_owner", lambda: (rec(C.U["cash_a"], C.wa, 60) == "Pending Approval", ""))
    check("up_to_allowance_posted", lambda: (rec(C.U["cash_a"], C.wa, 50) == "Posted", ""))
    check("allowance_used_up_waits", lambda: (rec(C.U["cash_a"], C.wa, 1) == "Pending Approval", ""))
    check("allowance_never_opens_another_branch", lambda: raises(lambda: rec(C.U["cash_a"], C.wb, 10)))

    def mine():
        r = as_user(C.U["cash_a"], lambda: X.my_allowance(branch=C.wa))
        return flt(r.get("limit")) == 150 and flt(r.get("used")) == 150 and "user" not in r, str(r)
    check("cashier_sees_his_own_allowance", mine)
    check("plain_user_my_allowance_refused", lambda: raises(lambda: as_user(make_user("plain", []), lambda: X.my_allowance(branch=C.wa))))

    def child_list():
        try:
            rows = as_user(C.U["cash_b"], lambda: frappe.get_list("PARIS Expense Allowance", parent_doctype="PARIS Settings", fields=["user", "value"]))
        except Exception as e:  # noqa: BLE001
            frappe.db.rollback()
            return True, _err(e)
        return rows == [], str(rows)
    check("allowance_rows_not_listed_to_a_cashier", child_list)

    # percent of his own sales of the month (cash_b, branch B): no sales -> waits; 1000 of sales at 10 % -> 20 posted
    row_b = {"user": C.U["cash_b"], "branch": C.wb, "kind": "Percent of own sales", "value": 10, "enabled": 1}
    set_settings(C.owner, rows=[row_a, row_b])
    check("percent_without_sales_waits", lambda: (rec(C.U["cash_b"], C.wb, 20) == "Pending Approval", ""))

    def sale():
        item = make_item("S1", C.group, 1000)
        si = frappe.get_doc({"doctype": "Sales Invoice", "company": COMPANY, "customer": C.walkin, "posting_date": TODAY, "due_date": TODAY,
                             "selling_price_list": "TEST RETAIL", "items": [{"item_code": item, "qty": 1, "rate": 1000}]})
        si.insert(ignore_permissions=True)
        si.submit()
        frappe.db.set_value("Sales Invoice", si.name, {"owner": C.U["cash_b"], "pos_profile": C.pb}, update_modified=False)
        frappe.db.commit()
        return si.name
    sale()
    check("percent_of_own_sales_posted", lambda: (rec(C.U["cash_b"], C.wb, 20) == "Posted", ""))
    check("percent_above_own_sales_share_waits", lambda: (rec(C.U["cash_b"], C.wb, 90) == "Pending Approval", ""))
    # disabled allowance: back to the owner
    set_settings(C.owner, rows=[dict(row_a, enabled=0), row_b])
    check("disabled_allowance_waits_for_owner", lambda: (rec(C.U["cash_a"], C.wa, 5) == "Pending Approval", ""))
    set_settings(C.owner, rows=[])


# ---------------------------------------------------------------- D-138 (2): a number left = agreement to offers (owner setting)
def cust(C, key, consent=0):
    d = {"doctype": "Customer", "customer_name": f"TEST D138 {key} {TAG}", "customer_type": "Individual", "customer_group": C.base.customer_group,
         "territory": C.base.territory, "paris_mobile": "012" + str(secrets.randbelow(10 ** 8)).zfill(8)}
    if consent:
        d["paris_marketing_consent"] = 1
    n = frappe.get_doc(d).insert(ignore_permissions=True).name
    frappe.db.commit()
    return n


def consent(C):
    from paris_erp import campaigns as CP

    check("consent_setting_installed", lambda: (frappe.get_meta("PARIS Settings").has_field("campaign_consent_by_number"), ""))
    check("consent_by_number_is_the_default", lambda: (frappe.db.get_single_value("PARIS Settings", "campaign_consent_by_number") in (1, "1"),
                                                       str(frappe.db.get_single_value("PARIS Settings", "campaign_consent_by_number"))))
    plain, out = cust(C, "PLAIN"), cust(C, "OUT")
    d = frappe.get_doc("Customer", out)
    d.paris_marketing_opt_out = 1
    d.save(ignore_permissions=True)
    frappe.db.commit()
    seg = frappe._dict(seg_spend_days=365, seg_branch=None, seg_item_group=None, seg_size=None, seg_min_spend=0, seg_lapsed_weeks=0, seg_birthday_days=0)

    def names():
        inc, exc = CP._segment(seg)
        return {c["customer"] for c in inc}, exc
    check("number_left_is_included", lambda: (plain in names()[0], ""))
    check("opt_out_still_wins", lambda: (out not in names()[0] and (out, "opted_out") in names()[1], ""))
    sysmgr = make_user("sys2", ["System Manager"])
    check("consent_basis_change_refused_system_manager", lambda: raises(lambda: set_settings(sysmgr, values={"campaign_consent_by_number": 0})))
    check("consent_basis_change_owner_positive", lambda: (set_settings(C.owner, values={"campaign_consent_by_number": 0}) is None, ""))
    check("recorded_consent_basis_leaves_out_number_only", lambda: (plain not in names()[0] and (plain, "no_consent") in names()[1], ""))
    set_settings(C.owner, values={"campaign_consent_by_number": 1})
    check("back_to_number_basis", lambda: (plain in names()[0], ""))


# ---------------------------------------------------------------- D-138 (2): the WhatsApp stop message and leaving the group
def inbound(C):
    from paris_erp import campaigns as CP

    check("gateway_role_exists", lambda: (bool(frappe.db.exists("Role", "PARIS WhatsApp Gateway")), ""))
    gw = make_user("gw", ["PARIS WhatsApp Gateway"])
    a, b, other = cust(C, "STOP"), cust(C, "LEFT"), cust(C, "QUESTION")
    phone_a = frappe.db.get_value("Customer", a, "paris_mobile")
    twin = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST D138 TWIN {TAG}", "customer_type": "Individual",
                           "customer_group": C.base.customer_group, "territory": C.base.territory, "mobile_no": "+2" + phone_a}).insert(ignore_permissions=True).name
    frappe.db.commit()

    def opted(c):
        return frappe.db.get_value("Customer", c, "paris_marketing_opt_out") in (1, "1")

    def send(user, phone, text=None, event="message"):
        r = as_user(user, lambda: CP.receive_whatsapp(phone=phone, text=text, event=event, provider_id=f"TEST-{secrets.token_hex(6)}"))
        frappe.db.commit()
        return r
    check("cashier_cannot_report_a_stop", lambda: raises(lambda: send(C.U["cash_a"], phone_a, "وقف")))
    check("guest_cannot_report_a_stop", lambda: raises(lambda: send("Guest", phone_a, "وقف")))
    check("not_opted_out_after_refusals", lambda: (not opted(a), ""))
    q = frappe.db.get_value("Customer", other, "paris_mobile")
    check("a_question_changes_nothing", lambda: (send(gw, q, "بكام الفستان الاسود").get("stopped") == 0 and not opted(other), ""))
    T0 = frappe.utils.now()

    def stop():
        r = send(gw, "+2" + phone_a, "وقّف العروض لو سمحت")
        return r.get("stopped") == 2 and opted(a) and opted(twin) and not any(k in str(r) for k in (a, twin, "TEST D138")), str(r)
    check("stop_message_opts_out_every_customer_with_that_mobile", stop)
    check("stop_logged_with_masked_phone", lambda: bool(frappe.db.exists("PARIS Audit Log", {"event": "whatsapp_stop_received", "creation": [">=", T0]}))
          and not frappe.db.exists("PARIS Audit Log", {"event": "whatsapp_stop_received", "creation": [">=", T0], "details": ["like", f"%{phone_a}%"]}))
    phone_b = frappe.db.get_value("Customer", b, "paris_mobile")
    check("leaving_the_group_opts_out", lambda: (send(gw, phone_b, None, "left_group").get("stopped") == 1 and opted(b), ""))
    check("unknown_number_no_error", lambda: (send(gw, "01099999999" if not frappe.db.exists("Customer", {"paris_mobile": "01099999999"}) else "01088888888",
                                                   "stop").get("stopped") == 0, ""))
    check("bad_event_refused", lambda: raises(lambda: send(gw, phone_b, "وقف", "delete_customer")))
    check("gateway_reads_no_customer", lambda: raises(lambda: as_user(gw, lambda: frappe.get_doc("Customer", a).check_permission("read"))))
    check("gateway_cannot_clear_an_opt_out", lambda: raises(lambda: as_user(gw, lambda: CP.set_opt_out(a, 0, reason="TEST D138 gateway tries to clear"))))

try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_d138_runtime", "exec"), {"__name__": "__paris_d138__"})

print("INFO paris_d138 end of script", flush=True)
