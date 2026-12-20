"""WhatsApp lab trial, HTTP part (after wa_trial_console.py): the Meta webhook as a stranger or as Meta would call it, and D-036 per request.
Usage (lab, from the lab folder): python3 wa_http.py   (reads /tmp/wa_http.json in the backend container; TEST values only)."""
import hashlib
import hmac
import json
import secrets
import subprocess
import time

import requests

C = ["docker", "compose", "-f", "frappe_docker/pwd.yml"]
B = "http://localhost:8080"
HOOK = B + "/api/method/whatsapp.whatsapp.webhook.handler"
info = json.loads(subprocess.run(C + ["exec", "-T", "backend", "cat", "/tmp/wa_http.json"], capture_output=True, text=True).stdout)


def out(name, ok, detail=""):
    print(f"CHECK wa_trial http_{name}={'PASS' if ok else 'FAIL'} {detail}".rstrip(), flush=True)


def execute(method, args):
    r = subprocess.run(C + ["exec", "-T", "backend", "bench", "--site", "frontend", "execute", method, "--args", json.dumps(args)],
                       capture_output=True, text=True)
    lines = [x for x in r.stdout.strip().splitlines() if x.strip()]
    return lines[-1] if lines else ("0" if r.returncode == 0 else r.stderr[-200:])


def logs():
    return int(execute("frappe.db.count", ["WA Log"]))


def event(text, wamid):
    return {"object": "whatsapp_business_account", "entry": [{"id": "TEST", "changes": [{"field": "messages", "value": {
        "messaging_product": "whatsapp", "metadata": {"display_phone_number": "201000000000", "phone_number_id": info["phone_id"]},
        "contacts": [{"profile": {"name": "TEST customer"}, "wa_id": info["customer"]}],
        "messages": [{"from": info["customer"], "id": wamid, "timestamp": str(int(time.time())), "type": "text", "text": {"body": text}}]}}]}]}


def post(body, sig=None):
    raw = json.dumps(body)
    h = {"Content-Type": "application/json"}
    if sig is not None:
        h["X-Hub-Signature-256"] = sig
    return requests.post(HOOK, data=raw.encode(), headers=h, timeout=30), raw


# verify (Meta's GET handshake)
r = requests.get(HOOK, params={"hub.mode": "subscribe", "hub.verify_token": "wrong", "hub.challenge": "123"})
out("verify_wrong_token_refused", r.status_code == 403, str(r.status_code))
r = requests.get(HOOK, params={"hub.mode": "subscribe", "hub.verify_token": info["verify"], "hub.challenge": "4711"})
out("verify_right_token_answers_the_challenge", r.status_code == 200 and r.text == "4711", f"{r.status_code} {r.text[:40]}")

# events from a stranger
n0 = logs()
inc0 = int(execute("frappe.db.count", ["WA Message", {"direction": "Incoming"}]))
r, _ = post(event("TEST hello", "wamid.IN.x1"))
out("unsigned_event_refused", r.status_code in (401, 403), str(r.status_code))
r, _ = post(event("TEST hello", "wamid.IN.x2"), sig="sha256=" + "0" * 64)
out("wrong_signature_refused", r.status_code in (401, 403), str(r.status_code))
inc1 = int(execute("frappe.db.count", ["WA Message", {"direction": "Incoming"}]))
out("refused_events_made_no_message", inc1 == inc0, f"{inc0} -> {inc1}")
n1 = logs()
for i in range(20):
    post({"junk": "TEST " + "x" * 2000, "i": i})
n2 = logs()
out("stranger_cannot_fill_the_log", n2 - n1 < 5, f"log rows {n0} -> {n1} after 2 refused events, -> {n2} after 20 junk posts (no rate limit)")

# a customer's reply as Meta sends it (signed)
r, raw = None, None
body = event("stop", "wamid.IN." + secrets.token_hex(6))
raw = json.dumps(body)
sig = "sha256=" + hmac.new(info["secret"].encode(), raw.encode(), hashlib.sha256).hexdigest()
r = requests.post(HOOK, data=raw.encode(), headers={"Content-Type": "application/json", "X-Hub-Signature-256": sig}, timeout=30)
out("signed_event_accepted", r.status_code == 200, f"{r.status_code} {r.text[:60]}")
inc2 = int(execute("frappe.db.count", ["WA Message", {"direction": "Incoming", "message": "stop"}]))
out("customer_stop_reply_lands_as_incoming_message", inc2 >= 1, f"incoming 'stop' rows={inc2}")
r2 = requests.post(HOOK, data=raw.encode(), headers={"Content-Type": "application/json", "X-Hub-Signature-256": sig}, timeout=30)
inc3 = int(execute("frappe.db.count", ["WA Message", {"direction": "Incoming", "message": "stop"}]))
out("same_event_twice_stored_once", inc3 == inc2, f"{r2.status_code} rows {inc2} -> {inc3}")


# D-036 per request, owner designated
def get_as(usr, pw, path):
    s = requests.Session()
    s.post(B + "/api/method/login", data={"usr": usr, "pwd": pw})
    return s.get(B + path, params={"limit_page_length": 1})


execute("frappe.db.set_single_value", ["PARIS Settings", "owner_account", info["owner"]])
subprocess.run(C + ["exec", "-T", "backend", "bench", "--site", "frontend", "clear-cache"], capture_output=True)
try:
    c = get_as(info["sm"], info["sm_pw"], "/api/resource/PARIS Stocktake Line")
    out("d036_control_system_manager_refused_paris_lines", c.status_code == 403, str(c.status_code))
    for dt in ("WA Message", "WA Log", "WA Profile"):
        g = get_as(info["sm"], info["sm_pw"], f"/api/resource/{dt}")
        out(f"d036_system_manager_not_owner_refused_{dt.replace(' ', '_').lower()}", g.status_code == 403, f"{g.status_code} {g.text[:120]}")
    g = get_as(info["bm"], info["bm_pw"], "/api/resource/WA Message")
    out("branch_manager_refused_messages", g.status_code == 403, str(g.status_code))
finally:
    execute("frappe.db.set_single_value", ["PARIS Settings", "owner_account", ""])
    subprocess.run(C + ["exec", "-T", "backend", "bench", "--site", "frontend", "clear-cache"], capture_output=True)
