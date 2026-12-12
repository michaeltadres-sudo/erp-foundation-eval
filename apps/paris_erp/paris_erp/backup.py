"""D-087 (B1): the daily encrypted backup in the owner's hands.

WHAT RUNS: `scheduled` (every 15 minutes, hooks.py) does three small things: runs the backup once a day at or after the owner's time; runs the restore drill when the last one
is older than 30 days; checks that everything is on time and alerts if not. The heavy work goes to the long queue (`run_backup`, `run_drill`).

A BACKUP = database dump + public files + private files + the site config with every secret replaced by "<redacted>" + metrics.json (counts / GL / stock readings for the drill),
packed in one tar, encrypted by backup_logic.seal_file for TWO public keys: the owner's (he alone holds the private key, never stored here) and the site's drill key (so the
monthly drill can open the latest backup without the owner), checksummed (SHA-256 of the encrypted file, stored in a manifest next to it and in the PARIS Backup Run row) and put
on the storage target. The plain files exist only in a private temporary folder and are deleted in a `finally`.
The drill key opens backups only for the restore drill; it lives encrypted in the site's own password store (`__Auth`), never in the repo and never next to a backup on the target.
Someone who steals the Drive account gets sealed files and no key; someone who owns the server already has the live data (honest limit, as D-066).

STORAGE TARGET (adapter: put / get / delete / names): Local (a folder; tests and the first weeks) and Google Drive of the owner (service account JSON; refused until the bench-only
site config key paris_backup_drive_approved is 1 = Michael approved connecting a real Drive).

WHO: settings and download need the capability BKP-SETTINGS / BKP-DOWNLOAD (D-097: read through capabilities.has_capability, so the owner can grant or block per person later;
today only the owner, with his step-up). Anybody else is refused, the refusal is logged (backup_alert, owner sensitivity) and queued to the owner on WhatsApp. A System Manager
cannot save the settings on the desk either (guard_settings), and a stopped / missing Scheduled Job Type for `scheduled` is found by the late check and alerted.
"""
import json
import os
import re
import secrets
import shutil
import subprocess
import tarfile
import tempfile
import time

import frappe
from frappe import _
from frappe.utils import cint, cstr

from paris_erp import audit_log, backup_logic as L, clock

SETTINGS, RUN = "PARIS Backup Settings", "PARIS Backup Run"
JOB = "paris_erp.backup.scheduled"
NAME_RE = re.compile(r"^paris-[A-Za-z0-9._-]{1,80}-(\d{8})-(\d{6})$")
METRIC_DOCTYPES = ("Item", "Customer", "Supplier", "Sales Invoice", "Purchase Invoice", "GL Entry", "Stock Ledger Entry", "User")
EDITABLE = ("enabled", "run_time", "keep_daily", "keep_weekly", "keep_monthly", "target_type", "target_path", "drive_folder_id", "owner_public_key", "drill_enabled")


# ------------------------------------------------------------------------------------------------------------------------------ settings, access
def settings():
    s = frappe.db.get_singles_dict(SETTINGS) or {}          # raw read: a Property Setter / permission cannot change what the job does
    return {"enabled": cint(s.get("enabled")), "run_time": cstr(s.get("run_time") or "02:00"), "keep_daily": cint(s.get("keep_daily") or 14), "keep_weekly": cint(s.get("keep_weekly") or 8),
            "keep_monthly": cint(s.get("keep_monthly") or 12), "target_type": cstr(s.get("target_type") or "Local"), "target_path": cstr(s.get("target_path") or ""),
            "drive_folder_id": cstr(s.get("drive_folder_id") or ""), "owner_public_key": cstr(s.get("owner_public_key") or ""), "drill_enabled": cint(s.get("drill_enabled")),
            "drill_public_key": cstr(s.get("drill_public_key") or ""), "last_attempt_date": s.get("last_attempt_date")}


def _reader(user=None):
    """D-097 (RB1 M4): the designated owner (and Administrator held by him) as before, plus anyone the owner granted a BKP-* capability (read through the one check, capabilities.has_capability)."""
    from paris_erp.capabilities import has_capability
    from paris_erp.owner import is_owner

    user = user or frappe.session.user
    if user == "Administrator" or is_owner(user):
        return True
    try:
        return any(has_capability(user, c, {"doctype": SETTINGS}) for c in ("BKP-VIEW", "BKP-SETTINGS", "BKP-DOWNLOAD"))
    except Exception:  # noqa: BLE001
        return False


def _require_reader():
    """Second check after the capability: the same reader rule the doctype hooks use (Frappe's role check has nothing to say: the doctype has no role permissions)."""
    if not _reader():
        frappe.throw(_("[ACCESS_OWNER_ONLY] Not permitted."), frappe.PermissionError)


def query_conditions(user=None, doctype=None):
    return "" if _reader(user) else "1=0"


