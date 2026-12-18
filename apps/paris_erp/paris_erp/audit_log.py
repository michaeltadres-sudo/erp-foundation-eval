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
OWNER_EVENTS = ("owner_account_change", "figures_grant", "stock_chain_grant", "caller_named_call", "chain_check")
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


def _fit(values):
    """RA-9: every text column of the row is cut to the length of its column BEFORE the row is built and hashed: a name longer than 140 characters (a Data / Link / Dynamic Link /
    Select column) no longer makes the insert fail, and the hash is of what is stored."""
    try:
        meta = frappe.get_meta("PARIS Audit Log")
        type_map = getattr(frappe.db, "type_map", {}) or {}
    except Exception:  # noqa: BLE001
        meta, type_map = None, {}
    for fieldname, v in list(values.items()):
        if not isinstance(v, str):
            continue
        df = meta.get_field(fieldname) if meta else None
        limit = None
        if df is not None:
            kind = type_map.get(df.fieldtype)
            if kind and kind[0] == "varchar":
                limit = int(df.length or kind[1] or 140)
        elif fieldname in ("event", "user", "reference_doctype", "reference_name", "pos_profile", "branch", "actor", "acting_as", "auth_method", "ip", "request_id", "target_doctype",
                           "target_name", "target_user", "sensitivity", "outcome", "rule", "derived_from"):
            limit = 140
        if limit and len(v) > limit:
            values[fieldname] = v[:limit]
    return values


def real_author():
    """D-062 (NEW-A2-2): inside a background job, who really caused it: the job, the user who enqueued it, and for an Automation Flow the flow and its author. None outside
    a job. Written into the details of every row made inside a job, so that a row whose actor is the account a job runs as still names the person behind it."""
    job = getattr(frappe.local, "job", None)
    if not job:
        return None
    get = job.get if hasattr(job, "get") else (lambda k, d=None: getattr(job, k, d))
    out = {"job_method": cstr(get("method") or "")[:200], "job_name": cstr(get("job_name") or "")[:200], "enqueued_by": cstr(get("user") or "") or None}
    auto = getattr(frappe.local, "paris_automation", None) if frappe.flags.get("in_automation_run") else None
    if auto:
        out.update(auto)
    kw = get("kwargs") or {}
    if isinstance(kw, dict) and kw.get("trigger"):
        out["flow_trigger"] = cstr(kw.get("trigger"))[:140]
        out["flow_trigger_created_by"] = frappe.db.get_value("Flow Trigger", kw.get("trigger"), "owner") if frappe.db.table_exists("Flow Trigger") else None
    return out


