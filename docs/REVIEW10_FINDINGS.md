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
