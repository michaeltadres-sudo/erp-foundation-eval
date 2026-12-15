"""Branch separation (owner decision D-025 #2 and #3).

A branch is the stock location of a POS Profile (POS Profile.warehouse): two terminals of one shop share a warehouse and
so a branch. A user's branches are the warehouses of the POS Profiles that list the user (POS Profile > Applicable for
Users). A branch manager is a user with the PARIS Branch Manager role; he manages the branches he is listed on, and only
those. Any other branch needs an explicit PARIS Branch Authority (System Manager only, logged, off unless enabled).

Who is branch-restricted: every signed-in user, unless he holds the chain-wide role (System Manager), is Administrator or the
designated owner, or (D-114, Michael 15 Dec 2026) holds an accountant role (Accounts Manager / Accounts User) AND the owner's
ACC-ALL-BRANCHES permission for every branch (a PARIS Permission Rule, D-097). Seeing every branch is no longer built into the
accountant roles (it was, D-025): without the owner's grant an accountant reads only the branches he works in (listed on a
POS Profile, as a branch manager; an accountant is never listed, D-026 / D-032) and the branches the owner granted him one by
one; his accounting documents are limited by q_accounts / has_permission_accounts (paris_erp.branch_scope_logic). A branch-restricted user reads only the
documents of their own branches (Sales Invoice, POS Opening / Closing Entry, PARIS Cash Move, PARIS Sync Issue, PARIS
Gift Card, PARIS WhatsApp Message), through two official Frappe extension points:
- permission_query_conditions: every list (frappe.client.get_list / get_value / get_count, /api/resource lists, desk);
- has_permission: every single document (frappe.client.get, /api/resource/<doctype>/<name>, desk form, print).
A document without a branch (e.g. a Sales Invoice without a POS Profile) is not readable by a branch-restricted user.

ERPNext User Permission records are also kept in step (sync_user_permissions) for the POS documents that are never read
across branches (POS Opening Entry, POS Closing Entry, PARIS Cash Move, PARIS Sync Issue). They are NOT used for Sales
Invoice: ERPNext's own make_sales_return checks read permission on the original invoice, and a User Permission would
then make the approved cross-branch return (D-025 #2) impossible without changing ERPNext. The has_permission hook
grants that one read only inside the cashier API, for the original invoice of an approved return (grant_read)."""
import frappe
from frappe import _
from frappe.utils import getdate

from paris_erp import branch_scope_logic as L
from paris_erp import clock

MANAGER_ROLE = "PARIS Branch Manager"
CHAIN_WIDE_ROLES = ("System Manager",)          # D-114: the accountant roles are chain-wide only with the owner's ACC-ALL-BRANCHES rule
ACCOUNTS_ROLES = L.ACCOUNTS_ROLES
ACC_ALL_BRANCHES = L.ACC_ALL_BRANCHES
UP_DOCTYPES = ("POS Opening Entry", "POS Closing Entry", "PARIS Cash Move", "PARIS Sync Issue")
SI = "Sales Invoice"


def _cache():
    c = getattr(frappe.local, "paris_branch_cache", None)
    if c is None:
        c = frappe.local.paris_branch_cache = {}
    return c


def clear_cache():
    frappe.local.paris_branch_cache = {}


def profiles_of_user(user):
    """POS Profiles that list the user (enabled ones only)."""
    key = ("profiles", user)
    c = _cache()
    if key not in c:
        names = frappe.get_all("POS Profile User", filters={"user": user, "parenttype": "POS Profile"}, pluck="parent")
        c[key] = sorted(set(frappe.get_all("POS Profile", filters={"name": ["in", names], "disabled": 0}, pluck="name"))) if names else []
    return c[key]


def branch_of_profile(pos_profile):
    if not pos_profile:
        return None
    key = ("branch", pos_profile)
    c = _cache()
    if key not in c:
        c[key] = frappe.db.get_value("POS Profile", pos_profile, "warehouse")
    return c[key]


def _listed_branches(user):
    """The branches the user works in: the warehouses of the enabled POS Profiles that list him."""
    return {b for b in (branch_of_profile(p) for p in profiles_of_user(user)) if b}


def all_branches():
    key = ("all_branches",)
    c = _cache()
    if key not in c:
        c[key] = sorted({w for w in frappe.get_all("POS Profile", filters={"disabled": 0}, pluck="warehouse") if w})
    return c[key]


