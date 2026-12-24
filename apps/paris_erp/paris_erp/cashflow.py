"""F26 30-DAY CASH FLOW FORECAST / توقع الكاش ٣٠ يوم (owner decision D-085). The rules are in cashflow_logic.py; this is the Frappe side.

- get_forecast (read only): per company, today's Cash + Bank balance (ledger accounts of type Cash or Bank, up to today; the F10 cheque accounts
  left out when they are set, their open cheques count on their dates instead), then day by day to day 30: supplier dues (submitted Purchase
  Invoices still owed, by their payment schedule), customer dues (submitted Sales Invoices still owed, by their payment schedule or the F7 due
  date when that field exists) at the on-time share, the overdue part at the overdue collection share, open cheques (F10, when installed), the
  average sales money of each weekday (the Cash / Bank side of submitted Sales Invoices of the last 8 weeks) and the average daily branch
  expense (F12 posted expenses, when installed); the lowest balance and the warning under the owner's threshold.
  Sources that are not on this base (employee advances F16, payroll, fixed obligations F34) are listed in `sources` as absent; when one of
  their doctypes exists but is not read yet it is listed as present_not_read, so the owner sees it is missing from the forecast.
  Nothing here writes a document, a ledger entry or a price.
- /paris-cashflow: the phone page (Arabic, right to left). It holds no figure; it asks get_forecast and writes the answer as text only.

Who (D-097, permission_rules): action CASHFLOW-VIEW, DEFAULT = nobody: the owner only. The owner may Grant / Ask / Block it per person (for
every company; a branch rule has no meaning here: the forecast is company-wide). Fixed (not configurable): Guest; Administrator and a non-owner
System Manager who is no accountant once an owner is designated ([COMPANY_FIGURES], D-036); Administrator otherwise when he is not the owner;
a PARIS cashier or branch manager and every branch-restricted user (company-wide money is never shown to branch staff), whatever their rule.
A refusal carries no figure. The minimum balance is the owner's setting (PARIS Settings, permission level 1, fresh reason, logged before /
after, his own session and step-up once designated)."""
import datetime as dt
import secrets

import frappe
from frappe import _
from frappe.utils import add_days, cstr, flt, getdate, nowdate
from werkzeug.wrappers import Response

from paris_erp import branch as B
from paris_erp import cashflow_logic as L
from paris_erp import permission_rules as PR
from paris_erp import settings_read

ACTION = "CASHFLOW-VIEW"
DEFAULT_ROLES = ()                      # owner only by default (D-085)
CASHIER_ROLE = "PARIS Cashier"
PATH = "paris-cashflow"
CHEQUE_DT = "PARIS Cheque"              # F10 (paris-f-cheques)
EXPENSE_DT = "PARIS Branch Expense"     # F12 (paris-f-expenses)
CHEQUE_ACCOUNTS = ("cheque_collection_account", "cheque_issued_account")
OTHER_SOURCES = {"advances": ("PARIS Employee Advance", "Employee Advance"), "payroll": ("Salary Slip", "PARIS Payroll"),
                 "obligations": ("PARIS Obligation", "PARIS Fixed Obligation")}
REFUSED_PAGE = ('<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
                '<title>PARIS</title></head><body style="font-family:system-ui,sans-serif;padding:30px;text-align:center">'
                '<p>الصفحة دي للمالك بس، أو لحد هو سمحله.</p><p><a href="/app">رجوع</a></p></body></html>')


def _is_owner(user):
    from paris_erp.owner import is_owner

    return bool(is_owner(user))


# ---------------------------------------------------------------- who
def _fixed_out(user):
    from paris_erp import blind
    from paris_erp.cost_guard import STAFF_ROLES

    if not user or user == "Guest":
        return "NOT_ALLOWED"
    if blind.owner_only_figures(user):
        return "COMPANY_FIGURES"
    if user == "Administrator":
        return "NOT_ALLOWED"
    if set(frappe.get_roles(user)) & (set(STAFF_ROLES) | {CASHIER_ROLE}):
        return "NOT_ALLOWED"                 # branch staff never see the company's money, whatever their rule
    if B.is_restricted(user):
        return "NOT_ALLOWED"                 # a branch-restricted user reads no company-wide figure
    return None


def refusal(user=None):
    """None when the user may see the forecast now, else the code: COMPANY_FIGURES / NOT_ALLOWED / ASK_OWNER. Writes nothing."""
    user = user or frappe.session.user
    if _is_owner(user):
        return None
    fixed = _fixed_out(user)
    if fixed:
        return fixed
    d = PR.decide(user, ACTION, DEFAULT_ROLES)
    return None if d == "Grant" else ("ASK_OWNER" if d == "Ask" else "NOT_ALLOWED")