def has_permission(doc, ptype=None, user=None, **kwargs):
    return bool(_reader(user))


def _row(kind, status, backup_name=None, **kw):
    d = frappe.get_doc({"doctype": RUN, "kind": kind, "status": status, "backup_name": backup_name, **kw})
    d.flags.paris_backup_write = True
    d.flags.ignore_permissions = True
    d.insert()
    return d


def _finish(doc, status, **kw):
    doc.flags.paris_backup_write = True
    doc.flags.ignore_permissions = True
    doc.update(dict(kw, status=status, finished_at=frappe.utils.now_datetime()))
    doc.save()
    return doc


def _audit(event, reason, details=None, outcome="allowed"):
    audit_log.log(event, SETTINGS, SETTINGS, reason=reason[:300], branch="(backup)", sensitivity="owner", outcome=outcome, rule="B1-BACKUP",
                  route="bench" if not getattr(frappe.local, "request", None) else audit_log.route(), details=details or {})


def alert(subject, detail=None, dedupe=None, audit=True):
    """The owner's alert: a desk notification, a queued WhatsApp message (PARIS WhatsApp Message, Pending, like every WhatsApp message until the sending service is decided),
    a PARIS Backup Run row (kind Alert) and an owner-sensitivity audit row. `dedupe`: the same key is sent once a day."""
    from paris_erp.owner import owner_account

    if dedupe:
        key = f"paris_backup_alert:{dedupe}:{clock.today()}"
        if frappe.cache.get_value(key):
            return False
        frappe.cache.set_value(key, 1, expires_in_sec=86400)
    owner = owner_account()
    try:
        _row("Alert", "Success", detail=cstr(subject)[:600])
    except Exception as exc:  # noqa: BLE001
        frappe.log_error(title="paris_erp backup alert row", message=cstr(exc)[:300])
    if audit:
        try:
            _audit("backup_alert", subject, details={"detail": cstr(detail)[:300]})
        except Exception as exc:  # noqa: BLE001
            frappe.log_error(title="paris_erp backup alert audit", message=cstr(exc)[:300])
    if owner and owner != "UNRESOLVED":
        try:
            n = frappe.get_doc({"doctype": "Notification Log", "for_user": owner, "type": "Alert", "subject": frappe.utils.escape_html(subject)[:140],
                                "email_content": frappe.utils.escape_html(subject)})
            n.flags.ignore_permissions = True
            n.insert()
        except Exception as exc:  # noqa: BLE001
            frappe.log_error(title="paris_erp backup notification", message=cstr(exc)[:300])
    queue_whatsapp(subject)
    return True


def queue_whatsapp(text):
    """A PARIS WhatsApp Message row, Pending (nothing is sent until the sending service is decided)."""
    from paris_erp.owner import owner_account

    owner = owner_account()
    try:
        phone = ""
        if owner and owner != "UNRESOLVED":
            phone = cstr(frappe.db.get_value("User", owner, "mobile_no") or frappe.db.get_value("User", owner, "phone") or "")
        m = frappe.get_doc({"doctype": "PARIS WhatsApp Message", "status": "Pending", "phone": phone or "(no phone on file)", "customer_name": cstr(owner), "message": ("PARIS backup: " + cstr(text))[:1000]})
        m.flags.ignore_permissions = True
        m.flags.ignore_mandatory = True
        m.flags.ignore_links = True
        m.insert()
    except Exception as exc:  # noqa: BLE001  (the off-box channel does not exist yet: the queued row is what it will send)
        frappe.log_error(title="paris_erp backup message", message=cstr(exc)[:300])


def _refuse(action, why):
    """A refused attempt: logged, alerted to the owner, committed (the refusal itself rolls the request back), then raised."""
    user = frappe.session.user
    try:
        _audit("backup_alert", f"{action} refused for {user}", details={"why": why}, outcome="refused")      # every attempt is a row
    except Exception as exc:  # noqa: BLE001
        frappe.log_error(title="paris_erp backup refusal audit", message=cstr(exc)[:300])
    alert(f"{action} refused for {user}: {why}", detail=action, dedupe=f"refused:{user}:{action}", audit=False)       # one message a day per person and action
    frappe.db.commit()  # nosemgrep: the record of a refused attempt must survive the refusal
    frappe.throw(_("[ACCESS_OWNER_ONLY] {0}: only the owner (with his code) may do this.").format(action), frappe.PermissionError)


def _need(capability, action):
    from paris_erp.capabilities import has_capability

    if not has_capability(frappe.session.user, capability, {"doctype": SETTINGS}):
        _refuse(action, capability)


def guard_settings(doc):
    """validate of PARIS Backup Settings: only save_settings / the bench (flag) may write it. A desk or REST save by anybody (a System Manager included) is refused and alerted."""
    if doc.flags.get("paris_backup_write") or frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch:
        return
    _refuse("Change of the backup settings", "not through the owner's settings call")


