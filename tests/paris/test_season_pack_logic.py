"""F14 SEASON-END SETTLEMENT PACK PER SUPPLIER (D-083). Pure-Python tests on paris_erp/season_pack_logic.py (no Frappe):
  python3 -m pytest -q tests/paris/test_season_pack_logic.py
Written first: they fail until season_pack_logic.py exists. Fake data only.

The worked example (docs/features/F14.md, "How the figures are made"): supplier SUP-A, season Summer 2027, company CO1.
  PR-1   receipt  M1 10 @ 100                  PI-1-1 (amendment of the cancelled PI-1) bills 8 of PR-1's line -> 2 received, not billed = 200
  PI-2   invoice with Update Stock  M2 5 @ 60  (its own receipt)
  R-1    return receipt of PR-1  M1 2  -> credited by DN-1 (a debit note made from R-1, line link)
  R-2    return receipt of PR-1  M1 1  -> no debit note: AWAITING a credit note, 100
  DN-2   debit note linked to no receipt  -50  (an allowance: a credit, listed apart)
  noise: cancelled / draft / other supplier / other company / other season documents
  GL: open balance 220; in the window: payment 500, journal 30
  Lot ledger: M1 4 sold @ 80 (claim 4 x 20 = 80), M1 2 @ 150, M2 3 @ 90 -> sold 9, value 890, cost 780; left M1 1 (100) + M2 2 (120) = 220
  P = B + U - A - K = 220 + 200 - 100 - 80 = 240"""
import csv
import io
import json
import pathlib
import sys
from datetime import date

import pytest

APP = pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"
PKG = APP / "paris_erp"
sys.path.insert(0, str(APP))
from paris_erp import lot_ledger as LL  # noqa: E402
from paris_erp import season_pack_logic as L  # noqa: E402

S, W, SUP, CO = "Summer 2027", "Winter 2027", "SUP-A", "CO1"


def prl(name, parent, qty, amount, item="M1", season=S, docstatus=1, supplier=SUP, company=CO, is_return=0, against=None, day="2027-03-01"):
    return {"name": name, "parent": parent, "docstatus": docstatus, "supplier": supplier, "company": company, "is_return": is_return,
            "return_against": against, "item_code": item, "stock_qty": qty, "base_net_amount": amount, "paris_season": season, "posting_date": day}


def pil(name, parent, qty, amount, item="M1", season=None, docstatus=1, supplier=SUP, company=CO, is_return=0, update_stock=0, pr_detail=None,
        against=None, day="2027-03-05"):
    return {"name": name, "parent": parent, "docstatus": docstatus, "supplier": supplier, "company": company, "is_return": is_return,
            "update_stock": update_stock, "pr_detail": pr_detail, "return_against": against, "item_code": item, "stock_qty": qty,
            "base_net_amount": amount, "paris_season": season, "posting_date": day}


def documents():
    pr = [prl("PRL-1", "PR-1", 10, 1000),
          prl("PRL-R1", "R-1", -2, -200, is_return=1, against="PR-1", day="2027-05-01"),
          prl("PRL-R2", "R-2", -1, -100, is_return=1, against="PR-1", day="2027-05-02"),
          # noise
          prl("PRL-C", "PR-C", 7, 700, docstatus=2),                          # cancelled
          prl("PRL-C1", "PR-C-1", 7, 700, docstatus=0),                       # its draft amendment
          prl("PRL-B", "PR-B", 4, 400, supplier="SUP-B"),                     # another supplier
          prl("PRL-X", "PR-X", 6, 600, company="CO2"),                        # another company
          prl("PRL-W", "PR-W", 3, 300, season=W)]                             # another season
    pi = [pil("PIL-1", "PI-1", 8, 800, pr_detail="PRL-1", docstatus=2),        # the cancelled original
          pil("PIL-11", "PI-1-1", 8, 800, pr_detail="PRL-1"),                  # its submitted amendment: counts once
          pil("PIL-2", "PI-2", 5, 300, item="M2", season=S, update_stock=1),
          pil("PIL-D1", "DN-1", -2, -200, is_return=1, pr_detail="PRL-R1", against="PI-1-1", day="2027-05-03"),
          pil("PIL-D2", "DN-2", -1, -50, is_return=1, season=S, day="2027-05-04"),
          # noise
          pil("PIL-B", "PI-B", 4, 400, supplier="SUP-B", season=S),
          pil("PIL-X", "PI-X", 2, 200, company="CO2", season=S),
          pil("PIL-DX", "DN-X", -1, -100, is_return=1, pr_detail="PRL-R2", docstatus=2),   # a cancelled debit note of R-2: R-2 still awaits
          pil("PIL-W", "PI-W", 3, 300, pr_detail="PRL-W")]                    # bills the Winter receipt: Winter season by the link
    return pr, pi


