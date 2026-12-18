"""F17 PRE-MONTH-CLOSE CHECKLIST (owner decision D-083). The rules are in month_close_logic.py; this is the Frappe side.

- checklist(month, company): per company and branch, what is not settled for that month (each line: a count and the list it opens). A line whose
  feature is not installed is skipped (feature detection: SOURCES in month_close_logic, probed here); a line whose source fails is shown as an
  error and, when it blocks, counts as open (fail closed). Counts only: no amount is shown to anyone.
- close_month(month, company, waivers): the OWNER, signed in as himself, with a fresh step-up code. Every blocking line still open needs a written
  reason (waiver). The lock is ERPNext's own Accounting Period for that company and month, closing every period-closing doctype, with NO exempted
  role: nobody posts in it (the owner and Administrator included) until he reopens it. Closing again does nothing (idempotent).
- reopen_month(month, company, reason): the owner, step-up, a reason: the period is disabled (never deleted). Logged.
- explain_cash_difference(closing, explanation): a cash difference of a closed shift gets its written explanation (once, never edited; not after
  the month is closed). The explanation is a PARIS Audit Log row (append-only, sealed).
- guard_period: a PARIS month lock (an Accounting Period named "PARIS MCL ...") is changed or deleted only through close / reopen, whoever asks
  (Administrator, an Accounts Manager, the owner from the desk form). Another Accounting Period over a month PARIS closed: no exempted role
  (anyone), no insert / change by anyone but the owner (Fable review B1). Another period never counts as a PARIS close.
- guard_document (Fable review B2 / B3): a document of a locked doctype (ERPNext's period-closing doctypes and the POS documents) dated in a
  month PARIS closed is not saved, submitted, cancelled, changed after submit, re-dated or deleted, whoever asks ([MONTH_CLOSED]).
Who may do what is the owner's per-person choice (D-097, permission_rules); ACTIONS are the defaults. Fixed: branch isolation, D-036 (no chain-wide
counts for Administrator / a System Manager who is no accountant once an owner is designated), and the close / reopen themselves need the owner's
own step-up (a Grant to someone else does not replace it: [OWNER_STEPUP])."""
import json

import frappe
from frappe import _
from frappe.utils import add_days, cstr, flt, getdate

from paris_erp import branch as B
from paris_erp import clock
from paris_erp import month_close_logic as M
from paris_erp import permission_rules as PR
from paris_erp import settings_read

AP = "Accounting Period"
SETTING = "month_close_blocking"
EXPLAINED = "cash_difference_explained"
ACCOUNTANTS = ("Accounts Manager", "Accounts User")
# D-097: the actions of this feature and their DEFAULT roles; the owner changes them per person (PARIS Permission Rule)
ACTIONS = {
    "MCL-VIEW": ("Accounts Manager", "Accounts User", "System Manager", B.MANAGER_ROLE),     # a branch manager: his branches' lines only
    "MCL-EXPLAIN": ("Accounts Manager", "Accounts User", B.MANAGER_ROLE),                   # explain a cash difference (own branch)
    "MCL-CLOSE": (),                                                                         # the owner only (always Grant)
    "MCL-REOPEN": (),
}
DRAFTS = {          # doctype -> fields that name its branch, in order (a POS Profile is turned into its warehouse)
    "Sales Invoice": ("pos_profile", "set_warehouse"), "POS Invoice": ("pos_profile", "set_warehouse"),
    "Purchase Invoice": ("set_warehouse",), "Purchase Receipt": ("set_warehouse",), "Delivery Note": ("set_warehouse",),
    "Stock Entry": ("from_warehouse", "to_warehouse"), "Payment Entry": (), "Journal Entry": (),
}
CHEQUE_OPEN = ("Pending Confirmation", "In Hand", "Deposited")
PENDING_WORDS = ("Draft", "Pending", "Pending Approval", "Awaiting Approval", "Submitted")
F4_WORDS = ("Submitted", "Awaiting Approval", "Pending Approval")
UNPOSTED_CLOSING = ("Queued", "Failed")
MAX_NAMES = 50


def _skip():
    return bool(frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch or frappe.flags.in_uninstall)


def _allowed(action, user=None, branch=None):
    return PR.decide(user or frappe.session.user, action, ACTIONS[action], branch) == "Grant"


def has_permission(action, what, branch=None, name=None):
    """The permission gate of every method here (D-097): refuses unless the owner's rule (or the default) is Grant."""
    return PR.require(action, ACTIONS[action], what, branch=branch, reference=(AP, name) if name else None)


def _bad(msg):
    frappe.throw(_("[BAD_PAYLOAD] {0}").format(msg), frappe.ValidationError, title=_("PARIS month close"))


# ---------------------------------------------------------------- settings (owner only, limits.py logs the change with its reason)
def blocking():
    try:
        return M.parse_blocking(settings_read.raw(SETTING))
    except ValueError:
        return frozenset(M.LINE_IDS)          # a damaged setting: every line blocks (fail closed)


