"""D-145 item 7 (owner, 26 Dec 2026, «آه، ابدأ فيهم»): THE OWNER'S PERMISSIONS SCREEN ON THE PHONE («صلاحيات الناس», /desk/paris-permissions).

An editor over D-097's PARIS Permission Rule, owner only (OWNER_ONLY on the server for everyone else, a System Manager included). The checks
of every feature stay where they are (permission_rules.require); this module never grants anything by itself (PERM-UI design G3):
- catalogue(): every action the program checks (the modules' ACTIONS tables), in Arabic, grouped (permissions_screen_logic, G12).
- people(): the staff (enabled desk users but the owner and Administrator): job, branches, how many rules of his own, the nearest end.
- person(user): each action with the default his job gives (his roles against the action's default roles), his own rules (every branch or
  one) and what holds now (permission_rules.decide, the very function the features call).
- set_rule(user, action, decision, reason, branch, duration): Grant / Ask / Block, or Default (his own rule is removed), for every branch or
  one he works in (D-118), for a week, a month, three months, a date or no end (D-060). Through the document: its owner-only check, reason,
  one rule per person, action and branch, and its log stay the rule.
- stop_all(user, reason): every action blocked for every branch («إيقاف كل صلاحياته»: someone who leaves)."""
import importlib

import frappe
from frappe import _
from frappe.utils import cstr, getdate

from paris_erp import branch as B
from paris_erp import permission_rules as PR
from paris_erp import permissions_screen_logic as L

DT = PR.DT


def _refuse(code, msg, exc=frappe.ValidationError):
    frappe.throw(f"[{code}] {msg}", exc, title=_("PARIS permissions"))


def _owner_only():
    from paris_erp.owner import is_owner

    if not is_owner(frappe.session.user):
        _refuse("OWNER_ONLY", _("Only the owner sets who may do what."), frappe.PermissionError)


def _defaults():
    """action -> its default roles, read from the modules that check it (the same tables their require() calls use)."""
    out = {}
    for m in L.MODULES:
        try:
            mod = importlib.import_module(f"paris_erp.{m}")
        except Exception:  # noqa: BLE001  (a module that cannot load hides its actions; the CI test keeps the list whole)
            frappe.log_error(title="paris_erp permissions screen", message=f"module {m} not loaded")
            continue
        for action, roles in (getattr(mod, "ACTIONS", None) or {}).items():
            out[action] = tuple(roles) if isinstance(roles, (tuple, list, set, frozenset)) else ()
    return out


def _person(user):
    from paris_erp.owner import is_owner

    if not isinstance(user, str) or not frappe.db.exists("User", user) or user in ("Administrator", "Guest") or is_owner(user):
        _refuse("NOT_A_PERSON", _("Choose one of the staff."))
    return user


def _job(roles):
    from paris_erp import role_screens_logic as RS

    ws = RS.workspace_of(roles)
    return RS.TITLE.get(ws) if ws else (_("مدير النظام") if "System Manager" in roles else _("مكتب"))


@frappe.whitelist(methods=["GET"])
def catalogue():
    _owner_only()
    d = _defaults()
    groups = {}
    for action in sorted(d):
        if action in L.LABELS:
            groups.setdefault(L.group_of(action), []).append({"action": action, "label": L.LABELS[action]})
    return {"groups": [{"key": g, "label": L.GROUPS[g], "actions": groups[g]} for g in L.GROUPS if g in groups], "say": L.SAY,
            "durations": list(L.DURATIONS)}


@frappe.whitelist(methods=["GET"])
def people():
    _owner_only()
    from paris_erp.owner import is_owner

    users = frappe.get_all("User", filters={"enabled": 1, "user_type": "System User", "name": ["not in", ("Administrator", "Guest")]},
                           fields=["name", "full_name"], order_by="full_name asc", limit=500)
    rules = frappe.get_all(DT, fields=["user", "valid_until"], limit=10000)
    out = []
    for u in users:
        if is_owner(u.name):
            continue
        roles = frappe.get_roles(u.name)
        mine = [r for r in rules if r.user == u.name]
        ends = sorted(str(r.valid_until) for r in mine if r.valid_until)
        out.append({"user": u.name, "full_name": u.full_name or u.name, "job": _job(roles), "branches": B.user_branches(u.name),
                    "rules": len(mine), "nearest_end": ends[0] if ends else None})
    return {"people": out}