@frappe.whitelist(methods=["POST"])
def save_settings(**values):
    """The owner (capability BKP-SETTINGS, step-up) changes the backup settings. Every change is a logged row; switching the job off or shortening the retention also alerts."""
    _need("BKP-SETTINGS", "Change of the backup settings")          # first: a refused attempt is logged and alerted before the plain permission error
    _require_reader()
    return apply_settings(values, frappe.session.user)


def apply_settings(values, by):
    before = settings()
    doc = frappe.get_doc(SETTINGS)
    clean = {}
    for k, v in values.items():
        if k not in EDITABLE:
            continue
        if k in ("keep_daily", "keep_weekly", "keep_monthly"):
            v = cint(v)
            if v < 1 and k == "keep_daily" or v < 0 or v > 3650:
                frappe.throw(_("[BACKUP_SETTING] {0} is out of range.").format(k), frappe.ValidationError)
        elif k == "run_time":
            if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", cstr(v)):
                frappe.throw(_("[BACKUP_SETTING] The time is HH:MM."), frappe.ValidationError)
        elif k == "owner_public_key":
            try:
                L.decode_key(cstr(v))
            except Exception:  # noqa: BLE001
                frappe.throw(_("[BACKUP_SETTING] The owner public key is not valid."), frappe.ValidationError)
        elif k == "target_type" and v not in ("Local", "Google Drive"):
            frappe.throw(_("[BACKUP_SETTING] Unknown storage target."), frappe.ValidationError)
        clean[k] = v
    doc.flags.paris_backup_write = True
    doc.flags.ignore_permissions = True
    doc.update(clean)
    if cint(doc.get("drill_enabled")) and not cstr(doc.get("drill_public_key")):
        priv, pub = L.generate_keypair()
        from frappe.utils.password import set_encrypted_password

        set_encrypted_password(SETTINGS, SETTINGS, L.encode_key(priv), "drill_key")
        doc.drill_public_key = L.encode_key(pub)
    doc.last_changed_by = by
    doc.save()
    changed = {k: [before.get(k), clean[k]] for k in clean if cstr(before.get(k)) != cstr(clean[k])}
    shown = {k: (["(key)", "(key)"] if k == "owner_public_key" else v) for k, v in changed.items()}
    if changed:
        _audit("limit_change", "backup settings changed", details={"control": "backup settings", "changed": shown})
        shrinks = any(k.startswith("keep_") and cint(v[1]) < cint(v[0]) for k, v in changed.items())
        if ("enabled" in changed and not cint(clean["enabled"])) or shrinks or "target_type" in changed or "owner_public_key" in changed:
            alert(f"Backup settings changed by {by}: " + ", ".join(sorted(shown)), detail=json.dumps(shown)[:300])
    return {"changed": sorted(shown)}


# ------------------------------------------------------------------------------------------------------------------------------ storage adapters
class LocalTarget:
    """A folder. put/get/delete/names/size of objects by name."""
    kind = "Local"

    def __init__(self, path):
        self.path = path
        os.makedirs(path, exist_ok=True)

    def _p(self, name):
        if os.path.basename(name) != name or name.startswith("."):
            raise ValueError("bad object name")
        return os.path.join(self.path, name)

    def put(self, src, name):
        shutil.copyfile(src, self._p(name) + ".tmp")
        os.replace(self._p(name) + ".tmp", self._p(name))
        return name

    def get(self, name, dest):
        shutil.copyfile(self._p(name), dest)

    def delete(self, name):
        if os.path.exists(self._p(name)):
            os.remove(self._p(name))

    def names(self):
        return sorted(n for n in os.listdir(self.path) if not n.endswith(".tmp"))

    def size(self, name):
        return os.path.getsize(self._p(name))


