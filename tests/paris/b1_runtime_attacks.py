"""B1 / D-087 runtime checks on a real site (bench console, whole file as one module). Fake data only. Prints CHECK b1 <name>=PASS|FAIL.
The real throwaway-SITE drill needs the database admin login, which CI does not hold: the drill here uses a stand-in runner that validates the dump and reads the live readings
(labelled in the check names); the bench runner itself is exercised at go-live (docs/features/B1.md)."""
import gzip
import io
import json
import os
import shutil
import tarfile
import tempfile

import frappe

from paris_erp import backup as B
from paris_erp import backup_logic as L
import paris_erp.owner as OW

OWNER, SM, CASHIER = "b1.owner@example.com", "b1.sm@example.com", "b1.cashier@example.com"
RES = []


def check(name, ok):
    RES.append((name, bool(ok)))
    print(f"CHECK b1 {name}={'PASS' if ok else 'FAIL'}")


def raises(fn, *exc):
    try:
        fn()
    except exc or (Exception,):
        return True
    except Exception:  # noqa: BLE001
        return False
    return False


def user(email, role):
    if not frappe.db.exists("User", email):
        d = frappe.get_doc({"doctype": "User", "email": email, "first_name": "B1 " + role, "send_welcome_email": 0, "roles": [{"role": role}]})
        d.flags.ignore_permissions = True
        d.insert()
    frappe.db.commit()


def n_rows(kind=None, like=None):
    return frappe.db.sql("select count(*) from `tabPARIS Backup Run` where (%s is null or kind=%s) and (%s is null or coalesce(detail,'') like %s)", (kind, kind, like, like))[0][0]


def n_wa():
    return frappe.db.count("PARIS WhatsApp Message", {"status": "Pending", "message": ["like", "PARIS backup:%"]})


