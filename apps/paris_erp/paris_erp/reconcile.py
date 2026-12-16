"""F8 STATEMENT RECONCILIATION (owner decision D-082). The rules are in reconcile_logic.py (and reconcile_ai.py for photos); this is the Frappe side.

- PARIS Reconciliation: one record per counterparty statement (customer or supplier, a period, the uploaded file attached to the record, the
  statement lines the owner can correct, the result). The result fields are written by the server only (the controller refuses a client value).
- Who: the owner and the accountants only (Accounts Manager / Accounts User). A PARIS cashier or branch manager never; a System Manager or
  Administrator who is neither the designated owner nor an accountant never (D-036, blind.owner_only_figures). The supplier side needs PUR-VIEW
  (cost_guard.sees_cost); exporting a supplier reconciliation needs PUR-EXPORT (capabilities: the owner in his own session).
- The file: Excel (.xlsx) / CSV with a column mapping, PDF text; a photo or a scanned PDF only through the Claude API and only when the owner
  switched PARIS Settings.reconcile_ai_extraction on (default off) and the site config holds paris_ai_api_key and paris_ai_model. The statement is
  then sent to the API for transcription only; the matching is always reconcile_logic.match. Only the file ATTACHED TO THIS RECORD is read.
- Our side: the party's GL Entries of the company (cancelled ones left out), one line per voucher; our opening balance = the GL before the period.
- Every extraction, match and export is logged (PARIS Audit Log)."""
import json

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt, getdate, now_datetime

from paris_erp import reconcile_ai as A
from paris_erp import reconcile_logic as L

DT = "PARIS Reconciliation"
LINE_DT = "PARIS Reconciliation Line"
SETTINGS = "PARIS Settings"
AI_SETTING = "reconcile_ai_extraction"
ACCOUNTANTS = ("Accounts Manager", "Accounts User")
STAFF = ("PARIS Cashier", "PARIS Branch Manager")
MAX_FILE = 10 * 1024 * 1024
MAX_RAW = 1500000
SERVER_FIELDS = ("status", "result", "raw_rows", "header_row", "column_map", "source_format", "extracted_by", "our_opening", "our_closing", "difference",
                 "matched_by", "matched_on", "matched_count", "difference_count", "only_theirs_count", "only_ours_count", "unexplained")
INPUT_FIELDS = ("party_type", "party", "company", "from_date", "to_date", "view", "flip_sign", "date_tolerance_days", "amount_tolerance", "their_opening",
                "their_closing", "opening_given", "closing_given", "source_file")
MAX_AMOUNT_TOL = 1000.0   # a larger tolerance would file real differences under "matched"
LINE_FIELDS = ("line_no", "date", "ref", "description", "amount", "balance", "kind", "needs_check")


# D-097 (Michael, 11 Dec): who may reconcile is the owner's per-person choice (PARIS Permission Rule: Grant / Ask / Block); the accountants by default.
# Fixed whatever the rule: branch staff never (a reconciliation has no branch scope: it shows a party's whole account across every branch, and a
# rule never opens another branch); D-036 company figures; the supplier side needs PUR-VIEW (the owner's capabilities); logging.
ACTIONS = {"REC-USE": ACCOUNTANTS}


def _fixed_out(user):
    from paris_erp import blind

    return blind.owner_only_figures(user) or bool(set(frappe.get_roles(user)) & set(STAFF))


# ---------------------------------------------------------------- who
def allowed(user=None, party_type=None):
    """The owner or an accountant; never branch staff; the supplier side only with PUR-VIEW."""
    from paris_erp import blind
    from paris_erp.cost_guard import sees_cost
    from paris_erp.owner import is_owner

    user = user or frappe.session.user
    if not user or user == "Guest" or blind.owner_only_figures(user):
        return False
    if not is_owner(user):          # (Administrator holds every role: he passes only as the owner, before one is designated)
        from paris_erp import permission_rules as PR

        if set(frappe.get_roles(user)) & set(STAFF) or PR.decide(user, "REC-USE", ACCOUNTANTS) != "Grant":
            return False
    return not (party_type == "Supplier" and not sees_cost(user))


