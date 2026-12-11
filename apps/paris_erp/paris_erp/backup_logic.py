"""D-087 (B1): the pure part of the daily encrypted backup. No Frappe import, so tests/paris/test_b1_backup.py runs it with plain pytest.

Encryption = a "sealed box" with the Python standard library only (the unit CI job installs nothing but pytest):
  - the OWNER holds a private key (32 bytes, X25519). The site holds only the PUBLIC key, so the daily job can encrypt but can never read an old backup back.
  - per backup: a fresh ephemeral X25519 key; shared secret -> two subkeys (HKDF-SHA256 style, HMAC): one for the stream cipher, one for the MAC.
  - stream cipher: SHAKE-256 as a keyed XOF, one block per chunk (key || nonce || chunk index); encrypt-then-MAC with HMAC-SHA256 over header + all ciphertext.
  - file = MAGIC | ephemeral public key (32) | nonce (16) | chunk size (4) | ciphertext | MAC (32). A flipped bit anywhere fails the MAC BEFORE any plaintext is returned.
  - the checksum stored with each backup is SHA-256 of the whole encrypted file (checked first, cheaply, without any key).
The X25519 here is RFC 7748 in pure Python (not constant-time): it is used once per backup on the site (ephemeral key) and on the owner's own machine to open one. Tested against
the RFC 7748 vectors. The same file can be sealed to more than one recipient (the owner AND the site's drill key): each recipient gets his own small wrapped header.
Key splitting (owner + second trusted person, docs/features/B1.md): 2-of-2 XOR shares of the private key; both are needed, one alone is random noise.
"""
import datetime
import hashlib
import hmac
import json
import os
import secrets
import struct

MAGIC = b"PARISBK1"
CHUNK = 1 << 20
P = 2**255 - 19
A24 = 121665
BASE = (9).to_bytes(32, "little")


# ------------------------------------------------------------------------------------------------------------------------------ X25519 (RFC 7748)
def _clamp(k):
    b = bytearray(k)
    b[0] &= 248
    b[31] &= 127
    b[31] |= 64
    return int.from_bytes(b, "little")


def x25519(k, u):
    if len(k) != 32 or len(u) != 32:
        raise ValueError("x25519 needs 32 bytes")
    k = _clamp(k)
    x1 = int.from_bytes(u, "little") & ((1 << 255) - 1)
    x2, z2, x3, z3, swap = 1, 0, x1, 1, 0
    for t in range(254, -1, -1):
        kt = (k >> t) & 1
        swap ^= kt
        if swap:
            x2, x3, z2, z3 = x3, x2, z3, z2
        swap = kt
        a, b = (x2 + z2) % P, (x2 - z2) % P
        aa, bb = a * a % P, b * b % P
        e = (aa - bb) % P
        c, d = (x3 + z3) % P, (x3 - z3) % P
        da, cb = d * a % P, c * b % P
        x3, z3 = (da + cb) ** 2 % P, x1 * (da - cb) ** 2 % P
        x2, z2 = aa * bb % P, e * (aa + A24 * e) % P
    if swap:
        x2, x3, z2, z3 = x3, x2, z3, z2
    out = x2 * pow(z2, P - 2, P) % P
    return out.to_bytes(32, "little")


def generate_keypair():
    """(private, public) 32-byte values. The private one goes to the owner (shown once, never stored by the site)."""
    priv = secrets.token_bytes(32)
    return priv, x25519(priv, BASE)


def public_from_private(priv):
    return x25519(priv, BASE)


# ------------------------------------------------------------------------------------------------------------------------------ key text and splitting
def encode_key(b):
    import base64
    s = base64.b32encode(b).decode().rstrip("=")
    return "-".join(s[i:i + 6] for i in range(0, len(s), 6))


def decode_key(text):
    import base64
    s = "".join(ch for ch in text.upper() if ch.isalnum())
    s += "=" * (-len(s) % 8)
    b = base64.b32decode(s)
    if len(b) != 32:
        raise ValueError("a key is 32 bytes")
    return b


def split_key(priv):
    """2-of-2: (share_owner, share_second_person). Either alone is uniformly random."""
    a = secrets.token_bytes(len(priv))
    return a, bytes(x ^ y for x, y in zip(a, priv))


def join_key(a, b):
    return bytes(x ^ y for x, y in zip(a, b))


# ------------------------------------------------------------------------------------------------------------------------------ seal / open
def _kdf(shared, eph_pub, rcpt_pub, label):
    prk = hmac.new(b"paris-backup-v1" + eph_pub + rcpt_pub, shared, hashlib.sha256).digest()
    return hmac.new(prk, label + b"\x01", hashlib.sha256).digest()


