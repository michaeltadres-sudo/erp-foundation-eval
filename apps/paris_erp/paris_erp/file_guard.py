"""FDEL-FIX (D-124, Michael 18 Dec 2026, options A + C). docs/reviews/FDEL_FIX_D124.md.

A) PARISFile (hooks.py override_doctype_class["File"]): its on_trash runs every PARIS File guard FIRST and only then Frappe's File.on_trash, which queues the
   disk delete (`frappe.db.after_commit.add(self._delete_file_on_disk)`). A refused delete therefore never queues the disk delete, whatever the caller does
   after the refusal (catch + commit, a rollback to a savepoint + commit, a job that returns, a parent delete that skips the parent's on_trash). The
   doc_events guards stay in hooks.py and run again after the controller, as before. No Frappe core file is changed; the pinned source of Frappe's
   on_trash (file_guard_logic) is checked by tests/paris/fdelfix_runtime_attacks.py on every run: a Frappe upgrade that changes it must be re-checked.
C) Every day (hooks.py scheduler) the File rows of the live site whose bytes are missing are listed (the H2 files check, filesync_logic.missing); a finding
   writes one owner-sensitivity audit row and queues one owner alert (a PARIS WhatsApp Message, Pending: nothing is sent until the sending service is
   decided) once a day for the same finding. Nothing on disk is touched by the check. The owner (with his code) lists the missing files and restores one
   from the latest file batch (H2) or full backup: only when nothing is at its path (never an overwrite), only bytes that match the File row, logged.
"""
import inspect
import json
import os
import shutil
import tarfile
import tempfile

import frappe
from frappe import _
from frappe.core.doctype.file.file import File
from frappe.utils import cint, cstr

from paris_erp import file_guard_logic as G
from paris_erp import filesync_logic as FL

PWA = "PARIS WhatsApp Message"


# ================================================================================================================================ A: the File controller
class PARISFile(File):
    def on_trash(self):
        run_paris_guards(self, "on_trash")          # first: a refusal raises here, before Frappe queues the disk delete
        super().on_trash()

    def _delete_file_on_disk(self):
        """GEM-1 G4 (proven by tests/paris/gem1_runtime_attacks.py): Frappe 16.60.2 decides by content_hash alone, so deleting a File row whose
        content_hash differs from (or is missing on) another row with the SAME file_url removed that other row's bytes (a protected file lost its
        bytes). While any other File row still points at this file_url, only the thumbnail is removed and the bytes stay; the last row deletes them
        as Frappe does. Runs after the commit (Frappe queues this bound method), so this row is already gone from the table."""
        if self.file_url and frappe.get_all("File", filters={"file_url": self.file_url, "name": ["!=", self.name]}, limit=1):
            self.delete_file_from_filesystem(only_thumbnail=True)
            return
        return super()._delete_file_on_disk()


def run_paris_guards(doc, method="on_trash"):
    for path in G.guard_order(frappe.get_doc_hooks().get("File", {}).get(method)):
        frappe.get_attr(path)(doc, method)


def controller_check():
    """The live Frappe File.on_trash against the pinned 16.60.2 source: [] when it is the same (tests and the owner's status read it)."""
    try:
        src = inspect.getsource(File.on_trash)
        sig = str(inspect.signature(File.on_trash))
    except (OSError, TypeError) as exc:
        return [G.UPGRADE_MESSAGE, "source not readable: " + cstr(exc)[:120]]
    return G.pinned_problems(src, sig)


# ================================================================================================================================ C: the daily check
def site_dir():
    return os.path.abspath(frappe.get_site_path())


def _rows():
    return [tuple(r) for r in frappe.db.sql("select name, file_url, file_size from `tabFile` where coalesce(is_folder, 0) = 0 and "
                                             "(file_url like %s or file_url like %s) order by name", ("/files/%", "/private/files/%"))]


def find_missing():
    rows = _rows()
    return G.missing_files(rows, site_dir()), len(rows)


def _audit(event, reason, details=None, outcome="allowed", rule=None, target=None):
    from paris_erp import audit_log

    return audit_log.log(event, "File", target, reason=cstr(reason)[:300], branch="(files)", sensitivity="owner", outcome=outcome, rule=rule or "FDEL-FIX",
                         details=details or {})