def ledger():
    ev = [
        dict(type="purchase", item="M1", wh="W1", qty=10, price=100, supplier=SUP, invoice="PR-1", date="2027-03-01", season=S),
        dict(type="purchase", item="M2", wh="W1", qty=5, price=60, supplier=SUP, invoice="PI-2", date="2027-03-05", season=S),
        dict(type="purchase", item="M1", wh="W2", qty=6, price=100, supplier=SUP, invoice="PR-X", date="2027-03-01", season=S),   # CO2
        dict(type="purchase", item="M1", wh="W2", qty=4, price=100, supplier="SUP-B", invoice="PR-B", date="2027-03-01", season=S),
        dict(type="purchase", item="M1", wh="W2", qty=3, price=100, supplier=SUP, invoice="PR-W", date="2027-03-01", season=W),
        dict(type="purchase_return", item="M1", wh="W1", qty=2, invoice="PR-1"),
        dict(type="purchase_return", item="M1", wh="W1", qty=1, invoice="PR-1"),
        dict(type="sale", id="SI-1", line="SIL-1", item="M1", wh="W1", qty=4, price=80),
        dict(type="sale", id="SI-2", line="SIL-2", item="M1", wh="W1", qty=2, price=150),
        dict(type="sale", id="SI-3", line="SIL-3", item="M2", wh="W1", qty=3, price=90),
        dict(type="sale", id="SI-4", line="SIL-4", item="M1", wh="W2", qty=5, price=50),      # takes PR-X's lot (CO2): not ours
        dict(type="sale", id="SI-5", line="SIL-5", item="M2", wh="W1", qty=1, price=95),
        dict(type="sale_return", item="M2", wh="W1", qty=1, against_line="SIL-5"),             # returned: netted
    ]
    return LL.Ledger().apply(ev)


def gl():
    def g(v, vt, debit=0, credit=0, day="2027-04-01", party=SUP, company=CO, cancelled=0):
        return {"party_type": "Supplier", "party": party, "company": company, "voucher_type": vt, "voucher_no": v, "debit": debit, "credit": credit,
                "posting_date": day, "is_cancelled": cancelled}
    return [g("PI-1-1", "Purchase Invoice", credit=800, day="2027-03-05"), g("PI-2", "Purchase Invoice", credit=300, day="2027-03-05"),
            g("DN-1", "Purchase Invoice", debit=200, day="2027-05-03"), g("DN-2", "Purchase Invoice", debit=50, day="2027-05-04"),
            g("PE-1", "Payment Entry", debit=500), g("PE-0", "Payment Entry", debit=100, day="2026-12-01"),
            g("JE-1", "Journal Entry", debit=30, day="2027-06-01"),
            g("PE-C", "Payment Entry", debit=999, cancelled=1), g("PI-1", "Purchase Invoice", credit=800, day="2027-03-05", cancelled=1),
            g("PE-B", "Payment Entry", debit=70, party="SUP-B"), g("PE-X", "Payment Entry", debit=40, company="CO2"),
            g("PI-F", "Purchase Invoice", credit=77, day="2028-01-01")]          # after the pack's date


AS_OF, START, END = "2027-09-30", "2027-03-01", "2027-09-30"


def make(cfg=None, pending=0, led=None):
    pr, pi = documents()
    p = L.purchases(pr, pi, SUP, CO, S)
    lg = L.ledger_figures(led or ledger(), SUP, S, p["stock_vouchers"])
    pay = L.payments(gl(), SUP, CO, START, END)
    bal = L.open_balance(gl(), SUP, CO, AS_OF)
    header = {"supplier": SUP, "supplier_name": "Supplier A", "season": S, "company": CO, "as_of": AS_OF, "currency": "EGP"}
    return L.build_pack(header, p, lg, pay, bal, cfg or {}, pending)