def validate_settings(doc, method=None):
    if _skip():
        return
    try:
        M.parse_blocking(doc.get(SETTING))
    except ValueError as e:
        _bad(_("{0}: {1}. Known lines: {2}, or none.").format(SETTING, cstr(e), ", ".join(M.LINE_IDS)))


# ---------------------------------------------------------------- feature detection
def probe(src):
    kind = M.SOURCES[src]
    if kind[0] == "doctype":
        return bool(frappe.db.exists("DocType", kind[1])) and frappe.db.table_exists(kind[1])
    if kind[0] == "field":
        return bool(frappe.db.exists("DocType", kind[1])) and frappe.get_meta(kind[1]).has_field(kind[2])
    return False


# ---------------------------------------------------------------- the counters: each returns rows {line, company, branch, count[, names]}
def _wh_company(wh, cache):
    if wh not in cache:
        cache[wh] = frappe.db.get_value("Warehouse", wh, "company") if wh else None
    return cache[wh]


def _branch(row, fields):
    for f in fields:
        v = row.get(f)
        if not v:
            continue
        return B.branch_of_profile(v) if f == "pos_profile" else v
    return None


def _group(line, items):
    """items: (company, branch, name) -> rows with counts and the first names (for the links / the explain buttons)."""
    out = {}
    for company, branch, name in items:
        r = out.setdefault((company, branch), {"line": line, "company": company, "branch": branch, "count": 0, "names": []})
        r["count"] += 1
        if name and len(r["names"]) < MAX_NAMES:
            r["names"].append(name)
    return list(out.values())


def _has(dt, field):
    return frappe.get_meta(dt).has_field(field)


def c_drafts(companies, start, end):
    items = []
    for dt, bf in DRAFTS.items():
        if not frappe.db.exists("DocType", dt):
            continue
        fields = ["name", "company"] + [f for f in bf if _has(dt, f)]
        for r in frappe.get_all(dt, filters={"docstatus": 0, "company": ["in", companies], "posting_date": ["between", [start, end]]},
                                fields=fields, limit_page_length=0):
            items.append((r.company, _branch(r, bf), f"{dt}|{r.name}"))
    return _group("drafts", items)


def c_open_shifts(companies, start, end):
    rows = frappe.get_all("POS Opening Entry", filters={"docstatus": 1, "status": "Open", "company": ["in", companies],
                                                        "period_start_date": ["<=", f"{end} 23:59:59"]},
                          fields=["name", "company", "pos_profile"], limit_page_length=0)
    return _group("open_shifts", [(r.company, B.branch_of_profile(r.pos_profile), r.name) for r in rows])


def c_pos_unposted(companies, start, end):
    """Fable review: POS sales not in the books yet: a POS Closing Entry of the month in draft, Queued or Failed (its consolidation did not run),
    and a submitted POS Invoice of the month not consolidated into a Sales Invoice."""
    seen, items = set(), []
    flt_ = {"company": ["in", companies], "posting_date": ["between", [start, end]]}
    for r in (frappe.get_all("POS Closing Entry", filters=dict(flt_, docstatus=0), fields=["name", "company", "pos_profile"], limit_page_length=0)
              + frappe.get_all("POS Closing Entry", filters=dict(flt_, docstatus=1, status=["in", list(UNPOSTED_CLOSING)]),
                               fields=["name", "company", "pos_profile"], limit_page_length=0)):
        if r.name not in seen:
            seen.add(r.name)
            items.append((r.company, B.branch_of_profile(r.pos_profile), f"POS Closing Entry|{r.name}"))
    if frappe.db.exists("DocType", "POS Invoice"):
        for r in frappe.get_all("POS Invoice", filters=dict(flt_, docstatus=1, consolidated_invoice=["is", "not set"]),
                                fields=["name", "company", "pos_profile", "set_warehouse"], limit_page_length=0):
            items.append((r.company, _branch(r, ("pos_profile", "set_warehouse")), f"POS Invoice|{r.name}"))
    return _group("pos_unposted", items)


def _difference_closings(companies, start, end):
    rows = frappe.get_all("POS Closing Entry", filters={"docstatus": 1, "company": ["in", companies], "posting_date": ["between", [start, end]]},
                          fields=["name", "company", "pos_profile"], limit_page_length=0)
    if not rows:
        return []
    names = [r.name for r in rows]
    diff = {d.parent for d in frappe.get_all("POS Closing Entry Detail", filters={"parenttype": "POS Closing Entry", "parent": ["in", names]},
                                             fields=["parent", "difference"], limit_page_length=0) if abs(flt(d.difference)) >= 0.01}
    return [r for r in rows if r.name in diff]


def _explained(names):
    if not names:
        return set()
    return set(frappe.get_all("PARIS Audit Log", filters={"event": EXPLAINED, "reference_doctype": "POS Closing Entry", "reference_name": ["in", list(names)]},
                              pluck="reference_name", limit_page_length=0))


