"""PBT (D-072: Michael 18-19 Dec 2026 adds the branch target): PARIS Branch Target, the OWNER's sales target of one branch for one period (an
occasion such as the Eid season), set by him in the desk form /app/paris-branch-target (from his phone). Rules in branch_target_logic.py;
Ask PARIS compares it with what was achieved (paris_erp.ask, question branch_target). docs/features/PBT.md.

- The owner alone reads, lists, counts, creates, changes and deletes a target (paris_erp.owner.is_owner; before an owner is designated the
  built-in Administrator is the owner, D-033). Anybody else, by any route, is refused: the list hook answers 1=0, the document hook False,
  the controller refuses every write (Administrator skips the permission hooks, not the controller), and the request guard refuses every
  request that names the doctype for anyone but the owner (D-036: Administrator and a System Manager once an owner is designated).
- A target is never shared (DocShare refused, the owner included), never exported, printed or mailed, and keeps no Version rows
  (track_changes 0; a Version row of it is refused). Its Deleted Document copy keeps no figure (the fields are emptied before Frappe copies it).
- set_by / set_on are written by the server on every save (a value sent by the client is ignored).
- Every create / change / delete is one PARIS Audit Log row (branch, occasion, period, the fields changed and a fingerprint of the values; not
  the figures themselves: the log is read by the chief accountant, the target is the owner's)."""
from urllib.parse import unquote

import frappe
from frappe import _
from frappe.utils import cstr, now_datetime

from paris_erp import branch_target_logic as L

DT = "PARIS Branch Target"
SLUG = "paris-branch-target"
OWNER_PTYPES = (None, "read", "select", "report", "write", "create", "delete")
EVENTS = {"create": "branch_target_set", "change": "branch_target_changed", "delete": "branch_target_deleted"}


def _skip():
    return bool(frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch or frappe.flags.in_uninstall)


def _owner(user=None):
    from paris_erp.owner import is_owner

    user = user or frappe.session.user
    return bool(user) and user != "Guest" and bool(is_owner(user))


def _refuse(what, code="OWNER_ONLY"):
    frappe.local.message_log = []
    frappe.throw(_("[{0}] {1}: the branch targets are the owner's.").format(code, what), frappe.PermissionError, title=_("PARIS branch target"))


def _bad(code, what):
    frappe.throw(_("[{0}] {1}").format(code, what), frappe.ValidationError, title=_("PARIS branch target"))


def all_branches():
    """The PARIS branches: the warehouses of the enabled POS Profiles (branch.py's definition), stock (non-group) warehouses only."""
    whs = sorted({w for w in frappe.get_all("POS Profile", filters={"disabled": 0}, pluck="warehouse") if w})
    if not whs:
        return []
    return sorted(frappe.get_all("Warehouse", filters={"name": ["in", whs], "is_group": 0}, pluck="name"))


def is_branch(branch):
    return isinstance(branch, str) and bool(branch) and branch in set(all_branches())


# ---------------------------------------------------------------- the document (PARISBranchTarget delegates here)
def validate_doc(doc, method=None):
    if _skip():
        return
    if not _owner():
        _refuse(_("Setting or changing a branch target"))
    try:
        v = L.check({f: doc.get(f) for f in L.FIELDS})
    except L.TargetError as e:
        _bad(e.code, e.message)
    if not is_branch(v["branch"]):
        _bad("BAD_BRANCH", _("{0} is not a PARIS branch (a warehouse with an enabled POS Profile).").format(v["branch"]))
    # one writer per branch at a time: the branch's warehouse row is locked until the end of this save (no two overlapping targets slip in)
    frappe.db.sql("select `name` from `tabWarehouse` where `name` = %s for update", (v["branch"],))
    others = frappe.db.sql("""select `name`, `branch`, `from_date`, `to_date` from `tabPARIS Branch Target` where `branch` = %s""",
                           (v["branch"],), as_dict=True)
    clash = L.first_overlap(dict(v, name=None if doc.is_new() else doc.name), others)
    if clash:
        _bad("OVERLAP", _("The branch already has a target ({0}) in this period: one target per branch at a time.").format(clash))
    for f in ("occasion", "from_date", "to_date", "target_value", "target_pieces", "note"):
        doc.set(f, v[f])
    old = {} if doc.is_new() else (frappe.db.get_value(DT, doc.name, list(L.FIELDS), as_dict=True) or {})
    doc.flags.paris_pbt = {"event": "create" if doc.is_new() else "change", "changed": list(L.FIELDS) if doc.is_new() else L.changed_fields(old, v),
                           "before": L.fingerprint(old) if old else None, "after": L.fingerprint(v)}
    doc.set_by = frappe.session.user          # the server's, whatever the client sent
    doc.set_on = now_datetime()