@frappe.whitelist(methods=["GET"])
def person(user: str):
    _owner_only()
    user = _person(user)
    roles = set(frappe.get_roles(user))
    d = _defaults()
    rules = frappe.get_all(DT, filters={"user": user}, fields=["name", "action", "decision", "branch", "valid_until", "reason"], limit=10000)
    groups = {}
    for action in sorted(d):
        if action not in L.LABELS:
            continue
        mine = [{"name": r.name, "decision": r.decision, "branch": r.branch, "valid_until": cstr(r.valid_until) or None} for r in rules
                if r.action == action]
        groups.setdefault(L.group_of(action), []).append({
            "action": action, "label": L.LABELS[action], "default": "Grant" if roles & set(d[action]) else "Block", "rules": mine,
            "now": PR.decide(user, action, d[action])})
    full = frappe.db.get_value("User", user, "full_name") or user
    return {"user": user, "full_name": full, "job": _job(roles), "branches": B.user_branches(user), "say": L.SAY,
            "groups": [{"key": g, "label": L.GROUPS[g], "actions": groups[g]} for g in L.GROUPS if g in groups]}


def _rule_of(user, action, branch):
    return frappe.db.get_value(DT, {"user": user, "action": action, "branch": branch or ["is", "not set"]}, "name")


@frappe.whitelist(methods=["POST"])
def set_rule(user: str, action: str, decision: str, reason: str, branch: str | None = None, duration: str | None = "none"):
    _owner_only()
    user = _person(user)
    d = _defaults()
    if action not in d or action not in L.LABELS:
        _refuse("BAD_PAYLOAD", _("Unknown action."))
    if decision not in L.DECISIONS:
        _refuse("BAD_PAYLOAD", _("Choose allow, ask you, block, or his job's default."))
    branch = cstr(branch).strip() or None
    if branch and not PR.works_in_branch(user, branch):
        _refuse("NOT_HIS_BRANCH", _("{0} does not work in {1}.").format(user, branch))
    try:
        end = L.until(str(getdate()), duration or "none")
    except ValueError as e:
        _refuse("BAD_PAYLOAD", cstr(e))
    reason = cstr(reason).strip()
    if len(reason) < 10:
        _refuse("BAD_PAYLOAD", _("Give the reason (at least 10 characters)."))
    name = _rule_of(user, action, branch)
    before = frappe.db.get_value(DT, name, ["decision", "valid_until"], as_dict=True) if name else None
    if decision == "Default":
        if name:
            frappe.get_doc(DT, name).delete()
    elif name:
        doc = frappe.get_doc(DT, name)
        doc.decision, doc.valid_until, doc.reason = decision, end, reason
        doc.save()
    else:
        frappe.get_doc({"doctype": DT, "user": user, "action": action, "decision": decision, "branch": branch, "valid_until": end,
                        "reason": reason}).insert()
    return {"user": user, "action": action, "branch": branch, "before": dict(before) if before else None,
            "after": None if decision == "Default" else {"decision": decision, "valid_until": end},
            "now": PR.decide(user, action, d[action], branch)}


@frappe.whitelist(methods=["POST"])
def stop_all(user: str, reason: str):
    _owner_only()
    user = _person(user)
    reason = cstr(reason).strip()
    if len(reason) < 10:
        _refuse("BAD_PAYLOAD", _("Give the reason (at least 10 characters)."))
    n = 0
    for action in sorted(_defaults()):
        if action not in L.LABELS:
            continue
        name = _rule_of(user, action, None)
        if name:
            doc = frappe.get_doc(DT, name)
            if doc.decision == "Block" and not doc.valid_until:
                continue
            doc.decision, doc.valid_until, doc.reason = "Block", None, reason
            doc.save()
        else:
            frappe.get_doc({"doctype": DT, "user": user, "action": action, "decision": "Block", "valid_until": None, "reason": reason}).insert()
        n += 1
    return {"user": user, "blocked": n}
