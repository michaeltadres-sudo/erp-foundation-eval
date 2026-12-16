"""F11 MONTHLY STATEMENT FOR WHOLESALE CUSTOMERS (owner decision D-083), the Frappe side. The rules in pure Python are in statement_logic.py.

What it does
- On the owner's day of the month (PARIS Settings, owner only) the scheduler makes a DRAFT batch: one PARIS Customer Statement per chosen customer
  (the owner's wholesale customer group and its sub-groups, plus the customers he marks Always, minus those he marks Never), with the figures read by
  the server from the ledger (GL Entry: opening, invoices, returns, payments, adjustments, closing; Payment Ledger Entry: the overdue part) and an
  Arabic PDF (the PARIS summary page, then ERPNext's own Process Statement Of Accounts pages when ERPNext can make them), stored as a private File
  attached to that statement only. The owner is alerted (Notification Log + a PARIS WhatsApp Message to him, Pending, with no figure in it).
- Nothing reaches a customer before the owner approves the batch (STM-APPROVE: the owner only by default, with his own session / step-up).
  The approval checks every figure and every PDF again (a batch the ledger moved after is STALE: make a new one), then queues ONE PARIS WhatsApp
  Message per customer that has a mobile number: that customer's own number and his own PDF only, status Pending. Nothing is ever sent here.
- Statements, batches, their PDF files and their messages are written by this module only and never changed after (Administrator included); a new
  run makes a new batch and marks the older draft of the same period Superseded.
Who reads (D-097 actions, statement_logic.ACTIONS): STM-VIEW (accountants; a branch manager only the statements of customers sold in his branches
alone, never a batch, never a message); STM-GENERATE (accountants); STM-APPROVE (owner). D-036: a non-owner System Manager and Administrator (once an
owner is designated) see no statement, batch, PDF or statement message, at any route (refuse_request)."""
import hashlib
import io
from contextlib import contextmanager
from urllib.parse import unquote

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt, getdate, now_datetime

from paris_erp import statement_logic as L

STM = "PARIS Customer Statement"
BATCH = "PARIS Statement Batch"
PWA = "PARIS WhatsApp Message"
SETTINGS = "PARIS Settings"
REASON_FIELD = "limit_change_reason"
READ_TYPES = (None, "read", "select", "print", "email", "report", "export")
SYNC_LIMIT = 25                    # more customers than this: the batch is made by a background job
MAX_DAYS = 400                     # the longest period a statement covers
FLAG_REASON = "paris_statement_flag_reason"
LOCKED_MESSAGE_FIELDS = ("paris_statement", "paris_customer", "paris_attachment", "phone", "message", "status", "customer_name", "sales_invoice")


# ---------------------------------------------------------------- the server's own writes
@contextmanager
def _writing():
    """Only code inside this block writes statements, batches, their files and their messages (a request cannot set it)."""
    prev = getattr(frappe.local, "paris_statement_writing", 0) or 0
    frappe.local.paris_statement_writing = prev + 1
    try:
        yield
    finally:
        frappe.local.paris_statement_writing = prev


def _is_writing():
    return bool(getattr(frappe.local, "paris_statement_writing", 0))


def _skip():
    from paris_erp import limits

    return limits._skip()


def _locked(what):
    frappe.local.message_log = []
    frappe.throw(_("[STATEMENT_LOCKED] {0}: customer statements, their batches, PDF files and WhatsApp messages are written by the server only and "
                   "never changed afterwards. Make a new batch instead.").format(what), frappe.PermissionError, title=_("PARIS statements"))


def guard_record(doc, act):
    """Controller of PARIS Customer Statement and PARIS Statement Batch: insert / change only inside _writing(); delete and rename never."""
    if _skip():
        return
    if act in ("insert", "change") and _is_writing():
        return
    _locked(_("{0} {1}: {2}").format(doc.doctype, doc.name or _("(new)"), act))


# ---------------------------------------------------------------- who reads what
def _restricted(user):
    from paris_erp import branch as B

    return B.is_restricted(user)


def _viewer(user=None):
    """STM-VIEW granted (default roles or the owner's rule) and not D-036."""
    from paris_erp import blind
    from paris_erp import permission_rules as PR

    user = user or frappe.session.user
    if not user or user == "Guest" or blind.owner_only_figures(user):
        return False
    return PR.decide(user, "STM-VIEW", L.ACTIONS["STM-VIEW"]) == "Grant"


def _chain_viewer(user=None):
    user = user or frappe.session.user
    return _viewer(user) and not _restricted(user)


def _branches(user):
    from paris_erp import branch as B

    return B.user_branches(user)


def q_statement(user=None, doctype=None):
    from paris_erp import branch as B

    user = user or frappe.session.user
    if not _viewer(user):
        return "1=0"
    if not _restricted(user):
        return ""
    br = B._in_list(_branches(user))
    return f"`tabPARIS Customer Statement`.`branch` in ({br})" if br else "1=0"


def statement_permission(doc, ptype=None, user=None, **kwargs):
    user = user or frappe.session.user
    if ptype not in READ_TYPES or not _viewer(user):
        return False
    if not _restricted(user):
        return True
    br = doc.get("branch")
    return bool(br) and br in _branches(user)


def q_batch(user=None, doctype=None):
    return "" if _chain_viewer(user) else "1=0"


def batch_permission(doc, ptype=None, user=None, **kwargs):
    return ptype in READ_TYPES and _chain_viewer(user)


# Frappe 16.60 (frappe.permissions.has_controller_permissions) runs EVERY has_permission hook of a doctype and refuses at the first falsy answer:
# True means "no objection" (the next hook still runs), False refuses, and None REFUSES too. So each hook here answers an explicit True or False
# (review Fable F11, B1: checked against Frappe's code and by the runtime tests b1_*).
def q_whatsapp(user=None, doctype=None):
    """Statement messages only for the chain-wide statement readers (the other messages keep branch.q_whatsapp)."""
    return "" if _chain_viewer(user) else "ifnull(`tabPARIS WhatsApp Message`.`paris_statement`, '') = ''"


