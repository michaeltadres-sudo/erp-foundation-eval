"""F5 SALESPERSON on every cashier line + MONTHLY TARGETS + COMMISSIONS (D-078 #5, D-080, D-090 revised by D-091, D-097, D-036). Rules in
sales_team_logic.py; this is the Frappe side (docs/features/F5.md).

- Salespeople are ERPNext Sales Person records with a PARIS branch (Sales Person.paris_branch = the branch's warehouse) and, optionally, the
  login that may see their own numbers (Sales Person.paris_user). save_sales_person() (SALES-TEAM-SETUP: by default the branch manager, his
  own branch) creates / moves / links / disables them; the same two fields changed on any other route need the same permission.
- The cashier screen lists the branch's salespeople (bootstrap, cached for offline work). The invoice's salesperson is preselected on every
  line and the cashier may change any line (D-091); every line of a sale in a branch that has salespeople needs one (online). The server
  checks each name against the branch (another branch's or an unknown salesperson is refused, online and on sync). An offline sale is never
  lost for a missing salesperson: it is posted and the missing lines are logged. The line's salesperson is never changed after submit.
- A return carries the salesperson of the ORIGINAL line it returns; its commission is taken back with the original line's rule, net of that
  line's discount, in the month of the return.
- Commission rules (set_commission_rule, SALES-COMMISSION-SET: the owner by default) and monthly targets in pieces, value optional
  (set_target, SALES-TARGET-SET: the branch manager, his own branch) are logged before / after. Nobody sets his own rule or target.
- sales_team_report(month): pieces sold / returned / net, value, target and achievement, commission earned / taken back / due, per
  salesperson and branch. Scope: the owner all; a reader (SALES-REPORT: back office and branch managers by default) his branches; a
  salesperson his own rows (SALES-OWN-VIEW); money is hidden (pieces only) from anyone the blind drawer rule closes it to (a cashier; a
  manager while he sells himself). D-036: Administrator / a System Manager who is no accountant see none of it once an owner is designated.
- Rules and targets are written by this module only, keep no Version rows, are never shared, deleted or renamed."""
from contextlib import contextmanager
from urllib.parse import unquote

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt, now_datetime

from paris_erp import branch as B
from paris_erp import clock
from paris_erp import permission_rules as PR
from paris_erp import sales_team_logic as L

RULE = "PARIS Commission Rule"
TARGET = "PARIS Sales Target"
DTS = (RULE, TARGET)
SP = "Sales Person"
FIELD = "paris_sales_person"          # Sales Invoice Item
# T5 (RF5 t1): the line's salesperson is never changed after submit (the commission depends on it). Frappe's own lock holds on every save route;
# a Property Setter on it (allow_on_submit, read_only, ...) would open it again, so such a setter is the owner's (access_control.paris_protection,
# D-064 RD-2: code + step-up); the Custom Field itself is the owner's already (module PARIS ERP).
LOCKED_FIELDS = (("Sales Invoice Item", FIELD),)
SP_FIELDS = ("paris_branch", "paris_user")
BACK_OFFICE = ("System Manager", "Accounts Manager", "Accounts User")
# D-097: the actions of this feature and their DEFAULT roles; the owner changes them per person (PARIS Permission Rule)
ACTIONS = {
    "SALES-TEAM-SETUP": (B.MANAGER_ROLE,),                 # add / move / link / disable a salesperson of his own branch
    "SALES-TARGET-SET": (B.MANAGER_ROLE,),                 # monthly targets of his own branch's salespeople
    "SALES-COMMISSION-SET": (),                            # commission rules: the owner (or whom he grants)
    "SALES-REPORT": BACK_OFFICE + (B.MANAGER_ROLE,),       # the sales team report (his branches for a manager)
    "SALES-OWN-VIEW": ("All",),                            # a salesperson's own numbers (his linked login)
}
WHAT = {"SALES-TEAM-SETUP": "Setting up the salespeople of a branch", "SALES-TARGET-SET": "Setting a salesperson's monthly target",
        "SALES-COMMISSION-SET": "Setting a salesperson's commission", "SALES-REPORT": "The sales team report",
        "SALES-OWN-VIEW": "A salesperson's own numbers"}
READ_TYPES = (None, "read", "select", "print", "email", "export", "report")
RULE_FIELDS = ["name", "sales_person", "branch", "basis", "rate", "valid_from", "reason", "set_by", "set_on", "creation"]
TARGET_FIELDS = ["name", "sales_person", "branch", "month", "target_pieces", "target_value", "reason", "set_by", "set_on"]


