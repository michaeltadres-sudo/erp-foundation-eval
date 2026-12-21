"""F14 SEASON-END SETTLEMENT PACK PER SUPPLIER (owner decision D-083), the Frappe side. Every rule and figure is in season_pack_logic.py
(pure, tested); this module reads the ledgers, keeps the pack record and its two private files, and decides who sees what.

What it does
- generate_pack(supplier, season, company): reads, as of today, the supplier's submitted Purchase Receipts / Purchase Invoices (and their
  returns) of that company, the PARIS Lot Ledger replay of the Stock Ledger (supplier_claim.build, the SUP-PL FIFO lots: sold, remaining stock
  at FIFO cost, claim lines), the supplier's GL Entry rows (payments in the window, the open party balance) and makes ONE PARIS Season Pack
  record (status Draft) with the figures, the proposal P = B + U - A - K, the controls, a hash of the figures, an Arabic PDF and an Excel file
  (CSV when openpyxl is missing) stored as private Files with a random token in their names.
- Read-only for the books: no GL Entry, Stock Ledger Entry, Payment Entry or Journal Entry is made; nothing is sent; no WhatsApp message.
- approve_pack(name, pack_hash): the owner marks the pack Approved when the figures he saw are still the ledgers' figures (same hash, and a
  recomputation gives it again); a pack approved, or one the ledgers moved under, is refused (SPK_DONE / SPK_STALE). Approval posts nothing.
- The pack record and its files are written by this module only (insert, the file links, the approval) and never changed, deleted, renamed
  or shared afterwards, Administrator included (guard_record, guard_file, guard_share, the route guard for file deletes).
Who (D-097, season_pack_logic.ACTIONS): SPK-VIEW, SPK-GENERATE, SPK-APPROVE, the owner only by default; the owner may Grant / Ask / Block a
person. Fixed (not configurable): Guest nothing; D-036 (an owner designated: Administrator and a non-owner System Manager who is no accountant)
[COMPANY_FIGURES]; a branch-scoped account (cashier, branch manager, any account that is not chain-wide) [NOT_ALLOWED] even with a Grant:
the pack covers every branch and the purchase costs; a person without PUR-VIEW (cost_guard.sees_cost) [PURCHASE_COST]. SPK-SETTINGS (the
three terms of the proposal) is the owner's alone: validate_settings."""
import hashlib
import io
import json
import secrets
from contextlib import contextmanager
from urllib.parse import unquote

import frappe
from frappe import _
from frappe.utils import cint, cstr, getdate, now_datetime, nowdate

from paris_erp import season_pack_logic as L

PACK = L.PACK
SEASON = "PARIS Season"
READ_TYPES = (None, "read", "select", "print", "email", "report", "export")
GENERATED_EVENT = "season_pack_generated"
APPROVED_EVENT = "season_pack_approved"
TITLE = "PARIS season pack"


# ---------------------------------------------------------------- the server's own writes
@contextmanager
def _writing():
    """Only code inside this block writes a pack and its files (a request cannot set it)."""
    prev = getattr(frappe.local, "paris_season_pack_writing", 0) or 0
    frappe.local.paris_season_pack_writing = prev + 1
    try:
        yield
    finally:
        frappe.local.paris_season_pack_writing = prev


def _is_writing():
    return bool(getattr(frappe.local, "paris_season_pack_writing", 0))


def _skip():
    from paris_erp import limits

    return limits._skip()


def _locked(what):
    frappe.local.message_log = []
    frappe.throw(_("[SPK_LOCKED] {0}: a season pack and its files are written by the server only and never changed, deleted or shared "
                   "afterwards. Make a new pack instead.").format(what), frappe.PermissionError, title=_(TITLE))


def guard_record(doc, act):
    """Controller of PARIS Season Pack: insert / change only inside _writing() (an approved pack never changes); delete and rename never."""
    if _skip() and act in ("insert", "change"):
        return
    if act in ("insert", "change") and _is_writing():
        if act == "change" and not doc.is_new():
            old = frappe.db.get_value(PACK, doc.name, "status")
            if old == "Approved":
                _locked(_("{0} {1}: approved").format(PACK, doc.name))
        return
    _locked(_("{0} {1}: {2}").format(PACK, doc.name or _("(new)"), act))


# ---------------------------------------------------------------- who
def _is_owner(user):
    from paris_erp.owner import is_owner

    return bool(is_owner(user))


def _fixed(user):
    """The fixed refusal of a user (not configurable), or None."""
    from paris_erp import blind
    from paris_erp import branch as B
    from paris_erp import cost_guard

    if not user or user == "Guest":
        return "NOT_ALLOWED"
    if blind.owner_only_figures(user):
        return "COMPANY_FIGURES"
    if _is_owner(user):
        return None
    if B.is_restricted(user):
        return "NOT_YOUR_BRANCH"
    if not cost_guard.sees_cost(user):
        return "PURCHASE_COST"
    return None


