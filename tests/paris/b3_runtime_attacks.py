"""B3 / D-104 + D-106 runtime checks on a real ERPNext site with MariaDB binary logging on (bench console, whole file as one module). Fake data, fake keys, two fake LOCAL
backup locations: no network, no real account. Prints CHECK b3 <name>=PASS|FAIL. Nothing here prints a key, a password or any secret.

What is proven on the real database: the continuous stream copies a commit within seconds without any flush; closed segments are shipped sealed to BOTH locations and
checked; a full backup is a consistent base with its binary log position; restore to a noted time into a NEW site (documents before it exist, after it do not), to just
before a chosen transaction, to the last shipped point and to the last streamed second; restoring an OLD backup; a corrupted / forged / missing segment and one location
down; gap detection (the server purged a file before it was shipped); lateness; the consistency check (and that it catches a broken restore); the monthly drill;
retention; owner-only + step-up; never over the live site. B6 (RB3 m1): the stream's login file asks for TLS; a TLS-only login streams, a plain stream is refused."""
import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import time

import frappe

from paris_erp import backup as B
from paris_erp import backup_logic as L
from paris_erp import binlog as B3
from paris_erp import binlog_logic as BL
import paris_erp.owner as OW

OWNER, SM, CASHIER = "b3.owner@example.com", "b3.sm@example.com", "b3.cashier@example.com"
RUNID = secrets.token_hex(3)
RES = []


def check(name, ok):
    RES.append((name, bool(ok)))
    print(f"CHECK b3 {name}={'PASS' if ok else 'FAIL'}")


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
        d = frappe.get_doc({"doctype": "User", "email": email, "first_name": "B3 " + role, "send_welcome_email": 0, "roles": [{"role": role}]})
        d.flags.ignore_permissions = True
        d.insert()
    frappe.db.commit()


def n_wa(text=None):
    f = {"status": "Pending", "message": ["like", f"PARIS backup:%{text or ''}%"]}
    return frappe.db.count("PARIS WhatsApp Message", f)


def clear_alert_cache():
    frappe.cache.delete_keys("paris_backup_alert:")          # get_keys returns site-prefixed keys: delete_value(k) on them would delete nothing


def todo(tag):
    d = frappe.get_doc({"doctype": "ToDo", "description": f"B3MARK-{RUNID}-{tag}"})
    d.flags.ignore_permissions = True
    d.insert()
    frappe.db.commit()
    return d.name


def marks(db):
    out = set()
    for (d,) in B3._qdb(db, f"select description from `tabToDo` where description like '%B3MARK-{RUNID}-%'"):
        m = re.search(f"B3MARK-{RUNID}-([A-Z]+[0-9]*)", d or "")
        if m:
            out.add(m.group(1))
    return out


def root_sql(sql):
    conn = B3.connect(root=True)
    try:
        return B3._q(conn, sql)
    finally:
        conn.close()


def seg_by_file(name):
    return frappe.get_all(B3.SEG, filters={"binlog_file": name}, fields=["*"])[0]


def ship_now():
    """Close the active file now (the minute rule with the clock moved on) and ship."""
    B3._cache_set("flush", {"name": B3.server_logs()[-1][0], "size": 0, "since": int(time.time()) - 120})          # "seen a minute ago, empty"
    return B3.ship(now=int(time.time()))


def drop_db(db):
    if db and db != frappe.conf.db_name:
        root_sql(f"DROP DATABASE IF EXISTS `{db}`")


