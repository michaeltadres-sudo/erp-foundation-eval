"""D-041 WP2: the single choke point for security changes (design C.1-C.5, C.7), in AUDIT-ONLY mode.

guard(doc, method) is attached to every document event of hooks.doc_events["*"]. For a doctype outside the registry (access_registry) it returns at once: one
dict lookup. For a registry doctype it works out the security delta of the document (what differs from the STORED row), decides who may make it (decide), and
logs. In this work package the mode is fixed at "audit": nothing is refused by this layer. A change that enforcement would refuse (anybody but the owner signed in
as himself, bench, install / migrate, a registered derived flow, self-service) is written as an `access_would_refuse` row with the WP1 fields; a change the owner
makes is an `access_change` / `credential_change` / `security_setting_change` / `customisation_change` row with before / after. The guard never raises: a fault in
the audit is logged and the save goes on.

The owner's own account is decided by owner_guard (the strictest layer, unchanged), which refuses and logs a non-owner's attempt: this module writes no second row
for it (test AU-07). The owner's own allowed change to his own record is logged here.

Every comparison of ids goes through owner.same_user (R12-1); every doctype name through key() (R12-1 for names)."""
import unicodedata

import frappe
from frappe import _
from frappe.utils import cstr

from paris_erp import access_registry as REG
from paris_erp import audit_log, owner_guard
from paris_erp.owner import is_owner, owner_account, same_user, stored_name

MODE = "audit"           # WP3 makes this a PARIS Settings field and adds "enforce"
META_ONLY = frozenset({"modified", "modified_by", "creation", "owner", "docstatus", "idx"})
_KEYS = {}


def key(name):
    """The canonical key of a doctype name: compatibility-folded (full-width letters), accents dropped, case folded, trimmed. MariaDB's collation matches names this way."""
    if not isinstance(name, str):
        return ""
    k = _KEYS.get(name)
    if k is None:
        folded = unicodedata.normalize("NFKD", name)
        k = "".join(c for c in folded if not unicodedata.combining(c)).strip().casefold()
        if len(_KEYS) < 5000:
            _KEYS[name] = k
    return k


RULES = {key(r[0]): REG.Rule(*r) for r in REG.REGISTRY_ROWS}


def rule_of(doctype):
    return RULES.get(key(doctype))


def canonical_doctype(name):
    """The registry's spelling of a doctype name, whatever spelling was typed; None for a doctype outside the registry."""
    r = rule_of(name)
    return r.doctype if r else None


def mode():
    return MODE


# ---------------------------------------------------------------------------------------------------------------- who is who
def sensitive(user):
    """design C.3: the owner, Administrator, anyone holding a sensitive role, a figures grant or a branch authority, or an API key."""
    if not user or user == "Guest":
        return False
    owner = owner_account()
    if user == "Administrator" or (owner and same_user(user, owner)):
        return True
    if set(frappe.get_roles(user)) & set(REG.SENSITIVE_ROLES):
        return True
    name = stored_name(user)
    if frappe.db.exists("PARIS Figures Grant", name) or frappe.db.exists("PARIS Branch Authority", {"user": name}):
        return True
    return bool(frappe.db.get_value("User", name, "api_key"))


def _auth_method():
    return audit_log.auth_method()


def _owner_himself():
    """The owner signed in as himself through an interactive session: not impersonated, no Authorization header (token, Basic, OAuth)."""
    return bool(is_owner()) and _auth_method() in ("cookie", "bench") and not audit_log.impersonator()


def flow():
    return getattr(frappe.local, "paris_system_flow", None)


class system_flow:
    """`with system_flow("branch_sync", cause=...)`: PARIS code that derives security rows from an owner-authorised change. Entered by code only (frappe.local is
    per request). On a clean exit one `access_change` row lists every write the flow made, with derived_from = the cause."""

    def __init__(self, name, cause=None):
        if name not in REG.DERIVED_FLOWS:
            raise ValueError(f"unknown derived flow {name}")
        self.name, self.cause = name, cause

    def __enter__(self):
        self.previous = flow()
        frappe.local.paris_system_flow = {"name": self.name, "cause": self.cause, "writes": []}
        return self

    def __exit__(self, exc_type, exc, tb):
        done, frappe.local.paris_system_flow = flow(), self.previous
        if exc_type is None and done and done["writes"]:
            try:
                audit_log.log("access_change", "(derived flow)", self.name, reason=f"derived system flow {self.name}: {done['cause'] or 'no cause given'}", branch="(access control)",
                              details={"flow": self.name, "writes": done["writes"][:200], "write_count": len(done["writes"]),
                                       "before": {"flow": self.name, "cause": done["cause"]}, "after": {"writes": len(done["writes"])}},
                              sensitivity="normal", outcome="allowed", rule="AC-FLOW-" + self.name.upper(), derived_from=done["cause"])
            except Exception:  # noqa: BLE001
                frappe.log_error(title="PARIS access flow row not recorded")
        return False


