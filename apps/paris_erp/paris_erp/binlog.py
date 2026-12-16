"""B3 (D-104 / D-106): point-in-time recovery from MariaDB binary logs. Study / design / test build (D-106): not approved for operation or merge.

THE PIECES
1. MariaDB writes every committed change to its binary log (row format, GTID; deployment config scripts/paris_binlog.sh, docs/PARIS_DATA_PROTECTION.md).
2. CONTINUOUS stream (D-106): on the standby / backup host `mariadb-binlog --read-from-remote-server --raw --stop-never` copies every event within about a second
   (scripts/paris_binlog.sh stream). That copy is what limits the loss to seconds when the main server dies.
3. Every minute (owner setting binlog_ship_minutes, default 1) `every_minute` closes the active log when it holds new data (FLUSH BINARY LOGS), and ships every closed
   file as a SEGMENT: checked event by event (binlog_logic.parse_binlog), sealed with the owner key + drill key (same as the full backups), chained
   (binlog_logic.chain_next), recorded in PARIS Binlog Segment (owner-only), uploaded to BOTH backup locations (B1 / B2 adapters), each one verified on its own
   (size + fetched back + SHA-256), inside the second location's quota guard. A failed upload is retried from a private spool until it is on the location.
4. Each full backup (B1/B2, every 6 h) is a consistent dump with its binary log position (mariadb-dump --single-transaction --master-data=2 --gtid): the BASE.
5. Restore (`start_restore`, owner + step-up, capability BKP-RESTORE): base + replay of the segments up to a minute, or just before a chosen transaction, or to the last
   available point, ALWAYS into a NEW site (or a throwaway database for the drill); never the live one. A consistency check runs after every restore.
6. Alerts to the owner: shipping late > 15 min (each location on its own), a missing / damaged segment, a gap (the server lost a file before it was shipped), the
   stream behind, the job stopped. The monthly drill restores to a random minute of the last 24 h and checks documents before / after it.

LOGINS (bench-only site config, never in the repo, never printed): paris_binlog_db_user / paris_binlog_db_password = a replication login (REPLICATION SLAVE,
BINLOG MONITOR, RELOAD (MariaDB 11.8 needs it for FLUSH BINARY LOGS), and SELECT/SHOW VIEW/TRIGGER/LOCK TABLES/EVENT on the site database for the base dump); paris_backup_drill_db_root_user /
paris_backup_drill_db_root_password (B1) = the database admin login that creates the new site / database and replays into it. paris_binlog_stream_dir = the folder of
the continuous stream when it runs on this host (the test stack); paris_binlog_db_host if the database is not frappe.conf.db_host.
"""
import gzip
import json
import os
import secrets
import shutil
import subprocess
import tarfile
import tempfile
import time

import frappe
from frappe import _
from frappe.utils import cint, cstr

from paris_erp import backup as B, backup_logic as L, binlog_logic as BL, clock
from paris_erp.replica_logic import client_tls

SEG = "PARIS Binlog Segment"
DRILL_DOCTYPES = ("Sales Invoice", "Purchase Invoice", "Payment Entry", "Journal Entry", "Stock Entry", "GL Entry", "Stock Ledger Entry", "Customer", "Item", "ToDo")
SERIES_DOCTYPES = ("Sales Invoice", "Purchase Invoice", "Payment Entry", "Journal Entry", "Stock Entry", "POS Invoice", "Delivery Note", "Purchase Receipt")
CACHE = "paris_binlog:"


# ------------------------------------------------------------------------------------------------------------------------------ settings, logins
def settings():
    s = B.settings()
    raw = frappe.db.get_singles_dict(B.SETTINGS) or {}
    s["binlog_enabled"] = cint(raw.get("binlog_enabled"))
    s["binlog_ship_minutes"] = min(15, max(1, cint(raw.get("binlog_ship_minutes") or 1)))
    s["binlog_keep_days"] = max(1, cint(raw.get("binlog_keep_days") or 14))
    return s


def _login(root=False):
    if root:
        return cstr(frappe.conf.get("paris_backup_drill_db_root_user") or "root"), cstr(frappe.conf.get("paris_backup_drill_db_root_password") or "")
    u, p = cstr(frappe.conf.get("paris_binlog_db_user") or ""), cstr(frappe.conf.get("paris_binlog_db_password") or "")
    return (u, p) if u and p else _login(root=True)


def _host():
    """B6 (RB5 R5-01): B3 reads the server the APPLICATION writes to (db_host = the primary: the only server that has every sale, also in a D-107 "not protected"
    period). paris_binlog_db_host is kept only as another address of that same server (checked by server id each time); a setting that names another server (the
    standby, as B4 had set it) or cannot be reached is not used: the application's server is read and the owner is alerted (once a day)."""
    app, port = cstr(frappe.conf.get("db_host") or "127.0.0.1"), cint(frappe.conf.get("db_port") or 3306)
    other = cstr(frappe.conf.get("paris_binlog_db_host") or "")
    if not other or other == app:
        return app, port
    try:
        app_sid = cint(frappe.db.sql("select @@server_id")[0][0])
    except Exception:  # noqa: BLE001
        return app, port
    host, problem = BL.source_choice(other, app, _server_id_at(other, port), app_sid)
    if problem:
        B.alert("Point-in-time backup (B3): " + problem + ".", detail="paris_binlog_db_host", dedupe="binlog_source_not_primary:" + other[:40])
    return host, port


def _server_id_at(host, port):
    import pymysql

    user, pw = _login()
    try:
        conn = pymysql.connect(host=host, port=port, user=user, password=pw, connect_timeout=5, read_timeout=10)
        try:
            return cint(_q(conn, "select @@server_id")[0][0])
        finally:
            conn.close()
    except Exception:  # noqa: BLE001
        return None


def secret_values():
    return [v for v in (_login()[1], _login(True)[1]) if v] + B.secret_values()


def safe(text, limit=300):
    return L.scrub(cstr(text), secret_values())[:limit]


def connect(root=False, db=None):
    import pymysql

    user, pw = _login(root)
    if not pw:
        raise RuntimeError("no database login is configured for the binary log (bench-only site config)")
    host, port = _host()
    # B6 / RB3 m1: TLS, the server certificate verified with the application's database CA (db_ssl_ca) when one is set
    return pymysql.connect(host=host, port=port, user=user, password=pw, database=db, charset="utf8mb4", autocommit=True, connect_timeout=15,
                           ssl=client_tls(cstr(frappe.conf.get("db_ssl_ca")) or None)[0])


def defaults_file(tmp, root=False):
    """A 0600 [client] file: the login never goes on a command line (visible in the process list)."""
    user, pw = _login(root)
    host, port = _host()
    path = os.path.join(tmp, f"my-{secrets.token_hex(4)}.cnf")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as fh:
        fh.write(f"[client]\nhost={host}\nport={port}\nuser={user}\npassword={pw}\n" + client_tls(cstr(frappe.conf.get("db_ssl_ca")) or None)[1])  # B6: TLS
    return path


def _q(conn, sql, args=None):
    with conn.cursor() as c:
        c.execute(sql, args)
        return c.fetchall()


def source_id(conn=None):
    """The server id of the server B3 reads (B6)."""
    own = conn is None
    conn = conn or connect()
    try:
        return cint(_q(conn, "select @@server_id")[0][0])
    finally:
        if own:
            conn.close()


def _starts(conn, names):
    """[(file, the GTID state at its start)] (None when the server cannot say)."""
    out = []
    for n in names:
        try:
            v = _q(conn, "select BINLOG_GTID_POS(%s, 4)", (n,))[0][0]
        except Exception:  # noqa: BLE001
            v = None
        out.append((n, None if v is None else cstr(v)))
    return out


def _base_here(conn, b):
    """The full backup's position is in THIS server's history (same GTID state at that file and position); old bases without a GTID: by file name."""
    if not b.get("gtid"):
        return True
    try:
        v = _q(conn, "select BINLOG_GTID_POS(%s, %s)", (b["file"], int(b.get("pos") or 4)))[0][0]
        return v is not None and BL.state_same(cstr(v), b["gtid"])
    except Exception:  # noqa: BLE001
        return False


def server_logs(conn=None):
    own = conn is None
    conn = conn or connect()
    try:
        return [(r[0], int(r[1])) for r in _q(conn, "SHOW BINARY LOGS")]
    finally:
        if own:
            conn.close()


def binlog_on():
    try:
        conn = connect()
        try:
            r = _q(conn, "select @@log_bin, @@binlog_format")[0]
        finally:
            conn.close()
        return bool(int(r[0])) and cstr(r[1]).upper() == "ROW"
    except Exception:  # noqa: BLE001
        return False


def _cache_get(k):
    v = frappe.cache.get_value(CACHE + k)
    return json.loads(v) if isinstance(v, str) and v[:1] in "{[" else v


