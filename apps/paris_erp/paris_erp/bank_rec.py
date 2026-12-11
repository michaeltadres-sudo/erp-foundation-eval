"""F9 TREASURY vs BANK / INSTAPAY / WALLET RECONCILIATION (owner decision D-083). The rules are in bank_rec_logic.py (pure, tested without a
site); this is the Frappe side.

- PARIS Bank Statement: one record per statement of one of our Bank / Cash ledger accounts (a bank account, an InstaPay or wallet account, a
  branch's cash account) for a period: the uploaded file, the statement lines (the accountant can correct them), the result. The result fields
  are written by the server only (the controller refuses a client value); once reviewed, nothing on it changes.
- Our side: the account's own GL Entries (cancelled ones left out), one line per voucher, in the period plus the owner's date window; our
  opening / closing balance = the account's GL balance before / at the end of the period. ERPNext's Bank Reconciliation Tool needs a Bank
  Account record and Bank Transactions; PARIS works on the ledger account itself (cash and wallets too) and uses ERPNext's own clearance date
  (Payment Entry / Journal Entry clearance_date, the field of ERPNext's Bank Clearance and Bank Reconciliation Statement).
- Who (D-097, the owner's per-person Grant / Ask / Block; defaults below): the owner sees everything; the accountants view, upload and match;
  the Accounts Manager reviews and clears; creating the missing entry from a difference is the owner's (a reason, step-up, logged, a DRAFT
  the owner submits). Fixed whatever the rule: a cashier never; D-036 (a System Manager or Administrator who is not the owner never); a branch
  manager only through the owner's rule for his own branch, only that branch's own cash account (the POS Profile's cash account); a rule never
  opens another branch.
- The file: private, stored under a random name (nothing of the user's file name reaches the disk), readable only by who may view its
  statement (File permission hook, list condition, route guard on the normalised path; a DocShare opens nothing), never made public, moved
  or deleted. A photo or a scanned PDF is read only through the owner's AI switch (PARIS Settings.reconcile_ai_extraction, F8's setting, off by
  default); the AI only transcribes and its lines wait for a person unless the printed balance proves them. The matching is always
  bank_rec_logic.match.
- Every upload, extraction, match, export, review, clearance and entry is logged (PARIS Audit Log)."""
import base64
import binascii
import hashlib
import json
import secrets

import frappe
from frappe import _
from frappe.utils import add_days, cint, cstr, flt, getdate, now_datetime

from paris_erp import bank_rec_logic as L
from paris_erp import branch as B
from paris_erp import reconcile_ai as A
from paris_erp import reconcile_logic as R

DT = "PARIS Bank Statement"
LINE_DT = "PARIS Bank Statement Line"
CLAIM_DT = "PARIS Bank Voucher Claim"
DTS = (DT, LINE_DT, CLAIM_DT)
SETTINGS = "PARIS Settings"
AI_SETTING = "reconcile_ai_extraction"
WINDOW_SETTING = "bank_rec_date_window_days"
FEE_SETTING = "bank_rec_fee_tolerance"
ACCOUNTANTS = ("Accounts Manager", "Accounts User")
CASHIER_ROLE = "PARIS Cashier"
ACCOUNT_TYPES = ("Bank", "Cash")
STATEMENT_TYPES = ("Bank", "InstaPay", "Wallet", "Cash")
MAX_FILE = 10 * 1024 * 1024
MAX_RAW = 1500000
MIN_REASON = 10

# D-097: who may do what is the owner's per-person rule; these are the defaults. "BNK-CREATE-ENTRY": () = the owner only unless he grants it.
ACTIONS = {
    "BNK-VIEW": ACCOUNTANTS,
    "BNK-UPLOAD": ACCOUNTANTS,
    "BNK-REVIEW": ("Accounts Manager",),
    "BNK-CLEAR": ("Accounts Manager",),
    "BNK-CREATE-ENTRY": (),
}
WHAT = {"BNK-VIEW": "Viewing a bank statement reconciliation", "BNK-UPLOAD": "Uploading and matching a bank statement",
        "BNK-REVIEW": "Marking a bank reconciliation reviewed", "BNK-CLEAR": "Setting the clearance date from a bank statement",
        "BNK-CREATE-ENTRY": "Creating an entry from a bank statement difference"}

SERVER_FIELDS = ("source_file", "source_format", "extracted_by", "raw_rows", "header_row", "column_map", "status", "result", "date_window_days",
                 "fee_tolerance", "our_opening", "our_closing", "closing_difference", "opening_difference", "unexplained", "matched_count",
                 "amount_difference_count", "reversed_count", "only_statement_count", "fee_count", "only_erp_count", "matched_by", "matched_on",
                 "reviewed_by", "reviewed_on", "cleared_count", "extracted_fingerprint", "skipped_rows", "hand_edited_lines", "balances_hand_edited",
                 "outside_period_count", "undated_count")
LOCKED_FIELDS = ("account", "company", "branch")
INPUT_FIELDS = ("statement_type", "from_date", "to_date", "flip_sign", "their_opening", "their_closing", "opening_given", "closing_given")
LINE_FIELDS = ("line_no", "date", "ref", "description", "amount", "balance", "kind", "needs_check")
LINE_SERVER_FIELDS = ("created_entry_type", "created_entry")
RESULT_FIELDS = ("result", "our_opening", "our_closing", "closing_difference", "opening_difference", "unexplained", "matched_count",
                 "amount_difference_count", "reversed_count", "only_statement_count", "fee_count", "only_erp_count", "matched_by", "matched_on",
                 "date_window_days", "fee_tolerance", "outside_period_count")
HAND_FIELDS = ("extracted_fingerprint", "skipped_rows", "hand_edited_lines", "balances_hand_edited", "undated_count")


# ================================================================ who
def _owner_view(user):
    from paris_erp.owner import is_owner, owner_account

    return bool(is_owner(user)) or (user == "Administrator" and not owner_account())


def _fixed_out(user):
    """Never, whatever the owner's rule: Guest, D-036 (a System Manager / Administrator who is not the owner), a cashier."""
    from paris_erp import blind

    if not user or user == "Guest" or blind.owner_only_figures(user):
        return True
    roles = set(frappe.get_roles(user))
    return CASHIER_ROLE in roles and B.MANAGER_ROLE not in roles and not _owner_view(user)


def branch_accounts(branch):
    """A branch's own cash account(s): the cash account of the POS Profiles of that branch (warehouse)."""
    if not branch:
        return []
    return sorted({a for a in frappe.get_all("POS Profile", filters={"warehouse": branch, "disabled": 0}, pluck="account_for_change_amount") if a})


def allowed(user, action, branch=None, account=None):
    """May this user do this action on a statement of this branch / account (both None: in general, for a chain-wide user)."""
    from paris_erp import permission_rules as PR

    user = user or frappe.session.user
    if _fixed_out(user):
        return False
    if _owner_view(user):
        return True
    if B.is_restricted(user):
        # a branch manager: only through the owner's rule for one of his own branches, only that branch's own cash account
        if not branch or branch not in B.user_branches(user):
            return False
        if account is not None and account not in branch_accounts(branch):
            return False
        return PR.decide(user, action, ACTIONS[action], branch) == "Grant"
    return PR.decide(user, action, ACTIONS[action], branch) == "Grant"


def _doc_allowed(user, action, doc):
    return allowed(user, action, doc.get("branch") or None, doc.get("account"))


def _gate(doc, action):
    """Refuses unless the session user may do `action` on this statement. The owner's Ask / Block rule answers with its own message (D-097)."""
    user = frappe.session.user
    if _doc_allowed(user, action, doc):
        return
    branch = doc.get("branch") or None
    in_scope = not B.is_restricted(user) or (branch and branch in B.user_branches(user) and doc.get("account") in branch_accounts(branch))
    if not _fixed_out(user) and in_scope:
        from paris_erp import permission_rules as PR

        PR.require(action, ACTIONS[action], _(WHAT[action]), branch=branch, reference=(DT, doc.get("name")), code="PERMISSION")
    frappe.throw(_("[PERMISSION] {0}: not open to you.").format(_(WHAT[action])), frappe.PermissionError, title=_("PARIS bank reconciliation"))


