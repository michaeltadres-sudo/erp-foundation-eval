"""B3 (D-104 / D-106): the pure part of point-in-time recovery. No Frappe import: tests/paris/test_b3_pitr.py runs it with plain pytest, and the owner can run the
offline tool on his own machine (`python3 -I binlog_logic.py open-chain <folder> <out> <keyfile>`, it needs backup_logic.py next to it and nothing else).

WHAT IT KNOWS
- The MariaDB binary log file format (v4, the one MariaDB 10.x/11.x writes): magic, events with a 19-byte header, the CRC32 that MariaDB appends to every event
  (binlog_checksum=CRC32). `parse_binlog` checks every event and lists the transactions (GTID, time, position, tables), so a damaged file is refused before it is
  replayed and the owner can pick "just before this transaction".
- A SEGMENT = one closed binary log file, sealed with the same owner key as the full backups (backup_logic.seal_file, owner + drill key) and bound into a hash chain:
  chain(n) = SHA-256(chain(n-1) | n | file name | SHA-256 of the plain file). The chain value, the sequence number and the file name are inside the MAC-covered header,
  so a renamed, swapped, reordered, cut or forged segment is refused, and a missing one is a gap.
- Shipping order and gaps, flushing every minute, lateness, retention, the restore plan, the replay command, the monthly drill minute and the consistency verdict.
"""
import datetime
import hashlib
import json
import os
import re
import struct
import sys
import zlib

try:
    from paris_erp import backup_logic as L
except ImportError:          # the offline tool, run as a plain script next to backup_logic.py
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import backup_logic as L  # noqa: E402

GENESIS = "0" * 64
MAGIC = b"\xfebin"
LATE_MINUTES = 15
FILE_RE = re.compile(r"^([A-Za-z0-9_-]{1,64})\.(\d{6,})$")
OBJ_RE = re.compile(r"^paris-binlog-(.{1,80})-(\d{9})-([A-Za-z0-9_-]{1,64}\.\d{6,})\.enc$")
DB_RE = re.compile(r"^[A-Za-z0-9_]{1,64}$")
# MariaDB event types used here
FDE, ROTATE, QUERY, XID, TABLE_MAP, GTID, GTID_LIST = 15, 4, 2, 16, 19, 162, 163


class BinlogError(ValueError):
    """The file is not a whole, undamaged binary log."""


class PlanError(Exception):
    """The restore cannot reach the requested point. `until_ts` = the last moment that CAN be restored (UTC seconds) or None."""

    def __init__(self, msg, until_ts=None):
        super().__init__(msg)
        self.until_ts = until_ts


# ------------------------------------------------------------------------------------------------------------------------------ names
def binlog_index(name):
    m = FILE_RE.match(name or "")
    if not m or os.path.basename(name) != name:
        raise ValueError("not a binary log file name")
    return m.group(1), int(m.group(2))


def object_name(site, seq, binlog_file):
    binlog_index(binlog_file)
    site = re.sub(r"[^A-Za-z0-9._-]", "-", site)[:80]
    return f"paris-binlog-{site}-{int(seq):09d}-{binlog_file}.enc"


def parse_object_name(name):
    m = OBJ_RE.match(name or "")
    return (m.group(1), int(m.group(2)), m.group(3)) if m else None


