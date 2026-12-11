"""F11 MONTHLY STATEMENT FOR WHOLESALE CUSTOMERS (owner decision D-083): the rules, in pure Python (no Frappe), tested by
tests/paris/test_statement_logic.py. The Frappe side is paris_erp/statements.py.

Figures of one customer for a period, from his ledger rows (GL Entry of the party, cancelled rows excluded):
  opening      balance (debit - credit) of every row before the period
  invoices     debits of his sales invoices in the period
  returns      credits of his credit notes (returns) in the period
  payments     credits of payment entries, minus their debits (money paid back), plus what was paid at an invoice, minus what was paid back
               at a return
  adjustments  every other row in the period (journal entries: a bounced cheque, a write-off, ...), debit - credit
  closing      opening + invoices - returns - payments + adjustments (= his ledger balance at the end of the period)
Overdue part (at the end of the period): what is still open on invoices whose due date has passed, after any credit he holds (payments on
account, unallocated credit notes) is applied to his oldest debts first; never above the closing balance, never below zero."""
import datetime as _dt
import hashlib
import html as _html
import json
import posixpath
import re
import secrets
from urllib.parse import unquote

# D-097: the actions of this feature and their DEFAULT roles; the owner changes them per person (PARIS Permission Rule)
ACTIONS = {
    "STM-VIEW": ("Accounts Manager", "Accounts User", "PARIS Branch Manager"),   # a branch manager: only customers sold in his branches alone
    "STM-GENERATE": ("Accounts Manager", "Accounts User"),
    "STM-APPROVE": (),                                                         # the owner only, unless he grants it to a person
}
PERIODS = ("Previous month", "Previous 3 months", "Last 30 days")
FLAGS = ("Default", "Always", "Never")
MAX_DAY = 28
DEFAULTS = {"statements_enabled": 0, "statement_day": 1, "statement_period": "Previous month"}   # OFF on a fresh install: the owner switches it on
SETTING_FIELDS = ("statements_enabled", "statement_day", "statement_period", "statement_customer_group")
FIGURES = ("opening", "invoices", "returns", "payments", "adjustments", "closing")
KIND_AR = {"invoice": "فاتورة", "return": "مرتجع", "payment": "دفعة", "adjustment": "تسوية"}


def _date(v):
    if isinstance(v, _dt.datetime):
        return v.date()
    if isinstance(v, _dt.date):
        return v
    return _dt.date.fromisoformat(str(v)[:10])


def _num(v):
    return float(v or 0)


def _kind(r):
    vt = r.get("voucher_type")
    if vt == "Sales Invoice":
        return "return" if int(r.get("is_return") or 0) else "invoice"
    if vt == "Payment Entry":
        return "payment"
    return "adjustment"


def _cancelled(r):
    """A cancelled document (ERPNext marks its rows and their reversal is_cancelled) is not in a statement."""
    try:
        return bool(int(r.get("is_cancelled") or 0))
    except (TypeError, ValueError):
        return False


def _on(v):
    """On / off of a setting: a blank, a missing or an unreadable value is OFF."""
    if isinstance(v, (bool, int, float)):
        return 1 if v else 0
    try:
        return 1 if int(float(str(v).strip())) else 0
    except (TypeError, ValueError):
        return 0


def _check_period(period_from, period_to):
    f, t = _date(period_from), _date(period_to)
    if f > t:
        raise ValueError("the period starts after it ends")
    return f, t


def figures(rows, period_from, period_to):
    f, t = _check_period(period_from, period_to)
    out = dict.fromkeys(FIGURES, 0.0)
    for r in rows:
        if _cancelled(r):
            continue
        day = _date(r["posting_date"])
        if day > t:
            continue
        dr, cr = _num(r.get("debit")), _num(r.get("credit"))
        if day < f:
            out["opening"] += dr - cr
            continue
        k = _kind(r)
        if k == "invoice":
            out["invoices"] += dr
            out["payments"] += cr
        elif k == "return":
            out["returns"] += cr
            out["payments"] -= dr
        elif k == "payment":
            out["payments"] += cr - dr
        else:
            out["adjustments"] += dr - cr
    out = {k: round(v, 2) for k, v in out.items()}
    out["closing"] = round(out["opening"] + out["invoices"] - out["returns"] - out["payments"] + out["adjustments"], 2)
    return {k: (0.0 if v == 0 else v) for k, v in out.items()}