def _gate(doc_or_party_type, ptype="read"):
    party_type = doc_or_party_type if isinstance(doc_or_party_type, str) else doc_or_party_type.get("party_type")
    if not allowed(frappe.session.user, party_type):
        user = frappe.session.user
        if user and user != "Guest" and not _fixed_out(user):
            from paris_erp import permission_rules as PR

            # the owner's rule (or the default) refuses: Ask alerts him, Block is logged; the old code is kept (D-072)
            PR.require("REC-USE", ACCOUNTANTS, _("Statement reconciliation"), code="PERMISSION")
        frappe.throw(_("[PERMISSION] Statement reconciliation is for the owner and the accountants (the supplier side needs PUR-VIEW)."),
                     frappe.PermissionError, title=_("PARIS reconciliation"))


def _gate_export(doc):
    from paris_erp.capabilities import has_capability

    if doc.party_type == "Supplier" and not has_capability(frappe.session.user, "PUR-EXPORT"):
        frappe.throw(_("[PERMISSION] Exporting a supplier reconciliation needs PUR-EXPORT (the owner in his own session)."), frappe.PermissionError,
                     title=_("PARIS reconciliation"))


def q_reconciliation(user=None, doctype=None):
    from paris_erp.cost_guard import sees_cost

    user = user or frappe.session.user
    if not allowed(user):
        return "1=0"
    return "" if sees_cost(user) else "`tabPARIS Reconciliation`.`party_type` = 'Customer'"


def reconciliation_permission(doc, ptype=None, user=None, **kwargs):
    if ptype == "delete":
        return False
    return allowed(user or frappe.session.user, doc.get("party_type") if doc else None)


# ---------------------------------------------------------------- the owner's AI switch (switched on by the owner only: limits._owner_changes)
def ai_ready():
    if not cint(frappe.db.get_single_value(SETTINGS, AI_SETTING)):
        frappe.throw(_("[AI_EXTRACTION_OFF] This statement is a photo or a scanned PDF. Its AI reading is off (the owner's setting); upload Excel, CSV or "
                       "a PDF with text, or type the lines."), frappe.ValidationError, title=_("PARIS reconciliation"))
    key, model = frappe.conf.get("paris_ai_api_key"), frappe.conf.get("paris_ai_model")
    if not key or not model:
        frappe.throw(_("[AI_NOT_CONFIGURED] The AI reading is on but the site has no API key or model configured."), frappe.ValidationError,
                     title=_("PARIS reconciliation"))
    return key, model


# ---------------------------------------------------------------- the file
def _attached_content(doc):
    if not doc.source_file:
        frappe.throw(_("[NO_FILE] Attach the counterparty's statement first."), frappe.ValidationError)
    # Frappe attaches a file named in an Attach field to the record on save (a loose file is taken over, a file of another record is copied
    # as a second File row with the same path), and keeps one path for identical content: so EVERY File row of this path must be a private
    # upload to a reconciliation this user may read, by someone who may reconcile that party (a file of branch staff, of an HR or other
    # record, or a public file is never read through a reconciliation).
    rows = frappe.get_all("File", filters={"file_url": doc.source_file},
                          fields=["name", "attached_to_doctype", "attached_to_name", "owner", "is_private"])
    mine = [r for r in rows if r.attached_to_doctype == DT and r.attached_to_name == doc.name]

    def fits(r):
        # the same statement may sit on two reconciliations (Frappe keeps one path for the same content), but never on another kind of
        # record, never uploaded by someone who may not reconcile that party, never a record this user may not read, never public
        if r.attached_to_doctype != DT or not r.attached_to_name or not cint(r.is_private):
            return False
        pt = doc.party_type if r.attached_to_name == doc.name else frappe.db.get_value(DT, r.attached_to_name, "party_type")
        return bool(pt) and allowed(r.owner, pt) and (r.attached_to_name == doc.name or frappe.has_permission(DT, "read", doc=r.attached_to_name))
    if not mine or not all(fits(r) for r in rows):
        frappe.throw(_("[FILE_NOT_ATTACHED] The statement file must be a private upload to this reconciliation by an accountant."), frappe.PermissionError,
                     title=_("PARIS reconciliation"))
    content = frappe.get_doc("File", mine[0].name).get_content()
    if isinstance(content, str):
        content = content.encode("utf-8")
    if not content or len(content) > MAX_FILE:
        frappe.throw(_("[BAD_FILE] The statement file is empty or larger than 10 MB."), frappe.ValidationError)
    return content


