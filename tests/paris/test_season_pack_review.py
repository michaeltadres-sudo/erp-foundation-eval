"""F14 (D-083) season pack: tests for the independent review of 11 Dec (blocker + should-fix + test gaps). Pure Python (no Frappe):
  python3 -m pytest -q tests/paris/test_season_pack_review.py
Written first (failing) before the fixes in season_pack_logic.py. Fake data only.

BLOCKER: a debit note made FROM THE PURCHASE INVOICE (ERPNext's usual path, make_debit_note -> make_return_doc) carries the invoice line's
pr_detail, i.e. the ORIGINAL receipt line, not the return-receipt line (erpnext/controllers/sales_and_purchase_return.py:
`target_doc.pr_detail = source_doc.pr_detail`, `target_doc.purchase_invoice_item = source_doc.name`). The return then stayed "awaiting" while
the GL balance B was already reduced by the debit note: the credit was deducted twice. Repro: receipt 100 @10, invoice 1000, return 20, debit
note 200 from the invoice -> B = 800, A = 200, P = 600; correct P = 800."""
import pathlib
import sys

APP = pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"
sys.path.insert(0, str(APP))
from paris_erp import lot_ledger as LL  # noqa: E402
from paris_erp import season_pack_logic as L  # noqa: E402

S, W, SUP, CO = "Summer 2027", "Winter 2027", "SUP-A", "CO1"


def prl(name, parent, qty, amount, item="M1", season=S, is_return=0, against=None, origin=None, day="2027-03-01", taxes=0, net=None, grand=None):
    net = amount if net is None else net
    return {"name": name, "parent": parent, "docstatus": 1, "supplier": SUP, "company": CO, "is_return": is_return, "return_against": against,
            "purchase_receipt_item": origin, "item_code": item, "stock_qty": qty, "base_net_amount": amount, "paris_season": season,
            "posting_date": day, "base_total_taxes_and_charges": taxes, "base_net_total": net, "base_grand_total": net + taxes if grand is None else grand}


def pil(name, parent, qty, amount, item="M1", season=None, is_return=0, update_stock=0, pr_detail=None, pi_item=None, against=None,
        day="2027-03-05", taxes=0):
    return {"name": name, "parent": parent, "docstatus": 1, "supplier": SUP, "company": CO, "is_return": is_return, "update_stock": update_stock,
            "pr_detail": pr_detail, "purchase_invoice_item": pi_item, "return_against": against, "item_code": item, "stock_qty": qty,
            "base_net_amount": amount, "paris_season": season, "posting_date": day, "base_total_taxes_and_charges": taxes,
            "base_net_total": amount, "base_grand_total": amount + taxes}


def gl_row(v, vt, debit=0, credit=0, day="2027-04-01"):
    return {"party_type": "Supplier", "party": SUP, "company": CO, "voucher_type": vt, "voucher_no": v, "debit": debit, "credit": credit,
            "posting_date": day, "is_cancelled": 0}


def pack(pr, pi, gl, cfg=None, led=None):
    p = L.purchases(pr, pi, SUP, CO, S)
    led = led or LL.Ledger()
    lg = L.ledger_figures(led, SUP, S, p["stock_vouchers"])
    pay = L.payments(gl, SUP, CO, "2027-03-01", "2027-09-30")
    bal = L.open_balance(gl, SUP, CO, "2027-09-30")
    header = {"supplier": SUP, "supplier_name": "Supplier A", "season": S, "company": CO, "as_of": "2027-09-30", "currency": "EGP"}
    return L.build_pack(header, p, lg, pay, bal, cfg or {}, 0)


def receipt_invoice_return():
    """Receipt PR-A 100 @10, invoice PI-A bills all 100 (from the receipt), return R-A 20 (from the receipt, its line links PRL-A)."""
    pr = [prl("PRL-A", "PR-A", 100, 1000),
          prl("PRL-RA", "R-A", -20, -200, is_return=1, against="PR-A", origin="PRL-A", day="2027-05-01")]
    pi = [pil("PIL-A", "PI-A", 100, 1000, pr_detail="PRL-A")]
    gl = [gl_row("PI-A", "Purchase Invoice", credit=1000, day="2027-03-05")]
    return pr, pi, gl


def debit_note_from_invoice(name, qty, rate=10, day="2027-05-03"):
    """What ERPNext's make_debit_note(PI-A) gives: pr_detail = the ORIGINAL receipt line, purchase_invoice_item = the invoice line."""
    return pil(f"PIL-{name}", name, -qty, -qty * rate, is_return=1, pr_detail="PRL-A", pi_item="PIL-A", against="PI-A", day=day)


