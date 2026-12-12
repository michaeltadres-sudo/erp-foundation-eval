"""D-100 (owner decision 12 Dec 2026): supplier shortage claims (البضاعة الناقصة من المورد), pure rules (no Frappe):
  python3 -m pytest -q tests/paris/test_shortage_claim_logic.py
Written first (failing) before apps/paris_erp/paris_erp/shortage_claim_logic.py and the F14 pack changes. Fake data only.

Example of the decision: supplier invoice 100 pieces, actually received 90, short 10. Stock holds 90 only; a claim for the 10's value is
recorded on the supplier; a deduction is financial only (a debit note with update stock off, or a journal entry), linked to the claim, never
twice; if the 10 arrive after their value was deducted the receipt is refused ([SHORT_CREDITED]) until the deduction is reversed."""
import json
import pathlib
import sys

import pytest

APP = pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"
PKG = APP / "paris_erp"
sys.path.insert(0, str(APP))
from paris_erp import lot_ledger as LL  # noqa: E402
from paris_erp import season_pack_logic as L  # noqa: E402
from paris_erp import shortage_claim_logic as C  # noqa: E402

S, SUP, CO = "Summer 2027", "SUP-A", "CO1"


def inv(qty=100, amount=1000, pr_detail="PRL-1", **kw):
    d = {"name": "PIL-1", "parent": "PI-1", "docstatus": 1, "is_return": 0, "update_stock": 0, "supplier": SUP, "company": CO, "item_code": "M1",
         "stock_qty": qty, "base_net_amount": amount, "pr_detail": pr_detail, "posting_date": "2027-03-05"}
    d.update(kw)
    return d


def rec(qty=90, **kw):
    d = {"name": "PRL-1", "parent": "PR-1", "docstatus": 1, "is_return": 0, "supplier": SUP, "company": CO, "item_code": "M1", "stock_qty": qty,
         "paris_season": S, "posting_date": "2027-03-01"}
    d.update(kw)
    return d


def claim(status=C.APPROVED, short=10, rate=10, value=None, settlements=(), received_later=0, approved=None):
    value = short * rate if value is None else value
    return {"name": "SHC-00001", "status": status, "supplier": SUP, "company": CO, "short_qty": short, "rate": rate, "requested_value": value,
            "claim_value": value, "approved_value": value if approved is None else approved, "received_later_qty": received_later,
            "settlements": [dict(s) for s in settlements], "status_before_goods": None}


def dn(name="DN-1", amount=100, **kw):
    d = {"doctype": "Purchase Invoice", "name": name, "supplier": SUP, "company": CO, "amount": amount, "is_return": 1, "update_stock": 0, "stock_rows": 0}
    d.update(kw)
    return d


def je(name="JE-1", amount=100, **kw):
    d = {"doctype": "Journal Entry", "name": name, "supplier": SUP, "company": CO, "amount": amount, "is_return": 0, "update_stock": 0, "stock_rows": 0}
    d.update(kw)
    return d


def code_of(fn):
    with pytest.raises(C.ClaimError) as e:
        fn()
    return e.value.code


# ---------------------------------------------------------------- the shortage is derived from the real documents (never typed)
def test_t1_invoice_100_received_90_short_10():
    d = C.derive(inv(), rec(), billed_on_receipt=100)
    assert (d["invoiced_qty"], d["received_qty"], d["short_qty"], d["rate"], d["short_value"], d["season"]) == (100, 90, 10, 10, 100, S)


def test_shortage_split_over_two_invoices_of_one_receipt_line_is_capped_by_the_line():
    # receipt 90; two invoices bill 50 + 50 on that line: short 10 in total, this line (50) carries at most 10
    assert C.derive(inv(qty=50, amount=500), rec(), billed_on_receipt=100)["short_qty"] == 10
    # this invoice line billed 4 only although the receipt line is billed 100 in all: at most 4 on this line
    assert C.derive(inv(qty=4, amount=40), rec(), billed_on_receipt=100)["short_qty"] == 4


def test_no_shortage_is_refused():
    assert code_of(lambda: C.derive(inv(qty=90, amount=900), rec(), billed_on_receipt=90)) == "SHC_NO_SHORTAGE"
    assert code_of(lambda: C.derive(inv(qty=80, amount=800), rec(), billed_on_receipt=80)) == "SHC_NO_SHORTAGE"


