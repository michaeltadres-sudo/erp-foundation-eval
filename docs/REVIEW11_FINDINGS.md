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