def _cache_set(k, v, ttl=None):
    frappe.cache.set_value(CACHE + k, json.dumps(v) if isinstance(v, (dict, list)) else v, expires_in_sec=ttl)


# ------------------------------------------------------------------------------------------------------------------------------ the base: a consistent dump with its position
def base_dump(path_gz):
    """mariadb-dump of the live site database in ONE consistent snapshot, with the binary log position of that snapshot (MariaDB gives it without a global lock:
    binlog_snapshot_file / _position). Writes path_gz; returns {"file", "pos", "gtid", "db", "at"} (at = UTC seconds when the dump had finished: a restore to a
    time >= at can start from it). The Frappe dump is not used here because it carries no position."""
    db = frappe.conf.db_name
    tmp = tempfile.mkdtemp(prefix="paris-pitr-dump-")
    os.chmod(tmp, 0o700)
    try:
        df = defaults_file(tmp)
        argv = ["mariadb-dump", f"--defaults-extra-file={df}", "--single-transaction", "--quick", "--master-data=2", "--gtid", "--routines", "--triggers", db]
        head, tail = b"", b""
        p = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE)  # nosemgrep: fixed argument list, no shell, login in a 0600 file
        with gzip.open(path_gz, "wb") as out:
            for chunk in iter(lambda: p.stdout.read(1 << 20), b""):
                if len(head) < 1 << 16:
                    head += chunk[: (1 << 16) - len(head)]
                tail = (tail + chunk)[-(1 << 16):]          # the GTID line comes at the END of the dump
                out.write(chunk)
        err = p.stderr.read().decode("utf-8", "replace")
        if p.wait() != 0:
            raise RuntimeError("the consistent dump failed: " + safe(err, 200))
        c = BL.dump_coords(head.decode("utf-8", "replace") + "\n" + tail.decode("utf-8", "replace"))
        if not c:
            raise RuntimeError("the dump carries no binary log position (is the binary log on?)")
        return dict(c, db=db, at=int(time.time()), server_id=source_id())          # B6: file names repeat across servers; the base names its server

    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def bases(slot=1):
    """The full backups usable as a base on one location: [{name, at, file, pos, gtid, db}] from the owner-only Run rows (Backup rows = first location, Copy = second)."""
    out = []
    for r in B.success_rows(slot):
        try:
            det = json.loads(r.get("detail") or "{}")
        except ValueError:
            det = {}
        d = det.get("binlog")
        if d and d.get("file"):
            out.append({"name": r["backup_name"], "sha256": r["sha256"], "pruned": bool(det.get("pruned")), **d})
    return sorted(out, key=lambda b: b["at"])


def protected_bases(slot=1):
    """Names of the full backups of this location that backup retention must keep (RB3 F1 (b)): the one that anchors the binary log window."""
    s = settings()
    return BL.protected_bases(bases(slot), int(time.time()), s["binlog_keep_days"])


# ------------------------------------------------------------------------------------------------------------------------------ records
def seg_rows(fields=None):
    return frappe.get_all(SEG, fields=fields or ["name", "seq", "binlog_file", "plain_sha256", "prev_chain", "chain", "enc_sha256", "enc_size", "plain_size", "first_ts",
                                                  "last_ts", "gap_before", "t1_status", "t2_status", "object_name", "creation", "server_id", "gtid_start",
                                                  "gtid_end", "source_change", "start_pos"], order_by="seq asc", limit_page_length=0)


def _seg_write(doc):
    doc.flags.paris_backup_write = True
    doc.flags.ignore_permissions = True
    return doc


def targets(s=None):
    s = s or settings()
    t = {1: B.get_target(s)}
    try:
        t2 = B.get_target2(s)
    except Exception as exc:  # noqa: BLE001
        frappe.log_error(title="PARIS binlog: second location", message=safe(exc))
        t2 = "down"
    if t2 is not None:
        t[2] = t2
    return t


def spool_dir():
    p = frappe.get_site_path("private", "paris_binlog_spool")
    os.makedirs(p, exist_ok=True)
    os.chmod(p, 0o700)
    return p


# ------------------------------------------------------------------------------------------------------------------------------ shipping
def _writer(path):
    try:
        with open(path, "rb") as fh:
            return BL.writer_id(fh.read(64))
    except OSError:
        return None


def _fetch(name, size, dst_dir, df, sid=None):
    """A closed binary log file: the continuous stream's copy when it is whole (same size as on the server) and was written by the same server (B6: names repeat
    across servers), else fetched from the server once."""
    sd = cstr(frappe.conf.get("paris_binlog_stream_dir") or "")
    dst = os.path.join(dst_dir, name)
    if sd and os.path.isfile(os.path.join(sd, name)) and os.path.getsize(os.path.join(sd, name)) == size and (sid is None or _writer(os.path.join(sd, name)) == sid):
        shutil.copyfile(os.path.join(sd, name), dst)
        return dst, "stream"
    r = subprocess.run(["mariadb-binlog", f"--defaults-extra-file={df}", "--read-from-remote-server", "--raw", f"--result-file={dst_dir}/", name],  # nosemgrep: fixed list
                       capture_output=True, text=True, timeout=600)
    if r.returncode or not os.path.isfile(dst):
        raise RuntimeError("could not read " + name + " from the server: " + safe(r.stderr, 160))
    if os.path.getsize(dst) != size:
        raise RuntimeError(f"{name}: read {os.path.getsize(dst)} bytes, the server has {size}")
    return dst, "server"


def _upload(slot, t, row, enc, dt=SEG, what="Binary log segment", key="binlog"):
    """One sealed object (a binary log segment, or an H2 batch of files) to ONE location, verified there on its own (size, fetched back, SHA-256). The second location
    keeps its quota: refused BEFORE the upload when it would pass it, and the early warning (80 %) after an upload that takes it there, as for a full backup copy (H2)."""
    field = f"t{slot}_status"
    try:
        if t == "down":
            raise RuntimeError("the location is not reachable / not configured")
        if slot == 2:
            used, quota, _st = B.quota_report(t)
            if not L.quota_allows(used, cint(row.enc_size), quota):
                raise RuntimeError(f"quota guard: this {what.split()[-1].lower()} ({round(cint(row.enc_size) / 10 ** 6, 1)} MB) would pass the second location's quota "
                                   f"({round(used / 10 ** 6, 1)} of {round(quota / 10 ** 6, 1)} MB used): not uploaded")
        t.put(enc, row.object_name)
        if cint(t.size(row.object_name)) != cint(row.enc_size):
            raise RuntimeError("the uploaded object has a different size")
        chk = enc + f".chk{slot}"
        try:
            t.get(row.object_name, chk)
            if L.sha256_file(chk) != row.enc_sha256:
                raise RuntimeError("the uploaded object does not match its checksum")
        finally:
            if os.path.exists(chk):
                os.remove(chk)
        frappe.db.set_value(dt, row.name, {field: "Shipped", f"t{slot}_error": "", f"t{slot}_at": frappe.utils.now_datetime()}, update_modified=False)
        if slot == 2:
            try:
                B._quota_alert(t)
            except Exception as exc:  # noqa: BLE001
                frappe.log_error(title="PARIS binlog quota", message=safe(exc))
        return True
    except Exception as exc:  # noqa: BLE001
        frappe.db.set_value(dt, row.name, {field: "Failed", f"t{slot}_error": safe(exc, 300)}, update_modified=False)
        B.alert(f"{what} {row.seq} could not be put on backup location {slot}: {safe(exc, 160)}", detail=row.object_name, dedupe=f"{key}_copy{slot}_failed")
        return False


def _seal_and_record(path, name, s, prev, gap_before, origin, sid=None, moved=None):
    """moved (B6) = {"start_pos", "gtid_start"}: the first segment read from a NEW source server; its replay starts at start_pos (the first transaction after the last
    shipped one) and the start is bound into the chain and the sealed header."""
    data = open(path, "rb").read()
    p = BL.parse_binlog(data)                       # a damaged file is never shipped as if it were good
    plain_sha = L.sha256_file(path)
    seq = (prev.seq + 1) if prev else 1
    prev_chain = prev.chain if prev else BL.GENESIS
    start_pos = int(moved["start_pos"]) if moved else None
    gstart = BL.state_text(moved["gtid_start"]) if moved else p["gtid_list"]
    txns = [t for t in p["txns"] if start_pos is None or t["pos"] >= start_pos]
    rec = {"source_change": 1 if moved else 0, "server_id": sid, "start_pos": start_pos, "gtid_start": gstart}
    chain = BL.chain_next(prev_chain, seq, name, plain_sha, BL.link_extra(rec))
    obj = BL.object_name(frappe.local.site, seq, name)
    enc = os.path.join(spool_dir(), obj)
    enc_sha = BL.seal_segment(path, enc, B._recipients(s), frappe.local.site, seq, name, prev_chain, chain, plain_sha,          # H2: gzip before sealing
                              source=BL.link_source(rec))
    first_ts = (txns[0]["ts"] if txns else p["last_ts"]) if moved else p["first_ts"]
    doc = _seg_write(frappe.get_doc({"doctype": SEG, "seq": seq, "binlog_file": name, "plain_size": len(data), "plain_sha256": plain_sha, "prev_chain": prev_chain,
                                     "chain": chain, "enc_size": os.path.getsize(enc), "enc_sha256": enc_sha, "object_name": obj, "first_ts": first_ts,
                                     "last_ts": p["last_ts"], "txn_count": len(txns), "gap_before": 1 if gap_before else 0, "origin": origin,
                                     "server_id": sid, "gtid_start": gstart, "gtid_end": BL.end_state(gstart, p["txns"], start_pos),
                                     "source_change": rec["source_change"], "start_pos": start_pos,
                                     "t1_status": "Pending", "t2_status": "Pending" if B.has_second(s) else "Not used"}))
    doc.insert()
    frappe.db.commit()  # nosemgrep: the record exists before any upload, so a crash leaves a Pending row (late alert), never a silent hole
    return doc


