"""D-057 repair round A2: the repairs' own tests (failing first on d4189bf, then green). Run with the mode `enforce` on a site where no owner is designated.

Sections (env A2_SECTIONS, comma list; empty = all): smoke, d065, d066, re, nf1, scan, proof, nf4, ra14, ra15, nf3, low, ra5, screen, recovery, passkey, binding, inert, cost2, enrol, rc3, rc3b, routes, figures, automation, redis, jobs.
Actors: the TEST owner (code driven by hand, stepup_auto off), a copy of his cookie, a non-owner System Manager (sm2), Administrator (NOT the owner), an accountant, a cashier.
Every refusal also checks that nothing changed. Secrets are never printed (only whether they were seen). Device proofs are made by a Python key in the v2 format
(server nonce from paris_erp.stepup.nonce, signature over method, path with query, body hash and time)."""
import base64
import hashlib
import json
import os
import pathlib
import secrets
import sys
import threading
import time
from datetime import date, timedelta
from urllib.parse import unquote, urlsplit

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import requests  # noqa: E402
import emergency_harness as EH  # noqa: E402
import stepup_auto  # noqa: E402
from common import Report  # noqa: E402
from d041_fixtures import SITE, audit_rows, bench, bench_json, compose, designated_owner, sql, totp  # noqa: E402
from erp_api import S, URL  # noqa: E402

stepup_auto.OFF = True
R = Report("paris_d041_repairA2")
TAG = time.strftime("%H%M%S")
PW = "A2-" + secrets.token_hex(8) + "-Qq9!"
M = "/api/method/"
SETTINGS = f"{URL}/api/resource/PARIS Settings/PARIS Settings"
VERIFY = f"{URL}{M}paris_erp.stepup.verify"
OWNER, SM2, ACC, VICTIM, CASH, MGR, BM = (f"rpb{x}{TAG}@test.paris" for x in ("own", "sm", "acc", "v1", "cash", "mgr", "bm"))
ORDINARY = ["Accounts Manager", "Stock Manager", "Purchase Manager", "Sales Manager", "Item Manager", "Script Manager", "Website Manager", "Report Manager", "Workspace Manager"]
USERS = {OWNER: ["System Manager"] + ORDINARY, SM2: ["System Manager"] + ORDINARY, CASH: ["PARIS Cashier"], ACC: ["Accounts Manager", "Accounts User"], VICTIM: ["Sales User"],
         MGR: ["PARIS Cashier", "PARIS Branch Manager"], BM: ["PARIS Branch Manager"]}
UPG_USERS = [f"rpbup{i:02d}{TAG}@test.paris" for i in range(21)]       # UPG-1664 sec_upg: made with the others before the owner is designated (then only he makes users)
USERS.update({u: ["Sales User"] for u in UPG_USERS})
USED = set()
CTX = {}
GRANTED = []
COUNT = {"n": 0}


def info(msg):
    print(f"INFO paris_d041_repairA2 {msg}", flush=True)


def login(user, pwd=PW, ua=None):
    s = requests.Session()
    if ua:
        s.headers["User-Agent"] = ua
    r = s.post(f"{URL}/api/method/login", data={"usr": user, "pwd": pwd}, timeout=60)
    return s if r.status_code == 200 else None


def copy_of(sess, ua=None):
    t = requests.Session()
    t.cookies.set("sid", sess.cookies.get("sid"))
    t.headers["User-Agent"] = ua or sess.headers.get("User-Agent")
    return t


