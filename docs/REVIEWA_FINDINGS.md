# Independent review A (D-047) — running notes

Target: paris-audit @ 02df3110a9e4f36bc7822c71179adf724192485f (WP0–WP3b + R13 round). Base: 376056b (R13 round), dde49d9 (review 13 target).
Developer runs on 02df311: audit 46645903256 (integration job 142636954356), paris-erp 46645907951, pos-api 46645912070, pos-ui 46645916352.
Reviewer branch: paris-reviewA (from paris-review13 @ 5bd4530). apps/, tests/, scripts/, data/ are byte-identical to 02df311; added:
tests/paris/reviewA_attacks.py and a review A step in .github/workflows/paris-audit.yml (inputs regression=yes|no, only=<ids>, app_commit).

## Test-change audit (owner condition 1): git diff dde49d9..02df311 -- tests/ .github/
| File / change | Verdict | Evidence |
|---|---|---|
| review3 R02: the Role Profile fixture is made by the TEST owner (was Administrator); the assignment attack stays Administrator's | PASS | with an owner designated Administrator is not the owner (D-033), so the fixture itself would be refused before the attack; the attack step and its expectation are unchanged |
| review9 new_user / B01: users and Role Profiles of the fixtures made by OWN; the sm2 / Administrator attack loop unchanged | PASS | fixture routing only; B01 assertions unchanged |
| review9 G04: old "rename goes through, never-granted cashier sees nothing" -> new "nothing renamed, granted gk still sees his figures" | PASS (policy) | D-046: renaming a User is the owner's alone (AC-USER before_rename). The attack (sm2 renames the granted user, then another user to the old id) is still sent; the new keys assert that nothing was renamed. The grant-follows-the-person behaviour after a rename is still asserted in audit_pos D36_04 with the owner doing the renames |
| review9 G06 | PASS | not changed in dde49d9..02df311 (no hunk) |
| review10 O01: Role Profile fixture by the owner; generate_keys on the owner: OWNER_ACCOUNT -> ACCESS_OWNER_ONLY | PASS | still refused; only the refusal code changes (method rule answers first) |
| review10 A01: keys for pc and for sm2 made by the owner | PASS (policy) | generate_keys is owner-only (D-046); every attack made WITH the keys is unchanged; wp3 M_* asserts that sm2 / Administrator cannot make keys |
| review10 D02: "create a user" ACCEPTED -> refused | PASS (policy) | stricter, D-046 |
| review10 G01: like review9 G04 | PASS (policy) | as G04 |
| review11 L03: Role Profile fixtures by the owner | PASS | fixture routing |
| review11 L01 -> NOT TESTED | verified by review A L01 (see runs) | |
| review12 P01 / M04: fixtures (roles, profiles, keys) by the owner | PASS | the P01 attacks by sm2 are unchanged and now PASS |
| review12_alias_scan.py | PASS | identical to the review-13 fix (blob d5641f9) |
| review13 cleanup fallback (f5c9084) | PASS | cleanup only (the old call passed JSON `null` to bench --args); no assertion touched |
| audit_pos G12 / I02 / I09: OWN -> owner_now() (Administrator before R8_00, the TEST owner after) | PASS | before the designation Administrator IS the owner (D-033); with enforce on, OWN (a non-designated System Manager) would be refused by ACCESS_OWNER_ONLY and the combination rule would no longer be what is tested. Expectations unchanged ("denied") |
| audit_pos R8_10: the logged_at moved back by SQL is put back after the digest check | PASS | the digest assertion runs before the restore; the restore keeps the chain clean for later suites |
| audit_pos D36_03: Administrator impersonation now expected ACCESS_OWNER_ONLY; the original case (row names the real actor) re-run with the designation cleared | PASS (policy) | impersonation is owner-only and Frappe lets only Administrator impersonate; the real-actor assertion is kept |
| audit_pos D36_04: sm2 renames now expected ACCESS_OWNER_ONLY + "sm2 renamed nothing"; the owner then performs the renames | PASS (policy) | stricter on sm2; the grant-follows-the-person assertions kept |
| audit_pos insert / call / put / _token_session fixture routing (OWNER_ROUTE) | PASS | fixtures only; attack sessions unchanged |
| stepup_auto.py (installed by tests/common.py for every suite) | PASS | acts only on a 403 carrying [STEP_UP_REQUIRED] for a session that logged in with /api/method/login (copied cookies never qualify); review A E02c: sm2, Administrator and the accountant never receive [STEP_UP_REQUIRED] on 5 security actions and their verify with the owner's VALID code is refused (ACCESS_OWNER_ONLY). Side effect noted: it reads the secret with get_otpsecret_for_, which CREATES one if the owner has none (only used once a step-up was asked, i.e. a secret exists) |
| wp3 O03 / O08: step-up refusal rows excluded | PASS | only rows whose details say "step-up required"; only the owner can produce them (E02c) |
| workflow: wp1 / wp2 / wp2b run in audit, the rest in enforce | PASS with note | those suites assert audit-only behaviour (would_refuse rows); enforcement is asserted by wp3 / wp3b and review A. Note: no suite re-runs WP2's "every route writes one decision" with enforce on |
| audit_static.py: the exact-comparison check replaced by a data-flow version (R13-2) | PASS | the U05 planted-shape step still runs and passes |
| paris-erp / pos-api / pos-ui workflows: admin_login_ips + enforce | PASS | stricter |