def _pdf_lines(content):
    try:
        from pypdf import PdfReader
        import io

        text = "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(content)).pages[:200])
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        if lines:
            return lines
    except Exception:  # noqa: BLE001  (a PDF pypdf cannot read: the standard-library reader below)
        pass
    return L.pdf_text_lines(content)


def _set_lines(doc, st, extracted_by):
    doc.set("lines", [])
    for ln in st["lines"]:
        doc.append("lines", {"line_no": ln["line"], "date": ln["date"], "ref": ln["ref"], "description": ln["description"], "amount": ln["amount"],
                             "balance": ln["balance"], "kind": ln["kind"] if ln["kind"] in L.KINDS else "other", "needs_check": cint(ln["check"])})
    # a new statement replaces the previous file's balances: unknown stays unknown (a Currency field cannot hold "empty", so a flag says it)
    doc.their_opening, doc.opening_given = (st["opening"], 1) if st.get("opening") is not None else (0, 0)
    doc.their_closing, doc.closing_given = (st["closing"], 1) if st.get("closing") is not None else (0, 0)
    doc.extracted_by = extracted_by
    doc.status = "Extracted"
    _clear_result(doc)


def _clear_result(doc):
    doc.result = None
    for f in ("our_opening", "our_closing", "difference", "unexplained", "matched_count", "difference_count", "only_theirs_count", "only_ours_count"):
        doc.set(f, None)
    doc.matched_by = doc.matched_on = None


def _server_save(doc):
    doc.flags.paris_reconcile_server = True
    doc.save()
    doc.flags.paris_reconcile_server = False


def _log(event, doc, details):
    from paris_erp import audit_log

    audit_log.log(event, DT, doc.name, details=dict(details, party_type=doc.party_type, party=doc.party))


def _load(name):
    if not isinstance(name, str) or not name:
        frappe.throw(_("[BAD_PAYLOAD] name is required."), frappe.ValidationError)
    return frappe.get_doc(DT, name)


@frappe.whitelist(methods=["POST"])
def extract(name: str):
    """Reads the attached statement into lines (Excel / CSV: the guessed columns, or 'Needs mapping'; PDF text; a photo or scanned PDF by AI)."""
    doc = _load(name)
    _gate(doc, "write")          # first: an owner's Ask / Block rule answers with its own message (D-097)
    frappe.has_permission(DT, "write", doc=doc, throw=True)
    content = _attached_content(doc)
    try:
        fmt = L.detect_format(content)
    except ValueError as e:
        frappe.throw(_("[BAD_FILE] {0}").format(cstr(e)), frappe.ValidationError)
    doc.source_format = fmt
    by = "file"
    if fmt in ("csv", "xlsx"):
        try:
            rows = L.read_csv(content) if fmt == "csv" else L.read_xlsx(content)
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
            doc.extracted_by = by
            doc.status = "Needs mapping"
            _server_save(doc)
            _log("reconciliation_extract", doc, {"format": fmt, "rows": len(rows), "lines": 0, "status": doc.status})
            return {"status": doc.status, "rows": rows[:30], "header_row": doc.header_row, "mapping": mapping}
        st = L.apply_mapping(rows, hdr, mapping, doc.party_type, doc.view, cint(doc.flip_sign))
    else:
        doc.raw_rows = doc.column_map = None
        doc.header_row = 0
        lines = []
        if fmt == "pdf":
            try:
                lines = _pdf_lines(content)
            except ValueError as e:
                frappe.throw(_("[BAD_FILE] {0}").format(cstr(e)), frappe.ValidationError)
        st = L.parse_text_lines(lines) if lines else {"lines": []}
        if not st["lines"]:
            key, model = ai_ready()
            try:
                rows = A.extract(content, L.mime_of(content), model=model, api_key=key)
            except ValueError as e:
                _log("reconciliation_extract", doc, {"format": fmt, "by": "ai", "failed": True})   # the file was sent: the attempt is on record
                frappe.db.commit()
                frappe.throw(_("[AI_FAILED] {0}").format(cstr(e)), frappe.ValidationError)
            by = "ai"
            st = L.apply_mapping([L.AI_HEADER] + [[r.get(k, "") for k in L.AI_HEADER] for r in rows], 0, L.guess_mapping(L.AI_HEADER), doc.party_type, doc.view,
                                 cint(doc.flip_sign))
            L.flag_unproven(st)        # a line read by the model passes on its own only when the printed running balance proves its amount
    _set_lines(doc, st, by)
    _server_save(doc)
    _log("reconciliation_extract", doc, {"format": fmt, "by": by, "lines": len(doc.lines), "to_check": sum(cint(x.needs_check) for x in doc.lines)})
    return {"status": doc.status, "lines": len(doc.lines), "extracted_by": by}


