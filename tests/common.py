"""Shared helpers: read the synthetic dataset and record checks as evidence."""
import csv
import json
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "out"
EVID = ROOT / "evidence"
EVID.mkdir(exist_ok=True)


def rows(name):
    with open(DATA / name, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def expected():
    return json.loads((DATA / "expected.json").read_text(encoding="utf-8"))


class Report:
    """Collects checks. A check passes only when actual == expected, measured from the running system."""

    def __init__(self, system):
        self.system = system
        self.checks = []
        self.timings = {}
        self.summary = {}
        self._t = time.time()

    def lap(self, label):
        now = time.time()
        self.timings[label] = round(now - self._t, 1)
        print(f"TIMING {self.system} {label}={self.timings[label]}s", flush=True)
        self._t = now

    def check(self, name, actual, want):
        ok = actual == want
        self.checks.append({"name": name, "status": "PASS" if ok else "FAIL", "expected": want, "actual": actual})
        print(f"CHECK {self.system} {name}={'PASS' if ok else 'FAIL'} expected={want} actual={actual}", flush=True)
        return ok

    def not_tested(self, name, reason):
        self.checks.append({"name": name, "status": "NOT TESTED", "reason": reason})
        print(f"CHECK {self.system} {name}=NOT TESTED reason={reason}", flush=True)

    def blocked(self, name, reason):
        self.checks.append({"name": name, "status": "BLOCKED", "reason": reason})
        print(f"CHECK {self.system} {name}=BLOCKED reason={reason}", flush=True)

    def finish(self, filename):
        out = {"system": self.system, "summary": self.summary, "timings": self.timings, "checks": self.checks}
        (EVID / filename).write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
        print("SUMMARY " + json.dumps({"system": self.system, **self.summary}, ensure_ascii=False), flush=True)
        failed = [c["name"] for c in self.checks if c["status"] == "FAIL"]
        print(f"RESULT {self.system} pass={sum(c['status']=='PASS' for c in self.checks)} "
              f"fail={len(failed)} not_tested={sum(c['status']=='NOT TESTED' for c in self.checks)} "
              f"blocked={sum(c['status']=='BLOCKED' for c in self.checks)}", flush=True)
        if failed:
            print("FAILED: " + ", ".join(failed), flush=True)
            sys.exit(1)


# D-047 WP3b: the TEST owner's second factor for the fixtures of the older paris suites (tests/paris/stepup_auto.py). Passive: it acts only on a 403 that carries [STEP_UP_REQUIRED].
try:
    sys.path.append(str(pathlib.Path(__file__).resolve().parent / "paris"))
    import stepup_auto
    stepup_auto.install()
except Exception:  # noqa: BLE001
    pass
