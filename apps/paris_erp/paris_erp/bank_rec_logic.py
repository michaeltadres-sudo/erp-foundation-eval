"""F9 TREASURY / BANK / INSTAPAY RECONCILIATION (owner decision D-083): the pure part (no Frappe, standard library only;
tests/paris/test_bank_rec_logic.py).

Reading the statement reuses F8's readers (reconcile_logic: CSV, Excel .xlsx, PDF text; reconcile_ai for a photo or a scanned PDF, which only
TRANSCRIBES): this module adds the bank columns (deposit / withdrawal, in Arabic and English), the bank sign and the bank kinds.
Sign convention of every line, on both sides: POSITIVE = money INTO the account (a deposit, an InstaPay transfer received, a GL debit of the
account), NEGATIVE = money out (a withdrawal, a transfer sent, a bank fee, a GL credit of the account).
Matching is deterministic (the same inputs give the same result in the same order), one statement line to one ERP voucher at most:
  1. reference: the statement line's reference (normalised, 4 characters or more) equals exactly one unused reference of an ERP voucher
     (its number, the Payment Entry's reference no, the Journal Entry's cheque no): same amount -> matched; the opposite amount -> reversed
     sign; another amount -> amount difference. The date gap is recorded, never guessed away.
  2. amount + date: the exact amount (to the piastre), the same sign, the dates no further apart than the owner's window; closest date first,
     ties broken by the statement line number, then the ERP date and voucher number.
  3. reversed sign: the opposite amount within the window (a line the bank or the file shows the other way round).
  4. fee (only when the owner set a fee tolerance above 0): the same sign within the window, the statement lower than the ERP voucher by no
     more than the tolerance (a transfer received net of the bank's fee) -> amount difference "fee".
  The rest: in the statement only (bank fees apart, as their own list), in the ERP only (inside the period). A line that repeats another one
  (same date, amount and reference) is flagged as a possible duplicate.
The model of reconcile_ai never takes part in the matching; the owner corrects its draft first."""
import base64
import binascii
import bisect
import datetime as dt
import hashlib
import html
import posixpath
import re
import zlib
from collections import Counter
from urllib.parse import unquote, urlsplit

from paris_erp import reconcile_logic as R

MAX_REF = R.MAX_REF
MAX_DESC = R.MAX_DESC
KINDS = ("in", "out", "fee", "other")
DEFAULT_WINDOW = 3
MAX_WINDOW = 15
MAX_FEE_TOL = 1000.0
MIN_REF = 4
EPS = 0.005
FILE_PREFIXES = ("/private/files/", "/files/")
# a PDF statement (review of 11 Dec, T4): what pypdf may expand is measured before pypdf opens it; more pages or text than this is refused,
# never cut silently
MAX_PDF_INFLATED = 40 * 1024 * 1024
MAX_PDF_STREAMS = 5000
MAX_PDF_PAGES = 200
MAX_PDF_TEXT = 2000000

# ================================================================ columns of a bank / InstaPay / wallet statement
_SYN = {
    "date": ["date", "transaction date", "txn date", "value date", "posting date", "booking date", "التاريخ", "تاريخ", "تاريخ الحركة", "تاريخ العملية",
             "تاريخ القيد", "تاريخ المعاملة", "تاريخ الحركه"],
    "in": ["deposit", "deposits", "credit", "cr", "credit amount", "money in", "paid in", "in", "received", "incoming", "إيداع", "ايداع", "إيداعات",
           "ايداعات", "دائن", "الدائن", "له", "وارد", "مقبوضات", "المقبوضات"],
    "out": ["withdrawal", "withdrawals", "debit", "dr", "debit amount", "money out", "paid out", "out", "sent", "outgoing", "سحب", "مسحوبات",
            "سحوبات", "مدين", "المدين", "منه", "صادر", "مدفوعات", "المدفوعات"],
    "balance": ["balance", "running balance", "available balance", "الرصيد", "رصيد", "الرصيد بعد العملية"],
    "amount": ["amount", "transaction amount", "value", "net amount", "المبلغ", "مبلغ", "القيمة", "مبلغ العملية"],
    "ref": ["ref", "reference", "ref no", "reference no", "reference number", "transaction id", "txn id", "transaction reference", "cheque no",
            "check no", "رقم العملية", "رقم المرجع", "المرجع", "مرجع", "رقم المعاملة", "الرقم المرجعي", "رقم الشيك", "رقم الحركة"],
    "description": ["description", "details", "detail", "narration", "particulars", "remarks", "memo", "البيان", "بيان", "الوصف", "التفاصيل",
                    "ملاحظات", "تفاصيل العملية"],
}
_KEYS = ("date", "in", "out", "balance", "amount", "ref", "description")
_FEE_WORDS = ("fee", "fees", "charge", "charges", "commission", "stamp duty", "رسوم", "رسم", "عمولة", "عموله", "مصاريف بنكية", "مصاريف",
              "دمغة", "ضريبة دمغة")
