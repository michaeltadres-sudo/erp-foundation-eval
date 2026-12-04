"""Review 9 R9-2 / R9-3: the owner account is protected, and a grant is bound to the person.

R9-2. The designation (PARIS Settings.owner_account, D-033) is only as strong as the account behind it: a System Manager or
Administrator who may reset that account's password acts as the owner (grants figures, switches the setup mode on). So, while
an owner account is designated, ONLY that account (signed in as himself, not through an impersonation session) changes its
password, email, username, enabled flag, user type, roles / role profile, API key and secret, login window / IP restriction,
deletes or renames it, resets its 2FA secret, or impersonates it. Administrator and every other System Manager are refused on
every route (the checks sit on the User document: /api/resource, v1, v2, frappe.client.*, savedocs, Data Import, bulk) and on
the two methods that act on an account without saving it (frappe.twofactor.reset_otp_secret, user.impersonate: before_request).
Every refusal is a PARIS Audit Log row (control_change_refused) naming the real actor.
Recovery of a lost owner account: server access only (bench console; no request and no background job): that path is allowed and
every change made on it is logged (event owner_account_change). See docs/PARIS_POS_API.md.

R9-3. A grant follows the person, not the user ID: a user who holds a grant, or who is the owner account, cannot be renamed
(refused and logged; the grant row would otherwise keep the old id as its name, and whoever later carries that id would inherit
it). blind.has_figures_grant also requires the grant's user field to equal the id, so a stale row is never a grant."""
import frappe
from frappe import _
from frappe.utils import cstr

from paris_erp import audit_log
from paris_erp.owner import owner_account, same_user

USER = "User"
# R10-1: the owner's User record is an ALLOW-LIST, not a block-list: any field or child row that differs from the stored record is a change,
# and a change by anybody but the owner is refused unless the field is listed here (cosmetic, nothing authenticates or acts as the account).
HARMLESS_USER_FIELDS = frozenset({"modified", "modified_by", "creation", "owner", "docstatus", "idx", "last_login", "last_active", "last_ip", "last_known_versions",
                                  "language", "time_zone", "desk_theme", "mute_sounds", "thread_notify", "send_me_a_copy", "allowed_in_mentions", "banner_image",
                                  "user_image", "bio", "location", "interest", "gender", "birth_date", "full_name", "first_name", "middle_name", "last_name"})
META_CHILD_FIELDS = frozenset({"name", "creation", "modified", "modified_by", "owner", "docstatus", "idx", "parent", "parentfield", "parenttype"})
NO_VALUE_TYPES = frozenset({"Section Break", "Column Break", "Tab Break", "HTML", "Button", "Heading", "Image", "Fold"})
# the same rule for the other documents that authenticate or act as an account: {doctype: field holding the account}
ACCOUNT_DOCTYPES = {"OAuth Bearer Token": "user", "OAuth Authorization Code": "user", "User Permission": "user", "Contact": "user"}
# methods that act on an account without saving its document: {method: argument that names the account}
ACCOUNT_METHODS = {"frappe.twofactor.reset_otp_secret": "user", "frappe.core.doctype.user.user.impersonate": "user"}


def _skip():
    return bool(frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch or frappe.flags.in_uninstall)


def _console():
    """bench console / bench execute: no web request and no background job (the documented recovery path)."""
    return not getattr(frappe.local, "request", None) and not getattr(frappe.local, "job", None)


def protected(name):
    """R12-1: the designated owner account, however the id is typed (case, surrounding spaces): compared as the database matches it."""
    designated = owner_account()
    return bool(designated) and same_user(name, designated)


def _is_the_owner_himself():
    designated = owner_account()
    return bool(designated) and same_user(frappe.session.user, designated) and not audit_log.impersonator()


def refuse(what, name, before=None, after=None, direct=False):
    before = before or {"owner_account_protected": True}
    after = after or {"attempted": what}
    details = {"control": "owner account", "attempt": what, "account": name, "before": before, "after": after}
    if direct:      # before_request: nothing is written yet, so the row of the refused attempt is committed here
        try:
            audit_log.log("control_change_refused", USER, name, reason=what, details=details)
            frappe.db.commit()  # nosemgrep: the record of a refused attempt must survive
        except Exception:  # noqa: BLE001
            frappe.db.rollback()
    else:
        audit_log.defer("control_change_refused", USER, name, reason=what, details=details)
    frappe.local.message_log = []
    frappe.throw(_("[OWNER_ACCOUNT] The designated owner account is changed only by the owner himself ({0}).").format(what),
                 frappe.PermissionError, title=_("PARIS owner"))