def holds_accounts_role(user):
    return bool(_roles(user) & set(ACCOUNTS_ROLES))


def accounts_scope(user):
    """D-114: (chain_wide, branches) of an accountant from the owner's live ACC-ALL-BRANCHES rules (paris_erp.branch_scope_logic)."""
    key = ("acc_scope", user)
    c = _cache()
    if key not in c:
        from paris_erp import permission_rules as PR

        rules = [{"decision": r.decision, "branch": r.branch} for r in PR._rules(user, ACC_ALL_BRANCHES) if PR._live(r, user)]
        general_grant = any(not r["branch"] and r["decision"] == "Grant" for r in rules)
        c[key] = L.accounts_scope(rules, _listed_branches(user), all_branches() if general_grant else ())
    return c[key]


def user_branches(user=None):
    user = user or frappe.session.user
    out = _listed_branches(user)
    if user not in ("Administrator", "Guest") and holds_accounts_role(user):
        out |= set(accounts_scope(user)[1])
    return sorted(out)


def profiles_of_branches(branches):
    if not branches:
        return []
    return sorted(frappe.get_all("POS Profile", filters={"warehouse": ["in", list(branches)]}, pluck="name"))


def _roles(user):
    key = ("roles", user)
    c = _cache()
    if key not in c:
        c[key] = set(frappe.get_roles(user))
    return c[key]


def is_chain_wide(user=None):
    """Administrator, the designated owner, a System Manager, or (D-114) an accountant with the owner's ACC-ALL-BRANCHES rule for every branch."""
    user = user or frappe.session.user
    if user == "Administrator" or bool(_roles(user) & set(CHAIN_WIDE_ROLES)):
        return True
    if user == "Guest" or not holds_accounts_role(user):
        return False
    from paris_erp.owner import is_designated

    return is_designated(user) or accounts_scope(user)[0]


def accounts_limited(user=None):
    """D-114: an accountant who has not the owner's every-branch permission: his accounting documents and reports are limited."""
    user = user or frappe.session.user
    return user not in ("Administrator", "Guest") and holds_accounts_role(user) and not is_chain_wide(user)


def is_branch_staff(user=None):
    """The staff of a branch, as before D-114: not an accountant, System Manager or Administrator. Only they are refused stock documents
    (guard_stock_document); an accountant's stock documents are still limited to his branches by the permission conditions."""
    user = user or frappe.session.user
    if user == "Guest":
        return True
    return not (user == "Administrator" or bool(_roles(user) & set(CHAIN_WIDE_ROLES)) or holds_accounts_role(user) or is_chain_wide(user))


def is_restricted(user=None):
    """Deny by default (review 2, Q06): every signed-in user is branch-restricted except the explicit chain-wide role
    (System Manager), Administrator, the designated owner and an accountant with the owner's every-branch rule (D-114). A user on no POS Profile has no branch, so he
    reads no branch document at all and makes no stock document (guard_stock_document). Any future stock / warehouse
    role that must work across branches has to be added to CHAIN_WIDE_ROLES explicitly (an owner decision)."""
    user = user or frappe.session.user
    if user == "Guest":
        return True
    return not is_chain_wide(user)


def allowed_profiles(user=None):
    """POS Profiles whose documents the user may read: every profile of the user's branches."""
    user = user or frappe.session.user
    return profiles_of_branches(user_branches(user))


def manages_branch(branch, user=None):
    """True when the user is a PARIS Branch Manager listed on a profile of that branch (no other way, D-025 #3)."""
    user = user or frappe.session.user
    return bool(branch) and MANAGER_ROLE in _roles(user) and branch in _listed_branches(user)


MAX_AUTHORITY_DAYS = 7         # D-058 (OD-A2-5): the longest a branch authority may run after the owner enabled it; renewal = a new enabling change by the owner


def max_authority_days():
    """The constant, or SHORTER from the site config `paris_max_authority_days` (never longer)."""
    try:
        n = int(frappe.get_site_config().get("paris_max_authority_days") or 0)
    except Exception:  # noqa: BLE001
        n = 0
    return min(MAX_AUTHORITY_DAYS, n) if n >= 1 else MAX_AUTHORITY_DAYS


