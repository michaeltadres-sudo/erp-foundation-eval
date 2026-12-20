"""SHIFT-1 (owner decision D-132, Michael, 20 Dec 2026, option A): the cashier opens his own shift through one narrow PARIS path.

The cashier never gets ERPNext's broad Sales Manager role, and since D-132 the PARIS Cashier role no longer creates or submits a
POS Opening Entry itself (install.CASHIER_PERMS keeps read / write only: write is what ERPNext's closing needs to save the opening's
state, and shift_guard derives that state from the closings). paris_erp.api.pos.open_shift calls open_for() here, which:
1. checks the caller: signed in, holds PARIS Cashier, is listed on that POS Profile (Applicable for Users), the profile exists, is
   enabled and has a branch (its warehouse) of its own company;
2. checks the amounts (shift_open_logic: a plain number >= 0 per mode of the profile, at most 2 decimals, a sane ceiling);
3. locks the caller's User row, then the POS Profile row (always in that order), and re-reads the open shifts with a LOCKING read
   (an ordinary read would see the transaction's old snapshot): no open shift of his own anywhere, none on the profile;
4. inserts and submits the POS Opening Entry with ignore_permissions, only inside the writing guard _opening(); ERPNext's own
   validation (cashier of the profile, company, one open shift, accounts of the modes) and the PARIS month lock still run;
5. logs it (PARIS Audit Log, event shift_opened, the amounts, the path).
Two calls at once for the same cashier or profile give one shift: the second waits on the lock and then sees the first.

guard_opening() (doc_events POS Opening Entry before_insert / before_submit) refuses a POS Opening Entry made by a
branch-restricted user (cashier, branch manager, stock keeper, any user who is not chain-wide) outside the writing guard, whatever
route or flag made it (ERPNext's create_opening_voucher, /api/resource, frappe.client, another method using ignore_permissions):
logged as shift_open_refused. The owner (System Manager), Accounts Manager / User and Administrator keep their existing path.
Closing is unchanged: paris_erp.api.pos.close_shift."""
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


def guard_opening(doc, method=None):
    """before_insert / before_submit of POS Opening Entry: a branch-restricted user opens a shift only through open_shift."""
    if _skip() or in_opening():
        return
    user = frappe.session.user
    if not B.is_restricted(user):
        return
    audit_log.defer("shift_open_refused", OPENING, None if doc.is_new() else doc.name, reason=method or "save", pos_profile=doc.get("pos_profile"),
                    details={"control": "SHIFT-1 (D-132): a shift is opened only through " + PATH, "attempt": method,
                             "user_on_document": doc.get("user"), "pos_profile": doc.get("pos_profile")})
    frappe.local.message_log = []
    frappe.throw(_("[SHIFT_OPEN_PATH] A cashier or branch user opens a POS shift only through the PARIS cashier screen ({0}).").format(PATH),
                 frappe.PermissionError, title=_("PARIS shift"))


# ---------------------------------------------------------------- the path
def _refuse(fail, code, message, pos_profile=None, log=True):
    if log:
        audit_log.defer("shift_open_refused", OPENING, None, reason=code, pos_profile=pos_profile if isinstance(pos_profile, str) else None,
                        details={"control": "SHIFT-1 (D-132) " + PATH, "code": code, "message": message})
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


def check_caller(pos_profile, fail):
    """Who may open a shift on this profile (logged refusals). Returns (profile document, branch)."""
    user = frappe.session.user
    if not user or user == "Guest":
        _refuse(fail, "PERMISSION", "sign in first", log=False)
    if not pos_profile or not isinstance(pos_profile, str) or not frappe.db.exists("POS Profile", pos_profile):
        _refuse(fail, "BAD_PAYLOAD", f"POS Profile {pos_profile!r} does not exist", log=False)
    if CASHIER_ROLE not in frappe.get_roles(user):
        _refuse(fail, "NOT_A_CASHIER", f"{user} does not hold the {CASHIER_ROLE} role", pos_profile)
    if not frappe.db.exists("POS Profile User", {"parent": pos_profile, "parenttype": "POS Profile", "user": user}):
        _refuse(fail, "PERMISSION", f"{user} is not a cashier of POS Profile {pos_profile}", pos_profile)
    profile = frappe.get_doc("POS Profile", pos_profile)
    if cint(profile.disabled):
        _refuse(fail, "PERMISSION", f"POS Profile {pos_profile} is disabled", pos_profile)
    branch = B.branch_of_profile(pos_profile)
    if not branch or not profile.company or frappe.db.get_value("Warehouse", branch, "company") != profile.company:
        _refuse(fail, "POS_PROFILE_SETUP", f"POS Profile {pos_profile} has no branch warehouse of its company {profile.company}", pos_profile)
    if branch not in B.user_branches(user):
        _refuse(fail, "PERMISSION", f"{user} is not on branch {branch}", pos_profile)
    return profile, branch


def open_for(pos_profile, opening_cash, fail):
    """The checks, the locks and the guarded insert; `fail(code, message)` raises the cashier API's error."""
    user = frappe.session.user
    profile, branch = check_caller(pos_profile, fail)

    from paris_erp.api import pos as P

    types = P._mode_types(profile)
    try:
        rows = L.opening_rows(opening_cash, [p.mode_of_payment for p in profile.payments], P._cash_mode(profile, types))
    except L.OpeningError as e:
        fail(e.code, e.message)

    try:
        _lock(user, pos_profile)
        busy = _open_now(user, pos_profile)
    except Exception as e:  # noqa: BLE001
        if _is_lock_error(e):
            fail("SHIFT_BUSY", "another shift opening is being saved right now; refresh and try again")
        raise
    mine = [r for r in busy if r.user == user]
    if mine:
        fail("SHIFT_ALREADY_OPEN", f"{user} already has an open shift ({mine[0].name} on {mine[0].pos_profile}); close it first")
    if busy:
        fail("SHIFT_OPEN_ELSEWHERE", f"POS Profile {pos_profile} already has an open shift ({busy[0].name}, {busy[0].user}); it must be closed first")

    doc = frappe.get_doc({"doctype": OPENING, "period_start_date": now_datetime(), "posting_date": today(), "user": user,
                          "pos_profile": pos_profile, "company": profile.company, "balance_details": rows})
    doc.flags.ignore_permissions = True          # D-132: the PARIS checks above decided; the cashier role holds no create / submit
    with _opening():
        doc.insert()
        doc.submit()
    audit_log.log("shift_opened", OPENING, doc.name, reason="SHIFT-1 (D-132)", pos_profile=pos_profile, branch=branch,
                  details={"path": PATH, "user": user, "opening": {r["mode_of_payment"]: r["opening_amount"] for r in rows}})
    return {"name": doc.name, "period_start_date": str(doc.period_start_date), "user": user, "pos_profile": pos_profile, "status": "Open",
            "balance_details": rows}