def c_cash_diff(companies, start, end):
    rows = _difference_closings(companies, start, end)
    done = _explained([r.name for r in rows])
    return _group("cash_diff", [(r.company, B.branch_of_profile(r.pos_profile), r.name) for r in rows if r.name not in done])


def c_bank(companies, start, end):
    dt = M.SOURCES["F9"][1]
    rows = frappe.get_all(dt, filters={"company": ["in", companies], "from_date": ["<=", end], "to_date": [">=", start]},
                          fields=["name", "company", "branch", "status", "only_statement_count", "only_erp_count", "amount_difference_count"],
                          limit_page_length=0)
    items = []
    for r in rows:
        n = int(r.only_statement_count or 0) + int(r.only_erp_count or 0) + int(r.amount_difference_count or 0)
        if r.status not in ("Matched", "Reviewed"):
            n += 1                     # a statement not matched yet: one line to settle
        items += [(r.company, r.branch or None, r.name)] * n
    return _group("bank_unreconciled", items)


def c_cheques(companies, start, end):
    dt = M.SOURCES["F10"][1]
    due = frappe.get_all(dt, filters={"company": ["in", companies], "status": ["in", list(CHEQUE_OPEN)], "cheque_date": ["<=", end]},
                         fields=["name", "company", "branch"], limit_page_length=0)
    bounced = frappe.get_all(dt, filters={"company": ["in", companies], "status": "Bounced", "closed_on": ["between", [start, end]]},
                             fields=["name", "company", "branch"], limit_page_length=0)
    return (_group("cheques_due", [(r.company, r.branch or None, r.name) for r in due])
            + _group("cheques_bounced", [(r.company, r.branch or None, r.name) for r in bounced]))


def c_expenses(companies, start, end):
    """F12 is not merged yet: its doctype is read by its meta (status, a date, company / branch when present). Checked again when F12 lands."""
    dt = M.SOURCES["F12"][1]
    if not _has(dt, "status"):
        raise ValueError(f"{dt} has no status field")
    filters = {"status": ["in", M.status_words(frappe.get_meta(dt).get_field("status").options, PENDING_WORDS)]}
    datef = next((f for f in ("posting_date", "expense_date", "date") if _has(dt, f)), None)
    if datef:
        filters[datef] = ["<=", end]
    fields = ["name"] + [f for f in ("company", "branch") if _has(dt, f)]
    if "company" not in fields and "branch" not in fields:
        raise ValueError(f"{dt} names no company or branch")
    cache, items = {}, []
    for r in frappe.get_all(dt, filters=filters, fields=fields, limit_page_length=0):
        co = r.get("company") or _wh_company(r.get("branch"), cache)
        if co in companies:
            items.append((co, r.get("branch") or None, r.name))
    return _group("expenses_pending", items)


def c_returns(companies, start, end):
    dt = M.SOURCES["F13"][1]
    filters = {"kind": "Awaiting Credit Note", "status": "Open"}
    if _has(dt, "return_date"):
        filters["return_date"] = ["<=", end]
    cache, items = {}, []
    for r in frappe.get_all(dt, filters=filters, fields=["name", "branch", "return_receipt"], limit_page_length=0):
        co = (frappe.db.get_value("Purchase Receipt", r.return_receipt, "company") if r.return_receipt else None) or _wh_company(r.branch, cache)
        if co in companies:
            items.append((co, r.branch or None, r.name))
    return _group("returns_no_credit", items)


def c_stocktake(companies, start, end, f4=False):
    rows = frappe.get_all("Stock Reconciliation", filters={"docstatus": 0, "company": ["in", companies], "posting_date": ["between", [start, end]]},
                          fields=["name", "company", "set_warehouse"], limit_page_length=0)
    items = [(r.company, r.set_warehouse or None, f"Stock Reconciliation|{r.name}") for r in rows]
    if f4:
        dt = M.SOURCES["F4"][1]
        if not _has(dt, "status"):          # Fable review: a guessed doctype without a status is an error (blocking), never silently skipped
            raise ValueError(f"{dt} has no status field")
        words = M.status_words(frappe.get_meta(dt).get_field("status").options, F4_WORDS)
        fields = ["name"] + [f for f in ("company", "branch") if _has(dt, f)]
        if len(fields) == 1:
            raise ValueError(f"{dt} names no company or branch")
        cache = {}
        for r in frappe.get_all(dt, filters={"status": ["in", words]}, fields=fields, limit_page_length=0):
            co = r.get("company") or _wh_company(r.get("branch"), cache)
            if co in companies:
                items.append((co, r.get("branch") or None, f"{dt}|{r.name}"))
    return _group("stocktake_pending", items)


def c_negative(companies, start, end):
    """Today's stock (a Bin holds no history): items with a negative quantity, per warehouse of the company."""
    cache, items = {}, []
    for r in frappe.get_all("Bin", filters={"actual_qty": ["<", 0]}, fields=["warehouse", "item_code"], limit_page_length=0):
        co = _wh_company(r.warehouse, cache)
        if co in companies:
            items.append((co, r.warehouse, r.item_code))
    return _group("negative_stock", items)


