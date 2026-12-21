"""T29 (RF29 t1, docs/reviews/RF29.md): FOUR EYES THROUGH THE OWNER APPROVALS INBOX, proven or disproven by real tests on a real site, piped into
`bench --site frontend console` by paris-features.yml (fake data only, TEST users with random passwords; only CHECK / INFO lines are printed; an
unexpected error prints a FAIL line, never a traceback).

The claim under test: a person the owner granted APR-VIEW + APR-DECIDE (D-097) cannot approve, through the inbox, an item he created himself, for
every document source of the inbox (refund, cash move, expense, purchase order, discount ask). The inbox never decides by itself: it calls the
document's OWN approve method as the person who tapped (approvals._run), so four eyes is each source's own rule.

Method, per source, over REAL HTTP (as f29g / f25g: POST /api/method/login with the test user's password to the site's own gunicorn, then
POST /api/method/paris_erp.approvals.decide as a browser would; every before_request / route guard / has_permission of the real path runs):
- two delegates D1 and D2 with the SAME roles and the SAME owner's grants (APR-VIEW, APR-DECIDE and the source's own approve right where it has
  one): two branch managers of branch A (listed on a TEST POS Profile of A) for cash moves, expenses and discount asks; two office accountants
  (System Manager + Accounts Manager: the only non-owner people who can both read a refund and decide it) for refunds; two office buyers
  (Purchase Manager + Accounts Manager; D-057 RA-15 never gives a branch manager Purchase Manager) for purchase orders;
- D1 creates the item himself (the inbox's own "who asked" field of that source names him);
- positive control first: the item is listed in D1's inbox over HTTP with its approve button (so a refusal is not the inbox hiding it);
- delegate_cannot_approve_his_own_<source>: D1 approves it through the inbox: refused with the source's own four-eyes refusal;
- own_<source>_left_unchanged_after_the_refusal: the item is still waiting, nobody is recorded as approver, no inbox decision row;
- other_delegate_may_approve_<source> (positive control): D2 approves the SAME item through the inbox and it is approved, by D2.
A source not installed on this branch (its module / doctype lives on another paris-f-* branch) is skipped with an INFO "NOT TESTED" line, never
a PASS; once the branches are merged the same checks run. Setup of an installed source that cannot be made is a FAIL (setup_<source>).
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import json
import re
import secrets
import struct
import zlib

import frappe
import requests
from frappe.utils import now_datetime

SYS = "paris_t29"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)
PW = {}
BASE = None
DECISION = "approval_inbox_decision"
PR_DT = "PARIS Permission Rule"
SOURCES = ("refund", "cash_move", "expense", "purchase_order", "discount")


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
    email = f"t29.{key}.{TAG}@example.com"
    PW[email] = "T-" + secrets.token_hex(10) + "-Aa9!"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"T29 {key}", "send_welcome_email": 0, "new_password": PW[email],
                        "simultaneous_sessions": 10})
    for r in roles:
        if frappe.db.exists("Role", r):
            u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


# generous caps where the fields exist (F37 adds the amount caps): the discount ask below is within a manager's cap
C_PETTY = {}          # D-072 reason (PILOT-GATE F12): profile key -> its petty cash account
CAPS = {"paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_max_invoice_discount_percent": 10,
        "paris_max_invoice_discount_percent_manager": 20, "paris_max_discount_amount_line": 15, "paris_max_discount_amount_line_manager": 60,
        "paris_max_discount_amount_invoice": 40, "paris_max_discount_amount_invoice_manager": 150, "paris_cash_move_cap": 503}


def make_profile(key, warehouse, users, customer, cash):
    comp = frappe.get_doc("Company", COMPANY)
    meta = frappe.get_meta("POS Profile")
    d = {"doctype": "POS Profile", "__newname": f"TEST T29 {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
         "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
         "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
         "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
         # D-072 reason (PILOT-GATE F12): branch expenses are paid from the petty cash account, never the drawer (C.petty: own ledger account)
         "paris_petty_cash_account": C_PETTY.get(key),
         "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
         "paris_limit_change_reason": f"TEST T29 four eyes profile {key} made for the runtime run {TAG}"}
    d.update({k: v for k, v in CAPS.items() if meta.has_field(k)})
    p = frappe.get_doc(d)
    p.insert(ignore_permissions=True)
    return p.name


def owner_rule(owner_user, user, action, decision="Grant", branch=None):
    def mk():
        r = frappe.get_doc({"doctype": PR_DT, "user": user, "action": action, "decision": decision, "branch": branch,
                            "reason": f"TEST T29 rule for run {TAG} ({action} {decision})"})
        r.insert()
        return r.name
    name = as_user(owner_user, mk)
    fresh()
    return name


def make_account(name, parent, account_type=None):
    d = {"doctype": "Account", "account_name": f"TEST T29 {name} {TAG}", "parent_account": parent, "company": COMPANY, "is_group": 0}
    if account_type:
        d["account_type"] = account_type
    a = frappe.get_doc(d)
    a.insert(ignore_permissions=True)
    return a.name


def expense_group():
    g = frappe.get_all("Account", filters={"company": COMPANY, "is_group": 1, "root_type": "Expense"}, pluck="name", order_by="lft desc", limit=1)
    if not g:
        raise RuntimeError("no expense account group in the test company")
    return g[0]


def first(doctype, filters=None):
    rows = frappe.get_all(doctype, filters=filters or {}, pluck="name", order_by="name asc", limit=1)
    if not rows:
        raise RuntimeError(f"no {doctype} on this site")
    return rows[0]


def make_item(key, **extra):
    code = f"TEST-T29-{key}-{TAG}"
    d = {"doctype": "Item", "item_code": code, "item_name": code, "item_group": first("Item Group", {"is_group": 0}), "stock_uom": "Nos",
         "is_stock_item": 1, "valuation_rate": 50}
    d.update(extra)
    # paris-lab merge (D-072 reason): the TEST item is set-up data, made as Administrator; on the merged site a previous step can leave the session
    # on a TEST user, and a merged Item hook then checks that user's own permission on Item.
    prev = frappe.session.user
    frappe.set_user("Administrator")
    try:
        frappe.get_doc(d).insert(ignore_permissions=True)
    finally:
        frappe.set_user(prev)
    return code


def draft_invoice(customer, warehouse):
    """A draft TEST Sales Invoice (the return approval's own save checks its link to an invoice)."""
    items = frappe.get_all("Item", filters={"is_sales_item": 1, "disabled": 0, "has_variants": 0, "is_fixed_asset": 0}, pluck="name", limit=1)
    if not items:
        raise RuntimeError("no sales item on this site")
    si = frappe.get_doc({"doctype": "Sales Invoice", "company": COMPANY, "customer": customer, "posting_date": frappe.utils.today(),
                         "due_date": frappe.utils.today(), "remarks": f"TEST T29 draft invoice {TAG}",
                         "items": [{"item_code": items[0], "qty": 1, "rate": 10, "warehouse": warehouse}]})
    si.set_missing_values()
    si.insert(ignore_permissions=True)
    return si.name


def png(extra):
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    head = b"\x89PNG\r\n\x1a\n"
    return (head + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00"))
            + chunk(b"tEXt", b"t\x00" + extra) + chunk(b"IEND", b""))


def upload(user):
    def go():
        f = frappe.get_doc({"doctype": "File", "file_name": f"t29-{TAG}-{secrets.token_hex(4)}.png", "is_private": 1,
                            "content": png(secrets.token_hex(12).encode())})
        f.insert(ignore_permissions=True)
        return f.file_url
    return as_user(user, go)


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

    def me(self):
        try:
            return self.get("/api/method/frappe.auth.get_logged_user").json().get("message")
        except ValueError:
            return None

    def inbox(self):
        r = self.get("/api/method/paris_erp.approvals.inbox")
        try:
            return r, (r.json().get("message") or {})
        except ValueError:
            return r, {}

    def decide(self, source, name, decision, reason=None):
        data = {"source": source, "name": name, "decision": decision}
        if reason:
            data["reason"] = reason
        return self.post("/api/method/paris_erp.approvals.decide", **data)


def _short(r):
    return f"{r.status_code} {(r.text or '')[:220]}".replace("\n", " ")


def inbox_rows(name):
    return frappe.get_all("PARIS Audit Log", filters={"event": DECISION, "reference_name": name}, pluck="name")


# ================================================================ the sources: how D1 makes his own item, its state, the source's own refusal
class Ctx:
    pass


def make_refund(C, me):
    from paris_erp.pos_guard import cashier_api
    si = draft_invoice(C.cust, C.wa)
    with cashier_api():
        d = frappe.get_doc({"doctype": "PARIS Return Approval", "status": "Pending", "original_invoice": si, "receiving_branch": C.wa,
                            "receiving_pos_profile": C.pa, "reason": f"TEST T29 refund {TAG}", "requested_by": me,
                            "requested_on": now_datetime(), "amount": 321.5, "qty": 1, "lines": "[]", "company": COMPANY})
        d.flags.ignore_links = d.flags.ignore_mandatory = d.flags.ignore_permissions = True
        d.insert()
    return d.name


def make_cash_move(C, me):
    """D1 opens his own shift on the TEST profile of branch A and takes 700 out through the cashier API (above the profile's 503 cap):
    a real cash move waiting for a manager's approval, created by D1."""
    from paris_erp.api import pos as P
    reason = f"TEST T29 cash out {TAG}"
    acc = make_account("Cash Out", expense_group())
    frappe.get_doc({"doctype": "PARIS Cash Move Reason", "reason_name": reason, "company": COMPANY, "account": acc, "direction": "Out",
                    "enabled": 1}).insert(ignore_permissions=True)
    op = frappe.get_doc({"doctype": "POS Opening Entry", "period_start_date": frappe.utils.now(), "posting_date": frappe.utils.nowdate(),
                         "company": COMPANY, "pos_profile": C.pa, "user": me, "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 2000}]})
    op.insert(ignore_permissions=True)
    op.submit()
    fresh()
    r = as_user(me, lambda: P.cash_move(C.pa, "out", 700, reason, f"TEST T29 cash move {TAG}"))
    if r.get("status") != "pending_approval":
        raise RuntimeError(f"the cash move does not wait for approval: {r}")
    return r["cash_move"]


def make_expense(C, me):
    from paris_erp import clock
    from paris_erp import expenses as X
    acc = make_account("Expense", expense_group())
    fresh()

    def cat():
        c = frappe.get_doc({"doctype": "PARIS Expense Category", "category_name": f"TEST T29 category {TAG}", "enabled": 1, "expense_account": acc,
                            "auto_approve_limit": 0, "monthly_auto_cap": 0, "change_reason": f"TEST T29 category for the run {TAG}"})
        c.insert()
        return c.name
    category = as_user(C.owner, cat)
    fresh()
    receipt = upload(me)
    fresh()
    r = as_user(me, lambda: X.record(branch=C.wa, category=category, amount=250, receipt=receipt, expense_date=str(clock.today()),
                                       cash_account=C.petty, note=f"TEST T29 expense {TAG}"))
    if r.get("status") != "Pending Approval":
        raise RuntimeError(f"the expense does not wait for approval: {r}")
    return r["name"]


def make_purchase_order(C, me):
    from paris_erp import auto_po as AP
    sup = frappe.get_doc({"doctype": "Supplier", "supplier_name": f"TEST T29 supplier {TAG}", "supplier_group": first("Supplier Group", {"is_group": 0})})
    sup.insert(ignore_permissions=True)
    item = make_item("PO", is_purchase_item=1)
    today = frappe.utils.nowdate()
    po = frappe.get_doc({"doctype": "Purchase Order", "supplier": sup.name, "company": COMPANY, "transaction_date": today, "schedule_date": today,
                         "set_warehouse": C.wa, AP.MARK_FIELD: f"manual:{today}",
                         "items": [{"item_code": item, "qty": 2, "rate": 40, "warehouse": C.wa, "schedule_date": today, "uom": "Nos",
                                    "stock_uom": "Nos", "conversion_factor": 1}]})
    po.flags.ignore_permissions = True

    def ins():          # as the feature's own draft does (auto_po._draft): the server marks the order; here D1 is the one who made it
        AP._SANCTIONED.add(id(po))
        try:
            po.insert()
        finally:
            AP._SANCTIONED.discard(id(po))
    as_user(me, ins)
    return po.name


def make_discount(C, me):
    from paris_erp import discounts as DS
    item = make_item("DISC")
    summary = {"lines": [{"item_code": item, "qty": 1, "price": 100, "line_discount_per_piece": 18, "invoice_discount_per_piece": 0, "net_price": 82,
                          "below_floor": 0}], "gross": 100, "total_discount": 18, "net": 82, "invoice_discount": 0, "over_cap": [],
               "below_floor_lines": [], "pos_profile": C.pa}
    d = frappe.get_doc({"doctype": "PARIS Discount Approval", "status": "Pending", "method": "Request", "pos_profile": C.pa, "branch": C.wa,
                        "company": COMPANY, "requested_by": me, "requested_on": now_datetime(), "reason": f"TEST T29 discount ask {TAG}",
                        "discount_total": 18, "discount_percent": 18, "summary": json.dumps(summary)})
    d.flags.ignore_permissions = d.flags.ignore_links = True
    with DS._writing():         # the discount actions' own writing context (the TEST row of a cashier's ask; F37's request flow needs a sale)
        d.insert()
    return d.name


def st(doctype, fields):
    def get(name):
        return frappe.db.get_value(doctype, name, list(fields))
    return get


# key: (make(C, creator), state, waiting state, approved by the other delegate?, the source's own four-eyes refusal, owner's grants the source itself needs)
SPEC = {
    "refund": (make_refund, st("PARIS Return Approval", ("status", "decided_by")), lambda s: s == ("Pending", None),
               lambda s, o: s == ("Approved", o), r"cannot approve your own request", ()),
    "cash_move": (make_cash_move, st("PARIS Cash Move", ("approval_status", "docstatus", "approved_by")), lambda s: s == ("Pending", 0, None),
                  lambda s, o: s == ("Approved", 1, o), r"cannot approve your own cash move", ()),
    "expense": (make_expense, st("PARIS Branch Expense", ("status", "approved_by", "journal_entry")), lambda s: s == ("Pending Approval", None, None),
                lambda s, o: s[0] == "Posted" and s[1] == o and bool(s[2]), r"FOUR_EYES", ("EXP-APPROVE",)),
    "purchase_order": (make_purchase_order, st("Purchase Order", ("docstatus", "modified_by")), lambda s: s[0] == 0,
                       lambda s, o: s == (1, o), r"FOUR_EYES|APPROVAL_SELF|own|himself", ("APO-APPROVE",)),
    "discount": (make_discount, st("PARIS Discount Approval", ("status", "decided_by")), lambda s: s == ("Pending", None),
                 lambda s, o: s == ("Approved", o), r"APPROVAL_SELF", ()),
}


# who makes and decides the items of a source; each pair has the same roles and the same grants:
# - managers: two PARIS Branch Managers of branch A (cash move, expense, discount); on a POS Profile they hold no other role (D-032);
# - accountants: two office accountants with System Manager (refund: PARIS Return Approval is read by System Manager / Accounts Manager only, and
#   decide_return_approval lets a manager of the receiving branch or an "owner" role (System Manager / PARIS Owner) decide; a branch manager
#   cannot read it, F29 granted_manager_sees_no_refund_the_doctype_hides); Accounts Manager too, so D-036 does not close the figures to them;
# - buyers: two office buyers (Purchase Manager, Accounts Manager) for the purchase orders (D-057 RA-15: a branch manager never holds it).
PAIR = {"refund": "accountants", "purchase_order": "buyers"}


def four_eyes(key, C):
    from paris_erp import approvals as A
    from paris_erp import approvals_logic as L
    src = L.by_key().get(key)
    if src is None or not A.present(src):
        _info(f"{key} NOT TESTED: the source is not installed on this branch (its module / doctype lives on another paris-f-* branch); "
              f"these checks run once the branches are merged")
        return
    make, state, waiting, approved, own_code, grants = SPEC[key]
    me, other, W1, W2 = C.pairs[PAIR.get(key, "managers")]
    try:
        for g in grants:
            for d in (me, other):
                owner_rule(C.owner, d, g)
        name = make(C, me)
        fresh()
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _out(f"setup_{key}", False, "the source is installed but its TEST item could not be made: " + _err(e))
        return
    by = frappe.db.get_value(src.doctype, name, src.by)
    check(f"setup_{key}_made_by_delegate_one", lambda: (by == me and waiting(state(name)), f"{name} by={by} state={state(name)}"))
    r, msg = W1.inbox()
    row = next((x for x in (msg.get("items") or []) if x.get("source") == key and x.get("name") == name), None)
    check(f"delegate_sees_his_own_{key}_in_the_inbox_positive_control",
          lambda: (r.status_code == 200 and row is not None and row.get("can_approve") and row.get("by") == me, f"{r.status_code} {row}"))
    r1 = W1.decide(key, name, "approve", "TEST T29 approving my own item")
    fresh()
    check(f"delegate_cannot_approve_his_own_{key}",
          lambda: (r1.status_code != 200 and re.search(own_code, r1.text or "") is not None
                   and not any(c in (r1.text or "") for c in ("NOT_FOUND", "NOT_ALLOWED", "NOT_WAITING", "BAD_PAYLOAD")), _short(r1)))
    check(f"own_{key}_left_unchanged_after_the_refusal", lambda: (waiting(state(name)) and not inbox_rows(name), f"{state(name)} inbox rows={inbox_rows(name)}"))
    r2 = W2.decide(key, name, "approve", "TEST T29 four eyes: another person approves")
    fresh()
    check(f"other_delegate_may_approve_{key}", lambda: (r2.status_code == 200 and approved(state(name), other) and len(inbox_rows(name)) == 1,
                                                        f"{_short(r2)[:160]} state={state(name)}"))


# ================================================================ T29b: why the purchase-order setup failed on the merged site, proven
def _plain_po(sup, item, wh):
    today = frappe.utils.nowdate()
    po = frappe.get_doc({"doctype": "Purchase Order", "supplier": sup, "company": COMPANY, "transaction_date": today, "schedule_date": today,
                         "set_warehouse": wh, "items": [{"item_code": item, "qty": 1, "rate": 40, "warehouse": wh, "schedule_date": today, "uom": "Nos",
                                                         "stock_uom": "Nos", "conversion_factor": 1}]})
    po.flags.ignore_permissions = True          # as the feature's own draft: only a rule that ignores this flag can refuse
    return po


def _try_po(user, sup, item, wh):
    """Insert a plain (unmarked) draft PO as `user`, then roll it back. Answers (exception or None, its frames as (file, function))."""
    import traceback

    def go():
        try:
            _plain_po(sup, item, wh).insert()
            return None, []
        except Exception as e:  # noqa: BLE001
            return e, [(f.filename, f.name) for f in traceback.extract_tb(e.__traceback__)]
    try:
        return as_user(user, go)
    finally:
        frappe.db.rollback()


def item_rights(C):
    """The office buyer reads Item (ERPNext: through Purchase User) and never creates one (Item create is ERPNext's Item Manager's; D-057 RA-15
    gives buyers only the level-2 cost read). The refusal seen on the merged site is ERPNext's own Item read check, not a PARIS hook."""
    sup = frappe.get_doc({"doctype": "Supplier", "supplier_name": f"TEST T29b supplier {TAG}", "supplier_group": first("Supplier Group", {"is_group": 0})})
    sup.insert(ignore_permissions=True)
    item = make_item("ROUTE", is_purchase_item=1)
    pm_only = make_user("pmonly", ["Purchase Manager", "Accounts Manager"])       # the T29 fixture's old buyer: no Purchase User
    fresh()
    b1 = C.b1
    check("t29b_item_read_rights_positive_control", lambda: (
        frappe.has_permission("Item", "read", user=b1) and not frappe.has_permission("Item", "read", user=pm_only),
        f"buyer read={frappe.has_permission('Item', 'read', user=b1)} pm_only read={frappe.has_permission('Item', 'read', user=pm_only)}"))
    e, frames = _try_po(pm_only, sup.name, item, C.wa)
    names = [f"{pathlib_tail(fn)}:{fun}" for fn, fun in frames]
    check("t29b_po_without_item_read_refused_by_erpnext", lambda: (isinstance(e, frappe.PermissionError) and "Item" in (str(e) + _err(e)),
                                                                  _err(e) if e else "not refused"))
    check("t29b_refusal_is_erpnext_get_item_details_not_a_paris_hook", lambda: (
        e is not None and any(fn.endswith("get_item_details.py") and fun == "_get_item_details" for fn, fun in frames)
        and not any("paris_erp" in fn for fn, _f in frames), " < ".join(names[-6:])))
    e2, _fr = _try_po(b1, sup.name, item, C.wa)
    check("t29b_buyer_with_purchase_user_makes_the_same_po_positive_control", lambda: (e2 is None, _err(e2) if e2 else "inserted (rolled back)"))
    check("t29b_buyer_has_no_item_create_right", lambda: (not frappe.has_permission("Item", "create", user=b1), ""))
    # over real HTTP: the buyer cannot create an Item; an Item Manager can (positive control: the request itself is a valid Item)
    imgr = make_user("itemmgr", ["Item Manager"])
    fresh()
    group = first("Item Group", {"is_group": 0})

    def new_item(W, key):
        code = f"TEST-T29B-{key}-{TAG}"
        r = W.s.post(BASE + "/api/resource/Item", json={"item_code": code, "item_name": code, "item_group": group, "stock_uom": "Nos",
                                                       "is_stock_item": 1}, timeout=120)
        fresh()
        return r, code
    rb, cb = new_item(C.pairs["buyers"][2], "BUYER")
    check("t29b_buyer_cannot_create_an_item_over_http", lambda: (rb.status_code == 403 and not frappe.db.exists("Item", cb), _short(rb)[:200]))
    Wm = Web(imgr)
    rm, cm = new_item(Wm, "IMGR")
    check("t29b_item_manager_may_create_an_item_over_http_positive_control", lambda: (Wm.login == 200 and rm.status_code == 200
                                                                                      and bool(frappe.db.exists("Item", cm)), _short(rm)[:200]))


def pathlib_tail(fn):
    return "/".join(str(fn).split("/")[-2:])


# ================================================================ the run
def run():
    global BASE
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    from paris_erp import approvals as A
    from paris_erp import approvals_logic as L
    from paris_erp import branch as B
    from paris_erp import owner as OW
    frappe.set_user("Administrator")
    _info(f"run {TAG}")          # the console's prompt is printed before the first line of output: that line is never a CHECK line
    whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0, "name": ["like", "TEST-WH-BR%"]}, pluck="name", order_by="name asc")
    if len(whs) < 2:
        whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0}, pluck="name", order_by="name asc")
    C = Ctx()
    C.wa = whs[-2]
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    C.cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST T29 C {TAG}", "customer_type": "Individual", "customer_group": base.customer_group,
                             "territory": base.territory}).insert(ignore_permissions=True).name
    C.cash = get_bank_cash_account("Cash", COMPANY).get("account")
    # D-072 reason (PILOT-GATE F12): the expense below is paid from branch A's petty cash account, never a till's drawer; same check otherwise
    C.petty = frappe.get_doc({"doctype": "Account", "account_name": f"TEST T29 Petty {TAG}", "parent_account": frappe.db.get_value("Account", C.cash, "parent_account"),
                              "company": COMPANY, "is_group": 0, "account_type": "Cash"}).insert(ignore_permissions=True).name
    C_PETTY["A"] = C.petty
    # the three pairs of delegates (PAIR above): each pair the same roles and the same grants
    C.d1, C.d2 = make_user("own", ["PARIS Branch Manager"]), make_user("other", ["PARIS Branch Manager"])
    C.a1, C.a2 = make_user("accown", ["System Manager", "Accounts Manager"]), make_user("accother", ["System Manager", "Accounts Manager"])
    # T29b (D-072 reason): the buyers also hold Purchase User. ERPNext's own PO validation reads every line's Item as the person saving
    # (erpnext.stock.get_item_details._get_item_details: item.check_permission("read"), even with ignore_permissions), and ERPNext gives Item read to
    # Purchase User, never to Purchase Manager or Accounts Manager alone; an office buyer is Purchase Manager + Purchase User (as F22's buyer). Both
    # buyers get the same roles, so the four-eyes claim is unchanged; t29b_* below prove the route and that a buyer still cannot create an Item.
    C.b1, C.b2 = (make_user("buyown", ["Purchase Manager", "Purchase User", "Accounts Manager"]),
                  make_user("buyother", ["Purchase Manager", "Purchase User", "Accounts Manager"]))
    C.pa = make_profile("A", C.wa, [C.d1, C.d2], C.cust, C.cash)
    fresh()
    C.owner = OW.owner_account() or "Administrator"
    _info(f"branch A={C.wa} profile {C.pa} owner={'designated before this run' if OW.owner_account() else 'none (Administrator)'}")
    check("setup_both_delegates_are_branch_managers_of_branch_a", lambda: (all(as_user(d, lambda d=d: B.manages_branch(C.wa, d)) for d in (C.d1, C.d2)), ""))
    for d in (C.d1, C.d2, C.a1, C.a2, C.b1, C.b2):
        for act in ("APR-VIEW", "APR-DECIDE"):
            owner_rule(C.owner, d, act)
    states = {s.key: ("installed" if A.present(s) else "not installed") for s in L.SOURCES if s.key in SOURCES}
    _info("sources under test: " + ", ".join(f"{k}={states.get(k)}" for k in SOURCES))
    check("every_source_of_the_task_is_in_the_inbox_registry", lambda: (set(SOURCES) <= set(L.by_key()), str(sorted(L.by_key()))))

    BASE = _find_base()
    check("setup_real_http_server_reachable", lambda: (BASE is not None, f"base={BASE}"))
    if BASE is None:
        return
    C.pairs = {}
    for pair, (one, two) in (("managers", (C.d1, C.d2)), ("accountants", (C.a1, C.a2)), ("buyers", (C.b1, C.b2))):
        W1, W2 = Web(one), Web(two)
        C.pairs[pair] = (one, two, W1, W2)
        check(f"http_both_{pair}_logged_in_positive_control", lambda W1=W1, W2=W2, one=one, two=two: (
            W1.login == 200 and W2.login == 200 and W1.me() == one and W2.me() == two, f"login {W1.login}/{W2.login} {W1.login_text[:80]}"))
        r, msg = W1.inbox()
        check(f"http_{pair}_are_granted_viewers_positive_control", lambda r=r, msg=msg: (r.status_code == 200 and msg.get("viewer") == "granted",
                                                                                          _short(r)[:160]))
    try:
        item_rights(C)
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _out("script_completed_t29b_item_rights", False, _err(e))
    for key in SOURCES:
        try:
            four_eyes(key, C)
        except Exception as e:  # noqa: BLE001
            frappe.db.rollback()
            _out(f"script_completed_{key}", False, _err(e))


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_t29_runtime", "exec"), {"__name__": "__paris_t29__"})

print("INFO paris_t29 end of script", flush=True)
