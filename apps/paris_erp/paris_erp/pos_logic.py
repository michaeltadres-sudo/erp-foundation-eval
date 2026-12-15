"""Pure rules of the PARIS cashier API (docs/PARIS_POS_API.md). No Frappe imports, so pytest runs them without a
site (tests/paris/test_pos_logic.py); api/pos.py feeds them numbers read on the server and acts on the result."""
import re
from decimal import ROUND_HALF_UP, Decimal

PHONE_RE = re.compile(r"^01[0125][0-9]{8}$")
_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
EPS = 0.005


def money(value, precision=2):
    """Round half-up to the currency precision; returns a float."""
    return float(Decimal(str(value or 0)).quantize(Decimal(1).scaleb(-int(precision)), rounding=ROUND_HALF_UP))


def normalize_phone(phone):
    """Strip spaces and dashes, turn Arabic-Indic digits into ASCII. Nothing else is changed (no +20 rewriting)."""
    if not phone:
        return ""
    return re.sub(r"[\s\-]", "", str(phone).translate(_ARABIC_DIGITS))


def valid_phone(phone):
    """An Egyptian mobile number: 11 digits, 010 / 011 / 012 / 015 followed by 8 digits."""
    return bool(phone) and bool(PHONE_RE.match(str(phone)))


def discount_errors(line_pcts, invoice_pct, list_total, net_total, max_pct):
    """Every line discount, the invoice discount and the effective total discount must be <= max_pct.
    A profile without a limit (None) allows no discount at all. Returns a list of messages (empty = ok)."""
    cap = float(max_pct or 0)
    errors = []
    for i, pct in enumerate(line_pcts, start=1):
        if float(pct or 0) > cap + 1e-9:
            errors.append(f"line {i}: {float(pct or 0):g}% is above the {cap:g}% limit")
    if float(invoice_pct or 0) > cap + 1e-9:
        errors.append(f"invoice discount {float(invoice_pct or 0):g}% is above the {cap:g}% limit")
    # The combined check only adds a message when no single discount is already over the limit.
    if not errors and list_total and float(list_total) > 0:
        effective = (float(list_total) - float(net_total)) * 100.0 / float(list_total)
        if effective > cap + 0.01:
            errors.append(f"total discount {effective:.2f}% is above the {cap:g}% limit")
    return errors


def settle(total, payments, extra_paid=0, precision=2):
    """payments: [{"mode_of_payment", "type", "amount"}]; extra_paid: gift card + loyalty amount (not change-able).
    Returns {"paid", "change", "unpaid", "code"}; code is None when the payments are acceptable.
    Change is only given back in cash, so the excess may not be larger than the cash paid."""
    out = {"paid": 0.0, "change": 0.0, "unpaid": 0.0, "code": None}
    if any(float(p.get("amount") or 0) < 0 for p in payments) or float(extra_paid or 0) < 0:
        out["code"] = "BAD_PAYLOAD"
        return out
    total = money(total, precision)
    paid = money(sum(float(p.get("amount") or 0) for p in payments) + float(extra_paid or 0), precision)
    cash = money(sum(float(p.get("amount") or 0) for p in payments if p.get("type") == "Cash"), precision)
    out["paid"] = paid
    if paid > total + EPS:
        excess = money(paid - total, precision)
        if excess > cash + EPS:
            out["code"] = "PAYMENT_TOO_HIGH"
            return out
        out["change"] = excess
    else:
        out["unpaid"] = money(max(0.0, total - paid), precision)
    return out


def returnable_qty(sold, returned):
    """sold > 0; returned >= 0 (absolute quantity already returned)."""
    return max(0.0, float(sold) - abs(float(returned or 0)))


def return_error(sold, returned, wanted):
    """None when wanted is a positive quantity within what can still be returned, else a message."""
    wanted = float(wanted or 0)
    if wanted <= 0:
        return "the quantity to return must be more than 0"
    left = returnable_qty(sold, returned)
    if wanted > left + 1e-9:
        return f"only {left:g} can still be returned (sold {float(sold):g}, returned {abs(float(returned or 0)):g})"
    return None