def q_statement(user=None, doctype=None):
    from paris_erp import permission_rules as PR

    user = user or frappe.session.user
    if _fixed_out(user):
        return "1=0"
    if _owner_view(user):
        return ""
    if not B.is_restricted(user):
        return _unrestricted_condition(user)
    branches = [b for b in B.user_branches(user) if PR.decide(user, "BNK-VIEW", ACTIONS["BNK-VIEW"], b) == "Grant"]
    pairs = [(b, a) for b in branches for a in branch_accounts(b)]
    if not pairs:
        return "1=0"
    return "(" + " or ".join(f"(`tabPARIS Bank Statement`.`branch` = {frappe.db.escape(b)} and `tabPARIS Bank Statement`.`account` = {frappe.db.escape(a)})"
                             for b, a in pairs) + ")"


def _unrestricted_condition(user):
    """An accountant (not branch-restricted): the general rule, then the owner's branch-specific rules (review of 11 Dec): a Block for one
    branch takes that branch's statements out of his list, a Grant for one branch opens that branch's only."""
    from paris_erp import permission_rules as PR

    general = PR.decide(user, "BNK-VIEW", ACTIONS["BNK-VIEW"]) == "Grant"
    branches = sorted({r.branch for r in PR._rules(user, "BNK-VIEW") if r.branch and PR._live(r, user)})
    differ = [b for b in branches if (PR.decide(user, "BNK-VIEW", ACTIONS["BNK-VIEW"], b) == "Grant") != general]
    col = "ifnull(`tabPARIS Bank Statement`.`branch`, '')"
    if general:
        return f"{col} not in ({', '.join(frappe.db.escape(b) for b in differ)})" if differ else ""
    return f"{col} in ({', '.join(frappe.db.escape(b) for b in differ)})" if differ else "1=0"


def q_line(user=None, doctype=None):
    """The statement lines by list (child rows: Frappe does not apply the statement's own condition to them; review of 11 Dec, B3): only
    the lines of statements the user may view."""
    user = user or frappe.session.user
    if _fixed_out(user):
        return "1=0"
    if _owner_view(user):
        return ""
    own = q_statement(user)
    if own in ("", "1=0"):
        return own
    return ("(`tabPARIS Bank Statement Line`.`parenttype` = 'PARIS Bank Statement' and `tabPARIS Bank Statement Line`.`parent` in "
            f"(select `tabPARIS Bank Statement`.`name` from `tabPARIS Bank Statement` where {own}))")


def q_claim(user=None, doctype=None):
    """The voucher claims (B1) are the server's record: the owner alone reads them by list."""
    return "" if _owner_view(user or frappe.session.user) else "1=0"


def claim_permission(doc, ptype=None, user=None, **kwargs):
    return _owner_view(user or frappe.session.user) and ptype in (None, "read", "select", "report", "print", "export")


def validate_claim(doc, deleting=False):
    """A claim is written once, by mark_reviewed, and never changed or deleted."""
    if deleting or not doc.flags.get("paris_bank_server") or not doc.is_new():
        frappe.throw(_("[PERMISSION] A reconciled voucher's record does not change."), frappe.PermissionError, title=_("PARIS bank reconciliation"))


VERSION_HIDDEN = (DT, LINE_DT, CLAIM_DT)


def q_version(user=None, doctype=None):
    """Version rows (track changes) of the F9 records: the owner alone (review of 11 Dec, B2). The statement no longer writes any
    (track_changes 0); this covers rows written before. Frappe applies this condition to Administrator too."""
    if _owner_view(user or frappe.session.user):
        return ""
    return "ifnull(`tabVersion`.`ref_doctype`, '') not in ({0})".format(", ".join(frappe.db.escape(x) for x in VERSION_HIDDEN))


def version_permission(doc, ptype=None, user=None, **kwargs):
    """Version has_permission: a Version row of an F9 record is the owner's alone (Administrator skips this hook: the route guard covers him)."""
    if doc is None or not hasattr(doc, "get"):
        return True
    if doc.get("ref_doctype") in VERSION_HIDDEN and not _owner_view(user or frappe.session.user):
        return False
    return True


def statement_permission(doc, ptype=None, user=None, **kwargs):
    """Frappe 16 has_permission hook (True = no objection, False = refuse; Administrator skips it: the route guard below covers him)."""
    user = user or frappe.session.user
    if ptype in ("delete", "cancel", "amend", "submit"):
        return False
    if doc is None:
        return not _fixed_out(user)
    if ptype == "create":
        # the branch and account checks of a new statement are the controller's (they answer with their own codes); here only the branch scope
        if _fixed_out(user):
            return False
        branch = doc.get("branch") or None
        if not branch:
            return True
        return allowed(user, "BNK-UPLOAD", branch) if B.is_restricted(user) else True
    return _doc_allowed(user, "BNK-UPLOAD" if ptype == "write" else "BNK-VIEW", doc)


def _can_view(user, statement):
    row = frappe.db.get_value(DT, statement, ["branch", "account"], as_dict=True)
    return bool(row) and allowed(user, "BNK-VIEW", row.branch or None, row.account)


# ================================================================ the owner's settings
def window():
    try:
        return L.window_days(frappe.db.get_single_value(SETTINGS, WINDOW_SETTING))
    except ValueError:
        return L.DEFAULT_WINDOW


def fee_tol():
    try:
        return L.fee_tolerance(frappe.db.get_single_value(SETTINGS, FEE_SETTING))
    except ValueError:
        return 0.0


def ai_ready():
    """F8's switch (one setting for both features): off by default, switched on by the owner only (limits._owner_changes)."""
    if not cint(frappe.db.get_single_value(SETTINGS, AI_SETTING)):
        frappe.throw(_("[AI_EXTRACTION_OFF] This statement is a photo or a scanned PDF. Its AI reading is off (the owner's setting); upload Excel, CSV or "
                       "a PDF with text, or type the lines."), frappe.ValidationError, title=_("PARIS bank reconciliation"))
    key, model = frappe.conf.get("paris_ai_api_key"), frappe.conf.get("paris_ai_model")
    if not key or not model:
        frappe.throw(_("[AI_NOT_CONFIGURED] The AI reading is on but the site has no API key or model configured."), frappe.ValidationError,
                     title=_("PARIS bank reconciliation"))
    return key, model


# ================================================================ helpers
def _load(name):
    if not isinstance(name, str) or not name:
        frappe.throw(_("[BAD_PAYLOAD] name is required."), frappe.ValidationError)
    if not frappe.db.exists(DT, name):
        frappe.throw(_("[PERMISSION] {0}: not open to you.").format(_("Bank statement")), frappe.PermissionError)
    return frappe.get_doc(DT, name)


def _not_reviewed(doc):
    if doc.status == "Reviewed":
        frappe.throw(_("[BANK_REVIEWED] This reconciliation was reviewed: it does not change any more (start a new one)."), frappe.PermissionError,
                     title=_("PARIS bank reconciliation"))


def _server_save(doc):
    """A save by a PARIS server method, after its own gate (the controller then lets the server fields through)."""
    doc.flags.paris_bank_server = True
    try:
        doc.save(ignore_permissions=True)
    finally:
        doc.flags.paris_bank_server = False


def _log(event, doc, details, reason=None):
    from paris_erp import audit_log

    audit_log.log(event, DT, doc.name, reason=reason, branch=doc.branch or None,
                  details=dict(details, account=doc.account, statement_type=doc.statement_type, from_date=str(doc.from_date), to_date=str(doc.to_date)))


def _clear_result(doc):
    for f in RESULT_FIELDS:
        doc.set(f, None)


# ================================================================ the file
def _statement_files(url):
    """The statements a stored file URL belongs to (Frappe keeps one path for identical content: every File row of the path counts)."""
    if not url:
        return []
    rows = frappe.get_all("File", filters={"file_url": url}, fields=["attached_to_doctype", "attached_to_name"])
    return sorted({r.attached_to_name for r in rows if r.attached_to_doctype == DT and r.attached_to_name})


