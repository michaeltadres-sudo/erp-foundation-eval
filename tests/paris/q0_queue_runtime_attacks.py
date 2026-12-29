"""CI diagnostics (paris-features 52569676256 / 52577181988): sales_hours, shift1 and stkphone stopped at their first step with
QueueOverloaded ("Too many queued background jobs"). This prints, as CHECK lines that always PASS (information, not a test), how many jobs
wait in each background queue, how many workers listen, and which methods fill the queues, so the cause can be read from the run.
Read only: it creates and changes nothing. Script shape: one raw string run by exec() (bench console is an embedded IPython shell)."""
SRC = r'''
import collections



def info(name, detail):
    print(f"CHECK paris_queue {name}=PASS {str(detail)[:600]}", flush=True)


try:
    from frappe.utils.background_jobs import get_queues, get_workers

    for q in get_queues():
        jobs = q.get_jobs(0, 400)
        top = collections.Counter((j.kwargs or {}).get("job_name") or (j.kwargs or {}).get("method") or j.func_name for j in jobs).most_common(6)
        info(f"queue_{q.name.split(':')[-1]}", f"count={q.count} failed={q.failed_job_registry.count} started={q.started_job_registry.count} top={top}")
    ws = get_workers()
    info("workers", f"{len(ws)} " + str(sorted({(w.name.split('.')[0], tuple(q.name.split(':')[-1] for q in w.queues), w.state) for w in ws})[:20]))
    for w in ws:
        j = w.get_current_job()
        info("worker_now_" + w.name.split('.')[0][:8], (j.func_name, str(j.started_at), (j.kwargs or {}).get("method") or (j.kwargs or {}).get("job_name")) if j else None)
except Exception as e:  # noqa: BLE001
    info("diagnostics_not_read", f"{type(e).__name__}: {e}")
'''
exec(compile(SRC, "paris_queue_diag", "exec"), {"__name__": "__paris_queue__"})
