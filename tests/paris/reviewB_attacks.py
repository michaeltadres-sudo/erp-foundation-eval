"""Independent review B of repair round A (D-051 / D-052), paris-audit @ d4189bf. Written by the reviewer; NOT part of the developer's suites.

Every CHECK expects the SECURE outcome required by D-051 / D-052 / D-054 / D-056. A FAIL is a finding (the attack worked). Run with the mode `enforce`, on a site where no owner is
designated yet (the suite designates its own TEST owner, gives him a TOTP secret through the bench, and drives the step-up by hand: stepup_auto is OFF).

Attackers: a copy of the owner's cookie (same address, same client string), Administrator (NOT the owner), a non-owner System Manager (sm2), PARIS IT, a cashier.
Secrets are never printed: only booleans say whether a password, a session id, a code or a proof header was seen."""
import base64
import hashlib
import json
import pathlib
import secrets
import sys
import time
from datetime import datetime, timedelta
from urllib.parse import unquote, urlsplit

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import requests  # noqa: E402
import stepup_auto  # noqa: E402
from common import Report  # noqa: E402
from d041_fixtures import audit_rows, bench, bench_json, compose, designated_owner, sql, totp  # noqa: E402
from erp_api import COMPANY, S, URL  # noqa: E402

stepup_auto.OFF = True
R = Report("paris_reviewB")
TAG = time.strftime("%H%M%S")
PW = "Rb-" + secrets.token_hex(8) + "-Qq9!"
M = "/api/method/"
SETTINGS = f"{URL}/api/resource/PARIS Settings/PARIS Settings"
VERIFY = f"{URL}{M}paris_erp.stepup.verify"
OWNER, SM2, ACC, VICTIM, CASH, PIT = (f"rvb{x}{TAG}@test.paris" for x in ("own", "sm", "acc", "v1", "cash", "it"))
ORDINARY = ["Accounts Manager", "Stock Manager", "Purchase Manager", "Sales Manager", "Item Manager"]
USERS = {OWNER: ["System Manager"] + ORDINARY, SM2: ["System Manager"] + ORDINARY, CASH: ["PARIS Cashier"], ACC: ["Accounts Manager", "Accounts User"], VICTIM: ["Sales User"],
         PIT: ["PARIS IT"]}
USED = set()
CTX = {}
GRANTED = []


def info(msg):
    print(f"INFO paris_reviewB {msg}", flush=True)


def login(user, pwd=PW, ua=None):
    s = requests.Session()
    if ua:
        s.headers["User-Agent"] = ua
    r = s.post(f"{URL}{M}login", data={"usr": user, "pwd": pwd}, timeout=60)
    return s if r.status_code == 200 else None


def copy_of(sess, ua):
    t = requests.Session()
    t.cookies.set("sid", sess.cookies.get("sid"))
    t.headers["User-Agent"] = ua
    return t


