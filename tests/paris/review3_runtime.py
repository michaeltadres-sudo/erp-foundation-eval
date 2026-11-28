"""INDEPENDENT REVIEW 3: runtime proofs the owner asked for (runs on the CI runner after the other suites).
  K01 the 00:15 exceptions digest fired by Frappe's REAL scheduler (not bench execute): a negative control (not due)
      and a positive control (due), proven from Scheduled Job Log rows written by the scheduler + worker processes;
  K02 2+ simultaneous builds of one day's digest give exactly one digest;
  K03 the report in a real browser (Playwright, Chromium): owner reads it; chief accountant, cashier and manager refused.
Own TEST users with random passwords made at run time. "CHECK paris_review3rt <id>=PASS|FAIL ..."."""
import datetime
import os
import pathlib
import secrets
import subprocess
import sys
import threading
import time
import traceback

import requests

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from common import EVID, Report  # noqa: E402
from erp_api import S, URL, call, get_doc, get_list  # noqa: E402

R = Report("paris_review3rt")
# Review 6: a keep-alive connection the server closed between two polls ("RemoteDisconnected", run 46180621750) is retried
# instead of ending K01; any retry is printed, so a real server restart would still show in the log.
from requests.adapters import HTTPAdapter  # noqa: E402
from urllib3.util.retry import Retry  # noqa: E402

S.mount(URL, HTTPAdapter(max_retries=Retry(total=3, connect=3, read=3, other=3, status=0, allowed_methods=None, backoff_factor=1,
                                           raise_on_status=False)))
COMPOSE = os.environ.get("COMPOSE", "docker compose -f frappe_docker/pwd.yml").split()
JOB_METHOD = "paris_erp.exceptions_report.scheduled_digest"
TAG = secrets.token_hex(3).upper()
U = {k: f"r3rt.{k}.{TAG.lower()}@test.example" for k in ("own", "acm", "pc", "m1")}
PW = {k: "Test-" + secrets.token_hex(8) for k in U}


def info(msg):
    print(f"INFO paris_review3rt {msg}", flush=True)


def bench(*args):
    r = subprocess.run(COMPOSE + ["exec", "-T", "backend", "bench", "--site", "frontend", *args], capture_output=True, text=True, timeout=300)
    lines = (r.stdout + r.stderr).strip().splitlines()
    return lines[-1].strip().strip('"') if lines else ""


def server_now():
    return bench("execute", "frappe.utils.now")


def utc_now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def job_logs(job, since):
    return get_list("Scheduled Job Log", ["name", "status", "creation", "scheduled_job_type"], {"scheduled_job_type": job, "creation": [">=", since]})


def any_logs(since):
    return get_list("Scheduled Job Log", ["name", "scheduled_job_type", "creation"], {"creation": [">=", since]})