def _authority_usable(a):
    """D-057 RA-14, use time: the row counts only if the designated owner made the last change that left it enabled (server-set enabled_by, and the newest authority_change row
    of the sealed audit log is his), valid_until is set, not past, and at most max_authority_days() after enabled_at. A row enabled by anyone else, by SQL, or before this rule
    (no enabled_by) grants nothing until the owner saves it again."""
    from frappe.utils import add_days, get_datetime

    from paris_erp.owner import is_owner

    # is_owner: the designated account, or Administrator while none is designated (D-033 bootstrap), checked at the moment of use
    if not (a.get("enabled_by") and is_owner(a.enabled_by) and a.get("enabled_at") and a.get("valid_until")):
        return False
    until, enabled_on = getdate(a.valid_until), getdate(get_datetime(a.enabled_at))
    if until < clock.today() or until > getdate(add_days(enabled_on, max_authority_days())):     # review E RE-1: the PARIS date, from UTC
        return False
    last = frappe.db.sql("select user from `tabPARIS Audit Log` where event='authority_change' and reference_doctype='PARIS Branch Authority' and reference_name=%s "
                         "order by creation desc limit 1", [a.name])
    return bool(last) and is_owner(last[0][0])


def expire_authorities():
    """D-058 auto-expiry (scheduler, daily, and the bench): every enabled authority that is past valid_until or that the use-time rule no longer honours is switched off,
    with an authority_change row by the system. A switched-off authority comes back only by a new enabling change of the owner (with his code)."""
    if not frappe.db.table_exists("PARIS Branch Authority"):
        return []
    from paris_erp.audit_log import log

    off = []
    for a in frappe.get_all("PARIS Branch Authority", filters={"enabled": 1}, fields=["name", "user", "warehouse", "valid_until", "reason", "enabled_by", "enabled_at"]):
        if _authority_usable(a):
            continue
        frappe.db.set_value("PARIS Branch Authority", a.name, "enabled", 0, update_modified=True)
        log("authority_change", "PARIS Branch Authority", a.name, reason="expired or no longer the owner's grant: switched off by the system", branch=a.warehouse,
            details={"user": a.user, "fields": ["enabled"], "expired": True, "before": {"enabled": 1, "valid_until": str(a.valid_until)}, "after": {"enabled": 0}})
        off.append(a.name)
    frappe.db.commit()  # nosemgrep: a scheduled job commits its own work
    return off


def authority_for(branch, user=None):
    """The enabled, unexpired PARIS Branch Authority that lets this manager approve in another branch, or None (D-057 RA-14: only the owner's own, short, current grant)."""
    user = user or frappe.session.user
    if not branch or MANAGER_ROLE not in _roles(user) or not frappe.db.table_exists("PARIS Branch Authority"):
        return None
    for a in frappe.get_all("PARIS Branch Authority", filters={"user": user, "warehouse": branch, "enabled": 1},
                            fields=["name", "valid_until", "reason", "enabled_by", "enabled_at"]):
        if _authority_usable(a):
            return a
    return None


# ---------------------------------------------------------------- read grant inside the cashier API only
def grant_read(doctype, name):
    """Allow the current request to read one document of another branch (the original invoice of an approved
    cross-branch return, read by ERPNext's make_sales_return). frappe.flags lives for one request and cannot be set
    by a client; revoke_read() ends it."""
    grants = frappe.flags.paris_branch_grants or set()
    grants.add((doctype, name))
    frappe.flags.paris_branch_grants = grants


def revoke_read(doctype, name):
    grants = frappe.flags.paris_branch_grants or set()
    grants.discard((doctype, name))
    frappe.flags.paris_branch_grants = grants


def _granted(doc):
    return (doc.doctype, doc.name) in (frappe.flags.paris_branch_grants or set())


# ---------------------------------------------------------------- the branch of a document
def profile_of_doc(doc):
    dt = doc.doctype
    if dt == "POS Profile":
        return doc.name
    if dt in (SI, "POS Invoice", "POS Opening Entry", "POS Closing Entry", "PARIS Cash Move", "PARIS Sync Issue", "PARIS Gift Card Entry"):
        return doc.get("pos_profile")
    if dt == "PARIS Gift Card":
        return frappe.db.get_value("PARIS Gift Card Entry", {"gift_card": doc.name, "entry_type": "Issue"}, "pos_profile") if doc.name else None
    if dt == "PARIS WhatsApp Message":
        return frappe.db.get_value(SI, doc.get("sales_invoice"), "pos_profile") if doc.get("sales_invoice") else None
    if dt == "PARIS Return Approval":
        return doc.get("receiving_pos_profile")
    return None