class DriveTarget:
    """Google Drive of the owner through a service account (its JSON key is kept encrypted in the password store, set from the bench). Refused until Michael approves a real Drive
    (site config paris_backup_drive_approved = 1). The Drive client libraries are the ones Frappe already installs; no new paid service."""
    kind = "Google Drive"

    def __init__(self, folder_id):
        if not cint(frappe.conf.get("paris_backup_drive_approved")):
            frappe.throw(_("[BACKUP_TARGET] Connecting a real Google Drive needs Michael's approval (paris_backup_drive_approved)."), frappe.ValidationError)
        from frappe.utils.password import get_decrypted_password

        info = json.loads(get_decrypted_password(SETTINGS, SETTINGS, "drive_credentials"))
        from google.oauth2 import service_account
        from googleapiclient.discovery import build

        creds = service_account.Credentials.from_service_account_info(info, scopes=["https://www.googleapis.com/auth/drive.file"])
        self.svc, self.folder = build("drive", "v3", credentials=creds, cache_discovery=False), folder_id

    def _find(self, name):
        r = self.svc.files().list(q=f"name='{name}' and '{self.folder}' in parents and trashed=false", fields="files(id,size)").execute().get("files", [])
        return r[0] if r else None

    def put(self, src, name):
        from googleapiclient.http import MediaFileUpload

        self.svc.files().create(body={"name": name, "parents": [self.folder]}, media_body=MediaFileUpload(src, resumable=True), fields="id").execute()
        return name

    def get(self, name, dest):
        from googleapiclient.http import MediaIoBaseDownload

        f = self._find(name)
        if not f:
            raise FileNotFoundError("not on the Drive folder")
        with open(dest, "wb") as fh:
            dl = MediaIoBaseDownload(fh, self.svc.files().get_media(fileId=f["id"]))
            done = False
            while not done:
                _s, done = dl.next_chunk()

    def delete(self, name):
        f = self._find(name)
        if f:
            self.svc.files().delete(fileId=f["id"]).execute()

    def names(self):
        out, tok = [], None
        while True:
            r = self.svc.files().list(q=f"'{self.folder}' in parents and trashed=false", fields="nextPageToken,files(name)", pageToken=tok).execute()
            out += [x["name"] for x in r.get("files", [])]
            tok = r.get("nextPageToken")
            if not tok:
                return sorted(out)

    def size(self, name):
        return cint((self._find(name) or {}).get("size"))


def get_target(s=None):
    s = s or settings()
    if s["target_type"] == "Google Drive":
        return DriveTarget(s["drive_folder_id"])
    return LocalTarget(s["target_path"] or frappe.get_site_path("private", "paris_backup_target"))


# ------------------------------------------------------------------------------------------------------------------------------ the backup
def metrics():
    m = {"doc_counts": {dt: cint(frappe.db.count(dt)) for dt in METRIC_DOCTYPES}}
    m["gl_balance"] = float(frappe.db.sql("select coalesce(sum(debit - credit), 0) from `tabGL Entry` where is_cancelled = 0")[0][0] or 0)
    m["stock_balance"] = float(frappe.db.sql("select coalesce(sum(stock_value_difference), 0) from `tabStock Ledger Entry` where is_cancelled = 0")[0][0] or 0)
    return m


def _site_config_redacted():
    try:
        with open(frappe.get_site_path("site_config.json")) as fh:
            return L.redact_config(json.load(fh))
    except Exception:  # noqa: BLE001
        return {}


def _dump(tmp):
    """Frappe's own backup (database + public + private files) into `tmp`; returns {part: path}. The config copy Frappe makes is deleted and replaced by the redacted one."""
    from frappe.utils.backups import new_backup

    p = {k: os.path.join(tmp, v) for k, v in (("db", "db.sql.gz"), ("public", "public-files.tar"), ("private", "private-files.tar"), ("config", "frappe-conf.json"))}
    new_backup(ignore_files=False, backup_path_db=p["db"], backup_path_files=p["public"], backup_path_private_files=p["private"], backup_path_conf=p["config"], force=True, verbose=False)
    with open(p["config"], "w") as fh:
        json.dump(_site_config_redacted(), fh, indent=1, sort_keys=True)
    return {k: v for k, v in p.items() if os.path.exists(v)}


def _secrets_file(tmp):
    """F3: the site's encryption_key goes INSIDE the sealed tar (only the owner's key or the drill key opens it), so a restored site can decrypt its stored secrets and 2FA seeds."""
    try:
        with open(frappe.get_site_path("site_config.json")) as fh:
            conf = json.load(fh)
    except Exception:  # noqa: BLE001
        conf = {}
    conf = {**conf, "encryption_key": conf.get("encryption_key") or frappe.conf.get("encryption_key")}
    path = os.path.join(tmp, "secrets.json")
    with open(path, "w") as fh:
        fh.write(L.secrets_text(conf))
    os.chmod(path, 0o600)
    return path


def _recipients(s):
    keys = []
    if not s["owner_public_key"]:
        raise RuntimeError("no owner public key is set: nobody could open the backup")
    keys.append(L.decode_key(s["owner_public_key"]))
    if s["drill_enabled"] and s["drill_public_key"]:
        keys.append(L.decode_key(s["drill_public_key"]))
    return keys


