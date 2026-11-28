"""Compare a scan (tests/paris/scan_aggregates.py, run in the backend container) with the reviewed baseline
tests/paris/aggregate_scan_baseline.json and with what paris_erp guards (D-032 (1)). Prints CHECK paris_scan lines.
  python3 tests/paris/aggregate_scan_check.py scan.json            check
  python3 tests/paris/aggregate_scan_check.py scan.json --baseline write a new baseline (after reviewing every new hit)"""
import ast
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
APP = HERE.parents[1] / "apps" / "paris_erp" / "paris_erp"
BASELINE = HERE / "aggregate_scan_baseline.json"


def guarded():
    """Every dotted method path written in paris_erp's guard lists (blind.py, overrides.py, guarded_methods.py)."""
    out = set()
    for f in ("blind.py", "overrides.py", "guarded_methods.py"):
        for n in ast.walk(ast.parse((APP / f).read_text(encoding="utf-8"))):
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value.count(".") >= 2 and " " not in n.value:
                out.add(n.value)
    return out


def money_onload_keys():
    tree = ast.parse((APP / "guarded_methods.py").read_text(encoding="utf-8"))
    for n in tree.body:
        if isinstance(n, ast.Assign) and n.targets[0].id == "MONEY_ONLOAD_KEYS":
            return {e.value for e in n.value.elts}
    return set()


def check(name, ok, expected, actual):
    print(f"CHECK paris_scan {name}={'PASS' if ok else 'FAIL'} expected={expected} actual={actual}", flush=True)
    return ok


scan = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))
g, money = guarded(), money_onload_keys()
if "--baseline" in sys.argv:
    base = {"versions": scan["versions"], "whitelisted": {}, "balance": {}, "onload": {}}
    for k in ("whitelisted", "balance"):
        for m in scan[k]:
            base[k][m] = "guarded" if m in g else "reviewed: no drawer / money total reachable by a blind cashier (docs/PARIS_POS_API.md)"
    for m in scan["onload"]:
        base["onload"][m] = "money: stripped for a blind cashier" if m.split(":", 1)[1] in money else "reviewed: no money total"
    BASELINE.write_text(json.dumps(base, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"baseline written: {sum(len(base[k]) for k in ('whitelisted', 'balance', 'onload'))} hits")
    sys.exit(0)
base = json.loads(BASELINE.read_text(encoding="utf-8"))
print(f"INFO paris_scan versions scanned {scan['versions']}; baseline reviewed on {base['versions']}", flush=True)
ok = True
for k in ("whitelisted", "balance", "onload"):
    new = sorted(set(scan[k]) - set(base[k]))
    ok &= check(f"no_unreviewed_{k}_hit", not new, [], new)
stale = sorted(m for k in ("whitelisted", "balance") for m, c in base[k].items() if c == "guarded" and m not in g)
ok &= check("baseline_guarded_methods_are_guarded", not stale, [], stale)
unguarded_money = sorted(m for m, c in base["onload"].items() if c.startswith("money") and m.split(":", 1)[1] not in money)
ok &= check("money_onload_keys_are_stripped", not unguarded_money, [], unguarded_money)
gone = sorted(m for k in ("whitelisted", "balance") for m in base[k] if m not in scan[k] and base[k][m] == "guarded")
print(f"INFO paris_scan guarded methods no longer found by the scan (renamed / removed upstream?): {gone}", flush=True)
sys.exit(0 if ok else 1)
