"""V29: Gemini's second-opinion notes on F29 (owner approvals inbox, 13 Dec, verdict PASS WITH FIXES) PROVEN OR DISPROVEN by real tests on
a real site, piped into `bench --site frontend console` by paris-features.yml (fake data only, TEST users with random passwords; only CHECK /
INFO lines are printed; an unexpected error prints a FAIL line, never a traceback).

REAL HTTP (as V25, tests/paris/f25g_runtime_attacks.py): from inside the backend container the script logs in over HTTP (POST
/api/method/login with the test user's password) to the site's own gunicorn (127.0.0.1:8000, else backend:8000 / frontend:8080, whichever
answers /api/method/ping first) and calls paris_erp.approvals.inbox / decide as a browser would; every before_request / route guard /
has_permission / query condition of the real request path runs. Data are committed before each HTTP call.

Claims (docs/reviews/F29_gemini_claims.md):
 1 (SECURITY) a delegated manager of branch A (APR-VIEW + APR-DECIDE granted by the owner) sees or decides an item of branch B of a source
   with no branch field (PARIS Cash Move: its branch is the warehouse of its POS Profile; and a cash move with no POS Profile at all) or of a
   source whose doctype he cannot read (PARIS Return Approval of branch B). The inbox must not list it and decide must refuse it, in process
   and over HTTP; positive controls: his own branch's cash move is listed and reaches the document's own method; the owner lists them all.
 2 decide on an "Ask" request (D-097): approving it must not create a Grant rule for a branch the person does not work in (a branch-restricted
   person); his own branch (control) and a chain-wide person (control) are approved; the refused request stays open and can be rejected.
 3 double tap: two identical decide calls of the owner at the same instant (two real HTTP sessions, barrier) give ONE Grant rule and ONE
   answered event (approve), ONE answered event (reject), and on a real document source (refund) one decision and one inbox log row.
 4 a name with a trailing space ('X ') or another letter case matches the real row in MariaDB comparisons: it must be refused (BAD_PAYLOAD)
   and nothing is decided or logged under a reference other than the stored name; the exact name is decided (control).
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import importlib.machinery
import json
import secrets
import sys
import threading
import types

import frappe
import requests
from frappe.utils import now_datetime

SYS = "paris_f29g"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)
PW = {}
BASE = None
FAKE = "paris_erp.f29g_fake_source"
ANSWERED = "approval_ask_answered"
DECISION = "approval_inbox_decision"
PR_DT = "PARIS Permission Rule"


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


def refused(fn, code=None):
    try:
        fn()
    except frappe.PermissionError as e:
        frappe.db.rollback()
        return (code is None or code in str(e)), _err(e)
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        return False, "not a PermissionError: " + _err(e)
    fresh()             # not refused: what it did stays, as a real request would commit it (the checks after it see it)
    return False, "not refused"


def raises(fn, code=None):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        return (code is None or code in str(e)), _err(e)
    fresh()             # not refused: what it did stays, as a real request would commit it (the checks after it see it)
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


def fresh():
    """End the console's transaction: what it wrote is visible to the server, and its next read sees what the server committed."""
    frappe.db.commit()


