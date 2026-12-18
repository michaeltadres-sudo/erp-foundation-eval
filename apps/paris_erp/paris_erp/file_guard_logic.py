"""FDEL-FIX (D-124, Michael 18 Dec 2026): the pure part (no Frappe import; tests/paris/test_fdel_fix.py runs it with plain pytest).

A) Frappe 16.60.2 File.on_trash (the controller) queues the disk delete (`frappe.db.after_commit.add(self._delete_file_on_disk)`) BEFORE the doc_events
   on_trash hooks run, where every PARIS File guard refuses. Code that catches the refusal and then commits lost the bytes while the File row stayed
   (docs/reviews/FDEL_refused_delete_bytes.md). paris_erp.file_guard.PARISFile runs the PARIS guards FIRST, then Frappe's on_trash. This module holds:
   - the guards that always run first (REQUIRED_GUARDS), merged with any PARIS File on_trash hook found in the hooks (guard_order);
   - the exact source of Frappe 16.60.2 File.on_trash and its SHA-256: a changed controller (a Frappe upgrade) must be re-checked for FDEL.
C) The daily check of File rows whose bytes are missing on the live site (the H2 files-check logic, filesync_logic.missing), its once-a-day key, and the
   owner's restore of one missing file: never over an existing file, only bytes that match the File row (size, Frappe's MD5 content hash), only inside the
   site's files folders, never through a link.
"""
import hashlib
import os
import sys
import tempfile
import textwrap

try:
    from paris_erp import filesync_logic as FL
except ImportError:          # a plain script next to filesync_logic.py
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import filesync_logic as FL  # noqa: E402

# ------------------------------------------------------------------------------------------------------------------------------------- A: the guards
# The seven guards named by D-124, then the transfer-suggestion guard (also a File on_trash guard in hooks.py). They run before Frappe's on_trash even if a
# hooks.py edit drops one of them from doc_events (the doc_events stay too: they run again after the controller, as before).
NAMED_GUARDS = (
    "paris_erp.bank_rec.guard_file",
    "paris_erp.expenses.guard_file",
    "paris_erp.season_pack.guard_file",
    "paris_erp.shortage_claim.guard_file",
    "paris_erp.damaged.guard_file",
    "paris_erp.obligations.guard_file",
    "paris_erp.statements.guard_file",
)
REQUIRED_GUARDS = NAMED_GUARDS + ("paris_erp.transfer_suggest.guard_file",)
OVERRIDE_PATH = "paris_erp.file_guard.PARISFile"


def guard_order(hooked):
    """The PARIS guards PARISFile.on_trash runs before Frappe's: the File on_trash hooks of paris_erp in their hooks order, then any REQUIRED guard missing from
    them. Hooks of other apps are not run early (they keep their place after the controller)."""
    hooked = [hooked] if isinstance(hooked, str) else list(hooked or [])
    out = []
    for h in hooked + list(REQUIRED_GUARDS):
        if isinstance(h, str) and h.startswith("paris_erp.") and h not in out:
            out.append(h)
    return out


# The controller this fix was written and tested against: frappe v16.60.2 (tag commit 2df0425571ebbaed878eabc3edc5b7e7c3327ae0),
# frappe/core/doctype/file/file.py lines 286-293, as inspect.getsource returns it (tabs).
FRAPPE_VERSION = "16.60.2"
FRAPPE_ON_TRASH_SOURCE = (
    "\tdef on_trash(self):\n"
    "\t\tif self.is_home_folder or self.is_attachments_folder:\n"
    "\t\t\tfrappe.throw(_(\"Cannot delete Home and Attachments folders\"))\n"
    "\t\tself.validate_empty_folder()\n"
    "\t\tself.validate_protected_file()\n"
    "\t\tfrappe.db.after_commit.add(self._delete_file_on_disk)\n"
    "\t\tif not self.is_folder:\n"
    "\t\t\tself.add_comment_in_reference_doc(\"Attachment Removed\", self.file_name)\n"
)
FRAPPE_ON_TRASH_SHA256 = "27b214cd79b5f5367f773b631f18c0804eafa50979009545c35086c907420d55"
FRAPPE_ON_TRASH_SIGNATURE = "(self)"
QUEUE_LINE = "frappe.db.after_commit.add(self._delete_file_on_disk)"
UPGRADE_MESSAGE = ("Frappe's File.on_trash is not the one FDEL-FIX (D-124) was tested against (frappe {0}, sha256 {1}): re-check FDEL on this Frappe upgrade "
                   "(does the controller still queue the disk delete, do the PARIS guards still run before it, re-run tests/paris/fdel*_runtime_attacks.py), "
                   "then pin the new source in paris_erp/file_guard_logic.py").format(FRAPPE_VERSION, FRAPPE_ON_TRASH_SHA256)