def run_backup(dump=None, target=None):
    """Create, encrypt, upload and verify one backup; prune; alert on failure. `dump` / `target` are injectable for tests. Returns the Run row name or None."""
    s = settings()
    stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
    name = f"paris-{re.sub(r'[^A-Za-z0-9._-]', '-', frappe.local.site)[:80]}-{stamp}"
    run = _row("Backup", "Running", name)
    frappe.db.commit()  # nosemgrep: the Running row must survive a crash, so a stuck backup is seen as late
    tmp = tempfile.mkdtemp(prefix="paris-bk-")
    os.chmod(tmp, 0o700)
    try:
        keys = _recipients(s)
        target = target or get_target(s)
        before = metrics()
        parts = (dump or _dump)(tmp)
        after = metrics()
        mfile = os.path.join(tmp, "metrics.json")
        with open(mfile, "w") as fh:
            json.dump({"before": before, "after": after}, fh)
        parts["metrics"] = mfile
        parts["secrets"] = _secrets_file(tmp)
        tar = os.path.join(tmp, name + ".tar")
        with tarfile.open(tar, "w") as t:
            for part, path in sorted(parts.items()):
                t.add(path, arcname=f"{part}__{os.path.basename(path)}")
        enc = os.path.join(tmp, name + ".enc")
        created = cstr(frappe.utils.now_datetime())
        sha = L.seal_file(tar, enc, keys, L.context(name, created))          # F1: the name and time are inside the MAC-covered header
        size = os.path.getsize(enc)
        man = L.manifest(name, created, size, sha, list(parts), frappe.local.site)
        mpath = os.path.join(tmp, name + ".json")
        with open(mpath, "w") as fh:
            fh.write(man)
        target.put(enc, name + ".enc")
        target.put(mpath, name + ".json")
        # verify what arrived: the size, and for a local folder the checksum as well
        if target.size(name + ".enc") != size:
            raise RuntimeError("the uploaded file has a different size")
        chk = os.path.join(tmp, "check.enc")
        target.get(name + ".enc", chk)
        if L.sha256_file(chk) != sha:
            raise RuntimeError("the uploaded file does not match its checksum")
        _finish(run, "Success", size=size, sha256=sha, target=target.kind, detail=json.dumps({"parts": sorted(parts)}))
        queue_whatsapp(f"backup OK {name} sha256 {sha} (keep this line: it is the only copy of the checksum that is not on the storage target)")
        frappe.db.set_single_value(SETTINGS, "last_attempt_date", clock.today())
        frappe.db.commit()  # nosemgrep: a finished backup is recorded at once
        prune(target)
        return run.name
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback()
        run = frappe.get_doc(RUN, run.name)
        _finish(run, "Failed", error=cstr(exc)[:500])
        frappe.db.set_single_value(SETTINGS, "last_attempt_date", clock.today())
        alert(f"Backup {name} FAILED: {cstr(exc)[:200]}", detail=name)
        frappe.db.commit()  # nosemgrep
        return None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def backups(target):
    """[(name, datetime)] of the complete backups on the target (both objects present), from the names."""
    have = set(target.names())
    out = []
    for n in sorted(have):
        if n.endswith(".enc") and n[:-4] + ".json" in have:
            m = NAME_RE.match(n[:-4])
            if m and L.name_belongs(n[:-4], frappe.local.site):
                out.append((n[:-4], frappe.utils.get_datetime(f"{m.group(1)[:4]}-{m.group(1)[4:6]}-{m.group(1)[6:]} {m.group(2)[:2]}:{m.group(2)[2:4]}:{m.group(2)[4:]}")))
    return out


def success_rows():
    """The owner-only record of what was really written: name and SHA-256 of every successful backup (the copy an attacker on the storage target cannot change)."""
    return frappe.get_all(RUN, filters={"kind": "Backup", "status": "Success"}, fields=["backup_name", "sha256", "size"], limit_page_length=0)


def prune(target=None):
    s = settings()
    target = target or get_target(s)
    items = backups(target)
    gone = L.to_prune(items, s["keep_daily"], s["keep_weekly"], s["keep_monthly"])
    for n in gone:
        target.delete(n + ".enc")
        target.delete(n + ".json")
    if gone:
        _finish(_row("Prune", "Running"), "Success", detail=json.dumps(gone)[:900])
    return gone