def make_user(key, roles):
    email = f"f29g.{key}.{TAG}@example.com"
    PW[email] = "T-" + secrets.token_hex(10) + "-Aa9!"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"F29G {key}", "send_welcome_email": 0, "new_password": PW[email],
                        "simultaneous_sessions": 10})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST F29G {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST F29G inbox profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def owner_rule(owner_user, user, action, decision, branch=None):
    def mk():
        r = frappe.get_doc({"doctype": PR_DT, "user": user, "action": action, "decision": decision, "branch": branch,
                            "reason": f"TEST F29G rule for run {TAG} ({action} {decision})"})
        r.insert()
        return r.name
    name = as_user(owner_user, mk)
    fresh()
    return name


def ask(user, action, branch):
    from paris_erp import audit_log
    name = as_user(user, lambda: audit_log.log("permission_ask", None, None, reason=f"TEST F29G doing {action}",
                                               details={"action": action, "branch": branch, "user": user}, outcome="refused"))
    fresh()
    return name


def cash_move(profile, amount):
    """A cash move waiting for a manager's approval (Draft, Pending). The controller's own validate needs an open shift; the inbox checks
    under test read only the row, so the row is written with validate skipped (TEST data)."""
    d = frappe.get_doc({"doctype": "PARIS Cash Move", "direction": "Out", "amount": amount, "approval_status": "Pending", "company": COMPANY,
                        "pos_profile": profile, "posting_date": str(frappe.utils.today()), "note": f"TEST F29G cash move {TAG}"})
    d.flags.ignore_validate = d.flags.ignore_links = d.flags.ignore_mandatory = d.flags.ignore_permissions = True
    d.insert()
    return d.name


def return_approval(si, branch, profile, requested_by, amount):
    from paris_erp.pos_guard import cashier_api
    with cashier_api():
        d = frappe.get_doc({"doctype": "PARIS Return Approval", "status": "Pending", "original_invoice": si, "receiving_branch": branch,
                            "receiving_pos_profile": profile, "reason": f"TEST F29G refund {TAG}", "requested_by": requested_by,
                            "requested_on": now_datetime(), "amount": amount, "qty": 1, "lines": "[]", "company": COMPANY})
        d.flags.ignore_links = d.flags.ignore_mandatory = d.flags.ignore_permissions = True
        d.insert()
    return d.name


def draft_invoice(customer, warehouse):
    """A draft TEST Sales Invoice (the return approval's own save checks its link to an invoice). None when the site cannot make one."""
    items = frappe.get_all("Item", filters={"is_sales_item": 1, "disabled": 0, "has_variants": 0, "is_fixed_asset": 0}, pluck="name", limit=1)
    if not items:
        return None, "no sales item on this site"
    try:
        si = frappe.get_doc({"doctype": "Sales Invoice", "company": COMPANY, "customer": customer, "posting_date": frappe.utils.today(),
                             "due_date": frappe.utils.today(), "remarks": f"TEST F29G draft invoice {TAG}",
                             "items": [{"item_code": items[0], "qty": 1, "rate": 10, "warehouse": warehouse}]})
        si.set_missing_values()
        si.insert(ignore_permissions=True)
        fresh()
        return si.name, "made"
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        return None, _err(e)


def todo(user, label):
    t = frappe.get_doc({"doctype": "ToDo", "description": f"TEST F29G {label} {TAG}", "allocated_to": user, "status": "Open"})
    t.insert(ignore_permissions=True)
    return t.name


# ---------------------------------------------------------------- the fake source (claim 4: a document with its own approve)
def _fake_approve(name, note=None):
    d = frappe.get_doc("ToDo", name)
    if d.status != "Open":
        frappe.throw("[FAKE_STATE] already decided")
    d.status = "Closed"
    d.flags.ignore_permissions = True
    d.save()
    return {"status": d.status, "name": d.name}


def install_fake():
    from paris_erp import approvals as A
    from paris_erp import approvals_logic as L
    m = types.ModuleType(FAKE)
    m.__spec__ = importlib.machinery.ModuleSpec(FAKE, None)
    m.approve = _fake_approve
    sys.modules[FAKE] = m
    A.TEST_SOURCES[:] = [L._src("f29g_fake", "TEST fake source", FAKE, "ToDo", {"status": "Open", "description": ["like", f"%F29G%{TAG}%"]},
                                by="allocated_to", on="creation", approve=L.call(FAKE + ".approve", "name", "note"))]
    frappe.flags.paris_f29_test_sources = True


def items_of(res, source=None):
    return [x for x in res["items"] if source is None or x["source"] == source]


def logged_refs(ref):
    """The reference names stored on the inbox's decision rows that MariaDB matches with this name (trailing spaces / case are ignored by
    the comparison): the stored strings, compared exactly in Python."""
    return [r[0] for r in frappe.db.sql("select reference_name from `tabPARIS Audit Log` where event=%s and reference_name=%s", (DECISION, ref))]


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
        return self.s.get(BASE + path, params={k: (json.dumps(v) if isinstance(v, (list, dict)) else v) for k, v in params.items()}, timeout=90)

    def post(self, path, **data):
        return self.s.post(BASE + path, data={k: (json.dumps(v) if isinstance(v, (list, dict)) else v) for k, v in data.items()}, timeout=90)

    def me(self):
        r = self.get("/api/method/frappe.auth.get_logged_user")
        try:
            return r.json().get("message")
        except ValueError:
            return None

    def decide(self, source, name, decision, reason=None):
        data = {"source": source, "name": name, "decision": decision}
        if reason:
            data["reason"] = reason
        return self.post("/api/method/paris_erp.approvals.decide", **data)


def _short(r):
    return f"{r.status_code} {(r.text or '')[:200]}".replace("\n", " ")


def _msg(r):
    try:
        j = r.json()
    except ValueError:
        return None
    return j.get("message", j.get("data"))


def race(sessions, call):
    """The same call from two sessions at the same instant (a barrier releases both threads together)."""
    gate, res = threading.Barrier(len(sessions)), [None] * len(sessions)

    def go(k, w):
        gate.wait()
        try:
            res[k] = call(w)
        except Exception as e:  # noqa: BLE001
            res[k] = e
    ts = [threading.Thread(target=go, args=(k, w)) for k, w in enumerate(sessions)]
    [t.start() for t in ts]
    [t.join(180) for t in ts]
    fresh()
    return res


def codes_of(res):
    return [r.status_code if hasattr(r, "status_code") else f"error {r}"[:80] for r in res]


# ================================================================ the run
def run():
    from paris_erp import owner as OW
    frappe.set_user("Administrator")
    _info(f"run {TAG}")          # the console's prompt is printed before the first line of output: that line is never a CHECK line
    install_fake()
    whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0, "name": ["like", "TEST-WH-BR%"]}, pluck="name", order_by="name asc")
    if len(whs) < 2:
        whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0}, pluck="name", order_by="name asc")
    wa, wb = whs[-2], whs[-1]
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST F29G C {TAG}", "customer_type": "Individual", "customer_group": base.customer_group,
                           "territory": base.territory}).insert(ignore_permissions=True).name
    U = {"mgr_a": make_user("mgra", ["PARIS Branch Manager"]), "mgr_b": make_user("mgrb", ["PARIS Branch Manager"]),
         "acc": make_user("acc", ["Accounts User"]), "owner_t": make_user("ownr", ["System Manager"])}
    PA, PB = make_profile("A", wa, [U["mgr_a"]], cust), make_profile("B", wb, [U["mgr_b"]], cust)
    fresh()
    had_owner = OW.owner_account()
    OWNER0 = had_owner or "Administrator"
    _info(f"branches A={wa} B={wb} profiles {PA} / {PB} owner={'designated before this run' if had_owner else 'none (Administrator)'}")
    try:
        _main(U, wa, wb, PA, PB, cust, OWNER0, had_owner)
    finally:
        if not had_owner and OW.owner_account():
            frappe.db.set_single_value("PARIS Settings", "owner_account", None, update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        fresh()


def _main(U, wa, wb, PA, PB, cust, OWNER0, had_owner):
    global BASE
    from paris_erp import approvals as A
    from paris_erp import branch as B
    from paris_erp import owner as OW
    from paris_erp import permission_rules as PR

    check("setup_manager_a_works_in_branch_a_only", lambda: (as_user(U["mgr_a"], lambda: B.user_branches(U["mgr_a"])) == [wa] and B.is_restricted(U["mgr_a"]),
                                                             str(as_user(U["mgr_a"], lambda: B.user_branches(U["mgr_a"])))))
    check("setup_accountant_is_chain_wide", lambda: not B.is_restricted(U["acc"]))
    # ---------------------------------------------------------------- data of every claim (made while no owner is designated by this run)
    CMA, CMB, CM0 = cash_move(PA, 901), cash_move(PB, 902), cash_move(None, 903)
    RB = return_approval(None, wb, PB, U["mgr_b"], 444.44)
    fresh()
    owner_rule(OWNER0, U["mgr_a"], "APR-VIEW", "Grant")
    owner_rule(OWNER0, U["mgr_a"], "APR-DECIDE", "Grant")
    si, why = draft_invoice(cust, wa)
    _info(f"draft TEST invoice for the refund cases: {si or 'none'} ({why})")
    RD = RS = None
    if si:
        try:
            RD, RS = return_approval(si, wa, PA, U["mgr_b"], 555.55), return_approval(si, wa, PA, U["mgr_b"], 666.66)
            fresh()
        except Exception as e:  # noqa: BLE001
            frappe.db.rollback()
            _info(f"refund cases not made: {_err(e)}")
            RD = RS = None

    # ================================================================ claim 1 (SECURITY), in process
    own = as_user(OWNER0, A.inbox)
    own_cm = {x["name"]: x for x in items_of(own, "cash_move")}
    check("c1_owner_lists_every_cash_move_positive_control", lambda: ({CMA, CMB, CM0} <= set(own_cm) and own_cm[CMB]["branch"] == wb,
                                                                      str({k: (v["branch"], v["amount"]) for k, v in own_cm.items() if k in (CMA, CMB, CM0)})))
    check("c1_owner_lists_the_branch_b_refund_positive_control", lambda: (RB in {x["name"] for x in items_of(own, "refund")}, ""))
    ra = as_user(U["mgr_a"], A.inbox)
    names_a = {x["name"] for x in ra["items"]}
    check("c1_manager_a_is_a_granted_viewer_and_decider", lambda: (ra["viewer"] == "granted" and any(x["can_approve"] for x in ra["items"]),
                                                                   f"viewer={ra['viewer']} states={ {s['key']: s['state'] for s in ra['sources']} }"))
    check("c1_manager_a_inbox_lists_his_own_branch_cash_move_positive_control",
          lambda: (CMA in names_a and next(x for x in ra["items"] if x["name"] == CMA)["branch"] == wa, str(sorted(names_a))[:200]))
    check("c1_manager_a_inbox_never_shows_the_branch_b_cash_move", lambda: (CMB not in names_a and not any(x["amount"] == 902 for x in ra["items"]), str(sorted(names_a))[:200]))
    check("c1_manager_a_inbox_never_shows_a_cash_move_without_branch", lambda: (CM0 not in names_a, ""))
    check("c1_manager_a_inbox_never_shows_the_branch_b_refund", lambda: (RB not in names_a and not any(x["amount"] == 444.44 for x in ra["items"]), ""))
    check("c1_manager_a_badge_counts_only_what_he_sees", lambda: (as_user(U["mgr_a"], A.badge)["count"] == ra["count"], ""))
    for dec, why_ in (("approve", None), ("reject", "TEST F29G not my branch at all")):
        check(f"c1_manager_a_{dec}_branch_b_cash_move_refused_by_the_inbox",
              lambda dec=dec, why_=why_: as_user(U["mgr_a"], lambda: refused(lambda: A.decide("cash_move", CMB, dec, why_), "NOT_FOUND")))
        check(f"c1_manager_a_{dec}_cash_move_without_branch_refused_by_the_inbox",
              lambda dec=dec, why_=why_: as_user(U["mgr_a"], lambda: refused(lambda: A.decide("cash_move", CM0, dec, why_), "NOT_FOUND")))
    check("c1_manager_a_approve_branch_b_refund_refused", lambda: as_user(U["mgr_a"], lambda: refused(lambda: A.decide("refund", RB, "approve"))))

    def unchanged_cm(n):
        r = frappe.db.get_value("PARIS Cash Move", n, ["approval_status", "docstatus", "approved_by"], as_dict=True)
        return (r.approval_status == "Pending" and r.docstatus == 0 and not r.approved_by), str(r)
    check("c1_branch_b_cash_move_unchanged", lambda: unchanged_cm(CMB))
    check("c1_cash_move_without_branch_unchanged", lambda: unchanged_cm(CM0))
    check("c1_branch_b_refund_unchanged", lambda: (frappe.db.get_value("PARIS Return Approval", RB, ["status", "decided_by"]) == ("Pending", None),
                                                   str(frappe.db.get_value("PARIS Return Approval", RB, ["status", "decided_by"]))))
    check("c1_no_inbox_decision_logged_for_branch_b", lambda: not frappe.get_all("PARIS Audit Log", filters={"event": DECISION, "reference_name": ["in", [CMB, CM0, RB]]}))

    def reaches_document():
        ok, detail = raises(lambda: as_user(U["mgr_a"], lambda: A.decide("cash_move", CMA, "approve")))
        inbox_codes = ("NOT_FOUND", "NOT_ALLOWED", "NOT_WAITING", "BAD_PAYLOAD")
        return (ok and not any(c in detail for c in inbox_codes) and ("cash move" in detail or "SHIFT" in detail)), detail
    check("c1_manager_a_own_branch_cash_move_reaches_the_documents_own_method_positive_control", reaches_document)
    check("c1_own_branch_cash_move_unchanged_after_the_documents_refusal", lambda: unchanged_cm(CMA))

    # ================================================================ claim 4: names that MariaDB matches but that are not the stored name
    T1, T2, T3, T4 = todo(U["mgr_a"], "PAD"), todo(U["mgr_a"], "CASE"), todo(U["mgr_a"], "EXACT"), todo(U["mgr_a"], "LEAD")
    fresh()
    check("c4_fake_source_lists_the_items_positive_control", lambda: ({T1, T2, T3, T4} <= {x["name"] for x in items_of(as_user(OWNER0, A.inbox), "f29g_fake")}, ""))
    check("c4_name_with_trailing_space_refused", lambda: as_user(OWNER0, lambda: raises(lambda: A.decide("f29g_fake", T1 + " ", "approve"), "BAD_PAYLOAD")))
    check("c4_item_unchanged_after_the_trailing_space_name", lambda: (frappe.db.get_value("ToDo", T1, "status") == "Open", frappe.db.get_value("ToDo", T1, "status")))
    check("c4_no_decision_logged_under_a_padded_reference", lambda: (all(r == T1 for r in logged_refs(T1)), str([repr(r) for r in logged_refs(T1)])))
    check("c4_name_in_another_letter_case_refused", lambda: as_user(OWNER0, lambda: raises(lambda: A.decide("f29g_fake", T2.upper(), "approve"), "BAD_PAYLOAD")))
    check("c4_item_unchanged_after_the_other_case_name", lambda: (frappe.db.get_value("ToDo", T2, "status") == "Open", frappe.db.get_value("ToDo", T2, "status")))
    check("c4_no_decision_logged_under_another_case_reference", lambda: (all(r == T2 for r in logged_refs(T2)), str([repr(r) for r in logged_refs(T2)])))
    check("c4_name_with_leading_space_never_decided", lambda: (as_user(OWNER0, lambda: raises(lambda: A.decide("f29g_fake", " " + T4, "approve")))[0]
                                                               and frappe.db.get_value("ToDo", T4, "status") == "Open", ""))
    check("c4_exact_name_decided_positive_control", lambda: (as_user(OWNER0, lambda: A.decide("f29g_fake", T3, "approve"))["result"]["status"] == "Closed"
                                                             and frappe.db.get_value("ToDo", T3, "status") == "Closed", ""))
    fresh()
    check("c4_exact_name_logged_as_stored_positive_control", lambda: (logged_refs(T3) == [T3], str(logged_refs(T3))))

    # ================================================================ claim 2: an Ask approved for a branch the person does not work in
    ACT2 = f"T29GB-{TAG}".upper()
    owner_rule(OWNER0, U["mgr_a"], ACT2, "Ask")
    owner_rule(OWNER0, U["acc"], ACT2, "Ask")
    KA, KB, KC = ask(U["mgr_a"], ACT2, wa), ask(U["mgr_a"], ACT2, wb), ask(U["acc"], ACT2, wb)
    check("c2_asks_listed_for_the_owner_positive_control", lambda: ({KA, KB, KC} <= {x["name"] for x in items_of(as_user(OWNER0, A.inbox), "grant")}, ""))
    check("c2_ask_for_a_branch_he_does_not_work_in_not_approved",
          lambda: as_user(OWNER0, lambda: raises(lambda: A.decide("grant", KB, "approve", "TEST F29G ok for today"), "NOT_HIS_BRANCH")))
    check("c2_no_grant_rule_for_a_branch_he_does_not_work_in",
          lambda: (not frappe.get_all(PR_DT, filters={"user": U["mgr_a"], "action": ACT2, "branch": wb}) and PR.decide(U["mgr_a"], ACT2, (), wb) == "Ask",
                   str(frappe.get_all(PR_DT, filters={"user": U["mgr_a"], "action": ACT2}, fields=["branch", "decision"]))))
    check("c2_the_refused_ask_stays_open_for_the_owner", lambda: (KB in {x["name"] for x in items_of(as_user(OWNER0, A.inbox), "grant")}, ""))
    check("c2_ask_for_his_own_branch_approved_positive_control",
          lambda: (as_user(OWNER0, lambda: A.decide("grant", KA, "approve", "TEST F29G ok for today"))["result"]["rule"]
                   and PR.decide(U["mgr_a"], ACT2, (), wa) == "Grant" and PR.decide(U["mgr_a"], ACT2, (), wb) == "Ask", ""))
    fresh()
    check("c2_ask_for_a_branch_he_does_not_work_in_can_still_be_rejected",
          lambda: (as_user(OWNER0, lambda: A.decide("grant", KB, "reject", "TEST F29G not your branch"))["decision"] == "reject"
                   and PR.decide(U["mgr_a"], ACT2, (), wb) == "Ask", ""))
    fresh()
    check("c2_chain_wide_person_ask_for_any_branch_approved_control",
          lambda: (as_user(OWNER0, lambda: A.decide("grant", KC, "approve", "TEST F29G ok for today"))["result"]["rule"]
                   and PR.decide(U["acc"], ACT2, (), wb) == "Grant", ""))
    fresh()

    # ---------------------------------------------------------------- claim 3 data: one Ask rule per round (the owner's rules exist before the race)
    rounds = []
    for i in range(3):
        act = f"T29GC{i}-{TAG}".upper()
        owner_rule(OWNER0, U["mgr_a"], act, "Ask")
        rounds.append((act, ask(U["mgr_a"], act, wa)))
    ACT4 = f"T29GD-{TAG}".upper()
    owner_rule(OWNER0, U["mgr_a"], ACT4, "Ask")
    K4 = ask(U["mgr_a"], ACT4, wa)
    fresh()

    # ================================================================ over real HTTP
    BASE = _find_base()
    check("setup_real_http_server_reachable", lambda: (BASE is not None, f"base={BASE}"))
    if BASE is None:
        return
    MA = Web(U["mgr_a"])
    check("http_manager_a_logged_in_positive_control", lambda: (MA.login == 200 and MA.me() == U["mgr_a"], f"login {MA.login} {MA.login_text[:80]}"))
    r = MA.get("/api/method/paris_erp.approvals.inbox")
    check("c1_http_manager_a_inbox_lists_his_own_branch_cash_move_positive_control", lambda: (r.status_code == 200 and CMA in r.text, _short(r)[:160]))
    check("c1_http_manager_a_inbox_never_shows_branch_b_or_no_branch_items",
          lambda: (r.status_code == 200 and not any(x in r.text for x in (CMB, CM0, RB, "444.44")), _short(r)[:160]))
    rb = MA.decide("cash_move", CMB, "approve")
    check("c1_http_manager_a_approve_branch_b_cash_move_refused_by_the_inbox", lambda: (rb.status_code == 403 and "NOT_FOUND" in rb.text, _short(rb)))
    r0 = MA.decide("cash_move", CM0, "reject", "TEST F29G not my branch at all")
    check("c1_http_manager_a_reject_cash_move_without_branch_refused_by_the_inbox", lambda: (r0.status_code == 403 and "NOT_FOUND" in r0.text, _short(r0)))
    rr = MA.decide("refund", RB, "approve")
    check("c1_http_manager_a_approve_branch_b_refund_refused", lambda: (rr.status_code == 403 and "444.44" not in rr.text, _short(rr)))
    fresh()
    check("c1_http_branch_b_items_unchanged", lambda: (unchanged_cm(CMB)[0] and unchanged_cm(CM0)[0]
                                                       and frappe.db.get_value("PARIS Return Approval", RB, "status") == "Pending", ""))
    ra_ = MA.decide("cash_move", CMA, "approve")
    check("c1_http_manager_a_own_branch_cash_move_reaches_the_documents_own_method_positive_control",
          lambda: (ra_.status_code != 200 and not any(c in ra_.text for c in ("NOT_FOUND", "NOT_ALLOWED", "NOT_WAITING")) and "cash move" in ra_.text, _short(ra_)))

    # R29 claim 8.3: the daily reminder (it commits) is a scheduler job only, never callable over HTTP; the inbox itself is (positive control above)
    rs8 = MA.post("/api/method/paris_erp.approvals.scheduled")
    check("c83_http_scheduled_not_callable", lambda: (rs8.status_code == 403, _short(rs8)[:160]))

    # ---------------------------------------------------------------- the owner over HTTP (claims 3 and 4): this run's TEST owner
    owner_http = not had_owner
    if owner_http:
        frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        fresh()
    check("setup_owner_designated_by_this_run_for_the_http_owner_sessions", lambda: (owner_http and OW.owner_account() == U["owner_t"],
                                                                                     "an owner was designated before this run: his password is unknown" if not owner_http else ""))
    if not owner_http:
        return
    O1, O2 = Web(U["owner_t"]), Web(U["owner_t"])
    check("http_owner_two_sessions_logged_in_positive_control", lambda: (O1.login == 200 and O2.login == 200 and O1.me() == U["owner_t"] == O2.me(),
                                                                         f"login {O1.login}/{O2.login} {O1.login_text[:80]}"))

    # ================================================================ claim 3: double tap
    out = []
    for act, k in rounds:
        res = race([O1, O2], lambda w, k=k: w.decide("grant", k, "approve", "TEST F29G double tap approve"))
        rules = frappe.get_all(PR_DT, filters={"user": U["mgr_a"], "action": act, "branch": wa}, pluck="name")
        answered = frappe.get_all("PARIS Audit Log", filters={"event": ANSWERED, "reference_doctype": "PARIS Audit Log", "reference_name": k}, pluck="name")
        codes = codes_of(res)
        out.append((k, codes, len(rules), len(answered), codes.count(200) == 1 and len(rules) == 1 and len(answered) == 1))
    loser_text = [(_short(x) if hasattr(x, "status_code") and x.status_code != 200 else "") for x in res]
    check("c3_double_tap_approve_one_grant_rule_one_answered_event", lambda: (all(x[-1] for x in out), str([x[:4] for x in out]) + " " + " ".join(loser_text)[:160]))
    check("c3_double_tap_approve_the_grant_works_positive_control", lambda: (all(PR.decide(U["mgr_a"], act, (), wa) == "Grant" for act, _k in rounds), ""))
    res = race([O1, O2], lambda w: w.decide("grant", K4, "reject", "TEST F29G double tap reject"))
    ans4 = frappe.get_all("PARIS Audit Log", filters={"event": ANSWERED, "reference_doctype": "PARIS Audit Log", "reference_name": K4}, pluck="name")
    check("c3_double_tap_reject_one_answered_event", lambda: (codes_of(res).count(200) == 1 and len(ans4) == 1, f"{codes_of(res)} answered={len(ans4)}"))
    check("c3_double_tap_reject_leaves_no_rule", lambda: not frappe.get_all(PR_DT, filters={"user": U["mgr_a"], "action": ACT4, "branch": wa}))
    if RD:
        res = race([O1, O2], lambda w: w.decide("refund", RD, "approve", "TEST F29G double tap refund"))
        rows = frappe.get_all("PARIS Audit Log", filters={"event": DECISION, "reference_name": RD}, pluck="name")
        own_log = frappe.get_all("PARIS Audit Log", filters={"event": "return_approval", "reference_name": RD}, pluck="name")
        check("c3_double_tap_on_a_real_refund_one_decision_one_inbox_log",
              lambda: (codes_of(res).count(200) == 1 and frappe.db.get_value("PARIS Return Approval", RD, "status") == "Approved" and len(rows) == 1
                       and len(own_log) == 1, f"{codes_of(res)} inbox rows={len(rows)} refund rows={len(own_log)} "
                       + " ".join(_short(x)[:120] for x in res if hasattr(x, "status_code") and x.status_code != 200)))
    else:
        _info("c3 refund double tap NOT TESTED: no draft TEST Sales Invoice could be made on this site")

    # ================================================================ claim 4 over HTTP on a real source (refund)
    if RS:
        rp = O1.decide("refund", RS + " ", "approve", "TEST F29G padded name")
        fresh()
        check("c4_http_padded_refund_name_refused", lambda: (rp.status_code != 200 and "BAD_PAYLOAD" in rp.text, _short(rp)))
        check("c4_http_padded_refund_unchanged_and_not_logged", lambda: (frappe.db.get_value("PARIS Return Approval", RS, "status") == "Pending"
                                                                          and all(x == RS for x in logged_refs(RS)), str([repr(x) for x in logged_refs(RS)])))
        rx = O1.decide("refund", RS, "approve", "TEST F29G exact name")
        fresh()
        check("c4_http_exact_refund_name_decided_positive_control", lambda: (rx.status_code == 200 and frappe.db.get_value("PARIS Return Approval", RS, "status") == "Approved"
                                                                             and logged_refs(RS) == [RS], _short(rx)[:160]))
        # R29 claim 6 positive control: a source with a branch field (refund: receiving_branch) is logged with its branch
        rlog = frappe.get_all("PARIS Audit Log", filters={"event": DECISION, "reference_name": RS}, fields=["branch"])
        check("c6_http_refund_decision_logged_with_its_branch_positive_control", lambda: (len(rlog) == 1 and rlog[0].branch == wa, str(rlog)))
    else:
        _info("c4 refund over HTTP NOT TESTED: no draft TEST Sales Invoice could be made on this site")

    # ================================================================ D-118 over real HTTP (Michael, 15 Dec): the owner's rule for a branch the person
    # does not work in is refused by the rule itself on the real request path (/api/resource); his own branch is the positive control
    ACT8 = f"T29GR-{TAG}".upper()

    def rule_http(branch):
        return O1.post("/api/resource/PARIS Permission Rule", data={"user": U["mgr_a"], "action": ACT8, "decision": "Grant", "branch": branch,
                                                                    "reason": f"TEST F29G D-118 rule over HTTP {TAG}"})
    rx8 = rule_http(wb)
    fresh()
    check("d118_http_owner_rule_for_a_branch_he_does_not_work_in_refused", lambda: (rx8.status_code != 200 and "NOT_HIS_BRANCH" in rx8.text, _short(rx8)))
    check("d118_http_no_rule_stored_for_the_other_branch", lambda: (not frappe.get_all(PR_DT, filters={"user": U["mgr_a"], "action": ACT8, "branch": wb}),
                                                                    str(frappe.get_all(PR_DT, filters={"user": U["mgr_a"], "action": ACT8}, fields=["branch", "decision"]))))
    ro8 = rule_http(wa)
    fresh()
    check("d118_http_owner_rule_for_his_own_branch_positive_control",
          lambda: (ro8.status_code == 200 and bool(frappe.get_all(PR_DT, filters={"user": U["mgr_a"], "action": ACT8, "branch": wa})), _short(ro8)[:160]))


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.flags.paris_f29_test_sources = False
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_f29g_runtime", "exec"), {"__name__": "__paris_f29g__"})

print("INFO paris_f29g end of script", flush=True)
