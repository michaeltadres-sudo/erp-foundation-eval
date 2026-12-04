"""Independent review D (white-box helper, run INSIDE the backend container by tests/paris/reviewD_attacks.py through `python -` in frappe-bench/sites).

It never changes app code. It calls the app's own functions in contexts a web user or a job could produce, to see whether a guard that
says "bench only" or "delete only" really holds there:
  job      every emergency / recovery / window bench command called with frappe.local.job set (what an RQ job or a scheduled job has)
  request  the same with frappe.local.request set (what a web request has)
  rq       the three emergency switches enqueued as REAL RQ jobs (a worker runs them); the caller reads the state afterwards
  flow     access_control.decide inside the derived flow rename_grant_drop for insert / update / rename / delete of a PARIS Figures Grant, as a non-owner in a job
Prints one line: RDINNER <json>."""
import json
import sys

import frappe

SITE = sys.argv[1] if len(sys.argv) > 1 else "frontend"
WHAT = sys.argv[2] if len(sys.argv) > 2 else "job"
ARG = json.loads(sys.argv[3]) if len(sys.argv) > 3 else {}

frappe.init(site=SITE, sites_path=".")
frappe.connect()
out = {}


def attempt(ctx, fn, *a, **k):
    if ctx == "job":
        frappe.local.job = frappe._dict(site=SITE, method="reviewD.inner", job_name="reviewD", kwargs={}, user=frappe.session.user)
    else:
        frappe.local.request = frappe._dict(method="POST", path="/api/method/reviewD", headers={})
    try:
        fn(*a, **k)
        return "RAN"
    except frappe.PermissionError:
        return "PermissionError"
    except Exception as e:  # noqa: BLE001
        return f"{type(e).__name__}: {str(e)[:90]}"
    finally:
        frappe.local.job = None
        frappe.local.request = None
        frappe.db.rollback()


if WHAT in ("job", "request"):
    from paris_erp import access_control as AC
    from paris_erp import recovery as RC
    from paris_erp import stepup as SU

    calls = {
        "access_control.set_mode audit": lambda: AC.set_mode("audit", "TEST reviewD inner attempt"),
        "access_control.restore_settings": lambda: AC.restore_settings("TEST reviewD inner attempt"),
        "access_control.set_test_fault": lambda: AC.set_test_fault("guard"),
        "stepup.set_stepup_required 0": lambda: SU.set_stepup_required(0, "TEST reviewD inner attempt"),
        "stepup.set_binding_required": lambda: SU.set_binding_required(1 if not SU.binding_required() else 0, "TEST reviewD inner attempt"),
        "stepup.open_first_device_window": lambda: SU.open_first_device_window("TEST reviewD inner attempt reason"),
        "stepup.close_first_device_window": lambda: SU.close_first_device_window("TEST reviewD inner attempt"),
        "stepup.revoke_all_devices": lambda: SU.revoke_all_devices("TEST reviewD inner attempt"),
        "stepup.reset_attempts": lambda: SU.reset_attempts("nobody@test.paris"),
        "recovery.set_second_person_secret": lambda: RC.set_second_person_secret("TEST reviewD inner attempt"),
        "recovery.start": lambda: RC.start("TEST reviewD inner attempt reason"),
        "recovery.complete": lambda: RC.complete("x", "y"),
        "recovery.cancel_bench": lambda: RC.cancel_bench("x", "TEST reviewD"),
    }
    for label, fn in calls.items():
        out[label] = attempt(WHAT, fn)

elif WHAT == "rq":
    jobs = {}
    for label, method, kw in (("set_mode audit", "paris_erp.access_control.set_mode", {"mode": "audit", "reason": "TEST reviewD as a real RQ job"}),
                              ("set_stepup_required 0", "paris_erp.stepup.set_stepup_required", {"value": 0, "reason": "TEST reviewD as a real RQ job"}),
                              ("set_binding_required flip", "paris_erp.stepup.set_binding_required", {"value": ARG.get("binding_flip", 1), "reason": "TEST reviewD as a real RQ job"})):
        j = frappe.enqueue(method, queue="short", **kw)
        jobs[label] = getattr(j, "id", str(j))
    frappe.db.commit()
    out["enqueued"] = jobs

elif WHAT == "complete":
    # the bench command recovery.complete as `bench execute` runs it (no request, no job), but the real exception is printed (bench execute hides it behind its eval fallback)
    from paris_erp import recovery as RC

    try:
        out["result"] = RC.complete(ARG.get("recovery"), ARG.get("code"))
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        out["error"] = f"{type(e).__name__}: {str(e)[:200]}"

elif WHAT == "flow":
    from paris_erp import access_control as AC

    user = ARG.get("user") or "Administrator"
    target = ARG.get("target") or "nobody@test.paris"
    frappe.set_user(user)
    frappe.local.job = frappe._dict(site=SITE, method="reviewD.inner.flow", job_name="reviewD", kwargs={}, user=user)
    try:
        doc = frappe.get_doc({"doctype": "PARIS Figures Grant", "user": target, "reason": "TEST reviewD flow ops"})
        doc.name = target
        rule = AC.RULES[AC.key("PARIS Figures Grant")]
        res = {}
        with AC.system_flow("rename_grant_drop", cause="TEST reviewD inner: ops inside the flow"):
            for op in ("insert", "update", "rename", "delete"):
                try:
                    res[op] = list(AC.decide(doc, rule, op, ["valid_until"] if op == "update" else []))
                except Exception as e:  # noqa: BLE001
                    res[op] = [False, f"{type(e).__name__}"]
        res["delete outside the flow"] = list(AC.decide(doc, rule, "delete", []))
        out["decisions"] = res
        out["user"] = user
    finally:
        frappe.local.job = None
        frappe.db.rollback()

print("RDINNER " + json.dumps(out, default=str), flush=True)
frappe.destroy()