def _retry(s, tg, dt=SEG, spool=None, what="Binary log segment", key="binlog"):
    """Upload what is still Pending / Failed on a location, from the spool (binary log segments, or H2 batches of files)."""
    spool = spool or spool_dir()
    for slot in sorted(tg):
        for r in frappe.get_all(dt, filters={f"t{slot}_status": ["in", ["Pending", "Failed"]]}, fields=["name", "seq", "object_name", "enc_size", "enc_sha256"],
                                order_by="seq asc", limit_page_length=500):
            enc = os.path.join(spool, r.object_name)
            if not os.path.exists(enc):
                frappe.db.set_value(dt, r.name, {f"t{slot}_status": "Failed", f"t{slot}_error": "the sealed object is no longer in the spool"}, update_modified=False)
                continue
            if not _upload(slot, tg[slot], r, enc, dt, what, key):
                break                                   # keep the order; try again next minute
    # an object that is on every location in use leaves the spool
    for r in frappe.get_all(dt, filters={"t1_status": "Shipped", "t2_status": ["in", ["Shipped", "Not used"]]}, fields=["object_name"], limit_page_length=0):
        p = os.path.join(spool, r.object_name)
        if os.path.exists(p):
            os.remove(p)


def ship(now=None, tg=None):
    """Every minute: close the active file if it holds new data, ship every closed file, retry what failed. Returns a summary dict (tests)."""
    s = settings()
    if not (s["enabled"] and s["binlog_enabled"]):
        return {"skipped": "off"}
    lock = frappe.cache.make_key(CACHE + "ship_lock")
    if not frappe.cache.set(lock, 1, nx=True, ex=600):
        return {"skipped": "running"}
    now = int(now or time.time())
    out = {"flushed": False, "shipped": [], "gap": []}
    tmp = tempfile.mkdtemp(prefix="paris-binlog-")
    os.chmod(tmp, 0o700)
    try:
        conn = connect()
        try:
            logs = server_logs(conn)
            st = BL.flush_state(_cache_get("flush"), logs[-1][0], logs[-1][1], now)
            if BL.should_flush(st, logs[-1][0], logs[-1][1], now, 60 * s["binlog_ship_minutes"]):
                _q(conn, "FLUSH BINARY LOGS")
                out["flushed"] = True
                logs = server_logs(conn)
                st = BL.flush_state(None, logs[-1][0], logs[-1][1], now)
            _cache_set("flush", st)
            sid = source_id(conn)
            last = frappe.get_all(SEG, fields=["name", "seq", "binlog_file", "chain", "server_id", "gtid_end"], order_by="seq desc", limit_page_length=1)
            last = last[0] if last else None
            bs = bases(1) or bases(2)
            here = [b for b in bs if not b.get("server_id") or cint(b["server_id"]) == sid]
            newest = (here or bs)[-1] if (here or bs) else None
            todo, gap = BL.files_to_ship(logs, last.binlog_file if last else None, None if last else (newest or {}).get("file"))
            # B6 (R5-01): the source server changed (switch-over; or the same server id with a log that started again): continue the chain by GTID
            moved = None
            if last and last.gtid_end:
                other = bool(last.server_id) and cint(last.server_id) != sid
                if not other and not gap and todo:
                    st0 = _starts(conn, [todo[0][0]])[0][1]
                    other = st0 is not None and not BL.state_same(st0, last.gtid_end)
                if other or gap:
                    moved, why = _continuation(conn, logs, last, sid, tmp)
                    if moved and moved.get("wait"):
                        out["source_change"] = "waiting for the first new transaction"
                        todo, gap = [], []
                    elif moved:
                        out["source_change"] = {"server_id": sid, "file": moved["name"], "start_pos": moved["start_pos"]}
                        todo, gap = moved["rest"], []
                    elif not gap:
                        gap = [f"{last.binlog_file} -> {todo[0][0] if todo else logs[-1][0]} (server {sid}: {why})"]
                        todo = []
            bases_here = [b for b in here if b["file"] in {n for n, _s in logs} and _base_here(conn, b)] if gap else []
        finally:
            conn.close()
        gap_before = False
        if gap:
            out["gap"] = gap
            B.alert(f"GAP in the binary log: {', '.join(gap[:3])} left the server before it was shipped. Point-in-time restore is not possible across it; a new full backup "
                    "starts a new chain.", detail=",".join(gap)[:300], dedupe="binlog_gap:" + gap[0][:60])
            if not _cache_get("gap_backup:" + gap[0][:60]):
                _cache_set("gap_backup:" + gap[0][:60], 1, 86400)
                frappe.enqueue("paris_erp.backup.run_backup", queue="long", timeout=7200, enqueue_after_commit=False)
            if not bases_here:
                return out
            todo, _g = BL.files_to_ship(logs, None, bases_here[-1]["file"])
            gap_before = True
        if moved and moved.get("path"):
            last = _seal_and_record(moved["path"], moved["name"], s, last, False, moved["origin"], sid, {"start_pos": moved["start_pos"], "gtid_start": last.gtid_end})
            os.remove(moved["path"])
            out["shipped"].append(moved["name"])
        df = defaults_file(tmp)
        for name, size in todo:
            path, origin = _fetch(name, size, tmp, df, sid)
            last = _seal_and_record(path, name, s, last, gap_before, origin, sid)
            gap_before = False
            os.remove(path)
            out["shipped"].append(name)
        tg = tg or targets(s)
        _retry(s, tg)
        _cache_set("last_run", now)
        if not _cache_get("pruned_recently"):
            _cache_set("pruned_recently", 1, 3600)
            for slot in tg:
                if tg[slot] != "down":
                    prune(slot, tg[slot], now, s)
            prune_stream(now)
        return out
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback()
        frappe.log_error(title="PARIS binlog ship", message=safe(exc, 500))
        B.alert(f"Binary log shipping failed: {safe(exc, 160)}", detail="ship", dedupe="binlog_ship_failed")
        frappe.db.commit()  # nosemgrep
        out["error"] = safe(exc, 200)
        return out
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        frappe.cache.delete(lock)


def _continuation(conn, logs, last, sid, tmp):
    """B6: where the CURRENT source server's log continues the last shipped segment (GTID-based). Returns ({"name", "path", "origin", "start_pos", "rest"}, None) for
    the file that holds the next transaction (rest = the closed files after it), ({"wait": True}, None) when the server holds nothing new yet, or (None, why)."""
    closed = logs[:-1]
    starts = _starts(conn, [n for n, _s in closed])
    i = BL.continuation_start(last.gtid_end, starts)
    if i is None:
        return None, "no binary log file on this server starts at or before the last shipped transaction " + cstr(last.gtid_end)
    df = defaults_file(tmp)
    for j in range(i, len(closed)):
        name, size = closed[j]
        path, origin = _fetch(name, size, tmp, df, sid)
        with open(path, "rb") as fh:
            p = BL.parse_binlog(fh.read())
        r = BL.continue_after(last.gtid_end, starts[j][1] or "", p["txns"])
        if "pos" in r:
            return {"name": name, "path": path, "origin": origin, "start_pos": r["pos"], "rest": list(closed[j + 1:])}, None
        os.remove(path)
        if "problem" in r:
            return None, r["problem"]
    return {"wait": True}, None


def prune(slot, t, now, s=None):
    """Retention per location: every minute back to the full backup that anchors the window (binlog_keep_days, default 14) stays; older segments go."""
    s = s or settings()
    rows = [r for r in seg_rows() if r[f"t{slot}_status"] == "Shipped"]
    gone = BL.prune_seqs(rows, bases(slot), now, s["binlog_keep_days"])
    by = {r.seq: r for r in rows}
    for q in gone:
        t.delete(by[q].object_name)
        frappe.db.set_value(SEG, by[q].name, f"t{slot}_status", "Pruned", update_modified=False)
    if gone:
        B._finish(B._row("Prune", "Running", target_slot=slot), "Success", detail=json.dumps({"binlog_segments": gone[:200]})[:900])
    frappe.db.commit()  # nosemgrep
    return gone