def _log_console(what, name):
    audit_log.log("owner_account_change", USER, name, reason=what, branch="(owner account)", details={"via": "bench console", "attempt": what, "before": {"owner_account_protected": True}, "after": {"changed_on": "bench console"}})


def check(what, name, direct=False):
    """The one rule: allowed for the owner himself and for the bench console (logged); refused for everybody else."""
    if _skip() or not protected(name) or _is_the_owner_himself():
        return
    if _console():
        _log_console(what, name)
        return
    refuse(what, name, direct=direct)


def _norm(fieldtype, v):
    from frappe.utils import cint, flt, get_datetime

    if v in (None, ""):
        return ""
    try:
        if fieldtype in ("Check", "Int"):
            return str(cint(v))
        if fieldtype in ("Float", "Currency", "Percent"):
            return str(round(flt(v), 6))
        if fieldtype in ("Datetime", "Date", "Time"):
            return str(get_datetime(v).replace(microsecond=0))
    except Exception:  # noqa: BLE001
        pass
    return cstr(v)


def stored_row(doctype, name):
    """RA-2: the stored row read by one SELECT * of the table (query builder): it can only return real columns (frappe.db.get_value(..., "*") expands the meta, and a virtual
    Custom Field in the meta is a column that does not exist)."""
    if not isinstance(doctype, str) or not isinstance(name, str):
        return {}
    table = frappe.qb.DocType(doctype)
    rows = frappe.qb.from_(table).select("*").where(table.name == name).run(as_dict=True)
    return rows[0] if rows else {}


def _real_columns(doctype):
    """The fields of the doctype that are columns of its table (RA-2: never a virtual field, never a layout field)."""
    return [c for c in frappe.get_meta(doctype).get_valid_columns() if c not in META_CHILD_FIELDS]


def changed_parts(doc):
    """Everything in `doc` that differs from the stored record: field names, and table fields whose rows differ. The allow-list is applied by the caller."""
    meta = frappe.get_meta(doc.doctype)
    stored = stored_row(doc.doctype, doc.name)
    changed = []
    for col, old in stored.items():
        df = meta.get_field(col)
        ft = df.fieldtype if df else "Data"
        if col in META_CHILD_FIELDS or ft in NO_VALUE_TYPES:
            continue
        if _norm(ft, doc.get(col)) != _norm(ft, old):
            changed.append(col)
    if doc.get("new_password"):
        changed.append("new_password")
    for df in meta.get_table_fields():
        real = set(_real_columns(df.options))
        cols = [f.fieldname for f in frappe.get_meta(df.options).fields if f.fieldtype not in NO_VALUE_TYPES and f.fieldtype not in frappe.model.table_fields
                and f.fieldname in real and not f.get("is_virtual")]
        new = [tuple(_norm("Data", r.get(c)) for c in cols) for r in doc.get(df.fieldname) or []]
        rows = frappe.get_all(df.options, filters={"parent": doc.name, "parenttype": doc.doctype, "parentfield": df.fieldname}, fields=cols, order_by="idx", limit_page_length=0)
        old = [tuple(_norm("Data", r.get(c)) for c in cols) for r in rows]
        if new != old:
            changed.append(df.fieldname)
    return changed


def validate_user(doc, method=None):
    """Runs at before_validate AND validate. The comparison is with the stored record (not doc_before_save), and before_validate sees a
    typed new_password: the User controller's own validate clears it into a private attribute before the validate hooks run."""
    if _skip() or doc.is_new() or not protected(doc.name) or _is_the_owner_himself():
        return
    changed = [f for f in changed_parts(doc) if f not in HARMLESS_USER_FIELDS]
    if changed:
        if _console():
            _log_console("changed " + ", ".join(changed), doc.name)
            return
        stored = frappe.db.get_value(USER, doc.name, "*", as_dict=True) or {}
        refuse("change of " + ", ".join(changed), doc.name, before=audit_log.mask({f: cstr(stored.get(f)) for f in changed}),
               after=audit_log.mask({f: (cstr(doc.get(f)) if not isinstance(doc.get(f), list) else f"{len(doc.get(f))} row(s)") for f in changed}))


