"""B2 / D-103 + D-104 runtime checks on a real site (bench console, whole file as one module). Fake data, fake keys, two fake local targets (and one in-process fake S3 on loopback):
no network, no real account. Prints CHECK b2 <name>=PASS|FAIL. Nothing here prints a key or a secret."""
import datetime
import gzip
import hashlib
import http.server
import json
import os
import shutil
import tempfile
import threading
import time
import urllib.parse

import frappe

from paris_erp import backup as B
from paris_erp import backup_logic as L
import paris_erp.owner as OW

OWNER, SM, CASHIER = "b2.owner@example.com", "b2.sm@example.com", "b2.cashier@example.com"
FAKE_ACCESS, FAKE_SECRET = "FAKEKEYID-B2-0001", "fake-secret-value-for-b2-tests-0002"
RES = []


def check(name, ok):
    RES.append((name, bool(ok)))
    print(f"CHECK b2 {name}={'PASS' if ok else 'FAIL'}")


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
        d = frappe.get_doc({"doctype": "User", "email": email, "first_name": "B2 " + role, "send_welcome_email": 0, "roles": [{"role": role}]})
        d.flags.ignore_permissions = True
        d.insert()
    frappe.db.commit()


def n_wa():
    return frappe.db.count("PARIS WhatsApp Message", {"status": "Pending", "message": ["like", "PARIS backup:%"]})


def clear_alert_cache():
    for k in frappe.cache.get_keys("paris_backup_alert:*") or []:
        frappe.cache.delete_value(k)


def n_wa_like(text):
    return frappe.db.count("PARIS WhatsApp Message", {"status": "Pending", "message": ["like", f"PARIS backup:%{text}%"]})


def fake_dump(tmpdir):
    db = os.path.join(tmpdir, "db.sql.gz")
    with gzip.open(db, "wb") as f:
        f.write(b"CREATE TABLE `tabGL Entry` (x int);\nINSERT INTO `tabGL Entry` VALUES (1);\n")
    cfg = os.path.join(tmpdir, "frappe-conf.json")
    with open(cfg, "w") as f:
        json.dump({"db_name": "fake"}, f)
    return {"db": db, "config": cfg}


class StandIn:
    opened = []

    def run(self, parts):
        assert b"CREATE TABLE `tabGL Entry`" in gzip.open(parts["db"]).read()
        StandIn.opened.append(1)
        return dict(B.metrics(), login_ok=True, secret_ok=True)


def bk(**kw):
    time.sleep(1.1)                                  # backup names carry the second
    return B.run_backup(dump=fake_dump, **kw)


def last_row(kind, field):
    return frappe.db.get_value(B.RUN, {"kind": kind}, field, order_by="creation desc")


def fresh(tag):
    """New empty target folders, no old rows, no alert dedupe: every scenario starts clean."""
    frappe.db.sql("delete from `tabPARIS Backup Run`")
    frappe.db.commit()
    clear_alert_cache()
    a, b = os.path.join(tmp, tag + "-a"), os.path.join(tmp, tag + "-b")
    B.apply_settings({"target_type": "Local", "target_path": a, "target2_type": "Local", "target2_path": b}, OWNER)
    frappe.db.commit()
    return a, b


def seed_copy(src_dir, dst_dir, name, new_name):
    for ext in (".enc", ".json"):
        shutil.copyfile(os.path.join(src_dir, name + ext), os.path.join(dst_dir, new_name + ext))


