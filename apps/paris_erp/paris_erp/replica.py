"""B4 (D-105, owner conditions D-106, policy D-107): the live standby database server, the application side. Study / design / test build (D-106): not approved for
operation or merge. Rules: paris_erp/replica_logic.py (pure, unit-tested). Deployment and switch-over: scripts/paris_replica.sh. Docs: docs/PARIS_DATA_PROTECTION.md 10-16.

WHAT THE APP DOES
- `guard_sale` (before_submit of Sales Invoice and POS Invoice): with the standby in use, reads the main server's semi-sync status on the sale's OWN connection (no extra
  login, no network call to the standby). strict + not protected: the sale is REFUSED before anything is written ("selling stopped until the standby is back"), the
  owner is alerted. degrade + not protected: the sale goes on, the owner is alerted at once and a "not protected" period (PARIS Protection Gap) is opened.
  After the commit (`_after_sale`) it checks again: a commit the standby did not acknowledge (the standby died during the sale; MariaDB waited replica_slow_ms then
  went on, degrade) opens the period too. In strict mode MariaDB itself never finishes a commit without the standby's acknowledgement (wait time = the maximum).
- `every_minute`: the health verdict from both servers (main: semi-sync status, wait point, wait time, read-only; standby: replication threads, lag, TLS,
  read-only, errors), applies the owner's policy to the servers' wait time, opens / closes the "not protected" period (closed only when the standby is back AND
  caught up), and alerts the owner on every new problem and when everything is back (desk notification + queued WhatsApp, B1 alert).
- Owner settings (`save_replica_settings`, capability BKP-REPLICA, step-up) and a switch-over request (`request_switchover`, capability BKP-SWITCHOVER, step-up:
  logged and alerted; the promotion itself also needs the owner's switch-over code at the witness, so nobody can promote without him, D-097 capabilities).

LOGINS (bench-only site config, never in the repo, never printed): paris_replica_host = the standby's address (empty = no standby); paris_replica_monitor_user /
paris_replica_monitor_password = a monitoring login (SLAVE MONITOR, BINLOG MONITOR, REPLICATION MASTER ADMIN to set the wait time; it can read no shop data).
"""
import time

import frappe
from frappe import _
from frappe.utils import cint, cstr

from paris_erp import backup as B, clock, replica_logic as R

GAP = "PARIS Protection Gap"
CACHE = "paris_replica:"
KEYS = ("replica_enabled", "replica_policy", "replica_lag_alert_seconds", "replica_slow_ms")


# ------------------------------------------------------------------------------------------------------------------------------ settings, logins
def settings():
    raw = frappe.db.get_singles_dict(B.SETTINGS) or {}          # raw read, as backup.settings
    out = dict(R.DEFAULTS)
    for k in KEYS:
        if raw.get(k) not in (None, ""):
            try:
                out[k] = R.clean_setting(k, raw.get(k))
            except ValueError:
                pass
    return out


def secret_values():
    return [v for v in (cstr(frappe.conf.get("paris_replica_monitor_password")),) if v] + B.secret_values()


def safe(text, limit=300):
    from paris_erp import backup_logic as L

    return L.scrub(cstr(text), secret_values())[:limit]


def _monitor_conn(host):
    import pymysql

    user, pw = cstr(frappe.conf.get("paris_replica_monitor_user")), cstr(frappe.conf.get("paris_replica_monitor_password"))
    if not (host and user and pw):
        raise RuntimeError("no standby address or monitoring login in the site config")
    # B6 / RB4 F8: over TLS, the server certificate verified with the CA of the application's own database link (db_ssl_ca); the servers refuse plain logins
    return pymysql.connect(host=host, port=cint(frappe.conf.get("db_port") or 3306), user=user, password=pw, autocommit=True, connect_timeout=3, read_timeout=5,
                           write_timeout=5, cursorclass=pymysql.cursors.DictCursor, ssl=R.client_tls(cstr(frappe.conf.get("db_ssl_ca")) or None)[0])


def watchdog_age():
    """B6 / RB4 F2: seconds since the main server's watchdog last wrote its heartbeat row (paris_ha.watchdog, written only while that server is writable, not
    binary-logged), read with the monitoring login. None = no row or not readable: the monitor reports `watchdog_silent` (the owner is alerted)."""
    try:
        conn = _monitor_conn(cstr(frappe.conf.get("db_host")) or "127.0.0.1")
        try:
            with conn.cursor() as c:
                c.execute("SELECT TIMESTAMPDIFF(SECOND, ts, NOW(6)) AS age FROM paris_ha.watchdog ORDER BY ts DESC LIMIT 1")
                row = c.fetchone()
        finally:
            conn.close()
        return None if not row or row.get("age") is None else max(0, cint(row["age"]))
    except Exception:  # noqa: BLE001
        return None


