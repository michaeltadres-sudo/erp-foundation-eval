"""H2 (D-112, Gemini risk 7): attachments in point-in-time recovery.

A point-in-time restore (B3, binlog.py) replays the database's binary log: the File row of a receipt photo uploaded after the last full backup comes back, its
bytes did not (they are on disk, not in the database). This module closes that hole:

- every 1 to 5 minutes (PARIS Backup Settings.files_sync_minutes, default 1; scheduler every minute), the files of the site's public/files and private/files
  folders written since the full backup that anchors the point-in-time window (the time its files were taken: `files_from`, recorded by backup._dump) and not yet
  synced are packed into one tar.gz, SEALED with the owner key + drill key (as the full backups and the binary log segments), bound into their own hash chain
  (filesync_logic) and recorded in the owner-only PARIS File Segment;
- each batch goes to BOTH backup locations, verified on each (size, fetched back, SHA-256), with the second location's quota guard and its early warning, retried
  in order from the spool (binlog._upload / binlog._retry: the same code as the segments);
- lateness (> 15 minutes, each location on its own), a broken chain and objects missing on a location alert the owner;
- a restore to a moment T (binlog.restore) writes, after the full backup's files, the newest synced version of every file written before T (filesync.restore_files),
  and the files check proves every File row of the restored database has its bytes;
- retention: a batch leaves a location only when every file in it is older than the files of the full backup that anchors the window, and it is older than
  the window itself.
"""
import json
import os
import shutil
import tempfile
import time

import frappe
from frappe.utils import cint

from paris_erp import backup as B
from paris_erp import backup_logic as L
from paris_erp import binlog as B3
from paris_erp import binlog_logic as BL
from paris_erp import clock
from paris_erp import filesync_logic as FL

FSEG = "PARIS File Segment"
CACHE = "paris_filesync:"
WHAT, KEY = "File batch", "files"
BATCH_BYTES = 256 * 10 ** 6          # one sealed batch at most this big; the rest goes in the next batch of the same run
NS = FL.NS


def settings():
    s = B3.settings()
    raw = frappe.db.get_singles_dict(B.SETTINGS) or {}
    s["files_sync_minutes"] = min(5, max(1, cint(raw.get("files_sync_minutes") or 1)))
    return s


def _on(s):
    return bool(s["enabled"] and s["binlog_enabled"])


def _cache_get(k):
    v = frappe.cache.get_value(CACHE + k)
    return json.loads(v) if isinstance(v, str) and v[:1] in "{[" else v


def _cache_set(k, v, ttl=None):
    frappe.cache.set_value(CACHE + k, json.dumps(v) if isinstance(v, (dict, list)) else v, expires_in_sec=ttl)


def spool_dir():
    p = frappe.get_site_path("private", "paris_files_spool")          # private/, not private/files: never synced itself, never served
    os.makedirs(p, exist_ok=True)
    os.chmod(p, 0o700)
    return p


def site_dir():
    return os.path.abspath(frappe.get_site_path())


def rows(fields=None, filters=None):
    return frappe.get_all(FSEG, filters=filters, fields=fields or ["name", "seq", "object_name", "scanned_at", "first_mtime", "last_mtime", "file_count", "plain_sha256",
                                                                   "enc_size", "enc_sha256", "prev_chain", "chain", "t1_status", "t2_status", "creation"],
                          order_by="seq asc", limit_page_length=0)


def _alive_bases():
    out = {}
    for slot in (1, 2):
        for b in BL.alive(B3.bases(slot)):
            out[b["name"]] = b
    return sorted(out.values(), key=lambda b: b["at"])


def sync_since(now=None, s=None):
    """UTC seconds: files written since then are synced. It is when the files of the full backup that anchors the point-in-time window were taken (that backup holds
    everything older); a base made before H2 has no such time, then the oldest later one that has it. None = no full backup with a files time yet."""
    s = s or settings()
    bs = _alive_bases()
    keep = BL.protected_bases(bs, int(now or time.time()), s["binlog_keep_days"])
    anchor = next((b for b in bs if b["name"] in keep), None)
    if anchor and anchor.get("files_from"):
        return int(anchor["files_from"])
    later = [int(b["files_from"]) for b in bs if b.get("files_from") and (anchor is None or b["at"] >= anchor["at"])]
    return min(later) if later else None


def _write(doc):
    doc.flags.paris_backup_write = True
    doc.flags.ignore_permissions = True
    return doc