# ------------------------------------------------------------------------------------------------------------------------------ the binary log reader
def parse_binlog(data, allow_tail=False):
    """Check a binary log file event by event (size, position, CRC32) and list its transactions. `allow_tail`: the open file of the live stream may end inside an
    event; then it is cut at the last whole event (truncated=True). Raises BinlogError for anything else."""
    if len(data) < 4 or data[:4] != MAGIC:
        raise BinlogError("not a binary log (bad magic)")
    off, n, checksum, ph = 4, 0, None, {}
    first_ts = last_ts = None
    txns, cur, truncated = [], None, False
    while off < len(data):
        if len(data) - off < 19:
            truncated = True
            break
        ts, typ, sid, size, log_pos, _flags = struct.unpack_from("<IBIIIH", data, off)
        if size < 19:
            raise BinlogError(f"event at {off}: impossible size")
        if off + size > len(data):
            truncated = True
            break
        ev = data[off:off + size]
        if n == 0:
            if typ != FDE:
                raise BinlogError("the first event is not a format description")
            crc_ok = len(ev) >= 23 and struct.unpack_from("<I", ev, size - 4)[0] == (zlib.crc32(ev[:-4]) & 0xFFFFFFFF)
            if crc_ok:
                checksum = True
            elif ev[-1] == 0:
                checksum = False
            else:
                raise BinlogError(f"event at {off} fails its CRC32")
            body = ev[19:-5] if checksum else ev[19:-1]
            arr = body[57:]
            ph = {QUERY: arr[QUERY - 1] if len(arr) >= QUERY else 13, TABLE_MAP: arr[TABLE_MAP - 1] if len(arr) >= TABLE_MAP else 8}
        elif checksum and struct.unpack_from("<I", ev, size - 4)[0] != (zlib.crc32(ev[:-4]) & 0xFFFFFFFF):
            raise BinlogError(f"event at {off} fails its CRC32")
        if log_pos and log_pos != off + size:
            raise BinlogError(f"event at {off}: position {log_pos} does not follow")
        body = ev[19:size - (4 if checksum else 0)]
        first_ts = ts if first_ts is None else first_ts
        last_ts = ts if last_ts is None else max(last_ts, ts)
        if typ == GTID and len(body) >= 12:
            seq, dom = struct.unpack_from("<QI", body, 0)
            cur = {"gtid": f"{dom}-{sid}-{seq}", "pos": off, "ts": ts, "tables": [], "end": None}
            txns.append(cur)
        elif typ == TABLE_MAP and cur is not None:
            p = ph.get(TABLE_MAP, 8)
            try:
                dl = body[p]
                db = body[p + 1:p + 1 + dl].decode("utf-8", "replace")
                tl = body[p + 2 + dl]
                tb = body[p + 3 + dl:p + 3 + dl + tl].decode("utf-8", "replace")
                name = f"{db}.{tb}"
                if name not in cur["tables"]:
                    cur["tables"].append(name)
            except IndexError:
                raise BinlogError(f"event at {off}: bad table map") from None
        elif typ == QUERY and cur is not None and len(body) >= 13:
            p = ph.get(QUERY, 13)
            dl, svl = body[8], struct.unpack_from("<H", body, 11)[0]
            db = body[p + svl:p + svl + dl].decode("utf-8", "replace")
            q = body[p + svl + dl + 1:].decode("utf-8", "replace").strip()
            if q.upper() == "COMMIT":
                cur["end"], cur = off + size, None
            elif q.upper() not in ("BEGIN", "") and f"{db}.(statement)" not in cur["tables"]:
                cur["tables"].append(f"{db}.(statement)")
        elif typ == XID and cur is not None:
            cur["end"], cur = off + size, None
        off += size
        n += 1
    if truncated and not allow_tail:
        raise BinlogError(f"the file is cut short at {off}")
    if n == 0:
        raise BinlogError("no event")
    return {"events": n, "checksum": bool(checksum), "first_ts": first_ts, "last_ts": last_ts, "txns": txns, "end": off, "truncated": truncated}


def locate_gtid(parsed, gtid):
    """parsed = [(file name, parse_binlog result)] in order -> {"file", "pos", "ts"} of the transaction `gtid` (its GTID event: a replay that stops there excludes it)."""
    for fname, p in parsed:
        for t in p["txns"]:
            if t["gtid"] == gtid:
                return {"file": fname, "pos": t["pos"], "ts": t["ts"]}
    return None


def gtid_seq(gtid):
    m = re.fullmatch(r"(\d+)-(\d+)-(\d+)", (gtid or "").strip())
    if not m:
        raise ValueError("a transaction id looks like 0-1-1234")
    return int(m.group(1)), int(m.group(3))


def base_before_gtid(bases, gtid):
    """The newest full backup taken BEFORE transaction `gtid` (same GTID domain)."""
    dom, seq = gtid_seq(gtid)
    ok = []
    for b in alive(bases):
        try:
            d, s = gtid_seq(b.get("gtid") or "")
        except ValueError:
            continue
        if d == dom and s < seq:
            ok.append((s, b))
    return max(ok, key=lambda x: x[0])[1] if ok else None


# ------------------------------------------------------------------------------------------------------------------------------ segments: seal, open, chain
def chain_next(prev, seq, binlog_file, plain_sha):
    return hashlib.sha256(f"{prev}|{int(seq)}|{binlog_file}|{plain_sha}".encode()).hexdigest()