# ---------------------------------------------------------------- the worked example
def test_purchases_and_returns_of_the_worked_example():
    pr, pi = documents()
    t = L.purchases(pr, pi, SUP, CO, S)["totals"]
    assert t["received_qty"] == 15
    assert t["billed_value"] == 1100
    assert t["unbilled_qty"] == 2 and t["unbilled_value"] == 200
    assert t["purchases_value"] == 1300
    assert t["returned_qty"] == 3
    assert t["credited_value"] == 250
    assert t["awaiting_qty"] == 1 and t["awaiting_value"] == 100


def test_awaiting_lists_only_the_unmatched_return():
    pr, pi = documents()
    p = L.purchases(pr, pi, SUP, CO, S)
    assert [(a["document"], a["qty"], a["value"]) for a in p["awaiting"]] == [("R-2", 1, 100)]
    assert [c["document"] for c in p["unlinked_credits"]] == ["DN-2"]


def test_ledger_figures_of_the_worked_example():
    pr, pi = documents()
    p = L.purchases(pr, pi, SUP, CO, S)
    assert p["stock_vouchers"] == ["PI-2", "PR-1"]
    lg = L.ledger_figures(ledger(), SUP, S, p["stock_vouchers"])
    assert lg["sold_qty"] == 9 and lg["sold_value"] == 890 and lg["sold_cost"] == 780
    assert lg["remaining_qty"] == 3 and lg["remaining_cost"] == 220
    assert lg["claim_total"] == 80 and [(c["invoice"], c["qty"], c["claim"]) for c in lg["claims"]] == [("PR-1", 4, 80)]
    assert lg["ledger_qty"] == 15 and lg["ledger_returned_qty"] == 3 and lg["problems"] == []


def test_payments_and_balance_of_the_worked_example():
    pay = L.payments(gl(), SUP, CO, START, END)
    assert pay["payments_total"] == 500 and pay["journal_total"] == 30
    assert [x["voucher_no"] for x in pay["lines"]] == ["PE-1", "JE-1"]
    assert L.open_balance(gl(), SUP, CO, AS_OF) == 220


def test_proposed_settlement_of_the_worked_example():
    pk = make()
    assert pk["totals"]["proposed_settlement"] == 240
    assert pk["settlement"]["formula"] == "P = B + U - A - K"
    assert pk["settlement"]["direction"] == "pay_supplier" and pk["settlement"]["proposal_only"] is True
    assert [(t["key"], t["counted"]) for t in pk["settlement"]["terms"]] == [("B", 220), ("U", 200), ("A", -100), ("K", -80)]
    # D-072 change (review 11 Dec, should-fix 1): the worked example holds an allowance debit note (DN-2) and a journal (JE-1) while the claims
    # K = 80 are deducted, so the new settlement control "claims_not_already_credited" flags it. The four document-vs-ledger controls are still
    # all asserted to pass; the positive control (no DN-2, no JE-1: nothing flagged) is test_worked_example_without_possible_claim_credit_is_clean.
    ledger_controls = [c for c in pk["controls"] if c.get("kind") == "ledger"]
    assert len(ledger_controls) == 4 and all(c["ok"] for c in ledger_controls)
    assert pk["check_needed"] is True and [c["name"] for c in pk["controls"] if not c["ok"]] == ["claims_not_already_credited"]


def test_worked_example_without_possible_claim_credit_is_clean():
    pr, pi = documents()
    pi = [r for r in pi if r["parent"] != "DN-2"]
    rows = [r for r in gl() if r["voucher_no"] not in ("DN-2", "JE-1")]
    p = L.purchases(pr, pi, SUP, CO, S)
    lg = L.ledger_figures(ledger(), SUP, S, p["stock_vouchers"])
    header = {"supplier": SUP, "supplier_name": "Supplier A", "season": S, "company": CO, "as_of": AS_OF, "currency": "EGP"}
    pk = L.build_pack(header, p, lg, L.payments(rows, SUP, CO, START, END), L.open_balance(rows, SUP, CO, AS_OF), {}, 0)
    assert pk["check_needed"] is False and all(c["ok"] for c in pk["controls"]) and pk["settlement"]["needs_review"] is False


def test_remaining_stock_is_shown_but_not_in_the_proposal():
    pk = make()
    assert pk["totals"]["remaining_cost"] == 220
    assert pk["totals"]["proposed_settlement"] == pk["totals"]["open_balance"] + 200 - 100 - 80