_ANY = object()


def _user_companies(user):
    """The companies a non-owner may see packs of: the default company and his Company User Permissions (review 11 Dec, should-fix 4)."""
    out = []
    try:
        out.append(_company())
    except frappe.ValidationError:
        pass
    out += frappe.get_all("User Permission", filters={"user": user, "allow": "Company"}, pluck="for_value")
    return sorted({c for c in out if c})


def company_ok(user, company):
    if _is_owner(user):
        return True
    return L.company_allowed(company, None, _user_companies(user), False)


def viewer_ok(user=None, action="SPK-VIEW", company=_ANY):
    """True when the user may act now (no fixed refusal and the D-097 decision is Grant) and, when a pack's company is given, the company is
    his (the owner: any). Writes nothing (the hooks' check)."""
    from paris_erp import permission_rules as PR

    user = user or frappe.session.user
    if _fixed(user):
        return False
    if _is_owner(user):
        return True
    if PR.decide(user, action, L.ACTIONS[action]) != "Grant":
        return False
    return company is _ANY or company_ok(user, company)


def _require_company(name, company):
    if not company_ok(frappe.session.user, company):
        frappe.throw(_("[NOT_YOUR_COMPANY] Pack {0} is of another company.").format(name), frappe.PermissionError, title=_(TITLE))


def has_permission(action, what):
    """The gate of every whitelisted call of this feature: the fixed refusals, then the owner's D-097 rule (Ask: [ASK_OWNER] and the owner is
    alerted; Block: [NOT_ALLOWED])."""
    from paris_erp import permission_rules as PR

    user = frappe.session.user
    code = _fixed(user)
    if code == "COMPANY_FIGURES":
        frappe.throw(_("[COMPANY_FIGURES] {0}: a supplier's settlement is the owner's (D-036).").format(what), frappe.PermissionError, title=_(TITLE))
    if code == "NOT_YOUR_BRANCH":
        frappe.throw(_("[NOT_ALLOWED] {0}: a settlement pack covers every branch and the purchase costs; a branch account never sees it.").format(what),
                     frappe.PermissionError, title=_(TITLE))
    if code == "PURCHASE_COST":
        frappe.throw(_("[PURCHASE_COST] {0}: the pack shows purchase costs (PUR-VIEW).").format(what), frappe.PermissionError, title=_(TITLE))
    if code:
        frappe.throw(_("[NOT_ALLOWED] {0}: you do not have this permission.").format(what), frappe.PermissionError, title=_(TITLE))
    if _is_owner(user):
        return True
    return PR.require(action, L.ACTIONS[action], what)


# ---------------------------------------------------------------- the doctype hooks (they can only refuse)
def q_pack(user=None, doctype=None):
    user = user or frappe.session.user
    if not viewer_ok(user):
        return "1=0"
    if _is_owner(user):
        return ""
    cos = _user_companies(user)
    return f"`tabPARIS Season Pack`.`company` in ({', '.join(frappe.db.escape(c) for c in cos)})" if cos else "1=0"


def pack_permission(doc, ptype=None, user=None, **kwargs):
    """Read for a viewer of the pack's company; every write, create, delete, share, submit, cancel, amend through Frappe: never (the server
    writes with its own flag)."""
    return ptype in READ_TYPES and viewer_ok(user or frappe.session.user, company=doc.get("company") if hasattr(doc, "get") else None)


def q_version(user=None, doctype=None):
    """Version rows of a pack: the owner's alone (the doctype keeps none: track_changes 0; this covers any row made otherwise)."""
    if _is_owner(user or frappe.session.user):
        return ""
    return "ifnull(`tabVersion`.`ref_doctype`, '') != 'PARIS Season Pack'"


def version_permission(doc, ptype=None, user=None, **kwargs):
    if doc is None or not hasattr(doc, "get"):
        return True
    if doc.get("ref_doctype") == PACK and not _is_owner(user or frappe.session.user):
        return False
    return True


def _pack_file(dt, url, file_name=None):
    return dt == PACK or L.looks_like_pack_file(url) or L.looks_like_pack_file(file_name)


NOT_PACK_FILE = ("(ifnull(`tabFile`.`attached_to_doctype`, '') != 'PARIS Season Pack' and lower(ifnull(`tabFile`.`file_name`, '')) not like 'season-pack-%%' "
                 "and lower(ifnull(`tabFile`.`file_url`, '')) not like '%%/season-pack-%%')")


