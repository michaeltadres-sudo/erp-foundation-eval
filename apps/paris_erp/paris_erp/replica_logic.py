"""B4 (D-105, owner conditions D-106, policy D-107): the pure part of the live standby. No Frappe, no database, no network: unit-tested in tests/paris/test_b4_replica.py.
Study / design / test build only (D-106): not approved for operation or merge.

Used by paris_erp/replica.py (monitoring, sale guard, owner settings), by scripts/paris_witness.py (the witness = split-brain guard, runs on a third small host) and by
scripts/paris_replica.sh (deployment config and switch-over). See docs/PARIS_DATA_PROTECTION.md sections 10-16.

THE RULES
- A sale is PROTECTED only when the primary runs semi-synchronous replication with the wait point AFTER_SYNC, at least one standby acknowledges, the standby is
  read-only and its replication channel is encrypted. Then MariaDB itself does not finish the commit (and the till does not get "done") before the standby has the
  sale on its disk.
- Policy (owner setting, D-107): "degrade" (default): when the standby is down / slow the primary waits `replica_slow_ms` for the ack, then commits without it;
  selling continues, the owner is alerted at once and a "not protected" period is recorded until the standby is back AND caught up. "strict": the primary waits for
  the ack without limit (STRICT_TIMEOUT_MS) and the app refuses a new sale while there is no acknowledging standby: selling stops until the standby is back.
- Split-brain: a node is writable only while it holds the witness's lease for the current epoch. Every node boots read-only. The writable node's watchdog renews
  the lease every few seconds and makes its node read-only itself after FENCE_AFTER_S without a renewal, which is before the witness can let anyone else take over
  (LEASE_S). The witness promotes a standby only with the owner's switch-over code (RFC 6238, one use) and only after the old lease expired, or when the owner
  confirms the old primary is fenced (powered off / isolated). A promotion raises the epoch: the old primary can never get a lease back.
"""
import base64
import hashlib
import hmac
import json
import re
import struct

POLICIES = ("degrade", "strict")
DEFAULTS = {"replica_enabled": 0, "replica_policy": "degrade", "replica_lag_alert_seconds": 60, "replica_slow_ms": 2000}
STRICT_TIMEOUT_MS = 4294967295          # MariaDB maximum (~49 days): in strict mode the primary never commits without the standby's ack
LEASE_S = 30                            # witness lease
FENCE_AFTER_S = 20                      # the watchdog makes its node read-only after this long without a renewed lease (< LEASE_S, margin for clock rate)
RENEW_EVERY_S = 3
NODE_RE = re.compile(r"^[a-z][a-z0-9-]{0,40}$")
GTID_RE = re.compile(r"^(\d+)-(\d+)-(\d+)$")

PROBLEM_TEXT = {
    "primary_unreachable": "the main database server does not answer",
    "standby_unreachable": "the standby server does not answer",
    "replication_broken": "replication to the standby is broken (stopped with an error)",
    "semi_sync_off": "the main server is NOT waiting for the standby (sales are not protected)",
    "no_standby_ack": "no standby is acknowledging sales",
    "wait_point_not_after_sync": "the main server's wait point is not AFTER_SYNC (lossless)",
    "channel_not_encrypted": "the replication channel is not encrypted",
    "standby_writable": "the standby accepts writes (it must be read-only)",
    "lag_high": "the standby is behind by more than the owner's limit",
    "policy_not_applied": "the main server's wait time does not match the owner's policy",
    "primary_read_only": "the main database server is READ-ONLY (fenced): sales cannot be saved",
}
PROBLEM_CODES = tuple(PROBLEM_TEXT)
PROTECTION_PROBLEMS = ("primary_unreachable", "standby_unreachable", "replication_broken", "semi_sync_off", "no_standby_ack", "wait_point_not_after_sync",
                       "channel_not_encrypted", "standby_writable", "primary_read_only")


# ------------------------------------------------------------------------------------------------------------------------------ settings
def clean_setting(key, value):
    """The owner's value for one replica setting, checked; ValueError if it is not allowed."""
    if key == "replica_policy":
        if value not in POLICIES:
            raise ValueError("policy is strict or degrade")
        return value
    if key == "replica_enabled":
        return 1 if int(value or 0) else 0
    try:
        v = int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{key} must be a number") from None
    if key == "replica_lag_alert_seconds" and 5 <= v <= 3600:
        return v
    if key == "replica_slow_ms" and 200 <= v <= 60000:
        return v
    raise ValueError(f"{key} out of range or unknown")


