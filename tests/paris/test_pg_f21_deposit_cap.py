"""PILOT-GATE (D-134 (2): deposits stay ON, so the fix is a pilot blocker): a cancelled deposit's refund is cash out of the shift's drawer
and counts in the per-shift cash-out cap (D-026 #1, 1,500 by default), like a cash move out; a pickup is always shown in the shift it was
made in, even when nothing was left to pay. Pure Python, no Frappe."""
import pathlib
import re
import sys

APP = pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"
sys.path.insert(0, str(APP))
from paris_erp import deposit_logic as L  # noqa: E402

PKG = APP / "paris_erp"


def test_refund_above_the_shift_cap_needs_the_manager():
    assert L.refund_cap_problem(taken=1400, refund=200, limit=1500) == "APPROVAL_REQUIRED"
    assert L.refund_cap_problem(taken=1000, refund=500, limit=1500) is None           # exactly the cap is allowed (as cash moves)
    assert L.refund_cap_problem(taken=0, refund=1500.01, limit=1500) == "APPROVAL_REQUIRED"
    assert L.refund_cap_problem(taken=0, refund=0, limit=1500) is None


def test_shift_cash_out_counts_deposit_refunds():
    s = (PKG / "drawer.py").read_text(encoding="utf-8")
    body = re.search(r"def shift_cash_out\(pos_opening_entry, exclude=None\):(.*?)\n\ndef ", s, re.S).group(1)
    assert "tabPARIS Deposit" in body and "refund_opening_entry" in body and "refund_entry" in body


def test_cancel_checks_the_cap_before_paying_the_refund():
    s = (PKG / "deposits.py").read_text(encoding="utf-8")
    body = re.search(r"def cancel\(name: str.*?\n\ndef ", s, re.S).group(0)
    i_cap, i_pay = body.find("_refund_cap("), body.find('_payment("Pay"')
    assert 0 < i_cap < i_pay
    helper = re.search(r"def _refund_cap\(.*?\n\n\ndef ", s, re.S).group(0)
    assert "L.refund_cap_problem(" in helper and "APPROVAL_REQUIRED" in helper


def test_pickup_always_links_the_shift():
    s = (PKG / "deposits.py").read_text(encoding="utf-8")
    assert '"pickup_opening_entry": shift.name if rest_pe else None' not in s
    assert '"pickup_opening_entry": shift.name,' in s
    d = (PKG / "drawer.py").read_text(encoding="utf-8")
    assert '"pickup_sale"' in d                                          # the closing summary lists every pickup of the shift