COMPRESSIONS = ("gzip",)
MAX_PLAIN = 4 << 30          # a binary log file is at most max_binlog_size (1 GiB by default): a "segment" that opens to more is refused (gzip bomb)


def segment_context(site, seq, binlog_file, prev, chain, plain_sha, compression=None, plain_size=None):
    """The MAC-covered header of a segment. H2: `compression` ("gzip") and the plain size are in it when the payload is compressed, so a payload compressed without
    saying so (or the other way round) is refused. Without them the context is byte for byte the B3 one (old segments keep opening)."""
    d = {"kind": "binlog", "site": site, "seq": int(seq), "file": binlog_file, "prev": prev, "chain": chain, "plain_sha256": plain_sha}
    if compression:
        d["compression"] = compression
    if plain_size is not None:
        d["plain_size"] = int(plain_size)
    return json.dumps(d, sort_keys=True).encode()


def gunzip_capped(src, dst, cap):
    """Decompress a gzip file to dst, refusing (IntegrityError, nothing left at dst) a payload that is not gzip or opens to more than `cap` bytes."""
    import gzip
    import zlib as _z

    part, n = dst + ".gz-part", 0
    try:
        with gzip.open(src, "rb") as fi, open(part, "wb") as fo:
            while True:
                b = fi.read(1 << 20)
                if not b:
                    break
                n += len(b)
                if n > cap:
                    raise L.IntegrityError("the compressed segment opens to more than it may (refused)")
                fo.write(b)
        os.replace(part, dst)
    except (OSError, EOFError, _z.error) as exc:
        raise L.IntegrityError(f"the segment payload is not valid gzip: {type(exc).__name__}") from None
    finally:
        if os.path.exists(part):
            os.remove(part)


def seal_segment(plain, enc, recipients, site, seq, binlog_file, prev, chain, plain_sha, level=6):
    """H2: gzip the closed binary log file, then seal it (owner + drill key) with a header that says so. Returns the sealed file's SHA-256. The chain and the
    checksums stay those of the PLAIN file, so the records, the chain check and the restore do not change."""
    import gzip
    import shutil

    gz = enc + ".gz-tmp"
    try:
        with open(plain, "rb") as fi, gzip.open(gz, "wb", compresslevel=level) as fo:
            shutil.copyfileobj(fi, fo, 1 << 20)
        return L.seal_file(gz, enc, recipients, segment_context(site, seq, binlog_file, prev, chain, plain_sha, compression="gzip",
                                                                plain_size=os.path.getsize(plain)))
    finally:
        if os.path.exists(gz):
            os.remove(gz)


def open_segment(src, dst, priv, row=None):
    """Decrypt one segment. The MAC is checked first (backup_logic.open_file); then the sealed context must be self-consistent (its chain value recomputes) and, when the
    owner-only record `row` is given, equal to it (sequence, file, previous chain, chain, plain checksum); then the plain file must have that checksum. Nothing is left at
    `dst` on any failure. Returns the sealed context."""
    part = dst + ".part"
    try:
        ctx = L.open_file(src, part, priv)
        if ctx.get("kind") != "binlog" or chain_next(ctx.get("prev"), ctx.get("seq", -1), ctx.get("file"), ctx.get("plain_sha256")) != ctx.get("chain"):
            raise L.IntegrityError("the segment header is not a valid chain link")
        if row is not None and (int(row["seq"]) != ctx["seq"] or row["binlog_file"] != ctx["file"] or row["prev_chain"] != ctx["prev"] or row["chain"] != ctx["chain"]
                                or row["plain_sha256"] != ctx["plain_sha256"]):
            raise L.IntegrityError("the segment is not the one recorded (swapped, renamed or forged)")
        comp = ctx.get("compression")
        if comp is not None:
            if comp not in COMPRESSIONS:
                raise L.IntegrityError("the segment uses a compression this version does not know")
            gunzip_capped(part, part + ".plain", min(MAX_PLAIN, int(ctx.get("plain_size") or MAX_PLAIN)))
            os.replace(part + ".plain", part)
        if L.sha256_file(part) != ctx["plain_sha256"]:
            raise L.IntegrityError("the opened segment does not match its checksum")
        os.replace(part, dst)
        return ctx
    finally:
        for p in (part, part + ".plain"):
            if os.path.exists(p):
                os.remove(p)


