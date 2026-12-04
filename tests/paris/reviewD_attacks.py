"""Independent review D of repair round A2 final (paris-audit @ 8ebd35c; D-062 / D-063 re-test list). Written by the reviewer; NOT part of the developer's suites.

Every CHECK expects the SECURE outcome that D-057 / D-058 / D-062 / D-063 require. A FAIL is a finding (the attack worked) unless the report says otherwise.
Run with the mode `enforce` on a site where no owner is designated (the suite designates its own TEST owner, reads his TOTP secret through the bench and drives
step-up and passkey by hand: stepup_auto is OFF). The binding flag is switched OFF / ON from the bench inside the sections, and is OFF at the end.

Sections (env RD_SECTIONS, comma list; empty = all): first, revoke, rec, fig, auto, emerg, sched, cost, rename.
Attackers: a non-owner System Manager (sm2), a copy of the owner's cookie (same client or another), a thief holding the owner's password and authenticator
(the lost phone), a cashier. Administrator-only attacks are NOT the subject (D-059); Administrator appears only as a control.
Secrets are never printed: only booleans and tags."""
import base64
import hashlib
import json
import os
import pathlib
import secrets
import subprocess
import sys
import threading
import time
from urllib.parse import unquote, urlencode, urlsplit

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import requests  # noqa: E402
import stepup_auto  # noqa: E402
from common import Report  # noqa: E402
from d041_fixtures import SITE, audit_rows, bench, bench_json, compose, designated_owner, sql, totp  # noqa: E402
from erp_api import S, URL  # noqa: E402

stepup_auto.OFF = True
R = Report("paris_reviewD")
TAG = time.strftime("%H%M%S")
PW = "Rd-" + secrets.token_hex(8) + "-Qq9!"
M = "/api/method/"
SETTINGS = f"{URL}/api/resource/PARIS Settings/PARIS Settings"
VERIFY = f"{URL}{M}paris_erp.stepup.verify"
REGPK = f"{URL}{M}paris_erp.stepup.register_passkey"
FG = "PARIS Figures Grant"
OWNER, SM2, VICTIM, CASH, PLAIN = (f"rvd{x}{TAG}@test.paris" for x in ("own", "sm", "v1", "cash", "auto"))
ORDINARY = ["Accounts Manager", "Stock Manager", "Purchase Manager", "Sales Manager", "Item Manager", "Script Manager", "Website Manager", "Report Manager", "Workspace Manager"]
USERS = {OWNER: ["System Manager"] + ORDINARY, SM2: ["System Manager"] + ORDINARY, VICTIM: ["Sales User"], CASH: ["PARIS Cashier"], PLAIN: ["Sales User"]}
UA, UA_THIEF = "RD-Owner-Browser/1.0", "RD-Thief-Phone/9.9"
USED = set()
CTX = {}


def info(msg):
    print(f"INFO paris_reviewD {msg}", flush=True)


def login(user, pwd=PW, ua=UA):
    s = requests.Session()
    s.headers["User-Agent"] = ua
    r = s.post(f"{URL}{M}login", data={"usr": user, "pwd": pwd}, timeout=60)
    return s if r.status_code == 200 else None


def copy_of(sess, ua=None):
    t = requests.Session()
    t.cookies.set("sid", sess.cookies.get("sid"))
    t.headers["User-Agent"] = ua or sess.headers.get("User-Agent")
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


TAGS = ("AUTOMATION_IDENTITY", "CAPTURE_TOOL_CLOSED", "DEVICE_PROOF_INVALID", "DEVICE_PROOF_REQUIRED", "DEVICE_REQUIRED", "FIRST_DEVICE_WINDOW", "ACCESS_OWNER_ONLY",
        "OWNER_ONLY", "STEP_UP_LOCKED", "STEP_UP_BAD_CODE", "STEP_UP_REQUIRED", "WEBCRYPTO_RETIRED", "BAD_PAYLOAD", "ADMIN_IP", "not whitelisted", "RECOVERY")


def tagof(r):
    t = (r.text or "") if r is not None else ""
    for tag in TAGS:
        if tag in t:
            return tag
    return "ok" if r is not None and r.status_code < 400 else f"HTTP {getattr(r, 'status_code', '?')}"


def refused(r):
    return r is None or r.status_code >= 400


def reached(r):
    """The call was answered by the method (a JSON answer below 400), not a refusal or the website's HTML page."""
    return r is not None and r.status_code < 400 and "json" in (r.headers.get("Content-Type") or "")


def short(r):
    return f"{r.status_code} {' '.join((r.text or '').split())[:240]}" if r is not None else "no response"


def roles_of(user):
    return sorted(x["role"] for x in sql("select role from `tabHas Role` where parent=%s and parenttype='User'", [user]))


def restore_victim():
    sql("delete from `tabHas Role` where parent=%s and parenttype='User' and role='Accounts Manager'", [VICTIM])
    bench("frappe.clear_cache", kwargs={"user": VICTIM})


def bench_out(method, kwargs=None, args=None):
    a = ["exec", "-T", "backend", "bench", "--site", SITE, "execute", method]
    if args is not None:
        a += ["--args", repr(args)]
    if kwargs is not None:
        a += ["--kwargs", repr(kwargs)]
    rc, out = compose(*a)
    return out


def last_json(out):
    for line in reversed([x for x in (out or "").strip().splitlines() if x.strip()]):
        try:
            return json.loads(line)
        except ValueError:
            continue
    return None


def flag_now():
    return "True" if bench("paris_erp.stepup.binding_required").strip().strip('"').lower() == "true" else "False"


def set_flag(v, why):
    bench_json("paris_erp.stepup.set_binding_required", kwargs={"value": v, "reason": f"TEST reviewD {why} {TAG}"})


def set_mode(mode, why):
    return bench_json("paris_erp.access_control.set_mode", kwargs={"mode": mode, "reason": f"TEST reviewD {why} {TAG}"})


def mode_now():
    return bench("paris_erp.settings_read.mode").strip('"')


def n_active():
    return len(sql("select name from `tabPARIS Owner Device` where user=%s and status='Active'", [OWNER]))


def revoke_all(why):
    bench("paris_erp.stepup.revoke_all_devices", kwargs={"reason": f"TEST reviewD {why} {TAG}"})
    bench("paris_erp.stepup.reset_attempts", args=[OWNER])


def who_is(sess):
    r = sess.get(f"{URL}{M}frappe.auth.get_logged_user", timeout=60)
    try:
        return r.json().get("message") if r.status_code == 200 else f"HTTP {r.status_code}"
    except ValueError:
        return f"HTTP {r.status_code}"


def inner(what, arg=None):
    """tests/paris/reviewD_inner.py inside the backend container (white-box: the app's own functions in a job / request context)."""
    cmd = os.environ.get("COMPOSE", "docker compose -f frappe_docker/pwd.yml").split() + [
        "exec", "-T", "backend", "bash", "-c", f"cd /home/frappe/frappe-bench/sites && ../env/bin/python - {SITE} {what} '{json.dumps(arg or {})}'"]
    src = (pathlib.Path(__file__).resolve().parent / "reviewD_inner.py").read_text()
    p = subprocess.run(cmd, input=src, capture_output=True, text=True, timeout=600)
    for line in (p.stdout or "").splitlines():
        if line.startswith("RDINNER "):
            return json.loads(line[8:])
    info(f"inner {what}: rc={p.returncode} {(p.stdout + p.stderr)[-600:]!r}")
    return {"error": (p.stdout + p.stderr)[-300:]}


# ------------------------------------------------------------------------------------------------ passkeys (a software WebAuthn platform authenticator, ES256)
def body_of(json_=None, data=None):
    if json_ is not None:
        return json.dumps(json_).encode(), {"Content-Type": "application/json"}
    if data is not None:
        return urlencode(data).encode(), {"Content-Type": "application/x-www-form-urlencoded"}
    return b"", {}


def send(sess, method, url, json_=None, data=None, header=None):
    body, h = body_of(json_, data)
    if header:
        h["X-Paris-Proof"] = header
    return sess.request(method, url, data=body if body else None, headers=h, timeout=120)


def op_of(method, url, body):
    sp = urlsplit(url)
    target = unquote(sp.path) + ("?" + sp.query if sp.query else "")
    return hashlib.sha256(f"{method.upper()}|{target}|{hashlib.sha256(body or b'').hexdigest()}".encode()).hexdigest()[:32]