def _owner():
    from paris_erp.owner import owner_account

    o = owner_account()          # None (no designation), a user id, or settings_read.LOST (damaged settings: no account has that id)
    return o if o and frappe.db.exists("User", o) else None


def queue_owner_alert(text):
    """A PARIS WhatsApp Message for the owner, Pending (never sent here), and a desk notification."""
    owner = _owner()
    phone = ""
    if owner:
        phone = cstr(frappe.db.get_value("User", owner, "mobile_no") or frappe.db.get_value("User", owner, "phone") or "")
    m = frappe.get_doc({"doctype": PWA, "status": "Pending", "phone": phone or "(no phone on file)", "customer_name": cstr(owner or "Administrator"),
                        "message": ("PARIS files: " + cstr(text))[:1000]})
    m.flags.ignore_permissions = True
    m.flags.ignore_mandatory = True
    m.flags.ignore_links = True
    m.insert()
    if owner:
        try:
            n = frappe.get_doc({"doctype": "Notification Log", "for_user": owner, "type": "Alert", "subject": frappe.utils.escape_html(text)[:140],
                                "email_content": frappe.utils.escape_html(text)})
            n.flags.ignore_permissions = True
            n.insert()
        except Exception as exc:  # noqa: BLE001  (the queued WhatsApp row and the audit row are the alert; the desk notice is extra)
            frappe.log_error(title="paris_erp missing files notification", message=cstr(exc)[:300])
    return m.name


def daily_check(day=None):
    """The daily scheduled check: {"files", "missing", "names", "audit", "alert", "repeat"}. Reads only; once a day for the same finding."""
    from paris_erp import clock

    day = cstr(day or clock.today())
    names, total = find_missing()
    out = {"day": day, "files": total, "missing": len(names), "names": names[:G.LIST_CAP], "audit": None, "alert": None, "repeat": False}
    if not names:
        return out
    key = G.dedupe_key(day, names)
    if frappe.db.exists("PARIS Audit Log", {"event": G.EVENT_FOUND, "rule": key}):
        out["repeat"] = True
        return out
    text = G.alert_text(day, names, total)
    out["audit"] = _audit(G.EVENT_FOUND, text, details={"day": day, "count": len(names), "files": total, "names": names[:G.LIST_CAP]}, rule=key)
    out["alert"] = queue_owner_alert(text)
    return out


def scheduled():
    """hooks.py scheduler, daily."""
    try:
        daily_check()
        frappe.db.commit()  # nosemgrep: a scheduled job commits its own work
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback()
        frappe.log_error(title="paris_erp missing files check", message=cstr(exc)[:1000])


# ================================================================================================================================ C: the owner's list and restore
def _defer_refusal(event, reason, details, target=None):
    """GEM-1 G1: the record of a refused list / restore survives the refusal WITHOUT a commit inside the caller's transaction (a commit there would also
    commit whatever the caller wrote before; the runtime test proved it). audit_log.defer keeps the row for the end of the request (written after the
    rollback, in its own commit); outside a request a worker writes it. Same fields as _audit."""
    from paris_erp import audit_log

    audit_log.defer(event, "File", target, reason=cstr(reason)[:300], branch="(files)", details=details or {},
                    extra={"sensitivity": "owner", "outcome": "refused", "rule": "FDEL-FIX"})


def _gate(action, step_up):
    """Owner only (D-036: Administrator and a System Manager are refused once an owner is designated), in his own session; the restore also needs his fresh
    code. A refusal is an audit row that survives the refusal (deferred: GEM-1 G1)."""
    from paris_erp import audit_log, stepup
    from paris_erp.owner import is_owner

    user = frappe.session.user
    owner = bool(user and user != "Guest" and is_owner(user))
    auth = audit_log.auth_method()
    ok, code = G.restore_gate(owner, auth, bool(step_up and owner and auth == "cookie" and stepup.needed()))
    if ok:
        return
    try:
        _defer_refusal(G.EVENT_REFUSED, f"{action} refused for {user} ({code})", {"action": action, "code": code, "auth": auth})
    except Exception as exc:  # noqa: BLE001
        frappe.log_error(title="paris_erp missing files refusal", message=cstr(exc)[:500])
    if code == "STEP_UP_REQUIRED":
        frappe.throw(stepup.message(), frappe.PermissionError, title=_("PARIS files"))
    frappe.throw(_("[ACCESS_OWNER_ONLY] {0}: only the owner may do this.").format(action), frappe.PermissionError, title=_("PARIS files"))