def on_update_doc(doc, method=None):
    info = doc.flags.get("paris_pbt") if doc.flags else None
    if _skip() or not info or not info["changed"]:
        return
    doc.flags.paris_pbt = None
    _log(EVENTS[info["event"]], doc, {"fields": info["changed"], "before": info["before"], "after": info["after"]})


def on_trash_doc(doc, method=None):
    if frappe.flags.in_uninstall:
        return
    if not _owner():
        _refuse(_("Deleting a branch target"))
    _log(EVENTS["delete"], doc, {"before": L.fingerprint({f: doc.get(f) for f in L.FIELDS})})


def after_delete_doc(doc, method=None):
    """Frappe copies the deleted document (its in-memory values) to Deleted Document right after this: that copy keeps no figure."""
    for f in L.FIELDS + ("set_by", "set_on"):
        doc.set(f, None)


def before_rename_doc(doc, old, new, merge=False):
    _refuse(_("Renaming a branch target"))


def _log(event, doc, details):
    from paris_erp import audit_log

    audit_log.log(event, DT, doc.name, reason=_("Branch target {0}").format(cstr(doc.get("occasion"))[:100]), branch=doc.get("branch"),
                  details=dict(details, occasion=doc.get("occasion"), from_date=str(doc.get("from_date") or ""), to_date=str(doc.get("to_date") or "")),
                  sensitivity="owner", rule="PBT owner only")


# ---------------------------------------------------------------- permission hooks (list and single document)
def q_target(user=None, doctype=None):
    return "" if _owner(user or frappe.session.user) else "1=0"


def has_permission(doc, ptype=None, user=None, **kwargs):
    """Frappe 16 has_permission hook (False refuses; Administrator skips it: the controller and the request guard cover him)."""
    return _owner(user or frappe.session.user) and ptype in OWNER_PTYPES


def guard_share(doc, method=None, *args, **kwargs):
    """DocShare: Frappe opens a shared document whatever its has_permission hook says: a target is never shared (the owner included)."""
    if not _skip() and doc.get("share_doctype") == DT:
        _refuse(_("Sharing a branch target"), "PBT_NO_SHARE")


def guard_version(doc, method=None, *args, **kwargs):
    if not _skip() and doc.get("ref_doctype") == DT:
        _refuse(_("A change history of a branch target"), "PBT_NO_HISTORY")


# ---------------------------------------------------------------- every route (Administrator skips has_permission hooks)
def _named(path, fd):
    from paris_erp import blind

    names = blind._doctypes_named(fd) | {blind._doctype_of(path, fd)}
    if fd.get("parent") == DT:
        names.add(DT)
    texts = " ".join([path] + [v for v in fd.values() if isinstance(v, str)]).lower()
    return DT in names or DT.lower() in texts or SLUG in texts or "paris%20branch%20target" in texts


def refuse_request(user, path, fd, method=None):
    """A request that names the branch targets, by anyone but the owner (Administrator included once an owner is designated): refused."""
    if not user or user == "Guest":
        return
    fd = fd or {}
    path = unquote(cstr(path))
    if not _named(path, fd) or _owner(user):
        return
    _refuse(_("The branch targets"))


def before_request():
    request = getattr(frappe.local, "request", None)
    if request is None:
        return
    try:
        user = frappe.session.user
    except AttributeError:
        return
    path = getattr(request, "path", "") or ""
    fd = frappe.local.form_dict or {}
    if path.startswith(("/api/", "/printview", "/app/", "/desk")) or fd.get("cmd"):
        refuse_request(user, path, fd, method=getattr(request, "method", None))


def after_auth():
    """An API key / token request is authenticated after before_request: the same guard then (as blind.after_auth)."""
    if not getattr(frappe.local, "request", None) or not frappe.get_request_header("Authorization"):
        return
    if frappe.session.user in ("", "Guest"):
        return
    before_request()


# ---------------------------------------------------------------- read by Ask PARIS (after its owner-only gate)
def current_targets(branches, today):
    """The targets of these branches shown today (the period holds today, or ended in the last GRACE_DAYS days), by branch then start."""
    if not branches:
        return []
    rows = frappe.get_all(DT, filters={"branch": ["in", list(branches)], "from_date": ["<=", today]},
                          fields=["name", "branch", "occasion", "from_date", "to_date", "target_value", "target_pieces"],
                          order_by="branch asc, from_date asc, name asc", limit_page_length=0)
    return [r for r in rows if L.shown_on(r.from_date, r.to_date, today)]