def whatsapp_permission(doc, ptype=None, user=None, **kwargs):
    """The one has_permission hook of PARIS WhatsApp Message: the branch rule first (paris_erp.branch.has_permission), then the statement rule
    (a statement message is for the chain-wide statement readers only)."""
    from paris_erp import branch as B

    user = user or frappe.session.user
    if not B.has_permission(doc, ptype=ptype, user=user):
        return False
    if doc.get("paris_statement") and not _chain_viewer(user):
        return False
    return True


def _url_protected(url):
    """Whether a file address or a file name points at a statement PDF (or a statement message's copy of it), however it is written: double
    slashes, "./" and "../", a query, %-encoding and upper case are resolved first and the file NAME is compared (review Fable F11, B2). Every
    statement PDF is stored as statement-STM-<n>-<random>.pdf; a name of that shape is protected whether or not it exists."""
    base = L.file_basename(url)
    if not base.endswith(".pdf"):
        return False
    if L.looks_like_statement_pdf(base):
        return True
    return bool(frappe.db.sql("""select 1 from `tabFile` f where lower(substring_index(f.file_url, '/', -1)) = %s
        and (f.attached_to_doctype in ('PARIS Customer Statement', 'PARIS Statement Batch') or (f.attached_to_doctype = 'PARIS WhatsApp Message'
             and f.attached_to_name in (select m.name from `tabPARIS WhatsApp Message` m where ifnull(m.paris_statement, '') != '')))
        limit 1""", (base,))
        or frappe.db.sql("select 1 from `tabPARIS Customer Statement` where lower(substring_index(pdf, '/', -1)) = %s limit 1", (base,)))


def _file_kind(dt, name, url, file_name=None):
    """What a File row belongs to: a statement / a batch / a statement message / a statement PDF's address or name; None for any other file."""
    if dt in (STM, BATCH):
        return dt
    if dt == PWA and name and frappe.db.get_value(PWA, name, "paris_statement"):
        return PWA
    if _url_protected(url) or _url_protected(file_name):
        return "url"
    return None


def q_file(user=None, doctype=None):
    """The PDFs of the statements and their messages are listed only for who may read them."""
    from paris_erp import branch as B

    user = user or frappe.session.user
    if _chain_viewer(user):
        return ""
    hidden = ("(ifnull(`tabFile`.`attached_to_doctype`, '') not in ('PARIS Customer Statement', 'PARIS Statement Batch') and not "
              "(ifnull(`tabFile`.`attached_to_doctype`, '') = 'PARIS WhatsApp Message' and ifnull(`tabFile`.`attached_to_name`, '') in "
              "(select m.name from `tabPARIS WhatsApp Message` m where ifnull(m.paris_statement, '') != '')))")
    # paris-lab merge: both sides with ifnull. Without it an UNATTACHED file (attached_to_* NULL) made "not (NULL and NULL)" = NULL, so this
    # condition hid every unattached file (an expense receipt being uploaded, say) from anyone who is not a chain-wide statement reader;
    # found by F12's positive control once F11's and F12's File conditions ran together.
    if _viewer(user):
        br = B._in_list(_branches(user))
        if br:
            return (f"({hidden} or (`tabFile`.`attached_to_doctype` = 'PARIS Customer Statement' and `tabFile`.`attached_to_name` in "
                    f"(select s.name from `tabPARIS Customer Statement` s where s.branch in ({br}))))")
    return hidden


def file_permission(doc, ptype=None, user=None, **kwargs):
    """No objection (True) for any other file: Frappe's own File rule (frappe.core.doctype.file.file.has_permission) runs after this hook."""
    kind = _file_kind(doc.get("attached_to_doctype"), doc.get("attached_to_name"), doc.get("file_url"), doc.get("file_name"))
    if not kind:
        return True
    user = user or frappe.session.user
    if _chain_viewer(user):
        return True
    if kind != STM or ptype not in READ_TYPES or not _viewer(user):
        return False
    br = frappe.db.get_value(STM, doc.get("attached_to_name"), "branch")
    return bool(br) and br in _branches(user)


# ---------------------------------------------------------------- nothing is written by hand
def guard_file(doc, method=None, *args, **kwargs):
    """A File of a statement, a batch or a statement message (or one carrying a statement PDF's url) is made, changed and deleted by this module only:
    no other file is attached to a statement message, no statement PDF is moved to another document."""
    if _skip() or _is_writing():
        return
    kinds = [_file_kind(doc.get("attached_to_doctype"), doc.get("attached_to_name"), doc.get("file_url"), doc.get("file_name"))]
    if method == "validate" and not doc.is_new():
        old = doc.get_doc_before_save()
        if old is not None:
            kinds.append(_file_kind(old.get("attached_to_doctype"), old.get("attached_to_name"), old.get("file_url"), old.get("file_name")))
    if any(kinds):
        _locked(_("File {0} ({1})").format(doc.name or doc.get("file_name") or "", method))


def guard_whatsapp(doc, method=None, *args, **kwargs):
    """A statement message is queued by the owner's approval only and never changed, re-pointed or deleted (Administrator included); an ordinary
    message never gets a statement's fields."""
    if _skip() or _is_writing():
        return
    if method == "before_insert" or doc.is_new():
        if doc.get("paris_statement") or doc.get("paris_customer") or doc.get("paris_attachment"):
            _locked(_("A statement message is queued by the owner's approval only"))
        return
    if method == "validate":
        old = doc.get_doc_before_save()
        if old is None:
            old = frappe._dict(frappe.db.get_value(PWA, doc.name, list(LOCKED_MESSAGE_FIELDS), as_dict=True) or {})
        if old.get("paris_statement"):
            if any(cstr(doc.get(f)) != cstr(old.get(f)) for f in LOCKED_MESSAGE_FIELDS):
                _locked(_("Statement message {0}").format(doc.name))
        elif doc.get("paris_statement") or doc.get("paris_customer") or doc.get("paris_attachment"):
            _locked(_("Message {0}: a statement cannot be attached to it").format(doc.name))
        return
    if doc.get("paris_statement") or frappe.db.get_value(PWA, doc.name, "paris_statement"):
        _locked(_("Statement message {0}: {1}").format(doc.name, method))