@frappe.whitelist(methods=["POST"])
def upload(name: str, filename: str, content_b64: str):
    """Stores the statement file privately under a random name, attached to this statement (the server sets source_file). Logged."""
    doc = _load(name)
    _gate(doc, "BNK-UPLOAD")
    frappe.has_permission(DT, "read", doc=doc, throw=True)
    _not_reviewed(doc)
    try:
        content = base64.b64decode(cstr(content_b64), validate=True)
    except (binascii.Error, ValueError):
        frappe.throw(_("[BAD_FILE] The file could not be read."), frappe.ValidationError)
    if not content or len(content) > MAX_FILE:
        frappe.throw(_("[BAD_FILE] The statement file is empty or larger than 10 MB."), frappe.ValidationError)
    try:
        fmt = R.detect_format(content)
        stored = L.stored_file_name(R.mime_of(content) if fmt == "image" else fmt, secrets.token_hex(16))
    except ValueError as e:
        frappe.throw(_("[BAD_FILE] {0}").format(cstr(e)), frappe.ValidationError)
    f = frappe.get_doc({"doctype": "File", "file_name": stored, "attached_to_doctype": DT, "attached_to_name": doc.name, "is_private": 1,
                        "content": content})
    f.flags.ignore_permissions = True
    f.insert()
    doc.source_file, doc.source_format = f.file_url, fmt
    doc.raw_rows = doc.column_map = doc.extracted_by = doc.extracted_fingerprint = doc.skipped_rows = None
    doc.header_row = doc.hand_edited_lines = doc.balances_hand_edited = doc.undated_count = 0
    doc.set("lines", [])
    _clear_result(doc)
    doc.status = "Draft"
    _server_save(doc)
    _log("bank_statement_upload", doc, {"format": fmt, "size": len(content), "given_name": cstr(filename)[:140], "stored": f.file_url})
    return {"source_file": f.file_url, "format": fmt}


def _attached_content(doc):
    if not doc.source_file:
        frappe.throw(_("[NO_FILE] Upload the statement first."), frappe.ValidationError)
    rows = frappe.get_all("File", filters={"file_url": doc.source_file}, fields=["name", "attached_to_doctype", "attached_to_name", "is_private"])
    mine = [r for r in rows if r.attached_to_doctype == DT and r.attached_to_name == doc.name and cint(r.is_private)]
    # every File row of the path must be a private upload to a statement this user may read (a file of another record is never read here)
    fits = all(r.attached_to_doctype == DT and cint(r.is_private) and (r.attached_to_name == doc.name or _can_view(frappe.session.user, r.attached_to_name))
               for r in rows)
    if not mine or not fits:
        frappe.throw(_("[FILE_NOT_ATTACHED] The statement file must be a private upload to this statement."), frappe.PermissionError,
                     title=_("PARIS bank reconciliation"))
    content = frappe.get_doc("File", mine[0].name).get_content()
    if isinstance(content, str):
        content = content.encode("utf-8")
    if not content or len(content) > MAX_FILE:
        frappe.throw(_("[BAD_FILE] The statement file is empty or larger than 10 MB."), frappe.ValidationError)
    return content


def _pdf_lines(content):
    """The text lines of a PDF statement. The decompression-bomb guard first (review of 11 Dec: the streams and what they expand to are capped
    for the whole file); more pages or text than a statement can have is refused (L.PdfRefused, a ValueError: BAD_FILE), never cut."""
    L.pdf_guard(content)
    try:
        import io

        from pypdf import PdfReader

        lines = L.pdf_text(PdfReader(io.BytesIO(content)).pages)
        if lines:
            return lines
    except L.PdfRefused:
        raise
    except Exception:  # noqa: BLE001  (a PDF pypdf cannot read: the standard-library reader below)
        pass
    return R.pdf_text_lines(content)


def _set_lines(doc, st, extracted_by):
    doc.set("lines", [])
    for ln in st["lines"]:
        doc.append("lines", {"line_no": ln["line"], "date": ln["date"], "ref": ln["ref"], "description": ln["description"], "amount": ln["amount"],
                             "balance": ln["balance"], "kind": ln["kind"] if ln["kind"] in L.KINDS else "other", "needs_check": cint(ln["check"])})
    doc.their_opening, doc.opening_given = (st["opening"], 1) if st.get("opening") is not None else (0, 0)
    doc.their_closing, doc.closing_given = (st["closing"], 1) if st.get("closing") is not None else (0, 0)
    doc.extracted_by = extracted_by
    doc.status = "Extracted"
    _clear_result(doc)
    undated = st.get("undated") or []
    doc.extracted_fingerprint = json.dumps(_print_now(doc))
    doc.skipped_rows = json.dumps(undated, default=str, ensure_ascii=False)
    doc.undated_count, doc.hand_edited_lines, doc.balances_hand_edited = len(undated), 0, 0


def _print_now(doc):
    """The fingerprint of the lines and stated balances as they are now (what the reconciliation uses)."""
    lines = [{"date": str(getdate(x.date)) if x.date else "", "amount": None if x.amount in (None, "") else flt(x.amount, 2),
              "ref": cstr(x.ref)[:L.MAX_REF], "kind": x.kind if x.kind in L.KINDS else "other"} for x in (doc.get("lines") or [])]
    return L.fingerprint(lines, flt(doc.their_opening) if cint(doc.opening_given) else None, flt(doc.their_closing) if cint(doc.closing_given) else None)


def _hand_edits(doc):
    """What was changed by hand since the file was read (lines counted, the balances yes / no); nothing read: every line is typed."""
    try:
        then = json.loads(doc.extracted_fingerprint) if doc.extracted_fingerprint else None
    except ValueError:
        then = None
    return L.hand_edits(then, _print_now(doc))


def _mark_hand(doc):
    he = _hand_edits(doc)
    doc.hand_edited_lines, doc.balances_hand_edited = cint(he["lines"]), 1 if he["balances"] else 0
    base = cstr(doc.extracted_by).replace("+hand", "")
    if he["lines"] or he["balances"]:
        doc.extracted_by = f"{base}+hand" if base and base != "hand" else "hand"
    else:
        doc.extracted_by = base or None
    return he


@frappe.whitelist(methods=["POST"])
def extract(name: str):
    """Reads the uploaded statement into lines (Excel / CSV: the guessed columns, or 'Needs mapping'; PDF text; a photo or scanned PDF by AI)."""
    doc = _load(name)
    _gate(doc, "BNK-UPLOAD")
    frappe.has_permission(DT, "read", doc=doc, throw=True)
    _not_reviewed(doc)
    content = _attached_content(doc)
    try:
        fmt = R.detect_format(content)
    except ValueError as e:
        frappe.throw(_("[BAD_FILE] {0}").format(cstr(e)), frappe.ValidationError)
    doc.source_format = fmt
    by = "file"
    if fmt in ("csv", "xlsx"):
        try:
            rows = R.read_csv(content) if fmt == "csv" else R.read_xlsx(content)
        except ValueError as e:
            frappe.throw(_("[BAD_FILE] {0}").format(cstr(e)), frappe.ValidationError)
        raw = json.dumps(rows, default=str, ensure_ascii=False)
        if len(raw) > MAX_RAW:
            frappe.throw(_("[BAD_FILE] The statement has too many rows for one reconciliation; split the period."), frappe.ValidationError)
        doc.raw_rows = raw
        hdr = L.find_header(rows)
        mapping = L.guess_mapping(rows[hdr]) if hdr is not None else {}
        doc.header_row = hdr if hdr is not None else 0
        doc.column_map = json.dumps(mapping)
        if hdr is None or not L.mapping_complete(mapping):
            doc.set("lines", [])
            _clear_result(doc)
            doc.extracted_by, doc.status = by, "Needs mapping"
            _server_save(doc)
            _log("bank_statement_extract", doc, {"format": fmt, "rows": len(rows), "lines": 0, "status": doc.status})
            return {"status": doc.status, "rows": rows[:30], "header_row": doc.header_row, "mapping": mapping}
        try:
            st = L.apply_mapping(rows, hdr, mapping, flip=bool(cint(doc.flip_sign)))
        except ValueError as e:
            frappe.throw(_("[BAD_FILE] {0}").format(cstr(e)), frappe.ValidationError)
    else:
        doc.raw_rows = doc.column_map = None
        doc.header_row = 0
        st = {"lines": []}
        if fmt == "pdf":
            try:
                lines = _pdf_lines(content)
            except ValueError as e:
                frappe.throw(_("[BAD_FILE] {0}").format(cstr(e)), frappe.ValidationError)
            st = L.from_text(lines) if lines else st
        if not st["lines"]:
            key, model = ai_ready()
            try:
                rows = A.extract(content, R.mime_of(content), model=model, api_key=key)
            except ValueError as e:
                _log("bank_statement_extract", doc, {"format": fmt, "by": "ai", "failed": True})   # the file was sent: the attempt is on record
                frappe.db.commit()  # nosemgrep: the record of a statement sent to the AI must survive the refusal
                frappe.throw(_("[AI_FAILED] {0}").format(cstr(e)), frappe.ValidationError)
            by = "ai"
            st = L.from_ai(rows)
    _set_lines(doc, st, by)
    _server_save(doc)
    _log("bank_statement_extract", doc, {"format": fmt, "by": by, "lines": len(doc.lines), "to_check": sum(cint(x.needs_check) for x in doc.lines)})
    return {"status": doc.status, "lines": len(doc.lines), "extracted_by": by}