## Runs
### Run 46662473943 (app 02df311, regression=no, tests @ 2f28372) — integration job 142695474217
RESULT paris_reviewA pass=11 fail=11 not_tested=1 blocked=1. Test defects found and fixed in f0b6003: A02 delete_items answers 200 with its failures inside
(judged by the row: row and seal intact); B05 judged all attempts together (now per attempt, settings put back after each); B07b no key (owner's generate_keys
for Administrator is refused: planted from the bench instead, the pre-WP3 key case); L01 redis GET output is binary (UnicodeDecodeError).

### Run 46666293177 (app 02df311, regression=no, tests @ 4d8afde) — integration job 142709027879 (the rerun of every FAIL)
RESULT paris_reviewA pass=14 fail=12 not_tested=1 blocked=0. Every FAIL of the first run reproduced (A01, B01, B02, B03, B04, B05, B06a, B06b, B09, E01);
new: B07b FAIL (planted key on Administrator works from outside admin_login_ips, also writes), B08 FAIL (acc shares a Purchase Invoice read-only, victim
reads it, no AC-DOCSHARE row). PASS: A02, A02b, A03 (wp3b I03 verified), A04 (wp3 N01 + data layer alone verified), B01b, B07a, B11, E02a/b/c, L01
(review11 L01 verified end to end with a positive control), F01, Z01. B10 NOT TESTED (no POS Profile without the earlier suites).

### FINAL run 46669461551 (app 02df311 = branch content, regression=yes, tests @ 6628aa6) — static job 142720383802, integration job 142720384136
Every earlier suite as the developer ran them, then review A. RESULT lines: erpnext 13/0; step0 11/0; paris_audit 153/0/9; review2 16/0; review3 11/0;
review3rt 4/0; review4 3/0; review5 10/0; review6 3/0; review7 5/0; review8 15/0; review9 15/0/1; review10 14/0; review11 7/2/1 (T01, T02: known open);
review12 9/0/1; review13 6/1 (X01: known open); alias scan NONE; d041 7/0/1; wp1 14/0/1; wp2 13/0/1; wp2b 9/0; wp3 39/0/2; wp3b 47/0/2;
RESULT paris_reviewA pass=14 fail=13 not_tested=0 blocked=0; scheduled digest PASS; uninstall PASS. Static: ruff, unit, static checks, TI-1, U05 PASS.
Same results as the developer's run 46645903256 for every developer / earlier-reviewer suite. Cashier / sale / screen workflows on this branch (= 02df311):
paris-erp 46669467297 (erpnext 13/0, 31/0/3, paris 22/0/1, paris_cc 9/0, 2/0, 3/0), paris-pos-api 46669473055 job 142720427684 (paris_pos 55/0),
paris-pos-ui 46669478325 job 142720448230 (paris_pos_ui 26/0).