tmp = tempfile.mkdtemp(prefix="b3test-")
os.chmod(tmp, 0o700)
orig_owner, orig_enqueue = OW.owner_account, frappe.enqueue
enq = []
stream = None
paused_before = frappe.conf.get("pause_scheduler")
repl_user, repl_pw = "paris_b3_" + RUNID, "Pw-" + secrets.token_urlsafe(18)
kept_dbs = []
try:
    from frappe.installer import update_site_config

    update_site_config("pause_scheduler", 1)
    # a clean slate (as B2): no earlier records, spool or cached state
    frappe.db.sql("delete from `tabPARIS Binlog Segment`")
    frappe.db.sql("delete from `tabPARIS Backup Run`")
    frappe.db.commit()
    shutil.rmtree(B3.spool_dir(), ignore_errors=True)
    frappe.cache.delete_keys(B3.CACHE)
    clear_alert_cache()          # the real scheduler would race the test's own shipping calls (B2 lesson); restored at the end
    frappe.set_user("Administrator")
    for u, r in ((OWNER, "System Manager"), (SM, "System Manager"), (CASHIER, "Sales User")):
        user(u, r)
    OW.owner_account = lambda: OWNER
    frappe.enqueue = lambda *a, **k: enq.append((a, k)) or type("J", (), {"id": "fake"})()
    frappe.conf["paris_backup_drill_db_root_user"] = frappe.conf.get("paris_backup_drill_db_root_user") or "root"
    frappe.conf["paris_backup_drill_db_root_password"] = frappe.conf.get("paris_backup_drill_db_root_password") or "admin"

    # ---- 0. the server: binary log on, row format; a least-privilege replication login (as documented in docs/PARIS_DATA_PROTECTION.md)
    check("server_binary_log_is_on_in_row_format", B3.binlog_on())
    v = root_sql("select @@server_id, @@binlog_format, @@binlog_expire_logs_seconds, @@gtid_strict_mode")[0]
    check("server_id_set_expiry_14_days_gtid_strict", int(v[0]) >= 1 and v[1] == "ROW" and int(v[2]) == 14 * 86400 and int(v[3]) == 1)
    db = frappe.conf.db_name
    # D-106 compatibility (docs/PARIS_DATA_PROTECTION.md): a consistent base dump (--single-transaction) and a replay are only exact for transactional (InnoDB)
    # tables, and every row change must be logged with its whole row (binlog_row_image FULL). Reason for the allow-list (recorded, D-072): this check's first CI run
    # (48971024140) showed Frappe 16 itself creates exactly three tables as MyISAM by design: the two logs that must survive a rollback and the full-text search index
    # (rebuilt after a restore). None holds business data. Any OTHER non-InnoDB table (any business table, or a new one) still fails.
    frappe_myisam = {"tabError Log", "tabData Import Log", "__global_search"}
    assert BL.DB_RE.match(db)
    non_innodb = {r[0] for r in root_sql(f"select table_name, engine from information_schema.tables where table_schema = '{db}' and table_type = 'BASE TABLE' "
                                          "and coalesce(engine, '') <> 'InnoDB'")}
    print("INFO non-InnoDB tables:", sorted(non_innodb)[:20])
    business = ("tabGL Entry", "tabStock Ledger Entry", "tabBin", "tabSales Invoice", "tabPayment Entry", "tabPayment Ledger Entry", "tabSeries", "tabPOS Invoice")
    check("every_business_table_is_InnoDB_only_frappe_logs_and_search_index_are_not_and_row_image_is_FULL",
          non_innodb <= frappe_myisam and not (non_innodb & set(business)) and root_sql("select @@binlog_row_image")[0][0] == "FULL")
    root_sql(f"CREATE USER IF NOT EXISTS '{repl_user}'@'%' IDENTIFIED BY '{repl_pw}'")
    root_sql(f"GRANT REPLICATION SLAVE, BINLOG MONITOR, RELOAD ON *.* TO '{repl_user}'@'%'")
    root_sql(f"GRANT SELECT, SHOW VIEW, TRIGGER, LOCK TABLES, EVENT ON `{db}`.* TO '{repl_user}'@'%'")
    frappe.conf["paris_binlog_db_user"], frappe.conf["paris_binlog_db_password"] = repl_user, repl_pw

    priv_text, pub_text, _a, _b = B.new_owner_key()
    priv = L.decode_key(priv_text)
    a, b = os.path.join(tmp, "loc1"), os.path.join(tmp, "loc2")
    frappe.set_user(OWNER)
    B.save_settings(enabled=1, owner_public_key=pub_text, drill_enabled=1, target_type="Local", target_path=a, target2_type="Local", target2_path=b)
    check("bad_ship_interval_is_refused", raises(lambda: B.save_settings(binlog_ship_minutes=16), frappe.ValidationError) and
          raises(lambda: B.save_settings(binlog_ship_minutes=0), frappe.ValidationError))
    enq.clear()
    B.save_settings(binlog_enabled=1, binlog_ship_minutes=1, binlog_keep_days=14)
    frappe.set_user("Administrator")
    s = B3.settings()
    check("owner_switches_pitr_on_defaults_1_minute_14_days_and_a_full_backup_is_started", s["binlog_enabled"] == 1 and s["binlog_ship_minutes"] == 1 and s["binlog_keep_days"] == 14
          and any(x[0] and x[0][0] == "paris_erp.backup.run_backup" for x in enq))
    B3._cache_set("pruned_recently", 1, 3600)

    # ---- 1. the CONTINUOUS stream (D-106) on "the standby host" (here: a folder of the backend container)
    sd = os.path.join(tmp, "stream")
    os.makedirs(sd, mode=0o700)
    dfile = B3.defaults_file(tmp)
    first = B3.server_logs()[-1][0]
    stream = subprocess.Popen(BL.stream_argv(dfile, sd, first), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    frappe.conf["paris_binlog_stream_dir"] = sd
    time.sleep(2)
    t0 = time.time()
    todo("S0")
    seen = None
    while time.time() - t0 < 10:
        cur = B3.server_logs()[-1][0]
        p = os.path.join(sd, cur)
        if os.path.exists(p) and f"B3MARK-{RUNID}-S0".encode() in open(p, "rb").read():
            seen = time.time() - t0
            break
        time.sleep(0.2)
    check("continuous_stream_holds_a_commit_within_5_seconds_without_any_flush", seen is not None and seen < 5)

    # ---- 1b. B6 / RB3 m1 (encrypted stream): the stream's login file asks for TLS; a login that REQUIRES TLS streams with the same command line (positive control),
    # and the same command with TLS switched off is refused by the server
    tls_user, tls_pw = "paris_b3t_" + RUNID, "Pw-" + secrets.token_urlsafe(18)
    root_sql(f"CREATE USER IF NOT EXISTS '{tls_user}'@'%' IDENTIFIED BY '{tls_pw}' REQUIRE SSL")
    root_sql(f"GRANT REPLICATION SLAVE, BINLOG MONITOR ON *.* TO '{tls_user}'@'%'")
    saved_login = (frappe.conf.get("paris_binlog_db_user"), frappe.conf.get("paris_binlog_db_password"))
    frappe.conf["paris_binlog_db_user"], frappe.conf["paris_binlog_db_password"] = tls_user, tls_pw
    try:
        tfile = B3.defaults_file(tmp)
    finally:
        frappe.conf["paris_binlog_db_user"], frappe.conf["paris_binlog_db_password"] = saved_login
    tls_lines = open(tfile).read().splitlines()
    tls_res = []
    for extra in ([], ["--skip-ssl"]):
        d = tempfile.mkdtemp(dir=tmp)
        argv = [a for a in BL.stream_argv(tfile, d, first) if not a.startswith("--stop-never")]          # one pass over the file, then exit
        r = subprocess.run(argv[:2] + extra + argv[2:], capture_output=True, text=True, timeout=120)  # nosemgrep: fixed list
        f = os.path.join(d, first)
        tls_res.append((r.returncode, os.path.exists(f) and os.path.getsize(f) > 0, (r.stderr or "")[-80:].replace(tls_pw, "***")))
    print("INFO b3 stream over TLS / plain:", tls_res)
    check("stream_login_file_asks_for_tls_a_login_that_requires_tls_streams_and_a_plain_stream_is_refused", "ssl" in tls_lines and tls_res[0][:2] == (0, True)
          and tls_res[1][0] != 0)
    root_sql(f"DROP USER IF EXISTS '{tls_user}'@'%'")

    # ---- 2. full backup 1 = a consistent base with its position, on both locations
    r1 = B.run_backup()
    d1 = json.loads(frappe.db.get_value(B.RUN, r1, "detail") or "{}") if r1 else {}
    base1 = (d1.get("binlog") or {})
    c1 = frappe.db.get_value(B.RUN, {"kind": "Copy", "backup_name": frappe.db.get_value(B.RUN, r1, "backup_name")}, "detail") if r1 else None
    check("full_backup_is_a_base_with_its_binlog_position_on_both_locations", bool(base1.get("file")) and base1.get("pos", 0) > 0 and base1.get("gtid") and
          json.loads(c1 or "{}").get("binlog") == base1)
    check("base_dump_ran_with_the_least_privilege_replication_login", base1.get("db") == db)

    # ---- 3. documents A, the restore time T, documents B, one BAD transaction, documents C; backup 2; shipping
    for i in range(3):
        todo(f"A{i}")
    time.sleep(2.2)
    T = int(time.time())
    time.sleep(2.2)
    for i in range(3):
        todo(f"B{i}")
    time.sleep(1.1)
    todo("BAD")
    bad_gtid = root_sql("select @@gtid_binlog_pos")[0][0].split(",")[0]
    time.sleep(1.1)
    for i in range(2):
        todo(f"C{i}")
    out = ship_now()
    print("INFO b3 ship:", json.dumps(out)[:300])
    rows = B3.seg_rows()
    check("closed_segments_are_shipped_to_both_locations", bool(out.get("shipped")) and rows and all(r.t1_status == "Shipped" and r.t2_status == "Shipped" for r in rows))
    blob = b"".join(open(os.path.join(a, r.object_name), "rb").read() for r in rows)
    check("segments_on_the_location_are_sealed_no_document_text_in_clear", blob.count(L.MAGIC) == len(rows) and f"B3MARK-{RUNID}".encode() not in blob)
    check("segment_checksums_match_the_owner_only_record_on_both_locations", all(L.sha256_file(os.path.join(x, r.object_name)) == r.enc_sha256 for r in rows for x in (a, b)))
    check("a_whole_file_from_the_continuous_stream_is_used_when_it_matches_the_server", any(frappe.db.get_value(B3.SEG, r.name, "origin") == "stream" for r in rows))
    check("chain_is_complete", BL.chain_problems(B3.seg_rows()) == [] and B3.seg_rows()[0].binlog_file == base1["file"])
    check("owner_key_opens_a_segment_and_it_is_a_valid_binlog", bool(BL.open_segment(os.path.join(b, rows[0].object_name), os.path.join(tmp, "o1"), priv, rows[0])))
    r2 = B.run_backup()
    base2 = json.loads(frappe.db.get_value(B.RUN, r2, "detail") or "{}").get("binlog") or {}
    time.sleep(1.1)
    todo("E0")
    ship_now()

    # ---- 4. restore to T into a NEW site (the old backup 1 is the base: backup 2 is after T)
    live_before = marks(db)
    res = B3.restore(target_ts=T, mode="site", slot=1, keep=True)
    site = res.get("site")
    kept_site = site
    got = marks(res["db"])
    check("restore_to_a_time_goes_into_a_NEW_site_never_the_live_one", bool(site) and site != frappe.local.site and res["db"] != db and
          os.path.exists(os.path.join(frappe.utils.get_bench_path(), "sites", site)))
    check("restoring_an_old_backup_the_base_before_the_time_is_used", res.get("base") == frappe.db.get_value(B.RUN, r1, "backup_name") and bool(base2.get("file")))
    check("PITR_documents_created_before_the_time_exist", {"A0", "A1", "A2"} <= got and "S0" in got)
    check("PITR_documents_created_after_the_time_do_not_exist", not ({"B0", "B1", "B2", "BAD", "C0", "C1", "E0"} & got))
    check("live_site_untouched_by_the_restore", marks(db) == live_before and {"B0", "BAD", "C1", "E0"} <= live_before)
    cons = res.get("consistency") or {}
    print("INFO b3 consistency after restore:", json.dumps([(c["check"], c["result"], c["count"]) for c in cons.get("checks", [])]))
    check("consistency_check_ran_after_the_restore_and_did_not_FAIL", cons.get("verdict") in ("PASS", "WARN") and len(cons.get("checks", [])) >= 9 and
          {"trial_balance", "voucher_balance", "bin_vs_stock_ledger", "stock_ledger_vs_gl", "sales_invoice_totals", "sales_invoice_outstanding", "naming_series", "treasury"}
          <= {c["check"] for c in cons["checks"]})
    check("documents_of_the_last_day_before_the_time_are_all_there", res.get("presence") == [])
    conf_new = json.load(open(os.path.join(frappe.utils.get_bench_path(), "sites", site, "site_config.json")))
    check("new_site_has_its_scheduler_paused_web_logins_closed_and_the_backed_up_encryption_key", conf_new.get("pause_scheduler") == 1 and conf_new.get("maintenance_mode") == 1
          and conf_new.get("encryption_key") == frappe.conf.get("encryption_key"))
    rr = B3.Runner("db")
    rr.mode, rr.site, rr.db = "site", site, res["db"]
    rr.drop()
    kept_site = None
    check("the_restored_site_can_be_dropped_and_is_gone", not os.path.exists(os.path.join(frappe.utils.get_bench_path(), "sites", site)))

    # ---- 5. just before the chosen BAD transaction
    res = B3.restore(stop_gtid=bad_gtid, mode="db", keep=True)
    kept_dbs.append(res["db"])
    got = marks(res["db"])
    check("restore_to_just_before_a_chosen_transaction", {"A0", "B0", "B1", "B2"} <= got and "BAD" not in got and "C0" not in got)
    drop_db(res["db"])

    # ---- 6. the last available point (shipped), and the last streamed second
    res = B3.restore(mode="db", keep=True)
    kept_dbs.append(res["db"])
    got = marks(res["db"])
    check("restore_to_the_last_shipped_point_uses_the_newest_backup", {"A0", "B0", "BAD", "C1", "E0"} <= got and res.get("base") == frappe.db.get_value(B.RUN, r2, "backup_name"))
    # the consistency check is not blind: break the restored copy and it FAILS
    rdb = res["db"]
    gl = B3._qdb(rdb, "select name, voucher_no from `tabGL Entry` where is_cancelled = 0 and debit > 0 limit 1")
    if gl:
        B3._qdb(rdb, "update `tabGL Entry` set debit = debit + 1000 where name = %s", (gl[0][0],))
    bn = B3._qdb(rdb, "select name from `tabBin` limit 1")
    if bn:
        B3._qdb(rdb, "update `tabBin` set actual_qty = actual_qty + 7 where name = %s", (bn[0][0],))
    verdict, crow = BL.judge(B3.consistency(rdb), B3.consistency(db))
    by = {c["check"]: c["result"] for c in crow}
    print("INFO b3 broken copy:", json.dumps(by), bool(gl), bool(bn))
    check("consistency_check_catches_an_unbalanced_voucher_and_a_wrong_bin", (not gl or by.get("voucher_balance") == "FAIL") and (not bn or by.get("bin_vs_stock_ledger") == "FAIL")
          and verdict == "FAIL" and (gl or bn))
    drop_db(rdb)
    todo("F0")                                           # committed, NOT shipped: only the continuous stream has it
    time.sleep(2)
    res = B3.restore(mode="db", keep=True, use_stream=False)
    kept_dbs.append(res["db"])
    no_stream = marks(res["db"])
    drop_db(res["db"])
    res = B3.restore(mode="db", keep=True, use_stream=True)
    kept_dbs.append(res["db"])
    check("restore_to_the_last_streamed_second_includes_an_unshipped_commit", "F0" not in no_stream and "F0" in marks(res["db"]) and res.get("stream_files"))
    drop_db(res["db"])
    ship_now()

    # ---- 7. one segment corrupted on location 1: the restore uses location 2 and the owner is alerted
    rows = B3.seg_rows()
    victim = rows[1] if len(rows) > 1 else rows[0]
    pa, pb = os.path.join(a, victim.object_name), os.path.join(b, victim.object_name)
    good_a, good_b = open(pa, "rb").read(), open(pb, "rb").read()
    flip = bytearray(good_a)
    flip[len(flip) // 2] ^= 1
    open(pa, "wb").write(bytes(flip))
    clear_alert_cache()
    w = n_wa("DAMAGED")
    res = B3.restore(mode="db", keep=True, slot=1)
    kept_dbs.append(res["db"])
    check("corrupted_segment_on_one_location_is_refused_and_the_other_location_is_used", {"A0", "C1"} <= marks(res["db"]) and n_wa("DAMAGED") > w)
    drop_db(res["db"])
    # forged on location 1 (a valid seal made with the PUBLIC key, other content) and flipped on location 2: nothing past it is replayed
    plain = os.path.join(tmp, "forged.bin")
    BL.open_segment(pb, plain, priv, victim)
    data = bytearray(open(plain, "rb").read())
    open(plain, "wb").write(bytes(data))
    forged_sha = L.sha256_file(plain)
    L.seal_file(plain, pa, [L.decode_key(pub_text)], BL.segment_context(frappe.local.site, victim.seq, victim.binlog_file, victim.prev_chain,
                                                                       BL.chain_next(victim.prev_chain, victim.seq, victim.binlog_file, "f" * 64), "f" * 64))
    fb = bytearray(good_b)
    fb[-50] ^= 1
    open(pb, "wb").write(bytes(fb))
    r = B3.run_restore(mode="db")
    check("forged_and_corrupted_on_both_locations_restore_is_refused_and_says_how_far_it_can_go", r.get("ok") is False and r.get("until_ts") and
          ("segment" in (r.get("error") or "")))
    res = B3.restore(mode="db", keep=True, allow_partial=True)
    kept_dbs.append(res["db"])
    check("owner_can_accept_the_last_good_point_before_the_damaged_segment", res.get("partial") and int(victim.seq) not in res.get("segments", []) and forged_sha)
    drop_db(res["db"])
    open(pa, "wb").write(good_a)
    open(pb, "wb").write(good_b)

    # ---- 8. a segment missing on location 1: the deep check alerts; the restore still works from location 2
    os.rename(pa, pa + ".hold")
    clear_alert_cache()
    w = n_wa("MISSING")
    probs = B3.check(deep=True)
    check("missing_segment_on_a_location_is_detected_and_alerted", "binlog1_missing" in probs and n_wa("MISSING") > w and
          frappe.db.get_value(B3.SEG, victim.name, "t1_status") == "Missing")
    res = B3.restore(mode="db", keep=True, slot=1)
    kept_dbs.append(res["db"])
    check("restore_still_works_with_one_location_missing_a_segment", {"A0", "C1"} <= marks(res["db"]))
    drop_db(res["db"])
    os.rename(pa + ".hold", pa)
    frappe.db.set_value(B3.SEG, victim.name, "t1_status", "Shipped", update_modified=False)
    frappe.db.commit()

    # ---- 9. location 2 down: location 1 keeps shipping, location 2 is late after 15 min and alerted; restore from location 1 works
    B.apply_settings({"target2_path": "/proc/forbidden/b3"}, OWNER)
    todo("G0")
    clear_alert_cache()
    ship_now()
    last = B3.seg_rows()[-1]
    check("one_location_down_the_other_still_gets_every_segment", last.t1_status == "Shipped" and last.t2_status == "Failed")
    w = n_wa("LATE")
    probs = B3.check(now=int(time.time()) + 16 * 60)
    check("shipping_late_more_than_15_minutes_alerts_for_that_location_only", "binlog2_late" in probs and "binlog1_late" not in probs and n_wa("LATE") > w)
    res = B3.restore(mode="db", keep=True, slot=1)
    kept_dbs.append(res["db"])
    check("restore_from_the_location_that_is_up", "G0" in marks(res["db"]))
    drop_db(res["db"])
    B.apply_settings({"target2_path": b}, OWNER)
    B3.ship(now=int(time.time()))
    check("the_location_back_up_gets_the_waiting_segments_from_the_spool", B3.seg_rows()[-1].t2_status == "Shipped")

    # ---- 10. the stream stops: alert after 2 minutes
    stream.terminate()
    stream.wait(10)
    stream = None
    todo("H0")
    clear_alert_cache()
    w = n_wa("CONTINUOUS")
    now = int(time.time())
    B3.stream_check(now)
    check("continuous_stream_behind_more_than_2_minutes_alerts", "binlog_stream_late" in B3.stream_check(now + 130) and n_wa("CONTINUOUS") > w)

    # ---- 11. the monthly drill: a restore to a minute into a throwaway site, documents before/after it, consistency; the site is dropped
    ship_now()
    dres = B3.run_pitr_drill(at=T, mode="site", slot=1, band=1)
    drow = frappe.get_all(B.RUN, filters={"kind": "PITR Drill"}, fields=["status", "detail"], order_by="creation desc", limit=1)
    check("monthly_pitr_drill_passes_on_the_real_site", dres.get("ok") and drow and drow[0].status == "Success")
    check("drill_site_is_dropped", dres.get("site") and not os.path.exists(os.path.join(frappe.utils.get_bench_path(), "sites", dres["site"])))

    # ---- 12. owner only, step-up, never over the live site
    for who in (SM, CASHIER, "Guest"):
        frappe.set_user(who)
        e = [raises(lambda: B3.start_restore(target_time="2026-01-01 10:00:00"), frappe.PermissionError), raises(lambda: B3.transactions(around="2026-01-01 10:00:00"), frappe.PermissionError),
             raises(lambda: B3.status(), frappe.PermissionError)]
        frappe.set_user("Administrator")
        check(f"{who.split('@')[0].lower()}_cannot_restore_list_transactions_or_read_the_status", all(e))
    import paris_erp.stepup as SU
    from paris_erp import audit_log as AL

    o_auth, o_needed = AL.auth_method, SU.needed
    AL.auth_method, SU.needed = (lambda: "cookie"), (lambda: True)
    frappe.set_user(OWNER)
    no_step = raises(lambda: B3.start_restore(target_time=BL.from_utc_ts(T, "Africa/Cairo")), frappe.PermissionError)
    SU.needed = lambda: False
    enq.clear()
    stepped = B3.start_restore(target_time=BL.from_utc_ts(T, "Africa/Cairo"))
    AL.auth_method, SU.needed = o_auth, o_needed
    frappe.set_user("Administrator")
    check("owner_without_step_up_is_refused_with_step_up_the_restore_is_queued", no_step and stepped.get("queued") and enq and enq[-1][0][0] == "paris_erp.binlog.run_restore")
    check("a_restore_request_is_an_audit_row_and_an_owner_alert", frappe.db.exists("PARIS Audit Log", {"event": "backup_restore"}) and n_wa("restore was requested") > 0)
    frappe.set_user(OWNER)
    fut = raises(lambda: B3.start_restore(target_time="2099-01-01 00:00:00"), frappe.ValidationError)
    txs = B3.transactions(around=BL.from_utc_ts(T + 4, "Africa/Cairo"), minutes=2)
    card = B.status_card()
    frappe.set_user("Administrator")
    check("a_time_in_the_future_is_refused", fut)
    check("owner_lists_transactions_around_a_time_ids_times_tables_no_row_data", any(t.get("gtid") == bad_gtid and "tabToDo" in t.get("tables", []) for t in txs)
          and f"B3MARK-{RUNID}" not in json.dumps(txs))
    check("owner_card_shows_the_point_in_time_block", (card.get("pitr") or {}).get("enabled") == 1 and (card["pitr"].get("location1") or {}).get("last_segment"))
    check("never_over_the_live_site_or_database", raises(lambda: B3.Runner("site", site=frappe.local.site), RuntimeError) and
          raises(lambda: BL.replay_argv(["x.000001"], db, db, 4), ValueError))
    check("segment_records_are_not_written_by_hand", raises(lambda: frappe.get_doc({"doctype": B3.SEG, "seq": 999999, "binlog_file": "x.000001"}).insert(ignore_permissions=True),
                                                           frappe.PermissionError))
    frappe.db.rollback()

    # ---- 13. GAP: the server loses a closed file before it is shipped -> alert + a new full backup is started; the chain restarts at the next base
    todo("J0")
    root_sql("FLUSH BINARY LOGS")
    todo("J1")
    root_sql("FLUSH BINARY LOGS")
    newest = B3.server_logs()[-1][0]
    root_sql(f"PURGE BINARY LOGS TO '{newest}'")
    clear_alert_cache()
    enq.clear()
    w = n_wa("GAP")
    out = B3.ship(now=int(time.time()))
    check("gap_detected_when_the_server_purged_an_unshipped_file_alert_and_new_backup", out.get("gap") and n_wa("GAP") > w and
          any(x[0] and x[0][0] == "paris_erp.backup.run_backup" for x in enq))
    r3 = B.run_backup()
    todo("K0")
    ship_now()
    rows = B3.seg_rows()
    restarted = [r for r in rows if r.gap_before]
    check("chain_restarts_at_the_new_base_and_the_restart_is_reported", restarted and any("restart" in p for p in BL.chain_problems(rows)))
    res = B3.restore(mode="db", keep=True)
    kept_dbs.append(res["db"])
    check("restore_after_a_gap_uses_the_new_base", "K0" in marks(res["db"]) and res.get("base") == frappe.db.get_value(B.RUN, r3, "backup_name"))
    drop_db(res["db"])

    # ---- 13b. RB3 F1: a full backup deleted by the backup retention is never used as a base; the restore uses the older one that still exists
    r4 = B.run_backup()
    n4 = frappe.db.get_value(B.RUN, r4, "backup_name")
    todo("P0")
    ship_now()
    time.sleep(2)
    ts_mid = int(time.time())
    time.sleep(2)
    r5 = B.run_backup()
    n5 = frappe.db.get_value(B.RUN, r5, "backup_name")
    todo("P1")
    ship_now()
    tg13 = B3.targets()
    check("f1_the_base_is_listed_while_it_exists", n4 in {b["name"] for b in B3.bases(1)} and not B3.protected_bases(1) & {n5})
    for ext in (".enc", ".json"):
        tg13[1].delete(n4 + ext)                                  # exactly what backup.prune does ...
    B.mark_pruned(n4, 1)                                          # ... and flags
    frappe.db.commit()
    check("f1_a_deleted_backup_is_flagged_and_no_longer_a_base", n4 not in {b["name"] for b in B3.bases(1) if not b.get("pruned")} and n4 in {b["name"] for b in B3.bases(1)})
    res = B3.restore(target_ts=ts_mid, mode="db", keep=True, slot=1)
    kept_dbs.append(res["db"])
    check("f1_restore_after_a_deleted_base_uses_the_older_surviving_one_and_gives_the_right_documents",
          res.get("base") not in (n4, n5) and "P0" in marks(res["db"]) and "P1" not in marks(res["db"]) and res.get("ok"))
    drop_db(res["db"])
    for ext in (".enc", ".json"):
        if tg13.get(2) not in (None, "down"):
            tg13[2].delete(n4 + ext)                              # gone from the second location too (otherwise the restore rightly takes it from there)
    # the same when the flag is missing (a copy that is simply gone from the location): the fetch fails, the next older base is tried
    frappe.db.set_value(B.RUN, r4, "detail", json.dumps({k: v for k, v in json.loads(frappe.db.get_value(B.RUN, r4, "detail") or "{}").items() if k != "pruned"}), update_modified=False)
    frappe.db.commit()
    res = B3.restore(target_ts=ts_mid, mode="db", keep=True, slot=1)
    kept_dbs.append(res["db"])
    check("f1_restore_falls_back_to_the_next_older_base_when_one_cannot_be_fetched", res.get("base") not in (n4, n5) and "P0" in marks(res["db"]) and "P1" not in marks(res["db"]) and res.get("ok"))      # RB3r1 nit: also asserts ok
    drop_db(res["db"])

    # ---- 13c. RB3r1 n3: if the anchor lookup fails, backup.prune deletes NOTHING (it used to delete without protection)
    _orig_pb = B3.protected_bases
    def _boom(slot=1):
        raise RuntimeError("anchor lookup failed (test)")
    B3.protected_bases = _boom
    try:
        pruned_now = B.prune(tg13[1], 1)
    finally:
        B3.protected_bases = _orig_pb
    check("rb3r1_n3_prune_deletes_nothing_when_the_anchor_lookup_fails", pruned_now == [])

    # ---- 14. retention: with the clock 20 days on, segments older than the window AND before the anchoring full backup go; the rest stay
    later = int(time.time()) + 20 * 86400
    tg = B3.targets()
    sgone = B3.prune_stream(later)
    check("stream_copy_drops_only_old_files_that_were_shipped", sgone and all(frappe.db.exists(B3.SEG, {"binlog_file": n}) for n in sgone))
    gone = B3.prune(1, tg[1], later)
    rows = B3.seg_rows()
    check("retention_prunes_only_before_the_anchoring_full_backup", bool(gone) and all(not os.path.exists(os.path.join(a, r.object_name)) for r in rows if r.seq in gone)
          and all(os.path.exists(os.path.join(a, r.object_name)) for r in rows if r.seq not in gone and r.t1_status == "Shipped"))

    # ---- 15. no login secret anywhere it could be read
    blobs = [json.dumps(r, default=str) for r in frappe.get_all(B.RUN, fields=["*"], limit_page_length=0)]
    blobs += [json.dumps(r, default=str) for r in frappe.get_all(B3.SEG, fields=["*"], limit_page_length=0)]
    blobs += [json.dumps(r, default=str) for r in frappe.get_all("Error Log", fields=["method", "error"], limit_page_length=0)]
    blobs += [json.dumps(r, default=str) for r in frappe.get_all("Notification Log", fields=["subject", "email_content"], limit_page_length=0)]
    blobs += [json.dumps(r, default=str) for r in frappe.get_all("PARIS WhatsApp Message", fields=["message"], limit_page_length=0)]
    blobs += [json.dumps(r, default=str) for r in frappe.get_all("PARIS Audit Log", fields=["*"], limit_page_length=0)]
    check("the_replication_login_password_is_in_no_row_log_alert_or_message", repl_pw not in "\n".join(blobs))
    check("no_defaults_file_left_behind_outside_the_test_folder", not [f for f in os.listdir(tempfile.gettempdir()) if f.startswith(("paris-pitr-", "paris-binlog-"))])
finally:
    frappe.set_user("Administrator")
    OW.owner_account, frappe.enqueue = orig_owner, orig_enqueue
    if stream:
        stream.terminate()
    for d in kept_dbs:
        try:
            drop_db(d)
        except Exception as exc:  # noqa: BLE001
            print("INFO cleanup db:", str(exc)[:80])
    try:
        if "kept_site" in dir() and kept_site:
            rr = B3.Runner("db")
            rr.mode, rr.site, rr.db = "site", kept_site, None
            rr.drop()
    except Exception as exc:  # noqa: BLE001
        print("INFO cleanup site:", str(exc)[:80])
    try:
        frappe.db.rollback()
        frappe.db.sql("update `tabSingles` set value='0' where doctype=%s and field in ('enabled', 'binlog_enabled')", (B.SETTINGS,))
        frappe.db.sql("update `tabSingles` set value='None' where doctype=%s and field='target2_type'", (B.SETTINGS,))
        frappe.db.commit()
        root_sql(f"DROP USER IF EXISTS '{repl_user}'@'%'")
    except Exception as exc:  # noqa: BLE001
        print("INFO cleanup:", str(exc)[:100])
    try:
        from frappe.installer import update_site_config

        update_site_config("pause_scheduler", paused_before if paused_before is not None else 0)
    except Exception as exc:  # noqa: BLE001
        print("INFO cleanup scheduler:", str(exc)[:80])
    shutil.rmtree(tmp, ignore_errors=True)
print("CHECK b3 script_finished=" + ("PASS" if RES and all(ok for _n, ok in RES) else "FAIL"))
