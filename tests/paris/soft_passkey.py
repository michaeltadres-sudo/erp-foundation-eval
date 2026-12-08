"""D-065 / D-066 test helper: a software WebAuthn platform authenticator (ES256, presence + user verification), the same as the A2 suite's Passkey, with its keys kept in a
file for the length of one CI job (so that every suite process signs with the passkey the TEST owner or the TEST emergency approver already registered).

What it does is what the desk does for a person with a phone: a refusal [DEVICE_PROOF_REQUIRED] / [STEP_UP_REQUIRED] is answered by a passkey assertion bound to THAT request
(a server nonce bound to the operation), and the first passkey of an account is registered only through the bench window and its one-time enrolment code. TEST site only."""
import base64
import hashlib
import json
import os
import re
import secrets
import sys
from urllib.parse import unquote, urlsplit

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
STORE = os.environ.get("PARIS_SOFT_PASSKEYS", "/tmp/paris_soft_passkeys.json")
M = "/api/method/"


def b64u(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


class SoftPasskey:
    def __init__(self, origin, data=None):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        if data:
            self.priv = serialization.load_pem_private_key(data["pem"].encode(), password=None)
            self.cred, self.count, self.origin = data["cred"], int(data["count"]), data["origin"]
        else:
            self.priv = ec.generate_private_key(ec.SECP256R1())
            self.cred, self.count, self.origin = b64u(os.urandom(16)), 0, origin
        der = self.priv.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        self.pub = base64.b64encode(der).decode()
        self.kid = hashlib.sha256(der).hexdigest()[:32]
        self.rp = urlsplit(self.origin).hostname

    def to_dict(self):
        from cryptography.hazmat.primitives import serialization
        pem = self.priv.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
        return {"pem": pem, "cred": self.cred, "count": self.count, "origin": self.origin, "kid": self.kid}

    def auth_data(self, count=None):
        if count is None:
            self.count += 1
            count = self.count
        return hashlib.sha256(self.rp.encode()).digest() + bytes([0x05 if count else 0x45]) + count.to_bytes(4, "big")

    def _sig(self, ad, cdj):
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec
        return self.priv.sign(ad + hashlib.sha256(cdj).digest(), ec.ECDSA(hashes.SHA256()))

    def registration(self, nonce):
        ad = self.auth_data(count=0)
        cdj = json.dumps({"type": "webauthn.create", "challenge": b64u(hashlib.sha256(f"paris-register-wa1|{nonce}".encode()).digest()), "origin": self.origin,
                          "crossOrigin": False}).encode()
        return {"nonce": nonce, "public_key": self.pub, "credential_id": self.cred, "authenticator_data": b64u(ad), "client_data_json": b64u(cdj)}

    def proof(self, method, url, body, nonce, op):
        sp = urlsplit(url)
        target = unquote(sp.path) + ("?" + sp.query if sp.query else "")
        ch = b64u(hashlib.sha256(f"paris-proof-wa1|{self.kid}|{nonce}|{op}|{method.upper()}|{target}|{hashlib.sha256(body or b'').hexdigest()}".encode()).digest())
        ad = self.auth_data()
        cdj = json.dumps({"type": "webauthn.get", "challenge": ch, "origin": self.origin, "crossOrigin": False}).encode()
        return ".".join(["wa1", self.kid, nonce, b64u(ad), b64u(cdj), b64u(self._sig(ad, cdj))])


def _load():
    try:
        with open(STORE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save(data):
    tmp = STORE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f)
    os.replace(tmp, STORE)


def remember(user, pk):
    d = _load()
    d[user.lower()] = pk.to_dict()
    _save(d)


def known(user, origin):
    rec = _load().get(user.lower())
    return SoftPasskey(origin, rec) if rec else None


def forget(user):
    d = _load()
    d.pop(user.lower(), None)
    _save(d)


def prepared(sess, method, url, **kw):
    req = requests.Request(method.upper(), url, data=kw.get("data"), json=kw.get("json"), params=kw.get("params"), headers=kw.get("headers"))
    p = sess.prepare_request(req)
    body = p.body if isinstance(p.body, bytes) else (p.body or "").encode()
    return p, body


def op_of(method, url, body):
    sp = urlsplit(url)
    target = unquote(sp.path) + ("?" + sp.query if sp.query else "")
    return hashlib.sha256(f"{method.upper()}|{target}|{hashlib.sha256(body or b'').hexdigest()}".encode()).hexdigest()[:32]


def base_of(url):
    sp = urlsplit(url)
    return f"{sp.scheme}://{sp.netloc}"


def raw_nonce(send, sess, base, op=None, approver=False):
    meth = "paris_erp.emergency.approver_nonce" if approver else "paris_erp.stepup.nonce"
    data = {"count": 1} if not approver else {}
    if op:
        data["op"] = op
    r = send(sess, "POST", f"{base}{M}{meth}", data=data, timeout=60)
    try:
        return (r.json().get("message") or {}).get("nonces", [None])[0]
    except ValueError:
        return None


def header_for(send, sess, pk, method, url, approver=False, **kw):
    """The X-Paris-Proof header for this exact request (method, url with its query, body), with a nonce bound to it."""
    p, body = prepared(sess, method, url, **kw)
    op = op_of(method, p.url, body)
    n = raw_nonce(send, sess, base_of(url), op, approver=approver)
    user = getattr(sess, "_paris_user", None)
    if n is None:
        return None
    h = pk.proof(method, p.url, body, n, op)
    if user:
        remember(user, pk)
    return h


def challenge_of(text):
    n, o = re.search(r"\[PROOF_NONCE:([A-Za-z0-9_-]+)\]", text or ""), re.search(r"\[PROOF_OP:([0-9a-f]{32})\]", text or "")
    return (n.group(1), o.group(1)) if n and o else (None, None)


def new_label():
    return "TEST soft passkey " + secrets.token_hex(3)
