"""F29 (D-086) owner approvals inbox on a real site: piped into `bench --site frontend console` by paris-features.yml (fake data only, TEST users
with random passwords; only CHECK / INFO lines are printed; an unexpected error prints a FAIL line, never a traceback).
Checks: the registry and feature detection (a missing source is skipped, a broken one shows an error and hides nothing); the inbox calls the
document's OWN approve / reject (its refusal and step-up come back with the document's own code, nothing changes); reasons; decided items
cannot be decided again; only what the inbox lists is decided; the real sources of this base (refunds, permission requests); scope
(an ordinary user, a cashier even with a Grant, a branch manager without a grant, a granted manager sees only his own items and never the
owner-only sources, never decides another's item); D-097 Grant / Ask rules of the inbox itself; D-036; the badge; the daily reminder (queued
Pending, once a day, counts only); the owner-only setting.
D-118 (Michael, 15 Dec): a PARIS Permission Rule only for a branch the person works in (Grant / Ask / Block; refused NOT_HIS_BRANCH;
no branch and a chain-wide person unchanged; a rule of a branch he left cannot be changed, only deleted).
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import importlib.machinery
import secrets
import sys
import types

import frappe
from frappe.utils import add_to_date, getdate, now_datetime

SYS = "paris_f29"
TAG = secrets.token_hex(3)
FAKE = "paris_erp.f29_fake_source"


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
        frappe.db.rollback()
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
    email = f"f29.{key}.{TAG}@example.com"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"F29 {key}", "send_welcome_email": 0,
                        "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def owner_rule(owner_user, user, action, decision, branch=None):
    def mk():
        r = frappe.get_doc({"doctype": "PARIS Permission Rule", "user": user, "action": action, "decision": decision, "branch": branch,
                            "reason": f"TEST F29 rule for run {TAG} ({action} {decision})"})
        r.insert()
        frappe.db.commit()
        return r.name
    return as_user(owner_user, mk)


def make_profile(key, warehouse, users):
    """A TEST POS Profile of the warehouse listing the users (a branch-restricted person works in the branches of his profiles)."""
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    company = frappe.db.get_value("Warehouse", warehouse, "company")
    comp = frappe.get_doc("Company", company)
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST F29 C {key} {TAG}", "customer_type": "Individual",
                           "customer_group": base.customer_group, "territory": base.territory}).insert(ignore_permissions=True).name
    plist = "TEST RETAIL" if frappe.db.exists("Price List", "TEST RETAIL") else frappe.get_all("Price List", filters={"selling": 1, "enabled": 1}, pluck="name", limit=1)[0]
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST F29 {key} {TAG}", "company": company, "customer": cust, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": plist, "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                        "account_for_change_amount": get_bank_cash_account("Cash", company).get("account"), "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST F29 inbox profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def todo(user, label, hours_ago=0):
    t = frappe.get_doc({"doctype": "ToDo", "description": f"TEST F29 {label} {TAG}", "allocated_to": user, "status": "Open"})
    t.insert(ignore_permissions=True)
    if hours_ago:
        frappe.db.set_value("ToDo", t.name, "creation", add_to_date(now_datetime(), hours=-hours_ago), update_modified=False)
    return t.name


# ---------------------------------------------------------------- the fake source: a document with its OWN approval rules
def _fake_approve(name, note=None):
    from paris_erp.owner import is_owner
    d = frappe.get_doc("ToDo", name)
    if not (is_owner(frappe.session.user) or d.allocated_to == frappe.session.user):
        frappe.throw("[FAKE_RULE] only the person it is allocated to, or the owner, approves it", frappe.PermissionError)
    if frappe.flags.get("f29_fake_stepup"):
        frappe.throw("[STEP_UP_REQUIRED] the fake document needs a fresh code", frappe.PermissionError)
    if d.status != "Open":
        frappe.throw("[FAKE_STATE] already decided")
    d.status = "Closed"
    d.flags.ignore_permissions = True
    d.save()
    return {"status": d.status}


def _fake_reject(name, reason=None):
    d = frappe.get_doc("ToDo", name)
    if not reason or len(reason) < 10:
        frappe.throw("[FAKE_REASON] the fake document needs its own reason")
    d.status = "Cancelled"
    d.flags.ignore_permissions = True
    d.save()
    return {"status": d.status}


def install_fake():
    from paris_erp import approvals as A
    from paris_erp import approvals_logic as L
    m = types.ModuleType(FAKE)
    m.__spec__ = importlib.machinery.ModuleSpec(FAKE, None)
    m.approve, m.reject = _fake_approve, _fake_reject
    sys.modules[FAKE] = m
    A.TEST_SOURCES[:] = [
        L._src("f29_fake", "TEST fake source", FAKE, "ToDo", {"status": "Open", "description": ["like", f"%F29%{TAG}%"]}, by="allocated_to",
               on="creation", approve=L.call(FAKE + ".approve", "name", "note"), reject=L.call(FAKE + ".reject", "name", "reason")),
        L._src("f29_missing", "TEST missing source", "paris_erp.f29_not_installed_here", "PARIS F29 Nothing", {"status": "Pending"},
               approve=L.call("paris_erp.f29_not_installed_here.approve", "name")),
        L._src("f29_broken", "TEST broken source", FAKE, "ToDo", {"no_such_column_f29": 1}, approve=L.call(FAKE + ".approve", "name")),
    ]
    frappe.flags.paris_f29_test_sources = True


def items_of(res, source=None):
    return [x for x in res["items"] if source is None or x["source"] == source]


def state_of(res, key):
    return next((s["state"] for s in res["sources"] if s["key"] == key), None)


def refund_checks(A, OWNER, U, wa, si, pp):
    from paris_erp.pos_guard import cashier_api

    def return_approval(amount):
        with cashier_api():
            d = frappe.get_doc({"doctype": "PARIS Return Approval", "status": "Pending", "original_invoice": si, "receiving_branch": wa,
                                "receiving_pos_profile": pp, "reason": f"TEST F29 refund {TAG}", "requested_by": U["cashier"],
                                "requested_on": now_datetime(), "amount": amount, "qty": 1, "lines": "[]"})
            d.flags.ignore_links = d.flags.ignore_mandatory = d.flags.ignore_permissions = True
            d.insert()
        return d.name

    R1, R2 = return_approval(777.77), return_approval(333.33)
    refunds = {x["name"]: x for x in items_of(as_user(OWNER, A.inbox), "refund")}
    check("refund_listed_with_amount_and_branch", lambda: (R1 in refunds and abs(refunds[R1]["amount"] - 777.77) < 0.01 and refunds[R1]["branch"] == wa,
                                                          str(refunds.get(R1))))
    check("refund_approved_by_its_own_method", lambda: (as_user(OWNER, lambda: A.decide("refund", R1, "approve", "TEST ok"))["result"]["status"] == "approved"
                                                        and frappe.db.get_value("PARIS Return Approval", R1, "status") == "Approved", ""))
    check("refund_records_who_decided", lambda: (frappe.db.get_value("PARIS Return Approval", R1, "decided_by") == OWNER, ""))
    check("refund_decided_twice_refused", lambda: as_user(OWNER, lambda: raises(lambda: A.decide("refund", R1, "reject", "TEST second thoughts here"), "NOT_WAITING")))
    check("refund_reject_needs_reason", lambda: as_user(OWNER, lambda: raises(lambda: A.decide("refund", R2, "reject", ""), "REASON_REQUIRED")))
    check("refund_rejected_with_reason", lambda: (as_user(OWNER, lambda: A.decide("refund", R2, "reject", "TEST not the same item"))
                                                  and frappe.db.get_value("PARIS Return Approval", R2, ["status", "decision_note"]) == ("Rejected", "TEST not the same item"),
                                                  str(frappe.db.get_value("PARIS Return Approval", R2, ["status", "decision_note"]))))
    check("granted_manager_sees_no_refund_the_doctype_hides", lambda: not items_of(as_user(U["mgr_a"], A.inbox), "refund"))
    return R1          # R29 claim 6: its inbox decision row is the positive control of the logged branch


def run():
    from paris_erp import approvals as A
    from paris_erp import approvals_logic as L
    from paris_erp import audit_log
    from paris_erp import clock
    from paris_erp import owner as OW
    from paris_erp import permission_rules as PR
    frappe.set_user("Administrator")
    install_fake()
    whs = frappe.get_all("Warehouse", filters={"is_group": 0, "name": ["like", "TEST-WH-BR%"]}, pluck="name", order_by="name asc")
    if len(whs) < 2:
        whs = frappe.get_all("Warehouse", filters={"is_group": 0}, pluck="name", order_by="name asc")
    wa, wb = whs[-2], whs[-1]
    U = {"mgr_a": make_user("mgra", ["PARIS Branch Manager"]), "mgr_b": make_user("mgrb", ["PARIS Branch Manager"]),
         "cashier": make_user("cash", ["PARIS Cashier"]), "plain": make_user("plain", ["Sales User"]), "sysmgr": make_user("sys", ["System Manager"]),
         "owner_t": make_user("ownr", ["System Manager"])}
    frappe.db.commit()
    OWNER = OW.owner_account() or "Administrator"
    _info(f"branches A={wa} B={wb} owner={'designated' if OW.owner_account() else 'Administrator'}")
    TA, TB = todo(U["mgr_a"], "A1"), todo(U["mgr_b"], "B1")
    TA2, TB2 = todo(U["mgr_a"], "A2"), todo(U["mgr_b"], "B2")
    untagged = frappe.get_doc({"doctype": "ToDo", "description": f"TEST other {TAG}", "allocated_to": U["mgr_b"], "status": "Open"}).insert(ignore_permissions=True).name
    frappe.db.commit()

    # ---------------------------------------------------------------- registry and feature detection
    check("registry_sound", lambda: (L.registry_problems() == [], str(L.registry_problems())))
    res = as_user(OWNER, A.inbox)
    states = {s["key"]: s["state"] for s in res["sources"]}
    _info("sources " + ", ".join(f"{k}={v}" for k, v in states.items()))
    check("owner_inbox_lists_the_fake_items", lambda: ({TA, TB, TA2, TB2} <= {x["name"] for x in items_of(res, "f29_fake")},
                                                       str([x["name"] for x in items_of(res, "f29_fake")])))
    check("item_has_who_age_link", lambda: (all(x["by"] and x["age_hours"] is not None and x["link"].startswith("/app/") and x["link"].endswith("/" + x["name"]) for x in items_of(res, "f29_fake")), ""))
    check("untagged_document_not_listed", lambda: untagged not in {x["name"] for x in res["items"]})
    check("missing_source_skipped_cleanly", lambda: (states.get("f29_missing") == "not_installed", str(states.get("f29_missing"))))
    check("broken_source_shows_error_and_hides_nothing", lambda: (states.get("f29_broken") == "error" and states.get("f29_fake") == "ok", str(states)))
    # paris-lab merge (D-072 reason): F16 (advances) is installed on the merged site, so it must now be READ (ok), not skipped; the check follows
    # what is installed: a source whose doctype exists is ok, one whose doctype is absent is not_installed.
    check("features_not_on_this_branch_are_skipped", lambda: (all(states.get(k) == ("ok" if frappe.db.exists("DocType", dt) else "not_installed")
                                                                  for k, dt in (("advance", "PARIS Employee Advance"),)), str(states.get("advance"))))
    check("real_sources_of_this_base_present", lambda: (all(states.get(k) == "ok" for k in ("refund", "grant")),
                                                        str({k: states.get(k) for k in ("refund", "grant")})))
    check("badge_is_the_count", lambda: (as_user(OWNER, A.badge)["count"] == res["count"], f"{as_user(OWNER, A.badge)} vs {res['count']}"))
    check("oldest_first", lambda: [x["age_hours"] for x in res["items"]] == sorted([x["age_hours"] for x in res["items"]], reverse=True))

    # ---------------------------------------------------------------- who sees the inbox
    check("plain_user_refused", lambda: as_user(U["plain"], lambda: refused(A.inbox, "NOT_ALLOWED")))
    check("branch_manager_without_grant_refused", lambda: as_user(U["mgr_a"], lambda: refused(A.inbox, "NOT_ALLOWED")))
    check("cashier_refused", lambda: as_user(U["cashier"], lambda: refused(A.inbox, "NOT_ALLOWED")))
    owner_rule(OWNER, U["cashier"], "APR-VIEW", "Grant")
    check("cashier_refused_even_with_a_grant", lambda: as_user(U["cashier"], lambda: refused(A.inbox, "NOT_ALLOWED")))
    check("cashier_refused_decide_even_with_a_grant", lambda: as_user(U["cashier"], lambda: refused(lambda: A.decide("f29_fake", TA, "approve"), "NOT_ALLOWED")))
    check("nobody_grants_himself", lambda: as_user(U["mgr_a"], lambda: refused(lambda: frappe.get_doc({
        "doctype": "PARIS Permission Rule", "user": U["mgr_a"], "action": "APR-VIEW", "decision": "Grant",
        "reason": "TEST F29 self grant attempt"}).insert())))
    frappe.db.rollback()
    check("no_self_grant_stored", lambda: not frappe.db.exists("PARIS Permission Rule", {"user": U["mgr_a"], "action": "APR-VIEW"}))
    owner_rule(OWNER, U["mgr_a"], "APR-VIEW", "Grant")
    ra = as_user(U["mgr_a"], A.inbox)
    names_a = {x["name"] for x in items_of(ra, "f29_fake")}
    check("granted_manager_sees_his_own_items", lambda: ({TA, TA2} <= names_a, str(names_a)))
    check("granted_manager_never_sees_another_managers_items", lambda: (not ({TB, TB2} & names_a), str(names_a)))
    check("granted_manager_never_sees_owner_only_sources", lambda: (all(state_of(ra, k) == "owner_only" for k in ("grant", "month_close", "emergency"))
                                                                     and not items_of(ra, "grant"), str({k: state_of(ra, k) for k in ("grant", "emergency")})))
    check("view_grant_alone_gives_no_buttons", lambda: (all(not x["can_approve"] and not x["can_reject"] for x in ra["items"]), ""))
    check("view_grant_alone_cannot_decide", lambda: as_user(U["mgr_a"], lambda: refused(lambda: A.decide("f29_fake", TA, "approve"), "NOT_ALLOWED")))
    check("view_grant_alone_item_unchanged", lambda: frappe.db.get_value("ToDo", TA, "status") == "Open")
    owner_rule(OWNER, U["mgr_a"], "APR-DECIDE", "Grant")
    check("granted_manager_refused_another_managers_item", lambda: as_user(U["mgr_a"], lambda: refused(lambda: A.decide("f29_fake", TB, "approve"), "NOT_FOUND")))
    check("another_managers_item_unchanged", lambda: frappe.db.get_value("ToDo", TB, "status") == "Open")
    check("granted_manager_decides_his_own_item_positive_control", lambda: (as_user(U["mgr_a"], lambda: A.decide("f29_fake", TA, "approve"))["result"]["status"] == "Closed"
                                                                             and frappe.db.get_value("ToDo", TA, "status") == "Closed", ""))
    owner_rule(OWNER, U["mgr_b"], "APR-VIEW", "Ask")
    check("ask_rule_refuses_with_ask_owner", lambda: as_user(U["mgr_b"], lambda: refused(A.inbox, "ASK_OWNER")))
    owner_rule(OWNER, U["plain"], "APR-VIEW", "Block")
    check("block_rule_refuses", lambda: as_user(U["plain"], lambda: refused(A.inbox, "NOT_ALLOWED")))
    check("granted_manager_refused_owner_only_kind", lambda: as_user(U["mgr_a"], lambda: refused(lambda: A.decide("grant", "x", "reject", "TEST reason long enough"), "NOT_ALLOWED")))

    frappe.db.commit()
    # ---------------------------------------------------------------- the document's own rules apply through the inbox
    frappe.flags.f29_fake_stepup = True
    try:
        check("document_step_up_refusal_comes_back_unchanged", lambda: as_user(OWNER, lambda: refused(lambda: A.decide("f29_fake", TB, "approve"), "STEP_UP_REQUIRED")))
    finally:
        frappe.flags.f29_fake_stepup = False
    check("refused_item_still_waiting", lambda: frappe.db.get_value("ToDo", TB, "status") == "Open")
    check("owner_approves_after_step_up_positive_control", lambda: (as_user(OWNER, lambda: A.decide("f29_fake", TB, "approve", "fine"))["decision"] == "approve"
                                                                     and frappe.db.get_value("ToDo", TB, "status") == "Closed", ""))
    check("reject_without_reason_refused", lambda: as_user(OWNER, lambda: raises(lambda: A.decide("f29_fake", TB2, "reject"), "REASON_REQUIRED")))
    check("reject_with_short_reason_refused", lambda: as_user(OWNER, lambda: raises(lambda: A.decide("f29_fake", TB2, "reject", "no"), "REASON_REQUIRED")))
    check("reject_with_reason", lambda: (as_user(OWNER, lambda: A.decide("f29_fake", TB2, "reject", "TEST the receipt is not readable"))
                                         and frappe.db.get_value("ToDo", TB2, "status") == "Cancelled", ""))
    check("decided_item_cannot_be_decided_again", lambda: as_user(OWNER, lambda: raises(lambda: A.decide("f29_fake", TB, "reject", "TEST change of mind later"), "NOT_WAITING")))
    check("decided_item_stays_decided", lambda: frappe.db.get_value("ToDo", TB, "status") == "Closed")
    check("decided_items_leave_the_inbox", lambda: not ({TB, TB2, TA} & {x["name"] for x in as_user(OWNER, A.inbox)["items"]}))
    check("inbox_decides_only_what_it_lists", lambda: as_user(OWNER, lambda: raises(lambda: A.decide("f29_fake", untagged, "approve"), "NOT_WAITING")))
    check("unlisted_document_unchanged", lambda: frappe.db.get_value("ToDo", untagged, "status") == "Open")
    check("unknown_source_refused", lambda: as_user(OWNER, lambda: raises(lambda: A.decide("frappe.client", TA2, "approve"), "BAD_PAYLOAD")))
    check("unknown_decision_refused", lambda: as_user(OWNER, lambda: raises(lambda: A.decide("f29_fake", TA2, "delete"), "BAD_PAYLOAD")))
    check("missing_source_decide_refused", lambda: as_user(OWNER, lambda: raises(lambda: A.decide("f29_missing", "X", "approve"), "SOURCE_MISSING")))
    check("link_only_source_refused", lambda: as_user(OWNER, lambda: raises(lambda: A.decide("emergency", "X", "approve"), "DECIDE_ON_ITS_SCREEN")))
    check("decisions_logged", lambda: frappe.db.exists("PARIS Audit Log", {"event": "approval_inbox_decision", "reference_name": TB}))

    frappe.db.commit()
    # ---------------------------------------------------------------- a real source of this base: refunds (PARIS Return Approval)

    si = frappe.get_all("Sales Invoice", pluck="name", order_by="creation desc", limit_page_length=1)
    pp = frappe.get_all("POS Profile", pluck="name", order_by="name asc", limit_page_length=1)
    if not (si and pp):
        _info(f"refund decisions skipped: this site has no Sales Invoice ({len(si)}) or POS Profile ({len(pp)}) for the approval's own links")
        check("refund_source_present", lambda: (states.get("refund") == "ok", str(states.get("refund"))))
        R1 = None
    else:
        R1 = refund_checks(A, OWNER, U, wa, si[0], pp[0])
    frappe.db.commit()

    # ---------------------------------------------------------------- permission requests (D-097 Ask)
    ACT = f"T29-{TAG}".upper()
    # V29 (D-072): an Ask is approved from the inbox only for a branch the person works in (claim 2, f29g); this manager is listed on a
    # TEST POS Profile of branch A here, so the approval of his branch A request below tests what it tested before
    _info(f"manager A works in {wa}: profile {make_profile('A', wa, [U['mgr_a']])}")
    frappe.db.commit()
    owner_rule(OWNER, U["mgr_a"], ACT, "Ask")

    def ask(branch):
        return as_user(U["mgr_a"], lambda: audit_log.log("permission_ask", None, None, reason=f"TEST F29 doing {ACT}",
                                                         details={"action": ACT, "branch": branch, "user": U["mgr_a"]}, outcome="refused"))

    K1, K2, K3 = ask(wa), ask(wb), ask(None)
    frappe.db.commit()
    grants = {x["name"] for x in items_of(as_user(OWNER, A.inbox), "grant")}
    check("asks_listed_for_the_owner", lambda: ({K1, K2, K3} <= grants, str(grants)))
    check("granted_manager_cannot_answer_an_ask", lambda: as_user(U["mgr_a"], lambda: refused(lambda: A.decide("grant", K1, "approve"), "NOT_ALLOWED")))
    check("ask_before_is_ask", lambda: PR.decide(U["mgr_a"], ACT, (), wa) == "Ask")
    r = as_user(OWNER, lambda: A.decide("grant", K1, "approve", "TEST ok for today"))
    check("ask_approved_grants_that_branch_today", lambda: (PR.decide(U["mgr_a"], ACT, (), wa) == "Grant"
                                                            and str(frappe.db.get_value("PARIS Permission Rule", r["result"]["rule"], "valid_until")) == str(clock.today()), str(r)))
    check("ask_approval_keeps_the_owners_ask_rule_elsewhere", lambda: PR.decide(U["mgr_a"], ACT, (), wb) == "Ask")
    check("ask_answered_twice_refused", lambda: as_user(OWNER, lambda: raises(lambda: A.decide("grant", K1, "approve"), "ALREADY_ANSWERED")))
    check("ask_without_branch_needs_the_rule_screen", lambda: as_user(OWNER, lambda: raises(lambda: A.decide("grant", K3, "approve"), "ASK_RULE_EDIT")))
    check("ask_rejected_with_reason", lambda: (as_user(OWNER, lambda: A.decide("grant", K2, "reject", "TEST not this week please"))["decision"] == "reject"
                                               and PR.decide(U["mgr_a"], ACT, (), wb) == "Ask", ""))
    check("ask_reject_positive_control_no_branch", lambda: as_user(OWNER, lambda: A.decide("grant", K3, "reject", "TEST ask me another day"))["decision"] == "reject")
    check("answered_asks_leave_the_inbox", lambda: not ({K1, K2, K3} & {x["name"] for x in items_of(as_user(OWNER, A.inbox), "grant")}))

    frappe.db.commit()
    # ---------------------------------------------------------------- D-118 (Michael, 15 Dec): a PARIS Permission Rule (Grant / Ask / Block) is
    # set only for a branch the person works in (the same "works in" as the F29 NOT_HIS_BRANCH fix: a branch-restricted person's branches are
    # the warehouses of his POS Profiles; a chain-wide person, e.g. an accountant, is not limited here, D-114 is built on its own branch).
    # A rule with no branch (chain-wide) is unchanged. The check sits on the rule itself (every route); the owner makes these rules.
    from paris_erp import branch as B
    ACT8 = f"T29R-{TAG}".upper()

    def rule_by_owner(user, decision, branch, action=ACT8):
        return as_user(OWNER, lambda: frappe.get_doc({"doctype": "PARIS Permission Rule", "user": user, "action": action, "decision": decision,
                                                      "branch": branch, "reason": f"TEST F29 D-118 rule for run {TAG}"}).insert().name)

    def refused_rule(fn):
        """Refused with NOT_HIS_BRANCH (rolled back); a rule that is NOT refused is committed, as a real request would, so the checks after it see it."""
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            frappe.db.rollback()
            return ("NOT_HIS_BRANCH" in str(e)), _err(e)
        frappe.db.commit()
        return False, "not refused"

    def allowed_rule(fn):
        try:
            name = fn()
        except Exception as e:  # noqa: BLE001
            frappe.db.rollback()
            return False, _err(e)
        frappe.db.commit()
        return bool(name), str(name)

    U["acc"] = make_user("acc", ["Accounts User"])
    U["left"] = make_user("left", ["PARIS Branch Manager"])
    frappe.db.commit()
    PL = make_profile("L", wb, [U["left"]])
    frappe.db.commit()
    check("d118_setup_manager_a_works_in_branch_a_only", lambda: (as_user(U["mgr_a"], lambda: B.user_branches(U["mgr_a"])) == [wa] and B.is_restricted(U["mgr_a"]),
                                                                  str(as_user(U["mgr_a"], lambda: B.user_branches(U["mgr_a"])))))
    check("d118_setup_manager_b_works_in_no_branch", lambda: (as_user(U["mgr_b"], lambda: B.user_branches(U["mgr_b"])) == [] and B.is_restricted(U["mgr_b"]), ""))
    check("d118_setup_accountant_is_chain_wide", lambda: not B.is_restricted(U["acc"]))
    for dec in ("Grant", "Ask", "Block"):
        check(f"d118_{dec.lower()}_rule_for_a_branch_he_does_not_work_in_refused",
              lambda dec=dec: refused_rule(lambda: rule_by_owner(U["mgr_a"], dec, wb)))
    check("d118_no_rule_stored_for_the_other_branch", lambda: (not frappe.get_all("PARIS Permission Rule", filters={"user": U["mgr_a"], "action": ACT8, "branch": wb}),
                                                               str(frappe.get_all("PARIS Permission Rule", filters={"user": U["mgr_a"], "action": ACT8}, fields=["branch", "decision"]))))
    check("d118_rule_for_his_own_branch_positive_control", lambda: allowed_rule(lambda: rule_by_owner(U["mgr_a"], "Grant", wa)))
    check("d118_rule_for_his_own_branch_applies_positive_control", lambda: PR.decide(U["mgr_a"], ACT8, (), wa) == "Grant")
    check("d118_rule_without_branch_unchanged_positive_control", lambda: allowed_rule(lambda: rule_by_owner(U["mgr_a"], "Ask", None)))
    check("d118_rule_without_branch_applies_elsewhere_positive_control", lambda: PR.decide(U["mgr_a"], ACT8, (), wb) == "Ask")
    check("d118_person_on_no_branch_refused_a_branch_rule", lambda: refused_rule(lambda: rule_by_owner(U["mgr_b"], "Grant", wa)))
    check("d118_person_on_no_branch_rule_without_branch_positive_control", lambda: allowed_rule(lambda: rule_by_owner(U["mgr_b"], "Grant", None)))
    check("d118_chain_wide_accountant_rule_for_any_branch_control", lambda: allowed_rule(lambda: rule_by_owner(U["acc"], "Grant", wb)))
    check("d118_rule_for_the_branch_he_works_in_positive_control", lambda: allowed_rule(lambda: rule_by_owner(U["left"], "Grant", wb)))
    LR = frappe.db.get_value("PARIS Permission Rule", {"user": U["left"], "action": ACT8, "branch": wb}, "name")
    frappe.db.set_value("POS Profile", PL, "disabled", 1, update_modified=False)      # he no longer works in branch B
    frappe.db.commit()

    def change_left(decision):
        def go():
            d = frappe.get_doc("PARIS Permission Rule", LR)
            d.decision = decision
            d.save()
            return d.name
        return as_user(OWNER, go)
    check("d118_setup_he_left_the_branch", lambda: (bool(LR) and as_user(U["left"], lambda: B.user_branches(U["left"])) == [], str(LR)))
    check("d118_rule_of_a_branch_he_left_cannot_be_changed", lambda: refused_rule(lambda: change_left("Ask")))
    check("d118_rule_of_a_branch_he_left_unchanged", lambda: frappe.db.get_value("PARIS Permission Rule", LR, "decision") == "Grant")

    def delete_left():
        as_user(OWNER, lambda: frappe.delete_doc("PARIS Permission Rule", LR))
        frappe.db.commit()
        return not frappe.db.exists("PARIS Permission Rule", LR)
    check("d118_rule_of_a_branch_he_left_can_be_deleted_positive_control", delete_left)

    frappe.db.commit()
    # ================================================================ R29: free Gemini's claims on the pre-fix F29 code, tested on the CURRENT code
    # (docs/reviews/R29_free_gemini_calibration.md). Each check proves or disproves one claim; a positive control beside every refusal.
    import time
    from frappe.utils import add_days, get_datetime

    def rule_full(user, action, decision, branch=None, valid_until=None):
        def mk():
            r = frappe.get_doc({"doctype": "PARIS Permission Rule", "user": user, "action": action, "decision": decision, "branch": branch,
                                "valid_until": valid_until, "reason": f"TEST F29 R29 {decision} rule for run {TAG}"})
            r.insert()
            return r.name
        name = as_user(OWNER, mk)
        frappe.db.commit()
        return name

    def ask2(user, action, branch):
        name = as_user(user, lambda: audit_log.log("permission_ask", None, None, reason=f"TEST F29 R29 doing {action}",
                                                   details={"action": action, "branch": branch, "user": user}, outcome="refused"))
        frappe.db.commit()
        return name

    def attempt(fn):
        """The call's answer, or {"error": ...} (rolled back): one unexpected refusal never stops the checks after it."""
        try:
            r = fn()
            frappe.db.commit()
            return r
        except Exception as e:  # noqa: BLE001
            frappe.db.rollback()
            return {"error": _err(e), "result": {}, "decision": None}

    def rule_rows(rule):
        out = []
        for r in frappe.get_all("PARIS Audit Log", filters={"event": "permission_rule", "reference_name": rule}, fields=["reason", "details"], order_by="logged_at asc"):
            try:
                d = frappe.parse_json(r.details or "{}")
            except Exception:  # noqa: BLE001
                d = {}
            out.append((d.get("before"), d.get("after"), r.reason, d.get("valid_until")))
        return out

    # ---------------------------------------------------------------- claim 4.2: approving an Ask when an expired / non-live rule of that branch exists
    yesterday = add_days(clock.today(), -1)
    ACT_E = f"T29E-{TAG}".upper()
    rule_full(U["mgr_a"], ACT_E, "Ask")
    BLK = rule_full(U["mgr_a"], ACT_E, "Block", wa, yesterday)
    check("c42_setup_an_expired_block_counts_as_none", lambda: PR.decide(U["mgr_a"], ACT_E, (), wa) == "Ask")
    KE = ask2(U["mgr_a"], ACT_E, wa)
    re_ = attempt(lambda: as_user(OWNER, lambda: A.decide("grant", KE, "approve", "TEST R29 ok for today")))
    check("c42_fact_approving_renews_the_owners_expired_block_as_a_grant_for_today",
          lambda: (re_["result"].get("rule") == BLK and frappe.db.get_value("PARIS Permission Rule", BLK, ["decision", "valid_until"]) == ("Grant", getdate(clock.today()))
                   and PR.decide(U["mgr_a"], ACT_E, (), wa) == "Grant", str(re_)))
    check("c42_the_old_block_stays_in_the_audit_log", lambda: (
        [x[:2] for x in rule_rows(BLK)] == [(None, "Block"), ("Block", "Grant")] and rule_rows(BLK)[0][2] == f"TEST F29 R29 Block rule for run {TAG}"
        and rule_rows(BLK)[0][3] == str(yesterday), str(rule_rows(BLK))))
    ACT_L = f"T29L-{TAG}".upper()
    rule_full(U["mgr_a"], ACT_L, "Ask")
    KL = ask2(U["mgr_a"], ACT_L, wa)          # asked while the general Ask rule applied; the owner then blocked branch A
    LBLK = rule_full(U["mgr_a"], ACT_L, "Block", wa)
    check("c42_live_block_stops_the_approval", lambda: as_user(OWNER, lambda: raises(lambda: A.decide("grant", KL, "approve", "TEST R29 ok for today"), "ASK_RULE_EDIT")))
    frappe.db.rollback()
    check("c42_live_block_unchanged", lambda: (frappe.db.get_value("PARIS Permission Rule", LBLK, ["decision", "valid_until"]) == ("Block", None)
                                               and PR.decide(U["mgr_a"], ACT_L, (), wa) == "Block", ""))
    check("c42_request_under_a_live_block_can_be_rejected_positive_control",
          lambda: as_user(OWNER, lambda: A.decide("grant", KL, "reject", "TEST R29 this branch is blocked"))["decision"] == "reject")
    frappe.db.commit()
    ACT_S = f"T29S-{TAG}".upper()
    rule_full(U["mgr_a"], ACT_S, "Ask")
    SBLK = rule_full(U["mgr_a"], ACT_S, "Block", wa)
    # the state of a rule made for an EARLIER User record with the same id (R9-3: it never applies to the new record); written directly here
    frappe.db.set_value("PARIS Permission Rule", SBLK, "user_creation", "2001-01-01 00:00:00", update_modified=False)
    frappe.db.commit()
    check("c42_setup_a_rule_of_an_earlier_user_record_counts_as_none", lambda: PR.decide(U["mgr_a"], ACT_S, (), wa) == "Ask")
    KS = ask2(U["mgr_a"], ACT_S, wa)

    def stale_approve():
        try:
            r = as_user(OWNER, lambda: A.decide("grant", KS, "approve", "TEST R29 ok for today"))
        except Exception as e:  # noqa: BLE001
            frappe.db.rollback()
            return ("ASK_RULE_EDIT" in str(e)), "refused: " + _err(e)
        frappe.db.commit()
        return PR.decide(U["mgr_a"], ACT_S, (), wa) == "Grant", f"approved {r} but the person's decision for branch A is {PR.decide(U['mgr_a'], ACT_S, (), wa)}"
    check("c42_approval_never_reports_a_grant_that_does_not_apply", stale_approve)
    check("c42_rule_of_an_earlier_user_record_not_renewed", lambda: (frappe.db.get_value("PARIS Permission Rule", SBLK, "decision") == "Block",
                                                                      str(frappe.db.get_value("PARIS Permission Rule", SBLK, ["decision", "valid_until"]))))

    # ---------------------------------------------------------------- claims 4.1 / 4.3: several open asks of the same person, action and branch
    ACT_D = f"T29D-{TAG}".upper()
    rule_full(U["mgr_a"], ACT_D, "Ask")
    KD1 = ask2(U["mgr_a"], ACT_D, wa)
    time.sleep(1.2)
    KD2 = ask2(U["mgr_a"], ACT_D, wa)
    gd = {x["name"] for x in items_of(as_user(OWNER, A.inbox), "grant")}
    check("c41_only_the_newest_of_duplicate_asks_is_listed", lambda: (KD2 in gd and KD1 not in gd, f"{KD1 in gd} {KD2 in gd}"))
    rd = attempt(lambda: as_user(OWNER, lambda: A.decide("grant", KD2, "approve", "TEST R29 ok for today")))

    def answered(k):
        return len(frappe.get_all("PARIS Audit Log", filters={"event": "approval_ask_answered", "reference_doctype": "PARIS Audit Log", "reference_name": k}))
    check("c43_one_answer_covers_every_duplicate", lambda: ((answered(KD1), answered(KD2)) == (1, 1), f"{answered(KD1)} {answered(KD2)} {rd}"))
    check("c43_one_rule_for_the_duplicates", lambda: len(frappe.get_all("PARIS Permission Rule", filters={"user": U["mgr_a"], "action": ACT_D, "branch": wa})) == 1)
    check("c43_one_notice_to_the_person", lambda: (len(frappe.get_all("Notification Log", filters={"for_user": U["mgr_a"], "subject": ["like", f"%{ACT_D}%"]})) == 1,
                                                   str(len(frappe.get_all("Notification Log", filters={"for_user": U["mgr_a"], "subject": ["like", f"%{ACT_D}%"]})))))
    check("c43_the_older_duplicate_cannot_be_answered_again", lambda: as_user(OWNER, lambda: raises(lambda: A.decide("grant", KD1, "approve"), "ALREADY_ANSWERED")))
    frappe.db.rollback()

    # ---------------------------------------------------------------- claim 6: the audit branch of a source whose branch comes from its POS Profile
    PA_ = as_user(U["mgr_a"], lambda: B.profiles_of_user(U["mgr_a"]))[0]
    company = frappe.db.get_value("POS Profile", PA_, "company")
    cm = frappe.get_doc({"doctype": "PARIS Cash Move", "direction": "Out", "amount": 611, "approval_status": "Pending", "company": company, "pos_profile": PA_,
                         "posting_date": str(frappe.utils.today()), "note": f"TEST F29 CM {TAG}"})
    cm.flags.ignore_validate = cm.flags.ignore_links = cm.flags.ignore_mandatory = cm.flags.ignore_permissions = True
    cm.insert()          # TEST row (the controller's own validate needs an open shift; the fake source below never writes it)
    frappe.db.commit()
    real_cm = L.by_key()["cash_move"]
    check("c6_fact_the_cash_move_source_takes_its_branch_from_the_pos_profile", lambda: (real_cm.branch is None and real_cm.branch_from_profile == "pos_profile",
                                                                                         f"{real_cm.branch} {real_cm.branch_from_profile}"))
    sys.modules[FAKE].approve_cm = lambda cash_move, approve=1: {"status": "fake decision, nothing written", "cash_move": cash_move}
    A.TEST_SOURCES.append(L._src("f29_cm", "TEST cash move source", FAKE, "PARIS Cash Move", {"approval_status": "Pending", "docstatus": 0,
                                 "note": ["like", f"%F29 CM {TAG}%"]}, amount="amount", branch_from_profile="pos_profile", by="owner", on="creation",
                                 approve=L.call(FAKE + ".approve_cm", "cash_move", None, {"approve": 1})))
    cmi = {x["name"]: x for x in items_of(as_user(OWNER, A.inbox), "f29_cm")}
    check("c6_listing_gives_the_cash_move_its_branch_positive_control", lambda: (cm.name in cmi and cmi[cm.name]["branch"] == wa, str(cmi.get(cm.name))))
    rc6 = attempt(lambda: as_user(OWNER, lambda: A.decide("f29_cm", cm.name, "approve", "TEST R29 cash move")))
    _info(f"c6 decide answer: {str(rc6)[:200]}")
    cmlog = frappe.get_all("PARIS Audit Log", filters={"event": "approval_inbox_decision", "reference_name": cm.name}, fields=["branch"])
    check("c6_decision_logged_with_the_branch_of_its_pos_profile", lambda: (len(cmlog) == 1 and cmlog[0].branch == wa, str(cmlog)))
    if R1:
        rlog = frappe.get_all("PARIS Audit Log", filters={"event": "approval_inbox_decision", "reference_name": R1}, fields=["branch"])
        check("c6_refund_decision_logged_with_its_branch_positive_control", lambda: (len(rlog) == 1 and rlog[0].branch == wa, str(rlog)))
    A.TEST_SOURCES[:] = [s for s in A.TEST_SOURCES if s.key != "f29_cm"]

    # ---------------------------------------------------------------- claim 10: naive / aware datetimes in age_hours
    check("c10_now_datetime_is_naive", lambda: (now_datetime().tzinfo is None, str(now_datetime())))
    check("c10_stored_datetimes_are_read_back_naive", lambda: (get_datetime(frappe.db.get_value("ToDo", TA2, "creation")).tzinfo is None
                                                               and get_datetime(str(frappe.db.get_value("ToDo", TA2, "creation"))).tzinfo is None, ""))
    check("c10_every_inbox_item_has_an_age_positive_control", lambda: all(isinstance(x["age_hours"], float) for x in as_user(OWNER, A.inbox)["items"]))

    # ---------------------------------------------------------------- claim 8.3: scheduled() is a scheduler job only (its commit is the job's own)
    check("c83_scheduled_is_not_whitelisted", lambda: refused(lambda: frappe.is_whitelisted(A.scheduled)))
    check("c83_inbox_is_whitelisted_positive_control", lambda: frappe.is_whitelisted(A.inbox) is None)

    frappe.db.commit()
    # ---------------------------------------------------------------- the daily reminder (queued Pending, once a day, counts only)
    # 25 Dec (D-072; paris-features run 51741154292 attempt 1): the site's OWN job (cron "0 9 * * *" site time, hooks.py) may run during the CI
    # run before this block, queueing today's reminder and its PARIS Audit Log row, which the once-a-day guard reads: then the first reminder of
    # the day can no longer be made here and both c5 checks failed. The block is made independent of the site's job WITHOUT touching any audit
    # row and without loosening a check: (1) the scheduler is paused for the block (restored in finally), so the job cannot run in the middle
    # of it; (2) the claim runs on the SAME guard over a window that starts at this block (approvals.scheduled(since=t0); the job itself is
    # called without it and keeps the whole day; the window can only move later within the day, see approvals_logic.reminder_window_start);
    # (3) the old setup check c5_setup_no_reminder_yet_today still runs, unchanged, whenever the site's job made no reminder today; when it
    # did, that earlier reminder is shown as INFO and the same setup check is made over the block's window (no reminder message and no
    # reminder audit row since t0); (4) at the end, the only reminder row of the window must be the one this block made (a job that slipped in
    # despite the pause is a FAIL, not hidden).
    from frappe.installer import update_site_config

    paused_before = frappe.conf.get("pause_scheduler")
    old = todo(U["mgr_a"], "OLD", hours_ago=3)
    had_h = frappe.db.get_single_value("PARIS Settings", "approvals_reminder_hours")
    frappe.db.set_single_value("PARIS Settings", "approvals_reminder_hours", 1, update_modified=False)
    frappe.db.commit()
    try:
        update_site_config("pause_scheduler", 1)          # the site's own daily job would race this block (B2 lesson); restored in finally
        frappe.conf["pause_scheduler"] = 1
        check("c5_setup_the_scheduler_is_paused_for_this_block", lambda: (frappe.get_site_config().get("pause_scheduler") == 1, ""))
        flt_today = str(clock.today())
        t0 = now_datetime()           # the block's own start, in the clock the guard's audit rows use (audit_log: now_datetime)
        earlier = frappe.get_all("PARIS Audit Log", filters={"event": A.REMINDER_EVENT, "logged_at": [">=", flt_today]}, fields=["name", "logged_at"],
                                 order_by="logged_at asc")
        # R29 claim 5 (added; no existing check changed, D-072): another source's message starting with the same words as the reminder
        # must not suppress the inbox's own reminder of the day; the once-a-day guard still holds (positive control)
        pre = frappe.get_all("PARIS WhatsApp Message", filters={"message": ["like", L.MARKER + "%"], "creation": [">=", flt_today]}, pluck="name")
        if not earlier:
            check("c5_setup_no_reminder_yet_today", lambda: (not pre, str(pre)))
        else:
            _info(f"c5 the site's own daily job already reminded today before this block ({len(earlier)} reminder audit row(s), first at "
                  f"{earlier[0].logged_at}; {len(pre)} reminder message(s)): the claim runs on the same guard over the window from {t0}")
        pre_w = frappe.get_all("PARIS WhatsApp Message", filters={"message": ["like", L.MARKER + "%"], "creation": [">=", str(t0)]}, pluck="name")
        rows_w = frappe.get_all("PARIS Audit Log", filters={"event": A.REMINDER_EVENT, "logged_at": [">=", str(t0)]}, pluck="name")
        check("c5_setup_no_reminder_yet_in_the_blocks_window", lambda: (not pre_w and not rows_w, f"{pre_w} {rows_w}"))
        fm = frappe.get_doc({"doctype": "PARIS WhatsApp Message", "status": "Pending", "phone": "(TEST)", "customer_name": "TEST another source",
                             "message": f"{L.MARKER} (TEST another source's own message {secrets.token_hex(3)})"})
        fm.flags.ignore_permissions = fm.flags.ignore_mandatory = fm.flags.ignore_links = True
        fm.insert()
        frappe.db.commit()
        got5 = A.scheduled(since=t0)
        check("c5_another_sources_message_with_the_same_words_does_not_suppress_the_reminder", lambda: (bool(got5) and got5 != fm.name, f"scheduled() returned {got5}"))
        check("c5_the_reminder_is_still_once_a_day_positive_control", lambda: A.scheduled(since=t0) is None)
        check("c5_the_jobs_own_path_is_once_a_day_too_positive_control", lambda: A.scheduled() is None)
        rows_w = frappe.get_all("PARIS Audit Log", filters={"event": A.REMINDER_EVENT, "logged_at": [">=", str(t0)]}, fields=["reference_name"])
        check("c5_the_only_reminder_of_the_window_is_this_blocks", lambda: ([r.reference_name for r in rows_w] == [got5], str(rows_w)))
        before = frappe.get_all("PARIS WhatsApp Message", filters={"message": ["like", L.MARKER + "%"], "creation": [">=", flt_today]}, pluck="name")
        A.scheduled()
        after = frappe.get_all("PARIS WhatsApp Message", filters={"message": ["like", L.MARKER + "%"], "creation": [">=", flt_today]},
                               fields=["name", "status", "message"])
        new = [m for m in after if m.name not in before]
        check("reminder_queued_once", lambda: (len(after) == max(1, len(before)) and (bool(new) or bool(before)), f"before={len(before)} after={len(after)}"))
        check("reminder_is_pending_not_sent", lambda: all(m.status == "Pending" for m in after))
        check("reminder_has_counts_only", lambda: (all(x not in (m.message or "") for m in after for x in ("777.77", "333.33", old, TAG)), ""))
        A.scheduled()
        check("reminder_not_repeated_the_same_day", lambda: len(frappe.get_all("PARIS WhatsApp Message", filters={"message": ["like", L.MARKER + "%"],
                                                                                                                    "creation": [">=", flt_today]})) == len(after))
    finally:
        frappe.db.set_single_value("PARIS Settings", "approvals_reminder_hours", had_h or 24, update_modified=False)
        frappe.db.commit()
        try:
            update_site_config("pause_scheduler", paused_before if paused_before is not None else 0)
            frappe.conf["pause_scheduler"] = paused_before if paused_before is not None else 0
        except Exception as exc:  # noqa: BLE001
            _info(f"c5 cleanup scheduler: {str(exc)[:80]}")

    # ---------------------------------------------------------------- the owner-only setting
    check("setting_range_checked", lambda: raises(lambda: A.validate_settings(frappe._dict({"approvals_reminder_hours": 9999})), "BAD_PAYLOAD"))
    check("setting_default_accepted", lambda: A.validate_settings(frappe._dict({"approvals_reminder_hours": 0})) is None)

    def change_hours(user, v):
        def go():
            s = frappe.get_doc("PARIS Settings")
            s.approvals_reminder_hours = v
            s.limit_change_reason = f"TEST F29 reminder hours change for run {TAG}"
            s.flags.ignore_permissions = True
            s.save()
        return as_user(user, go)

    check("non_owner_system_manager_cannot_change_the_setting", lambda: refused(lambda: change_hours(U["sysmgr"], 5), "OWNER_ONLY"))
    frappe.db.rollback()
    check("setting_unchanged", lambda: int(frappe.db.get_single_value("PARIS Settings", "approvals_reminder_hours") or 24) == int(had_h or 24))

    # ---------------------------------------------------------------- D-036: once an owner is designated
    had_owner = OW.owner_account()
    try:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        check("d036_owner_designated_for_this_block", lambda: bool(OW.owner_account()))
        check("d036_system_manager_refused", lambda: as_user(U["sysmgr"], lambda: refused(A.inbox, "COMPANY_FIGURES")))
        check("d036_system_manager_refused_decide", lambda: as_user(U["sysmgr"], lambda: refused(lambda: A.decide("f29_fake", TA2, "approve"), "COMPANY_FIGURES")))
        if not had_owner:
            check("d036_administrator_refused", lambda: refused(A.inbox, "COMPANY_FIGURES"))
        check("d036_owner_reads_the_inbox_positive_control", lambda: isinstance(as_user(OW.owner_account(), A.inbox)["items"], list))
        check("d036_item_unchanged", lambda: frappe.db.get_value("ToDo", TA2, "status") == "Open")
    finally:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", None, update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.flags.paris_f29_test_sources = False
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_f29_runtime", "exec"), {"__name__": "__paris_f29__"})

print("INFO paris_f29 end of script", flush=True)