# ---- an in-process fake S3 on loopback (only a request signed with the fake access key is served) -------------------------------------------------
class FakeS3(http.server.BaseHTTPRequestHandler):
    store, seen_auth, log = {}, [], []

    def log_message(self, *a):
        pass

    def _send(self, code, body=b"", headers=None):
        self.send_response(code)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _go(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else b""
        a = self.headers.get("Authorization", "")
        FakeS3.log.append(f"{self.command} {urllib.parse.urlsplit(self.path).path[:60]}")
        FakeS3.seen_auth.append(("Credential=" + FAKE_ACCESS + "/") in a)
        if ("Credential=" + FAKE_ACCESS + "/") not in a or FAKE_SECRET in a:
            return self._send(403, b"<Error><Code>InvalidAccessKeyId</Code></Error>")
        u = urllib.parse.urlsplit(self.path)
        parts = urllib.parse.unquote(u.path).lstrip("/").split("/", 1)
        key = parts[1] if len(parts) > 1 else ""
        if self.command == "PUT":
            FakeS3.store[key] = body
            return self._send(200, b"", {"ETag": '"' + hashlib.md5(body).hexdigest() + '"'})
        if self.command == "DELETE":
            FakeS3.store.pop(key, None)
            return self._send(204)
        if key:
            if key not in FakeS3.store:
                return self._send(404, b"<Error><Code>NoSuchKey</Code></Error>")
            v = FakeS3.store[key]
            return self._send(200, v, {"ETag": '"' + hashlib.md5(v).hexdigest() + '"'})
        q = dict(urllib.parse.parse_qsl(u.query))
        xml = "<ListBucketResult xmlns='http://s3.amazonaws.com/doc/2006-03-01/'>" + "".join(
            f"<Contents><Key>{k}</Key><Size>{len(v)}</Size></Contents>" for k, v in sorted(FakeS3.store.items()) if k.startswith(q.get("prefix", ""))) + "<IsTruncated>false</IsTruncated></ListBucketResult>"
        return self._send(200, xml.encode())

    do_GET = do_PUT = do_DELETE = do_HEAD = _go


tmp = tempfile.mkdtemp(prefix="b2test-")
orig_owner, orig_enqueue, orig_shift = OW.owner_account, frappe.enqueue, B.shift_state
srv = None
try:
    frappe.set_user("Administrator")
    user(OWNER, "System Manager")
    user(SM, "System Manager")
    user(CASHIER, "Sales User")
    OW.owner_account = lambda: OWNER
    priv_text, pub_text, _sa, _sb = B.new_owner_key()
    priv = L.decode_key(priv_text)
    frappe.set_user(OWNER)
    B.save_settings(enabled=1, run_time="02:00", owner_public_key=pub_text, drill_enabled=1, target_type="Local", target_path=os.path.join(tmp, "x"))
    frappe.set_user("Administrator")

    # ---- defaults (D-103 / D-104)
    s = B.settings()
    check("defaults_6_hour_interval_after_last_shift_2_day_intraday", s["interval_hours"] == 6 and s["after_last_shift"] == 1 and s["intraday_hours"] == 48)
    check("defaults_second_target_7_4_6_quota_8GB", (s["keep2_daily"], s["keep2_weekly"], s["keep2_monthly"], s["quota2_gb"]) == (7, 4, 6, 8.0))
    check("bad_interval_quota_and_endpoint_are_rejected", raises(lambda: B.apply_settings({"interval_hours": 0}, OWNER), frappe.ValidationError) and
          raises(lambda: B.apply_settings({"interval_hours": 25}, OWNER), frappe.ValidationError) and raises(lambda: B.apply_settings({"quota2_gb": 0}, OWNER), frappe.ValidationError) and
          raises(lambda: B.apply_settings({"s3_endpoint": "http://example.com"}, OWNER), frappe.ValidationError) and raises(lambda: B.apply_settings({"target2_type": "Dropbox"}, OWNER), frappe.ValidationError))

    # ---- 1. one backup goes to BOTH targets, each verified on its own
    a, b = fresh("one")
    r = bk()
    ra, rb = frappe.get_doc(B.RUN, r) if r else None, frappe.db.get_value(B.RUN, {"kind": "Copy"}, ["status", "sha256", "size", "target_slot"], as_dict=True)
    na = B.backups(B.LocalTarget(a))
    nb = B.backups(B.LocalTarget(b))
    name = na[-1][0] if na else None
    check("backup_lands_on_both_targets_encrypted", bool(name) and [n for n, _d in nb] == [name] and open(os.path.join(b, name + ".enc"), "rb").read(8) == L.MAGIC)
    check("each_target_has_its_own_success_row_with_the_same_checksum", bool(ra) and ra.status == "Success" and bool(rb) and rb.status == "Success" and rb.target_slot == 2 and rb.sha256 == ra.sha256 and
          L.sha256_file(os.path.join(a, name + ".enc")) == ra.sha256 == L.sha256_file(os.path.join(b, name + ".enc")))
    L.open_file(os.path.join(b, name + ".enc"), os.path.join(tmp, "from2.tar"), priv, expect_name=name)
    check("the_owner_key_opens_the_copy_from_the_second_target", os.path.getsize(os.path.join(tmp, "from2.tar")) > 0)
    check("clean_state_has_no_problems", [p for p in B.check_late() if p.startswith(("backup", "job_", "quota"))] == [])
    # XB2_1 (RB2 m3): a Local second location is a folder on this same server: the owner's card says so
    frappe.set_user(OWNER)
    card = B.status_card()
    frappe.set_user("Administrator")
    check("m3_card_warns_when_the_second_location_is_on_this_server", bool((card.get("second") or {}).get("warning")) and "same server" in (card["second"]["warning"] or ""))


    # ---- 2. second target missing -> alert
    clear_alert_cache()
    w = n_wa()
    for ext in (".enc", ".json"):
        os.rename(os.path.join(b, name + ext), os.path.join(tmp, "hold2" + ext))
    probs = B.check_late()
    check("second_target_missing_backup_alerts_and_the_first_is_not_blamed", "backup2_missing" in probs and "backup_missing" not in probs and n_wa() > w)
    for ext in (".enc", ".json"):
        os.rename(os.path.join(tmp, "hold2" + ext), os.path.join(b, name + ext))
    clear_alert_cache()
    check("second_target_restored_is_clean_again", "backup2_missing" not in B.check_late())

    # ---- 3. second target tampered (same size, one bit) -> alert; drill from it fails and alerts
    good = open(os.path.join(b, name + ".enc"), "rb").read()
    bad = bytearray(good)
    bad[len(bad) // 2] ^= 1
    open(os.path.join(b, name + ".enc"), "wb").write(bytes(bad))
    clear_alert_cache()
    w = n_wa()
    probs = B.check_late()
    check("second_target_tampered_object_alerts_without_downloading", "backup2_tampered" in probs and "backup_tampered" not in probs and n_wa() > w)
    w = n_wa()
    StandIn.opened.clear()
    check("drill_from_the_tampered_second_target_FAILS_and_alerts", B.run_drill(runner=StandIn(), slot=2) is False and not StandIn.opened and n_wa() > w)
    open(os.path.join(b, name + ".enc"), "wb").write(good)
    # the first target tampered the same way
    goodA = open(os.path.join(a, name + ".enc"), "rb").read()
    badA = bytearray(goodA)
    badA[len(badA) // 2] ^= 1
    open(os.path.join(a, name + ".enc"), "wb").write(bytes(badA))
    clear_alert_cache()
    check("first_target_tampered_object_alerts_too", "backup_tampered" in B.check_late())
    open(os.path.join(a, name + ".enc"), "wb").write(goodA)

    # ---- 4. the monthly drill alternates and proves a restore from the second location
    frappe.db.sql("delete from `tabPARIS Backup Run` where kind = 'Drill'")
    frappe.db.commit()
    StandIn.opened.clear()
    r1, r2, r3 = (B.run_drill(runner=StandIn()) for _ in range(3))
    slots = [x[0] for x in frappe.db.sql("select target_slot from `tabPARIS Backup Run` where kind='Drill' order by creation")]
    check("drill_alternates_first_second_first", r1 is True and r2 is True and r3 is True and slots == [1, 2, 1])
    check("a_restore_from_the_second_target_passed", frappe.db.exists(B.RUN, {"kind": "Drill", "target_slot": 2, "status": "Success"}) is not None and len(StandIn.opened) == 3)

    # ---- XB2_1 (RB2 m1): a failed drill is retried on the SAME target, and each target has its own "no passing drill in 70 days" alert
    a, b = fresh("m1")
    bk()
    n1 = B.backups(B.LocalTarget(a))[-1][0]
    good1 = open(os.path.join(a, n1 + ".enc"), "rb").read()
    bad1 = bytearray(good1)
    bad1[len(bad1) // 2] ^= 1
    open(os.path.join(a, n1 + ".enc"), "wb").write(bytes(bad1))
    StandIn.opened.clear()
    f1 = B.run_drill(runner=StandIn())
    open(os.path.join(a, n1 + ".enc"), "wb").write(good1)
    f2 = B.run_drill(runner=StandIn())
    f3 = B.run_drill(runner=StandIn())
    slots = [x[0] for x in frappe.db.sql("select target_slot from `tabPARIS Backup Run` where kind='Drill' order by creation")]
    check("m1_after_a_failed_drill_the_same_target_is_tried_again_then_alternation", f1 is False and f2 is True and f3 is True and slots == [1, 1, 2])
    clear_alert_cache()
    now0 = frappe.utils.now_datetime()
    p80 = B.check_late(now0 + datetime.timedelta(days=80))
    clear_alert_cache()
    p50 = B.check_late(now0 + datetime.timedelta(days=50))
    clear_alert_cache()
    p0 = B.check_late()
    check("m1_first_target_no_passing_drill_in_70_days_alerts", "drill1_late" in p80 and n_wa_like("FIRST backup location succeeded") > 0)
    check("m1_first_target_drill_alert_waits_70_days_and_the_first_month", "drill1_late" not in p50 and "drill1_late" not in p0)

    # ---- XB2_1 (RB2 m5 a): N1 on the SECOND target's drill: the newest copy deleted, an older one kept -> the drill FAILS (no roll back to old data)
    a, b = fresh("m5a")
    bk()
    bk()
    names2 = [n for n, _d in B.backups(B.LocalTarget(b))]
    for ext in (".enc", ".json"):
        os.remove(os.path.join(b, names2[-1] + ext))
    StandIn.opened.clear()
    w = n_wa()
    r5 = B.run_drill(runner=StandIn(), slot=2)
    check("m5_drill_from_the_second_target_with_its_newest_copy_deleted_FAILS_and_alerts",
          len(names2) == 2 and r5 is False and not StandIn.opened and "newest" in (last_row("Drill", "error") or "") and n_wa() > w)

    # ---- XB2_1 (RB2 m3): the second location must be another place than the first
    a, b = fresh("same")
    check("m3_second_folder_equal_to_the_first_is_refused", raises(lambda: B.apply_settings({"target2_path": a}, OWNER), frappe.ValidationError) and
          raises(lambda: B.apply_settings({"target2_path": a + "/"}, OWNER), frappe.ValidationError) and
          raises(lambda: B.apply_settings({"target2_path": os.path.join(a, "..", os.path.basename(a))}, OWNER), frappe.ValidationError) and B.settings()["target2_path"] == b)
    check("m3_first_folder_moved_onto_the_second_is_refused", raises(lambda: B.apply_settings({"target_path": b}, OWNER), frappe.ValidationError) and B.settings()["target_path"] == a)
    check("m3_default_folders_cannot_be_made_the_same", raises(lambda: B.apply_settings({"target_path": "", "target2_path": frappe.get_site_path("private", "paris_backup_target")}, OWNER), frappe.ValidationError))
    B.apply_settings({"target2_path": b + "-other"}, OWNER)
    check("m3_a_different_folder_is_accepted", B.settings()["target2_path"] == b + "-other")

    # ---- XB2_1 (RB2 m2): every change that moves or thins a backup location alerts the owner (not only an audit row)
    a, b = fresh("m2")
    for key, val in (("target2_path", b + "-moved"), ("s3_prefix", "moved/"), ("s3_region", "eu-central-003"), ("quota2_gb", 7.5), ("target_path", a + "-moved"), ("intraday_hours", 24)):
        w = n_wa_like("Backup settings changed by")
        B.apply_settings({key: val}, OWNER)
        check(f"m2_change_of_{key}_alerts_the_owner", n_wa_like("Backup settings changed by") > w and n_wa_like(key) > 0)
    w = n_wa_like("Backup settings changed by")
    B.apply_settings({"intraday_hours": 48}, OWNER)
    check("m2_a_higher_intraday_hours_is_not_a_shrink_no_alert", n_wa_like("Backup settings changed by") == w and B.settings()["intraday_hours"] == 48)
    B.apply_settings({"s3_prefix": "", "s3_region": "", "quota2_gb": 8}, OWNER)

    # ---- 5. a failure on EITHER target alerts the owner
    a, b = fresh("fail2")
    clear_alert_cache()
    w = n_wa()
    B.apply_settings({"target2_path": "/proc/forbidden/x"}, OWNER)
    r = bk()
    check("second_target_failure_alerts_and_is_recorded_first_target_still_succeeds",
          r is not None and last_row("Copy", "status") == "Failed" and last_row("Backup", "status") == "Success" and n_wa() > w and len(B.backups(B.LocalTarget(a))) == 1)
    w6 = n_wa_like("SECOND backup copy")
    r6 = bk()
    check("m6_a_second_failed_copy_the_same_day_is_recorded_but_not_alerted_again",
          r6 is not None and frappe.db.count(B.RUN, {"kind": "Copy", "status": "Failed"}) == 2 and n_wa_like("SECOND backup copy") == w6 and w6 >= 1)
    a, b = fresh("fail1")
    clear_alert_cache()
    w = n_wa()
    B.apply_settings({"target_path": "/proc/forbidden/y"}, OWNER)
    r = bk()
    check("first_target_failure_alerts_and_the_second_copy_is_still_made_and_recorded",
          r is None and last_row("Backup", "status") == "Failed" and last_row("Copy", "status") == "Success" and n_wa() > w and len(B.backups(B.LocalTarget(b))) == 1)

    # ---- 6. quota guard and the 80% alert
    a, b = fresh("quota")
    bk()
    used = sum(B.LocalTarget(b).sizes().values())
    B.apply_settings({"quota2_gb": used / 0.85 / 10 ** 9}, OWNER)
    clear_alert_cache()
    w = n_wa()
    probs = B.check_late()
    check("alert_at_80_percent_of_the_quota", "quota_warn" in probs and "quota_over" not in probs and n_wa() > w)
    B.apply_settings({"quota2_gb": used * 1.2 / 10 ** 9}, OWNER)          # room for the files already there, not for one more copy
    before_objs = set(B.LocalTarget(b).names())
    clear_alert_cache()
    w = n_wa()
    r = bk()
    check("quota_guard_refuses_an_upload_that_would_pass_the_quota_and_alerts",
          r is not None and last_row("Copy", "status") == "Failed" and "quota" in (last_row("Copy", "error") or "") and set(B.LocalTarget(b).names()) == before_objs and n_wa() > w)
    B.apply_settings({"quota2_gb": 8}, OWNER)

    # ---- 7. retention: second target 7 / 4 / 6 (owner setting), first target its own, intra-day backups kept 2 days on BOTH
    a, b = fresh("ret")
    bk()
    real = B.backups(B.LocalTarget(a))[-1][0]
    base = real[: -len("20000101-000000")]
    now_utc = datetime.datetime.utcfromtimestamp(time.time())
    intraday = [f"{base}{(now_utc - datetime.timedelta(hours=h)):%Y%m%d-%H%M%S}" for h in (3, 9, 30)]
    older = f"{base}{(now_utc - datetime.timedelta(hours=100)):%Y%m%d-%H%M%S}"
    jan = [f"{base}202601{d:02d}-020000" for d in range(1, 13)]
    for d in (a, b):
        for nm in intraday + [older] + jan:
            seed_copy(d, d, real, nm)
    B.apply_settings({"keep_daily": 1, "keep_weekly": 0, "keep_monthly": 0, "keep2_daily": 7, "keep2_weekly": 0, "keep2_monthly": 0, "intraday_hours": 48}, OWNER)
    B.prune(slot=1)
    B.prune(slot=2)
    ka, kb = [n for n, _d in B.backups(B.LocalTarget(a))], [n for n, _d in B.backups(B.LocalTarget(b))]
    check("intraday_backups_of_the_last_2_days_are_kept_on_both_targets", all(n in ka and n in kb for n in intraday + [real]))
    check("first_target_keeps_only_its_daily_rule_plus_intraday", sorted(ka) == sorted(intraday + [real]))
    kj = [n for n in kb if n in jan]
    check("second_target_retention_is_bounded_by_its_own_setting", jan[0] not in kb and 2 <= len(kj) <= 6 and len(kb) < len(jan) + 5)
    B.apply_settings({"keep_daily": 14, "keep_weekly": 8, "keep_monthly": 12, "keep2_daily": 7, "keep2_weekly": 4, "keep2_monthly": 6}, OWNER)

    # ---- 8. the schedule: a slot every 6 hours, one after the last shift closes (shift state is stubbed: no POS data is made here)
    calls = []
    frappe.enqueue = lambda method, **kw: calls.append(method)
    frappe.db.sql("delete from `tabPARIS Backup Run`")
    B.apply_settings({"enabled": 1, "interval_hours": 6, "after_last_shift": 1}, OWNER)
    frappe.db.set_single_value(B.SETTINGS, "last_attempt_at", None)
    frappe.db.set_single_value(B.SETTINGS, "last_shift_backup_for", None)
    frappe.db.commit()
    B.shift_state = lambda: (1, None)
    B.scheduled()
    check("a_due_slot_starts_one_backup", calls == ["paris_erp.backup.run_backup"])
    B.scheduled()
    check("the_same_slot_does_not_start_a_second_backup", len(calls) == 1)
    close1 = datetime.datetime(2026, 12, 12, 22, 0, 0)
    B.shift_state = lambda: (2, close1)
    B.scheduled()
    check("no_after_shift_backup_while_a_branch_still_has_an_open_shift", len(calls) == 1)
    B.shift_state = lambda: (0, close1)
    B.scheduled()
    check("last_shift_closed_everywhere_starts_one_backup", len(calls) == 2)
    B.scheduled()
    check("that_close_is_not_backed_up_twice", len(calls) == 2)
    B.shift_state = lambda: (0, close1 + datetime.timedelta(hours=1))
    B.scheduled()
    check("a_later_close_starts_another", len(calls) == 3)
    B.apply_settings({"after_last_shift": 0}, OWNER)
    B.shift_state = lambda: (0, close1 + datetime.timedelta(hours=2))
    B.scheduled()
    check("owner_can_switch_the_after_shift_backup_off", len(calls) == 3)
    B.apply_settings({"after_last_shift": 1}, OWNER)
    frappe.enqueue, B.shift_state = orig_enqueue, orig_shift
    st = B.shift_state()
    check("real_shift_state_reads_the_pos_tables", isinstance(st[0], int) and (st[1] is None or isinstance(st[1], datetime.datetime)))
    frappe.db.sql("update `tabPARIS Backup Run` set finished_at = %s where kind='Backup' and status='Success'", (frappe.utils.add_to_date(frappe.utils.now_datetime(), hours=-9),))
    clear_alert_cache()
    check("with_a_6_hour_interval_a_backup_9_hours_old_is_late", "backup_late" in B.check_late())

    # ---- 9. secrets: owner-only, never printed or stored anywhere readable
    B.set_second_target_secrets(FAKE_ACCESS, FAKE_SECRET)
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeS3)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    a, b = fresh("s3")
    B.apply_settings({"target2_type": "S3", "s3_endpoint": f"http://127.0.0.1:{srv.server_port}", "s3_bucket": "paris-bk", "s3_region": "auto", "s3_prefix": "paris/", "target2_path": ""}, OWNER)
    r = bk()
    print("INFO S3 copy:", last_row("Copy", "status"), (last_row("Copy", "error") or "")[:300], "| requests:", FakeS3.log[:12])
    check("S3_second_target_takes_the_backup_through_the_adapter_and_it_is_verified", r is not None and last_row("Copy", "status") == "Success" and any(k.endswith(".enc") for k in FakeS3.store) and all(FakeS3.seen_auth))
    check("S3_objects_are_the_same_encrypted_bytes", all(v[:8] == L.MAGIC for k, v in FakeS3.store.items() if k.endswith(".enc")))
    StandIn.opened.clear()
    check("drill_from_the_S3_second_target_passes", B.run_drill(runner=StandIn(), slot=2) is True and len(StandIn.opened) == 1)
    clear_alert_cache()
    check("S3_check_is_clean", not [p for p in B.check_late() if p.startswith("backup2") or p.startswith("quota")])
    frappe.set_user(OWNER)
    card = B.status_card()
    frappe.set_user("Administrator")
    check("m3_card_has_no_same_server_warning_for_an_S3_second_location", (card.get("second") or {}).get("type") == "S3" and not (card["second"].get("warning")))
    nm = ([k for k in FakeS3.store if k.endswith(".enc")] or ["none"])[0]
    FakeS3.store.setdefault(nm, bytes(200))
    FakeS3.store[nm] = FakeS3.store[nm][:100] + bytes([FakeS3.store[nm][100] ^ 1]) + FakeS3.store[nm][101:]
    clear_alert_cache()
    check("S3_tampered_object_is_found_by_its_fingerprint_without_a_download", "backup2_tampered" in B.check_late())

    class Leaky:
        kind = "Leaky"

        def names(self):
            return []

        def sizes(self):
            return {}

        def put(self, *a):
            raise RuntimeError(f"upload refused for key {FAKE_ACCESS} secret {FAKE_SECRET}")

    clear_alert_cache()
    bk(target2=Leaky())
    # every place a text may be kept or shown: none holds a key
    blobs = []
    blobs += [json.dumps(r, default=str) for r in frappe.get_all(B.RUN, fields=["*"], limit_page_length=0)]
    blobs += [json.dumps(r, default=str) for r in frappe.get_all("Error Log", fields=["method", "error"], limit_page_length=0)]
    blobs += [json.dumps(r, default=str) for r in frappe.get_all("Notification Log", fields=["subject", "email_content"], limit_page_length=0)]
    blobs += [json.dumps(r, default=str) for r in frappe.get_all("PARIS WhatsApp Message", fields=["message"], limit_page_length=0)]
    blobs += [json.dumps(r, default=str) for r in frappe.get_all("PARIS Audit Log", fields=["*"], limit_page_length=0)]
    blobs += [json.dumps(frappe.db.get_singles_dict(B.SETTINGS), default=str), json.dumps(B.settings(), default=str), json.dumps(frappe.get_all("Version", fields=["data"], limit_page_length=0), default=str)]
    frappe.set_user(OWNER)
    blobs.append(json.dumps(B.status_card(), default=str))
    frappe.set_user("Administrator")
    all_text = "\n".join(blobs)
    check("a_library_error_that_contains_the_keys_is_scrubbed_from_the_row_and_the_alert", last_row("Copy", "status") == "Failed" and "[redacted]" in (last_row("Copy", "error") or ""))
    check("no_key_or_secret_in_run_rows_error_log_notifications_whatsapp_audit_settings_history_or_the_card", FAKE_SECRET not in all_text and FAKE_ACCESS not in all_text)
    from frappe.utils.password import get_decrypted_password
    check("the_keys_are_stored_encrypted_and_readable_only_through_the_password_store", get_decrypted_password(B.SETTINGS, B.SETTINGS, "s3_secret_key") == FAKE_SECRET and
          frappe.db.get_singles_dict(B.SETTINGS).get("s3_secret_key") != FAKE_SECRET)
    # the keys cannot be changed or read by anyone else, nor through the ordinary settings call
    frappe.set_user(OWNER)
    B.save_settings(s3_secret_key="attacker-value-123456", s3_access_key="attacker-value-123456")
    frappe.set_user("Administrator")
    check("settings_call_ignores_the_key_fields", get_decrypted_password(B.SETTINGS, B.SETTINGS, "s3_secret_key") == FAKE_SECRET)
    for who in (SM, CASHIER, "Guest"):
        frappe.set_user(who)
        e1 = raises(lambda: B.save_second_target_secrets(access_key="attacker-key-12345", secret_key="attacker-secret-12345"), frappe.PermissionError)
        e2 = raises(lambda: B.save_settings(target2_type="None", s3_endpoint="https://evil.example.com"), frappe.PermissionError)
        frappe.set_user("Administrator")
        check(f"{who.split('@')[0].lower()}_cannot_set_the_second_location_or_its_keys", e1 and e2 and get_decrypted_password(B.SETTINGS, B.SETTINGS, "s3_secret_key") == FAKE_SECRET and B.settings()["s3_endpoint"].startswith("http://127.0.0.1"))
    check("the_bench_function_refuses_to_run_from_a_web_request", raises(lambda: (setattr(frappe.local, "request", object()), B.set_second_target_secrets("x" * 10, "y" * 10)), frappe.PermissionError))
    frappe.local.request = None

    # ---- XB2_1 (RB2 m5 b): frappe.client.get_password for the S3 secret, as a non-owner System Manager on the request route (the method Frappe really dispatches, with the override)
    hook = (frappe.get_hooks("override_whitelisted_methods") or {}).get("frappe.client.get_password") or []
    wrapped = frappe.get_attr(hook[-1]) if hook else None
    got, refused, orig_fd = None, False, frappe.local.form_dict
    frappe.set_user(SM)
    frappe.local.request = frappe._dict(method="POST", path="/api/method/frappe.client.get_password", headers={})
    frappe.local.form_dict = frappe._dict(doctype=B.SETTINGS, name=B.SETTINGS, fieldname="s3_secret_key")
    try:
        got = wrapped(doctype=B.SETTINGS, name=B.SETTINGS, fieldname="s3_secret_key") if wrapped else None
    except frappe.PermissionError:
        refused = True
    except Exception as exc:  # noqa: BLE001
        print("INFO m5b other error:", type(exc).__name__)
    finally:
        frappe.local.request, frappe.local.form_dict = None, orig_fd
        frappe.set_user("Administrator")
    check("m5_system_manager_get_password_for_the_S3_secret_is_refused", bool(wrapped) and refused and got != FAKE_SECRET)
    got = None
    try:
        got = wrapped(doctype=B.SETTINGS, name=B.SETTINGS, fieldname="s3_secret_key") if wrapped else None          # positive control: the same route works for the bench (no request)
    except Exception as exc:  # noqa: BLE001
        print("INFO m5b control error:", type(exc).__name__)
    check("m5_positive_control_the_same_route_reads_the_secret_on_the_bench", got == FAKE_SECRET)
    got = None

    # ---- XB2_1 (RB2 m5 c): a forged Copy row by a non-owner is refused, even with permission checks off
    frappe.set_user(SM)

    def forge_copy():
        d = frappe.get_doc({"doctype": B.RUN, "kind": "Copy", "status": "Success", "backup_name": "forged-copy", "target_slot": 2, "sha256": "0" * 64, "size": 1})
        d.flags.ignore_permissions = True
        d.insert()
    e5 = raises(forge_copy, frappe.PermissionError)
    frappe.set_user("Administrator")
    frappe.db.rollback()
    check("m5_forged_copy_row_by_a_non_owner_is_refused", e5 and not frappe.db.exists(B.RUN, {"backup_name": "forged-copy"}))
    frappe.set_user(OWNER)
    ok = B.save_second_target_secrets(access_key=FAKE_ACCESS, secret_key=FAKE_SECRET)
    bad_keys = raises(lambda: B.save_second_target_secrets(access_key="a b", secret_key="x"), frappe.ValidationError)
    frappe.set_user("Administrator")
    check("owner_sets_the_keys_through_his_own_call_only_a_fact_is_logged", ok == {"saved": True} and bad_keys and FAKE_SECRET not in json.dumps(frappe.get_all("PARIS Audit Log", fields=["*"], limit_page_length=0), default=str))
    B.apply_settings({"s3_endpoint": "http://127.0.0.1:9"}, OWNER)          # nothing listens there: a connection error must not name any key
    clear_alert_cache()
    bk()
    check("unreachable_S3_is_a_recorded_failure_with_no_key_in_its_text", last_row("Copy", "status") == "Failed" and FAKE_SECRET not in (last_row("Copy", "error") or "") and FAKE_ACCESS not in (last_row("Copy", "error") or ""))
finally:
    frappe.set_user("Administrator")
    frappe.local.request = None
    OW.owner_account, frappe.enqueue, B.shift_state = orig_owner, orig_enqueue, orig_shift
    if srv:
        srv.shutdown()
    shutil.rmtree(tmp, ignore_errors=True)
    try:
        frappe.db.rollback()
        frappe.db.sql("delete from `__Auth` where doctype=%s and fieldname in ('s3_access_key', 's3_secret_key')", (B.SETTINGS,))
        frappe.db.sql("update `tabSingles` set value='0' where doctype=%s and field='enabled'", (B.SETTINGS,))
        frappe.db.sql("update `tabSingles` set value='None' where doctype=%s and field='target2_type'", (B.SETTINGS,))
        frappe.db.commit()
    except Exception as exc:  # noqa: BLE001
        print("INFO cleanup:", str(exc)[:100])
print("CHECK b2 script_finished=" + ("PASS" if RES and all(ok for _n, ok in RES) else "FAIL"))
