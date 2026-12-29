"""SHIFT-1 (owner decision D-132, Michael, 20 Dec 2026, option A): the cashier opens his own shift through narrow PARIS checks.

The cashier never gets ERPNext's broad Sales Manager role. Every POS Opening Entry a branch-restricted user (cashier, a branch manager
who sells, any user who is not chain-wide) makes passes the SAME narrow checks, check_opening() below, whatever route made it:
1. the caller: signed in, holds PARIS Cashier, is listed on that POS Profile (Applicable for Users), the profile exists, is enabled and
   has a branch (its warehouse) of its own company, the branch is one of his; the shift is in his own name;
2. the amounts (shift_open_logic: a plain number >= 0 per mode of the profile, at most 2 decimals, a sane ceiling);
3. locks the caller's User row, then the POS Profile row (always in that order), and re-reads the open shifts with a LOCKING read
   (an ordinary read would see the transaction's old snapshot): no open shift of his own anywhere, none on the profile;
4. logs it (PARIS Audit Log: shift_opened with the amounts, shift_open_refused for a refusal; both with before / after).
Two openings at once for the same cashier or profile give one shift: the second waits on the lock and then sees the first.

The routes:
- paris_erp.api.pos.open_shift -> open_for(): the checks, then insert + submit with ignore_permissions only inside the writing guard
  _opening() (the cashier screen's path);
- the cashier's own POS Opening Entry (REST /api/resource, frappe.client, ERPNext's create_opening_voucher, a submit of a draft, a code path
  with ignore_permissions): guard_opening() (doc_events before_insert / before_submit) runs the same check_opening() on the document and
  refuses it with the same codes; log_opening() (on_submit) writes the shift_opened row. The PARIS Cashier role keeps the create / submit
  right it held before SHIFT-1, so the HTTP suites and the cashier's existing route work unchanged, now behind these checks.
The owner (System Manager), Accounts Manager / User and Administrator (chain-wide: branch.is_restricted is False) keep their existing
path: ERPNext's own validation, unchanged. Closing is unchanged: paris_erp.api.pos.close_shift."""
from contextlib import contextmanager

import frappe
from frappe import _
from frappe.utils import cint, now_datetime, today

from paris_erp import audit_log
from paris_erp import branch as B
from paris_erp import shift_open_logic as L

CASHIER_ROLE = "PARIS Cashier"
OPENING = "POS Opening Entry"
PATH = "paris_erp.api.pos.open_shift"
DOC_PATH = "POS Opening Entry saved by the user (REST / frappe.client / create_opening_voucher)"
PERMISSION_CODES = ("PERMISSION", "NOT_A_CASHIER")


# ---------------------------------------------------------------- the writing guard
@contextmanager
def _opening():
    prev = getattr(frappe.local, "paris_shift_opening", 0) or 0
    frappe.local.paris_shift_opening = prev + 1
    try:
        yield
    finally:
        frappe.local.paris_shift_opening = prev


def in_opening():
    return bool(getattr(frappe.local, "paris_shift_opening", 0))


def _skip():
    return bool(frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch or frappe.flags.in_uninstall)


# ---------------------------------------------------------------- the shared checks
def _open_shift_of(user):
    """Name of the user's open shift (the state before), for the log."""
    try:
        return frappe.db.get_value(OPENING, {"user": user, "docstatus": 1, "status": "Open"}, "name") or "no"
    except Exception:  # noqa: BLE001
        return "unknown"


def _refuse(fail, code, message, pos_profile=None, log=True, ref=None, route=PATH):
    if log:
        user = frappe.session.user
        known = isinstance(pos_profile, str) and bool(frappe.db.exists("POS Profile", pos_profile))
        audit_log.defer("shift_open_refused", OPENING, ref or "(new)", reason=f"{code}: {message}"[:500], pos_profile=pos_profile if known else None,
                        details={"control": "SHIFT-1 (D-132)", "route": route, "code": code, "message": message, "user": user,
                                 "before": {"open shift": _open_shift_of(user)}, "after": {"open shift": "refused", "code": code}})
    fail(code, message)


def _lock(user, pos_profile):
    """User row first, then the POS Profile row (one order everywhere: no deadlock between two openings)."""
    frappe.db.sql("select name from `tabUser` where name = %s for update", (user,))
    frappe.db.sql("select name from `tabPOS Profile` where name = %s for update", (pos_profile,))