def c_no_season(companies, start, end):
    rows = frappe.get_all("Purchase Invoice", filters={"docstatus": ["<", 2], "company": ["in", companies], "posting_date": ["between", [start, end]]},
                          fields=["name", "company", "set_warehouse"], limit_page_length=0)
    if not rows:
        return []
    missing = set(frappe.get_all("Purchase Invoice Item", filters={"parenttype": "Purchase Invoice", "parent": ["in", [r.name for r in rows]],
                                                                   "paris_season": ["is", "not set"]}, pluck="parent", limit_page_length=0))
    return _group("no_season", [(r.company, r.set_warehouse or None, r.name) for r in rows if r.name in missing])


def c_overdue(companies, start, end):
    """Customers with a submitted invoice still owed after its due date, as at the month's last day (F7 gives every credit invoice its due date)."""
    rows = frappe.get_all("Sales Invoice", filters={"docstatus": 1, "is_return": 0, "company": ["in", companies], "outstanding_amount": [">", 0],
                                                    "due_date": ["<=", end]},
                          fields=["customer", "company", "pos_profile", "set_warehouse"], limit_page_length=0)
    seen = {(r.company, _branch(r, ("pos_profile", "set_warehouse")), r.customer) for r in rows}
    return _group("overdue_customers", sorted(seen, key=lambda x: (x[0], x[1] or "", x[2])))


COUNTERS = {     # line -> counter (a counter that serves two lines is listed under the first; see _rows)
    "drafts": c_drafts, "open_shifts": c_open_shifts, "pos_unposted": c_pos_unposted, "cash_diff": c_cash_diff, "bank_unreconciled": c_bank, "cheques_due": c_cheques,
    "expenses_pending": c_expenses, "returns_no_credit": c_returns, "stocktake_pending": c_stocktake, "negative_stock": c_negative,
    "no_season": c_no_season, "overdue_customers": c_overdue,
}
SHARED = {"cheques_bounced": "cheques_due"}


def _rows(companies, start, end, available, errors=None):
    rows, errors = [], dict(errors or {})
    for line, fn in COUNTERS.items():
        if not available.get(line) or line in errors:      # a line whose feature check failed is already an error (open when it blocks)
            continue
        try:
            frappe.db.savepoint("paris_mcl_count")
            got = fn(companies, start, end, f4=_f4()) if fn is c_stocktake else fn(companies, start, end)
            rows += got
        except Exception as exc:  # noqa: BLE001
            frappe.db.rollback(save_point="paris_mcl_count")
            errors[line] = cstr(exc)[:200] or type(exc).__name__
            frappe.log_error(title=f"paris_erp month close: {line}", message=cstr(exc)[:500])
    for line, base in SHARED.items():
        if base in errors:
            errors[line] = errors[base]
    return rows, errors


def _f4():
    return probe("F4")          # Fable review: a failing F4 check makes the stocktake line an error (inside _rows), not "F4 absent"


def _available():
    """(available lines, errors of the lines whose feature check failed)."""
    errors = {}
    return M.available_lines(probe, errors), errors


# ---------------------------------------------------------------- links (the list each line opens)
def _links(line, start, end, company):
    s, e = str(start), str(end)
    per = {"posting_date": ["between", [s, e]], "company": company}
    if line == "drafts":
        return [{"doctype": dt, "filters": dict(per, docstatus=0)} for dt in DRAFTS]
    if line == "open_shifts":
        return [{"doctype": "POS Opening Entry", "filters": {"status": "Open", "docstatus": 1, "company": company}}]
    if line == "pos_unposted":
        return [{"doctype": "POS Closing Entry", "filters": dict(per, status=["in", ["Draft"] + list(UNPOSTED_CLOSING)])},
                {"doctype": "POS Invoice", "filters": dict(per, docstatus=1, consolidated_invoice=["is", "not set"])}]
    if line == "cash_diff":
        return [{"doctype": "POS Closing Entry", "filters": dict(per, docstatus=1)}]
    if line == "bank_unreconciled":
        return [{"doctype": M.SOURCES["F9"][1], "filters": {"company": company, "from_date": ["<=", e], "to_date": [">=", s]}}]
    if line == "cheques_due":
        return [{"doctype": M.SOURCES["F10"][1], "filters": {"company": company, "status": ["in", list(CHEQUE_OPEN)], "cheque_date": ["<=", e]}}]
    if line == "cheques_bounced":
        return [{"doctype": M.SOURCES["F10"][1], "filters": {"company": company, "status": "Bounced", "closed_on": ["between", [s, e]]}}]
    if line == "expenses_pending":
        return [{"doctype": M.SOURCES["F12"][1], "filters": {"status": ["in", list(PENDING_WORDS)]}}]
    if line == "returns_no_credit":
        return [{"doctype": M.SOURCES["F13"][1], "filters": {"kind": "Awaiting Credit Note", "status": "Open"}}]
    if line == "stocktake_pending":
        return [{"doctype": "Stock Reconciliation", "filters": dict(per, docstatus=0)}]
    if line == "negative_stock":
        return [{"doctype": "Bin", "filters": {"actual_qty": ["<", 0]}}]
    if line == "no_season":
        return [{"doctype": "Purchase Invoice", "filters": dict(per, docstatus=["<", 2])}]
    if line == "overdue_customers":
        return [{"doctype": "Sales Invoice", "filters": {"company": company, "docstatus": 1, "outstanding_amount": [">", 0], "due_date": ["<=", e]}}]
    return []


