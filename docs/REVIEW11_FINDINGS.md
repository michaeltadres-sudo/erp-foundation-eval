# Independent review 11 — running notes

Target: paris-audit @ df51ce18b6311853b2b64bac399c98e9a179c856 (review 10 fixes R10-1/R10-3, R10-2, R10-5..R10-8). Reviewer branch: paris-review11
(from paris-review10 @ f42a760). Tests: tests/paris/review11_attacks.py. Workflow: paris-audit.yml on this branch = the developer's workflow plus a
review 11 step and a TI-1 proof step; with app_commit the app AND tests/paris/* come from that commit (only review11_attacks.py from this branch).
Out of scope: R10-4 / review 10 D01 (waiting for the owner's decision).

## Static checks (done before any run)
- Test integrity: tests/ diff c3da39c..df51ce1 = audit_pos.py +223 / -0 and review10_attacks.py added; no pre-existing line removed.
  review10_attacks.py @ df51ce1 (blob 08e47d8) == paris-review10 @ f42a760. review2/4/5/6/7, review3_runtime == paris-review2; review9 == paris-review9;
  review8 = 5fca715 (owner-authorised 0ba2529, unchanged); review3 = db7baf7 (accepted fixture edit, unchanged).
- Inside the round the developer removed one assertion of his own R10_02 (e243346: "cashier: print of his shift via cmd on /api/method/frappe.ping",
  doc=POS Opening Entry). His R10_05 does NOT cover that exact case (R10_05 sends get_html_and_style on /api/method directly, not as cmd on another
  path). The case is covered by review 10 X01 ("pc: print of his shift opening via cmd on /api path"), which the developer's run passes. Test defect
  (inaccurate claim), no coverage lost.
- TI-1 at df51ce1: tests/paris/audit_static.py ends with sys.exit(0) ("the audit job does not stop on them") and the step's last command is
  `grep ... || true`. A CHECK FAIL of the static security checks cannot fail the static job. Reproduced locally on a copy of the df51ce1 app with one
  planted f-string SQL line: CHECK no_sql_built_from_variable_text=FAIL, step exit 0. Proof run: see below.

## Runs
(see below)

### Run 46332651985 (app df51ce1, regression=no, tests @ 21d15ef)
paris_audit 145/0/9; review9 15/0/1; review10 13/1 (D01 only, out of scope); RESULT paris_review11 pass=3 fail=7 not_tested=0 blocked=0.
TI-1 proof (static job 141565793816, job concluded success): the developer's own "Static security checks" step of df51ce1, run unchanged on the
df51ce1 app plus one planted f-string SQL line -> CHECK paris_audit_static no_sql_built_from_variable_text=FAIL, step exit code 0.
App findings in this run (to be confirmed by a rerun):
- L01 CRITICAL: sm2 makes an outgoing Email Account (no SMTP check), switches System Settings login_with_email_link on, a guest asks
  send_login_link(owner), sm2 reads the key in Email Queue, a guest opens login_via_key -> session IS the owner (not an impersonation), figures grant
  accepted, grant row names the owner. Also: guest reset_password(owner) -> sm2 reads the update-password key in Email Queue -> guest update_password
  answers 403 [OWNER_ACCOUNT] BUT the new password is committed (frappe.utils.password.update_password -> clear_sessions -> delete_session runs
  frappe.db.commit() BEFORE reset_user_data saves the User and owner_guard refuses): sign-in with the new password works.
- M01 HIGH: the same whitelisted functions under another module name bypass every name-keyed rule and override: Administrator gets Sales Invoice
  count 124 (frappe.core.doctype.data_import.data_import.get_count), Version count, the full Sales Register (frappe.utils.print_format.run), Company
  open counts and monthly sales graph (frappe.tests.*); sm2 and Administrator get the Company print with transactions_annual_history
  (frappe.tests.test_printview.get_html_and_style); the blind cashier exports his invoices with paid amounts and totals row
  (frappe.tests.test_reportview.export_query). Canonical names are refused in the same run.
- T01 HIGH: Jinja templates carry frappe.db.sql: sm2 (and Administrator) get ((107, 23173.0),) = company invoice count and paid total through an
  Email Template (get_email_template), a Print Format (/printview of a ToDo) and a Letter Head (render_letterhead_for_print).
- T02 MEDIUM: Administrator runs the Stock Ledger report (1753 rows) and a REST Prepared Report of it while SLE counts are refused (R10-8).
Test defects fixed after this run: L02 KeyError (session of user "my" not opened); L03 used role "Blogger" (absent in v16) and the owner's session had
been logged out by L01's password reset (so the Role Profile part did not run); G01 customer overview needs company; weasyprint not asserted
(Chromium cannot start in CI); Bin SUM only recorded. Passed: M02 (upload_file method= fails with TypeError), M03 cmd encodings, G01, L03 child rows /
delete / OAuth code for the owner refused. V01: one sale grows only GL Entry, PLE, Sales Invoice(+Item, Payment), SLE, Version: all covered.

### Run 46334372077 (app df51ce1, regression=yes, tests @ 4665797) = rerun
erpnext 13/0; paris_audit 145/0/9; review2 16/0; review3 11/0; review3rt 4/0; review4 3/0; review5 10/0; review6 3/0; review7 5/0; review8 15/0;
review9 15/0/1; review10 13/1 (D01 only = R10-4, out of scope); RESULT paris_review11 pass=4 fail=6 not_tested=0 blocked=0.
Reproduced (second run): L01 (login link -> SIGNED IN AS THE OWNER; GRANTED FIGURES; reset-password key -> update_password 403 but OWNER PASSWORD
CHANGED), M01 (aliases: Administrator count 152 / Version 548 / Sales Register / Company open counts / goal graph; sm2 + Administrator Company print
with history; blind cashier export with totals), T01 ((134, 30499.0) through Email Template / Print Format / Letter Head for sm2 and Administrator),
T02 (Stock Ledger report 1781 rows + Prepared Report for Administrator).
New in this run (L02 ran for the first time): Administrator inserts a bearer token for mx (allowed), merges mx into the owner
(frappe.client.rename_doc merge=1: 200) -> mx's token acts as THE OWNER and the figures grant is accepted; sm2 merges my and mz into the owner (200);
a User Permission sm2 made for mz is now on the owner (Company restriction). Owner roles unchanged; the owner still signs in.
L03: child rows / delete / OAuth code for the owner refused; the Role Profile part did not run (the owner's session had expired, test defect, fixed).
V01 PASS (one sale grows only doctypes already in VOLUME_DOCTYPES). G01 PASS. M02 / M03 PASS.

### Run 46337370972 (app df51ce1, regression=no, only=L02,L03, tests @ 7fbdf24)
RESULT paris_review11 pass=0 fail=2. L02 reproduced (second run): Administrator merges mx into the owner -> mx's token acts as THE OWNER, figures grant
accepted (grant row names the owner); sm2 merges my and mz (200); mz's User Permission now restricts the owner. sm2's own OAuth client: authorize
answered "Invalid client_id" (sm2's token path not obtained; not needed: sm2 can merge any user into the owner).
L03 Role Profile (first run where the owner really carried two profiles, role_profile_name = RP1): sm2 editing RP1 refused [OWNER_ACCOUNT]; sm2
editing RP2 accepted (200); owner's roles unchanged at once; after the owner's next own save (language) his roles are
['Accounts Manager', 'System Manager', 'Website Manager'] (Accounts Manager added by sm2). To be confirmed by the final run.

### FINAL run 46339115120 (app df51ce18b6311853b2b64bac399c98e9a179c856, regression=yes, tests @ 245bc36)
erpnext 13/0; paris_audit 145/0/9; review2 16/0; review3 11/0; review3rt 4/0; review4 3/0; review5 10/0; review6 3/0; review7 5/0; review8 15/0;
review9 15/0/1; review10 13/1 (D01 = R10-4 only, out of scope); RESULT paris_review11 pass=4 fail=6 not_tested=0 blocked=0.
Static job 141586304443 (concluded success): CHECK paris_review11 TI1_static_fail_fails_the_step=FAIL (FAIL lines 1, step exit code 0).
Every FAIL below is reproduced in at least two runs (L01/M01/T01/T02: 46332651985, 46334372077, 46339115120; L02: 46334372077, 46337370972,
46339115120; L03 role-profile part: 46337370972, 46339115120).

## CC6a_failure_next_to_success (paris-erp run 46328264236): test defect, not a concurrency defect
In the failing run both requests ended with their business outcome: the bad closing was refused with the validation message ("expected amount 820.0
does not match the server's 720.0"), the good closing was submitted with exactly 1 JE, all_je_delta 1 - a deadlock would have made one of them fail with
MariaDB 1213 instead. No "Deadlock" / 1213 / 1205 text appears anywhere else in the job log (server-errors step included). has_deadlock() looks for
the substrings "1213" and "1205" in str(out), and out holds the WHOLE good closing document (timestamps with microseconds, amounts) and 500 characters
of the bad request's traceback: any of those digits can contain 1213 / 1205. Fix: match the error type (frappe.QueryDeadlockError / "Deadlock found"),
not bare numbers, and only in the failed request's error text.

## Findings (ranked)
1. CRITICAL (R10-1/R10-3) L01 email login link: a non-owner System Manager signs in AS the owner. sm2 POST /api/resource/Email Account (outgoing,
   no_smtp_authentication, unreachable server: saved without a connection test), PUT System Settings login_with_email_link=1 (accepted, no PARIS row);
   guest POST frappe.www.login.send_login_link {email: owner}; sm2 GET /api/resource/Email Queue (message like %login_via_key%) -> key; guest GET
   /api/method/frappe.www.login.login_via_key?key=K -> 302, session user = the owner (not an impersonation); POST PARIS Figures Grant accepted, the grant
   row names the owner. No User document is saved, so owner_guard never runs.
   Same family: guest reset_password(owner) -> sm2 reads /update-password?key=K in Email Queue -> guest update_password(key) answers 403 [OWNER_ACCOUNT]
   yet the new password IS committed (frappe.utils.password.update_password -> clear_sessions -> delete_session commits before reset_user_data saves the
   User), sign-in with the new password works. The refusal is logged but ineffective.
2. CRITICAL (R10-3) L02 merge-rename into the owner: owner_guard.before_rename checks only the OLD name. Administrator inserts an OAuth Bearer Token for
   a throw-away user mx (allowed), POST frappe.client.rename_doc {doctype: User, old_name: mx, new_name: <owner>, merge: 1} -> 200; Frappe rewrites every
   Link to mx by SQL, so the token now belongs to the owner: Authorization: Bearer acts as the owner, figures grant accepted. sm2 can merge any user into
   the owner too (200 x2), carrying over that user's User Permissions (a Company restriction now on the owner) and tokens/codes.
3. HIGH (R10-2) M01 the same whitelisted function under another module name: every name-keyed rule (before_request) and every
   override_whitelisted_methods wrapper is skipped. 12 aliases in frappe 16.60.2 / erpnext 16.60.0 (AST scan). Measured, canonical refused in the same
   run: Administrator -> Sales Invoice count (frappe.core.doctype.data_import.data_import.get_count), Version count, full Sales Register
   (frappe.utils.print_format.run), Company open counts (frappe.tests.test_dashboard_connections.get_open_count), monthly sales graph
   (frappe.tests.test_goal...); sm2 and Administrator -> Company print with transactions_annual_history (frappe.tests.test_printview.get_html_and_style);
   blind cashier with an open shift -> CSV export of his invoices with paid amounts and the totals row (frappe.tests.test_reportview.export_query).
4. HIGH (R10-5 / D-036) T01 Jinja frappe.db.sql: sm2 (System Manager only) and Administrator create an Email Template / Print Format / Letter Head whose
   text is {{ frappe.db.sql("select count(*), sum(paid_amount) from `tabSales Invoice` where docstatus = 1") }} and get the company count and paid
   total rendered back: get_email_template, /printview of a ToDo with that format, render_letterhead_for_print -> ((134, 30499.0),) = the books.
5. MEDIUM (R10-1) L03 Role Profile cascade with two profiles: validate_role_profile compares only role_profile_name (= the FIRST profile). The owner
   carries RP1 + RP2; sm2 editing RP1 is refused, editing RP2 (add Accounts Manager) is accepted; the owner's roles change at his next own save
   (['Accounts Manager', 'System Manager', 'Website Manager']). The background cascade itself is refused (no row written in a job).
6. MEDIUM (R10-5 / R10-8) T02 Stock reports: Administrator runs Stock Ledger (1781 rows, every sale's movement company-wide) through query_report.run
   and through a REST Prepared Report + download_attachment, while counts over Stock Ledger Entry are refused to him. _report_blocked covers only
   Accounts / Selling modules and MONEY_DOCTYPES, not VOLUME_DOCTYPES.
7. TEST INTEGRITY TI-1 (not fixed): audit_static.py ends with sys.exit(0) and the step ends with `grep ... || true`; a static CHECK FAIL never fails
   the job (proved in CI, see the final run). Other suites exit 1 on a FAIL (common.Report.finish, aggregate_scan_check.py, workflow CHECK lines).
8. TEST (low) the R10_02 print assertion removed in e243346 is not covered by R10_05 (different route); it is covered by review 10 X01 (passing).
9. TEST (low) CC6a: false deadlock detection (above).

Recorded, not asserted: sm2 changes the global sign-in settings that govern the owner's login (bypass_2fa_for_retricted_ip_users, enable_password_policy,
login_with_email_link, allow_login_using_mobile_number): accepted, no PARIS row. Administrator SUM(actual_qty) of Bin answered.
Passed: M02 (upload_file method= dispatch fails with TypeError), M03 (JSON / query / duplicated / spaced / list / multipart cmd), V01 (one sale grows only
doctypes already in VOLUME_DOCTYPES), G01 (branch manager: other branch's customer billing / overview / with_childnames), L03 child rows (Has Role,
User Social Login, User Email, User Role Profile), delete of the owner, OAuth Authorization Code for the owner: refused. Regression review2..10 green
except review10 D01 (R10-4, out of scope).
Not tested: LDAP / Social Login Key mapping onto the owner (external provider needed; first social login saves the owner's User -> refused by code
reading, unless the owner already has a row for that provider); OAuth Client redirect change for a client the owner uses (needs the owner to
authorise); sm2's own authorization-code token (authorize answered Invalid client_id; Administrator path proved the merge); weasyprint.download_pdf
(Chromium does not start in CI); System Console / Server Script (sm2 has no Server Script permission: 403); socket.io routes.
Verdict for this round's scope (excluding R10-4): NOT READY.
