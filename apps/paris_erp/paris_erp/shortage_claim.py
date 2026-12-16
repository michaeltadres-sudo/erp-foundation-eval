"""D-100 SUPPLIER SHORTAGE CLAIMS (البضاعة الناقصة من المورد), the Frappe side. Every rule is in shortage_claim_logic.py (pure, tested);
this module keeps the PARIS Shortage Claim record, checks the documents that settle it, and decides who sees what.

What it does
- create_claim(purchase_invoice, pi_detail, reason): the shortage of one supplier invoice line against its receipt line, from the
  submitted documents (never typed): invoice 100, received 90 -> short 10 at the invoice line's net rate. One binding claim per invoice line
  and per receipt line. An invoice line entered without its receipt link is paired explicitly (purchase_receipt_item), only with a receipt
  line no other invoice bills. An invoice with Update Stock is its own receipt: refused.
- submit_to_supplier / record_approval (with the supplier's approval document, copied into two private files with a random token) /
  reject_claim / withdraw_claim: the claim's states (shortage_claim_logic.next_status).
- The deduction is a document the accountant posts as usual, carrying the claim (custom field paris_shortage_claim):
    a debit note (return Purchase Invoice, Update Stock off), amount = |base_net_total|, the claim's item only; or
    a Journal Entry on the claim's supplier, amount = debit - credit of its supplier rows.
  On submit: SHC-SETTLE, the claim approved, same supplier / company, at most what remains, never the same document twice ([SHC_DOUBLE]);
  anything that moves stock is refused ([SHC_STOCK]) and the submit is checked for Stock Ledger Entries. On cancel: the deduction is reversed
  on the claim (audit row). The invoice / receipt a live claim stands on cannot be cancelled ([SHC_LINKED]).
- The short goods arrive later: a Purchase Receipt line carrying the claim closes it (Goods received) or shrinks it; while a deduction of the
  claim stands it is refused ([SHORT_CREDITED]): cancel the deduction first. Cancelling that receipt gives the claim back.
- Nothing here writes a Stock Ledger Entry, a GL Entry or a payment; nothing is sent (no WhatsApp).
- pack_data(): the claims of a supplier / company / season for the F14 pack (season_pack.compute).
Who (D-097, shortage_claim_logic.ACTIONS): SHC-VIEW, SHC-CREATE, SHC-APPROVE, SHC-SETTLE, the owner only by default; the owner may Grant / Ask /
Block a person. Fixed (as the F14 pack, season_pack._fixed): Guest nothing; D-036 [COMPANY_FIGURES]; a branch account [NOT_ALLOWED] even with
a Grant; no PUR-VIEW [PURCHASE_COST]; a non-owner sees the claims of his companies only [NOT_YOUR_COMPANY]. The claim record and its files are
written by this module only and never deleted, renamed or shared (Administrator included: the route guard)."""
import hashlib
import json
import secrets
from contextlib import contextmanager

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt, now_datetime

from paris_erp import season_pack as SP
from paris_erp import season_pack_logic as SPL
from paris_erp import shortage_claim_logic as C

CLAIM, CHILD = C.CLAIM, C.CHILD
TITLE = "PARIS shortage claim"
READ_TYPES = SP.READ_TYPES
ROW_FIELDS = ("settlement_doctype", "settlement_name", "amount", "state", "posted_by", "posted_on", "reversed_by", "reversed_on")
LIVE = C.OPEN + (C.SETTLED,)            # a claim that still stands on its invoice / receipt


# ---------------------------------------------------------------- the server's own writes
@contextmanager
def _writing():
    """Only code inside this block writes a claim and its files (a request cannot set it)."""
    prev = getattr(frappe.local, "paris_shortage_claim_writing", 0) or 0
    frappe.local.paris_shortage_claim_writing = prev + 1
    try:
        yield
    finally:
        frappe.local.paris_shortage_claim_writing = prev


def _is_writing():
    return bool(getattr(frappe.local, "paris_shortage_claim_writing", 0))


def _skip():
    from paris_erp import limits

    return limits._skip()


def _locked(what):
    frappe.local.message_log = []
    frappe.throw(_("[SHC_LOCKED] {0}: a shortage claim and its files are written by the server only (the claim's own steps and the documents "
                   "that settle it) and never deleted, renamed or shared.").format(what), frappe.PermissionError, title=_(TITLE))


def _fail(code, msg):
    frappe.throw(_("[{0}] {1}").format(code, msg), frappe.ValidationError, title=_(TITLE))


def _raise(e, ref=None):
    """A rule of shortage_claim_logic refused: logged after the request (the refusal rolls back), then a ValidationError."""
    from paris_erp import audit_log

    audit_log.defer("shortage_claim_refused", ref[0] if ref else None, ref[1] if ref else None, reason=cstr(e)[:140],
                    details={"code": e.code, "user": frappe.session.user})
    frappe.throw(cstr(e), frappe.ValidationError, title=_(TITLE))


def guard_record(doc, act):
    """Controller of PARIS Shortage Claim: insert / change only inside _writing(); delete and rename never."""
    if _skip() and act in ("insert", "change"):
        return
    if act in ("insert", "change") and _is_writing():
        return
    _locked(_("{0} {1}: {2}").format(CLAIM, doc.name or _("(new)"), act))


# ---------------------------------------------------------------- who
_ANY = object()


def _is_owner(user):
    return SP._is_owner(user)


def company_ok(user, company):
    return SP.company_ok(user, company)


def viewer_ok(user=None, action="SHC-VIEW", company=_ANY):
    from paris_erp import permission_rules as PR

    user = user or frappe.session.user
    if SP._fixed(user):
        return False
    if _is_owner(user):
        return True
    if PR.decide(user, action, C.ACTIONS[action]) != "Grant":
        return False
    return company is _ANY or company_ok(user, company)


