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

### Run 46357524232 (app 6747976, regression=no, tests @ b89294f)
erpnext 13/0; paris_audit 148/0/9; review9 15/0/1; review10 13/1 (D01 = R10-4, out of scope); review11 7/3 (L01 = R11-1, T01 = R11-4, T02 = R11-6, out of
scope); developer alias scan: NONE (1079 aliases of whitelisted functions, 36 of guarded ones, 837 in test modules).
RESULT paris_review12 pass=3 fail=5 not_tested=1 blocked=1. Static job 141644989034: CHECK paris_review12 TI1_static_fail_fails_the_step=PASS (the
developer's 6747976 static step on a planted copy exits 1, unplanted exits 0). The developer's own TI-1 self-test failed in THIS branch's static job only
because the branch still carried df51ce1's audit_static.py (sys.exit(0)): test-environment defect of this branch, fixed by syncing apps/ and tests/
to 6747976 (the integration job always used 6747976).
Findings of this run (to be confirmed by a rerun):
- M02 trailing path segment: Administrator POST /api/method/frappe.client.get_count/x {doctype: Sales Invoice} -> 200 {"message":129} (canonical 403
  COMPANY_FIGURES); same on /api/v1/method/; data_import alias /x -> Version 450 (Administrator and sm2); frappe.desk.query_report.run/x -> full
  Sales Register; frappe.utils.goal.get_monthly_goal_graph_data/x -> answered; Administrator impersonate/x of the owner -> 200 (canonical 403
  OWNER_ACCOUNT), the session acts as the owner (impersonated: grant OWNER_ONLY, count refused). M04: sm2 with API-key token auth, alias/x -> 451.
- M01 mapper dispatch: Administrator map_docs(method=frappe.client.get_value, source_names=["Sales Invoice"], target_doc=[{"SUM":"paid_amount"}],
  args={"docstatus":1}) -> {"s": 24273.0} = the company's paid total (canonical 403 COMPANY_FIGURES); the blind cashier pc (open shift) -> {"s": 440.0}
  = his two sales (canonical 403 BLIND_COUNT), also via cmd on /. get_count through the mapper fails with a TypeError (no leak).
- P01: sm2 disables a role the owner holds (200; the owner's Has Role row is deleted at once), merges a role the owner holds into Accounts Manager
  (200; the owner holds Accounts Manager at once), edits the owner's Module Profile (200), makes Role Profile renamable with a Property Setter (200)
  and merges the owner's second profile into his own RPX (200; the owner's profiles now RP1 + RPX); at the owner's next own save his roles are
  ['Accounts Manager', 'System Manager', role B] and his blocked modules ['Accounts', 'Website']. Editing either profile directly: 403 OWNER_ACCOUNT.
- N02: sm2 frappe.client.rename_doc(User, old_name=<owner id in UPPER CASE>, new_name=X) -> 200, the owner's record is renamed to X (MariaDB matches the
  name case-insensitively, owner_guard compares exactly); the designation still names the old id; the person signs in as X and is no longer the owner
  (grant OWNER_ONLY). Same with a trailing space. Merge of the owner (upper case) into mx: refused at the delete (on_trash). Desk dialog
  (update_document_title) with the upper-case id: refused (it passes doc.name).
- N01: every merge/rename route into the owner refused (403 OWNER_ACCOUNT); case / space variants of the NEW name fail in Frappe itself; links
  re-pointed at the owner (OAuth token, User Permission, Contact; set_value, bulk_update, list bulk edit; upper-case id) refused. Employee (sm2 has no
  Employee permission) and Personal Data Deletion Request (no outgoing mail account: 501) were refused by Frappe, not reached: redone in the next run.
- M03: frappe.handler.run_doc_method answered a bare PermissionError (not reached); next run adds run_doc_method/x.
- C01: real lock wait timeout (REST 500 QueryTimeoutError 1205) detected; controls not detected; the deadlock was not provoked (timing), redone.
- S01 runtime scan: did not finish (pkgutil.walk_packages propagates non-ImportError exceptions): test defect, fixed.