@contextmanager
def _writing():
    prev = getattr(frappe.local, "paris_sales_team_writing", 0) or 0
    frappe.local.paris_sales_team_writing = prev + 1
    try:
        yield
    finally:
        frappe.local.paris_sales_team_writing = prev


def _is_writing():
    return bool(getattr(frappe.local, "paris_sales_team_writing", 0))


def _skip():
    return bool(frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch or frappe.flags.in_uninstall)


def _locked(what):
    frappe.local.message_log = []
    frappe.throw(_("[SALES_LOCKED] {0}: commission rules and sales targets are written by the PARIS sales team actions only.").format(what),
                 frappe.PermissionError, title=_("PARIS sales team"))


def _bad(msg, code="BAD_PAYLOAD"):
    frappe.throw(_("[{0}] {1}").format(code, msg), frappe.ValidationError, title=_("PARIS sales team"))


def _refuse(msg, code="NOT_YOUR_BRANCH"):
    frappe.local.message_log = []
    frappe.throw(_("[{0}] {1}").format(code, msg), frappe.PermissionError, title=_("PARIS sales team"))


def validate_doc(doc, method=None):
    if _skip() or _is_writing():
        return
    _locked(_("{0} {1}").format(doc.doctype, doc.name or _("(new)")))


def on_trash_doc(doc, method=None):
    if frappe.flags.in_uninstall:
        return
    _locked(_("Deleting {0} {1}").format(doc.doctype, doc.name))


def before_rename_doc(doc, old, new, merge=False):
    _locked(_("Renaming {0} {1}").format(doc.doctype, old))


# ---------------------------------------------------------------- who
def _owner_view(user):
    from paris_erp.owner import is_owner

    return bool(user) and user != "Guest" and bool(is_owner(user))


def _allowed(action, user=None, branch=None):
    return PR.decide(user or frappe.session.user, action, ACTIONS[action], branch) == "Grant"


def has_permission(action, branch=None, ref=None):
    """The D-097 gate of every action here (Grant / Ask / Block per person; the owner always Grant): refuses unless Grant."""
    return PR.require(action, ACTIONS[action], _(WHAT[action]), branch=branch, reference=ref)


def _d036_blind(user):
    from paris_erp import blind

    return bool(blind.owner_only_figures(user))


def _d036(user, what):
    if _d036_blind(user):
        _refuse(_("{0}: the sales team figures are for the owner account, the accountants and the branches (D-036).").format(what), "COMPANY_FIGURES")


def _in_scope(user, branch):
    """Branch isolation (never configurable): a branch-restricted user only his own branches."""
    if _owner_view(user) or not B.is_restricted(user):
        return True
    return bool(branch) and branch in set(B.user_branches(user))


def _sp(name):
    if not name or not isinstance(name, str):
        return None
    return frappe.db.get_value(SP, name, ["name", "sales_person_name", "enabled", "is_group", "paris_branch", "paris_user"], as_dict=True)


def _own_people(user):
    if not user or user == "Guest":
        return []
    return frappe.get_all(SP, filters={"paris_user": user, "is_group": 0}, pluck="name")


def _self(user, sp):
    from paris_erp.owner import same_user

    return bool(sp and sp.paris_user) and same_user(user, sp.paris_user)


def _reason(reason):
    r = cstr(reason).strip()
    if len(r) < 10:
        _bad(_("Give a clear reason (at least 10 characters)."), "REASON_REQUIRED")
    return r[:500]


def _is_branch(branch):
    return bool(branch) and isinstance(branch, str) and bool(B.profiles_of_branches([branch]))


# ---------------------------------------------------------------- the cashier screen (paris_erp.api.pos)
def branch_people(branch, enabled_only=True):
    if not branch:
        return []
    filters = {"paris_branch": branch, "is_group": 0}
    if enabled_only:
        filters["enabled"] = 1
    return frappe.get_all(SP, filters=filters, fields=["name", "sales_person_name"], order_by="sales_person_name asc")


def pos_people(profile):
    """bootstrap: the salespeople the cashier picks from (this branch's, enabled)."""
    return [{"sales_person": p.name, "name": p.sales_person_name or p.name} for p in branch_people(B.branch_of_profile(profile.name))]