# =============================================================== K01 real scheduler
def k01():
    tz = call("frappe.client.get_single_value", doctype="System Settings", field="time_zone")
    job = get_list("Scheduled Job Type", ["name", "cron_format", "frequency", "stopped", "last_execution"], {"method": JOB_METHOD})
    if not job:
        return R.check("K01_digest_fired_by_the_real_scheduler", "no Scheduled Job Type for " + JOB_METHOD, "job type")
    job = job[0]
    info(f"K01 job type {job}; system time zone {tz}")
    info(f"K01 scheduler status before: {bench('scheduler', 'status')}")
    bench("enable-scheduler")
    bench("scheduler", "resume")
    st = bench("scheduler", "status")
    srv = server_now()
    info(f"K01 scheduler status after enable: {st}; server now (Cairo wall clock) {srv}; runner UTC {utc_now()}")
    cairo_today = srv[:10]
    yday = (datetime.date.fromisoformat(cairo_today) - datetime.timedelta(days=1)).isoformat()
    dig_before = get_list("PARIS Exceptions Digest", ["name", "generated_on", "generated_by"], {"day": yday})
    # negative control: last run at 00:16 today -> next run is tomorrow 00:15 (Cairo): must NOT fire
    call("frappe.client.set_value", doctype="Scheduled Job Type", name=job["name"], fieldname="last_execution", value=f"{cairo_today} 00:16:00")
    t0 = server_now()
    nxt = get_doc("Scheduled Job Type", job["name"]).get("next_execution")
    info(f"K01 negative control from {t0}: last_execution {cairo_today} 00:16:00, next_execution shown {nxt}")
    time.sleep(150)
    neg_own, neg_any = job_logs(job["name"], t0), any_logs(t0)
    neg_last = get_doc("Scheduled Job Type", job["name"]).get("last_execution")
    other_ran = get_list("Scheduled Job Type", ["name", "method", "last_execution"], {"last_execution": [">=", t0]})
    info(f"K01 negative window: own job logs {len(neg_own)}, all scheduled job logs {len(neg_any)}; own last_execution still {neg_last}; "
         f"other job types run by the scheduler in the window: {[(x['method'], x['last_execution']) for x in other_ran][:6]}")
    # positive control: last run at 00:14 today -> 00:15 today (Cairo) is due: the scheduler must enqueue it and a worker run it
    call("frappe.client.set_value", doctype="Scheduled Job Type", name=job["name"], fieldname="last_execution", value=f"{cairo_today} 00:14:00")
    t1 = server_now()
    nxt = get_doc("Scheduled Job Type", job["name"]).get("next_execution")
    info(f"K01 positive control from {t1}: last_execution {cairo_today} 00:14:00, next_execution shown {nxt}")
    fired, last = [], None
    for _ in range(40):
        fired = job_logs(job["name"], t1)
        last = get_doc("Scheduled Job Type", job["name"]).get("last_execution")
        if str(last) >= t1:
            time.sleep(15)          # let the worker finish the digest
            break
        time.sleep(10)
    dig_after = get_list("PARIS Exceptions Digest", ["name", "day", "generated_on", "generated_by", "row_count"], {"day": yday})
    last = get_doc("Scheduled Job Type", job["name"]).get("last_execution")
    info(f"K01 fired {fired}; job last_execution now {last}; digest {yday} before {dig_before} after {dig_after}")
    # (review 5: "another job ran in the 150 s window" was a test-design criterion, not a property of the system; replaced by
    # the scheduler status. The not-due control is the unchanged last_execution, the due control its move by the scheduler.)
    # Proof of a scheduler run: only Frappe's scheduler (ScheduledJobType.enqueue) moves last_execution; the digest of the Cairo
    # yesterday is then rewritten by the worker as Administrator. (Scheduled Job Log rows exist only for failures / create_log.)
    R.check("K01_digest_fired_by_the_real_scheduler",
            {"time_zone": tz, "not_due_did_not_fire": str(neg_last) == f"{cairo_today} 00:16:00" and len(neg_own) == 0,
             "scheduler_enabled": "enabled" in str(st).lower(), "due_job_last_execution_moved_by_scheduler": str(last) >= t1,
             "digest_for_cairo_yesterday_rewritten": bool(dig_after) and str(dig_after[0]["generated_on"]) >= t1,
             "written_by_scheduler_user": dig_after[0]["generated_by"] if dig_after else None, "failed_job_logs": [f for f in fired if f["status"] == "Failed"]},
            {"time_zone": "Africa/Cairo", "not_due_did_not_fire": True, "scheduler_enabled": True, "due_job_last_execution_moved_by_scheduler": True,
             "digest_for_cairo_yesterday_rewritten": True, "written_by_scheduler_user": "Administrator", "failed_job_logs": []})


# =============================================================== users for K02 / K03
def new_user(k, roles):
    r = S.post(f"{URL}/api/resource/User", json={"doctype": "User", "email": U[k], "first_name": "TEST", "last_name": f"R3RT {k}", "send_welcome_email": 0,
                                                 "new_password": PW[k], "roles": [{"role": x} for x in roles]}, timeout=120)
    if r.status_code >= 400:
        raise RuntimeError(f"user {k}: {r.text[:200]}")


def login(k):
    s = requests.Session()
    s.post(URL + "/api/method/login", data={"usr": U[k], "pwd": PW[k]}, timeout=60).raise_for_status()
    return s