# ---------------------------------------------------------------------------------------------------------------- the delta
def _shape(doc, fields):
    meta = frappe.get_meta(doc.doctype)
    stored = _stored(doc)
    before, after = {}, {}
    for f in fields:
        df = meta.get_field(f)
        if df and df.fieldtype in frappe.model.table_fields:
            new = sorted(cstr(r.get(_table_key(df, r))) for r in doc.get(f) or [])
            old = sorted(cstr(v) for v in frappe.get_all(df.options, filters={"parent": doc.name, "parenttype": doc.doctype, "parentfield": f}, pluck=_table_col(df)))
            before[f], after[f] = old, new
        else:
            before[f], after[f] = cstr(stored.get(f)), cstr(doc.get(f))
    return audit_log.mask(before), audit_log.mask(after)


def _table_col(df):
    meta = frappe.get_meta(df.options)
    for c in ("role", "block_modules", "module", "user", "role_profile", "allow", "doctype_or_field", "fieldname"):
        if meta.has_field(c):
            return c
    return "name"


def _table_key(df, row):
    return _table_col(df)


def _stored(doc):
    if doc.is_new():
        return {}
    if frappe.get_meta(doc.doctype).issingle:
        return frappe.db.get_singles_dict(doc.doctype) or {}
    return frappe.db.get_value(doc.doctype, doc.name, "*", as_dict=True) or {}


def _changed(doc, harmless=(), fields=None):
    meta = frappe.get_meta(doc.doctype)
    if meta.issingle:                          # a Single is not in a table row: compare the fields the rule watches
        stored = _stored(doc)
        out = []
        for f in fields or ():
            df = meta.get_field(f)
            if cstr(doc.get(f)) != cstr(stored.get(f)) and not (df and df.fieldtype in frappe.model.table_fields):
                out.append(f)
        return out
    return [f for f in owner_guard.changed_parts(doc) if f not in META_ONLY and f not in harmless]


def delta(doc, event, rule):
    """(op, changed fields) of the security change this event carries, or None when it carries none."""
    new = doc.is_new()
    if rule.kind == "docshare" and not _share_is_logged(doc):
        return None                             # D-045 item 4: see _share_is_logged
    if event == "on_trash":
        return "delete", []
    if event == "before_rename":
        return "rename", []
    kind = rule.kind
    if kind == "user":
        if new:
            if frappe.session.user == "Guest" and doc.get("user_type") == "Website User":
                return None                     # sign_up: a Website User with no desk role (WP3 checks the roles)
            return "insert", []
        ch = _changed(doc, owner_guard.HARMLESS_USER_FIELDS)
        return ("update", ch) if ch else None
    if new:
        if rule.doctype == "Deleted Document":
            return None                         # Frappe writes one on every delete: the insert is not a change
        if kind == "token" and (frappe.session.user == "Guest" or same_user(doc.get("user"), frappe.session.user)):
            return None                         # a token the person gets for himself (OAuth flow); the guest token endpoint is WP3's rule
        if kind == "import" and not _import_is_security(doc):
            return None
        return "insert", []
    if kind == "token":
        return None if frappe.session.user == "Guest" or same_user(doc.get("user"), frappe.session.user) else ("update", _changed(doc))
    ch = _changed(doc, fields=rule.fields)
    if kind in ("role", "children", "fields", "settings", "doctype"):
        ch = [f for f in ch if f in rule.fields]
    if kind == "docshare":
        return ("update", ch) if ch else None
    if kind == "import":
        return ("update", ch) if ch and _import_is_security(doc) else None
    return ("update", ch) if ch else None


def _import_is_security(doc):
    return bool(canonical_doctype(doc.get("reference_doctype")))


def classify_user_ids(ids):
    """The stored spelling of each user id, however it was typed (R12-1); used by the tests of the spelling variants."""
    return [stored_name(i) for i in ids]


