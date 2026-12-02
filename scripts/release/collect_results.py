#!/usr/bin/env python3
"""collect_results.py <log file>... -> JSON on stdout: per log file the RESULT line(s), the FAILED list, counts of CHECK lines by status and the names of the
failing CHECKs. Works on step logs written by `tee` and on downloaded GitHub job logs (a timestamp prefix is stripped)."""
import json
import re
import sys

TS = re.compile(r"^\d{4}-\d\d-\d\dT[\d:.]+Z\s?")
CHK = re.compile(r"^CHECK (\S+) (\S+?)=(PASS|FAIL|NOT TESTED|BLOCKED)\b")
res = {}
for path in sys.argv[1:]:
    d = {"result": [], "failed": [], "checks": {"PASS": 0, "FAIL": 0, "NOT TESTED": 0, "BLOCKED": 0}, "failing_checks": []}
    try:
        lines = open(path, encoding="utf-8", errors="replace").read().splitlines()
    except OSError as e:
        res[path] = {"error": str(e)}
        continue
    for raw in lines:
        line = TS.sub("", raw.strip())
        if line.startswith("RESULT "):
            d["result"].append(line)
        elif line.startswith("FAILED: "):
            d["failed"].append(line[:400])
        else:
            m = CHK.match(line)
            if m:
                d["checks"][m.group(3)] += 1
                if m.group(3) == "FAIL":
                    d["failing_checks"].append(f"{m.group(1)} {m.group(2)}")
    d["failing_checks"] = d["failing_checks"][:60]
    res[path.rsplit("/", 1)[-1]] = d
print(json.dumps(res, indent=1))