def test_explicit_pairing_of_an_invoice_line_without_receipt_link():
    d = C.derive(inv(pr_detail=None), rec(), paired=True)
    assert d["short_qty"] == 10 and d["short_value"] == 100


def test_invoice_that_moved_stock_or_is_a_return_or_not_submitted_is_refused():
    assert code_of(lambda: C.derive(inv(update_stock=1), rec(), billed_on_receipt=100)) == "SHC_INVOICE"
    assert code_of(lambda: C.derive(inv(is_return=1, stock_qty=-10), rec(), billed_on_receipt=100)) == "SHC_INVOICE"
    assert code_of(lambda: C.derive(inv(docstatus=0), rec(), billed_on_receipt=100)) == "SHC_INVOICE"
    assert code_of(lambda: C.derive(inv(docstatus=2), rec(), billed_on_receipt=100)) == "SHC_INVOICE"


def test_receipt_of_another_supplier_company_item_or_a_return_is_refused():
    for bad in (rec(supplier="SUP-B"), rec(company="CO2"), rec(item_code="M2"), rec(is_return=1, stock_qty=-5), rec(docstatus=2)):
        assert code_of(lambda b=bad: C.derive(inv(), b, billed_on_receipt=100)) == "SHC_RECEIPT"


def test_claim_value_at_most_the_short_value():
    assert C.claim_value(None, 10, 10) == 100
    assert C.claim_value(60, 10, 10) == 60
    assert C.claim_value("100.004", 10, 10) == 100
    for bad in (100.5, 0, -1, "x"):
        assert code_of(lambda b=bad: C.claim_value(b, 10, 10)) == "SHC_VALUE"


def test_one_binding_claim_per_invoice_line_and_per_receipt_line():
    ex = [{"name": "SHC-1", "status": C.DRAFT, "pi_detail": "PIL-1", "pr_detail": "PRL-1"}]
    assert C.duplicate(ex, "PIL-1", "PRL-1") == "SHC-1"
    assert C.duplicate(ex, "PIL-2", "PRL-1") == "SHC-1"          # the same shortage through another invoice line
    assert C.duplicate(ex, "PIL-1", "PRL-9") == "SHC-1"
    for st in (C.REJECTED, C.REVERSED):                           # a rejected or withdrawn claim binds nothing
        assert C.duplicate([dict(ex[0], status=st)], "PIL-1", "PRL-1") is None
    for st in (C.SUBMITTED, C.APPROVED, C.PARTLY, C.SETTLED, C.GOODS):
        assert C.duplicate([dict(ex[0], status=st)], "PIL-1", "PRL-1") == "SHC-1"


# ---------------------------------------------------------------- states
def test_state_flow():
    assert C.next_status(C.DRAFT, "submit") == C.SUBMITTED
    assert C.next_status(C.DRAFT, "approve") == C.APPROVED
    assert C.next_status(C.SUBMITTED, "approve") == C.APPROVED
    assert C.next_status(C.SUBMITTED, "reject") == C.REJECTED
    assert C.next_status(C.APPROVED, "reject") == C.REJECTED
    assert C.next_status(C.APPROVED, "withdraw") == C.REVERSED
    assert code_of(lambda: C.next_status(C.SUBMITTED, "submit")) == "SHC_STATE"
    assert code_of(lambda: C.next_status(C.APPROVED, "approve")) == "SHC_STATE"
    assert code_of(lambda: C.next_status(C.PARTLY, "reject", settled=40)) == "SHC_STATE"         # a deduction stands: reverse it first
    assert code_of(lambda: C.next_status(C.PARTLY, "withdraw", settled=40)) == "SHC_STATE"
    for st in (C.REJECTED, C.REVERSED, C.GOODS, C.SETTLED):
        for act in ("submit", "approve", "reject", "withdraw"):
            assert code_of(lambda s=st, a=act: C.next_status(s, a)) in ("SHC_STATE", "SHC_REJECTED")


def test_approved_value_is_at_most_the_claim_value():
    assert C.approved_value(None, 100) == 100
    assert C.approved_value(70, 100) == 70
    assert code_of(lambda: C.approved_value(101, 100)) == "SHC_VALUE"
    assert code_of(lambda: C.approved_value(0, 100)) == "SHC_VALUE"


