"""D-087 (B1): the pure part of the daily encrypted backup. No Frappe import, so tests/paris/test_b1_backup.py runs it with plain pytest.

Encryption = a "sealed box" with the Python standard library only (the unit CI job installs nothing but pytest):
  - the OWNER holds a private key (32 bytes, X25519). The site holds only the PUBLIC key, so the daily job can encrypt but can never read an old backup back.
  - per backup: a fresh ephemeral X25519 key; shared secret -> two subkeys (HKDF-SHA256 style, HMAC): one for the stream cipher, one for the MAC.
  - stream cipher: SHAKE-256 as a keyed XOF, one block per chunk (key || nonce || chunk index); encrypt-then-MAC with HMAC-SHA256 over header + all ciphertext.
  - file = MAGIC | recipient blocks | nonce (16) | chunk size (4) | context length (2) | context (JSON: backup name + creation time, RB1 F1) | ciphertext | MAC (32). The MAC covers the context,
    so an old backup renamed to a newer name, or a date changed in the header, is refused on open. A flipped bit anywhere fails the MAC BEFORE any plaintext is returned.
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
import re
import secrets
import struct

MAGIC = b"PARISBK2"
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


def context(name, created):
    """The name and creation time bound into the MAC-covered header (RB1 F1)."""
    return json.dumps({"name": name, "created": created}, sort_keys=True).encode()


def seal_file(src, dst, recipients, ctx=b""):
    """Encrypt src -> dst for the public keys in `recipients` (at least one). `ctx` (see context()) is bound into the MAC-covered header. Returns the SHA-256 hex of the encrypted file."""
    if not recipients:
        raise ValueError("at least one recipient key")
    if len(ctx) > 4096:
        raise ValueError("context too long")
    master, nonce = secrets.token_bytes(32), secrets.token_bytes(16)
    ekey, mkey = (hmac.new(master, lab, hashlib.sha256).digest() for lab in (b"enc", b"mac"))
    header = MAGIC + bytes([len(recipients)]) + b"".join(_wrap_master(master, r) for r in recipients) + nonce + struct.pack("<I", CHUNK) + struct.pack("<H", len(ctx)) + ctx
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


def _parse_header(fi, size):
    head = fi.read(9)
    if len(head) < 9 or head[:8] != MAGIC:
        raise IntegrityError("not a PARIS backup")
    n = head[8]
    base = 9 + 96 * n + 16 + 4
    if n < 1 or size < base + 2 + 32:
        raise IntegrityError("truncated")
    fi.seek(0)
    pre = fi.read(base + 2)
    clen = struct.unpack("<H", pre[-2:])[0]
    if size < base + 2 + clen + 32:
        raise IntegrityError("truncated")
    header = pre + fi.read(clen)
    blocks = [header[9 + 96 * i:9 + 96 * (i + 1)] for i in range(n)]
    nonce, chunk = header[9 + 96 * n:9 + 96 * n + 16], struct.unpack("<I", header[base - 4:base])[0]
    if chunk != CHUNK:
        raise IntegrityError("bad header")
    return header, blocks, nonce, header[base + 2:]


def _ctx_dict(raw):
    try:
        return json.loads(raw.decode()) if raw else {}
    except ValueError:
        raise IntegrityError("bad header") from None


def read_context(path):
    """The (UNVERIFIED until open_file checks the MAC) name/time bound in the header of an encrypted backup."""
    with open(path, "rb") as fi:
        return _ctx_dict(_parse_header(fi, os.path.getsize(path))[3])


def open_file(src, dst, priv, expect_name=None):
    """Decrypt src -> dst with the private key. The MAC is verified over the whole file FIRST; on any failure nothing is written to dst.
    `expect_name`: the backup name it must have been made under (checked after the MAC): an old backup renamed as a newer one is refused (RB1 F1). Returns the bound context."""
    size = os.path.getsize(src)
    with open(src, "rb") as fi:
        header, blocks, nonce, craw = _parse_header(fi, size)
        hlen = len(header)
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
        ctx = _ctx_dict(craw)
        if expect_name is not None and ctx.get("name") != expect_name:
            raise IntegrityError("this file was made as a different backup than the name it carries (renamed or swapped)")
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
        return ctx


# ------------------------------------------------------------------------------------------------------------------------------ manifest and secrets in the config
SECRET_HINTS = ("password", "secret", "key", "token", "pwd", "passwd", "credential", "private")


CRED_URL = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://[^/\s@]*:[^/\s@]+@")


def redact_config(conf):
    """The site config WITHOUT secrets in clear: every value whose name looks secret (at any depth), and every value that is a URL with a password in it (redis://:pw@host), becomes "<redacted>"."""
    if isinstance(conf, str) and CRED_URL.match(conf):
        return "<redacted>"
    if isinstance(conf, dict):
        return {k: ("<redacted>" if any(h in str(k).lower() for h in SECRET_HINTS) else redact_config(v)) for k, v in conf.items()}
    if isinstance(conf, list):
        return [redact_config(v) for v in conf]
    return conf


def manifest(name, created, size, sha256, parts, site):
    return json.dumps({"name": name, "created": created, "size": size, "sha256": sha256, "parts": sorted(parts), "site": site, "format": "PARISBK1"}, sort_keys=True)


def verify_manifest(path_file, manifest_text, name=None):
    """The file matches its manifest. With `name` the manifest must also be the one of THAT backup (a manifest copied from another backup is refused, RB1 F1)."""
    m = json.loads(manifest_text)
    if name is not None and m.get("name") != name:
        return False
    return sha256_file(path_file) == m.get("sha256") and os.path.getsize(path_file) == m.get("size")


def trusted(success_rows, name, sha256):
    """RB1 F1: the ONLY trusted copy of a backup's checksum is the owner-only PARIS Backup Run row (an attacker on the storage target cannot change it). A file is accepted only if a
    Success row has this very name AND this very SHA-256. `success_rows`: dicts with backup_name and sha256."""
    return any(r.get("backup_name") == name and sha256 and r.get("sha256") == sha256 for r in success_rows)


def newest_success(success_rows):
    """RB1r1 N1: the newest recorded Success backup (names carry a sortable timestamp)."""
    rows = [r for r in success_rows if r.get("backup_name")]
    return max(rows, key=lambda r: r["backup_name"]) if rows else None


def is_newest(success_rows, name, sha256):
    """The file is the newest recorded backup, by name AND SHA-256. Deleting the newest files from the target must not let an older one pass."""
    n = newest_success(success_rows)
    return bool(n and sha256 and n["backup_name"] == name and n.get("sha256") == sha256)


def is_newest_name(success_rows, name):
    """`name` is the name of the newest recorded (Success) backup."""
    n = newest_success(success_rows)
    return bool(n and n["backup_name"] == name)


def newest_problem(success_rows, target_names, size_of):
    """None if the newest recorded backup is on the target (both objects, same size), else a sentence. `size_of(name)` gives the object size."""
    n = newest_success(success_rows)
    if not n:
        return None
    nm = n["backup_name"]
    if nm + ".enc" not in target_names or nm + ".json" not in target_names:
        return f"the newest backup {nm} is missing from the storage target"
    if n.get("size") and size_of(nm + ".enc") != n["size"]:
        return f"the newest backup {nm} on the storage target has a different size than recorded"
    return None


def name_belongs(name, site):
    """M6: `name` is a backup of exactly this site (paris-<site>-YYYYMMDD-HHMMSS)."""
    prefix = "paris-" + re.sub(r"[^A-Za-z0-9._-]", "-", site)[:80] + "-"
    return name.startswith(prefix) and re.fullmatch(r"\d{8}-\d{6}", name[len(prefix):]) is not None


# F3: the encryption key travels INSIDE the sealed tar (only the owner's key or the drill key opens it) so a restored site can decrypt its own stored secrets and 2FA seeds.
SECRET_PARTS = ("encryption_key",)


def secrets_text(conf):
    return json.dumps({k: conf[k] for k in SECRET_PARTS if conf.get(k)}, sort_keys=True)


def read_secrets(text):
    d = json.loads(text or "{}")
    return {k: d[k] for k in SECRET_PARTS if isinstance(d.get(k), str) and d[k]}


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


def to_prune_intraday(names_dates, now, daily=14, weekly=8, monthly=12, intraday_hours=48):
    """D-104: with several backups a day, EVERY backup newer than `intraday_hours` is kept (default 2 days); older ones follow the daily / weekly / monthly rule (the newest of each kept
    day). The newest backup is never pruned. With intraday_hours 0 this is `to_prune`."""
    gone = set(to_prune(names_dates, daily, weekly, monthly))
    cutoff = now - datetime.timedelta(hours=max(intraday_hours, 0))
    recent = {n for n, d in names_dates if d >= cutoff}
    return sorted(gone - recent)


# ------------------------------------------------------------------------------------------------------------------------------ D-103: the second target
SECOND_DEFAULTS = {"daily": 7, "weekly": 4, "monthly": 6, "quota_gb": 8, "warn_pct": 80}


def scrub(text, secret_values):
    """Any credential value replaced by [redacted] (no angle brackets: Frappe strips tags from text fields) in a text that may be shown, logged or sent (alerts, error rows)."""
    out = str(text)
    for v in secret_values:
        if v and len(str(v)) >= 4:
            out = out.replace(str(v), "[redacted]")
    return out


def quota_state(used, quota_bytes, warn_pct=80):
    """'ok' | 'warn' (at or above warn_pct of the quota) | 'over' (more than the quota)."""
    if quota_bytes <= 0 or used > quota_bytes:
        return "over"
    return "warn" if used >= quota_bytes * warn_pct / 100 else "ok"


def quota_allows(used, new_size, quota_bytes):
    """The quota guard: an upload that would take the target past its quota is refused BEFORE it is sent (the free tier must never overflow into a charge)."""
    return quota_bytes > 0 and used + new_size <= quota_bytes


def fingerprint_problem(recorded, found):
    """The cheap tamper check (no download): the MD5 recorded at upload against the one the target reports now. None when either is unknown (then the size and the drill decide)."""
    if recorded and found and recorded != found:
        return "the stored object changed after it was uploaded"
    return None


def next_drill_slot(last_slot, has_second, last_ok=True):
    """The monthly drill alternates: first target, second target, first ... (1 or 2). XB2_1 (RB2 m1): after a FAILED drill the same target is tried again (the next
    day), so a pass on the other target cannot reset the clock of a broken one."""
    if not has_second:
        return 1
    if not last_ok and last_slot in (1, 2):
        return last_slot
    return 2 if last_slot == 1 else 1


def slot_drill_late(first_success, last_slot_drill, now, grace_days=35, days=70):
    """XB2_1 (RB2 m1): one target has had no passing restore drill in `days`, judged only after `grace_days` since its first good backup (both targets use it)."""
    return bool(first_success) and drill_late(first_success, now, days=grace_days) and drill_late(last_slot_drill, now, days=days)


# XB2_1 (RB2 m2): a change of any of these settings alerts the owner (desk + queued WhatsApp + alert row), not only an audit row; so does switching the job off and any
# retention that gets shorter (keep_*, keep2_*, binlog_keep_days, and intraday_hours: fewer hours of intra-day backups kept).
SETTINGS_ALERT_KEYS = ("target_type", "target_path", "drive_folder_id", "target2_type", "target2_path", "s3_endpoint", "s3_bucket", "s3_region", "s3_prefix", "quota2_gb",
                       "interval_hours", "after_last_shift", "owner_public_key", "binlog_enabled", "binlog_ship_minutes", "files_sync_minutes")
SHRINK_PREFIXES = ("keep_", "keep2_", "binlog_keep", "intraday_hours")


def _num(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def settings_change_alerts(changed):
    """`changed` = {key: [before, after]} of one settings save. True when the owner must be alerted."""
    if "enabled" in changed and not _num(changed["enabled"][1]):
        return True
    if any(k.startswith(SHRINK_PREFIXES) and _num(v[1]) < _num(v[0]) for k, v in changed.items()):
        return True
    return any(k in changed for k in SETTINGS_ALERT_KEYS)


def _place(loc):
    if not loc:
        return None
    t = loc.get("type")
    if t == "Local":
        return ("Local", os.path.realpath(os.path.abspath(str(loc.get("path") or ""))))
    if t == "S3":
        return ("S3", str(loc.get("endpoint") or "").strip().rstrip("/").lower(), str(loc.get("bucket") or "").strip(), str(loc.get("prefix") or "").strip().strip("/"))
    return (t, str(loc.get("folder") or "").strip())


def same_location(a, b):
    """XB2_1 (RB2 m3): two backup locations ({type, path} / {type, endpoint, bucket, prefix}) that are the same place: the second copy would be no second copy, and the
    second target's retention would delete the first target's backups in a shared folder."""
    pa, pb = _place(a), _place(b)
    return bool(pa and pb) and pa == pb


# ------------------------------------------------------------------------------------------------------------------------------ D-104: the schedule
def valid_interval(h):
    try:
        return 1 <= int(h) <= 24 and int(h) == float(h)
    except (TypeError, ValueError):
        return False


def late_hours(interval_hours):
    """A backup is late after one interval plus two hours (24 h -> 26 h as in B1; 6 h -> 8 h)."""
    return int(interval_hours) + 2


def last_slot(now, run_time_hhmm, interval_hours):
    """The most recent scheduled moment at or before `now`: run_time, run_time + interval, ... (every day from the owner's time)."""
    hh, mm = (int(x) for x in run_time_hhmm.split(":")[:2])
    anchor = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    step = datetime.timedelta(hours=int(interval_hours))
    while anchor > now:
        anchor -= step
    while anchor + step <= now:
        anchor += step
    return anchor


def slot_due(now, run_time_hhmm, interval_hours, last_attempt_at):
    """Due when the latest slot has not been attempted yet."""
    return last_attempt_at is None or last_attempt_at < last_slot(now, run_time_hhmm, interval_hours)


def after_shift_due(open_shifts, last_close, covered_close):
    """D-104: one backup right after the LAST shift of all branches closes: no shift is open anywhere, a shift was closed, and no backup was started after that close yet."""
    return open_shifts == 0 and last_close is not None and (covered_close is None or last_close > covered_close)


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
    if not restored.get("secret_ok"):          # RB1 F3: a known encrypted value must decrypt in the restored site
        bad.append("secret")
    return (not bad), bad


# ------------------------------------------------------------------------------------------------------------------------------ the owner's own machine (RB1 M7): no Frappe needed
def _cli(argv):
    """python3 -I backup_logic.py keygen            -> prints the public key, the private key and the two shares (write them down; nothing is stored)
    python3 -I backup_logic.py open FILE.enc OUT.tar [BACKUP-NAME]   -> asks for the private key (typed, never on the command line) and opens the backup
    With BACKUP-NAME the file must have been made under exactly that name (the name from the PARIS Backup Run record / the owner's daily checksum message)."""
    import getpass

    if argv[:1] == ["keygen"]:
        priv, pub = generate_keypair()
        a, b = split_key(priv)
        print("PUBLIC key (goes into the site's backup settings):", encode_key(pub))
        print("PRIVATE key (the owner keeps it, never on the site):", encode_key(priv))
        print("SHARE 1 (owner):", encode_key(a))
        print("SHARE 2 (second trusted person):", encode_key(b))
        return 0
    if argv[:1] == ["open"] and len(argv) in (3, 4):
        text = getpass.getpass("private key (or 'share1 share2'): ").split()
        priv = decode_key(text[0]) if len(text) == 1 else join_key(decode_key(text[0]), decode_key(text[1]))
        print("SHA-256 of the file (compare with the owner's checksum message):", sha256_file(argv[1]))
        ctx = open_file(argv[1], argv[2], priv, expect_name=argv[3] if len(argv) == 4 else None)
        print("opened:", ctx)
        return 0
    print(_cli.__doc__)
    return 2


if __name__ == "__main__":
    import sys

    sys.exit(_cli(sys.argv[1:]))
