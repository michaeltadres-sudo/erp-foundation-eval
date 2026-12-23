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
import ipaddress
import json
import re
import unicodedata

import frappe
from frappe import _
from frappe.utils import cint, cstr

from paris_erp import access_registry as REG
from paris_erp import audit_log, owner_guard
from paris_erp import guarded_methods as G
from paris_erp.owner import is_owner, owner_account, same_user, stored_name

# D-046 WP3: the rules that REFUSE when PARIS Settings.access_guard_mode = enforce (the owner's list: users, roles, Role / Module Profiles, User Permissions, Custom DocPerms,
# sensitive shares). Every other registry rule stays in audit (would_refuse rows) until its own work package.
ENFORCED = frozenset({"AC-USER", "AC-USER-ROLES", "AC-USER-ROLE-PROFILE", "AC-ROLE", "AC-ROLE-PROFILE", "AC-MODULE-PROFILE", "AC-USER-PERMISSION", "AC-CUSTOM-DOCPERM", "AC-DOCSHARE",
                      "AC-CUSTOM-CLIENT-SCRIPT", "AC-CUSTOM-SERVER-SCRIPT", "AC-POS-PROFILE-ACCESS",
                      "AC-BRANCH-AUTHORITY", "AC-FIGURES-GRANT", "AC-STOCK-KEEPER", "AC-STOCK-CHAIN-GRANT",
                      "AC-CUSTOM-SCHEDULED-JOB-TYPE", "AC-SCHEDULED-JOB-LOG", "AC-RQ-JOB",
                      "AC-EMERGENCY-APPROVER"})       # D-066: who may approve an emergency request is the owner's choice (step-up and passkey)       # review D RD-1 (D-064): the scheduler and its queue run code as Administrator       # D-051 RA-6: Client / Server Script (code in a signed-in user's session); D-057 RA-14: PARIS Branch Authority
# D-051 RA-1: a Property Setter / Custom Field on one of these doctypes is enforced (the owner with a fresh step-up); on every other doctype it stays audit-only (WP6). Exactly these
# and nothing more (the coordinator's principle d). Customize Form and the DocField edits of a standard doctype end in a Property Setter / Custom Field document.
PROTECTED_DOCTYPES = ("PARIS Settings", "User", "Has Role", "Role", "Role Profile", "Module Profile", "User Permission", "Custom DocPerm", "DocShare", "PARIS Audit Log",
                      "PARIS Audit Seal", "PARIS Figures Grant", "PARIS Branch Authority", "PARIS Stock Keeper", "PARIS Stock Chain Grant", "OAuth Bearer Token", "OAuth Authorization Code",
                      "PARIS Owner Device", "PARIS Owner Recovery")          # D-057 NF-5 / D-058: their Property Setters / Custom Fields are the owner's too
PROTECTED_CUSTOMISATION = {"AC-CUSTOM-PROPERTY-SETTER": "doc_type", "AC-CUSTOM-CUSTOM-FIELD": "dt"}
HARD_DOCTYPES = ("PARIS Settings",)          # AC-SETTINGS-PROTECTED: never deleted or renamed through a request or a job, by anybody
MODES = ("audit", "enforce")
MODE_FIELD = "access_guard_mode"
# Whitelisted methods only the owner may call (design C.2 "Method layer", identity part): the names live in guarded_methods (pure data, read by hooks.py)
OWNER_ONLY_METHODS = G.ACCESS_OWNER_ONLY_METHODS
RESET_OTP = G.ACCESS_RESET_OTP
GENERATE_KEYS = "frappe.core.doctype.user.user.generate_keys"
UPDATE_PASSWORD = "frappe.core.doctype.user.user.update_password"
SEND_LOGIN_LINK = "frappe.www.login.send_login_link"
LOGIN_VIA_KEY = "frappe.www.login.login_via_key"
PASSWORD_LOGIN_ROUTES = ("login", "frappe.handler.login", "frappe.auth.login", "frappe.api.v2.login")
ACCESS_METHODS = OWNER_ONLY_METHODS + (RESET_OTP, UPDATE_PASSWORD, SEND_LOGIN_LINK, LOGIN_VIA_KEY)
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


class AccessRefused(frappe.PermissionError):
    """Raised by the guard in enforce mode (a PermissionError, so Frappe answers 403)."""


def mode():
    """"enforce" unless PARIS Settings holds exactly the row `audit` (settings_read.mode: raw, strict; unknown, unreadable or missing is enforce; D-051 RA-1)."""
    from paris_erp import settings_read

    return settings_read.mode()


def set_mode(mode, reason=None, duration_seconds=None, wait_seconds=None):
    """The rollback and the last resort (docs/PARIS_WP3_ROLLBACK.md): `bench --site <site> execute paris_erp.access_control.set_mode --kwargs "{'mode': 'audit', 'reason': '...'}"`.
    Callable from the bench console only (it is not whitelisted). D-066: 'enforce' acts at once (and ends an active lowering); 'audit' is an emergency REQUEST that acts only
    after the owner or the emergency approver approves it with his passkey, for at most four hours (paris_erp.emergency). Every call is an access_mode_change row with the OS user."""
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    if getattr(frappe.local, "request", None) or getattr(frappe.local, "job", None):
        raise frappe.PermissionError("set_mode is for the bench console only")
    from paris_erp import emergency
    from paris_erp import settings_read

    old = settings_read.raw(MODE_FIELD) or "enforce"
    out = emergency.switch("mode_audit", mode == "audit", reason=reason or f"access_guard_mode set to {mode} from the bench console", duration_seconds=duration_seconds,
                           wait_seconds=wait_seconds, before={MODE_FIELD: old}, after={MODE_FIELD: mode})
    out.update({"mode": settings_read.mode(), "was": old})
    return out