# ---------------------------------------------------------------- settlement (financial only)
def test_t1_debit_note_settles_the_claim_once():
    c = claim()
    C.check_settlement(c, dn(amount=100))
    out = C.add_settlement(c, dn(amount=100), who="owner", when="2027-04-01 10:00:00")
    assert (out["status"], out["settled_value"], out["remaining_value"]) == (C.SETTLED, 100, 0)
    assert [(r["settlement_doctype"], r["settlement_name"], r["amount"], r["state"]) for r in out["settlements"]] == [("Purchase Invoice", "DN-1", 100, "Active")]


def test_t3_partial_deduction_6_of_10():
    out = C.add_settlement(claim(), dn(amount=60))
    assert (out["status"], out["settled_value"], out["remaining_value"]) == (C.PARTLY, 60, 40)
    c2 = dict(claim(status=C.PARTLY), settlements=out["settlements"])
    out2 = C.add_settlement(c2, je(amount=40))
    assert (out2["status"], out2["settled_value"], out2["remaining_value"]) == (C.SETTLED, 100, 0)


def test_t4_rejected_claim_is_never_settled():
    assert code_of(lambda: C.check_settlement(claim(status=C.REJECTED), dn())) == "SHC_REJECTED"


def test_unapproved_or_closed_claim_is_not_settled():
    assert code_of(lambda: C.check_settlement(claim(status=C.DRAFT), dn())) == "SHC_NOT_APPROVED"
    assert code_of(lambda: C.check_settlement(claim(status=C.SUBMITTED), dn())) == "SHC_NOT_APPROVED"
    assert code_of(lambda: C.check_settlement(claim(status=C.GOODS), dn())) == "SHC_CLOSED"
    assert code_of(lambda: C.check_settlement(claim(status=C.REVERSED), dn())) == "SHC_CLOSED"


def test_t6_repeated_settlement_is_refused():
    first = C.add_settlement(claim(), dn(amount=100))
    settled = dict(claim(status=C.SETTLED), settlements=first["settlements"])
    assert code_of(lambda: C.check_settlement(settled, dn("DN-2", amount=100))) == "SHC_DOUBLE"        # a second debit note
    assert code_of(lambda: C.check_settlement(settled, je("JE-2", amount=1))) == "SHC_DOUBLE"           # a second journal entry
    part = C.add_settlement(claim(), dn(amount=60))
    partly = dict(claim(status=C.PARTLY), settlements=part["settlements"])
    assert code_of(lambda: C.check_settlement(partly, dn("DN-1", amount=10))) == "SHC_DOUBLE"           # the same document twice
    assert code_of(lambda: C.check_settlement(partly, je("JE-3", amount=40.01))) == "SHC_DOUBLE"        # beyond what remains
    C.check_settlement(partly, je("JE-3", amount=40))                                                     # positive control


def test_settlement_must_be_financial_only():
    assert code_of(lambda: C.check_settlement(claim(), dn(update_stock=1))) == "SHC_STOCK"
    assert code_of(lambda: C.check_settlement(claim(), dn(stock_rows=2))) == "SHC_STOCK"
    assert code_of(lambda: C.check_settlement(claim(), dn(is_return=0))) == "SHC_STOCK"            # an ordinary invoice is no deduction
    assert code_of(lambda: C.check_settlement(claim(status=C.REJECTED), dn(update_stock=1))) == "SHC_STOCK"   # stock is checked first


def test_settlement_of_another_supplier_or_company_is_refused_and_amount_positive():
    assert code_of(lambda: C.check_settlement(claim(), dn(supplier="SUP-B"))) == "SHC_PARTY"
    assert code_of(lambda: C.check_settlement(claim(), je(company="CO2"))) == "SHC_PARTY"
    assert code_of(lambda: C.check_settlement(claim(), je(amount=0))) == "BAD_PAYLOAD"
    assert code_of(lambda: C.check_settlement(claim(), je(amount=-5))) == "BAD_PAYLOAD"


def test_approved_value_limits_the_settlement():
    c = claim(approved=70)
    assert code_of(lambda: C.check_settlement(c, dn(amount=80))) == "SHC_DOUBLE"
    assert C.add_settlement(c, dn(amount=70))["status"] == C.SETTLED