def has_permission(what):
    """The gate of every whitelisted call here. Refuses (PermissionError, no figure in the message) with [COMPANY_FIGURES] (D-036),
    [NOT_ALLOWED] (fixed rules, Block) or [ASK_OWNER] (Ask: logged, the owner alerted)."""
    user = frappe.session.user
    if _is_owner(user):
        return True
    fixed = _fixed_out(user)
    if fixed == "COMPANY_FIGURES":
        frappe.throw(_("[COMPANY_FIGURES] {0}: the company's cash figures are the owner's (D-036).").format(what), frappe.PermissionError, title=_("PARIS"))
    if fixed:
        frappe.throw(_("[NOT_ALLOWED] {0}: you do not have this permission.").format(what), frappe.PermissionError, title=_("PARIS"))
    PR.require(ACTION, DEFAULT_ROLES, what)          # Ask: [ASK_OWNER], logged, the owner alerted; Block: [NOT_ALLOWED]
    return True


# ---------------------------------------------------------------- the owner's setting
def threshold():
    try:
        return L.norm_threshold(settings_read.raw(L.THRESHOLD_FIELD))
    except ValueError:
        return 0.0


def validate_settings(doc, method=None):
    """PARIS Settings validate: the minimum balance is the owner's alone (fresh reason, logged before and after through limits.py), with his
    own session and step-up once an owner is designated and the access guard enforces."""
    from paris_erp import limits

    if limits._skip():
        return
    f = L.THRESHOLD_FIELD
    if doc.get(f) in (None, ""):
        doc.set(f, L.DEFAULTS[f])
    stored = settings_read.raw(f)
    a = flt(L.DEFAULTS[f] if stored in (None, "") else stored)
    if abs(a - flt(doc.get(f))) <= 1e-9:
        return
    if not _is_owner(frappe.session.user):
        from paris_erp import audit_log

        audit_log.defer("control_change_refused", "PARIS Settings", "PARIS Settings", reason="cash flow minimum balance",
                        details={"control": "cash flow minimum balance", "fields": f, "user": frappe.session.user})
        frappe.throw(_("[OWNER_ONLY] Only the owner changes the minimum cash balance."), frappe.PermissionError, title=_("PARIS"))
    from paris_erp import access_control as AC
    from paris_erp import audit_log, stepup
    from paris_erp.owner import owner_account

    if owner_account() and AC.mode() == "enforce":
        if not AC._owner_himself():
            AC._refuse_direct("AC-STEPUP", "change of the minimum cash balance", why="owner session required")
        if audit_log.auth_method() != "bench" and stepup.needed():
            AC._refuse_direct("AC-STEPUP", "change of the minimum cash balance", why="step-up required")
    try:
        L.norm_threshold(doc.get(f))
    except ValueError as e:
        frappe.throw(_("[BAD_PAYLOAD] {0}").format(cstr(e)), frappe.ValidationError, title=_("PARIS"))
    changed = {f: [a, flt(doc.get(f))]}
    info = doc.flags.get("paris_limit_change")
    if info:
        info["changes"].update(changed)
    else:
        before = doc.get_doc_before_save() or frappe._dict({limits.SETTINGS_REASON: settings_read.raw(limits.SETTINGS_REASON)})
        limits._require(doc, limits.SETTINGS_REASON, changed, before, False, "PARIS Settings")


# ---------------------------------------------------------------- the data (read only)
def _chunks(seq, n=500):
    seq = list(seq)
    for i in range(0, len(seq), n):
        yield tuple(seq[i:i + n])


def _doctype(name):
    return bool(frappe.db.exists("DocType", name))


def _has_field(doctype, field):
    try:
        return bool(frappe.get_meta(doctype).has_field(field))
    except Exception:  # noqa: BLE001
        return False


def _cheque_accounts():
    out = []
    for f in CHEQUE_ACCOUNTS:
        v = cstr(settings_read.raw(f) or "").strip()
        if v:
            out.append(v)
    return tuple(out) or ("",)


def opening(company, today):
    """Today's balance of the company's Cash and Bank ledger accounts (the F10 cheque accounts left out)."""
    r = frappe.db.sql("""select coalesce(sum(gle.debit - gle.credit), 0) from `tabGL Entry` gle join `tabAccount` acc on acc.name = gle.account
                         where gle.company = %(c)s and gle.is_cancelled = 0 and gle.posting_date <= %(t)s and acc.is_group = 0
                         and acc.account_type in ('Cash', 'Bank') and gle.account not in %(x)s""",
                      {"c": company, "t": today, "x": _cheque_accounts()})
    return flt(r[0][0]) if r else 0.0


