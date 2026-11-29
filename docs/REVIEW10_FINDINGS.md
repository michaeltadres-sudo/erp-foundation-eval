# Independent review 10 — running notes

Target: paris-audit @ c3da39c75e0fa4c7038173cae3a3cdd4715d5812 (R9-1..R9-6, D-036, ARCH-1, ARCH-6). Reviewer branch: paris-review10 (from
paris-review9 @ 671c06f). Tests: tests/paris/review10_attacks.py. Workflow: paris-audit.yml on this branch = the developer's workflow of
c3da39c plus a review 10 step; with app_commit the app AND tests/paris/* come from that commit (only review10_attacks.py from this branch).

## Regression / test-weakening check (static, done before any run)
- tests/ diff dceb416..c3da39c: audit_pos.py +415 / -0 (no line removed), review9_attacks.py added. No other test file touched.
- review9_attacks.py at c3da39c is byte-identical to paris-review9 @ 671c06f.
- review2/4/5/6/7_attacks.py and review3_runtime.py at c3da39c are byte-identical to paris-review2 (reviewers' originals).
- review8_attacks.py: blob before 0ba2529 == paris-review2 (ef9829d); 0ba2529 is the only change (owner-authorised K03 / S02); unchanged since.
- review3_attacks.py: the developer's fixture edit accepted in review 9 (blob db7baf7, unchanged since 3df81d3).

## Code-reading leads (to be confirmed by runs)
1. cmd= on an /api/ path: frappe/app.py runs form_dict.cmd before routing /api/; blind.method_of() returns the PATH's method. Every rule that
   lives only in before_request (owner_guard.route, company_wide_guard / D-036, R9-6 export, print / Mode of Payment / doc-method rules) sees
   frappe.ping. (check X01)
2. owner_guard.PROTECTED_FIELDS lacks reset_password_key / last_reset_password_key_generated_on (permission level 1 = System Manager):
   write sha256(key), then guest update_password(key) -> owner password. (check O01)
3. Administrator holds every permission: an OAuth Bearer Token row for the owner = requests as the owner, not an impersonation. (O02)
4. owner_only_figures() exempts any System Manager who also holds an accounting role; a non-owner System Manager can give himself one. (D01)
5. download_template exports data whenever export_records != "blank_template"; PARIS refuses only non-empty data modes (None / "" pass). (P01)

## Runs
(see below)

### Run 46318754840 (app c3da39c, regression=no, tests @ 46cdaf3; D04 not yet in the file)
RESULT paris_review10 pass=5 fail=8 not_tested=0 blocked=0. PASS: A01 (ARCH-1 token / basic / bearer), A02 (ARCH-6 variants), S01, S02, G01.
FAIL (app): X01 (cmd on an /api path: Administrator impersonated the owner; blind cashier got the Sales Invoice export; Administrator got
company number card 26483.0 / count 118; Company open counts for sm2 and Administrator; reset_otp_secret reached), O01 (sm2 and Administrator
take the owner account through reset_password_key + guest update_password, then grant figures; no refusal row), O02 (Administrator mints a
bearer token for the owner and grants figures), D01 (sm3 gives himself Accounts User -> every company figure; sm2 makes / takes over
accountant and granted accounts), D03 (sm2: SUM of PARIS Gift Card balances 16270.0, Version count), G02 (branch manager: linked_with.get
hidden_count 2 + get_submitted_linked_docs names of the other branch's invoices), P01 (download_template with export_records omitted / ""
exports the cashier's invoice ids and amounts; get_html_and_style doc+name prints his shift opening).
Test defects fixed after this run: D02 expected sm2 to read Sales Invoices (ERPNext gives System Manager no such permission) and looked
only at total_monthly_sales (0.0 in CI) - the run log shows download_template exporting transactions_annual_history
{"1795910400.0": 3, "1795996800.0": 98} to sm2 and Administrator; G02 item counts were not separated by branch.

### Run 46320256053 (app c3da39c, regression=yes, tests @ 4fa7308) = rerun confirming every FAIL of 46318754840
paris_audit 139/0/9; review2 16/0; review3 11/0; review3rt 4/0; review4 3/0; review5 10/0; review6 3/0; review7 5/0; review8 15/0;
review9 15/0/1 (F01 not tested, as on the developer's run); RESULT paris_review10 pass=5 fail=9 not_tested=0 blocked=0.
Same FAILs as the first run (X01, O01, O02, D01, D03, G02 linked_with part, P01) plus D02 and D04 (new / fixed checks):
- D02: download_template(doctype=Company, export_records=all) gives sm2 AND Administrator the Company's transactions_annual_history
  {"1795910400.0": 3, "1795996800.0": 98} (company-wide transaction counts per day). Print routes: see the final run's evidence line.
- D04: Administrator gets the full Sales Register (invoices of both branches) by inserting a Prepared Report through REST + download_attachment,
  and through an Auto Email Report + download, while query_report.run / make_prepared_report refuse him. sm2: refused by ERPNext's report
  roles (Sales Register is not readable by System Manager alone); sm3 with a self-given Accounts User (D01) reads every report anyway.
- G02 item helpers: no leak once separated by branch (test-defect fix confirmed). The leaks are linked_with.get (hidden_count 2 of the other
  branch's invoices, 4 Payment Ledger Entries) and get_submitted_linked_docs (the other branch's invoice NAMES), for a BR4 branch manager.

### FINAL run 46322418929 (app c3da39c75e0fa4c7038173cae3a3cdd4715d5812, regression=yes, tests @ 1bfb53a)
RESULT erpnext 13/0; paris_audit 139/0/9; review2 16/0; review3 11/0; review3rt 4/0; review4 3/0; review5 10/0; review6 3/0; review7 5/0;
review8 15/0; review9 15/0/1; RESULT paris_review10 pass=5 fail=9 not_tested=0 blocked=0 (same 9 FAILs as 46320256053).
D02 print evidence: /printview and get_html_and_style of the Company render <pre class="value">{"1795910400.0": 3, "1795996800.0": 98}</pre>
(transactions_annual_history) to sm2 and Administrator.

## Findings (each reproduced in two runs on c3da39c: 46320256053 and 46322418929; X01/O01/O02/D01/D03/G02/P01 also in 46318754840)
1. CRITICAL (R9-2) O01: a non-owner System Manager (and Administrator) takes the owner account. PUT /api/resource/User/<owner>
   {"reset_password_key": sha256(K), "last_reset_password_key_generated_on": <future>} (or frappe.client.set_value) -> 200; then as a GUEST
   POST frappe.core.doctype.user.user.update_password {key: K, new_password: P} -> 200 and the session is the owner; sign-in with P works;
   the owner-only figures grant is accepted; the grant row names the owner; no control_change_refused row. Root cause: reset_password_key /
   last_reset_password_key_generated_on are not in owner_guard.PROTECTED_FIELDS (System Manager has permission level 1 write).
2. HIGH (R9-5 / R9-2 / D-036 / R9-6) X01: cmd= sent to an /api/ path. frappe/app.py runs form_dict.cmd before it routes /api/, but
   blind.method_of() returns the method named by the PATH. POST /api/method/frappe.ping with cmd=<m> runs <m> while every before_request-only
   rule checks frappe.ping. Measured: Administrator impersonates the owner (session = owner); reset_otp_secret(owner) reaches the method for
   sm2 and Administrator; Administrator gets the company number card (33986.0) and Sales Invoice count (146) also on /api/v2/method and by GET;
   Company open counts for sm2 and Administrator; the blind cashier downloads the Sales Invoice export (ids + paid amounts) and the print HTML
   of his shift; Mode of Payment list via cmd on /api/resource/Item. Wrapped methods (overrides.py) and query-level guards still hold.
3. HIGH (R9-2) O02: Administrator inserts an OAuth Bearer Token row for the owner (no consent, no password) -> Authorization: Bearer acts as the
   owner (not an impersonation: owner.is_owner() true) and the figures grant is accepted; the log names the owner. sm2 cannot insert one.
4. HIGH (D-036 design) D01: owner_only_figures() exempts a System Manager who also holds Accounts User / Accounts Manager. sm3 (System Manager
   only) PUTs Accounts User on his own User -> 200 (no PARIS log row) -> every company figure (SUM 29059.0 = books, count, number card,
   Company counts, Sales Register, v2 count). sm2 creates an accountant account or sets an existing accountant's password -> same; sm2 sets
   the password of the granted cashier gr and reads his branch total 20959.0 (D-034: a System Manager cannot use a grant).
5. MEDIUM (D-036) D02 + D04: Company transactions_annual_history (company-wide counts per day) to sm2 and Administrator through /printview,
   get_html_and_style and download_template(Company, export_records=all). Administrator reads the full Sales Register through a REST-inserted
   Prepared Report + download_attachment and through an Auto Email Report + download (query_report.run / make_prepared_report are refused).
6. MEDIUM (R9-4) G02: BR4 branch manager on a BR5 customer: frappe.desk.form.linked_with.get -> Sales Invoice hidden_count 2, Payment Ledger
   Entry hidden_count 4; linked_with.get_submitted_linked_docs -> the other branch's invoice NAMES (frappe.get_all, no permission filter).
7. LOW-MEDIUM (R9-6) P01: download_template with export_records omitted or "" exports Sales Invoice ids + paid amounts to the blind cashier with an
   open shift (Frappe exports data whenever export_records != "blank_template"; PARIS lets None / "" through). get_html_and_style(doc="POS
   Opening Entry", name=<his shift>) returns the print HTML on /api/method (the print rule reads form_dict.doctype, not doc);
   download_multi_pdf_async {doctype: [names]} accepted (201, task id; the generated file was not fetched).
8. LOW (D-036 scope) D03: sm2 reads SUM(balance) of PARIS Gift Card (25920.0) and COUNT of Version rows of Sales Invoices (153).

## Passed
A01 ARCH-1 (pc via token, Basic, OAuth bearer inserted by Administrator; sm2 with his own keys / bearer: every route refused; ?api_key is not
an auth method; a cookie + another user's token keeps the cookie user), A02 ARCH-6 (10 path variants x sm2 / Administrator / blind cashier),
S01 R9-1 other routes (cancel x3, PUT docstatus, rename, submitted closing via REST / client.insert, run_doc_method set_status, cmd on api
path, bulk_update, savedocs Update, removing himself from the profile, Administrator status / cancel: all refused, logged under the real
actor, still blind, still closes), S02 (developer scan NONE; independent DocField / Custom Field / Property Setter scan: nothing unaccounted;
a Property Setter shows up in the scan; pos_guard refuses the cashier's after-submit change anyway), G01 R9-3 (creation not writable by
REST, desk rename dialog drops the grant, the cashier renamed into the old id is blind, delete of a granted user refused; merge keeps a
legitimately re-granted id), regression review2..9 all green, D02 technical duties of sm2 (users, settings, doctypes, custom field) kept.
Not tested: Email Queue reset-link route (no outgoing account in CI; O01 is the same result without it); LDAP / social-login takeover
(needs an external provider); OAuth authorization-code consent flow (bearer rows inserted directly instead); Data Import update of a POS
Opening Entry status (covered by the developer's D36 tests, same document hook); the async multi-PDF's output file.
Verdict for this round's scope: NOT READY.