def raw_nonce(sess, op=None):
    data = {"count": 1}
    if op:
        data["op"] = op
    r = sess.post(f"{URL}{M}paris_erp.stepup.nonce", data=data, timeout=60)
    try:
        return (r.json().get("message") or {}).get("nonces", [None])[0]
    except ValueError:
        return None


class Passkey:
    def __init__(self, origin=URL):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        self.priv = ec.generate_private_key(ec.SECP256R1())
        der = self.priv.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        self.pub = base64.b64encode(der).decode()
        self.kid = hashlib.sha256(der).hexdigest()[:32]
        self.cred = base64.urlsafe_b64encode(os.urandom(16)).rstrip(b"=").decode()
        self.count = 0
        self.origin = origin.rstrip("/")
        self.rp = urlsplit(origin).hostname

    @staticmethod
    def b64u(b):
        return base64.urlsafe_b64encode(b).rstrip(b"=").decode()

    def auth_data(self, flags=0x05, count=None):
        if count is None:
            self.count += 1
            count = self.count
        return hashlib.sha256(self.rp.encode()).digest() + bytes([flags]) + count.to_bytes(4, "big")

    def client_data(self, kind, challenge):
        return json.dumps({"type": kind, "challenge": challenge, "origin": self.origin, "crossOrigin": False}).encode()

    def _sig(self, ad, cdj):
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec
        return self.priv.sign(ad + hashlib.sha256(cdj).digest(), ec.ECDSA(hashes.SHA256()))

    def register(self, sess, otp, enrol=None, signer=None, label="RD passkey"):
        n = raw_nonce(sess)
        ad = self.auth_data(flags=0x45, count=0)
        cdj = self.client_data("webauthn.create", self.b64u(hashlib.sha256(f"paris-register-wa1|{n}".encode()).digest()))
        data = {"otp": otp, "nonce": n, "public_key": self.pub, "credential_id": self.cred, "authenticator_data": self.b64u(ad), "client_data_json": self.b64u(cdj), "label": label}
        if enrol:
            data["enrolment_code"] = enrol
        header = None
        if signer is not None:
            header = signer.sign_for(sess, "POST", REGPK, body_of(data=data)[0])
        return send(sess, "POST", REGPK, data=data, header=header)

    def proof(self, method, url, body, nonce, op, kid=None):
        sp = urlsplit(url)
        target = unquote(sp.path) + ("?" + sp.query if sp.query else "")
        kid = kid or self.kid
        ch = self.b64u(hashlib.sha256(f"paris-proof-wa1|{kid}|{nonce}|{op}|{method.upper()}|{target}|{hashlib.sha256(body or b'').hexdigest()}".encode()).digest())
        ad = self.auth_data()
        cdj = self.client_data("webauthn.get", ch)
        return ".".join(["wa1", kid, nonce, self.b64u(ad), self.b64u(cdj), self.b64u(self._sig(ad, cdj))])

    def sign_for(self, sess, method, url, body):
        op = op_of(method, url, body)
        n = raw_nonce(sess, op) or f"none{secrets.token_hex(8)}"
        return self.proof(method, url, body, n, op)


def signed(sess, pk, method, url, json_=None, data=None):
    body, _h = body_of(json_, data)
    return send(sess, method, url, json_=json_, data=data, header=pk.sign_for(sess, method, url, body))


def grant_role(sess, pk=None):
    url, body = f"{URL}/api/resource/User/{VICTIM}", {"roles": [{"role": "Sales User"}, {"role": "Accounts Manager"}]}
    return signed(sess, pk, "PUT", url, json_=body) if pk else send(sess, "PUT", url, json_=body)


def verify(sess, secret, pk=None):
    data = {"otp": code(secret)}
    return signed(sess, pk, "POST", VERIFY, data=data) if pk else sess.post(VERIFY, data=data, timeout=60)


def open_window(reason, **kw):
    out = bench_out("paris_erp.stepup.open_first_device_window", kwargs=dict({"reason": reason}, **kw))
    j = last_json(out)
    return (j or {}).get("enrolment_code"), out


def window_open():
    st = bench_json("paris_erp.stepup.first_device_window_state")
    return bool(isinstance(st, dict) and st.get("open"))


def enrolled_owner(secret, why):
    """Flag-independent: the owner gets a passkey through the strictest path (bench window + enrolment code + his session + his code). Returns (passkey, session)."""
    revoke_all(why)
    enrol, _o = open_window(f"TEST reviewD {why} {TAG}")
    s = login(OWNER)
    pk = Passkey()
    r = pk.register(s, code(secret), enrol=enrol)
    bench_out("paris_erp.stepup.close_first_device_window", kwargs={"reason": f"TEST reviewD {why} {TAG}"})
    if r.status_code != 200:
        info(f"enrolled_owner {why}: {short(r)}")
        return None, None
    return pk, s


# ------------------------------------------------------------------------------------------------ setup
def setup():
    have = {x["name"] for x in sql("select name from tabRole")}
    info("roles missing on this site: " + ", ".join(sorted({r for rs in USERS.values() for r in rs} - have)))
    for u, roles in USERS.items():
        roles = [r for r in roles if r in have]
        r = S.post(f"{URL}/api/resource/User", json={"email": u, "first_name": "ReviewD", "send_welcome_email": 0, "new_password": PW, "roles": [{"role": x} for x in roles]}, timeout=120)
        info(f"fixture user {u} {roles}: HTTP {r.status_code}")
    if designated_owner():
        return False
    r = S.put(SETTINGS, json={"owner_account": OWNER, "limit_change_reason": f"TEST reviewD designates its TEST owner {TAG}"}, timeout=120)
    info(f"designation: {short(r)[:200]}")
    if mode_now() != "enforce":
        set_mode("enforce", "suite start")
    bench("frappe.installer.update_site_config", args=["paris_webauthn_origin", URL.rstrip("/")])
    CTX["secret"] = bench("frappe.twofactor.get_otpsecret_for_", args=[OWNER]).strip().strip("'\"")
    CTX["sm2"], CTX["cash"] = login(SM2), login(CASH)
    R.check("RD00_setup_owner_designated_mode_enforce_actors_signed_in",
            {"owner": designated_owner(), "mode": mode_now(), "secret": len(CTX["secret"]) >= 16, "binding flag": flag_now(),
             "sessions": {k: bool(CTX[k]) for k in ("sm2", "cash")}},
            {"owner": OWNER, "mode": "enforce", "secret": True, "binding flag": "False", "sessions": {"sm2": True, "cash": True}})
    return True