# ---------------------------------------------------------------- the lock
def _periods(company):
    out = []
    for p in frappe.get_all(AP, filters={"company": company}, fields=["name", "period_name", "start_date", "end_date", "disabled", "exempted_role"],
                            limit_page_length=0):
        closed = set(frappe.get_all("Closed Document", filters={"parenttype": AP, "parent": p.name, "closed": 1}, pluck="document_type", limit_page_length=0))
        out.append({"name": p.name, "period_name": p.period_name, "start_date": getdate(p.start_date), "end_date": getdate(p.end_date),
                    "disabled": int(p.disabled or 0), "exempted_role": p.exempted_role or None, "closed": closed})
    return out


def _required():
    return [d for d in M.closed_doctypes(frappe.get_hooks("period_closing_doctypes")) if frappe.db.exists("DocType", d)]


def lock_name(company, date):
    """The PARIS lock (our own enabled Accounting Period) of the company covering the date, or None (Fable review B1: another period is never a
    PARIS close, whatever it closes)."""
    if not company or not date:
        return None
    d = getdate(date)
    rows = frappe.get_all(AP, filters={"company": company, "disabled": 0, "start_date": ["<=", d], "end_date": [">=", d]},
                          fields=["name", "period_name", "start_date", "end_date", "disabled"], limit_page_length=0)
    return M.lock_for([dict(r, start_date=getdate(r.start_date), end_date=getdate(r.end_date)) for r in rows], d)


def is_locked(company, date):
    """True when the PARIS lock covers the date (our period only)."""
    return bool(lock_name(company, date))


def _set_closed(ap, required):
    have = {r.document_type: r for r in ap.get("closed_documents") or []}
    for dt in required:
        if dt in have:
            have[dt].closed = 1
        else:
            ap.append("closed_documents", {"document_type": dt, "closed": 1})


def _save_period(ap):
    ap.flags.ignore_permissions = True
    ap.flags.paris_month_close = True
    try:
        if ap.is_new():
            ap.insert()
        else:
            ap.save()
    except frappe.ValidationError as exc:
        if "Overlap" in type(exc).__name__ or "overlap" in cstr(exc).lower():
            frappe.throw(_("[PERIOD_OVERLAP] Another Accounting Period of this company overlaps the month: {0}").format(cstr(exc)[:200]),
                         frappe.ValidationError, title=_("PARIS month close"))
        raise
    return ap.name


def _ap_dict(x):
    if not x:
        return None
    return {"name": x.get("name"), "period_name": x.get("period_name"), "exempted_role": x.get("exempted_role") or None,
            "disabled": int(x.get("disabled") or 0), "start_date": getdate(x.get("start_date")) if x.get("start_date") else None,
            "end_date": getdate(x.get("end_date")) if x.get("end_date") else None}


def guard_period(doc, method=None, *args, **kwargs):
    """doc_events on Accounting Period. A PARIS month lock is changed, disabled, renamed or deleted only by close_month / reopen_month. Another
    Accounting Period that overlaps a month PARIS closed (Fable review B1 c, fixed): no exempted role (anyone, the owner included); no insert,
    change or rename by anyone but the owner. Whether accountants may make Accounting Periods at all stays Michael's decision."""
    if _skip() or doc.flags.get("paris_month_close"):
        return
    from paris_erp import audit_log

    stored = None if doc.is_new() else frappe.db.get_value(AP, doc.name, ["name", "period_name", "start_date", "end_date", "company", "exempted_role",
                                                                         "disabled"], as_dict=True)
    if M.is_ours(doc.get("period_name")) or (stored and M.is_ours(stored.period_name)):
        audit_log.defer("month_lock_change_refused", AP, doc.name, reason=method or "change",
                        details={"control": "month lock", "attempt": method, "period": (stored and stored.period_name) or doc.get("period_name")})
        frappe.throw(_("[MONTH_LOCK] A PARIS month lock is changed only through the month close page (close / reopen by the owner, with step-up)."),
                     frappe.PermissionError, title=_("PARIS month close"))
    if method == "on_trash":
        return                  # deleting another period never loosens a PARIS lock
    company = doc.get("company") or (stored and stored.company)
    if not company:
        return
    from paris_erp.owner import is_owner

    why = M.foreign_period_refusal(_ap_dict(doc), _ap_dict(stored), _periods(company), bool(is_owner(frappe.session.user)))
    if not why:
        return
    audit_log.defer("month_lock_change_refused", AP, doc.name, reason=method or "change",
                    details={"control": "period over a closed month", "attempt": method, "why": why, "period": doc.get("period_name"),
                             "exempted_role": doc.get("exempted_role"), "user": frappe.session.user})
    if why == "exempted_role":
        msg = _("[MONTH_LOCK] An Accounting Period over a month the owner closed cannot carry an exempted role (nobody posts in a closed month).")
    else:
        msg = _("[MONTH_LOCK] An Accounting Period over a month the owner closed is made or changed by the owner only.")
    frappe.throw(msg, frappe.PermissionError, title=_("PARIS month close"))