def q_file(user=None, doctype=None):
    """The pack files are listed only for who may read the packs, and a non-owner sees those of his companies' packs only (ANDed with
    branch.q_file by Frappe)."""
    user = user or frappe.session.user
    if not viewer_ok(user):
        return NOT_PACK_FILE
    if _is_owner(user):
        return ""
    cos = _user_companies(user)
    if not cos:
        return NOT_PACK_FILE
    return (f"({NOT_PACK_FILE} or (`tabFile`.`attached_to_doctype` = 'PARIS Season Pack' and `tabFile`.`attached_to_name` in "
            f"(select `name` from `tabPARIS Season Pack` where `company` in ({', '.join(frappe.db.escape(c) for c in cos)}))))")


def file_permission(doc, ptype=None, user=None, **kwargs):
    """No objection (True) for any other file. A pack file: read for a viewer; delete / write / share never (Frappe removes the bytes on disk
    before any later refusal could run)."""
    if doc is None or not hasattr(doc, "get"):
        return True
    if not _pack_file(doc.get("attached_to_doctype"), doc.get("file_url"), doc.get("file_name")):
        return True
    if ptype not in READ_TYPES:
        return False
    company = frappe.db.get_value(PACK, doc.get("attached_to_name"), "company") if doc.get("attached_to_doctype") == PACK else None
    return viewer_ok(user or frappe.session.user, company=company)


def guard_file(doc, method=None, *args, **kwargs):
    """File before_insert / before_validate / validate / on_trash: a pack file is made by this module only, stays private and on its pack, and
    is never deleted (by anybody); no other file is attached to a pack."""
    kinds = [_pack_file(doc.get("attached_to_doctype"), doc.get("file_url"), doc.get("file_name"))]
    if method == "on_trash":
        if kinds[0]:
            _locked(_("Deleting file {0}").format(doc.name))
        return
    if not doc.is_new():
        old = doc.get_doc_before_save()
        if old is None:
            old = frappe._dict(frappe.db.get_value("File", doc.name, ["attached_to_doctype", "attached_to_name", "file_url", "file_name", "is_private"],
                                                   as_dict=True) or {})
        if _pack_file(old.get("attached_to_doctype"), old.get("file_url"), old.get("file_name")):
            if (old.get("attached_to_doctype") != doc.get("attached_to_doctype") or cstr(old.get("attached_to_name")) != cstr(doc.get("attached_to_name"))
                    or cstr(old.get("file_url")) != cstr(doc.get("file_url")) or not cint(doc.get("is_private"))):
                _locked(_("Changing file {0}").format(doc.name))
            kinds.append(True)
    if not any(kinds):
        return
    if _is_writing():
        if not cint(doc.get("is_private")):
            _locked(_("A public pack file"))
        return
    if _skip() and not doc.is_new():
        return
    _locked(_("File {0} ({1})").format(doc.name or doc.get("file_name") or "", method))


def guard_share(doc, method=None, *args, **kwargs):
    """DocShare: Frappe opens a shared document whatever its has_permission hooks say; a pack and its files are never shared (Administrator
    included). Who sees a pack is the owner's D-097 rule alone."""
    dt, name = doc.get("share_doctype"), cstr(doc.get("share_name"))
    hit = dt == PACK
    if not hit and dt == "File" and name:
        row = frappe.db.get_value("File", name, ["attached_to_doctype", "file_url", "file_name"], as_dict=True)
        hit = bool(row) and _pack_file(row.attached_to_doctype, row.file_url, row.file_name)
    if hit:
        _locked(_("Sharing {0} {1}").format(dt, name))


# ---------------------------------------------------------------- the route guard (Frappe skips has_permission hooks for Administrator)
def _files_param(v):
    try:
        items = json.loads(v) if isinstance(v, str) else v
    except ValueError:
        return []
    if isinstance(items, (str, dict)):
        items = [items]
    out = []
    for x in items if isinstance(items, list) else []:
        if isinstance(x, str):
            out.append(x)
        elif isinstance(x, dict):
            out += [x[k] for k in ("name", "file", "file_url", "url", "file_name") if isinstance(x.get(k), str)]
    return out


def _names_in_path(path, doctype):
    from paris_erp import blind

    p = unquote(cstr(path)).split("?", 1)[0]
    out = []
    for prefix in blind.RESOURCE_PREFIXES:
        head = f"{prefix}{doctype}/"
        if p.startswith(head):
            out.append(p[len(head):].split("/", 1)[0])
    return [x for x in out if x]


def _report_is_pack(name):
    """A Report (Report Builder, query or script report) over the packs: its ref_doctype is the pack, or its query / script / spec names it."""
    if not isinstance(name, str) or not name:
        return False
    r = frappe.db.get_value("Report", name, ["ref_doctype", "query", "report_script", "json"], as_dict=True)
    if not r:
        return False
    text = " ".join(cstr(r.get(k)) for k in ("query", "report_script", "json")).lower()
    return r.ref_doctype == PACK or any(m in text for m in ("paris season pack", "season-pack", "season_pack"))


