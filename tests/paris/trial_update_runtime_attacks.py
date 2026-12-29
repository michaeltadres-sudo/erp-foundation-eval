"""D-149 (26 Dec 2026, «اطلبه»): THE OWNER'S «ركّب التحديث» PAGE, THE PROGRAM'S SIDE ONLY (paris_erp.trial_update, contract 1).

What must hold (CHECK trial_update <name>=PASS|FAIL): off unless the site's config says paris_trial_update = 1 (the owner included); the owner only
(a cashier, a System Manager who is not the owner are refused); his password asked again; only the version the service marked ready; one open request
(a second press starts nothing); every request logged; the service's four functions answer as the contract says (the same report twice changes nothing;
a report recreates the row a restored backup removed, and it is not pending again); nobody writes a request by hand; the four are not whitelisted.
NOT TESTED here: the server's service itself (install, backup, going back): no workflow runs the trial server set-up (see DUET_NOW).
Fake data only. Script shape: one raw string run by exec() in a fresh namespace."""
SRC = r'''
import re
import secrets

import frappe

SYS = "trial_update"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)
ITEMS = []
PASSWORDS = {}
SETTINGS_KEYS = ("owner_account",)


def _clean(s, n=400):
    return re.sub(r"\s+", " ", str(s or "")).replace("=", ":").replace("Traceback", "Tb")[:n]


def _out(name, ok, detail=""):
    print(f"CHECK {SYS} {name}={'PASS' if ok else 'FAIL'} {_clean(detail)}".rstrip(), flush=True)


def _info(msg):
    print(f"INFO {SYS} {msg}", flush=True)


def _err(e):
    msg = str(e)
    if not msg.strip():
        log = [str(m.get("message") if isinstance(m, dict) else m) for m in (getattr(frappe.local, "message_log", None) or [])][-1:]
        msg = " ".join(log)
    return f"{type(e).__name__}: {msg[:300]}".replace("\n", " ")


def _code(text):
    m = re.search(r"\[([A-Z][A-Z0-9_]{2,})\]", text or "")
    return m.group(1) if m else None


def as_user(user, fn):
    from paris_erp import branch as B
    frappe.set_user(user)
    B.clear_cache()
    try:
        return fn()
    finally:
        frappe.set_user("Administrator")
        B.clear_cache()


def attempt(user, fn):
    """(ok, result or error text); the transaction is rolled back after a refusal."""
    try:
        r = as_user(user, fn)
        frappe.db.commit()
        return True, r
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        frappe.local.message_log = []
        return False, _err(e)


def make_user(key, roles):
    pw = "T-" + secrets.token_hex(10) + "-Aa9!"
    u = frappe.get_doc({"doctype": "User", "email": f"tup.{key}.{TAG}@example.com", "first_name": f"TUP {key}", "send_welcome_email": 0,
                        "new_password": pw})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    PASSWORDS[u.name] = pw
    return u.name


def set_setting(field, value):
    frappe.db.sql("delete from `tabSingles` where doctype='PARIS Settings' and field=%s", (field,))
    if value is not None:
        frappe.db.sql("insert into `tabSingles` (doctype, field, value) values ('PARIS Settings', %s, %s)", (field, str(value)))
    frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
    frappe.db.commit()


def run():
    frappe.set_user("Administrator")
    raw = {k: frappe.db.sql("select value from `tabSingles` where doctype='PARIS Settings' and field=%s", (k,)) for k in SETTINGS_KEYS}
    try:
        _run()
    finally:
        frappe.set_user("Administrator")
        frappe.db.rollback()
        for k, v in raw.items():
            set_setting(k, v[0][0] if v else None)
        try:
            for code in ITEMS:
                frappe.db.set_value("Item", code, "disabled", 1, update_modified=False)
            frappe.db.commit()
        except Exception as e:  # noqa: BLE001
            frappe.db.rollback()
            _info(f"items not disabled: {_err(e)}")
        _info("settings restored, items disabled")


def _run():
    from paris_erp import owner as OW
    from paris_erp import trial_update as TU

    ROLES_OWNER = ["System Manager", "Accounts Manager", "Sales Manager", "Sales Master Manager", "Stock Manager", "Purchase Manager",
                   "Purchase Master Manager", "Item Manager", "PARIS Owner"]
    had_owner = OW.owner_account()
    CA = make_user("cash", ["PARIS Cashier"])
    SM = make_user("sm", ["System Manager"])
    owner = make_user("owner", ROLES_OWNER)          # review: always a TEST owner for the run (the setting is put back at the end)
    pwd = PASSWORDS[owner]
    frappe.db.commit()
    set_setting("owner_account", owner)
    _info(f"site had an owner: {bool(had_owner)}; a TEST owner is designated for the run")
    frappe.db.commit()
    OWNER = OW.owner_account()
    DT = TU.DT
    C1, C2 = "a" * 40, "b" * 40
    frappe.db.sql(f"delete from `tab{DT}`")          # the lab site starts with no update rows
    frappe.db.commit()
    conf = frappe.local.conf
    had_flag = conf.get("paris_trial_update")
    try:
        conf["paris_trial_update"] = 0
        ok, r = attempt(OWNER, lambda: TU.status())
        _out("off_by_default_refused_even_for_the_owner", not ok and "NOT_AVAILABLE" in str(r), str(r))
        conf["paris_trial_update"] = 1
        ok, r = attempt(CA, lambda: TU.status())
        _out("cashier_refused", not ok and "OWNER_ONLY" in str(r), str(r))
        ok, r = attempt(SM, lambda: TU.status())
        _out("system_manager_who_is_not_the_owner_refused", not ok and "OWNER_ONLY" in str(r), str(r))
        _out("contract_is_1", TU.version() == {"contract": 1}, str(TU.version()))
        _out("nothing_pending_at_first", TU.pending() == {"request": None}, str(TU.pending()))

        TU.set_available({"installed": C1, "candidate": C2, "state": "ready", "code": "OK", "notes": "<script>x</script> new receipt", "checked_at": "2026-12-29T10:00:00"})
        # review (29 Dec): times without a zone are UTC, whatever the site's zone; checked under a fixed zone so a UTC site proves it too
        import datetime as _dd
        from zoneinfo import ZoneInfo as _Z
        from frappe.utils import get_system_timezone as _gst
        zone = _gst()
        st = frappe.db.get_value(DT, {"kind": "status"}, "finished_at")
        want = _dd.datetime(2026, 12, 29, 10, 0, tzinfo=_dd.timezone.utc).astimezone(_Z(zone)).replace(tzinfo=None)
        _out("checked_at_without_zone_is_read_as_utc", frappe.utils.get_datetime(st) == want, f"stored={st} want={want} zone={zone}")
        real = TU.get_system_timezone
        try:
            TU.get_system_timezone = lambda: "Africa/Cairo"
            a, b = TU._dt("2026-12-29T10:05:00"), TU._dt("2026-12-29T10:05:00+00:00")
            c, d = TU._dt("2026-07-01T10:00:00Z"), TU._utc("2026-12-29 12:05:00.123456")
            _out("dt_under_cairo_winter_and_summer", a == b == _dd.datetime(2026, 12, 29, 12, 5) and c == _dd.datetime(2026, 7, 1, 10, 0, tzinfo=_dd.timezone.utc).astimezone(_Z("Africa/Cairo")).replace(tzinfo=None)
                 and d == "2026-12-29T10:05:00+00:00", f"a={a} b={b} c={c} d={d}")
        finally:
            TU.get_system_timezone = real
        ok, r = attempt(OWNER, lambda: TU.status())
        _out("owner_sees_the_ready_version", ok and r.get("candidate") == C2 and r.get("candidate_state") == "ready" and r.get("installed") == C1, str(r)[:200])
        if pwd:
            ok, r = attempt(OWNER, lambda: TU.request_update(C2, "not-the-password-" + TAG))
            _out("wrong_password_refused", not ok and "WRONG_PASSWORD" in str(r), str(r))
            ok, r = attempt(OWNER, lambda: TU.request_update(C1, pwd))
            _out("only_the_ready_version_can_be_asked", not ok and "NOT_READY" in str(r), str(r))
            ok, r = attempt(OWNER, lambda: TU.request_update(C2, pwd))
            req = r.get("request") if ok and isinstance(r, dict) else None
            _out("owner_asks_for_the_ready_version", bool(req) and r.get("state") == "requested", str(r))
            ok2, r2 = attempt(OWNER, lambda: TU.request_update(C2, pwd))
            _out("a_second_press_starts_nothing", not ok2 and "BUSY" in str(r2), str(r2))
            _out("request_is_logged", bool(req) and bool(frappe.get_all("PARIS Audit Log", filters={"event": "update_requested", "reference_name": req}, limit=1)), "")
            p = TU.pending()
            _out("service_sees_the_request", p.get("request") == req and p.get("commit") == C2, str(p))
            # the server thread's real run (29 Dec): the site's own time was sent without a zone, every press looked 2 hours old/new (EXPIRED)
            import datetime as _d
            from zoneinfo import ZoneInfo
            from frappe.utils import get_system_timezone
            stored = frappe.db.get_value(DT, req, "requested_at")
            sent = _d.datetime.fromisoformat(p.get("requested_at") or "1970-01-01")
            want = frappe.utils.get_datetime(stored).replace(tzinfo=ZoneInfo(get_system_timezone()))
            _out("pending_time_is_utc_with_its_zone", sent.tzinfo is not None and sent.utcoffset() == _d.timedelta(0) and abs((sent - want).total_seconds()) < 1,
                 f"sent={p.get('requested_at')} stored={stored} tz={get_system_timezone()}")
            ok, r = attempt(CA, lambda: TU.request_update(C2, pwd))
            _out("cashier_cannot_ask", not ok and "OWNER_ONLY" in str(r), str(r))
            if req:
                TU.report({"request": req, "commit": C2, "state": "running", "code": None, "detail": "", "at": "2026-12-29T10:01:00"})
                _out("pending_empty_while_running", TU.pending() == {"request": None}, str(TU.pending()))
                TU.report({"request": req, "commit": C2, "state": "done", "code": "OK", "detail": "fine", "at": "2026-12-29T10:05:00+00:00", "installed": C2})
                fin = frappe.db.get_value(DT, req, "finished_at")
                exp = _d.datetime(2026, 12, 29, 10, 5, tzinfo=_d.timezone.utc).astimezone(ZoneInfo(get_system_timezone())).replace(tzinfo=None)
                _out("report_time_in_utc_is_stored_as_site_time", frappe.utils.get_datetime(fin) == exp, f"stored={fin} want={exp}")
                m1 = frappe.db.get_value(DT, req, "modified")
                TU.report({"request": req, "commit": C2, "state": "done", "code": "OK", "detail": "fine", "at": "2026-12-29T10:05:00+00:00", "installed": C2})
                m2 = frappe.db.get_value(DT, req, "modified")
                _out("same_report_twice_changes_nothing", m1 == m2, f"{m1} {m2}")
                ok, r = attempt(OWNER, lambda: TU.status())
                _out("owner_sees_the_outcome", ok and (r.get("last") or {}).get("state") == "done" and (r.get("last") or {}).get("code") == "OK", str(r)[:200])
                frappe.db.sql(f"delete from `tab{DT}` where name = %s", (req,))      # a restored backup from before the press
                frappe.db.commit()
                TU.report({"request": req, "commit": C2, "state": "returned", "code": "INSTALL_FAILED_RETURNED", "detail": "x", "at": "2026-12-29T10:06:00", "installed": C1})
                back = frappe.db.get_value(DT, req, ["state", "code", "commit", "requested_at"], as_dict=True)
                wantr = _dd.datetime(2026, 12, 29, 10, 6, tzinfo=_dd.timezone.utc).astimezone(_Z(zone)).replace(tzinfo=None)
                _out("recreated_row_requested_at_is_the_utc_time", bool(back) and frappe.utils.get_datetime(back.requested_at) == wantr, f"{back and back.requested_at} want={wantr}")
                _out("report_recreates_the_row_after_a_restore", bool(back) and back.state == "returned" and back.commit == C2, str(back))
                _out("recreated_row_is_not_pending_again", TU.pending() == {"request": None}, str(TU.pending()))
                ok, r = attempt("Administrator", lambda: TU.report({"request": req, "commit": C2, "state": "running", "at": "2026-12-29T10:07:00"}))
                _out("an_ended_request_does_not_go_back_to_running", not ok and "BAD_STATE" in str(r), str(r))
        else:
            _out("password_checks_ran", False, "no TEST owner password")
        ok, r = attempt(CA, lambda: TU.report({"request": "x1", "commit": "zz", "state": "done"}))
        _out("report_refuses_a_bad_commit", not ok and "BAD_PAYLOAD" in str(r), str(r))

        def hand_insert(ignore=False):
            return lambda: frappe.get_doc({"doctype": DT, "kind": "request", "commit": C2, "state": "requested"}).insert(ignore_permissions=ignore)
        ok, r = attempt(OWNER, hand_insert())
        _out("nobody_writes_a_request_by_hand", not ok, str(r))
        ok, r = attempt(OWNER, hand_insert(True))
        _out("nobody_writes_a_request_by_hand_even_past_permissions", not ok and "UPDATE_READ_ONLY" in str(r), str(r))
        _out("not_whitelisted_service_functions", not any(getattr(getattr(TU, f), "__func__", getattr(TU, f)) in frappe.whitelisted for f in ("pending", "set_available", "report", "version")), "")
    finally:
        if had_flag is None:
            conf.pop("paris_trial_update", None)
        else:
            conf["paris_trial_update"] = had_flag
        frappe.db.sql(f"delete from `tab{DT}`")
        frappe.db.commit()

try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_trial_update_runtime", "exec"), {"__name__": "__paris_trial_update__"})

print("INFO trial_update end of script", flush=True)