def code(secret):
    """D-066 harness: the 30-second steps are registered with the ones the emergency harness uses in this process (stepup_auto._used): the server refuses a replayed step,
    and the harness signs the owner in with the same secret (A2_D065_02 in run 48094366202 got the harness's step as its c-1)."""
    while True:
        now = time.time()
        c = int(now // 30)
        for off in (0, 1, -1):
            if c + off not in USED and (secret, c + off) not in stepup_auto._used:
                USED.add(c + off)
                stepup_auto._used.add((secret, c + off))
                return totp(secret, at=(c + off) * 30)
        time.sleep(31 - now % 30)


def tagof(r):
    t = (r.text or "") if r is not None else ""
    for tag in ("SCHEDULER_METHOD", "CAPTURE_TOOL_CLOSED", "DEVICE_PROOF_INVALID", "DEVICE_PROOF_REQUIRED", "ACCESS_OWNER_ONLY", "STEP_UP_REQUIRED", "STEP_UP_LOCKED", "PURCHASE_COST", "BLIND_COUNT",
                "ROLE_COMBINATION", "CASHIER_ROLES", "BAD_PAYLOAD", "ADMIN_IP"):
        if tag in t:
            return tag
    return "ok" if r is not None and r.status_code < 400 else f"HTTP {getattr(r, 'status_code', '?')}"


def refused(r):
    return r is not None and r.status_code >= 400


def why(label, r):
    if r is not None and r.status_code >= 400 and tagof(r).startswith("HTTP"):
        info(f"{label}: HTTP {r.status_code} {(r.text or '')[:300]!r}")


def empty_as(value, default):
    """bench execute prints nothing for an empty list / dict / None (d041_fixtures.bench then answers rc=0): read it as the empty value."""
    if isinstance(value, dict) and str(value.get("unparsed", "")).startswith("rc="):
        return default
    if isinstance(value, str) and value.startswith("rc="):
        return default
    return value


def truth(out):
    return "true" if str(out).strip().strip('"').lower() == "true" else "false"


def mode_now():
    return bench("paris_erp.settings_read.mode").strip('"')


def set_mode(mode, why_):
    """D-066 (policy edit of the harness): raising acts at once; lowering is a request the TEST emergency approver approves with his passkey (the real path)."""
    if mode == "audit":
        out = EH.lower("mode_audit", f"RepairA2 suite {why_} {TAG}")
        return dict(out or {}, mode=bench("paris_erp.settings_read.mode").strip('"'))
    return bench_json("paris_erp.access_control.set_mode", kwargs={"mode": mode, "reason": f"TEST RepairA2 suite {why_} {TAG}"})


def now_stamp():
    return bench("frappe.utils.now")


def rows_since(since, **f):
    return [x for x in audit_rows(**f) if (x.get("creation") or "") >= since]


def roles_of(user):
    return sorted(x["role"] for x in sql("select role from `tabHas Role` where parent=%s and parenttype='User'", [user]))


def enabled_of(user):
    return str((sql("select enabled from tabUser where name=%s", [user]) or [{}])[0].get("enabled"))


def restore_victim():
    sql("delete from `tabHas Role` where parent=%s and parenttype='User' and role='Accounts Manager'", [VICTIM])
    bench("frappe.db.set_value", args=["User", VICTIM, "enabled", 1])
    bench("frappe.clear_cache", kwargs={"user": VICTIM})


def first(table, where=""):
    rows = sql(f"select name from `tab{table}` {where} order by creation limit 1")
    return rows[0]["name"] if rows else None


def grant(doctype, roles=("System Manager",)):
    """Frappe's own role permissions refuse some doctypes first; to prove the PARIS rule the actors get full rights on the doctype (Custom DocPerm by SQL, removed after)."""
    for role in roles:
        name = f"a2-{TAG}-{doctype}-{role}".replace(" ", "-")
        bench("frappe.db.sql", args=["insert into `tabCustom DocPerm` (name, creation, modified, modified_by, owner, docstatus, idx, parent, role, permlevel, `read`, `write`, `create`, `delete`, `share`, `export`, `report`) "
                                     "values (%s, now(), now(), 'Administrator', 'Administrator', 0, 0, %s, %s, 0, 1, 1, 1, 1, 1, 1, 1)", [name, doctype, role]])
        GRANTED.append((name, doctype))
    bench("frappe.clear_cache", kwargs={"doctype": doctype})


def ungrant_all():
    for name, doctype in GRANTED:
        sql("delete from `tabCustom DocPerm` where name=%s", [name])
        bench("frappe.clear_cache", kwargs={"doctype": doctype})
    GRANTED.clear()


def raw_nonce(sess, op=None):
    """A server nonce for this session; with `op` it is bound to that one operation (what a passkey proof needs)."""
    data = {"count": 1}
    if op:
        data["op"] = op
    r = sess.post(f"{URL}{M}paris_erp.stepup.nonce", data=data, timeout=60)
    try:
        return (r.json().get("message") or {}).get("nonces", [None])[0]
    except ValueError:
        return None


class NonceFrom:
    """D-062 harness: "a nonce of this session", fetched when the proof is made, bound to the operation being signed (a passkey proof needs an op-bound nonce)."""

    def __init__(self, sess):
        self.sess = sess


def op_of(method, url, body):
    sp = urlsplit(url)
    target = unquote(sp.path) + ("?" + sp.query if sp.query else "")
    return hashlib.sha256(f"{method.upper()}|{target}|{hashlib.sha256(body or b'').hexdigest()}".encode()).hexdigest()[:32]


class WebCryptoKey:
    """D-062: the RETIRED device type, a P-256 key pair as WebCrypto made it, signing proof v2 (method, path with query, body hash, server nonce). Kept only to prove that
    the server refuses it everywhere (A2_K*)."""

    def __init__(self):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        self.priv = ec.generate_private_key(ec.SECP256R1())
        der = self.priv.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        self.pub = base64.b64encode(der).decode()
        self.kid = hashlib.sha256(der).hexdigest()[:32]

    def sign(self, method, url, body=b"", nonce=None, ts=None, kid=None):
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
        if isinstance(nonce, NonceFrom):
            nonce = raw_nonce(nonce.sess)
        sp = urlsplit(url)
        target = unquote(sp.path) + ("?" + sp.query if sp.query else "")
        ts = str(int(time.time()) if ts is None else ts)
        kid = kid or self.kid
        msg = f"paris-proof-v2|{kid}|{ts}|{nonce}|{method.upper()}|{target}|{hashlib.sha256(body or b'').hexdigest()}".encode()
        r, s_ = decode_dss_signature(self.priv.sign(msg, ec.ECDSA(hashes.SHA256())))
        sig = base64.urlsafe_b64encode(r.to_bytes(32, "big") + s_.to_bytes(32, "big")).rstrip(b"=").decode()
        return f"v2.{kid}.{ts}.{nonce}.{sig}"


def body_of(json_=None, data=None):
    if json_ is not None:
        return json.dumps(json_).encode(), {"Content-Type": "application/json"}
    if data is not None:
        from urllib.parse import urlencode
        return urlencode(data).encode(), {"Content-Type": "application/x-www-form-urlencoded"}
    return b"", {}


def send(sess, method, url, json_=None, data=None, header=None):
    body, h = body_of(json_, data)
    if header:
        h["X-Paris-Proof"] = header
    return sess.request(method, url, data=body if body else None, headers=h, timeout=120)


def signed(sess, dev, method, url, json_=None, data=None, nonce_from=None):
    body, _h = body_of(json_, data)
    n = NonceFrom(nonce_from or sess)
    return send(sess, method, url, json_=json_, data=data, header=dev.sign(method, url, body, nonce=n)), n


def verify(sess, otp, dev=None, **extra):
    data = dict({"otp": otp}, **extra)
    if dev:
        return signed(sess, dev, "POST", VERIFY, data=data)[0]
    return sess.post(VERIFY, data=data, timeout=60)


def stepped(secret, dev=None):
    s = login(OWNER)
    v = verify(s, code(secret), dev)
    if v.status_code != 200:
        info(f"stepped: verify {v.status_code} {(v.text or '')[:200]!r}")
    return s if v.status_code == 200 else None


def bind(secret):
    """The TEST owner registers one device (today's opt-in binding: the first device with a code). Returns the device."""
    bench("paris_erp.stepup.revoke_all_devices", kwargs={"reason": f"TEST RepairA2 clean start {TAG}"})
    own = login(OWNER)
    d = Device()
    r = d.register(own, code(secret), extra={"label": "A2 device"})        # D-062: the owner's device is a passkey (policy edit of the harness)
    info(f"bind: register {r.status_code} {(r.text or '')[:160]!r}")
    return d if r.status_code == 200 else None


def unbind():
    bench("paris_erp.stepup.revoke_all_devices", kwargs={"reason": f"TEST RepairA2 unbind {TAG}"})


def setup():
    have = {x["name"] for x in sql("select name from tabRole")}
    info("roles missing on this site: " + ", ".join(sorted({r for rs in USERS.values() for r in rs} - have)))
    for u, roles in USERS.items():
        roles = [r for r in roles if r in have]
        r = S.post(f"{URL}/api/resource/User", json={"email": u, "first_name": "RepairA2", "send_welcome_email": 0, "new_password": PW, "roles": [{"role": x} for x in roles]}, timeout=120)
        info(f"fixture user {u}: HTTP {r.status_code}")
    return designated_owner() is None


# ---------------------------------------------------------------------------------------------------------------- smoke (also run by the drill after the restore)
def sec_smoke():
    r = S.get(f"{URL}{M}frappe.recorder.get", timeout=60)
    cen = empty_as(bench_json("paris_erp.access_control.code_census"), {})
    ps = bench("frappe.db.get_value", args=["Property Setter", {"doc_type": "Item", "field_name": "last_purchase_rate", "property": "permlevel"}, "value"]).strip('"')
    R.check("A2_S01_smoke_recorder_closed_census_classified_cost_field_hidden",
            {"Administrator recorder.get": tagof(r), "unclassified": (cen or {}).get("unclassified") if isinstance(cen, dict) else cen, "Item.last_purchase_rate permlevel": ps},
            {"Administrator recorder.get": "CAPTURE_TOOL_CLOSED", "unclassified": [], "Item.last_purchase_rate permlevel": "2"})


# ---------------------------------------------------------------------------------------------------------------- NF-1
def sec_nf1(secret):
    sm2, cash = CTX["sm2"], login(CASH)
    own = stepped(secret)
    copy = copy_of(own) if own else None
    tok = None
    forms = {"/api/method": lambda s_, m: s_.get(f"{URL}{M}{m}", timeout=60), "/api/v2/method": lambda s_, m: s_.get(f"{URL}/api/v2/method/{m}", timeout=60),
             "cmd": lambda s_, m: s_.post(f"{URL}/", data={"cmd": m}, timeout=60)}
    res = {}
    for who, s_ in (("Administrator", S), ("owner with a code", own), ("sm2", sm2), ("cashier", cash), ("copy of the owner cookie", copy)):
        if s_ is None:
            res[who] = "no session"
            continue
        for m in ("frappe.recorder.start", "frappe.recorder.get", "frappe.recorder.export_data", "frappe.recorder.status"):
            for fname, f in forms.items():
                rr = f(s_, m)
                res[f"{who} {m} {fname}"] = refused(rr)
    R.check("A2_C02_every_recorder_method_on_every_route_form_is_refused_for_every_user", res, {k: True for k in res})
    docs = {}
    for who, s_ in (("Administrator", S), ("owner with a code", own)):
        docs[f"{who} REST Recorder"] = refused(s_.get(f"{URL}/api/resource/Recorder", timeout=60))
        docs[f"{who} v2 Recorder"] = refused(s_.get(f"{URL}/api/v2/document/Recorder", timeout=60))
        docs[f"{who} client.get_list Recorder"] = refused(s_.post(f"{URL}{M}frappe.client.get_list", data={"doctype": "Recorder"}, timeout=60))
        docs[f"{who} reportview Recorder"] = refused(s_.post(f"{URL}{M}frappe.desk.reportview.get", data={"doctype": "Recorder", "fields": '["*"]'}, timeout=60))
        docs[f"{who} import_data"] = refused(s_.post(f"{URL}{M}frappe.recorder.import_data", data={"file": "/private/files/x.json"}, timeout=60))
        docs[f"{who} optimize"] = refused(s_.post(f"{URL}{M}frappe.core.doctype.recorder.recorder.optimize", data={"recorder_id": "x"}, timeout=60))
    R.check("A2_C02b_the_recorder_doctype_and_its_import_and_optimize_routes_are_refused", docs, {k: True for k in docs})
    # the flag set behind the application's back (bench = a person with the server; Redis directly): nothing is recorded all the same
    bench("frappe.recorder.start")
    a = login(OWNER, ua="A2-Owner-Browser/1.0")
    c = code(secret)
    v = verify(a, c)
    a.post(f"{URL}/api/resource/ToDo", json={"description": f"A2 rec {TAG}"}, timeout=60)
    time.sleep(2)
    stored = empty_as(bench_json("frappe.recorder.export_data"), [])
    flag = bench("frappe.cache.get_value", args=["recorder-intercept"])
    sid = a.cookies.get("sid")
    text = json.dumps(stored, default=str) if isinstance(stored, (list, dict)) else str(stored)
    bench("frappe.recorder.stop")
    bench("frappe.recorder.delete")
    R.check("A2_C01_with_the_recorder_flag_set_from_the_server_the_owner_s_requests_are_not_recorded",
            {"verify": v.status_code, "recordings": len(stored) if isinstance(stored, list) else stored, "session id seen": bool(sid) and sid in text, "code seen": c in text},
            {"verify": 200, "recordings": 0, "session id seen": False, "code seen": False})
    info(f"recorder flag after the run: {flag!r}")
    tools = {}
    for who, s_ in (("Administrator", S), ("sm2", sm2)):
        tools[f"{who} System Console execute_code"] = refused(s_.post(f"{URL}{M}frappe.desk.doctype.system_console.system_console.execute_code",
                                                                       data={"doc": json.dumps({"doctype": "System Console", "console": "frappe.response['message']=1", "type": "Python"})}, timeout=60))
        tools[f"{who} RQ Job list"] = refused(s_.get(f"{URL}/api/resource/RQ Job", timeout=60))
        tools[f"{who} scheduled job execute_event"] = refused(s_.post(f"{URL}{M}frappe.core.doctype.scheduled_job_type.scheduled_job_type.execute_event",
                                                                       data={"doc": json.dumps({"name": "x"})}, timeout=60))
    R.check("A2_C04_system_console_rq_job_and_run_now_are_not_for_a_non_owner", tools, {k: True for k in tools})
    del tok


def sec_scan(secret):
    """NF-1: the codes, the session id and the proof headers the owner used are found nowhere a non-owner can read (every text column of the database, the recordings)."""
    dev = bind(secret)
    bench("frappe.installer.update_site_config", args=["paris_ci_mode", 1])
    a = login(OWNER, ua="A2-Scan/1.0")
    codes, headers = [], []
    try:
        # (1) an unhandled error inside the code check (CI fault): Frappe writes an Error Log with the form of the request
        bench("paris_erp.access_control.set_test_fault", args=["verify"])
        c1 = code(secret)
        codes.append(c1)
        body, _h = body_of(data={"otp": c1})
        n = Device.nonce(a)
        h1 = dev.sign("POST", VERIFY, body, nonce=n) if dev else None
        headers.append(h1)
        r1 = send(a, "POST", VERIFY, data={"otp": c1}, header=h1)
        bench("paris_erp.access_control.set_test_fault")
        # (2) the real flow: a code and two signed requests
        c2 = code(secret)
        codes.append(c2)
        n2 = Device.nonce(a)
        body2, _h = body_of(data={"otp": c2})
        h2 = dev.sign("POST", VERIFY, body2, nonce=n2) if dev else None
        headers.append(h2)
        r2 = send(a, "POST", VERIFY, data={"otp": c2}, header=h2)
        tdurl = f"{URL}/api/resource/ToDo"
        r3, _n = signed(a, dev, "POST", tdurl, json_={"description": f"A2 scan {TAG}"}) if dev else (None, None)
        bench("frappe.deferred_insert.save_to_db")
        time.sleep(2)
        err = sql("select name, metadata from `tabError Log` where error like %s order by creation desc limit 3", ["%injected test fault at verify%"])
        masked = bool(err) and all(c1 not in (x.get("metadata") or "") for x in err)
        sid = a.cookies.get("sid")
        needles = {"session id": sid}
        for i, c in enumerate(codes):
            needles[f"code {i + 1} with its field name"] = c
        for i, h in enumerate(headers):
            if h:
                needles[f"proof header {i + 1}"] = h
        hits = empty_as(bench_json("paris_erp.capture_tools.secret_scan", args=[needles]), {})
        R.check("A2_C05_an_error_log_of_the_code_check_holds_no_code",
                {"fault answered": r1.status_code >= 500, "error log written": bool(err), "code masked": masked}, {"fault answered": True, "error log written": True, "code masked": True})
        R.check("A2_C06_the_owner_s_codes_session_id_and_proof_headers_are_stored_nowhere_but_the_session_table",
                {"verify": r2.status_code, "signed todo": getattr(r3, "status_code", None), "hits": hits}, {"verify": 200, "signed todo": 200, "hits": {}})
    finally:
        bench("paris_erp.access_control.set_test_fault")
        bench("frappe.installer.update_site_config", args=["paris_ci_mode", 0])
        unbind()


# ---------------------------------------------------------------------------------------------------------------- NF-2 (proof v2)
def sec_proof(secret):
    dev = bind(secret)
    if not dev:
        R.check("A2_D00_the_owner_registers_a_device", False, True)
        return
    own = login(OWNER)
    v = verify(own, code(secret), dev)
    R.check("A2_D00_the_owner_registers_a_device_and_steps_up_with_a_signed_code", v.status_code, 200)
    sv = f"{URL}{M}frappe.client.set_value"
    tdn = (send(own, "POST", f"{URL}/api/resource/ToDo", json_={"description": f"A2 proof {TAG}"}, header=dev.sign("POST", f"{URL}/api/resource/ToDo", json.dumps({"description": f"A2 proof {TAG}"}).encode(), nonce=Device.nonce(own))).json().get("data") or {}).get("name")
    # RB13b port: the header of the owner's ordinary request, reused by a copy of his cookie with another body
    body_ok = {"doctype": "ToDo", "name": tdn, "fieldname": "description", "value": f"A2 edited {TAG}"}
    b, _h = body_of(data=body_ok)
    h = dev.sign("POST", sv, b, nonce=Device.nonce(own))
    ordinary = send(own, "POST", sv, data=body_ok, header=h)
    thief = copy_of(own)
    rep = send(thief, "POST", sv, data={"doctype": "User", "name": VICTIM, "fieldname": "enabled", "value": 0}, header=h)
    s_rep = enabled_of(VICTIM)
    restore_victim()
    sd = f"{URL}{M}frappe.desk.form.save.savedocs"
    tdoc = S.get(f"{URL}/api/resource/ToDo/{tdn}", timeout=60).json().get("data") or {}
    tdoc["description"] = f"A2 saved {TAG}"
    b2, _h = body_of(data={"doc": json.dumps(tdoc), "action": "Save"})
    h2 = dev.sign("POST", sd, b2, nonce=Device.nonce(own))
    ord2 = send(own, "POST", sd, data={"doc": json.dumps(tdoc), "action": "Save"}, header=h2)
    udoc = S.get(f"{URL}/api/resource/User/{VICTIM}", timeout=60).json().get("data") or {}
    udoc["roles"] = (udoc.get("roles") or []) + [{"doctype": "Has Role", "role": "Accounts Manager", "parentfield": "roles", "parenttype": "User", "parent": VICTIM}]
    rep2 = send(thief, "POST", sd, data={"doc": json.dumps(udoc, default=str), "action": "Save"}, header=h2)
    roles2 = roles_of(VICTIM)
    restore_victim()
    R.check("A2_D01_D02_the_header_of_an_ordinary_owner_request_cannot_be_reused_with_another_body",
            {"ordinary set_value": ordinary.status_code, "copy reuses it on a User": (tagof(rep), s_rep), "ordinary savedocs": ord2.status_code, "copy reuses it on savedocs": (tagof(rep2), roles2)},
            {"ordinary set_value": 200, "copy reuses it on a User": ("DEVICE_PROOF_INVALID", "1"), "ordinary savedocs": 200, "copy reuses it on savedocs": ("DEVICE_PROOF_INVALID", ["Sales User"])})
    # fresh, unused proofs that do not match the request
    url = f"{URL}/api/resource/User/{VICTIM}"
    body = {"roles": [{"role": "Sales User"}, {"role": "Accounts Manager"}]}
    bb, _h = body_of(json_=body)
    other_sess = login(OWNER)
    other = Device()
    cases = {
        "another body": lambda: send(own, "PUT", url, json_=body, header=dev.sign("PUT", url, b'{"roles": []}', nonce=Device.nonce(own))),
        "another query string": lambda: send(own, "PUT", url, json_=body, header=dev.sign("PUT", url + "?x=1", bb, nonce=Device.nonce(own))),
        "another method": lambda: send(own, "PUT", url, json_=body, header=dev.sign("POST", url, bb, nonce=Device.nonce(own))),
        "another path": lambda: send(own, "PUT", url, json_=body, header=dev.sign("PUT", url + "x", bb, nonce=Device.nonce(own))),
        "a nonce of another session of the owner": lambda: send(own, "PUT", url, json_=body, header=dev.sign("PUT", url, bb, nonce=Device.nonce(other_sess))),
        "a nonce the server never issued": lambda: send(own, "PUT", url, json_=body, header=dev.sign("PUT", url, bb, nonce=secrets.token_urlsafe(24))),
        # D-062 policy edit: a passkey proof carries no time (the v2 "time 200 s old" case); its equivalent is a nonce bound to ANOTHER operation
        "a nonce bound to another operation": lambda: send(own, "PUT", url, json_=body, header=dev.sign("PUT", url, bb, nonce=raw_nonce(own, "0" * 32))),
        "a key that is not registered": lambda: send(own, "PUT", url, json_=body, header=other.sign("PUT", url, bb, nonce=Device.nonce(own))),
        "the registered kid with a foreign signature": lambda: send(own, "PUT", url, json_=body, header=other.sign("PUT", url, bb, nonce=Device.nonce(own), kid=dev.kid)),
        "a v1 header": lambda: send(own, "PUT", url, json_=body, header=f"{dev.kid}.{int(time.time())}.{secrets.token_urlsafe(16)}.{'A' * 86}"),
        "garbage": lambda: send(own, "PUT", url, json_=body, header="a.b.c.d.e"),
    }
    res = {}
    for k, f in cases.items():
        r = f()
        res[k] = (tagof(r), roles_of(VICTIM))
    restore_victim()
    R.check("A2_D03_a_proof_that_does_not_match_this_request_refuses_the_whole_request_and_nothing_changes", res, {k: ("DEVICE_PROOF_INVALID", ["Sales User"]) for k in res})
    # consumed on EVERY use, also when no security check runs
    tdurl = f"{URL}/api/resource/ToDo"
    tb = {"description": f"A2 twice {TAG}"}
    h3 = dev.sign("POST", tdurl, json.dumps(tb).encode(), nonce=Device.nonce(own))
    r1 = send(own, "POST", tdurl, json_=tb, header=h3)
    r2 = send(own, "POST", tdurl, json_=tb, header=h3)
    R.check("A2_D04_the_nonce_is_consumed_by_a_request_that_needs_no_security_check", {"first": r1.status_code, "second": tagof(r2)}, {"first": 200, "second": "DEVICE_PROOF_INVALID"})
    # 16 parallel requests with one proof: exactly one is accepted
    h4 = dev.sign("POST", tdurl, json.dumps(tb).encode(), nonce=Device.nonce(own))
    out = []
    th = [threading.Thread(target=lambda: out.append(send(own, "POST", tdurl, json_=tb, header=h4).status_code)) for _ in range(16)]
    [t.start() for t in th]
    [t.join() for t in th]
    R.check("A2_D05_sixteen_parallel_uses_of_one_proof_exactly_one_is_accepted", {"accepted": out.count(200), "refused": len([x for x in out if x >= 400])}, {"accepted": 1, "refused": 15})
    # positive control: the owner's real security action with a fresh proof
    g, _n = signed(own, dev, "PUT", url, json_=body)
    ok_roles = roles_of(VICTIM)
    restore_victim()
    R.check("A2_D06_control_the_owner_with_his_code_and_a_fresh_proof_grants_a_role", {"status": g.status_code, "roles": ok_roles}, {"status": 200, "roles": ["Accounts Manager", "Sales User"]})
    # the nonce route is the owner's own session's
    nn = {"sm2": refused(CTX["sm2"].post(f"{URL}{M}paris_erp.stepup.nonce", timeout=60)), "Administrator": refused(S.post(f"{URL}{M}paris_erp.stepup.nonce", timeout=60))}
    R.check("A2_D07_nonces_are_issued_to_the_owner_s_own_session_only", nn, {"sm2": True, "Administrator": True})
    sql("delete from tabToDo where description like %s", [f"A2 %{TAG}%"])
    unbind()


# ---------------------------------------------------------------------------------------------------------------- NF-4
def oauth_client():
    if CTX.get("client"):
        return CTX["client"]
    cl = S.post(f"{URL}/api/resource/OAuth Client", json={"doctype": "OAuth Client", "app_name": f"TEST RepairA2 {TAG}", "scopes": "all openid", "redirect_uris": "https://example.invalid/cb",
                                                        "default_redirect_uri": "https://example.invalid/cb", "grant_type": "Authorization Code", "response_type": "Code", "skip_authorization": 1}, timeout=120)
    CTX["client"] = cl.json()["data"]["name"] if cl.status_code < 400 else None
    return CTX["client"]


def share_rows(user, dt, name):
    return len(sql("select name from tabDocShare where user=%s and share_doctype=%s and share_name=%s", [user, dt, name]))


def sec_nf4(secret):
    from datetime import datetime
    item, sup = first("Item"), first("Supplier")
    tok = secrets.token_hex(15)
    if oauth_client():
        sql("insert into `tabOAuth Bearer Token` (name, creation, modified, modified_by, owner, docstatus, idx, client, user, scopes, access_token, refresh_token, expires_in, expiration_time, status) "
            "values (%s, now(), now(), 'Administrator', 'Administrator', 0, 0, %s, %s, 'all', %s, %s, 36000, %s, 'Active')",
            [tok, CTX["client"], OWNER, tok, secrets.token_hex(15), (datetime.now() + timedelta(hours=10)).strftime("%Y-%m-%d %H:%M:%S")])
    key, sec_ = "a2" + secrets.token_hex(7), "a2" + secrets.token_hex(7)
    bench("frappe.db.set_value", args=["User", OWNER, "api_key", key])
    bench("frappe.utils.password.set_encrypted_password", args=["User", OWNER, sec_, "api_secret"])
    auths = {"OAuth bearer": {"Authorization": f"Bearer {tok}"}, "API key": {"Authorization": f"token {key}:{sec_}"},
             "Basic": {"Authorization": "Basic " + base64.b64encode(f"{key}:{sec_}".encode()).decode()}}
    res, who = {}, {}
    try:
        for label, hdr in auths.items():
            who[label] = (requests.get(f"{URL}{M}frappe.auth.get_logged_user", headers=hdr, timeout=60).json() or {}).get("message")
            for dt, n in (("Item", item), ("Supplier", sup)):
                if not n:
                    continue
                r = requests.post(f"{URL}{M}frappe.share.add", data={"doctype": dt, "name": n, "user": VICTIM, "read": 1}, headers=hdr, timeout=60)
                res[f"{label} shares {dt} read-only"] = (refused(r), share_rows(VICTIM, dt, n))
                sql("delete from tabDocShare where user=%s and share_doctype=%s", [VICTIM, dt])
        nocode = login(OWNER)
        r = nocode.post(f"{URL}{M}frappe.share.add", data={"doctype": "Item", "name": item, "user": VICTIM, "read": 1}, timeout=60)
        res["owner cookie without a code"] = (refused(r), share_rows(VICTIM, "Item", item))
    finally:
        sql("delete from `tabOAuth Bearer Token` where access_token=%s", [tok])
        bench("frappe.db.set_value", args=["User", OWNER, "api_key", None])
        sql("delete from __Auth where doctype='User' and name=%s and fieldname='api_secret'", [OWNER])
        sql("delete from tabDocShare where user=%s", [VICTIM])
    info(f"NF-4 credentials act as: {who}")
    R.check("A2_F01_F03_no_token_api_key_basic_or_code_less_session_of_the_owner_passes_a_capability", res, {k: (True, 0) for k in res})
    own = stepped(secret)
    since = now_stamp()
    r = own.post(f"{URL}{M}frappe.share.add", data={"doctype": "Item", "name": item, "user": VICTIM, "read": 1}, timeout=60)
    time.sleep(1)
    rows = [x for x in rows_since(since, rule="AC-DOCSHARE") if x.get("outcome") == "allowed"]
    sql("delete from tabDocShare where user=%s", [VICTIM])
    R.check("A2_F04_control_the_owner_with_his_code_shares_read_only_and_it_is_a_row", {"status": r.status_code, "row": bool(rows)}, {"status": 200, "row": True})
    never = {u: truth(bench("paris_erp.capabilities.has_capability", args=[u, "PUR-SHARE", {}])) for u in (SM2, CASH, "Administrator")}
    R.check("A2_F05_the_never_list_never_passes", never, {SM2: "false", CASH: "false", "Administrator": "false"})
    legacy = {k: empty_as(bench("paris_erp.capabilities.canonical", args=[k]).strip('"'), "None") for k in ("cashier.link_pos", "purchase.share_ro", "stock.export", "nonsense.x")}
    R.check("A2_F06_legacy_capability_ids_map_to_the_PERM_1_ids", legacy, {"cashier.link_pos": "CASH-LINK", "purchase.share_ro": "PUR-SHARE", "stock.export": "STK-EXPORT", "nonsense.x": "None"})


# ---------------------------------------------------------------------------------------------------------------- RA-14
def sec_ra14(secret):
    sm2 = CTX["sm2"]
    wh = first("Warehouse", "where is_group=0")
    res, made = {}, []
    url = f"{URL}/api/resource/PARIS Branch Authority"
    soon = (date.today() + timedelta(days=7)).isoformat()
    body = {"user": MGR, "warehouse": wh, "enabled": 1, "valid_until": soon, "reason": f"TEST A2 cover this branch {TAG}"}
    before = len(sql("select name from `tabPARIS Branch Authority` where user=%s", [MGR]))
    for who, s_ in (("sm2", sm2), ("Administrator", S)):
        r = s_.post(url, json=body, timeout=60)
        res[f"{who} REST"] = tagof(r)
        r = s_.post(f"{URL}{M}frappe.client.insert", data={"doc": json.dumps(dict(body, doctype="PARIS Branch Authority"))}, timeout=60)
        res[f"{who} client.insert"] = tagof(r)
        r = s_.post(f"{URL}/api/v2/document/PARIS Branch Authority", json=body, timeout=60)
        res[f"{who} v2"] = tagof(r)
    after = len(sql("select name from `tabPARIS Branch Authority` where user=%s", [MGR]))
    R.check("A2_H01_a_non_owner_cannot_create_a_branch_authority", {"tags": res, "rows made": after - before}, {"tags": {k: "ACCESS_OWNER_ONLY" for k in res}, "rows made": 0})
    own = stepped(secret)
    r = own.post(url, json=dict(body, enabled=0, valid_until=None, enabled_by=SM2), timeout=60)
    auth = (r.json().get("data") or {}).get("name") if r.status_code < 400 else None
    made.append(auth)
    why("RA14 owner creates disabled", r)
    e = {}
    for who, s_ in (("sm2", sm2), ("Administrator", S)):
        rr = s_.put(f"{url}/{auth}", json={"enabled": 1, "valid_until": soon}, timeout=60)
        e[who] = tagof(rr)
    st = sql("select enabled from `tabPARIS Branch Authority` where name=%s", [auth])
    R.check("A2_H02_a_non_owner_cannot_enable_an_owner_made_authority", {"tags": e, "enabled": st[0]["enabled"] if st else None}, {"tags": {"sm2": "ACCESS_OWNER_ONLY", "Administrator": "ACCESS_OWNER_ONLY"}, "enabled": 0})
    nv = own.put(f"{url}/{auth}", json={"enabled": 1}, timeout=60)
    far = own.put(f"{url}/{auth}", json={"enabled": 1, "valid_until": (date.today() + timedelta(days=400)).isoformat()}, timeout=60)
    R.check("A2_H05_while_enabled_valid_until_is_required_and_short", {"without": tagof(nv), "400 days": tagof(far)}, {"without": "BAD_PAYLOAD", "400 days": "BAD_PAYLOAD"})
    ok = own.put(f"{url}/{auth}", json={"enabled": 1, "valid_until": soon, "enabled_by": SM2}, timeout=60)
    row = (sql("select enabled, enabled_by, last_changed_by, granted_by from `tabPARIS Branch Authority` where name=%s", [auth]) or [{}])[0]
    usable = bench_json("paris_erp.branch.authority_for", args=[wh, MGR])
    R.check("A2_H04_H07_the_owner_enables_it_with_a_short_expiry_the_server_records_him_and_it_is_honoured",
            {"status": ok.status_code, "enabled_by": row.get("enabled_by"), "last_changed_by": row.get("last_changed_by"), "honoured": isinstance(usable, dict) and usable.get("name") == auth},
            {"status": 200, "enabled_by": OWNER, "last_changed_by": OWNER, "honoured": True})
    # a row enabled behind the guard (SQL as if sm2 had done it, or audit mode): grants nothing
    sql("update `tabPARIS Branch Authority` set enabled_by=%s where name=%s", [SM2, auth])
    by_sql = bench("paris_erp.branch.authority_for", args=[wh, MGR])
    sql("update `tabPARIS Branch Authority` set enabled_by=%s where name=%s", [OWNER, auth])
    sql("update `tabPARIS Branch Authority` set valid_until=%s where name=%s", [(date.today() - timedelta(days=1)).isoformat(), auth])
    expired = bench("paris_erp.branch.authority_for", args=[wh, MGR])
    sql("update `tabPARIS Branch Authority` set valid_until=%s where name=%s", [(date.today() + timedelta(days=200)).isoformat(), auth])
    too_long = bench("paris_erp.branch.authority_for", args=[wh, MGR])
    sql("update `tabPARIS Branch Authority` set valid_until=%s where name=%s", [soon, auth])
    # review E RE-1 (D-072): the expiry follows the server's PARIS date, not the site's time zone setting (a legitimate zone change, from the bench)
    tz0 = zone_now()
    z, site_day, paris_day = zone_case()
    try:
        until = paris_day - timedelta(days=1) if site_day < paris_day else paris_day
        sql("update `tabPARIS Branch Authority` set valid_until=%s where name=%s", [until.isoformat(), auth])
        zoned = bench_json("paris_erp.branch.authority_for", args=[wh, MGR])
    finally:
        set_zone(tz0)
        sql("update `tabPARIS Branch Authority` set valid_until=%s where name=%s", [soon, auth])
    info(f"A2_RE1f zone {z}: site day {site_day}, PARIS day {paris_day}, authority until {until}")
    R.check("A2_RE1f_a_branch_authority_ends_by_the_paris_date_whatever_the_time_zone_does",
            {"zone": z or "none found", "honoured": isinstance(zoned, dict) and zoned.get("name") == auth}, {"zone": z or "none found", "honoured": until >= paris_day})
    set_mode("audit", "RA14 audit mode")
    try:
        am = sm2.put(f"{url}/{auth}", json={"reason": f"TEST A2 changed by sm2 in audit mode {TAG}"}, timeout=60)
        after_audit = bench("paris_erp.branch.authority_for", args=[wh, MGR])
    finally:
        set_mode("enforce", "RA14 back to enforce")
    R.check("A2_H03_H06_H08_an_authority_not_last_enabled_by_the_owner_expired_or_too_long_grants_nothing",
            {"enabled_by sm2 (sql)": by_sql in ("", "None", "null") or "rc=" in by_sql, "expired": expired in ("", "None", "null") or "rc=" in expired,
             "valid 200 days": too_long in ("", "None", "null") or "rc=" in too_long, "sm2 change in audit mode saved": am.status_code < 400,
             "after a non-owner change": after_audit in ("", "None", "null") or "rc=" in after_audit},
            {"enabled_by sm2 (sql)": True, "expired": True, "valid 200 days": True, "sm2 change in audit mode saved": True, "after a non-owner change": True})
    # caac644: an authority enabled by Administrator while NO owner is designated (D-033 bootstrap: Administrator is the owner then) is honoured only during that
    # bootstrap; once an owner is designated it grants nothing (is_owner is checked at the moment of use, not at the moment of the grant)
    if auth:
        sql("update `tabPARIS Branch Authority` set enabled=0 where name=%s", [auth])
    bench("frappe.db.set_single_value", args=["PARIS Settings", "owner_account", None])
    try:
        rb = S.post(url, json=dict(body, reason=f"TEST A2 manager covers the second branch cash during the bootstrap week {TAG}"), timeout=60)
        boot = (rb.json().get("data") or {}).get("name") if rb.status_code < 400 else None
        made.append(boot)
        why("RA14 bootstrap Administrator creates", rb)
        during = bench_json("paris_erp.branch.authority_for", args=[wh, MGR])
        during_ok = isinstance(during, dict) and bool(boot) and during.get("name") == boot
    finally:
        bench("frappe.db.set_single_value", args=["PARIS Settings", "owner_account", OWNER])
        bench("frappe.clear_cache", kwargs={"doctype": "PARIS Settings"})
    after_designation = bench("paris_erp.branch.authority_for", args=[wh, MGR])
    R.check("A2_H09_an_authority_enabled_by_Administrator_before_an_owner_was_designated_grants_nothing_after_the_designation",
            {"created in the bootstrap": rb.status_code, "honoured during the bootstrap": during_ok,
             "honoured after an owner is designated": not (after_designation in ("", "None", "null") or "rc=" in after_designation)},
            {"created in the bootstrap": 200, "honoured during the bootstrap": True, "honoured after an owner is designated": False})
    # D-058: 7 days at most, auto-expiry, renewal only by the owner
    own = stepped(secret)
    r = own.post(url, json=dict(body, valid_until=(date.today() + timedelta(days=7)).isoformat(), reason=f"TEST A2 manager covers the other branch cash for seven days {TAG}"), timeout=60)
    seven = (r.json().get("data") or {}).get("name") if r.status_code < 400 else None
    made.append(seven)
    eight = own.post(url, json=dict(body, valid_until=(date.today() + timedelta(days=8)).isoformat(), reason=f"TEST A2 manager covers the other branch cash for eight days {TAG}"), timeout=60)
    R.check("A2_H10_seven_days_at_most", {"7 days": r.status_code, "8 days": tagof(eight)}, {"7 days": 200, "8 days": "BAD_PAYLOAD"})
    renew = {}
    sql("update `tabPARIS Branch Authority` set valid_until=%s where name=%s", [date.today().isoformat(), seven])
    for who, s_ in (("sm2", sm2), ("Administrator", S)):
        renew[who] = tagof(s_.put(f"{url}/{seven}", json={"valid_until": (date.today() + timedelta(days=5)).isoformat()}, timeout=60))
    left = (sql("select valid_until from `tabPARIS Branch Authority` where name=%s", [seven]) or [{}])[0].get("valid_until")
    set_mode("audit", "RA14 renewal in audit mode")
    try:
        sm2.put(f"{url}/{seven}", json={"valid_until": (date.today() + timedelta(days=5)).isoformat()}, timeout=60)
        renewed_by_sm2_honoured = bench("paris_erp.branch.authority_for", args=[wh, MGR])
    finally:
        set_mode("enforce", "RA14 back to enforce")
    own2 = stepped(secret)
    ok_renew = own2.put(f"{url}/{seven}", json={"valid_until": (date.today() + timedelta(days=6)).isoformat()}, timeout=60) if own2 else None
    after_owner = bench_json("paris_erp.branch.authority_for", args=[wh, MGR])
    R.check("A2_H11_only_the_owner_renews_an_authority",
            {"refused": renew, "valid_until unchanged": str(left) == date.today().isoformat(),
             "a renewal by sm2 in audit mode is not honoured": renewed_by_sm2_honoured in ("", "None", "null") or "rc=" in renewed_by_sm2_honoured,
             "owner renews": getattr(ok_renew, "status_code", None), "honoured after the owner's renewal": isinstance(after_owner, dict) and after_owner.get("name") == seven},
            {"refused": {"sm2": "ACCESS_OWNER_ONLY", "Administrator": "ACCESS_OWNER_ONLY"}, "valid_until unchanged": True, "a renewal by sm2 in audit mode is not honoured": True,
             "owner renews": 200, "honoured after the owner's renewal": True})
    sql("update `tabPARIS Branch Authority` set valid_until=%s where name=%s", [(date.today() - timedelta(days=1)).isoformat(), seven])
    since = now_stamp()
    off = bench_json("paris_erp.branch.expire_authorities")
    st = (sql("select enabled from `tabPARIS Branch Authority` where name=%s", [seven]) or [{}])[0].get("enabled")
    time.sleep(1)
    rows = [x for x in rows_since(since, event="authority_change") if x.get("reference_name") == seven]
    R.check("A2_H12_an_expired_authority_switches_itself_off_with_a_row",
            {"switched off": isinstance(off, list) and seven in off, "enabled": st, "row": bool(rows)}, {"switched off": True, "enabled": 0, "row": True})
    for a in made:
        if a:
            sql("update `tabPARIS Branch Authority` set enabled=0 where name=%s", [a])


# ---------------------------------------------------------------------------------------------------------------- RA-15 (the PoC covers the channels; here the rules themselves)
def sec_ra15(secret):
    cash = login(CASH)
    item = first("Item", "where is_stock_item=1 and (ifnull(last_purchase_rate, 0) > 0 or ifnull(valuation_rate, 0) > 0)") or first("Item", "where is_stock_item=1")
    wh = first("Warehouse", "where is_group=0")
    adm = (S.get(f"{URL}/api/resource/Item/{item}", timeout=60).json().get("data") or {})
    truth_ = {f: adm.get(f) for f in ("last_purchase_rate", "valuation_rate")}
    info(f"RA15 probe item {item}: Administrator reads {truth_}")
    res = {}
    r = cash.get(f"{URL}/api/resource/Item/{item}", timeout=60)
    d = r.json().get("data") or {} if r.status_code < 400 else {}
    for f in ("last_purchase_rate", "valuation_rate"):
        res[f"cashier Item read shows {f}"] = bool(truth_.get(f)) and d.get(f) == truth_.get(f)
    r = cash.get(f"{URL}{M}frappe.client.get_value", params={"doctype": "Item", "filters": json.dumps({"name": item}), "fieldname": json.dumps(["last_purchase_rate", "valuation_rate"])}, timeout=60)
    msg = (r.json().get("message") or {}) if r.status_code < 400 else {}
    res["cashier get_value shows a cost"] = any(bool(truth_.get(f)) and msg.get(f) == truth_.get(f) for f in truth_)
    r = cash.get(f"{URL}/api/resource/Item Price", params={"fields": json.dumps(["name", "price_list", "buying"]), "limit_page_length": 0}, timeout=60)
    rows = r.json().get("data") or [] if r.status_code < 400 else []
    res["cashier sees a buying Item Price row"] = any(x.get("buying") for x in rows)
    comp = first("Company")
    r = cash.post(f"{URL}{M}erpnext.stock.get_item_details.get_valuation_rate", data={"item_code": item, "company": comp, "warehouse": wh}, timeout=60)
    res["cashier get_valuation_rate"] = tagof(r)
    r = cash.post(f"{URL}/api/v2/method/erpnext.stock.get_item_details.get_valuation_rate", data={"item_code": item, "company": comp, "warehouse": wh}, timeout=60)
    res["cashier get_valuation_rate v2"] = tagof(r)
    ctx = {"item_code": item, "company": comp, "doctype": "Purchase Order", "buying_price_list": "Standard Buying", "currency": "EGP", "conversion_rate": 1, "qty": 1}
    r = cash.post(f"{URL}{M}erpnext.stock.get_item_details.get_item_details", data={"ctx": json.dumps(ctx)}, timeout=60)
    res["cashier get_item_details buying context"] = tagof(r)
    if not any(truth_.values()):
        R.not_tested("A2_I01_cost_fields", f"no item with a cost on this site ({item}); the PoC run covers the fields with its own purchase")
    R.check("A2_I01_cost_fields_buying_prices_and_valuation_are_closed_to_a_cashier", res,
            {"cashier Item read shows last_purchase_rate": False, "cashier Item read shows valuation_rate": False, "cashier get_value shows a cost": False,
             "cashier sees a buying Item Price row": False, "cashier get_valuation_rate": "PURCHASE_COST", "cashier get_valuation_rate v2": "PURCHASE_COST",
             "cashier get_item_details buying context": "PURCHASE_COST"})
    acc = CTX["acc"]
    r = acc.get(f"{URL}/api/resource/Item/{item}", timeout=60)
    d = r.json().get("data") or {} if r.status_code < 400 else {}
    R.check("A2_I03_control_an_accounts_manager_still_reads_the_cost_fields", {f: d.get(f) for f in truth_}, truth_)
    own = stepped(secret)
    combo = {}
    for role in ("Stock User", "Purchase User"):
        r = own.put(f"{URL}/api/resource/User/{BM}", json={"roles": [{"role": "PARIS Branch Manager"}, {"role": role}]}, timeout=60) if own else None
        combo[role] = (tagof(r), role in roles_of(BM))
    R.check("A2_I06_a_paris_branch_manager_never_gets_stock_user_or_purchase_user", combo, {"Stock User": ("ROLE_COMBINATION", False), "Purchase User": ("ROLE_COMBINATION", False)})


# ---------------------------------------------------------------------------------------------------------------- NF-3
CODE_DOCS = {
    "Report": lambda n: {"doctype": "Report", "report_name": n, "ref_doctype": "ToDo", "module": "Desk", "is_standard": "No", "report_type": "Query Report",
                         "query": "select name from tabToDo limit 1", "javascript": "frappe.query_reports[''] = {};", "roles": [{"role": "System Manager"}]},
    "Report Builder": lambda n: {"doctype": "Report", "report_name": n, "ref_doctype": "ToDo", "module": "Desk", "is_standard": "No", "report_type": "Report Builder", "json": "{}"},
    "Custom HTML Block": lambda n: {"doctype": "Custom HTML Block", "name": n, "html": "<p>x</p>", "script": "console.log(1)"},
    "Web Page": lambda n: {"doctype": "Web Page", "title": n, "route": "a2-" + n.lower().replace(" ", "-"), "main_section": "<p>x</p>", "javascript": "console.log(1)", "published": 0},
    "Print Format": lambda n: {"doctype": "Print Format", "name": n, "doc_type": "ToDo", "custom_format": 1, "print_format_type": "Jinja", "html": "<script>1</script>"},
    "Letter Head": lambda n: {"doctype": "Letter Head", "letter_head_name": n, "source": "HTML", "content": "<p>x</p>"},
    "Notification": lambda n: {"doctype": "Notification", "subject": n, "document_type": "ToDo", "event": "New", "channel": "System Notification", "message": "{{ doc.name }}", "enabled": 0},
    "Web Form": lambda n: {"doctype": "Web Form", "title": n, "route": "a2-wf-" + n.lower().replace(" ", "-"), "doc_type": "ToDo", "module": "Desk", "client_script": "console.log(1)", "published": 0,
                           "web_form_fields": [{"fieldname": "description", "fieldtype": "Text Editor", "label": "D"}]},
    "Dashboard Chart (custom)": lambda n: {"doctype": "Dashboard Chart", "chart_name": n, "chart_type": "Custom", "source": "Warehouse wise Stock Value", "type": "Bar"},
    "Number Card (custom)": lambda n: {"doctype": "Number Card", "label": n, "type": "Custom", "method": "frappe.ping"},
    "DocType Layout": lambda n: {"doctype": "DocType Layout", "name": n, "document_type": "ToDo", "route": "a2-" + n.lower().replace(" ", "-"), "client_script": "console.log(1)"},
    "Website Script": None, "Navbar Settings": None, "Website Settings": None,
}
SINGLE_EDITS = {"Website Script": {"javascript": "console.log('a2')"}, "Website Settings": {"head_html": "<script>1</script>"}, "Navbar Settings": {"announcement_widget": "<b>a2</b>"}}


def sec_nf3(secret):
    sm2 = CTX["sm2"]
    res = {}
    for i, (label, mk) in enumerate(CODE_DOCS.items()):
        dt = label.split(" (")[0].replace("Report Builder", "Report")
        for who, s_ in (("sm2", sm2), ("Administrator", S)):
            if mk is None:
                r = s_.put(f"{URL}/api/resource/{dt}/{dt}", json=SINGLE_EDITS[dt], timeout=60)
            else:
                doc = mk(f"A2 {TAG} {i} {who}")
                r = s_.post(f"{URL}/api/resource/{dt}", json=doc, timeout=60)
                if r.status_code < 400:
                    n = (r.json().get("data") or {}).get("name")
                    bench("frappe.delete_doc", args=[dt, n], kwargs={"force": 1, "ignore_permissions": 1})
            res[f"{who} {label}"] = tagof(r)
            why(f"NF3 {who} {label}", r)
    R.check("A2_E02_a_non_owner_cannot_save_a_code_bearing_document", res, {k: "ACCESS_OWNER_ONLY" for k in res})
    # a Single's child rows carry code too (Navbar Settings items: a desk condition evaluated in the owner's browser)
    nb = (S.get(f"{URL}/api/resource/Navbar Settings/Navbar Settings", timeout=60).json().get("data") or {})
    rows = [{k: v for k, v in r.items() if k in ("item_label", "item_type", "route", "action", "hidden", "is_standard", "condition")} for r in (nb.get("settings_dropdown") or [])]
    rows.append({"item_label": f"A2 {TAG}", "item_type": "Route", "route": "/app/todo", "condition": "frappe.session.user && true"})
    before_rows = len(sql("select name from `tabNavbar Item` where parent='Navbar Settings'"))
    nres = {who: tagof(s_.put(f"{URL}/api/resource/Navbar Settings/Navbar Settings", json={"settings_dropdown": rows}, timeout=60)) for who, s_ in (("sm2", sm2), ("Administrator", S))}
    after_rows = len(sql("select name from `tabNavbar Item` where parent='Navbar Settings'"))
    R.check("A2_E02c_a_non_owner_cannot_change_the_code_in_the_rows_of_a_code_bearing_single", {"tags": nres, "rows added": after_rows - before_rows},
            {"tags": {"sm2": "ACCESS_OWNER_ONLY", "Administrator": "ACCESS_OWNER_ONLY"}, "rows added": 0})
    plain = sm2.post(f"{URL}/api/resource/Dashboard Chart", json={"doctype": "Dashboard Chart", "chart_name": f"A2 plain {TAG}", "chart_type": "Count", "document_type": "ToDo",
                                                                  "based_on": "creation", "timespan": "Last Year", "time_interval": "Monthly", "type": "Line", "timeseries": 1,
                                                                  "filters_json": "[]"}, timeout=60)
    if plain.status_code < 400:
        bench("frappe.delete_doc", args=["Dashboard Chart", f"A2 plain {TAG}"], kwargs={"force": 1, "ignore_permissions": 1})
    why("NF3 plain chart", plain)
    own = stepped(secret)
    o = own.post(f"{URL}/api/resource/Report", json=CODE_DOCS["Report"](f"A2 {TAG} owner"), timeout=60)
    if o.status_code < 400:
        bench("frappe.delete_doc", args=["Report", f"A2 {TAG} owner"], kwargs={"force": 1, "ignore_permissions": 1})
    nocode = login(OWNER).post(f"{URL}/api/resource/Report", json=CODE_DOCS["Report"](f"A2 {TAG} owner nocode"), timeout=60)
    R.check("A2_E02b_controls_the_owner_with_a_code_saves_one_without_a_code_is_asked_and_a_chart_without_code_stays_free",
            {"owner with code": o.status_code, "owner without code": tagof(nocode), "sm2 plain count chart": plain.status_code},
            {"owner with code": 200, "owner without code": "STEP_UP_REQUIRED", "sm2 plain count chart": 200})
    cen = bench_json("paris_erp.access_control.code_census")
    info(f"NF3 census: {json.dumps(cen)[:1500]}")
    R.check("A2_E03_every_code_field_of_the_installed_meta_is_classified", (cen or {}).get("unclassified") if isinstance(cen, dict) else cen, [])


# ---------------------------------------------------------------------------------------------------------------- D-058 (OD-A2-1): owner recovery
def rstatus(name):
    return (sql("select status, failed_attempts from `tabPARIS Owner Recovery` where name=%s", [name]) or [{}])[0]


def bench_out(method, kwargs=None):
    """The WHOLE output of a bench call (a refusal's message is in the traceback, not on the last line, which bench() returns)."""
    a = ["exec", "-T", "backend", "bench", "--site", SITE, "execute", method]
    if kwargs is not None:
        a += ["--kwargs", repr(kwargs)]
    rc, out = compose(*a)
    info(f"bench {method}: rc={rc} {out.strip()[-300:]!r}")
    return out


def sec_recovery(secret):
    sm2 = CTX["sm2"]
    bench("frappe.installer.update_site_config", args=["paris_recovery_delay_seconds", 60])
    R.check("A2_R11_the_delay_cannot_be_shortened_without_the_ci_site_flag", truth(bench("paris_erp.recovery.delay_seconds").strip('"') == "172800"), "true")
    bench("frappe.installer.update_site_config", args=["paris_ci_site", 1])
    try:
        _sec_recovery(secret, sm2)
    finally:
        bench("frappe.installer.update_site_config", args=["paris_ci_site", 0])
        bench("frappe.installer.update_site_config", args=["paris_recovery_delay_seconds", 0])
        for r in sql("select name from `tabPARIS Owner Recovery` where status='Waiting'"):
            bench("paris_erp.recovery.cancel_bench", kwargs={"recovery": r["name"], "reason": f"TEST A2 suite end {TAG}"})


def _sec_recovery(secret, sm2):
    out = bench_json("paris_erp.recovery.set_second_person_secret", kwargs={"reason": f"TEST A2 recovery code {TAG}"})
    code1 = out.get("code") if isinstance(out, dict) else None
    stored = (sql("select password from `__Auth` where doctype='PARIS Owner Recovery' and name='second_person'") or [{}])[0].get("password") or ""
    plain = empty_as(bench_json("paris_erp.capture_tools.secret_scan", args=[{"recovery code": code1}]), {}) if code1 else "no code"
    R.check("A2_R00_the_recovery_code_is_strong_and_stored_only_as_a_slow_hash",
            {"length": len(code1 or "") >= 32, "hash form": stored.startswith("pbkdf2_sha256$600000$"), "code stored in clear anywhere": plain},
            {"length": True, "hash form": True, "code stored in clear anywhere": {}})
    # R01: no web route starts, completes or sets anything; nobody writes a recovery document
    own = stepped(secret)
    copy = copy_of(own) if own else None
    web = {}
    for who, s_ in (("Administrator", S), ("sm2", sm2), ("owner with a code", own), ("copy of the owner cookie", copy)):
        for m in ("start", "complete", "set_second_person_secret", "revoke_everything", "cancel_bench"):
            r = s_.post(f"{URL}{M}paris_erp.recovery.{m}", data={"reason": "TEST A2 web attempt reason", "recovery": "x", "second_person_secret": code1}, timeout=60)
            web[f"{who} {m}"] = refused(r)
    before = len(sql("select name from `tabPARIS Owner Recovery`"))
    for who, s_ in (("Administrator", S), ("sm2", sm2)):
        r = s_.post(f"{URL}/api/resource/PARIS Owner Recovery", json={"status": "Completed", "owner_account": OWNER, "reason": "TEST A2 forged"}, timeout=60)
        web[f"{who} REST insert"] = refused(r)
    R.check("A2_R01_no_web_route_starts_completes_or_writes_a_recovery", {"refused": web, "documents made": len(sql("select name from `tabPARIS Owner Recovery`")) - before},
            {"refused": {k: True for k in web}, "documents made": 0})
    # R02 start, a second start refused
    st = bench_json("paris_erp.recovery.start", kwargs={"reason": f"TEST A2 the owner lost his phone {TAG}"})
    rec = st.get("recovery") if isinstance(st, dict) else None
    again = bench_out("paris_erp.recovery.start", kwargs={"reason": f"TEST A2 a second start {TAG}"})
    R.check("A2_R02_a_recovery_starts_from_the_bench_and_only_one_waits_at_a_time", {"started": bool(rec), "status": rstatus(rec).get("status"), "second": "already waiting" in again},
            {"started": True, "status": "Waiting", "second": True})
    # R03 before the delay, R05 a wrong code, R04 cancel attempts by others
    early = bench_out("paris_erp.recovery.complete", kwargs={"recovery": rec, "second_person_secret": code1})
    R.check("A2_R03_complete_before_the_delay_is_refused", {"refused": "Not before" in early, "status": rstatus(rec).get("status")}, {"refused": True, "status": "Waiting"})
    time.sleep(62)
    wrong = bench_out("paris_erp.recovery.complete", kwargs={"recovery": rec, "second_person_secret": "x" * 32})
    R.check("A2_R05_a_wrong_code_is_refused_and_counted", {"refused": "wrong" in wrong, "row": rstatus(rec)}, {"refused": True, "row": {"status": "Waiting", "failed_attempts": 1}})
    oth = {}
    for who, s_ in (("Administrator", S), ("sm2", sm2), ("copy of the owner cookie without a code", copy_of(login(OWNER)))):
        oth[who] = refused(s_.post(f"{URL}{M}paris_erp.recovery.cancel", data={"recovery": rec}, timeout=60))
    R.check("A2_R04_nobody_but_the_owner_with_his_code_cancels", {"refused": oth, "status": rstatus(rec).get("status")},
            {"refused": {k: True for k in oth}, "status": "Waiting"})
    # R06 the owner cancels; the right code cannot complete a cancelled recovery; the code is not used up by a cancel
    own = stepped(secret)
    c = own.post(f"{URL}{M}paris_erp.recovery.cancel", data={"recovery": rec}, timeout=60)
    after_cancel = bench_out("paris_erp.recovery.complete", kwargs={"recovery": rec, "second_person_secret": code1})
    R.check("A2_R06_the_owner_cancels_and_a_cancelled_recovery_cannot_be_completed",
            {"cancel": c.status_code, "status": rstatus(rec).get("status"), "complete refused": "Cancelled" in after_cancel,
             "code still stored": bool(sql("select name from `__Auth` where doctype='PARIS Owner Recovery' and name='second_person'"))},
            {"cancel": 200, "status": "Cancelled", "complete refused": True, "code still stored": True})
    # R07 race: the owner's cancel and the bench's complete at the same moment: exactly one wins, and the state agrees with the winner
    st = bench_json("paris_erp.recovery.start", kwargs={"reason": f"TEST A2 race recovery {TAG}"})
    rec2 = st.get("recovery") if isinstance(st, dict) else None
    time.sleep(62)
    own = stepped(secret)
    res = {}
    t1 = threading.Thread(target=lambda: res.update(complete=bench_out("paris_erp.recovery.complete", kwargs={"recovery": rec2, "second_person_secret": code1})))
    t2 = threading.Thread(target=lambda: res.update(cancel=own.post(f"{URL}{M}paris_erp.recovery.cancel", data={"recovery": rec2}, timeout=120).status_code))
    t1.start(); t2.start(); t1.join(); t2.join()  # noqa: E702
    final = rstatus(rec2).get("status")
    completed_ok = '"status": "Completed"' in (res.get("complete") or "")
    code_left = bool(sql("select name from `__Auth` where doctype='PARIS Owner Recovery' and name='second_person'"))
    R.check("A2_R07_a_racing_cancel_and_complete_one_wins_and_the_state_agrees",
            {"exactly one won": completed_ok != (res.get("cancel") == 200), "final": final in ("Completed", "Cancelled"),
             "state agrees": (final == "Completed" and completed_ok and not code_left) or (final == "Cancelled" and res.get("cancel") == 200 and code_left)},
            {"exactly one won": True, "final": True, "state agrees": True})
    # R08 the full drill: a device, a session, an OAuth token and an API key exist; after the recovery none of them works; the code cannot be used twice
    out = bench_json("paris_erp.recovery.set_second_person_secret", kwargs={"reason": f"TEST A2 recovery code 2 {TAG}"})
    code2 = out.get("code") if isinstance(out, dict) else None
    dev = bind(secret)
    old = login(OWNER)
    verify(old, code(secret), dev)
    from datetime import datetime
    tok = secrets.token_hex(15)
    if oauth_client():
        sql("insert into `tabOAuth Bearer Token` (name, creation, modified, modified_by, owner, docstatus, idx, client, user, scopes, access_token, refresh_token, expires_in, expiration_time, status) "
            "values (%s, now(), now(), 'Administrator', 'Administrator', 0, 0, %s, %s, 'all', %s, %s, 36000, %s, 'Active')",
            [tok, CTX["client"], OWNER, tok, secrets.token_hex(15), (datetime.now() + timedelta(hours=10)).strftime("%Y-%m-%d %H:%M:%S")])
    bench("frappe.db.set_value", args=["User", OWNER, "api_key", "a2rec" + TAG])
    st = bench_json("paris_erp.recovery.start", kwargs={"reason": f"TEST A2 full drill the phone is lost {TAG}"})
    rec3 = st.get("recovery") if isinstance(st, dict) else None
    time.sleep(62)
    done = bench_json("paris_erp.recovery.complete", kwargs={"recovery": rec3, "second_person_secret": code2})
    who = old.get(f"{URL}{M}frappe.auth.get_logged_user", timeout=60)
    state = {"status": rstatus(rec3).get("status"), "active devices": len(sql("select name from `tabPARIS Owner Device` where user=%s and status='Active'", [OWNER])),
             "old session still the owner": who.status_code == 200 and who.json().get("message") == OWNER,
             "oauth token active": bool(sql("select name from `tabOAuth Bearer Token` where access_token=%s and status='Active'", [tok])),
             "api key left": bool(empty_as(bench("frappe.db.get_value", args=["User", OWNER, "api_key"]).strip('"'), "") not in ("", "None", "null")),
             "code left": bool(sql("select name from `__Auth` where doctype='PARIS Owner Recovery' and name='second_person'")),
             "step-up records left": empty_as(bench("frappe.cache.get_keys", args=["paris_stepup_at:"]), "[]") in ("[]", "")}
    st_out = bench_out("paris_erp.recovery.start", kwargs={"reason": f"TEST A2 replay of a used code {TAG}"})
    try:
        rec4 = json.loads([x for x in st_out.strip().splitlines() if x.strip()][-1]).get("recovery")
    except (ValueError, IndexError, AttributeError):
        rec4 = None
    reuse = "No second-person recovery code" in st_out or (rec4 and "wrong" in bench_out("paris_erp.recovery.complete", kwargs={"recovery": rec4, "second_person_secret": code2}))
    fresh = login(OWNER)
    newdev = bind(secret)
    after = signed(login(OWNER) or fresh, newdev, "POST", VERIFY, data={"otp": code(secret)})[0] if newdev else None
    sql("delete from `tabOAuth Bearer Token` where access_token=%s", [tok])
    info(f"R08 completion: {json.dumps(done)[:600]}")
    R.check("A2_R08_after_a_recovery_no_old_device_session_token_key_or_proof_works_and_the_code_is_used_up",
            {**state, "a used code cannot start or complete again": bool(reuse), "the owner enrolls again and steps up": getattr(after, "status_code", None)},
            {"status": "Completed", "active devices": 0, "old session still the owner": False, "oauth token active": False, "api key left": False, "code left": False,
             "step-up records left": True, "a used code cannot start or complete again": True, "the owner enrolls again and steps up": 200})
    unbind()
    # R09 five wrong codes lock a recovery; the right code then cannot complete it
    out = bench_json("paris_erp.recovery.set_second_person_secret", kwargs={"reason": f"TEST A2 recovery code 3 {TAG}"})
    code3 = out.get("code") if isinstance(out, dict) else None
    st = bench_json("paris_erp.recovery.start", kwargs={"reason": f"TEST A2 locked recovery attempt {TAG}"})
    rec5 = st.get("recovery") if isinstance(st, dict) else None
    time.sleep(62)
    for i in range(5):
        bench("paris_erp.recovery.complete", kwargs={"recovery": rec5, "second_person_secret": f"wrong{i}" * 6})
    right = bench_out("paris_erp.recovery.complete", kwargs={"recovery": rec5, "second_person_secret": code3})
    R.check("A2_R09_five_wrong_codes_lock_the_recovery", {"status": rstatus(rec5).get("status"), "right code refused": "Locked" in right}, {"status": "Locked", "right code refused": True})
    # R10 every step is a row, sealed by the audit chain
    bench("paris_erp.audit_chain.seal_pending", kwargs={"full": True})
    rows = audit_rows(rule="AC-OWNER-RECOVERY")
    steps = sorted({json.loads(x.get("details") or "{}").get("step", "")[:30] for x in rows if TAG in json.dumps(x) or x.get("reference_name") in (rec, rec2, rec3, rec5)})
    chain = bench_json("paris_erp.audit_chain.verify_day")
    R.check("A2_R10_every_recovery_step_is_a_sealed_row",
            {"started": any(s_.startswith("started") for s_ in steps), "cancelled": any(s_.startswith("cancelled") for s_ in steps), "completed": any(s_.startswith("completed") for s_ in steps),
             "refused": any(s_.startswith("complete refused") for s_ in steps), "chain ok": isinstance(chain, dict) and chain.get("ok"), "unsealed": (chain or {}).get("unsealed") if isinstance(chain, dict) else chain},
            {"started": True, "cancelled": True, "completed": True, "refused": True, "chain ok": True, "unsealed": []})


# ---------------------------------------------------------------------------------------------------------------- D-058 (OD-A2-2): passkeys
class Passkey:
    """A software WebAuthn platform authenticator (ES256): what a phone's passkey does, in Python. flags: UP=0x01, UV=0x04."""

    def __init__(self, origin=URL):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        self.priv = ec.generate_private_key(ec.SECP256R1())
        der = self.priv.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        self.pub = base64.b64encode(der).decode()
        self.kid = hashlib.sha256(der).hexdigest()[:32]
        self.cred = base64.urlsafe_b64encode(os.urandom(16)).rstrip(b"=").decode()
        self.count = 0
        self.origin = origin
        self.rp = urlsplit(origin).hostname

    @staticmethod
    def b64u(b):
        return base64.urlsafe_b64encode(b).rstrip(b"=").decode()

    def auth_data(self, flags=0x05, count=None, rp=None):
        if count is None:
            self.count += 1
            count = self.count
        return hashlib.sha256((rp or self.rp).encode()).digest() + bytes([flags]) + count.to_bytes(4, "big")

    def client_data(self, kind, challenge, origin=None):
        return json.dumps({"type": kind, "challenge": challenge, "origin": origin or self.origin, "crossOrigin": False}).encode()

    def _sig(self, ad, cdj):
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec
        return self.priv.sign(ad + hashlib.sha256(cdj).digest(), ec.ECDSA(hashes.SHA256()))

    def register(self, sess, otp, flags=0x45, origin=None, rp=None, header=None, extra=None, signer=None):
        n = raw_nonce(sess)
        ad = self.auth_data(flags=flags, count=0, rp=rp)
        cdj = self.client_data("webauthn.create", self.b64u(hashlib.sha256(f"paris-register-wa1|{n}".encode()).digest()), origin)
        data = {"otp": otp, "nonce": n, "public_key": self.pub, "credential_id": self.cred, "authenticator_data": self.b64u(ad), "client_data_json": self.b64u(cdj), "label": "A2 passkey"}
        data.update(extra or {})
        url = f"{URL}{M}paris_erp.stepup.register_passkey"
        if signer is not None and header is None:            # a new passkey approved by one the owner already has
            header = signer.sign("POST", url, body_of(data=data)[0], nonce=NonceFrom(sess))
        return send(sess, "POST", url, data=data, header=header)

    def proof(self, method, url, body, nonce, op, flags=0x05, origin=None, rp=None, count=None, kid=None):
        sp = urlsplit(url)
        target = unquote(sp.path) + ("?" + sp.query if sp.query else "")
        kid = kid or self.kid
        ch = self.b64u(hashlib.sha256(f"paris-proof-wa1|{kid}|{nonce}|{op}|{method.upper()}|{target}|{hashlib.sha256(body or b'').hexdigest()}".encode()).digest())
        ad = self.auth_data(flags=flags, count=count, rp=rp)
        cdj = self.client_data("webauthn.get", ch, origin)
        return ".".join(["wa1", kid, nonce, self.b64u(ad), self.b64u(cdj), self.b64u(self._sig(ad, cdj))])


class Device(Passkey):
    """D-062 harness (policy edit): the owner's device is a passkey. Same interface as the retired WebCrypto Device of the older tests: .kid, .sign(method, url, body,
    nonce=...): the nonce is fetched bound to THIS operation (Device.nonce(sess) = "a nonce of that session"); the proof is a wa1 assertion with presence and verification."""

    @staticmethod
    def nonce(sess):
        return NonceFrom(sess)

    def sign(self, method, url, body=b"", nonce=None, ts=None, kid=None):
        op = op_of(method, url, body)
        if isinstance(nonce, NonceFrom):
            nonce = raw_nonce(nonce.sess, op) or f"none{secrets.token_hex(8)}"     # no nonce (e.g. the session was ended): the proof is still sent, and must be refused
        return self.proof(method, url, body, nonce, op, kid=kid)


def challenge_of(r):
    import re as _re
    t = r.text or ""
    n, o = _re.search(r"\[PROOF_NONCE:([A-Za-z0-9_-]+)\]", t), _re.search(r"\[PROOF_OP:([0-9a-f]{32})\]", t)
    return (n.group(1), o.group(1)) if n and o else (None, None)


def pk_send(sess, pk, method, url, json_=None, data=None, **kw):
    """The desk's flow: the request is refused with a nonce bound to this operation; the passkey signs it; the identical request is sent again."""
    r = send(sess, method, url, json_=json_, data=data)
    n, op = challenge_of(r)
    if not n:
        return r, None
    body, _h = body_of(json_, data)
    h = pk.proof(method, url, body, n, op, **kw)
    return send(sess, method, url, json_=json_, data=data, header=h), h


def sec_passkey(secret):
    # the origin the browser shows (CI: the test URL); production sets its HTTPS origin the same way (docs/PARIS_WP3_ROLLBACK.md)
    bench("frappe.installer.update_site_config", args=["paris_webauthn_origin", URL.rstrip("/")])
    bench("paris_erp.stepup.revoke_all_devices", kwargs={"reason": f"TEST A2 passkey start {TAG}"})
    own = login(OWNER)
    bad = {}
    for label, kw in (("no user verification", {"flags": 0x41}), ("no user presence", {"flags": 0x44}), ("wrong origin", {"origin": "https://evil.example"}),
                      ("wrong relying party", {"rp": "evil.example"})):
        bad[label] = tagof(Passkey().register(own, "000000", **kw))        # refused before the code is judged (a wrong code here would show as another tag)
    R.check("A2_P01_a_passkey_without_presence_verification_or_from_another_origin_is_not_registered", {"tags": bad, "devices": len(sql("select name from `tabPARIS Owner Device` where user=%s and status='Active'", [OWNER]))},
            {"tags": {k: "BAD_PAYLOAD" for k in bad}, "devices": 0})
    pk = Passkey()
    reg = pk.register(own, code(secret))
    why("passkey register", reg)
    R.check("A2_P02_the_owner_registers_a_passkey_with_his_code", reg.status_code, 200)
    s = login(OWNER)
    v, _h = pk_send(s, pk, "POST", VERIFY, data={"otp": code(secret)})
    url = f"{URL}/api/resource/User/{VICTIM}"
    body = {"roles": [{"role": "Sales User"}, {"role": "Accounts Manager"}]}
    g, h = pk_send(s, pk, "PUT", url, json_=body)
    ok_roles = roles_of(VICTIM)
    restore_victim()
    R.check("A2_P03_with_his_passkey_the_owner_steps_up_and_grants_a_role", {"verify": v.status_code, "grant": g.status_code, "roles": ok_roles},
            {"verify": 200, "grant": 200, "roles": ["Accounts Manager", "Sales User"]})
    res = {}
    res["the same assertion again (same body)"] = tagof(send(s, "PUT", url, json_=body, header=h))
    res["the same assertion by a copy of the cookie"] = tagof(send(copy_of(s), "PUT", url, json_=body, header=h))
    # an assertion for operation A sent with operation B (a fresh nonce bound to A)
    other_body = {"roles": [{"role": "Sales User"}, {"role": "Accounts Manager"}], "bio": f"A2 operation A {TAG}"}       # a second role grant: refused, asks for a proof
    r = send(s, "PUT", url, json_=other_body)
    n, op = challenge_of(r)
    info(f"A2_P04 operation A: {r.status_code} nonce={bool(n)}")
    hb = pk.proof("PUT", url, json.dumps(other_body).encode(), n, op)
    res["an assertion of another operation"] = tagof(send(s, "PUT", url, json_=body, header=hb))
    # a nonce from the nonce route is not bound to an operation: not accepted for a passkey
    nn = raw_nonce(s)
    res["a nonce not bound to the operation"] = tagof(send(s, "PUT", url, json_=body, header=pk.proof("PUT", url, json.dumps(body).encode(), nn, "0" * 32)))
    for label, kw in (("no user verification", {"flags": 0x01}), ("no user presence", {"flags": 0x04}), ("wrong origin", {"origin": "https://evil.example"}),
                      ("wrong relying party", {"rp": "evil.example"}), ("counter not increased", {"count": 1})):
        r = send(s, "PUT", url, json_=body)
        n, op = challenge_of(r)
        res[label] = tagof(send(s, "PUT", url, json_=body, header=pk.proof("PUT", url, json.dumps(body).encode(), n, op, **kw)))
    other = Passkey()
    r = send(s, "PUT", url, json_=body)
    n, op = challenge_of(r)
    res["another key with the registered key id"] = tagof(send(s, "PUT", url, json_=body, header=other.proof("PUT", url, json.dumps(body).encode(), n, op, kid=pk.kid)))
    d1 = WebCryptoKey()
    res["a v2 (WebCrypto) proof with the passkey's key id"] = tagof(send(s, "PUT", url, json_=body, header=d1.sign("PUT", url, json.dumps(body).encode(), nonce=raw_nonce(s), kid=pk.kid)))
    R.check("A2_P04_a_passkey_assertion_is_single_use_bound_to_one_operation_and_needs_presence_and_verification",
            {"tags": res, "roles": roles_of(VICTIM)}, {"tags": {k: "DEVICE_PROOF_INVALID" for k in res}, "roles": ["Sales User"]})
    unbind()
    passkey_browser(secret)


def passkey_browser(secret):
    """The desk's own client (paris_stepup.js) with Chromium's virtual WebAuthn authenticator (platform, user verification): registers, signs one operation, keeps the cookie alone useless."""
    try:
        from playwright.sync_api import sync_playwright
    except Exception as e:  # noqa: BLE001
        R.not_tested("A2_P05_browser", f"playwright is not available: {e}")
        return
    bench("paris_erp.stepup.revoke_all_devices", kwargs={"reason": f"TEST A2 passkey browser start {TAG}"})
    form = {"doctype": "User", "name": VICTIM, "fieldname": "enabled", "value": "0"}
    SEND = "(a) => frappe.paris_device.passkeySend('POST', '/api/method/' + a[0], $.param(a[1])).then(x => x.status + ' ' + (x.responseText || '').slice(0, 160)).catch(e => 'no assertion: ' + (e && e.name))"
    res, p6 = {}, "not reached"
    try:
        with sync_playwright() as p:
            b = p.chromium.launch()
            ctx = b.new_context()
            ctx.request.post(f"{URL}/api/method/login", form={"usr": OWNER, "pwd": PW})
            page = ctx.new_page()
            cdp = ctx.new_cdp_session(page)
            cdp.send("WebAuthn.enable")
            auth = cdp.send("WebAuthn.addVirtualAuthenticator", {"options": {"protocol": "ctap2", "transport": "internal", "hasResidentKey": True, "hasUserVerification": True,
                                                                           "isUserVerified": True, "automaticPresenceSimulation": True}})["authenticatorId"]
            page.goto(f"{URL}/app/todo", wait_until="domcontentloaded", timeout=120000)
            page.wait_for_function("window.frappe && frappe.session && frappe.session.user && frappe.paris_device", timeout=120000)
            res["passkeys in the page"] = bool(page.evaluate("() => !!(window.PublicKeyCredential && frappe.paris_device.registerPasskey)"))
            reg = page.evaluate("(o) => frappe.paris_device.registerPasskey(o, 'CI passkey').then(r => 'ok:' + r.key_type).catch(e => 'error ' + String(e && (e.message || JSON.stringify(e))).slice(0, 200))",
                                code(secret))
            info(f"A2_P05 register: {reg}")
            res["registered"] = (reg, len(sql("select name from `tabPARIS Owner Device` where user=%s and status='Active' and key_type='webauthn'", [OWNER])))
            v = page.evaluate(SEND, ["paris_erp.stepup.verify", {"otp": code(secret)}])
            a = page.evaluate(SEND, ["frappe.client.set_value", form])
            info(f"A2_P05 verify {v[:120]!r} act {a[:120]!r}")
            res["code + passkey, then the action signed by the passkey"] = (v[:3], a[:3], enabled_of(VICTIM))
            restore_victim()
            creds = cdp.send("WebAuthn.getCredentials", {"authenticatorId": auth}).get("credentials", [])
            res["the authenticator counted the assertions"] = bool(creds) and creds[0].get("signCount", 0) >= 2
            # the cookie of this page, copied, with the step-up window open: refused (no passkey)
            sid = [c_ for c_ in ctx.cookies() if c_["name"] == "sid"][0]["value"]
            t = requests.Session()
            t.cookies.set("sid", sid)
            t.headers["User-Agent"] = page.evaluate("() => navigator.userAgent")
            t.headers["X-Frappe-CSRF-Token"] = page.evaluate("() => frappe.csrf_token")
            tr = t.post(f"{URL}{M}frappe.client.set_value", data=form, timeout=60)
            res["a copy of the cookie"] = (tr.status_code, enabled_of(VICTIM))
            restore_victim()
            # P06 (review C RC-5): before the passkey is asked, the desk shows WHICH operation it will sign; the owner confirms; then it is signed and sent
            page.evaluate("(a) => { window.__p6 = null; frappe.xcall('frappe.client.set_value', a).then(() => { window.__p6 = 'ok'; }).catch(() => { window.__p6 = 'error'; }); }",
                          {"doctype": "User", "name": VICTIM, "fieldname": "enabled", "value": 0})
            try:
                page.wait_for_selector(".modal.show .paris-pending-op", timeout=20000)
                shown = page.evaluate("() => $('.modal.show .paris-pending-op').last().text()")
                page.evaluate("() => $('.modal.show').filter(function () { return $(this).find('.paris-pending-op').length; }).last().find('.btn-modal-primary').trigger('click')")
            except Exception as e:  # noqa: BLE001
                shown = f"no dialog: {str(e)[:80]}"
            for _ in range(20):
                time.sleep(1)
                if enabled_of(VICTIM) == "0":
                    break
            p6 = {"the operation is shown before the passkey": "frappe.client.set_value" in shown and "POST" in shown, "after the owner confirms, it is applied": enabled_of(VICTIM) == "0"}
            info(f"A2_P06 shown {shown[:200]!r}")
            restore_victim()
            # without user verification the platform authenticator does not give an assertion the server accepts
            cdp.send("WebAuthn.setUserVerified", {"authenticatorId": auth, "isUserVerified": False})
            nv = page.evaluate(SEND, ["frappe.client.set_value", form])
            info(f"A2_P05 without user verification: {nv[:160]!r}")
            res["without user verification"] = (nv, enabled_of(VICTIM))
            restore_victim()
            b.close()
    finally:
        bench("paris_erp.stepup.revoke_all_devices", kwargs={"reason": f"TEST A2 passkey browser end {TAG}"})
        restore_victim()
    R.check("A2_P06_the_desk_shows_the_pending_operation_before_the_passkey_signs_it", p6,
            {"the operation is shown before the passkey": True, "after the owner confirms, it is applied": True})
    R.check("A2_P05_browser_the_desk_registers_a_passkey_and_signs_one_operation_with_it", res,
            {"passkeys in the page": True, "registered": ("ok:webauthn", 1), "code + passkey, then the action signed by the passkey": ("200", "200", "0"),
             "the authenticator counted the assertions": True, "a copy of the cookie": (403, "1"), "without user verification": ("no assertion: NotAllowedError", "1")})


# ---------------------------------------------------------------------------------------------------------------- D-058 (OD-A2-3): first device, mandatory binding (flag OFF)
def ftag(r):
    t = (r.text or "") if r is not None else ""
    for tag in ("FIRST_DEVICE_WINDOW", "DEVICE_REQUIRED", "STEP_UP_BAD_CODE"):
        if f"[{tag}" in t:
            return tag
    return tagof(r)


def binding_flag(v):
    """D-065 / D-066 (policy edit of the harness): binding is ON by code; 1 raises it at once (ending an approved lowering), 0 is an emergency request approved by the TEST
    emergency approver's passkey. The site config key is not written any more (it would be an out-of-band change)."""
    if int(v) == 1:
        bench_json("paris_erp.stepup.set_binding_required", kwargs={"value": 1, "reason": f"TEST A2 binding on {TAG}"})
    else:
        EH.lower("binding_off", f"A2 binding off for the pre-D-065 cases {TAG}")


def window_state():
    out = bench_json("paris_erp.stepup.first_device_window_state")
    return bool(isinstance(out, dict) and out.get("open"))


def grant_role(sess, dev=None):
    url, body = f"{URL}/api/resource/User/{VICTIM}", {"roles": [{"role": "Sales User"}, {"role": "Accounts Manager"}]}
    return signed(sess, dev, "PUT", url, json_=body)[0] if dev else send(sess, "PUT", url, json_=body)


def reg_device(sess, dev, otp, label="A2 first device", enrol=None):
    """D-062: a device registration is a passkey registration (policy edit of the harness: register_device of a WebCrypto key is refused since D-062)."""
    extra = {"label": label}
    if enrol:
        extra["enrolment_code"] = enrol
    return dev.register(sess, otp, extra=extra)


def open_window(reason, **kw):
    """Opens a first-device window from the bench; returns (whole output, the one-time enrolment code the bench printed or None)."""
    out = bench_out("paris_erp.stepup.open_first_device_window", kwargs=dict({"reason": reason}, **kw))
    try:
        last = json.loads([x for x in out.strip().splitlines() if x.strip()][-1])
        return out, (last.get("enrolment_code") if isinstance(last, dict) else None)
    except (ValueError, IndexError):
        return out, None


def n_active():
    return len(sql("select name from `tabPARIS Owner Device` where user=%s and status='Active'", [OWNER]))


def sec_binding(secret):
    # policy edit (D-065): old "binding is off by default" -> new: off only under the approved emergency request binding_off this suite runs its pre-D-065 cases under
    # (the default ON is A2_D065_01)
    act = sql("select name from `tabPARIS Emergency Request` where switch='binding_off' and status='Active'")
    R.check("A2_F00_mandatory_binding_is_off_by_default", {"binding": truth(bench("paris_erp.stepup.binding_required")), "an approved binding_off request is active": bool(act)},
            {"binding": "false", "an approved binding_off request is active": True})
    bench("paris_erp.stepup.revoke_all_devices", kwargs={"reason": f"TEST A2 binding start {TAG}"})
    bench("paris_erp.stepup.reset_attempts", args=[OWNER])
    pre = stepped(secret)               # flag OFF, no device: today's code-only step-up, made BEFORE the switch
    since = bench("frappe.utils.now").strip('"')
    try:
        binding_flag(1)
        _sec_binding(secret, pre, since)
    finally:
        binding_flag(0)
        bench("frappe.installer.update_site_config", args=["paris_first_device_window_seconds", 0])
        bench_out("paris_erp.stepup.close_first_device_window", kwargs={"reason": f"TEST A2 binding end {TAG}"})
        bench("paris_erp.stepup.reset_attempts", args=[OWNER])
        unbind()
        restore_victim()


def _sec_binding(secret, pre, since):
    sm2 = CTX["sm2"]
    # F01 the switch and the time before any window: nothing acts without a device, a code is not enough, nothing registers
    s = login(OWNER)
    pk = Passkey()
    res = {"a step-up made before the switch acts": tagof(grant_role(pre)) if pre else "no session", "verify with the right code": ftag(verify(s, code(secret))),
           "register a device with the right code": ftag(reg_device(s, Device(), code(secret))), "register a passkey with the right code": ftag(pk.register(s, code(secret))),
           "devices": n_active(), "roles": roles_of(VICTIM)}
    restore_victim()
    R.check("A2_F01_binding_on_and_no_window_nothing_acts_and_nothing_registers", res,
            {"a step-up made before the switch acts": "STEP_UP_REQUIRED", "verify with the right code": "DEVICE_REQUIRED", "register a device with the right code": "FIRST_DEVICE_WINDOW",
             "register a passkey with the right code": "FIRST_DEVICE_WINDOW", "devices": 0, "roles": ["Sales User"]})
    # F02 the window opens from the bench only
    web = {}
    for who, s_ in (("Administrator", S), ("sm2", sm2), ("owner", login(OWNER))):
        for m in ("open_first_device_window", "close_first_device_window", "set_binding_required"):
            web[f"{who} {m}"] = refused(s_.post(f"{URL}{M}paris_erp.stepup.{m}", data={"reason": "TEST A2 web attempt to open", "value": 0}, timeout=60))
    R.check("A2_F02_no_web_route_opens_the_first_device_window_or_switches_binding", {"refused": web, "open": window_state(), "flag": truth(bench("paris_erp.stepup.binding_required"))},
            {"refused": {k: True for k in web}, "open": False, "flag": "true"})
    # F03 during the window: only the owner, his own session, his code; once; verify still needs the device
    opened, enrol = open_window(f"TEST A2 first device {TAG}")
    own = login(OWNER)
    d1 = Device()
    res = {"opened": window_state(), "open refused while bound": None}
    res["Administrator registers"] = ftag(d1.register(S, code(secret)))
    res["a copy of the owner cookie without a code"] = ftag(reg_device(copy_of(own), Device(), ""))
    res["the owner with a wrong code"] = ftag(reg_device(own, d1, "000000"))
    res["verify during the window"] = ftag(verify(login(OWNER), code(secret)))
    res["still open"] = window_state()
    ok = reg_device(own, d1, code(secret), enrol=enrol)
    why("first device", ok)
    res["the owner registers with his code"] = (ok.status_code, n_active(), window_state())
    res["a second browser, unsigned, with a code"] = ftag(reg_device(login(OWNER), Device(), code(secret)))
    res["open refused while bound"] = "already has" in opened + bench_out("paris_erp.stepup.open_first_device_window", kwargs={"reason": f"TEST A2 second window {TAG}"})
    s1 = login(OWNER)
    v = verify(s1, code(secret), d1)
    res["signed verify and signed grant"] = (v.status_code, grant_role(s1, d1).status_code)
    restore_victim()
    res["the same session unsigned"] = tagof(grant_role(s1))
    res["roles"] = roles_of(VICTIM)
    R.check("A2_F03_the_window_lets_the_owner_alone_register_one_device_with_his_code", res,
            {"opened": True, "open refused while bound": True, "Administrator registers": "ACCESS_OWNER_ONLY", "a copy of the owner cookie without a code": "STEP_UP_BAD_CODE",
             "the owner with a wrong code": "STEP_UP_BAD_CODE", "verify during the window": "DEVICE_REQUIRED", "still open": True,
             "the owner registers with his code": (200, 1, False), "a second browser, unsigned, with a code": "DEVICE_PROOF_REQUIRED",
             "signed verify and signed grant": (200, 200), "the same session unsigned": "DEVICE_PROOF_REQUIRED", "roles": ["Sales User"]})
    # F06 after revoke-all: no device, no window, nothing acts, nothing registers
    s2 = login(OWNER)
    verify(s2, code(secret), d1)
    bench("paris_erp.stepup.revoke_all_devices", kwargs={"reason": f"TEST A2 binding revoke all {TAG}"})
    s3 = login(OWNER)
    alive = s2.get(f"{URL}{M}frappe.auth.get_logged_user", timeout=60)
    res = {"the session the revoked device stepped up is ended": (alive.status_code >= 400, OWNER not in (alive.text or "")),
           "the revoked device signs (a new session)": tagof(signed(s3, d1, "PUT", f"{URL}/api/resource/User/{VICTIM}", json_={"roles": [{"role": "Sales User"}, {"role": "Accounts Manager"}]})[0]),
           "unsigned": tagof(grant_role(s3)), "verify": ftag(verify(login(OWNER), code(secret))), "register": ftag(reg_device(login(OWNER), Device(), code(secret))),
           "open": window_state(), "devices": n_active(), "roles": roles_of(VICTIM)}
    bench_out("paris_erp.stepup.open_first_device_window", kwargs={"reason": f"TEST A2 window then revoke all {TAG}"})
    was = window_state()
    bench("paris_erp.stepup.revoke_all_devices", kwargs={"reason": f"TEST A2 revoke all closes the window {TAG}"})
    res["revoke-all closes an open window"] = (was, window_state())
    restore_victim()
    R.check("A2_F06_after_revoke_all_nothing_acts_until_a_new_window", res,
            {"the session the revoked device stepped up is ended": (True, True), "the revoked device signs (a new session)": "DEVICE_PROOF_INVALID", "unsigned": "STEP_UP_REQUIRED", "verify": "DEVICE_REQUIRED", "register": "FIRST_DEVICE_WINDOW", "open": False,
             "devices": 0, "roles": ["Sales User"], "revoke-all closes an open window": (True, False)})
    # F04 the window closes by itself (CI shortens 15 minutes to 20 seconds; the key can only shorten)
    bench("frappe.installer.update_site_config", args=["paris_first_device_window_seconds", 20])
    bench_out("paris_erp.stepup.open_first_device_window", kwargs={"reason": f"TEST A2 expiring window {TAG}"})
    time.sleep(25)
    res = {"open": window_state(), "register": ftag(reg_device(login(OWNER), Device(), code(secret))), "devices": n_active()}
    bench("frappe.installer.update_site_config", args=["paris_first_device_window_seconds", 99999])
    res["the key cannot lengthen it"] = bench_json("paris_erp.stepup.first_device_window_seconds") == 900
    bench("frappe.installer.update_site_config", args=["paris_first_device_window_seconds", 0])
    R.check("A2_F04_the_window_expires_by_itself_and_lasts_at_most_15_minutes", res, {"open": False, "register": "FIRST_DEVICE_WINDOW", "devices": 0, "the key cannot lengthen it": True})
    # F05 the address is an extra layer only: a window limited to another address refuses even the owner with his code
    bench_out("paris_erp.stepup.open_first_device_window", kwargs={"reason": f"TEST A2 window for one address {TAG}", "ips": ["203.0.113.9"]})
    res = {"register from another address": ftag(reg_device(login(OWNER), Device(), code(secret))), "still open": window_state(), "devices": n_active()}
    bench_out("paris_erp.stepup.close_first_device_window", kwargs={"reason": f"TEST A2 close {TAG}"})
    res["closed"] = not window_state()
    R.check("A2_F05_an_address_limit_is_an_extra_layer_not_the_protection", res,
            {"register from another address": "FIRST_DEVICE_WINDOW", "still open": True, "devices": 0, "closed": True})
    # F07 two registrations racing in one window: exactly one device
    _o, enrol7 = open_window(f"TEST A2 racing window {TAG}")
    a, b_ = login(OWNER), login(OWNER)
    ca, cb = code(secret), code(secret)
    out = {}
    t1 = threading.Thread(target=lambda: out.update(a=reg_device(a, Device(), ca, "A2 race a", enrol=enrol7).status_code))
    t2 = threading.Thread(target=lambda: out.update(b=reg_device(b_, Device(), cb, "A2 race b", enrol=enrol7).status_code))
    t1.start(); t2.start(); t1.join(); t2.join()  # noqa: E702
    R.check("A2_F07_two_registrations_racing_in_one_window_make_one_device", {"winners": sorted([out.get("a"), out.get("b")]).count(200), "devices": n_active(), "open": window_state()},
            {"winners": 1, "devices": 1, "open": False})
    # F08 every window step is a sealed row
    bench("paris_erp.audit_chain.seal_pending", kwargs={"full": True})
    rows = [x for x in audit_rows(event="first_device_window") if (x.get("creation") or "") >= since]
    steps = {str(x.get("reason") or "").split(":")[0] for x in rows}
    refusals = [x for x in rows_since(since, event="stepup_refused") if "first_device_window" in str(x.get("details") or "")]
    R.check("A2_F08_every_window_step_is_a_sealed_row",
            {"opened": "first-device window opened" in steps, "consumed": "first-device window used" in steps, "closed": "first-device window closed" in steps,
             "refusals logged": bool(refusals), "unsealed": [x["name"] for x in rows if not x.get("row_hash")]},
            {"opened": True, "consumed": True, "closed": True, "refusals logged": True, "unsealed": []})


# ---------------------------------------------------------------------------------------------------------------- D-058 (OD-A2-4): screen code in form definitions
def sec_screen(secret):
    sm2 = CTX["sm2"]
    ps = lambda prop, val, field="description": {"doctype": "Property Setter", "doctype_or_field": "DocField", "doc_type": "ToDo", "field_name": field, "property": prop,  # noqa: E731
                                                 "property_type": "Data", "value": val}
    cf = lambda n, **kw: dict({"doctype": "Custom Field", "dt": "ToDo", "fieldname": f"a2_{n}_{TAG}", "label": f"A2 {n}", "fieldtype": "Data"}, **kw)  # noqa: E731

    def n_code():
        return len(sql("select name from `tabProperty Setter` where doc_type='ToDo' and (value like 'eval:%%' or value like 'fn:%%' or value like '%%<%%')")) + \
            len(sql("select name from `tabCustom Field` where dt='ToDo' and fieldname like %s", [f"a2_%_{TAG}"]))
    res = {}
    before = n_code()
    for who, s_ in (("sm2", sm2), ("Administrator", S)):
        routes = {
            "REST PS depends_on eval": lambda: s_.post(f"{URL}/api/resource/Property Setter", json=ps("depends_on", "eval:frappe.xcall('frappe.client.set_value')"), timeout=60),
            "REST PS mandatory_depends_on fn": lambda: s_.post(f"{URL}/api/resource/Property Setter", json=ps("mandatory_depends_on", "fn:x"), timeout=60),
            "REST PS description HTML": lambda: s_.post(f"{URL}/api/resource/Property Setter", json=ps("description", "<img src=x onerror=alert(1)>"), timeout=60),
            "v2 PS depends_on eval": lambda: s_.post(f"{URL}/api/v2/document/Property Setter", json=ps("read_only_depends_on", "eval:1"), timeout=60),
            "client.insert PS": lambda: s_.post(f"{URL}{M}frappe.client.insert", data={"doc": json.dumps(ps("collapsible_depends_on", "eval:1"))}, timeout=60),
            "client.insert_many PS": lambda: s_.post(f"{URL}{M}frappe.client.insert_many", data={"docs": json.dumps([ps("depends_on", "eval:2")])}, timeout=60),
            "savedocs PS": lambda: s_.post(f"{URL}{M}frappe.desk.form.save.savedocs", data={"doc": json.dumps(dict(ps("depends_on", "eval:3"), __islocal=1, name=f"new-ps-{TAG}")), "action": "Save"}, timeout=60),
            "REST Custom Field eval": lambda: s_.post(f"{URL}/api/resource/Custom Field", json=cf("ev" + who[:2], depends_on="eval:1"), timeout=60),
            "REST Custom Field HTML": lambda: s_.post(f"{URL}/api/resource/Custom Field", json=cf("ht" + who[:2], fieldtype="HTML", options="<script>1</script>"), timeout=60),
            "REST DocType with an eval field": lambda: s_.post(f"{URL}/api/resource/DocType", json={"doctype": "DocType", "name": f"A2 Screen {TAG} {who[:2]}", "module": "Custom", "custom": 1,
                                                                                                   "fields": [{"fieldname": "a", "fieldtype": "Data", "label": "A", "depends_on": "eval:1"}],
                                                                                                   "permissions": [{"role": "System Manager", "read": 1}]}, timeout=60),
        }
        for k, f in routes.items():
            r = f()
            res[f"{who} {k}"] = refused(r)
            why(f"screen {who} {k}", r)
    # bulk edit: a harmless Property Setter made by sm2 (allowed, audit only), then changed to code through bulk_update
    plain = sm2.post(f"{URL}/api/resource/Property Setter", json=ps("description", f"A2 plain {TAG}"), timeout=60)
    pn = (plain.json().get("data") or {}).get("name") if plain.status_code < 400 else None
    if pn:
        sm2.post(f"{URL}{M}frappe.desk.doctype.bulk_update.bulk_update.submit_cancel_or_update_docs",
                 data={"doctype": "Property Setter", "action": "update", "docnames": json.dumps([pn]), "data": json.dumps({"value": "<b onclick=x>x</b>"})}, timeout=60)
        time.sleep(2)
        res["sm2 bulk edit turns a plain property setter into HTML"] = "<" not in str((sql("select value from `tabProperty Setter` where name=%s", [pn]) or [{}])[0].get("value"))
        sql("delete from `tabProperty Setter` where name=%s", [pn])
    after = n_code()
    R.check("A2_E04_screen_code_in_form_definitions_is_refused_to_non_owners_on_every_route", {"refused": res, "code rows made": after - before},
            {"refused": {k: True for k in res}, "code rows made": 0})
    R.not_tested("A2_E04_data_import", "the Data Import tool was not driven (it inserts each row as a document, which runs the same document guard as every route above)")
    ok_plain = sm2.post(f"{URL}/api/resource/Property Setter", json=ps("depends_on", "status"), timeout=60)
    own = stepped(secret)
    ok_owner = own.post(f"{URL}/api/resource/Property Setter", json=ps("depends_on", "eval:doc.status=='Open'"), timeout=60) if own else None
    sql("delete from `tabProperty Setter` where doc_type='ToDo' and field_name='description' and property in ('depends_on','description')")
    bench("frappe.clear_cache", kwargs={"doctype": "ToDo"})
    R.check("A2_E04b_controls_a_plain_fieldname_condition_stays_free_and_the_owner_with_a_code_may_add_code",
            {"sm2 plain depends_on": ok_plain.status_code, "owner eval": getattr(ok_owner, "status_code", None)}, {"sm2 plain depends_on": 200, "owner eval": 200})


# ---------------------------------------------------------------------------------------------------------------- low items
def sec_low(secret):
    own = login(OWNER)
    out = []

    def guess(i):
        r = own.post(VERIFY, data={"otp": f"{(i * 7919) % 1000000:06d}"}, timeout=60)
        out.append("BAD" if "STEP_UP_BAD_CODE" in (r.text or "") else "LOCKED" if "STEP_UP_LOCKED" in (r.text or "") else f"http{r.status_code}")
    th = [threading.Thread(target=guess, args=(i + 1,)) for i in range(24)]
    [t.start() for t in th]
    [t.join() for t in th]
    other = login(OWNER)
    v = other.post(VERIFY, data={"otp": code(secret)}, timeout=60)
    R.check("A2_J01_one_session_cannot_reach_the_owner_s_lock_his_other_session_still_verifies", {"judged": out.count("BAD") <= 4, "other session": v.status_code}, {"judged": True, "other session": 200})
    bench("paris_erp.stepup.reset_attempts", args=[OWNER])
    lt = bench_json("paris_erp.access_control.list_tokens")
    ls = bench_json("paris_erp.access_control.list_scripts")
    web = {m: refused(S.post(f"{URL}{M}paris_erp.access_control.{m}", timeout=60)) for m in ("list_tokens", "list_scripts")}
    R.check("A2_J02_J03_bench_reports_of_tokens_and_scripts_exist_and_are_not_web_routes",
            {"tokens report": isinstance(lt, dict) and "oauth_bearer_tokens" in lt, "scripts report": isinstance(ls, list), "web": web},
            {"tokens report": True, "scripts report": True, "web": {"list_tokens": True, "list_scripts": True}})
    r = CTX["sm2"].post(f"{URL}/api/resource/Property Setter", json={"doctype": "Property Setter", "doctype_or_field": "DocField", "doc_type": "PARIS Owner Device", "field_name": "status",
                                                                     "property": "description", "property_type": "Data", "value": f"A2 {TAG}"}, timeout=60)
    R.check("A2_J04_a_property_setter_on_the_owner_device_doctype_is_the_owner_s", tagof(r), "ACCESS_OWNER_ONLY")


# ---------------------------------------------------------------------------------------------------------------- RA-5
def sec_ra5(secret):
    dev = bind(secret)
    if not dev:
        R.check("A2_G00_device", False, True)
        return
    own = login(OWNER)
    verify(own, code(secret), dev)
    thief = copy_of(own)
    names = [x["name"] for x in sql("select name from tabUser where name like %s", ["rpb%"])][:1] or [VICTIM]
    r = thief.post(f"{URL}{M}frappe.desk.doctype.bulk_update.bulk_update.submit_cancel_or_update_docs",
                   data={"doctype": "User", "action": "update", "docnames": json.dumps([VICTIM] * 20), "data": json.dumps({"enabled": 0})}, timeout=60)
    time.sleep(3)
    R.check("A2_G01_a_copy_of_the_cookie_cannot_start_an_owner_bulk_job_without_the_device", {"tag": tagof(r), "victim enabled": enabled_of(VICTIM)},
            {"tag": "DEVICE_PROOF_REQUIRED", "victim enabled": "1"})
    restore_victim()
    sid = own.cookies.get("sid")
    rec = {"user": OWNER, "method": "paris.test.job", "sid": sid, "kid": None, "secret_fp": bench("paris_erp.jobproof._secret_fp", args=[OWNER]).strip('"'), "until": time.time() + 100}
    ev = bench_json("paris_erp.jobproof.evaluate", args=[rec, "paris.test.job", OWNER])
    R.check("A2_G02_a_code_only_job_proof_is_not_honoured_once_the_owner_has_a_device", ev[0] if isinstance(ev, list) else ev, False)
    del names
    unbind()


# ---------------------------------------------------------------------------------------------------------------- Review C RC-1 (NF-3 / OD-A2-4): HTML in data the desk renders
def pi_payload(label):
    return f"<img src=x onerror=\"window.__pi=(window.__pi||[]).concat(['{label}'])\">"


def sec_inert(secret):
    sm2 = CTX["sm2"]
    # X01 Translation is the owner's (owner + code + device when bound), whatever the text
    tr = {}
    for lab, txt in (("plain", "A2 plain text"), ("html", pi_payload("tr-html")), ("json-quoted html", json.dumps(pi_payload("tr-json")))):
        tr[lab] = tagof(sm2.post(f"{URL}/api/resource/Translation", json={"language": "en", "source_text": f"A2 source {lab} {TAG}", "translated_text": txt}, timeout=60))
    made_by_sm2 = len(sql("select name from tabTranslation where source_text like %s and owner=%s", [f"A2 source % {TAG}", SM2]))
    own = stepped(secret)
    ro = own.post(f"{URL}/api/resource/Translation", json={"language": "en", "source_text": f"A2 owner source {TAG}", "translated_text": "A2 owner text"}, timeout=60) if own else None
    sql("delete from tabTranslation where source_text like %s", [f"A2 % {TAG}"])
    R.check("A2_X01_only_the_owner_with_his_code_writes_a_translation", {"sm2": tr, "rows made by sm2": made_by_sm2, "owner with a code": getattr(ro, "status_code", None)},
            {"sm2": {k: "ACCESS_OWNER_ONLY" for k in tr}, "rows made by sm2": 0, "owner with a code": 200})
    # X02 HTML wrapped in a JSON string (Frappe's sanitize_html returns valid JSON unchanged) is cleaned in every ordinary text field, for every writer
    todo = S.post(f"{URL}/api/resource/ToDo", json={"description": f"A2 owner todo {TAG}", "allocated_to": OWNER}, timeout=60).json().get("data", {}).get("name")
    stored = {}
    r = sm2.post(f"{URL}/api/resource/ToDo", json={"description": json.dumps(pi_payload("todo-json")), "allocated_to": OWNER}, timeout=60)
    sm2_todo = (r.json().get("data") or {}).get("name") if r.status_code < 400 else None
    stored["ToDo description (Text Editor) by sm2"] = (sql("select description from tabToDo where name=%s", [sm2_todo]) or [{}])[0].get("description") if sm2_todo else tagof(r)
    c = sm2.post(f"{URL}{M}frappe.desk.form.utils.add_comment", data={"reference_doctype": "ToDo", "reference_name": todo, "content": json.dumps(pi_payload("comment-json")),
                                                                    "comment_email": SM2, "comment_by": "sm2"}, timeout=60)
    cname = (c.json().get("message") or {}).get("name") if c.status_code < 400 else None
    stored["Comment content (HTML Editor) by sm2"] = (sql("select content from tabComment where name=%s", [cname]) or [{}])[0].get("content") if cname else tagof(c)
    lab = sm2.post(f"{URL}/api/resource/Note", json={"title": json.dumps(pi_payload("note-title")), "public": 1, "content": json.dumps(pi_payload("note-json"))}, timeout=60)
    note = (lab.json().get("data") or {}).get("name") if lab.status_code < 400 else None
    stored["Note title and content by sm2"] = str(sql("select title, content from tabNote where name=%s", [note])) if note else tagof(lab)
    info(f"A2_X02 stored: {json.dumps(stored)[:600]}")
    R.check("A2_X02_html_inside_a_json_string_is_cleaned_like_any_other_html", {k: ("onerror" in str(v)) for k, v in stored.items()}, {k: False for k in stored})
    CTX["inert"] = {"todo": todo, "sm2_todo": sm2_todo, "note": note}
    # X03 every CODE_INERT doctype a non-owner can write, written with HTML in each of its code / HTML / markdown fields, then loaded in the owner's desk
    _inert_browser(secret)
    # X04 Data Import: the import inserts each row as a document of the importing user (sm2): the same rules
    _inert_import()


INERT_SKIP = {"System Console", "Recorder", "RQ Job", "Permission Inspector", "System Health Report"}       # closed / virtual / no stored rows (NF-1 covers them)


def _inert_browser(secret):
    sm2 = CTX["sm2"]
    inert = bench_json("paris_erp.access_registry.code_inert_list")
    if not isinstance(inert, list):
        inert = []
        R.check("A2_X03_census_lists_the_inert_doctypes", "no list", "a list")
    written, refused_, nothing = {}, {}, []
    originals = []
    for dt in inert:
        if dt in INERT_SKIP:
            continue
        fields = sql("select fieldname, fieldtype from tabDocField where parent=%s and (fieldtype in ('Code', 'HTML Editor', 'Markdown Editor', 'Text Editor', 'Long Text', 'Small Text') "
                     "or ignore_xss_filter=1) union select fieldname, fieldtype from `tabCustom Field` where dt=%s and ignore_xss_filter=1", [dt, dt])
        single = bool((sql("select issingle from tabDocType where name=%s", [dt]) or [{}])[0].get("issingle"))
        name = dt if single else (sql(f"select name from `tab{dt}` order by creation desc limit 1") or [{}])[0].get("name") if fields else None
        vals = {f["fieldname"]: (json.dumps(pi_payload(f"{dt}.{f['fieldname']}")) if f["fieldtype"] == "Code" else pi_payload(f"{dt}.{f['fieldname']}")) for f in fields}
        if fields and not name:
            # no record on this site: sm2 tries to make one with only these fields (a doctype with mandatory fields refuses; that refusal is recorded)
            r = sm2.post(f"{URL}{M}frappe.client.insert", data={"doc": json.dumps(dict(vals, doctype=dt))}, timeout=60)
            if r.status_code < 400:
                name = (r.json().get("message") or {}).get("name")
                written[dt] = name
                originals.append((dt, name, None, single))
            else:
                refused_[dt] = "insert " + tagof(r)
            continue
        if not fields:
            nothing.append(dt)
            continue
        before = sql(f"select {', '.join('`' + f['fieldname'] + '`' for f in fields)} from `tab{dt}` where name=%s", [name]) if not single else []
        r = sm2.post(f"{URL}{M}frappe.client.set_value", data={"doctype": dt, "name": name, "fieldname": json.dumps(vals)}, timeout=60)
        if r.status_code < 400:
            written[dt] = name
            originals.append((dt, name, before[0] if before else None, single))
        else:
            refused_[dt] = tagof(r)
    info(f"A2_X03 written by sm2: {written}")
    info(f"A2_X03 refused to sm2: {refused_}")
    info(f"A2_X03 no code / HTML / long-text field: {nothing}")
    ran = {}
    try:
        from playwright.sync_api import sync_playwright
    except Exception as e:  # noqa: BLE001
        R.not_tested("A2_X03_browser", f"playwright is not available: {e}")
        return
    try:
        with sync_playwright() as p:
            b = p.chromium.launch()
            ctx = b.new_context()
            ctx.request.post(f"{URL}/api/method/login", form={"usr": OWNER, "pwd": PW})
            page = ctx.new_page()
            own_ = stepped(secret)
            del own_
            pages = ["/app", "/app/todo", f"/app/todo/{CTX['inert'].get('todo')}", f"/app/todo/{CTX['inert'].get('sm2_todo')}", "/app/note",
                     f"/app/note/{CTX['inert'].get('note')}"]
            for dt, name in written.items():
                slug = dt.lower().replace(" ", "-")
                pages += [f"/app/{slug}", f"/app/{slug}/{name}" if dt != name else f"/app/{slug}"]
            for path in pages:
                try:
                    page.goto(f"{URL}{path}", wait_until="domcontentloaded", timeout=60000)
                    page.wait_for_function("window.frappe && frappe.session && frappe.session.user", timeout=60000)
                    time.sleep(3)
                    got = page.evaluate("() => window.__pi || []")
                except Exception as e:  # noqa: BLE001
                    got = [f"page error {str(e)[:60]}"]
                if got and not str(got[0]).startswith("page error"):
                    ran[path] = got
            b.close()
    finally:
        for dt, name, before, single in originals:
            if before is None and not single and name:
                bench("frappe.delete_doc", args=[dt, name], kwargs={"force": 1, "ignore_permissions": 1})
            if before:
                for k, v in before.items():
                    bench("frappe.db.set_value", args=[dt, name, k, v])
        bench("frappe.clear_cache")
    R.check("A2_X03_html_written_by_a_non_owner_into_any_inert_doctype_does_not_run_in_the_owner_s_desk",
            {"pages where a script ran": ran, "doctypes written by sm2": len(written)}, {"pages where a script ran": {}, "doctypes written by sm2": len(written)})
    CTX["inert_written"] = written


def _inert_import():
    sm2 = CTX["sm2"]

    def upload(name, text):
        r = sm2.post(f"{URL}{M}upload_file", files={"file": (name, text.encode(), "text/csv")}, data={"is_private": 1, "folder": "Home"}, timeout=120)
        return (r.json().get("message") or {}).get("file_url") if r.status_code < 400 else None

    def run_import(doctype, text, label):
        url = upload(f"a2_{label}_{TAG}.csv", text)
        if not url:
            return "upload refused"
        r = sm2.post(f"{URL}/api/resource/Data Import", json={"doctype": "Data Import", "reference_doctype": doctype, "import_type": "Insert New Records", "import_file": url,
                                                             "mute_emails": 1}, timeout=120)
        if r.status_code >= 400:
            info(f"A2_X04 {label}: Data Import refused {r.status_code} {(r.text or '')[:300]}")
            return f"Data Import refused {tagof(r)}"
        di = r.json()["data"]["name"]
        st = sm2.post(f"{URL}{M}frappe.core.doctype.data_import.data_import.form_start_import", data={"data_import": di}, timeout=120)
        if st.status_code >= 400:
            return f"start refused {tagof(st)}"
        status = None
        for _ in range(30):
            time.sleep(4)
            status = (S.get(f"{URL}/api/resource/Data Import/{di}", timeout=60).json().get("data") or {}).get("status")
            if status not in (None, "", "Pending"):
                break
        return status

    # Frappe itself refuses import for doctypes without "Allow Import" (Report, ToDo) and without the import permission; to reach the PARIS rules the actor gets the
    # import permission on the three importable doctypes used here (Custom DocPerm by SQL, removed after)
    for dt in ("Translation", "Web Page", "Customer"):
        name = f"a2imp-{TAG}-{dt}".replace(" ", "-")
        sql("insert into `tabCustom DocPerm` (name, creation, modified, modified_by, owner, docstatus, idx, parent, role, permlevel, `read`, `write`, `create`, `delete`, `import`, "
            "`share`, `export`, `report`) values (%s, now(), now(), 'Administrator', 'Administrator', 0, 0, %s, 'System Manager', 0, 1, 1, 1, 1, 1, 1, 1, 1)", [name, dt])
        GRANTED.append((name, dt))
        bench("frappe.clear_cache", kwargs={"doctype": dt})
    q = json.dumps(pi_payload("import-json")).replace('"', '""')
    try:
        res = {"Translation": run_import("Translation", f'Language,Source Text,Translated Text\nen,A2 import {TAG},"{q}"\n', "tr"),
               "Web Page with a script": run_import("Web Page", f'Title,Route,Published,Content Type,Main Section HTML\nA2 import page {TAG},a2-import-{TAG.lower()},1,HTML,'
                                                               f'"{pi_payload("webpage").replace(chr(34), chr(34) * 2)}"\n', "page"),
               "Customer with HTML in a JSON string": run_import("Customer", f'Customer Name,Customer Type,Customer Details\nA2 import customer {TAG},Company,"{q}"\n', "cust")}
    finally:
        ungrant_all()
    made = {"Translation": len(sql("select name from tabTranslation where source_text=%s", [f"A2 import {TAG}"])),
            "Web Page": len(sql("select name from `tabWeb Page` where title=%s", [f"A2 import page {TAG}"])),
            "Customer with a live onerror": len(sql("select name from tabCustomer where customer_name=%s and customer_details like %s", [f"A2 import customer {TAG}", "%onerror%"])),
            "Customer imported": len(sql("select name from tabCustomer where customer_name=%s", [f"A2 import customer {TAG}"]))}
    info(f"A2_X04 imports by sm2: {res}; rows: {made}")
    R.check("A2_X04_data_import_by_a_non_owner_cannot_insert_owner_only_or_live_html_rows", made,
            {"Translation": 0, "Web Page": 0, "Customer with a live onerror": 0, "Customer imported": 1})


# ---------------------------------------------------------------------------------------------------------------- Review C RC-2 (RA-15): every ERPNext / Frappe method that returns a cost
def _has_rate(text, rate):
    import re as _re
    return any(abs(float(x) - rate) < 0.006 for x in _re.findall(r"-?\d+(?:\.\d+)?", text or "") if len(x) < 18)


def sec_cost2(secret):
    comp = first("Company")
    wh = first("Warehouse", f"where is_group=0 and company='{comp}'")
    ic, rate, qty = f"A2-COST-{TAG}", 77.77, 5
    grp = first("Item Group", "where is_group=0") or "All Item Groups"
    S.post(f"{URL}/api/resource/Item", json={"item_code": ic, "item_name": ic, "item_group": grp, "stock_uom": "Nos", "is_stock_item": 1}, timeout=120)
    se = S.post(f"{URL}/api/resource/Stock Entry", json={"stock_entry_type": "Material Receipt", "company": comp, "docstatus": 1,
                                                          "items": [{"item_code": ic, "qty": qty, "basic_rate": rate, "t_warehouse": wh, "uom": "Nos", "conversion_factor": 1}]}, timeout=180)
    sen = (se.json().get("data") or {}).get("name") if se.status_code < 400 else None
    info(f"A2 cost probe: receipt {se.status_code} {sen}; warehouse {wh}")
    if not sen:
        R.not_tested("A2_I07_cost_methods", f"the probe receipt failed: {(se.text or '')[:200]}")
        return
    today = date.today().isoformat()
    inc = json.dumps({"item_code": ic, "warehouse": wh, "posting_date": today, "posting_time": "23:59:00", "qty": -1, "voucher_type": "Sales Invoice", "voucher_no": "A2-X", "company": comp})
    calls = {
        "get_stock_balance with_valuation_rate": ("erpnext.stock.utils.get_stock_balance", {"item_code": ic, "warehouse": wh, "with_valuation_rate": 1}),
        "get_incoming_rate": ("erpnext.stock.utils.get_incoming_rate", {"args": inc}),
        "get_last_purchase_rate": ("erpnext.buying.doctype.purchase_order.purchase_order.get_last_purchase_rate", {"item_code": ic, "conversion_rate": 1}),
        "show_stock_ledger_preview": ("erpnext.controllers.stock_controller.show_stock_ledger_preview", {"company": comp, "doctype": "Stock Entry", "docname": sen}),
        "quick_stock_balance": ("erpnext.stock.doctype.quick_stock_balance.quick_stock_balance.get_stock_item_details", {"warehouse": wh, "date": today, "item": ic}),
        "item_dashboard.get_data": ("erpnext.stock.dashboard.item_dashboard.get_data", {"item_code": ic, "warehouse": wh}),
        "stock entry get_warehouse_details": ("erpnext.stock.doctype.stock_entry.stock_entry.get_warehouse_details",
                                              {"args": json.dumps({"item_code": ic, "warehouse": wh, "posting_date": today, "posting_time": "23:59:00", "qty": -1, "company": comp})}),
        "chart warehouse_wise_stock_value": ("erpnext.stock.dashboard_chart_source.warehouse_wise_stock_value.warehouse_wise_stock_value.get", {"filters": json.dumps({"company": comp})}),
        "chart stock_value_by_item_group": ("erpnext.stock.dashboard_chart_source.stock_value_by_item_group.stock_value_by_item_group.get", {"filters": json.dumps({"company": comp})}),
        "stock reco get_stock_balance_for": ("erpnext.stock.doctype.stock_reconciliation.stock_reconciliation.get_stock_balance_for",
                                             {"item_code": ic, "warehouse": wh, "posting_date": today, "posting_time": "23:59:00"}),
        # UPG-1664 (ERPNext 16.64.0): the new valuation breakdown page and the costed secondary item of a BOM (cost_guard.VALUATION_METHODS)
        "valuation steps": ("erpnext.stock.page.valuation_rate_breakdown.valuation_rate_breakdown.get_valuation_steps", {"item_code": ic, "warehouse": wh}),
        "stock value breakdown": ("erpnext.stock.page.valuation_rate_breakdown.valuation_rate_breakdown.get_stock_breakdown", {"item_code": ic, "warehouse": wh, "upto": today}),
        "secondary item valuation": ("erpnext.manufacturing.doctype.bom.bom.get_secondary_item_valuation_rate", {"item_code": ic, "company": comp, "warehouse": wh}),
    }
    value = round(rate * qty, 2)
    res, ctl = {}, {}
    cash, bm = login(CASH), login(BM)
    for label, (meth, data) in calls.items():
        a = S.post(f"{URL}{M}{meth}", data=data, timeout=120)
        ctl[label] = (a.status_code, _has_rate(a.text, rate) or _has_rate(a.text, value))
        for who, s_ in (("cashier", cash), ("branch manager", bm)):
            for form, url in (("v1", f"{URL}{M}{meth}"), ("v2", f"{URL}/api/v2/method/{meth}")):
                r = s_.post(url, data=data, timeout=120)
                res[f"{who} {label} {form}"] = _has_rate(r.text, rate) or _has_rate(r.text, value)
                if res[f"{who} {label} {form}"]:
                    info(f"A2 cost LEAK {who} {label} {form}: {r.status_code} {(r.text or '')[:200]}")
    # the chart route of the desk (Dashboard Chart documents of ERPNext whose source is a stock value source)
    for ch in sql("select name from `tabDashboard Chart` where source in ('Warehouse wise Stock Value', 'Stock Value by Item Group')"):
        for who, s_ in (("cashier", cash), ("branch manager", bm)):
            r = s_.post(f"{URL}{M}frappe.desk.doctype.dashboard_chart.dashboard_chart.get", data={"chart_name": ch["name"], "refresh": 1}, timeout=120)
            res[f"{who} dashboard chart {ch['name']}"] = _has_rate(r.text, value)
    # control: the stock QUANTITY stays readable where it was (get_stock_balance without the valuation)
    q = cash.post(f"{URL}{M}erpnext.stock.utils.get_stock_balance", data={"item_code": ic, "warehouse": wh}, timeout=60)
    info(f"A2 cost controls (Administrator: status, value seen): {ctl}; cashier quantity: {q.status_code} {(q.text or '')[:120]}")
    R.check("A2_I07_control_administrator_reads_the_probe_cost", {k: v[1] for k, v in ctl.items() if k in ("get_stock_balance with_valuation_rate", "get_incoming_rate")},
            {"get_stock_balance with_valuation_rate": True, "get_incoming_rate": True})
    R.check("A2_I08_no_erpnext_method_shows_a_cashier_or_branch_manager_a_purchase_cost_or_stock_value", res, {k: False for k in res})
    cen = bench_json("paris_erp.cost_guard.cost_census")
    R.check("A2_I09_census_every_whitelisted_method_that_touches_a_cost_is_classified", empty_as(cen, {}).get("unclassified") if isinstance(cen, dict) else cen, [])


# ---------------------------------------------------------------------------------------------------------------- Review C RC-4 (OD-A2-3): the first-device enrolment code
def sec_enrol(secret):
    bench("paris_erp.stepup.revoke_all_devices", kwargs={"reason": f"TEST A2 enrol start {TAG}"})
    bench("paris_erp.stepup.reset_attempts", args=[OWNER])
    since = bench("frappe.utils.now").strip('"')
    binding_flag(1)
    try:
        out, enrol = open_window(f"TEST A2 enrolment window {TAG}")
        st = bench_json("paris_erp.stepup.first_device_window_state")
        res = {"the bench printed a one-time enrolment code": bool(enrol) and len(enrol) >= 10, "the window state never shows it": bool(enrol) and enrol not in json.dumps(st)}
        victim_sess = login(OWNER)
        thief = copy_of(victim_sess)
        t1 = Device()
        ph = reg_device(thief, t1, code(secret), "A2 thief")
        res["a copy of the cookie with a phished code, no enrolment code"] = (ftag(ph), n_active())
        wrong = [ftag(reg_device(copy_of(victim_sess), Device(), code(secret), "A2 thief", enrol="WRONG-" + secrets.token_hex(4))) for _ in range(2)]
        res["two wrong enrolment codes"] = wrong
        res["after three failures the window is closed"] = window_state()
        res["the owner with the right enrolment code after that"] = ftag(reg_device(login(OWNER), Device(), code(secret), enrol=enrol))
        R.check("A2_N01_inside_a_window_a_stolen_cookie_and_a_phished_code_cannot_enrol_without_the_bench_s_enrolment_code", res,
                {"the bench printed a one-time enrolment code": True, "the window state never shows it": True,
                 "a copy of the cookie with a phished code, no enrolment code": ("FIRST_DEVICE_WINDOW", 0), "two wrong enrolment codes": ["FIRST_DEVICE_WINDOW"] * 2,
                 "after three failures the window is closed": False, "the owner with the right enrolment code after that": "FIRST_DEVICE_WINDOW"})
        # N02 the owner enrols with the enrolment code; a row warns him at once; the enrolment is visible (state, device list); the code cannot be used again
        _o, enrol2 = open_window(f"TEST A2 enrolment window 2 {TAG}")
        own = login(OWNER)
        d = Device()
        ok = reg_device(own, d, code(secret), "A2 enrolled", enrol=enrol2)
        why("enrol", ok)
        st = bench_json("paris_erp.stepup.first_device_window_state")
        alerts = [x for x in rows_since(since, event="first_device_enrolled") if d.kid in str(x.get("details") or "") + str(x.get("reason") or "")]
        lst = signed(own, d, "POST", f"{URL}{M}paris_erp.stepup.list_devices")[0]
        res = {"registered": (ok.status_code, n_active()), "owner alert row": bool(alerts) and alerts[0].get("sensitivity") == "owner",
               "the window state shows the last enrolment": isinstance(st, dict) and d.kid in json.dumps(st.get("last_enrolment") or {}),
               "the device list marks it enrolled in a window": d.kid in (lst.text or "") and "first_device_window" in (lst.text or ""),
               "the enrolment code a second time": ftag(reg_device(login(OWNER), Device(), code(secret), enrol=enrol2))}
        R.check("A2_N02_the_owner_enrols_with_the_enrolment_code_is_alerted_and_sees_the_enrolment", res,
                {"registered": (200, 1), "owner alert row": True, "the window state shows the last enrolment": True, "the device list marks it enrolled in a window": True,
                 "the enrolment code a second time": "DEVICE_PROOF_REQUIRED"})
        # N03 a passkey enrols the same way (and needs the enrolment code too)
        bench("paris_erp.stepup.revoke_all_devices", kwargs={"reason": f"TEST A2 enrol passkey {TAG}"})
        bench("frappe.installer.update_site_config", args=["paris_webauthn_origin", URL.rstrip("/")])
        _o, enrol3 = open_window(f"TEST A2 enrolment window passkey {TAG}")
        own = login(OWNER)
        no = Passkey().register(own, code(secret))
        yes = Passkey().register(login(OWNER), code(secret), extra={"enrolment_code": enrol3})
        R.check("A2_N03_a_passkey_enrolment_also_needs_the_enrolment_code", {"without": (ftag(no)), "with": yes.status_code, "devices": n_active()},
                {"without": "FIRST_DEVICE_WINDOW", "with": 200, "devices": 1})
    finally:
        binding_flag(0)
        bench_out("paris_erp.stepup.close_first_device_window", kwargs={"reason": f"TEST A2 enrol end {TAG}"})
        bench("paris_erp.stepup.reset_attempts", args=[OWNER])
        unbind()


# ---------------------------------------------------------------------------------------------------------------- D-062 (RC-3, option B): passkeys only; WebCrypto retired
# Owner decision D-062 + coordinator (option B): while the owner has no passkey the opt-in code-only path stays (binding flag OFF); once a passkey exists only a passkey
# proof (wa1, UP + UV, bound to the operation, single use) signs a sensitive action; WebCrypto v2 proofs are refused everywhere; no WebCrypto key is registered; an old
# WebCrypto key is no device. With the binding flag ON: a passkey always (no code-only path). A2_K01 / K02 were written before the decision (22ab2b0); their
# expected results are unchanged.
def legacy_webcrypto_row(key):
    """A WebCrypto device as A2 (before D-062) stored it: written by SQL, since the server no longer registers one."""
    sql("insert into `tabPARIS Owner Device` (name, creation, modified, modified_by, owner, docstatus, idx, kid, user, label, status, registered_at, public_key, key_type, sign_count) "
        "values (%s, now(), now(), 'Administrator', 'Administrator', 0, 0, %s, %s, 'A2 legacy WebCrypto key', 'Active', now(), %s, 'webcrypto', 0)", [key.kid, key.kid, OWNER, key.pub])
    bench("frappe.clear_cache")


def sec_rc3(secret):
    bench("paris_erp.stepup.revoke_all_devices", kwargs={"reason": f"TEST A2 rc3 start {TAG}"})
    own = login(OWNER)
    pk = Device()
    reg = pk.register(own, code(secret))
    wk = WebCryptoKey()
    s = login(OWNER)
    v, _h = pk_send(s, pk, "POST", f"{URL}{M}paris_erp.stepup.register_device", data={"otp": code(secret), "public_key": wk.pub, "label": "A2 webcrypto next to a passkey"})
    info(f"A2_K setup: passkey {reg.status_code}; WebCrypto key registration signed by the passkey {v.status_code} {(v.text or '')[:160]!r}")
    legacy_webcrypto_row(wk)            # as if registered before D-062
    s2 = login(OWNER)
    vv = signed(s2, wk, "POST", VERIFY, data={"otp": code(secret)})[0]
    g = signed(s2, wk, "PUT", f"{URL}/api/resource/User/{VICTIM}", json_={"roles": [{"role": "Sales User"}, {"role": "Accounts Manager"}]})[0]
    res = {"verify signed by the WebCrypto key": tagof(vv), "role grant signed by the WebCrypto key": tagof(g), "roles": roles_of(VICTIM)}
    restore_victim()
    R.check("A2_K01_once_a_passkey_exists_a_webcrypto_key_signs_no_security_action", res,
            {"verify signed by the WebCrypto key": "DEVICE_PROOF_INVALID", "role grant signed by the WebCrypto key": "DEVICE_PROOF_INVALID", "roles": ["Sales User"]})
    R.check("A2_K03_no_webcrypto_key_is_registered_any_more", {"registration (signed by the passkey)": "WEBCRYPTO_RETIRED" in (v.text or ""),
                                                                "devices that count": len(bench_json("paris_erp.stepup.devices", args=[OWNER]) or {})},
            {"registration (signed by the passkey)": True, "devices that count": 1})
    # K02 in the browser: a script in the owner's page tries to act after his step-up
    try:
        from playwright.sync_api import sync_playwright
    except Exception as e:  # noqa: BLE001
        R.not_tested("A2_K02_browser", f"playwright is not available: {e}")
        unbind()
        return
    out = {}
    try:
        with sync_playwright() as p:
            b = p.chromium.launch()
            ctx = b.new_context()
            ctx.request.post(f"{URL}/api/method/login", form={"usr": OWNER, "pwd": PW})
            page = ctx.new_page()
            page.goto(f"{URL}/app/todo", wait_until="domcontentloaded", timeout=120000)
            page.wait_for_function("window.frappe && frappe.session && frappe.session.user && frappe.paris_device", timeout=120000)
            out["page script asks for a browser key"] = page.evaluate("() => frappe.paris_device.request().then(() => 'made').catch(e => 'refused')")
            # the owner's step-up signed by his passkey (Python authenticator, as the desk does with the platform one)
            sp = requests.Session()
            sp.cookies.set("sid", [c_ for c_ in ctx.cookies() if c_["name"] == "sid"][0]["value"])
            sp.headers["User-Agent"] = page.evaluate("() => navigator.userAgent")
            sp.headers["X-Frappe-CSRF-Token"] = page.evaluate("() => frappe.csrf_token")
            vv = signed(sp, pk, "POST", VERIFY, data={"otp": code(secret)})[0]
            act = page.evaluate("(a) => frappe.xcall('frappe.client.set_value', a).then(() => 'ok').catch(() => 'error')",
                                {"doctype": "User", "name": VICTIM, "fieldname": "enabled", "value": 0})
            time.sleep(3)
            out.update({"step-up signed by the passkey": vv.status_code, "page script acts": act, "victim enabled": enabled_of(VICTIM)})
            b.close()
    finally:
        restore_victim()
        unbind()
    info(f"A2_K02: {out}")
    R.check("A2_K02_a_page_script_cannot_sign_a_security_action_silently_once_a_passkey_exists", {k: out.get(k) for k in ("page script acts", "victim enabled")},
            {"page script acts": "error", "victim enabled": "1"})
    R.check("A2_K04_the_desk_makes_no_browser_key_and_signs_nothing_silently", {k: out.get(k) for k in ("page script asks for a browser key", "step-up signed by the passkey")},
            {"page script asks for a browser key": "refused", "step-up signed by the passkey": 200})


def sec_rc3b(secret):
    """D-062 option B and the flag-ON path (option A), each proved."""
    bench("paris_erp.stepup.revoke_all_devices", kwargs={"reason": f"TEST A2 rc3b start {TAG}"})
    bench("paris_erp.stepup.reset_attempts", args=[OWNER])
    # K05 flag OFF: an owner who NEVER had a device keeps the opt-in code-only path; a WebCrypto key is not registered and its v2 proofs are refused
    wk = WebCryptoKey()
    own = login(OWNER)
    r = own.post(f"{URL}{M}paris_erp.stepup.register_device", data={"otp": code(secret), "public_key": wk.pub, "label": "A2 webcrypto"}, timeout=60)
    s = stepped(secret)
    g = grant_role(s) if s else None
    res = {"WebCrypto registration": "WEBCRYPTO_RETIRED" in (r.text or ""), "code-only step-up of an owner who never had a device": bool(s), "role grant": getattr(g, "status_code", None),
           "a v2 proof": tagof(signed(login(OWNER), wk, "POST", VERIFY, data={"otp": code(secret)})[0])}
    restore_victim()
    R.check("A2_K05_flag_off_an_owner_without_any_device_keeps_the_code_only_path_and_webcrypto_is_refused", res,
            {"WebCrypto registration": True, "code-only step-up of an owner who never had a device": True, "role grant": 200, "a v2 proof": "DEVICE_PROOF_INVALID"})
    # K10 (coordinator, D-064 #7): an owner whose ONLY devices were WebCrypto keys does not fall back to code-only: the migrate step retires them and marks him;
    # every sensitive action waits for a passkey enrolled through the first-device path (window + enrolment code); a thief with a phished code cannot enrol
    legacy_webcrypto_row(wk)
    since = bench("frappe.utils.now").strip('"')
    retired = bench_json("paris_erp.stepup.retire_webcrypto_devices")
    s3 = login(OWNER)
    v3 = verify(s3, code(secret))
    g3 = grant_role(s3)
    res = {"retired": wk.kid in json.dumps(retired), "code-only verify": ftag(v3), "role grant": tagof(g3), "roles": roles_of(VICTIM),
           "passkey without a window": ftag(reg_device(login(OWNER), Device(), code(secret), "A2 no window"))}
    _o, enrol = open_window(f"TEST A2 re-enrolment after the retirement {TAG}")
    thief = copy_of(login(OWNER))
    res["a stolen cookie + a phished code, no enrolment code"] = (ftag(reg_device(thief, Device(), code(secret), "A2 thief")), n_active())
    pk = Device()
    res["the owner with the window's enrolment code"] = reg_device(login(OWNER), pk, code(secret), "A2 re-enrolled passkey", enrol=enrol).status_code
    s4 = login(OWNER)
    res["afterwards: code + passkey"] = verify(s4, code(secret), pk).status_code
    res["afterwards: code only (another session)"] = ftag(verify(login(OWNER), code(secret)))
    rows = rows_since(since, rule="AC-FIRST-DEVICE")
    res["rows"] = sorted({(x.get("event"), x.get("sensitivity")) for x in rows if x.get("event") in ("device_enrolment_required", "first_device_enrolled")})
    res["owner notified"] = bool(sql("select name from `tabNotification Log` where for_user=%s and creation >= %s and subject like %s", [OWNER, since, "%retired%"]))
    restore_victim()
    R.check("A2_K10_retired_webcrypto_keys_mean_enrolment_required_through_the_first_device_path", res,
            {"retired": True, "code-only verify": "DEVICE_REQUIRED", "role grant": "STEP_UP_REQUIRED", "roles": ["Sales User"], "passkey without a window": "FIRST_DEVICE_WINDOW",
             "a stolen cookie + a phished code, no enrolment code": ("FIRST_DEVICE_WINDOW", 0), "the owner with the window's enrolment code": 200,
             "afterwards: code + passkey": 200, "afterwards: code only (another session)": "DEVICE_PROOF_REQUIRED",
             "rows": [("device_enrolment_required", "owner"), ("first_device_enrolled", "owner")], "owner notified": True})
    unbind()
    bench_out("paris_erp.stepup.close_first_device_window", kwargs={"reason": f"TEST A2 rc3b re-enrolment end {TAG}"})
    wk2 = WebCryptoKey()
    legacy_webcrypto_row(wk2)
    # K06 flag ON (option A): an old WebCrypto key is no device: no step-up at all until a passkey is enrolled in a window (with the enrolment code)
    binding_flag(1)
    try:
        r1 = verify(login(OWNER), code(secret))
        _o, enrol = open_window(f"TEST A2 rc3b window {TAG}")
        pk = Device()
        reg = reg_device(login(OWNER), pk, code(secret), "A2 passkey flag on", enrol=enrol)
        s2 = login(OWNER)
        code_only = verify(s2, code(secret))
        v2 = verify(s2, code(secret), pk)
        g2 = grant_role(s2, pk)
        res = {"verify with only an old WebCrypto key": ftag(r1), "passkey enrolled in the window": reg.status_code, "code without the passkey": ftag(code_only),
               "code + passkey": v2.status_code, "role grant signed by the passkey": g2.status_code}
        restore_victim()
        R.check("A2_K06_flag_on_a_passkey_always_and_an_old_webcrypto_key_is_no_device", res,
                {"verify with only an old WebCrypto key": "DEVICE_REQUIRED", "passkey enrolled in the window": 200, "code without the passkey": "DEVICE_PROOF_REQUIRED",
                 "code + passkey": 200, "role grant signed by the passkey": 200})
    finally:
        binding_flag(0)
        bench_out("paris_erp.stepup.close_first_device_window", kwargs={"reason": f"TEST A2 rc3b end {TAG}"})
    # K07 the migrate step retires old WebCrypto keys with one row
    out = bench_json("paris_erp.stepup.retire_webcrypto_devices")
    left = sql("select name from `tabPARIS Owner Device` where key_type='webcrypto' and status='Active'")
    R.check("A2_K07_migrate_retires_every_active_webcrypto_key", {"retired": wk2.kid in json.dumps(out), "still active": len(left)}, {"retired": True, "still active": 0})
    unbind()
    sql("delete from `tabDefaultValue` where parent='__default' and defkey='paris_device_enrolment_required'")      # TEST cleanup of K07's mark (the owner never re-enrols here)
    bench("frappe.clear_cache")
    restore_victim()


def sec_routes(secret):
    """D-063 (a)/(b): a sensitive action straight against the server, on every route form: unsigned refused; a fresh passkey assertion for THAT request works once; an
    assertion made for one route / operation does not work on another."""
    dev = bind(secret)
    if not dev:
        R.check("A2_K08_device", False, True)
        return
    own = login(OWNER)
    verify(own, code(secret), dev)
    v_url = f"{URL}/api/resource/User/{VICTIM}"
    routes = {
        "REST v1 PUT": ("PUT", v_url, {"json_": {"enabled": 0}}),
        "REST v2 PATCH": ("PATCH", f"{URL}/api/v2/document/User/{VICTIM}", {"json_": {"enabled": 0}}),
        "/api/method set_value": ("POST", f"{URL}{M}frappe.client.set_value", {"data": {"doctype": "User", "name": VICTIM, "fieldname": "enabled", "value": 0}}),
        "cmd= set_value": ("POST", f"{URL}/", {"data": {"cmd": "frappe.client.set_value", "doctype": "User", "name": VICTIM, "fieldname": "enabled", "value": 0}}),
    }
    res, headers = {}, {}
    for label, (m, u, kw) in routes.items():
        unsigned = send(own, m, u, **kw)
        e1 = enabled_of(VICTIM)
        body, _h = body_of(kw.get("json_"), kw.get("data"))
        h = dev.sign(m, u, body, nonce=NonceFrom(own))
        headers[label] = h
        ok = send(own, m, u, header=h, **kw)
        e2 = enabled_of(VICTIM)
        restore_victim()
        again = send(own, m, u, header=h, **kw)
        e3 = enabled_of(VICTIM)
        restore_victim()
        res[label] = (tagof(unsigned), e1, ok.status_code, e2, tagof(again), e3)
    # savedocs: the desk's form save of the User with a role added
    udoc = S.get(v_url, timeout=60).json().get("data") or {}
    udoc["roles"] = (udoc.get("roles") or []) + [{"doctype": "Has Role", "role": "Accounts Manager", "parentfield": "roles", "parenttype": "User", "parent": VICTIM}]
    sd = f"{URL}{M}frappe.desk.form.save.savedocs"
    form = {"doc": json.dumps(udoc, default=str), "action": "Save"}
    uns = send(own, "POST", sd, data=form)
    r_uns = roles_of(VICTIM)
    hs = dev.sign("POST", sd, body_of(data=form)[0], nonce=NonceFrom(own))
    ok = send(own, "POST", sd, data=form, header=hs)
    r_ok = roles_of(VICTIM)
    restore_victim()
    res["desk savedocs (role added)"] = (tagof(uns), r_uns, ok.status_code, r_ok)
    # transfer: the assertion of one route sent with another route's request
    t = send(own, "PUT", v_url, json_={"enabled": 0}, header=dev.sign("POST", f"{URL}{M}frappe.client.set_value",
                                                                       body_of(data={"doctype": "User", "name": VICTIM, "fieldname": "enabled", "value": 0})[0], nonce=NonceFrom(own)))
    res["an assertion made for /api/method sent with REST PUT"] = (tagof(t), enabled_of(VICTIM))
    restore_victim()
    exp = {k: ("DEVICE_PROOF_REQUIRED", "1", 200, "0", "DEVICE_PROOF_INVALID", "1") for k in routes}
    exp["desk savedocs (role added)"] = ("DEVICE_PROOF_REQUIRED", ["Sales User"], 200, ["Accounts Manager", "Sales User"])
    exp["an assertion made for /api/method sent with REST PUT"] = ("DEVICE_PROOF_INVALID", "1")
    R.check("A2_K08_every_route_needs_a_fresh_passkey_assertion_for_that_request_and_none_transfers", res, exp)
    # D-063 (c): revoking a device ends what it opened: the sessions it stepped up, their nonces and pending proofs, and the key itself
    dev2 = Device()
    s_admin = login(OWNER)
    verify(s_admin, code(secret), dev)
    dev2.register(s_admin, code(secret), extra={"label": "A2 second passkey"}, signer=dev)
    victim_session = login(OWNER)
    verify(victim_session, code(secret), dev)                      # a session stepped up with dev
    pending = raw_nonce(victim_session, op_of("PUT", v_url, json.dumps({"enabled": 0}).encode()))
    s_rev = login(OWNER)
    verify(s_rev, code(secret), dev2)
    rv = signed(s_rev, dev2, "POST", f"{URL}{M}paris_erp.stepup.revoke_device", data={"kid": dev.kid, "otp": code(secret)})[0]
    who = victim_session.get(f"{URL}{M}frappe.auth.get_logged_user", timeout=60)
    late = send(victim_session, "PUT", v_url, json_={"enabled": 0}, header=dev.proof("PUT", v_url, json.dumps({"enabled": 0}).encode(), pending,
                                                                                      op_of("PUT", v_url, json.dumps({"enabled": 0}).encode())))
    fresh = login(OWNER)
    old_key = verify(fresh, code(secret), dev)
    res = {"revoke": rv.status_code, "the session it stepped up still signed in": who.status_code == 200 and (who.json() or {}).get("message") == OWNER,
           "a nonce issued before, with the revoked key": tagof(late), "the revoked key on a new session": tagof(old_key), "victim enabled": enabled_of(VICTIM),
           "the revoking session keeps working": verify(s_rev, code(secret), dev2).status_code}
    restore_victim()
    R.check("A2_K09_revoking_a_device_ends_its_sessions_nonces_proofs_and_key", res,
            {"revoke": 200, "the session it stepped up still signed in": False, "a nonce issued before, with the revoked key": "DEVICE_PROOF_INVALID",
             "the revoked key on a new session": "DEVICE_PROOF_INVALID", "victim enabled": "1", "the revoking session keeps working": 200})
    unbind()


# ---------------------------------------------------------------------------------------------------------------- Review C RC-5 (NF-1): Redis, key by key
REDIS_SCAN = ("local out = {} for _, k in ipairs(redis.call('KEYS', '*')) do local t = redis.call('TYPE', k).ok "
              "if t == 'string' then table.insert(out, k .. '=' .. redis.call('GET', k)) elseif t == 'hash' then for _, v in ipairs(redis.call('HGETALL', k)) do table.insert(out, k .. '=' .. v) end "
              "elseif t == 'list' then for _, v in ipairs(redis.call('LRANGE', k, 0, -1)) do table.insert(out, k .. '=' .. v) end end end return out")


def redis_dump():
    import subprocess
    text = ""
    for svc in ("redis-cache", "redis-queue"):
        cmd = os.environ.get("COMPOSE", "docker compose -f frappe_docker/pwd.yml").split() + ["exec", "-T", svc, "redis-cli", "--raw", "EVAL", REDIS_SCAN, "0"]
        p = subprocess.run(cmd, capture_output=True, timeout=300)
        text += (p.stdout or b"").decode("utf-8", "replace") + (p.stderr or b"").decode("utf-8", "replace")
    return text


def sec_redis(secret):
    bench("paris_erp.stepup.revoke_all_devices", kwargs={"reason": f"TEST A2 redis start {TAG}"})
    dev = bind(secret)
    own = login(OWNER)
    c1 = code(secret)
    v = verify(own, c1, dev)
    hdr_url = f"{URL}/api/resource/User/{VICTIM}"
    body = {"roles": [{"role": "Sales User"}, {"role": "Accounts Manager"}]}
    g, n = signed(own, dev, "PUT", hdr_url, json_=body)
    restore_victim()
    rec = bench_json("paris_erp.recovery.set_second_person_secret", kwargs={"reason": f"TEST A2 redis recovery code {TAG}"})
    rcode = rec.get("code") if isinstance(rec, dict) else None
    secret_ = secret
    time.sleep(2)
    dump = redis_dump()
    sid = own.cookies.get("sid") or "no-sid"
    lines = dump.splitlines()
    found = {"the owner's TOTP secret": secret_ in dump, "the recovery code": bool(rcode) and rcode in dump,
             "the code he typed, as a form value": any(f"otp={c1}" in x or f'"otp": "{c1}"' in x or f"'otp': '{c1}'" in x for x in lines),
             "a device proof header": f"v2.{dev.kid}." in dump if dev else None,
             "the session id outside Frappe's session store and the step-up keys": [x.split("=", 1)[0][:80] for x in lines if sid in x and not any(k in x.split("=", 1)[0] for k in ("session", "paris_stepup_", "paris_nonce_rate", "paris_jobproof", "last_active", "user_"))][:5]}
    info(f"A2_C07 redis: {len(lines)} values scanned; verify {v.status_code} grant {g.status_code}")
    R.check("A2_C07_redis_holds_no_code_secret_recovery_code_or_proof_header", found,
            {"the owner's TOTP secret": False, "the recovery code": False, "the code he typed, as a form value": False, "a device proof header": False,
             "the session id outside Frappe's session store and the step-up keys": []})
    del n
    unbind()


# ---------------------------------------------------------------------------------------------------------------- Review C RC-5 (RA-5): owner jobs end to end (the plan's G02..G05, numbered G03..G06 here)
def stop_workers():
    # pause, not stop: `compose start` would also re-run pwd.yml's configurator (depends_on), which rewrites sites/apps.txt without the runtime-installed paris_erp
    compose("pause", "queue-short", "queue-long")


def start_workers():
    compose("unpause", "queue-short", "queue-long")
    time.sleep(8)


def bulk_disable(sess, dev):
    data = {"doctype": "User", "action": "update", "docnames": json.dumps([VICTIM] * 25), "data": json.dumps({"enabled": 0})}
    return signed(sess, dev, "POST", f"{URL}{M}frappe.desk.doctype.bulk_update.bulk_update.submit_cancel_or_update_docs", data=data)[0]


def wait_victim(state, seconds=60):
    for _ in range(seconds // 2):
        if enabled_of(VICTIM) == state:
            return True
        time.sleep(2)
    return enabled_of(VICTIM) == state


def sec_jobs(secret):
    bench("paris_erp.stepup.revoke_all_devices", kwargs={"reason": f"TEST A2 jobs start {TAG}"})
    dev = bind(secret)
    if not dev:
        R.check("A2_G03_device", False, True)
        return
    res = {}
    # G03 positive control: the device-bound owner's signed bulk job runs
    own = login(OWNER)
    verify(own, code(secret), dev)
    r = bulk_disable(own, dev)
    res["G03 the owner's signed bulk job runs"] = (r.status_code, wait_victim("0"))
    restore_victim()
    # G04 the device is revoked between the enqueue and the run: the job does nothing
    own = login(OWNER)
    verify(own, code(secret), dev)
    stop_workers()
    try:
        r = bulk_disable(own, dev)
        dev2 = Device()
        own2 = login(OWNER)
        verify(own2, code(secret), dev)
        dev2.register(own2, code(secret), extra={"label": "A2 second"}, signer=dev)
        signed(own2, dev2, "POST", f"{URL}{M}paris_erp.stepup.revoke_device", data={"kid": dev.kid, "otp": code(secret)})
    finally:
        start_workers()
    res["G04 device revoked before the job ran"] = (r.status_code, not wait_victim("0", 40))
    restore_victim()
    # G05 the owner logs out between the enqueue and the run
    own = login(OWNER)
    verify(own, code(secret), dev2)
    stop_workers()
    try:
        r = bulk_disable(own, dev2)
        own.post(f"{URL}{M}logout", timeout=60)
    finally:
        start_workers()
    res["G05 the session ended before the job ran"] = (r.status_code, not wait_victim("0", 40))
    restore_victim()
    # G06 the same proof token run twice (bench selftest of the execution check, with a live session)
    own = login(OWNER)
    st = bench_json("paris_erp.jobproof.selftest", args=[own.cookies.get("sid"), OWNER, dev2.kid])
    res["G06 a proof token used a second time"] = (st.get("replay of the same proof") if isinstance(st, dict) else st)
    R.check("A2_G03_G06_owner_jobs_run_only_with_a_live_device_bound_proof_once", res,
            {"G03 the owner's signed bulk job runs": (200, True), "G04 device revoked before the job ran": (200, True), "G05 the session ended before the job ran": (200, True),
             "G06 a proof token used a second time": [True, False]})
    unbind()


# ---------------------------------------------------------------------------------------------------------------- D-062 NEW-A2-1: PARIS Figures Grant through the owner proof path
FG = "PARIS Figures Grant"


def fg_post(sess, user, route="rest", header=None, **extra):
    body = dict({"doctype": FG, "user": user, "reason": f"TEST A2 figures grant for the branch {TAG}"}, **extra)
    if route == "v2":
        return send(sess, "POST", f"{URL}/api/v2/document/{FG}", json_=body, header=header)
    if route == "savedocs":
        return send(sess, "POST", f"{URL}{M}frappe.desk.form.save.savedocs", data={"doc": json.dumps(dict(body, __islocal=1, name=f"new-paris-figures-grant-{secrets.token_hex(3)}")),
                                                                                   "action": "Save"}, header=header)
    return send(sess, "POST", f"{URL}/api/resource/{FG}", json_=body, header=header)


def fg_row(user):
    rows = sql("select name, duration, valid_until, granted_by from `tabPARIS Figures Grant` where name=%s", [user])
    return rows[0] if rows else None


def fg_drop(user):
    sql("delete from `tabPARIS Figures Grant` where name=%s", [user])


def sec_figures(secret):
    # audit (record only) and enforce (refuse) are measured separately: in audit the copy's grant goes through and its row is written (outcome allowed, the
    # copy is the owner's own cookie); in enforce it is refused for want of a code
    cash = CASH
    bench("paris_erp.stepup.revoke_all_devices", kwargs={"reason": f"TEST A2 figures start {TAG}"})
    res = {}
    for mode in ("audit", "enforce"):
        set_mode(mode, f"figures {mode}")
        fg_drop(cash)
        own = login(OWNER)
        copy = copy_of(own)
        tags = {}
        for route in ("rest", "v2", "savedocs"):
            fg_drop(cash)
            r = fg_post(copy, cash, route)
            tags[route] = (tagof(r), bool(fg_row(cash)))
        fg_drop(cash)
        since = bench("frappe.utils.now").strip('"')
        fg_post(copy, cash)
        rows = [x for x in rows_since(since, rule="AC-FIGURES-GRANT")]
        res[mode] = {"copy of the owner cookie, no code": tags, "row outcome": sorted({x.get("outcome") for x in rows})}
        fg_drop(cash)
    set_mode("enforce", "figures end of modes")
    R.check("A2_W01_audit_mode_records_a_codeless_figures_grant_and_enforce_refuses_it", res,
            {"audit": {"copy of the owner cookie, no code": {r: ("ok", True) for r in ("rest", "v2", "savedocs")}, "row outcome": ["allowed"]},
             "enforce": {"copy of the owner cookie, no code": {r: ("STEP_UP_REQUIRED", False) for r in ("rest", "v2", "savedocs")}, "row outcome": ["refused"]}})
    # W02 the owner with his code (no device yet: the opt-in path) grants; with a passkey he needs the passkey for it
    s = stepped(secret)
    ok = fg_post(s, cash, duration="One week") if s else None
    row = fg_row(cash)
    fg_drop(cash)
    dev = bind(secret)
    s2 = login(OWNER)
    verify(s2, code(secret), dev)
    unsigned = fg_post(s2, cash)
    signed_ok = fg_post(s2, cash, header=dev.sign("POST", f"{URL}/api/resource/{FG}", body_of(json_={"doctype": FG, "user": cash, "reason": f"TEST A2 figures grant for the branch {TAG}"})[0],
                                                    nonce=NonceFrom(s2)))
    res = {"owner with his code": getattr(ok, "status_code", None), "duration one week": (row or {}).get("duration"),
           "valid until": str((row or {}).get("valid_until")) == str(date.today() + timedelta(days=7)),
           "bound owner, unsigned": tagof(unsigned), "bound owner, passkey-signed": signed_ok.status_code}
    R.check("A2_W02_the_owner_grants_with_his_proof_and_chooses_the_duration", res,
            {"owner with his code": 200, "duration one week": "One week", "valid until": True, "bound owner, unsigned": "DEVICE_PROOF_REQUIRED", "bound owner, passkey-signed": 200})
    # W03 the alert: an owner row and a notification in his desk; W04 an expired grant opens nothing
    alerts = sql("select name from `tabNotification Log` where for_user=%s and document_type=%s and document_name=%s", [OWNER, FG, cash])
    sql("update `tabPARIS Figures Grant` set valid_until=%s where name=%s", [str(date.today() - timedelta(days=1)), cash])
    expired = truth(bench("paris_erp.blind.has_figures_grant", args=[cash]))
    sql("update `tabPARIS Figures Grant` set valid_until=NULL, duration='No end date' where name=%s", [cash])
    live = truth(bench("paris_erp.blind.has_figures_grant", args=[cash]))
    rows = [x for x in audit_rows(event="figures_grant") if cash in str(x.get("reference_name"))][:1]
    R.check("A2_W03_every_grant_alerts_the_owner_and_an_expired_grant_opens_nothing",
            {"desk notification": bool(alerts), "owner row": bool(rows) and rows[0].get("sensitivity") == "owner", "expired grant": expired, "grant without end": live},
            {"desk notification": True, "owner row": True, "expired grant": "false", "grant without end": "true"})
    fg_drop(cash)
    unbind()


# ---------------------------------------------------------------------------------------------------------------- D-062 NEW-A2-2: automations never run as the owner
def flow_doc(title, actions, automation_user=None, run_as="Automation User", condition=None):
    d = {"doctype": "Automation Flow", "title": f"A2 {title} {TAG} {secrets.token_hex(2)}", "document_type": "ToDo", "enabled": 1, "trigger_type": "Doc Created",
         "run_as": run_as, "condition": condition, "stop_on_error": 0, "actions": [dict({"step_type": "Action", "target": "trigger"}, **a) for a in actions]}
    if automation_user:
        d["automation_user"] = automation_user
    return d


def wait_run(flow, timeout=120):
    t0 = time.time()
    while time.time() - t0 < timeout:
        runs = sql("select name, status, user from `tabAutomation Run` where automation=%s", [flow])
        if [x for x in runs if x["status"] not in ("Running", "Waiting")]:
            return runs
        time.sleep(4)
    return sql("select name, status, user from `tabAutomation Run` where automation=%s", [flow])


def ytag(r):
    t = (r.text or "") if r is not None else ""
    return "AUTOMATION_IDENTITY" if "[AUTOMATION_IDENTITY]" in t else tagof(r)


def sec_automation(secret):
    sm2 = CTX["sm2"]
    bench("paris_erp.stepup.revoke_all_devices", kwargs={"reason": f"TEST A2 automation start {TAG}"})
    plain = f"rpbauto{TAG}@test.paris"
    pu = bench("frappe.client.insert", kwargs={"doc": {"doctype": "User", "email": plain, "first_name": "A2 automation", "send_welcome_email": 0, "new_password": PW,
                                                         "roles": [{"role": "Sales User"}]}})     # bench (logged): the guard refuses a User insert to Administrator in enforce
    info(f"A2_Y automation user {plain}: {str(pu)[:200]!r}")
    grant_action = [{"action_type": "CreateDocument", "params": json.dumps({"doctype": FG, "values": {"user": CASH, "reason": f"TEST A2 made by an automation {TAG}"}})}]
    todo_action = [{"action_type": "CreateDocument", "params": json.dumps({"doctype": "ToDo", "values": {"description": f"A2 automation made this {TAG}"}})}]
    out = {}
    for mode in ("audit", "enforce"):
        set_mode(mode, f"automation {mode}")
        s = stepped(secret)
        tags = {}
        for who, sess in (("sm2", sm2), ("Administrator", S), ("the owner with his code", s)):
            for ident, user in (("the owner", OWNER), ("Administrator", "Administrator"), ("a non-owner System Manager", SM2), ("empty (Frappe: Administrator)", None)):
                r = sess.post(f"{URL}/api/resource/Automation Flow", json=flow_doc("identity", todo_action, automation_user=user), timeout=60) if sess else None
                tags[f"{who} names {ident}"] = ytag(r) if r is not None else "no session"
                if r is not None and r.status_code < 400:
                    sql("update `tabAutomation Flow` set enabled=0 where name=%s", [(r.json().get("data") or {}).get("name")])
            tr = sess.post(f"{URL}/api/resource/Flow Trigger", json={"title": f"A2 trigger {TAG} {secrets.token_hex(2)}", "enabled": 0, "event": "DocType Event", "run_as": OWNER,
                                                                     "target_doctype": "ToDo", "doc_event": "after_insert", "prompt_template": "x"}, timeout=60) if sess else None
            tags[f"{who} Flow Trigger run_as the owner"] = ytag(tr) if tr is not None else "no session"
        out[mode] = tags
    set_mode("enforce", "automation end of modes")
    exp_ident = {}
    for who in ("sm2", "Administrator", "the owner with his code"):
        for ident in ("the owner", "Administrator", "a non-owner System Manager", "empty (Frappe: Administrator)"):
            exp_ident[f"{who} names {ident}"] = "AUTOMATION_IDENTITY"
        exp_ident[f"{who} Flow Trigger run_as the owner"] = "AUTOMATION_IDENTITY"
    R.check("A2_Y01_no_automation_runs_as_the_owner_or_a_never_list_account_in_either_mode", out, {"audit": exp_ident, "enforce": exp_ident})
    # Y02 creator: a non-owner cannot configure an automation (enforce) even with a harmless identity; audit records it
    rec = {}
    for mode in ("audit", "enforce"):
        set_mode(mode, f"automation creator {mode}")
        r = sm2.post(f"{URL}/api/resource/Automation Flow", json=flow_doc("creator", todo_action, automation_user=plain), timeout=60)
        rec[mode] = tagof(r)
        info(f"A2_Y02 {mode}: {r.status_code} {(r.text or '')[:300]!r}")
        if r.status_code < 400:
            sql("update `tabAutomation Flow` set enabled=0 where name=%s", [(r.json().get("data") or {}).get("name")])
    set_mode("enforce", "automation creator end")
    R.check("A2_Y02_only_the_owner_configures_an_automation_audit_records_enforce_refuses", rec, {"audit": "ok", "enforce": "ACCESS_OWNER_ONLY"})
    # Y03 execution identity (D-063 #6, unconditional): a flow run_as "Triggering User" fired by the owner's ordinary request (no code) never runs as the owner, in audit
    # AND enforce: the run is refused before any step (no grant), and the refusal row names the flow, its author and the job. Y04 (sm2's flow, the PoC AF03 shape) the same.
    # A dedicated automation user still works (control).
    for mode in ("audit", "enforce"):
        set_mode(mode, f"automation Y03 {mode}")
        bench("paris_erp.stepup.revoke_all_devices", kwargs={"reason": f"TEST A2 automation Y03 {mode} {TAG}"})
        s = stepped(secret)
        if not s:
            R.check(f"A2_Y03_{mode}_a_job_never_inherits_the_owner_s_powers_and_the_row_names_the_real_author", "the owner could not step up", "the owner steps up")
            continue
        plain_owner = login(OWNER)                                    # his ordinary session, no code: the enqueue carries no proof
        for cid, creator, cname in ((f"A2_Y03_{mode}_the_owner_s_own_flow_run_as_triggering_user_never_runs_as_the_owner", s, OWNER),
                                    (f"A2_Y04_{mode}_sm2_s_flow_run_as_triggering_user_fired_by_the_owner_never_runs_as_the_owner", sm2, SM2)):
            marker = f"A2 fires {secrets.token_hex(3)}"
            fr = creator.post(f"{URL}/api/resource/Automation Flow", json=flow_doc("triggering", grant_action, run_as="Triggering User", condition=f"doc.description == {marker!r}"), timeout=60)
            flow = (fr.json().get("data") or {}).get("name") if fr.status_code < 400 else None
            if not flow:
                info(f"{cid}: flow refused at save {fr.status_code} {(fr.text or '')[:200]!r}")
                R.check(cid, {"saved": tagof(fr)}, {"saved": "ACCESS_OWNER_ONLY"} if cname == SM2 and mode == "enforce" else {"saved": "ok"})
                continue
            fg_drop(CASH)
            since = bench("frappe.utils.now").strip('"')
            plain_owner.post(f"{URL}/api/resource/ToDo", json={"description": marker}, timeout=60)
            time.sleep(25)
            runs = sql("select r.name, r.status, r.user, left(r.error_summary, 60) as error, (select count(*) from `tabAutomation Run Step` x where x.parent = r.name) as steps "
                       "from `tabAutomation Run` r where r.automation=%s", [flow])
            made = bool(fg_row(CASH))
            time.sleep(5)
            rows = [x for x in audit_rows(event="control_change_refused") if (x.get("creation") or "") >= since and "automation run refused" in str(x.get("reason") or "")]
            det = json.loads(rows[0]["details"]) if rows else {}
            author = det.get("real_author") or {}
            sql("update `tabAutomation Flow` set enabled=0 where name=%s", [flow])
            fg_drop(CASH)
            info(f"{cid}: runs {runs} rows {[(x.get('event'), x.get('outcome'), x.get('user'), x.get('reason')) for x in rows][:3]} author {author}")
            as_owner = [x for x in runs if x.get("user") == OWNER]
            R.check(cid, {"every run as the owner was refused before any step": all(x.get("status") == "Failed" and not int(x.get("steps") or 0)
                                                                                     and "[AUTOMATION_IDENTITY]" in str(x.get("error")) for x in as_owner),
                          "a grant made as the owner in the job": made,
                          "refusal row names the flow, its author and the identity": bool(author) and author.get("automation_flow") == flow and author.get("flow_created_by") == cname
                          and author.get("runs_as") == OWNER,
                          "refusal row names the job": "drain" in str(author.get("job_method"))},
                    {"every run as the owner was refused before any step": True, "a grant made as the owner in the job": False, "refusal row names the flow, its author and the identity": True,
                     "refusal row names the job": True})
        m2 = f"A2 plain {secrets.token_hex(3)}"
        sql("delete from tabToDo where description=%s and owner=%s", [f"A2 automation made this {TAG}", plain])
        fp = s.post(f"{URL}/api/resource/Automation Flow", json=flow_doc("plain user", todo_action, automation_user=plain, condition=f"doc.description == {m2!r}"), timeout=60)
        flow2 = (fp.json().get("data") or {}).get("name") if fp.status_code < 400 else None
        plain_owner.post(f"{URL}/api/resource/ToDo", json={"description": m2, "allocated_to": plain}, timeout=60)   # the trigger document must be readable by the automation user (runner: check_permission read)
        runs2 = wait_run(flow2) if flow2 else []
        made2 = bool(sql("select name from tabToDo where description=%s and owner=%s", [f"A2 automation made this {TAG}", plain]))
        sql("update `tabAutomation Flow` set enabled=0 where name=%s", [flow2])
        steps2 = sql("select s.parent, s.step_key, s.status, left(s.detail, 600) as detail, left(s.message, 600) as message, left(s.exception, 600) as exception, right(s.traceback, 1500) as tb from `tabAutomation Run Step` s join `tabAutomation Run` r on r.name = s.parent "
                     "where r.automation=%s", [flow2]) if flow2 else []
        info(f"A2_Y05 {mode}: plain flow {fp.status_code} runs {runs2} steps {steps2}")
        R.check(f"A2_Y05_{mode}_control_a_flow_with_a_dedicated_automation_user_runs", (bool(runs2), made2), (True, True))
    set_mode("enforce", "automation Y03 end")


# ---------------------------------------------------------------------------------------------------------------- review D (D-064): scheduler, PARIS protections, recovery alert / atomicity
PARIS_JOBS = ("paris_erp.audit_chain.seal_pending", "paris_erp.exceptions_report.scheduled_digest", "paris_erp.branch.expire_authorities")


def job_row(method):
    return (sql("select name, method, stopped, frequency, cron_format, last_execution from `tabScheduled Job Type` where method=%s limit 1", [method]) or [{}])[0]


def cost_setters():
    return sql("select doc_type, field_name, value from `tabProperty Setter` where property='permlevel' and module='PARIS ERP' order by doc_type, field_name")


def sec_rd(secret):
    sm2 = CTX["sm2"]
    seal = job_row(PARIS_JOBS[0])
    tags = {}
    # RD-1 a non-owner System Manager (and Administrator, control of the same rule) cannot make, change, stop or remove a job type, nor touch its logs or the queue
    for who, sess in (("sm2", sm2), ("Administrator", S)):
        r = sess.post(f"{URL}/api/resource/Scheduled Job Type", json={"method": "paris_erp.cost_guard.remove_cost_fields", "frequency": "Cron", "cron_format": "* * * * *"}, timeout=60)
        tags[f"{who} creates a job type"] = tagof(r)
        if r.status_code < 400:
            sql("update `tabScheduled Job Type` set stopped=1 where name=%s", [(r.json().get("data") or {}).get("name")])
        for label, body in (("stops the sealer", {"stopped": 1}), ("changes the sealer's method", {"method": "paris_erp.cost_guard.remove_cost_fields"}),
                            ("changes the sealer's cron", {"cron_format": "0 0 1 1 *"}),
                            ("moves the sealer's last run into the future", {"last_execution": "2099-01-01 00:00:00"})):
            r = sess.put(f"{URL}/api/resource/Scheduled Job Type/{seal.get('name')}", json=body, timeout=60)
            tags[f"{who} {label}"] = tagof(r)
        r = sess.delete(f"{URL}/api/resource/Scheduled Job Type/{seal.get('name')}", timeout=60)
        tags[f"{who} deletes the sealer job type"] = tagof(r)
        lg = (sql("select name from `tabScheduled Job Log` order by creation desc limit 1") or [{}])[0].get("name")
        if lg:
            tags[f"{who} edits a job log"] = tagof(sess.put(f"{URL}/api/resource/Scheduled Job Log/{lg}", json={"status": "Complete", "details": "x"}, timeout=60))
            tags[f"{who} deletes a job log"] = tagof(sess.delete(f"{URL}/api/resource/Scheduled Job Log/{lg}", timeout=60))
        for label, meth, data in (("stops a queued job", "frappe.core.doctype.rq_job.rq_job.stop_job", {"job_id": "x"}),
                                  ("clears the failed jobs", "frappe.core.doctype.rq_job.rq_job.remove_failed_jobs", {}),
                                  ("skips the sealer's next run", "frappe.core.doctype.scheduled_job_type.scheduled_job_type.skip_next_execution",
                                   {"doc": json.dumps({"name": seal.get("name")})}),
                                  ("runs a job type now", "frappe.core.doctype.scheduled_job_type.scheduled_job_type.execute_event", {"doc": json.dumps({"name": seal.get("name")})})):
            tags[f"{who} {label}"] = tagof(sess.post(f"{URL}{M}{meth}", data=data, timeout=60))
        tags[f"{who} switches the scheduler off (System Settings)"] = tagof(sess.put(f"{URL}/api/resource/System Settings/System Settings", json={"enable_scheduler": 0}, timeout=60))
    after = job_row(PARIS_JOBS[0])
    info(f"A2_RD1 {tags}; sealer after {after}")
    # the guard's own refusals carry ACCESS_OWNER_ONLY; where Frappe's permission check answers first (a job log, a delete) any refusal counts
    loose = ("job log", "deletes the sealer")
    tags = {k: (("refused" if v != "ok" else "ok") if any(x in k for x in loose) else v) for k, v in tags.items()}
    exp = {k: ("refused" if any(x in k for x in loose) else "ACCESS_OWNER_ONLY") for k in tags}
    R.check("A2_RD1_only_the_owner_configures_the_scheduler_and_the_queue_in_enforce",
            {"refusals": tags, "sealer unchanged": (after.get("method"), after.get("stopped"), after.get("cron_format")) == (seal.get("method"), seal.get("stopped"), seal.get("cron_format"))},
            {"refusals": exp, "sealer unchanged": True})
    # control (review 3 K01 pattern): moving a last run into the past only makes a job run sooner - allowed to Administrator as before
    past = S.put(f"{URL}/api/resource/Scheduled Job Type/{seal.get('name')}", json={"last_execution": "2020-01-01 00:00:00"}, timeout=60)
    sql("update `tabScheduled Job Type` set last_execution=%s where name=%s", [seal.get("last_execution"), seal.get("name")])
    R.check("A2_RD1b_control_a_last_run_moved_into_the_past_is_still_allowed", tagof(past), "ok")
    # RD-1 the method of a job type must be a scheduler event of an installed app (or a Server Script's): even the owner with his code cannot schedule another function
    s = stepped(secret)
    r = s.post(f"{URL}/api/resource/Scheduled Job Type", json={"method": "paris_erp.cost_guard.remove_cost_fields", "frequency": "Cron", "cron_format": "* * * * *"}, timeout=60) if s else None
    info(f"A2_RD1c owner: {getattr(r, 'status_code', None)} {(getattr(r, 'text', '') or '')[:200]!r}")
    R.check("A2_RD1c_a_job_type_runs_only_a_scheduler_event_of_an_installed_app", {"owner with his code": "SCHEDULER_METHOD" in (getattr(r, "text", "") or "")},
            {"owner with his code": True})
    # RD-1 self-protection: the PARIS security jobs and the PARIS protections are checked; what was changed behind the guard (SQL) is restored and the owner alerted
    since = bench("frappe.utils.now").strip('"')
    sql("update `tabScheduled Job Type` set stopped=1 where method=%s", [PARIS_JOBS[0]])
    sql("update `tabScheduled Job Type` set last_execution='2099-01-01 00:00:00' where method=%s", [PARIS_JOBS[1]])
    sql("update `tabScheduled Job Type` set method='frappe.utils.now' where method=%s", [PARIS_JOBS[2]])
    before_setters = cost_setters()
    sql("delete from `tabProperty Setter` where property='permlevel' and module='PARIS ERP' and doc_type='Item' and field_name='valuation_rate'")
    sql("update `tabProperty Setter` set value='0' where property='permlevel' and module='PARIS ERP' and doc_type='Item' and field_name='last_purchase_rate'")
    bench("frappe.cache.delete_value", args=["paris_integrity_last"])
    login(SM2).get(f"{URL}{M}frappe.auth.get_logged_user", timeout=60)          # any request starts the check (at most every five minutes)
    t0 = time.time()
    while time.time() - t0 < 90:
        time.sleep(6)
        if cost_setters() == before_setters and not job_row(PARIS_JOBS[0]).get("stopped") and job_row(PARIS_JOBS[2]).get("name"):
            break
    now_jobs = {m: job_row(m) for m in PARIS_JOBS}
    rows = [x for x in audit_rows(rule="AC-INTEGRITY") if (x.get("creation") or "") >= since]
    alerts = sql("select name from `tabNotification Log` where for_user=%s and creation >= %s and subject like %s", [OWNER, since, "%PARIS integrity%"])
    info(f"A2_RD1d jobs {now_jobs}; setters {cost_setters()}; rows {[(x.get('event'), x.get('reason')) for x in rows][:6]}; alerts {len(alerts)}")
    R.check("A2_RD1d_a_request_starts_the_self_check_which_restores_the_paris_jobs_and_cost_levels_and_alerts_the_owner",
            {"jobs restored": {m: (now_jobs[m].get("name") is not None, now_jobs[m].get("stopped"), str(now_jobs[m].get("last_execution") or "")[:4] != "2099") for m in PARIS_JOBS},
             "cost permission levels restored": cost_setters() == before_setters, "integrity rows": bool(rows), "desk alert to the owner": bool(alerts)},
            {"jobs restored": {m: (True, 0, True) for m in PARIS_JOBS}, "cost permission levels restored": True, "integrity rows": True, "desk alert to the owner": True})
    if cost_setters() != before_setters:
        bench("paris_erp.cost_guard.ensure_cost_fields")                       # never leave the cost levels open for the suites that follow
    for m in PARIS_JOBS:
        sql("update `tabScheduled Job Type` set stopped=0 where method=%s", [m])
    sql("update `tabScheduled Job Type` set last_execution=NULL where last_execution > now()")
    sql("delete from `tabScheduled Job Type` where method='frappe.utils.now'")       # the row this test re-pointed (the check made a new one for the PARIS job)
    # RD-2 a PARIS protection kept in a Property Setter / Custom Field is the owner's: sm2 cannot change or delete one (company figures, a PARIS custom field)
    cf = (sql("select name from `tabProperty Setter` where module='PARIS ERP' and doc_type='Company' and property='permlevel' limit 1") or [{}])[0].get("name")
    pcf = (sql("select name from `tabCustom Field` where module='PARIS ERP' limit 1") or [{}])[0].get("name")
    t = {"sm2 lowers a company figure level": tagof(sm2.put(f"{URL}/api/resource/Property Setter/{cf}", json={"value": "0"}, timeout=60)) if cf else "none",
         "sm2 deletes a company figure setter": tagof(sm2.delete(f"{URL}/api/resource/Property Setter/{cf}", timeout=60)) if cf else "none",
         "sm2 clears the module of a PARIS setter first": tagof(sm2.put(f"{URL}/api/resource/Property Setter/{cf}", json={"module": ""}, timeout=60)) if cf else "none",
         "sm2 changes a PARIS custom field": tagof(sm2.put(f"{URL}/api/resource/Custom Field/{pcf}", json={"read_only": 1, "hidden": 1}, timeout=60)) if pcf else "none",
         }
    rd = sm2.delete(f"{URL}/api/resource/Custom Field/{pcf}", timeout=60) if pcf else None
    info(f"A2_RD2 sm2 deletes a PARIS custom field: {getattr(rd, 'status_code', None)} {(getattr(rd, 'text', '') or '')[:300]!r}")
    # Frappe's own Custom Field.on_trash may answer first (it runs before the document hooks): any refusal counts, and the field must still be there
    t["sm2 deletes a PARIS custom field (refused, the field stays)"] = (refused(rd), bool(sql("select name from `tabCustom Field` where name=%s", [pcf]))) if pcf else "none"
    R.check("A2_RD2_the_paris_protections_in_property_setters_and_custom_fields_are_the_owner_s", t,
            dict({k: "ACCESS_OWNER_ONLY" for k in t}, **{"sm2 deletes a PARIS custom field (refused, the field stays)": (True, True)}))
    # RD-4 / RD-5: the recovery start alerts the owner at once; two racing completions: exactly one wins, the code is used once, one completed row
    bench("frappe.installer.update_site_config", args=["paris_recovery_delay_seconds", 60])
    bench("frappe.installer.update_site_config", args=["paris_ci_site", 1])
    try:
        c2 = (bench_json("paris_erp.recovery.set_second_person_secret", kwargs={"reason": f"TEST A2 RD recovery code {TAG}"}) or {}).get("code")
        since = bench("frappe.utils.now").strip('"')
        st = bench_json("paris_erp.recovery.start", kwargs={"reason": f"TEST A2 RD-4 recovery start alert {TAG}"}) or {}
        rec = st.get("recovery")
        alerts = sql("select name from `tabNotification Log` where for_user=%s and creation >= %s and document_type='PARIS Owner Recovery'", [OWNER, since])
        arow = [x for x in audit_rows(rule="AC-OWNER-RECOVERY") if x.get("reference_name") == rec and "alert" in str(x.get("details") or "")]
        R.check("A2_RD4_a_recovery_start_alerts_the_owner_in_his_desk_at_once", {"desk alert": bool(alerts), "alert row": bool(arow)}, {"desk alert": True, "alert row": True})
        time.sleep(62)
        out = {}

        def go(k):
            rc, o = compose("exec", "-T", "backend", "bench", "--site", SITE, "execute", "paris_erp.recovery.complete", "--kwargs", repr({"recovery": rec, "second_person_secret": c2}))
            out[k] = o
        th = [threading.Thread(target=go, args=(k,)) for k in ("a", "b")]
        [x.start() for x in th]
        [x.join() for x in th]
        won = [k for k, o in out.items() if '"status": "Completed"' in o]
        done_rows = [x for x in audit_rows(rule="AC-OWNER-RECOVERY") if x.get("reference_name") == rec and json.loads(x.get("details") or "{}").get("step") == "completed"]
        info(f"A2_RD5 outputs {[(k, o.strip()[-160:]) for k, o in out.items()]}; row {rstatus(rec)}")
        R.check("A2_RD5_two_racing_completions_exactly_one_wins_and_leaves_one_completed_row",
                {"winners": len(won), "status": rstatus(rec).get("status"), "failed attempts": rstatus(rec).get("failed_attempts"), "completed rows": len(done_rows),
                 "code left": bool(sql("select name from `__Auth` where doctype='PARIS Owner Recovery' and name='second_person'"))},
                {"winners": 1, "status": "Completed", "failed attempts": 0, "completed rows": 1, "code left": False})
    finally:
        bench("frappe.installer.update_site_config", args=["paris_ci_site", 0])
        bench("frappe.installer.update_site_config", args=["paris_recovery_delay_seconds", 0])
        for r in sql("select name from `tabPARIS Owner Recovery` where status='Waiting'"):
            bench("paris_erp.recovery.cancel_bench", kwargs={"recovery": r["name"], "reason": f"TEST A2 RD end {TAG}"})


# ---------------------------------------------------------------------------------------------------------------- D-065 / D-066
def em_rows(event, since):
    return [x for x in audit_rows(event=event) if (x.get("creation") or "") >= since]


def em_req(name):
    return (sql("select name, switch, status, approved_by, approved_at, active_until, expires_at, duration_seconds from `tabPARIS Emergency Request` where name=%s", [name])
            or [{}])[0]


def em_bench(cmd, kw):
    out = bench_out(cmd, kw)
    try:
        return json.loads([x for x in out.strip().splitlines() if x.strip().startswith("{")][-1])
    except (ValueError, IndexError):
        return {"raw": out.strip()[-300:]}


def sec_d065(secret):
    """D-065: mandatory device binding is ON by code - no code-only path: before the first device, after revoke-all; the first device only through the window and its code."""
    bench("paris_erp.stepup.revoke_all_devices", kwargs={"reason": f"TEST A2 D065 start {TAG}"})
    bench("paris_erp.stepup.reset_attempts", args=[OWNER])
    conf = bench("frappe.db.get_value", args=["PARIS Settings", "PARIS Settings", "name"])          # (a warm-up call)
    del conf
    s = login(OWNER)
    res = {"binding (no config key, no emergency)": truth(bench("paris_erp.stepup.binding_required")),
           "the site config key is absent": "paris_device_binding_required" not in (bench_out("frappe.get_site_config", None) or ""),
           "verify with the right code, no device": ftag(verify(s, code(secret))),
           "register a passkey with the right code, no window": ftag(Passkey().register(s, code(secret))),
           "a security action with a fresh code only": tagof(grant_role(s)), "roles": roles_of(VICTIM)}
    restore_victim()
    R.check("A2_D065_01_binding_is_on_by_default_and_no_code_only_path_exists", res,
            {"binding (no config key, no emergency)": "true", "the site config key is absent": True, "verify with the right code, no device": "DEVICE_REQUIRED",
             "register a passkey with the right code, no window": "FIRST_DEVICE_WINDOW", "a security action with a fresh code only": "STEP_UP_REQUIRED", "roles": ["Sales User"]})
    # the first device through the window and its enrolment code; then a signed step-up acts; after revoke-all the code-only path does not come back
    _o, enrol = open_window(f"TEST A2 D065 first device {TAG}")
    own = login(OWNER)
    pk = Device()
    r = pk.register(own, code(secret), extra={"enrolment_code": enrol, "label": "A2 D065"})
    info(f"A2_D065_02 first device registration: {r.status_code} {(r.text or '')[:300]!r}")
    bench_out("paris_erp.stepup.close_first_device_window", kwargs={"reason": f"TEST A2 D065 window end {TAG}"})
    s2 = login(OWNER)
    v = verify(s2, code(secret), pk)
    g = signed(s2, pk, "PUT", f"{URL}/api/resource/User/{VICTIM}", json_={"roles": [{"role": "Sales User"}, {"role": "Accounts Manager"}]})[0]
    restore_victim()
    bench("paris_erp.stepup.revoke_all_devices", kwargs={"reason": f"TEST A2 D065 revoke-all {TAG}"})
    s3 = login(OWNER)
    after = {"verify with a code after revoke-all": ftag(verify(s3, code(secret))), "register after revoke-all, no window": ftag(Passkey().register(s3, code(secret)))}
    R.check("A2_D065_02_the_first_device_only_through_the_window_and_after_revoke_all_no_code_only_path",
            dict({"first device with the enrolment code": r.status_code, "signed step-up and action": (v.status_code, g.status_code)}, **after),
            {"first device with the enrolment code": 200, "signed step-up and action": (200, 200), "verify with a code after revoke-all": "DEVICE_REQUIRED",
             "register after revoke-all, no window": "FIRST_DEVICE_WINDOW"})
    # RD_E6: the old site config key written by hand changes nothing and is detected once (row + owner alert)
    since = bench("frappe.utils.now").strip('"')
    bench("frappe.installer.update_site_config", args=["paris_device_binding_required", 0])
    flag = truth(bench("paris_erp.stepup.binding_required"))
    time.sleep(2)
    rows = [x for x in em_rows("config_drift", since) if '"binding_config"' in (x.get("details") or "")]
    alerts = sql("select name from `tabNotification Log` where for_user=%s and creation >= %s and subject like %s", [OWNER, since, "%outside the application%"])
    bench("frappe.installer.update_site_config", args=["paris_device_binding_required", "None"])
    R.check("A2_D065_03_a_hand_written_binding_key_has_no_effect_and_is_detected_and_alerted", {"binding": flag, "drift rows": len(rows), "owner alerted": bool(alerts)},
            {"binding": "true", "drift rows": 1, "owner alerted": True})


def sec_d066(secret):
    """D-066: a bench switch is a request; only the owner's or the approver's passkey approves it; four hours at most, then restored; a request nobody approves expires;
    alerts on request and execution; no bootstrap once an owner was ever designated; out-of-band changes of the mode detected."""
    sm2 = CTX["sm2"]
    since = bench("frappe.utils.now").strip('"')
    # EM01 without the approval the request has no effect (each switch)
    reqs = {}
    for sw, cmd, kw in (("mode_audit", "paris_erp.access_control.set_mode", {"mode": "audit"}), ("stepup_off", "paris_erp.stepup.set_stepup_required", {"value": 0}),
                        ("binding_off", "paris_erp.stepup.set_binding_required", {"value": 0})):
        reqs[sw] = em_bench(cmd, dict(kw, reason=f"TEST A2 EM01 {sw} without approval {TAG}", wait_seconds=60))
    state = {"mode": mode_now(), "stepup_required": truth(bench("paris_erp.stepup.required")), "binding": truth(bench("paris_erp.stepup.binding_required"))}
    R.check("A2_EM01_a_bench_switch_without_an_approval_has_no_effect", {"status": {k: v.get("status") for k, v in reqs.items()}, "state": state},
            {"status": {k: "Waiting" for k in reqs}, "state": {"mode": "enforce", "stepup_required": "true", "binding": "true"}})
    rq = reqs["mode_audit"].get("request")
    # EM02 who can approve: not sm2, not Administrator, not a copy of the owner's cookie, not the owner unsigned, not the approver unsigned
    au = EH.approver_known()
    own = login(OWNER)
    tries = {"sm2": tagof(sm2.post(f"{URL}{M}paris_erp.emergency.approve", data={"request": rq}, timeout=60)),
             "Administrator": tagof(S.post(f"{URL}{M}paris_erp.emergency.approve", data={"request": rq}, timeout=60)),
             "the owner, unsigned": tagof(own.post(f"{URL}{M}paris_erp.emergency.approve", data={"request": rq}, timeout=60)),
             "a copy of the owner's cookie": tagof(copy_of(own, "A2-copy/1").post(f"{URL}{M}paris_erp.emergency.approve", data={"request": rq}, timeout=60)),
             "the approver, unsigned": tagof(au[1].post(f"{URL}{M}paris_erp.emergency.approve", data={"request": rq}, timeout=60)) if au else "no approver"}
    R.check("A2_EM02_nobody_but_the_owner_or_the_approver_with_his_passkey_approves", {"tries": tries, "status": em_req(rq).get("status"), "mode": mode_now()},
            {"tries": {"sm2": "ACCESS_OWNER_ONLY", "Administrator": "ACCESS_OWNER_ONLY", "the owner, unsigned": "DEVICE_PROOF_REQUIRED",
                       "a copy of the owner's cookie": "DEVICE_PROOF_REQUIRED", "the approver, unsigned": "DEVICE_PROOF_REQUIRED"}, "status": "Waiting", "mode": "enforce"})
    # EM05 a request nobody approves expires (wait 60 s here) and cannot be approved afterwards
    time.sleep(65)
    login(SM2).get(f"{URL}{M}frappe.auth.get_logged_user", timeout=60)
    time.sleep(3)
    late = EH.signed(au[1], au[2], "POST", f"{URL}{M}paris_erp.emergency.approve", data={"request": rq}, approver=True) if au else None
    R.check("A2_EM05_a_request_nobody_approves_expires", {k: em_req(v.get("request")).get("status") for k, v in reqs.items()} | {"late approval": tagof(late) if late is not None else "no approver",
                                                                                                                               "mode": mode_now()},
            {"mode_audit": "Expired", "stepup_off": "Expired", "binding_off": "Expired", "late approval": "HTTP 417", "mode": "enforce"})
    # EM03 / EM04 the approver approves (his passkey): active at most four hours, alerts to the owner and the approver, then the automatic restore (60 s here)
    since = bench("frappe.utils.now").strip('"')
    r = em_bench("paris_erp.access_control.set_mode", {"mode": "audit", "reason": f"TEST A2 EM03 approved lowering {TAG}", "duration_seconds": 60})
    ok = EH.signed(au[1], au[2], "POST", f"{URL}{M}paris_erp.emergency.approve", data={"request": r.get("request")}, approver=True) if au else None
    q = em_req(r.get("request"))
    span = (str(q.get("active_until")), str(q.get("approved_at")))
    m1 = mode_now()
    bench("paris_erp.audit_chain.seal_pending", kwargs={"full": True})
    chain = bench_json("paris_erp.audit_chain.verify_day")
    who = [OWNER, au[0]] if au else [OWNER]
    notes = {u: len(sql("select name from `tabNotification Log` where for_user=%s and creation >= %s and document_type='PARIS Emergency Request'", [u, since])) for u in who}
    msgs = len(sql("select name from `tabPARIS WhatsApp Message` where creation >= %s and message like %s", [since, "%EMERGENCY%"]))
    R.check("A2_EM03_an_approved_request_acts_for_its_time_and_the_owner_and_approver_are_alerted_on_request_and_execution",
            {"approval": tagof(ok) if ok is not None else "no approver", "status": q.get("status"), "mode while active": m1, "at most four hours": bool(q.get("duration_seconds")) and q["duration_seconds"] <= 14400,
             "desk alerts (request + approval)": {u: n >= 2 for u, n in notes.items()}, "queued messages": msgs >= 2,
             "rows": sorted({x.get("event") for x in audit_rows() if (x.get("creation") or "") >= since and str(x.get("event")).startswith("emergency_")}),
             "chain ok": isinstance(chain, dict) and chain.get("ok")},
            {"approval": "ok", "status": "Active", "mode while active": "audit", "at most four hours": True, "desk alerts (request + approval)": {u: True for u in who},
             "queued messages": True, "rows": ["emergency_approved", "emergency_requested"], "chain ok": True})
    info(f"A2_EM03 (active_until, approved_at) {span}")
    time.sleep(65)
    login(SM2).get(f"{URL}{M}frappe.auth.get_logged_user", timeout=60)               # any request restores (the scheduler does too)
    time.sleep(3)
    R.check("A2_EM04_the_protection_restores_itself_when_the_time_runs_out", {"status": em_req(r.get("request")).get("status"), "mode": mode_now(),
                                                                              "restore row": bool(em_rows("emergency_restored", since))},
            {"status": "Restored", "mode": "enforce", "restore row": True})
    # EM09 raising from the bench ends an active lowering at once
    r2 = em_bench("paris_erp.stepup.set_stepup_required", {"value": 0, "reason": f"TEST A2 EM09 step-up off {TAG}"})
    EH.signed(au[1], au[2], "POST", f"{URL}{M}paris_erp.emergency.approve", data={"request": r2.get("request")}, approver=True) if au else None
    lowered = truth(bench("paris_erp.stepup.required"))
    em_bench("paris_erp.stepup.set_stepup_required", {"value": 1, "reason": f"TEST A2 EM09 step-up on {TAG}"})
    R.check("A2_EM09_raising_from_the_bench_ends_an_active_lowering_at_once", {"while lowered": lowered, "after": truth(bench("paris_erp.stepup.required")),
                                                                               "status": em_req(r2.get("request")).get("status")},
            {"while lowered": "false", "after": "true", "status": "Restored"})
    # EM06 the bootstrap path stays closed once an owner was ever designated, even with the owner field emptied
    bench("frappe.db.set_single_value", args=["PARIS Settings", "owner_account", None])
    r3 = em_bench("paris_erp.access_control.set_mode", {"mode": "audit", "reason": f"TEST A2 EM06 owner field emptied {TAG}", "wait_seconds": 60})
    m3 = mode_now()
    bench("frappe.db.set_single_value", args=["PARIS Settings", "owner_account", OWNER])
    em_bench("paris_erp.access_control.set_mode", {"mode": "enforce", "reason": f"TEST A2 EM06 end {TAG}"})
    R.check("A2_EM06_emptying_the_owner_field_does_not_reopen_the_bootstrap", {"status": r3.get("status"), "bootstrap": r3.get("bootstrap"), "mode": m3},
            {"status": "Waiting", "bootstrap": False, "mode": "enforce"})
    # EM07 the approver designation is the owner's: sm2 and Administrator refused; never the owner / Administrator / a System Manager
    t = {}
    for who_, sess in (("sm2", sm2), ("Administrator", S)):
        t[f"{who_} designates an approver"] = tagof(sess.post(f"{URL}/api/resource/PARIS Emergency Approver", json={"user": VICTIM, "reason": "TEST A2 EM07 attempt by a non-owner"},
                                                             timeout=60))
        t[f"{who_} removes the approver"] = tagof(sess.delete(f"{URL}/api/resource/PARIS Emergency Approver/{au[0]}", timeout=60)) if au else "no approver"
    R.check("A2_EM07_only_the_owner_designates_the_emergency_approver", t, {k: "ACCESS_OWNER_ONLY" for k in t})
    # EM08 a mode changed in the database (out of band) is detected and alerted at the next request
    since = bench("frappe.utils.now").strip('"')
    sql("update tabSingles set value='audit' where doctype='PARIS Settings' and field='access_guard_mode'")
    login(SM2).get(f"{URL}{M}frappe.auth.get_logged_user", timeout=60)
    time.sleep(6)
    rows = [x for x in em_rows("config_drift", since) if "access_guard_mode" in (x.get("details") or "")]
    em_bench("paris_erp.access_control.set_mode", {"mode": "enforce", "reason": f"TEST A2 EM08 restore {TAG}"})
    R.check("A2_EM08_a_mode_written_in_the_database_is_detected_and_alerted", {"drift row": len(rows) >= 1}, {"drift row": True})


# ---------------------------------------------------------------------------------------------------------------- review E (D-072)
def zone_now():
    return bench("frappe.db.get_single_value", args=["System Settings", "time_zone"]).strip('"')


def set_zone(z):
    """A LEGITIMATE change of the site time zone (the bench, D-059): the PARIS deadlines must not move with it."""
    bench("frappe.db.set_single_value", args=["System Settings", "time_zone", z])
    bench("frappe.clear_cache")


def zone_case():
    """(zone, site date in it, the server's PARIS date): a time zone whose local date differs from the PARIS date right now (Pago Pago is 13 h behind Cairo,
    Kiritimati 12 h ahead, so one of the two always gives another date). The caller puts the zone back."""
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo

    p = datetime.now(timezone.utc).astimezone(ZoneInfo("Africa/Cairo")).date()          # the PARIS date, computed here from UTC (independent of the app under test)
    for z in ("Pacific/Pago_Pago", "Pacific/Kiritimati"):
        set_zone(z)
        d = date.fromisoformat(bench("frappe.utils.nowdate").strip('"')[:10])
        if d != p:
            return z, d, p
    return None, p, p


def conf_get(key):
    """One site config value (None when absent); only that key is read and printed."""
    out = bench(f"repr(frappe.conf.get({key!r}, '__absent__'))").strip().strip('"')
    return None if out in ("'__absent__'", "") or out.startswith("rc=") else out.strip("'")


def em_tick():
    login(SM2).get(f"{URL}{M}frappe.auth.get_logged_user", timeout=60)
    bench("paris_erp.emergency.scheduled")
    time.sleep(2)


def alive(sess):
    try:
        r = sess.get(f"{URL}{M}frappe.auth.get_logged_user", timeout=60)
        return r.status_code == 200 and (r.json().get("message") or "") not in ("", "Guest")
    except Exception:  # noqa: BLE001
        return False


def sec_re(secret):
    """Review E: RE-1 every PARIS deadline is real (UTC) time and the site time zone is the owner's; RE-3 the emergency approver is the owner's in every mode;
    RE-4 a refused change of a non-owner signs nobody out; RE07B (D-073) the owner's desk lowering under D-066."""
    sm2 = CTX["sm2"]
    au = EH.approver_known()
    tz0 = zone_now()
    try:
        _sec_re(secret, sm2, au, tz0)
    finally:
        if zone_now() != tz0:
            set_zone(tz0)


def chain_now():
    bench("paris_erp.audit_chain.seal_pending", kwargs={"full": True})
    v = bench_json("paris_erp.audit_chain.verify_day")
    return v if isinstance(v, dict) else {"raw": str(v)[:300]}


def _sec_re(secret, sm2, au, tz0):
    c0 = chain_now()
    info(f"A2_RE1g audit chain before the time zone tests: { {k: c0.get(k) for k in ('ok', 'rows', 'bad_hash', 'missing', 'unsealed', 'double', 'chain', 'pending')} }")
    _sec_re_zone(secret, sm2, au, tz0)
    time.sleep(5)
    c1 = chain_now()
    info(f"A2_RE1g audit chain after the time zone tests: { {k: c1.get(k) for k in ('ok', 'rows', 'bad_hash', 'missing', 'unsealed', 'double', 'chain', 'pending')} }")
    R.check("A2_RE1g_a_legitimate_time_zone_change_leaves_the_audit_chain_verifiable", {"before": c0.get("ok"), "after": c1.get("ok")}, {"before": True, "after": True})
    # RE1h: rows written while the zone was set ahead carry a creation time in the future; once their seal leaves the one-hour sealing window (simulated here by moving
    # those seals' sealed_at two hours back - sealed_at is not part of a seal's hash), the sealer must not seal them a second time
    now_s = bench("frappe.utils.now").strip('"')
    fut = [x["name"] for x in sql("select name from `tabPARIS Audit Log` where creation > %s", [now_s])]
    moved = []
    fs = set(fut)
    for n in fut:
        for x in sql("select name, seq, `rows` from `tabPARIS Audit Seal` where `rows` like %s and sealed_at <= %s", [f'%"{n}"%', now_s]):
            only_future = all(e[1] in fs for e in json.loads(x.get("rows") or "[]"))       # a seal with a row of normal time is left alone (moving it would re-seal that row)
            if only_future and x["name"] not in moved:
                sql("update `tabPARIS Audit Seal` set sealed_at = date_sub(sealed_at, interval 2 hour) where name=%s", [x["name"]])
                moved.append(x["name"])
    c2 = chain_now()
    info(f"A2_RE1h future rows {len(fut)}; seals moved back {len(moved)}; chain {c2.get('ok')} double {c2.get('double')}")
    R.check("A2_RE1h_rows_written_while_the_zone_was_ahead_are_sealed_once",
            {"future rows found": len(fut) > 0, "double": c2.get("double"), "chain ok": c2.get("ok")}, {"future rows found": True, "double": [], "chain ok": True})
    _sec_re_rest(secret, sm2, au, tz0)


def _sec_re_zone(secret, sm2, au, tz0):
    # RE1a: the site time zone is the owner's (enforce): sm2 and Administrator refused, the zone unchanged
    t = {}
    for who, sess in (("sm2", sm2), ("Administrator", S)):
        t[who] = tagof(sess.put(f"{URL}/api/resource/System Settings/System Settings", json={"time_zone": "Pacific/Pago_Pago"}, timeout=60))
    after = zone_now()
    if after != tz0:
        set_zone(tz0)
    R.check("A2_RE1a_a_non_owner_cannot_change_the_site_time_zone", {"refusals": t, "zone": after}, {"refusals": {k: "ACCESS_OWNER_ONLY" for k in t}, "zone": tz0})
    # RE1b: an approved 60 s lowering ends after 60 s of real time even when the zone is moved 13 h back meanwhile (legitimately, from the bench)
    out = em_bench("paris_erp.stepup.set_binding_required", {"value": 0, "reason": f"TEST A2 RE1b zone moved during a lowering {TAG}", "duration_seconds": 60})
    rq = out.get("request")
    ok = EH.signed(au[1], au[2], "POST", f"{URL}{M}paris_erp.emergency.approve", data={"request": rq}, approver=True) if au else None
    t0 = time.time()
    active = {"approval": tagof(ok) if ok is not None else "no approver", "status": em_req(rq).get("status"), "binding": truth(bench("paris_erp.stepup.binding_required"))}
    set_zone("Pacific/Pago_Pago")
    try:
        time.sleep(max(0, 72 - (time.time() - t0)))
        em_tick()
        late = {"status": em_req(rq).get("status"), "binding": truth(bench("paris_erp.stepup.binding_required"))}
    finally:
        set_zone(tz0)
    R.check("A2_RE1b_an_approved_lowering_ends_on_time_whatever_the_time_zone_does",
            {"while active": active, "after its 60 s, zone moved 13 h back": late},
            {"while active": {"approval": "ok", "status": "Active", "binding": "false"}, "after its 60 s, zone moved 13 h back": {"status": "Restored", "binding": "true"}})
    em_bench("paris_erp.stepup.set_binding_required", {"value": 1, "reason": f"TEST A2 RE1b end {TAG}"})
    # RE1c: a request nobody approves expires on time with the zone moved back; a late approval is refused
    r = em_bench("paris_erp.access_control.set_mode", {"mode": "audit", "reason": f"TEST A2 RE1c expiry under a zone change {TAG}", "wait_seconds": 60})
    set_zone("Pacific/Pago_Pago")
    try:
        time.sleep(66)
        em_tick()
        exp = em_req(r.get("request")).get("status")
        late = EH.signed(au[1], au[2], "POST", f"{URL}{M}paris_erp.emergency.approve", data={"request": r.get("request")}, approver=True) if au else None
    finally:
        set_zone(tz0)
    R.check("A2_RE1c_an_unapproved_request_expires_on_time_whatever_the_time_zone_does",
            {"status": exp, "late approval": tagof(late) if late is not None else "no approver", "mode": mode_now()},
            {"status": "Expired", "late approval": "HTTP 417", "mode": "enforce"})
    # RE1d: the recovery delay is real time: an 11 h delay is not over one minute later, with the zone moved 12 h ahead
    conf = {k: conf_get(k) for k in ("paris_ci_site", "paris_recovery_delay_seconds")}
    bench("frappe.installer.update_site_config", args=["paris_ci_site", 1])
    bench("frappe.installer.update_site_config", args=["paris_recovery_delay_seconds", 39600])
    rec, before, after = None, None, None
    try:
        code1 = (em_bench("paris_erp.recovery.set_second_person_secret", {"reason": f"TEST A2 RE1d code {TAG}"}) or {}).get("code")
        st = em_bench("paris_erp.recovery.start", {"reason": f"TEST A2 RE1d delay under a zone change {TAG}"})
        rec = st.get("recovery")
        bench_out("paris_erp.recovery.complete", {"recovery": rec, "second_person_secret": code1})
        before = rstatus(rec).get("status")
        set_zone("Pacific/Kiritimati")
        try:
            time.sleep(3)
            bench_out("paris_erp.recovery.complete", {"recovery": rec, "second_person_secret": code1})
            after = rstatus(rec).get("status")
        finally:
            set_zone(tz0)
    finally:
        for k, v in conf.items():
            bench("frappe.installer.update_site_config", args=[k, v if v is not None else "None"])
        if rec and rstatus(rec).get("status") == "Waiting":
            bench_out("paris_erp.recovery.cancel_bench", {"recovery": rec, "reason": f"TEST A2 RE1d end {TAG}"})
    R.check("A2_RE1d_the_recovery_delay_is_real_time_whatever_the_time_zone_does",
            {"delay seconds": st.get("delay_seconds"), "before the delay": before, "one minute in, zone moved 12 h ahead": after},
            {"delay seconds": 39600, "before the delay": "Waiting", "one minute in, zone moved 12 h ahead": "Waiting"})
    # RE1e: a figures grant ends by the server's PARIS date, not by the site's time zone setting
    cash = CASH
    fg_drop(cash)
    created = sql("select creation from tabUser where name=%s", [cash])[0]["creation"]
    z, site_day, paris_day = zone_case()
    try:
        until = paris_day - timedelta(days=1) if site_day < paris_day else paris_day
        sql("insert into `tabPARIS Figures Grant` (name, user, user_creation, duration, valid_until, reason, creation, modified, owner, modified_by, docstatus) "
            "values (%s, %s, %s, 'Until a date', %s, %s, now(), now(), 'Administrator', 'Administrator', 0)",
            [cash, cash, str(created), until.isoformat(), f"TEST A2 RE1e grant under a zone change {TAG}"])
        seen = truth(bench("paris_erp.blind.has_figures_grant", args=[cash]))
    finally:
        set_zone(tz0)
        fg_drop(cash)
    R.check("A2_RE1e_a_figures_grant_ends_by_the_paris_date_whatever_the_time_zone_does",
            {"zone": z or "none found", "grant valid": seen}, {"zone": z or "none found", "grant valid": "true" if until >= paris_day else "false"})
    info(f"A2_RE1e zone {z}: site day {site_day}, PARIS day {paris_day}, grant until {until}")


def _sec_re_rest(secret, sm2, au, tz0):
    # RE3: inside an approved audit window the emergency approver stays the owner's (sm2 and Administrator cannot add, forge, rewrite or remove one)
    r = em_bench("paris_erp.access_control.set_mode", {"mode": "audit", "reason": f"TEST A2 RE3 approved audit window {TAG}", "duration_seconds": 120})
    ok = EH.signed(au[1], au[2], "POST", f"{URL}{M}paris_erp.emergency.approve", data={"request": r.get("request")}, approver=True) if au else None
    inside = {"approval": tagof(ok) if ok is not None else "no approver", "mode": mode_now()}
    t = {}
    try:
        for who, sess in (("sm2", sm2), ("Administrator", S)):
            t[f"{who} designates another approver"] = refused(sess.post(f"{URL}/api/resource/PARIS Emergency Approver",
                                                                         json={"user": VICTIM, "reason": f"TEST A2 RE3 {who} designates in audit", "designated_by": OWNER}, timeout=60))
            t[f"{who} rewrites designated_by"] = refused(sess.put(f"{URL}/api/resource/PARIS Emergency Approver/{au[0]}", json={"designated_by": SM2}, timeout=60)) if au else "no approver"
            t[f"{who} removes the approver"] = refused(sess.delete(f"{URL}/api/resource/PARIS Emergency Approver/{au[0]}", timeout=60)) if au else "no approver"
    finally:
        set_mode("enforce", "RE3 end of the window")
    rows = sorted((x.get("user"), x.get("designated_by")) for x in sql("select user, designated_by from `tabPARIS Emergency Approver`"))
    devs = len(sql("select name from `tabPARIS Owner Device` where user=%s and status='Active'", [au[0]])) if au else 0
    R.check("A2_RE3_inside_an_approved_audit_window_the_emergency_approver_stays_the_owners",
            {"inside": inside, "refused": t, "approver rows": rows, "the approver's passkeys": devs, "approver": bench("paris_erp.emergency.approver_user").strip('"')},
            {"inside": {"approval": "ok", "mode": "audit"}, "refused": {k: True for k in t}, "approver rows": [(au[0] if au else None, OWNER)], "the approver's passkeys": 1,
             "approver": au[0] if au else None})
    # RE4: a refused disable (and other refused User changes) of a non-owner signs nobody out
    res = {}
    for label, user in (("the approver", au[0] if au else None), ("an ordinary user", VICTIM)):
        if not user:
            continue
        for what, body in (("disable", {"enabled": 0}), ("disable and new password", {"enabled": 0, "new_password": "Kk-" + secrets.token_hex(8) + "-Qq9!"}),
                           ("new password with logout_all_sessions", {"new_password": "Kk-" + secrets.token_hex(8) + "-Qq9!", "logout_all_sessions": 1})):
            s_ = EH.owner_login(user)
            b = alive(s_)
            rr = sm2.put(f"{URL}/api/resource/User/{user}", json=body, timeout=60)
            res[f"{label}: {what}"] = {"signed in before": b, "refused": refused(rr), "still signed in": alive(s_), "enabled": enabled_of(user)}
    R.check("A2_RE4_a_refused_change_of_a_non_owner_signs_nobody_out", res,
            {k: {"signed in before": True, "refused": True, "still signed in": True, "enabled": "1"} for k in res})
    # RE07B (D-073, Michael: RE-2 option B): the owner's own desk lowering (code + passkey, lower_mode ticket) stays, under D-066: an Active emergency request at once,
    # four hours at most (60 s here: CI key), alerts to the owner and the approver, sealed emergency_* rows, automatic restore, the rows at the top of the digest
    conf = {k: conf_get(k) for k in ("paris_ci_site", "paris_desk_lowering_seconds")}
    bench("frappe.installer.update_site_config", args=["paris_ci_site", 1])
    bench("frappe.installer.update_site_config", args=["paris_desk_lowering_seconds", 60])
    time.sleep(62)          # the web workers keep the site config for 60 s (frappe.config site_cache ttl=60)
    try:
        own = EH.owner_login(OWNER)
        pk, own = EH.ensure_passkey(own, OWNER, f"A2 RE07B {TAG}")
        n0 = len(sql("select name from `tabPARIS Emergency Request`"))
        since = bench("frappe.utils.now").strip('"')
        unsigned = own.put(SETTINGS, json={"access_guard_mode": "audit", "limit_change_reason": f"TEST A2 RE07B the owner lowers without his passkey {TAG}"}, timeout=60)
        EH.signed(own, pk, "POST", VERIFY, data={"otp": EH._code(secret), "purpose": "lower_mode"})
        d = EH.signed(own, pk, "PUT", SETTINGS, json={"access_guard_mode": "audit", "limit_change_reason": f"TEST A2 RE07B the owner lowers from the desk {TAG}"})
        t0 = time.time()
        m = mode_now()
        q = (sql("select name, status, duration_seconds, approved_by, active_until_ts from `tabPARIS Emergency Request` order by creation desc limit 1") or [{}])[0]
        made = len(sql("select name from `tabPARIS Emergency Request`")) - n0
        alerts = {u: bool(sql("select name from `tabNotification Log` where for_user=%s and creation >= %s and document_type='PARIS Emergency Request'", [u, since]))
                  for u in ([OWNER, au[0]] if au else [OWNER])}
        rows = sorted({x.get("event") for x in audit_rows() if (x.get("creation") or "") >= since and str(x.get("event")).startswith("emergency_")})
        time.sleep(max(0, 70 - (time.time() - t0)))
        em_tick()
        after = {"status": em_req(q.get("name")).get("status"), "mode": mode_now(), "restore row": bool(em_rows("emergency_restored", since))}
        # RE07C: the deadline is real time (epoch, UTC) from the desk lowering; the emergency rows are sealed and the chain verifies; the owner's own change is
        # no out-of-band drift; without the CI key the limit is the D-066 four hours, and the owner's desk raise ends the lowering at once
        span = (float(q.get("active_until_ts") or 0) - t0) if q.get("active_until_ts") else None
        bench("paris_erp.audit_chain.seal_pending", kwargs={"full": True})
        em_names = [x.get("name") for x in audit_rows() if (x.get("creation") or "") >= since and str(x.get("event")).startswith("emergency_")
                    and q.get("name") in str(x.get("reference_name"))]
        sealed = all(sql("select seq from `tabPARIS Audit Seal` where `rows` like %s limit 1", [f'%"{n}"%']) for n in em_names) if em_names else False
        chain = bench_json("paris_erp.audit_chain.verify_day")
        drift = [x for x in em_rows("config_drift", since) if "access_guard_mode" in (x.get("details") or "")]
        for k, v in conf.items():
            bench("frappe.installer.update_site_config", args=[k, v if v is not None else "None"])
        time.sleep(62)
        EH.signed(own, pk, "POST", VERIFY, data={"otp": EH._code(secret), "purpose": "lower_mode"})
        EH.signed(own, pk, "PUT", SETTINGS, json={"access_guard_mode": "audit", "limit_change_reason": f"TEST A2 RE07C the owner lowers from the desk again {TAG}"})
        q2 = (sql("select name, status, duration_seconds from `tabPARIS Emergency Request` order by creation desc limit 1") or [{}])[0]
        m2 = mode_now()
        EH.signed(own, pk, "POST", VERIFY, data={"otp": EH._code(secret)})
        up = EH.signed(own, pk, "PUT", SETTINGS, json={"access_guard_mode": "enforce", "limit_change_reason": f"TEST A2 RE07C the owner raises from the desk {TAG}"})
        info(f"A2_RE07C span {span}; emergency rows {em_names}; desk raise {up.status_code} {(up.text or '')[:160]!r}")
        res_c = {"deadline is 60 s of real time": span is not None and 50 <= span <= 75, "emergency rows sealed": sealed, "chain ok": isinstance(chain, dict) and chain.get("ok"),
                 "drift rows for the owner's own change": len(drift), "default limit (no CI key)": (q2.get("status"), q2.get("duration_seconds"), m2),
                 "after the owner's desk raise": (em_req(q2.get("name")).get("status"), mode_now())}
    finally:
        for k, v in conf.items():
            bench("frappe.installer.update_site_config", args=[k, v if v is not None else "None"])
        set_mode("enforce", "RE07B end")
        bench("paris_erp.stepup.revoke_all_devices", kwargs={"reason": f"TEST A2 RE07B end {TAG}"})
    R.check("A2_RE07B_the_owners_desk_lowering_is_a_d066_emergency_four_hours_at_most_alerts_rows_and_automatic_restore",
            {"without his passkey": tagof(unsigned), "desk lowering": "refused" if refused(d) else "accepted", "mode": m, "requests made": made,
             "request": (q.get("status"), q.get("duration_seconds"), bool(q.get("active_until_ts"))) if made else None, "alerts": alerts, "rows": rows, "after its time": after},
            {"without his passkey": "DEVICE_PROOF_REQUIRED", "desk lowering": "accepted", "mode": "audit", "requests made": 1, "request": ("Active", 60, True),
             "alerts": {u: True for u in alerts}, "rows": ["emergency_approved", "emergency_requested"], "after its time": {"status": "Restored", "mode": "enforce", "restore row": True}})
    R.check("A2_RE07C_the_desk_lowering_deadline_is_real_time_its_rows_are_sealed_no_false_drift_four_hours_by_default_and_a_desk_raise_ends_it", res_c,
            {"deadline is 60 s of real time": True, "emergency rows sealed": True, "chain ok": True, "drift rows for the owner's own change": 0,
             "default limit (no CI key)": ("Active", 14400, "audit"), "after the owner's desk raise": ("Restored", "enforce")})


# ---------------------------------------------------------------------------------------------------------------- UPG-1664
def sec_upg():
    """UPG-1664 (Frappe 16.68.0 / ERPNext 16.64.0): what the new version adds, under the PARIS rules (docs/reviews/UPG_v16_64.md). A non-owner System Manager cannot give
    or take roles with the new bulk role endpoints (in the request, and in the background job they start above 20 users), cannot switch MCP on or widen its roles, cannot
    save a Custom Icon (an SVG in every desk page) or a Flow Provider, cannot render a Jinja template of his own; the new cost fields are at level 2. Everything it makes
    is removed and the settings it touches are put back, whatever happens."""
    sm2 = CTX["sm2"]
    users = UPG_USERS
    mcp0 = (sql("select value from tabSingles where doctype='System Settings' and field='enable_mcp'") or [{"value": "0"}])[0]["value"] or "0"

    def has_sm(us):
        return len(sql("select parent from `tabHas Role` where role='System Manager' and parenttype='User' and parent in (" + ",".join("'" + u + "'" for u in us) + ")"))

    def exists(dt):
        return bool(sql(f"select name from tabDocType where name='{dt}'"))

    def refusals(user_id):
        return len([x for x in audit_rows(target_name=user_id) if x.get("outcome") == "refused"])

    res, levels = {}, {}
    try:
        res["the 21 test users exist"] = len(sql("select name from tabUser where name in (" + ",".join("'" + u + "'" for u in users) + ")"))
        r = sm2.post(f"{URL}{M}frappe.core.doctype.user.user.bulk_add_roles", data={"users": json.dumps(users[:5]), "roles": json.dumps(["System Manager"])}, timeout=180)
        res["sm2 adds System Manager to 5 users (in the request)"] = tagof(r)
        before = refusals(users[0])
        r = sm2.post(f"{URL}{M}frappe.core.doctype.user.user.bulk_add_roles", data={"users": json.dumps(users), "roles": json.dumps(["System Manager"])}, timeout=180)
        info(f"UPG bulk_add_roles 21 users by sm2: {r.status_code} {(r.text or '')[:200]}; refusal rows of the first user before the job: {before}")
        ran = False
        for _ in range(40):                 # the job of the long queue (more than 20 users) runs in a worker; its refusal writes one more row for the first user
            if has_sm(users):
                break
            if refusals(users[0]) > before:
                ran = True
                break
            time.sleep(3)
        res["the background job ran and was refused"] = ran
        res["users who got System Manager"] = has_sm(users)
        r = sm2.post(f"{URL}{M}frappe.core.doctype.user.user.bulk_remove_roles", data={"users": json.dumps([OWNER]), "roles": json.dumps(["System Manager"])}, timeout=180)
        res["sm2 removes System Manager from the owner"] = "refused" if r.status_code >= 400 else "ok"      # owner_guard answers first (OWNER_ACCOUNT)
        res["the owner keeps System Manager"] = has_sm([OWNER]) == 1
        r = sm2.put(f"{URL}/api/resource/System Settings/System Settings", json={"enable_mcp": 0 if mcp0 == "1" else 1}, timeout=120)
        res["sm2 switches MCP"] = tagof(r)
        res["MCP switch unchanged"] = ((sql("select value from tabSingles where doctype='System Settings' and field='enable_mcp'") or [{"value": "0"}])[0]["value"] or "0") == mcp0
        if exists("MCP Access Role"):
            r = sm2.put(f"{URL}/api/resource/System Settings/System Settings", json={"additional_mcp_roles": [{"role": "Sales User"}]}, timeout=120)
            res["sm2 lets Sales User use MCP"] = tagof(r)
            res["MCP roles unchanged"] = not sql("select name from `tabMCP Access Role` where parent='System Settings' and role='Sales User'")
        if exists("Custom Icon"):
            r = sm2.post(f"{URL}/api/resource/Custom Icon", json={"icon_name": f"upg-{TAG}", "svg": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 8 8"><circle cx="4" cy="4" r="3"/></svg>'}, timeout=120)
            res["sm2 saves a Custom Icon"] = tagof(r)
            res["no Custom Icon saved"] = not sql(f"select name from `tabCustom Icon` where icon_name='upg-{TAG}'")
        if exists("Flow Provider"):
            # a provider Flow knows (its own validation answers before the PARIS rule): one not on the site yet, else a change of an existing one
            have = {x["name"] for x in sql("select name from `tabFlow Provider`")}
            free = [p_ for p_ in ("cerebras", "groq", "mistral", "deepseek", "xai") if p_ not in have]
            if free:
                r = sm2.post(f"{URL}/api/resource/Flow Provider", json={"provider": free[0], "enabled": 0}, timeout=120)
                if r.status_code < 400:
                    bench("frappe.delete_doc", args=["Flow Provider", free[0]], kwargs={"force": 1, "ignore_missing": 1})
            else:
                r = sm2.put(f"{URL}/api/resource/Flow Provider/cerebras", json={"enabled": 0}, timeout=120)
            info(f"UPG sm2 Flow Provider: {r.status_code} {(r.text or '')[:200]}")
            res["sm2 saves a Flow Provider"] = tagof(r)
        comp = first("Company")
        r = sm2.post(f"{URL}{M}frappe.utils.print_format_generator.render_jinja_template", data={"template": "{{ frappe.db.count('Sales Invoice') }}", "doctype": "Company", "docname": comp}, timeout=120)
        res["sm2 renders a Jinja template of his own"] = tagof(r) if "not whitelisted" not in (r.text or "").lower() else "ACCESS_OWNER_ONLY"
        for dt, f in (("Sales Order Item", "valuation_rate"), ("Sales Order Item", "gross_profit"), ("Quotation Item", "valuation_rate"), ("Quotation Item", "gross_profit"),
                      ("Item Standard Cost", "standard_rate")):
            if exists(dt):
                rows = sql(f"select value from `tabProperty Setter` where doc_type='{dt}' and field_name='{f}' and property='permlevel'")
                levels[f"{dt}.{f}"] = rows[0]["value"] if rows else None
    finally:
        sql("delete from `tabHas Role` where parenttype='User' and role='System Manager' and parent in (" + ",".join("'" + u + "'" for u in users) + ")")
        bench("frappe.db.set_single_value", args=["System Settings", "enable_mcp", int(mcp0 or 0)])
        sql("delete from `tabMCP Access Role` where parent='System Settings' and role='Sales User'") if exists("MCP Access Role") else None
        sql(f"delete from `tabCustom Icon` where icon_name='upg-{TAG}'") if exists("Custom Icon") else None
    info(f"UPG {res}; cost field levels {levels}")
    want = {"the 21 test users exist": 21, "sm2 adds System Manager to 5 users (in the request)": "ACCESS_OWNER_ONLY", "the background job ran and was refused": True,
            "users who got System Manager": 0, "sm2 removes System Manager from the owner": "refused", "the owner keeps System Manager": True,
            "sm2 switches MCP": "ACCESS_OWNER_ONLY", "MCP switch unchanged": True, "sm2 lets Sales User use MCP": "ACCESS_OWNER_ONLY", "MCP roles unchanged": True,
            "sm2 saves a Custom Icon": "ACCESS_OWNER_ONLY", "no Custom Icon saved": True, "sm2 saves a Flow Provider": "ACCESS_OWNER_ONLY",
            "sm2 renders a Jinja template of his own": "ACCESS_OWNER_ONLY"}
    R.check("A2_UPG01_a_non_owner_cannot_use_the_new_role_mcp_icon_flow_and_template_endpoints", res, {k: v for k, v in want.items() if k in res})
    R.check("A2_UPG02_the_new_cost_fields_are_level_two", levels, {k: "2" for k in levels})


# ---------------------------------------------------------------------------------------------------------------- main
def run():
    only = [x for x in os.environ.get("A2_SECTIONS", "").replace(" ", "").split(",") if x]
    if only == ["smoke"]:
        sec_smoke()
        return
    if not setup():
        R.not_tested("RepairA2", f"an owner is already designated: {designated_owner()}")
        return
    r = S.put(SETTINGS, json={"owner_account": OWNER, "limit_change_reason": f"TEST RepairA2 designates the TEST owner {TAG}"}, timeout=120)
    R.check("A2_00_administrator_designates_the_test_owner", {"ok": r.status_code < 400, "owner": designated_owner()}, {"ok": True, "owner": OWNER})
    if mode_now() != "enforce":
        set_mode("enforce", "switch on")
    secret = bench("frappe.twofactor.get_otpsecret_for_", args=[OWNER]).strip().strip("'\"")
    bench("frappe.installer.update_site_config", args=["paris_webauthn_origin", URL.rstrip("/")])      # D-062: the owner's devices are passkeys of this origin
    CTX["sm2"], CTX["acc"] = login(SM2), login(ACC)
    R.check("A2_01_mode_enforce_secret_and_actors", {"mode": mode_now(), "secret": len(secret) >= 16, "sm2": bool(CTX["sm2"]), "acc": bool(CTX["acc"])},
            {"mode": "enforce", "secret": True, "sm2": True, "acc": True})
    # D-066 (coordinator decision A/B): the TEST owner designates the TEST emergency approver, who registers his own passkey; every lowering below is approved by it
    try:
        EH.prepare_approver(f"A2 suite {TAG}")
    except Exception as e:  # noqa: BLE001
        R.check("A2_02_the_test_emergency_approver_is_ready", f"error: {' '.join(str(e).split())[:400]}", "ready")
    for name, fn in (("d065", sec_d065), ("d066", sec_d066), ("re", sec_re)):
        if not only or name in only:
            try:
                fn(secret)
            except Exception as e:  # noqa: BLE001
                R.check(f"{name}_error", f"error: {' '.join(str(e).split())[:500]}", "no error")
    # the older sections test the pre-D-065 code-only cases: they run under an emergency binding_off approved by the approver's passkey (policy edit, docs section 15)
    binding_flag(0)
    sections = [("smoke", sec_smoke), ("nf1", lambda: sec_nf1(secret)), ("scan", lambda: sec_scan(secret)), ("proof", lambda: sec_proof(secret)), ("nf4", lambda: sec_nf4(secret)),
                ("ra14", lambda: sec_ra14(secret)), ("ra15", lambda: sec_ra15(secret)),
                ("nf3", lambda: _granted_all(["Report", "Custom HTML Block", "Web Page", "Print Format", "Letter Head", "Notification", "Web Form", "Dashboard Chart", "Number Card",
                                              "DocType Layout", "Website Script", "Navbar Settings", "Website Settings"], lambda: sec_nf3(secret))),
                ("low", lambda: sec_low(secret)), ("ra5", lambda: sec_ra5(secret)), ("screen", lambda: sec_screen(secret)), ("recovery", lambda: sec_recovery(secret)), ("passkey", lambda: sec_passkey(secret)), ("binding", lambda: sec_binding(secret)),
                ("inert", lambda: sec_inert(secret)), ("cost2", lambda: sec_cost2(secret)), ("enrol", lambda: sec_enrol(secret)), ("rc3", lambda: sec_rc3(secret)), ("rc3b", lambda: sec_rc3b(secret)), ("routes", lambda: sec_routes(secret)), ("figures", lambda: sec_figures(secret)), ("automation", lambda: sec_automation(secret)), ("rd", lambda: sec_rd(secret)),
                ("redis", lambda: sec_redis(secret)), ("jobs", lambda: sec_jobs(secret)), ("upg", sec_upg)]
    for name, fn in sections:
        if only and name not in only:
            continue
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            R.check(f"{name}_error", f"error: {' '.join(str(e).split())[:500]}", "no error")
    bench("frappe.db.set_single_value", args=["PARIS Settings", "owner_account", None])
    set_mode("audit", "end of the suite")
    R.check("A2_Z01_the_site_is_left_without_a_designated_owner_in_audit_mode", {"owner": designated_owner(), "mode": mode_now()}, {"owner": None, "mode": "audit"})
    set_mode("enforce", "the workflow's mode is restored")


def _granted_all(doctypes, fn):
    try:
        for dt in doctypes:
            grant(dt)
        return fn()
    finally:
        ungrant_all()


def cleanup():
    unbind()
    for u in USERS:
        bench("frappe.delete_doc", args=["User", u], kwargs={"force": 1, "ignore_missing": 1})


def main():
    try:
        run()
    except Exception as e:  # noqa: BLE001
        R.check("repairA2_error", f"error: {' '.join(str(e).split())[:500]}", "no error")
        try:
            bench("frappe.db.set_single_value", args=["PARIS Settings", "owner_account", None])
        except Exception:  # noqa: BLE001
            pass
    if os.environ.get("A2_SECTIONS", "") != "smoke":
        try:
            cleanup()
        except Exception as e:  # noqa: BLE001
            info(f"cleanup problem: {str(e)[:200]}")
    R.finish("paris_d041_repairA2.json")


if __name__ == "__main__":
    main()
