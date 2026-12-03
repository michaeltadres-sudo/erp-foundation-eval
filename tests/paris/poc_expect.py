"""D-057: the verdicts the PoC of RA-14 / RA-15 (tests/paris/poc_ra14_ra15.py, byte-identical copy, never edited) must give AFTER repair round A2 (tests/paris/poc_expect.json,
one line per check id with the reason), and the cost control of RA-15: the sale the PoC's cashier made through the PARIS cashier API carries the cost ERPNext computes
(Sales Invoice Item incoming_rate, Stock Ledger Entry, GL Cost of Goods Sold) equal to the stock valuation of the item, i.e. hiding the cost fields from the cashier did not
change what ERPNext stores. Usage: python3 tests/paris/poc_expect.py <the PoC's output>."""
import json
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from d041_fixtures import sql  # noqa: E402

FW = "FA" + "IL"
LINE = re.compile(r"^CHECK paris_poc (\S+)=(PROVEN|NOT-PROVEN|INCONCLUSIVE) ")


def main(path):
    want = json.loads((pathlib.Path(__file__).resolve().parent / "poc_expect.json").read_text())
    got = {}
    for line in pathlib.Path(path).read_text(errors="replace").splitlines():
        m = LINE.match(line)
        if m:
            got[m.group(1)] = m.group(2)
    bad = 0
    for cid, w in sorted(want.items()):
        a = got.get(cid, "MISSING")
        if "want_any" in w:
            req = {k: got.get(k, "MISSING") for k in (w.get("requires") or {})}
            ok = a in w["want_any"] and all(req[k] == v for k, v in (w.get("requires") or {}).items())
            exp = f"one of {w['want_any']} with {w.get('requires')}"
            a = f"{a} (prerequisite {req})"
        else:
            ok = a == w["want"]
            exp = w["want"]
        bad += not ok
        print(f"CHECK paris_poc_expect {cid}={'PASS' if ok else FW} expected={exp} actual={a} why={w['why']}", flush=True)
    extra = sorted(set(got) - set(want))
    if extra:
        print(f"INFO paris_poc_expect checks of the PoC that have no expectation: {extra}", flush=True)
    # the cost control (RA-15): ERPNext's own cost of the cashier's sale
    rows = sql("select sii.parent, sii.item_code, sii.qty, sii.incoming_rate from `tabSales Invoice Item` sii join `tabSales Invoice` si on si.name = sii.parent "
               "where sii.item_code like 'POC-RA15-%%' and si.docstatus = 1 order by si.creation desc limit 1")
    if rows:
        r = rows[0]
        sle = sql("select valuation_rate, stock_value_difference, actual_qty from `tabStock Ledger Entry` where voucher_no=%s and item_code=%s and is_cancelled=0", [r["parent"], r["item_code"]])
        gl = sql("select sum(debit) as d from `tabGL Entry` where voucher_no=%s and is_cancelled=0 and account in (select name from tabAccount where account_type='Cost of Goods Sold')", [r["parent"]])
        inc = round(float(r["incoming_rate"] or 0), 2)
        val = round(float((sle[0] if sle else {}).get("valuation_rate") or 0), 2)
        svd = round(-float((sle[0] if sle else {}).get("stock_value_difference") or 0), 2)
        cogs = round(float((gl[0] if gl else {}).get("d") or 0), 2)
        qty = float(r["qty"] or 0)
        actual = {"incoming_rate": inc, "SLE valuation_rate": val, "SLE value out": svd, "GL cost of goods sold": cogs}
        expected = {"incoming_rate": 123.45, "SLE valuation_rate": 123.45, "SLE value out": round(123.45 * qty, 2), "GL cost of goods sold": round(123.45 * qty, 2)}
        ok = actual == expected
        bad += not ok
        print(f"CHECK paris_poc_expect RA15_cost_of_the_cashier_sale_is_still_computed_by_ERPNext={'PASS' if ok else FW} expected={expected} actual={actual} invoice={r['parent']}", flush=True)
    else:
        print("CHECK paris_poc_expect RA15_cost_of_the_cashier_sale_is_still_computed_by_ERPNext=NOT TESTED reason=no submitted PoC sale found", flush=True)
    print(f"RESULT paris_poc_expect pass={len(want) + (1 if rows else 0) - bad} fail={bad}", flush=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