def test_t5_reversal_restores_the_remaining_and_the_status():
    first = C.add_settlement(claim(), dn(amount=100))
    settled = dict(claim(status=C.SETTLED), settlements=first["settlements"])
    out = C.reverse_settlement(settled, "Purchase Invoice", "DN-1", who="owner", when="2027-04-02 10:00:00")
    assert (out["status"], out["settled_value"], out["remaining_value"]) == (C.APPROVED, 0, 100)
    assert out["settlements"][0]["state"] == "Reversed" and out["settlements"][0]["reversed_by"] == "owner"
    again = dict(claim(status=C.APPROVED), settlements=out["settlements"])
    C.check_settlement(again, dn("DN-1-1", amount=100))                         # the amended debit note may settle it again
    assert C.reverse_settlement(again, "Purchase Invoice", "DN-1") is None         # nothing active to reverse
    two = C.add_settlement(claim(), dn(amount=60))
    two = C.add_settlement(dict(claim(status=C.PARTLY), settlements=two["settlements"]), je(amount=40))
    back = C.reverse_settlement(dict(claim(status=C.SETTLED), settlements=two["settlements"]), "Journal Entry", "JE-1")
    assert (back["status"], back["settled_value"], back["remaining_value"]) == (C.PARTLY, 60, 40)


def test_journal_entry_amount_is_the_supplier_rows_and_no_other_party():
    rows = [{"party_type": "Supplier", "party": SUP, "debit": 100, "credit": 0}, {"party_type": None, "party": None, "debit": 0, "credit": 100}]
    assert C.je_amount(rows, SUP) == 100
    assert code_of(lambda: C.je_amount(rows + [{"party_type": "Supplier", "party": "SUP-B", "debit": 5, "credit": 0}], SUP)) == "SHC_PARTY"
    assert code_of(lambda: C.je_amount(rows + [{"party_type": "Customer", "party": "C1", "debit": 5, "credit": 0}], SUP)) == "SHC_PARTY"
    assert code_of(lambda: C.je_amount([{"party_type": None, "party": None, "debit": 1, "credit": 1}], SUP)) == "SHC_PARTY"


# ---------------------------------------------------------------- the 10 arrive later
def test_t2_goods_after_the_value_was_deducted_are_refused():
    first = C.add_settlement(claim(), dn(amount=100))
    settled = dict(claim(status=C.SETTLED), settlements=first["settlements"])
    assert code_of(lambda: C.late_goods(settled, 10)) == "SHORT_CREDITED"
    part = C.add_settlement(claim(), dn(amount=60))
    assert code_of(lambda: C.late_goods(dict(claim(status=C.PARTLY), settlements=part["settlements"]), 4)) == "SHORT_CREDITED"


def test_t2_after_reversal_the_goods_close_the_claim():
    first = C.add_settlement(claim(), dn(amount=100))
    rev = C.reverse_settlement(dict(claim(status=C.SETTLED), settlements=first["settlements"]), "Purchase Invoice", "DN-1")
    c = dict(claim(status=rev["status"]), settlements=rev["settlements"])
    out = C.late_goods(c, 10)
    assert out["status"] == C.GOODS and out["received_later_qty"] == 10 and out["claim_value"] == 0


def test_t2b_goods_while_the_claim_is_open_close_it_with_no_deduction():
    for st in (C.DRAFT, C.SUBMITTED, C.APPROVED, C.REJECTED):
        out = C.late_goods(claim(status=st), 10)
        assert out["status"] == C.GOODS and out["status_before_goods"] == st and out["claim_value"] == 0 and out["approved_value"] == 0
    assert code_of(lambda: C.check_settlement(dict(claim(), status=C.GOODS), dn())) == "SHC_CLOSED"


def test_part_of_the_goods_arrive_and_the_claim_shrinks():
    out = C.late_goods(claim(), 4)
    assert (out["status"], out["received_later_qty"], out["claim_value"], out["approved_value"]) == (C.APPROVED, 4, 60, 60)
    c = dict(claim(), **out)
    assert code_of(lambda: C.late_goods(c, 7)) == "SHC_TOO_MANY"
    assert C.late_goods(c, 6)["status"] == C.GOODS


def test_late_goods_on_a_withdrawn_or_full_claim_are_refused():
    assert code_of(lambda: C.late_goods(claim(status=C.REVERSED), 1)) == "SHC_CLOSED"
    assert code_of(lambda: C.late_goods(claim(status=C.GOODS, received_later=10), 1)) in ("SHC_CLOSED", "SHC_TOO_MANY")
    assert code_of(lambda: C.late_goods(claim(), 0)) == "BAD_PAYLOAD"


