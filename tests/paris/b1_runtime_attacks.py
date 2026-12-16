"""B1 / D-087 runtime checks on a real site (bench console, whole file as one module). Fake data only. Prints CHECK b1 <name>=PASS|FAIL.
RB1 round 1: besides the stand-in runner checks (labelled in their names) the REAL BenchDrillRunner runs here (a throwaway site is created, restored, probed and dropped; the CI
stack's database admin login is the published test value of frappe_docker pwd.yml, not a PARIS secret) and one restore with the OWNER key follows docs/features/B1.md section 5."""
import gzip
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
            sec = L.read_secrets(open(parts["secrets"]).read())          # F3: the encryption key is in the backup
            return dict(B.metrics(), login_ok=True, secret_ok=bool(sec.get("encryption_key")))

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

    # ---- RB1 F1: a backup is accepted only if its name AND SHA-256 match the owner-only Run row (red first: these used to pass)
    mpath = os.path.join(target_dir, name + ".json")
    good_man = open(mpath).read()
    calls = []

    class Spy:
        def run(self, parts):
            calls.append(1)
            return dict(B.metrics(), login_ok=True, secret_ok=True)

    def last_error():
        return frappe.db.get_value(B.RUN, {"kind": "Drill"}, "error", order_by="creation desc") or ""

    base_name = name[: -len("20261211-020000")]
    newer = base_name + "29991231-235959"
    for ext in (".enc", ".json"):
        shutil.copyfile(os.path.join(target_dir, name + ext), os.path.join(target_dir, newer + ext))
    w5 = n_wa()
    check("F1_old_backup_copied_to_a_newer_name_is_refused_by_the_drill_and_alerts", B.run_drill(runner=Spy()) is False and not calls and n_wa() > w5)
    man = json.loads(good_man)
    man["name"] = newer
    open(os.path.join(target_dir, newer + ".json"), "w").write(json.dumps(man))          # the attacker also rewrites the manifest: the Run row still does not know this name
    check("F1_renamed_old_backup_with_rewritten_manifest_is_refused", B.run_drill(runner=Spy()) is False and not calls and "recorded" in last_error())
    frappe.set_user(OWNER)
    check("F1_download_of_the_renamed_backup_is_refused", raises(lambda: B.download_backup(newer), frappe.ValidationError))
    frappe.set_user("Administrator")
    # forged content sealed to the two PUBLIC keys (anyone can do that), under the newest real name and with a matching manifest
    forged_src = os.path.join(tmp, "forged.tar")
    open(forged_src, "wb").write(b"attacker data")
    fenc = os.path.join(target_dir, newer + ".enc")
    s2 = B.settings()
    fsha = L.seal_file(forged_src, fenc, [L.decode_key(s2["owner_public_key"]), L.decode_key(s2["drill_public_key"])], L.context(newer, "2999-12-31 23:59:59"))
    open(os.path.join(target_dir, newer + ".json"), "w").write(L.manifest(newer, "2999-12-31 23:59:59", os.path.getsize(fenc), fsha, ["db"], frappe.local.site))
    check("F1_forged_backup_sealed_to_the_public_keys_is_refused", B.run_drill(runner=Spy()) is False and not calls and "recorded" in last_error())
    frappe.set_user(OWNER)
    check("F1_download_of_the_forged_backup_is_refused", raises(lambda: B.download_backup(newer), frappe.ValidationError))
    frappe.set_user("Administrator")
    for ext in (".enc", ".json"):
        os.remove(os.path.join(target_dir, newer + ext))
    # the real newest file with another backup's manifest
    open(mpath, "w").write(json.dumps(dict(json.loads(good_man), name=base_name + "20200101-000000")))
    check("F1_manifest_of_another_backup_is_refused", B.run_drill(runner=Spy()) is False and not calls)
    open(mpath, "w").write(good_man)
    check("F1_after_removing_the_attacks_the_real_backup_is_accepted_again", B.run_drill(runner=Spy()) is True and len(calls) == 1)
    # ---- RB1r1 N1: rollback by deleting the newest backup (red first: the drill used to PASS on the older file)
    old_name = base_name + "20200101-000000"
    for ext in (".enc", ".json"):
        shutil.copyfile(os.path.join(target_dir, name + ext), os.path.join(target_dir, old_name + ext))
    # R1 (RB1 round 2): make the older backup pass the manifest check (its own name, size and checksum), so only the N1 rule can stop it
    _enc_old = os.path.join(target_dir, old_name + ".enc")
    _m = json.load(open(os.path.join(target_dir, old_name + ".json")))
    open(os.path.join(target_dir, old_name + ".json"), "w").write(L.manifest(old_name, _m.get("created"), os.path.getsize(_enc_old), L.sha256_file(_enc_old), _m.get("parts", []), _m.get("site")))
    check("N1_fixture_older_backup_passes_the_manifest_check", L.verify_manifest(_enc_old, open(os.path.join(target_dir, old_name + ".json")).read(), old_name))
    old_row = B._row("Backup", "Running", old_name)
    B._finish(old_row, "Success", size=os.path.getsize(os.path.join(target_dir, name + ".enc")), sha256=L.sha256_file(os.path.join(target_dir, name + ".enc")), target="Local")
    frappe.db.sql("update `tabPARIS Backup Run` set finished_at = %s where name = %s", ("2020-01-01 02:00:00", old_row.name))
    os.rename(os.path.join(target_dir, name + ".enc"), os.path.join(tmp, "hold.enc"))
    os.rename(os.path.join(target_dir, name + ".json"), os.path.join(tmp, "hold.json"))
    calls.clear()
    w6 = n_wa()
    check("N1_drill_FAILS_and_alerts_when_the_newest_backup_was_deleted_from_the_target", B.run_drill(runner=Spy()) is False and not calls and n_wa() > w6 and "newest" in last_error())
    w7 = n_wa()
    for k in frappe.cache.get_keys("paris_backup_alert:backup_missing*") or []:
        frappe.cache.delete_value(k)
    check("N1_daily_check_finds_the_missing_newest_backup_and_alerts", "backup_missing" in B.check_late() and n_wa() > w7)
    os.rename(os.path.join(tmp, "hold.enc"), os.path.join(target_dir, name + ".enc"))
    os.rename(os.path.join(tmp, "hold.json"), os.path.join(target_dir, name + ".json"))
    for ext in (".enc", ".json"):
        os.remove(os.path.join(target_dir, old_name + ext))
    frappe.db.sql("delete from `tabPARIS Backup Run` where name = %s", (old_row.name,))
    check("N1_with_the_newest_back_in_place_the_drill_and_the_check_are_clean", B.run_drill(runner=Spy()) is True and "backup_missing" not in B.check_late())
    # a backup of another site in the same folder is not listed (M6)
    for ext in (".enc", ".json"):
        shutil.copyfile(os.path.join(target_dir, name + ext), os.path.join(target_dir, "paris-another-site.example-29991231-235959" + ext))
    check("M6_backups_of_another_site_are_not_listed_or_pruned", [n for n, _d in B.backups(B.LocalTarget(target_dir))] == [name])
    for ext in (".enc", ".json"):
        os.remove(os.path.join(target_dir, "paris-another-site.example-29991231-235959" + ext))

    # ---- RB1 F3: the encryption key is inside the sealed backup; the config copy still has none
    L.open_file(encp, os.path.join(tmp, "own2.tar"), priv, expect_name=name)
    with tarfile.open(os.path.join(tmp, "own2.tar")) as t:
        t.extractall(os.path.join(tmp, "own2"))
    sec = L.read_secrets(open(os.path.join(tmp, "own2", [m for m in os.listdir(os.path.join(tmp, "own2")) if m.startswith("secrets__")][0])).read())
    check("F3_encryption_key_is_in_the_sealed_backup", bool(sec.get("encryption_key")) and sec["encryption_key"] == (frappe.conf.get("encryption_key") or sec["encryption_key"]))
    check("F3_encryption_key_is_not_on_the_target_in_clear", not any(sec["encryption_key"].encode() in open(os.path.join(target_dir, n), "rb").read() for n in tgt.names()))
    check("F3_probe_decrypts_a_stored_secret_on_the_live_site", B._secret_ok() is True)

    # ---- RB1 F2: the REAL runner (throwaway site) once with the drill key, once with the owner key following docs/features/B1.md section 5
    frappe.conf["paris_backup_drill_db_root_user"] = frappe.conf.get("paris_backup_drill_db_root_user") or "root"
    frappe.conf["paris_backup_drill_db_root_password"] = frappe.conf.get("paris_backup_drill_db_root_password") or "admin"
    sites_dir = os.path.join(frappe.utils.get_bench_path(), "sites")
    runner = B.BenchDrillRunner()
    real_ok = B.run_drill(runner=runner)
    row_err = frappe.db.get_value(B.RUN, {"kind": "Drill"}, "error", order_by="creation desc") or ""
    print("INFO real drill:", "ok" if real_ok else row_err[:200])
    check("F2_real_BenchDrillRunner_drill_with_the_drill_key_PASSES", real_ok is True)
    check("F2_throwaway_site_is_gone_after_the_real_drill", not os.path.exists(os.path.join(sites_dir, runner.site)) and not [d for d in os.listdir(sites_dir) if d.startswith("paris-drill-")])
    arch = os.path.join(frappe.utils.get_bench_path(), "archived", "sites")
    left_arch = lambda: [d for d in (os.listdir(arch) if os.path.isdir(arch) else []) if d.startswith("paris-drill-")]  # noqa: E731
    check("N2_no_copy_of_the_drill_site_is_left_in_archived_sites_after_the_real_drill", not left_arch())
    try:
        mt = json.load(open(os.path.join(tmp, "own2", [m for m in os.listdir(os.path.join(tmp, "own2")) if m.startswith("metrics__")][0])))
        parts = {m.split("__", 1)[0]: os.path.join(tmp, "own2", m) for m in os.listdir(os.path.join(tmp, "own2"))}
        runner2 = B.BenchDrillRunner()
        restored = runner2.run(parts)
        ok2, bad2 = L.drill_checks(mt["before"], restored, mt["after"])
        print("INFO owner-key restore failed checks:", bad2)
    except Exception as exc:  # noqa: BLE001
        ok2, runner2 = False, None
        print("INFO owner-key restore error:", str(exc)[:200])
    check("F2_restore_with_the_owner_key_into_a_throwaway_site_passes_the_checks", ok2 is True)
    check("F2_that_throwaway_site_is_gone_too", runner2 is not None and not os.path.exists(os.path.join(sites_dir, runner2.site)))
    check("N2_no_copy_of_the_owner_key_drill_site_is_left_in_archived_sites", runner2 is not None and not left_arch())
    check("F2_the_restored_site_decrypted_a_stored_secret_with_the_backed_up_key", ok2 is True and restored.get("secret_ok") is True)

    # ---- 4. failure raises the alert (no owner key, unreachable target)
    w2 = n_wa()
    B.apply_settings({"target_path": "/proc/forbidden/x"}, OWNER)
    check("failed_backup_is_recorded_and_alerts", B.run_backup() is None and n_wa() > w2 and frappe.db.get_value(B.RUN, {"kind": "Backup"}, "status", order_by="creation desc") == "Failed")
    B.apply_settings({"target_path": target_dir}, OWNER)

    # ---- 5. retention prunes (owner settings respected)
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
    # ---- RB1 M4 (D-097): an explicit grant of BKP-VIEW to someone else works through the same check (the grant store is not built: the grant is simulated at the one place it will live)
    import paris_erp.capabilities as CP
    import paris_erp.audit_log as AL
    orig_granted, orig_auth = CP._granted, AL.auth_method
    AL.auth_method = lambda: "cookie"          # the grantee works in his own cookie session (a bench console session is never an explicit grantee's)
    CP._granted = lambda u, c, sc: u == CASHIER and c == "BKP-VIEW"
    frappe.set_user(CASHIER)
    granted_ok = not raises(lambda: B.status_card(), Exception)
    refused_other = raises(lambda: B.save_settings(enabled=0), frappe.PermissionError)
    frappe.set_user(SM)
    sm_still_refused = raises(lambda: B.status_card(), frappe.PermissionError)
    CP._granted = orig_granted
    frappe.set_user("Administrator")
    check("M4_owner_grant_of_BKP_VIEW_lets_that_person_read_the_card_only", granted_ok and refused_other and sm_still_refused)
    frappe.set_user(CASHIER)
    check("M4_without_the_grant_the_person_is_refused_again", raises(lambda: B.status_card(), frappe.PermissionError))
    frappe.set_user("Administrator")
    AL.auth_method = orig_auth

    # ---- RB1 M1: the owner in his own cookie session WITHOUT step-up is refused at all three entry points; with step-up he is allowed (the session kind and the step-up answer are
    # set at the two places has_capability reads them; a real browser/passkey step-up cannot run in CI)
    import paris_erp.stepup as SU
    o_auth, o_needed = AL.auth_method, SU.needed
    AL.auth_method, SU.needed = (lambda: "cookie"), (lambda: True)
    frappe.set_user(OWNER)
    no_step = [raises(lambda: B.save_settings(enabled=0), frappe.PermissionError), raises(lambda: B.status_card(), frappe.PermissionError), raises(lambda: B.download_backup(name), frappe.PermissionError)]
    SU.needed = lambda: False
    stepped = not raises(lambda: B.status_card(), Exception)
    AL.auth_method, SU.needed = o_auth, o_needed
    frappe.set_user("Administrator")
    check("M1_owner_cookie_session_without_step_up_is_refused_for_settings_card_and_download", all(no_step))
    check("M1_owner_cookie_session_with_step_up_is_allowed", stepped)
    B.apply_settings({"enabled": 1}, OWNER)
    frappe.set_user(OWNER)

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