@frappe.whitelist(methods=["POST"])
def missing_files():
    """The owner reads the File rows whose bytes are missing on the live site (a live check, nothing written to disk). POST: the read is an audit row,
    and Frappe commits a request's writes for POST only."""
    from paris_erp import backup as B

    _gate("Reading the missing files", step_up=False)
    B._require_reader()
    names, total = find_missing()
    rows = frappe.get_all("File", filters={"name": ["in", names[:G.LIST_CAP]]}, fields=["name", "file_name", "file_url", "file_size", "attached_to_doctype",
                                                                                         "attached_to_name", "is_private", "creation"],
                          limit_page_length=0) if names else []
    _audit(G.EVENT_LIST, f"missing files listed: {len(names)}", details={"count": len(names), "files": total})
    return {"files": total, "missing": len(names), "rows": rows}


def _drill_key():
    from frappe.utils.password import get_decrypted_password

    from paris_erp import backup as B
    from paris_erp import backup_logic as L

    return L.decode_key(get_decrypted_password(B.SETTINGS, B.SETTINGS, "drill_key", raise_exception=False) or "")


def _full_backup_parts(name, slot, tmp, priv):
    """A full backup, fetched from its location, checked against its owner-only record and opened: {part: path} (as binlog._base_parts)."""
    from paris_erp import backup as B
    from paris_erp import backup_logic as L

    s = B.settings()
    t = B.get_target(s) if slot == 1 else B.get_target2(s)
    enc = os.path.join(tmp, name + ".enc")
    t.get(name + ".enc", enc)
    if not L.trusted(B.success_rows(slot), name, L.sha256_file(enc)):
        raise RuntimeError("the full backup on the location does not match its recorded checksum")
    tar = os.path.join(tmp, "full.tar")
    L.open_file(enc, tar, priv, expect_name=name)
    os.remove(enc)
    ex = os.path.join(tmp, "full")
    os.makedirs(ex, exist_ok=True)
    with tarfile.open(tar) as tf:
        names = tf.getnames()
        if any(n.startswith(("/", "..")) or "/" in n for n in names):
            raise RuntimeError("unexpected path in the backup")
        tf.extractall(ex)  # nosemgrep: flat names only, checked above
    os.remove(tar)
    return {n.split("__", 1)[0]: os.path.join(ex, n) for n in names}


