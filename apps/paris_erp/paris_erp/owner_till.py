"""The owner sells from his own account (owner decision D-148, 26 Dec 2026: «المفروض انت كمالك يبقي لي كل الصلاحيات ممكن تفتحلي فاتوره بيع
وتسجل الحركات باسمي»).

His own drawer: a POS Profile of the branch marked paris_owner_drawer, on which the designated owner is the ONLY listed user. He opens his own shift
there, in his name, sells, returns and closes it through the same cashier API as everybody (every check of the till applies to him); a cashier's
drawer stays the cashier's, so a cashier's shortage still has one name on it, and the owner never sells inside another person's shift (the
cashier API already refuses a shift of another user). Only the designated owner, signed in as himself (not impersonated, not a token), makes or
uses an owner drawer; the PARIS Cashier role is still required for everybody else (shift_open.check_caller).

  my_drawers()          GET: for the owner his drawers and the branches where he has none yet; for anybody else {"owner": 0}.
  make_drawer(branch)   POST, the owner only: makes (or returns) his drawer for a branch, a copy of the branch's cashier profile (payments, price
                        list, limits) with him as its only user; logged (owner_drawer_made).
  validate_profile      POS Profile validate: the mark is set only by the owner himself, and a marked profile lists the owner alone.
  is_owner_drawer(p)    the profile is marked and lists the owner alone.
  log_owner_shift(...)  the opening / closing of his shift as an audit row (owner_shift_opened / owner_shift_closed: done and approved by the owner
                        himself), shown in his daily exceptions report.

What is NOT widened (D-148): approving his own entries elsewhere (expenses, cheques, settlements, advances, handovers), deleting proof, editing the
audit log or posted records. A sale in his drawer needs no salesperson (a line in his own name counts for no salesperson)."""
import json

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt

FIELD = "paris_owner_drawer"
PROFILE = "POS Profile"


def _owner():
    from paris_erp.owner import owner_account

    return owner_account()


def owner_himself():
    """The designated owner signed in as himself through a cookie session (or the bench): not impersonated, no token."""
    from paris_erp import access_control

    return bool(access_control._owner_himself())


def _only_owner():
    if not owner_himself():
        from paris_erp import audit_log

        audit_log.defer("owner_drawer_refused", PROFILE, "(owner drawer)", reason=f"{frappe.session.user} is not the owner signed in as himself",
                        details={"control": "D-148 owner drawer", "user": frappe.session.user})
        frappe.local.message_log = []
        frappe.throw(_("[OWNER_ONLY] The owner's own drawer is for the owner account only, signed in as himself."), frappe.PermissionError)


def _listed(doc_or_name):
    if isinstance(doc_or_name, str):
        return sorted(frappe.get_all("POS Profile User", filters={"parent": doc_or_name, "parenttype": PROFILE}, pluck="user"))
    return sorted(r.user for r in (doc_or_name.get("applicable_for_users") or []) if r.user)


def is_owner_drawer(profile):
    """The profile (a name or a document) is marked and lists the designated owner alone."""
    owner = _owner()
    if not owner:
        return False
    name = profile if isinstance(profile, str) else profile.name
    marked = cint(frappe.db.get_value(PROFILE, name, FIELD)) if isinstance(profile, str) else cint(profile.get(FIELD))
    return bool(marked) and _listed(profile) == [owner]


def guard_drawer(doc, method=None):
    """POS Profile before_validate (paris-features 52551692542): the owner's drawer is changed by the owner himself only, refused before
    ERPNext's own checks (which would answer another reason first, such as an open shift)."""
    if frappe.flags.in_install or frappe.flags.in_migrate:
        return
    if not doc.is_new() and cint(frappe.db.get_value(PROFILE, doc.name, FIELD)) and not owner_himself():
        frappe.throw(_("[OWNER_ONLY] The owner's own drawer is changed by the owner only, signed in as himself (D-148)."), frappe.PermissionError)


def validate_profile(doc, method=None):
    """POS Profile validate (D-148): the mark is set or removed only by the owner himself; a marked profile lists the owner alone."""
    if frappe.flags.in_install or frappe.flags.in_migrate:
        return
    stored = cint(frappe.db.get_value(PROFILE, doc.name, FIELD)) if not doc.is_new() and frappe.db.exists(PROFILE, doc.name) else 0
    if stored and not owner_himself():
        # review: the owner's drawer is changed (branch, limits, disabled) by the owner himself only
        frappe.throw(_("[OWNER_ONLY] The owner's own drawer is changed by the owner only, signed in as himself (D-148)."), frappe.PermissionError)
    if cint(doc.get(FIELD)) != stored and not owner_himself():
        frappe.throw(_("[OWNER_ONLY] Only the owner, signed in as himself, marks a POS Profile as his own drawer (D-148)."), frappe.PermissionError)
    if cint(doc.get(FIELD)):
        owner = _owner()
        if not owner or _listed(doc) != [owner]:
            frappe.throw(_("[OWNER_DRAWER] The owner's own drawer lists the owner account alone; a cashier uses the branch's own POS Profile (D-148)."),
                         frappe.PermissionError)