def guard_share(doc, method=None, *args, **kwargs):
    """DocShare: Frappe reads a share when the has_permission hooks refuse, so a share would open a statement past every rule here. A statement,
    a batch, a statement message and their PDF files are never shared (Administrator included)."""
    if _skip() or _is_writing():
        return
    dt, name = doc.get("share_doctype"), cstr(doc.get("share_name"))
    hit = dt in (STM, BATCH) or (dt == PWA and bool(name) and bool(frappe.db.get_value(PWA, name, "paris_statement")))
    if not hit and dt == "File" and name:
        row = frappe.db.get_value("File", name, ["attached_to_doctype", "attached_to_name", "file_url", "file_name"], as_dict=True)
        hit = bool(row) and bool(_file_kind(row.attached_to_doctype, row.attached_to_name, row.file_url, row.file_name))
    if hit:
        _locked(_("Sharing {0} {1}").format(dt, name))


# ---------------------------------------------------------------- D-036 at every route (Frappe skips has_permission hooks for Administrator)
def refuse_request(user, path, fd):
    from paris_erp import blind

    if not user or user == "Guest" or not blind.owner_only_figures(user):
        return
    fd = fd or {}
    path = cstr(path)
    named = blind._doctypes_named(fd) | {blind._doctype_of(path, fd)}
    if fd.get("parent") in (STM, BATCH):
        named.add(fd.get("parent"))
    refuse = bool(named & {STM, BATCH})
    if not refuse and L.norm_file_path(path).startswith(("/private/files/", "/files/")):
        refuse = _url_protected(path)
    for key in ("file_url", "file_name"):
        if not refuse and isinstance(fd.get(key), str):
            refuse = _url_protected(fd.get(key))
    if not refuse and "File" in named:
        name = fd.get("name") or _name_in_path(path, "File")
        if isinstance(name, str) and name:
            row = frappe.db.get_value("File", name, ["attached_to_doctype", "attached_to_name", "file_url", "file_name"], as_dict=True)
            refuse = bool(row) and bool(_file_kind(row.attached_to_doctype, row.attached_to_name, row.file_url, row.file_name))
    if not refuse and PWA in named:
        name = fd.get("name") or _name_in_path(path, PWA)          # by name in the form, or in the address (/api/resource/<doctype>/<name>)
        if isinstance(name, str) and name:
            refuse = bool(frappe.db.get_value(PWA, name, "paris_statement"))
    if refuse:
        frappe.local.message_log = []
        frappe.throw(_("[COMPANY_FIGURES] The customer statements are for the designated owner account and the accountants only (D-036)."),
                     frappe.PermissionError, title=_("PARIS statements"))


def _name_in_path(path, doctype):
    """The document name of a REST address of this doctype (/api/resource/, /api/v1/resource/, /api/v2/document/), %-encoding resolved."""
    from paris_erp import blind

    p = unquote(cstr(path)).split("?", 1)[0]
    for prefix in blind.RESOURCE_PREFIXES:
        head = f"{prefix}{doctype}/"
        if p.startswith(head):
            return p[len(head):].split("/", 1)[0] or None
    return None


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
    if L.norm_file_path(path).startswith(("/api/", "/printview", "/app/", "/private/files/", "/files/")) or fd.get("cmd"):
        refuse_request(user, path, fd)


def after_auth():
    """The same check once an API key / token request is authenticated (its before_request ran as Guest; see blind.after_auth)."""
    if not getattr(frappe.local, "request", None) or not frappe.get_request_header("Authorization"):
        return
    if frappe.session.user in ("", "Guest"):
        return
    before_request()


# ---------------------------------------------------------------- the owner's settings
def settings():
    from paris_erp import settings_read

    raw = {f: settings_read.raw(f) for f in L.SETTING_FIELDS}
    try:
        day = L.day_of_month(raw["statement_day"])
    except ValueError:
        day = L.DEFAULTS["statement_day"]
    try:
        period = L.period_kind(raw["statement_period"])
    except ValueError:
        period = L.DEFAULTS["statement_period"]
    return frappe._dict(enabled=L._setting("statements_enabled", raw["statements_enabled"]), day=day, period=period,
                        group=cstr(raw["statement_customer_group"]).strip() or None)


def validate_settings(doc, method=None):
    """The day, the period, the customer group and on / off are the owner's: his own session, a new reason, logged before and after."""
    from paris_erp import access_control as AC
    from paris_erp import limits
    from paris_erp import owner_guard
    from paris_erp import reason as RQ
    from paris_erp import settings_read
    from paris_erp.owner import is_owner, owner_account

    if _skip():
        return
    before = {f: settings_read.raw(f) for f in L.SETTING_FIELDS}
    changes = L.settings_changes(before, {f: doc.get(f) for f in L.SETTING_FIELDS})
    if not changes:
        return
    if not is_owner(frappe.session.user):
        limits._refuse_owner(_("Changing the monthly statement settings ({0})").format(", ".join(changes)))
    if owner_account() and AC.mode() == "enforce" and not owner_guard._console():
        if not AC._owner_himself():
            AC._refuse_direct("AC-STEPUP", "change of the monthly statement settings", why="owner session required")
        if AC._stepup_needed():
            AC._refuse_direct("AC-STEPUP", "change of the monthly statement settings", why="step-up required")
    try:
        L.day_of_month(doc.get("statement_day"))
        L.period_kind(doc.get("statement_period"))
    except ValueError as exc:
        frappe.throw(_("[BAD_PAYLOAD] Monthly statements: {0} (the day is 1 to {1}; the period is one of: {2}).").format(
            cstr(exc), L.MAX_DAY, ", ".join(L.PERIODS)), frappe.ValidationError, title=_("PARIS statements"))
    group = cstr(doc.get("statement_customer_group")).strip()
    if group and not frappe.db.exists("Customer Group", group):
        frappe.throw(_("[BAD_PAYLOAD] Customer group {0} does not exist.").format(group), frappe.ValidationError)
    reason = limits._fresh_reason(doc, REASON_FIELD, doc.get_doc_before_save())
    if not reason:
        frappe.throw(_("[LIMIT_REASON_REQUIRED] Changing the monthly statement settings is logged for the owner; write a new reason in the field {0}.").format(
            REASON_FIELD), frappe.ValidationError, title=_("PARIS statements"))
    RQ.check(reason, 10, _("Monthly statement settings"), SETTINGS, SETTINGS)
    doc.flags.paris_statement_settings = {"changes": changes, "reason": reason}


