"""B6 part ALERT (R5-03 + RB4 F5): an owner alert that LEAVES the system, on a real ERPNext 16.60.0 site (bench console, whole file as one module).
Fake data, a FAKE SMTP server started by this script inside the backend container (127.0.0.1, random port, a throw-away test CA): no real e-mail account, no
message to anyone, nothing relayed. Prints CHECK b6a <name>=PASS|FAIL; never a password, a key or a traceback (an unexpected error is a FAIL line).

What is proven here:
 1 the e-mail channel is OFF by default: an alert sends nothing
 2 the settings are the owner's alone (capability BKP-SETTINGS + step-up, as every B1-B4 owner setting): a System Manager and a cashier are refused in the
   console and over real HTTP (login with a password), a desk save is refused, the owner without a fresh step-up is refused; positive controls each time
 3 bad values refused; a login without STARTTLS refused (the password would cross the network in clear); the CA file cannot be set through the web
 4 the SMTP password goes into the encrypted password store only: never returned, never in the settings, the audit rows, the error log or a message
 5 the owner's test e-mail reaches the fake SMTP server over STARTTLS with the login; a server that does not offer STARTTLS, or whose certificate is not
   trusted, gets NOTHING (not even the login)
 6 a backup failure alert and a refused attempt reach the fake SMTP server; a secret inside an alert text is [redacted]; the same alert is mailed once
   (de-duplication / rate limit, RB2 m6) and the held-back count is told in the next mail
 7 the database READ-ONLY (SET GLOBAL read_only=1 on the primary, then back): the alert e-mail still goes; RB4 F5: the self-fenced primary with a healthy
   standby is NOT protected and the standby monitor mails it; when writes are back the alert rows are recorded without a second mail
 8 the app's heartbeat (written every minute while e-mail alerts are on) and the OUTSIDE monitor (paris_erp/alert_logic.py, the code that
   scripts/paris_alert_monitor.py runs on the standby / witness host), run as a separate process: healthy = no mail; dead site + unreachable primary address
   + silent witness port = one mail each, a second run sends nothing, recovery one mail each; read-only primary and an old heartbeat: one mail and one
   recovery; a config readable by others is refused; its database login reads the heartbeat table only
 9 the stack is left as found: the primary writable, e-mail alerts off, the test logins dropped, the scheduler as before
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import email
import email.policy
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time

import frappe
import requests

SYS = "b6a"
TAG = secrets.token_hex(3)
PW = {}
RES = []
BASE = None
SMTP_USER = "paris.alerts@example.com"
SMTP_PW = "Smtp-" + secrets.token_urlsafe(18)          # fake, this test only
MON_PW = "Mon-" + secrets.token_urlsafe(18)            # fake, this test only
TO = "b6a.owner.mailbox@example.com"
SECRETS = [SMTP_PW, MON_PW]


def _clean(text):
    t = str(text)
    for s in SECRETS:
        t = t.replace(s, "***")
    return t.replace("Traceback", "Trace-back").replace("\n", " ")


def _out(name, ok, detail=""):
    RES.append((name, bool(ok)))
    print(f"CHECK {SYS} {name}={'PASS' if ok else 'FAIL'} {_clean(detail)[:400] if not ok else ''}".rstrip(), flush=True)


def _info(msg):
    print(f"INFO {SYS} {_clean(msg)[:400]}", flush=True)


def _err(e):
    return f"{type(e).__name__}: {str(e)[:300]}"


def check(name, fn):
    try:
        r = fn()
        ok, detail = (r if isinstance(r, tuple) else (r, ""))
        _out(name, bool(ok), detail)
        return bool(ok)
    except Exception as e:  # noqa: BLE001
        _out(name, False, _err(e))
        return False


def step(what, fn):
    """A setup step: an error is printed as INFO (the checks that need it then FAIL on their own)."""
    try:
        return fn()
    except Exception as e:  # noqa: BLE001
        _info(f"{what}: {_err(e)}")
        return None


def raises(fn, *exc):
    try:
        fn()
    except exc or (Exception,):
        return True
    except Exception:  # noqa: BLE001
        return False
    return False


def make_user(key, roles):
    email_ = f"b6a.{key}.{TAG}@example.com"
    PW[email_] = "T-" + secrets.token_hex(10) + "-Aa9!"
    u = frappe.get_doc({"doctype": "User", "email": email_, "first_name": f"B6A {key}", "send_welcome_email": 0, "new_password": PW[email_], "simultaneous_sessions": 10})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    frappe.db.commit()
    SECRETS.append(PW[email_])
    return email_


# ---------------------------------------------------------------- real HTTP (as tests/paris/h2_runtime_attacks.py)
def _find_base():
    hdr = {"X-Frappe-Site-Name": frappe.local.site, "Host": frappe.local.site}
    for b in ("http://127.0.0.1:8000", "http://backend:8000", "http://frontend:8080", "http://localhost:8080"):
        try:
            r = requests.get(b + "/api/method/ping", headers=hdr, timeout=15)
            if r.status_code == 200 and "pong" in r.text:
                return b
        except Exception:  # noqa: BLE001
            continue
    return None


class Web:
    def __init__(self, user=None):
        self.user = user
        self.s = requests.Session()
        self.s.headers.update({"X-Frappe-Site-Name": frappe.local.site, "Host": frappe.local.site, "Accept": "application/json"})
        self.login = None
        if user:
            r = self.s.post(BASE + "/api/method/login", data={"usr": user, "pwd": PW[user]}, timeout=60)
            self.login = r.status_code

    def get(self, path, **params):
        return self.s.get(BASE + path, params=params, timeout=90)

    def post(self, path, **data):
        return self.s.post(BASE + path, data=data, timeout=90)

    def me(self):
        try:
            return self.get("/api/method/frappe.auth.get_logged_user").json().get("message")
        except Exception:  # noqa: BLE001
            return None


def _short(r):
    return f"{r.status_code} {(r.text or '')[:160]}"


# ---------------------------------------------------------------- the primary database, as root (the CI stack's published test login, not a PARIS secret)
def _root_login():
    return (frappe.conf.get("paris_backup_drill_db_root_user") or "root", frappe.conf.get("paris_backup_drill_db_root_password") or "admin")


def primary_sql(sql, args=None):
    """On the server the APPLICATION uses (db_host), never the standby that B3 may read from."""
    import pymysql
    u, p = _root_login()
    conn = pymysql.connect(host=frappe.conf.get("db_host") or "db", port=int(frappe.conf.get("db_port") or 3306), user=u, password=p, autocommit=True,
                           connect_timeout=10, read_timeout=60)
    try:
        with conn.cursor() as c:
            c.execute(sql, args)
            return c.fetchall()
    finally:
        conn.close()


def app_read_only():
    return int(frappe.db.sql("select @@global.read_only")[0][0])


def mails():
    return SINK.count()


def mail_texts(start=0):
    out = []
    for m in list(SINK.messages)[start:]:
        p = email.message_from_bytes(m["data"], policy=email.policy.default)
        b = p.get_body(("plain",))
        out.append((p["Subject"] or "") + "\n" + (b.get_content() if b else ""))
    return out


def no_secret_in_mails():
    blob = b"".join(m["data"] for m in SINK.messages)
    txt = "".join(mail_texts())
    return not any(s.encode() in blob or s in txt for s in SECRETS if len(s) >= 8)


# ---- SMTP SINK BEGIN
import base64 as _b64
import datetime as _dt
import ipaddress as _ip
import os as _os
import socket as _socket
import ssl as _ssl
import subprocess as _sp
import threading as _th


def make_tls(folder):
    """(server TLS context, path of the fake CA certificate). A throw-away CA and a server certificate for localhost / 127.0.0.1, valid one day."""
    ca_pem, key_pem, crt_pem = (_os.path.join(folder, n) for n in ("fake-ca.pem", "fake-srv.key", "fake-srv.pem"))
    try:
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

        now = _dt.datetime.now(_dt.timezone.utc)
        ca_key, srv_key = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
        ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "PARIS fake test CA")])
        ca = (x509.CertificateBuilder().subject_name(ca_name).issuer_name(ca_name).public_key(ca_key.public_key()).serial_number(x509.random_serial_number())
              .not_valid_before(now - _dt.timedelta(minutes=5)).not_valid_after(now + _dt.timedelta(days=1))
              .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
              .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False, key_encipherment=False, data_encipherment=False, key_agreement=False,
                                           key_cert_sign=True, crl_sign=True, encipher_only=False, decipher_only=False), critical=True)
              .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False)
              .sign(ca_key, hashes.SHA256()))
        srv = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])).issuer_name(ca_name)
               .public_key(srv_key.public_key()).serial_number(x509.random_serial_number())
               .not_valid_before(now - _dt.timedelta(minutes=5)).not_valid_after(now + _dt.timedelta(days=1))
               .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost"), x509.IPAddress(_ip.ip_address("127.0.0.1"))]), critical=False)
               .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
               .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False, key_encipherment=False, data_encipherment=False, key_agreement=False,
                                            key_cert_sign=False, crl_sign=False, encipher_only=False, decipher_only=False), critical=True)
               .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
               .add_extension(x509.SubjectKeyIdentifier.from_public_key(srv_key.public_key()), critical=False)
               .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
               .sign(ca_key, hashes.SHA256()))
        with open(ca_pem, "wb") as fh:
            fh.write(ca.public_bytes(serialization.Encoding.PEM))
        with open(crt_pem, "wb") as fh:
            fh.write(srv.public_bytes(serialization.Encoding.PEM))
        fd = _os.open(key_pem, _os.O_WRONLY | _os.O_CREAT | _os.O_TRUNC, 0o600)
        with _os.fdopen(fd, "wb") as fh:
            fh.write(srv_key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    except ImportError:
        ca_key = _os.path.join(folder, "fake-ca.key")
        ext = _os.path.join(folder, "fake-ext.cnf")
        with open(ext, "w") as fh:
            fh.write("subjectAltName=DNS:localhost,IP:127.0.0.1\nbasicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\n"
                     "extendedKeyUsage=serverAuth\nsubjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid\n")
        q = {"capture_output": True, "check": True, "timeout": 60}
        _sp.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes", "-keyout", ca_key, "-out", ca_pem, "-days", "1",
                 "-subj", "/CN=PARIS fake test CA", "-addext", "basicConstraints=critical,CA:TRUE", "-addext", "keyUsage=critical,keyCertSign,cRLSign"], **q)
        csr = _os.path.join(folder, "fake-srv.csr")
        _sp.run(["openssl", "req", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes", "-keyout", key_pem, "-out", csr, "-subj", "/CN=localhost"], **q)
        _sp.run(["openssl", "x509", "-req", "-in", csr, "-CA", ca_pem, "-CAkey", ca_key, "-CAcreateserial", "-out", crt_pem, "-days", "1", "-extfile", ext], **q)
    ctx = _ssl.SSLContext(_ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(crt_pem, key_pem)
    return ctx, ca_pem


class FakeSMTP:
    """A fake SMTP server on 127.0.0.1 (random port) in a background thread. `messages`: one dict per message received (from, to, data, tls, auth);
    `auth_attempts`: one dict per AUTH (ok, tls). Nothing is ever relayed."""

    def __init__(self, tls_context=None, user=None, password=None, offer_starttls=True):
        self.ctx, self.user, self.password, self.offer = tls_context, user, password, offer_starttls
        self.messages, self.auth_attempts, self.sessions = [], [], 0
        self.lock = _th.Lock()
        self.sock = _socket.socket(_socket.AF_INET, _socket.SOCK_STREAM)
        self.sock.setsockopt(_socket.SOL_SOCKET, _socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(16)
        self.sock.settimeout(0.3)
        self.port = self.sock.getsockname()[1]
        self.stopped = False
        self.thread = _th.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def stop(self):
        self.stopped = True
        try:
            self.sock.close()
        except OSError:
            pass

    def count(self):
        with self.lock:
            return len(self.messages)

    def _serve(self):
        while not self.stopped:
            try:
                conn, _a = self.sock.accept()
            except _socket.timeout:
                continue
            except OSError:
                break
            _th.Thread(target=self._session, args=(conn,), daemon=True).start()

    def _session(self, conn):
        with self.lock:
            self.sessions += 1
        tls, auth, mail_from, rcpt = False, None, None, []
        try:
            conn.settimeout(20)
            rf = conn.makefile("rb")

            def send(text):
                conn.sendall((text + "\r\n").encode())
            send("220 fake.smtp.invalid ESMTP PARIS test sink (nothing is relayed)")
            while True:
                raw = rf.readline(8192)
                if not raw:
                    break
                cmd = raw.decode("utf-8", "replace").rstrip("\r\n")
                up = cmd.upper()
                if up.startswith(("EHLO", "HELO")):
                    ext = ["fake.smtp.invalid"] + (["STARTTLS"] if self.ctx is not None and self.offer and not tls else []) + ["AUTH PLAIN", "8BITMIME", "SMTPUTF8"]
                    conn.sendall(("".join(f"250-{e}\r\n" for e in ext[:-1]) + f"250 {ext[-1]}\r\n").encode())
                elif up == "STARTTLS" and self.ctx is not None and self.offer and not tls:
                    send("220 ready to start TLS")
                    conn = self.ctx.wrap_socket(conn, server_side=True)
                    rf = conn.makefile("rb")
                    tls = True
                elif up.startswith("AUTH PLAIN"):
                    parts = cmd.split()
                    if len(parts) >= 3:
                        blob = parts[2]
                    else:
                        send("334 ")
                        blob = rf.readline(8192).decode().strip()
                    try:
                        fields = _b64.b64decode(blob).split(b"\0")
                        ok = len(fields) == 3 and fields[1].decode() == self.user and fields[2].decode() == self.password
                    except Exception:  # noqa: BLE001
                        ok = False
                    with self.lock:
                        self.auth_attempts.append({"ok": ok, "tls": tls})
                    if ok:
                        auth = self.user
                    send("235 2.7.0 authenticated" if ok else "535 5.7.8 bad login")
                elif up.startswith("MAIL FROM:"):
                    if self.user is not None and auth is None:
                        send("530 5.7.0 authentication required")
                        continue
                    mail_from, rcpt = cmd[10:].strip().split(" ")[0].strip("<>"), []
                    send("250 ok")
                elif up.startswith("RCPT TO:"):
                    rcpt.append(cmd[8:].strip().strip("<>"))
                    send("250 ok")
                elif up == "DATA":
                    send("354 end with <CRLF>.<CRLF>")
                    buf = []
                    while True:
                        line = rf.readline(1 << 20)
                        if not line or line in (b".\r\n", b".\n"):
                            break
                        buf.append(line[1:] if line.startswith(b"..") else line)
                    with self.lock:
                        self.messages.append({"from": mail_from, "to": list(rcpt), "data": b"".join(buf), "tls": tls, "auth": auth})
                    send("250 2.0.0 queued in the test sink")
                elif up == "QUIT":
                    send("221 bye")
                    break
                elif up in ("RSET", "NOOP"):
                    send("250 ok")
                else:
                    send("502 not implemented")
        except Exception:  # noqa: BLE001  (a client that drops the connection, a failed TLS handshake: the session just ends)
            pass
        finally:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass
# ---- SMTP SINK END
SINK = None


def run():
    global BASE, SINK
    from frappe.installer import update_site_config
    from frappe.utils.password import get_decrypted_password

    from paris_erp import backup as B
    from paris_erp import owner as OW
    from paris_erp import replica as RP
    from paris_erp import replica_logic as R

    AM = AL = None
    try:
        from paris_erp import alert_logic as AL
        from paris_erp import alert_mail as AM
    except Exception as e:  # noqa: BLE001
        _info(f"alert modules: {_err(e)}")
    frappe.set_user("Administrator")
    _info(f"run {TAG}")          # the console's prompt is printed before the first output line: that line is never a CHECK line
    tmp = tempfile.mkdtemp(prefix="b6atest-")
    os.chmod(tmp, 0o700)
    orig_owner = OW.owner_account
    orig_rp = (RP.settings, RP.standby_status)
    paused_before = frappe.conf.get("pause_scheduler")
    ro_before = None
    mon_user = "b6a_mon_" + TAG
    rp_cache = {k: frappe.cache.get_value("paris_replica:" + k) for k in ("problems", "last", "pending", "strict_since")}
    witness = None
    try:
        update_site_config("pause_scheduler", 1)          # the real scheduler would race the test's own calls (B2 lesson); restored at the end
        frappe.conf["pause_scheduler"] = 1
        ro_before = step("read_only before", lambda: int(primary_sql("select @@global.read_only")[0][0]))
        _info(f"primary read_only before the test: {ro_before}")
        OWNER = make_user("owner", ["System Manager"])
        SM = make_user("sm", ["System Manager"])
        SM2 = make_user("sm2", ["System Manager"])
        CASHIER = make_user("cashier", ["Sales User"])
        OW.owner_account = lambda: OWNER          # a designated owner for the length of this test (restored in finally)
        frappe.cache.delete_keys("paris_backup_alert:")
        if AM:
            frappe.cache.delete_keys(AM.CACHE)
        tls_ctx, ca_file = make_tls(tmp)
        SINK = FakeSMTP(tls_ctx, SMTP_USER, SMTP_PW)
        frappe.local.conf["paris_alert_smtp_ca_file"] = ca_file          # bench-only site config (never settable from the web): trust the fake test CA
        BASE = _find_base()
        _info(f"http base {BASE}, fake SMTP on 127.0.0.1:{SINK.port}")

        def settings_now():
            return AM.settings() if AM else {}

        # ======================================================== 1. off by default
        def off_by_default():
            s = settings_now()
            n = mails()
            B.alert(f"B6A probe while e-mail alerts are off {TAG}")
            frappe.db.commit()
            return (s.get("alert_email_enabled") == 0 and s.get("alert_smtp_starttls") == 1 and mails() == n, f"settings {s} mails {mails() - n}")
        check("alert_email_is_OFF_by_default_STARTTLS_required_by_default_and_an_alert_sends_nothing", off_by_default)

        # ======================================================== 2. owner only (BKP-SETTINGS + step-up), refusals with positive controls
        good = {"alert_email_enabled": 1, "alert_email_to": TO, "alert_email_from": SMTP_USER, "alert_smtp_host": "localhost", "alert_smtp_port": SINK.port,
                "alert_smtp_user": SMTP_USER, "alert_smtp_starttls": 1}

        def refused_for(who):
            def _r():
                before = settings_now()
                frappe.set_user(who)
                try:
                    e = [raises(lambda: AM.save_alert_settings(**good), frappe.PermissionError), raises(lambda: AM.save_alert_password(password="x" * 12), frappe.PermissionError),
                         raises(lambda: AM.send_test_email(), frappe.PermissionError), raises(lambda: AM.alert_status(), frappe.PermissionError)]
                finally:
                    frappe.set_user("Administrator")
                frappe.db.rollback()
                pw = get_decrypted_password(B.SETTINGS, B.SETTINGS, "alert_smtp_password", raise_exception=False)
                return (all(e) and settings_now() == before and not pw and mails() == 0, f"refused {e} changed {settings_now() != before} pw set {bool(pw)}")
            return _r
        check("system_manager_cannot_change_set_the_password_test_send_or_read_the_alert_e_mail_settings", refused_for(SM))
        check("cashier_cannot_change_set_the_password_test_send_or_read_the_alert_e_mail_settings", refused_for(CASHIER))

        def http_refused():
            w_ = Web(SM)
            r1 = w_.post("/api/method/paris_erp.alert_mail.save_alert_settings", **{k: str(v) for k, v in good.items()})
            r2 = w_.post("/api/method/paris_erp.alert_mail.save_alert_password", password="Http-" + "z" * 12)
            r3 = w_.post("/api/method/paris_erp.alert_mail.send_test_email")
            ctl = w_.post("/api/resource/ToDo", data=json.dumps({"description": f"B6A control {TAG}"}))          # positive control: the same session may write its own ToDo
            frappe.db.rollback()
            pw = get_decrypted_password(B.SETTINGS, B.SETTINGS, "alert_smtp_password", raise_exception=False)
            return (w_.login == 200 and w_.me() == SM and all(r.status_code in (401, 403, 417) for r in (r1, r2, r3)) and ctl.status_code == 200
                    and settings_now().get("alert_email_enabled") == 0 and not pw and mails() == 0,
                    f"login {w_.login} {_short(r1)} | {_short(r2)} | {_short(r3)} | control {_short(ctl)}")
        check("system_manager_over_real_HTTP_is_refused_positive_control_the_same_session_writes_its_own_ToDo", http_refused)

        def guest_refused():
            w_ = Web(None)
            r1 = w_.post("/api/method/paris_erp.alert_mail.save_alert_settings", **{k: str(v) for k, v in good.items()})
            r2 = w_.post("/api/method/paris_erp.alert_mail.send_test_email")
            ping = w_.get("/api/method/ping")
            return (all(r.status_code in (401, 403, 417) for r in (r1, r2)) and ping.status_code == 200 and settings_now().get("alert_email_enabled") == 0,
                    f"{_short(r1)} | {_short(r2)} | ping {ping.status_code}")
        check("guest_over_real_HTTP_is_refused_positive_control_ping_answers", guest_refused)

        def desk_save_refused():
            frappe.set_user(SM)
            try:
                def _save():
                    d = frappe.get_doc(B.SETTINGS)
                    d.alert_email_to = "attacker@example.com"
                    d.alert_email_enabled = 1
                    d.save()
                refused = raises(_save, frappe.PermissionError)
            finally:
                frappe.set_user("Administrator")
            frappe.db.rollback()
            return (refused and settings_now().get("alert_email_to") != "attacker@example.com", f"refused {refused}")
        check("desk_save_of_the_alert_fields_by_a_system_manager_is_refused", desk_save_refused)

        def step_up():
            import paris_erp.stepup as SU
            from paris_erp import audit_log as ALG
            o_auth, o_needed = ALG.auth_method, SU.needed
            ALG.auth_method, SU.needed = (lambda: "cookie"), (lambda: True)
            frappe.set_user(OWNER)
            try:
                no_step = [raises(lambda: AM.save_alert_settings(alert_email_to=TO), frappe.PermissionError), raises(lambda: AM.send_test_email(), frappe.PermissionError),
                           raises(lambda: AM.save_alert_password(password="y" * 12), frappe.PermissionError)]
                SU.needed = lambda: False
                stepped = AM.save_alert_settings(alert_email_to=TO)
            finally:
                ALG.auth_method, SU.needed = o_auth, o_needed
                frappe.set_user("Administrator")
            frappe.db.commit()
            return (all(no_step) and "alert_email_to" in (stepped or {}).get("changed", []) and settings_now().get("alert_email_to") == TO, f"{no_step} {stepped}")
        check("owner_cookie_session_without_step_up_is_refused_with_step_up_the_change_is_saved", step_up)
        frappe.cache.delete_keys("paris_backup_alert:")

        # ======================================================== 3. values
        def bad_values():
            frappe.set_user(OWNER)
            try:
                e = [raises(lambda: AM.save_alert_settings(alert_email_to="not-an-address"), frappe.ValidationError),
                     raises(lambda: AM.save_alert_settings(alert_smtp_host="smtp example.com"), frappe.ValidationError),
                     raises(lambda: AM.save_alert_settings(alert_smtp_port=0), frappe.ValidationError),
                     raises(lambda: AM.save_alert_settings(alert_email_to="a@example.com\r\nBcc: evil@example.com"), frappe.ValidationError),
                     raises(lambda: AM.save_alert_settings(alert_smtp_starttls=0, alert_smtp_user=SMTP_USER), frappe.ValidationError)]
                AM.save_alert_settings(paris_alert_smtp_ca_file="/tmp/evil-ca.pem", alert_smtp_password="Not-Stored-1234", cmd="x")
            finally:
                frappe.set_user("Administrator")
            frappe.db.rollback()
            raw = frappe.db.get_singles_dict(B.SETTINGS)
            pw = get_decrypted_password(B.SETTINGS, B.SETTINGS, "alert_smtp_password", raise_exception=False)
            return (all(e) and "paris_alert_smtp_ca_file" not in raw and pw != "Not-Stored-1234" and settings_now().get("alert_smtp_starttls") == 1, f"{e} pw {bool(pw)}")
        check("bad_values_refused_login_without_STARTTLS_refused_and_the_CA_file_or_password_cannot_be_set_through_the_settings_call", bad_values)

        # ======================================================== 4. the owner sets it up; the password goes to the password store only
        def owner_sets_up():
            frappe.set_user(OWNER)
            try:
                r = AM.save_alert_settings(**good)
                rp = AM.save_alert_password(password=SMTP_PW)
                st = AM.alert_status()
            finally:
                frappe.set_user("Administrator")
            frappe.db.commit()
            stored = get_decrypted_password(B.SETTINGS, B.SETTINGS, "alert_smtp_password", raise_exception=False)
            raw = json.dumps(frappe.db.get_singles_dict(B.SETTINGS), default=str)
            audit = json.dumps(frappe.get_all("PARIS Audit Log", filters={"creation": [">", frappe.utils.add_to_date(frappe.utils.now_datetime(), minutes=-10)]},
                                              fields=["*"], limit_page_length=500), default=str)
            errs = json.dumps(frappe.get_all("Error Log", fields=["error"], order_by="creation desc", limit_page_length=50), default=str)
            wa = json.dumps(frappe.get_all("PARIS WhatsApp Message", fields=["message"], order_by="creation desc", limit_page_length=50), default=str)
            leak = any(SMTP_PW in x for x in (json.dumps(r, default=str), json.dumps(rp, default=str), json.dumps(st, default=str), raw, audit, errs, wa))
            return (stored == SMTP_PW and st.get("password_set") and st.get("enabled") == 1 and not leak and "alert e-mail" in audit,
                    f"stored {stored == SMTP_PW} status {st} leak {leak}")
        check("owner_saves_the_settings_and_the_password_logged_password_only_in_the_password_store_never_returned_or_logged", owner_sets_up)

        # ======================================================== 5. test e-mail; no STARTTLS / untrusted certificate: nothing sent
        def test_mail():
            n = mails()
            frappe.set_user(OWNER)
            try:
                r = AM.send_test_email()
            finally:
                frappe.set_user("Administrator")
            frappe.db.commit()
            new = list(SINK.messages)[n:]
            txt = mail_texts(n)
            return (r.get("sent") and len(new) == 1 and new[0]["tls"] and new[0]["auth"] == SMTP_USER and new[0]["to"] == [TO] and "test" in txt[0].lower()
                    and frappe.local.site in txt[0] and no_secret_in_mails() and SMTP_PW not in json.dumps(r, default=str), f"{r} new {len(new)}")
        check("owner_test_e_mail_reaches_the_fake_SMTP_over_STARTTLS_with_the_login_and_no_secret_in_it", test_mail)

        def no_starttls():
            plain = FakeSMTP(tls_ctx, SMTP_USER, SMTP_PW, offer_starttls=False)
            try:
                AM.apply_settings({"alert_smtp_port": plain.port}, OWNER)
                frappe.db.commit()
                frappe.set_user(OWNER)
                try:
                    r = AM.send_test_email()
                finally:
                    frappe.set_user("Administrator")
                return (not r.get("sent") and plain.count() == 0 and plain.auth_attempts == [] and plain.sessions >= 1 and SMTP_PW not in json.dumps(r, default=str),
                        f"{r} sessions {plain.sessions} auth {plain.auth_attempts}")
            finally:
                plain.stop()
                AM.apply_settings({"alert_smtp_port": SINK.port}, OWNER)
                frappe.db.commit()
        check("server_without_STARTTLS_gets_nothing_not_even_the_login_password_never_sent_in_clear", no_starttls)

        def untrusted():
            n, a = mails(), len(SINK.auth_attempts)
            frappe.local.conf["paris_alert_smtp_ca_file"] = ""          # the system trust store does not know the fake test CA
            frappe.set_user(OWNER)
            try:
                r = AM.send_test_email()
            finally:
                frappe.set_user("Administrator")
                frappe.local.conf["paris_alert_smtp_ca_file"] = ca_file
            return (not r.get("sent") and mails() == n and len(SINK.auth_attempts) == a, f"{r}")
        check("server_with_an_untrusted_certificate_gets_nothing_not_even_the_login", untrusted)

        # ======================================================== 6. real alerts: backup failure, refused attempt, a secret in the text, de-duplication
        frappe.cache.delete_keys(AM.CACHE)
        frappe.cache.delete_keys("paris_backup_alert:")

        def backup_failure():
            n = mails()

            def boom(_tmp):
                raise RuntimeError(f"fake dump failure for the b6a test {TAG}")
            B.run_backup(dump=boom)
            frappe.db.commit()
            txt = mail_texts(n)
            return (len(txt) == 1 and "FAILED" in txt[0] and "Backup" in txt[0] and no_secret_in_mails(), f"{[t[:120] for t in txt]}")
        check("a_backup_failure_alert_reaches_the_fake_SMTP", backup_failure)

        def refused_mailed():
            n = mails()
            frappe.set_user(SM2)
            try:
                raises(lambda: AM.save_alert_settings(alert_email_to="attacker@example.com"), frappe.PermissionError)
            finally:
                frappe.set_user("Administrator")
            frappe.db.commit()
            txt = mail_texts(n)
            return (len(txt) == 1 and "refused" in txt[0] and SM2 in txt[0] and settings_now().get("alert_email_to") == TO, f"{[t[:160] for t in txt]}")
        check("a_refused_attempt_on_the_settings_is_mailed_to_the_owner", refused_mailed)

        def scrubbed():
            n = mails()
            B.alert(f"B6A probe: a library put the password {SMTP_PW} in an error text {TAG}")
            frappe.db.commit()
            txt = mail_texts(n)
            return (len(txt) == 1 and "[redacted]" in txt[0] and SMTP_PW not in txt[0] and no_secret_in_mails(), f"{len(txt)}")
        check("a_secret_inside_an_alert_text_is_redacted_in_the_mail", scrubbed)

        def dedupe():
            n = mails()
            for i in range(3):
                B.alert(f"B6A same alert {TAG}: the standby server does not answer (seen at 10:0{i})")
            B.alert(f"B6A another alert {TAG}: backup late")
            frappe.db.commit()
            txt = mail_texts(n)
            same = [t for t in txt if "same alert" in t]
            other = [t for t in txt if "another alert" in t]
            rows = frappe.db.count(B.RUN, {"kind": "Alert", "detail": ["like", f"B6A same alert {TAG}%"]})
            return (len(same) == 1 and len(other) == 1 and "2 more alert" in other[0] and rows == 3, f"same {len(same)} other {len(other)} rows {rows}")
        check("the_same_alert_is_mailed_once_every_one_is_still_recorded_and_the_held_back_count_is_told_in_the_next_mail", dedupe)

        # ======================================================== 7. read-only database (the primary fenced), then back
        frappe.cache.delete_keys(AM.CACHE)
        frappe.db.commit()
        cur_timeout = step("semi-sync timeout", lambda: int(frappe.db.sql("select @@rpl_semi_sync_master_timeout")[0][0])) or 2000
        cfg_rp = dict(R.DEFAULTS, replica_enabled=1, replica_policy="degrade", replica_slow_ms=cur_timeout if 200 <= cur_timeout <= 60000 else 2000)
        healthy = {"reachable": True, "io_running": True, "sql_running": True, "lag": 0, "ssl": True, "read_only": True, "last_error": "", "gtid_slave_pos": "",
                   "configured": True}
        probe = f"B6A read-only probe {TAG}: the primary is fenced"
        rows_before = frappe.db.count(B.RUN, {"kind": "Alert", "detail": ["like", f"{probe}%"]})
        ro_mail = {}
        ROW = {}
        try:
            primary_sql("SET GLOBAL read_only = 1")
            check("test_setup_the_applications_database_is_now_read_only", lambda: (app_read_only() == 1, "app connection sees read_only"))

            def ro_alert():
                n = mails()
                ok_return = not raises(lambda: B.alert(probe))
                frappe.db.rollback()
                txt = mail_texts(n)
                ro_mail["n"] = mails()
                rows = frappe.db.count(B.RUN, {"kind": "Alert", "detail": ["like", f"{probe}%"]})
                return (ok_return and len(txt) == 1 and probe in txt[0] and rows == rows_before, f"returned {ok_return} mails {len(txt)} rows {rows - rows_before}")
            check("read_only_database_the_alert_e_mail_still_goes_and_alert_does_not_raise", ro_alert)

            def f5_eval():
                ev = R.evaluate(RP.primary_status(), healthy, cfg_rp)
                return ("primary_read_only" in ev["problems"] and not ev["protected"] and ev["state"] == "read_only", ev)
            check("RB4_F5_self_fenced_primary_with_a_healthy_standby_is_NOT_protected", f5_eval)

            def f5_monitor():
                n = mails()
                RP.settings, RP.standby_status = (lambda: dict(cfg_rp)), (lambda: dict(healthy))
                frappe.cache.delete_value("paris_replica:problems")
                try:
                    ev = RP.monitor()
                finally:
                    RP.settings, RP.standby_status = orig_rp
                frappe.db.rollback()
                txt = mail_texts(n)
                # one mail per NEW problem: the stack may show others too (e.g. policy_not_applied), so the count is on the READ-ONLY mail
                return (ev and "primary_read_only" in ev["problems"] and sum("READ-ONLY" in t for t in txt) == 1, f"{ev and ev['problems']} {[t[:120] for t in txt]}")
            check("RB4_F5_the_standby_monitor_mails_the_read_only_primary_without_any_database_write", f5_monitor)
            ROW["ro_window"] = True
        finally:
            step("read_only back", lambda: primary_sql("SET GLOBAL read_only = 0") if not ro_before else None)
        check("test_setup_the_applications_database_is_writable_again", lambda: (app_read_only() == 0, ""))

        def recorded_later():
            n = mails()
            frappe.db.rollback()
            AM.every_minute()
            RP.flush_pending()
            frappe.db.commit()
            rows = frappe.db.count(B.RUN, {"kind": "Alert", "detail": ["like", f"{probe}%"]})
            held = frappe.db.count(B.RUN, {"kind": "Alert", "detail": ["like", "%READ-ONLY%"], "creation": [">", frappe.utils.add_to_date(frappe.utils.now_datetime(), minutes=-10)]})
            return (rows == rows_before + 1 and held >= 1 and mails() == n, f"rows {rows - rows_before} held {held} new mails {mails() - n}")
        check("writes_back_the_alerts_of_the_read_only_period_are_recorded_without_a_second_mail", recorded_later)

        # ======================================================== 8. heartbeat + the OUTSIDE monitor (a separate process, as on the standby / witness host)
        def heartbeat():
            AM.every_minute()
            frappe.db.commit()
            age = frappe.db.sql("select unix_timestamp() - beat_ts from `tabPARIS Alert Heartbeat` where name = 'app'")
            return (bool(age) and 0 <= int(age[0][0]) <= 120, age)
        check("the_app_heartbeat_is_written_every_minute_while_e_mail_alerts_are_on", heartbeat)

        db = frappe.conf.db_name
        step("monitor login", lambda: (primary_sql(f"CREATE USER IF NOT EXISTS '{mon_user}'@'%' IDENTIFIED BY '{MON_PW}'"),
                                       primary_sql(f"GRANT SELECT ON `{db}`.`tabPARIS Alert Heartbeat` TO '{mon_user}'@'%'")))
        dbcnf = os.path.join(tmp, "monitor-db.cnf")
        fd = os.open(dbcnf, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as fh:
            fh.write(f"[client]\nuser={mon_user}\npassword={MON_PW}\n")
        client = shutil.which("mariadb") or shutil.which("mysql") or "mariadb"
        witness = socket.socket()
        witness.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        witness.bind(("127.0.0.1", 0))
        witness.listen(64)
        wit_port = witness.getsockname()[1]

        def _accept():
            while True:
                try:
                    c, _a = witness.accept()
                    c.close()
                except OSError:
                    return
        threading.Thread(target=_accept, daemon=True).start()
        s_ = socket.socket()
        s_.bind(("127.0.0.1", 0))
        dead = s_.getsockname()[1]
        s_.close()
        state = os.path.join(tmp, "monitor-state.json")
        cfgp = os.path.join(tmp, "monitor.ini")
        logic = frappe.get_app_path("paris_erp", "alert_logic.py")
        outs = []

        def write_cfg(healthy_=True, heartbeat_minutes=5, mode=0o600):
            txt = f"""[monitor]
