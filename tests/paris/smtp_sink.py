"""B6 part ALERT (R5-03 + RB4 F5): a tiny FAKE SMTP server for the tests, stdlib only (plus `cryptography` or the `openssl` command for the fake certificates).

It never relays anything: every message is kept in memory (envelope, raw bytes, whether STARTTLS was used, who logged in). It answers EHLO / HELO, STARTTLS (when it
is given a TLS context and `offer_starttls`), AUTH PLAIN (it records every attempt and whether it came before or after STARTTLS), MAIL, RCPT, DATA, RSET, NOOP, QUIT.
`make_tls(folder)` makes a throw-away test CA and a certificate for `localhost` / 127.0.0.1 signed by it.

The block between the SINK markers is copied VERBATIM into tests/paris/b6a_runtime_attacks.py (a runtime script is copied alone into the container);
tests/paris/test_b6a_alert.py checks that the two copies are the same.
"""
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
