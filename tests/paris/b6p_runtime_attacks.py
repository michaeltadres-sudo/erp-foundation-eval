"""B6 part PITR (RB5 R5-01) runtime drill on the B4 test stack (bench console, whole file as one module). Fake data, fake keys, two fake LOCAL backup locations, test
stack only. Prints CHECK b6p <name>=PASS|FAIL. Nothing here prints a password or a key.

R5-01: B4 had pointed B3 (the continuous binary-log stream and the segment shipping) at the standby, so while the standby was down or behind B3 copied nothing new and
raised no alert. The fix (docs/PARIS_DATA_PROTECTION.md "B6 (16 Dec 2026)"): B3 reads the server the application writes to; a check compares the newest SHIPPED
transaction with the primary's gtid_binlog_pos and alerts after 15 minutes; a change of source server continues the segment chain by GTID.

Runs after b4 (sorted order) on the stack b4 leaves: db1 (= `db`) primary, db2 standby, degrade policy. Topology changes go through the CI agent's request files
(/tmp/paris_ops, read b4_runtime_attacks.py). The stack is left as found: db1 primary, db2 a caught-up standby, no open "not protected" period, B3 off.

 0 setup: topology, own logins (B3 least-privilege + monitoring), B3 on with two local locations, a full backup (the base), the continuous stream
 1 B3 reads the application's server; a stale setting naming the standby is refused and alerted (positive control: the primary's name, no alert)
 2 standby STOPPED: a sale on the primary is in the stream within 5 s and in a segment on BOTH locations within 2 minutes
 3 standby BEHIND (its SQL thread stopped): same
 4 B3 behind the primary for more than 15 minutes: alert row + problem (positive control: caught up, no alert)
 5 a change of source server (the switch-over case, simulated in this process: B3's source moved to db2 and back; the application stays on db1): the chain continues
   by GTID, no restart
 6 the whole chain: no gap and no duplicate transaction in the shipped data; a restore to the last second has every sale of this drill exactly once
"""
import json
import os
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
from paris_erp import replica as RP
import paris_erp.owner as OW

SUITE = "b6p"
OWNER = "b6p.owner@example.com"
RUNID = secrets.token_hex(3)
OPS = "/tmp/paris_ops"
RES = []
MON_USER, MON_PW = "paris_mon_b6p", "Mon-" + secrets.token_urlsafe(18)
REPL_USER, REPL_PW = "paris_b6p_" + RUNID, "Pw-" + secrets.token_urlsafe(18)
COMPANY = frappe.db.get_value("Company", {}, "name")
STATE = {"n": 0, "keys": {}, "outs": []}
ROOT = (frappe.conf.get("paris_backup_drill_db_root_user") or "root", frappe.conf.get("paris_backup_drill_db_root_password") or "admin")


def scrub(text):
    return str(text).replace(MON_PW, "***").replace(REPL_PW, "***")


def check(name, ok, info=None):
    RES.append((name, bool(ok)))
    print(f"CHECK {SUITE} {name}={'PASS' if ok else 'FAIL'}" + (f"  ({scrub(info)[:300]})" if info is not None and not ok else ""), flush=True)


def info(msg):
    print(f"INFO {SUITE} " + scrub(msg)[:400], flush=True)


def ops(cmd, timeout=600):
    """One command to the CI agent; returns (exit code, output)."""
    rid = secrets.token_hex(6)
    os.makedirs(OPS, exist_ok=True)
    with open(f"{OPS}/{rid}.tmp", "w") as fh:
        fh.write(cmd + "\n")
    os.replace(f"{OPS}/{rid}.tmp", f"{OPS}/{rid}.req")
    t0 = time.time()
    while time.time() - t0 < timeout:
        p = f"{OPS}/{rid}.out"
        if os.path.exists(p):
            txt = open(p).read()
            os.remove(p)
            lines = txt.strip().splitlines()
            rc = int(lines[-1].split()[-1]) if lines and lines[-1].startswith("EXIT ") else 99
            STATE["outs"].append(txt)
            info(f"ops '{cmd}' exit {rc}: " + " | ".join(lines[-3:-1]))
            return rc, txt
        time.sleep(0.5)
    info(f"ops '{cmd}' timed out")
    return 98, ""