def prune_stream(now, keep_hours=None):
    """The continuous copy holds PLAIN binary logs: when it runs on this host, files shipped to every location and older than paris_binlog_stream_keep_hours (48)
    are removed (the stream on a separate standby host is pruned by scripts/paris_binlog.sh)."""
    sd = cstr(frappe.conf.get("paris_binlog_stream_dir") or "")
    if not sd or not os.path.isdir(sd):
        return []
    keep = 3600 * (keep_hours or cint(frappe.conf.get("paris_binlog_stream_keep_hours") or 48))
    done = {r.binlog_file for r in frappe.get_all(SEG, filters={"t1_status": ["in", ["Shipped", "Pruned"]], "t2_status": ["in", ["Shipped", "Pruned", "Not used"]]},
                                                 fields=["binlog_file"], limit_page_length=0)}
    gone = []
    for n in os.listdir(sd):
        p = os.path.join(sd, n)
        if n in done and now - os.path.getmtime(p) > keep:
            os.remove(p)
            gone.append(n)
    return gone


# ------------------------------------------------------------------------------------------------------------------------------ checks and alerts
def check(now=None, deep=False, tg=None):
    """Lateness (> 15 min, each location on its own), gaps in the records, segments missing / changed on a location (deep), the continuous stream, the job itself."""
    s = settings()
    if not (s["enabled"] and s["binlog_enabled"]):
        return []
    now = int(now or time.time())
    problems = []
    rows = seg_rows()
    for slot in (1, 2):
        pend = [r for r in rows if r[f"t{slot}_status"] in ("Pending", "Failed")]
        if pend and BL.is_late(clock.to_ts(pend[0].creation), now):
            problems.append(f"binlog{slot}_late")
            B.alert(f"Binary log shipping to backup location {slot} is LATE by more than {BL.LATE_MINUTES} minutes (segment {pend[0].seq} not there yet).",
                    dedupe=f"binlog{slot}_late")
    st = _cache_get("flush")
    if st and BL.is_late(st.get("since"), now) and _active_has_data(st):
        problems.append("binlog_unflushed")
        B.alert("The binary log has not been closed and shipped for more than 15 minutes.", dedupe="binlog_unflushed")
    for p in BL.chain_problems(rows):
        problems.append("binlog_gap")
        B.alert("Binary log chain problem: " + p, dedupe="binlog_chain:" + p[:40])
    last_run = _cache_get("last_run")
    if deep and (last_run is None or now - int(last_run) > BL.LATE_MINUTES * 60):
        problems.append("binlog_job_late")
        B.alert("The binary log shipping job has not run for more than 15 minutes (scheduler stopped?).", dedupe="binlog_job_late")
    problems += behind_check(rows, now)
    problems += stream_check(now)
    if deep:
        tg = tg or targets(s)
        for slot, t in tg.items():
            try:
                if t == "down":
                    raise RuntimeError("not reachable")
                sizes = t.sizes()
                for r in rows:
                    if r[f"t{slot}_status"] == "Shipped" and cint(sizes.get(r.object_name, -1)) != cint(r.enc_size):
                        problems.append(f"binlog{slot}_missing")
                        B.alert(f"Binary log segment {r.seq} is MISSING or changed on backup location {slot}: point-in-time restore from there stops before it.",
                                detail=r.object_name, dedupe=f"binlog{slot}_missing:{r.seq}")
                        frappe.db.set_value(SEG, r.name, {f"t{slot}_status": "Missing"}, update_modified=False)
            except Exception as exc:  # noqa: BLE001
                problems.append(f"binlog{slot}_unreadable")
                frappe.log_error(title="PARIS binlog check", message=safe(exc))
                B.alert(f"Backup location {slot} cannot be read for the binary log check.", dedupe=f"binlog{slot}_unreadable")
        frappe.db.commit()  # nosemgrep
    return problems


def behind_check(rows, now):
    """B6 (RB5 R5-01): B3 must never fall behind the PRIMARY silently (the server the application writes to = frappe.db, whatever server B3 reads). Compares the GTID
    state of the newest segment that is on a backup location with the primary's gtid_binlog_pos; a primary position that is still not shipped after LATE_MINUTES (the
    B3 lateness rule) is an owner alert. Before the first B6 segment (no GTID state recorded yet) there is nothing to compare."""
    shipped = [r for r in rows if "Shipped" in (r.t1_status, r.t2_status)]
    if not shipped or not shipped[-1].gtid_end:
        return []
    try:
        primary = cstr(frappe.db.sql("select @@gtid_binlog_pos")[0][0])
        obs, since = BL.lag_watch(_cache_get("behind_obs"), primary, shipped[-1].gtid_end, now)
    except Exception as exc:  # noqa: BLE001
        frappe.log_error(title="PARIS binlog behind check", message=safe(exc))
        B.alert("Point-in-time backup (B3): the main server's position cannot be compared with what was shipped.", dedupe="binlog_behind_unknown")
        return ["binlog_behind_unknown"]
    _cache_set("behind_obs", obs)
    if since is not None and BL.is_late(since, now):
        B.alert(f"Point-in-time backup (B3) is BEHIND the main server by more than {BL.LATE_MINUTES} minutes: sales made since then are not on any backup location yet "
                f"(last shipped {safe(shipped[-1].gtid_end, 80)}, main server {safe(primary, 80)}).", detail="gtid", dedupe="binlog_behind_primary")
        return ["binlog_behind_primary"]
    return []


def _active_has_data(st):
    try:
        logs = server_logs()
        return logs[-1][0] == st.get("name") and logs[-1][1] > int(st.get("size") or 0)
    except Exception:  # noqa: BLE001
        return False


def stream_check(now):
    """D-106: the continuous copy must follow the server within two minutes."""
    sd = cstr(frappe.conf.get("paris_binlog_stream_dir") or "")
    if not sd:
        return []
    try:
        name, size = server_logs()[-1]
        have = os.path.getsize(os.path.join(sd, name)) if os.path.exists(os.path.join(sd, name)) else -1
    except Exception as exc:  # noqa: BLE001
        frappe.log_error(title="PARIS binlog stream check", message=safe(exc))
        return []
    if have >= size:
        _cache_set("stream_behind_since", None)
        return []
    since = _cache_get("stream_behind_since")
    if not since:
        _cache_set("stream_behind_since", now)
        return []
    if now - int(since) > 120:
        B.alert("The CONTINUOUS binary log copy (standby / backup host) is behind the server by more than 2 minutes: the loss on a crash is no longer seconds.",
                dedupe="binlog_stream_late")
        return ["binlog_stream_late"]
    return []


def every_minute():
    """Scheduler (hooks.py, every minute)."""
    s = settings()
    if not (s["enabled"] and s["binlog_enabled"]):
        return
    ship()
    check()


def scheduled(now=None):
    """From backup.scheduled (every 15 min): the deep check (locations listed) and the monthly point-in-time drill."""
    s = settings()
    if not (s["enabled"] and s["binlog_enabled"]):
        return
    check(deep=True)
    try:
        from paris_erp import filesync

        filesync.check(deep=True)                           # H2: the attachments' sync, same deep check
    except Exception as exc:  # noqa: BLE001
        frappe.log_error(title="PARIS file sync deep check", message=safe(exc))
    last = frappe.db.sql("select finished_at from `tabPARIS Backup Run` where kind = 'PITR Drill' and status = 'Success' order by finished_at desc limit 1")
    failed = frappe.db.sql("select 1 from `tabPARIS Backup Run` where kind = 'PITR Drill' and status = 'Failed' and finished_at > %s limit 1",
                           (frappe.utils.add_to_date(frappe.utils.now_datetime(), hours=-24),))
    if s["drill_enabled"] and not failed and L.drill_late(last[0][0] if last else None, clock.now(), days=30) and bases(1) \
            and not frappe.db.exists(B.RUN, {"kind": ["in", ["PITR Drill", "PITR"]], "status": "Running"}):
        frappe.enqueue("paris_erp.binlog.run_pitr_drill", queue="long", timeout=7200, enqueue_after_commit=False)