def chain_problems(rows):
    """[text] for the owner-only records of one site (sorted here by seq): a missing sequence number, a link that does not follow, a changed record, a file that does not
    follow the previous one, a chain restart (the server lost a file before it was shipped)."""
    out, prev = [], None
    for r in sorted(rows, key=lambda x: int(x["seq"])):
        s = int(r["seq"])
        if chain_next(r["prev_chain"], s, r["binlog_file"], r["plain_sha256"]) != r["chain"]:
            out.append(f"segment {s}: its chain value does not recompute (changed record)")
        if prev is not None:
            ps = int(prev["seq"])
            if s != ps + 1:
                out.append(f"missing segment {ps + 1}" + (f" to {s - 1}" if s - 1 > ps + 1 else ""))
            if r.get("gap_before"):
                out.append(f"chain restarted at segment {s}: the server lost binary log data before it was shipped")
            else:
                if r["prev_chain"] != prev["chain"]:
                    out.append(f"segment {s} does not follow segment {ps} in the chain")
                try:
                    (b1, i1), (b2, i2) = binlog_index(prev["binlog_file"]), binlog_index(r["binlog_file"])
                    if b1 != b2 or i2 != i1 + 1:
                        out.append(f"segment {s}: file {r['binlog_file']} does not follow {prev['binlog_file']}")
                except ValueError:
                    out.append(f"segment {s}: bad file name")
        prev = r
    return out


# ------------------------------------------------------------------------------------------------------------------------------ shipping
def files_to_ship(logs, last_shipped, base_file):
    """logs = SHOW BINARY LOGS [(name, size)] (the last one is the ACTIVE file, never shipped). Returns ([(name, size)] closed files to ship in order, [names lost]).
    Shipping starts at the file of the newest full backup (nothing before it can be replayed) or right after the last shipped file. A file that should come next but
    is no longer on the server (purged / reset) is a GAP: returned so the owner is alerted and a new full backup starts a new chain."""
    if last_shipped:
        basename, start = binlog_index(last_shipped)
        start += 1
    elif base_file:
        basename, start = binlog_index(base_file)
    else:
        return [], []
    same = []
    for name, size in logs:
        try:
            b, i = binlog_index(name)
        except ValueError:
            continue
        if b == basename:
            same.append((i, name, size))
    later = sorted(x for x in same if x[0] >= start)
    if not later:
        hi = max((x[0] for x in same), default=None)
        return [], ([] if hi is not None and hi == start - 1 else [f"{basename}.{start:06d}"])
    gap = [f"{basename}.{i:06d}" for i in range(start, later[0][0])]
    active = logs[-1][0] if logs else None
    return [(n, s) for _i, n, s in later if n != active], gap


def flush_state(state, active_name, active_size, now):
    """The active file as the shipper first saw it (name, size, when)."""
    if not state or state.get("name") != active_name:
        return {"name": active_name, "size": int(active_size), "since": int(now)}
    return state


def should_flush(state, active_name, active_size, now, interval_s):
    """Close the active file (FLUSH BINARY LOGS) when it holds new data and has been open for one interval (D-106: closed segments go out every minute)."""
    return bool(state and state.get("name") == active_name and int(active_size) > int(state["size"]) and now - int(state["since"]) >= max(1, interval_s - 5))


def is_late(pending_since, now, minutes=LATE_MINUTES):
    return pending_since is not None and now - pending_since > minutes * 60


# ------------------------------------------------------------------------------------------------------------------------------ retention
def alive(bases):
    """Only the full backups that are still on the location (RB3 F1): a backup that retention deleted is flagged `pruned` and is never a base."""
    return [b for b in bases if not b.get("pruned")]


def anchor_base(bases, now, keep_days=14):
    """The newest full backup that still exists and was taken before now - keep_days: the window starts there."""
    cutoff = now - keep_days * 86400
    anchors = [b for b in alive(bases) if b.get("at") is not None and b["at"] <= cutoff and b.get("file")]
    return max(anchors, key=lambda b: b["at"]) if anchors else None


def protected_bases(bases, now, keep_days=14):
    """Names of the full backups the backup retention must NOT delete (RB3 F1 (b)): the one that anchors the binary log window."""
    a = anchor_base(bases, now, keep_days)
    if not a:                                              # RB3r1 n1: start-up, no surviving base is older than the window yet -> keep the oldest one, so the window's oldest minutes have a base
        olds = [b for b in alive(bases) if b.get("at") is not None and b.get("file")]
        a = min(olds, key=lambda b: b["at"]) if olds else None
    return {a["name"]} if a and a.get("name") else set()