def restore_settings(reason=None):
    """The bench recovery of damaged PARIS Settings (state LOST: the mode row is missing): `bench --site <site> execute paris_erp.access_control.restore_settings`.
    Callable from the bench console only (not whitelisted). Writes the explicit mode row `enforce` (never lowers) and an empty owner designation (the D-033 bootstrap; the owner
    designates himself again, with a reason), and logs one row naming the OS user. Rows that exist are left as they are. Returns what it wrote."""
    import getpass
    import os

    if getattr(frappe.local, "request", None) or getattr(frappe.local, "job", None):
        raise frappe.PermissionError("restore_settings is for the bench console only")
    from paris_erp import settings_read

    wrote = {}
    if settings_read.raw(MODE_FIELD) is None:
        frappe.db.set_single_value("PARIS Settings", MODE_FIELD, "enforce")
        wrote[MODE_FIELD] = "enforce"
    if settings_read.raw("owner_account") is None:
        frappe.db.set_single_value("PARIS Settings", "owner_account", "")
        wrote["owner_account"] = ""
    try:
        os_user = getpass.getuser()
    except Exception:  # noqa: BLE001
        os_user = os.environ.get("USER") or "unknown"
    audit_log.log("access_mode_change", "PARIS Settings", "PARIS Settings", reason=reason or "PARIS Settings restored from the bench console", branch="(access control)",
                  details={"control": "settings restore", "os_user": os_user, "before": {"settings": "damaged"}, "after": dict(wrote)}, sensitivity="owner", outcome="allowed",
                  rule="AC-SETTINGS-PROTECTED", route="bench")
    from paris_erp import emergency

    emergency.expect_current()                      # D-066: the restored values are the expected ones
    frappe.db.commit()  # nosemgrep: a bench command commits its own work
    return {"wrote": wrote, "os_user": os_user}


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
    if frappe.db.exists("PARIS Figures Grant", name) or frappe.db.exists("PARIS Stock Chain Grant", name) or frappe.db.exists("PARIS Branch Authority", {"user": name}):
        return True
    return bool(frappe.db.get_value("User", name, "api_key"))


def _auth_method():
    return audit_log.auth_method()


def _cv(doc, field):
    """The new value, or the stored one for a delete."""
    v = doc.get(field)
    if v in (None, "") and not doc.is_new():
        v = owner_guard.stored_row(doc.doctype, doc.name).get(field)
    return v


def workspace_has_code(doc):
    return bool(cint(_cv(doc, "public"))) or "custom_block" in cstr(_cv(doc, "content")) or "custom_block" in cstr(owner_guard.stored_row(doc.doctype, doc.name).get("content") if not doc.is_new() else "")


def chart_has_code(doc):
    return cstr(_cv(doc, "chart_type")) == "Custom" or cstr(_cv(doc, "custom_options")).strip() not in ("", "{}", "null")


def dashboard_has_code(doc):
    return cstr(_cv(doc, "chart_options")).strip() not in ("", "{}", "null")


def card_has_code(doc):
    return cstr(_cv(doc, "type")) == "Custom"


def template_has_jinja(doc):
    """WP6E (T01): an Email Template / Address Template / Terms and Conditions whose new or stored text carries Jinja. The stored text counts too, so removing
    the code of a template, or deleting it, is still a change of code."""
    from paris_erp import template_guard_logic as TL

    fields = TL.JINJA_FIELDS.get(doc.doctype, ())
    new = {f: doc.get(f) for f in fields}
    stored = {} if doc.is_new() else (owner_guard.stored_row(doc.doctype, doc.name) or {})
    return TL.template_has_jinja(doc.doctype, new, {f: stored.get(f) for f in fields})


def code_bearing(doc):
    """D-057 NF-3: the document carries code / HTML run in a browser (access_registry.CODE_BEARING)."""
    if doc is None or doc.doctype not in REG.CODE_BEARING:
        return False
    cond = REG.CODE_BEARING[doc.doctype]
    return True if cond is None else bool(globals()[cond](doc))


def code_census():
    """Bench / CI: every doctype of the installed meta with a Code / HTML Editor field or an unfiltered (ignore_xss_filter) field, and the list it is in. A doctype in no list
    is returned under "unclassified" (the Upgrade Gate fails on it). Child tables are reported with their parent doctype."""
    out = {"code_bearing": [], "inert": [], "wp6": [], "od_a2_4": [], "enforced_elsewhere": [], "unclassified": []}
    for dt in frappe.get_all("DocType", filters={"istable": 0}, pluck="name", limit_page_length=0):
        try:
            meta = frappe.get_meta(dt)
        except Exception:  # noqa: BLE001
            continue
        tables = [meta] + [frappe.get_meta(df.options) for df in meta.get_table_fields() if df.options]
        hit = [f"{m.name}.{df.fieldname}" for m in tables for df in m.fields if df.fieldtype in ("Code", "HTML Editor") or df.get("ignore_xss_filter")]
        if not hit:
            continue
        if dt in REG.CODE_BEARING:
            out["code_bearing"].append(dt)
        elif dt in ("Client Script", "Server Script"):
            out["enforced_elsewhere"].append(dt)
        elif dt in REG.CODE_INERT or dt.startswith("PARIS "):
            out["inert"].append(dt)
        elif dt in REG.CODE_WP6:
            out["wp6"].append(dt)
        elif dt in REG.CODE_OD_A2_4 or dt == "DocType":
            out["od_a2_4"].append(dt)
        else:
            out["unclassified"].append({"doctype": dt, "fields": hit[:8]})
    return out


# D-058 (OD-A2-4): code that runs on the owner's screen through the form definition itself: desk expressions (eval: / fn:) in the depends_on family, the HTML of an
# HTML field, HTML in a label or description. Property Setters and Custom Fields carrying it (on ANY doctype) and DocTypes whose fields carry it are the owner's alone.
EXPR_PROPS = ("depends_on", "mandatory_depends_on", "read_only_depends_on", "collapsible_depends_on")
SCREEN_RULES = ("AC-CUSTOM-PROPERTY-SETTER", "AC-CUSTOM-CUSTOM-FIELD", "AC-DOCTYPE-PERMS")


def _is_expr(value):
    v = cstr(value).strip().lower()
    return v.startswith("eval:") or v.startswith("fn:")


def _field_has_screen_code(df):
    """df: a dict-like field definition (DocField / Custom Field row)."""
    if any(_is_expr(df.get(p)) for p in EXPR_PROPS):
        return True
    if cstr(df.get("fieldtype")) == "HTML" and cstr(df.get("options")).strip():
        return True
    return any("<" in cstr(df.get(p)) for p in ("label", "description"))


def screen_code(doc):
    """True when this Property Setter / Custom Field / DocType carries code run on the screen of whoever opens the form."""
    dt = doc.doctype
    if dt == "Custom Field":
        return _field_has_screen_code(doc)
    if dt == "Property Setter":
        prop, val = cstr(doc.get("property")), doc.get("value")
        if prop in EXPR_PROPS and _is_expr(val):
            return True
        if prop in ("label", "description") and "<" in cstr(val):
            return True
        if prop == "options" and cstr(val).strip() and doc.get("doc_type") and doc.get("field_name"):
            try:
                df = frappe.get_meta(doc.doc_type).get_field(doc.field_name)
            except Exception:  # noqa: BLE001  (an unknown target: treated as code, fail closed)
                return True
            return bool(df) and df.fieldtype == "HTML"
        return False
    if dt == "DocType":
        return any(_field_has_screen_code(f) for f in (doc.get("fields") or []))
    return False


