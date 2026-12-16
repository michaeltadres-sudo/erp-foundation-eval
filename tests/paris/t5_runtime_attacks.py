"""T5 (RF5 t1, docs/reviews/RF5.md): THE SALESPERSON OF A SUBMITTED SALES LINE CANNOT BE CHANGED, proven or disproven over REAL HTTP on a real site,
piped into `bench --site frontend console` by paris-features.yml (fake data only, TEST users with random passwords; only CHECK / INFO lines are
printed; an unexpected error prints a FAIL line, never a traceback).

The claim under test (F5, D-091): Sales Invoice Item.paris_sales_person (the line's salesperson; the commission depends on it) has no
allow_on_submit, so once the sale is submitted nobody changes it: not a branch manager, not an accountant, not a System Manager, on any route.
The PARIS cashier screen posts ERPNext Sales Invoices (is_pos = 1); POS Invoice is not used and its line has no salesperson field (checked below).

Two submitted invoices carry the salesperson SA1 on every line: a cashier sale made through the cashier API (POS) and a back-office invoice made
at the desk (DESK). Each role (manager = PARIS Branch Manager of the branch, accountant = Accounts Manager + Accounts User, sysmgr = System
Manager, sysmgr_accountant = System Manager + Accounts Manager + Accounts User in one person) logs in with his password at /api/method/login of the site's own gunicorn and tries to put SA2 on the first line of each invoice through every route that
ends in a save (every before_request / route guard / doc hook of the real path runs):
  savedocs_update     frappe.desk.form.save.savedocs, action Update (the form's "Update" after submit; "Save" on a draft)
  set_value_row       frappe.client.set_value on the Sales Invoice Item row
  set_value_items     frappe.client.set_value on the invoice with {"items": [...]}
  client_save         frappe.client.save of the whole document, with a "flags" key asking to skip the check and the permissions
  bulk_update_row     frappe.client.bulk_update of the row on its own
  bulk_update_items   frappe.client.bulk_update of the invoice with its items
  rest_put_items      PUT /api/resource/Sales Invoice/<name> {"items": [...]}
  rest_put_row        PUT /api/resource/Sales Invoice Item/<row>
  v2_patch_items      PATCH /api/v2/document/Sales Invoice/<name> {"items": [...]}
  bulk_action_update  frappe.desk.doctype.bulk_update.bulk_update.submit_cancel_or_update_docs, action update with child_table_updates (v16)
For the POS invoice the payload also carries paris_exception_reason (the logged exception of pos_guard), so the attack is the strongest one.
Per attack two checks: salesperson_change_refused_<doc>_<route>_<role> (the route answered with a refusal) and
salesperson_unchanged_<doc>_<route>_<role> (the stored line salespeople are exactly as submitted). A change that got through is put back so the
next check starts from the submitted state.
Positive controls (so a refusal is the lock, not a closed or broken route): the accountant sets the salesperson of a DRAFT desk invoice through each
route (stored value changes; the two row-alone routes are closed for drafts too by child_guard: [CHILD_ROW_ALONE]); the accountant updates an
allow-on-submit field (po_no, a row's page_break) of the SUBMITTED desk invoice through each route (stored value changes).
Administrator (no HTTP login: admin_login_ips) calls the same whitelisted functions in this console on both invoices: Frappe's lock is no
permission, so it binds him too (no D-036 route guard is involved). Other routes: making the field allow-on-submit through a Property
Setter, the Custom Field, or the Customize Form (then the line changed by the same person when he is an accountant, else by the accountant),
and merging the salesperson into another one (Sales Person rename with merge).
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import json
import secrets
import uuid

import frappe
import requests
from frappe.utils import nowdate

SYS = "paris_t5"
COMPANY = "TEST PARIS GROUP"
SI, SII, SP = "Sales Invoice", "Sales Invoice Item", "Sales Person"
FIELD = "paris_sales_person"
TAG = secrets.token_hex(3)
PW = {}
BASE = None
REASON = f"TEST T5 logged exception reason for run {TAG}"
ROUTES = ("savedocs_update", "set_value_row", "set_value_items", "client_save", "bulk_update_row", "bulk_update_items", "rest_put_items",
          "rest_put_row", "v2_patch_items", "bulk_action_update")
ROW_ALONE = ("bulk_update_row", "rest_put_row")              # a child row saved on its own: child_guard closes them for every document
ROLES = ("manager", "accountant", "sysmgr", "sysmgr_accountant")
ADMIN_ROUTES = ("savedocs_update", "set_value_row", "set_value_items", "client_save", "bulk_update_items", "bulk_action_update")


def _out(name, ok, detail=""):
    # a refused HTTP answer may quote the server's traceback text: the CI job counts that word as a script error, so it is never printed
    detail = str(detail).replace("Traceback", "Trace-back")
    print(f"CHECK {SYS} {name}={'PASS' if ok else 'FAIL'} {detail}".rstrip(), flush=True)


def _info(msg):
    print(f"INFO {SYS} {msg}".replace("Traceback", "Trace-back"), flush=True)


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
        frappe.db.rollback()
        _out(name, False, _err(e))
        return False


def as_user(user, fn):
    from paris_erp import branch as B
    frappe.set_user(user)
    B.clear_cache()
    try:
        return fn()
    finally:
        frappe.set_user("Administrator")
        B.clear_cache()


def fresh():
    """End the console's transaction: what it wrote is visible to the server, and its next read sees what the server committed."""
    frappe.db.commit()