# Stock documents (review 2, P01 / Q01 / Q03): scoped by warehouse for a branch-restricted user.
WAREHOUSE_FIELDS = {  # doctype: (parent warehouse fields, child table doctype, child warehouse fields)
    "Stock Ledger Entry": (("warehouse",), None, ()),
    "Bin": (("warehouse",), None, ()),
    "Stock Entry": (("from_warehouse", "to_warehouse"), "Stock Entry Detail", ("s_warehouse", "t_warehouse")),
    "Delivery Note": (("set_warehouse",), "Delivery Note Item", ("warehouse",)),
    "Sales Order": (("set_warehouse",), "Sales Order Item", ("warehouse",)),
    "Stock Reconciliation": (("set_warehouse",), "Stock Reconciliation Item", ("warehouse",)),
}


def warehouses_of_doc(doc):
    pf, child, cf = WAREHOUSE_FIELDS[doc.doctype]
    out = {doc.get(f) for f in pf}
    if child:
        for row in doc.get("items") or []:
            out.update(row.get(f) for f in cf)
    return {w for w in out if w}


def has_permission_by_warehouse(doc, ptype=None, user=None, **kwargs):
    """A branch-restricted user touches a stock document only if all its warehouses are in his branches."""
    user = user or frappe.session.user
    if not is_restricted(user):
        return True
    whs = warehouses_of_doc(doc)
    return bool(whs) and whs <= set(user_branches(user))


def q_by_warehouse(user=None, doctype=None):
    user = user or frappe.session.user
    if not doctype or not is_restricted(user):
        return ""
    allowed = _in_list(user_branches(user))
    if not allowed:
        return "1=0"
    pf, child, cf = WAREHOUSE_FIELDS[doctype]
    parent = " and ".join(f"ifnull(`tab{doctype}`.`{f}`, '') in ('', {allowed})" for f in pf)
    cond = f"({parent})"
    if child:
        bad = " or ".join(f"ifnull(c.`{f}`, '') not in ('', {allowed})" for f in cf)
        cond += (f" and not exists (select 1 from `tab{child}` c where c.parent = `tab{doctype}`.`name` and ({bad}))"
                 f" and (exists (select 1 from `tab{child}` c2 where c2.parent = `tab{doctype}`.`name`)"
                 f" or {' or '.join(f'`tab{doctype}`.`{f}` in ({allowed})' for f in pf)})")
    return cond


def guard_stock_document(doc, method=None):
    """Review 2, P01 / P02 (D-025 #1, D-027 priority): stock leaves a branch only through a sale or a return of the
    cashier API. A branch-restricted user creates, changes, submits, cancels or deletes no Stock Entry, Delivery Note,
    Sales Order, Stock Reconciliation, Purchase Receipt or Material Request, through any route."""
    if frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch:
        return
    if is_branch_staff(frappe.session.user):
        frappe.throw(_("[BRANCH_STOCK_GUARD] A {0} is not made by branch staff: stock leaves a branch only through a sale or a "
                       "return on the PARIS cashier screen.").format(_(doc.doctype)), frappe.PermissionError, title=_("PARIS"))


def q_stock_ledger_entry(user=None, doctype=None):
    return q_by_warehouse(user, "Stock Ledger Entry")


def q_bin(user=None, doctype=None):
    return q_by_warehouse(user, "Bin")


def q_stock_entry(user=None, doctype=None):
    return q_by_warehouse(user, "Stock Entry")


def q_delivery_note(user=None, doctype=None):
    return q_by_warehouse(user, "Delivery Note")


def q_sales_order(user=None, doctype=None):
    return q_by_warehouse(user, "Sales Order")


def q_stock_reconciliation(user=None, doctype=None):
    return q_by_warehouse(user, "Stock Reconciliation")


def q_pos_profile(user=None, doctype=None):
    return _query("POS Profile", "name", user)