def _doctype_screen_code_changed(doc):
    """D-058: a DocType save that adds or changes screen code in its fields (compared with the stored DocField rows)."""
    if doc.is_new():
        return screen_code(doc)
    cols = ["fieldname", "fieldtype", "options", "label", "description"] + list(EXPR_PROPS)
    stored = {r.fieldname: r for r in frappe.get_all("DocField", filters={"parent": doc.name, "parenttype": "DocType"}, fields=cols, ignore_permissions=True, limit_page_length=0)}
    for f in doc.get("fields") or []:
        if _field_has_screen_code(f):
            old = stored.get(f.get("fieldname"))
            if old is None or any(cstr(old.get(c)) != cstr(f.get(c)) for c in cols):
                return True
    return False


# review E RE-3 (D-072): rules that refuse in EVERY guard mode, an approved emergency audit window included (the emergency control itself stays the owner's, like the owner
# designation): the designation of the PARIS Emergency Approver.
EVERY_MODE = frozenset({"AC-EMERGENCY-APPROVER"})


def enforced(rule, doc=None):
    """Whether the rule REFUSES (in enforce mode) for this document: the ENFORCED list, plus a Property Setter / Custom Field whose target doctype is protected (RA-1), plus a
    document that carries code run in a browser (D-057 NF-3)."""
    if rule.rule_id in ENFORCED:
        return True
    if doc is not None and rule.doctype in REG.CODE_BEARING and code_bearing(doc):
        return True
    if doc is not None and rule.rule_id in SCREEN_RULES and screen_code(doc):
        return True             # D-058 (OD-A2-4)
    if rule.rule_id in ("AC-OAUTH-TOKEN", "AC-OAUTH-CODE") and doc is not None:
        return _token_is_sensitive(doc)             # RA-7: the rule follows the TARGET account, not the route
    if rule.rule_id == "AC-SYSTEM-SETTINGS" and doc is not None:
        return _enforced_setting_changed(doc)            # review D RD-1 / review E RE-1: the scheduler switch and the time zone are the owner's (the others stay audit-only)
    field = PROTECTED_CUSTOMISATION.get(rule.rule_id)
    if field and doc is not None:
        protected = {key(d) for d in PROTECTED_DOCTYPES}
        stored = owner_guard.stored_row(doc.doctype, doc.name).get(field) if not doc.is_new() else None
        return key(doc.get(field)) in protected or key(stored) in protected or paris_protection(doc)
    return False


def _enforced_setting_changed(doc):
    from frappe.model import table_fields

    meta = frappe.get_meta("System Settings")
    for f in REG.ENFORCED_SYSTEM_SETTINGS:
        df = meta.get_field(f)
        if df is None:
            continue                            # a field of a newer Frappe (UPG-1664: additional_mcp_roles) on an older one
        if df.fieldtype in table_fields:
            if f in _single_tables_changed(doc):
                return True
            continue
        stored, new = frappe.db.get_single_value("System Settings", f), doc.get(f)
        if df.fieldtype == "Check":
            if cstr(new) not in ("", cstr(stored)) and cint(new) != cint(stored):
                return True
        elif new not in (None, "") and cstr(new) != cstr(stored):
            return True
    return False


def paris_protection(doc):
    """review D RD-2 (D-064): a Property Setter / Custom Field that implements a PARIS protection (module PARIS ERP, now or as stored; or a setter on a field PARIS
    keeps at a permission level: the RA-15 cost fields, the D-033 company figures). Creating, changing or deleting one is the owner's (code + passkey)."""
    stored = owner_guard.stored_row(doc.doctype, doc.name) if not doc.is_new() else {}
    if "PARIS ERP" in (cstr(doc.get("module")), cstr(stored.get("module"))):
        return True
    if doc.doctype == "Property Setter":
        from paris_erp import cost_guard
        from paris_erp.blind import COMPANY_FIGURE_FIELDS

        from paris_erp.sales_team import LOCKED_FIELDS

        pairs = {(dt, f) for dt, fs in cost_guard.COST_FIELDS.items() for f in fs} | {("Company", f) for f in COMPANY_FIGURE_FIELDS}
        pairs |= set(LOCKED_FIELDS)          # T5 (RF5 t1): the line's salesperson, locked after submit (a setter could make it allow-on-submit)
        for row in (doc, stored):
            if (cstr(row.get("doc_type")), cstr(row.get("field_name"))) in pairs:
                return True
    return False


def _token_is_sensitive(doc):
    """RA-7: an OAuth Bearer Token / Authorization Code whose account (new or stored) is Administrator or a sensitive account."""
    stored = owner_guard.stored_row(doc.doctype, doc.name).get("user") if not doc.is_new() else None
    return any(u and sensitive(stored_name(u)) for u in (doc.get("user"), stored))


def _owner_himself():
    """The owner signed in as himself through an interactive session: not impersonated, no Authorization header (token, Basic, OAuth)."""
    return bool(is_owner()) and _auth_method() in ("cookie", "bench") and not audit_log.impersonator()


def _job_by_owner_name():
    from paris_erp.owner import is_designated

    return _auth_method() == "job" and bool(is_designated(frappe.session.user)) and not audit_log.impersonator()


def _owner_job():
    """D-051 RA-5: a background job that carries the proof the owner's own request left at enqueue time (jobproof): enqueued by the owner himself in a cookie session with no code
    missing, not expired, not replayed, his session / device / second factor unchanged. The NAME of the user the job runs as is no longer enough (the Role Profile cascade keeps
    working: the Role Profile save that starts it is itself step-up gated, so its enqueue carries a proof)."""
    if not _job_by_owner_name():
        return False
    from paris_erp import jobproof

    return jobproof.valid()


def _stepup_needed():
    """D-047 WP3b: enforce mode, the owner signed in as himself through a cookie session, and no fresh second-factor code in this session (stepup.needed). The bench console, a job the
    owner started and install / migrate never get here."""
    from paris_erp import stepup

    return stepup.needed()


def flow():
    return getattr(frappe.local, "paris_system_flow", None)


def cause_allowed(doc=None):
    """RA-11: whether the act that started a derived flow was allowed: this document's own access decision (set by the guard), or an exempt context (install, migrate, the bench console),
    or audit mode (which refuses nothing)."""
    if owner_guard._skip() or owner_guard._console() or mode() != "enforce":
        return True
    return bool(doc is not None and doc.flags.get("paris_access_allowed"))


def flow_cause_allowed(explicit=None):
    """The cause of a derived flow without a document: the explicit answer of the caller when there is one, else the owner himself with no code missing, or an owner job with a proof."""
    if owner_guard._skip() or owner_guard._console() or mode() != "enforce":
        return True
    if explicit is not None:
        return bool(explicit)
    if _owner_himself():
        return not _stepup_needed()
    return _owner_job()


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
    return owner_guard.stored_row(doc.doctype, doc.name)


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


KEY_CLEARING_FIELDS = frozenset({"reset_password_key", "redirect_url"})


