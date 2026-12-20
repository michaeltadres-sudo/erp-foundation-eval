"""MON-1 (D-133 (3)) on a real site: piped into `bench --site frontend console` (fake data only, TEST users with random passwords; only CHECK / INFO
lines are printed; an unexpected error prints a FAIL line, never a traceback).
Simulated failures through the injectable readers (paris_erp.health.run(readers=...)) and recorded GitHub answers (paris_erp.update_check.run(fetch=...)):
a stopped scheduler, a late backup, failed jobs (one real failed Scheduled Job Log row too), slow responses, a low-disk reading, no background worker,
the checks not running at all for two hours (gap), a new ERPNext tag and a security release. Proven: one alert per problem and one recovery note;
an alert is a desk notification, a PARIS Health Event row and a QUEUED WhatsApp row (Pending, owner only), never a sent message (the e-mail path stays
off and its SMTP call is replaced by a recorder that must stay unused); the update report waits for the lab test and then for the owner, nothing is
applied; non-owners (System Manager, accountant, plain user, branch manager, Guest; Administrator once an owner is designated) cannot read the status,
the settings, the events or the reports, by method, page, list or name; nobody writes the rows by hand.
The scheduled health job is switched off for the length of the run (and switched back) so that it does not interleave with the simulated runs.
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import json
import os
import secrets
import time

import frappe

SYS = "paris_mon1"
TAG = secrets.token_hex(3)
PW = {}
WA = "PARIS WhatsApp Message"


def _out(name, ok, detail=""):
    print(f"CHECK {SYS} {name}={'PASS' if ok else 'FAIL'} {detail}".rstrip(), flush=True)


def _info(msg):
    print(f"INFO {SYS} {msg}", flush=True)


def _err(e):
    msg = str(e)
    if not msg.strip():
        import traceback
        where = [f"{f.name}:{f.lineno}" for f in traceback.extract_tb(e.__traceback__)[-4:]]
        msg = " < ".join(reversed(where))
    return f"{type(e).__name__}: {msg[:300]}".replace("\n", " ")


def check(name, fn):
    try:
        r = fn()
        ok, detail = (r if isinstance(r, tuple) else (r, ""))
        _out(name, bool(ok), detail)
        return bool(ok)
    except Exception as e:  # noqa: BLE001
        _out(name, False, _err(e))
        return False


def refused(fn, code=None):
    try:
        fn()
    except frappe.PermissionError as e:
        return (code is None or code in str(e)), _err(e)
    except Exception as e:  # noqa: BLE001
        return False, "not a PermissionError: " + _err(e)
    return False, "not refused"


def invalid(fn):
    try:
        fn()
    except frappe.PermissionError as e:
        return False, "a PermissionError: " + _err(e)
    except (frappe.ValidationError, ValueError) as e:
        return True, _err(e)
    except Exception as e:  # noqa: BLE001
        return False, "not a ValidationError: " + _err(e)
    return False, "accepted"


def empty_or_refused(fn):
    try:
        r = fn()
    except frappe.PermissionError as e:
        return True, "refused: " + _err(e)[:80]
    return r == [], f"{len(r)} rows"


def as_user(user, fn):
    frappe.set_user(user)
    frappe.local.message_log = []
    try:
        return fn()
    finally:
        frappe.set_user("Administrator")


def make_user(key, roles):
    email = f"mon1.{key}.{TAG}@example.com"
    PW[email] = "T-" + secrets.token_hex(10) + "-Aa9!"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"MON1 {key}", "send_welcome_email": 0, "new_password": PW[email]})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


OK = {"response_ms": 200, "scheduler_age_min": 1, "workers": 2, "queue_wait_s": 0, "disk_free_pct": 60, "ram_free_pct": 50, "replica_lag_s": None,
      "backup_age_h": 2, "binlog_age_min": None, "failed_jobs_1h": 0, "errors_1h": 0, "watchdog_age_min": None}


def readers(**over):
    vals = dict(OK)
    vals.update(over)
    return {k: (lambda ctx, v=v: v) for k, v in vals.items()}


def counts():
    return (frappe.db.count(WA), frappe.db.count("Notification Log"), frappe.db.count("PARIS Health Event"))


def run():
    from paris_erp import alert_logic as AL
    from paris_erp import health as HM
    from paris_erp import health_logic as HL
    from paris_erp import morning_summary as MS
    from paris_erp import owner as OW
    from paris_erp import update_check as UC
    from paris_erp import update_check_logic as UL

    frappe.set_user("Administrator")
    check("doctypes_installed", lambda: (all(frappe.db.exists("DocType", d) for d in ("PARIS Health Settings", "PARIS Health Event", "PARIS Update Report")), ""))
    # nothing may be sent: the e-mail path is off (the owner never switched it on here) and its SMTP call is a recorder for the whole run
    sent = []
    real_send = AL.send_mail
    AL.send_mail = lambda *a, **k: sent.append(a)
    T_START = frappe.utils.now_datetime()
    saved = frappe.db.get_singles_dict("PARIS Health Settings")
    frappe.db.set_single_value("PARIS Health Settings", "health_enabled", 0)      # the scheduled job stays out of the simulated runs
    frappe.db.commit()
    had_owner = OW.owner_account()
    U = {"sysmgr": make_user("sys", ["System Manager"]), "acc": make_user("acc", ["Accounts Manager"]), "plain": make_user("plain", []),
         "mgr": make_user("mgr", ["PARIS Branch Manager"]), "owner_t": make_user("ownr", ["System Manager"])}
    frappe.db.commit()
    mail_on = int(frappe.db.get_single_value("PARIS Backup Settings", "alert_email_enabled") or 0)
    _info(f"owner={'designated' if had_owner else 'Administrator (D-033)'} alert_email_enabled={mail_on}")
    try:
        HM.reset_state()
        frappe.db.commit()
        # ---------------------------------------------------------------- healthy run: no alert, the heartbeat file for the outside watchdog
        c0 = counts()
        r = HM.run(readers=readers())
        frappe.db.commit()
        check("healthy_run_no_alert", lambda: (r["events"] == [] and counts() == c0, str(r["events"])))
        hb = HM.heartbeat_path()
        check("heartbeat_file_written_for_the_outside_watchdog", lambda: (os.path.exists(hb) and abs(int(open(hb).read().split()[0]) - int(time.time())) < 120, hb))
        check("heartbeat_file_private", lambda: (oct(os.stat(hb).st_mode & 0o077) == "0o0", oct(os.stat(hb).st_mode)))

        # ---------------------------------------------------------------- a stopped scheduler: one alert after two runs, none on the third, one recovery note
        c0 = counts()
        e1 = HM.run(readers=readers(scheduler_age_min=120))["events"]
        e2 = HM.run(readers=readers(scheduler_age_min=125))["events"]
        e3 = HM.run(readers=readers(scheduler_age_min=130))["events"]
        frappe.db.commit()
        c1 = counts()
        check("scheduler_stopped_alerts_once", lambda: (e1 == [] and [x[:2] for x in e2] == [("raise", "scheduler_age_min")] and e3 == [], f"{e1} {e2} {e3}"))
        check("alert_is_one_whatsapp_one_notification_one_event", lambda: (c1[0] - c0[0] == 1 and c1[1] - c0[1] == 1 and c1[2] - c0[2] == 1, f"{c0}->{c1}"))
        last_wa = frappe.get_all(WA, fields=["name", "status", "owner_only", "message", "phone"], order_by="creation desc", limit=1)[0]
        check("whatsapp_only_queued_pending_owner_only", lambda: (last_wa.status == "Pending" and int(last_wa.owner_only or 0) == 1, f"{last_wa.status} {last_wa.owner_only}"))
        check("whatsapp_text_plain_arabic", lambda: ("المهام المجدولة" in last_wa.message and "PARIS" in last_wa.message, last_wa.message[:120]))
        r1 = HM.run(readers=readers())["events"]
        r2 = HM.run(readers=readers())["events"]
        r3 = HM.run(readers=readers())["events"]
        frappe.db.commit()
        check("scheduler_back_one_recovery_note", lambda: (r1 == [] and [x[:2] for x in r2] == [("clear", "scheduler_age_min")] and r3 == [], f"{r1} {r2} {r3}"))
        last_wa = frappe.get_all(WA, fields=["status", "message"], order_by="creation desc", limit=1)[0]
        check("recovery_note_queued_pending", lambda: (last_wa.status == "Pending" and "رجع طبيعي" in last_wa.message, last_wa.message[:120]))

        # ---------------------------------------------------------------- the other simulated failures
        def one_alert(code, **bad):
            HM.reset_state()
            a = HM.run(readers=readers(**bad))["events"]
            b = HM.run(readers=readers(**bad))["events"]
            frappe.db.commit()
            return (a == [] and [x[:2] for x in b] == [("raise", code)], f"{a} {b}")
        check("slow_responses_alert", lambda: one_alert("response_ms", response_ms=7200))
        check("slow_alert_text_in_seconds", lambda: ("7.2 ثانية" in frappe.get_all("PARIS Health Event", fields=["text"], order_by="creation desc", limit=1)[0].text, ""))
        check("low_disk_reading_alerts", lambda: one_alert("disk_free_pct", disk_free_pct=4))
        check("no_background_worker_alerts", lambda: one_alert("workers", workers=0))
        check("failed_jobs_alert", lambda: one_alert("failed_jobs_1h", failed_jobs_1h=6))
        check("queue_backlog_alerts", lambda: one_alert("queue_wait_s", queue_wait_s=2000))
        check("error_rate_alerts", lambda: one_alert("errors_1h", errors_1h=400))

        # a late backup: shown (status, morning line) but alerted by B1's own alert, never twice
        HM.reset_state()
        c0 = counts()
        HM.run(readers=readers(backup_age_h=30))
        e = HM.run(readers=readers(backup_age_h=30))["events"]
        frappe.db.commit()
        check("late_backup_not_alerted_twice_b1_owns_it", lambda: (e == [] and counts() == c0, str(e)))
        st = HM.status_block(readers=readers(backup_age_h=30))
        row = {x["code"]: x for x in st["rows"]}["backup_age_h"]
        check("late_backup_shown_bad_on_the_status_page", lambda: (row["level"] == "bad" and row["alert_by"] == "B1", str(row)))
        frappe.db.set_single_value("PARIS Health Settings", "health_enabled", 1)
        ml = HM.morning_line(readers=readers(backup_age_h=30))
        frappe.db.set_single_value("PARIS Health Settings", "health_enabled", 0)
        check("late_backup_in_the_morning_line", lambda: ("النسخة" in ml, ml))

        # ---------------------------------------------------------------- the checks did not run for two hours (scheduler or server stopped)
        HM.reset_state()
        HM.run(readers=readers())
        HM.set_last_run(time.time() - 2 * 3600)
        c0 = counts()
        g = HM.run(readers=readers())
        frappe.db.commit()
        check("gap_found_after_the_fact", lambda: ([x[:2] for x in g["events"]] == [("gap", "health_gap")] and counts()[0] - c0[0] == 1, str(g["events"])))

        # ---------------------------------------------------------------- the real readers (this site): each answers, none crashes
        real = HM.run_readings()
        _info("real readings: " + json.dumps({k: (v.get("level"), v.get("value")) for k, v in real.items()}, default=str)[:600])
        check("real_readers_answer", lambda: (all(real[k]["level"] in ("ok", "warn", "bad") for k in ("disk_free_pct", "ram_free_pct", "workers", "scheduler_age_min", "errors_1h", "failed_jobs_1h")),
                                              str({k: real[k]["level"] for k in real})))
        # one real failed Scheduled Job Log row (fake) is counted by the real failed-jobs reader
        before = HM.READERS["failed_jobs_1h"](None)
        sjt = frappe.get_all("Scheduled Job Type", pluck="name", limit=1)[0]
        lg = frappe.get_doc({"doctype": "Scheduled Job Log", "scheduled_job_type": sjt, "status": "Failed", "details": f"TEST MON1 simulated failure {TAG}"})
        lg.insert(ignore_permissions=True)
        frappe.db.commit()
        after = HM.READERS["failed_jobs_1h"](None)
        check("real_failed_job_counted", lambda: (after == before + 1, f"{before}->{after}"))
        frappe.delete_doc("Scheduled Job Log", lg.name, ignore_permissions=True, force=True)
        frappe.db.commit()
        # the outside watchdog's status file: fresh -> ok, old -> bad (the watcher is watched)
        wp = HM.watchdog_path()
        with open(wp, "w") as fh:
            json.dump({"at": int(time.time()) - 60, "name": "test", "summary": "ok", "problems": []}, fh)
        frappe.db.set_single_value("PARIS Health Settings", "watchdog_expected", 1)
        num = lambda r: r[0] if isinstance(r, tuple) else r  # noqa: E731
        v1 = num(HM.READERS["watchdog_age_min"](None))
        with open(wp, "w") as fh:
            json.dump({"at": int(time.time()) - 3600, "name": "test", "summary": "ok", "problems": []}, fh)
        v2 = num(HM.READERS["watchdog_age_min"](None))
        os.remove(wp)
        v3 = num(HM.READERS["watchdog_age_min"](None))
        frappe.db.set_single_value("PARIS Health Settings", "watchdog_expected", int(saved.get("watchdog_expected") or 0))
        frappe.db.commit()
        check("outside_watchdog_file_read", lambda: (HL.level("watchdog_age_min", v1, HL.defaults()) == "ok" and HL.level("watchdog_age_min", v2, HL.defaults()) == "bad"
                                                    and HL.level("watchdog_age_min", v3, HL.defaults()) == "bad", f"{v1} {v2} {v3}"))

        # ---------------------------------------------------------------- the morning summary carries the health line
        frappe.db.set_single_value("PARIS Health Settings", "health_enabled", 1)
        b = MS.build()
        frappe.db.set_single_value("PARIS Health Settings", "health_enabled", 0)
        frappe.db.commit()
        check("morning_summary_has_health_line", lambda: ("حالة البرنامج" in b["text"] and len(b["text"].split("\n")) <= 10, b["text"][-120:]))

        # ---------------------------------------------------------------- the update routine with recorded GitHub answers
        rec = {
            "frappe/frappe": {"tags": [{"name": "v16.62.0"}, {"name": "v16.61.1"}, {"name": "v16.60.2"}],
                              "releases": [{"tag_name": "v16.62.0", "draft": False, "prerelease": False, "body": "### Features\n* feat: faster export\n"},
                                           {"tag_name": "v16.61.1", "draft": False, "prerelease": False, "body": "### Security\n* fix: file permission (GHSA-aaaa-bbbb-cccc)\n"}]},
            "frappe/erpnext": {"tags": [{"name": "v16.60.0"}], "releases": []},
            "frappe/hrms": {"tags": [{"name": "v16.4.0"}], "releases": []},
            "frappe/print_designer": {"tags": [{"name": "v1.6.0"}], "releases": []},
        }
        calls = []

        def fetch(url):
            calls.append(url)
            for slug, d in rec.items():
                if f"/repos/{slug}/tags" in url:
                    return d["tags"]
                if f"/repos/{slug}/releases" in url:
                    return d["releases"]
            raise OSError("not recorded")
        c0 = frappe.db.count("PARIS Update Report")
        frappe.db.set_single_value("PARIS Health Settings", "security_reported", "")
        rep = UC.run("monthly", fetch=fetch)
        frappe.db.commit()
        doc = frappe.get_doc("PARIS Update Report", rep)
        check("new_tag_found_report_waits_for_the_lab", lambda: (doc.status == UL.WAITING_LAB and "16.62.0" in doc.text_ar and "16.60.2" in doc.text_ar, f"{doc.status} {doc.text_ar[:160]}"))
        check("report_mentions_security_and_owner_approval", lambda: ("أمني" in doc.text_ar and "موافقتك" in doc.text_ar, ""))
        check("whats_new_note_written", lambda: ("faster export" in (doc.whats_new or "") and "print_designer" in (doc.whats_new or ""), (doc.whats_new or "")[:160]))
        check("only_public_github_api_no_token", lambda: (calls and all(u.startswith("https://api.github.com/repos/") and "token" not in u for u in calls), str(calls[:3])))
        check("update_report_alerts_owner_queued", lambda: (frappe.get_all(WA, fields=["status", "message"], order_by="creation desc", limit=1)[0].status == "Pending", ""))
        s0 = UC.run("security", fetch=fetch)
        check("security_in_the_monthly_report_not_repeated", lambda: (s0 is None, str(s0)))
        sec_tag = f"v16.62.{100 + int(TAG, 16) % 800}"          # a new tag each run: the reported security releases are kept across runs
        rec["frappe/frappe"]["tags"].insert(0, {"name": sec_tag})
        rec["frappe/frappe"]["releases"].insert(0, {"tag_name": sec_tag, "draft": False, "prerelease": False, "body": "### Security\n* fix: CVE-2026-0001\n"})
        s1 = UC.run("security", fetch=fetch)
        s2 = UC.run("security", fetch=fetch)
        frappe.db.commit()
        check("new_security_release_reported_at_once_and_once", lambda: (bool(s1) and s2 is None and sec_tag.lstrip("v") in frappe.db.get_value("PARIS Update Report", s1, "text_ar"), f"{s1} {s2}"))
        check("owner_cannot_approve_before_the_lab_test", lambda: invalid(lambda: UC.decide(rep, "approve")))
        UC.record_lab_result(rep, "pass", "TEST MON1 full regression simulated")
        frappe.db.commit()
        check("lab_pass_waits_for_owner", lambda: (frappe.db.get_value("PARIS Update Report", rep, "status") == UL.WAITING_OWNER, ""))
        UC.decide(rep, "approve")
        frappe.db.commit()
        check("owner_approval_applies_nothing", lambda: (frappe.db.get_value("PARIS Update Report", rep, "status") == UL.APPROVED and not hasattr(UC, "apply")
                                                        and not hasattr(UC, "apply_update"), ""))
        from frappe.utils.change_log import get_versions
        check("installed_versions_unchanged", lambda: (get_versions()["frappe"]["version"] != "16.62.0", get_versions()["frappe"]["version"]))
        check("lab_result_not_callable_by_url", lambda: refused(lambda: frappe.is_whitelisted(UC.record_lab_result)))
        check("lab_result_refused_in_a_request", lambda: refused(lambda: (setattr(frappe.local, "request", object()), UC.record_lab_result(rep, "pass", "x"))))
        frappe.local.request = None
        check("update_check_failed_fetch_reported", lambda: (frappe.db.get_value("PARIS Update Report", UC.run("monthly", fetch=lambda u: (_ for _ in ()).throw(OSError("no route")), force=True), "status") == UL.CHECK_FAILED, ""))

        # ---------------------------------------------------------------- nothing was sent
        check("nothing_sent_smtp_recorder_unused", lambda: (sent == [] or mail_on, f"{len(sent)} mail call(s), alert e-mail on={mail_on}"))
        mine = frappe.get_all(WA, filters={"creation": [">=", T_START]}, fields=["status", "owner_only"])
        check("every_whatsapp_row_of_the_run_only_queued", lambda: (mine and all(m.status == "Pending" and int(m.owner_only or 0) == 1 for m in mine),
                                                                     f"{len(mine)} rows, statuses {sorted({m.status for m in mine})}"))

        # ---------------------------------------------------------------- nobody writes the rows by hand
        check("event_insert_by_hand_refused", lambda: refused(lambda: frappe.get_doc({"doctype": "PARIS Health Event", "code": "x", "kind": "raise", "text": "forged"}).insert(ignore_permissions=True)))
        check("report_insert_by_hand_refused", lambda: refused(lambda: frappe.get_doc({"doctype": "PARIS Update Report", "kind": "monthly", "status": UL.APPROVED, "text_ar": "forged"}).insert(ignore_permissions=True)))
        ev = frappe.get_all("PARIS Health Event", pluck="name", limit=1)[0]
        check("event_delete_refused", lambda: refused(lambda: frappe.delete_doc("PARIS Health Event", ev, ignore_permissions=True)))
        check("settings_desk_save_refused", lambda: refused(lambda: (lambda d: (d.set("health_enabled", 0), d.save(ignore_permissions=True)))(frappe.get_doc("PARIS Health Settings"))))
        check("settings_bad_threshold_refused", lambda: invalid(lambda: HM.save_settings(thresholds=json.dumps({"disk_free_pct": {"warn": 5, "bad": 50}}))))
        check("probe_url_with_login_or_path_refused", lambda: (invalid(lambda: HM.save_settings(probe_url="http://u:p@evil.example"))[0]
                                                               and invalid(lambda: HM.save_settings(probe_url="file:///etc/passwd"))[0], ""))
        check("addon_watch_bad_slug_refused", lambda: invalid(lambda: HM.save_settings(addon_watch="../../etc")))
        HM.save_settings(thresholds=json.dumps({"disk_free_pct": {"warn": 25, "bad": 12}}))
        frappe.db.commit()
        check("owner_saves_thresholds", lambda: (HM.settings()["thresholds"]["disk_free_pct"] == {"warn": 25, "bad": 12}, ""))
        check("threshold_change_logged", lambda: (frappe.db.exists("PARIS Audit Log", {"event": "limit_change", "reference_doctype": "PARIS Health Settings"}), ""))

        # ---------------------------------------------------------------- who may see it
        for key in ("sysmgr", "acc", "plain", "mgr"):
            check(f"status_refused_{key}", lambda key=key: refused(lambda: as_user(U[key], HM.status)))
            check(f"settings_save_refused_{key}", lambda key=key: refused(lambda: as_user(U[key], lambda: HM.save_settings(thresholds="{}"))))
            check(f"decide_refused_{key}", lambda key=key: refused(lambda: as_user(U[key], lambda: UC.decide(rep, "reject"))))
            check(f"event_list_empty_or_refused_{key}", lambda key=key: empty_or_refused(lambda: as_user(U[key], lambda: frappe.get_list("PARIS Health Event", limit=5))))
            check(f"report_by_name_refused_{key}", lambda key=key: refused(lambda: as_user(U[key], lambda: frappe.get_doc("PARIS Update Report", rep).check_permission("read"))))
            check(f"page_refused_{key}", lambda key=key: (lambda r: (r.status_code == 403 and "paris_erp.health." not in r.get_data(as_text=True), r.status_code))(as_user(U[key], lambda: HM.HealthPage("paris-health").render())))
        check("page_guest_sent_to_login", lambda: (lambda r: (r.status_code == 302 and "/login" in r.headers.get("Location", ""), r.headers.get("Location")))(as_user("Guest", lambda: HM.HealthPage("paris-health").render())))
        check("status_refused_guest", lambda: refused(lambda: as_user("Guest", HM.status)))
        if not had_owner:
            check("d033_administrator_reads_before_designation", lambda: (bool(HM.status()["rows"]), ""))
            pg = HM.HealthPage("paris-health").render()
            check("page_owner_200_no_figure_in_html", lambda: (pg.status_code == 200 and "paris_erp.health.status" in pg.get_data(as_text=True) and 'dir="rtl"' in pg.get_data(as_text=True)
                                                             and "{{NONCE}}" not in pg.get_data(as_text=True) and "frame-ancestors 'none'" in pg.headers.get("Content-Security-Policy", ""), pg.status_code))
            frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
            frappe.db.commit()
        own = OW.owner_account()
        check("owner_reads_status", lambda: (bool(as_user(own, HM.status)["rows"]), ""))
        check("owner_page_200", lambda: (as_user(own, lambda: HM.HealthPage("paris-health").render()).status_code == 200, ""))
        check("d036_administrator_refused_once_owner_designated", lambda: refused(HM.status))
        check("d036_administrator_page_403", lambda: (HM.HealthPage("paris-health").render().status_code == 403, ""))
        check("d036_administrator_list_empty_or_refused", lambda: empty_or_refused(lambda: frappe.get_list("PARIS Health Event", limit=3)))
        frappe.local.request = type("R", (), {"path": "/api/resource/PARIS Health Event"})()
        frappe.local.form_dict = frappe._dict()
        check("d036_administrator_rest_route_refused", lambda: refused(HM.before_request))
        frappe.local.request = None
        frappe.local.form_dict = frappe._dict()
        check("share_refused", lambda: refused(lambda: frappe.get_doc({"doctype": "DocShare", "share_doctype": "PARIS Update Report", "share_name": rep, "user": U["plain"], "read": 1}).insert(ignore_permissions=True)))
        for name in ("run", "scheduled", "reset_state", "set_last_run", "run_readings", "status_block", "morning_line", "_deliver"):
            check(f"not_callable_by_url_{name.strip('_')}", lambda name=name: refused(lambda: frappe.is_whitelisted(getattr(HM, name))))
        check("status_is_get_only", lambda: (list(frappe.allowed_http_methods_for_whitelisted_func.get(HM.status) or []) == ["GET"], ""))
        check("save_is_post_only", lambda: (list(frappe.allowed_http_methods_for_whitelisted_func.get(HM.save_settings) or []) == ["POST"], ""))
    finally:
        AL.send_mail = real_send
        frappe.local.request = None
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", None, update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        for k in ("health_enabled", "watchdog_expected", "thresholds_json", "probe_url", "addon_watch", "security_reported", "last_monthly", "last_daily"):
            frappe.db.set_single_value("PARIS Health Settings", k, saved.get(k))
        HM.reset_state()
        frappe.db.commit()
        _info(f"settings restored (health_enabled={saved.get('health_enabled')})")


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_mon1_runtime", "exec"), {"__name__": "__paris_mon1__"})

print("INFO paris_mon1 end of script", flush=True)