# ---------------------------------------------------------------- what never counts
def test_cancelled_original_never_counts_and_amendment_counts_once():
    pr, pi = documents()
    p = L.purchases(pr, pi, SUP, CO, S)
    assert [b["document"] for b in p["billed"]].count("PI-1-1") == 1 and "PI-1" not in [b["document"] for b in p["billed"]]
    pi2 = [r for r in pi if r["parent"] != "PI-1-1"]          # control: without the amendment, the whole receipt is unbilled
    assert L.purchases(pr, pi2, SUP, CO, S)["totals"]["unbilled_value"] == 1000


def test_draft_amendment_and_cancelled_receipt_never_count():
    pr, pi = documents()
    p = L.purchases(pr, pi, SUP, CO, S)
    docs = {x["document"] for k in ("received", "returned", "unbilled") for x in p[k]}
    assert not docs & {"PR-C", "PR-C-1"}
    pr2 = [dict(r, docstatus=1) if r["parent"] == "PR-C-1" else r for r in pr]     # control: the same row submitted counts
    assert L.purchases(pr2, pi, SUP, CO, S)["totals"]["received_qty"] == 22


def test_another_suppliers_documents_never_count():
    pr, pi = documents()
    p = L.purchases(pr, pi, SUP, CO, S)
    assert not {"PR-B", "PI-B"} & {x["document"] for k in ("received", "billed") for x in p[k]}
    assert L.purchases(pr, pi, "SUP-B", CO, S)["totals"]["received_qty"] == 4           # control


def test_another_companys_documents_never_count():
    pr, pi = documents()
    p = L.purchases(pr, pi, SUP, CO, S)
    assert not {"PR-X", "PI-X"} & {x["document"] for k in ("received", "billed") for x in p[k]}
    assert L.purchases(pr, pi, SUP, "CO2", S)["totals"]["received_qty"] == 6             # control


def test_another_season_never_counts_and_a_link_carries_the_receipts_season():
    pr, pi = documents()
    p = L.purchases(pr, pi, SUP, CO, S)
    assert "PI-W" not in [b["document"] for b in p["billed"]] and "PR-W" not in [r["document"] for r in p["received"]]
    pw = L.purchases(pr, pi, SUP, CO, W)
    assert [b["document"] for b in pw["billed"]] == ["PI-W"] and pw["totals"]["unbilled_value"] == 0


def test_returns_already_credited_are_not_awaiting_and_a_cancelled_debit_note_credits_nothing():
    pr, pi = documents()
    p = L.purchases(pr, pi, SUP, CO, S)
    assert "R-1" not in [a["document"] for a in p["awaiting"]]
    pi2 = [dict(r, docstatus=1) if r["parent"] == "DN-X" else r for r in pi]          # control: once DN-X is submitted, R-2 is credited
    assert L.purchases(pr, pi2, SUP, CO, S)["awaiting"] == []


def test_partial_credit_leaves_the_rest_awaiting():
    pr, pi = documents()
    pi2 = [dict(r, stock_qty=-1, base_net_amount=-100) if r["parent"] == "DN-1" else r for r in pi]
    aw = L.purchases(pr, pi2, SUP, CO, S)["awaiting"]
    assert [(a["document"], a["qty"], a["value"], a["credited_qty"]) for a in aw] == [("R-1", 1, 100, 1), ("R-2", 1, 100, 0)]


def test_debit_note_with_update_stock_is_its_own_credit():
    pr, pi = documents()
    pi2 = pi + [pil("PIL-DS", "DN-S", -2, -120, item="M2", season=S, is_return=1, update_stock=1, against="PI-2")]
    p = L.purchases(pr, pi2, SUP, CO, S)
    assert p["totals"]["returned_qty"] == 5 and p["totals"]["credited_value"] == 370
    assert [a["document"] for a in p["awaiting"]] == ["R-2"] and "DN-S" not in [c["document"] for c in p["unlinked_credits"]]


def test_debit_note_linked_to_another_suppliers_return_counts_for_nobody_here():
    pr, pi = documents()
    pi2 = pi + [pil("PIL-DB", "DN-B", -1, -100, supplier="SUP-B", is_return=1, pr_detail="PRL-R2")]
    assert [a["document"] for a in L.purchases(pr, pi2, SUP, CO, S)["awaiting"]] == ["R-2"]


def test_billed_without_receipt_is_listed():
    pr, pi = documents()
    pi2 = pi + [pil("PIL-N", "PI-N", 2, 150, season=S)]
    p = L.purchases(pr, pi2, SUP, CO, S)
    assert [b["document"] for b in p["billed_without_receipt"]] == ["PI-N"] and p["totals"]["billed_value"] == 1250
    assert p["totals"]["received_qty"] == 15                                         # billed, but no goods in