# ------------------------------------------------------------------------------------------------------------------------------ restore
class Runner:
    """Where a restore goes. mode "site": a NEW Frappe site (bench new-site), scheduler paused, kept for the owner; mode "db": a throwaway database (the drill),
    dropped at the end. Never the live site or its database."""

    def __init__(self, mode="site", site=None):
        self.mode, self.bench = mode, frappe.utils.get_bench_path()
        self.user, self.pw = _login(root=True)
        self.site = site or (f"paris-pitr-{time.strftime('%Y%m%d-%H%M%S', time.gmtime())}-{secrets.token_hex(6)}.localhost" if mode == "site" else None)
        self.db = None
        if self.site and (self.site == frappe.local.site or os.path.exists(os.path.join(self.bench, "sites", self.site))):
            raise RuntimeError("a restore never goes over an existing site")

    def _bench(self, *args, timeout=3600):
        r = subprocess.run(["bench", *args], cwd=self.bench, capture_output=True, text=True, timeout=timeout)  # nosemgrep: fixed argument list, no shell
        return r.returncode, (r.stdout or "") + (r.stderr or "")

    def create(self):
        if not self.pw:
            raise RuntimeError("no database admin login is configured (paris_backup_drill_db_root_password)")
        if self.mode == "site":
            # bench takes the admin password only as an argument (as in B1's drill, RB1 M2: visible in this container's process list while it runs)
            rc, out = self._bench("new-site", self.site, "--db-root-username", self.user, "--db-root-password", self.pw, "--admin-password", secrets.token_urlsafe(18),
                                  "--mariadb-user-host-login-scope=%")
            if rc:
                raise RuntimeError("could not create the new site: " + safe(out[-300:], 300))
            with open(os.path.join(self.bench, "sites", self.site, "site_config.json")) as fh:
                self.db = json.load(fh)["db_name"]
        else:
            self.db = "paris_pitr_" + secrets.token_hex(4)
        if self.db == frappe.conf.db_name:
            raise RuntimeError("a restore never goes into the live database")
        conn = connect(root=True)
        try:
            _q(conn, f"DROP DATABASE IF EXISTS `{self.db}`")
            _q(conn, f"CREATE DATABASE `{self.db}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci")
        finally:
            conn.close()

    def _mysql(self, tmp):
        return ["mariadb", f"--defaults-extra-file={defaults_file(tmp, root=True)}", "--max-allowed-packet=1G", self.db]

    def load_base(self, sql_gz, tmp):
        p = subprocess.Popen(self._mysql(tmp), stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)  # nosemgrep: fixed list
        try:
            p.stdin.write(BL.REPLAY_PREFIX.encode())
            with gzip.open(sql_gz, "rb") as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b""):
                    p.stdin.write(chunk)
            p.stdin.close()
        except BrokenPipeError:
            pass
        err = p.stderr.read().decode("utf-8", "replace")
        if p.wait():
            raise RuntimeError("loading the full backup failed: " + safe(err, 300))

    def replay(self, files, src_db, start_pos, stop, tmp):
        if not files:
            return
        argv, env = BL.replay_argv(files, src_db, self.db, start_pos, stop)
        env = {**env, "PATH": os.environ.get("PATH", "/usr/bin:/bin")}
        dec = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)  # nosemgrep: fixed list
        sql = subprocess.Popen(self._mysql(tmp), stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)  # nosemgrep
        try:
            sql.stdin.write(BL.REPLAY_PREFIX.encode())
            for line in dec.stdout:
                if b"SET @@session.gtid_seq_no=" not in line:
                    sql.stdin.write(line)
            sql.stdin.close()
        except BrokenPipeError:
            pass
        e1, e2 = dec.stderr.read().decode("utf-8", "replace"), sql.stderr.read().decode("utf-8", "replace")
        if dec.wait() or sql.wait():
            raise RuntimeError("replaying the binary log failed: " + safe((e1 + " " + e2).strip(), 400))

    def finish(self, parts, tmp):
        """The new site gets the backed-up encryption key (its stored secrets stay readable), its files as of the full backup, a PAUSED scheduler (no message, no job)
        and MAINTENANCE MODE: no web login at all (the restored users carry their OLD passwords) until the owner decides (bench --site <new> set-maintenance-mode off)."""
        if self.mode != "site":
            return
        path = os.path.join(self.bench, "sites", self.site, "site_config.json")
        with open(path) as fh:
            conf = json.load(fh)
        conf.update({"pause_scheduler": 1, "maintenance_mode": 1, "paris_restored_from": frappe.local.site})
        if "secrets" in parts:
            with open(parts["secrets"]) as fh:
                conf.update(L.read_secrets(fh.read()))
        with open(path, "w") as fh:
            json.dump(conf, fh, indent=1)
        for part in ("public", "private"):
            if part in parts:
                _extract_files(parts[part], os.path.join(self.bench, "sites", self.site), part)
        self._bench("--site", self.site, "clear-cache")

    def drop(self):
        if self.mode == "site":
            arch = tempfile.mkdtemp(prefix="paris-pitr-arch-")
            os.chmod(arch, 0o700)
            try:
                self._bench("drop-site", self.site, "--force", "--no-backup", "--archived-sites-path", arch, "--db-root-username", self.user, "--db-root-password", self.pw)
            finally:
                shutil.rmtree(arch, ignore_errors=True)
                shutil.rmtree(os.path.join(self.bench, "archived", "sites", self.site), ignore_errors=True)
                shutil.rmtree(os.path.join(self.bench, "sites", self.site), ignore_errors=True)
        if self.db and self.db != frappe.conf.db_name:
            conn = connect(root=True)
            try:
                _q(conn, f"DROP DATABASE IF EXISTS `{self.db}`")
            finally:
                conn.close()


def _extract_files(tar_path, site_root, folder):
    """Frappe's files tar of `folder` ('public' | 'private') into the site folder `site_root`, each file at its own path (<site_root>/<folder>/files/x).
    INT-H2 (paris-integ run 49840846835): this used to drop the first two parts of every name, but Frappe 16.60.2 names them './<site>/<folder>/files/x', so every
    file of the full backup landed one folder down (<site>/public/public/files/x) and was missing from the restored site. filesync_logic.extract_files_tar reads the
    names from the '<folder>/files' pair on; no absolute path, '..', link or path outside <site_root>/<folder>/files is written."""
    from paris_erp import filesync_logic as FL

    return FL.extract_files_tar(tar_path, site_root, folder)


def _base_parts(base, slot, tmp, priv):
    """Download the full backup `base` from `slot` (the other location if that one fails), check it against the owner-only record, open it, return its parts."""
    s = settings()
    last = None
    for sl in ([slot, 3 - slot] if B.has_second(s) else [1]):
        try:
            t = B.get_target(s) if sl == 1 else B.get_target2(s)
            rows = B.success_rows(sl)
            enc = os.path.join(tmp, base["name"] + ".enc")
            t.get(base["name"] + ".enc", enc)
            if not L.trusted(rows, base["name"], L.sha256_file(enc)):
                raise RuntimeError("the full backup on the location does not match its recorded checksum")
            tar = os.path.join(tmp, "base.tar")
            L.open_file(enc, tar, priv, expect_name=base["name"])
            os.remove(enc)
            ex = os.path.join(tmp, "base")
            os.makedirs(ex, exist_ok=True)
            with tarfile.open(tar) as tf:
                names = tf.getnames()
                if any(n.startswith(("/", "..")) or "/" in n for n in names):
                    raise RuntimeError("unexpected path in the backup")
                tf.extractall(ex)  # nosemgrep: flat names only, checked above
            os.remove(tar)
            parts = {n.split("__", 1)[0]: os.path.join(ex, n) for n in names}
            if "pitr" in parts:
                inner = json.load(open(parts["pitr"]))
                if (inner.get("file"), int(inner.get("pos") or 0)) != (base["file"], int(base["pos"])):
                    raise RuntimeError("the position inside the backup differs from the record")
            return parts, sl
        except Exception as exc:  # noqa: BLE001
            last = exc
            B.alert(f"Point-in-time restore: the full backup {base['name']} could not be used from location {sl}: {safe(exc, 140)}", dedupe=f"pitr_base{sl}:{base['name']}")
    raise RuntimeError("the full backup could not be used from any location: " + safe(last, 200))


def _segment(row, slot, tmp, priv, tg):
    """One segment, verified (record checksum, MAC, sealed context = record, plain checksum, every event's CRC), from `slot` or else the other location.
    Returns (path, parsed) or (None, [problems])."""
    probs = []
    for sl in [slot] + [x for x in tg if x != slot]:
        t = tg.get(sl)
        if t is None or t == "down":
            probs.append(f"location {sl} not reachable")
            continue
        os.makedirs(os.path.join(tmp, f"s{row.seq}"), exist_ok=True)      # B6: file names repeat across servers: one folder per segment
        enc, out = os.path.join(tmp, f"s{row.seq}-{sl}.enc"), os.path.join(tmp, f"s{row.seq}", row.binlog_file)
        try:
            t.get(row.object_name, enc)
            if L.sha256_file(enc) != row.enc_sha256:
                raise L.IntegrityError("the stored segment does not match its recorded checksum")
            BL.open_segment(enc, out, priv, row)
            with open(out, "rb") as fh:
                parsed = BL.parse_binlog(fh.read())
            return out, parsed
        except Exception as exc:  # noqa: BLE001
            probs.append(f"location {sl}: {safe(exc, 120)}")
            B.alert(f"Binary log segment {row.seq} is DAMAGED, changed or missing on backup location {sl} ({safe(exc, 100)}).", detail=row.object_name,
                    dedupe=f"binlog_tampered{sl}:{row.seq}")
        finally:
            if os.path.exists(enc):
                os.remove(enc)
    return None, probs