### Run 46686540320 (only=B10,B08, regression=no, tests @ 8730ebe) — integration job 142781963865 (rerun of B10)
RESULT paris_reviewA pass=1 fail=2. B10 reproduced on a POS Profile Administrator made ("RA BR 181109"): sm2's direct User Permission 403 ACCESS_OWNER_ONLY;
sm2 lists the cashier on the profile (200) and the branch sync makes 4 User Permission rows for him. B08 reproduced (third time).

## Findings (ranked; app defects unless marked)
1. CRITICAL B02 — a Property Setter switches the whole guard off. sm2 (non-owner System Manager) POSTs one Property Setter on PARIS Settings.access_guard_mode
   (fieldtype Int / Check / Float, or fieldname): access_control.mode() (access_control.py:76-81) compares frappe.db.get_single_value(...) == "enforce";
   get_single_value casts the stored text by the field's customisable fieldtype (0) or throws when the field is gone, and mode() answers "audit" for anything
   else. Measured: mode() -> audit, sm2 then gives the victim Accounts Manager (200, roles changed). No access_mode_change row, no reason, no step-up: the
   D-047 (6) conditions for lowering are skipped. Property Setter is audit-only (registry _CUSTOMISATION, not in ENFORCED). Runs 46662473943, 46666293177,
   46669461551 (all four variants each time).
2. CRITICAL B04 — the guard fails open on its own exception. guard() (access_control.py:359-369) logs any exception and lets the save go on. sm2 adds a virtual
   Custom Field (is_virtual=1) to Has Role; owner_guard.changed_parts then selects that column (no such column) for every User delta, the guard raises,
   and every enforced User change by sm2 goes through: roles + Accounts Manager (200), enabled=0 (200). No PARIS row at all, only two Error Log rows
   ("PARIS access guard failed"), which a System Manager may delete. Same three runs.
3. CRITICAL B03 — a Property Setter removes the owner designation. owner.owner_account() (owner.py:21-25) returns None when meta has no owner_account
   field or when get_single_value casts it to 0; D-033 then makes Administrator the owner, and stepup.needed() asks no code while no owner is designated.
   Planted by sm2 or by Administrator (fieldtype Int, fieldname): owner_account() -> None, is_owner(Administrator) -> true, Administrator gives the victim
   Accounts Manager (200). Same three runs.
4. CRITICAL B05 — Administrator wipes PARIS Settings. DELETE /api/resource/PARIS Settings/PARIS Settings, frappe.client.delete and delete_items as Administrator:
   200 and `tabSingles` rows for PARIS Settings 18 -> 0 (frappe.delete_doc on a Single deletes every value): owner -> none (Administrator is the owner), mode ->
   audit, every limit and setup flag gone; no PARIS row. sm2: 403 (no delete permission). Runs 46666293177, 46669461551 (first run: same, judged together).
5. HIGH B01 — the step-up is bypassed by any background job of an owner session. decide() / require_owner() allow `_owner_job()` (access_control.py:132-134,
   323, 499): auth_method "job" and session user = owner, with no step-up. A copy of the owner's cookie that never entered a code (another client, the OWN-SU-04
   thief) calls frappe.desk.doctype.bulk_update.bulk_update.submit_cancel_or_update_docs with 20 copies of the victim's name: Frappe enqueues it as the session
   user; the job disables the victim and adds Accounts Manager; row: access_change by the owner, auth_method job, "AC-USER: update by owner-job". The same call
   with 2 names (no job) is answered [STEP_UP_REQUIRED] and changes nothing. Any whitelisted method that enqueues as the session user is the same route
   (delete_items > 10 items, Role / Module Profile cascades, ...). Not affected: lowering the mode and moving the designation (limits require _owner_himself:
   B11 PASS). Three runs.
6. HIGH B09 — a non-owner's Client Script acts as the owner. sm2 saves a Client Script on the ToDo form (200, audit-only until WP6). The owner signs in in a real
   browser (Chromium, CI), enters his code for his own work, opens a new ToDo: the script calls frappe.client.set_value(User, victim, enabled, 0) with his cookie,
   address and client string; the victim is disabled; the row names the OWNER (access_change, cookie). Combined with finding 5 the script needs no code at all.
   Three runs. (Class deferred to WP6 by the plan; it defeats WP3 / WP3b today.)