def _cache_get(k):
    return frappe.cache.get_value(CACHE + k)


def _cache_set(k, v, ttl=None):
    frappe.cache.set_value(CACHE + k, v, expires_in_sec=ttl)


# ------------------------------------------------------------------------------------------------------------------------------ status of the two servers
def primary_status():
    """The main server as the application sees it, on the application's own connection (SHOW GLOBAL STATUS and the variables need no privilege)."""
    try:
        v = frappe.db.sql("select @@rpl_semi_sync_master_enabled, @@rpl_semi_sync_master_wait_point, @@rpl_semi_sync_master_timeout, @@read_only")[0]
        st = {r[0].lower(): cstr(r[1]) for r in frappe.db.sql("show global status like 'Rpl_semi_sync_master_%'")}
        return {"reachable": True, "semi_enabled": bool(cint(v[0])), "wait_point": cstr(v[1]).upper(), "timeout_ms": cint(v[2]), "read_only": bool(cint(v[3])),
                "semi_status": st.get("rpl_semi_sync_master_status", "").upper() == "ON", "semi_clients": cint(st.get("rpl_semi_sync_master_clients")),
                "no_tx": cint(st.get("rpl_semi_sync_master_no_tx")), "yes_tx": cint(st.get("rpl_semi_sync_master_yes_tx"))}
    except Exception as exc:  # noqa: BLE001
        return {"reachable": False, "error": safe(exc, 200)}


def standby_status():
    host = cstr(frappe.conf.get("paris_replica_host"))
    if not host:
        return {"reachable": False, "error": "no standby configured"}
    try:
        conn = _monitor_conn(host)
        try:
            with conn.cursor() as c:
                c.execute("SHOW SLAVE STATUS")
                s = c.fetchone() or {}
                c.execute("select @@read_only as ro, @@gtid_slave_pos as gp")
                v = c.fetchone()
        finally:
            conn.close()
        lag = s.get("Seconds_Behind_Master")
        return {"reachable": True, "io_running": s.get("Slave_IO_Running") == "Yes", "sql_running": s.get("Slave_SQL_Running") == "Yes",
                "lag": None if lag is None else cint(lag), "ssl": s.get("Master_SSL_Allowed") == "Yes", "read_only": bool(cint(v["ro"])),
                "last_error": safe(s.get("Last_IO_Error") or s.get("Last_SQL_Error") or "", 200), "gtid_slave_pos": cstr(v["gp"]),
                "configured": bool(s)}
    except Exception as exc:  # noqa: BLE001
        return {"reachable": False, "error": safe(exc, 200)}


def evaluate_now(cfg=None):
    cfg = cfg or settings()
    p, r = primary_status(), standby_status()
    if p.get("reachable") and cstr(frappe.conf.get("paris_replica_host")):          # B6: with a standby in use the main server's watchdog must be alive
        p["watchdog_age"] = watchdog_age()                                           # (monitor only: never on a sale's path)
    ev = R.evaluate(p, r, cfg)
    ev["primary"], ev["standby"] = p, r
    return ev


def _primary_protected(p):
    """The per-sale check (main server only, fast): semi-sync on, AFTER_SYNC, at least one standby acknowledging."""
    return bool(p.get("reachable") and p.get("semi_enabled") and p.get("semi_status") and p.get("semi_clients", 0) >= 1 and p.get("wait_point") == "AFTER_SYNC")


# ------------------------------------------------------------------------------------------------------------------------------ "not protected" periods
def open_gap():
    r = frappe.get_all(GAP, filters={"ended": ["is", "not set"]}, fields=["name", "started", "unprotected_sales", "reason"], order_by="started desc", limit=1)
    return r[0] if r else None


def _write(doc):
    doc.flags.paris_backup_write = True
    doc.flags.ignore_permissions = True
    return doc