def worth_statement(fig):
    """A statement is made when the customer owes or holds something, or had any movement in the period."""
    return any(abs(_num(fig.get(k))) >= 0.005 for k in FIGURES)


def lines(rows, period_from, period_to, opening):
    """One line per document in the period (date order), with the running balance from the opening balance."""
    f, t = _check_period(period_from, period_to)
    by = {}
    for r in rows:
        if _cancelled(r):
            continue
        day = _date(r["posting_date"])
        if day < f or day > t:
            continue
        key = (r.get("voucher_type"), r.get("voucher_no"))
        ln = by.get(key)
        if ln is None:
            ln = by[key] = {"posting_date": day, "voucher_type": key[0], "voucher_no": key[1], "kind": _kind(r), "debit": 0.0, "credit": 0.0}
        ln["posting_date"] = min(ln["posting_date"], day)
        ln["debit"] += _num(r.get("debit"))
        ln["credit"] += _num(r.get("credit"))
    out, bal = [], _num(opening)
    for ln in sorted(by.values(), key=lambda x: (x["posting_date"], str(x["voucher_no"]))):
        ln["debit"], ln["credit"] = round(ln["debit"], 2), round(ln["credit"], 2)
        bal = round(bal + ln["debit"] - ln["credit"], 2)
        ln["balance"] = bal
        out.append(ln)
    return out


def overdue(items, as_of, closing):
    """items: {voucher_no, due_date, outstanding}; a positive outstanding is owed (due on due_date), a negative one is credit he holds."""
    as_of = _date(as_of)
    credit = -sum(_num(i["outstanding"]) for i in items if _num(i["outstanding"]) < 0)
    debts = sorted(((_date(i["due_date"]) if i.get("due_date") else as_of, _num(i["outstanding"])) for i in items if _num(i["outstanding"]) > 0),
                   key=lambda x: x[0])
    late = 0.0
    for due, amount in debts:
        used = min(credit, amount)
        credit -= used
        if due < as_of:
            late += amount - used
    late = max(0.0, min(late, _num(closing)))
    return round(late, 2) + 0.0


# ---------------------------------------------------------------- the schedule
def day_of_month(v):
    if v in (None, ""):
        return DEFAULTS["statement_day"]
    if isinstance(v, float) and not v.is_integer():
        raise ValueError("the day is a whole number")
    try:
        d = int(str(v).strip()) if not isinstance(v, (int, float)) else int(v)
    except (TypeError, ValueError):
        raise ValueError("the day is a whole number") from None
    if not 1 <= d <= MAX_DAY:
        raise ValueError(f"the day is between 1 and {MAX_DAY}")
    return d


def period_kind(v):
    if v in (None, ""):
        return DEFAULTS["statement_period"]
    v = str(v).strip()
    if v not in PERIODS:
        raise ValueError("unknown period")
    return v


def _month_start(d, back):
    y, m = d.year, d.month - back
    while m < 1:
        m += 12
        y -= 1
    return _dt.date(y, m, 1)


def period_for(run_date, kind):
    run = _date(run_date)
    kind = period_kind(kind) if kind not in (None, "") else DEFAULTS["statement_period"]
    if kind == "Last 30 days":
        return run - _dt.timedelta(days=30), run - _dt.timedelta(days=1)
    back = 1 if kind == "Previous month" else 3
    end = _month_start(run, 0) - _dt.timedelta(days=1)
    return _month_start(run, back), end


def should_run(today, day, enabled):
    return bool(_on(enabled)) and _date(today).day == day_of_month(day)


def schedule_date(today, day, enabled):
    """The owner's day of this month once it has come (a day the job missed is caught up on a later day of the same month); None before it or
    when the statements are off. The period is computed from this date, so a catch-up makes the very batch of that day."""
    if not _on(enabled):
        return None
    t, d = _date(today), day_of_month(day)
    return _dt.date(t.year, t.month, d) if t.day >= d else None


# ---------------------------------------------------------------- customers
def select_customers(customers, group_members):
    out = []
    for c in customers:
        if int(c.get("disabled") or 0):
            continue
        flag = c.get("flag") or "Default"
        if flag == "Never":
            continue
        if flag == "Always" or c.get("customer_group") in group_members:
            out.append(c["name"])
    return sorted(out)