def line_people(profile, data, lines, offline=False):
    """The salesperson of each line (D-091). Online: an enabled salesperson of this branch, required when the branch has any. Offline (sync):
    a salesperson of this branch (one disabled since the sale counts: the sale happened then); a missing one does not stop the sale (returned
    as `missing` for the log). Raises ValueError(code, message)."""
    branch = B.branch_of_profile(profile.name)
    enabled = {p.name for p in branch_people(branch)}
    allowed = {p.name for p in branch_people(branch, enabled_only=False)} if offline else enabled
    asked = [x.get("sales_person") if isinstance(x, dict) else None for x in lines]
    from paris_erp.owner_till import is_owner_drawer

    own = is_owner_drawer(profile)          # D-148: a line sold in the owner's own drawer may carry no salesperson (it counts for none)
    people = L.resolve_lines(asked, data.get("sales_person"), allowed, bool(enabled) and not offline and not own)
    missing = [i for i, sp in enumerate(people, start=1) if not sp] if (offline and enabled and not own) else []
    return people, missing


def draft_people(profile, entry):
    """A review draft of an offline sale keeps the salespeople that are this branch's (never raises)."""
    try:
        allowed = {p.name for p in branch_people(B.branch_of_profile(profile.name), enabled_only=False)}
        inv = entry.get("sales_person")
        out = []
        for x in entry.get("items") or []:
            sp = (x.get("sales_person") if isinstance(x, dict) else None) or inv
            out.append(sp if isinstance(sp, str) and sp in allowed else None)
        return out
    except Exception:  # noqa: BLE001
        return []


def on_line_people_missing(invoice, profile, missing):
    from paris_erp import audit_log

    audit_log.log("salesperson_missing_offline", "Sales Invoice", invoice, pos_profile=profile.name,
                  reason="an offline sale was posted without a salesperson on some lines", details={"lines": missing})


# ---------------------------------------------------------------- Sales Person: the PARIS fields on any other route
def validate_sales_person(doc, method=None):
    """Sales Person validate (appended): the branch and the linked login are changed by the owner or whom he allows (SALES-TEAM-SETUP),
    within his own branches; nobody links himself (D-097: no self-grant)."""
    if _skip() or _is_writing():
        return
    before = None if doc.is_new() else doc.get_doc_before_save()
    old = {f: cstr(before.get(f)) if before is not None else "" for f in SP_FIELDS}
    new = {f: cstr(doc.get(f)) for f in SP_FIELDS}
    if old == new:
        return
    user = frappe.session.user
    if _owner_view(user):
        return
    _d036(user, _(WHAT["SALES-TEAM-SETUP"]))
    for br in {old["paris_branch"], new["paris_branch"]} - {""}:
        has_permission("SALES-TEAM-SETUP", branch=br, ref=(SP, doc.name))
        if not _in_scope(user, br):
            _refuse(_("Salesperson {0}: branch {1} is not yours.").format(doc.name, br))
    if not (old["paris_branch"] or new["paris_branch"]):
        has_permission("SALES-TEAM-SETUP", ref=(SP, doc.name))
    _check_login(user, new["paris_user"], doc.name)
    from paris_erp import audit_log

    audit_log.log("sales_person_saved", SP, doc.name, branch=new["paris_branch"] or old["paris_branch"], reason="changed on the Sales Person form",
                  details={"before": old, "after": new})


def _check_login(user, login, sp_name):
    if not login:
        return
    from paris_erp.owner import is_owner, same_user

    if same_user(user, login) and not _owner_view(user):
        _refuse(_("Nobody links his own login to a salesperson (the owner or a manager does it)."), "SELF")
    if is_owner(login):
        _bad(_("The owner account is not a salesperson."))
    if not frappe.db.get_value("User", login, "enabled"):
        _bad(_("User {0} does not exist or is disabled.").format(login))
    other = frappe.db.get_value(SP, {"paris_user": login, "name": ["!=", sp_name or ""]}, "name")
    if other:
        _bad(_("User {0} is already the login of salesperson {1}.").format(login, other), "DUPLICATE")


def _root():
    r = frappe.get_all(SP, filters={"is_group": 1}, order_by="lft asc", pluck="name", limit=1)
    if not r:
        _bad(_("No Sales Person group exists (ERPNext setup)."))
    return r[0]