def source_hash(source):
    """SHA-256 of a method's source, dedented (as inspect.getsource returns it, indentation removed)."""
    return hashlib.sha256(textwrap.dedent(source or "").encode("utf-8")).hexdigest()


def pinned_problems(source, signature):
    """[] when the live controller is the pinned one; else what differs (the upgrade message first)."""
    out = []
    if source_hash(source) != FRAPPE_ON_TRASH_SHA256:
        out.append("body: sha256 " + source_hash(source))
    if str(signature) != FRAPPE_ON_TRASH_SIGNATURE:
        out.append("signature: " + str(signature))
    return ([UPGRADE_MESSAGE] + out) if out else []


# ------------------------------------------------------------------------------------------------------------------------------------- C: the daily check
EVENT_FOUND = "files_missing_found"
EVENT_LIST = "files_missing_listed"
EVENT_RESTORED = "files_missing_restored"
EVENT_REFUSED = "files_missing_restore_refused"
LIST_CAP = 200


def site_files(rows):
    """The File rows [(name, file_url, file_size)] that are files of this site (/files/..., /private/files/...): links and folders are not checked."""
    return [r for r in rows if FL.rel_of_url(r[1]) is not None]


def missing_files(rows, root):
    """Names of the File rows whose bytes are not under the site folder `root` (or have another size than recorded): the H2 files check
    (filesync_logic.missing). It only reads (stat); it never writes, moves or deletes a file."""
    return FL.missing(site_files(rows), root)


def dedupe_key(day, names):
    """Once a day for one finding: the same missing files on the same day give the same key (no second audit row, no second alert); a different set
    the same day gives a new key."""
    h = hashlib.sha256("\n".join(sorted(set(names or []))).encode("utf-8")).hexdigest()[:16]
    return f"FDEL-C:{day}:{h}"


def alert_text(day, names, total_rows):
    shown = ", ".join(sorted(names)[:10]) + (" ..." if len(names) > 10 else "")
    return (f"{len(names)} file(s) of {total_rows} have their File row but NO bytes on the live site ({day}): {shown}. Nothing was changed. You can "
            "restore each one from the latest file batch / full backup (owner, with your code).")


# ------------------------------------------------------------------------------------------------------------------------------------- C: the owner's restore
class RestoreRefused(Exception):
    """A restore that must not happen: code = FILE_PRESENT | NOT_A_SITE_FILE | UNSAFE_PATH | MISMATCH."""

    def __init__(self, code, msg):
        super().__init__(f"[{code}] {msg}")
        self.code = code


def restore_gate(is_owner, auth_method, step_up_needed):
    """(ok, code): only the designated owner (Administrator before an owner is designated, D-033; never Administrator once one is, D-036), in his own cookie
    session with a fresh code (step-up), or the bench; never an API key, token, Basic or OAuth request, never a job."""
    if not is_owner:
        return False, "ACCESS_OWNER_ONLY"
    if auth_method == "bench":
        return True, None
    if auth_method != "cookie":
        return False, "ACCESS_OWNER_ONLY"
    if step_up_needed:
        return False, "STEP_UP_REQUIRED"
    return True, None


def md5_file(path):
    h = hashlib.md5(usedforsecurity=False)
    with open(path, "rb") as fh:
        for b in iter(lambda: fh.read(FL.CHUNK), b""):
            h.update(b)
    return h.hexdigest()


def matches(path, size, content_hash):
    """True when the candidate bytes are the File row's: the recorded size (0 = not recorded) and Frappe's MD5 content hash (empty = not recorded). A row
    with neither recorded is never restored blind."""
    if not path or not os.path.isfile(path) or os.path.islink(path):
        return False
    if not int(size or 0) and not content_hash:
        return False
    if int(size or 0) and os.path.getsize(path) != int(size):
        return False
    return not content_hash or md5_file(path) == content_hash


def target_of(root, rel):
    """The absolute path of `rel` under the site folder `root`, refused when it is not a safe path of public/files or private/files, or when any folder on
    the way is a link or leaves the files folder."""
    if not FL.safe_rel(rel):
        raise RestoreRefused("UNSAFE_PATH", f"{rel!r} is not a file of the site's files folders")
    root_rp = os.path.realpath(root)
    top = os.path.join(root_rp, *rel.split("/")[:2])
    dst = os.path.join(root_rp, *rel.split("/"))
    cur = root_rp
    for part in rel.split("/")[:-1]:
        cur = os.path.join(cur, part)
        if os.path.islink(cur):
            raise RestoreRefused("UNSAFE_PATH", f"{rel}: a folder on the way is a link")
    parent = os.path.realpath(os.path.dirname(dst))
    if not (parent == top or parent.startswith(top + os.sep)):
        raise RestoreRefused("UNSAFE_PATH", f"{rel}: leaves the files folder")
    return dst