def _report_touched(path, fd):
    """The report a request runs (query_report.run / export / prepared report, a report attachment) when it is over the packs."""
    from paris_erp import blind

    try:
        method = blind.method_of(path, fd)
    except Exception:  # noqa: BLE001
        method = cstr(fd.get("cmd"))
    names = []
    if method in blind.REPORT_METHODS or "query_report" in cstr(path) or "prepared_report" in cstr(path):
        names.append(fd.get("report_name"))
    if method in blind.REPORT_ATTACHMENT_METHODS:
        doctype, arg, field = blind.REPORT_ATTACHMENT_METHODS[method]
        if isinstance(fd.get(arg), str):
            names.append(frappe.db.get_value(doctype, fd.get(arg), field))
    return any(_report_is_pack(n) for n in names)


def _file_row_is_pack(name):
    row = frappe.db.get_value("File", name, ["attached_to_doctype", "file_url", "file_name"], as_dict=True)
    return bool(row) and _pack_file(row.attached_to_doctype, row.file_url, row.file_name)


def _touches(path, fd, method=None):
    """(what the request touches: None / "file-delete" / "read" / "report" / "version"). Cheap string checks first; the database only for a
    named File / Version / Report."""
    from paris_erp import blind

    texts = [path] + [v for v in fd.values() if isinstance(v, str)]
    for key in ("files", "items"):
        if fd.get(key):
            texts += _files_param(fd.get(key))
    file_names = _names_in_path(path, "File") + [n for n in (fd.get("fid"),) if isinstance(n, str)]
    if fd.get("doctype") == "File":
        file_names += [n for n in (fd.get("name"),) if isinstance(n, str)] + _files_param(fd.get("items")) + _files_param(fd.get("names"))
    file_names += _files_param(fd.get("files")) if fd.get("files") else []
    pack_file = any(L.looks_like_pack_file(t) for t in texts) or any(_file_row_is_pack(n) for n in set(file_names) if n)
    words = f"{path} {cstr(fd.get('cmd'))}".lower()
    if pack_file and (cstr(method).upper() == "DELETE" or any(w in words for w in ("delete", "remove_attach", "remove_file", "trash"))):
        return "file-delete"
    if pack_file:
        return "read"
    named = blind._doctypes_named(fd) | {blind._doctype_of(cstr(path), fd)}
    if fd.get("parent") == PACK:
        named.add(PACK)
    if PACK in named:
        return "read"
    if _report_touched(path, fd):
        return "report"             # a query / script report reads the table itself: no company scope, so the owner's only
    low = " ".join(t for t in texts if isinstance(t, str)).lower()
    if "Version" in named or "/version" in cstr(path).lower():
        if any(m in low for m in ("paris season pack", "paris%20season%20pack", "season-pack")):
            return "version"
        names = _names_in_path(path, "Version") + [fd.get(k) for k in ("name", "docname") if isinstance(fd.get(k), str)]
        if any(frappe.db.get_value("Version", n, "ref_doctype") == PACK for n in names if n):
            return "version"
    return None


def refuse_request(user, path, fd, method=None):
    from paris_erp import blind

    fd = fd or {}
    path = cstr(path)
    if path.startswith(blind.METHOD_PREFIXES) and ".season_pack." in path and not fd.get("cmd"):
        return                      # this feature's own methods carry their own gate
    what = _touches(path, fd, method)
    if not what:
        return
    if what == "file-delete":
        _locked(_("Deleting a pack file"))
    if not user or user == "Guest":
        return                      # Frappe's own rules refuse Guest; an API key request is checked again after authentication
    code = None
    if what in ("version", "report"):
        if _is_owner(user):
            return
    elif viewer_ok(user):
        names = _names_in_path(path, PACK) + ([fd.get("name")] if fd.get("doctype") == PACK and isinstance(fd.get("name"), str) else [])
        if all(company_ok(user, frappe.db.get_value(PACK, n, "company")) for n in names if frappe.db.exists(PACK, n)):
            return
        code = "NOT_YOUR_COMPANY"
    frappe.local.message_log = []
    code = code or ("COMPANY_FIGURES" if blind.owner_only_figures(user) else "NOT_ALLOWED")
    frappe.throw(_("[{0}] The season settlement packs are not open to you.").format(code), frappe.PermissionError, title=_(TITLE))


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
    if path.startswith(("/api/", "/printview", "/app/", "/private/", "/files/", "/desk")) or fd.get("cmd") or "files" in path:
        refuse_request(user, path, fd, method=getattr(request, "method", None))


def after_auth():
    """The same check once an API key / token request is authenticated (its before_request ran as Guest; see blind.after_auth)."""
    if not getattr(frappe.local, "request", None) or not frappe.get_request_header("Authorization"):
        return
    if frappe.session.user in ("", "Guest"):
        return
    before_request()