def start_gap(reason, problems=(), sale=None, policy=None):
    """Open a 'not protected' period (if none is open) and alert the owner AT ONCE (D-107). Returns the gap name."""
    g = open_gap()
    if g:
        if sale:
            frappe.db.set_value(GAP, g.name, "unprotected_sales", cint(g.unprotected_sales) + 1, update_modified=False)
        return g.name
    doc = _write(frappe.get_doc({"doctype": GAP, "started": clock.now(), "reason": cstr(reason)[:500], "policy": policy or settings()["replica_policy"],
                                 "first_sale": cstr(sale or ""), "unprotected_sales": 1 if sale else 0, "problems": ", ".join(problems)[:500]}))
    doc.insert()
    B.alert(f"Sales are NOT protected by the standby server since {clock.now().strftime('%Y-%m-%d %H:%M:%S')}: {cstr(reason)[:200]}", detail="replica gap")
    return doc.name


def end_gap(why="the standby is back and caught up"):
    g = open_gap()
    if not g:
        return None
    doc = _write(frappe.get_doc(GAP, g.name))
    doc.ended = clock.now()
    doc.save()
    B.alert(f"Sales are protected again by the standby server (not protected from {g.started} to {doc.ended}, {cint(g.unprotected_sales)} sale(s) counted): {why}",
            detail="replica gap closed")
    return g.name


# ------------------------------------------------------------------------------------------------------------------------------ the sale guard
def guard_sale(doc, method=None):
    s = settings()
    if not s["replica_enabled"] or cint(doc.get("docstatus")) == 2:
        return
    p = primary_status()
    protected = _primary_protected(p)
    decision, unprotected = R.sale_decision(s["replica_policy"], protected)
    if decision == "refuse":
        # strict + standby down: the main server finishes NO commit without the standby (that is the point of strict), so the refusal cannot be written to the
        # database now: it is kept in Redis, shown to the owner on screen at once, and written (alert + audit + WhatsApp queue) as soon as writes resume.
        hold("STRICT mode: a sale was refused because the standby server is not protecting sales. Selling stays stopped until the standby is back.",
             f"sale {doc.name} refused ({doc.doctype}, by {frappe.session.user})")
        frappe.throw(_("[STANDBY_DOWN] The standby server is not protecting sales (strict mode): the sale is not saved. Try again when it is back, or ask the owner."),
                     frappe.ValidationError)
    if unprotected:
        start_gap("the standby server is not acknowledging sales (degrade: selling goes on)", problems=["semi_sync_off" if not p.get("semi_status") else "no_standby_ack"],
                  sale=doc.name, policy=s["replica_policy"])
        doc.flags.paris_unprotected = True
    if p.get("reachable"):
        frappe.db.after_commit.add(lambda dt=doc.doctype, name=doc.name, before=p.get("no_tx", 0), counted=bool(unprotected): _after_sale(dt, name, before, counted))


def _after_sale(doctype, name, no_tx_before, counted):
    """After the commit: if the main server finished a commit without the standby's acknowledgement in the meantime (no_tx went up), the sale was not protected."""
    try:
        p = primary_status()
        if counted or not p.get("reachable") or (p.get("no_tx", 0) <= no_tx_before and p.get("semi_status")):
            return
        start_gap(f"a sale ({doctype} {name}) was committed without the standby's acknowledgement (it stopped answering during the sale)",
                  problems=["no_standby_ack"], sale=name)
        frappe.db.commit()  # nosemgrep: the period must be on record
    except Exception as exc:  # noqa: BLE001
        frappe.log_error(title="PARIS standby: after sale", message=safe(exc))


# ------------------------------------------------------------------------------------------------------------------------------ every minute
def apply_policy(cfg=None):
    """Set the wait time of BOTH servers to the owner's policy (strict = the maximum; degrade = replica_slow_ms), through the monitoring login."""
    cfg = cfg or settings()
    want = R.semi_timeout_ms(cfg["replica_policy"], cfg["replica_slow_ms"])
    done = []
    for host in (cstr(frappe.conf.get("db_host")), cstr(frappe.conf.get("paris_replica_host"))):
        if not host:
            continue
        try:
            conn = _monitor_conn(host)
            try:
                with conn.cursor() as c:
                    c.execute(f"SET GLOBAL rpl_semi_sync_master_timeout = {int(want)}")
                done.append(host)
            finally:
                conn.close()
        except Exception as exc:  # noqa: BLE001
            frappe.log_error(title="PARIS standby: apply policy", message=safe(exc))
    return done