def _candidates(rel, tmp):
    """Copies of `rel` from the backups, newest first: the newest file batch that holds it (H2), then the newest full backups (both locations).
    Yields (path, source). Each source is checked (record, MAC, checksums) before a byte of it is used; a failing source is skipped."""
    from paris_erp import backup as B
    from paris_erp import binlog as B3
    from paris_erp import filesync

    try:
        priv = _drill_key()
    except Exception as exc:  # noqa: BLE001  (no drill key: no backup can be opened here)
        frappe.log_error(title="paris_erp restore missing file: no drill key", message=cstr(type(exc).__name__))
        return
    s = B.settings()
    slots = [1, 2] if B.has_second(s) else [1]
    try:
        tg = B3.targets(B3.settings())
    except Exception:  # noqa: BLE001
        tg = {}
    try:
        recs = frappe.get_all(filesync.FSEG, fields=["name", "seq", "object_name", "enc_sha256", "plain_sha256", "prev_chain", "chain", "files", "t1_status",
                                                     "t2_status"], order_by="seq asc", limit_page_length=0)
    except Exception:  # noqa: BLE001
        recs = []
    got = G.batch_entry(recs, rel) if recs else None
    if got:
        seq, entry = got
        row = next(r for r in recs if int(r.seq) == int(seq))
        for sl in slots:
            t = tg.get(sl)
            if t is None or t == "down" or row.get(f"t{sl}_status") != "Shipped":
                continue
            d = tempfile.mkdtemp(prefix="b", dir=tmp)
            try:
                from paris_erp import backup_logic as L

                enc = os.path.join(d, "batch.enc")
                t.get(row.object_name, enc)
                if L.sha256_file(enc) != row.enc_sha256:
                    raise RuntimeError("the stored batch does not match its recorded checksum")
                p = G.from_batch(enc, row, priv, rel, entry, d)
                if p:
                    yield p, f"file batch {seq} (location {sl})"
                    break
            except Exception as exc:  # noqa: BLE001
                frappe.log_error(title="paris_erp restore missing file: batch", message=cstr(exc)[:300])
    folder = rel.split("/")[0]
    for sl in slots:
        rows = []
        for r in B.success_rows(sl):
            try:
                det = json.loads(r.get("detail") or "{}")
            except ValueError:
                det = {}
            if not det.get("pruned") and r.get("backup_name"):
                rows.append(r["backup_name"])
        for name in sorted(rows, reverse=True)[:3]:
            d = tempfile.mkdtemp(prefix="f", dir=tmp)
            try:
                parts = _full_backup_parts(name, sl, d, priv)
                if folder in parts:
                    p = G.from_files_tar(parts[folder], folder, rel, d)
                    if p:
                        yield p, f"full backup {name} (location {sl})"
            except Exception as exc:  # noqa: BLE001
                frappe.log_error(title="paris_erp restore missing file: full backup", message=cstr(exc)[:300])
            finally:
                shutil.rmtree(d, ignore_errors=True)


@frappe.whitelist(methods=["POST"])
def restore_missing_file(file_name, reason=None):
    """The owner (with his code) restores the bytes of ONE File row whose bytes are missing on the live site, from the latest file batch / full backup.
    Never over an existing file; only bytes that match the File row; logged (refusals too)."""
    from paris_erp import backup as B

    action = "Restoring a missing file"
    _gate(action, step_up=True)
    B._require_reader()
    row = frappe.db.get_value("File", cstr(file_name), ["name", "file_url", "file_size", "content_hash", "is_private", "is_folder"], as_dict=True)

    def refuse(code, msg, exc=frappe.ValidationError):
        _defer_refusal(G.EVENT_REFUSED, f"{action}: {msg}", {"file": cstr(file_name), "code": code, "reason": cstr(reason)[:300]}, target=row.name if row else None)
        frappe.throw(_("[{0}] {1}").format(code, msg), exc, title=_("PARIS files"))

    if not row or cint(row.is_folder):
        refuse("FILE_UNKNOWN", _("No such file."))
    rel = FL.rel_of_url(row.file_url)
    if rel is None:
        refuse("NOT_A_SITE_FILE", _("This file is not stored on this site."))
    if os.path.lexists(os.path.join(site_dir(), *rel.split("/"))):
        refuse("FILE_PRESENT", _("A file is at its place: an existing file is never overwritten."))
    tmp = tempfile.mkdtemp(prefix="paris-fdelfix-")
    os.chmod(tmp, 0o700)
    try:
        tried = []
        for path, source in _candidates(rel, tmp):
            try:
                done = G.place_new(site_dir(), rel, path, row.file_size, row.content_hash, private=bool(cint(row.is_private)))
            except G.RestoreRefused as exc:
                tried.append(f"{source}: {exc.code}")
                if exc.code in ("FILE_PRESENT", "UNSAFE_PATH"):
                    refuse(exc.code, cstr(exc))
                continue
            _audit(G.EVENT_RESTORED, f"{action}: {row.name} from {source}", details={"file": row.name, "rel": rel, "source": source, "size": done["size"],
                                                                                    "md5": done["md5"], "reason": cstr(reason)[:300]}, target=row.name)
            return {"restored": True, "file": row.name, "source": source, "size": done["size"]}
        refuse("NO_BACKUP_COPY", _("No backup holds the bytes of this file ({0}).").format("; ".join(tried) or _("not in any file batch or full backup")))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
