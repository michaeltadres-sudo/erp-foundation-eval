"""B4 / D-105 + D-106 + D-107 runtime drill on a real ERPNext 16.60.0 site (bench console, whole file as one module). Fake data, fake switch-over secret, test stack only.
Prints CHECK b4 <name>=PASS|FAIL. Nothing here prints a password or the switch-over secret.

The test runs inside the backend container and has no Docker access: it asks the CI agent (scripts/paris_replica.sh ci-agent, started by scripts/erpnext_setup.sh in the
paris-features workflow) through request files in /tmp/paris_ops to build the second MariaDB server and the witness, and to kill / pause / stop / cut / corrupt / promote /
fence / rebuild. Every promotion goes through the witness with the owner's switch-over code (a fake RFC 6238 secret made here).

Order (roles swap on the way; db1 = the stack's `db`, db2 = the second container):
 0 setup: semi-sync AFTER_SYNC, encrypted channel (REQUIRE SSL + Master_SSL), standby read-only, monitoring, owner settings + permissions, backups read from the standby
 1 protected sales: on the standby's disk the moment the till gets "done"; count + hash equal on both
 2 standby slow (degrade, D-107 default): selling goes on, owner alerted, 'not protected' period opened and closed when back and caught up; nothing lost
 3 standby down (strict): the sale is refused; the main server does not finish ANY commit without the standby; back -> it finishes, on both
 4 sudden primary failure: kill db1; promotion refused while its lease runs; promoted after; no committed sale lost or duplicated; the app works on db2;
   old primary comes back read-only and cannot get a lease; rebuilt as the new standby
 5 switch-back (planned): fence db2, promote db1 (owner confirms FENCED), count + hash before / after, rebuild db2
 6 link to the standby lost: degrade sells, period marked, alert; link back -> caught up, period closed, nothing lost
 7 network partition: the primary loses the standby AND the witness: it makes itself read-only (no split-brain); the standby is promoted after the lease; the sale
   committed without protection during the partition is the only difference and is SAVED by the rebuild for the owner (D-107 'not protected' period)
 8 database corruption on the primary: detected there; the standby has the clean data (corruption is not replicated); switch-over; corrupted node wiped + rebuilt
 B6 (16 Dec 2026, part NET):
 0 every database link encrypted (RB4 F8 + RB3 m1): both servers require secure transport; for each login (application, monitoring, replication, binary-log reader,
   admin) a plain connection is REFUSED by the server and the TLS one works (positive control); the app, the monitor, the base dump and the binary-log copy use TLS
 9 the watchdog (RB4 F2): supervised (killed -> restarted), a stopped one is noticed by the monitor, forged witness answers are ignored (the primary still fences
   itself before the lease ends), and with its own database login broken AND the witness cut it still fences (measured from the cut); positive controls each time
10 the witness (RB4 F3): plain / forged / cross-node / replayed / tampered / unknown-sender / unknown-node messages refused, a signed one works; five wrong codes lock
   promotion with an alert (no code in any log), the lock survives a witness restart and ends after its time
"""
import base64
import os
import secrets
import subprocess
import tempfile
import threading
import time

import frappe

from paris_erp import backup as B
from paris_erp import binlog as B3
from paris_erp import replica as RP
from paris_erp import replica_logic as R
import paris_erp.owner as OW

OWNER, SM, CASHIER = "b4.owner@example.com", "b4.sm@example.com", "b4.cashier@example.com"
RUNID = secrets.token_hex(3)
OPS = "/tmp/paris_ops"
RES = []
SECRET = base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")          # fake owner switch-over secret, this test only
MON_USER, MON_PW = "paris_mon", "Mon-" + secrets.token_urlsafe(18)
COMPANY = frappe.db.get_value("Company", {}, "name")
STATE = {"primary": "db1", "standby": "db2", "used_step": None, "n": 0, "ok": set(), "outs": []}


def check(name, ok, info=None):
    RES.append((name, bool(ok)))
    print(f"CHECK b4 {name}={'PASS' if ok else 'FAIL'}" + (f"  ({str(info)[:200]})" if info is not None and not ok else ""), flush=True)


def info(msg):
    print("INFO b4 " + str(msg)[:400].replace(MON_PW, "***").replace(SECRET, "***"), flush=True)


def ops(cmd, timeout=900):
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
            info(f"ops '{cmd.split()[0]} {' '.join(cmd.split()[1:2])}' exit {rc}: " + " | ".join(lines[-4:-1]))
            return rc, txt
        time.sleep(0.5)
    info(f"ops '{cmd.split()[0]}' timed out")
    return 98, ""


def code():
    """A fresh code of the owner's switch-over secret (a code is accepted once per 30-second step)."""
    while int(time.time()) // 30 == STATE["used_step"]:
        time.sleep(1)
    STATE["used_step"] = int(time.time()) // 30
    return R.totp(SECRET, time.time())


def host(node):
    return "db" if node == "db1" else node


ROOT = (frappe.conf.get("paris_backup_drill_db_root_user") or "root", frappe.conf.get("paris_backup_drill_db_root_password") or "admin")          # read once: also used from a thread


CA = [frappe.conf.get("db_ssl_ca")]          # B6: kept here (not read from frappe.conf) because root() also runs in a thread; refreshed by reconnect()


def tls():
    """B6: once compose-up has set db_ssl_ca (the test stack's CA) every test login uses TLS with the server certificate verified (the servers then refuse plain logins)."""
    ca = CA[0]
    return {"ca": ca, "check_hostname": True} if ca else None


def root(node, sql, args=None, db=None, read_timeout=30):
    import pymysql

    conn = pymysql.connect(host=host(node), user=ROOT[0], password=ROOT[1], database=db, autocommit=True, connect_timeout=5, read_timeout=read_timeout, ssl=tls())
    try:
        with conn.cursor() as c:
            c.execute(sql, args)
            return c.fetchall()
    finally:
        conn.close()