def branch_of(branches):
    """The branch of a customer's statement: every invoice of his sold in one and the same branch; otherwise none (chain-wide readers only)."""
    s = set(branches)
    if len(s) != 1 or None in s or "" in s:
        return None
    return next(iter(s))


_PHONE = re.compile(r"^\+?[0-9]{8,15}$")


def clean_phone(v):
    if not v:
        return None
    s = re.sub(r"[\s\-().]", "", str(v))
    return s if _PHONE.match(s) else None


# ---------------------------------------------------------------- the message and the PDF
def message_text(customer_name, period_from, period_to):
    """The WhatsApp text: no figure in it (the figures are in the PDF only)."""
    return (f"السادة {customer_name}،\nمرفق كشف حسابكم لدى PARIS عن الفترة من {_date(period_from)} إلى {_date(period_to)}.\n"
            "برجاء مراجعته، ولأي استفسار يسعدنا تواصلكم معنا.")[:1000]


def _money(v):
    return f"{_num(v):,.2f}"


def render_html(ctx):
    e = lambda v: _html.escape(str(v if v is not None else ""))    # noqa: E731
    f = ctx["figures"]
    rows = "".join(
        f"<tr><td>{e(ln['posting_date'])}</td><td>{e(KIND_AR.get(ln['kind'], ln['kind']))}</td><td>{e(ln['voucher_no'])}</td>"
        f"<td class='n'>{_money(ln['debit'])}</td><td class='n'>{_money(ln['credit'])}</td><td class='n'>{_money(ln['balance'])}</td></tr>"
        for ln in ctx.get("lines") or [])
    summary = [("الرصيد الافتتاحي", f["opening"]), ("الفواتير", f["invoices"]), ("المرتجعات", f["returns"]), ("المدفوعات", f["payments"]),
               ("تسويات", f["adjustments"]), ("الرصيد الختامي", f["closing"]), ("المتأخر منه (فات ميعاد استحقاقه)", ctx.get("overdue"))]
    srows = "".join(f"<tr><th>{e(k)}</th><td class='n'>{_money(v)}</td></tr>" for k, v in summary)
    cur = e(ctx.get("currency") or "")
    return f"""<!DOCTYPE html>
<html lang="ar" dir="rtl"><head><meta charset="utf-8"><title>كشف حساب</title>
<style>
body {{ font-family: 'Noto Naskh Arabic', 'Noto Sans Arabic', 'DejaVu Sans', Arial, sans-serif; direction: rtl; text-align: right; font-size: 12px; }}
h1 {{ font-size: 20px; margin: 0 0 6px 0; }} table {{ border-collapse: collapse; width: 100%; margin-top: 8px; }}
th, td {{ border: 1px solid #999; padding: 4px 6px; }} th {{ background: #eee; }} td.n {{ direction: ltr; text-align: left; }}
.sum {{ width: 60%; }} .muted {{ color: #555; font-size: 10px; }}
</style></head><body>
<h1>كشف حساب</h1>
<div>العميل: <b>{e(ctx.get('customer_name'))}</b> ({e(ctx.get('customer'))})</div>
<div>الشركة: {e(ctx.get('company'))}</div>
<div>الفترة: من {e(ctx.get('period_from'))} إلى {e(ctx.get('period_to'))} &nbsp; العملة: {cur}</div>
<table class="sum">{srows}</table>
<h3>الحركات خلال الفترة</h3>
<table><tr><th>التاريخ</th><th>النوع</th><th>المستند</th><th>مدين</th><th>دائن</th><th>الرصيد</th></tr>{rows}</table>
<p class="muted">صدر في {e(ctx.get('generated_on'))} من سجل حسابات PARIS. المتأخر: ما فات ميعاد استحقاقه حتى آخر يوم في الفترة.</p>
</body></html>"""


def figures_hash(customer, period_from, period_to, fig, overdue_amount, pdf_sha):
    payload = {"customer": str(customer), "from": str(_date(period_from)), "to": str(_date(period_to)),
               "figures": {k: f"{_num(fig.get(k)):.2f}" for k in FIGURES}, "overdue": f"{_num(overdue_amount):.2f}", "pdf": str(pdf_sha or "")}
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