def refund_split(orig_total, gift_paid, points_redeemed, conversion, prev_returned, prev_gift, prev_points, this_total, precision=2):
    """How a return of this_total is refunded (review finding 1). The original sale was paid gift_paid on a gift card,
    points_redeemed loyalty points (worth points * conversion) and the rest in cash/card/credit. Shares are taken pro rata
    on the cumulative amount returned so far, so several partial returns add up exactly to a full one.
    Returns {"gift": back onto the card, "points": back as points, "loyalty": their money value, "rest": cash/card}."""
    orig_total, this_total = float(orig_total), float(this_total)
    if orig_total <= 0 or this_total <= 0:
        return {"gift": 0.0, "points": 0, "loyalty": 0.0, "rest": money(max(this_total, 0.0), precision)}
    ratio = min(1.0, (float(prev_returned) + this_total) / orig_total)
    gift = money(max(0.0, min(this_total, money(float(gift_paid) * ratio, precision) - float(prev_gift))), precision)
    pts_target = int(Decimal(str(float(points_redeemed) * ratio)).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    points = max(0, pts_target - int(prev_points))
    loyalty = money(points * float(conversion), precision)
    if gift + loyalty > this_total:
        loyalty = money(this_total - gift, precision)
        points = int(loyalty // float(conversion)) if conversion else 0
        loyalty = money(points * float(conversion), precision)
    return {"gift": gift, "points": points, "loyalty": loyalty, "rest": money(this_total - gift - loyalty, precision)}


def offline_time_problem(offline_created_at, now, shift_start, future_tolerance_seconds=300):
    """None when an offline sale's time is plausible for posting into the open shift, else the reason:
    missing / future / other_day / before_shift. Arguments are 'YYYY-MM-DD HH:MM:SS' strings (site time)."""
    from datetime import datetime, timedelta

    def parse(v):
        try:
            return datetime.strptime(str(v)[:19], "%Y-%m-%d %H:%M:%S")
        except (TypeError, ValueError):
            return None
    t, n = parse(offline_created_at), parse(now)
    if t is None or n is None:
        return "missing"
    if t > n + timedelta(seconds=future_tolerance_seconds):
        return "future"
    if t.date() != n.date():
        return "other_day"
    s = parse(shift_start) if shift_start else None
    if s is None:
        return "other_day"
    if t < s:
        return "before_shift"
    return None


DEVICE_CLOCK_TOLERANCE_SECONDS = 300      # D-115 default (PARIS Settings offline_clock_tolerance_minutes = 5)


def device_clock_problem(device_now, received_at, offline_created_at, tolerance_seconds=DEVICE_CLOCK_TOLERANCE_SECONDS):
    """D-115 (owner decision 15 Dec 2026). The POS device sends its own clock (device_now) with each sale every time it syncs;
    the server compares it with its own clock when the request arrived (received_at). Returns (problem, skew_seconds):
      ("missing", None)    device_now absent or not a 'YYYY-MM-DD HH:MM:SS' time (a 'T' and fractional seconds are accepted)
      ("skew", s)          |device clock - server clock| > tolerance: the device's clock is wrong now, so the time it gave its
                           sales cannot be trusted (s > 0: device fast, s < 0: device slow)
      ("backwards", s)     the sale's own time is later than the device clock at sync by more than the tolerance: the device's
                           clock ran backwards since the sale, so it was wrong at one of the two moments
      (None, s)            the device clock is right
    The rule measures the device CLOCK, not the sale's age: an honest sale made hours ago on a device with a right clock and
    synced late has device_now == server time, so it is not a clock problem (the day and shift checks still apply to it).
    A missing / non-positive / garbage tolerance means the default, never "no check"."""
    import math
    import re
    from datetime import datetime

    def parse(v):
        if not isinstance(v, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(\.\d{1,6})?", v):
            return None
        try:
            return datetime.strptime(v[:19].replace("T", " "), "%Y-%m-%d %H:%M:%S")
        except ValueError:
            return None
    try:
        tol = float(tolerance_seconds)
    except (TypeError, ValueError):
        tol = 0
    if math.isnan(tol) or math.isinf(tol) or tol <= 0:
        tol = DEVICE_CLOCK_TOLERANCE_SECONDS
    d, r = parse(device_now), parse(received_at if isinstance(received_at, str) else (str(received_at)[:19] if received_at else None))
    if d is None or r is None:
        return "missing", None
    skew = int(round((d - r).total_seconds()))
    if abs(skew) > tol:
        return "skew", skew
    t = parse(offline_created_at)
    if t is not None and (t - d).total_seconds() > tol:
        return "backwards", skew
    return None, skew


def refund_by_mode(net_paid, refunded, amount, precision=2):
    """Owner decision D-025 #4: a refund goes back to the payment methods the sale was paid with.
    net_paid: {mode: what the sale was paid in that mode (cash net of change)}; refunded: {mode: given back so far};
    amount: this refund. Returns {mode: amount} summing to amount, shared in proportion to what each mode can still give
    back (paid - refunded), never more than that; the rounding goes on the largest share. Anything above what all modes
    can give back (should not happen) goes to the mode with the largest payment."""
    amount = money(amount, precision)
    if amount <= 0 or not net_paid:
        return {}
    room = {m: money(max(0.0, float(v) - float(refunded.get(m, 0) or 0)), precision) for m, v in net_paid.items() if float(v) > 0}
    room = {m: v for m, v in room.items() if v > 0}
    top = max(net_paid, key=lambda m: (float(net_paid[m]), m))
    if not room:
        return {top: amount}
    total = sum(room.values())
    give = min(amount, money(total, precision))
    order = sorted(room, key=lambda m: (-room[m], m))
    out = {}
    for m in order[1:]:
        out[m] = min(room[m], money(give * room[m] / total, precision))
    out[order[0]] = money(give - sum(out.values()), precision)
    extra = money(amount - give, precision)
    if extra > 0:
        out[top] = money(out.get(top, 0) + extra, precision)
    return {m: v for m, v in out.items() if v > 0}


def approval_violation(approved, wanted, this_total, approved_amount, tol=0.01):
    """Review 2 #8 / D-027 A: a return under an approval stays within it. approved / wanted: {invoice row: qty};
    this_total: the return's amount; approved_amount: the approved amount. None, or (code, message)."""
    for row, qty in wanted.items():
        if row not in approved:
            return ("APPROVAL_LINES", f"line {row} is not in the approval")
        if float(qty) > float(approved[row]) + 1e-9:
            return ("APPROVAL_LINES", f"line {row}: {float(qty):g} asked, {float(approved[row]):g} approved")
    if float(this_total) > float(approved_amount) + tol:
        return ("APPROVAL_AMOUNT", f"the return is {float(this_total):g}, the approval covers {float(approved_amount):g}")
    return None

