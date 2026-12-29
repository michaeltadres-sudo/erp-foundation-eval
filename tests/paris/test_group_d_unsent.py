"""Group D, D-145 item 8: SALES NOT SENT FROM A DEVICE (the study of 20 Dec, docs/OPS1_offline_copy_study.md, its points 3 and 4).
- The print reminder: a sale saved without internet tells the cashier, on its own window, to print the receipt and give it to the customer
  (the paper copy if the device breaks), with the print button first; the list of sales not sent yet can be printed from the sync panel.
- Two hours: when a sale has stayed on the device unsent for two hours or more, the till shows a red line that says so (it needs no
  internet); when the till is online but its sales still do not go (a server refusal, a fault), it tells the server, which alerts the owner
  and the branch's managers once (desk notification, no WhatsApp: no sender is linked to his numbers); a sale that reaches the server two
  hours or more after it was made alerts them too ("arrived late").
NOT TESTED: a device that never comes back online cannot be seen by the server (nothing reaches it); the red line on the device is the
alert then. Runtime: tests/paris/unsent_runtime_attacks.py."""
import pathlib

from pos_pure_js import js, page, run

ROOT = pathlib.Path(__file__).resolve().parents[2]
APP = ROOT / "apps/paris_erp/paris_erp"
UA = (APP / "unsent_alert.py").read_text(encoding="utf-8") if (APP / "unsent_alert.py").exists() else ""
POS = (APP / "api/pos.py").read_text(encoding="utf-8")
HOUR = 3600000
NOW = 1767000000000     # a fixed "now" for the pure checks


def _q(status, ms_ago, name="x"):
    import datetime as dt
    t = dt.datetime.fromtimestamp((NOW - ms_ago) / 1000)
    return {"client_uuid": name, "status": status, "created_at": t.strftime("%Y-%m-%d %H:%M:%S"), "meta": {"customer_name": name, "total": 10}}


def test_the_pure_state_counts_only_pending_sales_and_those_two_hours_old():
    q = [_q("pending", 3 * HOUR, "a"), _q("pending", 30 * 60000, "b"), _q("synced", 9 * HOUR, "c"), _q("review", 9 * HOUR, "d")]
    s = run(f"unsentState({js(q)}, {NOW}, 2)")
    assert s["pending"] == 2 and s["overdue"] == 1 and s["oldest_at"] == q[0]["created_at"] and s["oldest_hours"] == 3
    assert run(f"unsentState([], {NOW}, 2)") == {"pending": 0, "overdue": 0, "oldest_at": None, "oldest_hours": 0}
    # exactly two hours is overdue; a bad date never counts as overdue (and never breaks the screen)
    assert run(f"unsentState({js([_q('pending', 2 * HOUR)])}, {NOW}, 2)")["overdue"] == 1
    bad = [{"client_uuid": "z", "status": "pending", "created_at": "not a date", "meta": {}}]
    assert run(f"unsentState({js(bad)}, {NOW}, 2)")["overdue"] == 0


def test_the_printable_list_is_the_pending_sales_oldest_first_escaped():
    q = [_q("pending", HOUR, "<b>b</b>"), _q("pending", 3 * HOUR, "a"), _q("synced", 5 * HOUR, "c")]
    h = run(f"unsentListHtml({js(q)})")
    assert h.index(q[1]["created_at"]) < h.index(q[0]["created_at"]) and "&lt;b&gt;b&lt;/b&gt;" in h and "<b>b</b>" not in h
    assert q[2]["created_at"] not in h
    assert "ما اتبعتش" in h


def test_the_screen_reminds_and_warns():
    p = page()
    done = p[p.index("function showDone("):p.index("function showDone(") + 2600]
    assert "pp-done-offline-print" in done and "اطبع الإيصال" in done            # the reminder on an offline sale's own window
    assert 'id="pp-unsent-old"' in p or "pp-unsent-old" in p                       # the red line
    r = p[p.index("function renderUnsentOld("):p.index("function renderUnsentOld(") + 1500]
    assert "unsentState(" in r and "UNSENT_HOURS" in r and "overdue" in r
    assert "renderUnsentOld()" in p[p.index("function renderSyncBadge("):p.index("function renderSyncBadge(") + 1200]
    assert "pp-sync-print" in p and "unsentListHtml(" in p
    rep = p[p.index("async function reportUnsent("):p.index("async function reportUnsent(") + 1200]
    assert '"paris_erp.unsent_alert.report"' in rep or "paris_erp.unsent_alert.report" in rep
    assert "S.online" in rep and "pending" in rep


def test_the_server_alert():
    assert "@frappe.whitelist(methods=[\"POST\"])\n@rate_limit(" in UA and "\ndef report(" in UA
    assert "HOURS = 2" in UA
    r = UA[UA.index("def report("):UA.index("\n\n\n", UA.index("def report("))]
    assert "allowed_profiles(" in r                 # only a till of his own profile reports
    assert "_dedupe(" in r and "_alert(" in r
    a = UA[UA.index("def _alert("):UA.index("\n\n\n", UA.index("def _alert("))]
    assert "Notification Log" in a and "PARIS WhatsApp Message" not in UA      # desk notification only: no sender linked to his numbers
    assert "manages_branch(" in UA and "owner_account(" in UA
    assert "unsent_sales_alert" in UA                # in the audit log
    # a sale that arrives late alerts too, and never fails the sync
    assert "paris_erp.unsent_alert.late_job" in POS[POS.index("def sync_offline("):POS.index("def sync_offline(") + 1600]
    assert "late_arrivals(" in UA[UA.index("def late_job("):]
    la = UA[UA.index("def late_arrivals("):]
    assert "except Exception" in la and "log_error" in la



def test_review_fixes_the_alert_cannot_be_flooded_and_the_sync_is_safe():
    """Review 29 Dec (group D, findings 5, 6, 7, 11, 12): one alert per till within the two hours whatever time the till sends (an atomic
    set-if-absent) and a request limit on the method; the late check pairs each sale with its own answer by position and takes only a till
    of the person's own profiles; it runs after the sync's commit (a fault in it never undoes the sales); the alert is in Arabic and not cut;
    the paper list of unsent sales follows the 58 mm paper."""
    r = UA[UA.index("def report("):UA.index("\n\n\n", UA.index("def report("))]
    assert "_dedupe(pos_profile)" in r or "_dedupe(f\"{pos_profile}\")" in r
    d = UA[UA.index("def _dedupe("):UA.index("\n\n\n", UA.index("def _dedupe("))]
    assert "nx=True" in d
    assert "@rate_limit(" in UA[UA.index("def report(") - 200:UA.index("def report(")]
    la = UA[UA.index("def late_arrivals("):]
    assert "zip(" in la and "allowed_profiles(" in la
    so = POS[POS.index("def sync_offline("):POS.index("def sync_offline(") + 1600]
    assert "enqueue_after_commit=True" in so
    assert "[:140]" not in UA and "بيع ما اتبعتش" in UA and "وصل متأخر" in UA
    p = page()
    pr = p[p.index("function printUnsent("):p.index("function printUnsent(") + 900]
    assert "setPageSize(" in pr