def restorable_from(bases):
    """The oldest moment a restore can start from: the oldest full backup that still exists (RB3r1 n2: deleted ones do not count). None if there is none."""
    ats = [b["at"] for b in alive(bases) if b.get("at") is not None]
    return min(ats) if ats else None


def prune_seqs(rows, bases, now, keep_days=14):
    """Segments that may be deleted from a target: older than the window AND before the full backup that anchors the window (the newest full backup that still exists, taken before
    now - keep_days), so every minute of the window stays restorable. Nothing is deleted while no such full backup exists."""
    cutoff = now - keep_days * 86400
    anchor = anchor_base(bases, now, keep_days)
    if not anchor:
        return []
    ab, ai = binlog_index(anchor["file"])
    srt = sorted(rows, key=lambda r: int(r["seq"]))
    first_keep = next((int(r["seq"]) for r in srt if binlog_index(r["binlog_file"])[0] == ab and binlog_index(r["binlog_file"])[1] >= ai), None)
    if first_keep is None:
        return []
    return [int(r["seq"]) for r in srt if int(r["seq"]) < first_keep and (r.get("last_ts") or 0) < cutoff]


# ------------------------------------------------------------------------------------------------------------------------------ the restore plan
def _base_for(bases, target_ts, stop_at):
    good = [b for b in alive(bases) if b.get("file")]
    if not good:
        raise PlanError("there is no full backup with binary log coordinates")
    if stop_at:
        sb, si = binlog_index(stop_at["file"])
        good = [b for b in good if binlog_index(b["file"])[0] == sb and (binlog_index(b["file"])[1] < si or (b["file"] == stop_at["file"] and int(b.get("pos") or 0) < int(stop_at["pos"])))]
        if not good:
            raise PlanError("no full backup was taken before that transaction")
        return max(good, key=lambda b: (binlog_index(b["file"])[1], int(b.get("pos") or 0)))
    if target_ts is not None:
        good = [b for b in good if b["at"] <= target_ts]
        if not good:
            raise PlanError("that time is before the oldest full backup that is kept")
    return max(good, key=lambda b: b["at"])


def plan_restore(rows, bases, target_ts=None, stop_at=None, allow_partial=False, bad_seqs=()):
    """Which full backup and which segments, in order, to reach `target_ts` (UTC seconds) or `stop_at` ({file, pos}: just before a transaction) or, with neither, the last
    available point. The segments must be an unbroken chain from the backup's file; a missing / damaged one (or one in `bad_seqs`: refused on every location) stops the
    plan there. When the requested point cannot be reached a PlanError says how far it can go (until_ts); with allow_partial the plan goes that far instead."""
    base = _base_for(bases, target_ts, stop_at)
    srt = sorted(rows, key=lambda r: int(r["seq"]))
    start = next((i for i, r in enumerate(srt) if r["binlog_file"] == base["file"]), None)
    segs, problem, covered = [], None, False
    if start is None:
        problem = f"the binary log {base['file']} of the full backup has not been shipped yet"
    else:
        prev = None
        for r in srt[start:]:
            s = int(r["seq"])
            if prev is not None:
                exp = int(prev["seq"]) + 1
                if s != exp:
                    problem = f"segment {exp} is missing"
                    break
                if r.get("gap_before") or r["prev_chain"] != prev["chain"] or binlog_index(r["binlog_file"])[1] != binlog_index(prev["binlog_file"])[1] + 1:
                    problem = f"segment {s} does not follow segment {exp - 1} (gap in the logs)"
                    break
            if s in set(bad_seqs):
                problem = f"segment {s} is damaged or changed on every location"
                break
            if chain_next(r["prev_chain"], s, r["binlog_file"], r["plain_sha256"]) != r["chain"]:
                problem = f"segment {s}: its record was changed"
                break
            if target_ts is not None and segs and r["first_ts"] > target_ts:
                covered = True
                break
            segs.append(r)
            prev = r
            if stop_at and r["binlog_file"] == stop_at["file"]:
                break
    reached_ts = segs[-1]["last_ts"] if segs else base["at"]
    if stop_at:
        ok = bool(segs) and segs[-1]["binlog_file"] == stop_at["file"]
    elif target_ts is not None:
        ok = covered or (bool(segs) and segs[-1]["last_ts"] >= target_ts)
    else:
        ok = problem is None
    partial = not ok
    if partial and not allow_partial:
        raise PlanError(problem or "that point is later than the last log that was shipped", until_ts=reached_ts)
    stop = None
    if stop_at and not partial:
        stop = {"file": stop_at["file"], "pos": int(stop_at["pos"])}
    elif target_ts is not None:
        stop = {"datetime": int(target_ts)}
    until = (target_ts if (target_ts is not None and not partial) else reached_ts)
    return {"base": base, "segments": segs, "stop": stop, "until_ts": until, "partial": partial, "problem": problem}