def sales_history(company, today):
    """{day: money in from sales}: the Cash / Bank side of submitted Sales Invoices (paid at the till), returns' refunds subtracted."""
    rows = frappe.db.sql("""select gle.posting_date as d, sum(gle.debit - gle.credit) as v from `tabGL Entry` gle
                            join `tabAccount` acc on acc.name = gle.account
                            where gle.company = %(c)s and gle.is_cancelled = 0 and gle.voucher_type = 'Sales Invoice'
                            and gle.posting_date >= %(a)s and gle.posting_date < %(t)s and acc.is_group = 0
                            and acc.account_type in ('Cash', 'Bank') and gle.account not in %(x)s
                            group by gle.posting_date""",
                         {"c": company, "a": add_days(today, -L.HISTORY_DAYS), "t": today, "x": _cheque_accounts()}, as_dict=True)
    return {getdate(r.d): flt(r.v) for r in rows}


def _schedules(parenttype, names):
    out = {}
    for part in _chunks(names):
        for r in frappe.get_all("Payment Schedule", filters={"parenttype": parenttype, "parent": ["in", list(part)]},
                                fields=["parent", "due_date", "payment_amount"]):
            if r.due_date:
                out.setdefault(r.parent, []).append((getdate(r.due_date), flt(r.payment_amount)))
    return out


def _dues(doctype, company, f7=False):
    """[(due, amount)] still owed on the company's submitted invoices of this doctype (no return)."""
    fields = ["name", "posting_date", "due_date", "grand_total", "rounded_total", "outstanding_amount"] + (["paris_due_date"] if f7 else [])
    invs = frappe.get_all(doctype, filters={"docstatus": 1, "company": company, "outstanding_amount": [">", L.TOL]}, fields=fields)
    sched = _schedules(doctype, [i.name for i in invs])
    out = []
    for i in invs:
        total = flt(i.rounded_total) or flt(i.grand_total)
        due = getdate(i.due_date or i.posting_date)
        if f7 and i.get("paris_due_date"):
            out += [(getdate(i.paris_due_date), flt(i.outstanding_amount))]
            continue
        out += L.allocate(total, i.outstanding_amount, sched.get(i.name, []), due)
    return out


def collection_history(company, today, f7=False):
    """The customer invoices of the collection window with their payments (Payment / Journal Entries against them, by date)."""
    fields = ["name", "posting_date", "due_date", "grand_total", "rounded_total"] + (["paris_due_date"] if f7 else [])
    invs = frappe.get_all("Sales Invoice", filters={"docstatus": 1, "is_return": 0, "company": company,
                                                    "posting_date": ["between", [add_days(today, -(L.RATE_FROM + 366)), add_days(today, -L.RATE_TO)]]},
                          fields=fields)
    pays = {}
    for part in _chunks([i.name for i in invs]):
        for p in frappe.db.sql("""select against_voucher_no as inv, posting_date as d, sum(amount) as v from `tabPayment Ledger Entry`
                                  where delinked = 0 and against_voucher_type = 'Sales Invoice' and against_voucher_no in %(n)s
                                  and voucher_type in ('Payment Entry', 'Journal Entry') group by against_voucher_no, posting_date""",
                               {"n": part}, as_dict=True):
            pays.setdefault(p.inv, []).append((getdate(p.d), -flt(p.v)))
    out = []
    for i in invs:
        due = getdate((f7 and i.get("paris_due_date")) or i.due_date or i.posting_date)
        out.append({"due": due, "amount": flt(i.rounded_total) or flt(i.grand_total), "payments": pays.get(i.name, [])})
    return out


def cheques(company):
    if not _doctype(CHEQUE_DT):
        return [], 0, "absent"
    rows = frappe.get_all(CHEQUE_DT, filters={"company": company, "status": ["in", ["Pending Confirmation", "In Hand", "Deposited"]]},
                          fields=["direction", "status", "amount", "cheque_date"])
    flows, pending = L.cheque_flows(rows)
    return flows, pending, "read"


def expense_history(company, today):
    if not _doctype(EXPENSE_DT):
        return {}, "absent"
    out = {}
    for r in frappe.get_all(EXPENSE_DT, filters={"company": company, "status": "Posted",
                                                 "expense_date": ["between", [add_days(today, -L.HISTORY_DAYS), add_days(today, -1)]]},
                            fields=["expense_date", "amount"]):
        d = getdate(r.expense_date)
        out[d] = out.get(d, 0.0) + flt(r.amount)
    return out, "read"