_OPENING_WORDS = ("opening", "brought forward", "b/f", "previous balance", "balance forward", "رصيد أول", "رصيد اول", "رصيد افتتاحي",
                  "الرصيد الافتتاحي", "رصيد سابق", "الرصيد السابق", "ما قبله", "رصيد بداية")
AI_MAPPING = {"date": 0, "ref": 1, "description": 2, "out": 3, "in": 4, "balance": 5}     # reconcile_ai rows: a bank's debit is money out


def _head(h):
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", str(h or "").lower())).strip()


def guess_mapping(header):
    heads = [_head(h) for h in header]
    m, used = {}, set()
    for exact in (True, False):
        for key in _KEYS:
            if key in m:
                continue
            for i, h in enumerate(heads):
                if i in used or not h:
                    continue
                hit = h in _SYN[key] if exact else any(len(s) >= 4 and s in h for s in _SYN[key])
                if hit:
                    m[key] = i
                    used.add(i)
                    break
    return {k: m[k] for k in _KEYS if k in m}


def mapping_complete(m):
    return "date" in m and ("amount" in m or ("in" in m and "out" in m))


def find_header(rows, scan=30):
    for i, r in enumerate(rows[:scan]):
        if mapping_complete(guess_mapping(r)):
            return i
    return None


def guess_kind(description, ref, amount):
    t = f" {description} {ref} ".lower()
    if (amount or 0) < 0 and any(w in t for w in _FEE_WORDS):
        return "fee"
    return "in" if (amount or 0) >= 0 else "out"


def _cell(row, i):
    return row[i] if i is not None and i < len(row) else ""


def _text(v, cap):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return re.sub(r"\s+", " ", str(v)).strip()[:cap]


def _finish(lines, opening, stated, undated=None):
    """Newest-first statements are put in date order (the running balance then reads forwards); opening and closing from the balances.
    undated: the rows with an amount but no readable date (a total, a date nobody can read): shown and counted, never dropped silently."""
    if len(lines) >= 2 and lines[0]["date"] > lines[-1]["date"]:
        lines = list(reversed(lines))
    for n, ln in enumerate(lines, start=1):
        ln["line"] = n
    if opening is None and lines and lines[0]["balance"] is not None:
        opening = round(lines[0]["balance"] - lines[0]["amount"], 2)
    closing = next((ln["balance"] for ln in reversed(lines) if ln["balance"] is not None), None)
    return {"lines": lines, "opening": opening, "closing": closing, "opening_stated": stated, "undated": list(undated or [])}


def apply_mapping(rows, header_index, mapping, flip=False):
    """The statement's lines under the chosen columns. Rows without a date (titles, totals) are left out; an opening-balance row gives the
    opening. Deposit and withdrawal columns are read as sizes (a withdrawal printed -500 is still 500 out)."""
    width = max(len(rows[header_index]) if header_index is not None and header_index < len(rows) else 0, max((len(r) for r in rows), default=0))
    if any(k not in _KEYS or not isinstance(v, int) or isinstance(v, bool) or not 0 <= v < width for k, v in (mapping or {}).items()):
        raise ValueError("The column mapping points to a column that does not exist.")
    if not mapping_complete(mapping):
        raise ValueError("Choose the date column and either an amount column or both the deposit and withdrawal columns.")
    g = mapping.get
    lines, opening, undated = [], None, []
    start = (header_index or 0) + 1 if header_index is not None else 0
    for n, row in enumerate(rows[start:], start=start + 1):
        date = R.parse_date(_cell(row, g("date")))
        desc = _text(_cell(row, g("description")), MAX_DESC)
        ref = _text(_cell(row, g("ref")), MAX_REF)
        bal = R.parse_amount(_cell(row, g("balance")))
        if bal is not None and flip:
            bal = -bal
        if "amount" in mapping:
            val = R.parse_amount(_cell(row, g("amount")))
        else:
            i, o = R.parse_amount(_cell(row, g("in"))), R.parse_amount(_cell(row, g("out")))
            val = None if i is None and o is None else abs(i or 0.0) - abs(o or 0.0)
        if val is not None:
            val = round((-val if flip else val) + 0.0, 2)
        if date is None:
            text = " ".join(str(c) for c in row).lower()
            if not lines and bal is not None and any(w in text for w in _OPENING_WORDS):
                opening = bal
            elif val is not None:
                undated.append({"row": n, "text": _text(" ".join(str(c) for c in row if c not in (None, "")), MAX_DESC), "amount": val})
            continue
        if val is None:
            continue
        lines.append({"line": len(lines) + 1, "date": date.isoformat(), "ref": ref, "description": desc, "amount": val, "balance": bal,
                      "kind": guess_kind(desc, ref, val), "check": False})
    return _finish(lines, opening, opening is not None, undated)


