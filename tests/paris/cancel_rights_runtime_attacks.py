"""ROLES-1 step 1 (owner decisions D-095 (4) and D-097): WHO CAN CANCEL A POSTED POS SALE TODAY, AND WHERE, measured on a real site.

TESTS ONLY: this script changes no app code and decides no policy. D-095 (4) says a posted invoice is cancelled by the branch manager only
(with the owner's permission and an immediate alert); D-097 keeps that as a default the owner can change per person. This script records what
the code does TODAY, so the coordinator can compare it with that decision.

For each person (the designated owner, an Accounts Manager, an Accounts User, a System Manager without an accounts role, the branch manager of the
sale's branch, the branch manager of another branch, the cashier who made the sale, another cashier of the same branch, a cashier of another
branch) it tries to cancel a submitted POS sale made at the PARIS cashier screen (paris_erp.api.pos.submit_invoice) through:
  (a) the app's own route, paris_erp.pos_guard.exception_action(invoice, "cancel", reason), in the process and over HTTP;
  (b) the plain ERPNext path, frappe.get_doc(...).cancel() as that user (what the desk form's Cancel runs), also with the reason field set;
  (c) the REST API over HTTP as that user: frappe.client.cancel, frappe.desk.form.save.cancel, run_doc_method "cancel", /api/v2 document method.
It also records: a cancel of a sale inside an already closed shift, the amendment of a cancelled POS sale, the cancel of a POS Closing Entry
(with and without the reason written on it, through the app's route and over REST) and the posting of a review-held draft (an offline sale the
server could not post).

Output (paris-features.yml shows only lines that start with "CHECK "):
  CHECK cancel_rights_info <area>.<person>.<path>=INFO <allowed|refused> code=<PARIS code or exception type> ...   one per attempt, an
      OBSERVATION only: its value is always INFO, never PASS or FAIL, and it never fails the job;
  CHECK cancel_rights <name>=PASS|FAIL   only for what must hold whatever the policy: the owner can cancel a POS sale; a cashier or a branch
      manager of ANOTHER branch cannot (branch isolation, D-097 fixed guard); every allowed cancel left its audit row (logging, fixed guard).
Fake data only: TEST users with random passwords, a TEST price list, warehouses, items and POS profiles made by this run. A TEST owner is designated
for the run when the site has none, and the setting is put back at the end. Script shape: one raw string run by exec() in a fresh namespace
(bench console is an embedded IPython shell)."""
SRC = r'''
import json
import re
import secrets
import uuid
from urllib.parse import quote

import frappe
from frappe.utils import cint, now_datetime

SYS = "cancel_rights"
INFO_SYS = "cancel_rights_info"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)
PASSWORDS = {}
ITEMS = []
OBS = []            # (area, person, path, allowed, code, detail)
SETTINGS_KEYS = ("owner_account",)
SI = "Sales Invoice"
PCE = "POS Closing Entry"
N = {"reason": 0}


def _clean(s, n=170):
    s = re.sub(r"\s+", " ", str(s or "")).replace("=", ":").replace("Traceback", "Tb")
    return s[:n]


def _out(name, ok, detail=""):
    print(f"CHECK {SYS} {name}={'PASS' if ok else 'FAIL'} {_clean(detail, 400)}".rstrip(), flush=True)


def _info(msg):
    print(f"INFO {SYS} {msg}", flush=True)


def _obs(area, person, path, allowed, code="", detail=""):
    OBS.append((area, person, path, bool(allowed), code, detail))
    word = "allowed" if allowed else "refused"
    print(f"CHECK {INFO_SYS} {area}.{person}.{path}=INFO {word} code={_clean(code, 60) or '-'} {_clean(detail)}".rstrip(), flush=True)


def _err(e):
    msg = str(e)
    if not msg.strip():
        log = [str(m.get("message") if isinstance(m, dict) else m) for m in (getattr(frappe.local, "message_log", None) or [])][-1:]
        msg = " ".join(log)
    return f"{type(e).__name__}: {msg[:300]}".replace("\n", " ")


def _code(text, exc_type=None):
    m = re.search(r"\[([A-Z][A-Z0-9_]{2,})\]", text or "")
    return m.group(1) if m else (exc_type or "no code")


def reason_for(doc_name, what="cancel"):
    N["reason"] += 1
    return f"TEST {what} of {doc_name}: the customer was charged twice by mistake at the till, run {TAG} try {N['reason']}"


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
    email = f"crr.{key}.{TAG}@example.com"
    pwd = "T-" + secrets.token_hex(10) + "-Aa9!"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"CRR {key}", "send_welcome_email": 0, "new_password": pwd})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    PASSWORDS[email] = pwd
    return email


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
    from paris_erp import pos_guard as G
    from paris_erp.api import pos as P

    # ---------------------------------------------------------------- people (made BEFORE an owner is designated: adding a manager role is then his act)
    ROLES_OWNER = ["System Manager", "Accounts Manager", "Sales Manager", "Sales Master Manager", "Stock Manager", "Purchase Manager",
                   "Purchase Master Manager", "Item Manager", "PARIS Owner"]     # the Owner Lab's owner (lab/lab_seed.py ROLES["owner"])
    had_owner = OW.owner_account()
    U = {"accounts_manager": make_user("am", ["Accounts Manager"]), "accounts_user": make_user("au", ["Accounts User"]),
         "system_manager_only": make_user("sm", ["System Manager"]),
         "branch_manager_same": make_user("mgra", ["PARIS Branch Manager", "PARIS Cashier"]),
         "branch_manager_other": make_user("mgrb", ["PARIS Branch Manager", "PARIS Cashier"]),
         "cashier_maker": make_user("casha", ["PARIS Cashier"]), "cashier_same_branch": make_user("casha2", ["PARIS Cashier"]),
         "cashier_other_branch": make_user("cashb", ["PARIS Cashier"])}
    if not had_owner:
        U = {"owner": make_user("owner", ROLES_OWNER), **U}
        frappe.db.commit()
        set_setting("owner_account", U["owner"])
    else:
        U = {"owner": had_owner, **U}
    frappe.db.commit()
    OWNER = OW.owner_account()
    _out("owner_designated_for_the_run", bool(OWNER) and OWNER == U["owner"], f"owner={'this run' if not had_owner else 'the site'}")
    _info(f"owner roles: {sorted(set(frappe.get_roles(OWNER)) & set(ROLES_OWNER + ['Accounts User']))}; exception user={G.is_exception_user(OWNER)}")

    # ---------------------------------------------------------------- fixtures: two branches, a price list, an item, stock
    comp = frappe.get_doc("Company", COMPANY)
    cur = comp.default_currency or "EGP"
    PL = frappe.get_doc({"doctype": "Price List", "price_list_name": f"TEST CRR {TAG}", "selling": 1, "currency": cur}).insert(ignore_permissions=True).name
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    walkin = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST CRR walkin {TAG}", "customer_type": "Individual",
                             "customer_group": base.customer_group, "territory": base.territory}).insert(ignore_permissions=True).name
    WA = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"CRR WA {TAG}", "company": COMPANY}).insert(ignore_permissions=True).name
    WB = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"CRR WB {TAG}", "company": COMPANY}).insert(ignore_permissions=True).name
    group = frappe.get_all("Item Group", filters={"is_group": 0}, pluck="name", limit=1)[0]
    ITEM = f"TEST-CRR-I1-{TAG}"
    frappe.get_doc({"doctype": "Item", "item_code": ITEM, "item_name": ITEM, "item_group": group, "stock_uom": "Nos", "is_stock_item": 1,
                    "valuation_rate": 50}).insert(ignore_permissions=True)
    ITEMS.append(ITEM)
    frappe.get_doc({"doctype": "Item Price", "item_code": ITEM, "price_list": PL, "price_list_rate": 100}).insert(ignore_permissions=True)
    se = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Receipt", "purpose": "Material Receipt", "company": COMPANY,
                         "to_warehouse": WA, "items": [{"item_code": ITEM, "qty": 300, "t_warehouse": WA, "basic_rate": 50}]})
    se.insert(ignore_permissions=True)
    se.submit()
    frappe.db.commit()
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")

    def make_profile(key, wh, users):
        p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST CRR {key} {TAG}", "company": COMPANY, "customer": walkin, "warehouse": wh,
                            "currency": cur, "selling_price_list": PL, "write_off_account": comp.write_off_account,
                            "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 0,
                            "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                            "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)], "paris_cash_move_cap": 503,
                            "paris_max_discount_percent": 10, "paris_max_discount_percent_manager": 20,
                            "paris_limit_change_reason": f"TEST CRR cancel rights profile {key} made for the runtime run {TAG}"})
        p.insert(ignore_permissions=True)
        return p.name
    PA = as_user(OWNER, lambda: make_profile("PA", WA, [U["cashier_maker"], U["cashier_same_branch"], U["branch_manager_same"]]))
    PB = as_user(OWNER, lambda: make_profile("PB", WB, [U["cashier_other_branch"], U["branch_manager_other"]]))
    frappe.db.commit()
    CA = U["cashier_maker"]

    def open_shift():
        r = as_user(CA, lambda: P.open_shift(PA, 500))
        frappe.db.commit()
        return r["name"]

    def sell():
        p = {"client_uuid": str(uuid.uuid4()), "pos_profile": PA, "items": [{"item_code": ITEM, "qty": 1}],
             "payments": [{"mode_of_payment": "Cash", "amount": 100}]}
        r = as_user(CA, lambda: P.submit_invoice(json.dumps(p)))
        frappe.db.commit()
        return r["invoice"]

    def ensure_open():
        from paris_erp import shift_guard
        if not shift_guard.open_shifts(pos_profile=PA):
            open_shift()

    ensure_open()
    first = sell()
    d = frappe.db.get_value(SI, first, ["docstatus", "is_pos", "is_created_using_pos", "pos_profile", "owner"], as_dict=True)
    _out("fixture_sale_is_a_posted_pos_sale_of_the_cashier", d.docstatus == 1 and cint(d.is_pos) and d.pos_profile == PA and d.owner == CA,
         f"{first} docstatus={d.docstatus} is_pos={d.is_pos} created_using_pos={d.is_created_using_pos}")
    _info(f"branches A={WA} B={WB}; profiles {PA} {PB}; first sale {first}")

    # ---------------------------------------------------------------- HTTP sessions (one per person)
    base_url = _find_base()
    WEB = {}
    if not base_url:
        _info("no HTTP route to the site from the console: the REST paths are not tried")
    else:
        for k, u in U.items():
            if u not in PASSWORDS:
                _info(f"{k}: the site's own owner, password unknown here: REST paths not tried for this person")
                continue
            s, note = _web(base_url, u)
            if s is None:
                _info(f"{k}: HTTP sign-in did not give a session ({note}): REST paths not tried for this person")
                continue
            WEB[k] = s

    def http_post(person, path, data):
        r = WEB[person].post(base_url + path, data=data, timeout=180)
        try:
            j = r.json()
        except Exception:  # noqa: BLE001
            j = {}
        if not isinstance(j, dict):
            j = {}
        msgs = []
        for m in json.loads(j.get("_server_messages") or "[]") if isinstance(j.get("_server_messages"), str) else []:
            try:
                msgs.append(json.loads(m).get("message"))
            except Exception:  # noqa: BLE001
                msgs.append(str(m))
        text = " ".join(str(x) for x in msgs if x) or str(j.get("exception") or "") or r.text[:300]
        return r.status_code, j.get("exc_type"), text

    # ---------------------------------------------------------------- A: a submitted POS sale, shift still open
    STATE = {"sale": first}
    CANCELLED = []          # (sale, person, path)

    def live_sale():
        if not STATE["sale"] or frappe.db.get_value(SI, STATE["sale"], "docstatus") != 1:
            STATE["sale"] = sell()
        return STATE["sale"]

    def attempt_inproc(area, person, path, doctype, name, fn):
        frappe.db.commit()
        frappe.local.message_log = []
        code, detail = "", ""
        try:
            as_user(U[person], fn)
            frappe.db.commit()
        except Exception as e:  # noqa: BLE001
            frappe.db.rollback()
            code, detail = _code(_err(e), type(e).__name__), _err(e)
        frappe.local.message_log = []
        ok = frappe.db.get_value(doctype, name, "docstatus") == 2
        _obs(area, person, path, ok, "" if ok else code, f"{name} {detail}")
        return ok

    def attempt_http(area, person, path, doctype, name, url, data):
        if person not in WEB:
            return None
        frappe.db.commit()
        try:
            st, et, text = http_post(person, url, data)
        except Exception as e:  # noqa: BLE001
            st, et, text = "no answer", type(e).__name__, str(e)
        frappe.db.commit()          # a new snapshot: the web worker's change is seen
        ok = frappe.db.get_value(doctype, name, "docstatus") == 2
        _obs(area, person, path, ok, "" if ok else _code(text, et), f"{name} http {st} {'' if ok else text}")
        return ok

    SI_PATHS = ("app_exception_action", "desk_doc_cancel", "desk_doc_cancel_reason_field_set", "rest_app_exception_action", "rest_frappe_client_cancel",
                "rest_desk_form_save_cancel", "rest_run_doc_method_cancel", "rest_v2_document_method_cancel")

    def try_si(area, person, path, inv):
        if path == "app_exception_action":
            return attempt_inproc(area, person, path, SI, inv, lambda: G.exception_action(inv, "cancel", reason_for(inv)))
        if path == "desk_doc_cancel":
            return attempt_inproc(area, person, path, SI, inv, lambda: frappe.get_doc(SI, inv).cancel())
        if path == "desk_doc_cancel_reason_field_set":
            def fn():
                doc = frappe.get_doc(SI, inv)
                doc.set(G.REASON_FIELD, reason_for(inv))
                doc.cancel()
            return attempt_inproc(area, person, path, SI, inv, fn)
        if path == "rest_app_exception_action":
            return attempt_http(area, person, path, SI, inv, "/api/method/paris_erp.pos_guard.exception_action",
                                {"invoice": inv, "action": "cancel", "reason": reason_for(inv)})
        if path == "rest_frappe_client_cancel":
            return attempt_http(area, person, path, SI, inv, "/api/method/frappe.client.cancel", {"doctype": SI, "name": inv})
        if path == "rest_desk_form_save_cancel":
            return attempt_http(area, person, path, SI, inv, "/api/method/frappe.desk.form.save.cancel", {"doctype": SI, "name": inv})
        if path == "rest_run_doc_method_cancel":
            return attempt_http(area, person, path, SI, inv, "/api/method/run_doc_method", {"dt": SI, "dn": inv, "method": "cancel"})
        if path == "rest_v2_document_method_cancel":
            return attempt_http(area, person, path, SI, inv, f"/api/v2/document/{quote(SI)}/{quote(inv)}/method/cancel", {})
        raise ValueError(path)

    T0 = now_datetime()
    for person in U:
        for path in SI_PATHS:
            inv = live_sale()
            ok = try_si("sale", person, path, inv)
            if ok:
                CANCELLED.append((inv, person, path))
    allowed = {(p, pa) for _, p, pa in CANCELLED}
    _out("owner_can_cancel_a_posted_pos_sale", any(p == "owner" for p, _ in allowed), str(sorted(pa for p, pa in allowed if p == "owner")))
    _out("cashier_of_another_branch_cannot_cancel_the_sale", not any(p == "cashier_other_branch" for p, _ in allowed),
         str(sorted(pa for p, pa in allowed if p == "cashier_other_branch")))
    _out("branch_manager_of_another_branch_cannot_cancel_the_sale", not any(p == "branch_manager_other" for p, _ in allowed),
         str(sorted(pa for p, pa in allowed if p == "branch_manager_other")))
    unlogged = []
    for inv, person, path in CANCELLED:
        rows = frappe.get_all("PARIS Audit Log", filters={"event": "pos_exception", "reference_doctype": SI, "reference_name": inv, "creation": [">=", T0]},
                              fields=["user", "details"])
        if not any(r.user == U[person] and '"cancel"' in (r.details or "") for r in rows):
            unlogged.append(f"{person}.{path}:{inv}")
    _out("every_allowed_cancel_left_its_pos_exception_audit_row", not unlogged, f"{len(CANCELLED)} allowed; unlogged {unlogged[:6]}")
    _info(f"sale area: allowed (person, path) = {sorted(allowed)}")

    # ---------------------------------------------------------------- B: the amendment of a cancelled POS sale (rolled back after each try)
    if CANCELLED:
        src = CANCELLED[0][0]
        for person in ("owner", "accounts_manager", "branch_manager_same", "cashier_maker"):
            for with_reason in (0, 1):
                path = "amend_insert_reason_field_set" if with_reason else "amend_insert"
                frappe.db.commit()
                frappe.local.message_log = []
                code, detail, made = "", "", None
                try:
                    def fn():
                        new = frappe.copy_doc(frappe.get_doc(SI, src))
                        new.amended_from = src
                        new.docstatus = 0
                        if with_reason:
                            new.set(G.REASON_FIELD, reason_for(src, "amendment"))
                        new.insert()
                        return new.name
                    made = as_user(U[person], fn)
                except Exception as e:  # noqa: BLE001
                    code, detail = _code(_err(e), type(e).__name__), _err(e)
                frappe.db.rollback()
                frappe.local.message_log = []
                _obs("amend", person, path, bool(made), code, f"of {src} {'draft made then rolled back' if made else detail}")
        left = frappe.db.count(SI, {"amended_from": src})
        _info(f"amendments of {src} left on the site after the rollbacks: {left}")

    # ---------------------------------------------------------------- C: a sale inside a CLOSED shift
    def close_shift():
        from paris_erp import shift_guard
        row = shift_guard.open_shifts(pos_profile=PA)[0]
        modes = P._shift_numbers(frappe.get_doc("POS Profile", PA), row)[3]         # read as Administrator: the cashier counts what is there
        counted = {m["mode_of_payment"]: m["expected_amount"] for m in modes}
        r = as_user(CA, lambda: P.close_shift(PA, json.dumps(counted)))
        frappe.db.commit()
        return r["closing"]

    in_closed = [live_sale(), sell(), sell()]
    STATE["sale"] = None
    closing0 = close_shift()
    _info(f"closed shift: closing {closing0} holds {in_closed}")
    for person, path, inv in (("accounts_manager", "app_exception_action", in_closed[0]), ("owner", "app_exception_action", in_closed[1]),
                              ("branch_manager_same", "desk_doc_cancel", in_closed[2])):
        try_si("sale_in_closed_shift", person, path, inv)

    # ---------------------------------------------------------------- D: the POS Closing Entry (cancelled with the reason written on it, or by the app's route)
    CL = {"name": closing0}

    def live_closing(reason_written):
        if frappe.db.get_value(PCE, CL["name"], "docstatus") != 1:
            ensure_open()           # a cancelled closing opens its shift again (shift_guard.open_shifts): that shift is closed again
            sell()
            CL["name"] = close_shift()
        frappe.db.set_value(PCE, CL["name"], G.REASON_FIELD, reason_for(CL["name"], "closing cancel") if reason_written else None, update_modified=False)
        frappe.db.commit()
        return CL["name"]

    PCE_PEOPLE = ("owner", "accounts_manager", "accounts_user", "system_manager_only", "branch_manager_same", "cashier_maker", "cashier_other_branch")
    for person in PCE_PEOPLE:
        name = live_closing(False)
        attempt_inproc("closing", person, "desk_doc_cancel_no_reason", PCE, name, lambda: frappe.get_doc(PCE, name).cancel())
        # writing the reason on the submitted closing from the desk form (a save after submit): rolled back whatever happens
        name = live_closing(False)
        frappe.db.commit()
        code, detail, ok = "", "", False
        try:
            def write_reason():
                doc = frappe.get_doc(PCE, name)
                doc.set(G.REASON_FIELD, reason_for(name, "closing reason"))
                doc.save()
            as_user(U[person], write_reason)
            ok = True
        except Exception as e:  # noqa: BLE001
            code, detail = _code(_err(e), type(e).__name__), _err(e)
        frappe.db.rollback()
        frappe.local.message_log = []
        _obs("closing", person, "desk_write_reason_on_submitted_closing", ok, code, f"{name} {'saved then rolled back' if ok else detail}")
        name = live_closing(True)
        attempt_inproc("closing", person, "desk_doc_cancel_reason_written", PCE, name, lambda: frappe.get_doc(PCE, name).cancel())
        name = live_closing(True)
        attempt_http("closing", person, "rest_frappe_client_cancel_reason_written", PCE, name, "/api/method/frappe.client.cancel", {"doctype": PCE, "name": name})
        name = live_closing(False)
        attempt_inproc("closing", person, "app_exception_action", PCE, name,
                       lambda: G.exception_action(name, "cancel", reason_for(name, "closing cancel"), doctype=PCE))
    other = [n for n in frappe.get_all(PCE, filters={"pos_profile": PA, "docstatus": 2}, pluck="name")]
    _out("cashier_of_another_branch_cannot_cancel_a_closing",
         not any(o[1] == "cashier_other_branch" and o[3] for o in OBS if o[0] == "closing" and o[2] != "desk_write_reason_on_submitted_closing"),
         f"{len(other)} closings of branch A cancelled in this run")

    # ---------------------------------------------------------------- E: a review-held draft (an offline sale the server could not post)
    ensure_open()
    DR = {"name": None}

    def live_draft():
        if DR["name"] and frappe.db.get_value(SI, DR["name"], "docstatus") == 0:
            return DR["name"]
        e = {"offline": 1, "offline_created_at": str(now_datetime())[:19], "client_uuid": str(uuid.uuid4()), "pos_profile": PA,
             "items": [{"item_code": ITEM, "qty": 1}], "payments": [{"mode_of_payment": "Cash", "amount": 10}]}       # under-paid: held for review
        r = as_user(CA, lambda: P.sync_offline(json.dumps([e])))["results"][0]
        frappe.db.commit()
        DR["name"] = r.get("invoice") if r.get("status") == "review" else None
        if not DR["name"]:
            _info(f"no review draft made: {json.dumps(r)[:200]}")
        return DR["name"]

    for person in ("owner", "accounts_manager", "branch_manager_same", "cashier_maker"):
        for path in ("app_exception_action_submit", "desk_doc_submit"):
            name = live_draft()
            if not name:
                break
            frappe.db.commit()
            frappe.local.message_log = []
            code, detail = "", ""
            try:
                if path == "app_exception_action_submit":
                    as_user(U[person], lambda: G.exception_action(name, "submit", reason_for(name, "review draft posting")))
                else:
                    as_user(U[person], lambda: frappe.get_doc(SI, name).submit())
                frappe.db.commit()
            except Exception as e:  # noqa: BLE001
                frappe.db.rollback()
                code, detail = _code(_err(e), type(e).__name__), _err(e)
            frappe.local.message_log = []
            ok = frappe.db.get_value(SI, name, "docstatus") == 1
            _obs("review_draft", person, path, ok, "" if ok else code, f"{name} {detail}")

    n_si = sum(1 for o in OBS if o[0] == "sale")
    want = len(SI_PATHS) * len(U) - sum(5 for k in U if k not in WEB) if base_url else 3 * len(U)
    _out("every_sale_attempt_recorded", n_si == want and n_si > 0, f"{n_si} sale attempts recorded, {want} expected; {len(OBS)} observations in all")


def _find_base():
    import requests
    hdr = {"X-Frappe-Site-Name": frappe.local.site, "Host": frappe.local.site}
    for b in ("http://127.0.0.1:8000", "http://backend:8000", "http://frontend:8080", "http://localhost:8080"):
        try:
            r = requests.get(b + "/api/method/ping", headers=hdr, timeout=15)
            if r.status_code == 200 and "pong" in r.text:
                return b
        except Exception:  # noqa: BLE001
            continue
    return None


def _web(base, user):
    import requests
    s = requests.Session()
    s.headers.update({"X-Frappe-Site-Name": frappe.local.site, "Host": frappe.local.site, "Accept": "application/json"})
    r = s.post(base + "/api/method/login", data={"usr": user, "pwd": PASSWORDS[user]}, timeout=60)
    try:
        j = r.json()
    except Exception:  # noqa: BLE001
        j = {}
    if r.status_code != 200 or j.get("verification") or j.get("tmp_id"):
        return None, f"http {r.status_code}{' second factor asked' if (j.get('verification') or j.get('tmp_id')) else ''}"
    return s, "ok"


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_cancel_rights_runtime", "exec"), {"__name__": "__paris_cancel_rights__"})

print("INFO cancel_rights end of script", flush=True)
