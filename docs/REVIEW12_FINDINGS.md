# Independent review 12 — running notes

Target: paris-audit @ 67479761ba013a03274163958f3178bfc1cef944 (review 11 fixes R11-2 863e574, R11-3 72124b5, R11-5 ac0dd19, TI-1 92a576d, CC6a 4d3d638).
Reviewer branch: paris-review12 (from paris-review11 @ a9cd29b). Tests: tests/paris/review12_attacks.py and tests/paris/review12_alias_scan.py.
Workflow: paris-audit.yml on this branch = the developer's workflow of 6747976 plus a review 12 step and a TI-1 proof step; with app_commit the app
AND tests/paris/* come from that commit (only the two review12 files from this branch).
Out of scope (waiting for the owner's D-041 decisions, status only): R10-4 (review10 D01), R11-1 (review11 L01), R11-4 (T01), R11-6 (T02).

## Static checks (before any run)
- Test integrity, tests/ diff df51ce1..6747976: audit_pos.py +98 / -0 (R11_01..R11_03 added), audit_static.py 1 line (exit code), paris_concurrency.py
  (CC6a: DEADLOCK words and _error_texts), review11_attacks.py added. No pre-existing assertion of an earlier suite removed.
  Blobs: review11_attacks.py @ 6747976 (1a81401) == paris-review11 @ a9cd29b; review10 (08e47d8) == paris-review10; review9 (4c7ae69) == paris-review9;
  review2/4/5/6/7 and review3_runtime == paris-review2; review3 (db7baf7) and review8 (5fca715) unchanged since df51ce1.
- 564f4f1 dropped row of the developer's own R11_02 ("cashier: Sales Invoice count via data_import.get_count", want BLIND_COUNT): a WRONG
  EXPECTATION, not a weakening. frappe.client.get_count is not in BLOCKED_METHODS and docs/PARIS_POS_API.md lists it as "a count, open by design";
  the alias resolves to the canonical name, which is open, so the alias is open too. The alias rule for a cashier stays covered by the R11_02 row
  "cashier: report via print_format.run" and by review11 M01 (pc rows).
- 6747976 `time.sleep(25)` in R11_03: waits for the queued Role Profile job (update_all_users, queued at the profile's creation by Administrator) that
  locks the profile (DocumentLockedError 417). Without it sm2's edit was answered by the lock, not by PARIS; with it the edit reaches validate. It
  does not hide an app race: the profile edit is refused in validate whatever the timing (review 12 P01 also waits and asserts the PARIS refusal).
- TI-1, the four workflows at 6747976 (default shell `bash -e`, no pipefail): no `continue-on-error`, no `set +e`, no `shell:` override. Every
  python suite is either the step's only/last command or its exit code is kept (`rc=$?` ... `exit $rc`, `&& [ "$g" = 0 ]`). `|| true` only on
  informational commands (runner clean-up, playwright install, grep of SQL candidates, purge-jobs, server-error log, the aggregate scan's
  docker exec, whose output file is then parsed by aggregate_scan_check.py: an empty file fails that check). No python suite runs inside a
  pipeline. Report.finish exits 1 on any FAIL; every suite's runner turns an exception into a FAIL (BLOCKED / NOT TESTED do not fail a job: by design).
  NEGCTL (paris-erp feature-off): only /tmp/off.log of the feature-off run is relabelled; the step still asserts F_cash_shortage_booked=FAIL,
  linked=FAIL, K1.9_session_closed=PASS and exit != 0, and erpnext_pos.py crashing before its checks leaves the values empty (step fails). No
  real failure hidden.
- CC6a: _error_texts searches only failed (ok False) tuples; a deadlock reported inside a 200 response would not be seen (no such endpoint in the
  concurrency suite: closings fail with HTTP 5xx on a deadlock). Classifier checked locally on Frappe's QueryDeadlockError text: detected;
  timestamps/amounts with 1213 / 1205: not detected.

## Runs
(see below)