def on_update_settings(doc, method=None):
    from paris_erp import audit_log

    info = doc.flags.get("paris_statement_settings")
    doc.flags.paris_statement_settings = None
    if not info:
        return
    ch = info["changes"]
    audit_log.log("statement_settings_change", SETTINGS, SETTINGS, reason=info["reason"],
                  details={"fields": list(ch), "before": {f: v[0] for f, v in ch.items()}, "after": {f: v[1] for f, v in ch.items()}})


def validate_customer(doc, method=None):
    """The customer's monthly statement flag (Default / Always / Never) is the owner's: his own session and step-up code, a new reason, logged."""
    from paris_erp import limits
    from paris_erp.owner import is_owner

    if _skip() or not doc.meta.has_field("paris_monthly_statement"):
        return
    new = cstr(doc.get("paris_monthly_statement")) or "Default"
    if new not in L.FLAGS:
        frappe.throw(_("[BAD_PAYLOAD] The monthly statement flag is one of: {0}.").format(", ".join(L.FLAGS)), frappe.ValidationError)
    old = "Default" if doc.is_new() else (cstr(frappe.db.get_value("Customer", doc.name, "paris_monthly_statement")) or "Default")
    if new == old:
        return
    if not is_owner(frappe.session.user):
        limits._refuse_owner(_("Changing the monthly statement flag of customer {0}").format(doc.name))
    _owner_session_check("change of a customer's monthly statement flag")       # his own session, and his step-up code (as for the settings)
    from paris_erp import audit_log
    from paris_erp import reason as RQ

    reason = limits._fresh_reason(doc, FLAG_REASON, None if doc.is_new() else doc.get_doc_before_save())
    if not reason:
        frappe.throw(_("[REASON_REQUIRED] Changing the monthly statement of customer {0} is logged for the owner; write a new reason in the field "
                       "{1}.").format(doc.name, FLAG_REASON), frappe.ValidationError, title=_("PARIS statements"))
    RQ.check(reason, 10, _("Monthly statement flag"), "Customer", doc.name)
    audit_log.log("statement_customer_flag", "Customer", doc.name, reason=reason,
                  details={"before": {"paris_monthly_statement": old}, "after": {"paris_monthly_statement": new}})


# ---------------------------------------------------------------- the ledger
def _company(company=None):
    company = company or frappe.db.get_single_value("Global Defaults", "default_company")
    if not company:
        company = frappe.db.get_value("Company", {}, "name", order_by="creation asc")
    name = frappe.db.get_value("Company", company, "name") if company else None
    if not name:
        frappe.throw(_("[BAD_PAYLOAD] No company for the statements."), frappe.ValidationError)
    return name


def _company_for_user(company=None):
    """generate_batch: the default company, or a company the user may act for (his User Permissions on Company); the owner acts for every company."""
    from paris_erp.owner import is_owner

    default = _company()
    if not cstr(company).strip():
        return default
    user = frappe.session.user
    allowed = frappe.get_all("User Permission", filters={"user": user, "allow": "Company"}, pluck="for_value")
    if not L.company_allowed(company, default, allowed, is_owner(user)):
        frappe.throw(_("[NOT_YOUR_COMPANY] {0}: you may make statements for the default company or a company you are allowed (User Permission) only.").format(
            cstr(company)[:140]), frappe.PermissionError, title=_("PARIS statements"))
    return _company(company)


def _companies():
    """The scheduler covers every company (the statements are on or off for the whole chain): the default company first."""
    default = _company()
    return [default] + [c for c in frappe.get_all("Company", pluck="name", order_by="name asc") if c != default]


def _gl_rows(customer, company, to_date):
    rows = frappe.get_all("GL Entry", filters={"party_type": "Customer", "party": customer, "company": company, "is_cancelled": 0,
                                               "posting_date": ["<=", to_date]},
                          fields=["posting_date", "voucher_type", "voucher_no", "debit", "credit"], order_by="posting_date asc, creation asc")
    si = sorted({r.voucher_no for r in rows if r.voucher_type == "Sales Invoice"})
    returns = set(frappe.get_all("Sales Invoice", filters={"name": ["in", si], "is_return": 1}, pluck="name")) if si else set()
    for r in rows:
        r["is_return"] = 1 if r.voucher_type == "Sales Invoice" and r.voucher_no in returns else 0
    return rows


def _open_items(customer, company, as_of):
    ple = frappe.get_all("Payment Ledger Entry", filters={"party_type": "Customer", "party": customer, "company": company, "delinked": 0,
                                                          "posting_date": ["<=", as_of]},
                         fields=["against_voucher_type", "against_voucher_no", "amount", "posting_date"])
    groups = {}
    for p in ple:
        key = (p.against_voucher_type, p.against_voucher_no)
        g = groups.setdefault(key, {"amount": 0.0, "first": p.posting_date})
        g["amount"] += flt(p.amount)
        g["first"] = min(getdate(g["first"]), getdate(p.posting_date))
    sis = [n for (t, n) in groups if t == "Sales Invoice"]
    due = {r.name: r.due_date for r in frappe.get_all("Sales Invoice", filters={"name": ["in", sis]}, fields=["name", "due_date"])} if sis else {}
    items = []
    for (t, n), g in groups.items():
        d = (due.get(n) or g["first"]) if t == "Sales Invoice" else g["first"]
        items.append({"voucher_no": n, "due_date": d, "outstanding": round(g["amount"], 2)})
    return items