def _share_is_sensitive(doc):
    dt = doc.get("share_doctype") or ""
    return key(dt) in {key(x) for x in REG.SENSITIVE_SHARE_DOCTYPES} or key(dt).startswith("paris") or any(doc.get(p) for p in ("write", "share", "submit", "everyone"))


def _share_is_automatic(doc):
    """What Frappe writes by itself on every user creation (User.share_with_self): the new user's read / write / share on his OWN User record, for him only
    (not everyone, not submit). It gives him nothing over any other record and he already edits his own profile through the self-service rules."""
    return (key(doc.get("share_doctype")) == "user" and bool(doc.get("share_name")) and same_user(doc.get("share_name"), doc.get("user"))
            and not any(doc.get(p) for p in ("submit", "everyone")))


def _share_is_logged(doc):
    """D-045 item 4. A share (insert, change or removal) is logged when it grants or removes access that matters: the record is of a sensitive doctype
    (users, roles, profiles, permissions, invoices, payments, journal entries, anything PARIS), or the share gives write / share / submit, or is for everyone.
    Not logged: Frappe's own self-share on user creation (_share_is_automatic: write and share on his own User record, for him only), and a read-only share of an ordinary record, which is plain collaboration."""
    return not _share_is_automatic(doc) and _share_is_sensitive(doc)


def _target_user(doc):
    dt = doc.doctype
    if key(dt) == "user":
        return doc.name
    if key(dt) in ("has role", "user role profile") and key(doc.get("parenttype")) == "user":
        return doc.get("parent")
    for f in ("user", "for_user"):
        if doc.get(f):
            return doc.get(f)
    return None


# ---------------------------------------------------------------------------------------------------------------- the decision
def decide(doc, rule, op, fields):
    """(allowed, why). Allowed contexts (design C.1): install / migrate / patch; bench console (logged); a registered derived flow; self-service on one's own User
    record; the owner signed in as himself. Everything else is what enforcement will refuse."""
    if owner_guard._skip():
        return True, "install"
    current = flow()
    if current and doc.doctype in REG.DERIVED_FLOWS.get(current["name"], ()):
        return True, "flow:" + current["name"]
    if owner_guard._console():
        return True, "bench"
    if rule.kind == "user" and op == "update" and same_user(doc.name, frappe.session.user) and set(fields) <= {"new_password"}:
        return True, "self-service"
    if _owner_himself():
        return True, "owner"
    return False, "not the owner"


def _context():
    """Why the decision came out as it did (D-045 item 3): the facts decide() used, written into every would_refuse row so that a false positive can be explained from the row."""
    try:
        return {"session_user": frappe.session.user, "auth_method": _auth_method(), "is_owner": bool(is_owner()), "owner_account": owner_account(),
                "impersonator": audit_log.impersonator(), "has_authorization_header": bool(frappe.get_request_header("Authorization")) if getattr(frappe.local, "request", None) else False}
    except Exception:  # noqa: BLE001
        return {"context": "unavailable"}


def _details(doc, rule, op, fields, event):
    if op == "insert":
        before, after = {"exists": False}, {"created": doc.name or "(new)"}
    elif op == "delete":
        before, after = {"exists": True}, {"deleted": doc.name}
    elif op == "rename":
        before, after = {"name": doc.name}, {"renamed": True}
    else:
        before, after = _shape(doc, fields)
        if not before:
            before, after = {"changed": True}, {"changed": ", ".join(fields) or "(none)"}
    return {"control": "access", "rule": rule.rule_id, "doc_event": event, "op": op, "fields": fields, "request": audit_log.route(), "before": before, "after": after}


def _event_for(rule, op, fields, who):
    if rule.kind == "user" and op == "update" and fields and set(fields) <= {"new_password"}:
        return "credential_self" if who == "self-service" else "credential_change"
    if rule.kind == "user" and "new_password" in fields:
        return "credential_change"
    return rule.event


def guard(doc, method=None, *args, **kwargs):
    """The doc_events["*"] entry point. Never raises in audit mode."""
    rule = RULES.get(key(getattr(doc, "doctype", None)))
    if rule is None or method not in rule.events or method == "after_rename":
        return
    try:
        _guard(doc, method, rule)
    except Exception:  # noqa: BLE001
        frappe.log_error(title="PARIS access guard (audit mode) failed")