def _stream_tail(last_file, sid=None):
    """Files of the continuous stream after the last shipped segment (the last minute before a crash). Not in the chain records: checked event by event only.
    B6: only files written by the server the last segment was read from (file names repeat across servers)."""
    sd = cstr(frappe.conf.get("paris_binlog_stream_dir") or "")
    if not sd or not last_file:
        return []
    b, i = BL.binlog_index(last_file)
    out = []
    while True:
        i += 1
        p = os.path.join(sd, f"{b}.{i:06d}")
        if not os.path.isfile(p) or (sid and _writer(p) != cint(sid)):
            return out
        out.append(p)


def restore(target_ts=None, stop_gtid=None, mode="site", slot=1, allow_partial=False, keep=True, use_stream=False, live_compare=True, band=60, tg=None, runner=None, _exclude=()):
    """The point-in-time restore. Returns a result dict (also stored on the Run row by run_restore / run_pitr_drill)."""
    s = settings()
    from frappe.utils.password import get_decrypted_password

    priv = L.decode_key(get_decrypted_password(B.SETTINGS, B.SETTINGS, "drill_key", raise_exception=False) or "")
    tg = tg or targets(s)
    rows = seg_rows()
    bs = [b for b in (BL.alive(bases(slot)) or BL.alive(bases(3 - slot))) if b["name"] not in set(_exclude)]       # RB3 F1: never a deleted base; a base that cannot be fetched is skipped on the retry below
    tmp = tempfile.mkdtemp(prefix="paris-pitr-")
    os.chmod(tmp, 0o700)
    res = {"target_ts": target_ts, "stop_gtid": stop_gtid, "mode": mode}
    runner = runner or Runner(mode)
    created = False
    try:
        stop_at = None
        if stop_gtid:
            base = BL.base_before_gtid(bs, stop_gtid)
            if not base:
                raise BL.PlanError("no full backup was taken before that transaction")
            plan = BL.plan_restore(rows, [base], allow_partial=True)
        else:
            plan = BL.plan_restore(rows, bs, target_ts=target_ts, allow_partial=allow_partial)
        files, bad, parsed = [], set(), []
        for r in plan["segments"]:
            path, p = _segment(r, slot, tmp, priv, tg)
            if path is None:
                bad.add(int(r.seq))
                res.setdefault("segment_problems", []).append({"seq": r.seq, "problems": p})
                break
            files.append(path)
            parsed.append((r.binlog_file, p))
            if stop_gtid and BL.locate_gtid(parsed, stop_gtid):
                break
        if stop_gtid:
            stop_at = BL.locate_gtid(parsed, stop_gtid)
            if not stop_at:
                raise BL.PlanError("that transaction is not in the shipped logs" + (" (a segment before it is damaged)" if bad else ""))
            stop_at["seq"] = int(plan["segments"][next(i for i, (_f, pp) in enumerate(parsed) if any(t["gtid"] == stop_gtid for t in pp["txns"]))]["seq"])
            plan = BL.plan_restore(rows, [plan["base"]], stop_at=stop_at, bad_seqs=bad)
            files = files[:len(plan["segments"])]
            res["stop_ts"] = stop_at["ts"]
        elif bad:
            plan = BL.plan_restore(rows, bs, target_ts=target_ts, allow_partial=allow_partial, bad_seqs=bad)
            files = files[:len(plan["segments"])]
        if use_stream and not stop_gtid and target_ts is None:
            tail = _stream_tail(plan["segments"][-1]["binlog_file"] if plan["segments"] else plan["base"]["file"],
                                plan["segments"][-1].get("server_id") if plan["segments"] else plan["base"].get("server_id"))
            for p in tail:
                with open(p, "rb") as fh:
                    pp = BL.parse_binlog(fh.read(), allow_tail=True)
                files.append(p)
                res["until_stream_ts"] = pp["last_ts"]
            res["stream_files"] = [os.path.basename(p) for p in tail]
        base = plan["base"]
        res.update({"base": base["name"], "base_at": base["at"], "segments": [int(r["seq"]) for r in plan["segments"]], "partial": plan["partial"],
                    "problem": plan["problem"], "until_ts": res.get("until_stream_ts") or (res.get("stop_ts") if stop_gtid else plan["until_ts"])})
        try:
            parts, base_slot = _base_parts(base, slot, tmp, priv)
        except RuntimeError as exc:
            # RB3 F1 (c): the base cannot be used from any location (deleted, damaged): try the next older full backup, which needs its own segments (the plan decides)
            older = [b for b in bs if b["name"] != base["name"] and b["at"] < base["at"]]
            if stop_gtid or not older:
                raise
            B.alert(f"Restore: the full backup {base['name']} could not be used ({safe(exc, 120)}); trying the next older one.", detail=base["name"], dedupe="pitr_base:" + base["name"])
            return restore(target_ts, stop_gtid, mode, slot, allow_partial, keep, use_stream, live_compare, band, tg, runner, _exclude=tuple(_exclude) + (base["name"],))
        res["base_slot"] = base_slot
        runner.create()
        created = True
        res["site"], res["db"] = runner.site, runner.db
        runner.load_base(parts["db"], tmp)
        if base["file"] not in [os.path.basename(f) for f in files[:1]] and files:
            raise RuntimeError("the first segment is not the full backup's binary log")
        # B6: one replay run per source server (a source change starts at its recorded position); a stop time applies to every run, a stop position to the last
        by_seq = {int(r["seq"]): f for r, f in zip(plan["segments"], files)}
        runs = [{"start_pos": x["start_pos"], "files": [by_seq[q] for q in x["seqs"] if q in by_seq]} for x in plan.get("runs") or []] or \
            [{"start_pos": base["pos"], "files": []}]
        runs[-1]["files"] += files[len(plan["segments"]):]          # the continuous stream's tail continues the last run's server
        res["runs"] = len(runs)
        for k, run in enumerate(runs):
            stop = plan["stop"] if (k == len(runs) - 1 or not (plan["stop"] or {}).get("pos")) else None
            runner.replay(run["files"], base.get("db") or frappe.conf.db_name, run["start_pos"], stop, tmp)
        runner.finish(parts, tmp)
        # ---- H2: the attachments written after the full backup's files were taken, up to the same moment as the database (the binary log does not hold files)
        from paris_erp import filesync

        if runner.mode == "site":
            froot = os.path.join(runner.bench, "sites", runner.site)
        else:
            froot = os.path.join(tmp, "files_root")
            for part in ("public", "private"):
                if part in parts:
                    _extract_files(parts[part], froot, part)
        if stop_gtid:
            flimit = res.get("stop_ts")
        elif target_ts is not None and not plan["partial"]:
            flimit = target_ts
        elif plan["partial"] and plan.get("until_ts") is not None:
            flimit = int(plan["until_ts"]) + 1
        else:
            flimit = None                                    # the last available point: every synced file
        res["files"] = filesync.restore_files(froot, base, slot, tg, priv, tmp, flimit)
        # ---- the checks (D-106): consistency of the restore, compared with the live data; documents before / after the restore time
        point = int(res["until_ts"] or base["at"])
        tz = frappe.utils.get_system_timezone()
        cutoff = BL.from_utc_ts(point - band, tz)
        rc = consistency(runner.db, cutoff)
        lc = consistency(frappe.conf.db_name, cutoff) if live_compare else None
        verdict, crow = BL.judge(rc, lc)
        trez = treasury_compare(runner.db, frappe.conf.db_name if live_compare else None, cutoff)
        crow.append(trez)
        if trez["result"] == "FAIL":
            verdict = "FAIL"
        fc = files_check(runner.db, froot, frappe.get_site_path() if live_compare else None)
        crow.append(fc)
        if fc["result"] == "FAIL":
            verdict = "FAIL"
        elif fc["result"] == "WARN" and verdict == "PASS":
            verdict = "WARN"
        res["consistency"] = {"verdict": verdict, "checks": crow}
        if live_compare and (target_ts is not None or stop_gtid):
            pp = presence(runner.db, BL.from_utc_ts(point, tz), cutoff)
            res["presence"] = pp
        res["ok"] = verdict != "FAIL" and not res.get("presence")
        return res
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        if created and not keep:
            try:
                runner.drop()
            except Exception as exc:  # noqa: BLE001
                frappe.log_error(title="PARIS pitr: drop", message=safe(exc))


# ------------------------------------------------------------------------------------------------------------------------------ the consistency check (D-106)
def _qdb(db, sql, args=None):
    conn = connect(root=True, db=db)
    try:
        return _q(conn, sql, args)
    finally:
        conn.close()