# ---------------------------------------------------------------- approval and settings
def customer_problems(rows):
    """At approval, each customer again: {name (the statement), disabled, flag, phone_then (at generation), phone_now}."""
    out = []
    for r in rows:
        if int(r.get("disabled") or 0):
            out.append(f"DISABLED:{r['name']}")
        if (r.get("flag") or "Default") == "Never":
            out.append(f"NEVER:{r['name']}")
        if str(r.get("phone_then") or "") != str(r.get("phone_now") or ""):
            out.append(f"PHONE_CHANGED:{r['name']}")
    return out


_CODES = (("NOT_DRAFT", "NOT_DRAFT"), ("DUPLICATE", "DUPLICATE"), ("STALE", "STALE"), ("PDF_CHANGED", "STATEMENT_CHANGED"),
          ("NO_PDF", "STATEMENT_CHANGED"), ("EMPTY", "STATEMENT_CHANGED"), ("DISABLED", "CUSTOMER_CHANGED"), ("NEVER", "CUSTOMER_CHANGED"),
          ("PHONE_CHANGED", "CUSTOMER_CHANGED"), ("PDF_ARABIC", "PDF_ARABIC"))


def approval_code(problems):
    """The code of a refused approval: the first cause in this order (a refusal lists every problem)."""
    for prefix, code in _CODES:
        if any(p == prefix or p.startswith(prefix + ":") for p in problems):
            return code
    return "STATEMENT_CHANGED"


# ---------------------------------------------------------------- the PDF files
FALLBACK_SOURCE = "PARIS plain page"          # the one-page Latin PDF made when the HTML renderer (wkhtmltopdf) is unavailable
PDF_PREFIX = "statement-stm-"


def latin1_unsafe(texts):
    for t in texts:
        try:
            str(t or "").encode("latin-1")
        except UnicodeEncodeError:
            return True
    return False


def pdf_unreadable(source, texts):
    """True when the PDF is the plain fallback page and a name in it cannot be written in it (Arabic shows as '?')."""
    return str(source or "").startswith(FALLBACK_SOURCE) and latin1_unsafe(texts)


def pdf_file_name(statement_name):
    """The stored name of a statement PDF: a random part, so its address cannot be guessed from the statement number."""
    return f"statement-{statement_name}-{secrets.token_hex(8)}.pdf"


def norm_file_path(v):
    """A file address as the server resolves it: no query, decoded, slashes collapsed, '.' and '..' resolved, lower case."""
    s = unquote(str(v or "")).split("?", 1)[0].split("#", 1)[0].replace("\\", "/")
    s = re.sub(r"/+", "/", s.strip())
    return posixpath.normpath(s).lower() if s else ""


def file_basename(v):
    n = norm_file_path(v)
    return posixpath.basename(n) if n not in ("", ".", "/") else ""


def looks_like_statement_pdf(v):
    b = file_basename(v)
    return b.startswith(PDF_PREFIX) and b.endswith(".pdf")


def company_allowed(company, default, allowed, owner):
    """generate_batch: the owner acts for every company; anybody else for the default company or a company of his User Permissions only."""
    c = str(company or "").strip().casefold()
    if not c:
        return False
    if owner:
        return True
    return c == str(default or "").strip().casefold() or c in {str(a or "").strip().casefold() for a in (allowed or [])}


def approval_problems(batch_status, statements):
    if batch_status != "Draft":
        return ["NOT_DRAFT"]
    if not statements:
        return ["EMPTY"]
    out = []
    for s in statements:
        if not s.get("pdf_sha_now"):
            out.append(f"NO_PDF:{s['name']}")
        elif s.get("pdf_sha_now") != s.get("pdf_sha_stored"):
            out.append(f"PDF_CHANGED:{s['name']}")
        elif s.get("hash_now") != s.get("hash_stored"):
            out.append(f"STALE:{s['name']}")
    return out


def _setting(field, v):
    if field == "statements_enabled":
        return DEFAULTS[field] if v in (None, "") else _on(v)
    if field == "statement_day":
        try:
            return day_of_month(v)
        except ValueError:
            return str(v).strip()              # an out-of-range value is a change too (refused by the range check)
    if field == "statement_period":
        return DEFAULTS[field] if v in (None, "") else str(v).strip()
    return str(v).strip() if v not in (None, "") and str(v).strip() else None


def settings_changes(before, after):
    out = {}
    for f in SETTING_FIELDS:
        a, b = _setting(f, before.get(f)), _setting(f, after.get(f))
        if a != b:
            out[f] = [a, b]
    return out