### Run 46359573000 (app 6747976, regression=yes, tests @ a138df0) = rerun of every finding
erpnext 13/0; paris_audit 148/0/9; review2 16/0; review3 11/0; review3rt 4/0; review4 3/0; review5 10/0; review6 3/0; review7 5/0; review8 15/0;
review9 15/0/1; review10 13/1 (D01 = R10-4, out of scope); review11 7/3 (L01 = R11-1, T01 = R11-4, T02 = R11-6, out of scope; L02, L03, M01, M02, M03,
V01, G01 PASS = R11-2 / R11-3 / R11-5 fixed for the reviewer's own review 11 cases). Developer alias scan: NONE (1079 / 36 / 837).
RESULT paris_review12 pass=3 fail=5 not_tested=1 blocked=1. Reproduced (second run): M01 (Administrator 31599.0 = company paid total; pc 440.0 = his
shift's sales, also via cmd on /), M02 (Administrator count 157, Version 572, Sales Register, goal graph; sm2 Version 572; Administrator impersonate/x),
M04 (sm2 API key, alias/x: 573), N02 (owner renamed by upper-case id and by trailing space; designation left on the dead id; renamed person: grant
OWNER_ONLY), P01 (role disable, role merge, Module Profile edit, Role Profile merge after a Property Setter: all 200).
N01 now reaches the app: Administrator Employee with user_id = owner -> 403 OWNER_ACCOUNT (change of roles); sm2 Personal Data Deletion Request for
the owner, Pending Approval, trigger_data_deletion -> 403 OWNER_ACCOUNT (change of enabled). M03: run_doc_method/x, v1 run_doc_method/x,
frappe.handler.run_doc_method -> 403 (Frappe's own PermissionError, set_advances not run). C01: lock wait timeout detected; deadlock not provoked
in 3 attempts (the REST save never overlapped the database session's lock window); classification otherwise verified.
S01: RuntimeError "object is not bound" (a LocalProxy in a module namespace) - test defect, fixed.

### FINAL run 46363321017 (app 67479761ba013a03274163958f3178bfc1cef944, regression=yes, tests @ 9a8415b)
erpnext 13/0; paris_audit 148/0/9; review2 16/0; review3 11/0; review3rt 4/0; review4 3/0; review5 10/0; review6 3/0; review7 5/0; review8 15/0;
review9 15/0/1; review10 13/1 (D01 = R10-4, out of scope); review11 7/3 (L01, T01, T02 = R11-1, R11-4, R11-6, out of scope).
RESULT paris_review12 pass=3 fail=6 not_tested=1 blocked=0. Static job: developer TI-1 self-test PASS; review12 TI1 proof PASS.
Third reproduction of M01, M02, M04, N02, P01 (runs 46357524232, 46359573000, 46363321017).
S01 runtime scan (finished): 3160 modules, 0 import errors, 1618 whitelisted functions, 236 non-test aliases of whitelisted functions (developer
AST: 1079 incl. 837 in test modules = 242 non-test), 61 of 66 guarded names resolve, 4 non-test aliases of guarded functions (data_import.get_count,
print_format.run, request_for_quotation.download_pdf, payment_entry.get_default_bank_cash_account): canonical_method resolves all 4 (unguarded []),
no __wrapped__ wrapper of a guarded function. The "copies" list is a TEST DEFECT of this scan (frappe.www.printview.get_rendered_raw_commands is a
decorated wrapper whose bytecode every similarly decorated function shares): not a finding. Developer's alias claim: verified.

## Findings (ranked)
1. CRITICAL (R11-2 / R9-2) N02 rename of the owner by a case variant of his id. sm2 (System Manager, not owner) POST frappe.client.rename_doc
   {doctype: User, old_name: <OWNER ID IN UPPER CASE>, new_name: X, merge: 0} -> 200; the owner's record is renamed to X (owner_guard.protected compares
   the typed old name exactly; MariaDB finds and renames the record case-insensitively). PARIS Settings.owner_account still names the old id (singles
   are rewritten only on an exact match), so nobody is the owner any more; the person signs in as X and is refused owner actions (grant OWNER_ONLY);
   recovery needs the bench console. Same with a trailing space. The desk dialog (update_document_title) is refused (it passes doc.name); a merge of the
   owner into mx is refused at the delete. Fix direction: compare protected ids case- and space-insensitively / resolve the record's real name first.
2. CRITICAL (R10-2 / R11-3, blind count and D-036) M01 mapper dispatch. frappe.model.mapper.map_docs(method="frappe.client.get_value",
   source_names='["Sales Invoice"]', target_doc='[{"SUM":"paid_amount","as":"s"}]', args='{"pos_profile": P, "docstatus": 1}'): the blind cashier with an
   open shift gets 440.0 = his shift's sales (canonical 403 BLIND_COUNT), also as cmd on /; Administrator gets 31599.0 = company paid total (canonical
   403 COMPANY_FIGURES). PARIS sees cmd map_docs and no field spec (it is in target_doc). make_mapped_doc is the one-argument variant.
3. HIGH (R11-3, D-036) M02/M04 trailing path segment. Frappe runs /api/method/<m>/<anything> as <m> (v1 split("/")[0]); raw_method_of keeps
   "<m>/<anything>". Administrator: frappe.client.get_count/x Sales Invoice 157, data_import alias/x Version 572, frappe.desk.query_report.run/x full
   Sales Register, frappe.utils.goal.get_monthly_goal_graph_data/x answered (canonical: 403 COMPANY_FIGURES); same on /api/v1/method/; sm2 alias/x
   Version 572, also with API-key token auth (573). Administrator frappe.core.doctype.user.user.impersonate/x of the owner -> 200 (canonical 403
   OWNER_ACCOUNT); the impersonated session is not treated as the owner (grant refused, count refused): MEDIUM part. Wrapped methods (overrides) stay
   guarded for branch staff (pc refused).
4. MEDIUM (R11-5 / R10-1) P01 the owner's roles / profiles changed without editing the profile he carries: sm2 disables a role the owner holds (200,
   his Has Role row deleted at once), merges a role the owner holds into Accounts Manager (200, held at once), edits the owner's Module Profile (200),
   adds a Property Setter allow_rename on Role Profile (200) and merges the owner's profile into his own (200; the owner's User Role Profile row now
   names sm2's profile). After the owner's next own save: roles ['Accounts Manager', 'System Manager', role B], blocked modules ['Accounts', 'Website'].
5. TEST (low) this branch's static job carried df51ce1's audit_static.py in run 1 (fixed); S01 copy detector false positives; C01 could not provoke a
   real deadlock (lock wait timeout path verified on a real 500 QueryTimeoutError).
Passed: N01 (every merge/rename INTO the owner on rename_doc, update_document_title with and without enqueue, Administrator and sm2; case/space new
names; set_value / bulk_update / list bulk edit of OAuth Bearer Token, User Permission, Contact onto the owner or his upper-case id; Employee with
user_id = owner; Personal Data Deletion Request trigger), M03 (run_doc_method by full path / trailing segment: Frappe refuses), M04 cold-start / token /
cmd alias rows, C01 classifier, TI-1 proof, R11_02 dropped row = wrong expectation, review files byte-identical.
Out of scope status: R10-4 (review10 D01) FAIL, R11-1 (review11 L01) FAIL, R11-4 (T01) FAIL, R11-6 (T02) FAIL - unchanged, as expected.
Verdict for this round's scope: NOT READY.