def _seal_and_record(site, entries, s, prev, tmp, now):
    tgz = os.path.join(tmp, "batch.tgz")
    man = FL.pack(site, entries, tgz)
    if not man:
        return None
    plain_sha = L.sha256_file(tgz)
    seq = (int(prev.seq) + 1) if prev else 1
    prev_chain = prev.chain if prev else FL.GENESIS
    chain = FL.chain_next(prev_chain, seq, plain_sha)
    obj = FL.object_name(frappe.local.site, seq)
    enc = os.path.join(spool_dir(), obj)
    enc_sha = L.seal_file(tgz, enc, B._recipients(s), FL.context(frappe.local.site, seq, prev_chain, chain, plain_sha, len(man)))
    doc = _write(frappe.get_doc({"doctype": FSEG, "seq": seq, "object_name": obj, "scanned_at": int(now), "first_mtime": min(m[2] for m in man) // NS,
                                 "last_mtime": -(-max(m[2] for m in man) // NS), "file_count": len(man), "plain_size": os.path.getsize(tgz), "plain_sha256": plain_sha,
                                 "enc_size": os.path.getsize(enc), "enc_sha256": enc_sha, "prev_chain": prev_chain, "chain": chain,
                                 "files": json.dumps(man, separators=(",", ":")), "t1_status": "Pending", "t2_status": "Pending" if B.has_second(s) else "Not used"}))
    doc.insert()
    frappe.db.commit()  # nosemgrep: the record exists before any upload, so a crash leaves a Pending row (late alert), never a silent hole
    os.remove(tgz)
    return doc


def _chunks(entries, limit=BATCH_BYTES):
    cur, size = [], 0
    for e in entries:
        if cur and size + e[1] > limit:
            yield cur
            cur, size = [], 0
        cur.append(e)
        size += e[1]
    if cur:
        yield cur


def sync(now=None, tg=None, force=False):
    """Every minute (it works every files_sync_minutes): seal and record the new files, upload what waits, prune hourly. Returns a summary dict (tests)."""
    s = settings()
    if not _on(s):
        return {"skipped": "off"}
    now = int(now or time.time())
    last = _cache_get("last_run")
    if not force and last and now - int(last) < 60 * s["files_sync_minutes"] - 5:
        return {"skipped": "interval"}
    lock = frappe.cache.make_key(CACHE + "lock")
    if not frappe.cache.set(lock, 1, nx=True, ex=600):
        return {"skipped": "running"}
    out = {"batch": [], "files": 0}
    tmp = tempfile.mkdtemp(prefix="paris-files-")
    os.chmod(tmp, 0o700)
    try:
        since = sync_since(now, s)
        if since is None:
            out["skipped"] = "no full backup with a files time yet"
        else:
            idx = FL.index_of(r.files for r in frappe.get_all(FSEG, filters={"last_mtime": [">=", since - 1]}, fields=["files"], limit_page_length=0))
            todo = FL.pending(FL.scan(site_dir()), idx, since * NS, time.time_ns())          # a file still being written (< 2 s old) waits for the next run
            prev = frappe.get_all(FSEG, fields=["name", "seq", "chain"], order_by="seq desc", limit_page_length=1)
            prev = prev[0] if prev else None
            for part in _chunks(todo):
                doc = _seal_and_record(site_dir(), part, s, prev, tmp, now)
                if doc is not None:
                    prev = doc
                    out["batch"].append(int(doc.seq))
                    out["files"] += cint(doc.file_count)
        tg = tg or B3.targets(s)
        B3._retry(s, tg, FSEG, spool_dir(), WHAT, KEY)
        frappe.db.commit()  # nosemgrep
        _cache_set("last_run", now)
        if not _cache_get("pruned_recently"):
            _cache_set("pruned_recently", 1, 3600)
            for slot in tg:
                if tg[slot] != "down":
                    prune(slot, tg[slot], now, s)
        return out
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback()
        frappe.log_error(title="PARIS file sync", message=B3.safe(exc, 500))
        B.alert(f"File sync for point-in-time recovery failed: {B3.safe(exc, 160)}", detail="files", dedupe="files_sync_failed")
        frappe.db.commit()  # nosemgrep
        out["error"] = B3.safe(exc, 200)
        return out
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        frappe.cache.delete(lock)


def prune(slot, t, now, s=None):
    s = s or settings()
    anchor = BL.anchor_base(BL.alive(B3.bases(slot)), now, s["binlog_keep_days"])
    have = [r for r in rows() if r[f"t{slot}_status"] == "Shipped"]
    gone = FL.prune_seqs(have, anchor.get("files_from") if anchor else None, now - s["binlog_keep_days"] * 86400)
    by = {int(r.seq): r for r in have}
    for q in gone:
        t.delete(by[q].object_name)
        frappe.db.set_value(FSEG, by[q].name, f"t{slot}_status", "Pruned", update_modified=False)
    if gone:
        B._finish(B._row("Prune", "Running", target_slot=slot), "Success", detail=json.dumps({"file_batches": gone[:200]})[:900])
    frappe.db.commit()  # nosemgrep
    return gone


def check(now=None, deep=False, tg=None):
    """Lateness (> 15 min, each location on its own), the chain, the job itself and (deep) batches missing or changed on a location."""
    s = settings()
    if not _on(s):
        return []
    now = int(now or time.time())
    problems = []
    rr = rows()
    for slot in (1, 2):
        pend = [r for r in rr if r[f"t{slot}_status"] in ("Pending", "Failed")]
        if pend and FL.is_late(cint(pend[0].scanned_at) or clock.to_ts(pend[0].creation), now):
            problems.append(f"files{slot}_late")
            B.alert(f"File sync to backup location {slot} is LATE by more than {FL.LATE_MINUTES} minutes (file batch {pend[0].seq} not there yet): a point-in-time "
                    "restore from there would miss the receipts in it.", dedupe=f"files{slot}_late")
    for p in FL.chain_problems(rr):
        problems.append("files_chain")
        B.alert("File sync chain problem: " + p, dedupe="files_chain:" + p[:40])
    if deep:
        last = _cache_get("last_run")
        if last is None or now - int(last) > FL.LATE_MINUTES * 60:
            problems.append("files_job_late")
            B.alert("The file sync for point-in-time recovery has not run for more than 15 minutes (scheduler stopped?).", dedupe="files_job_late")
        if sync_since(now, s) is None:
            problems.append("files_no_base")
            B.alert("No full backup records when its files were taken yet: new attachments are synced from the next full backup on.", dedupe="files_no_base")
        tg = tg or B3.targets(s)
        for slot, t in tg.items():
            try:
                if t == "down":
                    raise RuntimeError("not reachable")
                sizes = t.sizes()
                for r in rr:
                    if r[f"t{slot}_status"] == "Shipped" and cint(sizes.get(r.object_name, -1)) != cint(r.enc_size):
                        problems.append(f"files{slot}_missing")
                        B.alert(f"File batch {r.seq} is MISSING or changed on backup location {slot}.", detail=r.object_name, dedupe=f"files{slot}_missing:{r.seq}")
                        frappe.db.set_value(FSEG, r.name, {f"t{slot}_status": "Missing"}, update_modified=False)
            except Exception as exc:  # noqa: BLE001
                problems.append(f"files{slot}_unreadable")
                frappe.log_error(title="PARIS file sync check", message=B3.safe(exc))
                B.alert(f"Backup location {slot} cannot be read for the file sync check.", dedupe=f"files{slot}_unreadable")
        frappe.db.commit()  # nosemgrep
    return problems


def every_minute():
    """Scheduler (hooks.py, every minute)."""
    s = settings()
    if not _on(s):
        return
    sync()
    check()


# ------------------------------------------------------------------------------------------------------------------------------ restore
def restore_files(root, base, slot, tg, priv, tmp, limit_ts=None):
    """Write under `root` (a site folder: public/files, private/files) the newest synced version of every file written before `limit_ts` (UTC seconds, exclusive;
    None = every synced file) and since the files of the full backup `base` were taken. Each batch is fetched from `slot` (else the other location), checked against
    its owner-only record, opened with the drill key and its files checked one by one. Returns {"count", "rels", "batches", "problems"}."""
    out = {"count": 0, "rels": [], "batches": [], "problems": []}
    have = [r for r in frappe.get_all(FSEG, fields=["name", "seq", "object_name", "enc_sha256", "plain_sha256", "prev_chain", "chain", "files", "t1_status", "t2_status"],
                                      order_by="seq asc", limit_page_length=0)]
    since = base.get("files_from")
    want = FL.select(have, None if limit_ts is None else int(limit_ts) * NS, int(since) * NS if since else None)
    by_seq = {}
    for rel, (seq, m) in want.items():
        by_seq.setdefault(seq, {})[rel] = m
    rowof = {int(r.seq): r for r in have}
    for seq in sorted(by_seq):
        r = rowof[seq]
        done, probs = None, []
        for sl in [slot] + [x for x in tg if x != slot]:
            t = tg.get(sl)
            if t is None or t == "down" or r[f"t{sl}_status"] != "Shipped":
                probs.append(f"location {sl}: not there")
                continue
            enc, tgz = os.path.join(tmp, f"f{seq}-{sl}.enc"), os.path.join(tmp, f"f{seq}.tgz")
            try:
                t.get(r.object_name, enc)
                if L.sha256_file(enc) != r.enc_sha256:
                    raise L.IntegrityError("the stored batch does not match its recorded checksum")
                FL.open_batch(enc, tgz, priv, r)
                done = FL.extract(tgz, by_seq[seq], root)
                break
            except Exception as exc:  # noqa: BLE001
                probs.append(f"location {sl}: {B3.safe(exc, 120)}")
                B.alert(f"File batch {seq} is DAMAGED, changed or missing on backup location {sl} ({B3.safe(exc, 100)}).", detail=r.object_name,
                        dedupe=f"files_tampered{sl}:{seq}")
            finally:
                for p in (enc, tgz):
                    if os.path.exists(p):
                        os.remove(p)
        if done is None:
            out["problems"].append({"seq": seq, "problems": probs})
            continue
        out["batches"].append(seq)
        out["count"] += len(done)
        out["rels"].extend(done)
    out["rels"] = sorted(out["rels"])[:200]
    return out


def status_block():
    s = settings()
    rr = rows()
    out = {"sync_minutes": s["files_sync_minutes"], "since": sync_since(None, s)}
    for slot in (1, 2):
        sh = [r for r in rr if r[f"t{slot}_status"] == "Shipped"]
        out[f"location{slot}"] = {"last_batch": sh[-1].seq if sh else None, "waiting": len([r for r in rr if r[f"t{slot}_status"] in ("Pending", "Failed")])}
    out["chain_problems"] = FL.chain_problems(rr)[:5]
    out["last_run"] = _cache_get("last_run")
    return out