GUARDED_FILE_DOCTYPES = ("Sales Invoice", "POS Invoice", "POS Opening Entry", "POS Closing Entry", "PARIS Cash Move", "PARIS Sync Issue",
                         "PARIS Gift Card", "PARIS Gift Card Entry", "PARIS Return Approval", "PARIS WhatsApp Message", "Stock Entry",
                         "Delivery Note", "Sales Order", "Stock Reconciliation", "POS Profile", "Purchase Receipt", "Material Request")


def q_file(user=None, doctype=None):
    """Review 2, Q04: a branch-restricted user does not list the attachments of another branch's documents (attachments
    of the guarded doctypes are listed only for his own branches' Sales Invoices)."""
    user = user or frappe.session.user
    if not is_restricted(user):
        return ""
    allowed = _in_list(allowed_profiles(user))
    own = (f" or (`tabFile`.`attached_to_doctype` = 'Sales Invoice' and `tabFile`.`attached_to_name` in "
           f"(select si.name from `tabSales Invoice` si where si.pos_profile in ({allowed})))") if allowed else ""
    doctypes = GUARDED_FILE_DOCTYPES
    if accounts_limited(user):
        # D-114: an accountant without the every-branch rule lists the attachments of the accounting documents of his branches only
        doctypes = tuple(dict.fromkeys(GUARDED_FILE_DOCTYPES + L.ACCOUNTS_SCOPED_DOCTYPES))
        branches, profiles = _accounts_sql(user)
        for dt in ("Purchase Invoice", "Purchase Receipt", "Purchase Order", "Payment Entry"):
            cond = L.condition(dt, f"`tab{dt}`", branches, profiles)
            if cond != "1=0":
                own += (f" or (`tabFile`.`attached_to_doctype` = '{dt}' and `tabFile`.`attached_to_name` in "
                        f"(select `tab{dt}`.`name` from `tab{dt}` where {cond}))")
    guarded = _in_list(doctypes)
    return f"(ifnull(`tabFile`.`attached_to_doctype`, '') not in ({guarded}){own})"


# ---------------------------------------------------------------- D-114: the accounting documents of an accountant without the every-branch rule
def _accounts_sql(user):
    branches = user_branches(user)
    return _in_list(branches), _in_list(profiles_of_branches(branches))


def q_accounts(user=None, doctype=None):
    """permission_query_conditions of the accounting doctypes (branch_scope_logic.ACCOUNTS_SCOPED_DOCTYPES), APPENDED to any other feature's.
    Nothing for anyone but an accountant without the owner's ACC-ALL-BRANCHES rule for every branch."""
    user = user or frappe.session.user
    if not doctype or not accounts_limited(user):
        return ""
    branches, profiles = _accounts_sql(user)
    return L.condition(doctype, f"`tab{doctype}`", branches, profiles)


def _stored_in_scope(doctype, name, user):
    if not doctype or not name or doctype not in (SI, "POS Invoice", *L.ACCOUNTS_SCOPED_DOCTYPES):
        return False
    branches, profiles = _accounts_sql(user)
    if doctype in (SI, "POS Invoice"):
        cond = f"`tab{doctype}`.pos_profile in ({profiles})" if profiles else "1=0"
    else:
        cond = L.condition(doctype, f"`tab{doctype}`", branches, profiles)
    return bool(frappe.db.sql(f"select 1 from `tab{doctype}` where `tab{doctype}`.`name` = %s and ({cond}) limit 1", [name]))  # nosemgrep: cond is built from escaped values


def _warehouses(doc):
    pf, _child, cf = L.WAREHOUSE_SCOPED[doc.doctype]
    out = {doc.get(f) for f in pf}
    for row in doc.get("items") or []:
        out.update(row.get(f) for f in cf)
    return {w for w in out if w}


def has_permission_accounts(doc, ptype=None, user=None, **kwargs):
    """has_permission of the accounting doctypes (D-114), every ptype: an accountant without the every-branch rule touches a purchase only
    when all its warehouses are his branches, a payment only when every invoice it pays is of his branches, a ledger row only of such a
    voucher, and no chain-level accounting document. Can only deny."""
    user = user or frappe.session.user
    if not accounts_limited(user):
        return True
    dt = doc.doctype
    if dt in L.CHAIN_LEVEL_DOCTYPES:
        return False
    if dt in L.WAREHOUSE_SCOPED:
        return L.warehouses_in_scope(_warehouses(doc), user_branches(user))
    if dt == "Payment Entry":
        refs = [(r.get("reference_doctype"), r.get("reference_name")) for r in (doc.get("references") or [])]
        return bool(refs) and all(_stored_in_scope(rd, rn, user) for rd, rn in refs)
    if dt in L.LEDGER_SCOPED:
        return _stored_in_scope(doc.get("voucher_type"), doc.get("voucher_no"), user)
    return True