def has_permission(action, what):
    """The gate of every whitelisted call and every settlement of this feature: the fixed refusals, then the owner's D-097 rule."""
    from paris_erp import permission_rules as PR

    user = frappe.session.user
    code = SP._fixed(user)
    if code == "COMPANY_FIGURES":
        frappe.throw(_("[COMPANY_FIGURES] {0}: a supplier's shortage claims are the owner's (D-036).").format(what), frappe.PermissionError, title=_(TITLE))
    if code == "NOT_YOUR_BRANCH":
        frappe.throw(_("[NOT_ALLOWED] {0}: supplier claims carry the purchase costs; a branch account never sees them.").format(what),
                     frappe.PermissionError, title=_(TITLE))
    if code == "PURCHASE_COST":
        frappe.throw(_("[PURCHASE_COST] {0}: a shortage claim shows purchase costs (PUR-VIEW).").format(what), frappe.PermissionError, title=_(TITLE))
    if code:
        frappe.throw(_("[NOT_ALLOWED] {0}: you do not have this permission.").format(what), frappe.PermissionError, title=_(TITLE))
    if _is_owner(user):
        return True
    return PR.require(action, C.ACTIONS[action], what, reference=None)


def _require_company(name, company):
    if not company_ok(frappe.session.user, company):
        frappe.throw(_("[NOT_YOUR_COMPANY] Claim {0} is of another company.").format(name), frappe.PermissionError, title=_(TITLE))


# ---------------------------------------------------------------- the doctype hooks (they can only refuse)
def _company_list(user):
    return ", ".join(frappe.db.escape(c) for c in SP._user_companies(user))


def q_claim(user=None, doctype=None):
    user = user or frappe.session.user
    if not viewer_ok(user):
        return "1=0"
    if _is_owner(user):
        return ""
    cos = _company_list(user)
    return f"`tabPARIS Shortage Claim`.`company` in ({cos})" if cos else "1=0"


def q_child(user=None, doctype=None):
    """The deduction rows (a child table has its own query condition)."""
    user = user or frappe.session.user
    if not viewer_ok(user):
        return "1=0"
    if _is_owner(user):
        return ""
    cos = _company_list(user)
    return (f"`tabPARIS Shortage Claim Settlement`.`parent` in (select `name` from `tabPARIS Shortage Claim` where `company` in ({cos}))"
            if cos else "1=0")


def claim_permission(doc, ptype=None, user=None, **kwargs):
    """Read for a viewer of the claim's company; every write, create, delete, share through Frappe: never (the server writes with its own flag)."""
    return ptype in READ_TYPES and viewer_ok(user or frappe.session.user, company=doc.get("company") if hasattr(doc, "get") else None)


def q_version(user=None, doctype=None):
    """Version rows of a claim: the owner's alone (the doctype keeps none: track_changes 0; this covers any row made otherwise)."""
    if _is_owner(user or frappe.session.user):
        return ""
    return "ifnull(`tabVersion`.`ref_doctype`, '') not in ('PARIS Shortage Claim', 'PARIS Shortage Claim Settlement')"


def version_permission(doc, ptype=None, user=None, **kwargs):
    if doc is None or not hasattr(doc, "get"):
        return True
    if doc.get("ref_doctype") in (CLAIM, CHILD) and not _is_owner(user or frappe.session.user):
        return False
    return True


def _claim_file(dt, url, file_name=None):
    return dt == CLAIM or C.looks_like_claim_file(url) or C.looks_like_claim_file(file_name)


def _shares_claim_url(v):
    """True when an address is the bytes of a claim's evidence. Frappe keeps identical bytes once: the evidence rows then carry the url of the
    file the user uploaded (not a claim file name), so that url, and the uploaded row, are the evidence too."""
    path = SPL.norm_file_path(v)
    base = SPL.file_basename(v)
    if not base or "files/" not in path:
        return False
    pat = "%/" + base.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return bool(frappe.db.sql("select 1 from `tabFile` where `attached_to_doctype` = %s and lower(`file_url`) like %s limit 1", (CLAIM, pat)))


def _claim_file_row(dt, url, file_name=None):
    """A claim file, or a file that holds the same bytes as a claim's evidence (the uploaded original)."""
    return _claim_file(dt, url, file_name) or _shares_claim_url(url)


NOT_CLAIM_FILE = ("(ifnull(`tabFile`.`attached_to_doctype`, '') != 'PARIS Shortage Claim' and lower(ifnull(`tabFile`.`file_name`, '')) not like "
                  "'shortage-claim-%%' and lower(ifnull(`tabFile`.`file_url`, '')) not like '%%/shortage-claim-%%' and lower(ifnull(`tabFile`.`file_url`, '')) "
                  "not in (select lower(ifnull(`shc_f`.`file_url`, '')) from `tabFile` `shc_f` where `shc_f`.`attached_to_doctype` = 'PARIS Shortage Claim'))")


def q_file(user=None, doctype=None):
    """The claim files are listed only for who may read the claims, a non-owner those of his companies' claims (ANDed with the others)."""
    user = user or frappe.session.user
    if not viewer_ok(user):
        return NOT_CLAIM_FILE
    if _is_owner(user):
        return ""
    cos = _company_list(user)
    if not cos:
        return NOT_CLAIM_FILE
    return (f"({NOT_CLAIM_FILE} or (`tabFile`.`attached_to_doctype` = 'PARIS Shortage Claim' and `tabFile`.`attached_to_name` in "
            f"(select `name` from `tabPARIS Shortage Claim` where `company` in ({cos}))))")


