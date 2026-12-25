"""The «fast» sales invoice, part 2: discounts (design paris-erp/invoice-design.md, «Checks to run when it is built»). The screen's pure
totals and switches run in node; the caps are the program's own (discountCheck = discount_logic.cap_errors, tests/paris/test_pos_discount_ui.py),
the server stays the judge (tests/paris/pos_api_test.py P51-P53)."""
from pos_pure_js import js, page, run

CAP5 = {"line_pct": 5, "inv_pct": 5, "line_amt": None, "inv_amt": None}


def L(item, price, qty=1, disc=0, discAmt=0, sp=None):
    return {"item_code": item, "price": price, "qty": qty, "disc": disc, "discAmt": discAmt, "sp": sp}


EXAMPLE = {"lines": [L("BLOUSE", 450, disc=4), L("JEANS", 620, discAmt=20), L("SCARF", 120, qty=2)], "invDisc": 0, "invAmt": 22}


def _fn(name):
    s = page()
    i = s.index(f"function {name}(")
    return s[i:s.find("\n\t}\n", i)]


def test_1310_with_4pct_20_off_a_piece_and_22_off_the_invoice_is_1250():
    t = run(f"cartTotals({js(EXAMPLE)})")
    assert (t["list"], t["net"], t["lineDisc"], t["discAmt"], t["grand"], t["payable"], t["rounding"], t["qty"]) == (1310, 1272, 38, 22, 1250, 1250, 0, 4)
    lines = run(f"(() => {{ const c = {js(EXAMPLE)}; cartTotals(c); return c.lines.map((l) => [lineUnit(l), l.amount]); }})()")
    assert lines == [[432, 432], [600, 600], [120, 240]]


def test_fixed_amount_with_quantity_2_comes_off_each_piece():
    c = {"lines": [L("A", 300, qty=2, discAmt=25)], "invDisc": 0, "invAmt": 0}
    t = run(f"cartTotals({js(c)})")
    assert (t["list"], t["net"], t["lineDisc"], t["payable"]) == (600, 550, 50, 550)


def test_both_kinds_never_on_one_line_switching_replaces():
    got = run("""(() => { const l = {price: 450, qty: 1, disc: 4, discAmt: 0};
        const a = Object.assign({}, setLineDisc(l, "amt", 20)); const b = Object.assign({}, setLineDisc(l, "pct", 5));
        return [a.disc, a.discAmt, b.disc, b.discAmt, discKind(a, "disc", "discAmt"), discKind(b, "disc", "discAmt")]; })()""")
    assert got == [0, 20, 5, 0, "amt", "pct"]


def test_both_kinds_never_on_one_invoice_switching_replaces():
    got = run("""(() => { const c = {lines: [], invDisc: 3, invAmt: 0};
        setInvDisc(c, "amt", 22); const a = [c.invDisc, c.invAmt]; setInvDisc(c, "pct", 2); return a.concat([c.invDisc, c.invAmt]); })()""")
    assert got == [0, 22, 2, 0]


def test_the_numpad_and_the_panels_use_the_switches():
    nk = _fn("npKey")
    assert 'setLineDisc(l, "pct"' in nk and 'setLineDisc(l, "amt"' in nk and 'setInvDisc(c, "pct"' in nk and 'setInvDisc(c, "amt"' in nk
    assert nk.count("discountChanged(c)") >= 1


def test_at_the_cap_passes_above_stops():
    at = run(f"discountCheck({js([L('A', 100, disc=5)])}, {{invDisc: 0, invAmt: 0}}, {js(CAP5)})")
    above = run(f"discountCheck({js([L('A', 100, disc=6)])}, {{invDisc: 0, invAmt: 0}}, {js(CAP5)})")
    assert at["over"] is False and above["over"] is True
    # the example: 4.58 % in all, under a 5 % cap; the same with 5 % on the blouse goes above (line and invoice add up)
    ex = run(f"discountCheck({js(EXAMPLE['lines'])}, {{invDisc: 0, invAmt: 22}}, {js(CAP5)})")
    assert ex["over"] is False and abs(ex["eff"] - 60 * 100 / 1310) < 1e-4
    more = [L("BLOUSE", 450, disc=5), L("JEANS", 620, discAmt=40), L("SCARF", 120, qty=2)]
    assert run(f"discountCheck({js(more)}, {{invDisc: 0, invAmt: 22}}, {js(CAP5)})")["over"] is True


def test_amount_caps():
    caps = {"line_pct": 50, "inv_pct": 50, "line_amt": 20, "inv_amt": 30}
    assert run(f"discountCheck({js([L('A', 620, discAmt=20)])}, {{invDisc: 0, invAmt: 0}}, {js(caps)})")["over"] is False
    assert run(f"discountCheck({js([L('A', 620, discAmt=21)])}, {{invDisc: 0, invAmt: 0}}, {js(caps)})")["over"] is True
    assert run(f"discountCheck({js([L('A', 620)])}, {{invDisc: 0, invAmt: 31}}, {js(caps)})")["over"] is True


def test_whole_pound_total_with_a_rounding_line():
    t = run(f"cartTotals({js({'lines': [L('A', 333, disc=4)], 'invDisc': 0, 'invAmt': 0})})")
    assert (t["grand"], t["payable"], t["rounding"]) == (319.68, 320, 0.32)
    t = run(f"cartTotals({js({'lines': [L('A', 201, discAmt=100.5)], 'invDisc': 0, 'invAmt': 0})})")
    assert (t["grand"], t["payable"], t["rounding"]) == (100.5, 100, -0.5)          # .5 goes to the even pound (ERPNext)
    html = run("receiptHtml({lines: [{title: 'A', qty: 1, price: 333, unit: 319.68}], sums: rcTotals([{price: 333, unit: 319.68, qty: 1}], 319.68, 320), total: 320})")
    assert "تقريب" in html and "+0.32" in html


def test_the_managers_approval_form_is_kept_and_a_changed_discount_asks_again():
    bp = _fn("buildPayload")
    assert "approval_pin" in bp and "discount_reason_code" in bp
    lc = _fn("localChecks")
    assert "APPROVAL_NEEDED" in lc and "DISCOUNT_REASON_REQUIRED" in lc
    dc = _fn("discountChanged")
    assert "pinTyped = false" in dc and 'pin.value = ""' in dc and "apprAgain" in dc   # review item 2: no PIN kept in S.pay (D-072)
    rp = _fn("renderPay")
    assert "pp-appr-user" in rp and "pp-appr-pin" in rp and "pp-appr-reason" in rp and "apprAgain" in rp