@frappe.whitelist(methods=["POST"])
def set_mapping(name: str, header_row: int, mapping: str | dict):
    """The accountant's column mapping for an Excel / CSV statement (the mapping screen)."""
    doc = _load(name)
    _gate(doc, "BNK-UPLOAD")
    frappe.has_permission(DT, "read", doc=doc, throw=True)
    _not_reviewed(doc)
    if not doc.raw_rows:
        frappe.throw(_("[BAD_PAYLOAD] Read an Excel or CSV statement first."), frappe.ValidationError)
    try:
        m = json.loads(mapping) if isinstance(mapping, str) else dict(mapping)
        m = {str(k): int(v) for k, v in m.items() if v not in (None, "")}
        rows = json.loads(doc.raw_rows)
        hdr = int(header_row)
        if not 0 <= hdr < len(rows):
            raise ValueError("header row out of range")
        st = L.apply_mapping(rows, hdr, m, flip=bool(cint(doc.flip_sign)))
    except (ValueError, TypeError) as e:
        frappe.throw(_("[BAD_PAYLOAD] {0}").format(cstr(e)), frappe.ValidationError)
    doc.header_row, doc.column_map = hdr, json.dumps(m)
    _set_lines(doc, st, "file")
    _server_save(doc)
    _log("bank_statement_mapping", doc, {"header_row": hdr, "mapping": m, "lines": len(doc.lines)})
    return {"status": doc.status, "lines": len(doc.lines)}


# ================================================================ our side
def _balance(account, company, before=None, upto=None):
    if before is not None:
        v = frappe.db.sql("select coalesce(sum(`debit` - `credit`), 0) from `tabGL Entry` where `account` = %(a)s and `company` = %(c)s "
                          "and `is_cancelled` = 0 and `posting_date` < %(d)s", {"a": account, "c": company, "d": before})[0][0]
    else:
        v = frappe.db.sql("select coalesce(sum(`debit` - `credit`), 0) from `tabGL Entry` where `account` = %(a)s and `company` = %(c)s "
                          "and `is_cancelled` = 0 and `posting_date` <= %(d)s", {"a": account, "c": company, "d": upto})[0][0]
    return round(flt(v), 2)


def our_lines(doc, days):
    f, t = getdate(doc.from_date), getdate(doc.to_date)
    rows = frappe.db.sql("select `voucher_type`, `voucher_no`, min(`posting_date`), sum(`debit` - `credit`) from `tabGL Entry` "
                         "where `account` = %(a)s and `company` = %(c)s and `is_cancelled` = 0 and `posting_date` between %(f)s and %(t)s "
                         "group by `voucher_type`, `voucher_no`",
                         {"a": doc.account, "c": doc.company, "f": add_days(f, -days), "t": add_days(t, days)})
    rows = [(vtype, vno, date, round(flt(amount), 2)) for vtype, vno, date, amount in rows if abs(round(flt(amount), 2)) >= L.EPS]
    # one read per voucher type (review of 11 Dec: matching performance), with the clearance date and the claims of reviewed statements
    extra = {}
    for vtype, ref_field in (("Payment Entry", "reference_no"), ("Journal Entry", "cheque_no")):
        names = [vno for vt, vno, _d, _a in rows if vt == vtype]
        for i in range(0, len(names), 1000):
            for x in frappe.get_all(vtype, filters={"name": ["in", names[i:i + 1000]]}, fields=["name", ref_field, "clearance_date"]):
                extra[(vtype, x.name)] = (x.get(ref_field), x.clearance_date)
    claims = {}
    vnos = sorted({vno for _vt, vno, _d, _a in rows})
    for i in range(0, len(vnos), 1000):
        for c in frappe.get_all(CLAIM_DT, filters={"account": doc.account, "voucher_no": ["in", vnos[i:i + 1000]]},
                                fields=["voucher_type", "voucher_no", "statement"]):
            claims[(c.voucher_type, c.voucher_no)] = c.statement
    out = []
    for vtype, vno, date, amount in rows:
        ref, cleared = extra.get((vtype, vno), (None, None))
        d = getdate(date)
        out.append({"voucher_type": vtype, "voucher_no": vno, "date": d.isoformat(), "amount": amount, "refs": [r for r in (vno, ref) if r],
                    "in_period": f <= d <= t, "claimed_by": claims.get((vtype, vno)) or "", "clearance_date": str(cleared) if cleared else ""})
    return out


def _their_lines(doc):
    return [{"line": cint(x.line_no) or i, "date": str(getdate(x.date)) if x.date else "", "ref": cstr(x.ref), "description": cstr(x.description),
             "amount": flt(x.amount, 2), "balance": None, "kind": x.kind or "other", "check": cint(x.needs_check)}
            for i, x in enumerate(doc.lines, start=1)]


@frappe.whitelist(methods=["POST"])
def run_match(name: str):
    """Matches the statement lines against the account's ledger (bank_rec_logic.match, the owner's date window and fee tolerance)."""
    doc = _load(name)
    _gate(doc, "BNK-UPLOAD")
    frappe.has_permission(DT, "read", doc=doc, throw=True)
    _not_reviewed(doc)
    theirs = _their_lines(doc)
    if not theirs:
        frappe.throw(_("[NO_LINES] The statement has no lines yet."), frappe.ValidationError)
    to_check = [t["line"] for t in theirs if t["check"]]
    if to_check:
        frappe.throw(_("[LINES_TO_CHECK] Check lines {0} and untick 'Needs check' first.").format(", ".join(map(str, to_check[:20]))),
                     frappe.ValidationError)
    days, tol = window(), fee_tol()
    inside, outside = L.split_period(theirs, doc.from_date, doc.to_date)
    # B1 (review of 11 Dec): a voucher another reviewed statement reconciled, or whose clearance date was set elsewhere, is never matched again
    ours, already = L.split_reconciled(our_lines(doc, days), doc.name)
    result = L.match(inside, ours, window=days, fee_tol=tol)
    result["already_reconciled"] = already
    bal = L.balances(result, flt(doc.their_opening) if cint(doc.opening_given) else None, flt(doc.their_closing) if cint(doc.closing_given) else None,
                     _balance(doc.account, doc.company, before=doc.from_date), _balance(doc.account, doc.company, upto=doc.to_date))
    result["outside_period"] = outside
    try:
        result["undated"] = json.loads(doc.skipped_rows) if doc.skipped_rows else []
    except ValueError:
        result["undated"] = []
    he = _hand_edits(doc)
    result["hand_edits"] = he if (he["lines"] or he["balances"]) else None
    result["balances"] = bal
    c = L.counts(result)
    doc.result = json.dumps(result, default=str, ensure_ascii=False)
    doc.our_opening, doc.our_closing = bal["our_opening"], bal["our_closing"]
    doc.closing_difference, doc.opening_difference, doc.unexplained = bal["closing_difference"], bal["opening_difference"], bal["unexplained"]
    doc.matched_count, doc.amount_difference_count, doc.reversed_count = c["matched"], c["amount_differences"], c["reversed_sign"]
    doc.only_statement_count, doc.fee_count, doc.only_erp_count = c["only_statement"], c["fees"], c["only_erp"]
    doc.outside_period_count, doc.undated_count = len(outside), len(result["undated"])
    doc.date_window_days, doc.fee_tolerance = days, tol
    doc.matched_by, doc.matched_on, doc.status = frappe.session.user, now_datetime(), "Matched"
    _server_save(doc)
    _log("bank_statement_match", doc, dict(c, closing_difference=bal["closing_difference"], unexplained=bal["unexplained"], window=days, fee_tolerance=tol,
                                           already_reconciled=len(already), hand_edits=result["hand_edits"]))
    return {"status": doc.status, "counts": c, "closing_difference": bal["closing_difference"], "unexplained": bal["unexplained"]}


def _head(doc):
    return {"account": doc.account, "statement_type": doc.statement_type, "from_date": str(doc.from_date), "to_date": str(doc.to_date)}


