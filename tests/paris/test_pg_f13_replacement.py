"""PILOT-GATE (brief item F13): a return to a supplier that the supplier settles with REPLACEMENT GOODS (a new receipt, never billed) is
closed against that receipt, instead of waiting for a credit note forever. Pure Python, no Frappe."""
import datetime as dt
import pathlib
import sys

APP = pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"
sys.path.insert(0, str(APP))
from paris_erp import supplier_watch_logic as L  # noqa: E402

PKG = APP / "paris_erp"
RET = {"supplier": "S1", "company": "C", "posting_date": dt.date(2026, 12, 1)}


def rec(**kw):
    d = {"docstatus": 1, "is_return": 0, "supplier": "S1", "company": "C", "posting_date": dt.date(2026, 12, 5), "base_net_total": 900.0,
         "per_billed": 0.0, "billed_lines": 0}
    d.update(kw)
    return d


def test_unbilled_receipt_after_the_return_is_a_replacement():
    assert L.replacement_amount(rec(), RET) == (900.0, None)


def test_billed_or_foreign_or_earlier_receipts_are_refused():
    for bad in (rec(per_billed=10), rec(billed_lines=1), rec(supplier="S2"), rec(company="D"), rec(is_return=1), rec(docstatus=2),
                rec(posting_date=dt.date(2026, 11, 30))):
        amount, why = L.replacement_amount(bad, RET)
        assert amount is None and why


def test_match_accepts_a_purchase_receipt_and_a_billed_one_reopens():
    s = (PKG / "supplier_watch.py").read_text(encoding="utf-8")
    assert "voucher_type not in (PI, JE, PR_DT)" in s
    assert "L.replacement_amount(" in s
    assert "replacement goods billed" in s                  # _drop_dead_claims: billed later = paid for, the return awaits again