def _guard(doc, method, rule):
    save = method in REG.SAVE
    flag = "paris_ac_save" if save else "paris_ac_" + method
    if doc.flags.get(flag):
        return                                            # before_validate and validate of one save are one decision
    if owner_guard._skip():
        return
    if key(doc.doctype) == "user" and not doc.is_new() and owner_guard.protected(doc.name) and not _owner_himself():
        return                                            # the owner's record, attempted by somebody else: owner_guard decides and logs (one row, AU-07)
    d = delta(doc, method, rule)
    if not d:
        return
    doc.flags[flag] = True
    op, fields = d
    allowed, why = decide(doc, rule, op, fields)
    target_user = _target_user(doc)
    details = _details(doc, rule, op, fields, method)
    cur = flow()
    if allowed and why.startswith("flow:"):
        cur["writes"].append({"doctype": doc.doctype, "name": doc.name, "op": op, "user": target_user})
        return
    sens = "owner" if target_user and owner_guard.protected(target_user) else ("sensitive" if target_user and sensitive(target_user) else "normal")
    common = dict(target_doctype=rule.doctype, target_name=doc.name or "(new)", target_user=target_user, sensitivity=sens, rule=rule.rule_id, route="doc_event:" + method)
    ref = (rule.doctype, doc.name or "(new)")
    if allowed:
        if why == "install":
            return
        event = _event_for(rule, op, fields, why)
        audit_log.log(event, *ref, reason=f"{rule.rule_id}: {op} by {why}", branch="(access control)", details=dict(details, via=why), outcome="allowed", **common)
        return
    if mode() == "audit":
        details = dict(details, would_refuse="the owner only (enforcement not active)", mode="audit", context=_context())
        audit_log.defer("access_would_refuse", *ref, reason=f"{rule.rule_id}: {op} would be refused (owner only)", branch="(access control)", details=details,
                        extra=dict(common, outcome="would_refuse"))
        return
    frappe.throw(_("[ACCESS_OWNER_ONLY] {0} is for the owner account only.").format(rule.rule_id), frappe.PermissionError)  # WP3


def validate_reset_password(doc, method=None, *args, **kwargs):
    """Third layer for a key-based or guest-started reset (design C.3). Audit mode: a reset of a sensitive account is logged as would_refuse, never refused."""
    try:
        if owner_guard._skip():
            return
        sens = sensitive(doc.name)
        who = frappe.session.user
        details = {"control": "access", "rule": "AC-RESET-PASSWORD", "op": "reset", "request": audit_log.route(), "before": {"sensitive": sens}, "after": {"reset_requested_by": who}}
        common = dict(target_doctype="User", target_name=doc.name, target_user=doc.name, sensitivity="sensitive" if sens else "normal", rule="AC-RESET-PASSWORD", route="doc_event:validate_reset_password")
        if sens and who in ("Guest", doc.name) or (sens and not _owner_himself()):
            audit_log.defer("reset_requested", "User", doc.name, reason="AC-RESET-PASSWORD: reset of a sensitive account would be refused (recovery goes through the owner)",
                            branch="(access control)", details=dict(details, would_refuse="sensitive account", mode="audit"), extra=dict(common, outcome="would_refuse"))
        else:
            audit_log.defer("reset_requested", "User", doc.name, reason="AC-RESET-PASSWORD: reset requested", branch="(access control)", details=details, extra=dict(common, outcome="allowed"))
    except Exception:  # noqa: BLE001
        frappe.log_error(title="PARIS access reset check (audit mode) failed")


def require_owner(action, target=None):
    """Method layer (WP3 wires it into the whitelisted-method wrappers). Audit mode: a non-owner is logged as would_refuse and the call goes on."""
    if owner_guard._skip() or owner_guard._console() or _owner_himself():
        return True
    audit_log.defer("access_would_refuse", "(method)", cstr(action)[:140], reason=f"AC-METHOD: {action} would be refused (owner only)", branch="(access control)",
                    details={"control": "access", "rule": "AC-METHOD", "action": action, "target": target, "request": audit_log.route(), "before": {"owner_only": True},
                             "after": {"attempted": action}, "mode": "audit"},
                    extra=dict(target_doctype="(method)", target_name=cstr(action)[:140], target_user=target if isinstance(target, str) and "@" in target else None,
                               sensitivity="sensitive", rule="AC-METHOD", route="method:" + cstr(action)[:200], outcome="would_refuse"))
    return False
