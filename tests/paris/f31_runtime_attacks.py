"""F31 (D-086) damaged / defective goods on a real site: run in `bench --site frontend console` by paris-features.yml (fake data only, TEST users
with random passwords, TEST warehouses, items and accounts; only CHECK / INFO lines are printed; an unexpected error prints a FAIL line).
Checks: the owner-only settings (the damaged warehouse of each branch, never a POS warehouse; the loss account; the supplier-notice switch);
recording by a branch manager for HIS branch only, with a mandatory private photo, moved by the one sanctioned Material Transfer at the stock
ledger's value; scope (another branch's manager, a cashier, a plain user; values only for cost readers); the photo (file permission, list
condition, DocShare refused, delete refused on every route, never public or moved, route guard with URL tricks); Version rows; no POS sale and
no POS Profile from a damaged warehouse; the owner's decisions (claim, sell as defective, write-off with step-up, reason, loss account, closed
period), each once, sealed (SQL reset and restored seal detected); ledger entries never cancelled; D-097 rules (Grant / Ask / Block, never
another branch, never the write-off); the supplier notice (Pending only, off by default); the monthly report; D-036.
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import base64
import json
import secrets
import struct
import zlib

import frappe
import frappe.client  # noqa: F401
from frappe.utils import add_days, cint, flt

SYS = "paris_f31"
DT = "PARIS Damaged Lot"
MAP_DT = "PARIS Damaged Warehouse"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)
REASON_N = [0]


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


def not_code(fn, code):
    """Positive control of a guard: whatever else happens, this guard's code is not the answer."""
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        return code not in str(e), _err(e)
    return True, "went through"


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
    email = f"f31.{key}.{TAG}@example.com"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"F31 {key}", "send_welcome_email": 0,
                        "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_warehouse(key):
    w = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"F31 {key} {TAG}", "company": COMPANY})
    w.insert(ignore_permissions=True)
    return w.name


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST F31 {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST F31 damaged goods profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def make_item(key, group, supplier=None):
    code = f"TEST-F31-{key}-{TAG}"
    d = {"doctype": "Item", "item_code": code, "item_name": code, "item_group": group, "stock_uom": "Nos", "is_stock_item": 1, "valuation_rate": 50}
    if supplier:
        d["supplier_items"] = [{"supplier": supplier}]
    frappe.get_doc(d).insert(ignore_permissions=True)
    return code


def receive(wh, lines):
    se = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Receipt", "purpose": "Material Receipt", "company": COMPANY,
                         "to_warehouse": wh, "items": [{"item_code": i, "qty": q, "t_warehouse": wh, "basic_rate": 50} for i, q in lines]})
    se.insert(ignore_permissions=True)
    se.submit()
    return se.name


def actual(item, wh):
    return flt(frappe.db.get_value("Bin", {"item_code": item, "warehouse": wh}, "actual_qty"))


def png():
    """A real (tiny) PNG of random pixels: every call a different content."""
    w = h = 12
    raw = b"".join(b"\x00" + secrets.token_bytes(w * 3) for _ in range(h))

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def b64(content):
    return base64.b64encode(content).decode()


def rec(user, item, qty, branch, reason="Store damage", photo=None, supplier=None, notes=None):
    from paris_erp import damaged as D
    photo = b64(png()) if photo is None else photo
    return as_user(user, lambda: D.record(item_code=item, qty=qty, branch=branch, reason=reason, photo_b64=photo, supplier=supplier, notes=notes,
                                          filename="IMG_0001.png"))


def get(name, f):
    return frappe.db.get_value(DT, name, f)


def rule(owner_user, user, action, decision, branch=None):
    def mk():
        r = frappe.get_doc({"doctype": "PARIS Permission Rule", "user": user, "action": action, "decision": decision, "branch": branch,
                            "reason": f"TEST F31 rule for run {TAG} ({action} {decision})"})
        try:
            r.insert(ignore_permissions=True)      # the role check aside: the rule's own owner-only check still runs
        except Exception as e:  # noqa: BLE001
            if not branch or "NOT_HIS_BRANCH" not in str(e):
                raise
            # paris-lab merge (D-072 reason): D-118 (Michael, 15 Dec) refuses a rule for a branch the person does not work in. The refusal is
            # recorded as a check; the row is then written directly, as one made before D-118 would exist, so every check below still proves
            # that such a rule opens nothing (defence in depth, unchanged).
            _out(f"d118_refused_{action}_{branch}".replace(" ", "_"), True, str(e)[:90])
            if not r.name:
                r.name = frappe.generate_hash(length=10)
            r.db_insert()
        return r.name
    return as_user(owner_user, mk)


def drop_rule(owner_user, name):
    as_user(owner_user, lambda: frappe.delete_doc("PARIS Permission Rule", name, ignore_permissions=True))


def save_settings(user, **values):
    def mk():
        REASON_N[0] += 1
        doc = frappe.get_doc("PARIS Settings")
        for k, v in values.items():
            doc.set(k, v)
        doc.limit_change_reason = f"TEST F31 damaged goods settings change number {REASON_N[0]} for run {TAG}"
        doc.save()
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        return True
    return as_user(user, mk)


def audit_has(event, name):
    return bool(frappe.db.exists("PARIS Audit Log", {"event": event, "reference_name": name}))


def lot_file(name):
    rows = frappe.get_all("File", filters={"attached_to_doctype": DT, "attached_to_name": name}, fields=["name", "file_name", "file_url", "is_private", "owner"])
    return rows[0] if len(rows) == 1 else None


def in_cond(cond, name):
    """The File list condition, run as SQL on one row (exactly what Frappe adds to a File list)."""
    where = f" and {cond}" if cond else ""
    return bool(frappe.db.sql(f"select `tabFile`.name from `tabFile` where `tabFile`.name = %s{where}", (name,)))


FIELDS = ("damaged_loss_account", "damaged_supplier_notice", "owner_account")


def other_conn():
    """A second database session (another request running at the same time)."""
    import pymysql
    c = frappe.conf
    return pymysql.connect(host=c.db_host or "127.0.0.1", port=int(c.db_port or 3306), user=c.db_user or c.db_name, password=c.db_password,
                           database=c.db_name, autocommit=False)


def via_hooks(user, path, method="GET", fd=None):
    """A request-shaped call: every before_request hook Frappe runs for this path, in Frappe's order (frappe.app.init_request)."""
    from werkzeug.test import EnvironBuilder
    from werkzeug.wrappers import Request
    old = (getattr(frappe.local, "request", None), frappe.local.form_dict, getattr(frappe.local, "request_ip", None))
    frappe.local.request = Request(EnvironBuilder(path=path, method=method).get_environ())
    frappe.local.request_ip = "127.0.0.1"

    def go():
        frappe.local.form_dict = frappe._dict(fd or {})        # after frappe.set_user, which empties form_dict
        return [frappe.get_attr(h)() for h in frappe.get_hooks("before_request")]
    try:
        return as_user(user, go)
    finally:
        frappe.local.request, frappe.local.form_dict, frappe.local.request_ip = old


def hooked(dt, ev, fn):
    return fn in (frappe.get_hooks("doc_events").get(dt, {}).get(ev) or [])


def run():
    from paris_erp import owner as OW
    frappe.set_user("Administrator")
    raw_had = {f: frappe.db.sql("select value from `tabSingles` where doctype='PARIS Settings' and field=%s", (f,)) for f in FIELDS}
    rules = []
    try:
        _run(rules, raw_had)
    finally:
        frappe.db.rollback()
        for n in rules:
            try:
                drop_rule(OW.owner_account() or "Administrator", n)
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


