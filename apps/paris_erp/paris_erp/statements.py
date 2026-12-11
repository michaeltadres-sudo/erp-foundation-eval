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


def q_whatsapp(user=None, doctype=None):
    """Statement messages only for the chain-wide statement readers (the other messages keep branch.q_whatsapp)."""
    return "" if _chain_viewer(user) else "ifnull(`tabPARIS WhatsApp Message`.`paris_statement`, '') = ''"


def whatsapp_permission(doc, ptype=None, user=None, **kwargs):
    if not doc.get("paris_statement"):
        return True
    return _chain_viewer(user)


def _url_protected(url):
    url = cstr(url)
    if not url.startswith("/private/files/"):
        return False
    return bool(frappe.db.exists(STM, {"pdf": url}) or frappe.db.exists(PWA, {"paris_attachment": url})
                or frappe.db.exists("File", {"file_url": url, "attached_to_doctype": ["in", [STM, BATCH]]}))


def _file_kind(dt, name, url):
    """What a File row belongs to: a statement / a batch / a statement message / a statement PDF's url; None for any other file."""
    if dt in (STM, BATCH):
        return dt
    if dt == PWA and name and frappe.db.get_value(PWA, name, "paris_statement"):
        return PWA
    if _url_protected(url):
        return "url"
    return None


def q_file(user=None, doctype=None):
    """The PDFs of the statements and their messages are listed only for who may read them."""
    from paris_erp import branch as B

    user = user or frappe.session.user
    if _chain_viewer(user):
        return ""
    hidden = ("(ifnull(`tabFile`.`attached_to_doctype`, '') not in ('PARIS Customer Statement', 'PARIS Statement Batch') and not "
              "(`tabFile`.`attached_to_doctype` = 'PARIS WhatsApp Message' and `tabFile`.`attached_to_name` in "
              "(select m.name from `tabPARIS WhatsApp Message` m where ifnull(m.paris_statement, '') != '')))")
    if _viewer(user):
        br = B._in_list(_branches(user))
        if br:
            return (f"({hidden} or (`tabFile`.`attached_to_doctype` = 'PARIS Customer Statement' and `tabFile`.`attached_to_name` in "
                    f"(select s.name from `tabPARIS Customer Statement` s where s.branch in ({br}))))")
    return hidden


def file_permission(doc, ptype=None, user=None, **kwargs):
    kind = _file_kind(doc.get("attached_to_doctype"), doc.get("attached_to_name"), doc.get("file_url"))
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
    kinds = [_file_kind(doc.get("attached_to_doctype"), doc.get("attached_to_name"), doc.get("file_url"))]
    if method == "validate" and not doc.is_new():
        old = doc.get_doc_before_save()
        if old is not None:
            kinds.append(_file_kind(old.get("attached_to_doctype"), old.get("attached_to_name"), old.get("file_url")))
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
    if not refuse and path.startswith("/private/files/"):
        refuse = _url_protected(path.split("?")[0])
    if not refuse and isinstance(fd.get("file_url"), str):
        refuse = _url_protected(fd.get("file_url"))
    if not refuse and "File" in named:
        name = fd.get("name") or (path.rstrip("/").rsplit("/", 1)[-1] if path.startswith(("/api/resource/File/", "/api/v2/document/File/")) else None)
        if isinstance(name, str) and name:
            row = frappe.db.get_value("File", name, ["attached_to_doctype", "attached_to_name", "file_url"], as_dict=True)
            refuse = bool(row) and bool(_file_kind(row.attached_to_doctype, row.attached_to_name, row.file_url))
    if not refuse and PWA in named and isinstance(fd.get("name"), str):
        refuse = bool(frappe.db.get_value(PWA, fd.get("name"), "paris_statement"))
    if refuse:
        frappe.local.message_log = []
        frappe.throw(_("[COMPANY_FIGURES] The customer statements are for the designated owner account and the accountants only (D-036)."),
                     frappe.PermissionError, title=_("PARIS statements"))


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
    if path.startswith(("/api/", "/printview", "/app/", "/private/files/")) or fd.get("cmd"):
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
    """The customer's monthly statement flag (Default / Always / Never) is the owner's."""
    from paris_erp import access_control as AC
    from paris_erp import limits
    from paris_erp import owner_guard
    from paris_erp.owner import is_owner, owner_account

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
    if owner_account() and AC.mode() == "enforce" and not owner_guard._console() and not AC._owner_himself():
        AC._refuse_direct("AC-STEPUP", "change of a customer's monthly statement flag", why="owner session required")
    from paris_erp import audit_log

    audit_log.log("statement_customer_flag", "Customer", doc.name, reason=f"monthly statement: {old} -> {new}",
                    details={"before": {"paris_monthly_statement": old}, "after": {"paris_monthly_statement": new}})