def _result(doc):
    if doc.status not in ("Matched", "Reviewed") or not doc.result:
        frappe.throw(_("[NOT_MATCHED] Run the matching first."), frappe.ValidationError)
    r = json.loads(doc.result)
    return r, r.get("balances")


@frappe.whitelist(methods=["GET", "POST"])
def report_html(name: str):
    """The result on screen (escaped HTML; the form shows it)."""
    doc = _load(name)
    _gate(doc, "BNK-VIEW")
    frappe.has_permission(DT, "read", doc=doc, throw=True)
    r, bal = _result(doc)
    return L.export_html(_head(doc), r, bal)


@frappe.whitelist(methods=["GET", "POST"])
def export(name: str, fmt: str = "xlsx"):
    """The result as Excel or PDF (formula-safe cells; escaped HTML). Logged."""
    doc = _load(name)
    _gate(doc, "BNK-VIEW")
    frappe.has_permission(DT, "read", doc=doc, throw=True)
    if fmt not in ("xlsx", "pdf"):
        frappe.throw(_("[BAD_PAYLOAD] fmt must be xlsx or pdf."), frappe.ValidationError)
    r, bal = _result(doc)
    if fmt == "xlsx":
        from frappe.utils.xlsxutils import make_xlsx

        content = make_xlsx(L.export_rows(_head(doc), r, bal), "Bank reconciliation").getvalue()
    else:
        from frappe.utils.pdf import get_pdf

        content = get_pdf(f"<html><head><meta charset='utf-8'></head><body>{L.export_html(_head(doc), r, bal)}</body></html>")
    _log("bank_statement_export", doc, {"format": fmt})
    frappe.response["filename"] = f"bank-reconciliation-{doc.name}.{fmt}"
    frappe.response["filecontent"] = content
    frappe.response["type"] = "binary"
    return None


# ================================================================ review, clearance, the owner's entry
@frappe.whitelist(methods=["POST"])
def mark_reviewed(name: str):
    """The Accounts Manager (default) marks the matched result reviewed: from then on nothing on the statement changes."""
    doc = _load(name)
    _gate(doc, "BNK-REVIEW")
    frappe.has_permission(DT, "read", doc=doc, throw=True)
    _not_reviewed(doc)
    if doc.status != "Matched" or not doc.result:
        frappe.throw(_("[NOT_MATCHED] Run the matching first."), frappe.ValidationError)
    # one review at a time per account (the account row is locked to the end of the request), then this statement again as it is now
    frappe.db.get_value("Account", doc.account, "name", for_update=True)
    doc = frappe.get_doc(DT, doc.name)
    if doc.status != "Matched" or not doc.result:
        frappe.throw(_("[NOT_MATCHED] Run the matching first."), frappe.ValidationError)
    for o in frappe.get_all(DT, filters={"account": doc.account, "status": "Reviewed", "name": ["!=", doc.name]}, fields=["name", "from_date", "to_date"]):
        if L.periods_overlap(doc.from_date, doc.to_date, o.from_date, o.to_date):
            frappe.throw(_("[BANK_PERIOD_OVERLAP] {0} of this account was reviewed for {1} to {2}, which overlaps this period: a period is reconciled once.")
                         .format(o.name, o.from_date, o.to_date), frappe.ValidationError, title=_("PARIS bank reconciliation"))
    _ledger_check(doc, _balance(doc.account, doc.company, upto=doc.to_date), "review")
    r = json.loads(doc.result)
    claims = L.claims_of(r)
    for vtype, vno in claims:
        key = hashlib.sha256(f"{doc.account}|{vtype}|{vno}".encode("utf-8")).hexdigest()[:24]
        held = frappe.db.get_value(CLAIM_DT, {"account": doc.account, "voucher_type": vtype, "voucher_no": vno}, "statement")
        if held and held != doc.name:
            _claimed(vtype, vno, held)
        if held:
            continue
        c = frappe.get_doc({"doctype": CLAIM_DT, "account": doc.account, "voucher_type": vtype, "voucher_no": vno, "statement": doc.name,
                            "from_date": doc.from_date, "to_date": doc.to_date})
        c.flags.paris_bank_server = c.flags.ignore_permissions = c.flags.ignore_links = True
        try:
            c.insert(set_name=f"BVC-{key}")
        except frappe.DuplicateEntryError:
            _claimed(vtype, vno, frappe.db.get_value(CLAIM_DT, f"BVC-{key}", "statement"))
    he = _hand_edits(doc)
    doc.status, doc.reviewed_by, doc.reviewed_on = "Reviewed", frappe.session.user, now_datetime()
    _server_save(doc)
    _log("bank_statement_review", doc, {"closing_difference": doc.closing_difference, "unexplained": doc.unexplained, "claims": len(claims),
                                        "hand_edits": he if (he["lines"] or he["balances"]) else None})
    return {"status": doc.status, "claims": len(claims), "hand_edited_lines": cint(he["lines"]), "balances_hand_edited": bool(he["balances"])}


def _claimed(vtype, vno, statement):
    frappe.throw(_("[BANK_VOUCHER_CLAIMED] {0} {1} was reconciled by the reviewed statement {2}: a voucher reconciles one statement.")
                 .format(vtype, vno, statement or "?"), frappe.ValidationError, title=_("PARIS bank reconciliation"))


def _ledger_check(doc, closing_now, at):
    """The account's ledger must still give the balances the result was built on (a voucher added, changed or cancelled since the match)."""
    opening_now = _balance(doc.account, doc.company, before=doc.from_date)
    if not (L.ledger_unchanged(doc.our_opening, opening_now) and L.ledger_unchanged(doc.our_closing, closing_now)):
        frappe.throw(_("[BANK_LEDGER_CHANGED] The account's entries changed since the matching (balance then {0} / {1}, now {2} / {3}). {4}")
                     .format(flt(doc.our_opening, 2), flt(doc.our_closing, 2), opening_now, closing_now,
                             _("Run the matching again.") if at == "review" else _("Check what changed; start a new reconciliation.")),
                     frappe.ValidationError, title=_("PARIS bank reconciliation"))


@frappe.whitelist(methods=["POST"])
def mark_cleared(name: str):
    """ERPNext's own bank clearance: each matched, submitted Payment Entry / Journal Entry without a clearance date gets the bank's date."""
    doc = _load(name)
    _gate(doc, "BNK-CLEAR")
    frappe.has_permission(DT, "read", doc=doc, throw=True)
    if doc.status != "Reviewed":
        frappe.throw(_("[NOT_REVIEWED] The reconciliation must be reviewed first."), frappe.ValidationError)
    r, _bal = _result(doc)
    # the ledger as reviewed: the entries this statement created (drafts the owner may have submitted since) aside
    created = sorted({cstr(x.created_entry) for x in doc.lines if x.created_entry})
    closing_now = _balance(doc.account, doc.company, upto=doc.to_date)
    if created:
        closing_now = round(closing_now - flt(frappe.db.sql(
            "select coalesce(sum(`debit` - `credit`), 0) from `tabGL Entry` where `account` = %(a)s and `company` = %(c)s and `is_cancelled` = 0 "
            "and `posting_date` <= %(d)s and `voucher_no` in %(v)s", {"a": doc.account, "c": doc.company, "d": doc.to_date, "v": tuple(created)})[0][0]), 2)
    _ledger_check(doc, closing_now, "clear")
    plan, info = [], {}
    for p in L.clearance_plan(r):
        cur = frappe.db.get_value(p["voucher_type"], p["voucher_no"], ["docstatus", "clearance_date", "posting_date"], as_dict=True)
        if cur and cur.clearance_date:
            continue
        plan.append(p)
        if cur and cint(cur.docstatus) == 1:
            accs = set(frappe.get_all("GL Entry", filters={"voucher_type": p["voucher_type"], "voucher_no": p["voucher_no"], "is_cancelled": 0},
                                      pluck="account"))
            banks = set(frappe.get_all("Account", filters={"name": ["in", sorted(accs)], "account_type": ["in", list(ACCOUNT_TYPES)]}, pluck="name")) if accs else set()
            info[(p["voucher_type"], p["voucher_no"])] = {"posting_date": str(cur.posting_date), "bank_accounts": sorted(banks)}
    checks = L.clearance_checks(plan, info, doc.account)
    done = []
    for p in checks["clear"]:
        frappe.db.set_value(p["voucher_type"], p["voucher_no"], "clearance_date", getdate(p["clearance_date"]))
        done.append([p["voucher_type"], p["voucher_no"], p["clearance_date"]])
    flagged = [{"voucher_type": p["voucher_type"], "voucher_no": p["voucher_no"], "clearance_date": p["clearance_date"], "why": p["why"]}
               for p in checks["flagged"]]
    doc.cleared_count = cint(doc.cleared_count) + len(done)
    _server_save(doc)
    _log("bank_statement_clear", doc, {"cleared": done, "flagged": flagged})
    return {"cleared": len(done), "flagged": flagged}