def _auto_dated(doc):
    """A draft whose controller puts today's date on it in validate (set_posting_time off): its typed date is not the one it will carry."""
    return doc.docstatus == 0 and doc.meta.has_field("set_posting_time") and not doc.get("set_posting_time")


def guard_document(doc, method=None, *args, **kwargs):
    """Fable review B2 / B3 (doc_events on M.LOCKED_DOCTYPES, first in each list). ERPNext's period check runs on validate only and on GL rows:
    a cancel with no GL row (a transfer inside one stock account, perpetual inventory off), an update after submit, a delete or a POS document
    (no GL) went through. The PARIS lock refuses them all, whoever asks (Administrator and the owner included: he reopens the month first).
    The new date (save / submit) and the stored date (any change, cancel, delete) are both checked."""
    if _skip() or doc.doctype not in M.LOCKED_DOCTYPES:
        return
    if method == "before_validate" and doc.doctype in M.ERPNEXT_PERIOD_DOCTYPES:
        return                  # ERPNext's own validate hook answers first (ClosedAccountingPeriod); this guard runs again on validate
    if doc.doctype == "Asset" and doc.get("asset_type") == "Existing Asset":
        return
    field = M.lock_date_field(doc.doctype)
    company = doc.get("company")
    dates = []
    if method in ("validate", "before_submit") or (method == "before_validate" and not _auto_dated(doc)):
        dates.append((company, doc.get(field)))
    if not doc.is_new():
        stored = frappe.db.get_value(doc.doctype, doc.name, [field, "company"], as_dict=True) if frappe.get_meta(doc.doctype).has_field(field) else None
        if stored:
            dates.append((stored.company, stored.get(field)))
        elif method not in ("validate", "before_submit", "before_validate"):
            dates.append((company, doc.get(field)))
    for co, d in dates:
        name = lock_name(co, d)
        if not name:
            continue
        from paris_erp import audit_log

        audit_log.defer("month_closed_refused", doc.doctype, None if doc.is_new() else doc.name, reason=method or "change",
                        details={"control": "month lock", "attempt": method, "date": str(d), "period": name, "user": frappe.session.user})
        frappe.throw(_("[MONTH_CLOSED] {0} {1} is dated {2}, in a month the owner closed ({3}): it is not saved, submitted, cancelled, changed or "
                       "deleted until he reopens the month.").format(_(doc.doctype), doc.name if not doc.is_new() else "", d, name),
                     frappe.PermissionError, title=_("PARIS month close"))


# ---------------------------------------------------------------- whitelisted: the checklist
def _scope(user):
    """None for a chain-wide reader; else the branches whose lines this person may see (MCL-VIEW per branch)."""
    if not B.is_restricted(user):
        return None
    return [b for b in B.user_branches(user) if _allowed("MCL-VIEW", user, b)]


@frappe.whitelist(methods=["GET", "POST"])
def checklist(month: str | None = None, company: str | None = None):
    user = frappe.session.user
    branches = _scope(user)
    if branches is None or not branches:
        has_permission("MCL-VIEW", _("The pre-month-close checklist"))
    if branches is None:
        from paris_erp import blind

        if blind.owner_only_figures(user):
            blind._closed(_("The pre-month-close checklist of the whole chain"))
    today = clock.today()
    if not month:
        prev = add_days(today.replace(day=1), -1)
        month = f"{prev:%Y-%m}"
    try:
        start, end = M.month_bounds(month, today, ended=False)
    except ValueError as e:
        _bad(cstr(e))
    cache = {}
    if branches is None:
        companies = sorted(frappe.get_all("Company", pluck="name"))
    else:
        companies = sorted({c for c in (_wh_company(b, cache) for b in branches) if c})
    if company:
        if company not in companies:
            frappe.throw(_("[NOT_YOUR_BRANCH] That company is not one of your branches'."), frappe.PermissionError, title=_("PARIS month close"))
        companies = [company]
    if not companies:
        return {"month": f"{start:%Y-%m}", "start": str(start), "end": str(end), "companies": [], "is_owner": False}
    available, perr = _available()
    rows, errors = _rows(companies, start, end, available, perr)
    rows = M.scope_rows(rows, branches)
    blk = blocking()
    from paris_erp.owner import is_owner

    owner = bool(is_owner(user))
    out = []
    for co in companies:
        s = M.summarize(rows, co, blk, available, errors)
        names = {}
        for r in rows:
            if r["company"] == co and r["line"] == "cash_diff":
                names.setdefault(r.get("branch") or "", []).extend(r.get("names") or [])
        lines = []
        for k in M.LINE_IDS:
            x = s[k]
            item = {"id": k, "ar": x["ar"], "en": x["en"], "source": x["source"], "available": x["available"], "blocking": x["blocking"],
                    "error": x["error"], "total": x["total"], "by_branch": [{"branch": b or None, "count": n} for b, n in sorted(x["by_branch"].items())],
                    "links": _links(k, start, end, co) if x["available"] else []}
            if k == "cash_diff":
                item["closings"] = {b or "": v for b, v in names.items()}
            lines.append(item)
        periods = _periods(co)
        state, pname = M.plan_close(periods, start, end, _required())
        out.append({"company": co, "closed": state == "noop", "period": pname if state == "noop" else None, "lines": lines,
                    "open_blocking": M.open_blocking(s)})
    return {"month": f"{start:%Y-%m}", "start": str(start), "end": str(end), "companies": out, "is_owner": owner,
            "ended": end < today, "scope": "chain" if branches is None else "branches"}