def place_new(root, rel, src, size, content_hash, private=True):
    """Write the candidate `src` at `rel` under the site folder `root` ONLY when nothing is there: os.link of a verified copy, which fails when the name
    exists (a file, a link, anything), so an existing file is never overwritten, even one created a moment before. Returns {"rel", "size", "md5"}."""
    if not matches(src, size, content_hash):
        raise RestoreRefused("MISMATCH", f"{rel}: the backup copy is not the bytes of the File row (size / content hash)")
    dst = target_of(root, rel)
    if os.path.lexists(dst):
        raise RestoreRefused("FILE_PRESENT", f"{rel}: a file is there; an existing file is never overwritten")
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    target_of(root, rel)                       # again, after the folders were made
    fd, part = tempfile.mkstemp(prefix=".fdelfix-", dir=os.path.dirname(dst))
    try:
        with os.fdopen(fd, "wb") as fo, open(src, "rb") as fi:
            for b in iter(lambda: fi.read(FL.CHUNK), b""):
                fo.write(b)
            fo.flush()
            os.fsync(fo.fileno())
        os.chmod(part, 0o640 if private else 0o644)
        if not matches(part, size, content_hash):
            raise RestoreRefused("MISMATCH", f"{rel}: the copy changed while it was written")
        try:
            os.link(part, dst)                 # atomic, never replaces an existing name
        except FileExistsError:
            raise RestoreRefused("FILE_PRESENT", f"{rel}: a file appeared there; an existing file is never overwritten") from None
    finally:
        if os.path.exists(part):
            os.remove(part)
    return {"rel": rel, "size": os.path.getsize(dst), "md5": md5_file(dst)}


def from_batch(enc, row, priv, rel, entry, tmp):
    """One file out of a sealed file batch (H2): the batch is checked against its owner-only record and opened with the drill key
    (filesync_logic.open_batch), the file checked against the manifest (filesync_logic.extract). Returns its path under `tmp`, or None."""
    tgz = os.path.join(tmp, "batch.tgz")
    out = os.path.join(tmp, "batch_root")
    FL.open_batch(enc, tgz, priv, row)
    try:
        done = FL.extract(tgz, {rel: entry}, out)
    finally:
        if os.path.exists(tgz):
            os.remove(tgz)
    return os.path.join(out, *rel.split("/")) if rel in done else None


def from_files_tar(tar_path, folder, rel, tmp):
    """One file out of the files tar of a full backup (Frappe's './<site>/<folder>/files/...' names, filesync_logic.extract_files_tar). Returns its path
    under `tmp`, or None."""
    out = os.path.join(tmp, "full_" + folder)
    done = FL.extract_files_tar(tar_path, out, folder)
    return os.path.join(out, *rel.split("/")) if rel in done else None


def batch_entry(rows, rel):
    """(seq, manifest entry) of the newest synced version of `rel` in the file batch records, or None."""
    got = FL.select(rows, None).get(rel)
    return got


def extract_flat_tar(tar_path, ex):
    """FDEL-HARD (RINT_17DEC addendum): open a full backup's outer tar (flat '<part>__<name>' members) into the folder `ex`, writing ONLY regular files.
    Any member that is not a regular file (symlink, hard link, device, fifo, folder), any name that is not flat ('/', '..', '.', absolute), a repeated name
    or a path already present in `ex` (a file or a link) refuses the whole backup with RuntimeError before a byte is written; the caller then skips that
    source. Each file is created new (O_EXCL, never through a link). Returns {part: path}."""
    import tarfile

    with tarfile.open(tar_path) as tf:
        members = tf.getmembers()
        seen = set()
        for m in members:
            n = m.name
            if not n or n in (".", "..") or n.startswith(("/", "..")) or "/" in n or "\\" in n or "\x00" in n:
                raise RuntimeError("unexpected path in the backup")
            if not m.isreg():
                raise RuntimeError("unexpected member type in the backup (only regular files are allowed)")
            if n in seen:
                raise RuntimeError("repeated name in the backup")
            seen.add(n)
        os.makedirs(ex, exist_ok=True)
        if os.path.islink(ex) or not os.path.isdir(ex):
            raise RuntimeError("the backup folder is not a real folder")
        for m in members:
            if os.path.lexists(os.path.join(ex, m.name)):
                raise RuntimeError("the backup folder already holds " + m.name)
        out = {}
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        for m in members:
            dst = os.path.join(ex, m.name)
            src = tf.extractfile(m)
            fd = os.open(dst, flags, 0o600)
            with os.fdopen(fd, "wb") as f, src:
                while True:
                    chunk = src.read(1 << 20)
                    if not chunk:
                        break
                    f.write(chunk)
            out[m.name.split("__", 1)[0]] = dst
        return out