def host(node):
    return "db" if node == "db1" else node


def tls():
    """B6 integration (D-072 reason): part NET turns require_secure_transport ON in the servers' config. The b4 drill switches it off at its end (test stack
    only), but this drill restarts db2, which brings it back ON, so a plain login is refused there (error 3159). Every root login here therefore uses TLS
    with the server certificate verified, exactly as b4 does; what each check tests is unchanged."""
    ca = frappe.local.conf.get("db_ssl_ca") or frappe.conf.get("db_ssl_ca")
    return {"ca": ca, "check_hostname": True} if ca else None


def root(node, sql, args=None, db=None):
    import pymysql

    conn = pymysql.connect(host=host(node), user=ROOT[0], password=ROOT[1], database=db, autocommit=True, connect_timeout=5, read_timeout=30, ssl=tls())
    try:
        with conn.cursor() as c:
            c.execute(sql, args)
            return c.fetchall()
    finally:
        conn.close()


def slave(node):
    import pymysql

    conn = pymysql.connect(host=host(node), user=ROOT[0], password=ROOT[1], cursorclass=pymysql.cursors.DictCursor, connect_timeout=5, ssl=tls())
    try:
        with conn.cursor() as c:
            c.execute("SHOW SLAVE STATUS")
            return c.fetchone() or {}
    finally:
        conn.close()


def gtid_pos(node):
    return root(node, "select @@gtid_binlog_pos")[0][0] or ""


def caught_up(node, want, timeout=60):
    """The standby has applied every transaction of `want` (a GTID position of the primary)."""
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            if BL.state_covers(root(node, "select @@gtid_slave_pos")[0][0] or "", want):
                return True
        except Exception:  # noqa: BLE001
            pass
        time.sleep(1)
    return False


def masters():
    if not frappe.db.exists("Customer", "B6P Test Customer"):
        frappe.get_doc({"doctype": "Customer", "customer_name": "B6P Test Customer",
                        "customer_group": frappe.db.get_value("Customer Group", {"is_group": 0}, "name") or "All Customer Groups",
                        "territory": frappe.db.get_value("Territory", {"is_group": 0}, "name") or "All Territories"}).insert(ignore_permissions=True)
    if not frappe.db.exists("Item", "B6P-SVC"):
        frappe.get_doc({"doctype": "Item", "item_code": "B6P-SVC", "item_name": "B6P test service (fake)",
                        "item_group": frappe.db.get_value("Item Group", {"is_group": 0}, "name") or "All Item Groups",
                        "stock_uom": "Nos", "is_stock_item": 0, "is_sales_item": 1}).insert(ignore_permissions=True)
    frappe.db.commit()


def sale(label):
    """One sale on the primary (a submitted Sales Invoice of a fake service item); its key is in remarks. Returns (key, commit time) or (key, None)."""
    STATE["n"] += 1
    key = f"B6PSALE-{RUNID}-{STATE['n']:03d}"
    try:
        si = frappe.get_doc({"doctype": "Sales Invoice", "company": COMPANY, "customer": "B6P Test Customer", "remarks": key, "due_date": frappe.utils.nowdate(),
                             "items": [{"item_code": "B6P-SVC", "qty": 1, "rate": 10}]})
        si.insert(ignore_permissions=True)
        si.submit()
        frappe.db.commit()
        STATE["keys"][key] = label
        return key, time.time()
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback()
        info(f"sale {label} failed: {exc}")
        return key, None


def n_wa(text):
    return frappe.db.count("PARIS WhatsApp Message", {"status": "Pending", "message": ["like", f"PARIS backup:%{text}%"]})


def n_alert_rows(text):
    return frappe.db.count(B.RUN, {"kind": "Alert", "detail": ["like", f"%{text}%"]})


def clear_alert_cache():
    frappe.cache.delete_keys("paris_backup_alert:")


