"""SHIFT-1 (owner decision D-132, 20 Dec 2026, option A): the pure rules of the cashier's shift opening. No Frappe here, so
tests/paris/test_shift_open_logic.py runs them without a site.

opening_rows(opening_cash, modes, cash_mode) turns what the cashier typed into the POS Opening Entry's balance rows:
- a bare number (or a numeric string) is the cash in the drawer: it goes to the profile's cash mode, every other mode opens at 0;
- an object {mode of payment: amount} gives one amount per mode; a mode that is not on the POS Profile is refused, a mode left
  out opens at 0;
- every amount is a real number >= 0, at most 2 decimals, at most MAX_OPENING_PER_MODE; NaN, infinity, a negative amount, a
  boolean, a list, an empty string or any text that is not a plain number (1e5, 0x10, "100 EGP", Arabic words) is refused.
The answer lists every mode of the profile once, in the profile's order (ERPNext refuses a mode given twice)."""
import json
import math
import re

# A sane ceiling for the drawer float of one mode at the start of a day (EGP). Far above any branch float, far below what a
# Currency column holds; a typo of three extra zeros is refused instead of becoming the shift's opening.
MAX_OPENING_PER_MODE = 500000.0
_PLAIN = re.compile(r"^[0-9]{1,9}(\.[0-9]{1,2})?$")


class OpeningError(ValueError):
    def __init__(self, code, message):
        super().__init__(f"[{code}] {message}")
        self.code = code
        self.message = message


def amount(value, what="opening cash", maximum=MAX_OPENING_PER_MODE):
    """One opening amount: float >= 0 with at most 2 decimals, at most `maximum`."""
    if isinstance(value, bool) or value is None or isinstance(value, (list, dict, tuple, set)):
        raise OpeningError("BAD_PAYLOAD", f"{what} is not a valid amount")
    if isinstance(value, (int, float)):
        v = float(value)
        if math.isnan(v) or math.isinf(v):
            raise OpeningError("BAD_PAYLOAD", f"{what} is not a valid amount")
        if v < 0:
            raise OpeningError("BAD_PAYLOAD", f"{what} cannot be negative")
        if abs(round(v, 2) - v) > 1e-9:
            raise OpeningError("BAD_PAYLOAD", f"{what} has more than 2 decimals")
    elif isinstance(value, str):
        s = value.strip()
        if s.startswith("-") and _PLAIN.match(s[1:]):
            raise OpeningError("BAD_PAYLOAD", f"{what} cannot be negative")
        if not _PLAIN.match(s):
            raise OpeningError("BAD_PAYLOAD", f"{what} is not a plain number")
        v = float(s)
    else:
        raise OpeningError("BAD_PAYLOAD", f"{what} is not a valid amount")
    if v > maximum:
        raise OpeningError("OPENING_TOO_LARGE", f"{what} {v:.2f} is above the limit of {maximum:.2f}")
    return round(v, 2)


def parse(opening_cash):
    """The request value: a number, a numeric string, or a JSON object / dict of amounts per mode."""
    if isinstance(opening_cash, str) and opening_cash.strip().startswith("{"):
        try:
            opening_cash = json.loads(opening_cash)
        except ValueError:
            raise OpeningError("BAD_PAYLOAD", "opening_cash is not valid JSON") from None
    return opening_cash


def opening_rows(opening_cash, modes, cash_mode, maximum=MAX_OPENING_PER_MODE):
    """[{"mode_of_payment", "opening_amount"}] for every mode of the profile (in its order)."""
    modes = list(dict.fromkeys(m for m in (modes or []) if m))
    if not modes:
        raise OpeningError("POS_PROFILE_NO_MODES", "the POS Profile has no mode of payment")
    value = parse(opening_cash)
    given = {}
    if isinstance(value, dict):
        for mode, v in value.items():
            if not isinstance(mode, str) or mode not in modes:
                raise OpeningError("BAD_PAYLOAD", f"mode of payment {mode!r} is not on this POS Profile")
            given[mode] = amount(v, f"opening amount of {mode}", maximum)
    else:
        if cash_mode not in modes:
            raise OpeningError("BAD_PAYLOAD", "this POS Profile has no cash mode: give the opening amount per mode of payment")
        given[cash_mode] = amount(value, "opening cash", maximum)
    return [{"mode_of_payment": m, "opening_amount": given.get(m, 0.0)} for m in modes]


def document_rows(rows, modes, maximum=MAX_OPENING_PER_MODE):
    """SHIFT-1 fix (D-132, same checks on every route): the balance rows of a POS Opening Entry a branch user saves himself (REST insert,
    frappe.client, ERPNext's create_opening_voucher, a submit of a draft). `rows` is a list of {"mode_of_payment", "opening_amount"} as
    the document holds them: every mode must be one of the profile's, given at most once, and every amount passes amount() (a missing
    amount is 0, as Frappe stores it). A mode of the profile left out opens at 0, as ERPNext allows. Answer: {mode: amount}."""
    modes = list(dict.fromkeys(m for m in (modes or []) if m))
    if not modes:
        raise OpeningError("POS_PROFILE_NO_MODES", "the POS Profile has no mode of payment")
    if rows is None:
        rows = []
    if not isinstance(rows, (list, tuple)):
        raise OpeningError("BAD_PAYLOAD", "the opening rows are not a list")
    out = {}
    for row in rows:
        if not isinstance(row, dict):
            raise OpeningError("BAD_PAYLOAD", "an opening row is not an object")
        mode = row.get("mode_of_payment")
        if not isinstance(mode, str) or mode not in modes:
            raise OpeningError("BAD_PAYLOAD", f"mode of payment {mode!r} is not on this POS Profile")
        if mode in out:
            raise OpeningError("BAD_PAYLOAD", f"mode of payment {mode!r} is given more than once")
        value = row.get("opening_amount")
        out[mode] = amount(0 if value is None else value, f"opening amount of {mode}", maximum)
    return out
