"""F37b: RF37 m1 (the cashier screen shows the effective discount and asks for the manager's approval BEFORE the payment, instead of showing
totals above the cap that the server then refuses). The screen's pure check `discountCheck` lives in paris_pos.js between two marker lines; this
test cuts it out and runs it in node (no browser, no site) against the server's cap rules (discount_logic.cap_errors): line % per item over all
its lines, invoice % of the total after the line discounts, the effective % of the whole sale, the amount caps per item and per invoice."""
import json
import os
import shutil
import subprocess
import tempfile

import pytest

JS = os.path.join(os.path.dirname(__file__), "..", "..", "apps", "paris_erp", "paris_erp", "paris_erp", "page", "paris_pos", "paris_pos.js")
BEGIN, END = "// F37b discountCheck begin", "// F37b discountCheck end"
NODE = shutil.which("node")


def _source():
    text = open(JS, encoding="utf-8").read()
    assert BEGIN in text and END in text, "discountCheck markers missing in paris_pos.js"
    return text.split(BEGIN, 1)[1].split(END, 1)[0]


def run(lines, inv, caps):
    if NODE is None:
        pytest.fail("node is needed to run the cashier screen's discount check")
    prog = _source() + "\nprocess.stdout.write(JSON.stringify(discountCheck(" + json.dumps(lines) + "," + json.dumps(inv) + "," + json.dumps(caps) + ")));\n"
    with tempfile.TemporaryDirectory() as d:
        f = os.path.join(d, "t.js")
        open(f, "w", encoding="utf-8").write(prog)
        out = subprocess.run([NODE, f], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def L(item, price=100, qty=1, disc=0, discAmt=0):
    return {"item_code": item, "price": price, "qty": qty, "disc": disc, "discAmt": discAmt}


CAP5 = {"line_pct": 5, "inv_pct": 5, "line_amt": None, "inv_amt": None}


def test_M01_markers_and_function_present():
    assert "function discountCheck(" in _source()


def test_M02_within_cap():
    r = run([L("A", disc=5)], {"invDisc": 0, "invAmt": 0}, CAP5)
    assert r["over"] is False and abs(r["eff"] - 5) < 1e-6


def test_M03_line_and_invoice_add_up_over_cap():
    r = run([L("A", disc=5)], {"invDisc": 5, "invAmt": 0}, CAP5)
    assert r["over"] is True and abs(r["eff"] - 9.75) < 1e-6 and r["reasons"]


def test_M04_split_lines_of_one_item_over_amount_cap():
    caps = {"line_pct": 10, "inv_pct": 10, "line_amt": 15, "inv_amt": None}
    assert run([L("A", discAmt=9), L("A", discAmt=9)], {"invDisc": 0, "invAmt": 0}, caps)["over"] is True
    assert run([L("A", discAmt=9), L("B", discAmt=9)], {"invDisc": 0, "invAmt": 0}, caps)["over"] is False


def test_M05_invoice_amount_over_cap():
    caps = {"line_pct": 10, "inv_pct": 10, "line_amt": None, "inv_amt": 40}
    assert run([L("A", qty=5)], {"invDisc": 0, "invAmt": 45}, caps)["over"] is True
    assert run([L("A", qty=5)], {"invDisc": 0, "invAmt": 40}, caps)["over"] is False


def test_M06_no_caps_any_discount_over():
    r = run([L("A", disc=1)], {"invDisc": 0, "invAmt": 0}, {"line_pct": 0, "inv_pct": 0, "line_amt": None, "inv_amt": None})
    assert r["over"] is True


def test_M07_no_discount_never_over():
    r = run([L("A", qty=3)], {"invDisc": 0, "invAmt": 0}, {"line_pct": 0, "inv_pct": 0, "line_amt": None, "inv_amt": None})
    assert r["over"] is False and r["eff"] == 0


def test_M08_screen_uses_the_check_before_payment():
    text = open(JS, encoding="utf-8").read()
    rest = text.replace(_source(), "")
    assert rest.count("discountCheck(") >= 2, "the numpad and the payment step must both call discountCheck"
    assert "الخصم الفعلي" in text, "the totals must show the effective discount"