def _xor(data, ks):
    n = len(data)
    return (int.from_bytes(data, "little") ^ int.from_bytes(ks, "little")).to_bytes(n, "little") if n else b""


def _keystream(ekey, nonce, idx, n):
    return hashlib.shake_256(ekey + nonce + struct.pack("<Q", idx)).digest(n)


def _wrap_master(master, rcpt_pub):
    """Wrap the per-file master key to one recipient: ephemeral X25519, XOR with a derived pad, MAC. 32 + 32 + 32 bytes."""
    eph_priv, eph_pub = generate_keypair()
    shared = x25519(eph_priv, rcpt_pub)
    pad = _kdf(shared, eph_pub, rcpt_pub, b"wrap")
    wrapped = bytes(a ^ b for a, b in zip(master, pad))
    tag = hmac.new(_kdf(shared, eph_pub, rcpt_pub, b"wrapmac"), eph_pub + wrapped, hashlib.sha256).digest()
    return eph_pub + wrapped + tag


def _unwrap_master(block, priv):
    eph_pub, wrapped, tag = block[:32], block[32:64], block[64:96]
    rcpt_pub = public_from_private(priv)
    shared = x25519(priv, eph_pub)
    want = hmac.new(_kdf(shared, eph_pub, rcpt_pub, b"wrapmac"), eph_pub + wrapped, hashlib.sha256).digest()
    if not hmac.compare_digest(want, tag):
        return None
    pad = _kdf(shared, eph_pub, rcpt_pub, b"wrap")
    return bytes(a ^ b for a, b in zip(wrapped, pad))


class IntegrityError(Exception):
    """The file was changed, cut short, or is not a PARIS backup."""


class WrongKey(Exception):
    """No recipient block opens with this key."""


def seal_file(src, dst, recipients):
    """Encrypt src -> dst for the public keys in `recipients` (at least one). Returns the SHA-256 hex of the encrypted file."""
    if not recipients:
        raise ValueError("at least one recipient key")
    master, nonce = secrets.token_bytes(32), secrets.token_bytes(16)
    ekey, mkey = (hmac.new(master, lab, hashlib.sha256).digest() for lab in (b"enc", b"mac"))
    header = MAGIC + bytes([len(recipients)]) + b"".join(_wrap_master(master, r) for r in recipients) + nonce + struct.pack("<I", CHUNK)
    mac, total = hmac.new(mkey, header, hashlib.sha256), hashlib.sha256()
    with open(src, "rb") as fi, open(dst, "wb") as fo:
        fo.write(header)
        total.update(header)
        idx = 0
        while True:
            buf = fi.read(CHUNK)
            if not buf:
                break
            ct = _xor(buf, _keystream(ekey, nonce, idx, len(buf)))
            mac.update(ct)
            fo.write(ct)
            total.update(ct)
            idx += 1
        tag = mac.digest()
        fo.write(tag)
        total.update(tag)
    return total.hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(CHUNK), b""):
            h.update(b)
    return h.hexdigest()


def open_file(src, dst, priv):
    """Decrypt src -> dst with the private key. The MAC is verified over the whole file FIRST; on any failure nothing is written to dst."""
    size = os.path.getsize(src)
    with open(src, "rb") as fi:
        head = fi.read(9)
        if len(head) < 9 or head[:8] != MAGIC:
            raise IntegrityError("not a PARIS backup")
        n = head[8]
        hlen = 9 + 96 * n + 16 + 4
        if n < 1 or size < hlen + 32:
            raise IntegrityError("truncated")
        fi.seek(0)
        header = fi.read(hlen)
        blocks = [header[9 + 96 * i:9 + 96 * (i + 1)] for i in range(n)]
        nonce, chunk = header[9 + 96 * n:9 + 96 * n + 16], struct.unpack("<I", header[-4:])[0]
        if chunk != CHUNK:
            raise IntegrityError("bad header")
        master = next((m for m in (_unwrap_master(b, priv) for b in blocks) if m), None)
        if master is None:
            raise WrongKey("this key does not open the backup")
        ekey, mkey = (hmac.new(master, lab, hashlib.sha256).digest() for lab in (b"enc", b"mac"))
        mac, left = hmac.new(mkey, header, hashlib.sha256), size - hlen - 32
        while left > 0:
            b = fi.read(min(CHUNK, left))
            mac.update(b)
            left -= len(b)
        if not hmac.compare_digest(mac.digest(), fi.read(32)):
            raise IntegrityError("checksum/MAC mismatch: the backup was changed or damaged")
        fi.seek(hlen)
        left, idx, tmp = size - hlen - 32, 0, dst + ".part"
        try:
            with open(tmp, "wb") as fo:
                while left > 0:
                    b = fi.read(min(CHUNK, left))
                    fo.write(_xor(b, _keystream(ekey, nonce, idx, len(b))))
                    left -= len(b)
                    idx += 1
            os.replace(tmp, dst)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)


