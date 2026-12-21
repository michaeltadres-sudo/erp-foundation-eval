"""PILOT-GATE (brief item F10): a received cheque that is confirmed (In Hand) or deposited moves the amount off the customer's account
before the bank pays it; the credit limit must still count it until it is Cleared. Pure Python, no Frappe."""
import pathlib
import re
import sys

APP = pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"
sys.path.insert(0, str(APP))
from paris_erp import cheque_logic as Q  # noqa: E402

PKG = APP / "paris_erp"


def test_uncleared_statuses():
    assert Q.UNCLEARED == ("In Hand", "Deposited")


def test_uncleared_cheque_counts_against_the_limit():
    # limit 10,000; ledger outstanding 2,000 after a 9,000 cheque moved off the account; a new 5,000 credit sale
    assert Q.credit_exposure_problem(limit=10000, outstanding=2000, uncleared=9000, new_amount=5000) is not None
    assert Q.credit_exposure_problem(limit=10000, outstanding=2000, uncleared=0, new_amount=5000) is None
    assert Q.credit_exposure_problem(limit=0, outstanding=2000, uncleared=9000, new_amount=5000) is None       # no limit set: ERPNext's rule
    assert Q.credit_exposure_problem(limit=10000, outstanding=0, uncleared=5000, new_amount=5000) is None     # exactly the limit


def test_the_sale_guard_is_wired_on_submit():
    s = (PKG / "overdue.py").read_text(encoding="utf-8")
    body = re.search(r"def before_submit_invoice\(doc, method=None\):(.*?)\n\ndef ", s, re.S).group(1)
    assert "credit_exposure_check(doc)" in body
    c = (PKG / "cheques.py").read_text(encoding="utf-8")
    assert "def credit_exposure_check(doc" in c and "Q.UNCLEARED" in c