def _counter_account(doc, counter):
    acc = frappe.db.get_value("Account", counter, ["company", "is_group", "disabled"], as_dict=True) if isinstance(counter, str) and counter else None
    if not acc or acc.company != doc.company or cint(acc.is_group) or cint(acc.disabled) or counter == doc.account:
        frappe.throw(_("[BAD_PAYLOAD] Choose the other account of the entry: an account of the same company, not a group, not the statement's own."),
                     frappe.ValidationError)
    return counter


def _party_account(company, party_type, party):
    """The party's account (as cheques._party_account): read without ERPNext's session check on Account; the PARIS rules decided above."""
    acc = frappe.db.get_value("Party Account", {"parenttype": party_type, "parent": party, "company": company}, "account")
    if not acc:
        group_dt = "Customer Group" if party_type == "Customer" else "Supplier Group"
        group = frappe.db.get_value(party_type, party, "customer_group" if party_type == "Customer" else "supplier_group")
        acc = frappe.db.get_value("Party Account", {"parenttype": group_dt, "parent": group, "company": company}, "account") if group else None
    if not acc:
        acc = frappe.get_cached_value("Company", company, "default_receivable_account" if party_type == "Customer" else "default_payable_account")
    if not acc:
        frappe.throw(_("[BAD_PAYLOAD] No receivable or payable account for {0} {1}.").format(party_type, party), frappe.ValidationError)
    return acc


def _draft_journal(doc, line, counter, reason):
    try:
        rows = L.journal_rows(flt(line["amount"]), doc.account, counter)
    except ValueError as e:
        frappe.throw(_("[BAD_PAYLOAD] {0}").format(cstr(e)), frappe.ValidationError)
    cc = frappe.get_cached_value("Company", doc.company, "cost_center")
    date = getdate(line["date"])
    acc_type = frappe.get_cached_value("Account", doc.account, "account_type")
    je = frappe.get_doc({"doctype": "Journal Entry", "voucher_type": "Cash Entry" if acc_type == "Cash" else "Bank Entry", "company": doc.company,
                         "posting_date": date, "cheque_no": (cstr(line.get("ref")) or f"{doc.name}-{line['line']}")[:140], "cheque_date": date,
                         "user_remark": cstr(f"PARIS bank statement {doc.name} line {line['line']}: {reason}")[:500],
                         "accounts": [{"account": r["account"], "debit_in_account_currency": r["debit"], "credit_in_account_currency": r["credit"],
                                       "cost_center": cc} for r in rows]})
    je.flags.ignore_permissions = True
    je.insert()
    return "Journal Entry", je.name


def _draft_payment(doc, line, party_type, party, reason):
    if party_type not in ("Customer", "Supplier") or not isinstance(party, str) or not frappe.db.exists(party_type, party):
        frappe.throw(_("[BAD_PAYLOAD] Choose a customer or a supplier."), frappe.ValidationError)
    amount = abs(flt(line["amount"], 2))
    if amount < L.EPS:
        frappe.throw(_("[BAD_PAYLOAD] A line of 0 needs no entry."), frappe.ValidationError)
    pe = frappe.new_doc("Payment Entry")
    pe.payment_type = L.payment_type(line["amount"])
    pe.company, pe.posting_date = doc.company, getdate(line["date"])
    pe.party_type, pe.party = party_type, party
    party_acc = _party_account(doc.company, party_type, party)
    if pe.payment_type == "Receive":
        pe.paid_from, pe.paid_to = party_acc, doc.account
    else:
        pe.paid_from, pe.paid_to = doc.account, party_acc
    pe.paid_amount = pe.received_amount = amount
    pe.source_exchange_rate = pe.target_exchange_rate = 1
    pe.reference_no, pe.reference_date = (cstr(line.get("ref")) or f"{doc.name}-{line['line']}")[:140], getdate(line["date"])
    pe.remarks = cstr(f"PARIS bank statement {doc.name} line {line['line']}: {reason}")[:500]
    pe.setup_party_account_field()
    company_currency = frappe.get_cached_value("Company", doc.company, "default_currency")
    pe.party_account = party_acc
    for side in ("paid_from", "paid_to"):
        acc = frappe.get_cached_value("Account", pe.get(side), ["account_currency", "account_type"], as_dict=True) or {}
        pe.set(f"{side}_account_currency", acc.get("account_currency") or company_currency)
        pe.set(f"{side}_account_type", acc.get("account_type") or "")
    pe.party_account_currency = pe.get("paid_from_account_currency" if pe.payment_type == "Receive" else "paid_to_account_currency")
    if {pe.paid_from_account_currency, pe.paid_to_account_currency} != {company_currency}:
        frappe.throw(_("[BAD_PAYLOAD] Entries are drafted in {0} only.").format(company_currency), frappe.ValidationError)
    pe.set_missing_values()
    pe.paid_amount = pe.received_amount = amount
    pe.base_paid_amount = pe.base_received_amount = amount
    pe.flags.ignore_permissions = True
    pe.insert()
    return "Payment Entry", pe.name


@frappe.whitelist(methods=["POST"])
def create_entry(name: str, line_no: int, reason: str, counter_account: str | None = None, party_type: str | None = None, party: str | None = None):
    """The owner (default) creates the missing entry for a statement line found only in the statement (or a bank fee), after the review:
    a DRAFT Journal Entry against the account he chooses, or a DRAFT Payment Entry for a customer / supplier. Nothing is posted: the owner
    reviews and submits the draft himself. A reason, step-up, once per line, logged."""
    from paris_erp import access_control as AC
    from paris_erp.owner import is_owner

    from paris_erp import audit_log

    doc = _load(name)
    _gate(doc, "BNK-CREATE-ENTRY")
    frappe.has_permission(DT, "read", doc=doc, throw=True)
    owner = bool(is_owner(frappe.session.user))
    if not owner and (audit_log.auth_method() not in ("cookie", "bench") or audit_log.impersonator()):
        # a person the owner granted this to: in his own interactive session only (no API key / token, no impersonation); review of 11 Dec
        frappe.throw(_("[INTERACTIVE_ONLY] Creating an entry from a bank statement: in your own session only (no API key, token or other session)."),
                     frappe.PermissionError, title=_("PARIS bank reconciliation"))
    # one entry per line even when two calls race: the statement row is locked, then read again
    frappe.db.get_value(DT, doc.name, "name", for_update=True)
    doc = frappe.get_doc(DT, doc.name)
    if owner and AC.mode() == "enforce":
        if not AC._owner_himself():
            frappe.throw(_("[OWNER_ONLY] Creating an entry from a bank statement: the owner signed in as himself only (no API key or other session)."),
                         frappe.PermissionError, title=_("PARIS bank reconciliation"))
        if AC._stepup_needed():
            AC._refuse_direct("AC-STEPUP", "create an entry from a bank statement difference", why="step-up required")
    if doc.status != "Reviewed":
        frappe.throw(_("[NOT_REVIEWED] The reconciliation must be reviewed before an entry is created from it."), frappe.ValidationError)
    reason = cstr(reason).strip()
    if len(reason) < MIN_REASON:
        frappe.throw(_("[REASON_REQUIRED] Write why this entry is created (at least {0} characters).").format(MIN_REASON), frappe.ValidationError)
    r, _bal = _result(doc)
    row = next((x for x in doc.lines if cint(x.line_no) == cint(line_no)), None)
    if row is not None and row.created_entry:
        frappe.throw(_("[ALREADY_CREATED] An entry was already created for this line: {0} {1}.").format(row.created_entry_type, row.created_entry),
                     frappe.ValidationError)
    line = L.eligible_line(r, cint(line_no))
    if row is None or line is None:
        frappe.throw(_("[NOT_A_DIFFERENCE] Only a line that is in the statement and not in PARIS ERP (or a bank fee) gets an entry."), frappe.ValidationError)
    had = frappe.flags.ignore_account_permission
    frappe.flags.ignore_account_permission = True
    try:
        if party_type or party:
            vtype, vno = _draft_payment(doc, line, party_type, party, reason)
        else:
            vtype, vno = _draft_journal(doc, line, _counter_account(doc, counter_account), reason)
    finally:
        frappe.flags.ignore_account_permission = had
    row.created_entry_type, row.created_entry = vtype, vno
    _server_save(doc)
    _log("bank_statement_entry", doc, {"line": cint(line_no), "amount": line["amount"], "entry_type": vtype, "entry": vno, "draft": True,
                                       "counter_account": counter_account, "party_type": party_type, "party": party, "granted": not owner},
         reason=reason)
    return {"entry_type": vtype, "entry": vno, "docstatus": 0}


