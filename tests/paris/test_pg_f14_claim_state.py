"""PILOT-GATE (brief item F14): a SUP-PL price-difference claim (K) deducted in an APPROVED season pack is settled: a later pack of the same
supplier and season never deducts it again, and every claim line is either open (in K) or settled (named pack). Pure Python, no Frappe."""
import pathlib
import sys

APP = pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"
sys.path.insert(0, str(APP))
from paris_erp import season_pack_logic as L  # noqa: E402

LINE = {"model": "M", "item": "I1", "size": "S", "colour": "Red", "season": "W26", "invoice": "PINV-1", "invoice_date": "2026-10-01",
        "qty": 2.0, "purchase_price": 300.0, "sale_price": 250.0, "difference": 50.0, "claim": 100.0}


def test_settled_index_from_approved_packs():
    idx = L.settled_claims_index([{"name": "SPK-1", "claims": {"lines": [LINE]}}])
    assert idx[L.claim_key(LINE)] == {"claim": 100.0, "qty": 2.0, "packs": ["SPK-1"]}


def test_claims_already_settled_are_not_deducted_again():
    idx = L.settled_claims_index([{"name": "SPK-1", "claims": {"lines": [LINE]}}])
    later = dict(LINE, qty=3.0, claim=150.0)          # one more piece sold at the same price since the first pack
    ledger = {"claims": [later], "claim_total": 150.0}
    out = L.apply_settled_claims(ledger, idx)
    assert out["claim_total"] == 50.0                  # only the new piece
    assert out["claim_settled_total"] == 100.0 and out["claim_gross_total"] == 150.0
    assert [c["state"] for c in out["claims"]] == ["open"]
    assert out["claims_settled"][0]["packs"] == ["SPK-1"]


def test_fully_settled_line_leaves_k_zero():
    idx = L.settled_claims_index([{"name": "SPK-1", "claims": {"lines": [LINE]}}])
    out = L.apply_settled_claims({"claims": [dict(LINE)], "claim_total": 100.0}, idx)
    assert out["claim_total"] == 0.0 and out["claims"] == [] and out["claim_settled_total"] == 100.0


def test_no_approved_pack_changes_nothing():
    out = L.apply_settled_claims({"claims": [dict(LINE)], "claim_total": 100.0}, {})
    assert out["claim_total"] == 100.0 and out["claim_settled_total"] == 0.0