def file_permission(doc, ptype=None, user=None, **kwargs):
    """No objection for any other file. A claim file: read for a viewer; delete / write / share never (Frappe removes the bytes on disk before
    any later refusal could run)."""
    if doc is None or not hasattr(doc, "get"):
        return True
    if not _claim_file_row(doc.get("attached_to_doctype"), doc.get("file_url"), doc.get("file_name")):
        return True
    if ptype not in READ_TYPES:
        return False
    company = frappe.db.get_value(CLAIM, doc.get("attached_to_name"), "company") if doc.get("attached_to_doctype") == CLAIM else None
    return viewer_ok(user or frappe.session.user, company=company)


def guard_file(doc, method=None, *args, **kwargs):
    """File before_insert / before_validate / validate / on_trash: a claim file is made by this module only, stays private and on its claim,
    and is never deleted (by anybody); no other file is attached to a claim."""
    kinds = [_claim_file(doc.get("attached_to_doctype"), doc.get("file_url"), doc.get("file_name"))]
    if method == "on_trash":
        if kinds[0] or _shares_claim_url(doc.get("file_url")):
            _locked(_("Deleting file {0}").format(doc.name))
        return
    if not doc.is_new():
        old = doc.get_doc_before_save()
        if old is None:
            old = frappe._dict(frappe.db.get_value("File", doc.name, ["attached_to_doctype", "attached_to_name", "file_url", "file_name", "is_private"],
                                                   as_dict=True) or {})
        if _claim_file_row(old.get("attached_to_doctype"), old.get("file_url"), old.get("file_name")):
            if (old.get("attached_to_doctype") != doc.get("attached_to_doctype") or cstr(old.get("attached_to_name")) != cstr(doc.get("attached_to_name"))
                    or cstr(old.get("file_url")) != cstr(doc.get("file_url")) or not cint(doc.get("is_private"))):
                _locked(_("Changing file {0}").format(doc.name))
            kinds.append(True)
    if not any(kinds):
        return
    if _is_writing():
        if not cint(doc.get("is_private")):
            _locked(_("A public claim file"))
        return
    if _skip() and not doc.is_new():
        return
    _locked(_("File {0} ({1})").format(doc.name or doc.get("file_name") or "", method))


def guard_share(doc, method=None, *args, **kwargs):
    """DocShare opens a document whatever its has_permission hooks say: a claim and its files are never shared (Administrator included)."""
    dt, name = doc.get("share_doctype"), cstr(doc.get("share_name"))
    hit = dt in (CLAIM, CHILD)
    if not hit and dt == "File" and name:
        row = frappe.db.get_value("File", name, ["attached_to_doctype", "file_url", "file_name"], as_dict=True)
        hit = bool(row) and _claim_file_row(row.attached_to_doctype, row.file_url, row.file_name)
    if hit:
        _locked(_("Sharing {0} {1}").format(dt, name))


# ---------------------------------------------------------------- the route guard (Frappe skips has_permission hooks for Administrator)
def _file_row_is_claim(name):
    row = frappe.db.get_value("File", name, ["attached_to_doctype", "file_url", "file_name"], as_dict=True)
    return bool(row) and _claim_file_row(row.attached_to_doctype, row.file_url, row.file_name)


def _report_is_claim(name):
    if not isinstance(name, str) or not name:
        return False
    r = frappe.db.get_value("Report", name, ["ref_doctype", "query", "report_script", "json"], as_dict=True)
    if not r:
        return False
    text = " ".join(cstr(r.get(k)) for k in ("query", "report_script", "json")).lower()
    return r.ref_doctype in (CLAIM, CHILD) or any(m in text for m in ("paris shortage claim", "shortage-claim", "shortage_claim"))


def _report_touched(path, fd):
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
    return any(_report_is_claim(n) for n in names)


def _touches(path, fd, method=None):
    """(None / "file-delete" / "read" / "report" / "version"): what of this feature a request touches."""
    from paris_erp import blind

    texts = [path] + [v for v in fd.values() if isinstance(v, str)]
    for key in ("files", "items"):
        if fd.get(key):
            texts += SP._files_param(fd.get(key))
    file_names = SP._names_in_path(path, "File") + [n for n in (fd.get("fid"),) if isinstance(n, str)]
    if fd.get("doctype") == "File":
        file_names += [n for n in (fd.get("name"),) if isinstance(n, str)] + SP._files_param(fd.get("items")) + SP._files_param(fd.get("names"))
    file_names += SP._files_param(fd.get("files")) if fd.get("files") else []
    claim_file = (any(C.looks_like_claim_file(t) or _shares_claim_url(t) for t in texts if isinstance(t, str))
                  or any(_file_row_is_claim(n) for n in set(file_names) if n))
    words = f"{path} {cstr(fd.get('cmd'))}".lower()
    if claim_file and (cstr(method).upper() == "DELETE" or any(w in words for w in ("delete", "remove_attach", "remove_file", "trash"))):
        return "file-delete"
    if claim_file:
        return "read"
    named = blind._doctypes_named(fd) | {blind._doctype_of(cstr(path), fd)}
    if fd.get("parent") in (CLAIM, CHILD) or SP._names_in_path(path, CLAIM) or SP._names_in_path(path, CHILD):
        named.add(CLAIM)
    if named & {CLAIM, CHILD}:
        return "read"
    if _report_touched(path, fd):
        return "report"
    low = " ".join(t for t in texts if isinstance(t, str)).lower()
    if "Version" in named or "/version" in cstr(path).lower():
        if any(m in low for m in ("paris shortage claim", "paris%20shortage%20claim", "shortage-claim")):
            return "version"
        names = SP._names_in_path(path, "Version") + [fd.get(k) for k in ("name", "docname") if isinstance(fd.get(k), str)]
        if any(frappe.db.get_value("Version", n, "ref_doctype") in (CLAIM, CHILD) for n in names if n):
            return "version"
    return None