@frappe.whitelist(methods=["POST"])
def save_sales_person(sales_person_name: str, branch: str, user: str | None = None, name: str | None = None, enabled: int | str = 1):
    """Add a salesperson to a branch, or change one (move, link a login, enable / disable). SALES-TEAM-SETUP within his own branches."""
    me = frappe.session.user
    _d036(me, _(WHAT["SALES-TEAM-SETUP"]))
    if not _is_branch(branch):
        _bad(_("{0} is not a PARIS branch (the warehouse of a POS Profile).").format(branch))
    old = _sp(name) if name else None
    if name and (not old or cint(old.is_group)):
        _bad(_("{0} is not a salesperson.").format(name))
    for br in {branch, (old.paris_branch if old else None)} - {None, ""}:
        has_permission("SALES-TEAM-SETUP", branch=br, ref=(SP, name) if name else None)
        if not _in_scope(me, br):
            _refuse(_("Branch {0} is not yours.").format(br))
    label = cstr(sales_person_name).strip()
    if not label or len(label) > 100:
        _bad(_("Give the salesperson's name."))
    login = cstr(user).strip() or None
    _check_login(me, login, name)
    before = {f: cstr(old.get(f)) for f in ("sales_person_name", "enabled") + SP_FIELDS} if old else None
    with _writing():
        if old:
            doc = frappe.get_doc(SP, old.name)
        else:
            doc = frappe.get_doc({"doctype": SP, "sales_person_name": label, "parent_sales_person": _root(), "is_group": 0})
        doc.sales_person_name = label
        doc.enabled = 1 if cint(enabled) else 0
        doc.paris_branch = branch
        doc.paris_user = login
        doc.flags.ignore_permissions = True
        doc.save() if old else doc.insert()
    after = {"sales_person_name": label, "enabled": str(doc.enabled), "paris_branch": branch, "paris_user": cstr(login)}
    from paris_erp import audit_log

    audit_log.log("sales_person_saved", SP, doc.name, branch=branch, reason="save_sales_person", details={"before": before, "after": after})
    return {"name": doc.name, "sales_person_name": label, "branch": branch, "user": login, "enabled": doc.enabled}


@frappe.whitelist(methods=["GET", "POST"])
def list_sales_people(branch: str | None = None):
    """The salespeople this person may see: the owner all; a manager / reader his branches; a salesperson himself."""
    user = frappe.session.user
    _d036(user, _(WHAT["SALES-REPORT"]))
    vis = _Vis(user)
    if not vis.any():
        has_permission("SALES-REPORT")
    if branch and not vis.branch_ok(branch):
        _refuse(_("Branch {0} is not yours.").format(branch))
    filters = {"is_group": 0}
    if branch:
        filters["paris_branch"] = branch
    rows = frappe.get_all(SP, filters=filters, fields=["name", "sales_person_name", "enabled", "paris_branch", "paris_user"], order_by="sales_person_name asc",
                          limit_page_length=0)
    return {"sales_people": [{"sales_person": r.name, "name": r.sales_person_name, "branch": r.paris_branch, "enabled": cint(r.enabled),
                              "user": r.paris_user if vis.full else None} for r in rows if vis.sees(r.name, r.paris_branch)]}


# ---------------------------------------------------------------- commission rules and targets
def _target_of(sp_doc, what):
    if not sp_doc or cint(sp_doc.is_group):
        _bad(_("Unknown salesperson."), "BAD_SALESPERSON")
    if not sp_doc.paris_branch:
        _bad(_("Salesperson {0} has no PARIS branch yet.").format(sp_doc.name), "BAD_SALESPERSON")
    return sp_doc.paris_branch


def _gate_person(action, sp, user):
    """After the D-097 gate: branch isolation and no self-grant (both fixed)."""
    branch = _target_of(sp, WHAT[action])
    if not _in_scope(user, branch):
        _refuse(_("Salesperson {0} is in branch {1}, not yours.").format(sp.name, branch))
    if _self(user, sp) and not _owner_view(user):
        _refuse(_("Nobody sets his own commission or target (D-097)."), "SELF")
    return branch


def _rules_of(people):
    if not people:
        return []
    return frappe.get_all(RULE, filters={"sales_person": ["in", sorted(people)]}, fields=RULE_FIELDS, order_by="valid_from asc, creation asc",
                          limit_page_length=0)