# ---------------------------------------------------------------- the owner's settings
def _raw_settings():
    from paris_erp import settings_read

    return {f: settings_read.raw(f) for f in L.SETTING_FIELDS}


def settings():
    try:
        return L.norm_settings(_raw_settings())
    except ValueError as e:
        frappe.throw(_("[SPK_SETUP] The season pack settings are not valid ({0}); the owner corrects them in PARIS Settings.").format(cstr(e)),
                     frappe.ValidationError, title=_(TITLE))


def validate_settings(doc, method=None):
    """PARIS Settings validate: the three terms of the proposal are the owner's alone (SPK-SETTINGS, not delegable): a fresh reason, logged before
    and after through limits.py, his own session and step-up once an owner is designated and the access guard enforces."""
    from paris_erp import limits

    if limits._skip():
        return
    for f, dflt in L.DEFAULTS.items():
        if doc.get(f) in (None, ""):
            doc.set(f, dflt)
    try:
        after = L.norm_settings({f: doc.get(f) for f in L.SETTING_FIELDS})
    except ValueError as e:
        frappe.throw(_("[BAD_PAYLOAD] {0}").format(cstr(e)), frappe.ValidationError, title=_(TITLE))
    stored = _raw_settings()
    try:
        before = L.norm_settings(stored)
    except ValueError:
        before = {f: stored.get(f) for f in L.SETTING_FIELDS}       # a damaged stored value: any save is a change
    changed = {f: [before[f], after[f]] for f in L.SETTING_FIELDS if before[f] != after[f]}
    if not changed:
        return
    what = ", ".join(sorted(changed))
    if not _is_owner(frappe.session.user):
        from paris_erp import audit_log

        audit_log.defer("control_change_refused", "PARIS Settings", "PARIS Settings", reason="season pack settings",
                        details={"control": "season pack settings", "fields": what, "user": frappe.session.user})
        frappe.throw(_("[OWNER_ONLY] Only the owner changes the season pack settings ({0}).").format(what), frappe.PermissionError, title=_(TITLE))
    from paris_erp import access_control as AC
    from paris_erp import audit_log, stepup
    from paris_erp.owner import owner_account

    if owner_account() and AC.mode() == "enforce":
        if not AC._owner_himself():
            AC._refuse_direct("AC-STEPUP", "change of the season pack settings", why="owner session required")
        if audit_log.auth_method() != "bench" and stepup.needed():
            AC._refuse_direct("AC-STEPUP", "change of the season pack settings", why="step-up required")
    info = doc.flags.get("paris_limit_change")
    if info:
        info["changes"].update(changed)
    else:
        from paris_erp import settings_read

        prev = doc.get_doc_before_save() or frappe._dict({limits.SETTINGS_REASON: settings_read.raw(limits.SETTINGS_REASON)})
        limits._require(doc, limits.SETTINGS_REASON, changed, prev, False, "PARIS Settings")


# ---------------------------------------------------------------- reading the ledgers (read only)
def _company(company=None):
    company = company or frappe.db.get_single_value("Global Defaults", "default_company")
    if not company:
        company = frappe.db.get_value("Company", {}, "name", order_by="creation asc")
    name = frappe.db.get_value("Company", company, "name") if company else None
    if not name:
        frappe.throw(_("[BAD_PAYLOAD] No such company."), frappe.ValidationError, title=_(TITLE))
    return name


def _company_for_user(company=None):
    default = _company()
    if not cstr(company).strip():
        return default
    user = frappe.session.user
    allowed = frappe.get_all("User Permission", filters={"user": user, "allow": "Company"}, pluck="for_value")
    if not L.company_allowed(company, default, allowed, _is_owner(user)):
        frappe.throw(_("[NOT_YOUR_COMPANY] {0}: a pack for the default company or a company you are allowed (User Permission) only.").format(
            cstr(company)[:140]), frappe.PermissionError, title=_(TITLE))
    return _company(company)


def _pr_lines(supplier, company, as_of):
    return frappe.db.sql("""select i.name, i.parent, p.docstatus, p.supplier, p.company, p.is_return, p.return_against, p.posting_date,
            i.item_code, i.stock_qty, i.base_net_amount, i.paris_season, i.purchase_receipt_item, i.paris_shortage_claim,
            p.base_net_total, p.base_grand_total, p.base_total_taxes_and_charges
        from `tabPurchase Receipt Item` i join `tabPurchase Receipt` p on p.name = i.parent
        where i.parenttype = 'Purchase Receipt' and p.docstatus = 1 and p.supplier = %s and p.company = %s and p.posting_date <= %s""",
                         (supplier, company, as_of), as_dict=True)