def hold(text, detail="", strict=True, key=None):
    """An owner alert while writes cannot be committed (strict mode with the standby down, or B6 / RB4 F5: the main server READ-ONLY): kept in Redis, pushed to
    the owner's screen now, MAILED now (B6: the e-mail needs no database write), written by flush_pending later. `strict`: the period is a strict selling stop."""
    from paris_erp.owner import owner_account

    pend = _cache_get("pending") or []
    if not isinstance(pend, list):
        pend = []
    if not any(p.get("text") == text for p in pend):
        pend.append({"text": cstr(text)[:300], "detail": cstr(detail)[:200], "at": int(time.time())})
    _cache_set("pending", pend[-50:])
    if strict and not _cache_get("strict_since"):
        _cache_set("strict_since", int(time.time()))
    try:
        from paris_erp import alert_mail

        alert_mail.send_alert(text, detail, key=key)
    except Exception as exc:  # noqa: BLE001
        frappe.logger("paris_replica").warning(f"alert e-mail: {safe(exc)}")
    try:
        owner = owner_account()
        if owner and owner != "UNRESOLVED":
            frappe.publish_realtime("msgprint", {"message": cstr(text), "title": "PARIS standby", "indicator": "red"}, user=owner, after_commit=False)
    except Exception:  # noqa: BLE001
        pass
    frappe.logger("paris_replica").warning(cstr(text)[:300])


def flush_pending():
    """Writes resumed: the alerts held in Redis become real alerts (audit row, desk notification, WhatsApp queue) and the strict stop is recorded as a period."""
    pend = _cache_get("pending") or []
    since = _cache_get("strict_since")
    if not pend and not since:
        return 0
    for p in pend if isinstance(pend, list) else []:
        B._audit("backup_alert", p.get("detail") or p.get("text"), details={"held_since": p.get("at")}, outcome="refused")
        B.alert(p.get("text"), detail="replica (held while writes were stopped)", audit=False, mail=False)          # B6: already mailed by hold()
    if since:
        doc = _write(frappe.get_doc({"doctype": GAP, "started": clock.from_ts(int(since)),
                                     "ended": clock.now(), "policy": "strict", "unprotected_sales": 0,
                                     "reason": "strict mode: selling was stopped because the standby server was not protecting sales"}))
        doc.insert()
    frappe.cache.delete_value(CACHE + "pending")
    frappe.cache.delete_value(CACHE + "strict_since")
    frappe.db.commit()  # nosemgrep: scheduler / test
    return len(pend) if isinstance(pend, list) else 0


def monitor(now=None):
    cfg = settings()
    if not cfg["replica_enabled"]:
        return None
    ev = evaluate_now(cfg)
    read_only = "primary_read_only" in ev["problems"]          # B6 / RB4 F5: the main server is fenced (READ-ONLY): no write can succeed, not even an alert row
    if "policy_not_applied" in ev["problems"] and ev["primary"].get("reachable") and not read_only:
        apply_policy(cfg)
        ev = evaluate_now(cfg)
        read_only = "primary_read_only" in ev["problems"]
    strict_stop = cfg["replica_policy"] == "strict" and not ev["protected"]
    if strict_stop or read_only:
        # no database write now (strict: it would wait for the standby; read-only: it is refused): hold the alerts (Redis), show them on the owner's screen and
        # mail them (B6), write them when writes are back (flush_pending)
        prev = _cache_get("problems") or ""
        raised, _cleared = R.alert_diff([x for x in cstr(prev).split(",") if x], ev["problems"])
        for code in raised:
            suffix = " (STRICT mode: selling is stopped until it is back)" if strict_stop else ""
            label = "Main database server" if code == "primary_read_only" else "Standby server"
            hold(f"{label}: {R.PROBLEM_TEXT[code]}{suffix}", f"replica {code}", strict=strict_stop, key=f"replica:{code}")
        _cache_set("problems", ",".join(ev["problems"]))
        _cache_set("last", {"at": int(time.time()), "state": ev["state"], "problems": ev["problems"], "lag": ev["lag"]})
        return ev
    flush_pending()
    step = R.gap_step(bool(open_gap()), ev)
    if step == "open":
        start_gap("; ".join(R.PROBLEM_TEXT[c] for c in ev["problems"] if c in R.PROTECTION_PROBLEMS) or "not protected", problems=ev["problems"], policy=cfg["replica_policy"])
    elif step == "close":
        end_gap()
    prev = _cache_get("problems") or []
    if isinstance(prev, str):
        prev = [x for x in prev.split(",") if x]
    raised, cleared = R.alert_diff(prev, ev["problems"])
    for code in raised:
        B.alert(f"Standby server: {R.PROBLEM_TEXT[code]}" + (f" (lag {ev['lag']} s)" if code == "lag_high" else "") +
                (f" - {ev['standby'].get('last_error')}" if code == "replication_broken" and ev["standby"].get("last_error") else ""), detail=f"replica {code}")
    if cleared and not ev["problems"]:
        B.alert("Standby server: everything is back to normal (" + ", ".join(R.PROBLEM_TEXT[c] for c in cleared) + " - fixed)", detail="replica ok")
    _cache_set("problems", ",".join(ev["problems"]))
    _cache_set("last", {"at": int(time.time()), "state": ev["state"], "problems": ev["problems"], "lag": ev["lag"]})
    frappe.db.commit()  # nosemgrep: scheduler job
    return ev