@frappe.whitelist(methods=["POST"])
def set_commission_rule(sales_person: str, basis: str, rate, reason: str, valid_from: str | None = None):
    """A NEW commission rule for one salesperson from `valid_from` (today by default; never before the first day of this month). The rule in
    force on a sale's day applies to that sale and to its returns. SALES-COMMISSION-SET (the owner by default)."""
    user = frappe.session.user
    _d036(user, _(WHAT["SALES-COMMISSION-SET"]))
    sp = _sp(sales_person)
    has_permission("SALES-COMMISSION-SET", branch=_target_of(sp, WHAT["SALES-COMMISSION-SET"]), ref=(SP, sp.name))
    branch = _gate_person("SALES-COMMISSION-SET", sp, user)
    try:
        basis, rate = L.check_rule(basis or L.DEFAULT_BASIS, rate)
        start = L.check_valid_from(valid_from, clock.today())
    except ValueError as e:
        _bad(str(e))
    why = _reason(reason)
    frappe.db.sql("select name from `tabSales Person` where name=%s for update", (sp.name,))
    before = L.rule_at(_rules_of([sp.name]), sp.name, start)
    with _writing():
        doc = frappe.get_doc({"doctype": RULE, "sales_person": sp.name, "branch": branch, "basis": basis, "rate": rate, "valid_from": start,
                              "reason": why, "set_by": user, "set_on": now_datetime()})
        doc.flags.ignore_permissions = True
        doc.insert()
    from paris_erp import audit_log

    audit_log.log("commission_rule_set", RULE, doc.name, branch=branch, reason=why,
                  details={"sales_person": sp.name, "before": {"basis": before["basis"], "rate": flt(before["rate"]), "valid_from": str(before["valid_from"])}
                           if before else None, "after": {"basis": basis, "rate": rate, "valid_from": str(start)}})
    if not _owner_view(user):
        PR.alert_owner(f"{user} set the commission of {sp.sales_person_name or sp.name}: {L.BASIS_AR[basis]} {rate:g} from {start}",
                       key=f"commission {doc.name}")
    return {"name": doc.name, "sales_person": sp.name, "branch": branch, "basis": basis, "basis_ar": L.BASIS_AR[basis], "rate": rate,
            "valid_from": str(start)}


@frappe.whitelist(methods=["POST"])
def set_target(sales_person: str, month: str, target_pieces, reason: str, target_value=None):
    """The monthly target of one salesperson in his branch, in pieces (value optional). One per person and month; setting it again changes it
    (logged before / after). Not for a month already over. SALES-TARGET-SET (the branch manager of that branch by default)."""
    user = frappe.session.user
    _d036(user, _(WHAT["SALES-TARGET-SET"]))
    sp = _sp(sales_person)
    has_permission("SALES-TARGET-SET", branch=_target_of(sp, WHAT["SALES-TARGET-SET"]), ref=(SP, sp.name))
    branch = _gate_person("SALES-TARGET-SET", sp, user)
    try:
        start, _end = L.month_range(month)
        pieces, value = L.check_target(target_pieces, target_value)
    except ValueError as e:
        _bad(str(e))
    if start < clock.today().replace(day=1):
        _bad(_("{0} is over: its target is not changed.").format(month))
    why = _reason(reason)
    frappe.db.sql("select name from `tabSales Person` where name=%s for update", (sp.name,))
    cur = frappe.db.get_value(TARGET, {"sales_person": sp.name, "month": month}, TARGET_FIELDS, as_dict=True)
    with _writing():
        if cur:
            doc = frappe.get_doc(TARGET, cur.name)
        else:
            doc = frappe.get_doc({"doctype": TARGET, "sales_person": sp.name, "month": month})
        doc.update({"branch": branch, "target_pieces": pieces, "target_value": value, "reason": why, "set_by": user, "set_on": now_datetime()})
        doc.flags.ignore_permissions = True
        doc.save() if cur else doc.insert()
    from paris_erp import audit_log

    audit_log.log("sales_target_set", TARGET, doc.name, branch=branch, reason=why,
                  details={"sales_person": sp.name, "month": month,
                           "before": {"target_pieces": cur.target_pieces, "target_value": cur.target_value, "branch": cur.branch} if cur else None,
                           "after": {"target_pieces": pieces, "target_value": value, "branch": branch}})
    return {"name": doc.name, "sales_person": sp.name, "branch": branch, "month": month, "target_pieces": pieces, "target_value": value}