def from_text(text_lines):
    """PDF text lines (F8's reader: the sign comes from the running balance; a line it cannot prove waits for a person)."""
    st = R.parse_text_lines(text_lines)
    for ln in st["lines"]:
        ln["kind"] = guess_kind(ln["description"], ln["ref"], ln["amount"])
    return _finish(st["lines"], st["opening"] if st.get("opening_stated") else None, bool(st.get("opening_stated")))


def from_ai(rows):
    """reconcile_ai rows (date, ref, description, debit, credit, balance as printed): a bank's credit is money in. Every line read by the model
    waits for a person unless the printed running balance proves its amount."""
    table = [list(R.AI_HEADER)] + [[r.get(k, "") for k in R.AI_HEADER] for r in rows]
    st = apply_mapping(table, 0, dict(AI_MAPPING))
    return R.flag_unproven(st)


# ================================================================ matching
def _d(v):
    return R.parse_date(v) or dt.date.min


def _sign(x):
    return (x > 0) - (x < 0)


def _refs(o):
    out = set()
    for x in list(o.get("refs") or []) + [o.get("voucher_no")]:
        r = R.normalize_ref(x)
        if len(r) >= MIN_REF:
            out.add(r)
    return out


def split_period(lines, from_date, to_date):
    return R.split_period(lines, from_date, to_date)


def match(theirs, ours, window=DEFAULT_WINDOW, fee_tol=0.0):
    """theirs: statement lines {line, date, ref, description, amount, kind}; ours: ERP vouchers on the account {voucher_type, voucher_no, date,
    amount, refs, in_period}. See the module note. The inputs are not changed. The candidates of each pass are found through an index by
    amount (review of 11 Dec, S7: 2,000 x 2,000 in well under a second); the pairs and their order are the same as comparing every pair."""
    window = min(max(int(window or 0), 0), MAX_WINDOW)
    fee_tol = min(max(float(fee_tol or 0), 0.0), MAX_FEE_TOL)
    theirs = [dict(t) for t in sorted(theirs, key=lambda t: t["line"])]
    ours = [dict(o, in_period=o.get("in_period", True)) for o in sorted(ours, key=lambda o: (_d(o["date"]), o.get("voucher_type") or "", o["voucher_no"]))]
    td = [_d(t["date"]) for t in theirs]
    od = [_d(o["date"]) for o in ours]
    orefs = [_refs(o) for o in ours]
    used_t, used_o = set(), set()
    out = {"matched": [], "amount_differences": [], "reversed_sign": []}

    def pair(i, j, by, bucket):
        t, o = theirs[i], ours[j]
        used_t.add(i)
        used_o.add(j)
        out[bucket].append({"statement": t, "erp": o, "by": by, "date_gap": abs((od[j] - td[i]).days), "difference": round(o["amount"] - t["amount"], 2)})

    index = {}
    for j in range(len(ours)):
        for r in orefs[j]:
            index.setdefault(r, set()).add(j)
    # 1. reference
    for i, t in enumerate(theirs):
        r = R.normalize_ref(t.get("ref"))
        if len(r) < MIN_REF:
            continue
        cands = [j for j in sorted(index.get(r, ())) if j not in used_o]
        if len(cands) != 1:
            continue                    # no reference, or one shared by two vouchers: the amount and date decide below
        j = cands[0]
        if abs(ours[j]["amount"] - t["amount"]) < EPS:
            pair(i, j, "ref", "matched")
        elif abs(ours[j]["amount"] + t["amount"]) < EPS:
            pair(i, j, "ref", "reversed_sign")
        else:
            pair(i, j, "ref", "amount_differences")

    # 2-4. amount and date within the window, closest first; the vouchers looked at for a line are those whose amount can pass the test
    by_cent = {}
    for j, o in enumerate(ours):
        by_cent.setdefault(round(o["amount"] * 100), []).append(j)
    sorted_amounts = sorted((o["amount"], j) for j, o in enumerate(ours))
    keys = [a for a, _j in sorted_amounts]

    def near(amount):
        c = round(amount * 100)
        return [j for k in (c - 1, c, c + 1) for j in by_cent.get(k, ())]

    def between(lo, hi):
        return [j for _a, j in sorted_amounts[bisect.bisect_left(keys, lo):bisect.bisect_right(keys, hi)]]

    def window_pass(test, lookup, by, bucket):
        cands = []
        for i, t in enumerate(theirs):
            if i in used_t:
                continue
            for j in lookup(t["amount"]):
                if j in used_o:
                    continue
                o = ours[j]
                gap = abs((od[j] - td[i]).days)
                if gap <= window and test(t["amount"], o["amount"]):
                    cands.append((gap, round(abs(o["amount"] - t["amount"]), 2), t["line"], od[j], o.get("voucher_type") or "", o["voucher_no"], i, j))
        for c in sorted(cands):
            i, j = c[-2], c[-1]
            if i not in used_t and j not in used_o:
                pair(i, j, by, bucket)

    window_pass(lambda a, b: abs(a - b) < EPS and _sign(a) == _sign(b), near, "amount_date", "matched")
    window_pass(lambda a, b: abs(a + b) < EPS and a != 0, lambda a: near(-a), "reversed", "reversed_sign")
    if fee_tol > 0:
        window_pass(lambda a, b: _sign(a) == _sign(b) and EPS <= b - a <= fee_tol + 1e-9, lambda a: between(a + EPS - 0.01, a + fee_tol + 0.01),
                    "fee", "amount_differences")
    for k in out:
        out[k].sort(key=lambda p: p["statement"]["line"])
    rest_t = [t for i, t in enumerate(theirs) if i not in used_t]
    rest_o = [o for j, o in enumerate(ours) if j not in used_o and o["in_period"]]
    key_t = lambda t: (t["date"], round(t["amount"], 2), R.normalize_ref(t.get("ref")))  # noqa: E731
    key_o = {j: (str(od[j]), round(o["amount"], 2), tuple(sorted(orefs[j] - {R.normalize_ref(o["voucher_no"])}))) for j, o in enumerate(ours)}
    count_t = Counter((key_t(u), u["line"]) for u in theirs)
    lines_of = Counter(key_t(u) for u in theirs)
    nos_of = {}
    for j, o in enumerate(ours):
        nos_of.setdefault(key_o[j], Counter())[o["voucher_no"]] += 1
    for t in rest_t:
        k = key_t(t)
        t["possible_duplicate"] = lines_of[k] - count_t[(k, t["line"])] > 0
    for j, o in enumerate(ours):
        if j not in used_o and o["in_period"]:
            c = nos_of[key_o[j]]
            o["possible_duplicate"] = sum(c.values()) - c[o["voucher_no"]] > 0
    out["only_statement"] = [t for t in rest_t if t.get("kind") != "fee"]
    out["fees"] = [t for t in rest_t if t.get("kind") == "fee"]
    out["only_erp"] = rest_o
    return out