def consistency(db, cutoff=None):
    """After every restore: trial balance, every voucher balanced, Bin vs Stock Ledger quantities, stock ledger value vs the stock accounts in the GL, invoice totals vs
    their lines, invoice outstanding vs the payment ledger, naming-series counters ahead of every existing name (no duplicate names for new documents)."""
    out = {}

    def run(name, sql, fmt=lambda r: "|".join(cstr(x) for x in r)):
        try:
            out[name] = {"bad": [fmt(r) for r in _qdb(db, sql)]}
        except Exception as exc:  # noqa: BLE001
            out[name] = {"bad": [], "error": safe(exc, 160)}

    run("trial_balance", "select company from `tabGL Entry` where is_cancelled = 0 group by company having abs(sum(debit) - sum(credit)) > 0.05")
    run("voucher_balance", "select voucher_type, voucher_no from `tabGL Entry` where is_cancelled = 0 group by voucher_type, voucher_no "
                           "having abs(sum(debit) - sum(credit)) > 0.05 limit 5000")
    # the quantity after the LAST stock ledger row of each item / warehouse (a Stock Reconciliation row sets it without an actual_qty) must be the Bin's
    run("bin_vs_stock_ledger", "select b.item_code, b.warehouse from `tabBin` b where abs(b.actual_qty - coalesce((select s.qty_after_transaction from `tabStock Ledger Entry` s "
                               "where s.item_code = b.item_code and s.warehouse = b.warehouse and s.is_cancelled = 0 "
                               "order by s.posting_date desc, s.posting_time desc, s.creation desc limit 1), 0)) > 0.001 limit 5000")
    run("stock_ledger_vs_gl", "select c.name from `tabCompany` c "
                              "left join (select w.company, sum(e.stock_value_difference) v from `tabStock Ledger Entry` e join `tabWarehouse` w on w.name = e.warehouse "
                              "where e.is_cancelled = 0 group by w.company) s on s.company = c.name "
                              "left join (select g.company, sum(g.debit - g.credit) v from `tabGL Entry` g join `tabAccount` a on a.name = g.account "
                              "where a.account_type = 'Stock' and g.is_cancelled = 0 group by g.company) g on g.company = c.name "
                              "where abs(coalesce(s.v, 0) - coalesce(g.v, 0)) > 1")
    for dt, child in (("Sales Invoice", "Sales Invoice Item"), ("Purchase Invoice", "Purchase Invoice Item")):
        run(f"{dt.lower().replace(' ', '_')}_totals", f"select p.name from `tab{dt}` p left join (select parent, sum(amount) a from `tab{child}` where parenttype = '{dt}' "
                                                      f"group by parent) i on i.parent = p.name where p.docstatus = 1 and abs(p.total - coalesce(i.a, 0)) > 0.05 limit 5000")
        run(f"{dt.lower().replace(' ', '_')}_outstanding", f"select p.name from `tab{dt}` p left join (select against_voucher_no v, sum(amount_in_account_currency) a "
                                                           f"from `tabPayment Ledger Entry` where delinked = 0 and against_voucher_type = '{dt}' group by against_voucher_no) l "
                                                           f"on l.v = p.name where p.docstatus = 1 and abs(abs(p.outstanding_amount) - abs(coalesce(l.a, 0))) > 0.05 limit 5000")
    try:
        bad = []
        series = _qdb(db, "select name, current from `tabSeries`")
        for dt in SERIES_DOCTYPES:
            if not _qdb(db, "select 1 from information_schema.tables where table_schema = %s and table_name = %s", (db, "tab" + dt)):
                continue
            for prefix, current in series:
                if not prefix:
                    continue
                n = len(prefix) + 1
                m = _qdb(db, f"select max(cast(substring(name, {n}) as unsigned)) from `tab{dt}` where name like %s and substring(name, {n}) regexp '^[0-9]+$'",
                         (prefix.replace("%", "\\%").replace("_", "\\_") + "%",))[0][0]
                if m is not None and int(m) > int(current or 0):
                    bad.append(f"{dt}|{prefix}")
        out["naming_series"] = {"bad": bad}
    except Exception as exc:  # noqa: BLE001
        out["naming_series"] = {"bad": [], "error": safe(exc, 160)}
    return out


def files_check(db, root, live_root=None):
    """H2: every File row of the restored database `db` (a file of this site: /files/... or /private/files/...) must have its bytes under `root`, with the recorded
    size. FAIL when the restore misses a file that the live site has (or there is no live site to compare with); WARN when the live site misses it too."""
    from paris_erp import filesync_logic as FL

    try:
        rows = _qdb(db, "select name, file_url, file_size from `tabFile` where coalesce(is_folder, 0) = 0 and (file_url like %s or file_url like %s)",
                    ("/files/%", "/private/files/%"))
        miss = FL.missing(rows, root)
        live = FL.missing([r for r in rows if r[0] in set(miss)], os.path.abspath(live_root)) if live_root else None
        result, bad = FL.verdict(miss, live)
        return {"check": "files", "result": result, "bad": bad[:200], "count": len(bad), "files": len(rows), "missing_live_too": len(live or [])}
    except Exception as exc:  # noqa: BLE001
        return {"check": "files", "result": "FAIL", "bad": [], "count": 0, "error": safe(exc, 160)}


def treasury_compare(db, live_db, cutoff):
    """Cash and bank accounts: the balance from every GL row made before the cut-off (cancelled ones too: a cancellation adds rows, it never changes amounts) must be the
    same in the restore and in the live data."""
    sql = ("select g.account, round(sum(g.debit - g.credit), 2) from `tabGL Entry` g join `tabAccount` a on a.name = g.account "
           "where a.account_type in ('Cash', 'Bank') and g.creation < %s group by g.account")
    try:
        r = dict(_qdb(db, sql, (cutoff,)))
        if live_db is None:
            return {"check": "treasury", "result": "PASS", "bad": [], "count": 0, "balances": {k: float(v) for k, v in r.items()}}
        lv = dict(_qdb(live_db, sql, (cutoff,)))
        bad = sorted(k for k in set(r) | set(lv) if abs(float(r.get(k) or 0) - float(lv.get(k) or 0)) > 0.01)
        return {"check": "treasury", "result": "FAIL" if bad else "PASS", "bad": bad[:10], "count": len(bad), "accounts": len(set(r) | set(lv))}
    except Exception as exc:  # noqa: BLE001
        return {"check": "treasury", "result": "FAIL", "bad": [], "count": 0, "error": safe(exc, 160)}


def presence(db, point_local, cutoff_local, doctypes=DRILL_DOCTYPES, window_hours=24):
    """Documents created in the live site in the day before the restore time (up to `band` before it) must be in the restore; none created at or after it may be."""
    before, restored, after = {}, {}, {}
    lo = frappe.utils.add_to_date(frappe.utils.get_datetime(cutoff_local), hours=-window_hours)
    for dt in doctypes:
        try:
            before[dt] = [r[0] for r in _qdb(frappe.conf.db_name, f"select name from `tab{dt}` where creation >= %s and creation < %s", (lo, cutoff_local))]
            restored[dt] = [r[0] for r in _qdb(db, f"select name from `tab{dt}` where creation >= %s and creation < %s", (lo, cutoff_local))]
            after[dt] = int(_qdb(db, f"select count(*) from `tab{dt}` where creation >= %s", (point_local,))[0][0])
        except Exception as exc:  # noqa: BLE001
            frappe.log_error(title="PARIS pitr presence", message=safe(exc))
    return BL.presence_problems(before, restored, after)


# ------------------------------------------------------------------------------------------------------------------------------ jobs, owner entry points
def _record(kind, res, run, slot):
    ok = bool(res.get("ok"))
    detail = {k: res.get(k) for k in ("target_ts", "stop_gtid", "until_ts", "base", "segments", "partial", "problem", "site", "mode", "stream_files", "presence")}
    detail["consistency"] = (res.get("consistency") or {}).get("verdict")
    detail["checks"] = [(c["check"], c["result"]) for c in (res.get("consistency") or {}).get("checks", [])]
    f = res.get("files") or {}
    detail["files"] = {"restored": f.get("count"), "batches": (f.get("batches") or [])[:50], "problems": (f.get("problems") or [])[:5]}
    B._finish(run, "Success" if ok else "Failed", backup_name=res.get("base"), target_slot=slot, detail=json.dumps(detail, default=str)[:4000],
              error="" if ok else safe("; ".join(res.get("presence") or []) or "consistency " + cstr(detail["consistency"]), 500))
    return ok