def test_cancelled_late_receipt_restores_the_claim():
    out = C.late_goods(claim(status=C.SUBMITTED), 10)
    back = C.undo_late_goods(dict(claim(status=C.GOODS), **out), 10)
    assert (back["status"], back["received_later_qty"], back["claim_value"]) == (C.SUBMITTED, 0, 100)


# ---------------------------------------------------------------- the F14 pack
def shortage_docs():
    """Receipt PR-1 90 @10; invoice PI-1 100 @10 linked to the receipt line (supplier's invoice); GL: invoice 1000."""
    pr = [{"name": "PRL-1", "parent": "PR-1", "docstatus": 1, "supplier": SUP, "company": CO, "is_return": 0, "return_against": None,
           "item_code": "M1", "stock_qty": 90, "base_net_amount": 900, "paris_season": S, "posting_date": "2027-03-01"}]
    pi = [{"name": "PIL-1", "parent": "PI-1", "docstatus": 1, "supplier": SUP, "company": CO, "is_return": 0, "update_stock": 0, "pr_detail": "PRL-1",
           "return_against": None, "item_code": "M1", "stock_qty": 100, "base_net_amount": 1000, "paris_season": None, "posting_date": "2027-03-05"}]
    gl = [{"party_type": "Supplier", "party": SUP, "company": CO, "voucher_type": "Purchase Invoice", "voucher_no": "PI-1", "debit": 0, "credit": 1000,
           "posting_date": "2027-03-05", "is_cancelled": 0}]
    return pr, pi, gl


def dn_line(name="DNL-1", parent="DN-1", qty=-10, amount=-100, claim_name="SHC-00001", pr_detail="PRL-1"):
    """ERPNext's make_debit_note(PI-1): pr_detail = the original receipt line, purchase_invoice_item = the invoice line."""
    return {"name": name, "parent": parent, "docstatus": 1, "supplier": SUP, "company": CO, "is_return": 1, "update_stock": 0, "pr_detail": pr_detail,
            "purchase_invoice_item": "PIL-1", "return_against": "PI-1", "item_code": "M1", "stock_qty": qty, "base_net_amount": amount,
            "paris_season": None, "posting_date": "2027-04-01", "paris_shortage_claim": claim_name}


def gl_dn(amount=100, voucher="DN-1", vt="Purchase Invoice"):
    return {"party_type": "Supplier", "party": SUP, "company": CO, "voucher_type": vt, "voucher_no": voucher, "debit": amount, "credit": 0,
            "posting_date": "2027-04-01", "is_cancelled": 0}


def section(status=C.SETTLED, settled=100, docs=(("Purchase Invoice", "DN-1", 100),), suspects=()):
    rows = [{"settlement_doctype": dt, "settlement_name": n, "amount": a, "state": "Active"} for dt, n, a in docs]
    c = {"name": "SHC-00001", "status": status, "item_code": "M1", "purchase_invoice": "PI-1", "purchase_receipt": "PR-1", "pi_detail": "PIL-1",
         "pr_detail": "PRL-1", "short_qty": 10, "rate": 10, "claim_value": 100, "approved_value": 100, "settled_value": settled,
         "remaining_value": 100 - settled, "reason": "counted 90 at the warehouse", "season": S, "settlements": rows}
    return C.pack_section([c], S, suspects=list(suspects))


def build(pr, pi, gl, shortage=None, links=None):
    p = L.purchases(pr, pi, SUP, CO, S, claim_links=links)
    lg = L.ledger_figures(LL.Ledger(), SUP, S, p["stock_vouchers"])
    pay = L.payments(gl, SUP, CO, "2027-03-01", "2027-09-30")
    bal = L.open_balance(gl, SUP, CO, "2027-09-30")
    header = {"supplier": SUP, "supplier_name": "Supplier A", "season": S, "company": CO, "as_of": "2027-09-30", "currency": "EGP"}
    return L.build_pack(header, p, lg, pay, bal, {}, 0, shortage=shortage)


def test_pack_invoice_beyond_the_receipt_is_not_unbilled_nor_without_receipt():
    pr, pi, gl = shortage_docs()
    pk = build(pr, pi, gl)
    assert pk["totals"]["unbilled_value"] == 0 and pk["purchases"]["billed_without_receipt"] == []
    assert pk["totals"]["received_qty"] == 90 and pk["totals"]["billed_value"] == 1000