def on_trash_profile(doc, method=None):
    """POS Profile on_trash (D-148 review): the owner's drawer is deleted by the owner himself only."""
    if frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_uninstall:
        return
    if cint(frappe.db.get_value(PROFILE, doc.name, FIELD)) and not owner_himself():
        frappe.throw(_("[OWNER_ONLY] The owner's own drawer is deleted by the owner only, signed in as himself (D-148)."), frappe.PermissionError)


def _branch_profiles(branch):
    """The branch's enabled cashier profiles (not owner drawers), oldest first."""
    return frappe.get_all(PROFILE, filters={"warehouse": branch, "disabled": 0, FIELD: 0}, pluck="name", order_by="creation asc")


def _drawer_of(branch):
    owner = _owner()
    for p in frappe.get_all(PROFILE, filters={"warehouse": branch, FIELD: 1}, pluck="name", order_by="creation asc"):
        if _listed(p) == [owner]:
            return p
    return None


@frappe.whitelist(methods=["GET", "POST"])
def my_drawers():
    """The owner: {"owner": 1, "drawers": [{pos_profile, branch, disabled}], "branches_without": [branch, ...]} (branches that have a cashier
    profile). Anybody else: {"owner": 0} and nothing more (the till asks it at start; not a refusal, not logged)."""
    if not owner_himself():
        return {"owner": 0}
    owner = _owner()
    drawers = []
    for p in frappe.get_all(PROFILE, filters={FIELD: 1}, fields=["name", "warehouse", "disabled"], order_by="warehouse asc"):
        if _listed(p.name) == [owner]:
            drawers.append({"pos_profile": p.name, "branch": p.warehouse, "disabled": cint(p.disabled)})
    have = {d["branch"] for d in drawers}
    branches = sorted({w for w in frappe.get_all(PROFILE, filters={"disabled": 0, FIELD: 0}, pluck="warehouse") if w} - have)
    return {"owner": 1, "drawers": drawers, "branches_without": branches}


@frappe.whitelist(methods=["POST"])
def make_drawer(branch: str):
    """The owner only: his drawer for `branch` (a copy of the branch's oldest enabled cashier profile, him as its only user). Returns the existing one
    when it is there. Logged."""
    _only_owner()
    if not branch or not isinstance(branch, str) or not frappe.db.exists("Warehouse", branch):
        frappe.throw(_("[BAD_PAYLOAD] Branch {0} does not exist").format(branch))
    frappe.db.sql("select name from `tabWarehouse` where name = %s for update", (branch,))       # two presses make one drawer
    have = _drawer_of(branch)
    if have:
        return {"pos_profile": have, "branch": branch, "made": 0}
    base = _branch_profiles(branch)
    if not base:
        frappe.throw(_("[POS_PROFILE_SETUP] Branch {0} has no cashier POS Profile to copy").format(branch))
    src = frappe.get_doc(PROFILE, base[0])
    doc = frappe.copy_doc(src)
    doc.set("applicable_for_users", [])
    doc.append("applicable_for_users", {"user": _owner(), "default": 0})      # review: ERPNext allows one default profile per user and company
    doc.set(FIELD, 1)
    doc.disabled = 0
    name = f"OWNER {branch}"[:140]
    n = 2
    while frappe.db.exists(PROFILE, name):
        name = f"OWNER {branch} {n}"[:140]
        n += 1
    doc.set("__newname", name)
    if doc.meta.has_field("paris_limit_change_reason"):
        doc.set("paris_limit_change_reason", f"Owner's own drawer for {branch}, copied from {src.name} (D-148)")
    doc.insert()                      # the owner's own permissions (System Manager); every POS Profile hook runs
    from paris_erp import audit_log

    audit_log.log("owner_drawer_made", PROFILE, doc.name, pos_profile=doc.name,
                  reason=f"the owner made his own drawer for {branch} (D-148)", details={"branch": branch, "copied_from": src.name})
    return {"pos_profile": doc.name, "branch": branch, "made": 1}


def log_owner_shift(event, profile, shift, closing=None, numbers=None):
    """owner_shift_opened / owner_shift_closed: the owner's own shift, done and approved by the owner himself (D-148)."""
    from paris_erp import audit_log

    details = {"shift": shift, "approved_by": "the owner himself (D-148)", "closing": closing}
    if numbers:
        for k, v in numbers.items():
            if isinstance(v, str):
                try:
                    v = json.loads(v)
                except ValueError:
                    pass
            details[k] = flt(v) if isinstance(v, (int, float)) else v
    audit_log.log(event, "POS Closing Entry" if closing else "POS Opening Entry", closing or shift, pos_profile=profile,
                  reason=cstr(f"the owner's own shift {shift} {'closed' if closing else 'opened'} in his own drawer {profile}"), details=details)