# ================================================================ one voucher, one statement (review of 11 Dec, B1)
def split_reconciled(ours, statement):
    """The vouchers this statement may still match, and those it may not: a voucher claimed by another reviewed statement of the same account
    (claimed_by), or whose clearance date was set outside this statement (ERPNext's Bank Clearance, or another statement). The second list is
    shown as 'already reconciled' and its part of the closing difference is explained, never matched again."""
    kept, excluded = [], []
    for o in ours:
        by = o.get("claimed_by") or ""
        if by and by != statement:
            excluded.append(dict(o, excluded_because="claimed"))
        elif o.get("clearance_date") and by != statement:
            excluded.append(dict(o, excluded_because="cleared"))
        else:
            kept.append(o)
    return kept, excluded


def claims_of(result):
    """The vouchers a reviewed statement takes for itself: every voucher of a pair (matched, amount difference, reversed sign), once."""
    return sorted({(p["erp"].get("voucher_type") or "", p["erp"]["voucher_no"]) for k in ("matched", "amount_differences", "reversed_sign")
                   for p in result.get(k) or []})


def periods_overlap(f1, t1, f2, t2):
    a, b, c, d = (R.parse_date(x) for x in (f1, t1, f2, t2))
    return bool(a and b and c and d) and a <= d and c <= b


def ledger_unchanged(recorded, now):
    """The account's ledger still gives the balance the result was built on (to the piastre)."""
    return recorded is not None and now is not None and abs(float(recorded) - float(now)) < EPS


PAIRS = ("matched", "amount_differences", "reversed_sign")