# ------------------------------------------------------------------------------------------------------------------------------ restore drill
class BenchDrillRunner:
    """The real drill: a throwaway site made with `bench new-site`, the backup restored into it, the checks run INSIDE it, the site dropped at the end (always). Needs the database
    admin login in the bench-only site config (paris_backup_drill_db_root_user / paris_backup_drill_db_root_password); without it the drill reports FAIL (not run) and alerts."""

    def __init__(self):
        self.user = cstr(frappe.conf.get("paris_backup_drill_db_root_user") or "root")
        self.pw = cstr(frappe.conf.get("paris_backup_drill_db_root_password") or "")
        self.bench = frappe.utils.get_bench_path()
        self.site = f"paris-drill-{secrets.token_hex(3)}.localhost"

    def _bench(self, *args, timeout=3600):
        r = subprocess.run(["bench", *args], cwd=self.bench, capture_output=True, text=True, timeout=timeout)  # nosemgrep: fixed argument list, no shell
        return r.returncode, (r.stdout or "") + (r.stderr or "")

    def _site_config(self, updates):
        """Write keys into the throwaway site's own site_config.json (a file, not the command line)."""
        path = os.path.join(self.bench, "sites", self.site, "site_config.json")
        with open(path) as fh:
            conf = json.load(fh)
        conf.update(updates)
        with open(path, "w") as fh:
            json.dump(conf, fh)

    def run(self, parts):
        if not self.pw:
            raise RuntimeError("the drill has no database admin login configured (paris_backup_drill_db_root_password)")
        admin_pw = secrets.token_urlsafe(18)
        try:
            # NOTE (RB1 M2): bench takes the database admin password only as an argument, so it is visible in the process list of this container while the drill runs (minutes).
            rc, out = self._bench("new-site", self.site, "--db-root-username", self.user, "--db-root-password", self.pw, "--admin-password", admin_pw, "--no-mariadb-socket")
            if rc:
                raise RuntimeError("could not create the throwaway site")
            conf = {"pause_scheduler": 1}          # M3: the copy of the real data must not run the shop's scheduled jobs
            if "secrets" in parts:                 # F3: the backed-up encryption key, so the restored secrets can be decrypted
                with open(parts["secrets"]) as fh:
                    conf.update(L.read_secrets(fh.read()))
            self._site_config(conf)
            args = ["--site", self.site, "--force", "restore", parts["db"], "--db-root-username", self.user, "--db-root-password", self.pw]
            if "public" in parts:
                args += ["--with-public-files", parts["public"]]
            if "private" in parts:
                args += ["--with-private-files", parts["private"]]
            rc, out = self._bench(*args)
            if rc:
                raise RuntimeError("restore into the throwaway site failed")
            self._bench("--site", self.site, "set-admin-password", admin_pw)
            rc, out = self._bench("--site", self.site, "execute", "paris_erp.backup.drill_probe", "--kwargs", repr({"pw": admin_pw}))
            line = next((x for x in out.splitlines() if x.startswith("PARIS_DRILL_PROBE ")), None)
            if rc or not line:
                raise RuntimeError("the checks could not run in the restored site")
            return json.loads(line[len("PARIS_DRILL_PROBE "):])
        finally:
            # N2: drop-site MOVES the site (restored files + encryption key) to archived/sites; send it into a private temp folder that is deleted, and remove any leftover.
            arch = tempfile.mkdtemp(prefix="paris-drill-arch-")
            os.chmod(arch, 0o700)
            try:
                self._bench("drop-site", self.site, "--force", "--no-backup", "--archived-sites-path", arch, "--db-root-username", self.user, "--db-root-password", self.pw)
            finally:
                shutil.rmtree(arch, ignore_errors=True)
                shutil.rmtree(os.path.join(self.bench, "archived", "sites", self.site), ignore_errors=True)
                shutil.rmtree(os.path.join(self.bench, "sites", self.site), ignore_errors=True)  # r3: if drop-site failed, the restored site (with the encryption key) must not stay


def _secret_ok():
    """F3: a value the site stored ENCRYPTED (the drill key) still decrypts in the restored site and is the key it was made as (its public half is the one in the settings)."""
    try:
        from frappe.utils.password import get_decrypted_password

        priv = L.decode_key(get_decrypted_password(SETTINGS, SETTINGS, "drill_key", raise_exception=False) or "")
        return L.encode_key(L.public_from_private(priv)) == settings()["drill_public_key"]
    except Exception:  # noqa: BLE001
        return False


def drill_probe(pw=None):
    """Runs INSIDE the throwaway site (bench execute): the readings of the restored data and a real password check of the Administrator login."""
    m = metrics()
    try:
        from frappe.utils.password import check_password

        m["login_ok"] = bool(check_password("Administrator", pw))
    except Exception:  # noqa: BLE001
        m["login_ok"] = False
    m["secret_ok"] = _secret_ok()
    print("PARIS_DRILL_PROBE " + json.dumps(m))
    return m


