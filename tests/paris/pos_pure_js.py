"""Runs the cashier screen's pure invoice parts (paris_pos.js, the block between "// INV pure begin" and "// INV pure end") in node,
for the tests/paris/test_pos_invoice_*.py unit tests. No browser, no site: the block has no screen state and makes no server call."""
import json
import os
import shutil
import subprocess
import tempfile

import pytest

ROOT = os.path.join(os.path.dirname(__file__), "..", "..")
JS = os.path.join(ROOT, "apps", "paris_erp", "paris_erp", "paris_erp", "page", "paris_pos", "paris_pos.js")
CSS = os.path.join(ROOT, "apps", "paris_erp", "paris_erp", "paris_erp", "page", "paris_pos", "paris_pos.css")
BEGIN, END = "// INV pure begin", "// INV pure end"
NODE = shutil.which("node")


def page():
    return open(JS, encoding="utf-8").read()


def css():
    return open(CSS, encoding="utf-8").read()


def block():
    """The invoice's pure block, plus the F37b discountCheck block (the program's own caps, tests/paris/test_pos_discount_ui.py)."""
    text = page()
    assert BEGIN in text and END in text, "the invoice's pure block markers are missing in paris_pos.js"
    b, e = "// F37b discountCheck begin", "// F37b discountCheck end"
    assert b in text and e in text, "the discountCheck markers are missing in paris_pos.js"
    return text.split(BEGIN, 1)[1].split(END, 1)[0] + "\n" + text.split(b, 1)[1].split(e, 1)[0]


def run(expr):
    """The JSON value of a JavaScript expression evaluated after the pure block."""
    if NODE is None:
        pytest.fail("node is needed to run the cashier screen's invoice checks")
    prog = block() + "\nprocess.stdout.write(JSON.stringify((() => { return " + expr + "; })()));\n"
    with tempfile.TemporaryDirectory() as d:
        f = os.path.join(d, "t.js")
        with open(f, "w", encoding="utf-8") as fh:
            fh.write(prog)
        out = subprocess.run([NODE, f], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def js(value):
    return json.dumps(value, ensure_ascii=False)
