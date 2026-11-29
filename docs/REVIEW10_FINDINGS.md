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
