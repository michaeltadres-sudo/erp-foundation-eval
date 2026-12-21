"""EXCH-1 (D-130 / D-131, Michael 20 Dec 2026): the exchange ("استبدال") rules, pure Python (no Frappe), unit-tested in
tests/paris/test_exchange_logic.py. paris_erp/exchange.py reads the documents and posts; every decision about amounts, the
direction of the difference, what is allowed online and offline and the idempotency keys is made here.

An exchange = a return of old lines of ONE original sale + a sale of new lines, linked by one exchange id (the client id of the
exchange). The returned piece is worth what the customer actually paid for it on the original line (discounts counted, per piece).

  value of the returned lines R, total of the new lines N:
    N >= R             the difference N - R is paid in (cash / card); never any money out       (online and offline, D-130)
    N <  R  online     the difference R - N is store credit (default) or cash back under the return rules (D-131)
    N <  R  offline    refused at the till, flagged at sync (offline: equal-or-higher only, D-130)
"""
from datetime import date, datetime

TOL = 0.01
SUFFIX_RETURN, SUFFIX_SALE = ":XR", ":XS"
MAX_ID = 60                     # + 3 characters of suffix fits the 64-character client id of an invoice
DEFAULT_WINDOW_DAYS = 14         # proposed default (owner setting PARIS Settings.exchange_window_days)
DEFAULT_OFFLINE_LIMIT = 5        # D-130 default (owner setting PARIS Settings.exchange_offline_limit)
DEFAULT_CASH_LIMIT = 500.0       # proposed default (owner setting PARIS Settings.exchange_cash_limit): cash back above it needs the branch manager
SETTLE_CREDIT, SETTLE_CASH = "store_credit", "cash"
SETTLES = (SETTLE_CREDIT, SETTLE_CASH)            # the order the cashier sees them: store credit first (D-131 default)
# payload keys that would mean money going out; an offline exchange carrying any of them is refused (no cash out offline)
CASH_OUT_KEYS = ("settle", "cash_back", "refund_mode", "refund", "approval")


class ExchangeError(ValueError):
    def __init__(self, code, message):
        super().__init__(f"[{code}] {message}")
        self.code, self.message = code, message


def money(v):
    return round(float(v or 0) + 0.0, 2)


def ids(exchange_id):
    """The two invoice client ids of one exchange: (return, sale). The exchange id itself is the link between them."""
    x = str(exchange_id or "").strip()
    if not x or len(x) > MAX_ID or ":" in x:
        raise ExchangeError("BAD_PAYLOAD", f"client_uuid of an exchange is required (at most {MAX_ID} characters, no ':')")
    return x + SUFFIX_RETURN, x + SUFFIX_SALE


def exchange_of(invoice_uuid):
    """The exchange id an invoice client id belongs to, or None."""
    u = str(invoice_uuid or "")
    for s in (SUFFIX_RETURN, SUFFIX_SALE):
        if u.endswith(s) and len(u) > len(s):
            return u[: -len(s)]
    return None


def piece_paid(line):
    """What the customer paid for ONE piece of an original line: its net amount over its quantity (the line discount and the
    invoice discount folded into the line are counted). line: {qty, rate, net_rate, amount, net_amount}."""
    qty = float(line.get("qty") or 0)
    if qty <= 0:
        raise ExchangeError("BAD_PAYLOAD", "the original line has no quantity")
    for key in ("net_amount", "amount"):
        v = line.get(key)
        if v not in (None, ""):
            return float(v) / qty
    return float(line.get("net_rate") or line.get("rate") or 0)


def bind_lines(sold, returned, asked):
    """Which original lines come back. sold: [{row, item_code, qty, rate, net_rate, amount, net_amount}]; returned: {row: qty already
    returned or exchanged, in ANY branch}; asked: [{row, qty}] or [{item_code, qty}] (an offline device knows only the scanned item).
    Returns [{row, item_code, qty, piece}] or raises ExchangeError (ITEM_NOT_ON_INVOICE, ALREADY_RETURNED, BAD_PAYLOAD)."""
    if not isinstance(asked, list) or not asked or not all(isinstance(a, dict) for a in asked):
        raise ExchangeError("BAD_PAYLOAD", "choose at least one returned piece")
    left = {s["row"]: float(s["qty"]) - abs(float(returned.get(s["row"]) or 0)) for s in sold}
    by_row = {s["row"]: s for s in sold}
    out = {}
    for a in asked:
        qty = _qty(a.get("qty"))
        row, code = a.get("row"), a.get("item_code")
        if row not in (None, ""):
            if not isinstance(row, str) or row not in by_row:
                raise ExchangeError("ITEM_NOT_ON_INVOICE", f"line {row!r} is not on the invoice")
            cands = [by_row[row]]
        else:
            cands = [s for s in sold if isinstance(code, str) and s["item_code"] == code]
            if not cands:
                raise ExchangeError("ITEM_NOT_ON_INVOICE", f"{code!r} is not on the invoice")
        for s in cands:
            take = min(qty, max(0.0, left[s["row"]]))
            if take > 1e-9:
                out[s["row"]] = out.get(s["row"], 0.0) + take
                left[s["row"]] -= take
                qty -= take
        if qty > 1e-9:
            what = row or code
            raise ExchangeError("ALREADY_RETURNED", f"{what}: more pieces than can still be returned or exchanged (already returned or exchanged before)")
    return [{"row": r, "item_code": by_row[r]["item_code"], "qty": q, "piece": piece_paid(by_row[r])} for r, q in out.items()]