def test_ledger_lots_of_another_company_supplier_or_season_never_count():
    led = ledger()
    lg = L.ledger_figures(led, SUP, S, ["PR-1", "PI-2"])
    assert {x["document"] for x in lg["lots"]} == {"PR-1", "PI-2"}
    assert L.ledger_figures(led, SUP, S, ["PR-1", "PI-2", "PR-X"])["sold_qty"] == 14      # control: CO2's lot, if it were ours
    assert L.ledger_figures(led, "SUP-B", S, ["PR-B"])["lots"][0]["qty"] == 4
    assert L.ledger_figures(led, SUP, W, ["PR-W"])["remaining_qty"] == 3 and L.ledger_figures(led, SUP, W, ["PR-1"])["lots"] == []


def test_internal_sales_are_not_sold():
    ev = [dict(type="purchase", item="M1", wh="W1", qty=5, price=100, supplier=SUP, invoice="PR-1", date="2027-03-01", season=S),
          dict(type="sale", id="SI-I", line="SIL-I", item="M1", wh="W1", qty=2, price=70, internal=True, to_wh="W2")]
    lg = L.ledger_figures(LL.Ledger().apply(ev), SUP, S, ["PR-1"])
    assert lg["sold_qty"] == 0 and lg["remaining_qty"] == 5 and lg["claim_total"] == 0


# ---------------------------------------------------------------- the GL
def test_payments_window_bounds_are_inclusive_and_cancelled_rows_never_count():
    pay = L.payments(gl(), SUP, CO, "2027-04-01", "2027-04-01")
    assert pay["payments_total"] == 500 and pay["journal_total"] == 0
    pay2 = L.payments(gl(), SUP, CO, "2026-12-01", "2027-09-30")
    assert pay2["payments_total"] == 600                                       # PE-0 inside the wider window; PE-C (cancelled) never


def test_a_refund_is_a_negative_payment():
    rows = gl() + [{"party_type": "Supplier", "party": SUP, "company": CO, "voucher_type": "Payment Entry", "voucher_no": "PE-R", "debit": 0,
                    "credit": 25, "posting_date": "2027-05-01", "is_cancelled": 0}]
    assert L.payments(rows, SUP, CO, START, END)["payments_total"] == 475


def test_open_balance_is_from_gl_and_ignores_cancelled_other_party_and_later_rows():
    assert L.open_balance(gl(), SUP, CO, AS_OF) == 220
    assert L.open_balance(gl(), SUP, CO, "2028-01-01") == 297                  # control: the later invoice counts once its day comes
    assert L.open_balance(gl(), "SUP-B", CO, AS_OF) == -70
    assert L.open_balance(gl(), SUP, "CO2", AS_OF) == -40


def test_payments_window():
    assert L.payments_window("2027-03-01", "2027-09-30") == (date(2027, 3, 1), date(2027, 9, 30))
    assert L.payments_window(None, "2027-09-30") == (date(2027, 9, 30), date(2027, 9, 30))
    assert L.payments_window("2027-03-01", "2027-09-30", "2027-04-01", "2027-05-01") == (date(2027, 4, 1), date(2027, 5, 1))
    for bad in (("2027-03-01", "2027-09-30", None, "2027-10-01"), ("2027-03-01", "2027-09-30", "2027-06-01", "2027-05-01"),
                ("2020-01-01", "2027-09-30")):
        with pytest.raises(ValueError):
            L.payments_window(*bad)


# ---------------------------------------------------------------- the proposal and the owner's settings
def test_settings_leave_terms_out():
    pk = make({"spk_add_unbilled": 0, "spk_deduct_awaiting": 0, "spk_deduct_claims": 0})
    assert pk["totals"]["proposed_settlement"] == 220
    assert pk["settlement"]["formula_used"] == "B"
    pk2 = make({"spk_deduct_claims": 0})
    assert pk2["totals"]["proposed_settlement"] == 320 and pk2["settlement"]["formula_used"] == "B + U - A"


def test_negative_proposal_means_the_supplier_owes():
    st = L.settlement(-50, 0, 30, 20, {})
    assert st["value"] == -100 and st["direction"] == "supplier_owes"
    assert L.settlement(0, 0, 0, 0, {})["direction"] == "even"