def _phone(customer):
    v = frappe.db.get_value("Customer", customer, ["paris_mobile", "mobile_no"], as_dict=True) if frappe.get_meta("Customer").has_field("paris_mobile") \
        else frappe.db.get_value("Customer", customer, ["mobile_no"], as_dict=True)
    v = v or {}
    return L.clean_phone(v.get("paris_mobile")) or L.clean_phone(v.get("mobile_no"))


def _branch_of_customer(customer, company):
    from paris_erp import branch as B

    profiles = frappe.get_all("Sales Invoice", filters={"customer": customer, "company": company, "docstatus": 1}, pluck="pos_profile", distinct=True)
    return L.branch_of([B.branch_of_profile(p) for p in profiles])


def _compute(customer, company, period_from, period_to):
    rows = _gl_rows(customer, company, period_to)
    fig = L.figures(rows, period_from, period_to)
    od = L.overdue(_open_items(customer, company, period_to), period_to, fig["closing"])
    return rows, fig, od


def _chosen_customers(s):
    members = set()
    if s.group and frappe.db.exists("Customer Group", s.group):
        lft, rgt = frappe.db.get_value("Customer Group", s.group, ["lft", "rgt"])
        members = set(frappe.get_all("Customer Group", filters={"lft": [">=", lft], "rgt": ["<=", rgt]}, pluck="name"))
    fields = ["name", "customer_group", "disabled", "paris_monthly_statement as flag"]
    rows = frappe.get_all("Customer", filters={"paris_monthly_statement": "Always"}, fields=fields)
    if members:
        rows += frappe.get_all("Customer", filters={"customer_group": ["in", sorted(members)]}, fields=fields)
    return L.select_customers({r.name: r for r in rows}.values(), members)


# ---------------------------------------------------------------- the PDF
def _pdf_escape(t):
    return t.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _minimal_pdf(text_lines):
    """A one-page PDF in plain Latin text, only when the HTML renderer (wkhtmltopdf) is not available."""
    safe = [cstr(t).encode("latin-1", "replace").decode("latin-1")[:110] for t in text_lines][:55]
    stream = ("BT /F1 10 Tf 40 800 Td 13 TL\n" + "\n".join(f"({_pdf_escape(t)}) Tj T*" for t in safe) + "\nET").encode("latin-1")
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
            b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offs)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return out


def _rollback_to(savepoint):
    try:
        frappe.db.rollback(save_point=savepoint)
    except Exception:  # noqa: BLE001
        pass            # ERPNext committed inside (no savepoint left): nothing of ours is undone


def _psoa_pdf(customer, customer_name, company, period_from, period_to):
    """ERPNext's own statement of account (Process Statement Of Accounts, General Ledger) for one customer, unsaved; None when ERPNext cannot make it."""
    try:
        from erpnext.accounts.doctype.process_statement_of_accounts import process_statement_of_accounts as P
    except ImportError:
        return None, "ERPNext statement module missing"
    n_msgs = len(getattr(frappe.local, "message_log", None) or [])
    frappe.db.savepoint("paris_stm_psoa")
    try:
        doc = frappe.new_doc("Process Statement Of Accounts")
        doc.update({"company": company, "report": "General Ledger", "from_date": period_from, "to_date": period_to, "posting_date": period_to,
                    "group_by": "Group by Voucher (Consolidated)", "orientation": "Portrait", "include_ageing": 0,
                    "currency": frappe.get_cached_value("Company", company, "default_currency")})
        doc.append("customers", {"customer": customer, "customer_name": customer_name})
        out = P.get_report_pdf(doc, consolidated=False)
        if isinstance(out, dict):
            out = out.get(customer)
        _rollback_to("paris_stm_psoa")
        if isinstance(out, (bytes, bytearray)) and bytes(out[:4]) == b"%PDF":
            return bytes(out), None
        return None, "no ERPNext pages for this customer"
    except Exception as exc:  # noqa: BLE001
        _rollback_to("paris_stm_psoa")
        if getattr(frappe.local, "message_log", None):
            frappe.local.message_log = frappe.local.message_log[:n_msgs]
        return None, f"ERPNext pages unavailable ({type(exc).__name__}: {cstr(exc)[:70]})"


def _render_pdf(ctx):
    html = L.render_html(ctx)
    try:
        from frappe.utils.pdf import get_pdf

        main = get_pdf(html, {"orientation": "Portrait", "page-size": "A4"})
        source = "PARIS summary"
    except Exception as exc:  # noqa: BLE001
        f = ctx["figures"]
        main = _minimal_pdf([f"PARIS statement of account - {ctx['customer']}", f"Company: {ctx['company']}",
                             f"Period: {ctx['period_from']} to {ctx['period_to']}  Currency: {ctx.get('currency') or ''}"]
                            + [f"{k}: {flt(f[k]):,.2f}" for k in L.FIGURES] + [f"overdue: {flt(ctx['overdue']):,.2f}"]
                            + [f"{ln['posting_date']} {ln['voucher_type']} {ln['voucher_no']} D {ln['debit']:,.2f} C {ln['credit']:,.2f} = {ln['balance']:,.2f}"
                               for ln in ctx.get("lines") or []])
        source = f"{L.FALLBACK_SOURCE} (HTML renderer unavailable: {type(exc).__name__})"
    detail, why = _psoa_pdf(ctx["customer"], ctx["customer_name"], ctx["company"], ctx["period_from"], ctx["period_to"])
    if detail:
        try:
            from pypdf import PdfReader, PdfWriter

            w = PdfWriter()
            for part in (main, detail):
                for page in PdfReader(io.BytesIO(part)).pages:
                    w.add_page(page)
            buf = io.BytesIO()
            w.write(buf)
            return buf.getvalue(), f"{source} + ERPNext Process Statement Of Accounts"
        except Exception as exc:  # noqa: BLE001
            why = f"pages not merged ({type(exc).__name__})"
    return main, f"{source} only; {why}"[:140]