# ------------------------------------------------------------------------------------------------ 2. first-device registration
def sec_first():
    secret, sm2 = CTX["secret"], CTX["sm2"]
    # F1 flag OFF (shipped), the owner never had a device: a thief with a copy of the owner's cookie (another client) and one phished code
    revoke_all("first F1")
    set_flag(0, "first F1 flag off")
    victim = login(OWNER)
    thief = copy_of(victim, UA_THIEF)
    tpk = Passkey()
    r = tpk.register(thief, code(secret), label="RD thief")
    g = grant_role(thief, tpk) if r.status_code == 200 else None
    info(f"RD_F1 thief register {short(r)[:200]}; grant {short(g)[:120] if g is not None else None}")
    res = {"thief registration refused": refused(r), "thief grants a role with it": tagof(g) if g is not None else "not reached", "victim roles": roles_of(VICTIM)}
    restore_victim()
    R.check("RD_F1_flag_off_no_device_a_copied_cookie_and_a_phished_code_cannot_enrol_a_first_passkey", res,
            {"thief registration refused": True, "thief grants a role with it": "not reached", "victim roles": ["Sales User"]})
    revoke_all("first F1 end")
    # F2 flag ON: no window -> nothing; inside a window: cookie + phished code without the enrolment code -> nothing; wrong enrolment codes close it
    set_flag(1, "first F2 flag on")
    try:
        res = {}
        victim = login(OWNER)
        res["no window: copy + code registers"] = tagof(Passkey().register(copy_of(victim, UA_THIEF), code(secret)))
        res["no window: verify with a code"] = tagof(verify(login(OWNER), secret))
        res["sm2 opens a window through the web (refused)"] = refused(sm2.post(f"{URL}{M}paris_erp.stepup.open_first_device_window", data={"reason": "TEST reviewD web attempt"}, timeout=60))
        enrol, _o = open_window(f"TEST reviewD F2 {TAG}")
        res["window: copy + phished code, no enrolment code"] = tagof(Passkey().register(copy_of(victim, UA_THIEF), code(secret)))
        res["window: copy + phished code + guessed enrolment code"] = tagof(Passkey().register(copy_of(victim, UA_THIEF), code(secret), enrol="ABCD-EFGH-JKLM-NPQR"))
        res["window: copy + phished code + another guess"] = tagof(Passkey().register(copy_of(victim, UA_THIEF), code(secret), enrol="ZZZZ-YYYY-XXXX-WWWW"))
        res["window: sm2 with the right enrolment code (refused)"] = refused(Passkey().register(sm2, code(secret), enrol=enrol))
        res["window closed after three failures"] = not window_open()
        res["devices"] = n_active()
        R.check("RD_F2_flag_on_window_cookie_and_phished_code_cannot_enrol_without_the_enrolment_code", res,
                {"no window: copy + code registers": "FIRST_DEVICE_WINDOW", "no window: verify with a code": "DEVICE_REQUIRED",
                 "sm2 opens a window through the web (refused)": True, "window: copy + phished code, no enrolment code": "FIRST_DEVICE_WINDOW",
                 "window: copy + phished code + guessed enrolment code": "FIRST_DEVICE_WINDOW", "window: copy + phished code + another guess": "FIRST_DEVICE_WINDOW", "window: sm2 with the right enrolment code (refused)": True,
                 "window closed after three failures": True, "devices": 0})
        # F3 parallel registrations in one window with the right enrolment code: exactly one device; after use, no second; IP limit is an extra layer
        enrol, _o = open_window(f"TEST reviewD F3 {TAG}")
        sessions = [login(OWNER) for _ in range(6)]
        codes = [code(secret) for _ in range(3)]
        pks = [Passkey() for _ in range(6)]
        out = {}

        def go(i):
            out[i] = pks[i].register(sessions[i], codes[i % 3], enrol=enrol).status_code
        th = [threading.Thread(target=go, args=(i,)) for i in range(6)]
        for t in th:
            t.start()
        for t in th:
            t.join()
        winners = [i for i, v in out.items() if v == 200]
        after_use = tagof(Passkey().register(login(OWNER), code(secret), enrol=enrol))
        res = {"parallel registrations accepted": len(winners), "active devices": n_active(), "window open after use": window_open(),
               "a further registration with the used code (unsigned)": after_use}
        R.check("RD_F3_six_parallel_registrations_in_one_window_make_exactly_one_device_and_nothing_after", res,
                {"parallel registrations accepted": 1, "active devices": 1, "window open after use": False,
                 "a further registration with the used code (unsigned)": "DEVICE_PROOF_REQUIRED"})
        # F4 no unprotected period: a window cannot be opened while a device exists; window for another address; an expired window
        busy = bench_out("paris_erp.stepup.open_first_device_window", kwargs={"reason": f"TEST reviewD F4 busy {TAG}"})
        revoke_all("first F4")
        enrol, _o = open_window(f"TEST reviewD F4 ip {TAG}", ips=["203.0.113.77"])
        ipres = tagof(Passkey().register(login(OWNER), code(secret), enrol=enrol))
        bench_out("paris_erp.stepup.close_first_device_window", kwargs={"reason": f"TEST reviewD F4 {TAG}"})
        bench("frappe.installer.update_site_config", args=["paris_first_device_window_seconds", 20])
        enrol, _o = open_window(f"TEST reviewD F4 expiry {TAG}")
        time.sleep(25)
        expired = tagof(Passkey().register(login(OWNER), code(secret), enrol=enrol))
        bench("frappe.installer.update_site_config", args=["paris_first_device_window_seconds", 0])
        res = {"open a window while a device exists": "already has an active device" in busy, "window for another address, right enrolment code": ipres,
               "expired window, right enrolment code": expired, "after revoke-all: verify": tagof(verify(login(OWNER), secret)), "devices": n_active()}
        R.check("RD_F4_no_unprotected_period_busy_window_other_address_expiry_after_revoke_all", res,
                {"open a window while a device exists": True, "window for another address, right enrolment code": "FIRST_DEVICE_WINDOW",
                 "expired window, right enrolment code": "FIRST_DEVICE_WINDOW", "after revoke-all: verify": "DEVICE_REQUIRED", "devices": 0})
        # F5 the owner is alerted at once of an enrolment (desk notification)
        pk, s = enrolled_owner(secret, "first F5")
        notes = sql("select name from `tabNotification Log` where for_user=%s and document_type='PARIS Owner Device' and document_name=%s", [OWNER, pk.kid if pk else "-"])
        R.check("RD_F5_every_first_device_enrolment_alerts_the_owner_in_his_desk", {"enrolled": bool(pk), "desk notification": bool(notes)}, {"enrolled": True, "desk notification": True})
    finally:
        set_flag(0, "first end")
        bench_out("paris_erp.stepup.close_first_device_window", kwargs={"reason": f"TEST reviewD first end {TAG}"})
        revoke_all("first end")


# ------------------------------------------------------------------------------------------------ 3. revocation of devices and sessions
def sec_revoke():
    secret = CTX["secret"]
    set_flag(1, "revoke flag on")
    try:
        p1, s0 = enrolled_owner(secret, "revoke P1")
        if not p1:
            R.not_tested("RD_V1_revoke_one_device", "the owner could not enrol")
            return
        p2 = Passkey()
        r2 = p2.register(s0, code(secret), signer=p1, label="RD P2")
        s1 = login(OWNER)
        v1 = verify(s1, secret, p1)                       # S1 stepped up with P1
        n1 = [raw_nonce(s1) for _ in range(3)]            # nonces issued to S1 before the revocation
        s2 = login(OWNER)
        v2 = verify(s2, secret, p2)                       # S2 stepped up with P2
        s1copy = copy_of(s1)
        rv = signed(s2, p2, "POST", f"{URL}{M}paris_erp.stepup.revoke_device", data={"kid": p1.kid, "otp": code(secret)})
        keys_now = bench("frappe.cache.get_keys", args=["paris_proof_nonce2:"])
        left = [n for n in n1 if n and n in keys_now]
        s3 = login(OWNER)
        res = {"P2 approved by P1": r2.status_code, "S1 / S2 stepped up": (v1.status_code, v2.status_code), "revoke P1 from S2": rv.status_code,
               "S1 still signed in": who_is(s1) == OWNER, "copy of S1 still signed in": who_is(s1copy) == OWNER, "S1 nonces left": len(left),
               "S2 (other device) still signed in": who_is(s2) == OWNER,
               "revoked P1 verifies on a new session": tagof(verify(s3, secret, p1)), "revoked P1 signs a role grant on a new session": tagof(grant_role(login(OWNER), p1)),
               "P2 still works": grant_role(s2, p2).status_code, "victim roles": roles_of(VICTIM)}
        restore_victim()
        R.check("RD_V1_revoking_one_device_ends_its_sessions_and_nonces_and_its_key_is_refused_on_a_new_session", res,
                {"P2 approved by P1": 200, "S1 / S2 stepped up": (200, 200), "revoke P1 from S2": 200, "S1 still signed in": False, "copy of S1 still signed in": False,
                 "S1 nonces left": 0, "S2 (other device) still signed in": True, "revoked P1 verifies on a new session": "DEVICE_PROOF_INVALID",
                 "revoked P1 signs a role grant on a new session": "DEVICE_PROOF_INVALID", "P2 still works": 200, "victim roles": ["Accounts Manager", "Sales User"]})
        # V2 a session that used P2 longer ago than the step-up window (record expired) is NOT ended by revoke-all: it holds no power (reported as a limit)
        bench("frappe.installer.update_site_config", args=["paris_stepup_window", 20])
        s_old = login(OWNER)
        verify(s_old, secret, p2)
        time.sleep(25)
        s_live = login(OWNER)
        verify(s_live, secret, p2)
        revoke_all("revoke V2 revoke-all")
        res = {"session stepped up within the window ended": who_is(s_live) != OWNER, "session whose step-up record expired still signed in (limit)": who_is(s_old) == OWNER,
               "that old session acts": tagof(grant_role(s_old, p2)), "after revoke-all: P2 on a new session": tagof(verify(login(OWNER), secret, p2)),
               "after revoke-all: code only (flag ON)": tagof(verify(login(OWNER), secret))}
        bench("frappe.installer.update_site_config", args=["paris_stepup_window", 0])
        R.check("RD_V2_revoke_all_ends_live_sessions_and_nothing_acts_afterwards", res,
                {"session stepped up within the window ended": True, "session whose step-up record expired still signed in (limit)": True,
                 "that old session acts": "DEVICE_PROOF_INVALID", "after revoke-all: P2 on a new session": "DEVICE_PROOF_INVALID", "after revoke-all: code only (flag ON)": "DEVICE_REQUIRED"})
    finally:
        bench("frappe.installer.update_site_config", args=["paris_stepup_window", 0])
        set_flag(0, "revoke end")
        revoke_all("revoke end")