# ---------------------------------------------------------------- BLOCKER: the debit note made from the invoice
def test_blocker_repro_full_debit_note_from_the_invoice_credits_the_return():
    pr, pi, gl = receipt_invoice_return()
    pi.append(debit_note_from_invoice("DN-A", 20))
    gl.append(gl_row("DN-A", "Purchase Invoice", debit=200, day="2027-05-03"))
    pk = pack(pr, pi, gl)
    assert pk["totals"]["open_balance"] == 800
    assert pk["totals"]["awaiting_value"] == 0 and pk["returns"]["awaiting"] == []
    assert pk["returns"]["unlinked_credits"] == []                     # matched to its return, not an allowance
    assert pk["totals"]["proposed_settlement"] == 800                  # was 600 (the return deducted twice)


def test_blocker_partial_debit_note_from_the_invoice_leaves_the_remainder_awaiting():
    pr, pi, gl = receipt_invoice_return()
    pi.append(debit_note_from_invoice("DN-A", 5))
    gl.append(gl_row("DN-A", "Purchase Invoice", debit=50, day="2027-05-03"))
    pk = pack(pr, pi, gl)
    assert [(a["document"], a["qty"], a["value"], a["credited_qty"]) for a in pk["returns"]["awaiting"]] == [("R-A", 15, 150, 5)]
    assert pk["totals"]["proposed_settlement"] == 800                  # B 950 - A 150: 80 pieces kept at 10


def test_blocker_no_debit_note_control_the_return_awaits():
    pr, pi, gl = receipt_invoice_return()
    pk = pack(pr, pi, gl)
    assert pk["totals"]["awaiting_value"] == 200 and pk["totals"]["proposed_settlement"] == 800      # B 1000 - A 200


def test_debit_notes_from_the_invoice_are_allocated_to_the_returns_of_that_line_oldest_first():
    pr, pi, gl = receipt_invoice_return()
    pr.append(prl("PRL-RB", "R-B", -10, -100, is_return=1, against="PR-A", origin="PRL-A", day="2027-05-02"))
    pi.append(debit_note_from_invoice("DN-A", 25))
    aw = L.purchases(pr, pi, SUP, CO, S)["awaiting"]
    assert [(a["document"], a["qty"], a["credited_qty"]) for a in aw] == [("R-B", 5, 5)]


def test_debit_note_from_the_invoice_larger_than_the_returns_leaves_the_rest_unlinked():
    pr, pi, gl = receipt_invoice_return()
    pi.append(debit_note_from_invoice("DN-A", 30))
    p = L.purchases(pr, pi, SUP, CO, S)
    assert p["awaiting"] == []
    assert [(c["document"], c["qty"], c["value"]) for c in p["unlinked_credits"]] == [("DN-A", 10, 100)]


def test_debit_note_from_the_invoice_without_any_return_is_unlinked():
    pr, pi, gl = receipt_invoice_return()
    pr = pr[:1]
    pi.append(debit_note_from_invoice("DN-A", 3))
    p = L.purchases(pr, pi, SUP, CO, S)
    assert p["awaiting"] == [] and [(c["document"], c["qty"]) for c in p["unlinked_credits"]] == [("DN-A", 3)]


def test_direct_link_to_the_return_line_still_counts_first_then_the_invoice_debit_note():
    pr, pi, gl = receipt_invoice_return()
    pr.append(prl("PRL-RB", "R-B", -10, -100, is_return=1, against="PR-A", origin="PRL-A", day="2027-05-02"))
    pi.append(pil("PIL-DR", "DN-R", -20, -200, is_return=1, pr_detail="PRL-RA", against="PI-A", day="2027-05-02"))   # from return receipt R-A
    pi.append(debit_note_from_invoice("DN-A", 6))
    aw = L.purchases(pr, pi, SUP, CO, S)["awaiting"]
    assert [(a["document"], a["qty"], a["credited_qty"]) for a in aw] == [("R-B", 4, 6)]


def test_return_without_its_line_link_is_matched_by_the_receipt_and_item():
    pr, pi, gl = receipt_invoice_return()
    pr[1]["purchase_receipt_item"] = None
    pi.append(debit_note_from_invoice("DN-A", 20))
    p = L.purchases(pr, pi, SUP, CO, S)
    assert p["awaiting"] == [] and p["unlinked_credits"] == []


def test_debit_note_without_pr_detail_follows_its_invoice_line():
    pr, pi, gl = receipt_invoice_return()
    dn = debit_note_from_invoice("DN-A", 20)
    dn["pr_detail"] = None
    pi.append(dn)
    p = L.purchases(pr, pi, SUP, CO, S)
    assert p["awaiting"] == [] and p["unlinked_credits"] == []