def _single_tables_changed(doc):
    """D-057 NF-3: the child tables of a code-bearing Single (Navbar Settings items carry desk conditions): a table whose rows (their value fields) differ from the stored ones."""
    from frappe.model import no_value_fields

    out = []
    for df in frappe.get_meta(doc.doctype).get_table_fields():
        cmeta = frappe.get_meta(df.options)
        cols = [c.fieldname for c in cmeta.fields if c.fieldtype not in no_value_fields]
        stored = frappe.get_all(df.options, filters={"parent": doc.doctype, "parenttype": doc.doctype, "parentfield": df.fieldname}, fields=cols, order_by="idx asc",
                                ignore_permissions=True, limit_page_length=0)
        new = [{c: row.get(c) for c in cols} for row in (doc.get(df.fieldname) or [])]
        if [{c: cstr(r.get(c)) for c in cols} for r in stored] != [{c: cstr(r.get(c)) for c in cols} for r in new]:
            out.append(df.fieldname)
    return out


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
        ch = [f for f in ch if not (f in KEY_CLEARING_FIELDS and not doc.get(f))]    # Frappe's reset_user_data only CLEARS the key after a reset: not a change of access
        return ("update", ch) if ch else None
    if new:
        if rule.doctype in ("Deleted Document", "Scheduled Job Log"):
            return None                         # Frappe writes one on every delete / every scheduled run: the insert is not a change
        if kind == "token" and not _token_is_sensitive(doc) and (frappe.session.user == "Guest" or same_user(doc.get("user"), frappe.session.user)):
            return None                         # a token the person gets for himself (OAuth flow); the guest token endpoint is WP3's rule. Not for Administrator or a sensitive account (RA-7)
        if kind == "import" and not _import_is_security(doc):
            return None
        return "insert", []
    if kind == "token":
        if not _token_is_sensitive(doc) and (frappe.session.user == "Guest" or same_user(doc.get("user"), frappe.session.user)):
            return None
        return "update", _changed(doc)
    fields, code_single = rule.fields, False
    if not fields and rule.doctype in REG.CODE_BEARING and frappe.get_meta(doc.doctype).issingle:
        code_single = True
        # D-057 NF-3: a code-bearing Single (Website Settings, Website Script, Navbar Settings, Support Settings) has no row to compare: every value field is watched
        from frappe.model import no_value_fields, table_fields

        fields = tuple(df.fieldname for df in frappe.get_meta(doc.doctype).fields if df.fieldtype not in no_value_fields and df.fieldtype not in table_fields)
    ch = _changed(doc, fields=fields)
    if code_single:
        ch = ch + _single_tables_changed(doc)
    elif rule.rule_id == "AC-SYSTEM-SETTINGS":
        ch = ch + [f for f in _single_tables_changed(doc) if f in rule.fields]      # UPG-1664: additional_mcp_roles is a table of the Single
    if kind in ("role", "children", "fields", "settings", "doctype"):
        ch = [f for f in ch if f in rule.fields]
    if rule.rule_id == "AC-DOCTYPE-PERMS" and "fields" not in ch and _doctype_screen_code_changed(doc):
        ch = ch + ["fields"]        # D-058: new or changed screen code in the fields of a DocType
    if rule.rule_id == "AC-CUSTOM-SCHEDULED-JOB-TYPE":
        ch = [f for f in ch if f != "next_execution" and not (f == "last_execution" and _not_in_future(doc.get("last_execution")))]   # run sooner: no change of control
    if kind == "docshare":
        return ("update", ch) if ch else None
    if kind == "import":
        return ("update", ch) if ch and _import_is_security(doc) else None
    return ("update", ch) if ch else None


def _not_in_future(value):
    from frappe.utils import get_datetime, now_datetime

    try:
        return not value or get_datetime(value) <= now_datetime()
    except Exception:  # noqa: BLE001
        return False


def _import_is_security(doc):
    return bool(canonical_doctype(doc.get("reference_doctype")))


def classify_user_ids(ids):
    """The stored spelling of each user id, however it was typed (R12-1); used by the tests of the spelling variants."""
    return [stored_name(i) for i in ids]


SENSITIVE_MODULES = ("Accounts", "Selling", "Buying", "Stock", "Assets", "Payments", "PARIS ERP")      # RA-10: money, stock, buying and selling records, and PARIS's own


def _module_of(dt):
    try:
        return frappe.db.get_value("DocType", dt, "module")
    except Exception:  # noqa: BLE001
        return None


def _share_is_sensitive(doc):
    """RA-10: decided by the MODULE of the shared doctype (a new ERPNext doctype in a money / stock / buying / selling module is covered without a list update), the named list is the
    floor, and any share that gives more than reading is sensitive. An unknown module is sensitive (fail closed)."""
    dt = doc.get("share_doctype") or ""
    if key(dt) in {key(x) for x in REG.SENSITIVE_SHARE_DOCTYPES} or key(dt).startswith("paris") or any(doc.get(p) for p in ("write", "share", "submit", "everyone")):
        return True
    module = _module_of(dt)
    return module is None or module in SENSITIVE_MODULES


def _capability_for(rule, doc):
    """D-054: the capability whose grant (later) would let someone other than the owner make this change, or None (owner only)."""
    from paris_erp import capabilities

    if rule.rule_id == "AC-POS-PROFILE-ACCESS":
        return "CASH-LINK", {"pos_profile": doc.name, "branch": doc.get("warehouse"), "company": doc.get("company")}
    if rule.rule_id == "AC-DOCSHARE":
        read_only = not any(doc.get(p) for p in ("write", "share", "submit", "everyone"))
        cap = capabilities.share_capability(_module_of(doc.get("share_doctype") or ""), read_only)
        return (cap, {"doctype": doc.get("share_doctype")}) if cap else None
    return None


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
    if not owner_guard._console():
        _inject("decide")
    current = flow()
    if current and doc.doctype in REG.DERIVED_FLOWS.get(current["name"], ()) and op in REG.DERIVED_FLOW_OPS.get(current["name"], (op,)):
        return True, "flow:" + current["name"]
    if owner_guard._console():
        return True, "bench"
    if rule.kind == "user" and op == "update" and same_user(doc.name, frappe.session.user) and set(fields) <= {"new_password"} and not sensitive(doc.name):
        return True, "self-service"      # a sensitive account changes his own password through update_password with the old password, never through a document save
    if _owner_himself():
        if enforced(rule, doc) and _stepup_needed():
            return False, "step-up required"          # D-047 WP3b: the owner's security change needs a code entered in this session in the last ten minutes
        return True, "owner"
    if _owner_job():
        return True, "owner-job"
    if _job_by_owner_name():
        from paris_erp import jobproof

        return False, "owner job without a valid step-up proof (" + jobproof.why() + ")"
    cap = _capability_for(rule, doc)
    if cap:
        from paris_erp import capabilities

        if capabilities.has_capability(frappe.session.user, cap[0], cap[1]):
            return True, "capability:" + cap[0]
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