def test_norm_settings():
    assert L.norm_settings({}) == L.DEFAULTS
    assert L.norm_settings({"spk_add_unbilled": "0", "spk_deduct_claims": 1}) == {"spk_add_unbilled": 0, "spk_deduct_awaiting": 1, "spk_deduct_claims": 1}
    for bad in ("2", "yes", -1):
        with pytest.raises(ValueError):
            L.norm_settings({"spk_deduct_awaiting": bad})
    assert L.settings_changes({}, {"spk_deduct_claims": 0}) == {"spk_deduct_claims": [1, 0]}
    assert L.settings_changes({"spk_deduct_claims": "1"}, {"spk_deduct_claims": 1}) == {}


# ---------------------------------------------------------------- controls (each one can fail)
def test_control_received_qty_fails_when_the_ledger_has_less():
    led = LL.Ledger().apply([dict(type="purchase", item="M1", wh="W1", qty=10, price=100, supplier=SUP, invoice="PR-1", date="2027-03-01", season=S)])
    pk = make(led=led)
    c = {x["name"]: x["ok"] for x in pk["controls"]}
    assert c["received_qty_documents_vs_ledger"] is False and pk["check_needed"] is True


def test_control_returned_qty_fails_when_the_ledger_took_back_more():
    led = ledger()
    led.apply([dict(type="purchase_return", item="M1", wh="W1", qty=1, invoice="PR-1")])
    pk = make(led=led)
    c = {x["name"]: x["ok"] for x in pk["controls"]}
    assert c["returned_qty_documents_vs_ledger"] is False and c["received_qty_documents_vs_ledger"] is True


def test_control_ledger_problems_fail():
    led = ledger()
    led.apply([dict(type="purchase_return", item="M2", wh="W9", qty=1, invoice="PI-2")])     # no lot stock there
    pk = make(led=led)
    assert {x["name"]: x["ok"] for x in pk["controls"]}["no_ledger_problems"] is False and pk["problems"]


def test_control_a_problem_of_another_supplier_does_not_count():
    led = ledger()
    led.apply([dict(type="purchase_return", item="M9", wh="W9", qty=1, invoice="PR-B")])
    assert {x["name"]: x["ok"] for x in make(led=led)["controls"]}["no_ledger_problems"] is True


def test_control_stock_revaluation_running_fails():
    pk = make(pending=2)
    assert {x["name"]: x["ok"] for x in pk["controls"]}["no_stock_revaluation_running"] is False


# ---------------------------------------------------------------- the pack: hash, approval
def test_pack_hash_is_stable_ignores_who_made_it_and_changes_with_a_figure():
    a = make()
    b = json.loads(json.dumps(a))
    b["generated"] = {"by": "someone", "on": "2027-10-01 10:00"}
    assert L.pack_hash(a) == L.pack_hash(b) and len(L.pack_hash(a)) == 64
    c = make({"spk_deduct_claims": 0})
    assert L.pack_hash(c) != L.pack_hash(a)


def test_approval_problems():
    h = L.pack_hash(make())
    assert L.approval_problem("Draft", h, h, h) is None
    assert L.approval_problem("Approved", h, h, h) == "SPK_DONE"
    assert L.approval_problem("Draft", "x" * 64, h, h) == "SPK_STALE"
    assert L.approval_problem("Draft", None, h, h) == "SPK_STALE"
    assert L.approval_problem("Draft", h, h, "y" * 64) == "SPK_STALE"


def test_actions_are_the_owners_by_default():
    assert set(L.ACTIONS) == {"SPK-VIEW", "SPK-GENERATE", "SPK-APPROVE"} and all(v == () for v in L.ACTIONS.values())
    assert "SPK-SETTINGS" not in L.ACTIONS


def test_company_allowed():
    assert L.company_allowed("CO2", "CO1", [], True)
    assert L.company_allowed("co1", "CO1", [], False) and L.company_allowed("CO2", "CO1", ["CO2"], False)
    assert not L.company_allowed("CO2", "CO1", [], False) and not L.company_allowed("", "CO1", [], True)