def test_pack_settled_claim_is_inside_b_and_never_deducted_again():
    pr, pi, gl = shortage_docs()
    p_before = build(pr, pi, gl)["totals"]["proposed_settlement"]                 # 1000: nothing deducted yet
    pk = build(pr, pi + [dn_line()], gl + [gl_dn()], shortage=section())
    assert p_before == 1000 and pk["totals"]["open_balance"] == 900 and pk["totals"]["proposed_settlement"] == 900     # deducted once, by B
    assert pk["totals"]["awaiting_value"] == 0 and pk["returns"]["unlinked_credits"] == [] and pk["returns"]["credits"] == []
    assert [x["document"] for x in pk["shortage"]["credits"]] == ["DN-1"]
    assert (pk["totals"]["shortage_claim_value"], pk["totals"]["shortage_settled_value"], pk["totals"]["shortage_open_value"]) == (100, 100, 0)
    ctl = {c["name"]: c["ok"] for c in pk["controls"]}
    assert ctl["claims_not_already_credited"] and ctl["shortage_claims_resolved"] and ctl["no_goods_after_credited_shortage"]


def test_pack_a_claim_debit_note_never_credits_a_real_return():
    """Without the claim link, make_debit_note(PI-1) carries pr_detail = the receipt line and would be taken as the credit of a real return of
    that line, so A would drop although the return is still awaiting its credit note (deducted twice). With the link A stays."""
    pr, pi, gl = shortage_docs()
    pr.append({"name": "PRL-R", "parent": "R-1", "docstatus": 1, "supplier": SUP, "company": CO, "is_return": 1, "return_against": "PR-1",
               "purchase_receipt_item": "PRL-1", "item_code": "M1", "stock_qty": -5, "base_net_amount": -50, "paris_season": S, "posting_date": "2027-03-20"})
    linked = build(pr, pi + [dn_line()], gl + [gl_dn()], shortage=section())
    assert linked["totals"]["awaiting_value"] == 50
    unlinked = build(pr, pi + [dn_line(claim_name=None)], gl + [gl_dn()])
    assert unlinked["totals"]["awaiting_value"] == 0                                 # the bug the link prevents
    assert linked["totals"]["proposed_settlement"] == unlinked["totals"]["proposed_settlement"] - 50


def test_pack_claim_journal_is_not_an_unlinked_credit():
    pr, pi, gl = shortage_docs()
    led_claims = LL.Ledger().apply([dict(type="purchase", item="M1", wh="W1", qty=90, price=10, supplier=SUP, invoice="PR-1", date="2027-03-01", season=S),
                                    dict(type="sale", id="SI-1", line="SIL-1", item="M1", wh="W1", qty=4, price=8)])
    p = L.purchases(pr, pi, SUP, CO, S)
    pay = L.payments(gl + [gl_dn(voucher="JE-1", vt="Journal Entry")], SUP, CO, "2027-03-01", "2027-09-30")
    lg = L.ledger_figures(led_claims, SUP, S, p["stock_vouchers"])
    header = {"supplier": SUP, "season": S, "company": CO, "as_of": "2027-09-30"}
    with_link = L.build_pack(header, p, lg, pay, 900, {}, 0, shortage=section(docs=(("Journal Entry", "JE-1", 100),)))
    without = L.build_pack(header, p, lg, pay, 900, {}, 0)
    assert lg["claim_total"] == 8
    assert {c["name"]: c["ok"] for c in with_link["controls"]}["claims_not_already_credited"] is True
    assert {c["name"]: c["ok"] for c in without["controls"]}["claims_not_already_credited"] is False      # the control still fails without it


def test_pack_open_approved_claim_is_shown_as_s_not_counted_and_needs_review():
    pr, pi, gl = shortage_docs()
    pk = build(pr, pi, gl, shortage=section(status=C.APPROVED, settled=0, docs=()))
    st = pk["settlement"]
    assert st["value"] == 1000 and st["formula"] == "P = B + U - A - K"
    assert st["S"]["amount"] == 100 and st["S"]["included"] is False and st["S"]["after_s"] == 900
    assert pk["totals"]["shortage_open_value"] == 100
    ctl = {c["name"]: c["ok"] for c in pk["controls"]}
    assert ctl["shortage_claims_resolved"] is False and st["needs_review"] is True