@frappe.whitelist(methods=["POST"])
def set_mapping(name: str, header_row: int, mapping: str | dict):
    """The owner's column mapping for an Excel / CSV statement (the mapping screen)."""
    doc = _load(name)
    _gate(doc, "write")          # first: an owner's Ask / Block rule answers with its own message (D-097)
    frappe.has_permission(DT, "write", doc=doc, throw=True)
    if not doc.raw_rows:
        frappe.throw(_("[BAD_PAYLOAD] Read an Excel or CSV statement first."), frappe.ValidationError)
    try:
        m = json.loads(mapping) if isinstance(mapping, str) else dict(mapping)
        m = {str(k): int(v) for k, v in m.items() if v not in (None, "")}
        rows = json.loads(doc.raw_rows)
        hdr = int(header_row)
        if not 0 <= hdr < len(rows):
            raise ValueError("header row out of range")
        st = L.apply_mapping(rows, hdr, m, doc.party_type, doc.view, cint(doc.flip_sign))
    except (ValueError, TypeError) as e:
        frappe.throw(_("[BAD_PAYLOAD] {0}").format(cstr(e)), frappe.ValidationError)
    doc.header_row, doc.column_map = hdr, json.dumps(m)
    _set_lines(doc, st, "file")
    _server_save(doc)
    _log("reconciliation_mapping", doc, {"header_row": hdr, "mapping": m, "lines": len(doc.lines)})
    return {"status": doc.status, "lines": len(doc.lines)}


# ---------------------------------------------------------------- our side
def _sign(party_type):
    return 1 if party_type == "Customer" else -1


def our_opening(doc):
    v = frappe.db.sql("select coalesce(sum(`debit` - `credit`), 0) from `tabGL Entry` where `party_type` = %(pt)s and `party` = %(p)s "
                      "and `company` = %(c)s and `is_cancelled` = 0 and `posting_date` < %(f)s",
                      {"pt": doc.party_type, "p": doc.party, "c": doc.company, "f": doc.from_date})[0][0]
    return round(_sign(doc.party_type) * flt(v), 2)


def our_lines(doc):
    rows = frappe.db.sql("select `voucher_type`, `voucher_no`, min(`posting_date`), sum(`debit` - `credit`) from `tabGL Entry` "
                         "where `party_type` = %(pt)s and `party` = %(p)s and `company` = %(c)s and `is_cancelled` = 0 "
                         "and `posting_date` between %(f)s and %(t)s group by `voucher_type`, `voucher_no`",
                         {"pt": doc.party_type, "p": doc.party, "c": doc.company, "f": doc.from_date, "t": doc.to_date})
    out = []
    for vtype, vno, date, amount in rows:
        amount = round(_sign(doc.party_type) * flt(amount), 2)
        if abs(amount) < 0.005:
            continue
        refs, kind = [vno], ("payment" if amount < 0 else "invoice")
        if vtype in ("Sales Invoice", "Purchase Invoice"):
            meta = frappe.db.get_value(vtype, vno, ["is_return", "bill_no" if vtype == "Purchase Invoice" else "po_no"], as_dict=True) or {}
            kind = "return" if cint(meta.get("is_return")) else "invoice"
            extra = meta.get("bill_no") or meta.get("po_no")
            if extra:
                refs.append(extra)
        elif vtype == "Payment Entry":
            ref_no = frappe.db.get_value(vtype, vno, "reference_no")
            if ref_no:
                refs.append(ref_no)
        elif vtype == "Journal Entry":
            kind = "other" if amount > 0 else "payment"
            ref_no = frappe.db.get_value(vtype, vno, "cheque_no")
            if ref_no:
                refs.append(ref_no)
        out.append({"voucher_type": vtype, "voucher_no": vno, "date": getdate(date), "amount": amount, "refs": refs, "kind": kind})
    return out