def has_permission(doc, ptype=None, user=None, **kwargs):
    """has_permission hook: a branch-restricted user may only touch documents of their own branches. Can only deny."""
    user = user or frappe.session.user
    if not is_restricted(user):
        return True
    if ptype in ("read", "select", "print", "email") and _granted(doc):
        return True
    profile = profile_of_doc(doc)
    if not profile and ptype == "create" and doc.is_new():
        # ERPNext's make_sales_return checks "create" on the still-empty return before the cashier API sets its POS
        # Profile; the insert is checked again with the profile set. Outside the API a branch user creates nothing
        # without a branch (e.g. no non-POS Sales Invoice through REST).
        from paris_erp.pos_guard import in_cashier_api

        return in_cashier_api()
    branch = branch_of_profile(profile)
    return bool(branch) and branch in user_branches(user)


def _in_list(values):
    return ", ".join(frappe.db.escape(v) for v in values) if values else None


def _query(doctype, column, user):
    from paris_erp import blind          # review 5 F1b: aggregates refused at the query for a blind cashier

    blind.guard_aggregate_query(doctype)
    user = user or frappe.session.user
    if not is_restricted(user):
        return ""
    allowed = _in_list(allowed_profiles(user))
    if not allowed:
        return "1=0"
    return f"`tab{doctype}`.`{column}` in ({allowed})"


def q_sales_invoice(user=None, doctype=None):
    return _query(SI, "pos_profile", user)


def q_pos_invoice(user=None, doctype=None):
    return _query("POS Invoice", "pos_profile", user)


def q_pos_opening(user=None, doctype=None):
    return _query("POS Opening Entry", "pos_profile", user)


def q_pos_closing(user=None, doctype=None):
    return _query("POS Closing Entry", "pos_profile", user)


def q_cash_move(user=None, doctype=None):
    return _query("PARIS Cash Move", "pos_profile", user)


def q_sync_issue(user=None, doctype=None):
    return _query("PARIS Sync Issue", "pos_profile", user)


def q_gift_card_entry(user=None, doctype=None):
    return _query("PARIS Gift Card Entry", "pos_profile", user)


def q_return_approval(user=None, doctype=None):
    return _query("PARIS Return Approval", "receiving_pos_profile", user)


def q_gift_card(user=None, doctype=None):
    user = user or frappe.session.user
    if not is_restricted(user):
        return ""
    allowed = _in_list(allowed_profiles(user))
    if not allowed:
        return "1=0"
    return ("`tabPARIS Gift Card`.`name` in (select e.gift_card from `tabPARIS Gift Card Entry` e "
            f"where e.entry_type = 'Issue' and e.pos_profile in ({allowed}))")


def q_whatsapp(user=None, doctype=None):
    user = user or frappe.session.user
    if not is_restricted(user):
        return ""
    allowed = _in_list(allowed_profiles(user))
    if not allowed:
        return "1=0"
    return ("`tabPARIS WhatsApp Message`.`sales_invoice` in (select si.name from `tabSales Invoice` si "
            f"where si.pos_profile in ({allowed}))")


# ---------------------------------------------------------------- ERPNext User Permissions (defence in depth)
def _desired(user):
    if is_chain_wide(user) or not profiles_of_user(user):
        return set()
    return {(p, dt) for p in allowed_profiles(user) for dt in UP_DOCTYPES}


def _current(user):
    return {(r.for_value, r.applicable_for): r.name for r in frappe.get_all(
        "User Permission", filters={"user": user, "allow": "POS Profile", "apply_to_all_doctypes": 0, "applicable_for": ["in", list(UP_DOCTYPES)]},
        fields=["name", "for_value", "applicable_for"])}