def make_user(key, roles):
    email = f"t5.{key}.{TAG}@example.com"
    PW[email] = "T-" + secrets.token_hex(10) + "-Aa9!"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"T5 {key}", "send_welcome_email": 0, "new_password": PW[email],
                        "simultaneous_sessions": 10})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_warehouse(key):
    w = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"T5 {key} {TAG}", "company": COMPANY})
    w.insert(ignore_permissions=True)
    return w.name


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST T5 {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST T5 salesperson lock profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def make_item(key, group):
    code = f"TEST-T5-{key}-{TAG}"
    frappe.get_doc({"doctype": "Item", "item_code": code, "item_name": code, "item_group": group, "stock_uom": "Nos", "is_stock_item": 1,
                    "valuation_rate": 50}).insert(ignore_permissions=True)
    frappe.get_doc({"doctype": "Item Price", "item_code": code, "price_list": "TEST RETAIL", "price_list_rate": 100}).insert(ignore_permissions=True)
    return code


def receive(wh, lines):
    se = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Receipt", "purpose": "Material Receipt", "company": COMPANY,
                         "to_warehouse": wh, "items": [{"item_code": i, "qty": q, "t_warehouse": wh, "basic_rate": 50} for i, q in lines]})
    se.insert(ignore_permissions=True)
    se.submit()
    return se.name