# ---------------------------------------------------------------- reading
class _Vis:
    """What one person may see: the owner everything; a reader (SALES-REPORT) his branches (a chain-wide reader every branch); a salesperson
    (SALES-OWN-VIEW) his own rows."""

    def __init__(self, user, own_only=False):
        self.user = user
        self.owner = _owner_view(user)
        self.restricted = B.is_restricted(user)
        self.own = set(_own_people(user)) if _allowed("SALES-OWN-VIEW", user) else set()
        self.chain = False
        self.branches = set()
        if not self.owner and not own_only:
            if self.restricted:
                self.branches = {b for b in B.user_branches(user) if _allowed("SALES-REPORT", user, b)}
            else:
                self.chain = _allowed("SALES-REPORT", user)
        if own_only and self.owner:
            self.owner = False
        self.full = self.owner or self.chain or bool(self.branches)

    def any(self):
        return self.owner or self.chain or bool(self.branches) or bool(self.own)

    def branch_ok(self, branch):
        return self.owner or self.chain or branch in self.branches or bool(frappe.get_all(SP, filters={"name": ["in", sorted(self.own) or ["-"]],
                                                                                                      "paris_branch": branch}, limit=1))

    def sees(self, sp, branch):
        return self.owner or self.chain or (branch in self.branches) or (sp in self.own)


def _visibility(user, own_only=False):
    vis = _Vis(user, own_only)
    if not vis.any():
        has_permission("SALES-REPORT")        # refuses ([NOT_ALLOWED] / [ASK_OWNER]); the owner and readers never get here
    return vis


def _hide_values(user):
    """Money closed by the blind drawer rule (D-026 #2 / D-032 (3) / D-035): a cashier, and anyone while he sells himself."""
    from paris_erp import blind

    if _owner_view(user):
        return False
    return bool(blind.is_blind(user) or blind.sells_now(user))


def _month_data(start, end, sales_person=None):
    q = {"s": start, "e": end, "sp": sales_person or ""}
    sales = frappe.db.sql("""select si.name as invoice, si.posting_date, si.pos_profile, sii.name as `row`, sii.item_code, sii.qty,
                                    sii.base_net_amount as net_amount, sii.paris_sales_person as sales_person
                             from `tabSales Invoice Item` sii join `tabSales Invoice` si on si.name = sii.parent and sii.parenttype = 'Sales Invoice'
                             where si.docstatus = 1 and si.is_pos = 1 and si.is_return = 0 and si.posting_date between %(s)s and %(e)s
                               and ifnull(sii.paris_sales_person, '') != '' and (%(sp)s = '' or sii.paris_sales_person = %(sp)s)
                             order by si.posting_date, si.name, sii.idx""", q, as_dict=True)
    rets = frappe.db.sql("""select r.name as invoice, r.posting_date, ri.name as `row`, ri.item_code, ri.qty as qty, o.qty as orig_qty,
                                   o.base_net_amount as orig_net, o.paris_sales_person as sales_person, os.posting_date as orig_date,
                                   os.pos_profile as orig_profile
                            from `tabSales Invoice Item` ri join `tabSales Invoice` r on r.name = ri.parent and ri.parenttype = 'Sales Invoice'
                            join `tabSales Invoice Item` o on o.name = ri.sales_invoice_item and o.parenttype = 'Sales Invoice'
                            join `tabSales Invoice` os on os.name = o.parent
                            where r.docstatus = 1 and r.is_pos = 1 and r.is_return = 1 and os.docstatus = 1 and os.is_pos = 1
                              and r.posting_date between %(s)s and %(e)s
                              and ifnull(o.paris_sales_person, '') != '' and (%(sp)s = '' or o.paris_sales_person = %(sp)s)
                            order by r.posting_date, r.name, ri.idx""", q, as_dict=True)
    for s in sales:
        s.branch = B.branch_of_profile(s.pos_profile)
    for t in rets:
        t.branch = B.branch_of_profile(t.orig_profile)      # the original sale's branch: commission and target are where he sold
        t.returned_qty = abs(flt(t.qty))
    return sales, rets