def sync_user_permissions(users, cause=None, allowed=None):
    """Make each user's User Permission rows (allow POS Profile, applicable for UP_DOCTYPES) equal to their branches.
    D-041 WP2: a registered derived flow (access_control.system_flow "branch_sync"): its writes are one summary row, derived_from the cause.
    D-051 RA-11: the flow inherits only an ALLOWED cause (`allowed`: the decision of the act that started it; None = judged here). Without one it writes nothing and leaves a refusal row."""
    from paris_erp import access_control, audit_log

    if not access_control.flow_cause_allowed(allowed):
        audit_log.defer("access_refused", "(derived flow)", "branch_sync", reason=f"AC-FLOW-BRANCH_SYNC: the derived flow has no allowed cause ({cause or 'none'})", branch="(access control)",
                        details={"control": "access", "rule": "AC-FLOW-BRANCH_SYNC", "cause": cause, "users": sorted(set(u for u in users if u))[:50], "before": {"cause_allowed": False},
                                 "after": {"writes": 0}}, extra=dict(sensitivity="sensitive", rule="AC-FLOW-BRANCH_SYNC", outcome="refused", route=audit_log.route()))
        return
    with access_control.system_flow("branch_sync", cause=cause or "sync_user_permissions"):
        _sync_user_permissions(users)


def _sync_user_permissions(users):
    clear_cache()
    for user in sorted(set(u for u in users if u and u not in ("Administrator", "Guest"))):
        if not frappe.db.exists("User", user):
            continue
        want, have = _desired(user), _current(user)
        for key, name in have.items():
            if key not in want:
                frappe.delete_doc("User Permission", name, ignore_permissions=True, force=True)
        for p, dt in sorted(want - set(have)):
            frappe.get_doc({"doctype": "User Permission", "user": user, "allow": "POS Profile", "for_value": p, "apply_to_all_doctypes": 0,
                            "applicable_for": dt, "is_default": 0}).insert(ignore_permissions=True)
    clear_cache()


def _profile_users(doc):
    return [r.user for r in (doc.get("applicable_for_users") or []) if r.user]


def on_pos_profile_change(doc, method=None):
    """POS Profile on_update: everyone listed before or after, and everyone on a profile of the same branch (their
    branch gained or lost a profile), gets their User Permissions recomputed."""
    if frappe.flags.in_install or frappe.flags.in_migrate:
        return
    users = set(_profile_users(doc))
    before = doc.get_doc_before_save()
    if before:
        users.update(_profile_users(before))
    branches = {doc.get("warehouse")} | ({before.get("warehouse")} if before else set())
    for p in profiles_of_branches([b for b in branches if b]):
        users.update(frappe.get_all("POS Profile User", filters={"parent": p, "parenttype": "POS Profile"}, pluck="user"))
    from paris_erp import access_control

    sync_user_permissions(users, cause=f"POS Profile {doc.name} saved by {frappe.session.user}", allowed=access_control.cause_allowed(doc))


@frappe.whitelist(methods=["POST"])
def resync_user_permissions():
    """System Manager: recompute the PARIS User Permissions of every user listed on a POS Profile."""
    frappe.only_for("System Manager")
    from paris_erp import access_control

    access_control.require_owner("resync_user_permissions", None, "AC-BRANCH-SYNC")          # RA-11: a derived flow is the owner's act (with his code); the bench is exempt
    users = set(frappe.get_all("POS Profile User", filters={"parenttype": "POS Profile"}, pluck="user"))
    users.update(frappe.get_all("User Permission", filters={"allow": "POS Profile", "applicable_for": ["in", list(UP_DOCTYPES)]}, pluck="user"))
    sync_user_permissions(users, cause=f"resync_user_permissions by {frappe.session.user}")
    return {"users": len(users)}


def remove_user_permissions():
    """before_uninstall: the rows this module made go with the app."""
    # One bulk delete (not delete_doc per row): delete_doc enqueues a delete_dynamic_links job per row, and with many
    # branch users uninstall-app was refused with QueueOverloaded (run 46171532906). A User Permission has no dynamic
    # link to clean; the users' permission caches are cleared once.
    names = frappe.get_all("User Permission", filters={"allow": "POS Profile", "apply_to_all_doctypes": 0,
                                                       "applicable_for": ["in", list(UP_DOCTYPES)]}, pluck="name")
    if names:
        frappe.db.delete("User Permission", {"name": ["in", names]})
    frappe.clear_cache()