def _save_file(content, file_name, dt, name, field=None):
    """A private File of a statement / a statement message, plus a second row with the same url (Frappe deletes a file on disk only when no other
    row uses it: a refused delete must not lose the PDF). Owned by Administrator: being the generator gives no read right."""
    rows = []
    for i in range(2):
        d = {"doctype": "File", "is_private": 1, "attached_to_doctype": dt, "attached_to_name": name}
        if i == 0:
            d.update({"file_name": file_name, "content": content, "attached_to_field": field})
        else:
            d.update({"file_name": file_name, "file_url": rows[0].file_url})
        f = frappe.get_doc(d)
        f.flags.ignore_permissions = True
        f.insert()
        frappe.db.set_value("File", f.name, "owner", "Administrator", update_modified=False)
        rows.append(f)
    return rows[0]


def _file_bytes(file_name):
    try:
        return frappe.get_doc("File", file_name).get_content()
    except Exception:  # noqa: BLE001
        return None


def _sha(b):
    if isinstance(b, str):
        b = b.encode()
    return hashlib.sha256(b).hexdigest() if b else None


# ---------------------------------------------------------------- making a batch
def _require(action, what, reference=None):
    from paris_erp import permission_rules as PR

    PR.require(action, L.ACTIONS[action], what, reference=reference)


def _chain_wide_only(what):
    from paris_erp import blind

    user = frappe.session.user
    if _restricted(user):
        frappe.throw(_("[NOT_YOUR_BRANCH] {0}: the statements cover every branch; a branch account cannot do this.").format(what),
                     frappe.PermissionError, title=_("PARIS statements"))
    if blind.owner_only_figures(user):
        blind._closed(what)


def _period(period_from, period_to):
    try:
        f, t = getdate(period_from), getdate(period_to)
    except Exception:  # noqa: BLE001
        f = t = None
    if not f or not t or f > t or (t - f).days > MAX_DAYS:
        frappe.throw(_("[BAD_PAYLOAD] The period is two dates, from before to, at most {0} days.").format(MAX_DAYS), frappe.ValidationError)
    return f, t


@frappe.whitelist(methods=["POST"])
def generate_batch(period_from=None, period_to=None, company=None):
    """Make a Draft batch for the period (accountants: STM-GENERATE). Nothing is queued to a customer before the owner approves it."""
    _require("STM-GENERATE", _("make the customer statements"))
    _chain_wide_only(_("customer statements"))
    frappe.has_permission(STM, "read", throw=True)
    f, t = _period(period_from, period_to)
    company = _company_for_user(company)
    n = len(_chosen_customers(settings()))
    if n > SYNC_LIMIT:
        frappe.enqueue("paris_erp.statements.build_batch", queue="long", timeout=3600, period_from=str(f), period_to=str(t), via="Manual",
                       company=company, user=frappe.session.user)
        return {"batch": None, "queued": True, "customers": n}
    out = build_batch(f, t, via="Manual", company=company, user=frappe.session.user)
    frappe.db.commit()  # nosemgrep: the batch, its statements and their PDF files on disk are one unit (a later error must not leave files without rows)
    return out


def build_batch(period_from, period_to, via="Manual", company=None, user=None):
    """Not a route: generate_batch (checked) and the scheduler call it."""
    from paris_erp import audit_log

    f, t = _period(period_from, period_to)
    company = _company(company)
    user = user or frappe.session.user
    currency = frappe.get_cached_value("Company", company, "default_currency")
    todo = []
    for c in _chosen_customers(settings()):
        rows, fig, od = _compute(c, company, f, t)
        if L.worth_statement(fig):
            todo.append((c, rows, fig, od))
    if not todo:
        return {"batch": None, "statements": 0, "reason": "no customer with a balance or a movement"}
    now = now_datetime()
    with _writing():
        batch = frappe.get_doc({"doctype": BATCH, "status": "Draft", "period_from": f, "period_to": t, "company": company, "generated_via": via,
                                "generated_by": user, "generated_on": now, "statements_count": len(todo)})
        batch.flags.ignore_permissions = True
        batch.insert()
        older = frappe.get_all(BATCH, filters={"status": "Draft", "period_from": f, "period_to": t, "company": company, "name": ["!=", batch.name]},
                               pluck="name")
        for o in older:
            frappe.db.set_value(BATCH, o, {"status": "Superseded", "superseded_by": batch.name, "superseded_on": now}, update_modified=False)
            frappe.db.sql("update `tabPARIS Customer Statement` set status = 'Superseded' where batch = %s and status = 'Draft'", (o,))
        for c, rows, fig, od in todo:
            _make_statement(batch, c, rows, fig, od, company, currency, f, t, now)
    audit_log.log("statement_batch_generated", BATCH, batch.name, reason=f"{via}: {len(todo)} statements {f} to {t}",
                  details={"period": [str(f), str(t)], "company": company, "statements": len(todo), "superseded": older, "by": user})
    owner_message = _alert_owner(batch.name, len(todo), f, t, via)
    return {"batch": batch.name, "statements": len(todo), "superseded": older, "owner_message": owner_message}


def _make_statement(batch, customer, rows, fig, od, company, currency, f, t, now):
    cname = frappe.db.get_value("Customer", customer, "customer_name") or customer
    phone = _phone(customer)
    stm = frappe.get_doc({"doctype": STM, "batch": batch.name, "customer": customer, "customer_name": cname, "status": "Draft",
                         "branch": _branch_of_customer(customer, company), "company": company, "currency": currency, "period_from": f, "period_to": t,
                         "opening_balance": fig["opening"], "invoices": fig["invoices"], "returns": fig["returns"], "payments": fig["payments"],
                         "adjustments": fig["adjustments"], "closing_balance": fig["closing"], "overdue_amount": od, "phone": phone,
                         "message_text": L.message_text(cname, f, t)})
    stm.flags.ignore_permissions = True
    stm.insert()
    ctx = {"customer": customer, "customer_name": cname, "company": company, "currency": currency, "period_from": f, "period_to": t, "figures": fig,
           "overdue": od, "lines": L.lines(rows, f, t, fig["opening"]), "generated_on": str(now)[:16]}
    pdf, source = _render_pdf(ctx)
    main = _save_file(pdf, L.pdf_file_name(stm.name), STM, stm.name, "pdf")
    sha = _sha(pdf)
    frappe.db.set_value(STM, stm.name, {"pdf": main.file_url, "pdf_file": main.name, "pdf_sha256": sha, "detail_source": source,
                                        "figures_hash": L.figures_hash(customer, f, t, fig, od, sha)}, update_modified=False)
    return stm.name