def _report(month, branch, sales_person, detail, own_only):
    user = frappe.session.user
    _d036(user, _(WHAT["SALES-REPORT"]))
    vis = _visibility(user, own_only)
    try:
        start, end = L.month_range(month or str(clock.today())[:7])
    except ValueError as e:
        _bad(str(e))
    if branch and not vis.branch_ok(branch):
        _refuse(_("Branch {0} is not yours.").format(branch))
    if sales_person and not isinstance(sales_person, str):
        _bad(_("Unknown salesperson."))
    sales, rets = _month_data(start, end, sales_person)

    def keep(sp, br):
        return vis.sees(sp, br) and (not branch or br == branch)
    sales = [s for s in sales if keep(s.sales_person, s.branch)]
    rets = [t for t in rets if keep(t.sales_person, t.branch)]
    tg = frappe.get_all(TARGET, filters={"month": f"{start:%Y-%m}"}, fields=TARGET_FIELDS, limit_page_length=0)
    targets = {(t.sales_person, t.branch): {"target_pieces": t.target_pieces, "target_value": flt(t.target_value) or None} for t in tg
               if keep(t.sales_person, t.branch) and (not sales_person or t.sales_person == sales_person)}
    people = {s.sales_person for s in sales} | {t.sales_person for t in rets} | {k[0] for k in targets}
    rep = L.report([dict(s) for s in sales], [dict(t) for t in rets], [dict(r) for r in _rules_of(people)], targets, detail=bool(cint(detail)))
    names = dict(frappe.get_all(SP, filters={"name": ["in", sorted(people) or ["-"]]}, fields=["name", "sales_person_name"], as_list=True))
    for r in rep["rows"]:
        r["name"] = names.get(r["sales_person"]) or r["sales_person"]
        if r.get("rule"):
            r["rule"]["basis_ar"] = L.BASIS_AR.get(r["rule"]["basis"])
    if _hide_values(user):
        rep = L.strip_values(rep)
    rep.update({"month": f"{start:%Y-%m}", "start": str(start), "end": str(end), "branch": branch, "is_owner": vis.owner,
                "scope": "all" if (vis.owner or vis.chain) else ("branches" if vis.branches else "own"),
                "branches": sorted(vis.branches) if vis.branches else None})
    return rep


@frappe.whitelist(methods=["GET", "POST"])
def sales_team_report(month: str | None = None, branch: str | None = None, sales_person: str | None = None, detail: int | str = 0):
    """Sales vs target and commission due per salesperson and branch for a month (returns netted). The owner every branch; a manager his
    branches; a salesperson his own rows; pieces only for anyone the blind drawer rule closes money to."""
    user = frappe.session.user
    _d036(user, _(WHAT["SALES-REPORT"]))
    if not _Vis(user).any():
        has_permission("SALES-REPORT")        # neither a reader nor a linked salesperson: refused ([NOT_ALLOWED] / [ASK_OWNER])
    return _report(month, branch, sales_person, detail, own_only=False)


@frappe.whitelist(methods=["GET", "POST"])
def my_sales(month: str | None = None, detail: int | str = 0):
    """A salesperson's own numbers (his linked login): pieces, target, achievement and, unless the blind drawer rule closes money to him, value
    and commission."""
    user = frappe.session.user
    _d036(user, _(WHAT["SALES-OWN-VIEW"]))
    has_permission("SALES-OWN-VIEW")
    if not _own_people(user):
        _refuse(_("Your login is not linked to a salesperson."), "NOT_A_SALESPERSON")
    return _report(month, None, None, detail, own_only=True)


@frappe.whitelist(methods=["GET", "POST"])
def list_rules(sales_person: str | None = None):
    """Commission rules (history) of the salespeople this person may see."""
    user = frappe.session.user
    _d036(user, _(WHAT["SALES-REPORT"]))
    vis = _Vis(user)
    if not vis.any():
        has_permission("SALES-REPORT")
    filters = {"sales_person": sales_person} if sales_person else {}
    rows = frappe.get_all(RULE, filters=filters, fields=RULE_FIELDS, order_by="valid_from desc, creation desc", limit_page_length=500)
    hide = _hide_values(user)
    return {"rules": [{"name": r.name, "sales_person": r.sales_person, "branch": r.branch, "basis": r.basis, "basis_ar": L.BASIS_AR.get(r.basis),
                       "rate": None if hide else flt(r.rate), "valid_from": str(r.valid_from), "set_by": r.set_by if vis.full else None}
                      for r in rows if vis.sees(r.sales_person, r.branch)]}


# ---------------------------------------------------------------- document permission hooks (list and single document)
def _cond(table, user):
    if _owner_view(user):
        return ""
    if not user or user == "Guest" or _d036_blind(user):
        return "1=0"
    if table == RULE and _hide_values(user):
        return "1=0"              # rates are money: closed while the blind drawer rule closes money to him (list_rules hides them too)
    vis = _Vis(user)
    if vis.chain:
        return ""
    parts = []
    if vis.branches:
        parts.append(f"`tab{table}`.`branch` in ({B._in_list(sorted(vis.branches))})")
    if vis.own:
        parts.append(f"`tab{table}`.`sales_person` in ({B._in_list(sorted(vis.own))})")
    return "(" + " or ".join(parts) + ")" if parts else "1=0"