def balances(result, their_opening, their_closing, our_opening, our_closing):
    """The opening and closing check, and the closing difference explained part by part (the parts add up to it; `unexplained` shows any rest).
    A balance the statement does not give stays unknown (None), never 0."""
    r2 = lambda x: None if x is None else round(x + 0.0, 2)  # noqa: E731
    pairs = [p for k in PAIRS for p in result[k]]
    done_in = [o for o in result.get("already_reconciled") or [] if o.get("in_period", True)]
    sum_t = sum(p["statement"]["amount"] for p in pairs) + sum(t["amount"] for t in result["only_statement"] + result["fees"])
    sum_o_in = (sum(p["erp"]["amount"] for p in pairs if p["erp"].get("in_period", True)) + sum(o["amount"] for o in result["only_erp"])
                + sum(o["amount"] for o in done_in))
    derived = False
    if their_opening is None and their_closing is not None:
        their_opening, derived = their_closing - sum_t, True
    computed = None if their_opening is None else their_opening + sum_t
    used = their_closing if their_closing is not None else computed
    parts = {
        "opening": r2(our_opening - their_opening) if their_opening is not None else 0.0,
        "only_erp": r2(sum(o["amount"] for o in result["only_erp"])),
        "only_statement": r2(-sum(t["amount"] for t in result["only_statement"])),
        "fees": r2(-sum(t["amount"] for t in result["fees"])),
        "pair_differences": r2(sum(p["difference"] for p in pairs)),
        "period_edge": r2(-sum(p["erp"]["amount"] for p in pairs if not p["erp"].get("in_period", True))),
        "already_reconciled": r2(sum(o["amount"] for o in done_in)),
        "statement_arithmetic": r2(computed - their_closing) if (computed is not None and their_closing is not None and not derived) else 0.0,
    }
    movement = r2(sum_o_in - sum_t)
    closing_diff = r2(our_closing - used) if used is not None else None
    target = closing_diff if closing_diff is not None else movement
    explained = sum(v for k, v in parts.items() if closing_diff is not None or k not in ("opening", "statement_arithmetic"))
    return {"their_opening": r2(their_opening), "their_opening_derived": derived, "their_closing": r2(used), "their_closing_stated": their_closing is not None,
            "their_closing_computed": r2(computed), "our_opening": r2(our_opening), "our_closing": r2(our_closing),
            "opening_difference": r2(our_opening - their_opening) if their_opening is not None and not derived else None,
            "closing_difference": closing_diff, "movement_difference": movement, "explained_by": parts,
            "unexplained": r2(target - explained), "balances_known": closing_diff is not None,
            "statement_arithmetic_ok": parts["statement_arithmetic"] == 0.0}


EXTRA_LISTS = ("already_reconciled", "outside_period", "undated")


def counts(result):
    """The six lists of the match; the extra lists (already reconciled, outside the period, without a date) when the result has them."""
    c = {k: len(result.get(k) or []) for k in PAIRS + ("only_statement", "fees", "only_erp")}
    c.update({k: len(result.get(k) or []) for k in EXTRA_LISTS if k in result})
    return c


# ================================================================ hand edits (review of 11 Dec, S1)
def line_print(ln):
    """What of a line counts for the reconciliation: its date, amount, reference and kind (not its description nor the check box)."""
    amount = ln.get("amount")
    key = "|".join([str(R.parse_date(ln.get("date")) or ""), "" if amount in (None, "") else f"{round(float(amount), 2):.2f}",
                    R.normalize_ref(ln.get("ref")), str(ln.get("kind") or "")])
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:20]


def fingerprint(lines, opening, closing):
    """Stored at each read of the file: compared later with the lines and balances as they are, to count what was changed by hand."""
    r2 = lambda x: None if x is None else round(float(x), 2)  # noqa: E731
    return {"v": 1, "lines": [line_print(x) for x in lines], "opening": r2(opening), "closing": r2(closing)}


def hand_edits(then, now):
    """then: the fingerprint of the read (None when the lines were typed with no file read); now: the fingerprint of the lines as they are.
    lines = lines changed, added or removed by hand (an edited line counts once)."""
    if not then:
        return {"lines": len(now["lines"]), "opening": now["opening"] is not None, "closing": now["closing"] is not None,
                "balances": now["opening"] is not None or now["closing"] is not None, "typed": True}
    a, b = Counter(then.get("lines") or []), Counter(now["lines"])
    n = max(sum((b - a).values()), sum((a - b).values()))
    op, cl = then.get("opening") != now["opening"], then.get("closing") != now["closing"]
    return {"lines": n, "opening": op, "closing": cl, "balances": op or cl, "typed": False}


# ================================================================ clearance checks (review of 11 Dec, S4)
def clearance_checks(plan, info, account):
    """ERPNext's clearance date is one per voucher. A voucher that also moves another bank / cash account (a transfer between two of ours) is
    flagged, not cleared: its date would clear it for the other account too. A bank date before the voucher's posting date is refused.
    info: {(voucher_type, voucher_no): {posting_date, bank_accounts}}."""
    clear, flagged = [], []
    for p in plan:
        i = info.get((p["voucher_type"], p["voucher_no"]))
        why = None
        if not i:
            why = "not_found"
        elif set(i.get("bank_accounts") or []) - {account}:
            why = "two_bank_accounts"
        elif (R.parse_date(p["clearance_date"]) or dt.date.min) < (R.parse_date(i.get("posting_date")) or dt.date.max):
            why = "before_posting"
        if why:
            flagged.append(dict(p, why=why))
        else:
            clear.append(p)
    return {"clear": clear, "flagged": flagged}


