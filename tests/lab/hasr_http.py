"""D-036 over HTTP (the PARIS route guard runs per request): a System Manager who is not the owner, owner designated, calls hasr's review."""
import json
import subprocess
import sys

import requests

C = ["docker", "compose", "-f", "frappe_docker/pwd.yml"]
info = json.loads(subprocess.run(C + ["exec", "-T", "backend", "cat", "/tmp/hasr_http.json"], capture_output=True, text=True).stdout)
B = "http://localhost:8080"


def console(code):
    return subprocess.run(C + ["exec", "-T", "backend", "bench", "--site", "frontend", "execute", "frappe.db.set_single_value",
                               "--args", json.dumps(code)], capture_output=True, text=True)


def run(label):
    s = requests.Session()
    r = s.post(B + "/api/method/login", data={"usr": info["user"], "pwd": info["pw"]})
    r2 = s.get(B + "/api/method/hasr.api.counting.review", params={"session": info["count"]})
    body = r2.text[:300].replace("\n", " ")
    sees = '"system_qty"' in r2.text and r2.ok
    r3 = s.get(B + "/api/resource/PARIS Stocktake Line", params={"limit_page_length": 1})
    print(f"CHECK hasr_trial http_{label}_control_paris_stocktake_lines={'PASS' if r3.status_code == 403 else 'FAIL'} status={r3.status_code} {r3.text[:160]}")
    print(f"CHECK hasr_trial http_{label}_system_manager_reads_hasr_count={'PASS' if sees else 'FAIL'} login={r.status_code} review={r2.status_code} {body[:200]}")


run("no_owner")
own = sys.argv[1]
console(["PARIS Settings", "owner_account", own])
subprocess.run(C + ["exec", "-T", "backend", "bench", "--site", "frontend", "clear-cache"], capture_output=True)
try:
    run("owner_designated")
finally:
    console(["PARIS Settings", "owner_account", ""])
    subprocess.run(C + ["exec", "-T", "backend", "bench", "--site", "frontend", "clear-cache"], capture_output=True)
