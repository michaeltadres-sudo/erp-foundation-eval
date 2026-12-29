"""CI diagnostics and settle step (paris-features 52585374298 / 52590954212): every script after sahl_rehearsal stopped with QueueOverloaded
(550 jobs waiting) while q0, run just before receipt and sahl_rehearsal, saw both queues empty. Sorted right after sahl_rehearsal, this prints
what waits in each queue, which methods, and what each worker is doing; then it waits (at most 10 minutes) for the queues to go back under
50 jobs, so the scripts after it start on a quiet queue, and prints how long that took. A wait is not a test: every line PASSes; the
cause is read from the lines. Read only: it creates and changes nothing. Script shape: one raw string run by exec() (bench console)."""
SRC = r'''
import collections
import time

import frappe


def info(name, detail):
    print(f"CHECK paris_queue_after_sahl {name}=PASS {str(detail)[:600]}", flush=True)


def snap(tag):
    from frappe.utils.background_jobs import get_queues, get_workers
    total = 0
    for q in get_queues():
        jobs = q.get_jobs(0, 600)
        top = collections.Counter((j.kwargs or {}).get("job_name") or (j.kwargs or {}).get("method") or j.func_name for j in jobs).most_common(6)
        info(f"{tag}_queue_{q.name.split(':')[-1]}", f"count={q.count} failed={q.failed_job_registry.count} started={q.started_job_registry.count} top={top}")
        total += q.count
    for w in get_workers():
        j = w.get_current_job()
        info(f"{tag}_worker_" + w.name.split('.')[0][:8], (w.state, j.func_name if j else None, str(j.started_at) if j else None,
                                                             ((j.kwargs or {}).get("method") or (j.kwargs or {}).get("job_name")) if j else None))
    return total


try:
    frappe.db.commit()
    t0 = time.time()
    n = snap("start")
    while n >= 50 and time.time() - t0 < 600:
        time.sleep(15)
        from frappe.utils.background_jobs import get_queues
        n = sum(q.count for q in get_queues())
    info("settled", f"waited_s={int(time.time() - t0)} left={n}")
    if n >= 50:
        snap("end")
except Exception as e:  # noqa: BLE001
    info("diagnostics_not_read", f"{type(e).__name__}: {e}")
'''
exec(compile(SRC, "paris_queue_after_sahl", "exec"), {"__name__": "__paris_queue_after_sahl__"})