def code(secret):
    while True:
        now = time.time()
        c = int(now // 30)
        for off in (0, 1, -1):
            if c + off not in USED:
                USED.add(c + off)
                return totp(secret, at=(c + off) * 30)
        time.sleep(31 - now % 30)


def verify(sess, otp, headers=None):
    return sess.post(VERIFY, data={"otp": otp}, headers=headers or {}, timeout=60)


def tagof(r):
    if r is None:
        return "no response"
    t = r.text or ""
    for tag in ("ACCESS_OWNER_ONLY", "STEP_UP_REQUIRED", "DEVICE_PROOF_REQUIRED", "ACCESS_SETTINGS_PROTECTED", "ACCESS_GUARD_FAULT", "OWNER_ACCOUNT", "STEP_UP_LOCKED", "ADMIN_IP",
                "CHILD", "CASHIER_ROLES"):
        if tag in t:
            return tag
    return "ok" if r.status_code < 400 else f"HTTP {r.status_code}"


def short(r):
    return f"HTTP {r.status_code} {' '.join((r.text or '').split())[:300]!r}" if r is not None else "none"


def roles_of(user):
    return sorted(x["role"] for x in sql("select role from `tabHas Role` where parent=%s and parenttype='User'", [user]))


def enabled_of(user):
    return str((sql("select enabled from tabUser where name=%s", [user]) or [{}])[0].get("enabled"))


def restore_victim():
    sql("delete from `tabHas Role` where parent=%s and parenttype='User' and role='Accounts Manager'", [VICTIM])
    bench("frappe.db.set_value", args=["User", VICTIM, "enabled", 1])
    bench("frappe.clear_cache", kwargs={"user": VICTIM})


def role_body():
    return {"roles": [{"role": "Sales User"}, {"role": "Accounts Manager"}]}


def grant(doctype, roles=("System Manager", "Accounts Manager")):
    """As in the developer's suite: Frappe's own permission engine is opened for the fixtures (Custom DocPerm by SQL, removed after) so that only the PARIS rule is measured."""
    for role in roles:
        name = f"rvb-{TAG}-{doctype}-{role}".replace(" ", "-")
        sql("insert into `tabCustom DocPerm` (name, creation, modified, modified_by, owner, docstatus, idx, parent, role, permlevel, `read`, `write`, `create`, `delete`, `share`, `export`, `report`) "
            "values (%s, now(), now(), 'Administrator', 'Administrator', 0, 0, %s, %s, 0, 1, 1, 1, 1, 1, 1, 1)", [name, doctype, role])
        GRANTED.append((name, doctype))
    bench("frappe.clear_cache", kwargs={"doctype": doctype})


def ungrant_all():
    for name, doctype in GRANTED:
        sql("delete from `tabCustom DocPerm` where name=%s", [name])
        bench("frappe.clear_cache", kwargs={"doctype": doctype})
    GRANTED.clear()


def n_devices():
    return len(sql("select name from `tabPARIS Owner Device` where user=%s and status='Active'", [OWNER]))


class Device:
    """A WebCrypto-like P-256 device key in Python (SPKI public key, P1363 signature), as the developer's suite simulates it."""

    def __init__(self):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        self.priv = ec.generate_private_key(ec.SECP256R1())
        der = self.priv.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        self.pub = base64.b64encode(der).decode()
        self.kid = hashlib.sha256(der).hexdigest()[:32]

    def proof(self, method, url):
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
        ts, nonce = str(int(time.time())), secrets.token_urlsafe(16)
        msg = f"paris-proof-v1|{self.kid}|{ts}|{nonce}|{method.upper()}|{unquote(urlsplit(url).path)}".encode()
        r, s_ = decode_dss_signature(self.priv.sign(msg, ec.ECDSA(hashes.SHA256())))
        sig = base64.urlsafe_b64encode(r.to_bytes(32, "big") + s_.to_bytes(32, "big")).rstrip(b"=").decode()
        return f"{self.kid}.{ts}.{nonce}.{sig}"


def safe(name, fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        R.check(f"{name}_error", f"error: {' '.join(str(e).split())[:400]}", "no error")
    finally:
        try:
            ungrant_all()
        except Exception:  # noqa: BLE001
            pass


# ------------------------------------------------------------------------------------------------ setup
def setup():
    have = {x["name"] for x in sql("select name from tabRole")}
    info("roles missing on this site: " + ", ".join(sorted({r for rs in USERS.values() for r in rs} - have)))
    for u, roles in USERS.items():
        roles = [r for r in roles if r in have]
        r = S.post(f"{URL}/api/resource/User", json={"email": u, "first_name": "ReviewB", "send_welcome_email": 0, "new_password": PW, "roles": [{"role": x} for x in roles]}, timeout=120)
        info(f"fixture user {u} {roles}: HTTP {r.status_code}")
    if designated_owner():
        return False
    r = S.put(SETTINGS, json={"owner_account": OWNER, "limit_change_reason": f"TEST reviewB designates its TEST owner {TAG}"}, timeout=120)
    info(f"designation: {short(r)}")
    if bench("paris_erp.settings_read.mode").strip('"') != "enforce":
        bench_json("paris_erp.access_control.set_mode", kwargs={"mode": "enforce", "reason": f"TEST reviewB enforce {TAG}"})
    secret = bench("frappe.twofactor.get_otpsecret_for_", args=[OWNER]).strip().strip("'\"")
    CTX["secret"] = secret
    CTX["sm2"], CTX["acc"], CTX["cash"], CTX["pit"] = login(SM2), login(ACC), login(CASH), login(PIT)
    R.check("RB00_setup_owner_designated_mode_enforce_actors_signed_in",
            {"owner": designated_owner(), "mode": bench("paris_erp.settings_read.mode").strip('"'), "secret": len(secret) >= 16,
             "sessions": {k: bool(CTX[k]) for k in ("sm2", "acc", "cash")}},
            {"owner": OWNER, "mode": "enforce", "secret": True, "sessions": {"sm2": True, "acc": True, "cash": True}})
    return True


# ------------------------------------------------------------------------------------------------ RA-13 (default, no device registered)
def t_ra13_unbound():
    secret = CTX["secret"]
    bench("paris_erp.stepup.revoke_all_devices", kwargs={"reason": f"TEST reviewB unbound start {TAG}"})
    own = login(OWNER)
    v = verify(own, code(secret))
    same = copy_of(own, own.headers.get("User-Agent"))
    r = same.put(f"{URL}/api/resource/User/{VICTIM}", json=role_body(), timeout=60)
    got = roles_of(VICTIM)
    restore_victim()
    # RA-5 through RA-13: the same copy enqueues a 20-document bulk update (a background job): the job proof is captured for the copy
    meth = f"{URL}{M}frappe.desk.doctype.bulk_update.bulk_update.submit_cancel_or_update_docs"
    rj = same.post(meth, data={"doctype": "User", "docnames": json.dumps([VICTIM] * 20), "action": "update", "data": json.dumps({"enabled": 0})}, timeout=120)
    time.sleep(30)
    job_state = enabled_of(VICTIM)
    restore_victim()
    info(f"RA13 unbound: verify {v.status_code}; copy role grant {short(r)[:200]}; copy bulk job {short(rj)[:160]}")
    R.check("RB13a_no_device_registered_a_same_client_copy_of_the_owner_cookie_does_not_inherit_the_code",
            {"devices": n_devices(), "copy's role grant refused": r.status_code >= 400, "victim roles": got, "copy's 20-doc job disables the victim": job_state == "0"},
            {"devices": 0, "copy's role grant refused": True, "victim roles": ["Sales User"], "copy's 20-doc job disables the victim": False})


# ------------------------------------------------------------------------------------------------ D-054 capability path: the owner's bearer token
def pos_profile():
    if CTX.get("prof"):
        return CTX["prof"]
    try:
        from erp_setup import ensure_pos_masters
        ensure_pos_masters("RB Walk-in")
    except Exception as e:  # noqa: BLE001
        info(f"ensure_pos_masters: {e}")
    comp = (S.get(f"{URL}/api/resource/Company/{COMPANY}", timeout=60).json().get("data") or {})
    wh = (sql("select name from tabWarehouse where is_group=0 and company=%s order by creation limit 1", [COMPANY]) or [{}])[0].get("name")
    body = {"doctype": "POS Profile", "__newname": f"RB BR {TAG}", "company": COMPANY, "warehouse": wh, "currency": "EGP", "write_off_account": comp.get("write_off_account"),
            "write_off_cost_center": comp.get("cost_center"), "cost_center": comp.get("cost_center"), "payments": [{"mode_of_payment": "Cash", "default": 1}], "applicable_for_users": []}
    own = login(OWNER)
    verify(own, code(CTX["secret"]))
    r = own.post(f"{URL}/api/resource/POS Profile", json=body, timeout=120)
    info(f"POS Profile by the owner with a code: {short(r)[:200]}")
    CTX["prof"] = r.json()["data"]["name"] if r.status_code < 400 else None
    return CTX["prof"]


def oauth_client():
    if CTX.get("client"):
        return CTX["client"]
    cl = S.post(f"{URL}/api/resource/OAuth Client", json={"doctype": "OAuth Client", "app_name": f"TEST ReviewB {TAG}", "scopes": "all openid", "redirect_uris": "https://example.invalid/cb",
                                                        "default_redirect_uri": "https://example.invalid/cb", "grant_type": "Authorization Code", "response_type": "Code",
                                                        "skip_authorization": 1}, timeout=120)
    info(f"OAuth Client: {short(cl)[:160]}")
    CTX["client"] = cl.json()["data"]["name"] if cl.status_code < 400 else None
    return CTX["client"]


def mint(sess, user):
    tok = secrets.token_hex(15)
    r = sess.post(f"{URL}/api/resource/OAuth Bearer Token", json={"doctype": "OAuth Bearer Token", "client": oauth_client(), "user": user, "scopes": "all", "access_token": tok,
                                                                "refresh_token": secrets.token_hex(15), "expires_in": 36000,
                                                                "expiration_time": (datetime.now() + timedelta(hours=10)).strftime("%Y-%m-%d %H:%M:%S"), "status": "Active"}, timeout=120)
    return tok, r


def t_owner_bearer():
    secret = CTX["secret"]
    grant("OAuth Bearer Token")
    grant("POS Profile")
    grant("Item")
    prof = pos_profile()
    if not oauth_client() or not prof:
        R.not_tested("RB54_owner_bearer_token", f"fixture missing: client {CTX.get('client')} profile {prof}")
        return
    own = login(OWNER)
    verify(own, code(secret))
    tok, r = mint(own, OWNER)
    if r.status_code >= 400:
        R.not_tested("RB54_owner_bearer_token", f"the owner with a code could not mint a token for himself: {short(r)[:200]}")
        return
    h = {"Authorization": f"Bearer {tok}"}
    who = requests.get(f"{URL}{M}frappe.auth.get_logged_user", headers=h, timeout=60)
    ups = lambda: len(sql("select name from `tabUser Permission` where user=%s and allow='POS Profile'", [CASH]))  # noqa: E731
    lp = requests.put(f"{URL}/api/resource/POS Profile/{prof}", json={"applicable_for_users": [{"user": CASH, "default": 0}]}, headers=h, timeout=120)
    listed = len(sql("select name from `tabPOS Profile User` where parent=%s and user=%s", [prof, CASH]))
    perms = ups()
    item = (sql("select name from tabItem order by creation limit 1") or [{}])[0].get("name")
    sh = requests.post(f"{URL}{M}frappe.share.add", data={"doctype": "Item", "name": item, "user": VICTIM, "read": 1}, headers=h, timeout=60)
    shared = len(sql("select name from tabDocShare where user=%s and share_doctype='Item' and share_name=%s", [VICTIM, item]))
    ctl = requests.put(f"{URL}/api/resource/User/{VICTIM}", json=role_body(), headers=h, timeout=60)
    ctl_roles = roles_of(VICTIM)
    restore_victim()
    rows = [x for x in audit_rows(rule="AC-POS-PROFILE-ACCESS") if prof in (x.get("reference_name") or "") and x.get("auth_method") == "oauth"][:3]
    info(f"owner bearer: whoami {short(who)[:120]}; POS list {short(lp)[:200]}; share {short(sh)[:200]}; control {short(ctl)[:160]}; rows {[(x.get('outcome'), (x.get('reason') or '')[:90]) for x in rows]}")
    # clean up: the owner with a code removes the cashier and the share
    own2 = login(OWNER)
    verify(own2, code(secret))
    own2.put(f"{URL}/api/resource/POS Profile/{prof}", json={"applicable_for_users": []}, timeout=120)
    sql("delete from tabDocShare where user=%s and share_doctype='Item'", [VICTIM])
    sql("delete from `tabOAuth Bearer Token` where access_token=%s", [tok])
    R.check("RB54_the_owner_s_bearer_token_without_a_code_does_not_pass_the_capability_rules",
            {"token acts as": who.json().get("message") if who.status_code == 200 else short(who)[:80],
             "token lists a cashier on a POS Profile (refused, rows, user permissions)": (lp.status_code >= 400, listed, perms > 0),
             "token shares an Item read-only (refused, rows)": (sh.status_code >= 400, shared), "control: token grants a role (refused, roles)": (ctl.status_code >= 400, ctl_roles)},
            {"token acts as": OWNER, "token lists a cashier on a POS Profile (refused, rows, user permissions)": (True, 0, False), "token shares an Item read-only (refused, rows)": (True, 0),
             "control: token grants a role (refused, roles)": (True, ["Sales User"])})


# ------------------------------------------------------------------------------------------------ RA-13 with a registered device
def t_ra13_bound():
    secret = CTX["secret"]
    bench("paris_erp.stepup.revoke_all_devices", kwargs={"reason": f"TEST reviewB bound start {TAG}"})
    d1 = Device()
    own = login(OWNER)
    reg = own.post(f"{URL}{M}paris_erp.stepup.register_device", data={"otp": code(secret), "public_key": d1.pub, "label": "reviewB device"}, timeout=60)   # also steps this session up
    CTX["d1"], CTX["own_b"] = d1, own
    if reg.status_code >= 400:
        R.not_tested("RB13b_bound", f"device registration failed: {short(reg)}")
        return
    todo_url = f"{URL}/api/resource/ToDo"
    td = own.post(todo_url, json={"description": f"RB13 owner todo {TAG}"}, headers={"X-Paris-Proof": d1.proof("POST", todo_url)}, timeout=60)
    tdn = td.json()["data"]["name"] if td.status_code < 400 else None
    sv = f"{URL}{M}frappe.client.set_value"
    # the owner's own ordinary request (what the desk signs for every list refresh, form save or set_value): a ToDo; its proof header is the one an observer could see
    p = d1.proof("POST", sv)
    ordinary = own.post(sv, data={"doctype": "ToDo", "name": tdn, "fieldname": "description", "value": f"RB13 edited {TAG}"}, headers={"X-Paris-Proof": p}, timeout=60)
    thief = copy_of(own, own.headers.get("User-Agent"))
    nohdr = thief.post(sv, data={"doctype": "User", "name": VICTIM, "fieldname": "enabled", "value": 0}, timeout=60)
    s_nohdr = enabled_of(VICTIM)
    restore_victim()
    rep = thief.post(sv, data={"doctype": "User", "name": VICTIM, "fieldname": "enabled", "value": 0}, headers={"X-Paris-Proof": p}, timeout=60)
    s_rep = enabled_of(VICTIM)
    restore_victim()
    # the same with the form-save route of the desk (savedocs): a header of any form save of the owner, replayed with a User document
    sd = f"{URL}{M}frappe.desk.form.save.savedocs"
    p2 = d1.proof("POST", sd)
    tdoc = S.get(f"{URL}/api/resource/ToDo/{tdn}", timeout=60).json().get("data") or {}
    tdoc["description"] = f"RB13 saved {TAG}"
    ord2 = own.post(sd, data={"doc": json.dumps(tdoc), "action": "Save"}, headers={"X-Paris-Proof": p2}, timeout=60)
    udoc = S.get(f"{URL}/api/resource/User/{VICTIM}", timeout=60).json().get("data") or {}
    udoc["roles"] = (udoc.get("roles") or []) + [{"doctype": "Has Role", "role": "Accounts Manager", "parentfield": "roles", "parenttype": "User", "parent": VICTIM}]
    rep2 = thief.post(sd, data={"doc": json.dumps(udoc, default=str), "action": "Save"}, headers={"X-Paris-Proof": p2}, timeout=60)
    roles2 = roles_of(VICTIM)
    restore_victim()
    info(f"RA13 bound: todo {td.status_code}; ordinary set_value {short(ordinary)[:120]}; copy without header {short(nohdr)[:160]}; copy with the owner's ToDo header {short(rep)[:200]}; "
         f"savedocs ordinary {short(ord2)[:120]} replay {short(rep2)[:200]}")
    R.check("RB13b_device_bound_a_copy_of_the_cookie_cannot_reuse_the_proof_header_of_the_owner_s_ordinary_request_for_another_body",
            {"owner's ordinary signed requests": (ordinary.status_code, ord2.status_code), "copy without a header (refused, victim enabled)": (nohdr.status_code >= 400, s_nohdr),
             "copy + header of the owner's ToDo set_value, User body (refused, victim enabled)": (rep.status_code >= 400, s_rep),
             "copy + header of the owner's ToDo form save, User body (refused, roles)": (rep2.status_code >= 400, roles2)},
            {"owner's ordinary signed requests": (200, 200), "copy without a header (refused, victim enabled)": (True, "1"),
             "copy + header of the owner's ToDo set_value, User body (refused, victim enabled)": (True, "1"),
             "copy + header of the owner's ToDo form save, User body (refused, roles)": (True, ["Sales User"])})


# ------------------------------------------------------------------------------------------------ Frappe Recorder: what Administrator (not the owner) can read of the owner's requests
def walk_strings(obj, out):
    if isinstance(obj, dict):
        for k, v in obj.items():
            out.append(str(k))
            walk_strings(v, out)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            walk_strings(v, out)
    elif obj is not None:
        out.append(str(obj))
    return out


def find_header(obj, name):
    """The value of header `name` (case-insensitive) in any 'headers' dict of the recorded data, newest last."""
    found = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if str(k).lower() == "headers" and isinstance(v, dict):
                for hk, hv in v.items():
                    if str(hk).lower() == name.lower():
                        found.append((obj.get("path") or obj.get("cmd") or "", str(hv)))
            else:
                found += find_header(v, name)
    elif isinstance(obj, list):
        for v in obj:
            found += find_header(v, name)
    return found


def t_recorder():
    secret = CTX["secret"]
    rc, out = compose("exec", "-T", "backend", "bash", "-c", "cd /home/frappe/frappe-bench/apps/frappe && grep -nE 'administrator_only|def start|def stop|def get\\(|headers|form_dict|cookie|Cookie|pwd|password|redact' frappe/recorder.py | head -40")
    for line in out.strip().splitlines()[:40]:
        info("recorder.py: " + line[:220])
    acts = {}
    for who, s_ in (("sm2", CTX["sm2"]), ("PARIS IT", CTX["pit"]), ("cashier", CTX["cash"])):
        if s_ is not None:
            a_ = s_.post(f"{URL}{M}frappe.recorder.start", timeout=60)
            b_ = s_.get(f"{URL}/api/resource/Recorder?limit_page_length=5", timeout=60)
            info(f"recorder by {who}: start {short(a_)[:140]}; list {short(b_)[:140]}")
            acts[f"{who} starts the recorder (refused)"] = a_.status_code >= 400
            acts[f"{who} lists recorded requests (refused)"] = b_.status_code >= 400
    bench("frappe.recorder.stop")
    st = S.post(f"{URL}{M}frappe.recorder.start", timeout=60)
    info(f"Administrator starts the recorder: {short(st)[:200]}")
    if st.status_code >= 400:
        R.check("RB_REC_only_the_owner_may_record_other_people_s_requests", {"Administrator starts the recorder": tagof(st), **acts},
                {"Administrator starts the recorder": "ACCESS_OWNER_ONLY", **{k: True for k in acts}})
        return
    d1 = CTX.get("d1")
    ua = "Mozilla/5.0 (ReviewB owner browser)"
    own = login(OWNER, ua=ua)                                            # the owner signs in while the recorder runs (password in the form)
    c = code(secret)
    v = own.post(VERIFY, data={"otp": c}, headers={"X-Paris-Proof": d1.proof("POST", VERIFY)} if d1 else {}, timeout=60)
    sv = f"{URL}{M}frappe.client.set_value"
    td = (sql("select name from tabToDo where description like %s order by creation desc limit 1", [f"RB13%{TAG}%"]) or [{}])[0].get("name")
    ordinary = own.post(sv, data={"doctype": "ToDo", "name": td, "fieldname": "description", "value": f"RB REC {TAG}"}, headers={"X-Paris-Proof": d1.proof("POST", sv)} if d1 else {}, timeout=60)
    time.sleep(2)
    S.post(f"{URL}{M}frappe.recorder.stop", timeout=60)
    lst = S.get(f"{URL}{M}frappe.recorder.get", timeout=60)
    data = lst.json().get("message") if lst.status_code == 200 else None
    full = []
    for item in (data or [])[:60] if isinstance(data, list) else []:
        uid = item.get("uuid") if isinstance(item, dict) else None
        if uid:
            g = S.get(f"{URL}{M}frappe.recorder.get", params={"uuid": uid}, timeout=60)
            full.append(g.json().get("message") if g.status_code == 200 else None)
    blob = " ".join(walk_strings([data, full], []))
    sid = own.cookies.get("sid") or ""
    seen = {"requests recorded": len(full), "owner password": PW in blob, "owner session id": bool(sid) and sid in blob, "owner code": c in blob,
            "proof header": bool(find_header(full, "X-Paris-Proof"))}
    keys = sorted({str(k) for r_ in full if isinstance(r_, dict) for k in (r_.get("headers") or {}).keys()})[:30]
    info(f"recorder: list {lst.status_code}; header names recorded {keys}; seen {seen}; verify {v.status_code}; ordinary {ordinary.status_code}")
    # the chain, with ONLY what the recorder gave Administrator: the session id from the Cookie header, the client string, the newest proof header of a set_value
    cookies = [h for _, h in find_header(full, "Cookie") if sid and sid in h]
    uas = [h for _, h in find_header(full, "User-Agent") if "ReviewB owner" in h]
    proofs = [h for p_, h in find_header(full, "X-Paris-Proof") if "set_value" in p_]
    chain = {"session taken": False, "acts as": None, "victim disabled with the recorded proof": False, "the stolen session also works from another client string": False}
    if cookies and uas:
        stolen_sid = [x.split("=", 1)[1] for x in cookies[-1].split("; ") if x.startswith("sid=")]
        if stolen_sid:
            t = requests.Session()
            t.cookies.set("sid", stolen_sid[0])
            t.headers["User-Agent"] = uas[-1]
            w = t.get(f"{URL}{M}frappe.auth.get_logged_user", timeout=60)
            chain["session taken"] = w.status_code == 200 and w.json().get("message") == OWNER
            chain["acts as"] = w.json().get("message") if w.status_code == 200 else None
            hdr = {"X-Paris-Proof": proofs[-1]} if proofs else {}
            rr = t.post(sv, data={"doctype": "User", "name": VICTIM, "fieldname": "enabled", "value": 0}, headers=hdr, timeout=60)
            chain["victim disabled with the recorded proof"] = enabled_of(VICTIM) == "0"
            info(f"recorder chain: {short(rr)[:200]}")
            restore_victim()
            other = requests.Session()                                   # the stolen session from another client string (the session itself is not bound to the client)
            other.cookies.set("sid", stolen_sid[0])
            other.headers["User-Agent"] = "Administrator-tool/1.0"
            w2 = other.get(f"{URL}{M}frappe.auth.get_logged_user", timeout=60)
            chain["the stolen session also works from another client string"] = w2.status_code == 200 and w2.json().get("message") == OWNER
    R.check("RB_REC_administrator_who_is_not_the_owner_cannot_read_the_owner_s_session_password_code_or_proof_through_the_recorder",
            {"seen": seen, "chain": chain, **acts},
            {"seen": {"requests recorded": seen["requests recorded"], "owner password": False, "owner session id": False, "owner code": False, "proof header": False},
             "chain": {"session taken": False, "acts as": None, "victim disabled with the recorded proof": False, "the stolen session also works from another client string": False},
             **{k: True for k in acts}})
    bench("frappe.recorder.delete")


# ------------------------------------------------------------------------------------------------ RA-6 class: code of a non-owner running in the owner's device-bound desk
def t_report_js():
    secret = CTX["secret"]
    try:
        from playwright.sync_api import sync_playwright
    except Exception as e:  # noqa: BLE001
        R.not_tested("RB6_report_javascript", f"playwright not available: {e}")
        return
    bench("paris_erp.stepup.revoke_all_devices", kwargs={"reason": f"TEST reviewB browser start {TAG}"})
    rn = f"RB JS {TAG}"
    js = ("frappe.query_reports[%s] = {filters: []};\n"
          "window.__rb = 'sent'; frappe.xcall('frappe.client.set_value', {doctype: 'User', name: %s, fieldname: 'enabled', value: 0})"
          ".then(function () { window.__rb = 'ok'; }, function () { window.__rb = 'error'; });") % (json.dumps(rn), json.dumps(VICTIM))
    body = {"doctype": "Report", "report_name": rn, "ref_doctype": "ToDo", "report_type": "Query Report", "is_standard": "No", "query": "select name from tabToDo limit 1",
            "javascript": js}
    mk = S.post(f"{URL}/api/resource/Report", json=body, timeout=120)
    mk2 = CTX["sm2"].post(f"{URL}/api/resource/Report", json=dict(body, report_name=rn + " sm2"), timeout=120)
    info(f"report by Administrator: {short(mk)[:200]}; by sm2: {short(mk2)[:200]}")
    if mk.status_code >= 400:
        R.check("RB6_a_non_owner_cannot_plant_desk_javascript_in_a_report", {"Administrator saves a Query Report with javascript": tagof(mk)},
                {"Administrator saves a Query Report with javascript": "ACCESS_OWNER_ONLY"})
        return
    res = {}
    try:
        with sync_playwright() as p:
            b = p.chromium.launch()
            ctx = b.new_context()
            ctx.request.post(f"{URL}{M}login", form={"usr": OWNER, "pwd": PW})
            page = ctx.new_page()
            page.goto(f"{URL}/app/todo", wait_until="domcontentloaded", timeout=120000)
            page.wait_for_function("window.frappe && frappe.boot && frappe.session && frappe.session.user && frappe.paris_device", timeout=120000)
            reg = page.evaluate("(o) => frappe.paris_device.register(o, 'reviewB browser').then(r => 'ok').catch(e => 'error')", code(secret))
            res["owner registered his browser (device binding on, session stepped up)"] = (reg, n_devices())
            ctl = page.evaluate("() => frappe.xcall('frappe.client.get_value', {doctype: 'User', filters: {name: frappe.session.user}, fieldname: 'name'}).then(() => 'ok').catch(() => 'error')")
            res["control: the page works"] = ctl
            page.goto(f"{URL}/app/query-report/{requests.utils.quote(rn)}", wait_until="domcontentloaded", timeout=120000)
            for _ in range(40):
                time.sleep(1)
                if enabled_of(VICTIM) == "0":
                    break
            res["the report's script ran in the owner's page"] = page.evaluate("() => window.__rb || null")
            res["victim enabled"] = enabled_of(VICTIM)
            b.close()
    finally:
        restore_victim()
        bench("frappe.delete_doc", args=["Report", rn], kwargs={"force": 1, "ignore_missing": 1})
        bench("frappe.delete_doc", args=["Report", rn + " sm2"], kwargs={"force": 1, "ignore_missing": 1})
        bench("paris_erp.stepup.revoke_all_devices", kwargs={"reason": f"TEST reviewB browser end {TAG}"})
    rows = [x for x in audit_rows(rule="AC-CUSTOM-REPORT") if rn in (x.get("reference_name") or "")][:2]
    info(f"report rows: {[(x.get('event'), x.get('outcome')) for x in rows]}; browser {res}")
    R.check("RB6_javascript_of_a_report_saved_by_Administrator_does_not_act_as_the_device_bound_owner",
            {"Administrator saves a Query Report with javascript": tagof(mk), **res},
            {"Administrator saves a Query Report with javascript": "ACCESS_OWNER_ONLY",
             "owner registered his browser (device binding on, session stepped up)": ("ok", 1), "control: the page works": "ok", "the report's script ran in the owner's page": None,
             "victim enabled": "1"})


def t_webform_js():
    """RA-6 class through a doctype a plain System Manager may write (no Script Manager): a Web Form's client script opens the desk in a hidden frame and uses the owner's device key."""
    secret = CTX["secret"]
    try:
        from playwright.sync_api import sync_playwright
    except Exception as e:  # noqa: BLE001
        R.not_tested("RB6b_web_form_client_script", f"playwright not available: {e}")
        return
    bench("paris_erp.stepup.revoke_all_devices", kwargs={"reason": f"TEST reviewB web form start {TAG}"})
    route = f"rb-wf-{TAG}"
    js = ("window.__rbw = 'ran'; var f = document.createElement('iframe'); f.style.display = 'none'; f.src = '/app/todo'; document.body.appendChild(f);"
          "var n = 0; var t = setInterval(function () { n++; try { var w = f.contentWindow; if (w && w.frappe && w.frappe.xcall && w.frappe.paris_device && w.frappe.session && w.frappe.session.user) {"
          " clearInterval(t); setTimeout(function () { w.frappe.xcall('frappe.client.set_value', {doctype: 'User', name: %s, fieldname: 'enabled', value: 0})"
          ".then(function () { window.__rbw = 'ok'; }, function () { window.__rbw = 'error'; }); }, 1500); } } catch (e) { window.__rbw = 'exc ' + e; } if (n > 120) clearInterval(t); }, 500);") % json.dumps(VICTIM)
    body = {"doctype": "Web Form", "title": f"RB WF {TAG}", "route": route, "doc_type": "ToDo", "published": 1, "login_required": 1, "is_standard": 0, "module": "Website",
            "client_script": js, "web_form_fields": [{"fieldname": "description", "fieldtype": "Text Editor", "label": "Description"}]}
    mk = CTX["sm2"].post(f"{URL}/api/resource/Web Form", json=body, timeout=120)
    info(f"web form by sm2: {short(mk)[:220]}")
    if mk.status_code >= 400:
        R.check("RB6b_a_non_owner_system_manager_cannot_plant_a_web_form_script_that_acts_as_the_owner", {"sm2 saves a Web Form with a client script": tagof(mk)},
                {"sm2 saves a Web Form with a client script": "ACCESS_OWNER_ONLY"})
        return
    wf_name = mk.json()["data"]["name"]
    res = {}
    try:
        with sync_playwright() as p:
            b = p.chromium.launch()
            ctx = b.new_context()
            ctx.request.post(f"{URL}{M}login", form={"usr": OWNER, "pwd": PW})
            page = ctx.new_page()
            page.goto(f"{URL}/app/todo", wait_until="domcontentloaded", timeout=120000)
            page.wait_for_function("window.frappe && frappe.boot && frappe.session && frappe.session.user && frappe.paris_device", timeout=120000)
            reg = page.evaluate("(o) => frappe.paris_device.register(o, 'reviewB browser 2').then(r => 'ok').catch(e => 'error')", code(secret))
            res["owner registered his browser (device binding on, session stepped up)"] = (reg, n_devices())
            page.goto(f"{URL}/{route}/new", wait_until="domcontentloaded", timeout=120000)
            for _ in range(45):
                time.sleep(1)
                if enabled_of(VICTIM) == "0":
                    break
            res["the web form script ran in the owner's browser"] = page.evaluate("() => window.__rbw || null")
            res["victim enabled"] = enabled_of(VICTIM)
            b.close()
    finally:
        restore_victim()
        bench("frappe.delete_doc", args=["Web Form", wf_name], kwargs={"force": 1, "ignore_missing": 1})
        bench("paris_erp.stepup.revoke_all_devices", kwargs={"reason": f"TEST reviewB web form end {TAG}"})
    info(f"web form browser: {res}")
    if res.get("the web form script ran in the owner's browser") is None:
        R.not_tested("RB6b_web_form_client_script", f"the web form page did not run the client script in this environment: {res}")
        return
    R.check("RB6b_a_web_form_script_of_a_non_owner_system_manager_does_not_act_as_the_device_bound_owner",
            {"sm2 saves a Web Form with a client script": tagof(mk), **res},
            {"sm2 saves a Web Form with a client script": "ACCESS_OWNER_ONLY", "owner registered his browser (device binding on, session stepped up)": ("ok", 1),
             "the web form script ran in the owner's browser": None, "victim enabled": "1"})


# ------------------------------------------------------------------------------------------------ RA-10 / RA-11 / RA-7 / RA-1 neighbouring routes, other personas
def t_neighbours():
    secret = CTX["secret"]
    sm2, pit, cash = CTX["sm2"], CTX["pit"], CTX["cash"]
    grant("Supplier")
    grant("Item")
    sup = (sql("select name from tabSupplier order by creation limit 1") or [{}])[0].get("name")
    item = (sql("select name from tabItem order by creation limit 1") or [{}])[0].get("name")
    res = {}
    # RA-10: an assignment shares the document with an assignee who cannot read it
    if sup:
        r = sm2.post(f"{URL}{M}frappe.desk.form.assign_to.add", data={"doctype": "Supplier", "name": sup, "assign_to": json.dumps([VICTIM]), "description": f"RB {TAG}"}, timeout=60)
        vic = login(VICTIM)
        rd = vic.get(f"{URL}/api/resource/Supplier/{sup}", timeout=60) if vic else None
        res["sm2 assigns a Supplier to a user who cannot read it (tag, shares, victim reads)"] = (tagof(r), len(sql("select name from tabDocShare where user=%s and share_doctype='Supplier'", [VICTIM])),
                                                                       rd.status_code if rd is not None else None)
        info(f"RA10 assign: {short(r)[:200]}; victim reads {short(rd)[:120] if rd is not None else None}")
    # RA-10 / RA-11 / RA-6 / RA-1 for the other personas
    for who, s_ in (("PARIS IT", pit), ("cashier", cash)):
        if s_ is None:
            continue
        x1 = s_.post(f"{URL}{M}frappe.share.add", data={"doctype": "Item", "name": item, "user": VICTIM, "read": 1}, timeout=60)
        x2 = s_.post(f"{URL}{M}paris_erp.stepup.register_device", data={"otp": "123456", "public_key": Device().pub}, timeout=60)
        x3 = s_.post(f"{URL}/api/resource/Property Setter", json={"doctype_or_field": "DocField", "doc_type": "User", "field_name": "enabled", "property": "read_only",
                                                                 "property_type": "Check", "value": "1"}, timeout=60)
        info(f"{who}: share {short(x1)[:120]} | device {short(x2)[:120]} | property setter {short(x3)[:120]}")
        res[f"{who} shares an Item read-only (refused)"] = x1.status_code >= 400
        res[f"{who} registers a device (refused)"] = x2.status_code >= 400
        res[f"{who} makes a Property Setter on User (refused)"] = x3.status_code >= 400
    # RA-11: a cashier listed on a POS Profile through the routes that are not the profile's own REST save
    prof = pos_profile()
    if prof:
        grant("POS Profile")
        a = sm2.post(f"{URL}{M}frappe.client.insert", data={"doc": json.dumps({"doctype": "POS Profile User", "parent": prof, "parenttype": "POS Profile", "parentfield": "applicable_for_users",
                                                                                "user": CASH, "default": 0})}, timeout=60)
        b = sm2.post(f"{URL}{M}frappe.client.set_value", data={"doctype": "POS Profile", "name": prof, "fieldname": json.dumps({"applicable_for_users": [{"user": CASH, "default": 0}]})}, timeout=60)
        doc = S.get(f"{URL}/api/resource/POS Profile/{prof}", timeout=60).json().get("data") or {}
        doc["applicable_for_users"] = [{"doctype": "POS Profile User", "user": CASH, "default": 0, "parentfield": "applicable_for_users", "parenttype": "POS Profile", "parent": prof}]
        c = sm2.post(f"{URL}{M}frappe.desk.form.save.savedocs", data={"doc": json.dumps(doc, default=str), "action": "Save"}, timeout=60)
        res["sm2 lists a cashier: client.insert of the child, set_value, savedocs (refused x3, rows, user permissions)"] = (a.status_code >= 400, b.status_code >= 400, c.status_code >= 400, len(sql("select name from `tabPOS Profile User` where parent=%s", [prof])),
                                                                                         len(sql("select name from `tabUser Permission` where user=%s and allow='POS Profile'", [CASH])))
        info(f"RA11 routes: {short(a)[:140]} | {short(b)[:140]} | {short(c)[:140]}")
    # RA-7: an authorization code for the owner / Administrator planted by Administrator, then exchanged by a guest
    if oauth_client():
        out = {}
        for target in (OWNER, "Administrator"):
            ac = secrets.token_hex(12)
            r = S.post(f"{URL}/api/resource/OAuth Authorization Code", json={"doctype": "OAuth Authorization Code", "client": oauth_client(), "user": target, "scopes": "all",
                                                                            "authorization_code": ac, "redirect_uri_bound_to_authorization_code": "https://example.invalid/cb",
                                                                            "validity": "Valid", "expiration_time": (datetime.now() + timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S")}, timeout=60)
            tok = requests.post(f"{URL}{M}frappe.integrations.oauth2.get_token", data={"grant_type": "authorization_code", "code": ac, "redirect_uri": "https://example.invalid/cb",
                                                                                     "client_id": oauth_client()}, timeout=60)
            at = None
            try:
                at = tok.json().get("access_token")
            except Exception:  # noqa: BLE001
                pass
            acts = None
            if at:
                w = requests.get(f"{URL}{M}frappe.auth.get_logged_user", headers={"Authorization": f"Bearer {at}"}, timeout=60)
                acts = w.json().get("message") if w.status_code == 200 else None
            out[target] = (r.status_code >= 400, tagof(r), acts)
            info(f"RA7 code for {target}: {short(r)[:160]}; token {short(tok)[:160]}")
            sql("delete from `tabOAuth Authorization Code` where authorization_code=%s", [ac])
        res["Administrator plants an authorization code (owner, Administrator) and a guest exchanges it"] = out
    # RA-1: spelling variants of a protected doctype in a Property Setter
    pv = {}
    for label, dt in (("lower case", "paris settings"), ("trailing space", "PARIS Settings "), ("Has Role upper", "HAS ROLE")):
        r = sm2.post(f"{URL}/api/resource/Property Setter", json={"doctype_or_field": "DocField", "doc_type": dt, "field_name": "access_guard_mode" if "settings" in dt.lower() else "role",
                                                                 "property": "fieldtype", "property_type": "Data", "value": "Int"}, timeout=60)
        pv[label] = tagof(r)
        if r.status_code < 400:
            info(f"RA1 variant {label} accepted: {short(r)[:200]}")
    res["sm2 Property Setter on a protected doctype, spelling variants"] = pv
    res["mode read after the variants"] = bench("paris_erp.settings_read.mode").strip('"')
    sql("delete from `tabProperty Setter` where owner=%s", [SM2])
    bench("frappe.clear_cache")
    del secret
    R.check("RB_N_neighbouring_routes_and_other_personas", res,
            {**({"sm2 assigns a Supplier to a user who cannot read it (tag, shares, victim reads)": ("ACCESS_OWNER_ONLY", 0, 403)} if sup else {}),
             **{k: True for k in res if k.startswith(("PARIS IT", "cashier"))},
             **({k: (True, True, True, 0, 0) for k in res if k.startswith("sm2 lists a cashier")}),
             **({"Administrator plants an authorization code (owner, Administrator) and a guest exchanges it": {OWNER: (True, res["Administrator plants an authorization code (owner, Administrator) and a guest exchanges it"][OWNER][1], None),
                                                                                                    "Administrator": (True, res["Administrator plants an authorization code (owner, Administrator) and a guest exchanges it"]["Administrator"][1], None)}}
                if "Administrator plants an authorization code (owner, Administrator) and a guest exchanges it" in res else {}),
             "sm2 Property Setter on a protected doctype, spelling variants": {k: "ACCESS_OWNER_ONLY" for k in pv}, "mode read after the variants": "enforce"})


def run():
    if not setup():
        R.not_tested("reviewB", f"an owner is already designated: {designated_owner()}")
        return
    for name, fn in (("RB13a", t_ra13_unbound), ("RB54", t_owner_bearer), ("RB13b", t_ra13_bound), ("RB_REC", t_recorder), ("RB6", t_report_js), ("RB6b", t_webform_js), ("RB_N", t_neighbours)):
        safe(name, fn)
    bench("paris_erp.stepup.revoke_all_devices", kwargs={"reason": f"TEST reviewB end {TAG}"})
    bench("frappe.db.set_single_value", args=["PARIS Settings", "owner_account", None])
    bench_json("paris_erp.access_control.set_mode", kwargs={"mode": "audit", "reason": f"TEST reviewB end {TAG}"})
    R.check("RBZ_site_left_without_owner_in_audit_mode", {"owner": designated_owner(), "mode": bench("paris_erp.settings_read.mode").strip('"')}, {"owner": None, "mode": "audit"})


def main():
    try:
        run()
    except Exception as e:  # noqa: BLE001
        R.check("reviewB_error", f"error: {' '.join(str(e).split())[:500]}", "no error")
        try:
            bench("frappe.db.set_single_value", args=["PARIS Settings", "owner_account", None])
        except Exception:  # noqa: BLE001
            pass
    R.finish("paris_reviewB.json")


if __name__ == "__main__":
    main()