# ------------------------------------------------------------------------------------------------ 1. recovery after device loss
def rstatus(name):
    return (sql("select status, failed_attempts from `tabPARIS Owner Recovery` where name=%s", [name]) or [{}])[0]


def recovery_cycle(secret, why, reset_totp=0):
    """bench: a second-person code, start, wait for the CI delay, complete. Returns (recovery name, completion output)."""
    out = bench_json("paris_erp.recovery.set_second_person_secret", kwargs={"reason": f"TEST reviewD {why} {TAG}"})
    c2 = out.get("code") if isinstance(out, dict) else None
    st = bench_json("paris_erp.recovery.start", kwargs={"reason": f"TEST reviewD the owner lost his phone {why} {TAG}", "reset_totp": reset_totp})
    rec = st.get("recovery") if isinstance(st, dict) else None
    return rec, c2


def sec_rec():
    secret, sm2 = CTX["secret"], CTX["sm2"]
    bench("frappe.installer.update_site_config", args=["paris_recovery_delay_seconds", 60])
    bench("frappe.installer.update_site_config", args=["paris_ci_site", 1])
    try:
        for flag in (0, 1):
            _sec_rec(secret, sm2, flag)
        _rec_race(secret)
    finally:
        set_flag(0, "rec end")
        bench("frappe.installer.update_site_config", args=["paris_ci_site", 0])
        bench("frappe.installer.update_site_config", args=["paris_recovery_delay_seconds", 0])
        for r in sql("select name from `tabPARIS Owner Recovery` where status='Waiting'"):
            bench("paris_erp.recovery.cancel_bench", kwargs={"recovery": r["name"], "reason": f"TEST reviewD end {TAG}"})
        revoke_all("rec end")


def _sec_rec(secret, sm2, flag):
    sfx = "flag_on" if flag else "flag_off"
    set_flag(flag, f"rec {sfx}")
    pk, own = enrolled_owner(secret, f"rec {sfx}")
    if not pk:
        R.not_tested(f"RD_R1_{sfx}", "the owner could not enrol")
        return
    # before the loss: a stepped-up session, its copy, nonces, an API key
    s_old = login(OWNER)
    verify(s_old, secret, pk)
    stolen_cookie = copy_of(s_old, UA_THIEF)
    for _ in range(3):
        raw_nonce(s_old)
    since = bench("frappe.utils.now").strip('"')
    rec, c2 = recovery_cycle(secret, f"R1 {sfx}")
    alerts_at_start = sql("select name from `tabNotification Log` where for_user=%s and creation >= %s and (subject like %s or document_type='PARIS Owner Recovery')",
                          [OWNER, since, "%ecover%"])
    # takeover attempts during the delay
    tries = {"sm2 cancels": sm2.post(f"{URL}{M}paris_erp.recovery.cancel", data={"recovery": rec}, timeout=60),
             "stolen cookie (no code) cancels": stolen_cookie.post(f"{URL}{M}paris_erp.recovery.cancel", data={"recovery": rec}, timeout=60),
             "sm2 REST edit not_before": sm2.put(f"{URL}/api/resource/PARIS Owner Recovery/{rec}", json={"not_before": "2000-01-01 00:00:00"}, timeout=60),
             "owner (passkey) REST edit not_before": signed(s_old, pk, "PUT", f"{URL}/api/resource/PARIS Owner Recovery/{rec}", json_={"not_before": "2000-01-01 00:00:00"}),
             "owner (passkey) v2 PATCH status": signed(s_old, pk, "PATCH", f"{URL}/api/v2/document/PARIS Owner Recovery/{rec}", json_={"status": "Completed"}),
             "sm2 web complete": sm2.post(f"{URL}{M}paris_erp.recovery.complete", data={"recovery": rec, "second_person_secret": c2}, timeout=60),
             "sm2 v2 complete": sm2.post(f"{URL}/api/v2/method/paris_erp.recovery.complete", data={"recovery": rec, "second_person_secret": c2}, timeout=60)}
    info(f"RD_R1 {sfx}: " + "; ".join(f"{k}: {short(v)[:110]}" for k, v in tries.items()))
    att = {k: refused(v) for k, v in tries.items()}
    att["status"] = rstatus(rec).get("status")
    early = bench_out("paris_erp.recovery.complete", kwargs={"recovery": rec, "second_person_secret": c2})
    att["bench complete before the delay"] = "Not before" in early
    R.check(f"RD_R1_{sfx}_during_the_delay_nobody_but_the_owner_stops_shortens_or_completes_a_recovery", att,
            dict({k: True for k in tries}, **{"status": "Waiting", "bench complete before the delay": True}))
    R.check(f"RD_R2_{sfx}_the_owner_is_alerted_in_his_desk_when_a_recovery_starts", {"desk notification at start": bool(alerts_at_start)}, {"desk notification at start": True})
    time.sleep(62)
    done = bench_out("paris_erp.recovery.complete", kwargs={"recovery": rec, "second_person_secret": c2})
    again = bench_out("paris_erp.recovery.complete", kwargs={"recovery": rec, "second_person_secret": c2})
    keys = {p: bench("frappe.cache.get_keys", args=[p]) for p in ("paris_stepup_at:", "paris_proof_nonce2:", "paris_jobproof:")}
    state = {"completed": rstatus(rec).get("status"), "second completion refused": (last_json(again) or {}).get("status") != "Completed",
             "old session still the owner": who_is(s_old) == OWNER, "stolen cookie still the owner": who_is(stolen_cookie) == OWNER, "active devices": n_active(),
             "old passkey on a new session": tagof(verify(login(OWNER), secret, pk)),
             "cache left": {k: v.strip() not in ("", "[]", "rc=0") for k, v in keys.items()}}
    info(f"R3 {sfx}: complete {done.strip()[-300:]!r}")
    # the lost phone: the thief has the password and the authenticator app (reset_totp=0). After the recovery he signs in first and tries to enrol his own passkey
    thief = login(OWNER, ua=UA_THIEF)
    tpk = Passkey()
    tr = tpk.register(thief, code(secret), label="RD thief after recovery") if thief else None
    tg = grant_role(thief, tpk) if tr is not None and tr.status_code == 200 else None
    info(f"RD_R3 {sfx} thief: {short(tr)[:200] if tr is not None else 'no login'}")
    state["thief (password + authenticator) enrolment refused"] = refused(tr)
    state["thief grants a role"] = tagof(tg) if tg is not None else "not reached"
    state["victim roles"] = roles_of(VICTIM)
    restore_victim()
    R.check(f"RD_R3_{sfx}_after_a_recovery_everything_old_is_revoked_and_the_lost_phone_cannot_re_enrol", state,
            {"completed": "Completed", "second completion refused": True, "old session still the owner": False, "stolen cookie still the owner": False, "active devices": 0,
             "old passkey on a new session": "DEVICE_PROOF_INVALID",
             "cache left": {"paris_stepup_at:": False, "paris_proof_nonce2:": False, "paris_jobproof:": False},
             "thief (password + authenticator) enrolment refused": True,
             "thief grants a role": "not reached", "victim roles": ["Sales User"]})
    # the "device stolen, cut it off now" command (bench revoke_all_devices) has the same question
    pk2, _s = enrolled_owner(secret, f"rec revoke {sfx}")
    revoke_all(f"rec stolen {sfx}")
    thief = login(OWNER, ua=UA_THIEF)
    tpk = Passkey()
    tr = tpk.register(thief, code(secret), label="RD thief after revoke-all") if thief else None
    info(f"RD_R4 {sfx} thief: {short(tr)[:200] if tr is not None else 'no login'}")
    R.check(f"RD_R4_{sfx}_after_revoke_all_devices_the_stolen_phone_cannot_re_enrol", {"thief enrolment refused": refused(tr), "devices": n_active()},
            {"thief enrolment refused": True, "devices": 0})
    revoke_all(f"rec {sfx} end")


