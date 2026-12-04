"""Pure arithmetic for the POS closing cash difference. No Frappe imports, so pytest runs it without a site
(tests/paris/test_cash_logic.py). cash_difference.py feeds it numbers read on the server and acts on the result.

Amounts are handled as Decimal built from str(value) and rounded half-up to the currency precision, so 2.675
becomes 2.68 and a float artefact such as 19.996000000001 cannot change the posted amount."""
from decimal import ROUND_HALF_UP, Decimal


def _dec(value):
    return Decimal(str(value or 0))


def _quantum(precision):
    return Decimal(1).scaleb(-int(precision))


def round_amount(value, precision):
    """Round half-up (away from zero on .5) to `precision` decimals; returns a float."""
    return float(_dec(value).quantize(_quantum(precision), rounding=ROUND_HALF_UP))


def half_unit(precision):
    """Half of the smallest currency unit: 0.005 for 2 decimals. A difference smaller than this is not posted."""
    return _quantum(precision) / 2


def expected_by_mode(opening, payments, precision):
    """opening, payments: {mode_of_payment: amount}. Expected amount per mode = opening + net payments,
    the same sum the POS Closing Entry screen makes (pos_closing_entry.js, refresh_payments)."""
    modes = list(dict.fromkeys(list(opening) + list(payments)))
    return {m: round_amount(_dec(opening.get(m)) + _dec(payments.get(m)), precision) for m in modes}


def reconcile(rows, server_opening, server_expected, precision, tolerance=0.01):
    """Compare the closing's payment rows with the server's numbers.
    rows: [{mode_of_payment, expected_amount, closing_amount, ...}] as the client sent them.
    Returns (errors, corrected): errors lists every refusal reason; corrected holds each row with the server's
    opening_amount, expected_amount and a recomputed difference = closing_amount - expected (client value ignored)."""
    errors, corrected, seen = [], [], set()
    tol = _dec(tolerance)
    for r in rows:
        mode = r["mode_of_payment"]
        if mode in seen:
            errors.append(f"{mode}: the mode of payment is listed more than once")
            continue
        seen.add(mode)
        expected = server_expected.get(mode, 0.0)
        sent = _dec(r.get("expected_amount"))
        if abs(sent - _dec(expected)) > tol:
            errors.append(f"{mode}: expected amount {round_amount(sent, precision)} does not match the server's {expected}")
        diff = round_amount(_dec(r.get("closing_amount")) - _dec(expected), precision)
        corrected.append(dict(r, opening_amount=round_amount(server_opening.get(mode, 0), precision), expected_amount=expected, difference=diff))
    for mode, expected in server_expected.items():
        if mode not in seen and abs(_dec(expected)) >= half_unit(precision):
            errors.append(f"{mode}: missing from the closing although {expected} is expected")
    return errors, corrected


def plan_postings(rows, difference_account, precision):
    """rows: [{mode_of_payment, mode_type, account, difference}].
    Cash-type modes with |difference| >= half a unit get two lines each:
      shortage (difference < 0): Dr difference_account, Cr the mode's cash account
      excess   (difference > 0): Dr the mode's cash account, Cr difference_account
    Other modes (card, bank) post nothing and are returned in non_cash for a comment.
    Returns {"lines": [{account, debit, credit, mode_of_payment}], "non_cash": [{mode_of_payment, difference}]}."""
    lines, non_cash = [], []
    for r in rows:
        diff = _dec(r.get("difference"))
        if abs(diff) < half_unit(precision):
            continue
        mode = r["mode_of_payment"]
        if r.get("mode_type") != "Cash":
            non_cash.append({"mode_of_payment": mode, "difference": round_amount(diff, precision)})
            continue
        amount = round_amount(abs(diff), precision)
        if diff < 0:
            lines.append({"account": difference_account, "debit": amount, "credit": 0.0, "mode_of_payment": mode})
            lines.append({"account": r["account"], "debit": 0.0, "credit": amount, "mode_of_payment": mode})
        else:
            lines.append({"account": r["account"], "debit": amount, "credit": 0.0, "mode_of_payment": mode})
            lines.append({"account": difference_account, "debit": 0.0, "credit": amount, "mode_of_payment": mode})
    return {"lines": lines, "non_cash": non_cash}