def _owner_user():
    from paris_erp.owner import owner_account

    u = owner_account()
    return u if u and frappe.db.exists("User", u) else "Administrator"


def _alert_owner(batch, count, f, t, via):
    """The owner's alert: in the app, and a WhatsApp message to him (Pending, never sent here; no customer and no figure in it)."""
    owner_user = _owner_user()
    text = (f"PARIS: كشوف حساب عملاء الجملة جاهزة للمراجعة - الدفعة {batch} ({count} عميل) عن الفترة من {f} إلى {t}. "
            "لن يُرسل شيء قبل اعتمادك.")
    try:
        frappe.db.savepoint("paris_stm_alert")
        n = frappe.get_doc({"doctype": "Notification Log", "for_user": owner_user, "type": "Alert", "document_type": BATCH, "document_name": batch,
                            "subject": frappe.utils.escape_html(f"PARIS statements {batch}: {count} ready for your approval")[:140],
                            "email_content": frappe.utils.escape_html(text)})
        n.flags.ignore_permissions = True
        n.insert()
        phone = cstr(frappe.db.get_value("User", owner_user, "mobile_no") or frappe.db.get_value("User", owner_user, "phone") or "")
        m = frappe.get_doc({"doctype": PWA, "status": "Pending", "phone": phone or "(no phone on file)", "customer_name": owner_user, "message": text[:1000]})
        m.flags.ignore_permissions = m.flags.ignore_mandatory = m.flags.ignore_links = True
        m.insert()
        return m.name
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback(save_point="paris_stm_alert")
        frappe.log_error(title="paris_erp statement alert", message=cstr(exc)[:300])
        return None


# ---------------------------------------------------------------- the owner's approval
def _owner_session_check(action):
    from paris_erp import access_control as AC
    from paris_erp import owner_guard
    from paris_erp.owner import owner_account

    if owner_account() and AC.mode() == "enforce" and not owner_guard._console():
        if not AC._owner_himself():
            AC._refuse_direct("AC-STEPUP", action, why="owner session required")
        if AC._stepup_needed():
            AC._refuse_direct("AC-STEPUP", action, why="step-up required")


STM_FIELDS = ["name", "customer", "customer_name", "company", "period_from", "period_to", "pdf_file", "pdf_sha256", "figures_hash", "phone",
              "message_text", "detail_source", "closing_balance", "overdue_amount"]


def _customer_rows(stms):
    """Each customer of the batch as he is NOW: disabled, his flag, his mobile number then and now, and whether his PDF can show his name."""
    out = []
    for s in stms:
        c = frappe.db.get_value("Customer", s.customer, ["disabled", "paris_monthly_statement"], as_dict=True)
        out.append({"name": s.name, "customer": s.customer, "customer_name": s.customer_name, "disabled": cint(c.disabled) if c else 1,
                    "flag": (c.paris_monthly_statement if c else None) or "Default", "phone_then": cstr(s.phone), "phone_now": cstr(_phone(s.customer)),
                    "pdf_arabic": L.pdf_unreadable(s.detail_source, [s.customer_name, s.customer, s.company])})
    return out


def _approval_problems(row, batch, stms, recompute=True):
    """Everything that stops an approval: not a draft; another approved batch of the same company and period; a figure or a PDF that moved; a
    customer disabled, marked Never or whose mobile number changed since the batch was made; a name the plain fallback PDF cannot show."""
    if row.status != "Draft":
        return ["NOT_DRAFT"], []
    problems = [f"DUPLICATE:{d}" for d in frappe.get_all(BATCH, filters={"status": "Approved", "company": row.company, "period_from": row.period_from,
                                                                          "period_to": row.period_to, "name": ["!=", batch]}, pluck="name")]
    if recompute:
        checks = []
        for s in stms:
            _rows, fig, od = _compute(s.customer, s.company, s.period_from, s.period_to)
            checks.append({"name": s.name, "pdf_sha_now": _sha(_file_bytes(s.pdf_file)) if s.pdf_file else None, "pdf_sha_stored": s.pdf_sha256,
                           "hash_now": L.figures_hash(s.customer, s.period_from, s.period_to, fig, od, s.pdf_sha256), "hash_stored": s.figures_hash})
        problems += L.approval_problems(row.status, checks)
    cust = _customer_rows(stms)
    problems += L.customer_problems(cust) + [f"PDF_ARABIC:{c['name']}" for c in cust if c["pdf_arabic"]]
    return problems, cust


@frappe.whitelist(methods=["GET", "POST"])
def approval_preview(batch):
    """What the approver sees before he approves: each customer, his closing balance, his mobile number at generation and now (a changed number is
    marked), and what would stop the approval. Reads only; the approval checks everything again."""
    batch = cstr(batch)
    _chain_wide_only(_("customer statements"))
    frappe.has_permission(BATCH, "read", doc=batch, throw=True)
    row = frappe.db.get_value(BATCH, batch, ["status", "company", "period_from", "period_to"], as_dict=True)
    if not row:
        frappe.throw(_("[BAD_PAYLOAD] No statement batch {0}.").format(batch), frappe.ValidationError)
    stms = frappe.get_all(STM, filters={"batch": batch}, fields=STM_FIELDS, order_by="name asc")
    problems, cust = _approval_problems(row, batch, stms, recompute=False)
    by = {s.name: s for s in stms}
    return {"batch": batch, "status": row.status, "problems": problems, "code": L.approval_code(problems) if problems else None,
            "rows": [{"statement": c["name"], "customer": c["customer"], "customer_name": c["customer_name"],
                      "closing_balance": flt(by[c["name"]].closing_balance), "overdue_amount": flt(by[c["name"]].overdue_amount),
                      "phone_at_generation": c["phone_then"] or None, "phone_now": c["phone_now"] or None,
                      "phone_changed": c["phone_then"] != c["phone_now"], "disabled": bool(c["disabled"]), "never": c["flag"] == "Never",
                      "pdf_arabic": bool(c["pdf_arabic"])} for c in cust]}