# ------------------------------------------------------------------------------------------------------------------------------ manifest and secrets in the config
SECRET_HINTS = ("password", "secret", "key", "token", "pwd", "passwd", "credential", "private")


def redact_config(conf):
    """The site config WITHOUT secrets in clear: every value whose name looks secret (at any depth) becomes "<redacted>"."""
    if isinstance(conf, dict):
        return {k: ("<redacted>" if any(h in str(k).lower() for h in SECRET_HINTS) else redact_config(v)) for k, v in conf.items()}
    if isinstance(conf, list):
        return [redact_config(v) for v in conf]
    return conf


def manifest(name, created, size, sha256, parts, site):
    return json.dumps({"name": name, "created": created, "size": size, "sha256": sha256, "parts": sorted(parts), "site": site, "format": "PARISBK1"}, sort_keys=True)


def verify_manifest(path_file, manifest_text):
    m = json.loads(manifest_text)
    return sha256_file(path_file) == m.get("sha256") and os.path.getsize(path_file) == m.get("size")


# ------------------------------------------------------------------------------------------------------------------------------ retention
def _as_date(x):
    return x.date() if isinstance(x, datetime.datetime) else x


def retention_keep(dates, daily=14, weekly=8, monthly=12):
    """`dates`: dates (or datetimes) of the backups, one or more per day. Returns the set of the ones KEPT (dates): the newest `daily` days; then the newest backup of each of the
    `weekly` latest ISO weeks; then the newest of each of the `monthly` latest months. Everything else is pruned. The newest backup is always kept."""
    days = sorted({_as_date(d) for d in dates}, reverse=True)
    keep = set(days[:max(daily, 1)])
    for key_fn, n in ((lambda d: d.isocalendar()[:2], weekly), (lambda d: (d.year, d.month), monthly)):
        seen = []
        for d in days:                      # newest first: the first day of each period is its newest backup
            k = key_fn(d)
            if k not in [s[0] for s in seen]:
                seen.append((k, d))
        keep.update(d for _, d in seen[:max(n, 0)])
    return keep


def to_prune(names_dates, daily=14, weekly=8, monthly=12):
    """names_dates: list of (name, datetime). Keeps, per kept day, every backup of that day only for the newest one: returns the names to delete."""
    keep_days = retention_keep([d for _, d in names_dates], daily, weekly, monthly)
    newest = {}
    for n, d in sorted(names_dates, key=lambda x: x[1]):
        newest[_as_date(d)] = n
    keepers = {newest[d] for d in keep_days if d in newest}
    return sorted(n for n, _ in names_dates if n not in keepers)


# ------------------------------------------------------------------------------------------------------------------------------ status / lateness
def is_late(last_success, now, hours=26):
    return last_success is None or (now - last_success) > datetime.timedelta(hours=hours)


def drill_late(last_drill, now, days=35):
    return last_drill is None or (now - last_drill) > datetime.timedelta(days=days)


def due_today(now, run_time_hhmm, last_attempt_date):
    """The job is checked every few minutes: run once per day, at or after the owner's time."""
    hh, mm = (int(x) for x in run_time_hhmm.split(":")[:2])
    return (now.hour, now.minute) >= (hh, mm) and last_attempt_date != now.date()


def drill_checks(before, restored, after=None):
    """The short check of a restore drill. `before` / `after` are the metrics taken just before and just after the dump (the same when the site was quiet), `restored` the metrics of the
    throwaway site: {doc_counts: {doctype: n}, gl_balance, stock_balance, login_ok}. Counts must lie between the two readings, the restored ledger must balance (debit - credit = 0),
    the stock balance must lie between the two readings, and a login must work. Returns (ok, [failed names])."""
    after = after or before
    bad = []
    r_counts = restored.get("doc_counts") or {}
    for dt, lo in (before.get("doc_counts") or {}).items():
        hi = (after.get("doc_counts") or {}).get(dt, lo)
        n = r_counts.get(dt)
        if n is None or not (min(lo, hi) <= n <= max(lo, hi)):
            bad.append(f"count:{dt}")
    try:
        if round(float(restored.get("gl_balance", 1)), 2) != 0:
            bad.append("gl_balance")
    except (TypeError, ValueError):
        bad.append("gl_balance")
    try:
        lo, hi = sorted((float(before.get("stock_balance", 0)), float(after.get("stock_balance", 0))))
        if not (round(lo, 2) <= round(float(restored.get("stock_balance", lo - 1)), 2) <= round(hi, 2)):
            bad.append("stock_balance")
    except (TypeError, ValueError):
        bad.append("stock_balance")
    if not restored.get("login_ok"):
        bad.append("login")
    return (not bad), bad