# ================================================================ what the owner may do with a result
def eligible_line(result, line_no):
    """A statement line from which the owner may create the missing entry: one that is in the statement only, or a bank fee."""
    for t in (result.get("only_statement") or []) + (result.get("fees") or []):
        if int(t.get("line") or 0) == int(line_no):
            return t
    return None


def journal_rows(amount, account, counter_account):
    """The two rows of the draft Journal Entry for a statement line: money in debits the account, money out credits it."""
    amount = round(float(amount), 2)
    if abs(amount) < EPS:
        raise ValueError("A line of 0 needs no entry.")
    if not account or not counter_account or account == counter_account:
        raise ValueError("Choose the other account of the entry (not the statement's own account).")
    a = abs(amount)
    if amount > 0:
        return [{"account": account, "debit": a, "credit": 0.0}, {"account": counter_account, "debit": 0.0, "credit": a}]
    return [{"account": account, "debit": 0.0, "credit": a}, {"account": counter_account, "debit": a, "credit": 0.0}]


def payment_type(amount):
    """A draft Payment Entry: money in is a receipt (Receive), money out a payment (Pay)."""
    return "Receive" if float(amount) > 0 else "Pay"


CLEARABLE = ("Payment Entry", "Journal Entry")


def clearance_plan(result):
    """ERPNext's own bank clearance: each matched Payment Entry / Journal Entry gets the bank's date as its clearance date (one per voucher)."""
    seen, out = set(), []
    for p in result.get("matched") or []:
        o = p["erp"]
        key = (o.get("voucher_type"), o.get("voucher_no"))
        if key[0] in CLEARABLE and key not in seen:
            seen.add(key)
            out.append({"voucher_type": key[0], "voucher_no": key[1], "clearance_date": p["statement"]["date"]})
    return out


# ================================================================ settings and files
def window_days(v):
    if v in (None, ""):
        return DEFAULT_WINDOW
    n = int(float(v))
    if not 0 <= n <= MAX_WINDOW:
        raise ValueError(f"The date window is 0 to {MAX_WINDOW} days.")
    return n


def fee_tolerance(v):
    if v in (None, ""):
        return 0.0
    f = round(float(v), 2)
    if not 0 <= f <= MAX_FEE_TOL:
        raise ValueError(f"The fee tolerance is 0 to {MAX_FEE_TOL:.0f}.")
    return f


EXTENSIONS = {"csv": ".csv", "xlsx": ".xlsx", "pdf": ".pdf", "image/png": ".png", "image/jpeg": ".jpg", "image/gif": ".gif", "image/webp": ".webp"}


def stored_file_name(fmt, token):
    """The stored name of an uploaded statement: a random token and the type's own extension; nothing of the name the user gave (no path, no
    trick in the name reaches the disk)."""
    if not re.fullmatch(r"[0-9a-f]{16,64}", token or ""):
        raise ValueError("bad token")
    if fmt not in EXTENSIONS:
        raise ValueError("Upload Excel (.xlsx), CSV, PDF or a photo.")
    return f"bnk-{token}{EXTENSIONS[fmt]}"


def norm_file_url(u):
    """The path a file URL really names, as the server would serve it: percent-decoding repeated, backslashes as slashes, the scheme, host,
    query and fragment dropped, repeated slashes merged, dot segments resolved. '' when it names nothing."""
    if not isinstance(u, str) or not u.strip():
        return ""
    s = u.strip()
    for _ in range(4):
        s2 = unquote(s)
        if s2 == s:
            break
        s = s2
    s = s.replace("\\", "/")
    parts = urlsplit(s)
    path = parts.path if (parts.scheme or parts.netloc) else s.split("?", 1)[0].split("#", 1)[0]
    path = re.sub(r"/{2,}", "/", "/" + path.lstrip("/"))
    path = posixpath.normpath(path)
    return path if path != "/" else ""


def is_file_path(p):
    return isinstance(p, str) and p.startswith(FILE_PREFIXES)


# ================================================================ a PDF statement: decompression bomb (review of 11 Dec, T4)
_STREAM = re.compile(rb"(?<!end)stream\r?\n")
_ZLIB_HEADS = (b"\x78\x01", b"\x78\x5e", b"\x78\x9c", b"\x78\xda")
_BOMB = "The PDF expands to more than a statement can be; it is refused."