def ship_now():
    """Close the active file now (the minute rule with the clock moved on) and ship (as b3)."""
    try:
        B3._cache_set("flush", {"name": B3.server_logs()[-1][0], "size": 0, "since": int(time.time()) - 120})
    except Exception as exc:  # noqa: BLE001
        info(f"ship: the source cannot be read: {exc}")
    out = B3.ship(now=int(time.time()))
    info("ship: " + json.dumps(out)[:300])
    return out


def in_stream(key, sd, timeout=10):
    """Seconds until the sale's key is in the continuous copy (row images carry the remarks), or None."""
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            for n in sorted(os.listdir(sd))[-3:]:
                with open(os.path.join(sd, n), "rb") as fh:
                    if key.encode() in fh.read():
                        return time.time() - t0
        except OSError:
            pass
        time.sleep(0.2)
    return None


def shipped_with(key, priv, a, b, since_seq):
    """The first segment after `since_seq` that holds the sale, opened from BOTH locations with the owner key and checked against its record; None if none."""
    for r in frappe.get_all(B3.SEG, filters={"seq": [">", since_seq]}, fields=["*"], order_by="seq asc", limit_page_length=0):
        if not (r.t1_status == "Shipped" and r.t2_status == "Shipped"):
            continue
        found = []
        for loc in (a, b):
            out = os.path.join(TMP, f"chk-{r.seq}")
            try:
                BL.open_segment(os.path.join(loc, r.object_name), out, priv, r)
                with open(out, "rb") as fh:
                    found.append(key.encode() in fh.read())
            except Exception as exc:  # noqa: BLE001
                info(f"segment {r.seq} on {loc[-4:]}: {exc}")
                found.append(False)
            finally:
                if os.path.exists(out):
                    os.remove(out)
        if all(found):
            return r
    return None


def last_seq():
    r = frappe.get_all(B3.SEG, fields=["seq"], order_by="seq desc", limit_page_length=1)
    return int(r[0].seq) if r else 0


def monitor_until(pred, timeout=120):
    t0, ev = time.time(), None
    while time.time() - t0 < timeout:
        try:
            root("db1", "CREATE TABLE IF NOT EXISTS paris_ha.heartbeat (id INT PRIMARY KEY, ts TIMESTAMP(6)) ENGINE=InnoDB")
            root("db1", "REPLACE INTO paris_ha.heartbeat VALUES (1, NOW(6))")
        except Exception:  # noqa: BLE001
            pass
        try:
            ev = RP.monitor()
            if ev and pred(ev):
                return ev
        except Exception as exc:  # noqa: BLE001
            info(f"monitor: {exc}")
            frappe.db.rollback()
        time.sleep(2)
    return ev


def standby_back(timeout=150):
    """db2 running, replicating, caught up and the 'not protected' period closed (as b4 leaves it)."""
    ev = monitor_until(lambda e: e["protected"] and e["caught_up"] and not RP.open_gap(), timeout)
    return bool(ev and ev["protected"] and ev["caught_up"] and not RP.open_gap()), ev


def chain_txns(rows, priv, a):
    """Every transaction in the shipped data, in chain order: [(domain, server, seq)] (a source-change segment counts from its start position)."""
    out = []
    for r in rows:
        p = os.path.join(TMP, f"txn-{r.seq}")
        try:
            BL.open_segment(os.path.join(a, r.object_name), p, priv, r)
            with open(p, "rb") as fh:
                parsed = BL.parse_binlog(fh.read())
        finally:
            if os.path.exists(p):
                os.remove(p)
        sp = int(r.get("start_pos") or 0) if r.get("source_change") else 0
        for t in parsed["txns"]:
            if t["pos"] >= sp:
                d, s, n = (int(x) for x in t["gtid"].split("-"))
                out.append((d, s, n))
    return out


def no_gap_no_dup(txns):
    """Per domain, sequence numbers go up by exactly one: no transaction missing, none twice."""
    last, bad = {}, []
    for d, _s, n in txns:
        if d in last and n != last[d] + 1:
            bad.append((d, last[d], n))
        last[d] = n
    return bad