def test_pack_draft_claim_also_needs_review_and_closed_ones_do_not():
    pr, pi, gl = shortage_docs()
    for st, ok in ((C.DRAFT, False), (C.SUBMITTED, False), (C.PARTLY, False), (C.REJECTED, True), (C.GOODS, True), (C.REVERSED, True)):
        pk = build(pr, pi, gl, shortage=section(status=st, settled=60 if st == C.PARTLY else 0, docs=()))
        assert {c["name"]: c["ok"] for c in pk["controls"]}["shortage_claims_resolved"] is ok, st


def test_pack_goods_after_a_credited_claim_unlinked_need_review():
    pr, pi, gl = shortage_docs()
    pk = build(pr, pi, gl, shortage=section(suspects=[{"document": "PR-9", "line": "PRL-9", "item": "M1", "qty": 10, "claim": "SHC-00001"}]))
    assert {c["name"]: c["ok"] for c in pk["controls"]}["no_goods_after_credited_shortage"] is False and pk["check_needed"] is True


def test_pack_late_goods_linked_to_the_claim_are_not_unbilled():
    pr, pi, gl = shortage_docs()
    pr.append({"name": "PRL-L", "parent": "PR-L", "docstatus": 1, "supplier": SUP, "company": CO, "is_return": 0, "return_against": None,
               "item_code": "M1", "stock_qty": 10, "base_net_amount": 100, "paris_season": S, "posting_date": "2027-04-10",
               "paris_shortage_claim": "SHC-00001"})
    pk = build(pr, pi, gl, shortage=section(status=C.GOODS, settled=0, docs=()))
    assert pk["totals"]["received_qty"] == 100 and pk["totals"]["unbilled_value"] == 0        # the invoice already billed them
    assert pk["totals"]["proposed_settlement"] == 1000


def test_pack_explicit_pairing_counts_the_invoice_as_linked():
    pr, pi, gl = shortage_docs()
    pi[0]["pr_detail"], pi[0]["paris_season"] = None, S          # an invoice entered without its receipt link carries its own season
    plain = build(pr, pi, gl)
    assert plain["totals"]["unbilled_value"] == 900 and plain["purchases"]["billed_without_receipt"]
    paired = build(pr, pi, gl, links={"PIL-1": "PRL-1"})
    assert paired["totals"]["unbilled_value"] == 0 and paired["purchases"]["billed_without_receipt"] == []


def test_pack_without_claims_is_unchanged():
    pr, pi, gl = shortage_docs()
    a, b = build(pr, pi, gl), build(pr, pi, gl, shortage=C.pack_section([], S))
    assert a["totals"]["proposed_settlement"] == b["totals"]["proposed_settlement"] and a["controls"] == b["controls"]


def test_pack_shortage_sheet_and_html():
    pr, pi, gl = shortage_docs()
    pk = build(pr, pi + [dn_line()], gl + [gl_dn()], shortage=section())
    titles = [t for t, _r in L.sheets(pk)]
    assert any("Shortage" in t for t in titles) and all(len(t) <= 31 for t in titles)
    sh = dict(L.sheets(pk))[[t for t in titles if "Shortage" in t][0]]
    assert sh[0][:3] == ["claim", "status", "item"] and sh[1][0] == "SHC-00001"
    html = L.render_html(pk, "SPK-00001")
    assert "مطالبات البضاعة الناقصة" in html and "SHC-00001" in html


def test_pack_section_totals():
    sec = C.pack_section([
        {"name": "A", "status": C.SETTLED, "claim_value": 100, "approved_value": 100, "settled_value": 100, "remaining_value": 0, "season": S,
         "settlements": [{"settlement_doctype": "Purchase Invoice", "settlement_name": "DN-1", "amount": 100, "state": "Active"}]},
        {"name": "B", "status": C.PARTLY, "claim_value": 50, "approved_value": 40, "settled_value": 10, "remaining_value": 30, "season": S,
         "settlements": [{"settlement_doctype": "Journal Entry", "settlement_name": "JE-1", "amount": 10, "state": "Active"},
                         {"settlement_doctype": "Journal Entry", "settlement_name": "JE-0", "amount": 10, "state": "Reversed"}]},
        {"name": "C", "status": C.DRAFT, "claim_value": 20, "approved_value": 0, "settled_value": 0, "remaining_value": 20, "season": S, "settlements": []},
        {"name": "D", "status": C.REJECTED, "claim_value": 70, "approved_value": 0, "settled_value": 0, "remaining_value": 0, "season": S, "settlements": []},
        {"name": "W", "status": C.APPROVED, "claim_value": 9, "approved_value": 9, "settled_value": 0, "remaining_value": 9, "season": "Winter 2027",
         "settlements": []},
    ], S)
    assert [x["name"] for x in sec["lines"]] == ["A", "B", "C", "D"]
    assert (sec["claim_value"], sec["settled_value"], sec["open_value"], sec["unapproved_value"]) == (240, 110, 30, 20)
    assert sec["settlement_docs"] == ["DN-1", "JE-1"] and sec["open_claims"] == ["B", "C"]