tmp = tempfile.mkdtemp(prefix="b1test-")
orig_owner = OW.owner_account
try:
    frappe.set_user("Administrator")
    user(OWNER, "System Manager")
    user(SM, "System Manager")
    user(CASHIER, "Sales User")
    OW.owner_account = lambda: OWNER          # a designated owner for the length of this test (restored in finally)
    priv_text, pub_text, share_a, share_b = B.new_owner_key()
    priv = L.decode_key(priv_text)
    check("key_two_person_split_rebuilds_the_owner_key", L.join_key(L.decode_key(share_a), L.decode_key(share_b)) == priv)

    target_dir = os.path.join(tmp, "target")
    frappe.set_user(OWNER)
    r = B.save_settings(enabled=1, run_time="02:30", target_type="Local", target_path=target_dir, owner_public_key=pub_text, drill_enabled=1, keep_daily=14, keep_weekly=8, keep_monthly=12)
    frappe.set_user("Administrator")
    s = B.settings()
    check("owner_saves_settings_and_drill_key_is_made", s["enabled"] == 1 and s["run_time"] == "02:30" and bool(s["drill_public_key"]) and "owner_public_key" in r["changed"])
    check("settings_hold_no_private_key", priv_text not in json.dumps(frappe.db.get_singles_dict(B.SETTINGS), default=str))
    check("bad_time_and_bad_key_are_rejected", raises(lambda: B.apply_settings({"run_time": "25:99"}, OWNER), frappe.ValidationError) and
          raises(lambda: B.apply_settings({"owner_public_key": "nonsense"}, OWNER), frappe.ValidationError))

    # ---- 1. a backup is created, encrypted and checksummed
    run = B.run_backup()
    row = frappe.get_doc(B.RUN, run) if run else None
    check("backup_created_success_row_with_size_and_checksum", bool(row) and row.status == "Success" and row.size > 0 and len(row.sha256 or "") == 64)
    tgt = B.LocalTarget(target_dir)
    items = B.backups(tgt)
    name = items[-1][0] if items else None
    check("backup_and_manifest_are_on_the_target", bool(name) and set(tgt.names()) >= {name + ".enc", name + ".json"})
    encp = os.path.join(target_dir, name + ".enc")
    raw = open(encp, "rb").read()
    check("stored_checksum_matches_the_file", L.sha256_file(encp) == row.sha256 and L.verify_manifest(encp, open(os.path.join(target_dir, name + ".json")).read()))
    check("file_is_encrypted_no_gzip_tar_or_sql_in_clear", raw[:8] == L.MAGIC and b"CREATE TABLE" not in raw and b"tabGL Entry" not in raw and b"ustar" not in raw[:2000])
    check("no_plain_temp_files_left_behind", not [d for d in os.listdir(tempfile.gettempdir()) if d.startswith("paris-bk-")])

    # ---- 2. cannot be read without the key; contents when read WITH the owner's key
    other, _p = L.generate_keypair()
    check("wrong_key_cannot_open", raises(lambda: L.open_file(encp, os.path.join(tmp, "w.tar"), other), L.WrongKey) and not os.path.exists(os.path.join(tmp, "w.tar")))
    L.open_file(encp, os.path.join(tmp, "own.tar"), priv)
    with tarfile.open(os.path.join(tmp, "own.tar")) as t:
        members = t.getnames()
        t.extractall(os.path.join(tmp, "own"))
    check("owner_key_opens_and_it_holds_db_files_config_metrics", {m.split("__")[0] for m in members} >= {"db", "config", "metrics"} and
          any(m.startswith(("public__", "private__")) for m in members))
    cfg = json.load(open(os.path.join(tmp, "own", [m for m in members if m.startswith("config__")][0])))
    check("config_in_the_backup_has_no_secret_in_clear", L.redact_config(cfg) == cfg and cfg.get("db_name") is not None)
    blob = b"".join(open(os.path.join(tmp, "own", m), "rb").read() if not m.startswith("db__") else gzip.open(os.path.join(tmp, "own", m)).read() for m in members)
    check("backup_never_contains_the_owner_private_key_or_the_drill_key",
          priv_text.encode() not in blob and L.encode_key(priv).replace("-", "").encode() not in blob.replace(b"-", b"") and
          frappe.utils.password.get_decrypted_password(B.SETTINGS, B.SETTINGS, "drill_key").encode() not in blob)
    check("drill_key_is_not_on_the_target_either", not any(frappe.utils.password.get_decrypted_password(B.SETTINGS, B.SETTINGS, "drill_key").encode() in open(os.path.join(target_dir, n), "rb").read() for n in tgt.names()))

    # ---- 3. restore drill (stand-in runner: validates the dump itself) PASS, then tampered file FAIL + alert
    class StandIn:
        def run(self, parts):
            dump = gzip.open(parts["db"]).read()
            assert b"CREATE TABLE `tabGL Entry`" in dump and b"INSERT INTO" in dump
            return dict(B.metrics(), login_ok=True)

    check("drill_PASS_on_the_latest_backup_standin_runner", B.run_drill(runner=StandIn()) is True and frappe.db.get_value(B.RUN, {"kind": "Drill"}, "status", order_by="creation desc") == "Success")

    class BadRunner:
        def run(self, parts):
            return dict(B.metrics(), login_ok=False, gl_balance=12.5)

    w0 = n_wa()
    check("drill_FAIL_when_checks_fail_and_alerts_the_owner", B.run_drill(runner=BadRunner()) is False and n_wa() > w0)
    status = B.settings()
    good = bytearray(raw)
    bad = bytearray(raw)
    bad[len(bad) // 2] ^= 1
    open(encp, "wb").write(bytes(bad))
    w1 = n_wa()
    check("tampered_backup_is_detected_by_the_drill_and_alerts", B.run_drill(runner=StandIn()) is False and n_wa() > w1 and "checksum" in (frappe.db.get_value(B.RUN, {"kind": "Drill"}, "error", order_by="creation desc") or ""))
    open(encp, "wb").write(bytes(good))

    # ---- 4. failure raises the alert (no owner key, unreachable target)
    w2 = n_wa()
    B.apply_settings({"target_path": "/proc/forbidden/x"}, OWNER)
    check("failed_backup_is_recorded_and_alerts", B.run_backup() is None and n_wa() > w2 and frappe.db.get_value(B.RUN, {"kind": "Backup"}, "status", order_by="creation desc") == "Failed")
    B.apply_settings({"target_path": target_dir}, OWNER)

    # ---- 5. retention prunes (owner settings respected)
    import datetime
    base = name[: -len("20000101-000000")]
    for i, day in enumerate(("20260101", "20260102", "20260103", "20260104")):
        for ext in (".enc", ".json"):
            shutil.copyfile(os.path.join(target_dir, name + ext), os.path.join(target_dir, f"{base}{day}-020000{ext}"))
    B.apply_settings({"keep_daily": 2, "keep_weekly": 0, "keep_monthly": 0}, OWNER)
    gone = B.prune()
    left = [n for n, _d in B.backups(B.LocalTarget(target_dir))]
    check("retention_pruned_the_old_ones_and_kept_the_newest_two_days", len(gone) == 3 and name in left and len(left) == 2 and f"{base}20260104-020000" in left and not [x for x in os.listdir(target_dir) if x.endswith(".json") and x[:-5] not in left])
    B.apply_settings({"keep_daily": 14, "keep_weekly": 8, "keep_monthly": 12}, OWNER)

    # ---- 6. lateness and a stopped job
    frappe.db.sql("update `tabPARIS Backup Run` set finished_at = %s where kind='Backup' and status='Success'", (frappe.utils.add_to_date(frappe.utils.now_datetime(), hours=-30),))
    for k in frappe.cache.get_keys("paris_backup_alert:backup_late*") or []:
        frappe.cache.delete_value(k)
    w3 = n_wa()
    probs = B.check_late()
    check("late_backup_alerts_the_owner", "backup_late" in probs and n_wa() > w3)
    sjt = frappe.db.get_value("Scheduled Job Type", {"method": B.JOB}, "name")
    if sjt:
        frappe.db.set_value("Scheduled Job Type", sjt, "stopped", 1)
    probs = B.check_late()
    check("stopped_or_missing_job_is_found_not_silent", any(p in probs for p in ("job_stopped", "job_missing")))
    if sjt:
        frappe.db.set_value("Scheduled Job Type", sjt, "stopped", 0)

    # ---- 7. scope / attack tests: a System Manager, a cashier, Guest
    B.apply_settings({"enabled": 1}, OWNER)
    for who in (SM, CASHIER, "Guest"):
        frappe.set_user(who)
        a0 = n_wa() if who == SM else None
        e1 = raises(lambda: B.save_settings(enabled=0), frappe.PermissionError)
        e2 = raises(lambda: B.status_card(), frappe.PermissionError)
        e3 = raises(lambda: B.download_backup(name), frappe.PermissionError)
        frappe.set_user("Administrator")
        check(f"{'system_manager' if who == SM else who.split('@')[0].lower()}_cannot_change_settings_read_card_or_download", e1 and e2 and e3)
        if who == SM:
            check("refused_system_manager_attempt_alerts_the_owner_and_is_logged", n_wa() > a0 and frappe.db.count("PARIS Audit Log", {"event": "backup_alert", "outcome": "refused", "user": SM}) >= 1)
    check("job_stays_enabled_after_the_attacks", B.settings()["enabled"] == 1)
    frappe.set_user(SM)

    def desk_save():
        d = frappe.get_doc(B.SETTINGS)
        d.flags.ignore_permissions = True          # even a server-side save with permission checks off (script, import)
        d.enabled = 0
        d.save()
    e = raises(desk_save, frappe.PermissionError)
    def run_insert():
        d = frappe.get_doc({"doctype": B.RUN, "kind": "Backup", "status": "Success", "backup_name": "forged"})
        d.flags.ignore_permissions = True
        d.insert()
    e2 = raises(run_insert, frappe.PermissionError)
    frappe.set_user("Administrator")
    frappe.db.rollback()
    check("settings_save_and_forged_run_rows_refused_even_without_permission_checks", e and e2 and B.settings()["enabled"] == 1 and not frappe.db.exists(B.RUN, {"backup_name": "forged"}))
    check("whatsapp_queue_rows_are_pending_not_sent", frappe.db.count("PARIS WhatsApp Message", {"message": ["like", "PARIS backup:%"], "status": ["!=", "Pending"]}) == 0)
    # path traversal in a download name
    frappe.set_user(OWNER)
    check("download_name_must_be_a_known_backup", raises(lambda: B.download_backup("../../etc/passwd"), frappe.ValidationError) and raises(lambda: B.download_backup("paris-x-20200101-000000"), frappe.ValidationError))
    # ---- 8. the owner: card, download (encrypted), disabling the job is logged and alerted
    card = B.status_card()
    check("owner_status_card_shows_last_success_size_and_drill_result", card["last_size"] and card["last_drill"] and card["last_drill"]["result"] in ("PASS", "FAIL") and card["retention"] == [14, 8, 12])
    frappe.response.clear()
    B.download_backup(name)
    check("owner_download_is_the_encrypted_file_only", frappe.response.get("filecontent", b"")[:8] == L.MAGIC and frappe.response.get("filename") == name + ".enc")
    w4 = n_wa()
    B.save_settings(enabled=0)
    frappe.set_user("Administrator")
    check("owner_disabling_the_job_is_logged_and_alerted", B.settings()["enabled"] == 0 and n_wa() > w4)
finally:
    frappe.set_user("Administrator")
    OW.owner_account = orig_owner
    shutil.rmtree(tmp, ignore_errors=True)
    try:
        frappe.db.rollback()
        frappe.db.sql("update `tabSingles` set value='0' where doctype=%s and field='enabled'", (B.SETTINGS,))
        frappe.db.commit()
    except Exception as exc:  # noqa: BLE001
        print("INFO cleanup:", str(exc)[:100])
print("CHECK b1 script_finished=" + ("PASS" if RES and all(ok for _n, ok in RES) else "FAIL"))