def app_conn(node):
    import pymysql

    return pymysql.connect(host=host(node), user=frappe.conf.get("db_user") or frappe.conf.db_name, password=frappe.conf.db_password, database=frappe.conf.db_name,
                           autocommit=True, connect_timeout=5, read_timeout=10, ssl=tls())


def slave(node):
    import pymysql

    rows = root(node, "SHOW SLAVE STATUS")
    if not rows:
        return {}
    conn = pymysql.connect(host=host(node), user=frappe.conf.get("paris_backup_drill_db_root_user") or "root",
                           password=frappe.conf.get("paris_backup_drill_db_root_password") or "admin", cursorclass=pymysql.cursors.DictCursor, connect_timeout=5, ssl=tls())
    try:
        with conn.cursor() as c:
            c.execute("SHOW SLAVE STATUS")
            return c.fetchone() or {}
    finally:
        conn.close()


def reconnect():
    """After point-app: re-read the site config (db_host, paris_replica_host, paris_binlog_db_host) and connect again."""
    frappe.local.conf = frappe._dict(frappe.get_site_config())
    CA[0] = frappe.local.conf.get("db_ssl_ca")
    try:
        frappe.db.close()
    except Exception:  # noqa: BLE001
        pass
    frappe.connect()
    frappe.local.conf["paris_replica_monitor_user"], frappe.local.conf["paris_replica_monitor_password"] = MON_USER, MON_PW
    frappe.local.conf["pause_scheduler"] = 1
    frappe.set_user("Administrator")


def link(node, user, pw, plain):
    """B6: one login over a plain connection (TLS switched off in the client) or over TLS with the CA. Returns (ok, the session's cipher or the error)."""
    import pymysql

    try:
        kw = {"ssl_disabled": True} if plain else {"ssl": tls() or {"check_hostname": False}}
        conn = pymysql.connect(host=host(node), user=user, password=pw, connect_timeout=5, read_timeout=10, **kw)
        try:
            with conn.cursor() as c:
                c.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
                row = c.fetchone()
            return True, (row[1] if row else "")
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)[:120].replace(pw, "***")


def plain_refused_tls_works(name, node, user, pw):
    ok_plain, why = link(node, user, pw, plain=True)
    ok_tls, cipher = link(node, user, pw, plain=False)
    check(f"{name}_plain_connection_REFUSED_by_the_server_tls_works", not ok_plain and ok_tls and bool(cipher), (ok_plain, why, ok_tls, cipher))


def read_only_of(node):
    try:
        return int(root(node, "select @@read_only")[0][0])
    except Exception:  # noqa: BLE001
        return -1


def wait_read_only(node, t0, limit):
    """Seconds from t0 until `node` reports read_only = 1 (None if not within `limit` seconds of t0)."""
    while time.time() - t0 < limit:
        if read_only_of(node) == 1:
            return round(time.time() - t0, 1)
        time.sleep(1)
    return None


def kv(text, key):
    for w in str(text).split():
        if w.startswith(key + "="):
            return w.split("=", 1)[1]
    return ""


def wstat(out):
    """The witness's STATUS answer as words: primary, epoch, lease seconds left, locked (B6)."""
    lines = [ln for ln in str(out).splitlines() if ln.startswith("STATUS ")]
    return lines[-1].split()[1:] if lines else []


def fp(node):
    rows = root(node, "select remarks, name, docstatus, grand_total from `tabSales Invoice` where remarks like %s", (f"B4SALE-{RUNID}-%",), db=frappe.conf.db_name)
    return R.sales_fingerprint(rows)


def wait_same(a, b, timeout=60):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            fa, fb = fp(a), fp(b)
            if fa["sha256"] == fb["sha256"]:
                return fa, fb
        except Exception:  # noqa: BLE001
            pass
        time.sleep(1)
    try:
        return fp(a), fp(b)
    except Exception as exc:  # noqa: BLE001
        return {"count": -1, "sha256": str(exc)[:60], "items": {}}, {"count": -2, "sha256": "", "items": {}}


def sale(rate=100, expect_ok=True):
    """One sale (a submitted Sales Invoice of a fake service item); its business key is in remarks. Returns (key, name, seconds) or (key, None, error)."""
    STATE["n"] += 1
    key = f"B4SALE-{RUNID}-{STATE['n']:03d}"
    t0 = time.time()
    try:
        si = frappe.get_doc({"doctype": "Sales Invoice", "company": COMPANY, "customer": "B4 Test Customer", "remarks": key, "due_date": frappe.utils.nowdate(),
                             "items": [{"item_code": "B4-SVC", "qty": 1, "rate": rate}]})
        si.insert(ignore_permissions=True)
        si.submit()
        frappe.db.commit()
        STATE["ok"].add(key)
        return key, si.name, time.time() - t0
    except Exception as exc:  # noqa: BLE001
        try:
            frappe.db.rollback()
        except Exception:  # noqa: BLE001  (the watchdog ended this session when it fenced the server: connect again)
            reconnect()
        if expect_ok:
            info(f"sale failed: {str(exc)[:300]}")
        return key, None, str(exc)


def gap():
    return RP.open_gap()


def n_alert(text):
    return frappe.db.count("PARIS WhatsApp Message", {"status": "Pending", "message": ["like", f"PARIS backup:%{text}%"]})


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
        d = frappe.get_doc({"doctype": "User", "email": email, "first_name": "B4 " + role, "send_welcome_email": 0, "roles": [{"role": role}]})
        d.flags.ignore_permissions = True
        d.insert()
    frappe.db.commit()


def masters():
    if not frappe.db.exists("Customer", "B4 Test Customer"):
        frappe.get_doc({"doctype": "Customer", "customer_name": "B4 Test Customer", "customer_group": frappe.db.get_value("Customer Group", {"is_group": 0}, "name") or "All Customer Groups",
                        "territory": frappe.db.get_value("Territory", {"is_group": 0}, "name") or "All Territories"}).insert(ignore_permissions=True)
    if not frappe.db.exists("Item", "B4-SVC"):
        frappe.get_doc({"doctype": "Item", "item_code": "B4-SVC", "item_name": "B4 test service (fake)", "item_group": frappe.db.get_value("Item Group", {"is_group": 0}, "name") or "All Item Groups",
                        "stock_uom": "Nos", "is_stock_item": 0, "is_sales_item": 1}).insert(ignore_permissions=True)
    frappe.db.commit()