# ---------------------------------------------------------------- the ledger
def _company(company=None):
    company = company or frappe.db.get_single_value("Global Defaults", "default_company")
    if not company:
        company = frappe.db.get_value("Company", {}, "name", order_by="creation asc")
    if not company or not frappe.db.exists("Company", company):
        frappe.throw(_("[BAD_PAYLOAD] No company for the statements."), frappe.ValidationError)
    return company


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
        source = f"PARIS plain page (HTML renderer unavailable: {type(exc).__name__})"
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
    company = _company(company)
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
    main = _save_file(pdf, f"statement-{stm.name}.pdf", STM, stm.name, "pdf")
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


@frappe.whitelist(methods=["POST"])
def approve_batch(batch, note=None):
    """The owner (or a person he granted STM-APPROVE, never for a batch he made himself) approves a Draft batch: every figure and PDF is checked
    again, then one PARIS WhatsApp Message per customer with a mobile number is queued (Pending; nothing is sent here)."""
    from paris_erp import audit_log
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
    row = frappe.db.get_value(BATCH, batch, ["status", "generated_by", "period_from", "period_to"], as_dict=True, for_update=True)
    if not row:
        frappe.throw(_("[BAD_PAYLOAD] No statement batch {0}.").format(batch), frappe.ValidationError)
    if not owner and same_user(row.generated_by, user):
        frappe.throw(_("[FOUR_EYES] {0}: the person who made a batch does not approve it (the owner may).").format(batch), frappe.PermissionError,
                     title=_("PARIS statements"))
    stms = frappe.get_all(STM, filters={"batch": batch}, fields=["name", "customer", "customer_name", "company", "period_from", "period_to", "pdf_file",
                                                                  "pdf_sha256", "figures_hash", "phone", "message_text"], order_by="name asc")
    checks, phone_moved = [], []
    if row.status == "Draft":
        for s in stms:
            _rows, fig, od = _compute(s.customer, s.company, s.period_from, s.period_to)
            checks.append({"name": s.name, "pdf_sha_now": _sha(_file_bytes(s.pdf_file)) if s.pdf_file else None, "pdf_sha_stored": s.pdf_sha256,
                           "hash_now": L.figures_hash(s.customer, s.period_from, s.period_to, fig, od, s.pdf_sha256), "hash_stored": s.figures_hash})
            if cstr(_phone(s.customer)) != cstr(s.phone):
                phone_moved.append(f"STALE:{s.name} (mobile number changed)")
    problems = L.approval_problems(row.status, checks) + phone_moved
    if problems:
        code = "NOT_DRAFT" if problems == ["NOT_DRAFT"] else ("STALE" if any(p.startswith("STALE") for p in problems) else "STATEMENT_CHANGED")
        frappe.throw(_("[{0}] {1} cannot be approved: {2}. Make a new batch.").format(code, batch, ", ".join(problems)[:600]), frappe.ValidationError,
                     title=_("PARIS statements"))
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
                f = _save_file(_file_bytes(s.pdf_file), f"statement-{s.name}.pdf", PWA, m.name, "paris_attachment")
                frappe.db.set_value(PWA, m.name, "paris_attachment", f.file_url, update_modified=False)
                msg = m.name
                queued.append(m.name)
            frappe.db.set_value(STM, s.name, {"status": "Approved", "whatsapp_message": msg}, update_modified=False)
        frappe.db.set_value(BATCH, batch, {"status": "Approved", "approved_by": user, "approved_on": now, "approval_note": cstr(note)[:1000] or None,
                                           "messages_queued": len(queued)}, update_modified=False)
    audit_log.log("statement_batch_approved", BATCH, batch, reason=cstr(note)[:140] or "statement batch approved",
                  details={"statements": len(stms), "messages_queued": queued, "without_phone": [s.customer for s in stms if not s.phone],
                           "period": [str(row.period_from), str(row.period_to)], "by_owner": bool(owner)})
    return {"batch": batch, "status": "Approved", "messages_queued": len(queued), "without_phone": len(stms) - len(queued)}


# ---------------------------------------------------------------- the schedule
def run_schedule(run_date=None):
    """The owner's day: a Draft batch of the period (once per period), the owner alerted; nothing is sent."""
    from paris_erp import clock

    d = getdate(run_date or clock.today())
    s = settings()
    if not L.should_run(d, s.day, s.enabled):
        return {"batch": None, "reason": "off" if not cint(s.enabled) else "not the statement day"}
    f, t = L.period_for(d, s.period)
    company = _company()
    if frappe.db.exists(BATCH, {"generated_via": "Scheduler", "period_from": f, "period_to": t, "company": company}):
        return {"batch": None, "reason": "already made for this period"}
    return build_batch(f, t, via="Scheduler", company=company, user="Administrator")


def scheduled():
    try:
        run_schedule()
        frappe.db.commit()  # nosemgrep: the scheduler's batch
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback()
        frappe.log_error(title="paris_erp monthly statements", message=cstr(exc)[:1000])
