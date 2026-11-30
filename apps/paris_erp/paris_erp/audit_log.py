"""PARIS Audit Log: one row per exceptional action (owner decision D-025): who (user and roles at that moment), what
(event, document, branch, details) and why (the reason the person gave). Rows are written only by the server, in the
same transaction as the action itself, and cannot be changed or deleted by any role (see the doctype controller)."""
import json

import frappe
from frappe.utils import cstr, now_datetime

EVENTS = ("pos_exception", "cross_branch_approval", "return_approval", "return_approval_used", "refund_mode_override",
          "cash_limit_approval")


def impersonator():
    """Review 9 R9-2: the real person of an impersonation session (frappe stores him in the session data), else None."""
    try:
        return (frappe.session.data or {}).get("impersonated_by") or None
    except Exception:  # noqa: BLE001
        return None


SECRET_FIELDS = ("new_password", "api_secret", "reset_password_key", "password", "pwd", "otp_secret", "secret")
OWNER_EVENTS = ("owner_account_change", "figures_grant", "caller_named_call", "chain_check")
SENSITIVE_EVENTS = ("control_change_refused", "limit_change", "credit_limit_change", "authority_change", "refund_mode_override", "cash_limit_approval")


def mask(values):
    """Secrets never reach the log: every value under a secret field name, at any depth, becomes "(secret)"."""
    if isinstance(values, dict):
        return {k: ("(secret)" if k in SECRET_FIELDS else mask(v)) for k, v in values.items()}
    if isinstance(values, (list, tuple)):
        return [mask(v) for v in values]
    return values


def auth_method():
    """How this request proved who it is: bench (no request, no job), job, guest, token / basic / oauth (the Authorization header), else cookie."""
    if getattr(frappe.local, "job", None):
        return "job"
    if not getattr(frappe.local, "request", None):
        return "bench"
    scheme = (frappe.get_request_header("Authorization") or "").split(" ")[0].lower()
    if scheme == "token":
        return "token"
    if scheme == "basic":
        return "basic"
    if scheme == "bearer":
        return "oauth"
    return "guest" if frappe.session.user == "Guest" else "cookie"


def request_id():
    rid = getattr(frappe.local, "request_id", None) or getattr(frappe.local, "paris_request_id", None)
    if not rid:
        import uuid

        rid = frappe.local.paris_request_id = uuid.uuid4().hex
    return str(rid)[:140]


def route():
    """METHOD /path of the request, with the whitelisted method it runs when that is not the path; job:<method> for a background job; bench otherwise."""
    job = getattr(frappe.local, "job", None)
    if job:
        return f"job:{(job.get('method') if hasattr(job, 'get') else getattr(job, 'method', '')) or ''}"[:500]
    req = getattr(frappe.local, "request", None)
    if not req:
        return "bench"
    out = f"{req.method} {req.path}"
    try:
        from paris_erp import blind

        m = blind.raw_method_of(req.path, frappe.local.form_dict or {})
        if m and m not in req.path:
            out += f" -> {m}"
    except Exception:  # noqa: BLE001
        pass
    return out[:500]


def sensitivity_of(event):
    return "owner" if event in OWNER_EVENTS else ("sensitive" if event in SENSITIVE_EVENTS else "normal")


def context():
    """The who / how part every row carries: the real person, who he acts as, authentication, route, address and request id."""
    return {"auth_method": auth_method(), "route": route(), "ip": (getattr(frappe.local, "request_ip", None) or None), "request_id": request_id()}