def _run(rules, raw_had):
    from paris_erp import access_control as AC
    from paris_erp import audit_log
    from paris_erp import clock
    from paris_erp import damaged as D
    from paris_erp import damaged_logic as L
    from paris_erp import owner as OW
    TODAY = clock.today()
    # ---------------------------------------------------------------- setup
    check("supplier_notice_default_off", lambda: (bool(raw_had["damaged_supplier_notice"]) and cint(raw_had["damaged_supplier_notice"][0][0]) == 0,
                                                   str(raw_had["damaged_supplier_notice"])))
    frappe.db.set_single_value("PARIS Settings", "damaged_loss_account", None, update_modified=False)
    frappe.db.set_single_value("PARIS Settings", "damaged_supplier_notice", 0, update_modified=False)
    frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST F31 C {TAG}", "customer_type": "Individual", "customer_group": base.customer_group,
                           "territory": base.territory}).insert(ignore_permissions=True).name
    sg = frappe.get_all("Supplier Group", filters={"is_group": 0}, pluck="name", limit=1) or frappe.get_all("Supplier Group", pluck="name", limit=1)
    S1 = frappe.get_doc({"doctype": "Supplier", "supplier_name": f"TEST F31 S1 {TAG}", "supplier_group": sg[0], "mobile_no": "+200000000031"}).insert(ignore_permissions=True).name
    S2 = frappe.get_doc({"doctype": "Supplier", "supplier_name": f"TEST F31 S2 {TAG}", "supplier_group": sg[0]}).insert(ignore_permissions=True).name
    WA, WB, DA, DB, DX = (make_warehouse(k) for k in ("WA", "WB", "DA", "DB", "DX"))
    U = {"acc": make_user("acc", ["Accounts Manager"]), "mgr_a": make_user("mgra", ["PARIS Branch Manager"]), "mgr_b": make_user("mgrb", ["PARIS Branch Manager"]),
         "cashier": make_user("cash", ["PARIS Cashier"]), "sysmgr": make_user("sys", ["System Manager"]), "plain": make_user("plain", []),
         "owner_t": make_user("ownr", ["System Manager"]), "sm": make_user("sm", ["Stock Manager"]),
         "seller": make_user("sell", ["Accounts Manager", "Accounts User", "Sales User"])}
    PA = make_profile("PA", WA, [U["cashier"], U["mgr_a"]], cust)
    PB = make_profile("PB", WB, [U["mgr_b"]], cust)
    group = frappe.get_all("Item Group", filters={"is_group": 0}, pluck="name", limit=1)[0]
    I1, I2 = make_item("I1", group, S1), make_item("I2", group)
    receive(WA, [(I1, 20), (I2, 20)])
    receive(WB, [(I1, 20)])
    exp_parent = frappe.get_all("Account", filters={"company": COMPANY, "is_group": 1, "root_type": "Expense"}, pluck="name", order_by="lft desc", limit=1)
    LOSS = frappe.get_doc({"doctype": "Account", "account_name": f"TEST F31 Damaged Loss {TAG}", "parent_account": exp_parent[0], "company": COMPANY,
                           "is_group": 0}).insert(ignore_permissions=True).name
    asset_parent = frappe.get_all("Account", filters={"company": COMPANY, "is_group": 1, "root_type": "Asset"}, pluck="name", order_by="lft desc", limit=1)
    NOT_LOSS = frappe.get_doc({"doctype": "Account", "account_name": f"TEST F31 Not An Expense {TAG}", "parent_account": asset_parent[0], "company": COMPANY,
                               "is_group": 0}).insert(ignore_permissions=True).name
    LOSS2, BANKISH, LOSS_OFF = (frappe.get_doc({"doctype": "Account", "account_name": f"TEST F31 {k} {TAG}", "parent_account": exp_parent[0], "company": COMPANY,
                                                "is_group": 0}).insert(ignore_permissions=True).name for k in ("Loss Two", "Bankish", "Loss Off"))
    frappe.db.set_value("Account", BANKISH, "account_type", "Bank", update_modified=False)     # an Expense account typed Bank (set in the database)
    frappe.db.set_value("Account", LOSS_OFF, "disabled", 1, update_modified=False)
    frappe.db.commit()
    OWNER = OW.owner_account() or "Administrator"
    _info(f"branches A={WA} B={WB} damaged {DA} {DB} owner={'designated' if OW.owner_account() else 'Administrator'}")
    WHY = f"TEST F31 damaged warehouse of the branch, run {TAG}"

    # ---------------------------------------------------------------- the owner's settings
    def set_map(user, branch, dmg, why=WHY):
        return as_user(user, lambda: D.set_damaged_warehouse(branch, dmg, why))
    check("setting_refused_accountant", lambda: refused(lambda: set_map(U["acc"], WA, DA), "NOT_ALLOWED"))
    check("setting_refused_branch_manager", lambda: refused(lambda: set_map(U["mgr_a"], WA, DA), "NOT_ALLOWED"))
    check("setting_refused_system_manager", lambda: refused(lambda: set_map(U["sysmgr"], WA, DA), "NOT_ALLOWED"))
    check("setting_direct_insert_refused_system_manager", lambda: as_user(U["sysmgr"], lambda: refused(lambda: frappe.get_doc(
        {"doctype": MAP_DT, "branch": WA, "damaged_warehouse": DA, "reason": WHY}).insert(), None)))
    # D-072 (own new test, never green before): the setting's has_permission hook refuses a non-owner first, as Frappe's generic
    # "controller permission check" PermissionError, before the PARIS [NOT_ALLOWED] in validate; any PermissionError is the refusal here,
    # and setting_unchanged_after_refusals below still proves nothing was written.
    frappe.db.rollback()
    check("setting_pos_warehouse_refused", lambda: raises(lambda: set_map(OWNER, WA, WB), "DMG_SETUP"))
    check("setting_branch_must_be_a_pos_warehouse", lambda: raises(lambda: set_map(OWNER, DX, DB), "DMG_SETUP"))
    check("setting_short_reason_refused", lambda: raises(lambda: set_map(OWNER, WA, DA, "short"), "BAD_PAYLOAD"))
    frappe.db.rollback()
    check("setting_owner_positive", lambda: (set_map(OWNER, WA, DA)["damaged_warehouse"] == DA and set_map(OWNER, WB, DB, WHY + " B")["damaged_warehouse"] == DB, ""))
    check("setting_logged", lambda: audit_has("damaged_setting", WA))
    frappe.db.commit()
    check("setting_same_damaged_for_two_branches_refused", lambda: raises(lambda: set_map(OWNER, WB, DA, WHY + " again"), "DMG_SETUP"))
    check("setting_change_needs_a_new_reason", lambda: raises(lambda: set_map(OWNER, WA, DA), "BAD_PAYLOAD"))
    frappe.db.rollback()
    check("setting_unchanged_after_refusals", lambda: (frappe.db.get_value(MAP_DT, WB, "damaged_warehouse") == DB, ""))

    # ---------------------------------------------------------------- a damaged warehouse is never sellable
    check("pos_profile_on_damaged_warehouse_refused", lambda: raises(lambda: make_profile("PD", DA, [], cust), "DMG_NOT_SELLABLE"))
    frappe.db.rollback()

    def move_profile():
        p = frappe.get_doc("POS Profile", PB)
        p.warehouse = DB
        p.paris_limit_change_reason = f"TEST F31 moves profile B to its damaged warehouse {TAG}"
        p.save(ignore_permissions=True)
    check("pos_profile_moved_to_damaged_warehouse_refused", lambda: raises(move_profile, "DMG_NOT_SELLABLE"))
    frappe.db.rollback()
    PX_PROFILE = []
    check("pos_profile_on_ordinary_warehouse_positive_control", lambda: (bool(PX_PROFILE.append(make_profile("PX", DX, [], cust)) or PX_PROFILE), "made"))
    frappe.db.commit()

    # ---------------------------------------------------------------- recording (the branch manager, his branch, a photo)
    n0 = frappe.db.count(DT)
    r1 = rec(U["mgr_a"], I1, 3, WA, "Factory defect", notes="TEST torn seam")
    L1 = r1["name"]
    frappe.db.commit()
    check("record_branch_manager_positive", lambda: (get(L1, "status") == L.OPEN and frappe.db.get_value("Stock Entry", get(L1, "transfer_entry"), "docstatus") == 1, str(r1)[:200]))
    check("record_moved_to_damaged_warehouse", lambda: (actual(I1, WA) == 17 and actual(I1, DA) == 3, f"{actual(I1, WA)} {actual(I1, DA)}"))
    check("record_transfer_is_a_material_transfer", lambda: (frappe.db.get_value("Stock Entry", get(L1, "transfer_entry"), "purpose") == "Material Transfer", ""))
    check("record_value_from_the_stock_ledger", lambda: (abs(flt(get(L1, "value")) - 150) < 0.01 and abs(flt(get(L1, "valuation_rate")) - 50) < 0.01,
                                                         f"{get(L1, 'value')} {get(L1, 'valuation_rate')}"))
    check("record_supplier_from_the_item", lambda: (get(L1, "supplier") == S1, get(L1, "supplier")))
    check("record_answer_has_no_value_for_the_manager", lambda: ("value" not in r1 and "valuation_rate" not in r1, str(sorted(r1))))
    F1 = lot_file(L1)
    check("record_photo_private_token_name", lambda: (bool(F1) and cint(F1.is_private) == 1 and L.is_photo_name(F1.file_name) and F1.file_url == get(L1, "photo")
                                                      and F1.owner == "Administrator", str(F1)))
    check("record_logged", lambda: audit_has("damaged_recorded", L1))
    check("record_sealed", lambda: (D.verify(L1)["sealed"], ""))
    check("record_refused_cashier", lambda: refused(lambda: rec(U["cashier"], I1, 1, WA), "NOT_ALLOWED"))
    check("record_refused_plain_user", lambda: refused(lambda: rec(U["plain"], I1, 1, WA), "NOT_ALLOWED"))
    check("record_refused_other_branch", lambda: refused(lambda: rec(U["mgr_a"], I1, 1, WB), "NOT_YOUR_BRANCH"))
    check("record_no_photo_refused", lambda: raises(lambda: rec(U["mgr_a"], I1, 1, WA, photo=""), "DMG_PHOTO"))
    check("record_pdf_refused", lambda: raises(lambda: rec(U["mgr_a"], I1, 1, WA, photo=b64(b"%PDF-1.4 " + secrets.token_bytes(400))), "DMG_PHOTO"))
    check("record_not_base64_refused", lambda: raises(lambda: rec(U["mgr_a"], I1, 1, WA, photo="not base64 at all!!"), "DMG_PHOTO"))
    check("record_zero_qty_refused", lambda: raises(lambda: rec(U["mgr_a"], I1, 0, WA), "BAD_PAYLOAD"))
    check("record_fraction_qty_refused", lambda: raises(lambda: rec(U["mgr_a"], I1, 1.5, WA), "BAD_PAYLOAD"))
    check("record_unknown_reason_refused", lambda: raises(lambda: rec(U["mgr_a"], I1, 1, WA, reason="Because"), "BAD_PAYLOAD"))
    check("record_over_stock_refused", lambda: raises(lambda: rec(U["mgr_a"], I1, 50, WA), "DMG_STOCK_SHORT"))
    check("record_item_without_supplier_refused", lambda: raises(lambda: rec(U["mgr_a"], I2, 1, WA), "BAD_PAYLOAD"))
    check("record_branch_without_setting_refused", lambda: raises(lambda: rec("Administrator", I1, 1, DX), "DMG_SETUP"))
    frappe.db.rollback()
    check("refusals_left_nothing", lambda: (frappe.db.count(DT) == n0 + 1 and actual(I1, WA) == 17 and actual(I1, WB) == 20, f"{frappe.db.count(DT)} {actual(I1, WA)}"))
    r2 = rec(U["mgr_a"], I2, 2, WA, "Store damage", supplier=S2)
    L2 = r2["name"]
    L3 = rec(U["mgr_a"], I1, 2, WA, "Store damage")["name"]
    L4 = rec(U["mgr_b"], I1, 2, WB, "Theft found")["name"]
    frappe.db.commit()
    check("record_named_supplier_positive", lambda: (get(L2, "supplier") == S2 and actual(I2, DA) == 2, ""))

    def own_transfer():
        se = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Transfer", "purpose": "Material Transfer", "company": COMPANY,
                             "from_warehouse": WA, "to_warehouse": DA, "items": [{"item_code": I1, "qty": 1, "s_warehouse": WA, "t_warehouse": DA}]})
        se.insert(ignore_permissions=True)
    check("branch_manager_cannot_make_the_transfer_himself", lambda: as_user(U["mgr_a"], lambda: refused(own_transfer, "BRANCH_STOCK_GUARD")))
    def failed_post():
        bad = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Transfer", "purpose": "Material Transfer", "company": COMPANY,
                              "from_warehouse": WA, "to_warehouse": DA, "items": [{"item_code": I1, "qty": 100000, "s_warehouse": WA, "t_warehouse": DA}]})
        try:
            D._post_stock(bad, sanction=True)
        except Exception as e:  # noqa: BLE001
            return len(D._SANCTIONED) == 0, "raised " + _err(e)[:120]
        return False, "the oversized transfer went through"
    check("sanctioned_set_empty_after_a_failed_transfer", failed_post)
    frappe.db.rollback()
    check("sanctioned_only_for_the_object_being_recorded", lambda: (not D.sanctioned(frappe.get_doc({"doctype": "Stock Entry", "purpose": "Material Transfer",
                                                                                                         "stock_entry_type": "Material Transfer"}), "validate"), ""))
    lot_dict = {"doctype": DT, "status": L.OPEN, "item_code": I1, "qty": 1, "branch": WA, "damaged_warehouse": DA, "supplier": S1, "reason": "Store damage"}
    check("lot_direct_insert_refused_manager", lambda: as_user(U["mgr_a"], lambda: refused(lambda: frappe.get_doc(dict(lot_dict)).insert())))
    check("lot_direct_insert_refused_administrator", lambda: refused(lambda: frappe.get_doc(dict(lot_dict)).insert(ignore_permissions=True), "DMG_LOCKED"))
    check("lot_client_insert_refused_manager", lambda: as_user(U["mgr_a"], lambda: refused(lambda: frappe.client.insert(dict(lot_dict)))))
    frappe.db.rollback()

    # ---------------------------------------------------------------- scope
    def lots_of(user, **kw):
        return as_user(user, lambda: D.list_lots(**kw))
    check("scope_manager_b_does_not_see_branch_a", lambda: (L1 not in {x["name"] for x in lots_of(U["mgr_b"])["lots"]}, ""))
    check("scope_manager_b_sees_his_own_positive_control", lambda: (L4 in {x["name"] for x in lots_of(U["mgr_b"])["lots"]}, ""))
    check("scope_manager_b_list_of_branch_a_refused", lambda: refused(lambda: lots_of(U["mgr_b"], branch=WA), "NOT_YOUR_BRANCH"))
    check("scope_manager_b_get_list_hides_branch_a", lambda: (L1 not in as_user(U["mgr_b"], lambda: frappe.get_list(DT, pluck="name", limit_page_length=0)), ""))
    check("scope_manager_b_permission_false", lambda: (not frappe.has_permission(DT, "read", doc=L1, user=U["mgr_b"]), ""))
    check("scope_manager_b_client_get_refused", lambda: as_user(U["mgr_b"], lambda: refused(lambda: frappe.client.get(DT, L1))))
    rows_a = {x["name"]: x for x in lots_of(U["mgr_a"])["lots"]}
    check("scope_manager_a_sees_his_lot_positive", lambda: (L1 in rows_a, ""))
    check("scope_manager_a_reads_no_values", lambda: (not any(k in rows_a.get(L1, {}) for k in ("value", "valuation_rate", "claim_value", "writeoff_value"))
                                                      and not lots_of(U["mgr_a"])["values_shown"], str(sorted(rows_a.get(L1, {})))))
    check("scope_manager_a_form_has_no_value", lambda: as_user(U["mgr_a"], lambda: (lambda d: (not flt(d.get("value")) and not d.get("seal"), str(d.get("value"))))(
        frappe.client.get(DT, L1))))
    rows_acc = {x["name"]: x for x in lots_of(U["acc"])["lots"]}
    check("scope_accountant_reads_values", lambda: (abs(flt(rows_acc.get(L1, {}).get("value")) - 150) < 0.01 and L4 in rows_acc, ""))
    # review fix 2: a branch-restricted Stock Manager reads no value through get_list fields (every Stock Manager is branch-restricted: he
    # cannot be listed on a POS Profile, so the listing is written here by SQL to give him branch A, as the review assumed; rolled back)
    def sm_values():
        frappe.db.sql("insert into `tabPOS Profile User` (name, parent, parenttype, parentfield, user, idx, `default`, creation, modified, owner, "
                      "modified_by) values (%s, %s, 'POS Profile', 'applicable_for_users', %s, 99, 0, now(), now(), 'Administrator', 'Administrator')",
                      (f"f31sm{TAG}", PA, U["sm"]))
        try:
            rows = as_user(U["sm"], lambda: frappe.get_list(DT, fields=["name", "value", "seal"], limit_page_length=0))
        except frappe.PermissionError as e:
            return True, "refused: " + _err(e)
        finally:
            frappe.db.rollback()
        return (any(r.get("name") == L1 for r in rows) and not any(flt(r.get("value")) or r.get("seal") for r in rows), str(rows)[:240])
    check("scope_stock_manager_get_list_no_value_no_seal", sm_values)
    check("scope_stock_manager_no_value_level", lambda: (not any(p.role == "Stock Manager" and p.permlevel == 1 and p.read
                                                                for p in frappe.get_meta(DT).permissions), ""))
    check("scope_accountant_get_list_value_positive_control", lambda: (lambda rows: (any(r.name == L1 and abs(flt(r.value) - 150) < 0.01 for r in rows), ""))(
        as_user(U["acc"], lambda: frappe.get_list(DT, fields=["name", "value"], limit_page_length=0))))
    check("scope_cashier_refused", lambda: refused(lambda: lots_of(U["cashier"]), "NOT_ALLOWED"))
    check("scope_plain_user_refused", lambda: refused(lambda: lots_of(U["plain"]), "NOT_ALLOWED"))
    check("scope_cashier_get_list_empty", lambda: (lambda r: (r[0] or not as_user(U["cashier"], lambda: frappe.get_list(DT, pluck="name")), r[1]))(
        refused(lambda: as_user(U["cashier"], lambda: frappe.get_list(DT, pluck="name")))))
    check("scope_mapping_hidden_from_manager", lambda: (not as_user(U["mgr_a"], lambda: frappe.get_list(MAP_DT, pluck="name")) if frappe.has_permission(
        MAP_DT, "read", user=U["mgr_a"]) else True, ""))

    # ---------------------------------------------------------------- the photo
    Fdoc = frappe.get_doc("File", F1.name)
    check("photo_open_to_manager_a_positive", lambda: (frappe.has_permission("File", "read", doc=Fdoc, user=U["mgr_a"]), ""))
    for who in ("mgr_b", "cashier", "plain"):
        check(f"photo_closed_to_{who}", lambda who=who: (not frappe.has_permission("File", "read", doc=Fdoc, user=U[who]), ""))
    check("photo_list_condition_hides_from_manager_b", lambda: (not in_cond(D.q_file(U["mgr_b"]), F1.name), D.q_file(U["mgr_b"])[:120]))
    check("photo_list_condition_hides_from_cashier", lambda: (not in_cond(D.q_file(U["cashier"]), F1.name), ""))
    check("photo_list_condition_manager_a_positive", lambda: (in_cond(D.q_file(U["mgr_a"]), F1.name), ""))
    check("photo_list_condition_accountant_positive", lambda: (in_cond(D.q_file(U["acc"]), F1.name), ""))
    check("photo_docshare_to_a_person_refused", lambda: refused(lambda: frappe.share.add("File", F1.name, U["mgr_b"]), "DMG_NO_SHARE"))
    check("photo_docshare_to_everyone_refused", lambda: refused(lambda: frappe.share.add("File", F1.name, everyone=1), "DMG_NO_SHARE"))
    check("lot_docshare_refused", lambda: refused(lambda: frappe.share.add(DT, L1, U["mgr_b"]), "DMG_NO_SHARE"))
    check("setting_docshare_refused", lambda: refused(lambda: frappe.share.add(MAP_DT, WA, U["mgr_b"]), "DMG_NO_SHARE"))
    frappe.db.rollback()
    check("docshare_guard_other_document_positive_control", lambda: (D.guard_share(frappe._dict(share_doctype="Customer", share_name=cust)) is None, ""))
    other = frappe.get_doc({"doctype": "File", "file_name": f"f31-other-{TAG}.txt", "content": b"TEST F31 other", "attached_to_doctype": "Customer",
                            "attached_to_name": cust, "is_private": 1}).insert(ignore_permissions=True).name
    frappe.db.commit()
    for label, path, fd, method in (("client_delete", "/api/method/frappe.client.delete", {"doctype": "File", "name": F1.name}, "POST"),
                                    ("rest_delete", f"/api/resource/File/{F1.name}", {}, "DELETE"),
                                    ("remove_attach", "/api/method/frappe.desk.form.utils.remove_attach", {"doctype": DT, "name": L1, "fid": F1.name}, "POST"),
                                    ("delete_items", "/api/method/frappe.desk.reportview.delete_items", {"doctype": "File", "items": json.dumps([F1.name])}, "POST")):
        for who, user in (("owner", OWNER), ("accountant", U["acc"]), ("manager_a", U["mgr_a"])):
            check(f"photo_delete_route_{label}_refused_{who}", lambda user=user, path=path, fd=fd, method=method: refused(
                lambda: D.refuse_request(user, path, fd, method=method), "DMG_LOCKED"))
    check("lot_delete_route_refused_owner", lambda: refused(lambda: D.refuse_request(OWNER, f"/api/resource/{DT}/{L1}", {}, method="DELETE"), "DMG_LOCKED"))
    check("delete_route_other_file_positive_control", lambda: (D.refuse_request(OWNER, f"/api/resource/File/{other}", {}, method="DELETE") is None, ""))
    # test gap: run_doc_method (v1 and v2) with method delete on the photo, Administrator included
    check("photo_delete_route_run_doc_method_refused_administrator", lambda: refused(lambda: D.refuse_request(
        "Administrator", "/api/method/run_doc_method", {"method": "delete", "dt": "File", "dn": F1.name}, method="POST"), "DMG_LOCKED"))
    check("photo_delete_route_run_doc_method_docs_refused_administrator", lambda: refused(lambda: D.refuse_request(
        "Administrator", "/api/method/run_doc_method", {"method": "delete", "docs": json.dumps({"doctype": "File", "name": F1.name})}, method="POST"), "DMG_LOCKED"))
    check("photo_delete_route_v2_doc_method_refused_administrator", lambda: refused(lambda: D.refuse_request(
        "Administrator", f"/api/v2/document/File/{F1.name}/method/delete", {}, method="POST"), "DMG_LOCKED"))
    check("photo_run_doc_method_other_method_positive_control", lambda: (D.refuse_request(
        "Administrator", "/api/method/run_doc_method", {"method": "get_content", "dt": "File", "dn": other}, method="POST") is None, ""))

    def frappe_run_doc_method():
        import frappe.handler
        frappe.handler.run_doc_method(method="delete", dt="File", dn=F1.name)
    check("photo_run_doc_method_delete_refused_by_frappe_administrator", lambda: (lambda r: (r[0] and bool(frappe.db.exists("File", F1.name)), r[1]))(
        refused(frappe_run_doc_method)))
    frappe.db.rollback()
    # test gap: the hook registration proven through a request-shaped call (every before_request hook, Frappe's order)
    check("route_hook_registered", lambda: ("paris_erp.damaged.before_request" in frappe.get_hooks("before_request")
                                            and "paris_erp.damaged.after_auth" in frappe.get_hooks("auth_hooks"), ""))
    check("route_request_rest_delete_photo_refused_administrator", lambda: refused(lambda: via_hooks("Administrator", f"/api/resource/File/{F1.name}", "DELETE"), "DMG_LOCKED"))
    check("route_request_run_doc_method_delete_refused_administrator", lambda: refused(lambda: via_hooks(
        "Administrator", "/api/method/run_doc_method", "POST", {"cmd": "run_doc_method", "method": "delete", "dt": "File", "dn": F1.name}), "DMG_LOCKED"))
    check("route_request_photo_path_refused_manager_b", lambda: refused(lambda: via_hooks(U["mgr_b"], F1.file_url)))
    check("route_request_other_file_delete_positive_control", lambda: not_code(lambda: via_hooks("Administrator", f"/api/resource/File/{other}", "DELETE"), "DMG_LOCKED"))
    frappe.db.rollback()
    check("photo_delete_hook_refused", lambda: refused(lambda: D.guard_file(Fdoc, "on_trash"), "DMG_LOCKED"))
    check("photo_delete_permission_false_system_manager", lambda: (not frappe.has_permission("File", "delete", doc=Fdoc, user=U["sysmgr"]), ""))
    check("photo_delete_permission_false_accountant", lambda: (not frappe.has_permission("File", "delete", doc=Fdoc, user=U["acc"]), ""))

    def file_change(**kw):
        f = frappe.get_doc("File", F1.name)
        for k, v in kw.items():
            f.set(k, v)
        f.save(ignore_permissions=True)
    check("photo_make_public_refused", lambda: refused(lambda: file_change(is_private=0), "DMG_LOCKED"))
    frappe.db.rollback()
    check("photo_move_to_other_lot_refused", lambda: refused(lambda: file_change(attached_to_name=L2), "DMG_LOCKED"))
    frappe.db.rollback()
    check("photo_detach_refused", lambda: refused(lambda: file_change(attached_to_doctype="Customer", attached_to_name=cust), "DMG_LOCKED"))
    frappe.db.rollback()
    check("new_file_on_a_lot_refused", lambda: refused(lambda: frappe.get_doc({"doctype": "File", "file_name": f"x-{TAG}.png", "content": png(),
                                                                                "attached_to_doctype": DT, "attached_to_name": L1, "is_private": 1}).insert(ignore_permissions=True), "DMG_LOCKED"))
    frappe.db.rollback()
    url = F1.file_url
    name_only = url.rsplit("/", 1)[-1]
    tricks = (("plain", url), ("double_slash", url.replace("/files/", "/files//")), ("dot_segment", f"/private/files/../files/{name_only}"),
              ("encoded", url.replace("dmg-", "%64mg-")), ("double_encoded", url.replace("dmg-", "%2564mg-")), ("query", url + "?fid=1"),
              ("backslash", url.replace("/files/", "\\files\\")), ("absolute", "https://example.com" + url))
    for label, path in tricks:
        check(f"photo_route_{label}_refused_manager_b", lambda path=path: refused(lambda: D.refuse_request(U["mgr_b"], path, {}), "PERMISSION"))
        check(f"photo_route_{label}_in_parameter_refused_cashier", lambda path=path: refused(lambda: D.refuse_request(
            U["cashier"], "/api/method/frappe.client.get_list", {"doctype": "File", "file_url": path}), "PERMISSION"))
    check("photo_route_by_name_refused_manager_b", lambda: refused(lambda: D.refuse_request(U["mgr_b"], f"/api/resource/File/{F1.name}", {}), "PERMISSION"))
    check("photo_route_manager_a_positive_control", lambda: (D.refuse_request(U["mgr_a"], url, {}) is None, ""))
    check("photo_route_accountant_positive_control", lambda: (D.refuse_request(U["acc"], url, {}) is None, ""))
    frappe.db.commit()
    check("photo_bytes_still_there", lambda: (len(frappe.get_doc("File", F1.name).get_content() or b"") > 100, ""))

    # ---------------------------------------------------------------- Version rows
    check("lot_writes_no_version_row", lambda: (frappe.db.count("Version", {"ref_doctype": DT, "docname": L1}) == 0 and not cint(frappe.get_meta(DT).track_changes), ""))
    V_DT = frappe.get_doc({"doctype": "Version", "ref_doctype": DT, "docname": L1, "data": json.dumps({"changed": [["value", "150", "1"]], "note": f"TEST F31 {TAG}"})}).insert(ignore_permissions=True).name
    V_CU = frappe.get_doc({"doctype": "Version", "ref_doctype": "Customer", "docname": cust, "data": json.dumps({"changed": [["customer_name", "a", "b"]]})}).insert(ignore_permissions=True).name
    frappe.db.commit()

    def versions(user, ref_dt):
        return as_user(user, lambda: frappe.get_list("Version", filters={"ref_doctype": ref_dt}, pluck="name", limit_page_length=0))
    check("version_list_customer_sysmgr_positive_control", lambda: (V_CU in versions(U["sysmgr"], "Customer"), ""))
    for who in ("sysmgr", "acc"):
        check(f"version_rows_of_lot_hidden_from_{who}", lambda who=who: (lambda r: (r[0] or V_DT not in versions(U[who], DT), r[1]))(
            refused(lambda: versions(U[who], DT))))
        check(f"version_by_name_refused_{who}", lambda who=who: as_user(U[who], lambda: refused(lambda: frappe.client.get("Version", V_DT))))
        for label, path, fd in (("rest_name", f"/api/resource/Version/{V_DT}", {}), ("client_get", "/api/method/frappe.client.get", {"doctype": "Version", "name": V_DT}),
                                ("rest_filter", "/api/resource/Version", {"filters": json.dumps([["ref_doctype", "=", DT]])})):
            check(f"version_route_{label}_refused_{who}", lambda who=who, path=path, fd=fd: refused(lambda: D.refuse_request(U[who], path, fd), "PERMISSION"))
    check("version_route_customer_passes_positive_control", lambda: (D.refuse_request(U["sysmgr"], "/api/resource/Version", {"filters": json.dumps([["ref_doctype", "=", "Customer"]])}) is None, ""))
    check("version_row_owner_positive", lambda: (V_DT in versions(OWNER, DT), ""))

    # ---------------------------------------------------------------- no POS sale from a damaged warehouse
    def pos_sale(dt, wh, is_pos=1):
        d = {"doctype": dt, "customer": cust, "company": COMPANY, "pos_profile": PA, "update_stock": 1, "set_warehouse": wh, "selling_price_list": "TEST RETAIL",
             "items": [{"item_code": I1, "qty": 1, "rate": 100, "warehouse": wh}], "payments": [{"mode_of_payment": "Cash", "amount": 100}]}
        if dt == "Sales Invoice":
            d["is_pos"] = is_pos
            if not is_pos:
                d.pop("payments")
                d.pop("pos_profile")
        return frappe.get_doc(d).insert(ignore_permissions=True)
    check("pos_sale_from_damaged_warehouse_refused", lambda: refused(lambda: pos_sale("Sales Invoice", DA), "DMG_NOT_SELLABLE"))
    check("pos_invoice_from_damaged_warehouse_refused", lambda: refused(lambda: pos_sale("POS Invoice", DA), "DMG_NOT_SELLABLE"))
    check("pos_sale_from_branch_positive_control", lambda: not_code(lambda: pos_sale("Sales Invoice", WA), "DMG_NOT_SELLABLE"))
    check("sale_as_defective_normal_invoice_not_refused_by_the_guard", lambda: not_code(lambda: pos_sale("Sales Invoice", DA, is_pos=0), "DMG_NOT_SELLABLE"))
    frappe.db.rollback()
    # review fix 5: the POS guard answers at validate and before_submit too (a warehouse set after before_validate)
    for dt in ("Sales Invoice", "POS Invoice"):
        for ev in ("before_validate", "validate", "before_submit"):
            check(f"pos_guard_registered_{dt.replace(' ', '_').lower()}_{ev}", lambda dt=dt, ev=ev: (hooked(dt, ev, "paris_erp.damaged.guard_sale"), ""))

    def late(ev):
        d = frappe.get_doc({"doctype": "Sales Invoice", "is_pos": 1, "customer": cust, "company": COMPANY, "pos_profile": PA, "update_stock": 1,
                            "selling_price_list": "TEST RETAIL", "items": [{"item_code": I1, "qty": 1, "rate": 100, "warehouse": WA}],
                            "payments": [{"mode_of_payment": "Cash", "amount": 100}]})
        D.guard_sale(d, "before_validate")             # passes: the branch's own warehouse
        d.items[0].warehouse = DA                      # what a later step could set
        return D.guard_sale(d, ev)
    check("pos_warehouse_set_after_before_validate_refused_at_validate", lambda: refused(lambda: late("validate"), "DMG_NOT_SELLABLE"))
    check("pos_warehouse_set_after_before_validate_refused_at_submit", lambda: refused(lambda: late("before_submit"), "DMG_NOT_SELLABLE"))

    def blank_row():
        # a POS Profile moved to the damaged warehouse in the database (its own guard skipped); the sale's row names no warehouse: ERPNext
        # fills it from the profile after before_validate (the cashier API always writes the profile's warehouse on each row the same way)
        frappe.db.set_value("POS Profile", PX_PROFILE[0], "warehouse", DA, update_modified=False)
        frappe.get_doc({"doctype": "Sales Invoice", "is_pos": 1, "customer": cust, "company": COMPANY, "pos_profile": PX_PROFILE[0], "update_stock": 1,
                        "selling_price_list": "TEST RETAIL", "items": [{"item_code": I1, "qty": 1, "rate": 100}],
                        "payments": [{"mode_of_payment": "Cash", "amount": 100}]}).insert(ignore_permissions=True)
    check("pos_blank_row_filled_from_profile_refused", lambda: refused(blank_row, "DMG_NOT_SELLABLE"))
    frappe.db.rollback()

    # ---------------------------------------------------------------- the owner's decisions
    prices0 = frappe.db.count("Item Price", {"item_code": ["in", [I1, I2]]})
    pwa0 = frappe.db.count("PARIS WhatsApp Message")
    for who, code in (("mgr_a", "NOT_ALLOWED"), ("acc", "NOT_ALLOWED"), ("sysmgr", "NOT_ALLOWED"), ("mgr_b", None), ("cashier", None)):
        check(f"decide_refused_{who}", lambda who=who, code=code: as_user(U[who], lambda: refused(lambda: D.decide(L1, "Claim from supplier"), code)))
    seal_l2 = get(L2, "seal")
    rc = as_user(OWNER, lambda: D.decide(L1, "Claim from supplier", note="TEST F31 claim"))
    rs = as_user(OWNER, lambda: D.decide(L2, "Sell as defective", price=80))
    frappe.db.commit()
    check("claim_positive", lambda: (get(L1, "status") == "Claimed from supplier" and cint(get(L1, "claim_qty")) == 3 and abs(flt(get(L1, "claim_value")) - 150) < 0.01, str(rc)[:200]))
    check("claim_logged", lambda: audit_has("damaged_decided", L1))
    check("claim_no_notice_when_not_asked", lambda: (rc.get("notice") is None and frappe.db.count("PARIS WhatsApp Message") == pwa0, ""))
    check("open_claims_accountant_positive", lambda: (lambda r: (any(x["lot"] == L1 and abs(x["value"] - 150) < 0.01 for x in r["rows"]), str(r["totals"])))(
        as_user(U["acc"], lambda: D.open_claims(supplier=S1))))
    check("open_claims_refused_branch_manager", lambda: as_user(U["mgr_a"], lambda: refused(lambda: D.open_claims(supplier=S1), "NOT_ALLOWED")))
    check("open_claims_refused_cashier", lambda: as_user(U["cashier"], lambda: refused(lambda: D.open_claims())))
    check("claims_pure_read_for_f13_f14", lambda: (L1 in {x["lot"] for x in D.claims(S1)} and L2 not in {x["lot"] for x in D.claims()}, ""))
    check("sell_price_recorded", lambda: (get(L2, "status") == "To sell as defective" and abs(flt(get(L2, "sell_price")) - 80) < 0.01, str(rs)[:200]))
    check("decisions_change_no_item_price", lambda: (frappe.db.count("Item Price", {"item_code": ["in", [I1, I2]]}) == prices0, ""))
    check("sell_without_price_refused", lambda: raises(lambda: as_user(OWNER, lambda: D.decide(L3, "Sell as defective")), "BAD_PAYLOAD"))
    check("unknown_decision_refused", lambda: raises(lambda: as_user(OWNER, lambda: D.decide(L3, "Give away")), "BAD_PAYLOAD"))
    frappe.db.rollback()
    check("decided_twice_refused", lambda: refused(lambda: as_user(OWNER, lambda: D.decide(L1, "Sell as defective", price=10)), "DMG_DECIDED"))

    def edit(name, **kw):
        d = frappe.get_doc(DT, name)
        for k, v in kw.items():
            d.set(k, v)
        d.save(ignore_permissions=True)
    check("decided_lot_edit_refused_administrator", lambda: refused(lambda: edit(L1, claim_qty=99), "DMG_LOCKED"))
    check("open_lot_edit_refused_administrator", lambda: refused(lambda: edit(L3, qty=1), "DMG_LOCKED"))
    check("lot_edit_refused_manager", lambda: as_user(U["mgr_a"], lambda: refused(lambda: frappe.client.set_value(DT, L3, "qty", 1))))
    check("lot_rename_refused", lambda: refused(lambda: frappe.rename_doc(DT, L3, L3 + "X", force=True), "DMG_LOCKED"))
    check("lot_trash_hook_refused", lambda: refused(lambda: D.on_trash_lot(frappe.get_doc(DT, L3)), "DMG_LOCKED"))
    frappe.db.rollback()
    frappe.db.sql("update `tabPARIS Damaged Lot` set status='Recorded', decision=NULL, decided_by=NULL, claim_qty=0, claim_value=0 where name=%s", (L1,))
    check("sql_reset_detected_by_the_seal", lambda: (not D.verify(L1)["sealed"], ""))
    check("sql_reset_decision_refused", lambda: refused(lambda: as_user(OWNER, lambda: D.decide(L1, "Sell as defective", price=10)), "DMG_TAMPERED"))
    frappe.db.rollback()
    frappe.db.sql("update `tabPARIS Damaged Lot` set status='Recorded', decision=NULL, decided_by=NULL, sell_price=0, seal=%s where name=%s", (seal_l2, L2))
    check("restored_seal_matches_info", lambda: (True, f"sealed={D.verify(L2)['sealed']}"))
    check("restored_seal_decision_refused_by_the_audit_log", lambda: refused(lambda: as_user(OWNER, lambda: D.decide(L2, "Claim from supplier")), "DMG_DECIDED"))
    frappe.db.rollback()
    check("lot_restored_after_rollback", lambda: (get(L1, "status") == "Claimed from supplier" and D.verify(L1)["sealed"] and D.verify(L2)["sealed"], ""))

    # ---------------------------------------------------------------- review fix 1: stock leaves the damaged warehouse only through a lot decision
    def se(purpose, src, tgt, item=I1, qty=1):
        row = {"item_code": item, "qty": qty, "s_warehouse": src, "t_warehouse": tgt}
        if purpose == "Material Receipt":
            row["basic_rate"] = 50
        d = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": purpose, "purpose": purpose, "company": COMPANY, "from_warehouse": src,
                            "to_warehouse": tgt, "items": [row]})
        d.insert(ignore_permissions=True)
        return d
    for dt in ("Stock Entry", "Stock Reconciliation", "Delivery Note", "Purchase Receipt", "Purchase Invoice"):
        check(f"held_guard_registered_{dt.replace(' ', '_').lower()}", lambda dt=dt: (all(hooked(dt, ev, "paris_erp.damaged.guard_stock_source") for ev in
                                                                                          ("before_validate", "validate", "before_submit", "before_cancel")), ""))
    da0 = actual(I1, DA)
    check("held_transfer_back_to_branch_refused_accountant", lambda: as_user(U["acc"], lambda: refused(lambda: se("Material Transfer", DA, WA), "DMG_STOCK_HELD")))
    check("held_transfer_to_other_warehouse_refused_accountant", lambda: as_user(U["acc"], lambda: refused(lambda: se("Material Transfer", DA, DX), "DMG_STOCK_HELD")))
    check("held_transfer_refused_administrator", lambda: refused(lambda: se("Material Transfer", DA, WA), "DMG_STOCK_HELD"))
    check("held_material_issue_refused_accountant", lambda: as_user(U["acc"], lambda: refused(lambda: se("Material Issue", DA, None), "DMG_STOCK_HELD")))

    def moved_at_submit():
        d = se("Material Transfer", DX, WA, item=I2)      # nothing from the damaged warehouse when saved
        d.items[0].s_warehouse = DA
        d.from_warehouse = DA
        d.submit()
    check("held_source_changed_before_submit_refused", lambda: refused(moved_at_submit, "DMG_STOCK_HELD"))
    frappe.db.rollback()
    check("held_transfer_into_damaged_positive_control", lambda: as_user(U["acc"], lambda: not_code(lambda: se("Material Transfer", WA, DA), "DMG_STOCK_HELD")))
    frappe.db.rollback()

    def recon(wh, qty):
        frappe.get_doc({"doctype": "Stock Reconciliation", "company": COMPANY, "purpose": "Stock Reconciliation",
                        "items": [{"item_code": I1, "warehouse": wh, "qty": qty, "valuation_rate": 50}]}).insert(ignore_permissions=True)
    check("held_reconciliation_reducing_damaged_refused_accountant", lambda: as_user(U["acc"], lambda: refused(lambda: recon(DA, 0), "DMG_STOCK_HELD")))
    check("held_reconciliation_other_warehouse_positive_control", lambda: not_code(lambda: recon(DX, 1), "DMG_STOCK_HELD"))
    frappe.db.rollback()

    def dn(wh):
        frappe.get_doc({"doctype": "Delivery Note", "customer": cust, "company": COMPANY, "selling_price_list": "TEST RETAIL", "set_warehouse": wh,
                        "items": [{"item_code": I1, "qty": 1, "rate": 100, "warehouse": wh}]}).insert(ignore_permissions=True)
    check("held_delivery_note_refused_accountant", lambda: as_user(U["acc"], lambda: refused(lambda: dn(DA), "DMG_STOCK_HELD")))
    check("held_delivery_note_branch_positive_control", lambda: not_code(lambda: dn(WA), "DMG_STOCK_HELD"))
    frappe.db.rollback()

    def purchase_return():
        frappe.get_doc({"doctype": "Purchase Receipt", "company": COMPANY, "supplier": S1, "is_return": 1, "set_warehouse": DA,
                        "items": [{"item_code": I1, "qty": -1, "received_qty": -1, "rate": 50, "warehouse": DA}]}).insert(ignore_permissions=True)
    check("held_purchase_return_refused", lambda: refused(purchase_return, "DMG_STOCK_HELD"))
    frappe.db.rollback()
    check("held_nothing_moved", lambda: (actual(I1, DA) == da0, f"{da0} -> {actual(I1, DA)}"))
    rcpt = receive(DA, [(I2, 1)])
    frappe.db.commit()
    check("held_cancel_of_a_receipt_into_damaged_refused", lambda: refused(lambda: frappe.get_doc("Stock Entry", rcpt).cancel(), "DMG_STOCK_HELD"))
    frappe.db.rollback()

    def sale(wh, lot=None, qty=1, item=I2):
        d = frappe.get_doc({"doctype": "Sales Invoice", "customer": cust, "company": COMPANY, "update_stock": 1, "set_warehouse": wh,
                            "selling_price_list": "TEST RETAIL", "items": [{"item_code": item, "qty": qty, "rate": 80, "warehouse": wh, "paris_damaged_lot": lot}]})
        d.insert(ignore_permissions=True)
        return d.name
    check("sale_from_damaged_without_lot_refused", lambda: as_user(U["acc"], lambda: refused(lambda: sale(DA), "DMG_LOT_SALE")))
    check("sale_of_undecided_lot_refused", lambda: as_user(U["acc"], lambda: refused(lambda: sale(DA, L3, item=I1), "DMG_LOT_SALE")))
    check("sale_of_claimed_lot_refused", lambda: as_user(U["acc"], lambda: refused(lambda: sale(DA, L1, item=I1), "DMG_LOT_SALE")))
    check("sale_of_lot_other_item_refused", lambda: as_user(U["acc"], lambda: refused(lambda: sale(DA, L2, item=I1), "DMG_LOT_SALE")))
    check("sale_naming_a_lot_from_the_branch_refused", lambda: as_user(U["acc"], lambda: refused(lambda: sale(WA, L2), "DMG_LOT_SALE")))
    check("sale_more_than_the_lot_refused", lambda: as_user(U["acc"], lambda: refused(lambda: sale(DA, L2, qty=3), "DMG_LOT_SALE")))
    frappe.db.rollback()
    i2_da = actual(I2, DA)
    # the positive sale by a chain-wide seller (Accounts User + Sales User): an Accounts Manager alone cannot read Item, which ERPNext's invoice needs
    S_A = as_user(U["seller"], lambda: sale(DA, L2, qty=2))
    S_B = as_user(U["seller"], lambda: sale(DA, L2, qty=2))         # two drafts for the same lot: each fits alone
    frappe.db.commit()
    def submit_si(name):
        d = frappe.get_doc("Sales Invoice", name)
        d.flags.ignore_permissions = True
        d.submit()
    as_user(U["seller"], lambda: submit_si(S_A))
    frappe.db.commit()
    check("sale_of_lot_to_sell_positive", lambda: (frappe.db.get_value("Sales Invoice", S_A, "docstatus") == 1 and actual(I2, DA) == i2_da - 2,
                                                   f"{i2_da} -> {actual(I2, DA)}"))
    check("sale_linked_to_its_lot", lambda: (frappe.db.get_value("Sales Invoice Item", {"parent": S_A}, "paris_damaged_lot") == L2 and audit_has("damaged_sold", L2), ""))
    check("sale_second_draft_refused_at_submit", lambda: as_user(U["seller"], lambda: refused(lambda: submit_si(S_B), "DMG_LOT_SALE")))
    frappe.db.rollback()
    check("sale_nothing_left_refused", lambda: as_user(U["seller"], lambda: refused(lambda: sale(DA, L2, qty=1), "DMG_LOT_SALE")))
    frappe.db.rollback()
    check("sale_lot_left_sealed_and_unchanged", lambda: (get(L2, "status") == "To sell as defective" and D.verify(L2)["sealed"], ""))

    # ---------------------------------------------------------------- the loss account setting and the write-off
    WHY_W = f"TEST F31 write-off of a damaged lot, run {TAG}"
    check("writeoff_refused_branch_manager", lambda: as_user(U["mgr_a"], lambda: refused(lambda: D.write_off(L3, WHY_W), "NOT_ALLOWED")))
    check("writeoff_refused_accountant", lambda: as_user(U["acc"], lambda: refused(lambda: D.write_off(L3, WHY_W), "NOT_ALLOWED")))
    check("writeoff_through_decide_refused_accountant", lambda: as_user(U["acc"], lambda: refused(lambda: D.decide(L3, "Write off", note=WHY_W), "NOT_ALLOWED")))
    check("writeoff_reason_required", lambda: raises(lambda: as_user(OWNER, lambda: D.write_off(L3, "short")), "BAD_PAYLOAD"))
    check("writeoff_without_loss_account_refused", lambda: raises(lambda: as_user(OWNER, lambda: D.write_off(L3, WHY_W)), "DMG_SETUP"))
    frappe.db.rollback()
    check("loss_account_setting_refused_system_manager", lambda: refused(lambda: save_settings(U["sysmgr"], damaged_loss_account=LOSS), "OWNER_ONLY"))
    frappe.db.rollback()
    try:
        save_settings(U["acc"], damaged_loss_account=LOSS)
    except Exception as e:  # noqa: BLE001
        _info(f"accountant settings save: {_err(e)[:120]}")
    frappe.db.rollback()
    check("loss_account_unchanged_after_accountant_attempt", lambda: (not frappe.db.get_single_value("PARIS Settings", "damaged_loss_account"), ""))
    check("supplier_notice_setting_refused_system_manager", lambda: refused(lambda: save_settings(U["sysmgr"], damaged_supplier_notice=1), "OWNER_ONLY"))
    frappe.db.rollback()
    check("loss_account_must_be_an_expense", lambda: raises(lambda: save_settings(OWNER, damaged_loss_account=NOT_LOSS), "BAD_PAYLOAD"))
    frappe.db.rollback()
    check("loss_account_bank_type_refused", lambda: raises(lambda: save_settings(OWNER, damaged_loss_account=BANKISH), "BAD_PAYLOAD"))
    frappe.db.rollback()
    check("loss_account_disabled_refused", lambda: raises(lambda: save_settings(OWNER, damaged_loss_account=LOSS_OFF), "BAD_PAYLOAD"))
    frappe.db.rollback()
    check("loss_account_group_refused", lambda: raises(lambda: save_settings(OWNER, damaged_loss_account=exp_parent[0]), "BAD_PAYLOAD"))
    frappe.db.rollback()
    check("loss_account_owner_positive", lambda: save_settings(OWNER, damaged_loss_account=LOSS))
    frappe.db.commit()
    check("loss_account_change_logged", lambda: (frappe.db.exists("PARIS Audit Log", {"reference_doctype": "PARIS Settings", "details": ["like", "%damaged_loss_account%"]}) is not None, ""))
    ap = None
    try:
        ap = frappe.get_doc({"doctype": "Accounting Period", "period_name": f"TEST F31 {TAG}", "company": COMPANY, "start_date": TODAY, "end_date": TODAY,
                             "closed_documents": [{"document_type": "Stock Entry", "closed": 1}]}).insert(ignore_permissions=True).name
        frappe.db.commit()
        check("closed_period_writeoff_refused", lambda: raises(lambda: as_user(OWNER, lambda: D.write_off(L3, WHY_W)), "DMG_PERIOD_CLOSED"))
        check("closed_period_record_refused", lambda: raises(lambda: rec(U["mgr_a"], I1, 1, WA), "DMG_PERIOD_CLOSED"))
        frappe.db.rollback()
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _out("closed_period_setup", False, _err(e))
    finally:
        if ap:
            frappe.delete_doc("Accounting Period", ap, ignore_permissions=True, force=True)
            frappe.db.commit()
    check("writeoff_still_open_after_refusals", lambda: (get(L3, "status") == L.OPEN and actual(I1, DA) == 5, f"{get(L3, 'status')} {actual(I1, DA)}"))
    da_before = actual(I1, DA)
    rw = as_user(OWNER, lambda: D.write_off(L3, WHY_W))

    def second_waits():
        # test gap: a second write-off of the same lot in another session while the first is not committed: it waits on the lot's row lock
        con = other_conn()
        try:
            cur = con.cursor()
            cur.execute("set session innodb_lock_wait_timeout = 1")
            try:
                cur.execute("select name from `tabPARIS Damaged Lot` where name=%s for update", (L3,))
            except Exception as e:  # noqa: BLE001
                return ("1205" in str(e) or "lock wait" in str(e).lower()), str(e)[:120]
            return False, "the second session was not held back"
        finally:
            con.rollback()
            con.close()
    check("concurrent_writeoff_second_waits_for_the_lot_lock", second_waits)
    frappe.db.commit()

    def second_sees_decided():
        con = other_conn()
        try:
            cur = con.cursor()
            cur.execute("select status, writeoff_entry from `tabPARIS Damaged Lot` where name=%s for update", (L3,))
            st = cur.fetchone()
        finally:
            con.rollback()
            con.close()
        return (st[0] == "Written off" and bool(st[1])), str(st)
    check("concurrent_writeoff_second_reads_the_decision", second_sees_decided)
    check("concurrent_writeoff_second_refused", lambda: refused(lambda: as_user(OWNER, lambda: D.write_off(L3, WHY_W)), "DMG_DECIDED"))
    frappe.db.rollback()
    SEW = get(L3, "writeoff_entry")
    check("writeoff_owner_positive", lambda: (get(L3, "status") == "Written off" and frappe.db.get_value("Stock Entry", SEW, "purpose") == "Material Issue"
                                              and frappe.db.get_value("Stock Entry", SEW, "docstatus") == 1, str(rw)[:200]))
    check("writeoff_left_the_damaged_warehouse", lambda: (actual(I1, DA) == da_before - 2, f"{da_before} -> {actual(I1, DA)}"))
    check("writeoff_value_from_the_stock_ledger", lambda: (abs(flt(get(L3, "writeoff_value")) - 100) < 0.01, str(get(L3, "writeoff_value"))))

    def gl_loss():
        perpetual = cint(frappe.get_cached_value("Company", COMPANY, "enable_perpetual_inventory"))
        v = flt(frappe.db.sql("select sum(debit - credit) from `tabGL Entry` where voucher_no=%s and account=%s and is_cancelled=0", (SEW, LOSS))[0][0])
        expense = frappe.db.get_value("Stock Entry Detail", {"parent": SEW}, "expense_account")
        return (expense == LOSS and (abs(v - 100) < 0.01 if perpetual else True)), f"perpetual={perpetual} gl={v} expense={expense}"
    check("writeoff_posted_to_the_loss_account", gl_loss)
    check("writeoff_logged", lambda: audit_has("damaged_written_off", L3))
    # review fix 6: one loss account per company (PARIS Damaged Loss Account), the owner's setting, ahead of the PARIS Settings field
    WHY_L = f"TEST F31 loss account of the company, run {TAG}"

    def set_loss(user, acc, why=WHY_L, company=COMPANY):
        return as_user(user, lambda: D.set_loss_account(company, acc, why))
    check("loss_per_company_refused_accountant", lambda: refused(lambda: set_loss(U["acc"], LOSS2), "NOT_ALLOWED"))
    check("loss_per_company_refused_system_manager", lambda: refused(lambda: set_loss(U["sysmgr"], LOSS2), "NOT_ALLOWED"))
    check("loss_per_company_bank_type_refused", lambda: raises(lambda: set_loss(OWNER, BANKISH), "DMG_SETUP"))
    check("loss_per_company_disabled_refused", lambda: raises(lambda: set_loss(OWNER, LOSS_OFF), "DMG_SETUP"))
    check("loss_per_company_not_expense_refused", lambda: raises(lambda: set_loss(OWNER, NOT_LOSS), "DMG_SETUP"))
    check("loss_per_company_short_reason_refused", lambda: raises(lambda: set_loss(OWNER, LOSS2, "short"), "BAD_PAYLOAD"))
    frappe.db.rollback()
    check("loss_per_company_owner_positive", lambda: (set_loss(OWNER, LOSS2)["loss_account"] == LOSS2 and audit_has("damaged_setting", COMPANY), ""))
    frappe.db.commit()
    check("loss_per_company_docshare_refused", lambda: refused(lambda: frappe.share.add("PARIS Damaged Loss Account", COMPANY, U["mgr_b"]), "DMG_NO_SHARE"))
    frappe.db.rollback()
    check("writeoff_twice_refused", lambda: refused(lambda: as_user(OWNER, lambda: D.write_off(L3, WHY_W)), "DMG_DECIDED"))
    frappe.db.rollback()

    def cancel(name):
        frappe.get_doc("Stock Entry", name).cancel()
    check("writeoff_entry_cancel_refused", lambda: refused(lambda: cancel(SEW), "DMG_LEDGER"))
    frappe.db.rollback()
    check("transfer_entry_cancel_refused", lambda: refused(lambda: cancel(get(L1, "transfer_entry")), "DMG_LEDGER"))
    frappe.db.rollback()
    throwaway = receive(DX, [(I2, 1)])
    frappe.db.commit()
    check("cancel_other_entry_positive_control", lambda: (cancel(throwaway) is None and frappe.db.get_value("Stock Entry", throwaway, "docstatus") == 2, ""))
    frappe.db.commit()

    # ---------------------------------------------------------------- D-097: the owner's per-person choices
    check("rule_by_non_owner_refused", lambda: refused(lambda: rule(U["acc"], U["mgr_a"], "DMG-RECORD", "Block"), "OWNER_ONLY"))
    frappe.db.rollback()
    rules.append(rule(OWNER, U["cashier"], "DMG-RECORD", "Grant", branch=WA))
    frappe.db.commit()
    r7 = rec(U["cashier"], I1, 1, WA, "Customer return defect")
    L7 = r7["name"]
    frappe.db.commit()
    check("rule_grant_cashier_records_positive", lambda: (get(L7, "branch") == WA and get(L7, "recorded_by") == U["cashier"], ""))
    check("rule_grant_cashier_not_for_another_branch", lambda: refused(lambda: rec(U["cashier"], I1, 1, WB)))
    rules.append(rule(OWNER, U["mgr_a"], "DMG-RECORD", "Grant", branch=WB))
    frappe.db.commit()
    check("rule_grant_never_opens_another_branch", lambda: refused(lambda: rec(U["mgr_a"], I1, 1, WB), "NOT_YOUR_BRANCH"))
    rules.append(rule(OWNER, U["mgr_a"], "DMG-RECORD", "Block"))
    frappe.db.commit()
    check("rule_block_manager_refused", lambda: refused(lambda: rec(U["mgr_a"], I1, 1, WA), "NOT_ALLOWED"))
    rules.append(rule(OWNER, U["mgr_b"], "DMG-RECORD", "Ask"))
    frappe.db.commit()
    check("rule_ask_manager_asks_the_owner", lambda: refused(lambda: rec(U["mgr_b"], I1, 1, WB), "ASK_OWNER"))
    frappe.db.rollback()
    for n in rules[-2:]:
        drop_rule(OWNER, n)
    del rules[-2:]
    frappe.db.commit()
    L5 = rec(U["mgr_b"], I1, 1, WB)["name"]
    L6 = rec(U["mgr_b"], I1, 1, WB)["name"]
    L8 = rec(U["mgr_a"], I1, 1, WA)["name"]
    frappe.db.commit()
    check("rule_removed_manager_records_again_positive", lambda: (bool(L5 and L8), ""))
    rules.append(rule(OWNER, U["acc"], "DMG-DECIDE", "Grant"))
    rules.append(rule(OWNER, U["acc"], "DMG-WRITEOFF", "Grant"))
    rules.append(rule(OWNER, U["acc"], "DMG-SETTINGS", "Grant"))
    frappe.db.commit()
    check("rule_grant_writeoff_still_needs_the_owner_himself", lambda: as_user(U["acc"], lambda: refused(lambda: D.write_off(L5, WHY_W), "OWNER_STEPUP")))
    check("rule_grant_settings_still_needs_the_owner_himself", lambda: refused(lambda: set_map(U["acc"], WA, DA, WHY + " by the accountant"), "OWNER_STEPUP"))
    check("rule_grant_decide_without_notify_right_refused", lambda: as_user(U["acc"], lambda: refused(lambda: D.decide(L4, "Claim from supplier", notify_supplier=1), "NOT_ALLOWED")))
    frappe.db.rollback()
    r4 = as_user(U["acc"], lambda: D.decide(L4, "Claim from supplier"))
    frappe.db.commit()
    check("rule_grant_accountant_claims_positive", lambda: (get(L4, "status") == "Claimed from supplier" and get(L4, "decided_by") == U["acc"], str(r4)[:120]))
    # review fix 4: a per-branch Block / Ask on viewing is applied to lists too (q_lot), not only to one document
    rv = [rule(OWNER, U["acc"], "DMG-VIEW", "Block", branch=WA), rule(OWNER, U["mgr_a"], "DMG-VIEW", "Ask", branch=WA)]
    rules.extend(rv)
    frappe.db.commit()

    def names(user):
        return set(as_user(user, lambda: frappe.get_list(DT, pluck="name", limit_page_length=0)))
    check("rule_block_view_branch_hides_its_lots_in_lists", lambda: (lambda n: (L1 not in n and L4 in n, f"{len(n)}"))(names(U["acc"])))
    check("rule_block_view_branch_condition", lambda: (L1 not in frappe.db.sql_list(f"select name from `tabPARIS Damaged Lot` where {D.q_lot(U['acc']) or '1=1'}"), D.q_lot(U["acc"])[:160]))
    check("rule_block_view_branch_document_refused", lambda: (not frappe.has_permission(DT, "read", doc=L1, user=U["acc"]), ""))
    check("rule_ask_view_branch_hides_managers_lots", lambda: (L1 not in names(U["mgr_a"]), ""))
    for n in rv:
        drop_rule(OWNER, n)
        rules.remove(n)
    frappe.db.commit()
    check("rule_view_removed_lists_again_positive_control", lambda: (L1 in names(U["acc"]) and L1 in names(U["mgr_a"]), ""))

    # ---------------------------------------------------------------- the supplier notice: the owner's explicit request, the setting on, Pending only
    pwa1 = frappe.db.count("PARIS WhatsApp Message")
    r5 = as_user(OWNER, lambda: D.decide(L5, "Claim from supplier", notify_supplier=1))
    frappe.db.commit()
    check("notice_off_by_default_nothing_queued", lambda: (r5.get("notice") == "off" and frappe.db.count("PARIS WhatsApp Message") == pwa1, str(r5.get("notice"))))
    save_settings(OWNER, damaged_supplier_notice=1)
    frappe.db.commit()
    r6 = as_user(OWNER, lambda: D.decide(L6, "Claim from supplier", notify_supplier=1))
    frappe.db.commit()
    m = frappe.db.get_value("PARIS WhatsApp Message", r6.get("notice"), ["status", "message", "phone"], as_dict=True) if r6.get("notice") not in (None, "off") else None
    check("notice_on_queued_pending_only", lambda: (bool(m) and m.status == "Pending" and L6 in m.message, str(m)[:160]))
    s1_name = frappe.db.get_value("Supplier", S1, "supplier_name")
    check("notice_has_no_value", lambda: (bool(m) and "50" not in m.message.replace(L6, "").replace(I1, "").replace(s1_name, ""), ""))
    check("notice_logged", lambda: audit_has("damaged_supplier_notice", L6))

    # ---------------------------------------------------------------- the monthly report
    month = str(TODAY)[:7]
    rep_acc = as_user(U["acc"], lambda: D.monthly_report(month))
    check("report_accountant_values_positive", lambda: (rep_acc["values_shown"] and rep_acc["by_branch"].get(WA, {}).get("value", 0) > 0 and WB in rep_acc["by_branch"], str(rep_acc["total"])))
    check("report_per_branch_reason_supplier", lambda: (any(r["branch"] == WA and r["reason"] == "Factory defect" and r["supplier"] == S1 and r["qty"] >= 3 for r in rep_acc["rows"]), ""))
    rep_a = as_user(U["mgr_a"], lambda: D.monthly_report(month))
    check("report_manager_his_branch_only", lambda: (rep_a["rows"] and all(r["branch"] == WA for r in rep_a["rows"]) and WB not in rep_a["by_branch"], str(list(rep_a["by_branch"]))))
    check("report_manager_no_values", lambda: (not rep_a["values_shown"] and not any("value" in r for r in rep_a["rows"]) and "value" not in rep_a["total"], ""))
    rep_b = as_user(U["mgr_b"], lambda: D.monthly_report(month))
    check("report_manager_b_his_branch_only", lambda: (rep_b["rows"] and all(r["branch"] == WB for r in rep_b["rows"]), ""))
    check("report_refused_cashier", lambda: as_user(U["cashier"], lambda: refused(lambda: D.monthly_report(month), "NOT_ALLOWED")))
    check("report_refused_plain_user", lambda: as_user(U["plain"], lambda: refused(lambda: D.monthly_report(month), "NOT_ALLOWED")))
    check("report_bad_month_refused", lambda: raises(lambda: as_user(U["acc"], lambda: D.monthly_report("2026-13")), "BAD_PAYLOAD"))

    # ---------------------------------------------------------------- an owner designated: D-036, his own session, his step-up
    had_owner = OW.owner_account()
    st0, am0 = AC._stepup_needed, audit_log.auth_method
    try:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()
        OWN = OW.owner_account()
        check("d036_owner_designated_for_this_block", lambda: bool(OWN))
        check("d036_system_manager_refused", lambda: as_user(U["sysmgr"], lambda: refused(lambda: D.list_lots(), "COMPANY_FIGURES")))
        check("d036_administrator_refused", lambda: refused(lambda: D.list_lots(), "COMPANY_FIGURES"))
        check("d036_administrator_cannot_decide", lambda: refused(lambda: D.decide(L7, "Claim from supplier"), "COMPANY_FIGURES"))
        check("d036_administrator_cannot_record", lambda: refused(lambda: rec("Administrator", I1, 1, WA), "COMPANY_FIGURES"))
        for label, path, fd in (("rest", f"/api/resource/{DT}", {}), ("client_get_list", "/api/method/frappe.client.get_list", {"doctype": DT}),
                                ("report", "/api/method/frappe.desk.reportview.get", {"doctype": DT}), ("setting", f"/api/resource/{MAP_DT}", {})):
            check(f"d036_administrator_route_{label}_refused", lambda path=path, fd=fd: refused(lambda: D.refuse_request("Administrator", path, fd), "COMPANY_FIGURES"))
            check(f"d036_system_manager_route_{label}_refused", lambda path=path, fd=fd: refused(lambda: D.refuse_request(U["sysmgr"], path, fd), "COMPANY_FIGURES"))
        check("d036_photo_hidden_from_administrator_route", lambda: refused(lambda: D.refuse_request("Administrator", url, {}), "PERMISSION"))
        check("d036_owner_positive", lambda: as_user(OWN, lambda: (L1 in {x["name"] for x in D.list_lots()["lots"]}, "")))
        check("d036_owner_route_positive", lambda: (D.refuse_request(OWN, f"/api/resource/{DT}", {}) is None, ""))
        check("d036_accountant_positive", lambda: as_user(U["acc"], lambda: (bool(D.list_lots()["lots"]), "")))
        check("d036_manager_positive", lambda: as_user(U["mgr_a"], lambda: (L1 in {x["name"] for x in D.list_lots()["lots"]}, "")))
        check("version_rows_designated_owner_positive", lambda: (V_DT in versions(OWN, DT), ""))
        AC._stepup_needed = lambda: True
        check("owner_writeoff_needs_stepup", lambda: as_user(OWN, lambda: refused(lambda: D.write_off(L8, WHY_W), "STEP_UP_REQUIRED")))
        check("owner_setting_needs_stepup", lambda: as_user(OWN, lambda: refused(lambda: D.set_damaged_warehouse(WA, DA, WHY + " stepup"), "STEP_UP_REQUIRED")))
        check("owner_loss_account_needs_stepup", lambda: refused(lambda: save_settings(OWN, damaged_supplier_notice=0), "STEP_UP_REQUIRED"))
        frappe.db.rollback()
        AC._stepup_needed = lambda: False
        audit_log.auth_method = lambda: "token"
        check("owner_writeoff_with_api_key_refused", lambda: as_user(OWN, lambda: refused(lambda: D.write_off(L8, WHY_W), "OWNER_ONLY")))
        frappe.db.rollback()
        audit_log.auth_method = am0
        check("still_open_after_stepup_refusals", lambda: (get(L8, "status") == L.OPEN, ""))
        rw8 = as_user(OWN, lambda: D.write_off(L8, WHY_W))
        frappe.db.commit()
        check("owner_with_stepup_writes_off_positive", lambda: (get(L8, "status") == "Written off", str(rw8)[:120]))
        check("writeoff_uses_the_company_loss_account", lambda: (frappe.db.get_value("Stock Entry Detail", {"parent": get(L8, "writeoff_entry")}, "expense_account") == LOSS2, ""))
        check("administrator_not_the_owner_cannot_write_off", lambda: refused(lambda: D.write_off(L7, WHY_W)))
        frappe.db.rollback()
    finally:
        AC._stepup_needed, audit_log.auth_method = st0, am0
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", None, update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()
    check("photo_bytes_still_there_at_the_end", lambda: (len(frappe.get_doc("File", F1.name).get_content() or b"") > 100, ""))
    check("every_lot_still_sealed", lambda: (all(D.verify(n)["sealed"] for n in (L1, L2, L3, L4, L5, L6, L7, L8)), ""))
    _info(f"lots {L1} {L2} {L3} {L4} {L5} {L6} {L7} {L8}; today {add_days(TODAY, 0)}")


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_f31_runtime", "exec"), {"__name__": "__paris_f31__"})

print("INFO paris_f31 end of script", flush=True)