@frappe.whitelist(methods=["POST"])
def approve_batch(batch, note=None):
    """The owner (or a person he granted STM-APPROVE, never for a batch he made himself, always with a new reason) approves a Draft batch: every
    figure, PDF and customer is checked again, then one PARIS WhatsApp Message per customer with a mobile number is queued (Pending; nothing is
    sent here)."""
    from paris_erp import audit_log
    from paris_erp import reason as RQ
    from paris_erp.owner import is_owner, same_user

    batch = cstr(batch)
    _require("STM-APPROVE", _("approve the statement batch {0}").format(batch), reference=(BATCH, batch))
    _chain_wide_only(_("customer statements"))
    user = frappe.session.user
    owner = is_owner(user)
    if owner:
        _owner_session_check(f"approval of the statement batch {batch}")
    elif not _viewer(user):
        frappe.throw(_("[NOT_ALLOWED] Approving statements needs the right to read them (STM-VIEW)."), frappe.PermissionError)
    frappe.has_permission(BATCH, "read", doc=batch, throw=True)
    row = frappe.db.get_value(BATCH, batch, ["status", "generated_by", "company", "period_from", "period_to"], as_dict=True, for_update=True)
    if not row:
        frappe.throw(_("[BAD_PAYLOAD] No statement batch {0}.").format(batch), frappe.ValidationError)
    if not owner and same_user(row.generated_by, user):
        frappe.throw(_("[FOUR_EYES] {0}: the person who made a batch does not approve it (the owner may).").format(batch), frappe.PermissionError,
                     title=_("PARIS statements"))
    note = cstr(note).strip()
    if not owner:            # a person the owner granted: a real reason, new (not one he already gave today for another document), logged
        RQ.check(note, 10, _("Approval of the statement batch {0}").format(batch), BATCH, batch)
    stms = frappe.get_all(STM, filters={"batch": batch}, fields=STM_FIELDS, order_by="name asc")
    problems, _cust = _approval_problems(row, batch, stms)
    if problems:
        frappe.throw(_("[{0}] {1} cannot be approved: {2}. Fix the customer or make a new batch.").format(
            L.approval_code(problems), batch, ", ".join(problems)[:600]), frappe.ValidationError, title=_("PARIS statements"))
    queued = []
    now = now_datetime()
    with _writing():
        for s in stms:
            msg = None
            if s.phone:
                m = frappe.get_doc({"doctype": PWA, "status": "Pending", "phone": s.phone, "customer_name": s.customer_name, "message": s.message_text,
                                    "paris_statement": s.name, "paris_customer": s.customer})
                m.flags.ignore_permissions = m.flags.ignore_mandatory = True
                m.insert()
                f = _save_file(_file_bytes(s.pdf_file), L.pdf_file_name(s.name), PWA, m.name, "paris_attachment")
                frappe.db.set_value(PWA, m.name, "paris_attachment", f.file_url, update_modified=False)
                msg = m.name
                queued.append(m.name)
            frappe.db.set_value(STM, s.name, {"status": "Approved", "whatsapp_message": msg}, update_modified=False)
        frappe.db.set_value(BATCH, batch, {"status": "Approved", "approved_by": user, "approved_on": now, "approval_note": note[:1000] or None,
                                           "messages_queued": len(queued)}, update_modified=False)
    audit_log.log("statement_batch_approved", BATCH, batch, reason=note[:140] or "statement batch approved",
                  details={"statements": len(stms), "messages_queued": queued, "without_phone": [s.customer for s in stms if not s.phone],
                           "period": [str(row.period_from), str(row.period_to)], "by_owner": bool(owner)})
    return {"batch": batch, "status": "Approved", "messages_queued": len(queued), "without_phone": len(stms) - len(queued)}


# ---------------------------------------------------------------- the schedule
def run_schedule(run_date=None):
    """The owner's day: a Draft batch of the period (once per period), the owner alerted; nothing is sent."""
    from paris_erp import clock

    d = getdate(run_date or clock.today())
    s = settings()
    day = L.schedule_date(d, s.day, s.enabled)
    if not day:
        return {"batch": None, "reason": "off" if not cint(s.enabled) else "the statement day has not come yet this month"}
    f, t = L.period_for(day, s.period)          # the period of the owner's day, also when a missed day is caught up later in the month
    out = {"batch": None, "reason": "already made for this period", "period": [str(f), str(t)], "batches": []}
    for company in _companies():
        if frappe.db.exists(BATCH, {"period_from": f, "period_to": t, "company": company, "status": ["in", ["Draft", "Approved"]]}):
            continue
        frappe.db.savepoint("paris_stm_schedule")
        try:
            r = build_batch(f, t, via="Scheduler", company=company, user="Administrator")
        except Exception as exc:  # noqa: BLE001  (one company's failure does not stop the others; the owner sees it in the error log)
            frappe.db.rollback(save_point="paris_stm_schedule")
            frappe.log_error(title="paris_erp monthly statements", message=f"{company}: {cstr(exc)[:900]}")
            continue
        if r.get("batch"):
            out["batches"].append(r["batch"])
            if not out["batch"]:
                out.update(r)
                out.pop("reason", None)
        elif not out["batch"]:
            out["reason"] = r.get("reason")
    return out


def scheduled():
    try:
        run_schedule()
        frappe.db.commit()  # nosemgrep: the scheduler's batch
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback()
        frappe.log_error(title="paris_erp monthly statements", message=cstr(exc)[:1000])