class PdfRefused(ValueError):
    """A PDF refused by the guard or the page / text caps (the caller never falls back to another reader for it)."""


def _inflate(data, budget, depth=0):
    """How many bytes data expands to through zlib, and through a second zlib layer inside it ([/FlateDecode /FlateDecode]), counted
    against budget in steps of 1 MB; raises ValueError once the budget is spent. Data that is not zlib counts 0."""
    d = zlib.decompressobj()
    inner = zlib.decompressobj() if depth < 1 else None
    total, buf, head, nested = 0, data, b"", False
    try:
        while buf:
            out = d.decompress(buf, 1 << 20)
            buf = d.unconsumed_tail
            if not out:
                break
            total += len(out)
            if len(head) < 2:
                head += out[:2 - len(head)]
                nested = inner is not None and head[:2] in _ZLIB_HEADS
            if nested:
                try:
                    chunk = inner.decompress(out, 1 << 20)
                    while chunk:
                        total += len(chunk)
                        if total > budget:
                            raise PdfRefused(_BOMB)
                        chunk = inner.decompress(inner.unconsumed_tail, 1 << 20) if inner.unconsumed_tail else b""
                except zlib.error:
                    nested = False
            if total > budget:
                raise PdfRefused(_BOMB)
    except zlib.error:
        pass
    return total


def _decoded_forms(raw):
    """The stream as stored, and as ASCII85 / hex text decoded (a filter chain that ends in FlateDecode after a text filter)."""
    forms = [raw]
    t = raw.strip()
    if t.startswith(b"<~") or t.endswith(b"~>"):
        try:
            forms.append(base64.a85decode(t if t.startswith(b"<~") else b"<~" + t, adobe=True))
        except (ValueError, binascii.Error):
            pass
    elif t.endswith(b">") and re.fullmatch(rb"[0-9A-Fa-f\s]+>", t):
        try:
            forms.append(binascii.unhexlify(re.sub(rb"\s", b"", t[:-1])))
        except (ValueError, binascii.Error):
            pass
    return forms


def pdf_guard(content, max_inflated=MAX_PDF_INFLATED, max_streams=MAX_PDF_STREAMS):
    """Before pypdf opens an uploaded PDF: the number of streams and what their zlib data expands to (also behind ASCII85 / hex and a second
    zlib layer) are capped for the whole file. Raises ValueError (the upload is refused with BAD_FILE)."""
    if not isinstance(content, (bytes, bytearray)):
        raise PdfRefused("Not a PDF.")
    budget, n, pos = max_inflated, 0, 0
    while True:
        m = _STREAM.search(content, pos)
        if not m:
            break
        n += 1
        if n > max_streams:
            raise PdfRefused("The PDF has too many parts for a statement; it is refused.")
        end = content.find(b"endstream", m.end())
        raw = content[m.end(): end if end >= 0 else len(content)]
        pos = m.end() + len(raw)
        for form in _decoded_forms(raw):
            used = _inflate(form, budget)
            if used:
                budget -= used
                break


def pdf_text(pages, max_pages=MAX_PDF_PAGES, max_text=MAX_PDF_TEXT):
    """The text lines of a PDF's pages (pypdf pages, or anything with extract_text). More pages or more text than a statement can have is
    refused, never cut silently (a cut statement would drop lines without a word)."""
    pages = list(pages) if not hasattr(pages, "__len__") else pages
    if len(pages) > max_pages:
        raise PdfRefused(f"The PDF has more than {max_pages} pages; split the period.")
    out, size = [], 0
    for pg in pages:
        text = pg.extract_text() or ""
        size += len(text)
        if size > max_text:
            raise PdfRefused("The PDF holds more text than a statement can; split the period.")
        out += [ln.strip() for ln in text.splitlines() if ln.strip()]
    return out


# ================================================================ output
SECTIONS = (("matched", "مطابق"), ("amount_differences", "فرق في المبلغ"), ("reversed_sign", "إشارة معكوسة"),
            ("only_statement", "في الكشف وليس في البرنامج"), ("fees", "رسوم البنك (في الكشف فقط)"), ("only_erp", "في البرنامج وليس في الكشف"),
            ("already_reconciled", "متسوي قبل كده (كشف تاني اتراجع أو تسوية ERPNext)"), ("outside_period", "سطور الكشف خارج الفترة"),
            ("undated", "صفوف فيها مبلغ ومن غير تاريخ مقروء (زي الإجمالي): راجعها"))