def _their_lines(doc):
    return [{"line": cint(x.line_no) or i, "date": str(getdate(x.date)) if x.date else "", "ref": cstr(x.ref), "description": cstr(x.description),
             "amount": flt(x.amount, 2), "balance": None, "kind": x.kind or "other", "check": cint(x.needs_check)}
            for i, x in enumerate(doc.lines, start=1)]


@frappe.whitelist(methods=["POST"])
def run_match(name: str):
    """Matches the statement lines against our ledger (reconcile_logic.match) and stores the result."""
    doc = _load(name)
    _gate(doc, "write")          # first: an owner's Ask / Block rule answers with its own message (D-097)
    frappe.has_permission(DT, "write", doc=doc, throw=True)
    theirs = _their_lines(doc)
    if not theirs:
        frappe.throw(_("[NO_LINES] The statement has no lines yet."), frappe.ValidationError)
    to_check = [t["line"] for t in theirs if t["check"]]
    if to_check:
        frappe.throw(_("[LINES_TO_CHECK] Check the sign of lines {0} and untick 'Needs check' first.").format(", ".join(map(str, to_check[:20]))),
                     frappe.ValidationError)
    inside, outside = L.split_period(theirs, doc.from_date, doc.to_date)
    result = L.match(inside, our_lines(doc), date_tol=cint(doc.date_tolerance_days), amount_tol=flt(doc.amount_tolerance))
    bal = L.balances(result, flt(doc.their_opening) if cint(doc.opening_given) else None,
                     flt(doc.their_closing) if cint(doc.closing_given) else None, our_opening(doc))
    result["outside_period"] = outside
    result["balances"] = bal
    doc.result = json.dumps(result, default=str, ensure_ascii=False)
    doc.our_opening, doc.our_closing, doc.difference, doc.unexplained = bal["our_opening"], bal["our_closing"], bal["difference"], bal["unexplained"]
    doc.matched_count = len(result["matched"])
    doc.difference_count = len(result["amount_differences"])
    doc.only_theirs_count = len(result["only_theirs"])
    doc.only_ours_count = len(result["only_ours"])
    doc.matched_by, doc.matched_on, doc.status = frappe.session.user, now_datetime(), "Matched"
    _server_save(doc)
    _log("reconciliation_match", doc, {"matched": doc.matched_count, "amount_differences": doc.difference_count, "only_theirs": doc.only_theirs_count,
                                       "only_ours": doc.only_ours_count, "difference": doc.difference})
    return {"status": doc.status, "difference": doc.difference, "unexplained": doc.unexplained}


def _head(doc):
    return {"party_type": doc.party_type, "party": doc.party, "from_date": str(doc.from_date), "to_date": str(doc.to_date)}


def _result(doc):
    if doc.status != "Matched" or not doc.result:
        frappe.throw(_("[NOT_MATCHED] Run the matching first."), frappe.ValidationError)
    r = json.loads(doc.result)
    return r, r.get("balances")


@frappe.whitelist(methods=["GET", "POST"])
def report_html(name: str):
    """The result on screen (escaped HTML; the form shows it)."""
    doc = _load(name)
    _gate(doc, "read")          # first: an owner's Ask / Block rule answers with its own message (D-097)
    frappe.has_permission(DT, "read", doc=doc, throw=True)
    r, bal = _result(doc)
    return L.export_html(_head(doc), r, bal)