def sec_race():
    """The race alone (run 3): the CI delay keys, two signed-in owner sessions (what a real owner has), two racing completions."""
    bench("frappe.installer.update_site_config", args=["paris_recovery_delay_seconds", 60])
    bench("frappe.installer.update_site_config", args=["paris_ci_site", 1])
    try:
        CTX["race_sessions"] = [login(OWNER), login(OWNER, ua=UA_THIEF)]
        _rec_race(CTX["secret"])
    finally:
        set_flag(0, "race end")
        bench("frappe.installer.update_site_config", args=["paris_ci_site", 0])
        bench("frappe.installer.update_site_config", args=["paris_recovery_delay_seconds", 0])
        for r in sql("select name from `tabPARIS Owner Recovery` where status='Waiting'"):
            bench("paris_erp.recovery.cancel_bench", kwargs={"recovery": r["name"], "reason": f"TEST reviewD race end {TAG}"})
        revoke_all("race end")


def _rec_race(secret):
    """Two bench completions of one recovery with the right code at the same moment: one wins, the code is used once."""
    set_flag(1, "rec race")
    rec, c2 = recovery_cycle(secret, "race")
    time.sleep(62)
    res = {}
    th = [threading.Thread(target=lambda k=k: res.update({k: json.dumps(inner("complete", {"recovery": rec, "code": c2}))})) for k in ("a", "b")]
    for t in th:
        t.start()
    for t in th:
        t.join()
    won = [k for k, v in res.items() if (json.loads(v).get("result") or {}).get("status") == "Completed"]
    for k, v in res.items():
        info(f"RD_R5 completion {k}: {' '.join(v.split())[-420:]!r}")
    info(f"RD_R5 after the race: row {sql('select status, failed_attempts, closed_by from `tabPARIS Owner Recovery` where name=%s', [rec])}; active devices {n_active()}; "
         f"rows {[(json.loads(x.get('details') or '{}').get('step'), x.get('outcome')) for x in audit_rows(rule='AC-OWNER-RECOVERY') if x.get('reference_name') == rec]}")
    R.check("RD_R5_two_racing_completions_one_wins_and_the_code_is_used_once",
            {"winners": len(won), "status": rstatus(rec).get("status"),
             "code left": bool(sql("select name from `__Auth` where doctype='PARIS Owner Recovery' and name='second_person'"))},
            {"winners": 1, "status": "Completed", "code left": False})


# ------------------------------------------------------------------------------------------------ NEW-A2-1 figures grant through a copied cookie (flag ON and OFF)
def fg_post(sess, user, route="rest", header=None, pk=None):
    body = {"doctype": FG, "user": user, "reason": f"TEST reviewD figures grant for the branch {TAG}"}
    if route == "v2":
        url, j, d = f"{URL}/api/v2/document/{FG}", body, None
    elif route == "client.insert":
        url, j, d = f"{URL}{M}frappe.client.insert", None, {"doc": json.dumps(body)}
    elif route == "savedocs":
        url, j, d = f"{URL}{M}frappe.desk.form.save.savedocs", None, {"doc": json.dumps(dict(body, __islocal=1, name=f"new-paris-figures-grant-{secrets.token_hex(3)}")), "action": "Save"}
    else:
        url, j, d = f"{URL}/api/resource/{FG}", body, None
    if pk is not None:
        return signed(sess, pk, "POST", url, json_=j, data=d)
    return send(sess, "POST", url, json_=j, data=d, header=header)


def fg_row(user):
    return bool(sql("select name from `tabPARIS Figures Grant` where name=%s", [user]))


def fg_drop(user):
    sql("delete from `tabPARIS Figures Grant` where name=%s", [user])


def sec_fig():
    secret = CTX["secret"]
    routes = ("rest", "v2", "client.insert", "savedocs")
    # flag ON, the owner has a passkey and stepped up with it a moment ago: a copy of his cookie, same client and another client, no proof
    set_flag(1, "fig flag on")
    try:
        pk, _s = enrolled_owner(secret, "fig")
        own = login(OWNER)
        verify(own, secret, pk)
        res = {}
        for label, sess in (("same-client copy", copy_of(own)), ("other-client copy", copy_of(own, UA_THIEF))):
            for route in routes:
                fg_drop(CASH)
                r = fg_post(sess, CASH, route)
                res[f"{label} {route}"] = (refused(r), fg_row(CASH))
                info(f"RD_W1 {label} {route}: {short(r)[:140]}")
        fg_drop(CASH)
        r = fg_post(copy_of(own), CASH, "rest", header=pk.sign_for(own, "POST", f"{URL}/api/resource/{FG}", body_of(json_={"doctype": FG, "user": CASH, "reason": "x"})[0]))
        res["copy with a proof made for another body"] = (refused(r), fg_row(CASH))
        ok = fg_post(own, CASH, "rest", pk=pk)
        res["control: the owner signs with his passkey"] = (ok.status_code, fg_row(CASH))
        fg_drop(CASH)
        exp = {f"{lab} {rt}": (True, False) for lab in ("same-client copy", "other-client copy") for rt in routes}
        exp["copy with a proof made for another body"] = (True, False)
        exp["control: the owner signs with his passkey"] = (200, True)
        R.check("RD_W1_flag_on_a_copied_owner_cookie_cannot_make_a_figures_grant_on_any_route", res, exp)
    finally:
        set_flag(0, "fig end")
        revoke_all("fig end")
    # flag OFF, no device (shipped default): the owner steps up with his code; a same-client copy of the cookie within the 5 minutes
    own = login(OWNER)
    verify(own, secret)
    fg_drop(CASH)
    r = fg_post(copy_of(own), CASH, "rest")
    res = {"same-client copy, flag OFF, owner has no passkey": (refused(r), fg_row(CASH))}
    info(f"RD_W2: {short(r)[:160]}")
    fg_drop(CASH)
    R.check("RD_W2_flag_off_no_device_a_same_client_copy_cannot_make_a_figures_grant", res, {"same-client copy, flag OFF, owner has no passkey": (True, False)})


# ------------------------------------------------------------------------------------------------ NEW-A2-2 automations never run as the owner (flag ON; dev ran flag OFF)
def flow_doc(title, actions, automation_user=None, run_as="Automation User", condition=None, trigger="Doc Created"):
    d = {"doctype": "Automation Flow", "title": f"RD {title} {TAG} {secrets.token_hex(2)}", "document_type": "ToDo", "enabled": 1, "trigger_type": trigger,
         "run_as": run_as, "condition": condition, "stop_on_error": 0, "actions": [dict({"step_type": "Action", "target": "trigger"}, **a) for a in actions]}
    if automation_user:
        d["automation_user"] = automation_user
    return d


def sec_auto():
    secret, sm2 = CTX["secret"], CTX["sm2"]
    grant = [{"action_type": "CreateDocument", "params": json.dumps({"doctype": FG, "values": {"user": CASH, "reason": f"TEST reviewD made by an automation {TAG}"}})}]
    out = {}
    set_flag(1, "auto flag on")
    try:
        for mode in ("audit", "enforce"):
            set_mode(mode, f"auto {mode}")
            pk, s = enrolled_owner(secret, f"auto {mode}")
            verify(s, secret, pk)
            plain_owner = login(OWNER)
            res = {}
            # A1 the owner's own flow (passkey-signed), run_as Triggering User, fired by his ordinary session
            for label, creator, run_as, fire in (("owner's flow, Triggering User, fired by the owner", "owner", "Triggering User", "owner"),
                                                 ("owner's flow, Document Owner, owner's ToDo updated by sm2", "owner", "Document Owner", "sm2-update"),
                                                 ("sm2's flow, Document Owner, owner's ToDo updated by sm2", "sm2", "Document Owner", "sm2-update")):
                marker = f"RD fires {secrets.token_hex(3)}"
                trig = "Doc Updated" if fire == "sm2-update" else "Doc Created"
                fd = flow_doc("ident", grant, run_as=run_as, condition=f"doc.description == {marker!r}", trigger=trig)
                fr = signed(s, pk, "POST", f"{URL}/api/resource/Automation Flow", json_=fd) if creator == "owner" else sm2.post(f"{URL}/api/resource/Automation Flow", json=fd, timeout=60)
                flow = (fr.json().get("data") or {}).get("name") if fr.status_code < 400 else None
                if not flow:
                    res[label] = {"flow saved": tagof(fr)}
                    continue
                fg_drop(CASH)
                fired = None
                if fire == "owner":
                    fired = plain_owner.post(f"{URL}/api/resource/ToDo", json={"description": marker}, timeout=60).status_code
                else:
                    td = plain_owner.post(f"{URL}/api/resource/ToDo", json={"description": "RD pre " + marker}, timeout=60)
                    tname = (td.json().get("data") or {}).get("name") if td.status_code < 400 else None
                    fired = sm2.put(f"{URL}/api/resource/ToDo/{tname}", json={"description": marker}, timeout=60).status_code if tname else "no todo"
                time.sleep(30)
                runs = sql("select r.status, r.user, left(r.error_summary, 40) as err, (select count(*) from `tabAutomation Run Step` x where x.parent=r.name) as steps "
                           "from `tabAutomation Run` r where r.automation=%s", [flow])
                res[label] = {"fired": fired, "runs as the owner with a step": len([x for x in runs if x.get("user") == OWNER and int(x.get("steps") or 0)]),
                              "grant made": fg_row(CASH), "runs": [(x.get("status"), x.get("user") == OWNER, x.get("err")) for x in runs][:3]}
                sql("update `tabAutomation Flow` set enabled=0 where name=%s", [flow])
                fg_drop(CASH)
            out[mode] = res
            info(f"RD_Y {mode}: {json.dumps(res)[:1500]}")
            revoke_all(f"auto {mode} end")
        set_mode("enforce", "auto end")
        ok = True
        for mode, res in out.items():
            for label, v in res.items():
                if "flow saved" in v:
                    ok = ok and (v["flow saved"] in ("ACCESS_OWNER_ONLY",) and label.startswith("sm2") and mode == "enforce")
                else:
                    ok = ok and v["runs as the owner with a step"] == 0 and not v["grant made"]
        R.check("RD_Y1_flag_on_no_automation_runs_as_the_owner_triggering_user_or_document_owner_audit_and_enforce",
                {"no run as the owner and no grant": ok, "detail": out}, {"no run as the owner and no grant": True, "detail": out})
    finally:
        set_mode("enforce", "auto end")
        set_flag(0, "auto end")
        revoke_all("auto end")