# ================================================================ the record (controller hooks)
def _norm(df, v):
    from frappe.utils import get_datetime

    ft = df.fieldtype if df else "Data"
    if ft in ("Currency", "Float", "Percent"):
        return round(flt(v), 6)
    if ft in ("Int", "Check"):
        return cint(v)
    if ft == "Datetime":
        return get_datetime(v) if v else None
    if ft == "Date":
        return getdate(v) if v else None
    return cstr(v)


def _lines_of(doc, fields):
    lm = frappe.get_meta(LINE_DT)
    return [tuple(_norm(lm.get_field(f), x.get(f)) for f in fields) for x in (doc.get("lines") or [])]


def _check_account(doc):
    acc = frappe.db.get_value("Account", doc.account, ["company", "account_type", "is_group", "disabled", "account_currency"], as_dict=True) if doc.account else None
    if not acc or acc.account_type not in ACCOUNT_TYPES or cint(acc.is_group) or cint(acc.disabled):
        frappe.throw(_("[BAD_PAYLOAD] A statement is of a Bank or Cash ledger account (not a group)."), frappe.ValidationError)
    doc.company = acc.company
    currency = frappe.get_cached_value("Company", acc.company, "default_currency")
    if acc.account_currency and currency and acc.account_currency != currency:
        # the GL balances compared are in the company currency (debit / credit); a foreign-currency account's statement is in its own
        frappe.throw(_("[BANK_CURRENCY] This account is in {0}; a statement is reconciled for an account in the company currency ({1}) only.")
                     .format(acc.account_currency, currency), frappe.ValidationError, title=_("PARIS bank reconciliation"))
    if doc.branch:
        if not frappe.db.exists("Warehouse", doc.branch):
            frappe.throw(_("[BAD_PAYLOAD] Unknown branch."), frappe.ValidationError)
        if doc.account not in branch_accounts(doc.branch):
            frappe.throw(_("[BAD_PAYLOAD] A branch's statement is of that branch's own cash account (its POS Profile's cash account)."), frappe.ValidationError)


def _check_new(doc):
    user = frappe.session.user
    if B.is_restricted(user) and not _owner_view(user):
        if not doc.branch or doc.branch not in B.user_branches(user):
            frappe.throw(_("[NOT_YOUR_BRANCH] A branch manager's statement is of one of his own branches."), frappe.PermissionError,
                         title=_("PARIS bank reconciliation"))
    _gate(doc, "BNK-UPLOAD")


def validate_doc(doc):
    """Called by the PARIS Bank Statement controller."""
    if doc.statement_type not in STATEMENT_TYPES:
        doc.statement_type = "Bank"
    if doc.from_date and doc.to_date and getdate(doc.from_date) > getdate(doc.to_date):
        frappe.throw(_("[BAD_PAYLOAD] From date is after To date."), frappe.ValidationError)
    for x in doc.lines:
        if x.kind not in L.KINDS:
            x.kind = "other"
        x.ref, x.description = cstr(x.ref)[:L.MAX_REF], cstr(x.description)[:L.MAX_DESC]
    if doc.flags.get("paris_bank_server"):
        return
    before = doc.get_doc_before_save()
    if before is not None and before.get("status") == "Reviewed":
        changed = any(_norm(doc.meta.get_field(f), doc.get(f)) != _norm(doc.meta.get_field(f), before.get(f))
                      for f in SERVER_FIELDS + LOCKED_FIELDS + INPUT_FIELDS)
        all_line = LINE_FIELDS + LINE_SERVER_FIELDS
        if changed or _lines_of(doc, all_line) != _lines_of(before, all_line):
            _not_reviewed(before)
        return
    for f in SERVER_FIELDS:
        df = doc.meta.get_field(f)
        old = before.get(f) if before is not None else (df.default if df else None)
        if _norm(df, doc.get(f)) != _norm(df, old):
            frappe.throw(_("[BANK_SERVER_FIELD] {0} is written by the server only.").format(f), frappe.PermissionError, title=_("PARIS bank reconciliation"))
    old_entries = {cint(x.get("line_no")): (cstr(x.get("created_entry_type")), cstr(x.get("created_entry"))) for x in ((before.get("lines") if before else None) or [])}
    for x in doc.lines:
        if (cstr(x.created_entry_type), cstr(x.created_entry)) != old_entries.get(cint(x.line_no), ("", "")):
            frappe.throw(_("[BANK_SERVER_FIELD] created_entry is written by the server only."), frappe.PermissionError, title=_("PARIS bank reconciliation"))
    if before is None:
        _check_account(doc)
        _check_new(doc)
        doc.status = "Draft"
        return
    for f in LOCKED_FIELDS:
        if cstr(doc.get(f)) != cstr(before.get(f)):
            frappe.throw(_("[BANK_LOCKED] {0} does not change on a statement (start a new one).").format(f), frappe.PermissionError,
                         title=_("PARIS bank reconciliation"))
    for val, flag in (("their_opening", "opening_given"), ("their_closing", "closing_given")):
        if flt(doc.get(val)) != flt(before.get(val)) and cint(doc.get(flag)) == cint(before.get(flag)):
            doc.set(flag, 1)                     # a balance typed by the accountant counts as stated
    inputs_changed = any(_norm(doc.meta.get_field(f), doc.get(f)) != _norm(doc.meta.get_field(f), before.get(f)) for f in INPUT_FIELDS)
    lines_changed = _lines_of(doc, LINE_FIELDS) != _lines_of(before, LINE_FIELDS)
    if inputs_changed or lines_changed:
        _clear_result(doc)
        doc.status = "Extracted" if doc.lines else ("Draft" if not doc.raw_rows else "Needs mapping")
    balances_changed = any(_norm(doc.meta.get_field(f), doc.get(f)) != _norm(doc.meta.get_field(f), before.get(f))
                           for f in ("their_opening", "their_closing", "opening_given", "closing_given"))
    if lines_changed or balances_changed:
        # review of 11 Dec: a line or balance changed by hand after the read is counted on the statement and in the result, and logged
        he = _mark_hand(doc)
        _log("bank_statement_hand_edit", doc, {"lines_changed": lines_changed, "balances_changed": balances_changed, "hand_edited_lines": cint(he["lines"]),
                                               "balances_hand_edited": bool(he["balances"]), "lines": len(doc.lines)})


def on_trash_doc(doc):
    frappe.throw(_("[PERMISSION] A bank statement reconciliation is never deleted (it is the record of what was checked)."), frappe.PermissionError)


# ================================================================ the file: permission, list, events
def file_permission(doc, ptype=None, user=None, **kwargs):
    """File has_permission hook: a statement's file is open only to who may view that statement (its uploader included: a blocked uploader
    loses it; a DocShare of the file or of the statement opens nothing)."""
    if doc is None or not hasattr(doc, "get"):
        return True
    user = user or frappe.session.user
    if doc.get("attached_to_doctype") == DT:
        name = doc.get("attached_to_name")
        if not name or not _can_view(user, name):
            return False
        # identical content shares one stored path: every statement of the path must be open to the user (review of 11 Dec)
        if any(not _can_view(user, st) for st in _statement_files(doc.get("file_url")) if st != name):
            return False
        if ptype == "delete":
            # never, the owner included: Frappe's File.on_trash removes the bytes from disk before any refusal can run (CI, 11 Dec)
            return False
        return ptype in (None, "read", "select", "print", "email", "export", "share") or _owner_view(user)
    for st in _statement_files(doc.get("file_url")):
        if not _can_view(user, st):
            return False
    return True