def as_owner(fn):
    frappe.set_user(OWNER)
    try:
        return fn()
    finally:
        frappe.set_user("Administrator")


def monitor_until(pred, timeout=90):
    t0, ev = time.time(), None
    while time.time() - t0 < timeout:
        try:
            # a heartbeat write on the primary (no sale): MariaDB turns semi-sync back ON when the caught-up standby acknowledges the next write
            root(STATE["primary"], "CREATE TABLE IF NOT EXISTS paris_ha.heartbeat (id INT PRIMARY KEY, ts TIMESTAMP(6)) ENGINE=InnoDB")
            root(STATE["primary"], "REPLACE INTO paris_ha.heartbeat VALUES (1, NOW(6))")
        except Exception:  # noqa: BLE001
            pass
        try:
            ev = RP.monitor()
            if ev and pred(ev):
                return ev
        except Exception as exc:  # noqa: BLE001
            info(f"monitor: {str(exc)[:200]}")
            frappe.db.rollback()
        time.sleep(2)
    return ev


def promote(node, fenced=False):
    rc, out = ops(f"promote {node} {code()}" + (" FENCED" if fenced else ""))
    if rc == 0:
        STATE["primary"], STATE["standby"] = node, None
        reconnect()
    return rc, out


def rebuild(old, new):
    rc, out = ops(f"rebuild {old} {new}")
    if rc == 0:
        STATE["standby"] = old
        reconnect()
    return rc, out