@frappe.whitelist(methods=["GET", "POST"])
def export(name: str, fmt: str = "xlsx"):
    """The result as Excel or PDF (formula-safe cells; escaped HTML). A supplier export needs PUR-EXPORT. Logged."""
    doc = _load(name)
    _gate(doc, "read")          # first: an owner's Ask / Block rule answers with its own message (D-097)
    frappe.has_permission(DT, "read", doc=doc, throw=True)
    _gate_export(doc)
    if fmt not in ("xlsx", "pdf"):
        frappe.throw(_("[BAD_PAYLOAD] fmt must be xlsx or pdf."), frappe.ValidationError)
    r, bal = _result(doc)
    if fmt == "xlsx":
        from frappe.utils.xlsxutils import make_xlsx

        content = make_xlsx(L.export_rows(_head(doc), r, bal), "Reconciliation").getvalue()
    else:
        from frappe.utils.pdf import get_pdf

        content = get_pdf(f"<html><head><meta charset='utf-8'></head><body>{L.export_html(_head(doc), r, bal)}</body></html>")
    _log("reconciliation_export", doc, {"format": fmt})
    frappe.response["filename"] = f"reconciliation-{doc.name}.{fmt}"
    frappe.response["filecontent"] = content
    frappe.response["type"] = "binary"
    return None


# ---------------------------------------------------------------- the record (controller hooks)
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


def validate_doc(doc):
    """Called by the PARIS Reconciliation controller. The result fields are the server's; any change of an input clears the result."""
    if doc.party_type not in ("Customer", "Supplier"):
        frappe.throw(_("[BAD_PAYLOAD] Party type must be Customer or Supplier."), frappe.ValidationError)
    if doc.view not in ("their_books", "our_books"):
        doc.view = "their_books"
    if doc.from_date and doc.to_date and getdate(doc.from_date) > getdate(doc.to_date):
        frappe.throw(_("[BAD_PAYLOAD] From date is after To date."), frappe.ValidationError)
    if cint(doc.date_tolerance_days) < 0 or cint(doc.date_tolerance_days) > 31 or not 0 <= flt(doc.amount_tolerance) <= MAX_AMOUNT_TOL:
        frappe.throw(_("[BAD_PAYLOAD] Tolerances: 0 to 31 days, an amount from 0 to {0}.").format(MAX_AMOUNT_TOL), frappe.ValidationError)
    for x in doc.lines:
        if x.kind not in L.KINDS:
            x.kind = "other"
        x.ref, x.description = cstr(x.ref)[:L.MAX_REF], cstr(x.description)[:L.MAX_DESC]
    if doc.flags.get("paris_reconcile_server"):
        return
    before = doc.get_doc_before_save()
    for f in SERVER_FIELDS:
        df = doc.meta.get_field(f)
        old = before.get(f) if before is not None else (df.default if df else None)
        if _norm(df, doc.get(f)) != _norm(df, old):
            frappe.throw(_("[RECONCILE_SERVER_FIELD] {0} is written by the server only.").format(f), frappe.PermissionError, title=_("PARIS reconciliation"))
    if before is None:
        doc.status = "Draft"
        return
    inputs_changed = any(_norm(doc.meta.get_field(f), doc.get(f)) != _norm(doc.meta.get_field(f), before.get(f)) for f in INPUT_FIELDS)
    lm = frappe.get_meta(LINE_DT)
    old_lines = [tuple(_norm(lm.get_field(f), x.get(f)) for f in LINE_FIELDS) for x in before.get("lines") or []]
    new_lines = [tuple(_norm(lm.get_field(f), x.get(f)) for f in LINE_FIELDS) for x in doc.lines]
    for val, flag in (("their_opening", "opening_given"), ("their_closing", "closing_given")):
        if flt(doc.get(val)) != flt(before.get(val)) and cint(doc.get(flag)) == cint(before.get(flag)):
            doc.set(flag, 1)                     # a balance typed by the accountant counts as stated
    inputs_changed = inputs_changed or any(cint(doc.get(f)) != cint(before.get(f)) for f in ("opening_given", "closing_given"))
    if inputs_changed or old_lines != new_lines:
        if doc.source_file != before.get("source_file"):
            doc.raw_rows = doc.column_map = doc.source_format = None
        _clear_result(doc)
        doc.status = "Extracted" if doc.lines else "Draft"