def run_drill(runner=None, target=None):
    """Restore the latest backup into a throwaway site and run the short check; records PASS / FAIL (PARIS Backup Run kind Drill) and alerts on FAIL."""
    s = settings()
    if frappe.db.exists(RUN, {"kind": "Backup", "status": "Running"}):
        return None  # r1: a backup upload is still running; the drill would see a file with no Success row yet
    run = _row("Drill", "Running")
    frappe.db.commit()  # nosemgrep
    tmp = tempfile.mkdtemp(prefix="paris-drill-")
    os.chmod(tmp, 0o700)
    name = None
    try:
        target = target or get_target(s)
        items = backups(target)
        if not items:
            raise RuntimeError("there is no backup to restore")
        name = items[-1][0]
        # N1 (first, before any download): the newest RECORDED backup must be on the target, whole. Otherwise someone deleted or damaged it, and an older file must not stand in for it.
        missing = L.newest_problem(success_rows(), set(target.names()), target.size)
        if missing or not L.is_newest_name(success_rows(), name):
            raise RuntimeError("the newest backup is missing or changed on the storage target: " + (missing or "the newest recorded backup is not the newest file there"))
        enc, man = os.path.join(tmp, name + ".enc"), os.path.join(tmp, name + ".json")
        target.get(name + ".enc", enc)
        target.get(name + ".json", man)
        with open(man) as fh:
            mtext = fh.read()
        if not L.verify_manifest(enc, mtext, name):
            raise RuntimeError("the backup does not match its stored checksum (changed, damaged or swapped)")
        # N1: it must also be the NEWEST recorded backup, so deleting the newest files cannot roll the drill back to old data
        if not L.is_newest(success_rows(), name, L.sha256_file(enc)):
            raise RuntimeError("the newest backup recorded is not the newest file on the storage target (deleted, replaced or not recorded): the newest backup is missing or changed")
        # F1: the manifest sits on the target, so it proves nothing against someone who can write there. Only the owner-only Run row counts.
        if not L.trusted(success_rows(), name, L.sha256_file(enc)):
            raise RuntimeError("the newest backup file does not match the checksum recorded when it was made (replaced, forged or an old backup renamed)")
        from frappe.utils.password import get_decrypted_password

        priv = L.decode_key(get_decrypted_password(SETTINGS, SETTINGS, "drill_key", raise_exception=False) or "")
        tar = os.path.join(tmp, "b.tar")
        L.open_file(enc, tar, priv, expect_name=name)
        ex = os.path.join(tmp, "x")
        os.mkdir(ex)
        with tarfile.open(tar) as t:
            names = t.getnames()
            if any(n.startswith(("/", "..")) or "/" in n for n in names):
                raise RuntimeError("unexpected path in the backup")
            t.extractall(ex)  # nosemgrep: flat names only, checked above
        parts = {n.split("__", 1)[0]: os.path.join(ex, n) for n in names}
        mt = json.load(open(parts["metrics"]))
        if "config" in parts:
            cfg = json.load(open(parts["config"]))
            if L.redact_config(cfg) != cfg:
                raise RuntimeError("the saved site config holds a secret in clear")
        restored = (runner or BenchDrillRunner()).run(parts)
        ok, bad = L.drill_checks(mt["before"], restored, mt["after"])
        _finish(run, "Success" if ok else "Failed", backup_name=name, target=target.kind, detail=json.dumps({"checks": "PASS" if ok else "FAIL", "failed": bad}), error=("" if ok else "failed: " + ", ".join(bad)))
        if not ok:
            alert(f"Restore drill of {name} FAILED: " + ", ".join(bad), detail=name)
        frappe.db.commit()  # nosemgrep
        return ok
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback()
        _finish(frappe.get_doc(RUN, run.name), "Failed", backup_name=name, error=cstr(exc)[:500])
        alert(f"Restore drill FAILED: {cstr(exc)[:200]}", detail=name)
        frappe.db.commit()  # nosemgrep
        return False
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ------------------------------------------------------------------------------------------------------------------------------ the scheduler entry, lateness, the card
def _last(kind, status="Success"):
    r = frappe.db.sql("select finished_at from `tabPARIS Backup Run` where kind = %s and status = %s order by finished_at desc limit 1", (kind, status))
    return r[0][0] if r and r[0][0] else None


def job_state():
    """'ok' | 'missing' | 'stopped': the Scheduled Job Type of `scheduled` (a System Manager switching it off is found here, not silently)."""
    r = frappe.db.get_value("Scheduled Job Type", {"method": JOB}, ["name", "stopped"], as_dict=True)
    return "missing" if not r else ("stopped" if cint(r.stopped) else "ok")


def check_late(now=None):
    s = settings()
    if not s["enabled"]:
        return []
    now = now or clock.now()
    problems = []
    last = _last("Backup")
    if L.is_late(last, now):
        problems.append("backup_late")
        alert("The daily backup is LATE: no successful backup in the last 26 hours.", dedupe="backup_late")
    if s["drill_enabled"]:
        d = _last("Drill")
        if L.drill_late(d, now) and last is not None and (now - last).days < 40:
            problems.append("drill_late")
            alert("The monthly restore drill is LATE (more than 35 days).", dedupe="drill_late")
    try:
        tgt = get_target(s)
        names = set(tgt.names())
        miss = L.newest_problem(success_rows(), names, tgt.size)
    except Exception as exc:  # noqa: BLE001
        miss = "the storage target cannot be read"
        frappe.log_error(title="PARIS backup check: target unreadable", message=cstr(exc)[:300])
    if miss:
        problems.append("backup_missing")
        alert("Backup check: " + miss, dedupe="backup_missing")
    st = job_state()
    if st != "ok":
        problems.append("job_" + st)
        alert(f"The backup job is {st} in the scheduler: somebody switched it off.", dedupe="job_" + st)
    return problems


