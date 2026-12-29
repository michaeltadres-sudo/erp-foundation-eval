"""H2 (D-112, Gemini risk 7): attachments in point-in-time recovery, compressed binary-log segments and the second location's quota with multi-MB segments.
Real checks on a real ERPNext site with MariaDB binary logging on, piped into `bench --site frontend console` by paris-features.yml. Fake data, fake keys, two fake
LOCAL backup locations, test users with random passwords: no network outside the container, no real account. Prints CHECK paris_h2 <name>=PASS|FAIL; never a key,
a password or a traceback (an unexpected error is a FAIL line).

REAL HTTP: the receipt is uploaded the way a phone uploads it: the test accountant logs in with his password (POST /api/method/login) to the site's own gunicorn
(127.0.0.1:8000, else backend:8000 / frontend:8080, whichever answers /api/method/ping) and posts the photo to /api/method/upload_file; every before_request guard
of the real request path runs. Reading the owner-only records over HTTP is tried by a System Manager (refused) next to a positive control on the same session.

Risks (docs/reviews/H2.md):
 R1 a receipt uploaded after the last full backup is lost by a point-in-time restore (its File row comes back from the binary log, its bytes do not)
 R2 binary-log segments are sealed uncompressed: a multi-MB segment of ordinary (compressible) data does not fit a small second location
 R3 the second location's quota guard with multi-MB segments: it must never be passed; the refused segment stays on location 1 and in the spool, the owner is
    alerted, and it is uploaded when there is room again
 R4 segments fill the second location past 80 % without the early warning the full-backup copy gives
 R5 the file sync keeps the same rules: sealed, both locations, quota guard, late alert, owner-only records, restore only up to the chosen minute, a drill that
    checks the receipt, and a files check that is not blind
INT-H2 (paris-integ finding: on the merged site, where every feature suite ran before h2, the files check of a restore FAILED with 176 of 179 File rows missing):
 I1 the files of the FULL BACKUP (written before it, by any route: here a server-side File insert, public and private) come back at their own path in a restore
 I2 every file the live site had when the full backup was taken has its bytes in the restore (all routes of all suites, not only this script's files)
 I3 a file written after the full backup by a server-side File insert (not an upload), public and private, is synced and restored
 I4 a File row with no bytes on the LIVE site is listed as such (in neither the full backup nor a batch: its bytes never reached a backup) and never as a restore loss
 I5 a file written after a full backup taken while location 2 was NOT configured: a restore from location 2 alone (location 1 gone) has it (from the next full backup)
 I6 a restore from location 2 alone to a moment before any full backup reached it is refused loudly, never a site with missing files
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import base64
import hashlib
import io
import json
import os
import re
import secrets
import shutil
import tarfile
import tempfile
import time

import frappe
import requests

SYS = "paris_h2"
TAG = secrets.token_hex(3)
PW = {}
RES = []
BASE = None
FSEG = "PARIS File Segment"


def _out(name, ok, detail="", limit=400):
    detail = str(detail).replace("Traceback", "Trace-back").replace("\n", " ")[:limit]          # INT-H2: `limit` added (default unchanged) for the diagnostic checks
    RES.append((name, bool(ok)))
    print(f"CHECK {SYS} {name}={'PASS' if ok else 'FAIL'} {detail}".rstrip(), flush=True)


def _info(msg):
    print(f"INFO {SYS} {str(msg)[:400]}".replace("Traceback", "Trace-back").replace("\n", " "), flush=True)


def _err(e):
    return f"{type(e).__name__}: {str(e)[:300]}".replace("\n", " ")


def check(name, fn, limit=400):
    try:
        r = fn()
        ok, detail = (r if isinstance(r, tuple) else (r, ""))
        _out(name, bool(ok), detail, limit)
        return bool(ok)
    except Exception as e:  # noqa: BLE001
        _out(name, False, _err(e))
        return False


def tar_rel(n):
    """INT-H2, the test's own reading of a member name of Frappe's files tar ('./frontend/public/files/x' or 'frontend/private/files/x'): 'public/files/x'."""
    p = [x for x in n.split("/") if x not in ("", ".")]
    for i in range(len(p) - 2):
        if p[i] in ("public", "private") and p[i + 1] == "files":
            return "/".join(p[i:])
    return None


def step(what, fn):
    """A setup step: an error is printed as INFO (the checks that need it then FAIL on their own)."""
    try:
        return fn()
    except Exception as e:  # noqa: BLE001
        _info(f"{what}: {_err(e)}")
        return None


def make_user(key, roles):
    email = f"h2.{key}.{TAG}@example.com"
    PW[email] = "T-" + secrets.token_hex(10) + "-Aa9!"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"H2 {key}", "send_welcome_email": 0, "new_password": PW[email], "simultaneous_sessions": 10})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    frappe.db.commit()
    return email


# ---------------------------------------------------------------- real HTTP (as tests/paris/f25g_runtime_attacks.py)
def _find_base():
    hdr = {"X-Frappe-Site-Name": frappe.local.site, "Host": frappe.local.site}
    for b in ("http://127.0.0.1:8000", "http://backend:8000", "http://frontend:8080", "http://localhost:8080"):
        try:
            r = requests.get(b + "/api/method/ping", headers=hdr, timeout=15)
            if r.status_code == 200 and "pong" in r.text:
                return b
        except Exception:  # noqa: BLE001
            continue
    return None


class Web:
    def __init__(self, user):
        self.user = user
        self.s = requests.Session()
        self.s.headers.update({"X-Frappe-Site-Name": frappe.local.site, "Host": frappe.local.site, "Accept": "application/json"})
        r = self.s.post(BASE + "/api/method/login", data={"usr": user, "pwd": PW[user]}, timeout=60)
        self.login = r.status_code

    def get(self, path, **params):
        return self.s.get(BASE + path, params={k: (json.dumps(v) if isinstance(v, (list, dict)) else v) for k, v in params.items()}, timeout=90)

    def me(self):
        try:
            return self.get("/api/method/frappe.auth.get_logged_user").json().get("message")
        except Exception:  # noqa: BLE001
            return None


def _short(r):
    return f"{r.status_code} {(r.text or '')[:160]}"


# ---------------------------------------------------------------- database, markers, locations
def root_sql(sql, args=None):
    from paris_erp import binlog as B3
    conn = B3.connect(root=True)
    try:
        return B3._q(conn, sql, args)
    finally:
        conn.close()


def todo(tag):
    d = frappe.get_doc({"doctype": "ToDo", "description": f"H2MARK-{TAG}-{tag}"})
    d.flags.ignore_permissions = True
    d.insert()
    frappe.db.commit()
    return d.name


def marks(db):
    from paris_erp import binlog as B3
    out = set()
    for (d,) in B3._qdb(db, "select description from `tabToDo` where description like %s", (f"%H2MARK-{TAG}-%",)):
        m = re.search(f"H2MARK-{TAG}-([A-Z]+[0-9]*)", d or "")
        if m:
            out.add(m.group(1))
    return out


def n_wa(text):
    frappe.db.commit()
    return frappe.db.count("PARIS WhatsApp Message", {"status": "Pending", "message": ["like", f"PARIS backup:%{text}%"]})


def clear_alert_cache():
    frappe.cache.delete_keys("paris_backup_alert:")


def ship_now():
    from paris_erp import binlog as B3
    B3._cache_set("flush", {"name": B3.server_logs()[-1][0], "size": 0, "since": int(time.time()) - 120})
    return B3.ship(now=int(time.time()))


def used(path):
    return sum(os.path.getsize(os.path.join(path, n)) for n in os.listdir(path) if not n.endswith(".tmp"))


def sha(data):
    return hashlib.sha256(data).hexdigest()


def drop_db(db):
    if db and db != frappe.conf.db_name and re.fullmatch(r"[A-Za-z0-9_]{1,64}", db):
        root_sql(f"DROP DATABASE IF EXISTS `{db}`")


def run():
    global BASE
    from frappe.installer import update_site_config

    from paris_erp import backup as B
    from paris_erp import backup_logic as L
    from paris_erp import binlog as B3
    from paris_erp import owner as OW

    FS = FL = None
    try:
        from paris_erp import filesync as FS
        from paris_erp import filesync_logic as FL
    except Exception as e:  # noqa: BLE001
        _info(f"file sync module: {_err(e)}")
    frappe.set_user("Administrator")
    _info(f"run {TAG}")          # the console's prompt is printed before the first output line: that line is never a CHECK line
    tmp = tempfile.mkdtemp(prefix="h2test-")
    os.chmod(tmp, 0o700)
    orig_owner, orig_enqueue = OW.owner_account, frappe.enqueue
    paused_before = frappe.conf.get("pause_scheduler")
    repl_user, repl_pw = "paris_h2_" + TAG, "Pw-" + secrets.token_urlsafe(18)
    scratch = "paris_h2_scratch_" + TAG
    kept_dbs, kept_sites = [], []
    enq = []
    try:
        update_site_config("pause_scheduler", 1)          # the real scheduler would race the test's own shipping calls (B2 lesson); restored at the end
        frappe.db.sql("delete from `tabPARIS Binlog Segment`")
        frappe.db.sql("delete from `tabPARIS Backup Run`")
        if FS:
            frappe.db.sql("delete from `tabPARIS File Segment`")
        frappe.db.commit()
        shutil.rmtree(B3.spool_dir(), ignore_errors=True)
        if FS:
            shutil.rmtree(FS.spool_dir(), ignore_errors=True)
            frappe.cache.delete_keys(FS.CACHE)
        frappe.cache.delete_keys(B3.CACHE)
        clear_alert_cache()
        OWNER = make_user("owner", ["System Manager"])
        SM = make_user("sm", ["System Manager"])
        ACC = make_user("acc", ["Accounts User"])
        CASHIER = make_user("cashier", ["Sales User"])
        OW.owner_account = lambda: OWNER
        frappe.enqueue = lambda *a, **k: enq.append((a, k)) or type("J", (), {"id": "fake"})()
        frappe.conf["paris_backup_drill_db_root_user"] = frappe.conf.get("paris_backup_drill_db_root_user") or "root"
        frappe.conf["paris_backup_drill_db_root_password"] = frappe.conf.get("paris_backup_drill_db_root_password") or "admin"
        # read the binary log of the server the application writes to (B4 may point the backups at its standby; that topology is RB5 R5-01, not this task)
        frappe.conf["paris_binlog_db_host"] = frappe.conf.get("db_host") or "127.0.0.1"
        frappe.conf.pop("paris_binlog_stream_dir", None)
        db = frappe.conf.db_name
        root_sql(f"CREATE USER IF NOT EXISTS '{repl_user}'@'%' IDENTIFIED BY '{repl_pw}'")
        root_sql(f"GRANT REPLICATION SLAVE, BINLOG MONITOR, RELOAD ON *.* TO '{repl_user}'@'%'")
        root_sql(f"GRANT SELECT, SHOW VIEW, TRIGGER, LOCK TABLES, EVENT ON `{db}`.* TO '{repl_user}'@'%'")
        frappe.conf["paris_binlog_db_user"], frappe.conf["paris_binlog_db_password"] = repl_user, repl_pw
        priv_text, pub_text, _a, _b = B.new_owner_key()
        priv = L.decode_key(priv_text)
        loc1, loc2 = os.path.join(tmp, "loc1"), os.path.join(tmp, "loc2")
        B.apply_settings({"enabled": 1, "owner_public_key": pub_text, "drill_enabled": 1, "target_type": "Local", "target_path": loc1, "target2_type": "Local",
                          "target2_path": loc2, "quota2_gb": 8, "binlog_enabled": 1, "binlog_ship_minutes": 1, "binlog_keep_days": 14}, OWNER)
        frappe.db.commit()          # run 49170705677: a refused setting below rolls back the transaction; the setup must not go with it
        _info(f"binary log on: {B3.binlog_on()}")

        # ======================================================== 0. the owner setting: files are synced every 1 to 5 minutes
        def interval():
            bad = []
            for v in (0, 6, "x"):
                try:
                    B.apply_settings({"files_sync_minutes": v}, OWNER)
                    bad.append(v)
                except frappe.ValidationError:
                    frappe.db.rollback()
            B.apply_settings({"files_sync_minutes": 2}, OWNER)
            got = FS.settings()["files_sync_minutes"]
            B.apply_settings({"files_sync_minutes": 1}, OWNER)
            frappe.db.commit()
            return not bad and got == 2 and FS.settings()["files_sync_minutes"] == 1, f"accepted bad values {bad}, read back {got}"
        check("files_sync_interval_is_1_to_5_minutes_bad_values_refused", interval)

        # ======================================================== INT-H2 I1: files written BEFORE the full backup by a server-side File insert (no upload), public + private
        def _ins(key, private):
            nm = f"inth2-{key}-{TAG}.txt"
            data = f"INT-H2 {key} {TAG} ".encode() + os.urandom(4096).hex().encode()
            f = frappe.get_doc({"doctype": "File", "file_name": nm, "is_private": private, "content": data})
            f.flags.ignore_permissions = True
            f.insert()
            frappe.db.commit()
            r_ = FL.rel_of_url(f.file_url) if FL else None
            lp = frappe.get_site_path(*r_.split("/")) if r_ else ""
            return {"name": f.name, "url": f.file_url, "rel": r_, "live": lp, "sha": sha(open(lp, "rb").read()) if lp and os.path.exists(lp) else None}
        pre = {"public": step("pre-base public file", lambda: _ins("prepub", 0)), "private": step("pre-base private file", lambda: _ins("prepriv", 1))}
        time.sleep(2.2)

        # ======================================================== 1. the base: full backup 1, with the moment its files were taken
        r1 = B.run_backup()
        base1 = (json.loads(frappe.db.get_value(B.RUN, r1, "detail") or "{}") if r1 else {}).get("binlog") or {}
        _info(f"base1 {bool(r1)} {sorted(base1)}")
        check("full_backup_records_when_its_files_were_taken_so_the_sync_starts_there",
              lambda: (bool(base1.get("file")) and int(base1.get("files_from") or 0) > 0 and int(base1["files_from"]) <= int(base1["at"]), sorted(base1)))
        out = ship_now()
        _info(f"first ship {json.dumps(out)[:200]}")
        BASE_TAR = {}

        def base_tar():          # INT-H2: the member names of the full backup's two files tars, read with the owner key from location 1
            bname = frappe.db.get_value(B.RUN, r1, "backup_name")
            b = next(x for x in B3.bases(1) if x["name"] == bname)
            d = tempfile.mkdtemp(dir=tmp)
            parts_, _sl = B3._base_parts(b, 1, d, priv)
            for part in ("public", "private"):
                with tarfile.open(parts_[part]) as t:
                    BASE_TAR[part] = [m.name for m in t.getmembers() if m.isfile()]
            shutil.rmtree(d, ignore_errors=True)
        step("base tar names", base_tar)
        BASE_RELS = {tar_rel(n) for v in BASE_TAR.values() for n in v} - {None}

        # ======================================================== 2. R2 / R3 / R4: multi-MB binary-log segments and the second location's quota
        root_sql(f"CREATE DATABASE `{scratch}`")          # a scratch database: its rows are in the binary log and shipped, never replayed into a restore
        root_sql(f"CREATE TABLE `{scratch}`.`blob` (id int auto_increment primary key, v longtext) ENGINE=InnoDB")
        u0 = used(loc2)
        quota = u0 + 3 * 10 ** 6
        B.apply_settings({"quota2_gb": quota / 10 ** 9}, OWNER)
        seq0 = max([int(r.seq) for r in B3.seg_rows()] or [0])
        for i in range(8):                               # 8 MB of ordinary text, like a busy day of row images
            root_sql(f"INSERT INTO `{scratch}`.`blob` (v) VALUES (%s)", (("PARIS-H2-SALE-ROW-%07d;" % i) * 40000,))
        ship_now()
        comp = [r for r in B3.seg_rows() if int(r.seq) > seq0]

        def compressed():
            plain = sum(int(r.plain_size) for r in comp)
            enc = sum(int(r.enc_size) for r in comp)
            return (plain >= 8 * 10 ** 6 and enc * 5 < plain and all(r.t1_status == "Shipped" and r.t2_status == "Shipped" for r in comp) and used(loc2) <= quota,
                    f"plain {plain} sealed {enc} loc2 {[r.t2_status for r in comp]} used {used(loc2)} quota {quota}")
        check("multi_MB_segment_of_ordinary_data_is_compressed_before_sealing_and_fits_location_2", compressed)
        seq1 = max([int(r.seq) for r in B3.seg_rows()] or [0])
        clear_alert_cache()
        w = n_wa("quota guard")
        for i in range(6):                               # ~6 MB that does not compress (random), more than the room left on location 2
            root_sql(f"INSERT INTO `{scratch}`.`blob` (v) VALUES (%s)", (base64.b64encode(os.urandom(750000)).decode(),))
        ship_now()
        big = [r for r in B3.seg_rows() if int(r.seq) > seq1]

        def refused():
            on2 = set(os.listdir(loc2))
            return (bool(big) and all(r.t1_status == "Shipped" and r.t2_status != "Shipped" and r.object_name not in on2 for r in big) and used(loc2) <= quota
                    and all(os.path.exists(os.path.join(B3.spool_dir(), r.object_name)) for r in big) and n_wa("quota guard") > w,
                    f"sealed {[int(r.enc_size) for r in big]} loc1 {[r.t1_status for r in big]} loc2 {[r.t2_status for r in big]} used {used(loc2)} quota {quota}")
        check("multi_MB_segment_over_the_quota_is_refused_on_location_2_kept_on_location_1_and_in_the_spool_and_alerted", refused)
        check("location_2_never_passes_its_quota", lambda: (used(loc2) <= quota, f"{used(loc2)} <= {quota}"))
        # R4: room for exactly what is waiting, so location 2 ends at about 90 % of its quota: the owner must get the early warning
        waiting = sum(int(r.enc_size) for r in B3.seg_rows() if r.t2_status in ("Pending", "Failed"))
        quota = int((used(loc2) + waiting) / 0.9)
        B.apply_settings({"quota2_gb": quota / 10 ** 9}, OWNER)
        clear_alert_cache()
        w = n_wa("of its")
        B3.ship(now=int(time.time()))
        check("the_waiting_multi_MB_segments_go_to_location_2_when_there_is_room",
              lambda: (all(r.t2_status == "Shipped" for r in B3.seg_rows()) and used(loc2) <= quota, f"{[r.t2_status for r in B3.seg_rows()][-4:]} used {used(loc2)} quota {quota}"))
        check("segments_taking_location_2_past_80_percent_raise_the_early_quota_warning",
              lambda: (n_wa("of its") > w, f"used {used(loc2)} of {quota} = {round(100 * used(loc2) / quota)}%"))
        B.apply_settings({"quota2_gb": 8}, OWNER)
        root_sql(f"DROP DATABASE IF EXISTS `{scratch}`")

        # ======================================================== 3. R1: a receipt photo uploaded after the last full backup, over real HTTP
        BASE = _find_base()
        _info(f"http base {BASE}")
        time.sleep(1.1)
        todo("A0")
        time.sleep(2.2)
        t_before = int(time.time())
        time.sleep(2.2)
        # a real JPEG of random pixels (~2 MB, does not compress): Frappe reads every uploaded image with PIL (run 49168420166: fake JPEG bytes are refused with
        # UnidentifiedImageError) and may rewrite it (EXIF stripped), so the bytes ON THE LIVE SITE after the upload are the reference below
        from PIL import Image
        buf = io.BytesIO()
        Image.frombytes("RGB", (900, 900), os.urandom(900 * 900 * 3)).save(buf, "JPEG", quality=95)
        receipt = buf.getvalue()
        rname = f"receipt-{TAG}.jpg"
        up = {}

        def upload():
            w_ = Web(ACC)
            me = w_.me()
            r = w_.s.post(BASE + "/api/method/upload_file", files={"file": (rname, receipt, "image/jpeg")}, data={"is_private": "1", "file_name": rname}, timeout=120)
            msg = r.json().get("message") if r.status_code == 200 else None
            if isinstance(msg, dict):
                up.update(msg)
            return w_.login == 200 and me == ACC and r.status_code == 200 and bool(up.get("name")), f"login {w_.login} as {me}: {_short(r)}"
        if not check("receipt_photo_uploaded_over_real_HTTP_by_the_accountant", upload):
            def fallback():
                f = frappe.get_doc({"doctype": "File", "file_name": rname, "is_private": 1, "content": receipt})
                f.flags.ignore_permissions = True
                f.insert()
                frappe.db.commit()
                up.update({"name": f.name, "file_url": f.file_url})
            step("the receipt saved in-process instead (so the rest is still proven)", fallback)
        frappe.db.commit()
        fdoc = up.get("name")
        furl = up.get("file_url") or ""
        rel = furl.lstrip("/") if furl.startswith("/private/files/") else ""
        rel = ("private/" + rel[len("private/"):]) if rel else ""
        live_path = frappe.get_site_path(*rel.split("/")) if rel else ""
        ref = open(live_path, "rb").read() if live_path and os.path.exists(live_path) else b""
        probe = ref[len(ref) // 2:len(ref) // 2 + 64]          # 64 bytes from the middle of the photo: must never appear in clear on a location
        _info(f"receipt {fdoc} {furl} on disk {bool(ref)} {len(receipt)} sent {len(ref)} stored")
        post = {"public": step("post-base public file", lambda: _ins("postpub", 0)), "private": step("post-base private file", lambda: _ins("postpriv", 1))}
        time.sleep(1.1)
        todo("R0")
        time.sleep(2.2)
        t_after = int(time.time())
        time.sleep(2.2)
        todo("Z0")
        # run 49173618909: Frappe stores a re-encoded (smaller) JPEG, so the stored file is not the 2 MB that was sent: it must be a JPEG with content, written after the base
        check("the_receipt_is_on_the_live_site_after_the_last_full_backup",
              lambda: (bool(fdoc) and len(ref) > 10 ** 4 and ref[:2] == b"\xff\xd8" and t_before > int(base1.get("at") or 0),
                       f"{fdoc} {furl} sent {len(receipt)} stored {len(ref)} t_before {t_before} base {base1.get('at')}"))

        # ======================================================== 4. R5: the file sync (sealed, both locations, its own chain)
        sync_out = step("file sync", lambda: FS.sync(now=int(time.time()), force=True))
        _info(f"file sync {json.dumps(sync_out, default=str)[:300]}")
        frows = step("file rows", lambda: frappe.get_all(FSEG, fields=["*"], order_by="seq asc", limit_page_length=0)) or []
        mine = [r for r in frows if rel and rel in (r.files or "")]

        def synced():
            ok = bool(mine) and all(r.t1_status == "Shipped" and r.t2_status == "Shipped" for r in mine)
            blobs = [open(os.path.join(x, r.object_name), "rb").read() for r in mine for x in (loc1, loc2)]
            sealed = blobs and all(b.startswith(L.MAGIC) and len(probe) == 64 and probe not in b for b in blobs)
            sums = all(L.sha256_file(os.path.join(x, r.object_name)) == r.enc_sha256 for r in mine for x in (loc1, loc2))
            return ok and sealed and sums, f"{len(frows)} rows, receipt in {[r.seq for r in mine]} loc1 {[r.t1_status for r in mine]} loc2 {[r.t2_status for r in mine]}"
        check("new_receipt_is_synced_sealed_to_both_locations_with_matching_checksums", synced)

        def owner_opens():
            r = mine[0]
            out_ = os.path.join(tmp, "batch.tgz")
            FL.open_batch(os.path.join(loc2, r.object_name), out_, priv, r)
            want = {m[0]: m for m in json.loads(r.files) if m[0] == rel}
            dest = os.path.join(tmp, "opened")
            got = FL.extract(out_, want, dest)
            return got == [rel] and sha(open(os.path.join(dest, rel), "rb").read()) == sha(ref), got
        check("the_owner_key_opens_the_batch_and_it_holds_the_exact_receipt", owner_opens)
        check("file_batch_chain_is_complete", lambda: (FL.chain_problems(frows) == [] and bool(frows), FL.chain_problems(frows)))
        check("a_shipped_batch_leaves_the_spool", lambda: (bool(mine) and not os.path.exists(os.path.join(FS.spool_dir(), mine[0].object_name)), ""))
        again = step("second sync", lambda: FS.sync(now=int(time.time()), force=True)) or {}
        check("an_unchanged_receipt_is_not_synced_twice", lambda: (not again.get("batch") and len(frappe.get_all(FSEG, limit_page_length=0)) == len(frows), again))
        ship_now()

        # ======================================================== 5. R1: restore to a minute AFTER the receipt into a NEW site: File row AND bytes
        res = B3.restore(target_ts=t_after, mode="site", slot=1, keep=True)
        site, rdb = res.get("site"), res.get("db")
        kept_sites.append((site, rdb))
        site_dir = os.path.join(frappe.utils.get_bench_path(), "sites", site) if site else ""
        _info(f"restore after: {json.dumps({k: res.get(k) for k in ('base', 'segments', 'files', 'ok')}, default=str)[:400]}")

        def after_has_it():
            row = B3._qdb(rdb, "select file_url from `tabFile` where name = %s", (fdoc,))
            p = os.path.join(site_dir, rel)
            return (bool(row) and os.path.exists(p) and sha(open(p, "rb").read()) == sha(ref),
                    f"File row {bool(row)} bytes {os.path.exists(p)}")
        check("receipt_uploaded_after_the_last_full_backup_has_its_File_row_AND_its_bytes_in_the_restored_site", after_has_it)
        check("restore_to_the_minute_documents_before_present_after_absent", lambda: ({"A0", "R0"} <= marks(rdb) and "Z0" not in marks(rdb), sorted(marks(rdb))))
        cons = res.get("consistency") or {}
        # WARN = only files that the LIVE site misses too (rows left by earlier suites on the CI site); the receipt must not be among the missing ones
        fchk = next((c for c in cons.get("checks", []) if c["check"] == "files"), {})
        check("restore_runs_the_files_check_and_it_passes",
              lambda: (fchk.get("result") in ("PASS", "WARN") and fdoc not in (fchk.get("bad") or []) and cons.get("verdict") in ("PASS", "WARN"),
                       {k: fchk.get(k) for k in ("result", "count", "files", "missing_live_too")}))
        empty = os.path.join(tmp, "empty")
        os.makedirs(empty, exist_ok=True)

        only = os.path.join(tmp, "only_receipt")
        os.makedirs(os.path.dirname(os.path.join(only, rel)), exist_ok=True)
        shutil.copyfile(os.path.join(site_dir, rel), os.path.join(only, rel))

        def not_blind():
            # D-072 (CI 52593427086): the answer names at most 200 missing files, so on a CI site with more than 200 rows the receipt may be
            # counted but not named; the receipt's own effect is proven instead: a root holding only its bytes misses exactly one file less
            neg = B3.files_check(rdb, empty)
            one = B3.files_check(rdb, only)
            pos = B3.files_check(rdb, site_dir)
            return (neg["result"] == "FAIL" and (fdoc in neg["bad"] or neg["count"] > len(neg["bad"])) and one["count"] == neg["count"] - 1
                    and fdoc not in one["bad"] and pos["result"] in ("PASS", "WARN") and fdoc not in pos["bad"]), (neg["result"], neg["count"], one["count"], pos["result"])
        check("files_check_is_not_blind_it_fails_without_the_bytes_and_passes_with_them", not_blind)
        # ======================================================== INT-H2 I1-I4 on the same restored site
        def _at(root, v):
            p = os.path.join(root, *v["rel"].split("/"))
            return os.path.exists(p) and v.get("sha") is not None and sha(open(p, "rb").read()) == v["sha"]

        def base_files_at_their_path():
            got = {k: (bool(v and v.get("rel")) and _at(site_dir, v)) for k, v in pre.items()}
            down = {k: bool(v and v.get("rel")) and os.path.exists(os.path.join(site_dir, v["rel"].split("/")[0], *v["rel"].split("/"))) for k, v in pre.items()}
            inb = {k: bool(v and v.get("rel")) and v["rel"] in BASE_RELS for k, v in pre.items()}
            return (all(got.values()) and all(inb.values()),
                    f"restored at own path {got} in the full backup {inb} one folder down {down}; tar names {[n for v in BASE_TAR.values() for n in v][:2]}")
        check("files_of_the_full_backup_written_by_a_server_side_File_insert_come_back_at_their_own_path_public_and_private", base_files_at_their_path)

        FROWS = []

        def every_base_file():
            rows_ = B3._qdb(rdb, "select name, file_url, file_size from `tabFile` where coalesce(is_folder, 0) = 0 and (file_url like %s or file_url like %s)",
                            ("/files/%", "/private/files/%"))
            synced = {m[0] for r in frappe.get_all(FSEG, fields=["files"], limit_page_length=0) for m in json.loads(r.files or "[]")}
            live = os.path.abspath(frappe.get_site_path())
            had = [r for r in rows_ if not FL.missing([r], live) and FL.rel_of_url(r[1]) not in synced]          # bytes on the live site, not synced: older than the base
            FROWS[:] = rows_
            miss = FL.missing(had, site_dir)
            urls = {r[0]: r[1] for r in had}
            down = [n for n in miss if os.path.exists(os.path.join(site_dir, FL.rel_of_url(urls[n]).split("/")[0], *FL.rel_of_url(urls[n]).split("/")))]
            notinbase = [n for n in miss if FL.rel_of_url(urls[n]) not in BASE_RELS]
            return (bool(had) and not miss,
                    f"{len(had)} File rows with bytes live and not synced; {len(miss)} missing in the restore ({len(down)} of them one folder down, {len(notinbase)} not in the "
                    f"full backup's tars); e.g. {[urls[n] for n in miss[:3]]}")
        check("every_file_the_live_site_had_at_the_full_backup_has_its_bytes_in_the_restore", every_base_file)

        def post_files():
            rels_ = (res.get("files") or {}).get("rels") or []
            got = {k: (bool(v and v.get("rel")) and _at(site_dir, v) and v["rel"] in rels_) for k, v in post.items()}
            return all(got.values()), f"synced and restored {got}"
        check("files_written_after_the_full_backup_by_a_server_side_File_insert_are_synced_and_restored_public_and_private", post_files)

        def live_missing():
            live = os.path.abspath(frappe.get_site_path())
            fc_ = B3.files_check(rdb, site_dir, live)
            lm = [r for r in FROWS if FL.missing([r], live)]
            synced = {m[0] for r in frappe.get_all(FSEG, fields=["files"], limit_page_length=0) for m in json.loads(r.files or "[]")}
            info = []
            for r in lm:
                d = frappe.db.get_value("File", r[0], ["attached_to_doctype", "attached_to_name", "attached_to_field", "is_private", "owner", "creation", "file_size",
                                                       "file_name"], as_dict=True) or {}
                rel_ = FL.rel_of_url(r[1])
                info.append(f"{r[0]} {r[1]} [{d.get('attached_to_doctype')}/{d.get('attached_to_name')}/{d.get('attached_to_field')}] private {d.get('is_private')} "
                            f"by {d.get('owner')} at {d.get('creation')} size {d.get('file_size')} in-base {rel_ in BASE_RELS} in-batch {rel_ in synced}")
            never = all(FL.rel_of_url(r[1]) not in BASE_RELS and FL.rel_of_url(r[1]) not in synced for r in lm)
            blamed = [r[0] for r in lm if fc_["result"] == "FAIL" and r[0] in fc_["bad"]]
            # positive control: a File row with no bytes anywhere, put into the RESTORED database only (never the live one), is reported live-missing (WARN), not lost
            ghost = "inth2ghost" + TAG
            B3._qdb(rdb, "insert into `tabFile` (name, file_name, file_url, file_size, is_private, is_folder, creation, modified) values (%s, %s, %s, 10, 1, 0, now(), now())",
                    (ghost, ghost + ".txt", f"/private/files/{ghost}.txt"))
            try:
                fg = B3.files_check(rdb, site_dir, live)
            finally:
                B3._qdb(rdb, "delete from `tabFile` where name = %s", (ghost,))
            ctl = fg["result"] == "WARN" and ghost in fg["bad"] and fg.get("missing_live_too") == len(lm) + 1
            return (never and not blamed and fc_.get("missing_live_too") == len(lm) and ctl,
                    f"{len(lm)} File rows without bytes on the live site (base at {base1.get('at')}, files from {base1.get('files_from')}); counted live-missing "
                    f"{fc_.get('missing_live_too')}, blamed on the restore {blamed}; control row with no bytes: {fg['result']} live-missing {fg.get('missing_live_too')}: "
                    + " | ".join(info[:6]))
        check("file_rows_with_no_bytes_on_the_live_site_are_listed_as_live_missing_never_as_a_restore_loss", live_missing, limit=1800)
        check("live_site_and_its_files_untouched_by_the_restore",
              lambda: (os.path.exists(live_path) and sha(open(live_path, "rb").read()) == sha(ref) and site != frappe.local.site and rdb != db, site))
        step("drop the restored site", lambda: _drop_site(B3, site, rdb))
        kept_sites.clear()

        # ======================================================== 6. restore to a minute BEFORE the receipt: neither the row nor the photo
        res = B3.restore(target_ts=t_before, mode="db", slot=1, keep=True)
        kept_dbs.append(res.get("db"))

        def before_has_not():
            row = B3._qdb(res["db"], "select name from `tabFile` where name = %s", (fdoc,))
            rels = (res.get("files") or {}).get("rels")
            cons_ = {c["check"]: c["result"] for c in (res.get("consistency") or {}).get("checks", [])}
            return (not row and isinstance(rels, list) and rel not in rels and cons_.get("files") in ("PASS", "WARN") and "A0" in marks(res["db"]) and "R0" not in marks(res["db"]),
                    f"row {bool(row)} rels {rels} files {cons_.get('files')}")
        check("restore_before_the_upload_has_neither_the_File_row_nor_the_photo_files_only_up_to_the_chosen_minute", before_has_not)
        drop_db(res.get("db"))

        # ======================================================== 7. the drill: a restore to the minute after the receipt, from location 2, checks the receipt
        clear_alert_cache()
        dres = B3.run_pitr_drill(at=t_after, mode="site", slot=2, band=1)
        drow = frappe.get_all(B.RUN, filters={"kind": "PITR Drill"}, fields=["status", "detail"], order_by="creation desc", limit=1)
        _info(f"drill {json.dumps({k: dres.get(k) for k in ('ok', 'files', 'error', 'presence')}, default=str)[:300]}")

        def drill_ok():
            chk = dict(json.loads(drow[0].detail or "{}").get("checks") or []) if drow else {}
            return (dres.get("ok") and drow and drow[0].status == "Success" and chk.get("files") in ("PASS", "WARN") and rel in ((dres.get("files") or {}).get("rels") or [])
                    and dres.get("site") and not os.path.exists(os.path.join(frappe.utils.get_bench_path(), "sites", dres["site"])), f"{drow and drow[0].status} {chk}")
        check("drill_restores_the_receipt_uploaded_after_the_last_full_backup_and_checks_it_from_location_2", drill_ok)

        # ======================================================== 8. the file sync keeps the quota guard and the late alert of location 2
        # run 49173618909: the second file, a PDF written in-process, never reached a batch (no INFO line in the CI log says why); it is now uploaded over real
        # HTTP exactly like the receipt (the path proven above), and the reason is printed in the check if it still fails
        buf2 = io.BytesIO()
        Image.frombytes("RGB", (700, 700), os.urandom(700 * 700 * 3)).save(buf2, "JPEG", quality=95)
        sname = f"second-{TAG}.jpg"
        why = []

        def save_second():
            w_ = Web(ACC)
            r = w_.s.post(BASE + "/api/method/upload_file", files={"file": (sname, buf2.getvalue(), "image/jpeg")}, data={"is_private": "1", "file_name": sname},
                          timeout=120)
            why.append(f"upload {_short(r)[:120]}")
            msg = r.json().get("message") if r.status_code == 200 else None
            return msg.get("file_url") if isinstance(msg, dict) else None
        surl = step("second photo", save_second) or ""
        srel = "private/" + surl[len("/private/"):] if surl.startswith("/private/files/") else "x"
        quota = used(loc2) + 1000          # no room for a photo
        B.apply_settings({"quota2_gb": quota / 10 ** 9}, OWNER)
        frappe.db.commit()
        clear_alert_cache()
        w = n_wa("quota guard")
        time.sleep(2.2)
        why.append(str(step("file sync 2", lambda: FS.sync(now=int(time.time()), force=True)))[:160])
        r2 = [r for r in frappe.get_all(FSEG, fields=["*"], order_by="seq asc", limit_page_length=0) if srel in (r.files or "")]
        check("file_batch_over_the_quota_is_refused_on_location_2_kept_on_location_1_and_alerted",
              lambda: (bool(r2) and r2[0].t1_status == "Shipped" and r2[0].t2_status != "Shipped" and used(loc2) <= quota and n_wa("quota guard") > w,
                       f"{[(r.t1_status, r.t2_status) for r in r2]} used {used(loc2)} quota {quota} {srel} {why}"))
        clear_alert_cache()
        w = n_wa("sync to backup location 2")
        probs = step("late check", lambda: FS.check(now=int(time.time()) + 16 * 60)) or []
        check("file_sync_late_more_than_15_minutes_alerts_for_that_location_only",
              lambda: ("files2_late" in probs and "files1_late" not in probs and n_wa("sync to backup location 2") > w, probs))
        B.apply_settings({"quota2_gb": 8}, OWNER)
        step("file sync 3", lambda: FS.sync(now=int(time.time()), force=True))
        check("the_waiting_batch_reaches_location_2_when_there_is_room",
              lambda: (all(r.t2_status == "Shipped" for r in frappe.get_all(FSEG, fields=["t2_status"], limit_page_length=0)), ""))

        # ======================================================== 9. owner-only records (in-process and over real HTTP), never written by hand
        def hidden_inprocess():
            seen = {}
            for who in (SM, CASHIER, ACC):
                frappe.set_user(who)
                try:
                    seen[who] = len(frappe.get_list(FSEG, limit_page_length=0))
                except frappe.PermissionError:
                    seen[who] = 0
                finally:
                    frappe.set_user("Administrator")
            own = len(frappe.get_list(FSEG, limit_page_length=0))          # positive control: Administrator (held by the owner) lists them
            hooks = (frappe.get_hooks("has_permission") or {}).get(FSEG) or []
            q = (frappe.get_hooks("permission_query_conditions") or {}).get(FSEG) or []
            gate = B.has_permission(None, "read", OWNER) and not B.has_permission(None, "read", SM) and B.query_conditions(SM) == "1=0"
            return (own > 0 and not any(seen.values()) and "paris_erp.backup.has_permission" in hooks and "paris_erp.backup.query_conditions" in q and gate,
                    f"admin {own} others {list(seen.values())} hooks {hooks} {q} owner gate {gate}")
        check("file_batch_records_are_owner_only_positive_control_the_owner_gate_admits_the_owner", hidden_inprocess)

        def hidden_http():
            w_ = Web(SM)
            r = w_.get(f"/api/resource/{FSEG}", fields=["name", "files"], limit_page_length=50)
            ctl = w_.get("/api/resource/ToDo", limit_page_length=1)
            leak = rel and rel in (r.text or "")
            data = (r.json().get("data") if r.status_code == 200 else None) or []
            return w_.login == 200 and ctl.status_code == 200 and not leak and not data, f"records: {_short(r)} control: {ctl.status_code}"
        check("system_manager_cannot_read_the_file_records_over_HTTP_positive_control_same_session_reads_its_ToDo", hidden_http)

        def no_hand_write():
            try:
                frappe.get_doc({"doctype": FSEG, "seq": 999999, "object_name": "x"}).insert(ignore_permissions=True)
                return False, "inserted"
            except frappe.PermissionError:
                frappe.db.rollback()
                return True, ""
        check("file_batch_records_are_not_written_by_hand", no_hand_write)

        # ======================================================== 10. no secret anywhere it could be read
        def no_secret():
            blobs = [json.dumps(r, default=str) for dt in (B.RUN, B3.SEG, FSEG) for r in frappe.get_all(dt, fields=["*"], limit_page_length=0)]
            blobs += [json.dumps(r, default=str) for r in frappe.get_all("PARIS WhatsApp Message", fields=["message"], limit_page_length=0)]
            blobs += [json.dumps(r, default=str) for r in frappe.get_all("Error Log", fields=["error"], limit_page_length=0)]
            return repl_pw not in "\n".join(blobs) and priv_text not in "\n".join(blobs), ""
        check("no_login_or_key_in_any_row_log_or_message", no_secret)

        # ======================================================== 11. INT-H2 I5 / I6: a file written after a full backup taken while location 2 was NOT configured
        loc1_away, loc2b = loc1 + ".away", os.path.join(tmp, "loc2b")
        late = {}

        def loc1_gone():
            os.rename(loc1, loc1_away)

        def loc1_back():
            if os.path.isdir(loc1_away):
                shutil.rmtree(loc1, ignore_errors=True)          # LocalTarget makes an empty folder when it is used
                os.rename(loc1_away, loc1)

        def late_setup():
            B.apply_settings({"target2_type": "None", "quota2_gb": 8}, OWNER)
            frappe.db.commit()
            late["rx"] = B.run_backup()
            time.sleep(2.2)
            late["f"] = _ins("late", 1)
            time.sleep(2.5)
            FS.sync(now=int(time.time()), force=True)
            ship_now()
            late["t2"] = [r.t2_status for r in frappe.get_all(FSEG, fields=["files", "t2_status"], limit_page_length=0) if late["f"]["rel"] in (r.files or "")]
            B.apply_settings({"target2_type": "Local", "target2_path": loc2b}, OWNER)
            frappe.db.commit()
            FS.sync(now=int(time.time()), force=True)
            ship_now()
            late["t_mid"] = int(time.time())
            time.sleep(1.2)
        step("late scenario setup", late_setup)

        def loud():
            loc1_gone()
            try:
                try:
                    r_ = B3.restore(target_ts=late["t_mid"], mode="db", slot=2, keep=False)
                except Exception as e:  # noqa: BLE001
                    return True, f"refused: {_err(e)[:200]}"
                return not r_.get("ok"), f"ok {r_.get('ok')} base {r_.get('base')} files {(r_.get('files') or {}).get('count')}"
            finally:
                loc1_back()
        check("restore_from_location_2_alone_to_a_moment_before_any_full_backup_reached_it_is_refused_loudly", loud)

        def late_from_loc2():
            ry = B.run_backup()          # the next full backup reaches both locations
            yname = frappe.db.get_value(B.RUN, ry, "backup_name") if ry else None
            time.sleep(1.2)
            todo("L0")
            time.sleep(2.2)
            t_y = int(time.time())
            time.sleep(1.2)
            ship_now()
            loc1_gone()
            try:
                r_ = B3.restore(target_ts=t_y, mode="db", slot=2, keep=True)
            finally:
                loc1_back()
            kept_dbs.append(r_.get("db"))
            fc_ = next((c for c in (r_.get("consistency") or {}).get("checks", []) if c["check"] == "files"), {})
            row = B3._qdb(r_["db"], "select name from `tabFile` where name = %s", (late["f"]["name"],))
            ok = (bool(yname) and r_.get("base") == yname and r_.get("base_slot") == 2 and bool(row) and late["f"]["name"] not in (fc_.get("bad") or [])
                  and fc_.get("result") in ("PASS", "WARN") and "L0" in marks(r_["db"]))
            return ok, (f"batch on location 2 before it was configured {late.get('t2')}; base {r_.get('base')} == {yname} from location {r_.get('base_slot')}; File row "
                        f"{bool(row)}; files check {({k: fc_.get(k) for k in ('result', 'count', 'files', 'missing_live_too')})}")
        check("file_written_after_a_full_backup_taken_before_location_2_was_configured_is_in_a_restore_from_location_2_alone", late_from_loc2)
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _out("script_completed", False, _err(e))
    finally:
        frappe.set_user("Administrator")
        OW.owner_account, frappe.enqueue = orig_owner, orig_enqueue
        for s_, d_ in kept_sites:
            step("cleanup site", lambda s_=s_, d_=d_: _drop_site(B3, s_, d_))
        for d_ in kept_dbs:
            step("cleanup db", lambda d_=d_: drop_db(d_))
        step("cleanup scratch", lambda: root_sql(f"DROP DATABASE IF EXISTS `{scratch}`"))
        try:
            frappe.db.rollback()
            frappe.db.sql("update `tabSingles` set value='0' where doctype=%s and field in ('enabled', 'binlog_enabled')", (B.SETTINGS,))
            frappe.db.sql("update `tabSingles` set value='None' where doctype=%s and field='target2_type'", (B.SETTINGS,))
            frappe.db.sql("update `tabSingles` set value='8' where doctype=%s and field='quota2_gb'", (B.SETTINGS,))
            frappe.db.commit()
        except Exception as e:  # noqa: BLE001
            _info(f"cleanup settings: {_err(e)}")
        step("cleanup login", lambda: root_sql(f"DROP USER IF EXISTS '{repl_user}'@'%'"))
        step("cleanup scheduler", lambda: update_site_config("pause_scheduler", paused_before if paused_before is not None else 0))
        shutil.rmtree(tmp, ignore_errors=True)


def _drop_site(B3, site, db):
    if not site:
        return
    rr = B3.Runner("db")
    rr.mode, rr.site, rr.db = "site", site, db
    rr.drop()


try:
    run()
finally:
    frappe.set_user("Administrator")
    print(f"CHECK {SYS} script_finished=" + ("PASS" if RES and all(ok for _n, ok in RES) else "FAIL"), flush=True)
'''
exec(compile(SRC, "paris_h2_runtime", "exec"), {"__name__": "__paris_h2__"})

print("INFO paris_h2 end of script", flush=True)