def _open_now(user, pos_profile):
    """Open shifts of this user (anywhere) or on this profile, read with a LOCKING read after _lock (latest committed rows): a submitted
    opening with no submitted, not failed closing (review 9 R9-1: the status field is not trusted)."""
    return frappe.db.sql("select poe.name, poe.user, poe.pos_profile, poe.period_start_date from `tabPOS Opening Entry` poe "
                         "where poe.docstatus = 1 and (poe.user = %s or poe.pos_profile = %s) "
                         "and not exists (select 1 from `tabPOS Closing Entry` pce where pce.pos_opening_entry = poe.name "
                         "and pce.docstatus = 1 and ifnull(pce.status, '') != 'Failed') "
                         "order by poe.period_start_date desc for update", (user, pos_profile), as_dict=True)


def _is_lock_error(e):
    try:
        return bool(frappe.db.is_deadlocked(e) or frappe.db.is_timedout(e))
    except Exception:  # noqa: BLE001
        return False


def check_caller(pos_profile, fail, ref=None, route=PATH):
    """Who may open a shift on this profile (logged refusals). Returns (profile document, branch)."""
    user = frappe.session.user
    if not user or user == "Guest":
        _refuse(fail, "PERMISSION", "sign in first", log=False)
    if not pos_profile or not isinstance(pos_profile, str) or not frappe.db.exists("POS Profile", pos_profile):
        _refuse(fail, "BAD_PAYLOAD", f"POS Profile {pos_profile!r} does not exist", log=False)
    r = {"pos_profile": pos_profile, "ref": ref, "route": route}
    from paris_erp import owner_till

    own_drawer = owner_till.is_owner_drawer(pos_profile)
    if owner_till.owner_himself():
        # D-148: the owner sells from his own account, in his own drawer only (never in a cashier's drawer or shift), whatever his roles
        if not own_drawer:
            _refuse(fail, "OWNER_USE_OWN_DRAWER", f"{pos_profile} is a cashier's drawer; the owner sells in his own drawer (D-148)", **r)
    elif own_drawer:
        # review: nobody else opens in it, an impersonation or a token in the owner's name included
        _refuse(fail, "OWNER_ONLY", f"{pos_profile} is the owner's own drawer; only the owner signed in as himself uses it (D-148)", **r)
    elif CASHIER_ROLE not in frappe.get_roles(user):
        _refuse(fail, "NOT_A_CASHIER", f"{user} does not hold the {CASHIER_ROLE} role", **r)
    if not frappe.db.exists("POS Profile User", {"parent": pos_profile, "parenttype": "POS Profile", "user": user}):
        _refuse(fail, "PERMISSION", f"{user} is not a cashier of POS Profile {pos_profile}", **r)
    profile = frappe.get_doc("POS Profile", pos_profile)
    if cint(profile.disabled):
        _refuse(fail, "PERMISSION", f"POS Profile {pos_profile} is disabled", **r)
    branch = B.branch_of_profile(pos_profile)
    if not branch or not profile.company or frappe.db.get_value("Warehouse", branch, "company") != profile.company:
        _refuse(fail, "POS_PROFILE_SETUP", f"POS Profile {pos_profile} has no branch warehouse of its company {profile.company}", **r)
    if branch not in B.user_branches(user):
        _refuse(fail, "PERMISSION", f"{user} is not on branch {branch}", **r)
    return profile, branch


def _modes(profile):
    return [p.mode_of_payment for p in profile.payments]