name = b6a-standby
site_url = {BASE if healthy_ else f"http://127.0.0.1:{dead}"}
site_host = {frappe.local.site}
db_host = {(frappe.conf.get("db_host") or "db") if healthy_ else "127.0.0.1"}
db_port = {int(frappe.conf.get("db_port") or 3306) if healthy_ else dead}
db_name = {db}
db_defaults_file = {dbcnf}
db_client = {client}
witness_host = 127.0.0.1
witness_port = {wit_port if healthy_ else dead}
heartbeat_max_minutes = {heartbeat_minutes}
confirm_runs = 1
state_file = {state}
timeout = 5

[smtp]
host = localhost
port = {SINK.port}
user = {SMTP_USER}
password = {SMTP_PW}
starttls = 1
sender = {SMTP_USER}
to = {TO}
ca_file = {ca_file}
"""
            if os.path.exists(cfgp):
                os.chmod(cfgp, 0o600)
            with open(cfgp, "w") as fh:
                fh.write(txt)
            os.chmod(cfgp, mode)

        def mon():
            r = subprocess.run([sys.executable, "-I", logic, cfgp], capture_output=True, text=True, timeout=180)
            outs.append(r.stdout + r.stderr)
            return r.returncode, r.stdout + r.stderr

        def cfg_refused():
            write_cfg(healthy_=False, mode=0o644)
            n = mails()
            rc, out = mon()
            return (rc != 0 and mails() == n and "0600" in out, f"rc {rc} {out[-200:]}")
        check("outside_monitor_refuses_a_config_that_others_can_read_nothing_sent", cfg_refused)

        def healthy_run():
            AM.every_minute()
            frappe.db.commit()
            write_cfg()
            n = mails()
            rc, out = mon()
            return (rc == 0 and mails() == n, f"rc {rc} new {mails() - n} {out[-300:]}")
        check("outside_monitor_healthy_site_primary_witness_and_heartbeat_no_mail_positive_control", healthy_run)

        def dead_run():
            write_cfg(healthy_=False)
            n = mails()
            rc, out = mon()
            txt = mail_texts(n)
            subj = [t.split("\n")[0] for t in txt]
            ROW["dead_n"] = mails()
            return (rc == 0 and len(txt) == 3 and sum("web site" in s for s in subj) == 1 and sum("cannot be reached" in s for s in subj) == 1
                    and sum("witness" in s for s in subj) == 1 and all(m["tls"] for m in list(SINK.messages)[n:]), f"rc {rc} {subj} {out[-200:]}")
        check("outside_monitor_dead_site_unreachable_primary_address_and_silent_witness_port_one_mail_each", dead_run)

        def dead_again():
            n = mails()
            rc, out = mon()
            return (rc == 0 and mails() == n, f"rc {rc} new {mails() - n}")
        check("outside_monitor_second_run_with_the_same_problems_sends_nothing_more", dead_again)

        def recovery():
            AM.every_minute()
            frappe.db.commit()
            write_cfg()
            n = mails()
            rc, out = mon()
            txt = mail_texts(n)
            n2 = mails()
            rc2, _o = mon()
            return (rc == 0 and len(txt) == 3 and all("BACK TO NORMAL" in t.split("\n")[0] for t in txt) and mails() == n2, f"{[t.split(chr(10))[0] for t in txt]} again {mails() - n2}")
        check("outside_monitor_recovery_one_mail_each_then_nothing", recovery)

        def ro_monitor():
            n = mails()
            try:
                primary_sql("SET GLOBAL read_only = 1")
                rc, out = mon()
                txt = mail_texts(n)
            finally:
                step("read_only back", lambda: primary_sql("SET GLOBAL read_only = 0") if not ro_before else None)
            AM.every_minute()
            frappe.db.commit()
            m = mails()
            rc2, out2 = mon()
            rec = mail_texts(m)
            return (rc == 0 and len(txt) == 1 and "READ-ONLY" in txt[0] and len(rec) == 1 and "BACK TO NORMAL" in rec[0], f"{[t[:100] for t in txt]} {[t[:100] for t in rec]}")
        check("outside_monitor_read_only_primary_one_mail_and_one_recovery_mail", ro_monitor)

        def old_heartbeat():
            n = mails()
            primary_sql(f"UPDATE `{db}`.`tabPARIS Alert Heartbeat` SET beat_ts = UNIX_TIMESTAMP() - 3600 WHERE name = 'app'")
            rc, out = mon()
            txt = mail_texts(n)
            AM.every_minute()
            frappe.db.commit()
            m = mails()
            rc2, out2 = mon()
            rec = mail_texts(m)
            return (len(txt) == 1 and "heartbeat" in txt[0] and len(rec) == 1 and "BACK TO NORMAL" in rec[0], f"{[t[:100] for t in txt]} {[t[:100] for t in rec]}")
        check("outside_monitor_old_app_heartbeat_one_mail_and_one_recovery_mail", old_heartbeat)

        def mon_login_scope():
            def q(sql):
                r = subprocess.run([client, f"--defaults-extra-file={dbcnf}", "-h", frappe.conf.get("db_host") or "db", "-P", str(int(frappe.conf.get("db_port") or 3306)),
                                    "--connect-timeout=5", "-N", "-B", "-e", sql], capture_output=True, text=True, timeout=30)
                return r.returncode, r.stdout.strip()
            hb = q(f"SELECT beat_ts FROM `{db}`.`tabPARIS Alert Heartbeat` WHERE name = 'app'")
            usr = q(f"SELECT count(*) FROM `{db}`.`tabUser`")
            inv = q(f"SELECT count(*) FROM `{db}`.`tabSales Invoice`")
            return (hb[0] == 0 and hb[1].isdigit() and usr[0] != 0 and inv[0] != 0, f"heartbeat {hb} user {usr[0]} invoice {inv[0]}")
        check("the_monitor_login_reads_the_heartbeat_table_only_not_users_or_sales", mon_login_scope)

        check("no_secret_in_any_mail_or_any_outside_monitor_output", lambda: (no_secret_in_mails() and not any(s in o for o in outs for s in SECRETS if len(s) >= 8),
                                                                             f"mails {len(SINK.messages)}"))
    except Exception as e:  # noqa: BLE001
        try:
            frappe.db.rollback()
        except Exception:  # noqa: BLE001
            pass
        _out("script_completed", False, _err(e))
    finally:
        frappe.set_user("Administrator")
        OW.owner_account = orig_owner
        RP.settings, RP.standby_status = orig_rp
        if ro_before == 0:
            step("cleanup read_only", lambda: primary_sql("SET GLOBAL read_only = 0"))
        try:
            frappe.db.rollback()
        except Exception:  # noqa: BLE001
            pass
        step("cleanup alert settings", lambda: AM.apply_settings({"alert_email_enabled": 0}, "Administrator") if AM else None)
        step("cleanup commit", lambda: frappe.db.commit())
        step("cleanup monitor login", lambda: primary_sql(f"DROP USER IF EXISTS '{mon_user}'@'%'"))
        step("cleanup replica cache", lambda: [frappe.cache.set_value("paris_replica:" + k, v) if v is not None else frappe.cache.delete_value("paris_replica:" + k)
                                               for k, v in rp_cache.items()])
        if AM:
            step("cleanup alert cache", lambda: frappe.cache.delete_keys(AM.CACHE))
        step("cleanup ca conf", lambda: frappe.local.conf.pop("paris_alert_smtp_ca_file", None))
        step("cleanup scheduler", lambda: update_site_config("pause_scheduler", paused_before if paused_before is not None else 0))
        if witness is not None:
            step("cleanup witness", witness.close)
        if SINK is not None:
            SINK.stop()
        shutil.rmtree(tmp, ignore_errors=True)

        def left_as_found():
            ro = int(primary_sql("select @@global.read_only")[0][0])
            s = AM.settings() if AM else {}
            return (ro == (ro_before or 0) and app_read_only() == (ro_before or 0) and s.get("alert_email_enabled") == 0, f"read_only {ro} (before {ro_before}) alerts {s.get('alert_email_enabled')}")
        check("stack_left_as_found_primary_writable_e_mail_alerts_off", left_as_found)


try:
    run()
finally:
    frappe.set_user("Administrator")
    print(f"CHECK {SYS} script_finished=" + ("PASS" if RES and all(ok for _n, ok in RES) else "FAIL"), flush=True)
'''
exec(compile(SRC, "paris_b6a_runtime", "exec"), {"__name__": "__paris_b6a__"})

print("INFO b6a end of script", flush=True)