7. HIGH B06a — Administrator mints an OAuth Bearer Token for a sensitive non-owner account (an accountant) by REST insert (200; only an access_would_refuse row,
   AC-OAUTH-TOKEN is audit-only) and the token acts as that account (get_logged_user = the accountant). Equivalent to impersonate, which is owner-only. sm2
   cannot (no create permission). Three runs.
8. MEDIUM-HIGH B06b / B07b — OD-10 holds at sign-in only. With admin_login_ips set to an address range that excludes the runner, Administrator's password sign-in
   is refused (403), but his own bearer token (B06b) and an API key on Administrator (B07b, planted from the bench: a key from before WP3) act as Administrator
   from that address and write (POST ToDo 200). B06b three runs; B07b two runs (first run: the owner's generate_keys for Administrator is refused by Frappe/PARIS
   (403), so no key could be made by the web).
9. MEDIUM A01 — a non-owner erases the record of his own refused attempt. sm2 POST Role with a 191-character name: refused (403 ACCESS_OWNER_ONLY) but the deferred
   access_refused row cannot be inserted (reference_name is Data(140) and is not truncated in audit_log.log), flush_deferred rolls the whole batch back
   (audit_log.py:170-171): no row; one Error Log "deferred row not recorded". Control with a short name: row present. Three runs.
10. MEDIUM B08 — read-only shares of money records by a non-owner. The non-owner accountant shares a Purchase Invoice read-only with a Sales User: 200, not logged
   (D-045 item 4 narrowing), the user then reads it (200). Design C.2 lists "money and sales doctypes"; SENSITIVE_SHARE_DOCTYPES has 14 (Sales Invoice and
   Journal Entry are refused: control). Runs 46666293177, 46669461551, 46686540320.
11. MEDIUM B10 — User Permissions are made for a non-owner through the derived flow branch_sync. sm2's direct User Permission is refused (ACCESS_OWNER_ONLY), but sm2
   lists a cashier on a branch POS Profile (200; AC-POS-PROFILE-ACCESS is audit-only) and branch.sync_user_permissions (system_flow "branch_sync", allowed without
   a decision) makes 320 User Permission rows for him (4 on a fresh one-profile branch). The derived flow does not check that its cause was the owner's. Runs 46669461551, 46686540320.
12. LOW E01 — the wrong-code lock is not atomic: 24 parallel wrong codes from a stolen cookie, 7 / 8 / 8 judged (STEP_UP_BAD_CODE) before STEP_UP_LOCKED (lock is 5).
   Three runs.
13. INFO E02b — the documented limit WP3b-L1 confirmed: a copy of the stepped-up cookie with the same client string, from the same address, acts (200); another client
   string is asked for the code. The client string is attacker-chosen, so the binding is the address alone.

## NOT TESTED items
Verified now: review11 L01 / wp3b V01-V02 (review A L01: owner and accountant refused at send_login_link, no key in the cache, no link in the Email Queue;
ordinary user: key made, link queued, the link signs him in; planted owner key refused); wp3 N01 (review A A04: sm2's Data Import of a System Manager and of
"enabled=0" fails per row, rows written by the worker); wp3 N02 (data layer alone: A04 runs in a job, with no request, method or session layer, and refuses;
but finding 2 shows the data layer itself fails open); wp3b I03 (review A A03: Administrator makes PARIS Audit Log importable and imports a forged row and an
update: both refused by the controller, nothing changed); paris_audit D36_07c (a bearer token needs no consent flow: Administrator inserts one, B06).
Not verified: wp3b N01 (the desk dialog; B09 drove the desk but not the dialog); paris_audit C11b, D04, E07b, F05 x2, G11c, R8_01 x2 (cashier scope, outside
WP0-WP3b; reasons unchanged since earlier reviews); review9 F01, review12 C01 (unchanged); wp1 AU04.. (WP9); wp2 MIG02 (covered by wp3).

## Known open items (status only)
review11 T01 FAIL, T02 FAIL; review13 X01 FAIL (unchanged, WP6).

## Verdict
NOT READY for WP0-WP3b: findings 1-5 each defeat the enforcement or the step-up for a non-owner System Manager, Administrator or a cookie thief.