# ---------------------------------------------------------------- the season of a return line comes from the document line it returns
def test_return_line_takes_the_season_of_the_receipt_line_it_returns_not_its_own_or_the_items():
    pr, pi, gl = receipt_invoice_return()
    pr[1]["paris_season"] = W                      # e.g. blanked and refilled from the item's season by the validate hook
    ps = L.purchases(pr, pi, SUP, CO, S)
    assert ps["totals"]["returned_qty"] == 20 and [a["document"] for a in ps["awaiting"]] == ["R-A"]
    pw = L.purchases(pr, pi, SUP, CO, W)
    assert pw["totals"]["returned_qty"] == 0 and pw["awaiting"] == []


def test_return_with_no_receipt_line_found_keeps_its_own_season():
    pr = [prl("PRL-RZ", "R-Z", -2, -20, is_return=1, against="PR-GONE", season=W, day="2027-05-01")]
    assert L.purchases(pr, [], SUP, CO, W)["totals"]["returned_qty"] == 2


# ---------------------------------------------------------------- SHOULD-FIX 1: claims (K) possibly credited already
def _claims_ledger(qty=4):
    ev = [dict(type="purchase", item="M1", wh="W1", qty=100, price=10, supplier=SUP, invoice="PR-A", date="2027-03-01", season=S),
          dict(type="purchase_return", item="M1", wh="W1", qty=20, invoice="PR-A"),
          dict(type="sale", id="SI-1", line="SIL-1", item="M1", wh="W1", qty=qty, price=8)]
    return LL.Ledger().apply(ev)


def ctl(pk):
    return {c["name"]: c["ok"] for c in pk["controls"]}


def test_claims_with_an_unlinked_credit_in_scope_need_review():
    pr, pi, gl = receipt_invoice_return()
    pi.append(pil("PIL-AL", "DN-AL", -1, -8, is_return=1, season=S, day="2027-06-01"))       # an allowance: maybe the claim, paid already
    pk = pack(pr, pi, gl, led=_claims_ledger())
    assert pk["totals"]["claim_total"] == 8
    assert ctl(pk)["claims_not_already_credited"] is False
    assert pk["check_needed"] is True and pk["settlement"]["needs_review"] is True


def test_claims_with_a_supplier_journal_in_the_window_need_review():
    pr, pi, gl = receipt_invoice_return()
    gl.append(gl_row("JE-9", "Journal Entry", debit=8, day="2027-06-02"))
    pk = pack(pr, pi, gl, led=_claims_ledger())
    assert ctl(pk)["claims_not_already_credited"] is False and pk["settlement"]["needs_review"] is True


def test_claims_control_positive_cases():
    pr, pi, gl = receipt_invoice_return()
    pk = pack(pr, pi, gl, led=_claims_ledger())                       # claims, but nothing that could have credited them
    assert ctl(pk)["claims_not_already_credited"] is True and pk["settlement"]["needs_review"] is False
    pi.append(pil("PIL-AL", "DN-AL", -1, -8, is_return=1, season=S, day="2027-06-01"))
    pk2 = pack(pr, pi, gl, led=_claims_ledger(), cfg={"spk_deduct_claims": 0})       # K not deducted: nothing to double count
    assert ctl(pk2)["claims_not_already_credited"] is True
    pk3 = pack(pr, pi, gl)                                            # K = 0 (no sale below cost)
    assert ctl(pk3)["claims_not_already_credited"] is True


# ---------------------------------------------------------------- SHOULD-FIX 2: an invoice without its receipt link while U > 0
def test_invoice_without_receipt_link_with_unbilled_needs_review():
    pr = [prl("PRL-A", "PR-A", 100, 1000)]
    pi = [pil("PIL-N", "PI-N", 100, 1000, season=S)]                  # the same goods, billed without the receipt link
    gl = [gl_row("PI-N", "Purchase Invoice", credit=1000, day="2027-03-05")]
    pk = pack(pr, pi, gl)
    assert pk["totals"]["unbilled_value"] == 1000 and [b["document"] for b in pk["purchases"]["billed_without_receipt"]] == ["PI-N"]
    assert ctl(pk)["no_invoice_without_receipt_link"] is False and pk["settlement"]["needs_review"] is True


def test_invoice_without_receipt_link_positive_cases():
    pr = [prl("PRL-A", "PR-A", 100, 1000)]
    pi = [pil("PIL-N", "PI-N", 100, 1000, season=S)]
    gl = [gl_row("PI-N", "Purchase Invoice", credit=1000, day="2027-03-05")]
    assert ctl(pack(pr, pi, gl, cfg={"spk_add_unbilled": 0}))["no_invoice_without_receipt_link"] is True      # U not added
    pi2 = [pil("PIL-1", "PI-1", 100, 1000, pr_detail="PRL-A")]
    assert ctl(pack(pr, pi2, gl))["no_invoice_without_receipt_link"] is True                                  # linked: U = 0