# ---------------------------------------------------------------- whitelisted: close and reopen (the owner, step-up)
def _owner_gate(action, what):
    """After the D-097 gate (has_permission, in the caller): the fixed guard: the act itself is the owner's own, signed in as himself with a
    fresh step-up code. A Grant to anyone else cannot replace his step-up (a step-up code exists for the owner only)."""
    from paris_erp import access_control as AC
    from paris_erp.owner import is_owner, owner_account

    user = frappe.session.user
    if not is_owner(user):
        from paris_erp import audit_log

        audit_log.defer("permission_refused", AP, None, reason=what, details={"action": action, "user": user, "fixed": "owner step-up"})
        frappe.throw(_("[OWNER_STEPUP] {0}: the owner does this himself, with his step-up code (a permission rule cannot hand it over).").format(what),
                     frappe.PermissionError, title=_("PARIS month close"))
    if owner_account() and AC.mode() == "enforce":
        if not AC._owner_himself():
            frappe.throw(_("[OWNER_ONLY] {0}: the owner signed in as himself only (no API key, token or other session).").format(what),
                         frappe.PermissionError, title=_("PARIS month close"))
        if AC._stepup_needed():
            AC._refuse_direct("AC-STEPUP", what, why="step-up required")


def _company(company):
    if not company or not frappe.db.exists("Company", company):
        _bad(_("Unknown company."))
    frappe.db.sql("select `name` from `tabCompany` where `name` = %(c)s for update", {"c": company})     # one close / reopen of a company at a time
    return company


def _month(month):
    try:
        return M.month_bounds(month, clock.today(), ended=True)
    except ValueError as e:
        _bad(cstr(e))


def _parse_waivers(waivers):
    if isinstance(waivers, str):
        try:
            waivers = json.loads(waivers) if waivers.strip() else {}
        except ValueError:
            _bad(_("waivers must be a JSON object {line: reason}."))
    return waivers


@frappe.whitelist(methods=["POST"])
def close_month(month: str, company: str, waivers: str | dict | None = None):
    """Closes the month of a company: an Accounting Period closing every period-closing doctype, no exempted role. Owner, step-up, waivers."""
    from paris_erp import audit_log

    what = _("Closing the month {0} of {1}").format(cstr(month)[:7], cstr(company)[:140])
    has_permission("MCL-CLOSE", what)          # D-097 first (Ask: the owner is asked; Block: refused)
    _owner_gate("MCL-CLOSE", what)
    start, end = _month(month)
    company = _company(company)
    required = _required()
    state, name = M.plan_close(_periods(company), start, end, required)
    if state == "noop":
        return {"status": "already_closed", "period": name, "month": f"{start:%Y-%m}", "company": company}
    if state == "overlap":
        frappe.throw(_("[PERIOD_OVERLAP] Accounting Period {0} overlaps this month without closing it: change it first.").format(name),
                     frappe.ValidationError, title=_("PARIS month close"))
    available, perr = _available()
    rows, errors = _rows([company], start, end, available, perr)
    s = M.summarize(rows, company, blocking(), available, errors)
    open_blk = M.open_blocking(s)
    try:
        clean, problems = M.check_waivers(open_blk, _parse_waivers(waivers))
    except ValueError as e:
        _bad(cstr(e))
    if problems:
        frappe.throw(_("[WAIVER_REQUIRED] Blocking lines still open need a written reason of at least {0} characters each: {1}").format(
            M.MIN_REASON, ", ".join(problems)), frappe.ValidationError, title=_("PARIS month close"))
    if state == "enable":
        ap = frappe.get_doc(AP, name)
        ap.disabled = 0
    else:
        ap = frappe.new_doc(AP)
        ap.period_name = M.period_name(frappe.get_cached_value("Company", company, "abbr") or company, start)
        ap.company, ap.start_date, ap.end_date, ap.disabled = company, start, end, 0
    ap.exempted_role = None              # nobody posts in a closed month, the owner included: he reopens it first
    _set_closed(ap, required)
    pname = _save_period(ap)
    counts = {k: s[k]["total"] for k in M.LINE_IDS if s[k]["available"]}
    for k, why in clean.items():
        audit_log.log("month_close_waiver", AP, pname, reason=why, details={"line": k, "count": open_blk.get(k), "month": f"{start:%Y-%m}",
                                                                            "company": company})
    audit_log.log("month_closed", AP, pname, reason=_("month {0} closed").format(f"{start:%Y-%m}"),
                  details={"month": f"{start:%Y-%m}", "company": company, "action": state, "period": pname, "waived": clean,
                           "open_blocking": open_blk, "counts": counts, "errors": sorted(errors), "blocking": sorted(blocking()),
                           "closed_doctypes": required, "exempted_role": None})
    return {"status": "closed", "period": pname, "month": f"{start:%Y-%m}", "company": company, "waived": sorted(clean)}


