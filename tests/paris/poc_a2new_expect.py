"""D-062: the verdicts the PoC of NEW-A2-1 / NEW-A2-2 / NEW-A2-3 (tests/paris/poc_a2new.py, byte-identical copy of paris-poc-a2new, never edited) must give AFTER the fix
(tests/paris/poc_a2new_expect.json: one entry per check id, with the reason; POC_LABEL=a2). "MISSING" = the PoC did not print that check (a step before it was refused).
Usage: python3 tests/paris/poc_a2new_expect.py <the PoC's output>."""
import json
import pathlib
import re
import sys

FW = "FA" + "IL"
LINE = re.compile(r"^CHECK paris_poc_a2new (\S+)=(PROVEN|NOT-PROVEN|INCONCLUSIVE) ")


def main(path):
    want = json.loads((pathlib.Path(__file__).resolve().parent / "poc_a2new_expect.json").read_text())
    got = {}
    for line in pathlib.Path(path).read_text(errors="replace").splitlines():
        m = LINE.match(line)
        if m:
            got[m.group(1)] = m.group(2)
    bad = 0
    for cid, w in sorted(want.items()):
        a = got.get(cid, "MISSING")
        ok = a in w["want_any"] if "want_any" in w else a == w["want"]
        bad += not ok
        print(f"CHECK paris_poc_a2new_expect {cid}={'PASS' if ok else FW} expected={w.get('want') or 'one of ' + str(w.get('want_any'))} actual={a} why={w['why']}", flush=True)
    extra = sorted(set(got) - set(want))
    if extra:
        print(f"INFO paris_poc_a2new_expect checks of the PoC that have no expectation: {extra}", flush=True)
    print(f"RESULT paris_poc_a2new_expect pass={len(want) - bad} fail={bad}", flush=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