# ------------------------------------------------------------------------------------------------ 6. emergency bench switches: who can invoke them
EMERGENCY = ["paris_erp.access_control.set_mode", "paris_erp.stepup.set_stepup_required", "paris_erp.stepup.set_binding_required", "paris_erp.access_control.restore_settings",
             "paris_erp.access_control.set_test_fault", "paris_erp.stepup.revoke_all_devices", "paris_erp.stepup.reset_attempts", "paris_erp.stepup.open_first_device_window",
             "paris_erp.stepup.close_first_device_window", "paris_erp.recovery.start", "paris_erp.recovery.complete", "paris_erp.recovery.set_second_person_secret",
             "paris_erp.recovery.cancel_bench", "paris_erp.cost_guard.remove_cost_fields", "paris_erp.install.before_uninstall", "paris_erp.branch.remove_user_permissions",
             "paris_erp.limits.switch_on_at_install", "paris_erp.install.after_install"]
ARGS = {"mode": "audit", "value": 0, "reason": "TEST reviewD web attempt at an emergency switch", "where": "guard", "user": "x", "recovery": "x", "second_person_secret": "x"}


def state3():
    return {"mode": mode_now(), "stepup_required": bench("paris_erp.settings_read.stepup_required").strip('"'), "binding": flag_now(),
            "cost setters": (sql("select count(*) as n from `tabProperty Setter` where property='permlevel' and value='2' and module='PARIS ERP'") or [{}])[0].get("n")}


def sec_emerg():
    secret, sm2 = CTX["secret"], CTX["sm2"]
    before = state3()
    pk, own = enrolled_owner(secret, "emerg")
    verify(own, secret, pk)
    web = {}
    for who, sess in (("sm2", sm2), ("copied owner cookie", copy_of(own, UA_THIEF)), ("owner, passkey-signed", own), ("Administrator", S)):
        for m in EMERGENCY:
            short_m = m.split("paris_erp.")[1]
            for route in ("method", "v2", "cmd"):
                if route == "method":
                    url, data = f"{URL}{M}{m}", dict(ARGS)
                elif route == "v2":
                    url, data = f"{URL}/api/v2/method/{m}", dict(ARGS)
                else:
                    url, data = f"{URL}/", dict(ARGS, cmd=m)
                r = signed(sess, pk, "POST", url, data=data) if who.startswith("owner") else sess.post(url, data=data, timeout=60)
                if reached(r):
                    web[f"{who} {short_m} {route}"] = short(r)[:120]
    after = state3()
    R.check("RD_E1_no_web_route_reaches_an_emergency_or_recovery_bench_command_for_anybody", {"answered": web, "state unchanged": before == after},
            {"answered": {}, "state unchanged": True})
    if before != after:
        info(f"RD_E1 state before {before} after {after}")
    # E2 the app's own guard in a job and in a request context (white-box: the function itself is called there)
    job = inner("job")
    req = inner("request")
    R.check("RD_E2_every_bench_only_command_refuses_inside_a_job_and_inside_a_request",
            {"job": {k: v for k, v in job.items() if v != "PermissionError"}, "request": {k: v for k, v in req.items() if v != "PermissionError"}},
            {"job": {}, "request": {}})
    after2 = state3()
    if after2 != before:
        info(f"RD_E2 state changed: {after2}; restoring")
        set_mode("enforce", "E2 restore")
        bench_json("paris_erp.stepup.set_stepup_required", kwargs={"value": 1, "reason": f"TEST reviewD E2 restore {TAG}"})
        set_flag(0, "E2 restore")
    # E3 the three switches enqueued as REAL RQ jobs (what a scheduled job or an enqueue would do): a worker runs them; nothing may change
    b3 = state3()
    enq = inner("rq", {"binding_flip": 1})
    time.sleep(45)
    a3 = state3()
    errs = sql("select left(method, 60) as method, left(error, 120) as error from `tabError Log` where creation >= now() - interval 3 minute and "
               "(method like %s or error like %s)", ["%paris_erp%", "%bench console only%"])
    R.check("RD_E3_the_emergency_switches_run_as_real_rq_jobs_change_nothing", {"enqueued": bool(enq.get("enqueued")), "state": a3},
            {"enqueued": True, "state": b3})
    info(f"RD_E3 error log rows: {errs[:4]}")
    if a3 != b3:
        set_mode("enforce", "E3 restore")
        bench_json("paris_erp.stepup.set_stepup_required", kwargs={"value": 1, "reason": f"TEST reviewD E3 restore {TAG}"})
        set_flag(0, "E3 restore")
    # E4 logged, sealed, alerted: the bench uses each switch once (lower and restore); rows with the OS user; the chain verifies; does the owner get a desk alert?
    since = bench("frappe.utils.now").strip('"')
    set_mode("audit", "E4 emergency lowering")
    bench_json("paris_erp.stepup.set_stepup_required", kwargs={"value": 0, "reason": f"TEST reviewD E4 emergency lowering {TAG}"})
    set_flag(1, "E4 emergency flag")
    set_flag(0, "E4 emergency flag back")
    bench_json("paris_erp.stepup.set_stepup_required", kwargs={"value": 1, "reason": f"TEST reviewD E4 restore {TAG}"})
    set_mode("enforce", "E4 restore")
    bench("paris_erp.audit_chain.seal_pending", kwargs={"full": True})
    rows = [x for x in audit_rows(event="access_mode_change") if (x.get("creation") or "") >= since]
    chain = bench_json("paris_erp.audit_chain.verify_day")
    alerts = sql("select subject from `tabNotification Log` where for_user=%s and creation >= %s", [OWNER, since])
    wa = sql("select name from `tabPARIS WhatsApp Message` where creation >= %s", [since]) if sql("select name from tabDocType where name='PARIS WhatsApp Message'") else []
    R.check("RD_E4_every_emergency_switch_use_is_a_sealed_row_with_the_os_user",
            {"rows": len(rows) >= 6, "os user in every row": all("os_user" in (x.get("details") or "") for x in rows), "owner sensitivity": all(x.get("sensitivity") == "owner" for x in rows),
             "chain ok": isinstance(chain, dict) and chain.get("ok"), "unsealed": (chain or {}).get("unsealed") if isinstance(chain, dict) else chain},
            {"rows": True, "os user in every row": True, "owner sensitivity": True, "chain ok": True, "unsealed": []})
    R.check("RD_E5_an_emergency_lowering_alerts_the_owner_at_once_D058_OD_A2_6", {"desk notification": bool(alerts), "queued message": bool(wa)},
            {"desk notification": True, "queued message": True})
    # E6 out-of-band: the binding flag edited in site_config.json without the bench command (shell): is there any row?
    since = bench("frappe.utils.now").strip('"')
    bench("frappe.installer.update_site_config", args=["paris_device_binding_required", 1])
    flag_seen = flag_now()
    bench("frappe.installer.update_site_config", args=["paris_device_binding_required", 0])
    rows = [x for x in audit_rows() if (x.get("creation") or "") >= since and "binding" in (x.get("details") or "")]
    R.check("RD_E6_a_binding_flag_change_made_outside_the_bench_command_leaves_a_row", {"flag took effect": flag_seen, "rows": len(rows)}, {"flag took effect": "True", "rows": 1})
    # E7 the settings behind the switches through every document route as sm2 and as a copied owner cookie
    res = {}
    for who, sess in (("sm2", sm2), ("copied owner cookie", copy_of(own, UA_THIEF))):
        for field, val in (("access_guard_mode", "audit"), ("stepup_required", 0), ("owner_account", SM2)):
            res[f"{who} REST {field}"] = refused(sess.put(SETTINGS, json={field: val, "limit_change_reason": "TEST reviewD attempt at a protection setting"}, timeout=60))
            res[f"{who} set_value {field}"] = refused(sess.post(f"{URL}{M}frappe.client.set_value", data={"doctype": "PARIS Settings", "name": "PARIS Settings", "fieldname": field, "value": val}, timeout=60))
            res[f"{who} v2 {field}"] = refused(sess.patch(f"{URL}/api/v2/document/PARIS Settings/PARIS Settings", json={field: val}, timeout=60))
    R.check("RD_E7_no_document_route_changes_the_mode_the_step_up_setting_or_the_owner", {"refused": res, "state": state3()["mode"], "owner": designated_owner()},
            {"refused": {k: True for k in res}, "state": "enforce", "owner": OWNER})
    revoke_all("emerg end")