def _qty(v):
    if isinstance(v, bool):
        raise ExchangeError("BAD_PAYLOAD", "a quantity is not a number")
    try:
        q = float(v)
    except (TypeError, ValueError):
        raise ExchangeError("BAD_PAYLOAD", "a quantity is not a number") from None
    if q != q or q <= 0 or q > 1e6:
        raise ExchangeError("BAD_PAYLOAD", "a quantity must be more than 0")
    return q


def returned_value(bound):
    return money(sum(b["qty"] * b["piece"] for b in bound))


def window_problem(sale_date, on_date, days):
    """None when the exchange on on_date is inside the return window of a sale of sale_date, else a message."""
    s, d = _day(sale_date), _day(on_date)
    if s is None or d is None:
        return "the dates are not known"
    if (d - s).days > int(days):
        return f"sold on {s.isoformat()}: the exchange window of {int(days)} days has passed"
    return None


def _day(v):
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    try:
        return datetime.strptime(str(v)[:10], "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def no_cash_out(payments, offline, data=None):
    """D-130: no money ever leaves the drawer through an exchange's payments; offline nothing that means money out at all.
    Raises ExchangeError (NO_CASH_OUT, NO_CASH_OUT_OFFLINE)."""
    for p in payments or []:
        try:
            amt = float(p.get("amount") or 0)
        except (TypeError, ValueError, AttributeError):
            raise ExchangeError("BAD_PAYLOAD", "a payment amount is not a number") from None
        if amt < 0:
            raise ExchangeError("NO_CASH_OUT", "a payment of an exchange is never negative (no money out of the drawer)")
    if offline and data:
        bad = [k for k in CASH_OUT_KEYS if data.get(k) not in (None, "", 0, "0", False)]
        if bad:
            raise ExchangeError("NO_CASH_OUT_OFFLINE", "offline an exchange is equal-or-higher only: no store credit, no cash back ("
                                + ", ".join(bad) + ")")


def plan(returned, new_total, offline, settle=None, cash_limit=DEFAULT_CASH_LIMIT):
    """The money side of one exchange. returned R and new_total N (server values). Returns
      {"direction": "equal" | "pay_in" | "lower", "pay_in": N - R or 0, "card_in": what the return puts on the clearing card,
       "card_out": what the new sale takes from it, "credit": store credit left, "cash_back": cash out, "needs_approval": bool}
    The clearing card is the customer's store-credit card: R goes onto it, the new sale takes min(N, R) back, what is left is store credit.
    For cash back the return puts only N on the card and gives R - N in cash (cash_back), so the card nets zero."""
    r, n = money(returned), money(new_total)
    if r <= 0:
        raise ExchangeError("BAD_PAYLOAD", "nothing comes back")
    if n <= 0:
        raise ExchangeError("BAD_PAYLOAD", "an exchange takes at least one new piece; a plain return is a return")
    if n >= r - TOL / 2:
        if settle not in (None, "", SETTLE_CREDIT):
            raise ExchangeError("BAD_PAYLOAD", "the new pieces cost the same or more: the difference is paid in, nothing goes back")
        return {"direction": "equal" if abs(n - r) < TOL / 2 else "pay_in", "pay_in": money(max(0.0, n - r)), "card_in": r, "card_out": r,
                "credit": 0.0, "cash_back": 0.0, "needs_approval": False}
    if offline:
        raise ExchangeError("EXCHANGE_LOWER_OFFLINE", f"offline the new pieces must cost at least {r:g} (the returned pieces); they cost {n:g}")
    settle = settle or SETTLE_CREDIT
    if settle not in SETTLES:
        raise ExchangeError("BAD_PAYLOAD", f"the difference goes back as {' or '.join(SETTLES)}")
    diff = money(r - n)
    if settle == SETTLE_CREDIT:
        return {"direction": "lower", "pay_in": 0.0, "card_in": r, "card_out": n, "credit": diff, "cash_back": 0.0, "needs_approval": False}
    return {"direction": "lower", "pay_in": 0.0, "card_in": n, "card_out": n, "credit": 0.0, "cash_back": diff,
            "needs_approval": diff > float(cash_limit) + TOL / 2}


def lower_refusal(open_debt, points_redeemed, cash_modes_only, settle):
    """D-131 lower exchanges keep the return rules (no money out of what was never paid): None or (code, message).
    open_debt: the original sale still owes money; points_redeemed: it was paid partly with loyalty points; cash_modes_only: it was paid
    in cash only (cash back goes back the way the sale was paid; a card / gift card sale gives store credit, or a normal return)."""
    if open_debt:
        return ("EXCHANGE_LOWER_NOT_ALLOWED", "the original sale still has an unpaid amount: exchange for the same price or more, or do a return")
    if points_redeemed:
        return ("EXCHANGE_LOWER_NOT_ALLOWED", "the original sale was paid partly with loyalty points: exchange for the same price or more, or do a return")
    if settle == SETTLE_CASH and not cash_modes_only:
        return ("EXCHANGE_CASH_NOT_CASH_SALE", "the original sale was not paid in cash only: the difference goes back as store credit, or do a return")
    return None


def offline_limit_problem(count_this_shift, limit):
    """None while another offline exchange fits in the shift's limit, else a message."""
    lim = int(limit or 0) if str(limit or "").strip() else DEFAULT_OFFLINE_LIMIT
    if lim <= 0:
        lim = DEFAULT_OFFLINE_LIMIT
    if int(count_this_shift) >= lim:
        return f"this shift already has {int(count_this_shift)} offline exchanges (limit {lim})"
    return None


def setting(value, default):
    """An owner setting: a positive number, else the default (0 or empty means "not set")."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    return v if v > 0 else default


# ---------------------------------------------------------------- the audit rows (the owner's exceptions report, N03 / H02)
DIRECTION_AR = {"equal": "بنفس السعر", "pay_in": "بقطعة أغلى (الفرق اتدفع)", "lower": "بقطعة أرخص"}


def log_reason(note, exchange_id, original_invoice, direction, cash_back=0.0, cash_limit=None, approval_reason=None):
    """The reason of an exchange audit row: never empty (every row of the owner's exceptions report carries one). The cashier's note
    when there is one, else what happened in words; a cash back names its approval's reason, or that it was within the owner's limit."""
    base = str(note or "").strip()
    if not base:
        base = f"استبدال {exchange_id} على فاتورة {original_invoice}: {DIRECTION_AR.get(direction, direction)}"
    if float(cash_back or 0) > TOL:
        why = str(approval_reason or "").strip()
        if why:
            return f"{base} - رد نقدي {money(cash_back):g} بموافقة المدير: {why}"[:2000]
        return f"{base} - رد نقدي {money(cash_back):g} في حدود {money(cash_limit):g} اللي حددها المالك"[:2000]
    return base[:2000]


def flag_states(code, message, review_draft):
    """Before / after / reason of the exchange_sync_flagged row: the exchange existed only on the device; after the sync it is NOT posted and
    waits for the branch manager (the review draft is not a sale). Never empty."""
    reason = str(message or "").strip() or f"[{code}] offline exchange not posted"
    before = {"state": "made offline on the till, not on the server yet"}
    after = {"state": "not posted: waits for the branch manager's review", "code": str(code or "UNKNOWN"), "review_draft": review_draft or None}
    return before, after, reason[:300]


# ---------------------------------------------------------------- PILOT-GATE (D-134 (1)): the offline price basis
def offline_basis(invoices, returned):
    """What the till keeps for offline exchanges: the PAID price per piece of every line still returnable. invoices: [{invoice, posting_date,
    lines: [{row, item_code, qty, rate, net_rate, amount, net_amount}]}]; returned: {row: qty already returned or exchanged}. Returns
    {invoice: {posting_date, lines: [{row, item_code, piece, returnable_qty}]}} (fully returned lines and invoices left out)."""
    out = {}
    for inv in invoices or ():
        lines = []
        for s in inv.get("lines") or ():
            left = round(float(s.get("qty") or 0) - abs(float((returned or {}).get(s["row"]) or 0)), 6)
            if left <= 1e-9:
                continue
            lines.append({"row": s["row"], "item_code": s["item_code"], "piece": money(piece_paid(s)), "returnable_qty": left})
        if lines:
            out[inv["invoice"]] = {"posting_date": str(inv.get("posting_date") or ""), "lines": lines}
    return out


def offline_piece(basis, invoice, item_code):
    """(row, paid piece price) for an item of an invoice the till knows offline. An invoice not in the basis (today's, another branch's, past
    the window, or never downloaded) is refused offline (EXCHANGE_OFFLINE_UNKNOWN): the cached list price is never used as the paid price."""
    inv = (basis or {}).get(invoice)
    if not inv:
        raise ExchangeError("EXCHANGE_OFFLINE_UNKNOWN", f"{invoice!r} is not on this till's offline list: exchange it when the internet is back")
    for line in inv.get("lines") or ():
        if line.get("item_code") == item_code and float(line.get("returnable_qty") or 0) > 0:
            return line["row"], float(line["piece"])
    raise ExchangeError("ITEM_NOT_ON_INVOICE", f"{item_code!r} is not on invoice {invoice} (or already returned)")