def _pi_lines(supplier, company, as_of):
    return frappe.db.sql("""select i.name, i.parent, p.docstatus, p.supplier, p.company, p.is_return, p.return_against, p.update_stock,
            p.posting_date, i.item_code, i.stock_qty, i.base_net_amount, i.paris_season, i.pr_detail, i.purchase_invoice_item,
            p.paris_shortage_claim, p.base_net_total, p.base_grand_total, p.base_total_taxes_and_charges
        from `tabPurchase Invoice Item` i join `tabPurchase Invoice` p on p.name = i.parent
        where i.parenttype = 'Purchase Invoice' and p.docstatus = 1 and p.supplier = %s and p.company = %s and p.posting_date <= %s""",
                         (supplier, company, as_of), as_dict=True)


def _gl_rows(supplier, company, as_of):
    return frappe.db.sql("""select party_type, party, company, voucher_type, voucher_no, debit, credit, posting_date, is_cancelled
        from `tabGL Entry` where party_type = 'Supplier' and party = %s and company = %s and is_cancelled = 0 and posting_date <= %s""",
                         (supplier, company, as_of), as_dict=True)


def _later_entries(supplier, company, since):
    """GL entries (made, changed or cancelled) and submitted / cancelled Payment Entries of the supplier in that company since the pack was
    made, whatever their posting date (review 11 Dec, should-fix 3: a later payment dated after the pack's date is invisible to a
    recomputation at the pack's date)."""
    if not since:
        return 1
    gl = frappe.db.sql("""select count(*) from `tabGL Entry` where party_type = 'Supplier' and party = %s and company = %s
        and (creation > %s or modified > %s)""", (supplier, company, since, since))[0][0]
    pe = frappe.db.sql("""select count(*) from `tabPayment Entry` where party_type = 'Supplier' and party = %s and company = %s and docstatus > 0
        and modified > %s""", (supplier, company, since))[0][0]
    return int(gl or 0) + int(pe or 0)


def _ledger(as_of):
    from paris_erp import lot_ledger as LL
    from paris_erp import supplier_claim as SC

    rows = [r for r in SC.load_rows() if getdate(r.get("posting_date")) <= as_of]
    return LL.Ledger().apply(LL.events_from_ledger(rows)), SC.pending_reposts()


def _season(season):
    s = frappe.db.get_value(SEASON, season, ["name", "label_ar", "start_date", "end_date"], as_dict=True) if cstr(season).strip() else None
    if not s:
        frappe.throw(_("[SPK_NOT_FOUND] No such season."), frappe.ValidationError, title=_(TITLE))
    return s


def _supplier(supplier):
    name = frappe.db.get_value("Supplier", supplier, "supplier_name") if cstr(supplier).strip() else None
    if not name:
        frappe.throw(_("[SPK_NOT_FOUND] No such supplier."), frappe.ValidationError, title=_(TITLE))
    return name


def compute(supplier, season, company, payments_from=None, payments_to=None, as_of=None):
    """The pack (dict) as of `as_of` (default today). Reads only."""
    as_of = getdate(as_of or nowdate())
    s = _season(season)
    sup_name = _supplier(supplier)
    try:
        start, end = L.payments_window(s.start_date, as_of, payments_from or None, payments_to or None)
    except ValueError as e:
        frappe.throw(_("[BAD_PAYLOAD] {0}").format(cstr(e)), frappe.ValidationError, title=_(TITLE))
    cfg = settings()
    from paris_erp import shortage_claim as SHC

    short = SHC.pack_data(supplier, company, s.name)            # D-100: the supplier's shortage claims of the season
    purch = L.purchases(_pr_lines(supplier, company, as_of), _pi_lines(supplier, company, as_of), supplier, company, s.name,
                        claim_links=short["claim_links"])
    led, pending = _ledger(as_of)
    lg = L.ledger_figures(led, supplier, s.name, purch["stock_vouchers"])
    lg = L.apply_settled_claims(lg, _settled_claims(supplier, s.name, company))      # PILOT-GATE (F14): K never deducted twice
    gl = _gl_rows(supplier, company, as_of)
    pay = L.payments(gl, supplier, company, start, end)
    bal = L.open_balance(gl, supplier, company, as_of)
    header = {"supplier": supplier, "supplier_name": sup_name, "season": s.name, "season_label": s.label_ar or s.name, "company": company,
              "currency": frappe.get_cached_value("Company", company, "default_currency"), "as_of": str(as_of)}
    return L.build_pack(header, purch, lg, pay, bal, cfg, pending, shortage=short["section"])