# ---------------------------------------------------------------- SHOULD-FIX 5: tax
def test_taxed_document_in_scope_with_u_or_a_needs_review_and_shows_u_with_tax():
    pr = [prl("PRL-T", "PR-T", 5, 500, taxes=70)]                      # 14 % VAT on the receipt, not billed yet
    pk = pack(pr, [], [])
    assert pk["totals"]["unbilled_value"] == 500 and pk["totals"]["unbilled_value_with_tax"] == 570
    assert ctl(pk)["no_tax_mixing"] is False and pk["settlement"]["needs_review"] is True


def test_awaiting_with_tax_uses_the_return_documents_ratio():
    pr = [prl("PRL-T", "PR-T", 5, 500, taxes=70), prl("PRL-RT", "R-T", -1, -100, is_return=1, against="PR-T", origin="PRL-T", taxes=-14,
                                                       day="2027-05-01")]
    pi = [pil("PIL-T", "PI-T", 5, 500, pr_detail="PRL-T", taxes=70)]
    pk = pack(pr, pi, [gl_row("PI-T", "Purchase Invoice", credit=570, day="2027-03-05")])
    assert pk["totals"]["awaiting_value"] == 100 and pk["totals"]["awaiting_value_with_tax"] == 114
    assert ctl(pk)["no_tax_mixing"] is False


def test_tax_control_positive_cases():
    pr, pi, gl = receipt_invoice_return()
    assert ctl(pack(pr, pi, gl))["no_tax_mixing"] is True                                  # no tax anywhere
    prt = [prl("PRL-T", "PR-T", 5, 500, taxes=70)]
    pit = [pil("PIL-T", "PI-T", 5, 500, pr_detail="PRL-T", taxes=70)]
    assert ctl(pack(prt, pit, [gl_row("PI-T", "Purchase Invoice", credit=570, day="2027-03-05")]))["no_tax_mixing"] is True   # taxed, U = A = K = 0


def test_estimate_note_next_to_the_figure_in_pdf_and_excel():
    pr, pi, gl = receipt_invoice_return()
    pk = pack(pr, pi, gl)
    note = "تقدير — الرصيد شامل الضريبة وكل المواسم"
    assert L.LABELS_AR["estimate_note"] == note
    h = L.render_html(pk, "SPK-1")
    big = h.split('<div class="big">', 1)[1].split("</div>", 1)[0]
    assert note in big
    summary = L.sheets(pk)[0][1]
    i = [r[1] if len(r) > 1 else None for r in summary].index("proposed_settlement")
    assert note in [str(x) for x in summary[i + 1]]


def test_needs_review_is_shown_next_to_the_figure():
    pr = [prl("PRL-A", "PR-A", 100, 1000)]
    pi = [pil("PIL-N", "PI-N", 100, 1000, season=S)]
    pk = pack(pr, pi, [gl_row("PI-N", "Purchase Invoice", credit=1000, day="2027-03-05")])
    big = L.render_html(pk, "SPK-1").split('<div class="big">', 1)[1].split("</div>", 1)[0]
    assert L.LABELS_AR["check_needed"] in big
    sh = L.sheets(pk)[0][1]
    assert any(L.LABELS_AR["check_needed"] in str(x) for r in sh for x in r)


def test_review_controls_are_marked_apart_from_the_ledger_controls():
    pr, pi, gl = receipt_invoice_return()
    kinds = {c["name"]: c.get("kind") for c in pack(pr, pi, gl)["controls"]}
    assert kinds["received_qty_documents_vs_ledger"] == "ledger" and kinds["no_stock_revaluation_running"] == "ledger"
    assert kinds["claims_not_already_credited"] == "settlement" and kinds["no_tax_mixing"] == "settlement"


# ---------------------------------------------------------------- SHOULD-FIX 3: approval only on the day of the pack and before any new entry
def test_approval_refused_when_the_pack_is_not_of_today_or_entries_came_after():
    h = "a" * 64
    assert L.approval_problem("Draft", h, h, h, as_of="2027-09-30", today="2027-09-30", later_entries=0) is None
    assert L.approval_problem("Draft", h, h, h, as_of="2027-09-29", today="2027-09-30", later_entries=0) == "SPK_STALE"
    assert L.approval_problem("Draft", h, h, h, as_of="2027-09-30", today="2027-09-30", later_entries=1) == "SPK_STALE"
    assert L.approval_problem("Approved", h, h, h, as_of="2027-09-29", today="2027-09-30", later_entries=3) == "SPK_DONE"
    assert L.approval_why(as_of="2027-09-29", today="2027-09-30", later_entries=0)
    assert L.approval_why(as_of="2027-09-30", today="2027-09-30", later_entries=2)