def log(event, reference_doctype=None, reference_name=None, reason=None, pos_profile=None, branch=None, details=None, target_doctype=None,
        target_name=None, target_user=None, sensitivity=None, outcome=None, rule=None, derived_from=None, route=None):
    from paris_erp.audit_chain import content_hash

    user = frappe.session.user
    real = impersonator()
    acting_as = None
    if real and real != user:           # the row names the real actor; the account he acts as is in the details
        details = dict(details or {}, impersonated_by=real, acting_as=user)
        acting_as, user = user, real
    author = real_author()
    if author and author.get("job_method") != "paris_erp.audit_log.write_row" and not (details or {}).get("real_author"):       # a deferred row already names the job that caused it; the writer job is not its author
        details = dict(details or {}, real_author=author)
    ctx = context()
    doc = frappe.get_doc(_fit({
        "doctype": "PARIS Audit Log", "event": event, "user": user,
        "roles": ", ".join(sorted(r for r in frappe.get_roles(user) if r not in ("All", "Guest", "Desk User")))[:1000],
        "reference_doctype": reference_doctype, "reference_name": reference_name, "pos_profile": pos_profile or None,
        "branch": branch or (frappe.db.get_value("POS Profile", pos_profile, "warehouse") if pos_profile else None), "reason": cstr(reason)[:2000] or None,
        "logged_at": now_datetime(), "details": json.dumps(mask(details or {}), default=str, ensure_ascii=False, indent=1),
        "actor": user, "acting_as": acting_as, "auth_method": ctx["auth_method"], "route": (route or ctx["route"])[:500], "ip": ctx["ip"], "request_id": ctx["request_id"],
        "target_doctype": (target_doctype or reference_doctype or None), "target_name": (cstr(target_name or reference_name)[:140] or None), "target_user": target_user or None,
        "sensitivity": sensitivity or sensitivity_of(event),
        "outcome": outcome or ("refused" if event.endswith("_refused") else "allowed"), "rule": (cstr(rule)[:140] or None), "derived_from": (cstr(derived_from)[:140] or None)}))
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
    author = real_author()
    if author and not (details or {}).get("real_author"):       # keep a real author the caller already supplied (e.g. the automation run start, D-063 #6)
        details = dict(details or {}, real_author=author)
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
    """RA-9: the deferred rows are written ONE BY ONE, each in its own savepoint: a row that cannot be written never takes the others with it, and it is replaced by a minimal row
    (event, rule, outcome, the first 100 characters of the names, the write error) so that a refusal is never recorded as nothing."""
    pend = getattr(frappe.local, "paris_deferred_logs", None)
    if not pend:
        return
    frappe.local.paris_deferred_logs = []
    for n, p in enumerate(pend):
        user = frappe.session.user
        point = f"paris_audit_row_{n}"
        try:
            frappe.session.user = p["user"]          # the log row names the person who tried
            try:
                frappe.db.savepoint(point)
                log(p["event"], p["reference_doctype"], p["reference_name"], reason=p["reason"], pos_profile=p["pos_profile"],
                    branch=p["branch"], details=p["details"], **(p.get("extra") or {}))
            except Exception as exc:  # noqa: BLE001
                _minimal_row(p, exc, point)
        finally:
            frappe.session.user = user
    try:
        frappe.db.commit()  # nosemgrep: the record of a refused attempt survives the refusal
    except Exception:  # noqa: BLE001
        frappe.db.rollback()
        frappe.log_error(title="PARIS Audit Log: deferred rows not committed")


def _minimal_row(p, exc, point):
    """The row that could not be written, as a minimal row that can (names cut to 100 characters, no free text of the original)."""
    try:
        frappe.db.rollback(save_point=point)
    except Exception:  # noqa: BLE001
        pass
    extra = p.get("extra") or {}
    try:
        frappe.db.savepoint(point + "m")
        log(p["event"], cstr(p["reference_doctype"])[:100] or None, cstr(p["reference_name"])[:100] or None, reason=cstr(p["reason"])[:300] or None, branch=p.get("branch"),
            details={"write_error": f"{type(exc).__name__}: {cstr(exc)[:200]}", "original_name_length": len(cstr(p["reference_name"])), "rule": extra.get("rule"), "outcome": extra.get("outcome"),
                     "before": {"row": "could not be written as built"}, "after": {"row": "written minimal"}},
            sensitivity=None, outcome=(extra.get("outcome") if extra.get("outcome") in ("allowed", "refused", "would_refuse", "error") else None), rule=extra.get("rule"),
            route=extra.get("route"))
    except Exception:  # noqa: BLE001
        try:
            frappe.db.rollback(save_point=point + "m")
        except Exception:  # noqa: BLE001
            pass
        frappe.log_error(title="PARIS Audit Log: deferred row not recorded")


def selftest_flush(names, bad_index=None):
    """Bench-only CI helper (RA-9): queues one refusal row per name (names of any length) as a request would, one of them deliberately unwritable (an invalid sensitivity), and flushes
    them. Returns how many rows the batch had."""
    if getattr(frappe.local, "request", None) or getattr(frappe.local, "job", None):
        raise frappe.PermissionError("selftest_flush is for the bench console only")
    was = frappe.flags.in_test
    frappe.flags.in_test = True            # defer() queues in memory instead of enqueueing a job when there is no request
    try:
        for i, n in enumerate(names):
            defer("access_refused", "(method)", n, reason=f"selftest row {i}", branch="(audit selftest)", details={"i": i, "name_length": len(n)},
                  extra=dict(target_doctype="(method)", target_name=n, sensitivity="bogus" if i == bad_index else "sensitive", rule="AC-SELFTEST", outcome="refused", route="selftest"))
        flush_deferred()
    finally:
        frappe.flags.in_test = was
    return len(names)