def _settled_claims(supplier, season, company):
    """PILOT-GATE (F14): the SUP-PL claim lines the APPROVED packs of this supplier / season / company already deducted (a draft pack settles
    nothing)."""
    packs = frappe.get_all(PACK, filters={"supplier": supplier, "season": season, "company": company, "status": "Approved"},
                           fields=["name", "data_json"], order_by="creation asc", limit_page_length=0)
    rows = []
    for p in packs:
        try:
            data = json.loads(p.data_json or "{}")
        except ValueError:
            data = {}
        rows.append({"name": p.name, "claims": data.get("claims") or {}})
    return L.settled_claims_index(rows)


# ---------------------------------------------------------------- the files
def _minimal_pdf(text_lines):
    """A one-page PDF in plain Latin text, only when the HTML renderer (wkhtmltopdf) is not available."""
    def esc(t):
        return t.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    safe = [cstr(t).encode("latin-1", "replace").decode("latin-1")[:110] for t in text_lines][:55]
    stream = ("BT /F1 10 Tf 40 800 Td 13 TL\n" + "\n".join(f"({esc(t)}) Tj T*" for t in safe) + "\nET").encode("latin-1")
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


def _pdf(pack, name):
    try:
        from frappe.utils.pdf import get_pdf

        return get_pdf(L.render_html(pack, name), {"orientation": "Portrait", "page-size": "A4"}), "html"
    except Exception as exc:  # noqa: BLE001
        t = pack["totals"]
        lines = [f"PARIS season settlement pack {name}", f"Supplier: {pack['header']['supplier']}  Season: {pack['header']['season']}",
                 f"Company: {pack['header']['company']}  As of: {pack['header']['as_of']}", f"Formula: {L.FORMULA} (proposal only)"]
        lines += [f"{k}: {t[k]}" for k in t] + [f"control {c['name']}: {'PASS' if c['ok'] else 'CHECK'} {c['detail']}" for c in pack["controls"]]
        return _minimal_pdf(lines), f"plain (HTML renderer unavailable: {type(exc).__name__})"


def _excel(pack):
    try:
        from openpyxl import Workbook
    except ImportError:
        return L.csv_bytes(pack), "csv"
    wb = Workbook()
    wb.remove(wb.active)
    for title, rows in L.sheets(pack):
        ws = wb.create_sheet(title=title)
        ws.sheet_view.rightToLeft = True
        for r in rows:
            ws.append([("" if v is None else v) for v in r])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue(), "xlsx"


def _save_file(content, file_name, name, field):
    """A private File of the pack, plus a second row with the same url (Frappe deletes a file on disk only when no other row uses it: a refused
    delete never loses the bytes). Owned by Administrator: being the generator gives no read right."""
    rows = []
    for i in range(2):
        d = {"doctype": "File", "is_private": 1, "attached_to_doctype": PACK, "attached_to_name": name}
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


def _sha(b):
    return hashlib.sha256(b).hexdigest() if b else None


# ---------------------------------------------------------------- the calls
def _summary(doc):
    return {"name": doc.name, "status": doc.status, "supplier": doc.supplier, "season": doc.season, "company": doc.company,
            "pack_hash": doc.pack_hash, "pdf": doc.pdf, "xlsx": doc.xlsx, "excel_format": doc.excel_format, "check_needed": cint(doc.check_needed),
            "proposed_settlement": doc.proposed_settlement, "formula": L.FORMULA, "formula_ar": L.FORMULA_AR}


@frappe.whitelist()
def preview(supplier, season, company=None, payments_from=None, payments_to=None):
    """The figures of a pack, computed now and not stored (SPK-VIEW). Writes nothing."""
    has_permission("SPK-VIEW", _("see a season settlement pack"))
    company = _company_for_user(company)
    pack = compute(supplier, season, company, payments_from, payments_to)
    return {"pack": pack, "pack_hash": L.pack_hash(pack)}


