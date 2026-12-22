"""PILOT-GATE (D-134 (3), replacing the opt-out basis of D-110): a seasonal campaign reaches ONLY customers with a recorded consent; an
opt-out still always wins. Invoices and alerts are unchanged. Pure Python, no Frappe."""
import json
import pathlib
import re
import sys

APP = pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"
sys.path.insert(0, str(APP))
from paris_erp import campaign_logic as L  # noqa: E402

PKG = APP / "paris_erp"
TODAY = __import__("datetime").date(2026, 12, 21)


def cust(c, phone, consented=0, opted_out=0):
    return {"customer": c, "name": c, "phone": phone, "opted_out": opted_out, "consented": consented}


def test_no_consent_no_message():
    inc, exc = L.segment([cust("A", "01012345678", consented=1), cust("B", "01112345678")], {}, TODAY, require_consent=True)
    assert [c["customer"] for c in inc] == ["A"]
    assert ("B", "no_consent") in exc


def test_opt_out_wins_over_consent():
    inc, exc = L.segment([cust("A", "01012345678", consented=1, opted_out=1)], {}, TODAY, require_consent=True)
    assert inc == [] and exc == [("A", "opted_out")]


def test_the_campaign_path_requires_consent_and_rechecks_it_when_queueing():
    s = (PKG / "campaigns.py").read_text(encoding="utf-8")
    seg = re.search(r"def _segment\(doc\):(.*?)\n\n\ndef ", s, re.S).group(1)
    # D-072 (22 Dec 2026, D-138): the recorded-consent basis is now the owner's choice (PARIS Settings.campaign_consent_by_number off); the
    # campaign path still asks it of the segment and re-reads the consent when queueing whenever that basis is on.
    assert "require_consent=_consent_required()" in seg
    q = re.search(r"def _queue\(doc, customers\):(.*?)\n\n\n", s, re.S).group(1)
    assert "CONSENT" in q and "_consent_required()" in q     # read again at the moment of queueing
    assert '"consented"' in s


def test_consent_fields_exist_on_customer():
    rows = json.loads((PKG / "fixtures" / "custom_field.json").read_text(encoding="utf-8"))
    names = {r["fieldname"] for r in rows if r["dt"] == "Customer"}
    assert {"paris_marketing_consent", "paris_consent_on"} <= names