def refuse_request(user, path, fd, method=None):
    from paris_erp import blind

    fd = fd or {}
    path = cstr(path)
    if path.startswith(blind.METHOD_PREFIXES) and ".shortage_claim." in path and not fd.get("cmd"):
        return                      # this feature's own methods carry their own gate
    what = _touches(path, fd, method)
    if not what:
        return
    if what == "file-delete":
        _locked(_("Deleting a claim file"))
    if not user or user == "Guest":
        return                      # Frappe's own rules refuse Guest; an API key request is checked again after authentication
    code = None
    if what in ("version", "report"):
        if _is_owner(user):
            return
    elif viewer_ok(user):
        names = SP._names_in_path(path, CLAIM) + ([fd.get("name")] if fd.get("doctype") == CLAIM and isinstance(fd.get("name"), str) else [])
        if all(company_ok(user, frappe.db.get_value(CLAIM, n, "company")) for n in names if frappe.db.exists(CLAIM, n)):
            return
        code = "NOT_YOUR_COMPANY"
    frappe.local.message_log = []
    code = code or ("COMPANY_FIGURES" if blind.owner_only_figures(user) else "NOT_ALLOWED")
    frappe.throw(_("[{0}] The supplier shortage claims are not open to you.").format(code), frappe.PermissionError, title=_(TITLE))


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
    """The same check once an API key / token request is authenticated (its before_request ran as Guest)."""
    if not getattr(frappe.local, "request", None) or not frappe.get_request_header("Authorization"):
        return
    if frappe.session.user in ("", "Guest"):
        return
    before_request()


# ---------------------------------------------------------------- the claim record
def _lock(name):
    """The claim row, locked for this transaction (two deductions of one claim are serialised)."""
    if not isinstance(name, str) or not frappe.db.sql("select name from `tabPARIS Shortage Claim` where name = %s for update", (name,)):
        _fail("SHC_NOT_FOUND", _("No such shortage claim."))
    return frappe.get_doc(CLAIM, name)


def _as_claim(doc):
    d = {k: doc.get(k) for k in ("name", "status", "supplier", "company", "season", "item_code", "purchase_invoice", "purchase_receipt", "pi_detail",
                                 "pr_detail", "short_qty", "rate", "requested_value", "claim_value", "approved_value", "supplier_approved_value",
                                 "settled_value", "remaining_value", "received_later_qty", "status_before_goods", "reason", "paired")}
    d["settlements"] = [{k: r.get(k) for k in ROW_FIELDS} for r in doc.get("settlements") or []]
    return d


def _apply(doc, out):
    for k, v in out.items():
        if k == "settlements":
            doc.set("settlements", [])
            for r in v:
                doc.append("settlements", {k2: r.get(k2) for k2 in ROW_FIELDS})
        else:
            doc.set(k, v)


def _save(doc):
    with _writing():
        doc.flags.ignore_permissions = True
        if doc.is_new():
            doc.insert()
        else:
            doc.save()
    return doc


def _out(doc):
    d = _as_claim(doc)
    d.update({k: doc.get(k) for k in ("invoiced_qty", "received_qty", "short_value", "paired", "approval_document", "supplier_approval_note",
                                      "rejection_note", "closed_note")})
    for k in ("invoiced_qty", "received_qty", "short_qty", "rate", "short_value", "requested_value", "claim_value", "approved_value",
              "supplier_approved_value", "settled_value", "remaining_value", "received_later_qty"):
        d[k] = flt(d.get(k))
    return d


def _audit(event, doc, reason, **details):
    from paris_erp import audit_log

    audit_log.log(event, CLAIM, doc.name, reason=cstr(reason)[:140] or event,
                  details=dict({"supplier": doc.supplier, "company": doc.company, "status": doc.status, "claim_value": flt(doc.claim_value),
                                "settled_value": flt(doc.settled_value)}, **details))


def _text(v, what, n=3):
    s = cstr(v).strip()
    if len(s) < n:
        _fail("BAD_PAYLOAD", _("{0} is required.").format(what))
    return s[:2000]


# ---------------------------------------------------------------- reading the documents
def _inv_line(pi_detail):
    rows = frappe.db.sql("""select i.name, i.parent, p.docstatus, p.is_return, p.update_stock, p.supplier, p.company, i.item_code, i.stock_qty,
            i.base_net_amount, i.pr_detail, i.paris_season, p.posting_date
        from `tabPurchase Invoice Item` i join `tabPurchase Invoice` p on p.name = i.parent
        where i.name = %s and i.parenttype = 'Purchase Invoice'""", (pi_detail,), as_dict=True)
    return rows[0] if rows else None


def _rec_line(pr_detail):
    rows = frappe.db.sql("""select i.name, i.parent, p.docstatus, p.is_return, p.supplier, p.company, i.item_code, i.stock_qty, i.paris_season,
            p.posting_date
        from `tabPurchase Receipt Item` i join `tabPurchase Receipt` p on p.name = i.parent
        where i.name = %s and i.parenttype = 'Purchase Receipt'""", (pr_detail,), as_dict=True)
    return rows[0] if rows else None


def _billed_on(pr_detail):
    """Qty of the submitted supplier invoice lines (not returns) that bill this receipt line."""
    r = frappe.db.sql("""select ifnull(sum(i.stock_qty), 0) from `tabPurchase Invoice Item` i join `tabPurchase Invoice` p on p.name = i.parent
        where i.pr_detail = %s and p.docstatus = 1 and p.is_return = 0""", (pr_detail,))
    return flt(r[0][0]) if r else 0.0


def _binding(pi_detail, pr_detail):
    rows = frappe.db.sql("""select name, status, pi_detail, pr_detail from `tabPARIS Shortage Claim` where pi_detail = %s or pr_detail = %s""",
                         (pi_detail, pr_detail), as_dict=True)
    return C.duplicate(rows, pi_detail, pr_detail)