FAULT_RULE = "AC-GUARD-FAULT"


def _conf_flag(name):
    """A site_config.json flag read from the file (Frappe keeps frappe.conf per worker process)."""
    try:
        with open(frappe.get_site_path("site_config.json")) as fh:
            return bool(json.load(fh).get(name))
    except Exception:  # noqa: BLE001
        return False


def _inject(where):
    """RA-2 fault injection for the CI tests: raises inside the named component when the bench set the test fault (set_test_fault) AND the site config carries paris_ci_mode.
    It can only ever cause a refusal (fail closed) or, in audit mode, a row; it never allows anything. Production has neither the key nor the flag."""
    try:
        value = frappe.cache.get_value("paris_ci_fault", use_local_cache=False)
    except Exception:  # noqa: BLE001  (the probe itself never causes a refusal)
        return
    if value and value in (where, "*") and _conf_flag("paris_ci_mode"):
        raise RuntimeError(f"injected test fault at {where}")


def set_test_fault(where=None):
    """Bench only (CI): `where` = guard | decide | method_rule | request_rules | on_login | stepup | * ; no argument clears it. Expires after ten minutes."""
    if getattr(frappe.local, "request", None) or getattr(frappe.local, "job", None):
        raise frappe.PermissionError("set_test_fault is for the bench console only")
    if where:
        frappe.cache.set_value("paris_ci_fault", where, expires_in_sec=600)
    else:
        frappe.cache.delete_value("paris_ci_fault")
    return {"fault": where}


def fail_closed(where, exc, doc=None, direct=False, may_refuse=True):
    """RA-2: the guard's own fault is never "allowed". install / migrate / patch / uninstall and the bench console are exempt (they are checked first and carry on, the fault goes to
    the Error Log). Otherwise, in enforce mode (and for a rule that is enforced), the request is REFUSED with [ACCESS_GUARD_FAULT]; a row records where it happened (component,
    exception class, file:line: never a document value). In audit mode the row has outcome `error` and the work goes on. `direct` writes and commits the row at once (request /
    method / session layers, where nothing has been written yet); the document layer defers it (the request is rolled back, the row is written after)."""
    import os
    import traceback

    try:
        frappe.log_error(title=f"PARIS access {where} failed")
    except Exception:  # noqa: BLE001
        pass
    if owner_guard._skip() or owner_guard._console():
        return
    refuse = settings_mode() == "enforce" and may_refuse
    frames = traceback.extract_tb(getattr(exc, "__traceback__", None))
    last = frames[-1] if frames else None
    details = {"control": "access", "rule": FAULT_RULE, "where": where, "exception": type(exc).__name__, "at": f"{os.path.basename(last.filename)}:{last.lineno} {last.name}" if last else None,
               "request": audit_log.route(), "mode": settings_mode(), "before": {"guard": "unavailable"}, "after": {"attempted": where}}
    ref = (getattr(doc, "doctype", None) or "(guard)", cstr(getattr(doc, "name", None) or where)[:140])
    try:
        if direct:
            audit_log.log("access_guard_fault", *ref, reason=f"{FAULT_RULE}: the access guard faulted in {where}", branch="(access control)", details=details,
                          sensitivity="sensitive", rule=FAULT_RULE, route=audit_log.route(), outcome="refused" if refuse else "error")
            frappe.db.commit()  # nosemgrep: the record of a fault must survive
        else:
            audit_log.defer("access_guard_fault", *ref, reason=f"{FAULT_RULE}: the access guard faulted in {where}", branch="(access control)", details=details,
                            extra=dict(sensitivity="sensitive", rule=FAULT_RULE, route=audit_log.route(), outcome="refused" if refuse else "error"))
    except Exception:  # noqa: BLE001
        frappe.db.rollback()
    if refuse:
        frappe.local.message_log = []
        frappe.throw(_("[ACCESS_GUARD_FAULT] The access guard could not decide ({0}); nothing was changed. The owner recovers through the server (docs/PARIS_WP3_ROLLBACK.md).").format(where), AccessRefused)


def settings_mode():
    from paris_erp import settings_read

    return settings_read.mode()


def _hard_rule(doc, method):
    """RA-4 (AC-SETTINGS-PROTECTED): PARIS Settings holds the mode and the owner designation. Deleting it (frappe.delete_doc on a Single removes every row) or renaming it is
    refused for EVERYBODY on every request and job (owner and Administrator included, whatever the mode); the bench console, install / migrate / uninstall are the only ways."""
    if owner_guard._skip() or owner_guard._console():
        return
    action = f"{'delete' if method == 'on_trash' else 'rename'} of {doc.doctype}"
    # a document hook cannot commit (the refusal rolls the transaction back): the row is deferred to the end of the request, or to the queue for a job (the pattern of every doc-level refusal)
    audit_log.defer("access_refused", doc.doctype, cstr(doc.name or doc.doctype), reason=f"AC-SETTINGS-PROTECTED: {action} refused (never through a request or a job)", branch="(access control)",
                    details={"control": "access", "rule": "AC-SETTINGS-PROTECTED", "action": action, "request": audit_log.route(), "refused": "never through a request or a job", "mode": mode(),
                             "context": _context()},
                    extra=dict(target_doctype=doc.doctype, target_name=cstr(doc.name or doc.doctype), sensitivity="sensitive", rule="AC-SETTINGS-PROTECTED", route="doc_event:" + method, outcome="refused"))
    frappe.local.message_log = []
    frappe.throw(_("[ACCESS_SETTINGS_PROTECTED] AC-SETTINGS-PROTECTED: {0} is not done through the application; it is a server (bench) act.").format(action), AccessRefused)


def guard(doc, method=None, *args, **kwargs):
    """The doc_events["*"] entry point. Raises AccessRefused only in enforce mode for an enforced rule; a fault of its own never stops a save."""
    if method in ("on_trash", "before_rename") and getattr(doc, "doctype", None) in HARD_DOCTYPES:
        return _hard_rule(doc, method)
    rule = RULES.get(key(getattr(doc, "doctype", None)))
    if rule is None or method not in rule.events or method == "after_rename":
        return
    try:
        _inject("guard")
        _guard(doc, method, rule)
    except AccessRefused:
        raise
    except Exception as exc:  # noqa: BLE001
        try:
            may = enforced(rule, doc)
        except Exception:  # noqa: BLE001
            may = rule.rule_id in ENFORCED or rule.rule_id in PROTECTED_CUSTOMISATION
        fail_closed("guard", exc, doc=doc, may_refuse=may)