def check_opening(pos_profile, fail, opening_cash=None, doc_rows=None, doc_user=None, ref=None, route=PATH):
    """The narrow D-132 checks every branch user's opening passes, on every route: the caller (check_caller), the shift in his own
    name, the amounts (opening_cash typed on the cashier screen, or the rows of a document), then the row locks and the locking
    re-read of the open shifts. Returns (profile, branch, rows). `fail(code, message)` raises the route's own error."""
    user = frappe.session.user
    profile, branch = check_caller(pos_profile, fail, ref=ref, route=route)
    r = {"pos_profile": pos_profile, "ref": ref, "route": route}
    if doc_user is not None and doc_user != user:
        _refuse(fail, "PERMISSION", f"{user} opens a shift only in his own name, not for {doc_user!r}", **r)
    try:
        if doc_rows is None:
            from paris_erp.api import pos as P

            rows = L.opening_rows(opening_cash, _modes(profile), P._cash_mode(profile, P._mode_types(profile)))
        else:
            given = L.document_rows(doc_rows, _modes(profile))
            rows = [{"mode_of_payment": m, "opening_amount": a} for m, a in given.items()]
    except L.OpeningError as e:
        _refuse(fail, e.code, e.message, **r)
    try:
        _lock(user, pos_profile)
        busy = [x for x in _open_now(user, pos_profile) if x.name != ref]
    except Exception as e:  # noqa: BLE001
        if _is_lock_error(e):
            _refuse(fail, "SHIFT_BUSY", "another shift opening is being saved right now; refresh and try again", **r)
        raise
    mine = [x for x in busy if x.user == user]
    if mine:
        _refuse(fail, "SHIFT_ALREADY_OPEN", f"{user} already has an open shift ({mine[0].name} on {mine[0].pos_profile}); close it first", **r)
    if busy:
        _refuse(fail, "SHIFT_OPEN_ELSEWHERE", f"POS Profile {pos_profile} already has an open shift ({busy[0].name}, {busy[0].user}); it must be closed first", **r)
    return profile, branch, rows


def _log_opened(doc, branch, rows, route):
    opening = {r["mode_of_payment"]: r["opening_amount"] for r in rows}
    audit_log.log("shift_opened", OPENING, doc.name, reason="SHIFT-1 (D-132)", pos_profile=doc.pos_profile, branch=branch,
                  details={"path": route, "user": doc.user, "opening": opening, "before": {"open shift": "no"},
                           "after": {"open shift": doc.name, "pos_profile": doc.pos_profile, "opening": opening}})


# ---------------------------------------------------------------- route 1: the cashier screen
def open_for(pos_profile, opening_cash, fail):
    """The checks, the locks and the guarded insert; `fail(code, message)` raises the cashier API's error."""
    user = frappe.session.user
    profile, branch, rows = check_opening(pos_profile, fail, opening_cash=opening_cash)
    doc = frappe.get_doc({"doctype": OPENING, "period_start_date": now_datetime(), "posting_date": today(), "user": user,
                          "pos_profile": pos_profile, "company": profile.company, "balance_details": rows})
    doc.flags.ignore_permissions = True          # D-132: the PARIS checks above decided
    with _opening():
        doc.insert()
        doc.submit()
    _log_opened(doc, branch, rows, PATH)
    return {"name": doc.name, "period_start_date": str(doc.period_start_date), "user": user, "pos_profile": pos_profile, "status": "Open",
            "balance_details": rows}


# ---------------------------------------------------------------- route 2: any other way a branch user saves an opening
def _doc_fail(code, message):
    frappe.local.message_log = []
    frappe.throw(_("[{0}] {1}").format(code, message), frappe.PermissionError if code in PERMISSION_CODES else frappe.ValidationError,
                 title=_("PARIS shift"))


def _checked_here():
    """True when an opening must pass the D-132 checks in the document hooks: a branch-restricted user, outside open_for."""
    return not _skip() and not in_opening() and B.is_restricted(frappe.session.user)


def guard_opening(doc, method=None):
    """before_insert / before_submit of POS Opening Entry: a branch-restricted user's opening, made any way but open_shift, passes the
    same D-132 checks (check_opening on the document: his own name, cashier of that enabled profile of his branch, amounts, locks, no
    other open shift), refused with the same codes and logged. Chain-wide users (owner, accountants, Administrator): unchanged."""
    if not _checked_here():
        return
    rows = [{"mode_of_payment": d.get("mode_of_payment"), "opening_amount": d.get("opening_amount")} for d in (doc.get("balance_details") or [])]
    _prof, branch, checked = check_opening(doc.get("pos_profile"), _doc_fail, doc_rows=rows, doc_user=doc.get("user"),
                                           ref=None if doc.is_new() else doc.name, route=f"{DOC_PATH}: {method or 'save'}")
    doc.flags.paris_shift_checked = (branch, checked)


def log_opening(doc, method=None):
    """on_submit of POS Opening Entry: the shift_opened row of an opening guard_opening checked (open_for logs its own)."""
    if not _checked_here():
        return
    checked = getattr(doc.flags, "paris_shift_checked", None)
    if not checked:                 # before_submit always runs guard_opening first; refuse rather than leave an unchecked shift
        _doc_fail("SHIFT_OPEN_PATH", "this opening did not pass the PARIS shift checks")
    branch, rows = checked
    _log_opened(doc, branch, rows, DOC_PATH)