def semi_timeout_ms(policy, slow_ms):
    if policy == "strict":
        return STRICT_TIMEOUT_MS
    if policy == "degrade":
        return int(slow_ms)
    raise ValueError("unknown policy")


# ------------------------------------------------------------------------------------------------------------------------------ health
def evaluate(p, r, cfg):
    """p: the primary's status (reachable, semi_enabled, semi_status, semi_clients, wait_point, timeout_ms, read_only); r: the standby's (reachable, io_running, sql_running,
    lag, ssl, read_only, semi_slave, last_error). Returns {protected, state, problems, lag, caught_up}.
    B6 (RB4 F5): a primary that is READ-ONLY (its watchdog fenced it, or someone set read_only) cannot save a sale at all: it is never "protected", even with a
    healthy standby; state "read_only"."""
    probs = []
    if not p.get("reachable"):
        probs.append("primary_unreachable")
    else:
        if not (p.get("semi_enabled") and p.get("semi_status")):
            probs.append("semi_sync_off")
        if int(p.get("semi_clients") or 0) < 1:
            probs.append("no_standby_ack")
        if str(p.get("wait_point") or "").upper() != "AFTER_SYNC":
            probs.append("wait_point_not_after_sync")
        want = semi_timeout_ms(cfg.get("replica_policy") or DEFAULTS["replica_policy"], cfg.get("replica_slow_ms") or DEFAULTS["replica_slow_ms"])
        if p.get("timeout_ms") is not None and int(p["timeout_ms"]) != want:
            probs.append("policy_not_applied")
        if p.get("read_only"):
            probs.append("primary_read_only")
    lag = None
    if not r.get("reachable"):
        probs.append("standby_unreachable")
    else:
        if not (r.get("io_running") and r.get("sql_running")):
            probs.append("replication_broken")
        if not r.get("ssl"):
            probs.append("channel_not_encrypted")
        if not r.get("read_only"):
            probs.append("standby_writable")
        lag = r.get("lag")
        if lag is not None and int(lag) > int(cfg.get("replica_lag_alert_seconds") or DEFAULTS["replica_lag_alert_seconds"]):
            probs.append("lag_high")
    probs = sorted(set(probs))
    protected = not (set(probs) & set(PROTECTION_PROBLEMS))
    caught_up = bool(r.get("reachable") and r.get("io_running") and r.get("sql_running") and lag is not None and int(lag) <= 1)
    if "primary_unreachable" in probs:
        state = "down"
    elif "primary_read_only" in probs:
        state = "read_only"
    elif "replication_broken" in probs:
        state = "broken"
    elif protected:
        state = "protected"
    else:
        state = "not_protected"
    return {"protected": protected, "state": state, "problems": probs, "lag": lag, "caught_up": caught_up}


def sale_decision(policy, protected):
    """('allow' | 'refuse', unprotected): strict refuses an unprotected sale; degrade allows it and marks it."""
    if protected:
        return ("allow", False)
    return ("refuse", False) if policy == "strict" else ("allow", True)


def gap_step(open_gap, ev):
    """'open' when protection is lost, 'close' when it is back AND the standby caught up, else None."""
    if not open_gap and not ev.get("protected"):
        return "open"
    if open_gap and ev.get("protected") and ev.get("caught_up"):
        return "close"
    return None


def alert_diff(before, now):
    b, n = set(before or ()), set(now or ())
    return sorted(n - b), sorted(b - n)


# ------------------------------------------------------------------------------------------------------------------------------ owner's switch-over code (RFC 6238)
def _key(secret_b32):
    s = re.sub(r"\s", "", str(secret_b32 or "")).upper()
    return base64.b32decode(s + "=" * (-len(s) % 8))