# ---------------------------------------------------------------- permissions and wiring
def test_actions_are_the_owners_by_default():
    assert C.ACTIONS == {"SHC-VIEW": (), "SHC-CREATE": (), "SHC-APPROVE": (), "SHC-SETTLE": ()}


def test_evidence_file_names_have_a_token_and_are_recognised():
    n = C.file_name("SHC-00001", "a" * 32, "pdf")
    assert n == "shortage-claim-shc-00001-" + "a" * 32 + ".pdf" and C.looks_like_claim_file("/private/files/" + n)
    assert C.looks_like_claim_file("/private/files/" + n.upper().replace(".PDF", ".pdf"))
    assert C.looks_like_claim_file("/private%2Ffiles%2F" + n)
    assert not C.looks_like_claim_file("/private/files/shortage-claim-x.pdf")
    with pytest.raises(ValueError):
        C.file_name("SHC-00001", "zz", "pdf")
    with pytest.raises(ValueError):
        C.file_name("SHC-00001", "a" * 32, "exe")


def test_doctypes_are_locked_down():
    for folder, name in (("paris_shortage_claim", "PARIS Shortage Claim"), ("paris_shortage_claim_settlement", "PARIS Shortage Claim Settlement")):
        meta = json.loads((PKG / "paris_erp" / "doctype" / folder / f"{folder}.json").read_text())
        assert meta["name"] == name and meta.get("track_changes", 0) == 0 and not meta.get("is_submittable") and not meta.get("allow_rename")
        for p in meta.get("permissions", []):
            assert not any(p.get(k) for k in ("write", "create", "delete", "share", "import", "submit", "cancel", "amend")), p
    meta = json.loads((PKG / "paris_erp" / "doctype" / "paris_shortage_claim" / "paris_shortage_claim.json").read_text())
    names = {f["fieldname"] for f in meta["fields"]}
    assert {"company", "supplier", "season", "purchase_invoice", "pi_detail", "purchase_receipt", "pr_detail", "item_code", "invoiced_qty",
            "received_qty", "short_qty", "rate", "claim_value", "reason", "status", "supplier_approval_note", "approval_document",
            "settlements", "settled_value", "remaining_value", "received_later_qty"} <= names
    st = [f for f in meta["fields"] if f["fieldname"] == "status"][0]
    assert st["options"].split("\n") == list(C.STATUSES)


def test_custom_fields_link_the_settlement_documents():
    rows = json.loads((PKG / "fixtures" / "custom_field.json").read_text())
    have = {(r["dt"], r["fieldname"]): r for r in rows}
    for dt in ("Purchase Invoice", "Journal Entry", "Purchase Receipt Item"):
        r = have[(dt, "paris_shortage_claim")]
        assert r["fieldtype"] == "Link" and r["options"] == "PARIS Shortage Claim" and not r.get("allow_on_submit") and r["module"] == "PARIS ERP"


def test_hooks_wired():
    src = (PKG / "hooks.py").read_text()
    for s in ('has_permission["PARIS Shortage Claim"]', 'permission_query_conditions["PARIS Shortage Claim"]',
              'permission_query_conditions["PARIS Shortage Claim Settlement"]', "paris_erp.shortage_claim.on_invoice_event",
              "paris_erp.shortage_claim.on_journal_event", "paris_erp.shortage_claim.on_receipt_event", "paris_erp.shortage_claim.guard_file",
              "paris_erp.shortage_claim.guard_share", "paris_erp.shortage_claim.before_request", "paris_erp.shortage_claim.after_auth",
              "paris_erp.shortage_claim.q_version", "paris_erp.shortage_claim.file_permission", "paris_erp.shortage_claim.q_file"):
        assert s in src, s