# ------------------------------------------------------------------------------------------------------------------------------ the replay
REPLAY_PREFIX = "SET SESSION sql_log_bin=0;\n"          # the replay is not written to the server's own binary log (and is never shipped)


def replay_filter(lines):
    """mariadb-binlog prints `SET @@session.gtid_seq_no=N` before every transaction; replayed on a server with gtid_strict_mode those old numbers are refused. The
    restored database does not need them (it is not a replica), so only those lines are dropped."""
    return [x for x in lines if "SET @@session.gtid_seq_no=" not in x]


def replay_argv(files, src_db, dst_db, start_pos, stop=None):
    """(argv, env) of the mariadb-binlog run that turns the segments into SQL for the NEW database: only the live site's database, renamed to the new one; from the full
    backup's position; up to a UTC time (TZ=UTC so the server's and the client's time zones cannot shift it) or a position. No login: it reads local files only."""
    if not (DB_RE.match(src_db or "") and DB_RE.match(dst_db or "")):
        raise ValueError("bad database name")
    if src_db == dst_db:
        raise ValueError("a restore never goes into the live database")
    argv = ["mariadb-binlog", f"--database={src_db}", f"--rewrite-db={src_db}->{dst_db}", f"--start-position={int(start_pos)}"]
    if stop and stop.get("datetime") is not None:
        argv.append("--stop-datetime=" + datetime.datetime.fromtimestamp(int(stop["datetime"]), datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S"))
    elif stop and stop.get("pos") is not None:
        argv.append(f"--stop-position={int(stop['pos'])}")
    return argv + list(files), {"TZ": "UTC", "LC_ALL": "C.UTF-8"}


def stream_argv(defaults_file, out_dir, first_file):
    """D-106: the CONTINUOUS copy of the binary log (on the standby / backup host). The login is in a 0600 defaults file, never on the command line."""
    binlog_index(first_file)
    return ["mariadb-binlog", f"--defaults-extra-file={defaults_file}", "--read-from-remote-server", "--raw", "--stop-never", "--stop-never-slave-server-id=6104",
            f"--result-file={out_dir.rstrip('/')}/", first_file]


def dump_coords(head_text):
    """The binary log position a consistent dump (mariadb-dump --single-transaction --master-data=2 --gtid) was taken at."""
    m = re.search(r"MASTER_LOG_FILE='([^']+)',\s*MASTER_LOG_POS=(\d+)", head_text or "")
    if not m:
        return None
    g = re.search(r"gtid_slave_pos='([^']*)'", head_text or "")
    return {"file": m.group(1), "pos": int(m.group(2)), "gtid": g.group(1) if g else ""}


# ------------------------------------------------------------------------------------------------------------------------------ time
def to_utc_ts(local_text, tz):
    from zoneinfo import ZoneInfo

    dt = datetime.datetime.strptime(str(local_text)[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=ZoneInfo(tz))
    return int(dt.timestamp())


def from_utc_ts(ts, tz):
    from zoneinfo import ZoneInfo

    return datetime.datetime.fromtimestamp(int(ts), ZoneInfo(tz)).strftime("%Y-%m-%d %H:%M:%S")


# ------------------------------------------------------------------------------------------------------------------------------ the monthly drill and the verdict
def drill_minute(now, oldest_base, covered_until, rnd):
    """A random whole minute of the last 24 hours that a restore can reach: after the oldest full backup, not after the last shipped log. None when there is none."""
    if oldest_base is None or covered_until is None:
        return None
    lo = max(now - 86400, oldest_base + 60)
    lo = -(-lo // 60) * 60
    hi = (min(covered_until, now - 60) // 60) * 60
    if hi < lo:
        return None
    return lo + 60 * rnd.randint(0, (hi - lo) // 60)


def presence_problems(before, restored, after_counts):
    """before = {doctype: [names created (in the live site) shortly before the restore time]}, restored = {doctype: [names found in the restore]},
    after_counts = {doctype: documents in the restore created AFTER the restore time}. [] = right."""
    out = []
    for dt in sorted(set(before) | set(after_counts)):
        miss = sorted(set(before.get(dt, [])) - set(restored.get(dt, [])))
        if miss:
            out.append(f"{dt}: {len(miss)} document(s) created before the restore time are missing ({', '.join(miss[:5])})")
        if after_counts.get(dt):
            out.append(f"{dt}: {after_counts[dt]} document(s) created after the restore time are present")
    return out


def judge(restored, live=None):
    """Consistency verdict. Each check = {"bad": [keys], "error": text?}. A problem found in the restore and NOT in the live data = FAIL (the restore broke it); the same
    problem in the live data too = WARN (a live data problem, reported to the owner on its own). Without a live copy (a real disaster) every problem is a FAIL."""
    rows, worst = [], "PASS"
    for name in sorted(restored):
        r = restored[name] or {}
        bad = set(map(str, r.get("bad") or []))
        if r.get("error"):
            res = "FAIL"
        elif not bad:
            res = "PASS"
        elif live is None or name not in live or (live[name] or {}).get("error"):
            res = "FAIL"
        else:
            res = "FAIL" if bad - set(map(str, live[name].get("bad") or [])) else "WARN"
        rows.append({"check": name, "result": res, "bad": sorted(bad)[:10], "count": len(bad), "error": r.get("error")})
        if res == "FAIL" or (res == "WARN" and worst == "PASS"):
            worst = res
    return worst, rows


# ------------------------------------------------------------------------------------------------------------------------------ the offline tool (disaster: only the owner's key and a folder of segments)
def open_chain(src_dir, out_dir, priv):
    """Open every segment in `src_dir` in sequence order with the owner's private key, check each one and its link to the previous one, write the plain binary logs to
    `out_dir` and stop at the first missing, damaged or out-of-order segment. Returns {"ok", "files", "problem", "until_ts"}."""
    items = sorted((p[1], p[2], n, p[0]) for n in os.listdir(src_dir) for p in [parse_object_name(n)] if p)
    os.makedirs(out_dir, exist_ok=True)
    files, prev, problem, until = [], None, None, None
    if len({x[3] for x in items}) > 1:
        return {"ok": False, "files": [], "problem": "segments of more than one site in the folder", "until_ts": None}
    for seq, fname, obj, _site in items:
        if prev is not None and seq != prev["seq"] + 1:
            problem = f"segment {prev['seq'] + 1} is missing"
            break
        dst = os.path.join(out_dir, fname)
        try:
            ctx = open_segment(os.path.join(src_dir, obj), dst, priv)
            if ctx["seq"] != seq or ctx["file"] != fname:
                raise L.IntegrityError("renamed")
            if prev is not None and (ctx["prev"] != prev["chain"] or binlog_index(fname)[1] != binlog_index(prev["file"])[1] + 1):
                raise L.IntegrityError("does not follow the previous segment")
            with open(dst, "rb") as fh:
                p = parse_binlog(fh.read())
        except (L.IntegrityError, L.WrongKey, BinlogError, ValueError) as exc:
            if os.path.exists(dst):
                os.remove(dst)
            problem = f"segment {seq} ({fname}) cannot be used: {exc}"
            break
        files.append(fname)
        until = p["last_ts"]
        prev = ctx
    return {"ok": problem is None and bool(files), "files": files, "problem": problem, "until_ts": until}


def _cli(argv):
    if len(argv) == 4 and argv[0] == "open-chain":
        with open(argv[3]) as fh:
            priv = L.decode_key(fh.read().strip())
        rep = open_chain(argv[1], argv[2], priv)
        print(json.dumps(rep))
        return 0 if rep["ok"] else 1
    print("usage: python3 -I binlog_logic.py open-chain <segments folder> <output folder> <owner key file>")
    return 2


if __name__ == "__main__":
    sys.exit(_cli(sys.argv[1:]))