SECTION_LABELS = dict(SECTIONS)
HAND_LABEL = "سطور اتعدلت يدويًا بعد قراءة الملف"
HAND_BALANCES_LABEL = "أرصدة الكشف اتعدلت يدويًا"
PART_LABELS = (("opening", "فرق الرصيد الافتتاحي"), ("only_erp", "حركات في البرنامج بس"), ("only_statement", "حركات في الكشف بس"),
               ("fees", "رسوم البنك"), ("pair_differences", "فروق المبالغ والإشارات"), ("period_edge", "حركات على حدود الفترة"),
               ("statement_arithmetic", "خطأ حسابي في الكشف"), ("already_reconciled", "حركات اتسوت قبل كده"))
COLUMNS = ["سطر الكشف", "تاريخ الكشف", "مرجع الكشف", "البيان", "مبلغ الكشف", "نوع المستند", "رقم المستند", "تاريخ البرنامج", "مبلغ البرنامج",
           "الفرق", "طريقة المطابقة", "تكرار محتمل"]


def _row_of(section, item):
    if section == "undated":
        return ["", "", "", f"صف {item.get('row')}: {item.get('text') or ''}", item.get("amount"), "", "", "", "", "", "", ""]
    if section == "already_reconciled":
        why = "كشف تاني" if item.get("excluded_because") == "claimed" else "تاريخ تسوية موجود"
        return ["", "", "", "", "", item.get("voucher_type"), item["voucher_no"], str(_d(item["date"])), item["amount"], "", why, ""]
    if section in PAIRS:
        t, o = item["statement"], item["erp"]
        return [t["line"], t["date"], t.get("ref"), t.get("description"), t["amount"], o.get("voucher_type"), o["voucher_no"], str(_d(o["date"])),
                o["amount"], item["difference"], item["by"], ""]
    if section in ("only_statement", "fees", "outside_period"):
        return [item["line"], item["date"], item.get("ref"), item.get("description"), item["amount"], "", "", "", "", "", "",
                "نعم" if item.get("possible_duplicate") else ""]
    return ["", "", "", "", "", item.get("voucher_type"), item["voucher_no"], str(_d(item["date"])), item["amount"], "", "",
            "نعم" if item.get("possible_duplicate") else ""]


def _summary(bal, result=None):
    rows = [("رصيدنا أول الفترة", bal["our_opening"]), ("رصيد الكشف أول الفترة", bal["their_opening"]), ("رصيدنا آخر الفترة", bal["our_closing"]),
            ("رصيد الكشف آخر الفترة", bal["their_closing"]), ("فرق الرصيد الختامي", bal["closing_difference"]), ("فرق الحركات", bal["movement_difference"])]
    rows += [(label, bal["explained_by"].get(key, 0.0)) for key, label in PART_LABELS] + [("غير مفسر", bal["unexplained"])]
    he = (result or {}).get("hand_edits")
    if he:
        rows += [(HAND_LABEL, he.get("lines") or 0), (HAND_BALANCES_LABEL, "نعم" if he.get("balances") else "لا")]
    return rows


def export_rows(head, result, bal):
    rows = [["مطابقة كشف بنك / إنستاباي / محفظة"], [head.get("account"), head.get("statement_type")], ["من", head.get("from_date"), "إلى", head.get("to_date")], []]
    rows += [[label, "غير معروف" if v is None else v] for label, v in _summary(bal, result)]
    rows.append([])
    for key, label in SECTIONS:
        items = result.get(key) or []
        rows.append([f"{label} ({len(items)})"])
        if items:
            rows.append(list(COLUMNS))
            rows += [_row_of(key, it) for it in items]
        rows.append([])
    return [[R.safe_cell(c) for c in r] for r in rows]


def export_html(head, result, bal):
    e = lambda v: html.escape("" if v is None else str(v))  # noqa: E731
    out = ['<div dir="rtl" style="font-family: sans-serif; font-size: 12px">', f"<h3>مطابقة كشف: {e(head.get('account'))} ({e(head.get('statement_type'))})</h3>",
           f"<p>من {e(head.get('from_date'))} إلى {e(head.get('to_date'))}</p>", '<table border="1" cellspacing="0" cellpadding="3">']
    for label, v in _summary(bal, result):
        out.append(f"<tr><th>{e(label)}</th><td>{e('غير معروف' if v is None else v)}</td></tr>")
    out.append("</table>")
    for key, label in SECTIONS:
        items = result.get(key) or []
        out.append(f"<h4>{e(label)} ({len(items)})</h4>")
        if items:
            out.append('<div style="overflow-x:auto"><table border="1" cellspacing="0" cellpadding="3"><tr>' + "".join(f"<th>{e(c)}</th>" for c in COLUMNS) + "</tr>")
            for it in items:
                out.append("<tr>" + "".join(f"<td>{e(c)}</td>" for c in _row_of(key, it)) + "</tr>")
            out.append("</table></div>")
    out.append("</div>")
    return "\n".join(out)