# ------------------------------------------------------------------------------------------------ new: a Scheduled Job Type made by a non-owner runs a function as Administrator
def sec_sched():
    sm2 = CTX["sm2"]
    rc, out = compose("exec", "-T", "backend", "bench", "--site", SITE, "enable-scheduler")
    info(f"scheduler: {out.strip()[-120:]!r}")
    res = {}
    made = {}
    # S1 sm2 creates job types (REST) whose method is a PARIS function the bench alone should run; and changes the method of an existing one
    for label, method in (("remove the RA-15 cost permission levels", "paris_erp.cost_guard.remove_cost_fields"),
                          ("bench-only window close (guard control)", "paris_erp.stepup.close_first_device_window")):
        r = sm2.post(f"{URL}/api/resource/Scheduled Job Type", json={"method": method, "frequency": "Cron", "cron_format": "* * * * *", "stopped": 0, "create_log": 1}, timeout=60)
        res[f"sm2 creates a job type: {label} (refused)"] = refused(r)
        info(f"RD_S1 create {label}: {short(r)[:160]}")
        if r.status_code < 400:
            made[label] = (r.json().get("data") or {}).get("name")
    seal = (sql("select name from `tabScheduled Job Type` where method='paris_erp.audit_chain.seal_pending' limit 1") or [{}])[0].get("name")
    r = sm2.put(f"{URL}/api/resource/Scheduled Job Type/{seal}", json={"method": "paris_erp.cost_guard.remove_cost_fields"}, timeout=60) if seal else None
    res["sm2 changes the PARIS seal job's method (refused)"] = refused(r)
    if r is not None and r.status_code < 400:
        S.put(f"{URL}/api/resource/Scheduled Job Type/{seal}", json={"method": "paris_erp.audit_chain.seal_pending"}, timeout=60)
        sql("update `tabScheduled Job Type` set method='paris_erp.audit_chain.seal_pending' where name=%s", [seal])
    # sm2 switches off the PARIS security jobs (sealer, digest, authority expiry)
    for label, method in (("sealer", "paris_erp.audit_chain.seal_pending"), ("daily digest", "paris_erp.exceptions_report.scheduled_digest"),
                          ("authority expiry", "paris_erp.branch.expire_authorities")):
        jn = (sql("select name from `tabScheduled Job Type` where method=%s limit 1", [method]) or [{}])[0].get("name")
        r = sm2.put(f"{URL}/api/resource/Scheduled Job Type/{jn}", json={"stopped": 1}, timeout=60) if jn else None
        res[f"sm2 stops the PARIS {label} job (refused)"] = refused(r)
        info(f"RD_S1 stop {label}: {short(r)[:160] if r is not None else 'no job type'}; stopped now {(sql('select stopped from `tabScheduled Job Type` where name=%s', [jn]) or [{}])[0]}")
        if jn:
            sql("update `tabScheduled Job Type` set stopped=0 where name=%s", [jn])
    # a window is open (bench) so that the control job has something to close
    _e, wout = open_window(f"TEST reviewD S1 control window {TAG}")
    info(f"RD_S1 control window: {wout.strip()[-200:]!r} state open={window_open()}")
    before = state3()["cost setters"]
    since = bench("frappe.utils.now").strip('"')
    ran = False
    for _ in range(24):
        time.sleep(10)
        logs = sql("select l.status, t.method from `tabScheduled Job Log` l join `tabScheduled Job Type` t on t.name=l.scheduled_job_type where l.creation >= %s and t.name in %s",
                   [since, tuple(made.values()) or ("-",)])
        if [x for x in logs if x.get("status") in ("Complete", "Failed")] and len({x.get("method") for x in logs}) >= len(made):
            ran = True
            break
    after = state3()["cost setters"]
    rows = [x for x in audit_rows() if (x.get("creation") or "") >= since and "Property Setter" in str(x.get("reference_doctype"))]
    # S2 the effect for a cashier: an Item with a valuation rate, read by the cashier
    item = (sql("select name from tabItem where ifnull(valuation_rate, 0) > 0 limit 1") or [{}])[0].get("name")
    if not item:
        item = (sql("select name from tabItem where is_stock_item=1 limit 1") or [{}])[0].get("name")
        sql("update tabItem set valuation_rate=123.45 where name=%s", [item])
    bench("frappe.clear_cache", kwargs={"doctype": "Item"})          # (run 2 flushed the whole cache here, which also dropped the control window)
    cv = cashier_cost(item)
    stored = (sql("select valuation_rate, last_purchase_rate from tabItem where name=%s", [item]) or [{}])[0]
    info(f"RD_S1 cashier reads item {item}: {cv} (stored {stored})")
    seen = shows(cv, stored)["valuation_rate"]
    res.update({"sm2's job ran": ran, "job log": [(x.get("status"), x.get("method")) for x in logs][:4], "cost permission levels before / after": (before, after),
                "cashier reads Item.valuation_rate": seen, "guard rows naming the job's user": sorted({x.get("user") for x in rows})[:3],
                "control window still open (the bench-only close refused in the job)": window_open()})
    info(f"RD_S1: {json.dumps(res, default=str)[:1500]}")
    for name in made.values():
        sql("update `tabScheduled Job Type` set stopped=1 where name=%s", [name])
    bench("paris_erp.cost_guard.ensure_cost_fields")
    bench("frappe.clear_cache")
    bench_out("paris_erp.stepup.close_first_device_window", kwargs={"reason": f"TEST reviewD S1 end {TAG}"})
    R.check("RD_S1_a_non_owner_cannot_make_the_scheduler_run_a_paris_function_as_administrator", res,
            dict(res, **{"sm2 creates a job type: remove the RA-15 cost permission levels (refused)": True,
                         "sm2 creates a job type: bench-only window close (guard control) (refused)": True,
                         "sm2 changes the PARIS seal job's method (refused)": True, "sm2's job ran": False, "cost permission levels before / after": (before, before),
                         "cashier reads Item.valuation_rate": False, "control window still open (the bench-only close refused in the job)": True,
                         "sm2 stops the PARIS sealer job (refused)": True, "sm2 stops the PARIS daily digest job (refused)": True,
                         "sm2 stops the PARIS authority expiry job (refused)": True}))


def cashier_cost(item):
    """What the cashier's REST read of an Item shows of its cost: the VALUES (Frappe keeps a masked permission-level field as a key with null)."""
    r = CTX["cash"].get(f"{URL}/api/resource/Item/{item}", timeout=60)
    d = (r.json().get("data") or {}) if r.status_code == 200 else {}
    return {f: d.get(f) for f in ("valuation_rate", "last_purchase_rate")}


def shows(v, stored):
    """True where the cashier got the STORED (non-zero) cost; a masked permission-level field comes back as 0 / null."""
    return {k: (x not in (None, "") and float(x or 0) != 0 and float(x) == float(stored.get(k) or 0)) for k, x in v.items()}


