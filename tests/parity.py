"""Compare what the two systems hold after loading the same dataset."""
import json
import pathlib
import sys

a = json.loads(pathlib.Path("evidence-odoo/odoo_load.json").read_text())["summary"]
b = json.loads(pathlib.Path("evidence-erpnext/erpnext_load.json").read_text())["summary"]
bad = 0
for k in sorted(set(a) | set(b)):
    ok = a.get(k) == b.get(k)
    bad += not ok
    print(f"CHECK parity {k}={'PASS' if ok else 'FAIL'} odoo={a.get(k)} erpnext={b.get(k)}")
print(f"RESULT parity fail={bad}")
sys.exit(1 if bad else 0)