def _derive(inv, pr_item, paired):
    rec = _rec_line(pr_item) if pr_item else None
    if rec is None:
        raise C.ClaimError("SHC_RECEIPT", "pair the invoice line with the receipt line of its goods (purchase_receipt_item)")
    billed = None if paired else _billed_on(pr_item)
    return rec, C.derive(inv, rec, billed_on_receipt=billed, paired=paired)


def _pair_of(inv, purchase_receipt_item):
    """(receipt line, paired?) of an invoice line: its own pr_detail, else the receipt line given, which no invoice bills."""
    if inv.pr_detail:
        if purchase_receipt_item and purchase_receipt_item != inv.pr_detail:
            raise C.ClaimError("SHC_RECEIPT", "the invoice line is linked to another receipt line")
        return inv.pr_detail, False
    if not purchase_receipt_item:
        raise C.ClaimError("SHC_RECEIPT", "the invoice line has no receipt link: pair it with the receipt line of its goods")
    if _billed_on(purchase_receipt_item) > 1e-9:
        raise C.ClaimError("SHC_RECEIPT", "that receipt line is billed by another invoice line")
    return purchase_receipt_item, True


# ---------------------------------------------------------------- the calls
@frappe.whitelist()
def shortages_of_invoice(purchase_invoice, pairs=None):
    """The shortage of every line of a supplier invoice (SHC-VIEW). pairs: {invoice line: receipt line} for lines without receipt link."""
    has_permission("SHC-VIEW", _("see supplier shortage claims"))
    if not isinstance(purchase_invoice, str) or not frappe.db.exists("Purchase Invoice", purchase_invoice):
        _fail("SHC_NOT_FOUND", _("No such invoice."))
    _require_company(purchase_invoice, frappe.db.get_value("Purchase Invoice", purchase_invoice, "company"))
    try:
        pairs = json.loads(pairs) if isinstance(pairs, str) else (pairs or {})
    except ValueError:
        pairs = {}
    pairs = pairs if isinstance(pairs, dict) else {}
    out = []
    for name in frappe.get_all("Purchase Invoice Item", filters={"parent": purchase_invoice, "parenttype": "Purchase Invoice"}, pluck="name",
                               order_by="idx asc"):
        inv = _inv_line(name)
        row = {"pi_detail": name, "item_code": inv.item_code, "pr_detail": inv.pr_detail, "invoiced_qty": flt(inv.stock_qty), "received_qty": 0.0,
               "short_qty": 0.0, "short_value": 0.0, "rate": 0.0, "claim": None, "why": None}
        try:
            pr_item, paired = _pair_of(inv, pairs.get(name))
            _rec, d = _derive(inv, pr_item, paired)
            row.update(d, pr_detail=pr_item, paired=paired)
            row["claim"] = _binding(name, pr_item)
        except C.ClaimError as e:
            row["why"] = e.code
        out.append(row)
    return out


@frappe.whitelist(methods=["POST"])
def create_claim(purchase_invoice, pi_detail, reason, claim_value=None, purchase_receipt_item=None):
    """A Draft claim for the shortage of one invoice line (SHC-CREATE and SHC-VIEW). Writes the claim only."""
    has_permission("SHC-CREATE", _("make a supplier shortage claim"))
    has_permission("SHC-VIEW", _("see supplier shortage claims"))
    reason = _text(reason, _("A reason"))
    if not isinstance(purchase_invoice, str) or not frappe.db.exists("Purchase Invoice", purchase_invoice):
        _fail("SHC_NOT_FOUND", _("No such invoice."))
    _require_company(purchase_invoice, frappe.db.get_value("Purchase Invoice", purchase_invoice, "company"))
    frappe.db.sql("select name from `tabPurchase Invoice` where name = %s for update", (purchase_invoice,))
    inv = _inv_line(pi_detail) if isinstance(pi_detail, str) else None
    if not inv or inv.parent != purchase_invoice:
        _fail("BAD_PAYLOAD", _("The line is not a line of invoice {0}.").format(purchase_invoice))
    if purchase_receipt_item is not None and not isinstance(purchase_receipt_item, str):
        _fail("BAD_PAYLOAD", _("purchase_receipt_item is a receipt line name."))
    try:
        if cint(inv.docstatus) != 1 or cint(inv.is_return) or cint(inv.update_stock):
            raise C.ClaimError("SHC_INVOICE", "a submitted supplier invoice that did not move stock (Update Stock off), not a return")
        pr_item, paired = _pair_of(inv, purchase_receipt_item)
        frappe.db.sql("select name from `tabPurchase Receipt Item` where name = %s for update", (pr_item,))
        rec, d = _derive(inv, pr_item, paired)
        value = C.claim_value(claim_value, d["short_qty"], d["rate"])
        dup = _binding(pi_detail, pr_item)
        if dup:
            raise C.ClaimError("SHC_DUPLICATE", f"claim {dup} already covers this line")
    except C.ClaimError as e:
        _raise(e, ("Purchase Invoice", purchase_invoice))
    user, now = frappe.session.user, now_datetime()
    doc = frappe.get_doc({"doctype": CLAIM, "company": inv.company, "supplier": inv.supplier, "season": d["season"], "status": C.DRAFT,
                          "purchase_invoice": purchase_invoice, "pi_detail": pi_detail, "purchase_receipt": rec.parent, "pr_detail": pr_item,
                          "paired": 1 if paired else 0, "item_code": inv.item_code, "invoiced_qty": d["invoiced_qty"], "received_qty": d["received_qty"],
                          "short_qty": d["short_qty"], "received_later_qty": 0, "rate": d["rate"], "short_value": d["short_value"],
                          "requested_value": value, "claim_value": value, "approved_value": 0, "supplier_approved_value": 0, "reason": reason,
                          "settled_value": 0, "remaining_value": value, "created_by": user, "created_on": now})
    _save(doc)
    _audit("shortage_claim_created", doc, reason, purchase_invoice=purchase_invoice, purchase_receipt=rec.parent, short_qty=d["short_qty"],
           paired=bool(paired))
    return _out(doc)