def log(event, reference_doctype=None, reference_name=None, reason=None, pos_profile=None, branch=None, details=None, target_doctype=None,
        target_name=None, target_user=None, sensitivity=None, outcome=None, rule=None, derived_from=None, route=None):
    from paris_erp.audit_chain import content_hash

    user = frappe.session.user
    real = impersonator()
    acting_as = None
    if real and real != user:           # the row names the real actor; the account he acts as is in the details
        details = dict(details or {}, impersonated_by=real, acting_as=user)
        acting_as, user = user, real
    ctx = context()
    doc = frappe.get_doc({
        "doctype": "PARIS Audit Log", "event": event, "user": user,
        "roles": ", ".join(sorted(r for r in frappe.get_roles(user) if r not in ("All", "Guest", "Desk User")))[:1000],
        "reference_doctype": reference_doctype, "reference_name": reference_name, "pos_profile": pos_profile or None,
        "branch": branch or (frappe.db.get_value("POS Profile", pos_profile, "warehouse") if pos_profile else None), "reason": cstr(reason)[:2000] or None,
        "logged_at": now_datetime(), "details": json.dumps(mask(details or {}), default=str, ensure_ascii=False, indent=1),
        "actor": user, "acting_as": acting_as, "auth_method": ctx["auth_method"], "route": (route or ctx["route"])[:500], "ip": ctx["ip"], "request_id": ctx["request_id"],
        "target_doctype": (target_doctype or reference_doctype or None), "target_name": (cstr(target_name or reference_name)[:140] or None), "target_user": target_user or None,
        "sensitivity": sensitivity or sensitivity_of(event),
        "outcome": outcome or ("refused" if event.endswith("_refused") else "allowed"), "rule": (cstr(rule)[:140] or None), "derived_from": (cstr(derived_from)[:140] or None)})
    doc.row_hash = content_hash("PARIS Audit Log", doc)
    doc.flags.ignore_permissions = True
    doc.flags.ignore_links = True       # the logged document may be one being inserted in this same transaction
    doc.flags.paris_audit_log = True
    doc.insert()
    stored = frappe.db.sql("select * from `tabPARIS Audit Log` where name = %s", (doc.name,), as_dict=True)[0]
    if content_hash("PARIS Audit Log", stored) != doc.row_hash:
        # the database stores a value differently from the one hashed (a trimmed or sanitised text): the hash is of what is stored
        frappe.db.set_value("PARIS Audit Log", doc.name, "row_hash", content_hash("PARIS Audit Log", stored), update_modified=False)
    frappe.local.paris_audit_wrote = True
    return doc.name


def defer(event, reference_doctype=None, reference_name=None, reason=None, pos_profile=None, branch=None, details=None, extra=None):
    """Queue a PARIS Audit Log row for the end of the request (flush_deferred, hooks.after_request). For a refusal: the
    refusal rolls the request's transaction back and a document hook cannot commit, so the record of the refused attempt is
    written after the response is built, in its own commit."""
    real = impersonator()
    if real and real != frappe.session.user:
        details = dict(details or {}, impersonated_by=real, acting_as=frappe.session.user)
    row = {"user": real or frappe.session.user, "event": event, "reference_doctype": reference_doctype, "reference_name": reference_name,
           "reason": reason, "pos_profile": pos_profile, "branch": branch, "details": details, "extra": extra or {}}
    if not getattr(frappe.local, "request", None) and not (frappe.flags.in_test or frappe.flags.in_install or frappe.flags.in_migrate):
        # No request means no after_request (a Data Import or other background job): the surrounding work rolls back on the refusal,
        # so the record goes to the queue (not tied to this transaction) and a worker writes it in its own commit.
        frappe.enqueue("paris_erp.audit_log.write_row", queue="short", enqueue_after_commit=False, row=row)
        return
    pend = getattr(frappe.local, "paris_deferred_logs", None)
    if pend is None:
        pend = frappe.local.paris_deferred_logs = []
    pend.append(row)


def write_row(row):
    """Worker side of defer() for a refusal that happened outside a request: the row names the person who tried."""
    user = frappe.session.user
    try:
        frappe.session.user = row["user"]
        log(row["event"], row["reference_doctype"], row["reference_name"], reason=row["reason"], pos_profile=row["pos_profile"],
            branch=row["branch"], details=row["details"], **(row.get("extra") or {}))
        frappe.db.commit()  # nosemgrep: the record of a refused attempt must survive
    finally:
        frappe.session.user = user


def flush_deferred(response=None, request=None):
    pend = getattr(frappe.local, "paris_deferred_logs", None)
    if not pend:
        return
    frappe.local.paris_deferred_logs = []
    try:
        for p in pend:
            user = frappe.session.user
            try:
                frappe.session.user = p["user"]          # the log row names the person who tried
                log(p["event"], p["reference_doctype"], p["reference_name"], reason=p["reason"], pos_profile=p["pos_profile"],
                    branch=p["branch"], details=p["details"], **(p.get("extra") or {}))
            finally:
                frappe.session.user = user
        frappe.db.commit()  # nosemgrep: the record of a refused attempt survives the refusal
    except Exception:
        frappe.db.rollback()
        frappe.log_error(title="PARIS Audit Log: deferred row not recorded")