def totp(secret_b32, t, step=30, digits=6):
    d = hmac.new(_key(secret_b32), struct.pack(">Q", int(t) // step), hashlib.sha1).digest()
    o = d[-1] & 15
    return str((struct.unpack(">I", d[o:o + 4])[0] & 0x7FFFFFFF) % 10 ** digits).zfill(digits)


def totp_ok(secret_b32, code, t, used, window=1):
    """True once for a valid code (current step or `window` steps around it); the step is then added to `used` (a code is never accepted twice)."""
    if not secret_b32 or not re.fullmatch(r"\d{6}", str(code or "")):
        return False
    for k in range(-window, window + 1):
        step = int(t) // 30 + k
        if step in used:
            continue
        if hmac.compare_digest(totp(secret_b32, step * 30), str(code)):
            used.add(step)
            return True
    return False


# ------------------------------------------------------------------------------------------------------------------------------ witness
class Witness:
    """The split-brain guard. One line in, one line out:
      INIT <node>                    first primary (only once)
      RENEW <node> <epoch>           OK <epoch> <lease_until> only for the current primary with the current epoch
      PROMOTE <node> <code> [FENCED] the owner's code; refused while the old primary's lease runs unless the owner confirms it is fenced; OK <new epoch>
      STATUS                         STATUS <primary> <epoch> <lease_until>"""

    def __init__(self, secret_b32, lease_s=LEASE_S, state=None):
        self.secret, self.lease_s = secret_b32, int(lease_s)
        self.state = dict(state or {"primary": "", "epoch": 0, "lease_until": 0, "used": []})

    def _used(self):
        return set(self.state.get("used") or [])

    def handle(self, line, now):
        parts = str(line or "").strip().split()
        if not parts or len(str(line)) > 120:
            return "ERR empty or too long"
        cmd, args, now = parts[0].upper(), parts[1:], int(now)
        if args and not NODE_RE.match(args[0]):
            return "ERR bad node name"
        st = self.state
        if cmd == "STATUS":
            return f"STATUS {st['primary'] or '-'} {st['epoch']} {st['lease_until']}"
        if cmd == "INIT" and len(args) == 1:
            if st["epoch"]:
                return "DENY already initialised"
            st.update(primary=args[0], epoch=1, lease_until=now + self.lease_s)
            return "OK 1"
        if cmd == "RENEW" and len(args) == 2:
            if not args[1].isdigit():
                return "ERR bad epoch"
            if args[0] != st["primary"] or int(args[1]) != st["epoch"]:
                return f"DENY not the primary of epoch {st['epoch']}"
            st["lease_until"] = now + self.lease_s
            return f"OK {st['epoch']} {st['lease_until']}"
        if cmd == "PROMOTE" and len(args) == 1:
            return "DENY the owner's code is required"
        if cmd == "PROMOTE" and len(args) in (2, 3):
            fenced = len(args) == 3 and args[2] == "FENCED"
            if len(args) == 3 and not fenced:
                return "ERR bad flag"
            if args[0] == st["primary"]:
                return "DENY already the primary"
            used = self._used()
            if not totp_ok(self.secret, args[1], now, used):
                return "DENY owner code wrong or already used"
            st["used"] = sorted(used)[-20:]
            if now < st["lease_until"] and not fenced:
                return f"DENY the old primary's lease runs until {st['lease_until']}: wait or fence it (owner confirms FENCED)"
            st.update(primary=args[0], epoch=st["epoch"] + 1, lease_until=now + self.lease_s)
            return f"OK {st['epoch']}"
        return "ERR unknown command"

    def dumps(self):
        return json.dumps(self.state, sort_keys=True)


def watchdog_action(writable, seconds_since_last_lease):
    """On every database host: a WRITABLE node that has not renewed its lease for FENCE_AFTER_S makes itself read-only."""
    return "fence" if writable and seconds_since_last_lease > FENCE_AFTER_S else "ok"


# ------------------------------------------------------------------------------------------------------------------------------ promotion
def _gtids(s):
    out = {}
    for part in str(s or "").replace(" ", "").split(","):
        m = GTID_RE.match(part)
        if m:
            out[int(m.group(1))] = int(m.group(3))
    return out


def gtid_ge(a, b):
    """Every domain of GTID position `b` is reached by `a` (sequence numbers per domain)."""
    ga, gb = _gtids(a), _gtids(b)
    return all(ga.get(d, -1) >= n for d, n in gb.items())


def errant(old_pos, new_state):
    """GTIDs the OLD primary committed that the new primary never got. `old_pos` = the old node's @@gtid_binlog_pos; `new_state` = the new primary's
    @@gtid_binlog_state (the last GTID per domain AND server id). A plain per-domain sequence compare is not enough: after a switch-over the new primary goes on with
    the same domain's sequence numbers under its own server id."""
    have = {}
    for part in str(new_state or "").replace(" ", "").split(","):
        m = GTID_RE.match(part)
        if m:
            k = (int(m.group(1)), int(m.group(2)))
            have[k] = max(have.get(k, -1), int(m.group(3)))
    out = []
    for part in str(old_pos or "").replace(" ", "").split(","):
        m = GTID_RE.match(part)
        if m and have.get((int(m.group(1)), int(m.group(2))), -1) < int(m.group(3)):
            out.append(part)
    return out


def promotion_ready(st):
    """The standby may be promoted only when everything it RECEIVED (gtid_io_pos) is APPLIED (gtid_slave_pos), with no SQL error."""
    why = []
    if not gtid_ge(st.get("gtid_slave_pos"), st.get("gtid_io_pos")):
        why.append("not_applied")
    if not st.get("sql_running") and st.get("last_error"):
        why.append("sql_error")
    return (not why, why)


# ------------------------------------------------------------------------------------------------------------------------------ sale fingerprint
def _rowhash(row):
    return hashlib.sha256(json.dumps([str(x) for x in row], separators=(",", ":")).encode()).hexdigest()


def sales_fingerprint(rows):
    """rows: (business key, name, docstatus, grand_total, ...). Returns count, one SHA-256 over all rows (order-free) and per-key row hashes."""
    items = {}
    for row in rows:
        items.setdefault(str(row[0]), []).append(_rowhash(row))
    allh = sorted(h for hs in items.values() for h in hs)
    return {"count": len(allh), "sha256": hashlib.sha256("".join(allh).encode()).hexdigest(), "items": {k: sorted(v) for k, v in items.items()}}


def compare_sales(before, after, expected_new=()):
    """lost: a key before (or expected) that is missing after; duplicated: a key with more rows after than before; changed: a key whose row differs;
    unexpected: a key after that was neither before nor expected."""
    b, a, exp = before["items"], after["items"], set(expected_new or ())
    lost = sorted(k for k in set(b) | exp if k not in a)
    dup = sorted(k for k in a if len(a[k]) > max(1, len(b.get(k, []))))
    changed = sorted(k for k in b if k in a and k not in dup and a[k] != b[k])
    unexpected = sorted(k for k in a if k not in b and k not in exp)
    return {"ok": not (lost or dup or changed or unexpected), "lost": lost, "duplicated": dup, "changed": changed, "unexpected": unexpected,
            "count_before": before["count"], "count_after": after["count"]}


# ------------------------------------------------------------------------------------------------------------------------------ MariaDB configuration
def server_cnf(server_id, ssl_dir, slow_ms=2000, keep_days=14):
    """Identical on both database servers except server_id: either one can be primary or standby. Boots READ-ONLY (only a promotion with the witness's lease makes it writable)."""
    if not 1 <= int(server_id) <= 4294967295:
        raise ValueError("server_id")
    rows = [("server_id", int(server_id)), ("log_bin", "paris-binlog"), ("log_bin_index", "paris-binlog.index"), ("binlog_format", "ROW"), ("binlog_row_image", "FULL"),
            ("binlog_annotate_row_events", "ON"), ("binlog_checksum", "CRC32"), ("binlog_expire_logs_seconds", int(keep_days) * 86400), ("sync_binlog", 1),
            ("innodb_flush_log_at_trx_commit", 1), ("max_binlog_size", "256M"), ("gtid_strict_mode", "ON"), ("log_slave_updates", "ON"),
            ("relay_log", "paris-relay"), ("relay_log_recovery", "ON"), ("read_only", "ON"),
            ("rpl_semi_sync_master_enabled", "ON"), ("rpl_semi_sync_slave_enabled", "ON"), ("rpl_semi_sync_master_wait_point", "AFTER_SYNC"),
            ("rpl_semi_sync_master_timeout", int(slow_ms)), ("rpl_semi_sync_master_wait_no_slave", "ON"),
            ("ssl_ca", f"{ssl_dir}/ca.pem"), ("ssl_cert", f"{ssl_dir}/server-cert.pem"), ("ssl_key", f"{ssl_dir}/server-key.pem"), ("tls_version", "TLSv1.2,TLSv1.3")]
    head = "# PARIS B4 (D-105/D-106/D-107): primary or standby (identical except server_id); boots read-only; semi-sync lossless; encrypted replication\n[mariadb]\n"
    return head + "".join(f"{k:<31} = {v}\n" for k, v in rows)
