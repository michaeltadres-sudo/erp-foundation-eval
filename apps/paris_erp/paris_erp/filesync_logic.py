"""H2 (D-112, Gemini risk 7): the pure part of the continuous file sync for point-in-time recovery. No Frappe import: tests/paris/test_h2_files.py runs it with
plain pytest.

WHY
A point-in-time restore (B3) replays the binary log of the database. Receipt photos and other attachments are FILES on disk: their File rows come back from the
binary log, their bytes do not. Without this sync, a restore to a minute after the last full backup has File rows that point at nothing.

WHAT IT DOES
- `scan` lists the regular files of the site's public/files and private/files folders (never a link, never private/backups or anything else);
- `pending` = files written since the full backup that anchors the restore window and not yet synced, except a file written in the last 2 seconds (it may still be
  being written; the next run takes it);
- a BATCH = a tar.gz of those files with a manifest (path, size, mtime in ns, SHA-256), sealed with the same owner key + drill key as the full backups
  (backup_logic.seal_file) and bound into its own hash chain: chain(n) = SHA-256(chain(n-1) | n | SHA-256 of the plain tar.gz). The kind ("files"), the sequence,
  the chain and the checksum are in the MAC-covered header, so a changed, swapped, renamed or forged batch, or a binary log segment presented as a batch, is refused;
- a restore to a moment T takes, for every path, the newest synced version written before T (strictly before, like the binary log replay) and after the base's
  files were taken, and writes it checked file by file; a path that leaves the files folders is never written;
- the files check after a restore: every File row of the restored database has its bytes (with the recorded size).
"""
import hashlib
import json
import os
import re
import stat
import sys
import tarfile
from urllib.parse import unquote

try:
    from paris_erp import backup_logic as L
except ImportError:          # a plain script next to backup_logic.py
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import backup_logic as L  # noqa: E402

GENESIS = "0" * 64
NS = 1_000_000_000
SETTLE_NS = 2 * NS          # a file younger than this may still be being written: it waits for the next run
ROOTS = (("public", "files"), ("private", "files"))
LATE_MINUTES = 15
CHUNK = 1 << 20


def safe_rel(rel):
    """True for a path inside public/files or private/files of a site ('private/files/a.jpg'): no absolute path, '..', '.', empty part, backslash or NUL."""
    if not isinstance(rel, str) or not rel or "\\" in rel or "\x00" in rel or rel.startswith("/"):
        return False
    parts = rel.split("/")
    return len(parts) >= 3 and tuple(parts[:2]) in ROOTS and all(p not in ("", ".", "..") for p in parts)


def rel_of_url(url):
    """A File row's file_url as a path under the site folder, as Frappe maps it ('/files/x' = public, '/private/files/x' = private); None for anything else."""
    if not isinstance(url, str):
        return None
    if url.startswith("/private/files/"):
        rel = "private/files/" + url[len("/private/files/"):]
    elif url.startswith("/files/"):
        rel = "public/files/" + url[len("/files/"):]
    else:
        return None
    return rel if safe_rel(rel) else None


def scan(site_dir):
    """[(rel, size, mtime_ns)] of the regular files under public/files and private/files, sorted by path. Links are never followed or listed."""
    out = []
    for top in ROOTS:
        base = os.path.join(site_dir, *top)
        if not os.path.isdir(base) or os.path.islink(base):
            continue
        for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
            dirnames[:] = [d for d in dirnames if not os.path.islink(os.path.join(dirpath, d))]
            for n in filenames:
                p = os.path.join(dirpath, n)
                try:
                    st = os.lstat(p)
                except OSError:
                    continue
                if not stat.S_ISREG(st.st_mode):
                    continue
                rel = os.path.relpath(p, site_dir).replace(os.sep, "/")
                if safe_rel(rel):
                    out.append((rel, int(st.st_size), int(st.st_mtime_ns)))
    return sorted(out)


def index_of(manifests):
    """The set of (rel, size, mtime_ns) already synced, from the manifests of the batch records."""
    return {(m[0], int(m[1]), int(m[2])) for man in manifests for m in (json.loads(man) if isinstance(man, str) else man or [])}