def q_rule(user=None, doctype=None):
    return _cond(RULE, user or frappe.session.user)


def q_target(user=None, doctype=None):
    return _cond(TARGET, user or frappe.session.user)


def doc_permission(doc, ptype=None, user=None, **kwargs):
    """Frappe 16 has_permission hook (False refuses; Administrator skips it: the route guard covers him). Read only: writes go through here."""
    user = user or frappe.session.user
    if ptype not in READ_TYPES:
        return False
    if _owner_view(user):
        return True
    if not user or user == "Guest" or _d036_blind(user):
        return False
    vis = _Vis(user)
    if doc is None or not hasattr(doc, "get"):
        return vis.any()
    if doc.get("doctype") == RULE and _hide_values(user):
        return False
    return vis.sees(doc.get("sales_person"), doc.get("branch"))


# ---------------------------------------------------------------- shares, versions, the route guard (Administrator skips has_permission)
def guard_share(doc, method=None, *args, **kwargs):
    """DocShare validate: Frappe opens a shared document whatever its has_permission hook says: rules and targets are never shared."""
    dt, name = doc.get("share_doctype"), cstr(doc.get("share_name"))
    if dt in DTS or (dt == "Version" and bool(name) and frappe.db.get_value("Version", name, "ref_doctype") in DTS):
        _refuse(_("Commission rules and sales targets are not shared; the owner gives access with a permission rule."), "SALES_NO_SHARE")


def q_version(user=None, doctype=None):
    if _owner_view(user or frappe.session.user):
        return ""
    return "ifnull(`tabVersion`.`ref_doctype`, '') not in ({0})".format(", ".join(frappe.db.escape(x) for x in DTS))


def version_permission(doc, ptype=None, user=None, **kwargs):
    if doc is None or not hasattr(doc, "get"):
        return True
    return not (doc.get("ref_doctype") in DTS and not _owner_view(user or frappe.session.user))


def _names_in_path(path, doctype):
    out = []
    p = unquote(cstr(path))
    for prefix in (f"/api/resource/{doctype}/", f"/api/v1/resource/{doctype}/", f"/api/v2/document/{doctype}/"):
        if p.startswith(prefix):
            out.append(p[len(prefix):].split("/")[0].split("?")[0])
    return [n for n in out if n]


def refuse_request(user, path, fd, method=None):
    """Every route: D-036 (Administrator / a System Manager who is no accountant, once an owner is designated) reaches no commission rule or
    sales target; a Version row of one is the owner's alone."""
    from paris_erp import blind

    if not user or user == "Guest":
        return
    fd = fd or {}
    path = unquote(cstr(path))
    if _owner_view(user):
        return
    named = blind._doctypes_named(fd) | {blind._doctype_of(path, fd)}
    if fd.get("parent") in DTS:
        named.add(fd.get("parent"))
    texts = " ".join([path] + [v for v in fd.values() if isinstance(v, str)]).lower()
    mentioned = any(m.lower() in texts for m in DTS)
    if (named & set(DTS) or mentioned) and _d036_blind(user):
        _refuse(_("The sales team figures are not open to you (D-036)."), "COMPANY_FIGURES")
    if "Version" in named or _names_in_path(path, "Version") or path.startswith(("/api/resource/Version", "/api/v2/document/Version")):
        if mentioned:
            _refuse(_("The history of commission rules and targets is not open to you."), "PERMISSION")
        for n in _names_in_path(path, "Version") + [v for k, v in fd.items() if k in ("name", "docname") and isinstance(v, str)]:
            if frappe.db.get_value("Version", n, "ref_doctype") in DTS:
                _refuse(_("The history of commission rules and targets is not open to you."), "PERMISSION")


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
    if path.startswith(("/api/", "/printview", "/app/", "/desk/")) or fd.get("cmd"):
        refuse_request(user, path, fd, method=getattr(request, "method", None))


def after_auth():
    """An API key / token request is authenticated after before_request: the same guard then (as blind.after_auth)."""
    if not getattr(frappe.local, "request", None) or not frappe.get_request_header("Authorization"):
        return
    if frappe.session.user in ("", "Guest"):
        return
    before_request()