def _account_of(doc, field):
    stored = frappe.db.get_value(doc.doctype, doc.name, field) if not doc.is_new() else None
    return [a for a in (doc.get(field), stored) if a and protected(a)]


def validate_account_doc(doc, method=None):
    """R10-3: an OAuth Bearer Token / Authorization Code, a User Permission or a Contact that names the owner account is made, changed or deleted by the
    owner himself only. A Guest session (the OAuth token endpoint, which Frappe runs for the client application) is not a person and is not refused."""
    field = ACCOUNT_DOCTYPES.get(doc.doctype)
    if _skip() or not field or frappe.session.user == "Guest":
        return
    for account in _account_of(doc, field):
        check(f"{doc.doctype} {doc.name or '(new)'} for the owner account", account)


def validate_role_profile(doc, method=None):
    """R10-1 / R11-5 (Role Profile cascade): editing ANY Role Profile the owner carries (the first one in role_profile_name and every row of his
    User Role Profile table) changes the owner's roles at his next save: owner only."""
    if _skip() or doc.is_new():
        return
    owner = owner_account()
    if not owner:
        return
    carried = set(frappe.get_all("User Role Profile", filters={"parent": owner, "parenttype": USER}, pluck="role_profile"))
    carried.add(frappe.db.get_value(USER, owner, "role_profile_name"))
    if doc.name in carried:
        if sorted(r.role for r in doc.get("roles") or []) != sorted(frappe.get_all("Has Role", filters={"parent": doc.name, "parenttype": "Role Profile"}, pluck="role")):
            check(f"change of the roles of Role Profile {doc.name}, which the owner account carries", owner)


def on_trash(doc, method=None):
    check("delete", doc.name)


def before_rename(doc, method=None, old=None, new=None, *a, **kw):
    if _skip():
        return
    old = old or doc.name
    # review 11 R11-2: the OLD and the NEW name. A merge into the owner (new = the owner) rewrites every link to the old user onto the owner by SQL
    # (OAuth tokens, User Permissions, ...) without any validate: refused like a rename of the owner.
    for account in (old, new):
        if account and protected(account):
            check(f"rename of {old} to {cstr(new)}" + (" (merge)" if kw.get("merge") or (a and a[0]) else ""), account)


def after_rename(doc, method=None, old=None, new=None, *a, **kw):
    """R9-3: a figures grant belongs to the person who received it from the owner and is bound to the id it was made for: when the id is
    renamed the grant is dropped (and logged); the owner grants again to the new id. Nobody who later carries the old id inherits it."""
    if _skip() or not old or not frappe.db.exists("PARIS Figures Grant", old):
        return
    frappe.flags.paris_grant_dropped_by_rename = {"old": old, "new": new, "by": frappe.session.user}
    try:
        from paris_erp import access_control as AC
        from paris_erp.owner import is_owner

        if _console() or is_owner(frappe.session.user):
            # D-064: a rename the owner made (or the bench) drops the grant as a registered derived flow: removal only (DERIVED_FLOW_OPS), recorded in one
            # access_change row (rule AC-FLOW-RENAME_GRANT_DROP, derived_from = the rename). It removes access, never grants it. Anybody else: the drop is decided as usual.
            with AC.system_flow("rename_grant_drop", cause=f"rename of User {old} to {new} by {frappe.session.user}"):
                frappe.delete_doc("PARIS Figures Grant", old, ignore_permissions=True, force=True)
        else:
            frappe.delete_doc("PARIS Figures Grant", old, ignore_permissions=True, force=True)
    finally:
        frappe.flags.paris_grant_dropped_by_rename = None


def route(cmd, fd):
    """before_request: the account methods that do not save the User document (every user, Administrator included)."""
    arg = ACCOUNT_METHODS.get(cmd)
    if not arg:
        return
    target = (fd or {}).get(arg)
    if cmd == "frappe.twofactor.reset_otp_secret" and not target:
        target = frappe.session.user
    if isinstance(target, str) and protected(target):
        check(cmd, target, direct=True)