# =============================================================== K02 concurrent builds
def k02():
    day = "2026-11-20"
    sess = [login("own") for _ in range(4)]
    out, bar = [None] * 4, threading.Barrier(4)

    def run(i):
        bar.wait(timeout=60)
        r = sess[i].post(f"{URL}/api/method/paris_erp.exceptions_report.run_daily_digest", data={"day": day}, timeout=300)
        out[i] = (r.status_code, (r.json().get("message") or {}).get("digest") if r.status_code < 400 else r.text[:160])
    ts = [threading.Thread(target=run, args=(i,)) for i in range(4)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    n = len(get_list("PARIS Exceptions Digest", ["name"], {"day": day}))
    info(f"K02 four simultaneous builds of {day}: {out}; digests for the day {n}")
    R.check("K02_concurrent_builds_one_digest", {"all_succeeded": all(o and o[0] < 400 for o in out), "same_name": len({o[1] for o in out}) == 1,
                                                 "digests_for_day": n}, {"all_succeeded": True, "same_name": True, "digests_for_day": 1})


# =============================================================== K03 browser
def k03():
    from playwright.sync_api import sync_playwright

    day = server_now()[:10]
    S.post(f"{URL}/api/method/paris_erp.exceptions_report.run_daily_digest", data={"day": day}, timeout=300)   # Administrator builds today's
    dig = f"EXC-{day}"
    t = {}
    with sync_playwright() as p:
        b = p.chromium.launch()
        for k in ("own", "acm", "pc", "m1"):
            ctx = b.new_context(viewport={"width": 1366, "height": 768})
            page = ctx.new_page()
            page.goto(URL + "/login", wait_until="domcontentloaded")
            page.fill("#login_email", U[k])
            page.fill("#login_password", PW[k])
            page.press("#login_password", "Enter")      # Frappe 16's login button has no stable class (as pos_ui_e2e.py)
            page.wait_for_timeout(4000)
            if "/login" in page.url:
                ctx.request.post(URL + "/api/method/login", form={"usr": U[k], "pwd": PW[k]})
            page.goto(f"{URL}/app/paris-exceptions-digest/{dig}", wait_until="domcontentloaded")
            page.wait_for_timeout(6000)
            body = page.inner_text("body")
            page.screenshot(path=str(EVID / f"review3_report_{k}.png"), full_page=True)
            api = page.evaluate("""async (d) => { const r = await fetch('/api/method/paris_erp.exceptions_report.daily_exceptions?day=' + d,
                                    {headers: {'X-Frappe-CSRF-Token': (window.frappe && frappe.csrf_token) || ''}});
                                    const j = await r.json().catch(() => ({})); return [r.status, (j.message || {}).count]; }""", day)
            shown = "PAL-" in body
            t[k] = {"form_shows_rows": shown, "api_status": api[0], "api_rows": api[1]}
            page.goto(f"{URL}/app/paris-audit-log", wait_until="domcontentloaded")
            page.wait_for_timeout(6000)
            log_body = page.inner_text("body")
            page.screenshot(path=str(EVID / f"review3_auditlog_{k}.png"), full_page=True)
            t[k]["audit_log_list_shows_rows"] = "PAL-" in log_body
            info(f"K03 {k}: form shows rows {shown}; api {api}; page text {' '.join(body.split())[:200]}")
            ctx.close()
        b.close()
    n_access = len(get_list("PARIS Audit Log Access", ["name"], {"user": U["acm"]}))
    R.check("K03_report_in_a_real_browser", {k: (v["form_shows_rows"], v["api_status"] < 400, v["audit_log_list_shows_rows"]) for k, v in t.items()},
            {"own": (True, True, True), "acm": (False, False, True), "pc": (False, False, False), "m1": (False, False, False)})
    R.check("K03b_chief_accountant_browser_read_is_recorded", n_access > 0, True)
    info("K03: the digest/report stays owner-only (D-027 B); the chief accountant reads the detailed log read-only (D-029 #3)")


new_user("own", ["System Manager"])
new_user("acm", ["Accounts Manager", "Accounts User"])
new_user("pc", ["PARIS Cashier"])
new_user("m1", ["PARIS Cashier", "PARIS Branch Manager"])
for fn in [f for f in (k01, k02, k03) if f.__name__ in os.environ.get("REVIEW3_ONLY", "k01,k02,k03").split(",")]:
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        print(traceback.format_exc()[-1500:], flush=True)
        R.check(fn.__name__.upper(), f"exception: {type(e).__name__}: {str(e)[:300]}", "no exception")
R.finish("paris_review3rt.json")