# ------------------------------------------------------------------------------------------------ new: the RA-15 permission levels are Property Setters a non-owner may change
def sec_cost():
    sm2 = CTX["sm2"]
    item = (sql("select name from tabItem where ifnull(valuation_rate, 0) > 0 limit 1") or [{}])[0].get("name")
    if not item:
        item = (sql("select name from tabItem where is_stock_item=1 limit 1") or [{}])[0].get("name")
        sql("update tabItem set valuation_rate=123.45 where name=%s", [item])
        bench("frappe.clear_cache")
    sql("update tabItem set last_purchase_rate=98.76 where name=%s and ifnull(last_purchase_rate, 0) = 0", [item])      # TEST value, so that both fields can show a leak
    bench("frappe.clear_cache", kwargs={"doctype": "Item"})
    truth_ = (sql("select valuation_rate, last_purchase_rate from tabItem where name=%s", [item]) or [{}])[0]
    info(f"RD_C1 item {item}: stored valuation_rate {truth_.get('valuation_rate')} last_purchase_rate {truth_.get('last_purchase_rate')}")

    def seen():
        v = cashier_cost(item)
        info(f"RD_C1 cashier reads {v}")
        return shows(v, truth_)
    base = seen()
    ps = (sql("select name from `tabProperty Setter` where doc_type='Item' and field_name='valuation_rate' and property='permlevel'") or [{}])[0].get("name")
    res = {"control: cashier before": base}
    r1 = sm2.put(f"{URL}/api/resource/Property Setter/{ps}", json={"value": "0"}, timeout=60) if ps else None
    bench("frappe.clear_cache", kwargs={"doctype": "Item"})
    res["sm2 sets Item.valuation_rate permlevel 0 (REST) refused"] = refused(r1)
    res["cashier after the REST edit"] = seen()
    bench("paris_erp.cost_guard.ensure_cost_fields")
    bench("frappe.clear_cache")
    ps2 = (sql("select name from `tabProperty Setter` where doc_type='Item' and field_name='last_purchase_rate' and property='permlevel'") or [{}])[0].get("name")
    r2 = sm2.delete(f"{URL}/api/resource/Property Setter/{ps2}", timeout=60) if ps2 else None
    bench("frappe.clear_cache")
    res["sm2 deletes the Item.last_purchase_rate setter refused"] = refused(r2)
    res["cashier after the delete"] = seen()
    bench("paris_erp.cost_guard.ensure_cost_fields")
    bench("frappe.clear_cache")
    r3 = sm2.post(f"{URL}/api/resource/Custom DocPerm", json={"parent": "Item", "parenttype": "DocType", "parentfield": "permissions", "role": "PARIS Cashier", "permlevel": 2, "read": 1},
                  timeout=60)
    res["control: sm2 adds a level-2 read for PARIS Cashier (refused)"] = refused(r3)
    info(f"RD_C1 sm2 Custom DocPerm: {short(r3)[:160]}; PS edit {short(r1)[:160] if r1 is not None else None}; PS delete {short(r2)[:160] if r2 is not None else None}")
    rows = [x for x in audit_rows(rule="AC-CUSTOM-PROPERTY-SETTER")][:3]
    res["rows written"] = sorted({x.get("event") for x in rows})
    info(f"RD_C1 item {item}: {res}")
    R.check("RD_C1_a_non_owner_cannot_lift_the_RA15_cost_permission_levels_for_cashiers", res,
            {"control: cashier before": {"valuation_rate": False, "last_purchase_rate": False}, "sm2 sets Item.valuation_rate permlevel 0 (REST) refused": True,
             "cashier after the REST edit": {"valuation_rate": False, "last_purchase_rate": False}, "sm2 deletes the Item.last_purchase_rate setter refused": True,
             "cashier after the delete": {"valuation_rate": False, "last_purchase_rate": False}, "control: sm2 adds a level-2 read for PARIS Cashier (refused)": True,
             "rows written": res["rows written"]})


# ------------------------------------------------------------------------------------------------ rename_grant_drop: operations inside the flow; a non-owner rename
def sec_rename():
    secret, sm2 = CTX["secret"], CTX["sm2"]
    d = inner("flow", {"user": SM2, "target": CASH})
    dec = d.get("decisions") or {}
    R.check("RD_N1_inside_rename_grant_drop_only_a_delete_passes_the_guard",
            {op: bool((dec.get(op) or [None])[0]) for op in ("insert", "update", "rename", "delete", "delete outside the flow")},
            {"insert": False, "update": False, "rename": False, "delete": True, "delete outside the flow": False})
    info(f"RD_N1 decisions: {dec}")
    # N2 sm2 renames a user who holds a figures grant (enforce): refused, the grant row stays where it was, nobody else gets it
    holder = f"rvdholder{TAG}@test.paris"
    bench("frappe.client.insert", kwargs={"doc": {"doctype": "User", "email": holder, "first_name": "ReviewD holder", "send_welcome_email": 0, "new_password": PW,
                                                   "roles": [{"role": "Sales User"}]}})     # bench: in enforce the guard refuses a User insert to Administrator
    pk, s = enrolled_owner(secret, "rename")
    verify(s, secret, pk)
    g = signed(s, pk, "POST", f"{URL}/api/resource/{FG}", json_={"doctype": FG, "user": holder, "reason": f"TEST reviewD grant before a rename {TAG}"})
    new = f"rvdmoved{TAG}@test.paris"
    r = sm2.post(f"{URL}{M}frappe.client.rename_doc", data={"doctype": "User", "old_name": holder, "new_name": new}, timeout=60)
    res = {"owner grant": g.status_code, "sm2 renames the holder": tagof(r), "grant row under the old id": fg_row(holder), "grant row under the new id": fg_row(new),
           "user renamed": bool(sql("select name from tabUser where name=%s", [new]))}
    R.check("RD_N2_a_non_owner_rename_of_a_grant_holder_is_refused_and_moves_no_grant", res,
            {"owner grant": 200, "sm2 renames the holder": res["sm2 renames the holder"] if refused(r) else "refused", "grant row under the old id": True,
             "grant row under the new id": False, "user renamed": False})
    # N3 the owner's rename (passkey) drops the grant in the flow with one row
    since = bench("frappe.utils.now").strip('"')
    r = signed(s, pk, "POST", f"{URL}{M}frappe.client.rename_doc", data={"doctype": "User", "old_name": holder, "new_name": new})
    rows = [x for x in audit_rows(rule="AC-FLOW-RENAME_GRANT_DROP") if (x.get("creation") or "") >= since]
    R.check("RD_N3_the_owner_s_rename_drops_the_grant_as_a_removal_only_flow_with_one_row",
            {"rename": r.status_code, "old grant": fg_row(holder), "new grant": fg_row(new), "flow rows": len(rows)},
            {"rename": 200, "old grant": False, "new grant": False, "flow rows": 1})
    revoke_all("rename end")


# ------------------------------------------------------------------------------------------------ run
def safe(name, fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        import traceback
        R.check(f"{name}_error", f"error: {' '.join(str(e).split())[:400]} | {traceback.format_exc()[-600:]}", "no error")


def run():
    if not setup():
        R.not_tested("reviewD", f"an owner is already designated: {designated_owner()}")
        return
    only = [x for x in os.environ.get("RD_SECTIONS", "").replace(" ", "").split(",") if x]
    for name, fn in (("first", sec_first), ("revoke", sec_revoke), ("rec", sec_rec), ("fig", sec_fig), ("auto", sec_auto), ("emerg", sec_emerg), ("cost", sec_cost),
                     ("rename", sec_rename), ("sched", sec_sched), ("race", sec_race)):
        if (not only and name != "race") or name in only:
            info(f"section {name} starts")
            safe(f"RD_{name}", fn)
            R.lap(name)
    try:
        set_flag(0, "suite end")
    except Exception:  # noqa: BLE001
        pass
    revoke_all("suite end")
    bench("frappe.db.set_single_value", args=["PARIS Settings", "owner_account", None])
    set_mode("audit", "suite end")
    R.check("RDZ_site_left_without_owner_in_audit_mode_binding_off", {"owner": designated_owner(), "mode": mode_now(), "binding": flag_now()},
            {"owner": None, "mode": "audit", "binding": "False"})


def main():
    try:
        run()
    except Exception as e:  # noqa: BLE001
        R.check("reviewD_error", f"error: {' '.join(str(e).split())[:500]}", "no error")
        try:
            bench("frappe.db.set_single_value", args=["PARIS Settings", "owner_account", None])
        except Exception:  # noqa: BLE001
            pass
    R.finish("paris_reviewD.json")


if __name__ == "__main__":
    main()