def every_minute():
    try:
        monitor()
    except Exception as exc:  # noqa: BLE001
        frappe.log_error(title="PARIS standby monitor", message=safe(exc))


# ------------------------------------------------------------------------------------------------------------------------------ owner
def status_block():
    cfg = settings()
    if not cfg["replica_enabled"]:
        return {"enabled": 0}
    last = _cache_get("last") or {}
    g = open_gap()
    gaps = frappe.get_all(GAP, fields=["started", "ended", "reason", "unprotected_sales"], order_by="started desc", limit=10)
    return {"enabled": 1, "policy": cfg["replica_policy"], "state": last.get("state"), "problems": [R.PROBLEM_TEXT.get(c, c) for c in last.get("problems") or []],
            "lag": last.get("lag"), "checked_at": last.get("at"), "not_protected_since": g.started if g else None, "recent_gaps": gaps}


@frappe.whitelist()
def status():
    B._need("BKP-VIEW", "Reading the standby status")
    B._require_reader()
    return status_block()


@frappe.whitelist(methods=["POST"])
def save_replica_settings(**values):
    """The owner (capability BKP-REPLICA, step-up) sets the standby policy (strict / degrade), the lag alert and the degrade wait time. Every change is logged and alerted."""
    B._need("BKP-REPLICA", "Change of the standby server settings")
    B._require_reader()
    return apply_settings(values, frappe.session.user)


def apply_settings(values, by):
    before = settings()
    clean = {}
    for k, v in values.items():
        if k not in KEYS:
            continue
        try:
            clean[k] = R.clean_setting(k, v)
        except ValueError as exc:
            frappe.throw(_("[STANDBY_SETTING] {0}").format(cstr(exc)), frappe.ValidationError)
    doc = _write(frappe.get_doc(B.SETTINGS))
    doc.update(clean)
    doc.save()
    changed = {k: [before[k], clean[k]] for k in clean if cstr(before[k]) != cstr(clean[k])}
    if changed:
        B._audit("limit_change", "standby settings changed", details={"control": "standby settings", "changed": changed})
        B.alert(f"Standby server settings changed by {by}: " + ", ".join(f"{k} {a} -> {b}" for k, (a, b) in sorted(changed.items())), detail="replica settings")
        if any(k in changed for k in ("replica_policy", "replica_slow_ms", "replica_enabled")):
            apply_policy()
    return {"changed": sorted(changed)}


@frappe.whitelist(methods=["POST"])
def request_switchover(to_node=None, reason=None):
    """The owner (capability BKP-SWITCHOVER, step-up) records a switch-over (or switch-back) decision: logged, alerted, and the steps returned. The promotion itself is
    done by scripts/paris_replica.sh on the database hosts and needs the owner's 6-digit switch-over code at the witness (docs/PARIS_DATA_PROTECTION.md section 14)."""
    B._need("BKP-SWITCHOVER", "Switch-over to the standby server")
    B._require_reader()
    if not R.NODE_RE.match(cstr(to_node)) or not cstr(reason).strip():
        frappe.throw(_("[SWITCHOVER] Give the server to switch to and a reason."), frappe.ValidationError)
    B._audit("backup_restore", "switch-over requested", details={"to": cstr(to_node), "reason": cstr(reason)[:200]})
    B.alert(f"A switch-over to {to_node} was requested by {frappe.session.user}: {cstr(reason)[:150]}", detail="switchover")
    return {"steps": ["scripts/paris_replica.sh fence <old primary>  (if it answers; else power it off at the provider)",
                      f"scripts/paris_replica.sh promote {to_node} <owner's 6-digit switch-over code> [FENCED]",
                      f"scripts/paris_replica.sh rebuild <old primary> {to_node}  (when the old server is back)"]}