def sources():
    out = {"cheques_f10": "read" if _doctype(CHEQUE_DT) else "absent", "expenses_f12": "read" if _doctype(EXPENSE_DT) else "absent",
           "due_dates_f7": "read" if _has_field("Sales Invoice", "paris_due_date") else "absent"}
    for key, names in OTHER_SOURCES.items():
        out[key] = "present_not_read" if any(_doctype(n) for n in names) else "absent"
    return out


def company_forecast(company, today, limit):
    f7 = _has_field("Sales Invoice", "paris_due_date")
    notes = []
    rates = L.collection_rates(collection_history(company, today, f7), today)
    on_time, overdue_rate, n = L.rates_or_default(rates)
    notes += n
    dated, overdue_total = [], 0.0
    for d, a in _dues("Sales Invoice", company, f7):
        if d <= today:
            overdue_total += a
        else:
            dated.append({"kind": "customers_due", "date": d, "amount": a})
    dated += [{"kind": "suppliers", "date": d, "amount": a} for d, a in _dues("Purchase Invoice", company)]
    chq, pending, _src = cheques(company)
    dated += chq
    if pending:
        notes.append("PENDING_CHEQUES_LEFT_OUT")
    exp, _src = expense_history(company, today)
    f = L.forecast(today, opening(company, today), limit, dated, L.weekday_average(sales_history(company, today), today),
                   L.daily_average(exp, today), overdue_total, (on_time, overdue_rate))
    f.update({"company": company, "currency": frappe.get_cached_value("Company", company, "default_currency"), "notes": notes,
              "pending_cheques": pending, "overdue_now": round(overdue_total, 2),
              "rates": {"on_time": round(on_time, 4), "overdue": round(overdue_rate, 4), "invoices": rates["invoices"]},
              "warning": L.warning_text(f["first_below"])})
    return _plain(f)


def _plain(x):
    if isinstance(x, dict):
        return {k: _plain(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_plain(v) for v in x]
    if isinstance(x, (dt.date, dt.datetime)):
        return str(x)[:10]
    return x


# ---------------------------------------------------------------- the screen (API)
@frappe.whitelist(methods=["GET", "POST"])
def get_forecast(company=None):
    """توقع الكاش ٣٠ يوم: per company, day by day, with the lowest balance and the warning under the owner's threshold. Read only."""
    try:
        c = L.scalar_arg(company)
    except ValueError:
        frappe.throw(_("[BAD_PAYLOAD] company must be plain text."), frappe.ValidationError, title=_("PARIS"))
    has_permission(_("Seeing the cash flow forecast"))
    if c and not frappe.db.exists("Company", c):
        frappe.throw(_("[BAD_PAYLOAD] There is no such company."), frappe.ValidationError, title=_("PARIS"))
    today = getdate(nowdate())
    limit = threshold()
    names = [c] if c else frappe.get_all("Company", pluck="name", order_by="name asc")
    return {"today": str(today), "horizon": L.HORIZON, "threshold": limit, "companies": [company_forecast(n, today, limit) for n in names],
            "sources": sources(), "labels": L.LABELS_AR}


# ---------------------------------------------------------------- the phone page


def _with_nav(html):
    """MENU (24 Dec): the fixed bar and «رجوع» (public/js/paris_nav.js, inlined with this page's nonce; paris_erp.menu.with_nav)."""
    from paris_erp import menu

    return menu.with_nav(html)


class CashflowPage:
    """hooks.page_renderer: /paris-cashflow (the owner, or a person he granted CASHFLOW-VIEW). The page holds no figure."""

    def __init__(self, path=None, http_status_code=None):
        self.path = (path or "").strip("/ ")

    def can_render(self):
        return self.path == PATH

    @staticmethod
    def _headers(r, nonce=None):
        r.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
        r.headers["X-Frame-Options"] = "DENY"
        r.headers["X-Content-Type-Options"] = "nosniff"
        r.headers["Referrer-Policy"] = "same-origin"
        if nonce:
            r.headers["Content-Security-Policy"] = (f"default-src 'self'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; img-src 'self' data:; "
                                                    "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        return r

    def render(self):
        user = frappe.session.user
        if not user or user == "Guest":
            r = Response("", status=302)
            r.headers["Location"] = "/login?redirect-to=/" + PATH
            return self._headers(r)
        if refusal(user):
            return self._headers(Response(REFUSED_PAGE, status=403, mimetype="text/html"))
        nonce = secrets.token_urlsafe(16)
        with open(frappe.get_app_path("paris_erp", "public", "html", "cashflow.html"), encoding="utf-8") as fh:
            body = _with_nav(fh.read()).replace("{{NONCE}}", nonce)
        return self._headers(Response(body, status=200, mimetype="text/html"), nonce)