def _guard(doc, method, rule):
    save = method in REG.SAVE
    flag = "paris_ac_save" if save else "paris_ac_" + method
    pending = doc.flags.get("paris_ac_pending")
    if pending and method == "validate":
        return _raise_pending(doc, pending)               # the doctype's own validation (more specific) has spoken first; now the owner-only rule answers
    if doc.flags.get(flag):
        return                                            # before_validate and validate of one save are one decision
    if owner_guard._skip():
        return
    if key(doc.doctype) == "user" and not doc.is_new() and owner_guard.protected(doc.name) and not _owner_himself():
        return                                            # the owner's record, attempted by somebody else: owner_guard decides and logs (one row, AU-07)
    tu = _target_user(doc)
    if key(doc.doctype) == "user permission" and tu and owner_guard.protected(tu) and not _owner_himself() and not owner_guard._console() and mode() == "enforce":
        return                                            # a User Permission naming the owner: owner_guard refuses it first (OWNER_ACCOUNT); one refusal, one row
    d = delta(doc, method, rule)
    if not d:
        return
    doc.flags[flag] = True
    op, fields = d
    allowed, why = decide(doc, rule, op, fields)
    if (allowed and rule.kind == "user" and op == "update" and {"api_key", "api_secret"} & set(fields) and mode() == "enforce" and (owner_guard.protected(doc.name) or same_user(doc.name, "Administrator"))
            and not owner_guard._console() and not why.startswith("flow:")):
        allowed, why = False, "owner keys"             # D-047 OD-8: the owner holds no API key; not even he can put one on his own account
    target_user = _target_user(doc)
    details = _details(doc, rule, op, fields, method)
    cur = flow()
    if allowed:
        doc.flags.paris_access_allowed = why                # RA-11: a derived flow started by this document inherits THIS decision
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
    if not ((mode() == "enforce" or rule.rule_id in EVERY_MODE) and enforced(rule, doc)):
        details = dict(details, would_refuse="the owner only (enforcement not active for this rule)", mode=mode(), context=_context())
        audit_log.defer("access_would_refuse", *ref, reason=f"{rule.rule_id}: {op} would be refused (owner only)", branch="(access control)", details=details,
                        extra=dict(common, outcome="would_refuse"))
        return
    if (method in REG.SAVE and method != "validate" and "validate" in rule.events and not doc.flags.get("ignore_validate")
            and not (rule.rule_id == "AC-USER" and method == "before_validate")):
        doc.flags["paris_ac_pending"] = (rule, op, fields, details, common, ref, why)     # refuse at validate, after the doctype's own (more specific) checks
        return
    # review E RE-4 (D-072): a refused change of a User is refused HERE, at before_validate: Frappe's User.validate signs a user out (and commits that) when the saved
    # document says disabled, before a refusal at validate could roll anything back
    _raise_pending(doc, (rule, op, fields, details, common, ref, why))


def _raise_pending(doc, pending):
    rule, op, fields, details, common, ref, why = pending
    doc.flags["paris_ac_pending"] = None
    if why == "step-up required":
        from paris_erp import stepup as _su

        details = dict(details, refused="step-up required", mode="enforce", context=_context(), stepup_state=_su.state())
        audit_log.defer("access_refused", *ref, reason=f"{rule.rule_id}: {op} refused (step-up required: no second-factor code in this session in the last five minutes)", branch="(access control)",
                        details=details, extra=dict(common, outcome="refused"))
        frappe.local.message_log = []
        from paris_erp import stepup

        frappe.throw(stepup.message(), AccessRefused)
    if why == "owner keys":
        details = dict(details, refused="the owner holds no API key (OD-8)", mode="enforce", context=_context())
        audit_log.defer("access_refused", *ref, reason=f"AC-OWNER-KEYS: {op} refused (the owner holds no API key)", branch="(access control)", details=details,
                        extra=dict(common, outcome="refused", rule="AC-OWNER-KEYS"))
        frappe.local.message_log = []
        frappe.throw(_("[ACCESS_OWNER_ONLY] AC-OWNER-KEYS: the owner account holds no API key or secret (OD-8)."), AccessRefused)
    details = dict(details, refused=("the owner only" if why == "not the owner" else why), mode="enforce", context=_context())
    audit_log.defer("access_refused", *ref, reason=f"{rule.rule_id}: {op} refused (owner only{'' if why == 'not the owner' else ': ' + why})", branch="(access control)", details=details, extra=dict(common, outcome="refused"))
    frappe.local.message_log = []
    frappe.throw(_("[ACCESS_OWNER_ONLY] {0}: {1} of {2} {3} is for the designated owner account only.").format(rule.rule_id, op, rule.doctype, doc.name or ""), AccessRefused)


def validate_reset_password(doc, method=None, *args, **kwargs):
    """Third layer for a key-based or guest-started reset (design C.3). Audit mode: a reset of a sensitive account is logged as would_refuse, never refused."""
    try:
        if owner_guard._skip():
            return
        sens = sensitive(doc.name)
        who = frappe.session.user
        details = {"control": "access", "rule": "AC-RESET-PASSWORD", "op": "reset", "request": audit_log.route(), "before": {"sensitive": sens}, "after": {"reset_requested_by": who}}
        common = dict(target_doctype="User", target_name=doc.name, target_user=doc.name, sensitivity="sensitive" if sens else "normal", rule="AC-RESET-PASSWORD", route="doc_event:validate_reset_password")
        if sens and not _owner_himself() and not same_user(doc.name, who):      # the account itself, signed in, changing its password with the old one (update_password) is no reset by a third party
            if mode() == "enforce":
                audit_log.defer("reset_requested", "User", doc.name, reason="AC-RESET-PASSWORD: reset of a sensitive account refused (recovery goes through the owner)",
                                branch="(access control)", details=dict(details, refused="sensitive account", mode="enforce"), extra=dict(common, outcome="refused"))
                frappe.throw(_("[ACCESS_OWNER_ONLY] AC-RESET-PASSWORD: the password of this account is changed by the owner only."), AccessRefused)
            audit_log.defer("reset_requested", "User", doc.name, reason="AC-RESET-PASSWORD: reset of a sensitive account would be refused (recovery goes through the owner)",
                            branch="(access control)", details=dict(details, would_refuse="sensitive account", mode="audit"), extra=dict(common, outcome="would_refuse"))
        else:
            audit_log.defer("reset_requested", "User", doc.name, reason="AC-RESET-PASSWORD: reset requested", branch="(access control)", details=details, extra=dict(common, outcome="allowed"))
    except AccessRefused:
        raise
    except Exception as exc:  # noqa: BLE001
        fail_closed("reset check", exc, doc=doc)