TMP = tempfile.mkdtemp(prefix="b6ptest-")
os.chmod(TMP, 0o700)
orig_owner, orig_enqueue, orig_host = OW.owner_account, frappe.enqueue, B3._host
orig_binlog_host = frappe.conf.get("paris_binlog_db_host")
paused_before = frappe.conf.get("pause_scheduler")
enq, stream, kept_dbs = [], None, []
stopped = {"db2": False, "sql": False}
try:
    from frappe.installer import update_site_config

    update_site_config("pause_scheduler", 1)          # the real scheduler would race the test's own ship / check / monitor calls; restored at the end
    frappe.conf["pause_scheduler"] = 1
    frappe.set_user("Administrator")
    # ================================================================== 0. setup
    info("start")                                     # the console prompt prefixes the first output line: keep it off a CHECK line (CI greps ^CHECK)
    alive = os.path.exists(f"{OPS}/agent.alive") and time.time() - int(open(f"{OPS}/agent.alive").read().strip() or 0) < 15
    check("ci_agent_is_running_on_the_runner", alive)
    if not alive:
        raise SystemExit("no CI agent: the standby cannot be stopped")
    v1 = [int(x) for x in root("db1", "select @@read_only, @@server_id")[0]]
    v2 = [int(x) for x in root("db2", "select @@read_only, @@server_id")[0]]
    s2 = slave("db2")
    topo = v1 == [0, 1] and v2 == [1, 2] and s2.get("Slave_IO_Running") == "Yes" and s2.get("Slave_SQL_Running") == "Yes"
    check("stack_from_b4_db1_primary_db2_replicating_standby", topo, (v1, v2, s2.get("Slave_IO_Running"), s2.get("Slave_SQL_Running")))
    if not topo:
        raise SystemExit("the b4 stack is not there")
    check("application_writes_to_db1", int(frappe.db.sql("select @@server_id")[0][0]) == 1 and RP.settings()["replica_enabled"] == 1)
    root("db1", f"CREATE USER IF NOT EXISTS '{MON_USER}'@'%' IDENTIFIED BY '{MON_PW}'")
    root("db1", f"ALTER USER '{MON_USER}'@'%' IDENTIFIED BY '{MON_PW}'")
    root("db1", f"GRANT SLAVE MONITOR, BINLOG MONITOR, REPLICATION MASTER ADMIN ON *.* TO '{MON_USER}'@'%'")
    frappe.conf["paris_replica_monitor_user"], frappe.conf["paris_replica_monitor_password"] = MON_USER, MON_PW
    db = frappe.conf.db_name
    root("db1", f"CREATE USER IF NOT EXISTS '{REPL_USER}'@'%' IDENTIFIED BY '{REPL_PW}'")
    root("db1", f"GRANT REPLICATION SLAVE, BINLOG MONITOR, RELOAD ON *.* TO '{REPL_USER}'@'%'")
    root("db1", f"GRANT SELECT, SHOW VIEW, TRIGGER, LOCK TABLES, EVENT ON `{db}`.* TO '{REPL_USER}'@'%'")
    frappe.conf["paris_binlog_db_user"], frappe.conf["paris_binlog_db_password"] = REPL_USER, REPL_PW
    frappe.conf["paris_backup_drill_db_root_user"], frappe.conf["paris_backup_drill_db_root_password"] = ROOT
    masters()
    # a clean slate (as b3 / h2): no earlier records, spool or cached state
    frappe.db.sql("delete from `tabPARIS Binlog Segment`")
    frappe.db.sql("delete from `tabPARIS Backup Run`")
    frappe.db.commit()
    shutil.rmtree(B3.spool_dir(), ignore_errors=True)
    frappe.cache.delete_keys(B3.CACHE)
    clear_alert_cache()
    OW.owner_account = lambda: OWNER
    if not frappe.db.exists("User", OWNER):
        u = frappe.get_doc({"doctype": "User", "email": OWNER, "first_name": "B6P owner", "send_welcome_email": 0, "roles": [{"role": "System Manager"}]})
        u.flags.ignore_permissions = True
        u.insert()
        frappe.db.commit()
    frappe.enqueue = lambda *a, **k: enq.append((a, k)) or type("J", (), {"id": "fake"})()
    priv_text, pub_text, _x, _y = B.new_owner_key()
    priv = L.decode_key(priv_text)
    a, b = os.path.join(TMP, "loc1"), os.path.join(TMP, "loc2")
    frappe.set_user(OWNER)
    # drill on (as b3): the server-side restore opens the segments with the drill key, so they must be sealed to it too (run 49694166933 had it off: "segment 1 is
    # damaged or changed on every location" = not sealed to the drill key; a setup error of this new test, not a code result)
    B.save_settings(enabled=1, owner_public_key=pub_text, drill_enabled=1, target_type="Local", target_path=a, target2_type="Local", target2_path=b)
    B.save_settings(binlog_enabled=1, binlog_ship_minutes=1, binlog_keep_days=14)
    frappe.set_user("Administrator")
    B3._cache_set("pruned_recently", 1, 3600)
    caught_up("db2", gtid_pos("db1"))           # the B3 login and the monitoring login are on the standby too

    # ================================================================== 1. which server B3 reads
    def sid():
        conn = B3.connect()
        try:
            return int(B3._q(conn, "select @@server_id")[0][0])
        finally:
            conn.close()

    check("b3_reads_the_server_the_application_writes_to_R5_01", sid() == int(frappe.db.sql("select @@server_id")[0][0]) == 1,
          (frappe.conf.get("paris_binlog_db_host"), sid()))
    clear_alert_cache()
    w = n_wa("not the server the application writes to")
    frappe.conf["paris_binlog_db_host"] = "db2"                 # a stale setting from B4 (the standby)
    try:
        got = sid()
    except Exception as exc:  # noqa: BLE001
        got = str(exc)[:80]
    check("a_setting_naming_the_standby_is_refused_alerted_and_the_primary_is_read", got == 1 and n_wa("not the server the application writes to") > w, got)
    clear_alert_cache()
    w = n_wa("not the server the application writes to")
    frappe.conf["paris_binlog_db_host"] = "db"                  # positive control: the primary's own name
    check("positive_control_a_setting_naming_the_primary_is_used_without_alert", sid() == 1 and n_wa("not the server the application writes to") == w)
    frappe.conf["paris_binlog_db_host"] = orig_binlog_host

    # the base (a full backup with its binary log position) and the continuous stream (the standby / backup host: here a folder of this container)
    r1 = B.run_backup()
    base1 = json.loads(frappe.db.get_value(B.RUN, r1, "detail") or "{}").get("binlog") if r1 else {}
    check("full_backup_is_a_base_on_the_primary", bool(base1 and base1.get("file") and base1.get("gtid")) and int((base1 or {}).get("server_id") or 0) == 1, base1)
    sd = os.path.join(TMP, "stream")
    os.makedirs(sd, mode=0o700)
    stream = subprocess.Popen(BL.stream_argv(B3.defaults_file(TMP), sd, B3.server_logs()[-1][0]), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    frappe.conf["paris_binlog_stream_dir"] = sd
    time.sleep(2)
    out = ship_now()
    check("segments_ship_from_the_base", bool(out.get("shipped")) and not out.get("error"), out)

    # ================================================================== 2. standby STOPPED
    seq0 = last_seq()
    rc, _o = ops("stop db2", 180)
    stopped["db2"] = rc == 0
    check("standby_db2_stopped", rc == 0)
    k_down, t_sale = sale("standby stopped")
    check("degrade_policy_sells_while_the_standby_is_down", t_sale is not None)
    dt = in_stream(k_down, sd) if t_sale else None
    check("standby_stopped_the_sale_is_in_the_continuous_stream_within_5_seconds", dt is not None and dt < 5, dt)
    ship_now()
    seg = shipped_with(k_down, priv, a, b, seq0) if t_sale else None
    el = time.time() - (t_sale or time.time())
    check("standby_stopped_the_sale_is_in_a_segment_on_BOTH_locations_within_2_minutes", seg is not None and el < 120, (seg and seg.seq, round(el)))
    rc, _o = ops("start db2", 180)
    stopped["db2"] = rc != 0
    ok, ev = standby_back()
    check("standby_back_caught_up_and_the_not_protected_period_closed", ok, ev and ev.get("problems"))

    # ================================================================== 3. standby BEHIND (its SQL thread stopped: it receives but does not apply)
    seq0 = last_seq()
    root("db2", "STOP SLAVE SQL_THREAD")
    stopped["sql"] = True
    k_behind, t_sale = sale("standby behind")
    behind = not BL.state_covers(root("db2", "select @@gtid_slave_pos")[0][0] or "", gtid_pos("db1"))
    check("standby_is_behind_the_primary", behind)
    dt = in_stream(k_behind, sd) if t_sale else None
    check("standby_behind_the_sale_is_in_the_continuous_stream_within_5_seconds", dt is not None and dt < 5, dt)
    ship_now()
    seg = shipped_with(k_behind, priv, a, b, seq0) if t_sale else None
    el = time.time() - (t_sale or time.time())
    check("standby_behind_the_sale_is_in_a_segment_on_BOTH_locations_within_2_minutes", seg is not None and el < 120, (seg and seg.seq, round(el)))
    root("db2", "START SLAVE SQL_THREAD")
    stopped["sql"] = False
    check("standby_catches_up_again", caught_up("db2", gtid_pos("db1")))

    # ================================================================== 4. B3 behind the primary
    frappe.cache.delete_keys(B3.CACHE + "behind")
    k_lag, _t = sale("not shipped yet")
    t = int(time.time())
    clear_alert_cache()
    w, wr = n_wa("BEHIND the main server"), n_alert_rows("BEHIND the main server")
    p1 = B3.check(now=t)
    p2 = B3.check(now=t + 16 * 60)
    check("b3_behind_the_primary_not_yet_an_alert_within_15_minutes", "binlog_behind_primary" not in p1, p1)
    check("b3_behind_the_primary_more_than_15_minutes_alert_row_and_owner_message", "binlog_behind_primary" in p2 and n_wa("BEHIND the main server") > w
          and n_alert_rows("BEHIND the main server") > wr, p2)
    ship_now()
    clear_alert_cache()
    w = n_wa("BEHIND the main server")
    p3 = B3.check(now=t + 17 * 60)
    check("positive_control_b3_caught_up_no_behind_alert", "binlog_behind_primary" not in p3 and n_wa("BEHIND the main server") == w, p3)

    # ================================================================== 5. a change of source server (the switch-over case) keeps one chain
    # Simulated in THIS process only: B3's source is moved to the standby db2 and back, while the application keeps writing to db1, so the real files of two real
    # servers (other names, other server ids, db2's log written by replication) go through the real shipping and restore code. A real promotion is in b4; it is
    # not repeated here (the witness secret is b4's own).
    rows_before = len(B3.seg_rows())
    k_x1, _t = sale("before the source change")
    caught_up("db2", gtid_pos("db1"))
    port = int(frappe.conf.get("db_port") or 3306)
    B3._host = lambda: ("db2", port)
    try:
        out2 = ship_now()
        k_x2, _t = sale("while db2 is the source")
        caught_up("db2", gtid_pos("db1"))
        out3 = ship_now()
    finally:
        B3._host = orig_host
    k_x3, _t = sale("back on db1")
    out4 = ship_now()
    rows = B3.seg_rows()
    new = rows[rows_before:]
    moved = [r for r in new if r.get("source_change")]
    check("source_change_segments_are_marked_with_the_new_server_and_start_position",
          [int(r.get("server_id") or 0) for r in moved] == [2, 1] and all(int(r.get("start_pos") or 0) > 4 for r in moved),
          [(r.seq, r.get("server_id"), r.get("start_pos"), r.binlog_file) for r in new])
    by_seq = {int(r.seq): r for r in rows}
    check("source_change_starts_exactly_where_the_previous_server_stopped_gtid",
          bool(moved) and all(r.get("gtid_start") and BL.state_same(r.get("gtid_start"), by_seq[int(r.seq) - 1].get("gtid_end")) for r in moved),
          [(r.seq, r.get("gtid_start"), by_seq.get(int(r.seq) - 1, {}).get("gtid_end")) for r in moved])
    check("no_chain_restart_and_no_gap_alert_across_the_source_change", not any(r.gap_before for r in rows) and not any(o.get("gap") for o in (out2, out3, out4))
          and BL.chain_problems(rows) == [], BL.chain_problems(rows)[:3])

    # ================================================================== 6. the whole chain and a restore to the last second
    txns = chain_txns(rows, priv, a)
    bad = no_gap_no_dup(txns)
    check("shipped_data_has_no_missing_and_no_duplicate_transaction_across_every_change", bool(txns) and not bad, bad[:5])
    res = B3.restore(mode="db", keep=True, use_stream=True, live_compare=False)
    kept_dbs.append(res.get("db"))
    got = {k: n for k, n in B3._qdb(res["db"], "select remarks, count(*) from `tabSales Invoice` where remarks like %s group by remarks", (f"B6PSALE-{RUNID}-%",))}
    want = set(STATE["keys"])
    check("restore_to_the_last_second_has_every_sale_of_the_drill_exactly_once_incl_standby_down_and_behind",
          set(got) == want and all(int(n) == 1 for n in got.values()) and k_down in got and k_behind in got,
          ({STATE["keys"].get(k, k): n for k, n in got.items()}, sorted(want - set(got))[:5], res.get("problem")))
except SystemExit as exc:
    info(str(exc))
except Exception as exc:  # noqa: BLE001
    import traceback

    print(scrub("".join(traceback.format_exception(exc)))[-3000:])
    check("script_raised", False)
finally:
    B3._host = orig_host
    try:
        if stopped["db2"]:
            ops("start db2", 180)
        if stopped["sql"]:
            root("db2", "START SLAVE SQL_THREAD")
    except Exception as exc:  # noqa: BLE001
        info(f"cleanup standby: {exc}")
    if stream:
        stream.terminate()
    frappe.set_user("Administrator")
    OW.owner_account, frappe.enqueue = orig_owner, orig_enqueue
    frappe.conf["paris_binlog_db_host"] = orig_binlog_host
    for d in kept_dbs:
        try:
            if d and d != frappe.conf.db_name:
                root("db1", f"DROP DATABASE IF EXISTS `{d}`")
        except Exception as exc:  # noqa: BLE001
            info(f"cleanup db: {exc}")
    try:
        frappe.db.rollback()
        frappe.db.sql("update `tabSingles` set value='0' where doctype=%s and field in ('enabled', 'binlog_enabled')", (B.SETTINGS,))
        frappe.db.sql("update `tabSingles` set value='None' where doctype=%s and field='target2_type'", (B.SETTINGS,))
        frappe.db.commit()
    except Exception as exc:  # noqa: BLE001
        info(f"cleanup settings: {exc}")
    try:
        ok, ev = standby_back(180)
        check("stack_left_as_found_db1_primary_db2_caught_up_standby_no_open_period", ok and int(root("db1", "select @@read_only")[0][0]) == 0, ev and ev.get("problems"))
    except Exception as exc:  # noqa: BLE001
        check("stack_left_as_found_db1_primary_db2_caught_up_standby_no_open_period", False, str(exc)[:200])
    try:
        root("db1", f"DROP USER IF EXISTS '{REPL_USER}'@'%'")
        root("db1", f"DROP USER IF EXISTS '{MON_USER}'@'%'")
    except Exception as exc:  # noqa: BLE001
        info(f"cleanup users: {exc}")
    check("no_password_in_any_ops_output", not any(MON_PW in o or REPL_PW in o for o in STATE["outs"]))
    try:
        update_site_config("pause_scheduler", paused_before if paused_before is not None else 0)
    except Exception as exc:  # noqa: BLE001
        info(f"cleanup scheduler: {exc}")
    shutil.rmtree(TMP, ignore_errors=True)
    bad_checks = [n for n, ok in RES if not ok]
    print(f"CHECK {SUITE} script_finished={'PASS' if RES and not bad_checks else 'FAIL'}  ({len(RES)} checks, {len(bad_checks)} failed: {bad_checks[:10]})", flush=True)