@frappe.whitelist(methods=["POST"])
def reopen_month(month: str, company: str, reason: str):
    """Reopens a month the owner closed: its Accounting Period is disabled (kept). Owner, step-up, a reason, logged."""
    from paris_erp import audit_log

    what = _("Reopening the month {0} of {1}").format(cstr(month)[:7], cstr(company)[:140])
    has_permission("MCL-REOPEN", what)          # D-097 first (Ask: the owner is asked; Block: refused)
    _owner_gate("MCL-REOPEN", what)
    reason = " ".join(cstr(reason).split())
    if len(reason) < M.MIN_REASON:
        frappe.throw(_("[REASON_REQUIRED] Write why the month is reopened (at least {0} characters).").format(M.MIN_REASON), frappe.ValidationError)
    start, end = _month(month)
    company = _company(company)
    state, name = M.plan_reopen(_periods(company), start, end)
    if state == "noop":
        return {"status": "not_closed", "month": f"{start:%Y-%m}", "company": company}
    if state == "foreign":
        frappe.throw(_("[NOT_OUR_LOCK] The month is locked by Accounting Period {0}, which the month close page did not make.").format(name),
                     frappe.ValidationError, title=_("PARIS month close"))
    ap = frappe.get_doc(AP, name)
    ap.disabled = 1
    _save_period(ap)
    audit_log.log("month_reopened", AP, name, reason=reason, details={"month": f"{start:%Y-%m}", "company": company, "period": name})
    return {"status": "reopened", "period": name, "month": f"{start:%Y-%m}", "company": company}


# ---------------------------------------------------------------- whitelisted: explaining a cash difference
@frappe.whitelist(methods=["POST"])
def explain_cash_difference(closing: str, explanation: str):
    from paris_erp import audit_log

    c = frappe.db.get_value("POS Closing Entry", closing, ["name", "docstatus", "company", "pos_profile", "posting_date"], as_dict=True) if closing else None
    branch = B.branch_of_profile(c.pos_profile) if c else None
    has_permission("MCL-EXPLAIN", _("Explaining a cash difference"), branch=branch)
    user = frappe.session.user
    if not c:
        _bad(_("Unknown shift closing."))
    if B.is_restricted(user) and (not branch or branch not in B.user_branches(user)):
        frappe.throw(_("[NOT_YOUR_BRANCH] A shift closing of another branch."), frappe.PermissionError, title=_("PARIS month close"))
    frappe.db.sql("select `name` from `tabPOS Closing Entry` where `name` = %(n)s for update", {"n": c.name})       # one explanation at a time
    if c.docstatus != 1 or c.name not in {r.name for r in _difference_closings([c.company], getdate(c.posting_date), getdate(c.posting_date))}:
        _bad(_("This shift closing has no cash difference to explain."))
    if _explained([c.name]):
        frappe.throw(_("[ALREADY_EXPLAINED] This difference is already explained; an explanation is never changed."), frappe.ValidationError,
                     title=_("PARIS month close"))
    if is_locked(c.company, c.posting_date):
        frappe.throw(_("[MONTH_CLOSED] The month of this closing is closed: the owner reopens it first."), frappe.PermissionError,
                     title=_("PARIS month close"))
    text = " ".join(cstr(explanation).split())
    if len(text) < M.MIN_REASON:
        frappe.throw(_("[REASON_REQUIRED] Write the explanation (at least {0} characters).").format(M.MIN_REASON), frappe.ValidationError)
    audit_log.log(EXPLAINED, "POS Closing Entry", c.name, reason=text[:1000], branch=branch, pos_profile=c.pos_profile,
                  details={"posting_date": str(c.posting_date), "company": c.company})
    return {"closing": c.name, "explained": True}