def _refuse_direct(rule_id, action, target=None, why="the owner only"):
    """A refusal before anything is written (request, method and session layers): the row is committed here (the pattern of owner_guard.refuse), then the 403."""
    try:
        audit_log.log("access_refused", "(method)", cstr(action)[:140], reason=f"{rule_id}: {action} refused ({why})", branch="(access control)",
                      details={"control": "access", "rule": rule_id, "action": action, "target": target, "request": audit_log.route(), "refused": why, "mode": "enforce",
                               "context": _context(), "before": {"owner_only": True}, "after": {"attempted": action}},
                      target_doctype="(method)", target_name=cstr(action)[:140], target_user=target if isinstance(target, str) and "@" in target else None,
                      sensitivity="sensitive", rule=rule_id, route=audit_log.route(), outcome="refused")
        frappe.db.commit()  # nosemgrep: the record of a refused attempt must survive
    except Exception:  # noqa: BLE001
        frappe.db.rollback()
    frappe.local.message_log = []
    if why.startswith("step-up required"):
        from paris_erp import stepup

        frappe.throw(stepup.message("lower_mode" if "(lower_mode)" in why else None), AccessRefused)
    if rule_id == "AC-ADMIN-IP":
        frappe.throw(_("[ADMIN_IP] {0}: Administrator is used from the server or from the listed addresses only.").format(rule_id), AccessRefused)
    if rule_id == "AC-CAPTURE-TOOL":
        frappe.throw(_("[CAPTURE_TOOL_CLOSED] {0}: {1} is closed for every user (D-057 NF-1).").format(rule_id, action), AccessRefused)
    if rule_id == "AC-SETTINGS-PROTECTED":
        frappe.throw(_("[ACCESS_SETTINGS_PROTECTED] {0}: {1} is not done through the application; it is a server (bench) act.").format(rule_id, action), AccessRefused)
    frappe.throw(_("[ACCESS_OWNER_ONLY] {0}: {1} is for the designated owner account only.").format(rule_id, action), AccessRefused)


def _would_refuse_direct(rule_id, action, target=None):
    audit_log.defer("access_would_refuse", "(method)", cstr(action)[:140], reason=f"{rule_id}: {action} would be refused (owner only)", branch="(access control)",
                    details={"control": "access", "rule": rule_id, "action": action, "target": target, "request": audit_log.route(), "before": {"owner_only": True},
                             "after": {"attempted": action}, "mode": "audit", "context": _context()},
                    extra=dict(target_doctype="(method)", target_name=cstr(action)[:140], target_user=target if isinstance(target, str) and "@" in target else None,
                               sensitivity="sensitive", rule=rule_id, route="method:" + cstr(action)[:200], outcome="would_refuse"))


def require_owner(action, target=None, rule_id="AC-METHOD"):
    """Method / request layer: the owner signed in as himself (or the bench console, install, a job the owner started) may; everybody else is refused in enforce mode and
    logged as would_refuse in audit mode (the call then goes on)."""
    if owner_guard._skip() or owner_guard._console() or _owner_job():
        return True
    if _owner_himself():
        if mode() == "enforce" and _stepup_needed():
            _refuse_direct(rule_id, action, target, why="step-up required")      # D-047 WP3b: a security action of the owner needs a code entered in this session
        return True
    if mode() == "enforce":
        _refuse_direct(rule_id, action, target)
    _would_refuse_direct(rule_id, action, target)
    return False


def method_rule(method, fd):
    """The method layer, by function identity (`method` is the canonical name): owner-only whitelisted methods, and other people's 2FA."""
    try:
        _inject("method_rule")
        _method_rule(method, fd)
    except AccessRefused:
        raise
    except Exception as exc:  # noqa: BLE001
        fail_closed("method rule", exc, direct=True)


def _method_rule(method, fd):
    if method == GENERATE_KEYS and mode() == "enforce" and not owner_guard._skip() and not owner_guard._console():
        target = (fd or {}).get("user")
        if isinstance(target, str) and target.strip() and ((owner_account() and same_user(target, owner_account())) or same_user(target, "Administrator")):
            _refuse_direct("AC-OWNER-KEYS", method, target, why="the owner account and Administrator hold no API key (OD-8, RA-8)")      # not even the owner himself, not with a code
    if method in OWNER_ONLY_METHODS:
        require_owner(method, None, "AC-METHOD")
    elif method == RESET_OTP:
        target = (fd or {}).get("user")
        if isinstance(target, str) and target.strip() and not same_user(target, frappe.session.user):
            require_owner(method, target, "AC-2FA-RESET")
        elif isinstance(target, str) and target.strip() and _owner_himself() and mode() == "enforce" and _stepup_needed():
            _refuse_direct("AC-2FA-RESET", method, target, why="step-up required")       # D-047: the owner's own second factor is a security setting too (a stolen session must not reset it)


def _guest_or_other_password_route(method, fd):
    """The routes that change or open an account WITHOUT its password, before Frappe writes anything (R11-1): update_password with a reset key, send_login_link, login_via_key."""
    from frappe.utils import sha256_hash

    fd = fd or {}
    if method == UPDATE_PASSWORD and fd.get("key"):
        user = frappe.db.get_value("User", {"reset_password_key": sha256_hash(cstr(fd.get("key")))}, "name")
        if user and sensitive(user):
            require_owner("update_password by reset key", user, "AC-RESET-KEY")
    elif method == SEND_LOGIN_LINK:
        email = fd.get("email")
        user = stored_name(email) if isinstance(email, str) else None
        if user and frappe.db.exists("User", user) and sensitive(user):
            require_owner("send_login_link", user, "AC-LOGIN-LINK")
    elif method == LOGIN_VIA_KEY:
        key_ = fd.get("key")
        user = frappe.cache.get_value(f"one_time_login_key:{key_}") if isinstance(key_, str) and key_ else None
        if user and sensitive(user):
            require_owner("login_via_key", user, "AC-LOGIN-LINK")


def request_rules(user, path, fd, method, http):
    """before_request, for every user, Guest and Administrator included: /backups (not a method), the identity methods by function identity, the password routes that
    do not need the old password. `method` is blind.method_of(path, fd): the name the router resolves, canonicalised by blind.canonical_method."""
    try:
        _inject("request_rules")
        _request_rules(user, path, fd, method)
    except AccessRefused:
        raise
    except Exception as exc:  # noqa: BLE001
        fail_closed("request rules", exc, direct=True)


def _request_rules(user, path, fd, method):
    if owner_guard._skip():
        return
    if user == "Administrator" and getattr(frappe.local, "request", None) and not owner_guard._console():
        # RA-8 (OD-10 on EVERY authenticated path): the session user is Administrator by cookie, bearer token, API key or Basic: the address rule applies where the user is resolved
        ip = getattr(frappe.local, "request_ip", None)
        if not admin_ip_allowed(ip):
            if mode() == "enforce":
                _refuse_direct("AC-ADMIN-IP", f"request as Administrator from {ip}", "Administrator", why="address not allowed")
            _would_refuse_direct("AC-ADMIN-IP", f"request as Administrator from {ip}", "Administrator")
    if path.startswith("/backups"):
        require_owner("download of /backups", None, "AC-BACKUPS")
        return
    if not method:
        return
    from paris_erp import blind

    canon = blind.canonical_method(method)
    if canon in OWNER_ONLY_METHODS or canon == RESET_OTP:
        if user and user != "Guest":
            method_rule(canon, fd)
    elif canon in (UPDATE_PASSWORD, SEND_LOGIN_LINK, LOGIN_VIA_KEY):
        _guest_or_other_password_route(canon, fd)