@frappe.whitelist(methods=["POST"])
def generate_pack(supplier, season, company=None, payments_from=None, payments_to=None):
    """Make a Draft pack (SPK-GENERATE and SPK-VIEW). Writes the pack record and its two private files only."""
    from paris_erp import audit_log

    has_permission("SPK-GENERATE", _("make a season settlement pack"))
    has_permission("SPK-VIEW", _("see a season settlement pack"))
    company = _company_for_user(company)
    pack = compute(supplier, season, company, payments_from, payments_to)
    h = L.pack_hash(pack)
    t = pack["totals"]
    user, now = frappe.session.user, now_datetime()
    with _writing():
        doc = frappe.get_doc({"doctype": PACK, "supplier": supplier, "season": pack["header"]["season"], "company": company,
                              "as_of": pack["header"]["as_of"], "payments_from": pack["payments"]["from"], "payments_to": pack["payments"]["to"],
                              "status": "Draft", "generated_by": user, "generated_on": now, "pack_hash": h, "formula": L.FORMULA,
                              "check_needed": 1 if pack["check_needed"] else 0, "problems_count": len(pack["problems"]),
                              "data_json": json.dumps(pack, ensure_ascii=False, sort_keys=True, default=str), **{k: t[k] for k in L.SUMMARY_FIELDS}})
        doc.flags.ignore_permissions = True
        doc.insert()
        token = secrets.token_hex(16)
        pdf, pdf_how = _pdf(pack, doc.name)
        xls, xls_how = _excel(pack)
        f1 = _save_file(pdf, L.file_name(doc.name, token, "pdf"), doc.name, "pdf")
        f2 = _save_file(xls, L.file_name(doc.name, token, xls_how), doc.name, "xlsx")
        doc.pdf, doc.xlsx, doc.excel_format = f1.file_url, f2.file_url, xls_how
        doc.pdf_sha256, doc.xlsx_sha256, doc.pdf_renderer = _sha(pdf), _sha(xls), pdf_how
        doc.save(ignore_permissions=True)
    audit_log.log(GENERATED_EVENT, PACK, doc.name, reason=f"season pack {supplier} / {pack['header']['season']}",
                  details={"supplier": supplier, "season": pack["header"]["season"], "company": company, "pack_hash": h,
                           "proposed_settlement": t["proposed_settlement"], "check_needed": pack["check_needed"]})
    return _summary(doc)


@frappe.whitelist()
def get_pack(name):
    """A stored pack with its figures (SPK-VIEW)."""
    has_permission("SPK-VIEW", _("see a season settlement pack"))
    if not isinstance(name, str) or not frappe.db.exists(PACK, name):
        frappe.throw(_("[SPK_NOT_FOUND] No such pack."), frappe.ValidationError, title=_(TITLE))
    _require_company(name, frappe.db.get_value(PACK, name, "company"))
    doc = frappe.get_doc(PACK, name)
    out = _summary(doc)
    out.update({"approved_by": doc.approved_by, "approved_on": str(doc.approved_on or ""), "pack": json.loads(doc.data_json or "{}")})
    return out


@frappe.whitelist(methods=["POST"])
def approve_pack(name, pack_hash, note=None):
    """The owner (SPK-APPROVE) approves the pack he saw: refused when it is approved already (SPK_DONE) or the figures moved since (SPK_STALE).
    Approval posts nothing; it records the agreed figures."""
    from paris_erp import audit_log

    has_permission("SPK-APPROVE", _("approve a season settlement pack"))
    if not isinstance(name, str) or not frappe.db.exists(PACK, name):
        frappe.throw(_("[SPK_NOT_FOUND] No such pack."), frappe.ValidationError, title=_(TITLE))
    if not isinstance(pack_hash, str) or len(pack_hash) != 64:
        frappe.throw(_("[BAD_PAYLOAD] The pack's figures hash is a 64-character text."), frappe.ValidationError, title=_(TITLE))
    _require_company(name, frappe.db.get_value(PACK, name, "company"))
    row = frappe.db.sql("select name, status, pack_hash, supplier, season, company, as_of, payments_from, payments_to, generated_on, creation "
                        "from `tabPARIS Season Pack` where name = %s for update", (name,), as_dict=True)[0]
    today = getdate(nowdate())
    later = _later_entries(row.supplier, row.company, row.generated_on or row.creation)
    why = L.approval_why(row.as_of, today, later)
    now_hash = None
    if row.status == "Draft" and pack_hash == row.pack_hash and not why:
        now_hash = L.pack_hash(compute(row.supplier, row.season, row.company, row.payments_from, row.payments_to, as_of=row.as_of))
    problem = L.approval_problem(row.status, pack_hash, row.pack_hash, now_hash, as_of=row.as_of, today=today, later_entries=later)
    if problem == "SPK_DONE":
        frappe.throw(_("[SPK_DONE] Pack {0} is approved already.").format(name), frappe.ValidationError, title=_(TITLE))
    if problem and why:
        frappe.throw(_("[SPK_STALE] Pack {0}: {1}. Make a new pack today and approve that one.").format(name, why), frappe.ValidationError, title=_(TITLE))
    if problem:
        frappe.throw(_("[SPK_STALE] Pack {0}: the figures are not the ones you saw, or the ledgers moved since. Make a new pack.").format(name),
                     frappe.ValidationError, title=_(TITLE))
    with _writing():
        doc = frappe.get_doc(PACK, name)
        doc.status = "Approved"
        doc.approved_by = frappe.session.user
        doc.approved_on = now_datetime()
        doc.approval_note = cstr(note or "")[:500]
        doc.save(ignore_permissions=True)
    audit_log.log(APPROVED_EVENT, PACK, name, reason=cstr(note or "")[:140] or "season pack approved",
                  details={"pack_hash": row.pack_hash, "supplier": row.supplier, "season": row.season, "proposed_settlement": doc.proposed_settlement})
    return _summary(doc)