# ---------------------------------------------------------------- files
def test_file_name_has_a_token_and_is_recognised_however_written():
    tok = "0123456789abcdef0123456789abcdef"
    n = L.file_name("SPK-00007", tok, "pdf")
    assert n == f"season-pack-spk-00007-{tok}.pdf"
    for v in (n, f"/private/files/{n}", f"/private/files//{n}?x=1", f"/private/files/./sub/../{n}", f"/private/files/{n}".upper(),
              f"%2Fprivate%2Ffiles%2F{n}", f"/private/files/%252e/{n}", f"\\private\\files\\{n}#a"):
        assert L.looks_like_pack_file(v), v
    for v in ("season-pack-spk-1.pdf", f"/private/files/other-{tok}.pdf", f"season-pack-spk-1-{tok}.docx", ""):
        assert not L.looks_like_pack_file(v), v
    with pytest.raises(ValueError):
        L.file_name("SPK-1", "short", "pdf")
    with pytest.raises(ValueError):
        L.file_name("SPK-1", tok, "exe")


# ---------------------------------------------------------------- rendering
def test_html_is_arabic_rtl_escaped_and_states_the_formula():
    pk = make()
    pk["header"]["supplier_name"] = "<script>alert(1)</script>"
    h = L.render_html(pk, "SPK-00001")
    assert 'dir="rtl"' in h and "<script>alert" not in h and "&lt;script&gt;" in h
    assert L.FORMULA in h and L.FORMULA_AR in h and L.LABELS_AR["proposal_only"] in h and "240.00" in h
    assert L.LABELS_AR["awaiting"] in h and "R-2" in h


def test_sheets_and_csv():
    pk = make()
    sh = L.sheets(pk)
    assert all(len(t) <= 31 for t, _r in sh) and len({t for t, _r in sh}) == len(sh)
    titles = [t for t, _r in sh]
    assert any("Awaiting" in t for t in titles) and any("Claims" in t for t in titles) and any("Payments" in t for t in titles)
    summary = dict((r[1], r[2]) for r in sh[0][1] if len(r) == 3)
    assert summary["proposed_settlement"] == "240.00" and summary["remaining_cost"] == "220.00"
    b = L.csv_bytes(pk)
    assert b.startswith("﻿".encode("utf-8"))
    rows = list(csv.reader(io.StringIO(b.decode("utf-8-sig"))))
    assert ["## " + titles[0]] == rows[0]


# ---------------------------------------------------------------- wiring
def test_doctype_is_locked_down():
    meta = json.loads((PKG / "paris_erp" / "doctype" / "paris_season_pack" / "paris_season_pack.json").read_text())
    assert meta["name"] == "PARIS Season Pack" and meta.get("track_changes", 0) == 0 and not meta.get("is_submittable")
    assert not meta.get("allow_rename") and not meta.get("allow_import")
    for p in meta["permissions"]:
        assert not any(p.get(k) for k in ("write", "create", "delete", "share", "import", "submit", "cancel", "amend")), p
    names = {f["fieldname"] for f in meta["fields"]}
    assert {"supplier", "season", "company", "status", "pack_hash", "data_json", "proposed_settlement", "open_balance", "pdf", "xlsx"} <= names


def test_permission_rule_copy_present():
    assert (PKG / "permission_rules.py").exists()
    assert (PKG / "paris_erp" / "doctype" / "paris_permission_rule" / "paris_permission_rule.json").exists()


def test_settings_fields_are_owner_level():
    meta = json.loads((PKG / "paris_erp" / "doctype" / "paris_settings" / "paris_settings.json").read_text())
    by = {f["fieldname"]: f for f in meta["fields"]}
    for f, dflt in L.DEFAULTS.items():
        assert by[f]["permlevel"] == 1 and by[f]["fieldtype"] == "Check" and str(by[f]["default"]) == str(dflt)
        assert f in meta["field_order"]


def test_install_defaults_include_the_pack_settings():
    src = (PKG / "install.py").read_text()
    assert "season_pack_logic" in src and "SPK_DEFAULTS" in src


def test_hooks_wired():
    src = (PKG / "hooks.py").read_text()
    for s in ('has_permission["PARIS Season Pack"]', 'permission_query_conditions["PARIS Season Pack"]', "paris_erp.season_pack.guard_file",
              "paris_erp.season_pack.guard_share", "paris_erp.season_pack.before_request", "paris_erp.season_pack.after_auth",
              "paris_erp.season_pack.validate_settings", "paris_erp.season_pack.q_version", "paris_erp.season_pack.version_permission",
              "paris_erp.season_pack.file_permission", "paris_erp.season_pack.q_file", "paris_erp.permission_rules.flush_asks"):
        assert s in src, s