def q_file(user=None, doctype=None):
    """File list condition: the branch rule (branch.q_file) and the statements' files only for who may view their statement."""
    user = user or frappe.session.user
    base = B.q_file(user, doctype)
    own = q_statement(user)
    if own == "1=0":
        mine = "ifnull(`tabFile`.`attached_to_doctype`, '') != 'PARIS Bank Statement'"
    elif own:
        mine = (f"(ifnull(`tabFile`.`attached_to_doctype`, '') != 'PARIS Bank Statement' or `tabFile`.`attached_to_name` in "
                f"(select `tabPARIS Bank Statement`.`name` from `tabPARIS Bank Statement` where {own}))")
    else:
        mine = ""
    return " and ".join(f"({x})" for x in (base, mine) if x)


def guard_file(doc, method=None):
    """File before_validate / on_trash: a statement's file stays private, stays on its statement and is never deleted. before_validate runs
    ahead of File.validate, which would already move the file on disk to the public folder when its privacy changes."""
    def refuse(what):
        frappe.throw(_("[BANK_FILE_PRIVATE] {0}: a bank statement file stays private, on its statement.").format(what), frappe.PermissionError,
                     title=_("PARIS bank reconciliation"))
    if method == "on_trash":
        if doc.get("attached_to_doctype") == DT:
            refuse(_("Deleting it"))
        return
    if doc.get("attached_to_doctype") == DT and not cint(doc.get("is_private")):
        refuse(_("A public file on a statement"))
    before = None if doc.is_new() else doc.get_doc_before_save()
    if before is not None and before.get("attached_to_doctype") == DT:
        if doc.get("attached_to_doctype") != DT or doc.get("attached_to_name") != before.get("attached_to_name"):
            refuse(_("Moving it to another record"))
        if cstr(doc.get("file_url")) != cstr(before.get("file_url")):
            refuse(_("Changing its path"))


def guard_share(doc, method=None):
    """DocShare validate: Frappe opens a shared document whatever its has_permission hook says, so a statement and its file are never shared
    (to a person or to everyone); who may see them is the D-097 rule alone."""
    dt, name = doc.get("share_doctype"), doc.get("share_name")
    blocked = dt in DTS
    if dt == "File" and name:
        row = frappe.db.get_value("File", name, ["attached_to_doctype", "file_url"], as_dict=True)
        blocked = bool(row) and (row.attached_to_doctype == DT or bool(_statement_files(row.file_url)))
    if blocked:
        frappe.throw(_("[BANK_NO_SHARE] A bank statement and its file are not shared; the owner gives access with a permission rule."),
                     frappe.PermissionError, title=_("PARIS bank reconciliation"))


# ================================================================ the route guard
def _files_param(v):
    """The "files" parameter of frappe.core.api.file.zip_files (and the like): a JSON list of names, or of {name / file_url}."""
    try:
        items = json.loads(v) if isinstance(v, str) else v
    except ValueError:
        return [], []
    if isinstance(items, (str, dict)):
        items = [items]
    names, urls = [], []
    for x in items if isinstance(items, list) else []:
        if isinstance(x, str):
            names.append(x)
            urls.append(x)
        elif isinstance(x, dict):
            names += [x[k] for k in ("name", "file") if isinstance(x.get(k), str)]
            urls += [x[k] for k in ("file_url", "url") if isinstance(x.get(k), str)]
    return names, urls


def _file_names_of(path, fd):
    names = []
    for prefix in ("/api/resource/File/", "/api/v2/document/File/"):
        if path.startswith(prefix):
            from urllib.parse import unquote

            names.append(unquote(path[len(prefix):].split("/")[0]))
    if fd.get("doctype") == "File" and isinstance(fd.get("name"), str):
        names.append(fd.get("name"))
    names += _files_param(fd.get("files"))[0] if fd.get("files") else []
    return [n for n in names if n]


def _version_names_of(path, fd):
    names = []
    for prefix in ("/api/resource/Version/", "/api/v2/document/Version/"):
        if path.startswith(prefix):
            from urllib.parse import unquote

            names.append(unquote(path[len(prefix):].split("/")[0]))
    for key in ("name", "docname"):
        if isinstance(fd.get(key), str):
            names.append(fd.get(key))
    return [n for n in names if n]


def _refuse_version(user, path, fd, named):
    """B2 (review of 11 Dec): a Version row of an F9 record, by name or by a filter naming an F9 doctype, for anyone but the owner (Administrator
    skips the has_permission hook)."""
    if "Version" not in named and not path.startswith(("/api/resource/Version", "/api/v2/document/Version")):
        return
    texts = [path] + [v for v in fd.values() if isinstance(v, str)]
    marks = [x.lower() for x in VERSION_HIDDEN] + ["bank statement", "bank voucher claim"]
    if any(m in " ".join(texts).lower() for m in marks):
        frappe.throw(_("[PERMISSION] The bank reconciliations' history is not open to you."), frappe.PermissionError)
    for n in _version_names_of(path, fd):
        if frappe.db.get_value("Version", n, "ref_doctype") in VERSION_HIDDEN:
            frappe.throw(_("[PERMISSION] The bank reconciliations' history is not open to you."), frappe.PermissionError)


def _refuse_file_delete(path, fd, method):
    """A statement file is never deleted, by anyone (the owner and Administrator included): Frappe's File.on_trash removes the bytes from
    disk before the PARIS refusal runs (the row comes back with the rollback, the bytes do not), and remove_attach deletes with the
    permissions of the statement. So the request is refused before it reaches Frappe."""
    words = f"{path} {cstr(fd.get('cmd'))}".lower()
    if not (cstr(method).upper() == "DELETE" or any(w in words for w in ("delete", "remove_attach", "remove_file"))):
        return
    names = _file_names_of(path, fd) + [v for v in (fd.get("fid"),) if isinstance(v, str)]
    if fd.get("doctype") == "File" and fd.get("items"):
        names += _files_param(fd.get("items"))[0]
    for n in names:
        row = frappe.db.get_value("File", n, ["attached_to_doctype", "file_url"], as_dict=True)
        if row and (row.attached_to_doctype == DT or _statement_files(row.file_url)):
            frappe.throw(_("[BANK_FILE_PRIVATE] Deleting it: a bank statement file stays private, on its statement."), frappe.PermissionError,
                         title=_("PARIS bank reconciliation"))


def refuse_request(user, path, fd, method=None):
    """D-036 on every route (Frappe skips has_permission hooks for Administrator) and the statement files by their normalised path, in the
    request path or in any parameter (url encoding, dot segments, double slashes, backslashes and a query string do not hide it)."""
    from paris_erp import blind

    if not user or user == "Guest":
        return
    fd = fd or {}
    path = path or ""
    _refuse_file_delete(path, fd, method)
    if _owner_view(user):
        return
    named = blind._doctypes_named(fd) | {blind._doctype_of(path, fd)}
    if fd.get("parent") in DTS:
        named.add(fd.get("parent"))
    if named & set(DTS) and blind.owner_only_figures(user):
        frappe.throw(_("[PERMISSION] The bank reconciliations are not open to you."), frappe.PermissionError)
    _refuse_version(user, path, fd, named)
    candidates = [path] + [v for v in fd.values() if isinstance(v, str)]
    if fd.get("files"):
        candidates += _files_param(fd.get("files"))[1]
    for c in candidates:
        p = L.norm_file_url(c)
        if not L.is_file_path(p):
            continue
        for st in _statement_files(p):
            if not _can_view(user, st):
                frappe.throw(_("[PERMISSION] This file is not open to you."), frappe.PermissionError)
    for n in _file_names_of(path, fd):
        row = frappe.db.get_value("File", n, ["attached_to_doctype", "attached_to_name", "file_url"], as_dict=True)
        if not row:
            continue
        sts = ([row.attached_to_name] if row.attached_to_doctype == DT else []) + _statement_files(row.file_url)
        if any(not _can_view(user, st) for st in sts):
            frappe.throw(_("[PERMISSION] This file is not open to you."), frappe.PermissionError)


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
    if path.startswith(("/api/", "/printview", "/app/", "/private/", "/files/")) or fd.get("cmd") or "files" in path:
        refuse_request(user, path, fd, method=getattr(request, "method", None))


def after_auth():
    """ARCH-1 (as blind.after_auth): an API key / token request is authenticated after before_request; the same guard then."""
    if not getattr(frappe.local, "request", None) or not frappe.get_request_header("Authorization"):
        return
    if frappe.session.user in ("", "Guest"):
        return
    before_request()