def run_restore(target_ts=None, stop_gtid=None, allow_partial=0, slot=1, by=None, mode="site", use_stream=0):
    """Long queue job of start_restore (and the bench): the restore into a NEW site, recorded and told to the owner."""
    run = B._row("PITR", "Running", target_slot=slot, detail=json.dumps({"target_ts": target_ts, "stop_gtid": stop_gtid, "by": by}))
    frappe.db.commit()  # nosemgrep
    try:
        res = restore(target_ts=int(target_ts) if target_ts else None, stop_gtid=stop_gtid or None, mode=mode, slot=cint(slot) or 1, allow_partial=bool(cint(allow_partial)),
                      keep=(mode == "site"), use_stream=bool(cint(use_stream)))
        ok = _record("PITR", res, run, slot)
        where = res.get("site") or res.get("db")
        B.alert(f"Point-in-time restore {'DONE' if ok else 'FINISHED WITH PROBLEMS'} into the new {'site' if mode == 'site' else 'database'} {where} "
                f"(up to {BL.from_utc_ts(res['until_ts'], clock.zone_name()) if res.get('until_ts') else '?'}; consistency {res['consistency']['verdict']}). "
                "Its scheduler is paused.", detail=where)
        frappe.db.commit()  # nosemgrep
        return res
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback()
        msg = safe(exc, 400)
        if isinstance(exc, BL.PlanError) and exc.until_ts:
            msg += f" (the last point that can be restored: {BL.from_utc_ts(exc.until_ts, clock.zone_name())})"
        B._finish(frappe.get_doc(B.RUN, run.name), "Failed", error=msg)
        B.alert("Point-in-time restore FAILED: " + msg[:200], detail="pitr")
        frappe.db.commit()  # nosemgrep
        return {"ok": False, "error": msg, "until_ts": getattr(exc, "until_ts", None)}


def run_pitr_drill(at=None, rnd=None, mode="site", slot=None, band=60, tg=None):
    """The monthly drill: one restore to a random whole minute of the last 24 h into a throwaway site, the consistency check, and the documents before / after that
    minute. The site is always dropped. FAIL alerts the owner."""
    import random

    s = settings()
    last = frappe.db.sql("select target_slot from `tabPARIS Backup Run` where kind = 'PITR Drill' and status in ('Success', 'Failed') order by creation desc limit 1")
    slot = slot or L.next_drill_slot(cint(last[0][0]) if last and last[0][0] else None, B.has_second(s))
    run = B._row("PITR Drill", "Running", target_slot=slot)
    frappe.db.commit()  # nosemgrep
    try:
        bs = BL.alive(bases(slot))                                  # RB3r1 n2: never a deleted base
        shipped = [r for r in seg_rows() if r[f"t{slot}_status"] == "Shipped"]
        now = int(time.time())
        at = at or BL.drill_minute(now, bs[0]["at"] if bs else None, shipped[-1]["last_ts"] if shipped else None, rnd or random.SystemRandom())
        if not at:
            raise RuntimeError("no minute of the last 24 hours can be restored yet (no full backup with shipped logs after it)")
        res = restore(target_ts=int(at), mode=mode, slot=slot, keep=False, band=band, tg=tg)
        ok = _record("PITR Drill", res, run, slot)
        if not ok:
            B.alert(f"Point-in-time drill to {BL.from_utc_ts(at, clock.zone_name())} (location {slot}) FAILED: " + safe("; ".join(res.get("presence") or []) or
                    res["consistency"]["verdict"], 200), detail="pitr drill")
        elif res["consistency"]["verdict"] == "WARN":
            B.alert("Point-in-time drill passed, but the LIVE data has a consistency problem: " + ", ".join(c["check"] for c in res["consistency"]["checks"]
                    if c["result"] == "WARN"), dedupe="pitr_live_warn")
        frappe.db.commit()  # nosemgrep
        return res
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback()
        B._finish(frappe.get_doc(B.RUN, run.name), "Failed", error=safe(exc, 400))
        B.alert(f"Point-in-time drill (location {slot}) FAILED: {safe(exc, 200)}", detail="pitr drill")
        frappe.db.commit()  # nosemgrep
        return {"ok": False, "error": safe(exc, 300)}


@frappe.whitelist(methods=["POST"])
def start_restore(target_time=None, stop_before_gtid=None, allow_partial=0, slot=1):
    """The owner (capability BKP-RESTORE, with his step-up) asks for a point-in-time restore: `target_time` in the shop's time (YYYY-MM-DD HH:MM:SS), or
    `stop_before_gtid` (a transaction id from `transactions`), or neither = the last available point. It ALWAYS goes into a new site; the live site is never touched."""
    B._need("BKP-RESTORE", "Point-in-time restore")
    B._require_reader()
    ts = None
    if target_time:
        try:
            ts = BL.to_utc_ts(cstr(target_time), clock.zone_name())
        except ValueError:
            frappe.throw(_("[PITR] The time is YYYY-MM-DD HH:MM:SS."), frappe.ValidationError)
        if ts > time.time():
            frappe.throw(_("[PITR] That time is in the future."), frappe.ValidationError)
    if stop_before_gtid:
        try:
            BL.gtid_seq(stop_before_gtid)
        except ValueError:
            frappe.throw(_("[PITR] Unknown transaction id."), frappe.ValidationError)
    if cint(slot) not in (1, 2):
        frappe.throw(_("[PITR] The location is 1 or 2."), frappe.ValidationError)
    B._audit("backup_restore", "point-in-time restore requested", details={"target_time": cstr(target_time), "stop_before_gtid": cstr(stop_before_gtid), "slot": cint(slot)})
    B.alert(f"A point-in-time restore was requested by {frappe.session.user} (to {target_time or stop_before_gtid or 'the last available point'}).", detail="pitr")
    job = frappe.enqueue("paris_erp.binlog.run_restore", queue="long", timeout=7200, target_ts=ts, stop_gtid=cstr(stop_before_gtid) or None,
                         allow_partial=cint(allow_partial), slot=cint(slot), by=frappe.session.user, enqueue_after_commit=True)
    return {"queued": True, "job": getattr(job, "id", None)}


@frappe.whitelist()
def transactions(around=None, minutes=10, slot=1):
    """The owner picks "just before this transaction": the transactions of the shipped logs within `minutes` of `around` (shop time): id, time, tables. No row data."""
    B._need("BKP-RESTORE", "Listing transactions for a restore")
    B._require_reader()
    lo = BL.to_utc_ts(cstr(around), clock.zone_name()) - 60 * min(60, cint(minutes) or 10)
    hi = lo + 2 * 60 * min(60, cint(minutes) or 10)
    from frappe.utils.password import get_decrypted_password

    priv = L.decode_key(get_decrypted_password(B.SETTINGS, B.SETTINGS, "drill_key", raise_exception=False) or "")
    tg = targets()
    tmp = tempfile.mkdtemp(prefix="paris-pitr-tx-")
    out = []
    try:
        for r in seg_rows():
            if r.last_ts < lo or r.first_ts > hi:
                continue
            path, p = _segment(r, cint(slot) or 1, tmp, priv, tg)
            if path is None:
                out.append({"segment": r.seq, "problem": "; ".join(p)[:200]})
                continue
            live = frappe.conf.db_name
            for t in p["txns"]:
                if lo <= t["ts"] <= hi:
                    tabs = sorted({x.split(".", 1)[1] for x in t["tables"] if x.split(".", 1)[0] == live})
                    if tabs:
                        out.append({"gtid": t["gtid"], "time": BL.from_utc_ts(t["ts"], clock.zone_name()), "tables": tabs[:12]})
            os.remove(path)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return out[:2000]


@frappe.whitelist()
def status():
    """The point-in-time block of the owner's card: on/off, last segment per location, how far back and up to when a restore can go, problems. Owner (BKP-VIEW)."""
    B._need("BKP-VIEW", "Reading the backup status")
    B._require_reader()
    return status_block()


def status_block():
    s = settings()
    rows = seg_rows()
    tz = clock.zone_name()
    out = {"enabled": s["binlog_enabled"], "ship_minutes": s["binlog_ship_minutes"], "keep_days": s["binlog_keep_days"], "server_binlog": binlog_on()}
    for slot in (1, 2):
        sh = [r for r in rows if r[f"t{slot}_status"] == "Shipped"]
        bs = bases(slot)
        out[f"location{slot}"] = {"last_segment": sh[-1].seq if sh else None, "restorable_until": BL.from_utc_ts(sh[-1].last_ts, tz) if sh else None,
                                  "restorable_from": BL.from_utc_ts(BL.restorable_from(bs), tz) if BL.restorable_from(bs) is not None else None,
                                  "waiting": len([r for r in rows if r[f"t{slot}_status"] in ("Pending", "Failed")])}
    out["chain_problems"] = BL.chain_problems(rows)[:5]
    d = frappe.db.sql("select finished_at, status from `tabPARIS Backup Run` where kind = 'PITR Drill' and status in ('Success','Failed') order by finished_at desc limit 1")
    out["last_drill"] = {"at": d[0][0], "result": "PASS" if d[0][1] == "Success" else "FAIL"} if d else None
    try:
        from paris_erp import filesync

        out["files"] = filesync.status_block()              # H2
    except Exception as exc:  # noqa: BLE001
        frappe.log_error(title="PARIS file sync status", message=safe(exc))
    return out