def _step(name, act, fields, event, reason):
    doc = _lock(name)
    _require_company(name, doc.company)
    try:
        to = C.next_status(doc.status, act, settled=flt(doc.settled_value))
    except C.ClaimError as e:
        _raise(e, (CLAIM, name))
    doc.status = to
    for k, v in fields.items():
        doc.set(k, v)
    if to in (C.REJECTED, C.REVERSED):
        doc.remaining_value = 0
    _save(doc)
    _audit(event, doc, reason)
    return doc


@frappe.whitelist(methods=["POST"])
def submit_to_supplier(name, note=None):
    """The claim was sent to the supplier (SHC-CREATE). Nothing is sent by the system."""
    has_permission("SHC-CREATE", _("send a supplier shortage claim"))
    note = cstr(note or "").strip()[:2000]
    doc = _step(name, "submit", {"submitted_by": frappe.session.user, "submitted_on": now_datetime(), "submission_note": note},
                "shortage_claim_submitted", note or "sent to the supplier")
    return _out(doc)


def _evidence(evidence_file):
    """(content, extension) of the supplier's approval document: a File the session user uploaded, of an accepted kind, at most 10 MB."""
    if not isinstance(evidence_file, str) or not evidence_file.strip():
        _fail("BAD_PAYLOAD", _("The supplier's approval document is required (upload it first)."))
    name = evidence_file if frappe.db.exists("File", evidence_file) else frappe.db.get_value("File", {"file_url": evidence_file}, "name")
    if not name:
        _fail("BAD_PAYLOAD", _("No such uploaded file."))
    f = frappe.get_doc("File", name)
    from paris_erp.owner import same_user

    if not same_user(f.owner, frappe.session.user) or f.attached_to_doctype or _claim_file(f.attached_to_doctype, f.file_url, f.file_name):
        _fail("BAD_PAYLOAD", _("The approval document is a file you uploaded yourself, not attached to anything."))
    ext = cstr(f.file_name or f.file_url).rsplit(".", 1)[-1].lower()
    if ext not in C.EVIDENCE_EXT:
        _fail("BAD_PAYLOAD", _("The approval document is a PDF, a picture or a text file."))
    content = f.get_content()
    content = content.encode("utf-8") if isinstance(content, str) else content
    if not content or len(content) > C.MAX_EVIDENCE_BYTES:
        _fail("BAD_PAYLOAD", _("The approval document is empty or larger than 10 MB."))
    return content, ext


def _save_file(content, file_name, name):
    """A private File of the claim, plus a second row with the same url (a refused delete never loses the bytes). Owned by Administrator."""
    rows = []
    with _writing():
        for i in range(2):
            d = {"doctype": "File", "is_private": 1, "attached_to_doctype": CLAIM, "attached_to_name": name}
            if i == 0:
                d.update({"file_name": file_name, "content": content, "attached_to_field": "approval_document"})
            else:
                d.update({"file_name": file_name, "file_url": rows[0].file_url})
            f = frappe.get_doc(d)
            f.flags.ignore_permissions = True
            f.insert()
            frappe.db.set_value("File", f.name, "owner", "Administrator", update_modified=False)
            rows.append(f)
    return rows[0]


@frappe.whitelist(methods=["POST"])
def record_approval(name, note, evidence_file, approved_value=None):
    """The supplier approved the claim (SHC-APPROVE), with his approval document. approved_value: at most the claim value (default all)."""
    has_permission("SHC-APPROVE", _("record a supplier's approval of a shortage claim"))
    note = _text(note, _("The supplier's approval note"))
    if evidence_file in (None, ""):
        _fail("BAD_PAYLOAD", _("The supplier's approval document is required (upload it first)."))
    doc = _lock(name)
    _require_company(name, doc.company)
    try:
        C.next_status(doc.status, "approve", settled=flt(doc.settled_value))
        value = C.approved_value(approved_value, flt(doc.claim_value))
    except C.ClaimError as e:
        _raise(e, (CLAIM, name))
    content, ext = _evidence(evidence_file)
    f = _save_file(content, C.file_name(name, secrets.token_hex(16), ext), name)
    doc.status = C.APPROVED
    doc.supplier_approval_note = note
    doc.approval_document = f.file_url
    doc.approval_document_sha256 = hashlib.sha256(content).hexdigest()
    doc.approved_value = value
    doc.supplier_approved_value = value
    doc.remaining_value = value
    doc.approved_by = frappe.session.user
    doc.approved_on = now_datetime()
    _save(doc)
    _audit("shortage_claim_approved", doc, note, approved_value=value, approval_document_sha256=doc.approval_document_sha256)
    return _out(doc)


@frappe.whitelist(methods=["POST"])
def reject_claim(name, note):
    """The supplier rejected the claim (SHC-APPROVE). A rejected claim is never settled."""
    has_permission("SHC-APPROVE", _("record a supplier's rejection of a shortage claim"))
    note = _text(note, _("The supplier's answer"))
    doc = _step(name, "reject", {"rejection_note": note, "rejected_by": frappe.session.user, "rejected_on": now_datetime()},
                "shortage_claim_rejected", note)
    return _out(doc)


@frappe.whitelist(methods=["POST"])
def withdraw_claim(name, reason):
    """PARIS withdraws the claim before any deduction (SHC-APPROVE): status Reversed."""
    has_permission("SHC-APPROVE", _("withdraw a supplier shortage claim"))
    reason = _text(reason, _("A reason"))
    doc = _step(name, "withdraw", {"closed_note": reason, "closed_by": frappe.session.user, "closed_on": now_datetime()},
                "shortage_claim_withdrawn", reason)
    return _out(doc)