# ---------------------------------------------------------------------------------------------------------------- the session layer
def _configured_ips():
    """site_config.json is read from the file on every sign-in of Administrator: Frappe keeps `frappe.conf` per worker process (cached for requests), so a change made with
    `bench set-config` would otherwise reach a running site only after a restart. A sign-in of Administrator is rare; the read is cheap."""
    try:
        with open(frappe.get_site_path("site_config.json")) as fh:
            value = json.load(fh).get("admin_login_ips")
        if value is not None:
            return value
    except Exception:  # noqa: BLE001
        pass
    return frappe.conf.get("admin_login_ips")


def admin_ip_allowed(ip):
    """OD-10: Administrator signs in from the server itself or from an address listed in site_config `admin_login_ips` (one address or network per entry, comma / space / line separated)."""
    if not ip:
        return False
    conf = _configured_ips() or ""
    entries = conf if isinstance(conf, (list, tuple)) else re.split(r"[,\s]+", cstr(conf))
    try:
        addr = ipaddress.ip_address(cstr(ip).strip())
    except ValueError:
        return False
    if addr.is_loopback:
        return True
    for e in entries:
        e = cstr(e).strip()
        if not e:
            continue
        try:
            if addr in ipaddress.ip_network(e, strict=False):
                return True
        except ValueError:
            continue
    return False


def on_login(login_manager=None):
    """hooks.on_login, run by LoginManager.post_login for EVERY login_as (password, 2FA, key, e-mail link, impersonation, update_password). Before the session exists.
    - Administrator: only from the server or admin_login_ips (OD-10).
    - A sensitive account: only by its password (the login route, after 2FA), or when the session already is that account (update_password with the old password)."""
    try:
        if owner_guard._skip() or getattr(frappe.local, "job", None) or not getattr(frappe.local, "request", None):
            return
        _inject("on_login")
        user = getattr(login_manager, "user", None) or frappe.session.user
        if not user or user == "Guest":
            return
        problem = None
        if user == "Administrator" and not admin_ip_allowed(getattr(frappe.local, "request_ip", None)):
            problem = ("AC-ADMIN-IP", f"Administrator sign-in from {getattr(frappe.local, 'request_ip', None)}")
        elif sensitive(user):
            from paris_erp import blind

            fd = frappe.local.form_dict or {}
            route = blind.canonical_method(blind.method_of(frappe.local.request.path, fd)) if frappe.local.request.path.startswith("/api/") or fd.get("cmd") else frappe.local.request.path.strip("/")
            if route not in PASSWORD_LOGIN_ROUTES and route not in OWNER_ONLY_METHODS and route != "login" and not same_user(frappe.session.user, user):    # impersonate: the owner-only method rule has already answered
                problem = ("AC-LOGIN-ROUTE", f"sign-in as a sensitive account by {route or 'an unknown route'}")
        if not problem:
            return
        if mode() == "enforce":
            _refuse_direct(problem[0], problem[1], user, why="sign-in route or address not allowed")
        _would_refuse_direct(problem[0], problem[1], user)
    except AccessRefused:
        raise
    except Exception as exc:  # noqa: BLE001
        fail_closed("sign-in check", exc, direct=True)


# ---------------------------------------------------------------------------------------------------------------- D-057 NF-5: bench reports (never web routes)
def _bench_only(name):
    if getattr(frappe.local, "request", None) or getattr(frappe.local, "job", None):
        raise frappe.PermissionError(f"{name} is for the bench console only")


def list_tokens():
    """Bench only: the credentials of Administrator, the owner and every sensitive account (OAuth bearer tokens and authorization codes, API keys): who, which client, when,
    status. Never a secret or a token value."""
    _bench_only("list_tokens")
    users = {r.name for r in frappe.get_all("User", fields=["name"], limit_page_length=0) if r.name == "Administrator" or sensitive(r.name)}
    out = {"oauth_bearer_tokens": [], "oauth_codes": [], "api_keys": []}
    if frappe.db.table_exists("OAuth Bearer Token"):
        for r in frappe.get_all("OAuth Bearer Token", fields=["name", "user", "client", "status", "creation", "expiration_time"], limit_page_length=0):
            if r.user in users:
                out["oauth_bearer_tokens"].append({"name": r.name[:8] + "...", "user": r.user, "client": r.client, "status": r.status, "created": str(r.creation), "expires": str(r.expiration_time)})
    if frappe.db.table_exists("OAuth Authorization Code"):
        for r in frappe.get_all("OAuth Authorization Code", fields=["name", "user", "client", "validity", "creation"], limit_page_length=0):
            if r.user in users:
                out["oauth_codes"].append({"user": r.user, "client": r.client, "validity": r.validity, "created": str(r.creation)})
    for r in frappe.get_all("User", filters={"api_key": ["is", "set"]}, fields=["name", "api_key"], limit_page_length=0):
        if r.name in users:
            out["api_keys"].append({"user": r.name, "api_key": (r.api_key or "")[:4] + "..."})
    return out


def list_scripts():
    """Bench only: every Client Script / Server Script and every document of a code-bearing doctype (D-057 NF-3) that carries code: doctype, name, owner, modified, enabled."""
    _bench_only("list_scripts")
    out = []
    for dt in ("Client Script", "Server Script") + tuple(REG.CODE_BEARING):
        if not frappe.db.table_exists(dt):
            continue
        meta = frappe.get_meta(dt)
        if meta.issingle:
            out.append({"doctype": dt, "name": dt, "single": True})
            continue
        fields = ["name", "owner", "modified"] + (["enabled"] if meta.has_field("enabled") else []) + (["disabled"] if meta.has_field("disabled") else [])
        filters = {}
        if meta.has_field("is_standard"):
            filters["is_standard"] = ["in", ["No", "0", 0]]
        elif meta.has_field("standard"):
            filters["standard"] = ["in", ["No", "0", 0]]
        for r in frappe.get_all(dt, fields=fields, filters=filters, limit_page_length=0):
            if dt in REG.CODE_BEARING and REG.CODE_BEARING[dt] is not None:
                if not code_bearing(frappe.get_doc(dt, r.name)):
                    continue
            out.append(dict(r, doctype=dt, modified=str(r.modified)))
    return out