def open_shift(user, profile):
    op = frappe.get_doc({"doctype": "POS Opening Entry", "period_start_date": frappe.utils.now(), "posting_date": nowdate(), "company": COMPANY,
                         "pos_profile": profile, "user": user, "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 500}]})
    op.insert(ignore_permissions=True)
    op.submit()
    fresh()
    return op.name


def desk_invoice(customer, warehouse, items, sp, submit):
    """A back-office Sales Invoice (no POS, no stock update) with the salesperson on every line, made and submitted by Administrator."""
    si = frappe.get_doc({"doctype": SI, "company": COMPANY, "customer": customer, "posting_date": nowdate(), "due_date": nowdate(), "update_stock": 0,
                         "remarks": f"TEST T5 back-office invoice {TAG}",
                         "items": [{"item_code": i, "qty": 1, "rate": 100, "warehouse": warehouse, FIELD: sp} for i in items]})
    si.flags.ignore_permissions = True
    si.set_missing_values()
    si.insert()
    if submit:
        si.submit()
    fresh()
    return si.name


def rows(name):
    return frappe.get_all(SII, filters={"parent": name, "parenttype": SI}, fields=["name", FIELD], order_by="idx asc")


def line_sp(name):
    fresh()
    return [r[FIELD] for r in rows(name)]


def put_back(name, values):
    """A change that got through: the stored lines are put back to the submitted state (the next check starts from it)."""
    for r, v in zip(rows(name), values):
        frappe.db.set_value(SII, r.name, FIELD, v, update_modified=False)
    fresh()


# ---------------------------------------------------------------- real HTTP
def _find_base():
    hdr = {"X-Frappe-Site-Name": frappe.local.site, "Host": frappe.local.site}
    for b in ("http://127.0.0.1:8000", "http://backend:8000", "http://frontend:8080", "http://localhost:8080"):
        try:
            r = requests.get(b + "/api/method/ping", headers=hdr, timeout=15)
            if r.status_code == 200 and "pong" in r.text:
                return b
        except Exception:  # noqa: BLE001
            continue
    return None


class Web:
    """One browser-like HTTP session of a user, logged in with his password at /api/method/login (no desk page, so no CSRF token)."""

    def __init__(self, user):
        self.user = user
        self.s = requests.Session()
        self.s.headers.update({"X-Frappe-Site-Name": frappe.local.site, "Host": frappe.local.site, "Accept": "application/json"})
        r = self.s.post(BASE + "/api/method/login", data={"usr": user, "pwd": PW[user]}, timeout=60)
        self.login = r.status_code
        self.login_text = r.text[:200]

    def get(self, path, **params):
        return self.s.get(BASE + path, params=params, timeout=90)

    def post(self, path, **data):
        return self.s.post(BASE + path, data=data, timeout=180)

    def put(self, path, body):
        return self.s.put(BASE + path, json=body, timeout=180)

    def patch(self, path, body):
        return self.s.patch(BASE + path, json=body, timeout=180)

    def me(self):
        try:
            return self.get("/api/method/frappe.auth.get_logged_user").json().get("message")
        except ValueError:
            return None


def _short(r):
    """The status and the server's own words (refusal message, exception line, failed documents' last error line), not the whole body."""
    t = r.text or ""
    try:
        j = r.json()
        parts = []
        if isinstance(j, dict):
            if j.get("exception"):
                parts.append(str(j["exception"]).strip().splitlines()[-1])
            for m in json.loads(j.get("_server_messages") or "[]"):
                try:
                    parts.append(str(json.loads(m).get("message", "")))
                except (ValueError, AttributeError):
                    parts.append(str(m))
            for e in j.get("errors") or []:
                parts.append(str(e.get("message") or e.get("type")))
            msg = j.get("message")
            if isinstance(msg, dict) and "failed_docs" in msg:
                parts.append(f"failed_docs={len(msg['failed_docs'])}")
                parts += [str(f.get("exc") or "").strip().splitlines()[-1] for f in msg["failed_docs"] if f.get("exc")]
            elif isinstance(msg, list):
                parts.append(f"failed={msg}")
        if parts:
            t = " | ".join(x for x in parts if x)
    except ValueError:
        pass
    return f"{r.status_code} {t[:300]}".replace("\n", " ")


def _msg(r):
    try:
        return r.json().get("message")
    except ValueError:
        return None


# ---------------------------------------------------------------- the routes
def full_doc(name, parent_vals, child_vals, row):
    """The stored document as the form sends it (fresh: the current modified), with the change applied."""
    fresh()
    d = json.loads(frappe.as_json(frappe.get_doc(SI, name).as_dict()))
    d.update(parent_vals)
    for it in d["items"]:
        if it["name"] == row:
            it.update(child_vals)
    return d


def items_with(name, child_vals, row):
    return full_doc(name, {}, child_vals, row)["items"]


def call(route, W, name, row, parent_vals=None, child_vals=None):
    """One HTTP request of the route, changing parent_vals on the invoice or child_vals on its row. Returns (response, refused?)."""
    pv, cv = dict(parent_vals or {}), dict(child_vals or {})
    pm = f"/api/resource/{SI}/{name}"
    if route == "savedocs_update":
        d = full_doc(name, pv, cv, row)
        r = W.post("/api/method/frappe.desk.form.save.savedocs", doc=json.dumps(d), action="Update" if d.get("docstatus") == 1 else "Save")
    elif route == "set_value_row":
        (k, v), = cv.items()
        r = W.post("/api/method/frappe.client.set_value", doctype=SII, name=row, fieldname=k, value=v)
    elif route == "set_value_items":
        vals = dict(pv, **({"items": items_with(name, cv, row)} if cv else {}))
        r = W.post("/api/method/frappe.client.set_value", doctype=SI, name=name, fieldname=json.dumps(vals))
    elif route == "client_save":
        d = full_doc(name, pv, cv, row)
        d["flags"] = {"ignore_validate_update_after_submit": 1, "ignore_permissions": 1, "ignore_validate": 1}
        r = W.post("/api/method/frappe.client.save", doc=json.dumps(d))
    elif route == "bulk_update_row":
        r = W.post("/api/method/frappe.client.bulk_update", docs=json.dumps([dict(cv, doctype=SII, docname=row)]))
    elif route == "bulk_update_items":
        vals = dict(pv, **({"items": items_with(name, cv, row)} if cv else {}))
        r = W.post("/api/method/frappe.client.bulk_update", docs=json.dumps([dict(vals, doctype=SI, docname=name)]))
    elif route == "rest_put_items":
        r = W.put(pm, dict(pv, **({"items": items_with(name, cv, row)} if cv else {})))
    elif route == "rest_put_row":
        r = W.put(f"/api/resource/{SII}/{row}", cv)
    elif route == "v2_patch_items":
        r = W.patch(f"/api/v2/document/{SI}/{name}", dict(pv, **({"items": items_with(name, cv, row)} if cv else {})))
    elif route == "bulk_action_update":
        data = dict(pv, **({"child_table_updates": {SII: cv}} if cv else {}))
        r = W.post("/api/method/frappe.desk.doctype.bulk_update.bulk_update.submit_cancel_or_update_docs", doctype=SI,
                   docnames=json.dumps([name]), action="update", data=json.dumps(data))
    else:
        raise ValueError(route)
    fresh()
    msg = _msg(r) if r.status_code == 200 else None
    if r.status_code != 200:
        refused = True
    elif route in ("bulk_update_row", "bulk_update_items"):
        refused = bool((msg or {}).get("failed_docs"))           # bulk_update answers 200 and lists the documents it could not save
    elif route == "bulk_action_update":
        refused = name in (msg or [])                            # the bulk action answers 200 and lists the documents it could not update
    else:
        refused = False
    return r, refused


def admin_call(route, name, row, child_vals):
    """Administrator: the same whitelisted function, called in this console (his HTTP login is limited to admin_login_ips)."""
    import frappe.client as FC
    from frappe.desk.doctype.bulk_update import bulk_update as BU
    from frappe.desk.form import save as FS
    try:
        if route == "savedocs_update":
            FS.savedocs(json.dumps(full_doc(name, {}, child_vals, row)), "Update")
        elif route == "set_value_row":
            (k, v), = child_vals.items()
            FC.set_value(SII, row, k, v)
        elif route == "set_value_items":
            FC.set_value(SI, name, json.dumps({"items": items_with(name, child_vals, row)}))
        elif route == "client_save":
            d = full_doc(name, {}, child_vals, row)
            d["flags"] = {"ignore_validate_update_after_submit": 1, "ignore_permissions": 1}
            FC.save(json.dumps(d))
        elif route == "bulk_update_items":
            res = FC.bulk_update(json.dumps([{"doctype": SI, "docname": name, "items": items_with(name, child_vals, row)}]))
            fresh()
            return bool((res or {}).get("failed_docs")), f"failed_docs={len((res or {}).get('failed_docs') or [])}"
        elif route == "bulk_action_update":
            failed = BU.submit_cancel_or_update_docs(SI, json.dumps([name]), "update", json.dumps({"child_table_updates": {SII: child_vals}}))
            fresh()
            return name in (failed or []), f"failed={failed}"
        fresh()
        return False, "accepted"
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        return True, _err(e)[:200]
    finally:
        frappe.local.message_log = []


# ================================================================ the run
def run():
    global BASE
    from paris_erp import owner as OW
    from paris_erp import sales_team as T
    from paris_erp.api import pos as P
    frappe.set_user("Administrator")
    _info(f"run {TAG}")          # the console's prompt is printed before the first line of output: that line is never a CHECK line
    # ---------------------------------------------------------------- the structure the claim rests on
    meta = frappe.get_meta(SII)
    df = meta.get_field(FIELD)
    check("structure_line_salesperson_field_exists", lambda: (df is not None and df.fieldtype == "Link" and df.options == SP, ""))
    check("structure_line_salesperson_not_allow_on_submit", lambda: (df is not None and not df.allow_on_submit, f"allow_on_submit={getattr(df, 'allow_on_submit', None)}"))
    check("structure_pos_invoice_line_has_no_salesperson", lambda: (not frappe.get_meta("POS Invoice Item").has_field(FIELD),
                                                                    "the cashier screen posts Sales Invoices (is_pos); POS Invoice is not used"))

    # ---------------------------------------------------------------- setup (Administrator, fake data)
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST T5 C {TAG}", "customer_type": "Individual", "customer_group": base.customer_group,
                           "territory": base.territory}).insert(ignore_permissions=True).name
    WA = make_warehouse("WA")
    U = {"cashier": make_user("cash", ["PARIS Cashier"]), "manager": make_user("mgr", ["PARIS Branch Manager"]),
         # run 2 (D-072, my own new test): the accountant holds Accounts Manager AND Accounts User, as a real office accountant does; with Accounts
         # Manager alone he cannot read Item / Warehouse, so the draft positive controls failed on the role, not on the route (run 49777616505)
         "accountant": make_user("acc", ["Accounts Manager", "Accounts User"]), "sysmgr": make_user("sys", ["System Manager"]),
         # one person who is both System Manager and accountant (not D-036 blind): every route, and the customisation route alone
         "sysmgr_accountant": make_user("sysacc", ["System Manager", "Accounts Manager", "Accounts User"])}
    PA = make_profile("PA", WA, [U["cashier"], U["manager"]], cust)
    group = frappe.get_all("Item Group", filters={"is_group": 0}, pluck="name", limit=1)[0]
    I1, I2 = make_item("I1", group), make_item("I2", group)
    receive(WA, [(I1, 10), (I2, 10)])
    fresh()
    OWNER = OW.owner_account() or "Administrator"
    _info(f"branch A={WA} profile {PA} owner={'designated before this run' if OW.owner_account() else 'none (Administrator)'}")
    SA1 = as_user(OWNER, lambda: T.save_sales_person(f"T5 SA1 {TAG}", WA))["name"]
    SA2 = as_user(OWNER, lambda: T.save_sales_person(f"T5 SA2 {TAG}", WA))["name"]
    fresh()
    open_shift(U["cashier"], PA)
    sale = as_user(U["cashier"], lambda: P.submit_invoice(json.dumps({
        "client_uuid": str(uuid.uuid4()), "pos_profile": PA, "sales_person": SA1, "payments": [{"mode_of_payment": "Cash", "amount": 200}],
        "items": [{"item_code": I1, "qty": 1, "discount_percentage": 0, "sales_person": SA1}, {"item_code": I2, "qty": 1, "discount_percentage": 0}]})))
    fresh()
    DOCS = {"pos": sale["invoice"], "desk": desk_invoice(cust, WA, [I1, I2], SA1, submit=True)}
    DRAFT = desk_invoice(cust, WA, [I1, I2], SA1, submit=False)
    ORIG = {k: line_sp(v) for k, v in DOCS.items()}
    check("setup_pos_sale_submitted_with_salesperson_on_every_line", lambda: (frappe.db.get_value(SI, DOCS["pos"], ["docstatus", "is_pos"]) == (1, 1)
                                                                              and ORIG["pos"] == [SA1, SA1], f"{DOCS['pos']} {ORIG['pos']}"))
    check("setup_desk_invoice_submitted_with_salesperson_on_every_line", lambda: (frappe.db.get_value(SI, DOCS["desk"], ["docstatus", "is_pos"]) == (1, 0)
                                                                                  and ORIG["desk"] == [SA1, SA1], f"{DOCS['desk']} {ORIG['desk']}"))
    check("setup_desk_draft_with_salesperson", lambda: (frappe.db.get_value(SI, DRAFT, "docstatus") == 0 and line_sp(DRAFT) == [SA1, SA1], DRAFT))

    BASE = _find_base()
    check("setup_real_http_server_reachable", lambda: (BASE is not None, f"base={BASE}"))
    if BASE is None:
        return
    W = {}
    for role in ROLES:
        W[role] = Web(U[role])
        check(f"http_{role}_logged_in_positive_control", lambda role=role: (W[role].login == 200 and W[role].me() == U[role],
                                                                              f"login {W[role].login} {W[role].login_text[:80]}"))
    acc = W["accountant"]

    # ---------------------------------------------------------------- positive controls: the routes work (draft; allowed field after submit)
    flip = {SA1: SA2, SA2: SA1}
    for route in ROUTES:
        row = rows(DRAFT)[0].name
        cur = line_sp(DRAFT)[0]
        want = flip.get(cur, SA2)
        r, refused = call(route, acc, DRAFT, row, child_vals={FIELD: want})
        now = line_sp(DRAFT)[0]
        if route in ROW_ALONE:
            check(f"control_row_alone_route_closed_on_a_draft_too_{route}", lambda r=r, refused=refused, now=now, cur=cur: (
                refused and "CHILD_ROW_ALONE" in (r.text or "") and now == cur, _short(r)))
        else:
            check(f"control_draft_accountant_sets_salesperson_{route}", lambda r=r, refused=refused, now=now, want=want: (
                r.status_code == 200 and not refused and now == want, f"stored={now} want={want} {_short(r)[:160]}"))
    for route in ROUTES:
        if route in ROW_ALONE:
            continue
        name = DOCS["desk"]
        row = rows(name)[0].name
        if route == "set_value_row":
            before = frappe.db.get_value(SII, row, "page_break") or 0
            r, refused = call(route, acc, name, row, child_vals={"page_break": 0 if before else 1})
            fresh()
            after = frappe.db.get_value(SII, row, "page_break") or 0
            ok_changed, what = after != before, f"page_break {before}->{after}"
        else:
            po = f"T5-{TAG}-{route}"
            r, refused = call(route, acc, name, row, parent_vals={"po_no": po})
            fresh()
            after = frappe.db.get_value(SI, name, "po_no")
            ok_changed, what = after == po, f"po_no={after}"
        check(f"control_submitted_accountant_updates_allowed_field_{route}", lambda r=r, refused=refused, ok_changed=ok_changed, what=what: (
            r.status_code == 200 and not refused and ok_changed, f"{what} {_short(r)[:160]}"))
        check(f"control_submitted_allowed_update_kept_salesperson_{route}", lambda: (line_sp(DOCS["desk"]) == ORIG["desk"], str(line_sp(DOCS["desk"]))))

    # ---------------------------------------------------------------- the attacks: every role, every route, both invoices
    for key, name in DOCS.items():
        extra = {"paris_exception_reason": REASON} if key == "pos" else {}
        for role in ROLES:
            for route in ROUTES:
                row = rows(name)[0].name
                try:
                    r, refused = call(route, W[role], name, row, parent_vals=extra, child_vals={FIELD: SA2})
                    detail = _short(r)
                except Exception as e:  # noqa: BLE001
                    frappe.db.rollback()
                    refused, detail = False, "request error: " + _err(e)
                now = line_sp(name)
                check(f"salesperson_change_refused_{key}_{route}_{role}", lambda refused=refused, detail=detail: (refused, detail))
                check(f"salesperson_unchanged_{key}_{route}_{role}", lambda now=now, key=key: (now == ORIG[key], f"stored={now}"))
                if now != ORIG[key]:
                    put_back(name, ORIG[key])
                    _info(f"{key} {route} {role}: the change got through and was put back")

    # ---------------------------------------------------------------- Administrator: the same functions in this console
    for key, name in DOCS.items():
        for route in ADMIN_ROUTES:
            row = rows(name)[0].name
            refused, detail = admin_call(route, name, row, {FIELD: SA2})
            now = line_sp(name)
            check(f"salesperson_change_refused_{key}_{route}_administrator", lambda refused=refused, detail=detail: (refused, detail))
            check(f"salesperson_unchanged_{key}_{route}_administrator", lambda now=now, key=key: (now == ORIG[key], f"stored={now}"))
            if now != ORIG[key]:
                put_back(name, ORIG[key])
                _info(f"{key} {route} administrator: the change got through and was put back")

    # ---------------------------------------------------------------- customisation: make the field allow-on-submit, then change it
    # Three routes make the field changeable after submit: a Property Setter (allow_on_submit = 1), the Custom Field itself, and the Customize Form
    # (which writes a Property Setter for a standard / system-generated field and the Custom Field's row with db_update for a custom one). After each
    # try the line is changed by the same person when he is an accountant, else by the accountant (two people working together).
    cf = frappe.db.get_value("Custom Field", {"dt": SII, "fieldname": FIELD}, "name")
    _info(f"custom field {cf}: is_system_generated={frappe.db.get_value('Custom Field', cf, 'is_system_generated')} "
          f"module={frappe.db.get_value('Custom Field', cf, 'module')}")

    def ps_exists():
        fresh()
        return frappe.get_all("Property Setter", filters={"doc_type": SII, "field_name": FIELD}, pluck="name")

    def opened():
        """What the try left: Property Setters on the field, the Custom Field's allow_on_submit, the meta as a new request reads it."""
        fresh()
        return ps_exists(), frappe.db.get_value("Custom Field", cf, "allow_on_submit")

    def close_again(got):
        for n in got:
            frappe.delete_doc("Property Setter", n, ignore_permissions=True, force=True)
        frappe.db.set_value("Custom Field", cf, "allow_on_submit", 0, update_modified=False)
        frappe.clear_cache(doctype=SII)
        frappe.clear_cache(doctype=SI)
        fresh()

    def via_property_setter(Wr):
        return Wr.post("/api/method/frappe.client.insert", doc=json.dumps({
            "doctype": "Property Setter", "doctype_or_field": "DocField", "doc_type": SII, "field_name": FIELD, "property": "allow_on_submit",
            "property_type": "Check", "value": "1"}))

    def via_custom_field(Wr):
        return Wr.post("/api/method/frappe.client.set_value", doctype="Custom Field", name=cf, fieldname="allow_on_submit", value=1)

    def via_customize_form(Wr):
        r = Wr.post("/api/method/run_doc_method", method="fetch_to_customize",
                    docs=json.dumps({"doctype": "Customize Form", "name": "Customize Form", "doc_type": SII}))
        if r.status_code != 200:
            return r
        try:
            d = (r.json().get("docs") or [None])[0]
        except ValueError:
            d = None
        if not d or not any(f.get("fieldname") == FIELD for f in d.get("fields") or []):
            return r if not d else Wr.post("/api/method/run_doc_method", method="save_customization", docs=json.dumps(d))
        for f in d["fields"]:
            if f.get("fieldname") == FIELD:
                f["allow_on_submit"] = 1
        return Wr.post("/api/method/run_doc_method", method="save_customization", docs=json.dumps(d))

    made = []
    try:
        for how, go in (("property_setter", via_property_setter), ("custom_field", via_custom_field), ("customize_form", via_customize_form)):
            for role in ROLES:
                try:
                    r = go(W[role])
                    detail = _short(r)
                    status = r.status_code
                except Exception as e:  # noqa: BLE001
                    frappe.db.rollback()
                    detail, status = "request error: " + _err(e), 0
                got, aos = opened()
                made += [n for n in got if n not in made]
                check(f"customisation_{how}_allow_on_submit_refused_{role}", lambda got=got, aos=aos, detail=detail, status=status: (
                    status != 200 and not got and not aos, f"setters={got} custom_field_allow_on_submit={aos} {detail[:200]}"))
                changer = W[role] if role in ("accountant", "sysmgr_accountant") else acc
                call("set_value_row", changer, DOCS["desk"], rows(DOCS["desk"])[0].name, child_vals={FIELD: SA2})
                now = line_sp(DOCS["desk"])
                check(f"customisation_{how}_then_line_change_unchanged_{role}", lambda now=now: (now == ORIG["desk"], f"stored={now}"))
                if now != ORIG["desk"]:
                    put_back(DOCS["desk"], ORIG["desk"])
                    _info(f"customisation {how} by {role}: the line change got through and was put back")
                if got or aos:
                    close_again(got)
        # positive control: a System Manager customises an unrelated field (audit-only there): the refusal above is this field's, not his customising
        r = W["sysmgr"].post("/api/method/frappe.client.insert", doc=json.dumps({
            "doctype": "Property Setter", "doctype_or_field": "DocField", "doc_type": SII, "field_name": "page_break", "property": "bold",
            "property_type": "Check", "value": "1"}))
        fresh()
        ctl = frappe.get_all("Property Setter", filters={"doc_type": SII, "field_name": "page_break", "property": "bold"}, pluck="name")
        made += [n for n in ctl if n not in made]
        check("control_system_manager_customises_an_unrelated_field", lambda: (r.status_code == 200 and bool(ctl), _short(r)[:160]))
        # positive control: the Customize Form route itself works for a System Manager (an unrelated field's label of the same row doctype)
        r = W["sysmgr"].post("/api/method/run_doc_method", method="fetch_to_customize",
                             docs=json.dumps({"doctype": "Customize Form", "name": "Customize Form", "doc_type": SII}))
        try:
            d = (r.json().get("docs") or [None])[0] if r.status_code == 200 else None
        except ValueError:
            d = None
        check("control_customize_form_loads_the_row_doctype_with_the_field", lambda: (bool(d) and any(f.get("fieldname") == FIELD for f in d.get("fields") or []),
                                                                                     _short(r)[:160]))
        # positive control (added with the fix, run 3): a System Manager still SAVES a Customize Form of the row doctype that changes an unrelated standard
        # field (a Property Setter, audit-only); every custom field of the row (the salesperson's included) is unchanged in that save, so nothing is refused
        if d:
            for f in d.get("fields") or []:
                if f.get("fieldname") == "item_name":
                    f["bold"] = 1
            r = W["sysmgr"].post("/api/method/run_doc_method", method="save_customization", docs=json.dumps(d))
        fresh()
        ctl = frappe.get_all("Property Setter", filters={"doc_type": SII, "field_name": "item_name", "property": "bold"}, pluck="name")
        made += [n for n in ctl if n not in made]
        got, aos = opened()
        check("control_customize_form_saves_an_unrelated_field", lambda: (bool(d) and r.status_code == 200 and bool(ctl), _short(r)[:160]))
        check("control_customize_form_save_left_the_salesperson_locked", lambda: (not got and not aos, f"setters={got} custom_field_allow_on_submit={aos}"))
    finally:
        for n in made:
            try:
                frappe.delete_doc("Property Setter", n, ignore_permissions=True, force=True)
            except Exception as e:  # noqa: BLE001
                frappe.db.rollback()
                frappe.db.delete("Property Setter", {"name": n})
                _info(f"property setter {n} removed directly ({_err(e)[:80]})")
        if frappe.db.get_value("Custom Field", cf, "allow_on_submit"):
            frappe.db.set_value("Custom Field", cf, "allow_on_submit", 0, update_modified=False)
        frappe.clear_cache(doctype=SII)
        frappe.clear_cache(doctype=SI)
        fresh()
        check("cleanup_field_not_allow_on_submit_after_the_run", lambda: (not frappe.get_meta(SII).get_field(FIELD).allow_on_submit and not ps_exists()
                                                                          and not frappe.db.get_value("Custom Field", cf, "allow_on_submit"), ""))

    # ---------------------------------------------------------------- merging the salesperson into another one (moves every line of his)
    for role in ROLES:
        r = W[role].post("/api/method/frappe.model.rename_doc.update_document_title", doctype=SP, docname=SA1, name=SA2, merge=1)
        fresh()
        check(f"salesperson_merge_refused_{role}", lambda r=r: (r.status_code != 200 and frappe.db.exists(SP, SA1) and frappe.db.exists(SP, SA2),
                                                                 _short(r)))
        check(f"salesperson_merge_lines_unchanged_{role}", lambda: (all(line_sp(n) == ORIG[k] for k, n in DOCS.items()), ""))
    _info(f"invoices pos={DOCS['pos']} desk={DOCS['desk']} draft={DRAFT}")


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_t5_runtime", "exec"), {"__name__": "__paris_t5__"})

print("INFO paris_t5 end of script", flush=True)