@frappe.whitelist()
def get_claim(name):
    has_permission("SHC-VIEW", _("see supplier shortage claims"))
    if not isinstance(name, str) or not frappe.db.exists(CLAIM, name):
        _fail("SHC_NOT_FOUND", _("No such shortage claim."))
    _require_company(name, frappe.db.get_value(CLAIM, name, "company"))
    return _out(frappe.get_doc(CLAIM, name))


@frappe.whitelist()
def claims_of(supplier=None, season=None, company=None):
    has_permission("SHC-VIEW", _("see supplier shortage claims"))
    filters = {k: v for k, v in (("supplier", supplier), ("season", season), ("company", company)) if isinstance(v, str) and v}
    user = frappe.session.user
    if not _is_owner(user):
        filters["company"] = ["in", [c for c in SP._user_companies(user) if not company or c == company] or ["-"]]
    names = frappe.get_all(CLAIM, filters=filters, pluck="name", order_by="creation desc", limit=500)
    return [_out(frappe.get_doc(CLAIM, n)) for n in names]


# ---------------------------------------------------------------- the F14 pack (read only; season_pack.compute is gated by SPK-VIEW)
def pack_data(supplier, company, season):
    """{section, claim_links}: the claims of the supplier / company in the season (shortage_claim_logic.pack_section), the explicit invoice /
    receipt pairs of the claims, and the receipts of a claimed item after its value was deducted that are not linked to the claim."""
    try:
        names = frappe.get_all(CLAIM, filters={"supplier": supplier, "company": company}, pluck="name", order_by="creation asc")
    except Exception as exc:  # noqa: BLE001
        if frappe.db.is_table_missing(exc):
            return {"section": C.pack_section([], season), "claim_links": {}}
        raise
    claims = [_as_claim(frappe.get_doc(CLAIM, n)) for n in names]
    links = {c["pi_detail"]: c["pr_detail"] for c in claims if c["status"] != C.REVERSED and c.get("pi_detail") and c.get("pr_detail")
             and cint(c.get("paired"))}
    suspects = []
    for c in claims:
        act = [r for r in c["settlements"] if r.get("state") == C.ACTIVE]
        if not act or c.get("season") != season:
            continue
        since = min(cstr(r.get("posted_on")) for r in act)
        for r in frappe.db.sql("""select i.name, i.parent, i.item_code, i.stock_qty, p.posting_date
                from `tabPurchase Receipt Item` i join `tabPurchase Receipt` p on p.name = i.parent
                where p.docstatus = 1 and p.is_return = 0 and p.supplier = %s and p.company = %s and i.item_code = %s and p.creation > %s
                and ifnull(i.paris_shortage_claim, '') != %s""", (supplier, company, c["item_code"], since, c["name"]), as_dict=True):
            suspects.append({"document": r.parent, "line": r.name, "item": r.item_code, "qty": flt(r.stock_qty), "date": cstr(r.posting_date),
                             "claim": c["name"]})
    return {"section": C.pack_section(claims, season, suspects=suspects), "claim_links": links}


# ---------------------------------------------------------------- the documents that settle a claim (doc_events)
def _claim_of(doc):
    name = doc.get("paris_shortage_claim")
    if not name:
        return None
    if not frappe.db.exists(CLAIM, name):
        _fail("SHC_NOT_FOUND", _("No such shortage claim: {0}.").format(name))
    return name


def _base_guard(doc, field):
    """The invoice / receipt a live claim stands on cannot be cancelled: withdraw or settle the claim, or cancel its deduction, first."""
    live = frappe.get_all(CLAIM, filters={field: doc.name, "status": ["in", list(LIVE)]}, pluck="name", limit=5)
    if live:
        _fail("SHC_LINKED", _("{0} {1} carries the shortage claim(s) {2}: close them first.").format(doc.doctype, doc.name, ", ".join(live)))


def _je_rows(doc, submitted):
    out = []
    for a in doc.get("accounts") or []:
        if submitted:
            dr, cr = flt(a.debit), flt(a.credit)
        else:
            rate = flt(a.get("exchange_rate")) or 1.0
            dr, cr = flt(a.debit_in_account_currency) * rate, flt(a.credit_in_account_currency) * rate
        out.append({"party_type": a.party_type, "party": a.party, "debit": dr, "credit": cr})
    return out


def _settle_doc(doc, claim, submitted):
    """The document as shortage_claim_logic sees it."""
    if doc.doctype == "Journal Entry":
        try:
            amount = C.je_amount(_je_rows(doc, submitted), claim["supplier"])
        except C.ClaimError as e:
            _raise(e, (doc.doctype, doc.name))
        supplier = claim["supplier"]
        stock_rows = 0
        is_return, update_stock = 0, 0
    else:
        amount = abs(flt(doc.base_net_total))
        supplier, is_return, update_stock = doc.supplier, cint(doc.is_return), cint(doc.update_stock)
        stock_rows = frappe.db.count("Stock Ledger Entry", {"voucher_type": "Purchase Invoice", "voucher_no": doc.name, "is_cancelled": 0}) if submitted else 0
    return {"doctype": doc.doctype, "name": doc.name, "supplier": supplier, "company": doc.company, "amount": amount, "is_return": is_return,
            "update_stock": update_stock, "stock_rows": stock_rows}