def scheduled():
    s = settings()
    if not s["enabled"]:
        return
    now = clock.now()
    if L.due_today(now, s["run_time"], s["last_attempt_date"] and frappe.utils.getdate(s["last_attempt_date"])):
        frappe.db.set_single_value(SETTINGS, "last_attempt_date", now.date())
        frappe.db.commit()  # nosemgrep: once a day
        frappe.enqueue("paris_erp.backup.run_backup", queue="long", timeout=7200, enqueue_after_commit=False)
    if s["drill_enabled"] and now.hour >= 4 and L.drill_late(_last("Drill"), now, days=30) and not frappe.db.exists(RUN, {"kind": "Drill", "status": "Running"}) and _last("Backup"):
        frappe.enqueue("paris_erp.backup.run_drill", queue="long", timeout=7200, enqueue_after_commit=False)
    check_late(now)


@frappe.whitelist()
def status_card():
    """The owner's card: last success, size, last restore drill, what is late. Owner (BKP-VIEW) only."""
    _need("BKP-VIEW", "Reading the backup status")          # first: a refused attempt is logged and alerted before the plain permission error
    _require_reader()
    s = settings()
    b = frappe.db.sql("select name, finished_at, size, backup_name, sha256 from `tabPARIS Backup Run` where kind='Backup' and status='Success' order by finished_at desc limit 1", as_dict=True)
    d = frappe.db.sql("select finished_at, status, error, backup_name from `tabPARIS Backup Run` where kind='Drill' and status in ('Success','Failed') order by finished_at desc limit 1", as_dict=True)
    now = clock.now()
    return {"enabled": s["enabled"], "run_time": s["run_time"], "target": s["target_type"], "job": job_state(),
            "last_success": b[0].finished_at if b else None, "last_size": b[0].size if b else None, "last_backup": b[0].backup_name if b else None, "last_sha256": b[0].sha256 if b else None,
            "late": bool(s["enabled"] and L.is_late(b[0].finished_at if b else None, now)),
            "last_drill": ({"at": d[0].finished_at, "result": "PASS" if d[0].status == "Success" else "FAIL", "error": d[0].error} if d else None),
            "retention": [s["keep_daily"], s["keep_weekly"], s["keep_monthly"]]}


@frappe.whitelist()
def download_backup(name=None):
    """Owner only (BKP-DOWNLOAD, step-up): sends the ENCRYPTED file (never a plain one). The owner opens it with his key (docs/features/B1.md)."""
    _need("BKP-DOWNLOAD", "Download of a backup")          # first: a refused attempt is logged and alerted before the plain permission error
    _require_reader()
    name = cstr(name)
    if not NAME_RE.match(name):
        frappe.throw(_("[BACKUP_NAME] Unknown backup."), frappe.ValidationError)
    target = get_target()
    if name not in [n for n, _d in backups(target)]:
        frappe.throw(_("[BACKUP_NAME] Unknown backup."), frappe.ValidationError)
    tmp = tempfile.mkdtemp(prefix="paris-dl-")
    try:
        p = os.path.join(tmp, name + ".enc")
        target.get(name + ".enc", p)
        if not L.trusted(success_rows(), name, L.sha256_file(p)):          # F1: only a file that matches what the job recorded is handed out as a backup
            alert(f"Download of {name} refused: the file on the storage target does not match the checksum recorded when it was made", detail=name, dedupe="download_untrusted:" + name)
            frappe.db.commit()  # nosemgrep: the alert must survive the refusal
            frappe.throw(_("[BACKUP_TAMPERED] This file does not match its recorded checksum."), frappe.ValidationError)
        with open(p, "rb") as fh:
            data = fh.read()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    _audit("backup_download", "backup downloaded", details={"backup": name})
    frappe.response["filename"], frappe.response["filecontent"], frappe.response["type"] = name + ".enc", data, "download"


def new_owner_key():
    """BENCH at go-live (RB1 M7: it needs a bench; for the owner's own machine use `python3 -I backup_logic.py keygen`, no Frappe needed): makes the owner's key pair. Returns (private key text, public key text, share for the owner, share for the second person).
    The private key is shown once to the owner, is never stored here, and only the public key goes into the settings. The shares are 2-of-2: both are needed to rebuild it."""
    if getattr(frappe.local, "request", None) or getattr(frappe.local, "job", None):
        raise frappe.PermissionError("new_owner_key is for the bench console only")
    priv, pub = L.generate_keypair()
    a, b = L.split_key(priv)
    return L.encode_key(priv), L.encode_key(pub), L.encode_key(a), L.encode_key(b)