orig_owner = OW.owner_account
tmp = tempfile.mkdtemp(prefix="b4test-")
os.chmod(tmp, 0o700)
paused_before = frappe.conf.get("pause_scheduler")
try:
    from frappe.installer import update_site_config

    update_site_config("pause_scheduler", 1)          # the real scheduler would race the test's own monitor calls (B2/B3 lesson); restored at the end
    frappe.set_user("Administrator")
    frappe.conf["pause_scheduler"] = 1
    alive = os.path.exists(f"{OPS}/agent.alive") and time.time() - int(open(f"{OPS}/agent.alive").read().strip() or 0) < 15
    check("ci_agent_is_running_on_the_runner", alive)
    if not alive:
        raise SystemExit("no CI agent: the standby cannot be built")
    for u, r in ((OWNER, "System Manager"), (SM, "System Manager"), (CASHIER, "Sales User")):
        user(u, r)
    OW.owner_account = lambda: OWNER
    masters()
    check("default_policy_is_degrade_before_any_owner_choice_D107", RP.settings()["replica_policy"] == "degrade")

    # ================================================================== 0. setup
    fd = os.open(f"{OPS}/witness.secret", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        fh.write(SECRET + "\n")
    rc, out = ops("compose-up", 900)
    check("test_stack_second_database_server_witness_and_replication_built", rc == 0, out[-300:])
    reconnect()          # B6: compose-up set db_ssl_ca and the servers now refuse plain logins: read the config again before any login
    root("db1", f"CREATE USER IF NOT EXISTS '{MON_USER}'@'%' IDENTIFIED BY '{MON_PW}'")
    root("db1", f"ALTER USER '{MON_USER}'@'%' IDENTIFIED BY '{MON_PW}'")
    root("db1", f"GRANT SLAVE MONITOR, BINLOG MONITOR, REPLICATION MASTER ADMIN ON *.* TO '{MON_USER}'@'%'")
    root("db1", f"GRANT SELECT ON paris_ha.* TO '{MON_USER}'@'%'")          # B6 / RB4 F2: the monitor reads the watchdog's heartbeat row (no shop data)
    reconnect()

    # ---- B6 / RB4 F8 + RB3 m1: every database link is encrypted; the SERVER refuses a plain login (not only a flag in mysql.user)
    rst = []
    for n in ("db1", "db2"):
        try:
            rst.append(int(root(n, "select @@require_secure_transport")[0][0]))
        except Exception as exc:  # noqa: BLE001
            rst.append(str(exc)[:80])
    check("both_database_servers_require_secure_transport", rst == [1, 1], rst)
    try:
        cip = frappe.db.sql("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
    except Exception as exc:  # noqa: BLE001
        cip = str(exc)[:80]
    check("application_connection_uses_tls_with_the_server_certificate_verified", bool(frappe.conf.get("db_ssl_ca")) and bool(cip) and bool(cip[0][1]), cip)
    plain_refused_tls_works("application_login", "db1", frappe.conf.get("db_user") or frappe.conf.db_name, frappe.conf.db_password)
    plain_refused_tls_works("monitoring_login", "db1", MON_USER, MON_PW)
    plain_refused_tls_works("monitoring_login_on_the_standby", "db2", MON_USER, MON_PW)
    plain_refused_tls_works("admin_login", "db1", ROOT[0], ROOT[1])
    try:
        mc = RP._monitor_conn("db2")
        try:
            with mc.cursor() as cur:
                cur.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
                mcip = (cur.fetchone() or {}).get("Value")
        finally:
            mc.close()
    except Exception as exc:  # noqa: BLE001
        mcip = None
        info(f"monitor connection: {str(exc)[:150]}")
    check("app_monitor_connection_to_the_standby_uses_tls", bool(mcip), mcip)
    v = root("db1", "select @@rpl_semi_sync_master_enabled, @@rpl_semi_sync_master_wait_point, @@read_only, @@server_id")[0]
    st = dict(root("db1", "show global status like 'Rpl_semi_sync_master_%'"))
    check("primary_semi_sync_on_AFTER_SYNC_lossless_with_one_acknowledging_standby", int(v[0]) == 1 and v[1] == "AFTER_SYNC" and st.get("Rpl_semi_sync_master_status") == "ON"
          and int(st.get("Rpl_semi_sync_master_clients") or 0) >= 1, (v, st))
    s2 = slave("db2")
    check("standby_replicates_with_gtid_over_tls_verified_certificate", s2.get("Slave_IO_Running") == "Yes" and s2.get("Slave_SQL_Running") == "Yes" and
          s2.get("Master_SSL_Allowed") == "Yes" and s2.get("Master_SSL_Verify_Server_Cert") == "Yes" and s2.get("Using_Gtid") == "Slave_Pos", {k: s2.get(k) for k in ("Slave_IO_Running", "Master_SSL_Allowed", "Using_Gtid")})
    ssl = root("db1", "select ssl_type from mysql.user where user = 'paris_repl'")
    # B6 (D-072, reason recorded): RB4 F11 - this check only READ mysql.user.ssl_type, so its name claimed more than it proved. It now also proves it: the CI agent
    # tries the replication login from the standby (password read inside the standby container, never shown) over a plain connection (must be REFUSED by the
    # server) and over TLS with the CA and a verified certificate (positive control: must work). The old assertion is kept.
    rc, out = ops("repl-probe db2 db1")
    check("replication_login_REQUIRES_tls_a_plain_connection_is_refused_by_the_server", bool(ssl) and all(r[0] == "ANY" for r in ssl) and rc == 0
          and kv(out, "plain") == "refused" and kv(out, "tls") == "ok", (ssl, out[-200:]))
    check("standby_is_read_only_server_id_2", [int(x) for x in root("db2", "select @@read_only, @@server_id")[0]] == [1, 2])
    try:
        c = app_conn("db2")
        try:
            with c.cursor() as cur:
                cur.execute("insert into `tabToDo` (name, description) values (%s, 'b4 write on the standby')", ("B4X" + RUNID,))
            wrote = True
        finally:
            c.close()
    except Exception as exc:  # noqa: BLE001
        wrote = "read-only" not in str(exc) and "1290" not in str(exc)
    check("application_login_cannot_write_on_the_standby", not wrote)
    check("witness_holds_db1_epoch_1", "STATUS db1 1" in ops("witness-status")[1])

    # owner settings and permissions (D-097 capabilities BKP-REPLICA / BKP-SWITCHOVER / BKP-VIEW, with step-up; others refused and alerted)
    for who in (SM, CASHIER):
        frappe.set_user(who)
        check(f"{who.split('@')[0]}_cannot_change_the_standby_policy", raises(lambda: RP.save_replica_settings(replica_policy="degrade"), frappe.PermissionError))
        check(f"{who.split('@')[0]}_cannot_request_a_switch_over", raises(lambda: RP.request_switchover(to_node="db2", reason="x"), frappe.PermissionError))
        check(f"{who.split('@')[0]}_cannot_read_the_standby_status", raises(lambda: RP.status(), frappe.PermissionError))
        frappe.set_user("Administrator")
    frappe.db.rollback()
    check("bad_values_refused", as_owner(lambda: raises(lambda: RP.save_replica_settings(replica_policy="async"), frappe.ValidationError) and
                                         raises(lambda: RP.save_replica_settings(replica_slow_ms=10), frappe.ValidationError)))
    before_alerts = n_alert("Standby server settings changed")
    as_owner(lambda: RP.save_replica_settings(replica_enabled=1, replica_policy="degrade", replica_slow_ms=2000, replica_lag_alert_seconds=30))
    frappe.db.commit()
    check("owner_switches_the_standby_on_degrade_change_is_alerted", RP.settings()["replica_enabled"] == 1 and n_alert("Standby server settings changed") > before_alerts)
    check("degrade_policy_applied_to_the_server_wait_time_2000ms", int(root("db1", "select @@rpl_semi_sync_master_timeout")[0][0]) == 2000)
    ev = monitor_until(lambda e: e["state"] == "protected")
    check("monitor_says_protected_no_open_period", ev and ev["state"] == "protected" and not gap(), ev and ev["problems"])
    rq = as_owner(lambda: RP.request_switchover(to_node="db2", reason="drill"))
    check("owner_switch_over_request_is_logged_alerted_and_gives_the_steps", "promote db2" in " ".join(rq["steps"]) and n_alert("switch-over to db2") >= 1)
    card = as_owner(lambda: B.status_card())
    check("owner_card_has_the_standby_block", (card.get("standby") or {}).get("policy") == "degrade")

    # D-072 / B6 part PITR (RB5 R5-01): this check was "backups_read_from_the_standby_server_id_2_with_a_gtid_position". Reading B3 from the standby made B3 copy
    # nothing new while the standby was down or behind (R5-01, Major). The design changed: point-app now sets paris_binlog_db_host to the PRIMARY and B3 refuses a
    # source that is not the server the application writes to (proven in b6p_runtime_attacks.py). The intent is kept: the B3 base dump + binary log read the
    # server set by point-app, with a GTID position; only the expected server changed (db1 = server id 1).
    b3u, b3p = "paris_b4b_" + RUNID, "Pw-" + secrets.token_urlsafe(18)
    root("db1", f"CREATE USER IF NOT EXISTS '{b3u}'@'%' IDENTIFIED BY '{b3p}'")
    root("db1", f"GRANT REPLICATION SLAVE, BINLOG MONITOR, RELOAD ON *.* TO '{b3u}'@'%'")
    root("db1", f"GRANT SELECT, SHOW VIEW, TRIGGER, LOCK TABLES, EVENT ON `{frappe.conf.db_name}`.* TO '{b3u}'@'%'")
    frappe.conf["paris_binlog_db_user"], frappe.conf["paris_binlog_db_password"] = b3u, b3p
    time.sleep(2)
    try:
        conn = B3.connect()
        sid = int(B3._q(conn, "select @@server_id")[0][0])
        conn.close()
        coords = B3.base_dump(os.path.join(tmp, "base.sql.gz"))
        check("backups_read_from_the_primary_server_id_1_with_a_gtid_position_R5_01", frappe.conf.get("paris_binlog_db_host") == "db" and sid == 1 and bool(coords.get("gtid")), (sid, coords))
    except Exception as exc:  # noqa: BLE001
        check("backups_read_from_the_primary_server_id_1_with_a_gtid_position_R5_01", False, str(exc)[:200])
    # B6 / RB3 m1: the binary-log reader's login and the B3 copy command line (the same defaults file as the base dump and the continuous stream) use TLS
    plain_refused_tls_works("binlog_reader_login_on_the_standby", "db2", b3u, b3p)
    try:
        conn = B3.connect()
        bcip = B3._q(conn, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        lastlog = B3._q(conn, "SHOW BINARY LOGS")[-1][0]
        conn.close()
        dfile = B3.defaults_file(tmp)
        dtxt = open(dfile).read()
        outs = []
        for extra in ([], ["--skip-ssl"]):
            d = tempfile.mkdtemp(dir=tmp)
            r = subprocess.run(["mariadb-binlog", f"--defaults-extra-file={dfile}", *extra, "--read-from-remote-server", "--raw", f"--result-file={d}/", lastlog],
                               capture_output=True, text=True, timeout=120)  # nosemgrep: fixed list
            outs.append((r.returncode, os.path.exists(os.path.join(d, lastlog)), (r.stderr or "")[-100:].replace(b3p, "***")))
        check("binlog_reader_connection_and_binlog_copy_use_tls_verified_plain_copy_refused", bool(bcip) and "ssl-verify-server-cert" in dtxt and "ssl-ca=" in dtxt
              and outs[0][0] == 0 and outs[0][1] and outs[1][0] != 0, (bcip, outs))
    except Exception as exc:  # noqa: BLE001
        check("binlog_reader_connection_and_binlog_copy_use_tls_verified_plain_copy_refused", False, str(exc)[:200].replace(b3p, "***"))

    # ================================================================== 1. protected sales
    keys = []
    io_ok = True
    for i in range(5):
        k, name, secs = sale(100 + i)
        keys.append(k)
        if name:
            last = frappe.db.sql("select @@last_gtid")[0][0]
            io = slave("db2").get("Gtid_IO_Pos") or ""
            io_ok = io_ok and R.gtid_ge(io, last)          # read at once, no waiting: AFTER_SYNC means the standby had it before "done"
    check("protected_sales_saved", all(fp("db1")["items"].get(k) for k in keys))
    check("every_sale_was_on_the_standby_disk_when_the_till_got_done_AFTER_SYNC", io_ok)
    a, b = wait_same("db1", "db2")
    check("protected_sales_count_and_hash_equal_on_both_servers", a["count"] == b["count"] == 5 and a["sha256"] == b["sha256"], (a["count"], b["count"]))

    # ================================================================== 2. standby slow (degrade, D-107)
    ops("pause db2")
    k1, n1, t1 = sale(201)
    k2, n2, t2 = sale(202)
    g = gap()
    check("degrade_standby_slow_selling_goes_on", bool(n1 and n2), (t1, t2))
    check("degrade_the_sale_waited_for_the_standby_at_most_the_owner_time", isinstance(t1, float) and 1.5 <= t1 < 30, t1)
    check("degrade_not_protected_period_opened_with_the_sales_counted", bool(g) and int(g.unprotected_sales or 0) >= 2, g)
    check("degrade_owner_alerted_at_once", n_alert("NOT protected by the standby") >= 1)
    ev = RP.monitor()
    check("monitor_reports_not_protected_and_alerts", ev and not ev["protected"] and n_alert("Standby server:") >= 1, ev and ev["problems"])
    ops("unpause db2")
    sale(203)
    ev = monitor_until(lambda e: e["protected"] and e["caught_up"] and not gap())
    check("degrade_period_closed_only_when_standby_back_and_caught_up", ev and ev["protected"] and not gap() and n_alert("protected again") >= 1)
    a, b = wait_same("db1", "db2")
    check("degrade_no_sale_lost_after_the_standby_came_back", a["sha256"] == b["sha256"] and a["count"] == 8, (a["count"], b["count"]))
    check("owner_status_shows_the_not_protected_period", len(as_owner(lambda: RP.status())["recent_gaps"]) >= 1)

    # ================================================================== 3. standby down (strict)
    as_owner(lambda: RP.save_replica_settings(replica_policy="strict"))
    frappe.db.commit()
    check("strict_policy_applied_to_the_server_wait_time_max", int(root("db1", "select @@rpl_semi_sync_master_timeout")[0][0]) == R.STRICT_TIMEOUT_MS)
    root("db1", "CREATE TABLE IF NOT EXISTS paris_ha.probe (id VARCHAR(40) PRIMARY KEY) ENGINE=InnoDB")          # before the stop: DDL waits for the standby too
    ops("stop db2")
    t0 = time.time()
    while time.time() - t0 < 30 and int(dict(root("db1", "show global status like 'Rpl_semi_sync_master_clients'")).get("Rpl_semi_sync_master_clients", 0)) > 0:
        time.sleep(1)
    k, name, err = sale(301, expect_ok=False)
    check("strict_standby_down_the_sale_is_REFUSED_before_anything_is_saved", name is None and "STANDBY_DOWN" in str(err), str(err)[:150])
    check("strict_refused_sale_does_not_exist", not fp("db1")["items"].get(k))
    done = {}

    def probe():
        try:
            done["r"] = root("db1", "INSERT INTO paris_ha.probe VALUES (%s)", ("strict-" + RUNID,), read_timeout=900)
        except Exception as exc:  # noqa: BLE001
            done["err"] = str(exc)[:200]

    th = threading.Thread(target=probe, daemon=True)
    th.start()
    th.join(8)
    check("strict_the_main_server_does_not_finish_a_commit_without_the_standby", th.is_alive())
    ops("start db2")
    th.join(120)
    check("strict_the_waiting_commit_finishes_when_the_standby_is_back", not th.is_alive() and "err" not in done, done.get("err"))
    t0 = time.time()
    while time.time() - t0 < 30 and not root("db2", "select 1 from paris_ha.probe where id = %s", ("strict-" + RUNID,)):
        time.sleep(1)
    check("strict_that_commit_is_on_the_standby_too", bool(root("db2", "select 1 from paris_ha.probe where id = %s", ("strict-" + RUNID,))))
    RP.flush_pending()
    as_owner(lambda: RP.save_replica_settings(replica_policy="degrade"))
    frappe.db.commit()
    check("strict_refusal_reached_the_owner_record_once_writes_resumed", n_alert("STRICT mode") >= 1)
    monitor_until(lambda e: e["protected"] and e["caught_up"])

    # ================================================================== 4. sudden primary failure
    for i in range(3):
        sale(400 + i)
    before = wait_same("db1", "db2")[0]
    ops("kill db1")
    rc, out = ops(f"promote db2 {code()}")
    check("promotion_REFUSED_while_the_dead_primary_lease_may_still_run", rc != 0 and "lease" in out, out[-200:])
    time.sleep(R.LEASE_S + 2)
    rc, out = promote("db2")
    check("standby_promoted_after_the_lease_with_the_owner_code", rc == 0 and frappe.conf.get("db_host") == "db2", out[-200:])
    after = fp("db2")
    cmp_ = R.compare_sales(before, after)
    check("sudden_failure_no_committed_sale_lost_or_duplicated_count_and_hash", cmp_["ok"] and after["count"] == before["count"] == 11, cmp_)
    k, name, secs = sale(410)
    check("application_works_on_the_new_primary", bool(name))
    check("no_standby_yet_marked_not_protected", bool(gap()))
    ops("start db1")
    try:
        c = app_conn("db1")
        try:
            with c.cursor() as cur:
                cur.execute("insert into `tabToDo` (name, description) values (%s, 'b4 write on the old primary')", ("B4O" + RUNID,))
            wrote = True
        finally:
            c.close()
    except Exception as exc:  # noqa: BLE001
        wrote = "read-only" not in str(exc) and "1290" not in str(exc)
    check("old_primary_comes_back_READ_ONLY_no_split_brain", not wrote)
    check("witness_epoch_2_db2", "STATUS db2 2" in ops("witness-status")[1])
    rc, out = rebuild("db1", "db2")
    check("old_primary_rebuilt_as_the_new_standby", rc == 0 and slave("db1").get("Slave_IO_Running") == "Yes")
    ev = monitor_until(lambda e: e["protected"] and e["caught_up"] and not gap())
    check("protected_again_after_the_rebuild_period_closed", ev and ev["protected"] and not gap())
    a, b = wait_same("db2", "db1")
    check("after_rebuild_both_have_every_sale", a["sha256"] == b["sha256"] and a["count"] == 12)

    # ================================================================== 5. switch-back (planned)
    for i in range(3):
        sale(500 + i)
    before = wait_same("db2", "db1")[0]
    rc, out = ops("fence db2")
    check("switch_back_old_primary_fenced_read_only_first", rc == 0 and int(root("db2", "select @@read_only")[0][0]) == 1)
    rc, out = promote("db1", fenced=True)
    check("switch_back_promoted_db1_with_owner_code_and_confirmed_fencing", rc == 0 and frappe.conf.get("db_host") == "db")
    after = fp("db1")
    cmp_ = R.compare_sales(before, after)
    check("switch_back_no_sale_lost_or_duplicated_count_and_hash", cmp_["ok"] and after["count"] == 15, cmp_)
    k, name, secs = sale(510)
    rc, out = rebuild("db2", "db1")
    ev = monitor_until(lambda e: e["protected"] and e["caught_up"] and not gap())
    a, b = wait_same("db1", "db2")
    check("switch_back_complete_both_servers_equal_protected", rc == 0 and bool(name) and ev and ev["protected"] and a["sha256"] == b["sha256"] and a["count"] == 16,
          (rc, out[-150:], ev and ev["problems"], a["count"], b["count"]))          # B6: details printed on failure only (the assertion is unchanged)

    # ================================================================== 6. link to the standby lost
    ops("cut db2 repl")
    k, name, secs = sale(601)
    check("link_lost_degrade_selling_goes_on_period_marked", bool(name) and bool(gap()))
    ev = monitor_until(lambda e: not e["protected"], 30)
    check("link_lost_monitor_alerts", ev and not ev["protected"], ev and ev["problems"])
    ops("heal db2 repl")
    ev = monitor_until(lambda e: e["protected"] and e["caught_up"] and not gap(), 120)
    a, b = wait_same("db1", "db2")
    check("link_back_caught_up_period_closed_nothing_lost", ev and ev["protected"] and not gap() and a["sha256"] == b["sha256"] and a["count"] == 17,
          (ev and ev["problems"], a["count"], b["count"]))          # B6: details printed on failure only (the assertion is unchanged)

    # ================================================================== 7. network partition: the primary loses the standby AND the witness
    before = wait_same("db1", "db2")[0]
    ops("cut db1 repl")
    ops("cut db1 wit")
    k_part, name_part, secs = sale(701)
    check("partition_degrade_sale_committed_without_protection_is_marked", bool(name_part) and bool(gap()))
    t0 = time.time()
    ro = 0
    while time.time() - t0 < 60:
        ro = int(root("db1", "select @@read_only")[0][0])
        if ro:
            break
        time.sleep(2)
    check("partition_isolated_primary_makes_itself_READ_ONLY_before_the_lease_ends", ro == 1 and time.time() - t0 < R.LEASE_S + 5, round(time.time() - t0))
    k, name, err = sale(702, expect_ok=False)
    check("partition_isolated_primary_refuses_writes_no_split_brain", name is None)
    time.sleep(max(0, R.LEASE_S + 2 - (time.time() - t0)))
    rc, out = promote("db2")
    check("partition_standby_promoted_after_the_lease", rc == 0)
    after = fp("db2")
    cmp_ = R.compare_sales(before, after)
    check("partition_every_PROTECTED_sale_is_on_the_new_primary", cmp_["ok"], cmp_)
    check("partition_the_unprotected_sale_is_the_only_difference", k_part not in after["items"] and fp("db1")["items"].get(k_part))
    ops("heal db1 repl")
    ops("heal db1 wit")
    rc, out = rebuild("db1", "db2")
    check("partition_rebuild_saves_the_unprotected_transactions_for_the_owner_first", rc == 0 and "saved" in out and "WARNING" in out, out[-300:])
    ev = monitor_until(lambda e: e["protected"] and e["caught_up"] and not gap(), 120)
    a, b = wait_same("db2", "db1")
    check("partition_resolved_one_primary_protected_equal", ev and ev["protected"] and a["sha256"] == b["sha256"])

    # ================================================================== 8. database corruption on the primary (db2 now)
    before = wait_same("db2", "db1")[0]
    rc, out = ops(f"corrupt db2 {frappe.conf.db_name}")
    ops("start db2")
    try:
        bad = fp("db2")["sha256"] != before["sha256"]
    except Exception as exc:  # noqa: BLE001
        bad = True
        info(f"corrupted primary: {str(exc)[:120]}")
    check("corruption_on_the_primary_is_detected_there", rc == 0 and bad)
    check("corruption_is_NOT_on_the_standby_count_and_hash_unchanged", fp("db1")["sha256"] == before["sha256"])
    chk = root("db1", f"CHECK TABLE `{frappe.conf.db_name}`.`tabSales Invoice`")
    check("standby_table_check_ok", chk and chk[-1][-1] == "OK", chk)
    rc, out = promote("db1", fenced=True)
    after = fp("db1")
    k, name, secs = sale(801)
    check("corruption_switched_over_to_the_clean_standby_nothing_lost_app_works", rc == 0 and R.compare_sales(before, after)["ok"] and bool(name))
    ops("wipe db2")
    rc, out = rebuild("db2", "db1")
    ev = monitor_until(lambda e: e["protected"] and e["caught_up"] and not gap(), 120)
    a, b = wait_same("db1", "db2")
    check("corrupted_node_wiped_and_rebuilt_as_standby_equal", rc == 0 and ev and ev["protected"] and a["sha256"] == b["sha256"])
    want = STATE["ok"] - {k_part}
    check("final_every_confirmed_sale_exactly_once_except_the_one_sold_unprotected_in_the_partition", set(a["items"]) == want and
          all(len(v) == 1 for v in a["items"].values()), (len(a["items"]), len(want)))

    # ================================================================== 9. B6 / RB4 F2: the watchdog (primary db1, standby db2)
    silent = R.PROBLEM_TEXT.get("watchdog_silent", "watchdog")
    rc, out = ops("watchdog-state db1")
    pid0 = kv(out, "pid")
    check("watchdog_runs_under_a_supervisor_with_a_fresh_heartbeat", rc == 0 and kv(out, "alive") == "1" and kv(out, "sup") == "1"
          and kv(out, "hb_age").isdigit() and int(kv(out, "hb_age")) <= 10, out[-200:])
    ops("watchdog-kill db1")
    t0, out = time.time(), ""
    while time.time() - t0 < 30:
        rc, out = ops("watchdog-state db1")
        if kv(out, "alive") == "1" and kv(out, "pid") not in ("", pid0) and kv(out, "hb_age").isdigit() and int(kv(out, "hb_age")) <= 5:
            break
        time.sleep(2)
    check("killed_watchdog_is_restarted_by_its_supervisor", kv(out, "alive") == "1" and kv(out, "pid") not in ("", pid0), out[-200:])
    before_alerts = n_alert(silent)
    ops("watchdog-stop db1")
    ev = monitor_until(lambda e: "watchdog_silent" in e["problems"], 120)
    check("stopped_watchdog_is_noticed_by_the_monitor_and_the_owner_alerted", bool(ev) and "watchdog_silent" in ev["problems"] and n_alert(silent) > before_alerts,
          ev and ev["problems"])
    ops("watchdog-start db1")
    ev = monitor_until(lambda e: "watchdog_silent" not in e["problems"] and e["protected"], 60)
    check("restarted_watchdog_clears_the_problem", bool(ev) and "watchdog_silent" not in ev["problems"], ev and ev["problems"])

    # 9a. an on-path attacker answers the watchdog's renewals with a forged "OK" (the node is moved onto a network where a fake witness answers every request)
    check("before_the_forged_witness_db1_is_the_writable_primary", read_only_of("db1") == 0)
    t0 = time.time()
    rc, out = ops("fake-witness db1 on")
    took = wait_read_only("db1", t0, R.LEASE_S + 15)
    rc2, out2 = ops("fake-witness db1 off")
    forged = kv(out2, "forged")
    check("forged_witness_answers_are_ignored_the_primary_fences_itself_before_the_lease_ends", rc == 0 and took is not None and took < R.LEASE_S
          and forged.isdigit() and int(forged) >= 2, (took, forged, out[-120:]))
    k, name, err = sale(901, expect_ok=False)
    check("forged_witness_the_fenced_primary_refuses_sales_no_split_brain", name is None)
    time.sleep(max(0, R.LEASE_S + 3 - (time.time() - t0)))
    rc, out = promote("db2")
    k, name, secs = sale(902)
    rc2, out2 = rebuild("db1", "db2")
    ev = monitor_until(lambda e: e["protected"] and e["caught_up"] and not gap(), 120)
    check("forged_witness_standby_promoted_after_the_lease_app_works_old_primary_rebuilt", rc == 0 and bool(name) and rc2 == 0 and bool(ev) and ev["protected"],
          (out[-150:], out2[-150:]))

    # 9b. the watchdog's own database login fails (RB4 F2: it used to count "unknown" as read-only and never fenced). Positive control first: with the witness
    # reachable the primary keeps its lease and stays writable; then the witness is cut: the primary must still make itself read-only before the lease ends.
    rc, out = ops("wd-login break db2")
    time.sleep(R.FENCE_AFTER_S + 2 * R.RENEW_EVERY_S)
    check("watchdog_login_broken_witness_reachable_the_primary_keeps_its_lease_and_stays_writable", rc == 0 and read_only_of("db2") == 0, out[-150:])
    t0 = time.time()
    ops("cut db2 wit")
    took = wait_read_only("db2", t0, R.LEASE_S + 15)
    check("watchdog_login_broken_and_witness_cut_the_primary_still_fences_itself_before_the_lease_ends", took is not None and took < R.LEASE_S, took)
    k, name, err = sale(903, expect_ok=False)
    check("watchdog_login_broken_the_fenced_primary_refuses_sales", name is None)
    ops("heal db2 wit")
    rc, out = ops("wd-login fix db2")
    time.sleep(max(0, R.LEASE_S + 3 - (time.time() - t0)))
    rc, out = promote("db1")
    k, name, secs = sale(904)
    rc2, out2 = rebuild("db2", "db1")
    ev = monitor_until(lambda e: e["protected"] and e["caught_up"] and not gap(), 120)
    a, b = wait_same("db1", "db2")
    check("watchdog_login_case_standby_promoted_app_works_rebuilt_equal", rc == 0 and bool(name) and rc2 == 0 and bool(ev) and ev["protected"]
          and a["sha256"] == b["sha256"], (out[-150:], out2[-150:]))

    # ================================================================== 10. B6 / RB4 F3: the witness only takes authenticated messages from enrolled keys
    st0 = ops("witness-status")[1]
    rc, out = ops(f"witness-probe attacks {code()}")
    probes = {ln.split()[1]: " ".join(ln.split()[2:]) for ln in out.splitlines() if ln.startswith("PROBE ")}
    info(f"witness probes: {probes}")
    for case, want in (("plain-renew", "ERR"), ("plain-promote", "ERR"), ("forged-renew", "ERR"), ("forged-promote", "ERR"), ("tampered-promote", "ERR"),
                       ("unknown-sender", "ERR"), ("replay", "ERR"), ("cross-renew", "DENY"), ("node-promote", "DENY"), ("unknown-node", "DENY")):
        check(f"witness_refuses_{case.replace('-', '_')}", probes.get(case, "").startswith(want), probes.get(case))
    check("witness_positive_control_signed_renew_by_the_primary_works", probes.get("signed-renew", "").startswith("OK"), probes.get("signed-renew"))
    st1 = ops("witness-status")[1]
    check("witness_state_unchanged_by_the_refused_messages", wstat(st0)[:1] == ["db1"] and wstat(st0)[:2] == wstat(st1)[:2], (wstat(st0), wstat(st1)))
    right = code()
    rc, out = ops(f"witness-probe lock {right}")
    lines = [ln for ln in out.splitlines() if ln.startswith("PROBE wrong-code")]
    last = [ln for ln in out.splitlines() if ln.startswith("PROBE right-code")]
    check("witness_five_wrong_codes_are_refused", len(lines) == 5 and all("DENY" in ln for ln in lines), lines)
    check("witness_locks_promotion_after_five_wrong_codes_even_the_right_code_is_refused", bool(last) and "locked" in last[0], last)
    rc, log = ops("witness-log")
    check("witness_lock_is_alerted_in_its_log_without_any_code", "ALERT" in log and "locked" in log and right not in log, log[-200:].replace(right, "******"))
    ops("witness-restart")
    rc, out = ops("witness-status")
    check("witness_lock_survives_a_witness_restart", wstat(out)[3:4] == ["1"], wstat(out))
    t_lock, unlocked = time.time(), False
    while time.time() - t_lock < 150:
        rc, out = ops("witness-status")
        if wstat(out)[3:4] == ["0"]:
            unlocked = True
            break
        time.sleep(5)
    check("witness_lock_ends_after_its_time", unlocked, wstat(out))
    rc, out = ops(f"witness-probe unlocked {code()}")
    check("witness_after_the_lock_a_signed_promote_is_judged_again_not_locked", "PROBE right-code" in out and "locked" not in out and "DENY" in out, out[-150:])
    check("witness_still_db1_after_all_probes", wstat(ops("witness-status")[1])[:1] == ["db1"] and read_only_of("db1") == 0)
    check("no_secret_in_any_ops_output", not any(SECRET in o or MON_PW in o for o in STATE["outs"]))
except SystemExit as exc:
    info(str(exc))
except Exception as exc:  # noqa: BLE001
    import traceback

    print("".join(traceback.format_exception(exc)).replace(MON_PW, "***").replace(SECRET, "***")[-3000:])
    check("script_raised", False)
finally:
    OW.owner_account = orig_owner
    # B6: the scripts after this one (h2 and the others) connect to the stack's `db` without TLS as before: switch the servers' secure-transport rule off again
    # (TEST STACK ONLY: production keeps require_secure_transport = ON from replica_logic.server_cnf; the application stays on TLS through db_ssl_ca)
    for n in ("db1", "db2"):
        try:
            root(n, "SET GLOBAL require_secure_transport = 0")
        except Exception as exc:  # noqa: BLE001
            info(f"require_secure_transport off on {n}: {str(exc)[:120]}")
    try:
        from frappe.installer import update_site_config

        update_site_config("pause_scheduler", paused_before or 0)
    except Exception:  # noqa: BLE001
        pass
    try:
        frappe.db.rollback()
        frappe.set_user("Administrator")
    except Exception:  # noqa: BLE001
        pass
    import shutil

    shutil.rmtree(tmp, ignore_errors=True)
    bad = [n for n, ok in RES if not ok]
    print(f"CHECK b4 script_finished={'PASS' if RES and not bad else 'FAIL'}  ({len(RES)} checks, {len(bad)} failed: {bad[:10]})", flush=True)