def _structure(doc, claim):
    """Before validate: the deduction is financial only and of the claim's supplier, company and item."""
    if doc.doctype == "Purchase Invoice":
        if cint(doc.update_stock) or not cint(doc.is_return):
            _raise(C.ClaimError("SHC_STOCK", "a shortage is settled by a debit note (a return invoice) with Update Stock off, never by moving stock"),
                   (doc.doctype, doc.name))
        if doc.supplier != claim.supplier or doc.company != claim.company:
            _raise(C.ClaimError("SHC_PARTY", "the debit note is of another supplier or company"), (doc.doctype, doc.name))
        if doc.get("return_against") and doc.return_against != claim.purchase_invoice:
            _raise(C.ClaimError("SHC_PARTY", f"the debit note returns another invoice than the claim's ({claim.purchase_invoice})"), (doc.doctype, doc.name))
        if any(it.item_code != claim.item_code for it in doc.get("items") or []):
            _raise(C.ClaimError("SHC_ITEM", f"a shortage debit note carries the claim's item only ({claim.item_code})"), (doc.doctype, doc.name))
    else:
        if doc.company != claim.company:
            _raise(C.ClaimError("SHC_PARTY", "the journal entry is of another company"), (doc.doctype, doc.name))
        try:
            C.je_amount(_je_rows(doc, False), claim.supplier)
        except C.ClaimError as e:
            _raise(e, (doc.doctype, doc.name))


def _settlement_event(doc, method):
    name = _claim_of(doc)
    if method == "before_cancel" and doc.doctype == "Purchase Invoice" and not cint(doc.is_return):
        _base_guard(doc, "purchase_invoice")
    if not name:
        return
    what = _("settle a supplier shortage claim ({0})").format(name)
    if method == "before_validate":
        _structure(doc, frappe.get_doc(CLAIM, name))
    elif method == "before_submit":
        has_permission("SHC-SETTLE", what)
        claim = frappe.get_doc(CLAIM, name)
        _structure(doc, claim)
        try:
            C.check_settlement(_as_claim(claim), _settle_doc(doc, _as_claim(claim), False))
        except C.ClaimError as e:
            _raise(e, (doc.doctype, doc.name))
    elif method == "on_submit":
        claim = _lock(name)
        c = _as_claim(claim)
        sd = _settle_doc(doc, c, True)
        if sd["stock_rows"]:
            _raise(C.ClaimError("SHC_STOCK", f"{sd['stock_rows']} stock ledger entries: a shortage deduction never moves stock"), (doc.doctype, doc.name))
        try:
            out = C.add_settlement(c, sd, who=frappe.session.user, when=now_datetime())
        except C.ClaimError as e:
            _raise(e, (doc.doctype, doc.name))
        _apply(claim, out)
        _save(claim)
        _audit("shortage_claim_settled", claim, f"{doc.doctype} {doc.name}", document_type=doc.doctype, document=doc.name, amount=sd["amount"])
    elif method == "before_cancel":
        has_permission("SHC-SETTLE", _("cancel the deduction of a supplier shortage claim ({0})").format(name))
    elif method == "on_cancel":
        claim = _lock(name)
        out = C.reverse_settlement(_as_claim(claim), doc.doctype, doc.name, who=frappe.session.user, when=now_datetime())
        if out is None:
            return
        _apply(claim, out)
        _save(claim)
        _audit("shortage_claim_settlement_reversed", claim, f"{doc.doctype} {doc.name} cancelled", document_type=doc.doctype, document=doc.name)


def on_invoice_event(doc, method=None, *args, **kwargs):
    """Purchase Invoice before_validate / before_submit / on_submit / before_cancel / on_cancel."""
    _settlement_event(doc, method)


def on_journal_event(doc, method=None, *args, **kwargs):
    """Journal Entry before_validate / before_submit / on_submit / before_cancel / on_cancel."""
    _settlement_event(doc, method)


def _late_lines(doc):
    by = {}
    for it in doc.get("items") or []:
        if it.get("paris_shortage_claim"):
            by.setdefault(it.paris_shortage_claim, []).append(it)
    return by


def on_receipt_event(doc, method=None, *args, **kwargs):
    """Purchase Receipt: a line carrying a claim brings its short goods (closes or shrinks the claim; refused while a deduction stands)."""
    if method == "before_cancel":
        _base_guard(doc, "purchase_receipt")
    by = _late_lines(doc)
    if not by:
        return
    if method == "before_validate":
        if cint(doc.is_return):
            _raise(C.ClaimError("BAD_PAYLOAD", "a return receipt is never linked to a shortage claim"), (doc.doctype, doc.name))
        for name, lines in by.items():
            if not frappe.db.exists(CLAIM, name):
                _fail("SHC_NOT_FOUND", _("No such shortage claim: {0}.").format(name))
            c = frappe.db.get_value(CLAIM, name, ["supplier", "company", "item_code"], as_dict=True)
            if doc.supplier != c.supplier or doc.company != c.company or any(it.item_code != c.item_code for it in lines):
                _raise(C.ClaimError("SHC_PARTY", f"the receipt line is not of claim {name}'s supplier, company and item"), (doc.doctype, doc.name))
        return
    qty = {n: sum(flt(it.stock_qty) or flt(it.qty) for it in lines) for n, lines in by.items()}
    if method == "before_submit":
        for name, q in qty.items():
            try:
                C.late_goods(_as_claim(frappe.get_doc(CLAIM, name)), q)
            except C.ClaimError as e:
                _raise(e, (doc.doctype, doc.name))
    elif method == "on_submit":
        for name, q in sorted(qty.items()):
            claim = _lock(name)
            try:
                out = C.late_goods(_as_claim(claim), q)
            except C.ClaimError as e:
                _raise(e, (doc.doctype, doc.name))
            _apply(claim, out)
            _save(claim)
            _audit("shortage_claim_goods_received", claim, f"{doc.name}: {q} received", purchase_receipt=doc.name, qty=q)
    elif method == "on_cancel":
        for name, q in sorted(qty.items()):
            claim = _lock(name)
            out = C.undo_late_goods(_as_claim(claim), q)
            _apply(claim, out)
            _save(claim)
            _audit("shortage_claim_goods_receipt_cancelled", claim, f"{doc.name} cancelled: {q}", purchase_receipt=doc.name, qty=q)