def pending(scanned, index, since_ns, now_ns, settle_ns=SETTLE_NS):
    """The files to sync now: written at or after `since_ns` (None = all), not already synced in this exact version, and not written in the last `settle_ns`."""
    return [(r, s, m) for r, s, m in scanned if (since_ns is None or m >= since_ns) and m <= now_ns - settle_ns and (r, s, m) not in index]


def pack(site_dir, entries, out_tgz):
    """Write the files `entries` [(rel, size, mtime_ns)] into one tar.gz; returns the manifest [[rel, size, mtime_ns, sha256]]. A file that changed or vanished since the
    scan is left out (the next run takes its new version). Each file is copied once, hashed while copied, so the tar holds exactly what the manifest says."""
    man = []
    tmpcopy = out_tgz + ".one"
    try:
        with tarfile.open(out_tgz, "w:gz", compresslevel=6) as t:
            for rel, size, mtime in entries:
                if not safe_rel(rel):
                    continue
                src = os.path.join(site_dir, *rel.split("/"))
                h, n = hashlib.sha256(), 0
                try:
                    fd = os.open(src, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
                except OSError:
                    continue
                with os.fdopen(fd, "rb") as fi:
                    st = os.fstat(fi.fileno())
                    if not stat.S_ISREG(st.st_mode) or st.st_size != size or st.st_mtime_ns != mtime:
                        continue
                    with open(tmpcopy, "wb") as fo:
                        for b in iter(lambda: fi.read(CHUNK), b""):
                            h.update(b)
                            fo.write(b)
                            n += len(b)
                if n != size:
                    continue
                info = tarfile.TarInfo(rel)
                info.size, info.mtime, info.mode = n, mtime // NS, 0o600
                with open(tmpcopy, "rb") as fh:
                    t.addfile(info, fh)
                man.append([rel, n, mtime, h.hexdigest()])
    finally:
        if os.path.exists(tmpcopy):
            os.remove(tmpcopy)
    return man


def chain_next(prev, seq, plain_sha):
    return hashlib.sha256(f"{prev}|{int(seq)}|{plain_sha}".encode()).hexdigest()


def context(site, seq, prev, chain, plain_sha, count):
    return json.dumps({"kind": "files", "site": site, "seq": int(seq), "prev": prev, "chain": chain, "plain_sha256": plain_sha, "count": int(count)},
                      sort_keys=True).encode()


def object_name(site, seq):
    """paris-files-<site>-<seq>.tgz.enc: never the name of a full backup (<name>.enc + <name>.json), so backup retention never takes a batch for one."""
    return f"paris-files-{re.sub(r'[^A-Za-z0-9._-]', '-', site)[:80]}-{int(seq):09d}.tgz.enc"


def open_batch(src, dst, priv, row=None):
    """Decrypt one batch (MAC first), check its header is a valid link of the files chain and, when the owner-only record `row` is given, equal to it, then the plain
    checksum. Nothing is left at `dst` on any failure. Returns the sealed context."""
    part = dst + ".part"
    try:
        ctx = L.open_file(src, part, priv)
        if ctx.get("kind") != "files" or chain_next(ctx.get("prev"), ctx.get("seq", -1), ctx.get("plain_sha256")) != ctx.get("chain"):
            raise L.IntegrityError("the batch header is not a valid link of the files chain")
        if row is not None and (int(row["seq"]) != ctx["seq"] or row["prev_chain"] != ctx["prev"] or row["chain"] != ctx["chain"]
                                or row["plain_sha256"] != ctx["plain_sha256"]):
            raise L.IntegrityError("the batch is not the one recorded (swapped, renamed or forged)")
        if L.sha256_file(part) != ctx["plain_sha256"]:
            raise L.IntegrityError("the opened batch does not match its checksum")
        os.replace(part, dst)
        return ctx
    finally:
        if os.path.exists(part):
            os.remove(part)


def _files(row):
    f = row["files"] if isinstance(row, dict) else row.files
    return json.loads(f) if isinstance(f, str) else (f or [])


def select(rows, limit_ns, since_ns=None):
    """{rel: (seq, entry)}: for every path, the newest synced version written strictly before `limit_ns` (None = every synced version: the last point) and at or after
    `since_ns` (the moment the base's files were taken: anything older is in the base itself). Unsafe paths are dropped."""
    out = {}
    for r in sorted(rows, key=lambda x: int(x["seq"])):
        for m in _files(r):
            rel, mt = m[0], int(m[2])
            if not safe_rel(rel) or (limit_ns is not None and mt >= limit_ns) or (since_ns is not None and mt < since_ns):
                continue
            cur = out.get(rel)
            if cur is None or (mt, int(r["seq"])) >= (int(cur[1][2]), cur[0]):
                out[rel] = (int(r["seq"]), m)
    return out


def extract(tgz, wanted, dest_root):
    """Write the members of `tgz` named in `wanted` {rel: [rel, size, mtime_ns, sha]} under `dest_root`, each checked (size, SHA-256) before it takes its place, with its
    recorded mtime. A member that is not wanted, not a regular file or not a safe path is skipped. A wrong checksum raises IntegrityError (that file is not written).
    Returns the paths written, sorted."""
    done = []
    root = os.path.realpath(dest_root)
    with tarfile.open(tgz, "r:gz") as t:
        for m in t.getmembers():
            want = wanted.get(m.name)
            if want is None or not safe_rel(m.name) or not m.isfile():
                continue
            dst = os.path.join(root, *m.name.split("/"))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            if not os.path.realpath(os.path.dirname(dst)).startswith(root + os.sep) or os.path.islink(dst):
                continue
            part, h, n = dst + ".h2-part", hashlib.sha256(), 0
            try:
                fi = t.extractfile(m)
                with open(part, "wb") as fo:
                    for b in iter(lambda: fi.read(CHUNK), b""):
                        h.update(b)
                        fo.write(b)
                        n += len(b)
                if n != int(want[1]) or h.hexdigest() != want[3]:
                    raise L.IntegrityError(f"{m.name}: the file in the batch does not match its manifest")
                os.chmod(part, 0o640)
                os.replace(part, dst)
                os.utime(dst, ns=(int(want[2]), int(want[2])))
                done.append(m.name)
            finally:
                if os.path.exists(part):
                    os.remove(part)
    return sorted(done)


def files_tar_rel(name, folder):
    """INT-H2: the path under the site folder ('public/files/x') of a member of Frappe's files tar for `folder` ('public' | 'private'), or None.
    Frappe 16.60.2 (frappe/utils/backups.py backup_files) runs `tar cf <out> ./<site>/<folder>/files` in the sites folder, so its names are './frontend/public/files/x'
    (an absolute sites path gives 'home/.../sites/frontend/public/files/x'). The path starts at the FIRST '<folder>/files' pair; '.' parts are dropped; a name with
    '..', an absolute name, a name without that pair, or one that is not a safe path of that folder gives None."""
    if not isinstance(name, str) or not name or name.startswith("/") or "\\" in name or "\x00" in name:
        return None
    parts = name.split("/")
    if ".." in parts:
        return None
    parts = [p for p in parts if p not in ("", ".")]
    for i in range(len(parts) - 1):
        if parts[i] == folder and parts[i + 1] == "files":
            rel = "/".join(parts[i:])
            return rel if safe_rel(rel) else None
    return None


def _safe_parent(top, parts):
    """H2-HARD (review RINT_17DEC): walk from <site>/<folder>/files down to a member's folder one part at a time, BEFORE anything is made: an existing part must be
    a real folder (not a link, not a file); a missing part is made with a single mkdir inside a folder already checked. False (nothing made past that point) when a
    part is a link or not a folder, so no folder is ever created through a link or outside the files folder."""
    cur = top
    for part in parts:
        if part in ("", ".", "..") or "/" in part or "\\" in part or "\x00" in part:
            return False
        cur = os.path.join(cur, part)
        try:
            st = os.lstat(cur)
        except FileNotFoundError:
            try:
                os.mkdir(cur)
            except FileExistsError:
                pass
            st = os.lstat(cur)
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
            return False
    return True


def extract_files_tar(tar_path, site_root, folder):
    """INT-H2: write the regular files of Frappe's files tar for `folder` under `site_root` at their own path (<site_root>/<folder>/files/...), never one folder down,
    never outside <site_root>/<folder>/files, never through a link (B3 wrote './frontend/public/files/x' to <site>/public/public/files/x: every file of the full backup
    was missing from a point-in-time restore). Returns the paths written, sorted."""
    if folder not in ("public", "private"):
        raise ValueError("folder must be public or private")
    root = os.path.realpath(site_root)
    top = os.path.join(root, folder, "files")
    os.makedirs(top, exist_ok=True)
    if os.path.islink(os.path.join(root, folder)) or os.path.islink(top):
        raise L.IntegrityError("the files folder of the restored site is a link")
    done = []
    with tarfile.open(tar_path) as t:
        for m in t.getmembers():
            rel = files_tar_rel(m.name, folder)
            if rel is None or not m.isfile():
                continue
            dst = os.path.join(root, *rel.split("/"))
            if not _safe_parent(top, rel.split("/")[2:-1]):
                continue
            rp, top_rp = os.path.realpath(os.path.dirname(dst)), os.path.realpath(top)
            if not (rp == top_rp or rp.startswith(top_rp + os.sep)) or os.path.islink(dst):
                continue
            part = dst + ".inth2-part"
            try:
                fi = t.extractfile(m)
                with open(part, "wb") as fo:
                    for b in iter(lambda: fi.read(CHUNK), b""):
                        fo.write(b)
                os.chmod(part, 0o640 if folder == "private" else 0o644)
                os.replace(part, dst)
                os.utime(dst, (int(m.mtime), int(m.mtime)))
                done.append(rel)
            finally:
                if os.path.exists(part):
                    os.remove(part)
    return sorted(done)


def missing(rows, root):
    """Names of the File rows [(name, file_url, file_size)] whose bytes are not under `root` (or have another size than recorded; size 0 = not recorded). Links to other
    sites and unsafe paths are not checked."""
    out = []
    for name, url, size in rows:
        rel = rel_of_url(url)
        if rel is None:
            continue
        cands = [rel] + ([unquote(rel)] if unquote(rel) != rel and safe_rel(unquote(rel)) else [])
        found = None
        for c in cands:
            p = os.path.join(root, *c.split("/"))
            if os.path.isfile(p) and not os.path.islink(p):
                found = p
                break
        if found is None or (int(size or 0) > 0 and os.path.getsize(found) != int(size)):
            out.append(name)
    return out


def verdict(missing_restore, missing_live):
    """('PASS'|'WARN'|'FAIL', lost): FAIL when the restore misses a file the live site has (or there is no live site to compare with), WARN when the only missing files
    are missing in the live site too (a live problem, alerted on its own)."""
    if not missing_restore:
        return "PASS", []
    if missing_live is None:
        return "FAIL", list(missing_restore)
    lost = [x for x in missing_restore if x not in set(missing_live)]
    return ("FAIL" if lost else "WARN"), (lost or list(missing_restore))


def chain_problems(rows):
    out, prev = [], None
    for r in sorted(rows, key=lambda x: int(x["seq"])):
        s = int(r["seq"])
        if chain_next(r["prev_chain"], s, r["plain_sha256"]) != r["chain"]:
            out.append(f"file batch {s}: its chain value does not recompute (changed record)")
        if prev is not None:
            ps = int(prev["seq"])
            if s != ps + 1:
                out.append(f"missing file batch {ps + 1}" + (f" to {s - 1}" if s - 1 > ps + 1 else ""))
            elif r["prev_chain"] != prev["chain"]:
                out.append(f"file batch {s} does not follow file batch {ps} in the chain")
        prev = r
    return out


def prune_seqs(rows, anchor_files_from, cutoff):
    """Batches that may leave a location: every file in them was written before the files of the full backup that anchors the restore window were taken (that backup
    holds them), and the batch is older than the window. No anchor with a files time: nothing goes."""
    if anchor_files_from is None:
        return []
    return [int(r["seq"]) for r in sorted(rows, key=lambda x: int(x["seq"])) if int(r["last_mtime"] or 0) < anchor_files_from and int(r["scanned_at"] or 0) < cutoff]


def is_late(created_ts, now, minutes=LATE_MINUTES):
    return created_ts is not None and now - created_ts > minutes * 60
