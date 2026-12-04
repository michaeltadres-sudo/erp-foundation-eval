# PARIS independent review D: repair round A2 final (D-062 / D-063 re-test list)

Reviewer: independent (did not write the code under review; read-only on the app). Branch of this review: `paris-reviewD` (from `8ebd35c`; test files, one
branch-only workflow and this report; **no app code change**, proved by the first step of every run: `app_code_identical_to_8ebd35c=PASS`).

Scope: `paris-audit` from the rollback point `d4189bf` (`paris-rollback-repairA2`, verified `= d4189bf573de...` in CI) to `8ebd35c9dfec30eb6f1ff9966acc59600a092a5a` (77 commits).
Read: `docs/PARIS_MASTER_PLAN.md` on main (D-051, D-052, D-054..D-064), `docs/PARIS_REPAIR_ROUND_A2.md` (sections 9, 11-13) and `docs/PARIS_WP3_ROLLBACK.md` on paris-audit,
`docs/PARIS_REVIEW_B.md`, `docs/PARIS_REVIEW_C.md`, the PoC branches, the app code of the round, Frappe v16.60.2 sources where named.
Threat model (D-059): Administrator is trusted and held only by the owner; attacks that need Administrator or a server shell are residual risk and are not counted.
Everything counted below is reachable by a non-owner System Manager (sm2), a copied owner cookie, or the holder of a lost owner phone.

## Evidence

All logs read per job with `gh api repos/michaeltadres-sudo/erp-foundation-eval/actions/jobs/<id>/logs`; echoed source ignored; every `CHECK ...=FAIL` read.
Line numbers are raw lines of the named job log.

| Run | Job | Head | What |
|---|---|---|---|
| 47345315240 | 145083335581 | 5f41bbe (paris-reviewD) | run 1: all review D sections + drill checks |
| 47352471023 | 145108211355 | 39759e4 (paris-reviewD) | run 2: all sections again (harness fixes, see section 11) - **main evidence** |
| 47359242245 | 145131963781 | 509f051 (paris-reviewD) | run 3: targeted `cost,sched,race` with value-exact reads - **evidence for RD-1, RD-2, RD-5** + drill again |
| 47306459887 | 144950620073 | 8ebd35c (paris-audit, developer) | developer final run: every suite + A2 drill (read for the items I did not re-run) |
| 47306470132 / 47306475624 / 47306464761 | 144950654913 / 144950680426 / 144950639566 | 8ebd35c | developer pos-api 55/0, pos-ui 26/0, paris-erp pass |

Review D result (run 2, line 438): `RESULT paris_reviewD pass=22 fail=11`; run 3 (line 379): `pass=2 fail=3`. Drill: all PASS in runs 2 and 3.

## 1. Verdict: **NOT READY**

Two **High** findings are reachable by a non-owner System Manager without Administrator or a shell (section 7):

- **RD-1 (High):** `Scheduled Job Type` is audit-only. sm2 creates a job type whose `method` is any importable argument-less function; the scheduler runs it **as
  Administrator** in a job. Proved with `paris_erp.cost_guard.remove_cost_fields`: the six RA-15 permission-level setters went 6 -> 0 and the cashier then read
  `valuation_rate 110.0` and `last_purchase_rate 98.76` (the stored values). sm2 can also switch off the PARIS sealer, the daily digest and the authority-expiry job,
  and change the method of the PARIS seal job.
- **RD-2 (High):** the RA-15 protection itself is a set of Property Setters on unprotected doctypes; sm2 lifts it with one REST call (`PUT value 0` or `DELETE`),
  recorded only as `access_would_refuse` / `customisation_change`. The cashier then reads the purchase cost.

In addition, with the binding flag OFF (the shipped default, D-058) the D-062 re-test items 1 and 2 fail (RD-3): a stolen cookie with one phished code enrols a passkey
and acts; after a recovery or after the bench "device stolen" command, the holder of the lost phone (password + authenticator) re-enrols at once and acts. With the
flag ON every one of these attacks is refused. So even after RD-1 / RD-2 are fixed, READY needs either the flag ON (owner decision, D-058) or the recovery / revoke-all
paths marking "enrolment required" like the WebCrypto retirement does (a change to the recovery mechanism: Michael's approval, D-064 #7).

What holds under attack: revocation (one device, all devices, after recovery), the first-device window with the flag ON (enrolment code, single use, parallel
registrations, address list only an extra layer, expiry), passkey proofs (op-bound, single use, no transfer), NEW-A2-1 with the flag ON on four routes,
NEW-A2-2 with the flag ON in audit and enforce (Triggering User and Document Owner, including a run fired by sm2's update), the emergency switches have no web, job,
request or RQ path, the rename-grant-drop flow, the test-change audit, the backup / restore / rollback drill.

## 2. D-062 / D-063 re-test items

### 2.1 Full account recovery after device loss - **FAIL with the flag OFF; PASS with the flag ON except the alert (RD-4) and atomicity (RD-5)**

Scenario (run 2, `paris_ci_site` + 60 s delay, both flag states): the owner enrols a passkey (bench window + enrolment code), steps up, a copy of his cookie and
nonces exist; bench `set_second_person_secret`, `start`; takeover attempts during the delay; after the delay `complete`; then the "lost phone" (password + authenticator).

| Check | Result | Evidence |
|---|---|---|
| RD_R1 during the delay: sm2 cancel, stolen cookie (no code) cancel, sm2 REST edit of `not_before`, the owner's own passkey-signed REST edit and v2 PATCH, sm2 web / v2 complete: all refused; status Waiting; bench complete before the delay refused | **PASS** (flag OFF and ON) | job 145108211355 lines 360-361, 368-369 (refusals `ACCESS_OWNER_ONLY`, `STEP_UP_REQUIRED`, controller `[ACCESS_OWNER_ONLY]`, 403 not whitelisted) |
| RD_R3 after completion: status Completed, second completion refused, old session and stolen cookie dead, 0 active devices, old passkey refused on a new session, no step-up records / nonces / job proofs left in Redis | **PASS** both flags | lines 365 (OFF), 373 (ON) |
| RD_R3 the lost phone re-enrols after the recovery | **FAIL flag OFF** (register 200, role grant `ok`, victim got Accounts Manager); **PASS flag ON** (`FIRST_DEVICE_WINDOW`) | lines 364-365 / 372-373 |
| RD_R4 the bench "device stolen, cut it off now" command (`revoke_all_devices`), then the phone holder re-enrols | **FAIL flag OFF** (200, 1 device); **PASS flag ON** | lines 366-367 / 374-375 |
| RD_R2 the owner is told in his desk when a recovery starts | **FAIL** both flags (no notification; only an audit row read by the daily digest) | lines 362, 370 |
| RD_R5 two racing completions with the right code: one wins | **FAIL**: neither wins (`TimestampMismatchError` / `[RECOVERY] wrong or already used`), status stays Waiting, code destroyed, devices revoked, no `completed` row | job 145131963781 lines 372-375 (also runs 1 and 2) |
| Developer A2_R00..R11 (192-bit code, PBKDF2 600k, single use, 48 h unless `paris_ci_site`, wrong-code lock x5, cancel by owner only, R07 cancel/complete race, R08 everything revoked, R10 sealed rows) | PASS | job 144950620073 lines 2577-2598 |

Not tested: real off-box notification (no provider, D-002); a 48 h production delay (CI 60 s); `reset_totp=1` (Frappe's own re-enrolment flow).
New vulnerabilities: RD-3 (flag OFF), RD-4, RD-5.

### 2.2 First-device registration - **PASS with the flag ON; FAIL with the flag OFF (RD-3)**

| Check | Result | Evidence (job 145108211355) |
|---|---|---|
| RD_F1 flag OFF, no device: another-client copy of the owner cookie + one phished code registers a passkey and grants a role | **FAIL** (register 200, grant 200) | lines 348-349 |
| RD_F2 flag ON: no window -> copy+code `FIRST_DEVICE_WINDOW`, verify `DEVICE_REQUIRED`; sm2 cannot open a window through the web; in a window: copy+code without / with two guessed enrolment codes refused; sm2 with the right enrolment code refused; window closed after three failures; 0 devices | PASS | line 350 |
| RD_F3 six parallel registrations of the owner (right enrolment code): exactly one accepted, one device, window consumed, a further unsigned registration `DEVICE_PROOF_REQUIRED` | PASS | line 351 |
| RD_F4 no window while a device exists; window bound to another address refuses the right enrolment code (IP only an extra layer); an expired window refuses; after revoke-all verify `DEVICE_REQUIRED` | PASS | line 352 |
| RD_F5 every first-device enrolment is a desk notification to the owner | PASS | line 353 |
| Developer A2_F00..F08, A2_N01..N03, A2_K10 | PASS | job 144950620073 lines 2610-2625, 2642-2646, 2656 |

Unprotected period: none with the flag ON (before, during, after a window, after revoke-all, after recovery: F2, F4, R3/R4 flag ON). With the flag OFF the whole
time is an unprotected period for an owner without a passkey (code-only), and revoke-all / recovery return a passkey owner to it (RD-3).
Not tested: a real phone on a real network.

### 2.3 Revocation of devices and sessions - **PASS** (one limit)

| Check | Result | Evidence (job 145108211355) |
|---|---|---|
| RD_V1 P2 approved by P1; S1 stepped up with P1, S2 with P2; revoke P1 from S2: S1 and its copy signed out, S1's nonces gone, S2 still in; P1 refused on a new session (verify and role grant `DEVICE_PROOF_INVALID`); P2 still works | PASS | line 356 |
| RD_V2 revoke-all ends the session stepped up within the window; nothing acts afterwards (old session, P2 on a new session `DEVICE_PROOF_INVALID`, code only `DEVICE_REQUIRED` flag ON) | PASS | line 357 |
| Developer A2_K09, A2_F06 (stricter), A2_G03_G06 | PASS | job 144950620073 lines 2664, 2617, 2690 |

Limit (RD-7, Low): `end_what_keys_opened` ends only sessions whose step-up record is still alive (5 min). A session that stepped up earlier stays signed in
(it holds no power: every sensitive action needs a fresh assertion of an active passkey - proved in V2). Recovery ends all sessions.

### 2.4 Backup, restore and rollback - **PASS (genuine)**

| Check | Result | Evidence |
|---|---|---|
| purge-jobs empties the queues (workers paused, 4 jobs queued, `Purged 4 jobs`, 0 after) | PASS | job 145131963781 lines 390-392 (also 145108211355 lines 449-451) |
| backup of the A2 site restored into a second site: checksums over every row of the audit log, seals, Has Role, users, owner devices, PARIS Settings, cost setters, Custom DocPerm, GL Entry, recoveries all equal; audit chain verifies | PASS | 145108211355 lines 464-465; 145131963781 lines 405-406 |
| rollback to d4189bf on the same site: every container runs the d4189bf files; d4189bf step 0 suite 11/0; forward to 8ebd35c: every container, census `unclassified []`, A2 smoke 1/0 | PASS | 145108211355 lines 478-503; 145131963781 lines 419-444 |
| developer drill: backup on d4189bf before the A2 code, restore compared, rollback + d4189bf repair round A suite 76/0, pre-A2 backup restored over the site, step 0 11/0, forward + 50 checks | PASS | 144950620073 lines 362-369, 3694, 3817-3936 |

Notes: the developer's restore comparison is by row counts only and its `purge-jobs` output is discarded (`|| true`, `/dev/null`); both gaps are covered by my
content checksums and purge measurement. Backups are not encrypted and not `--with-files` (the plan said so); CI only.

### 2.5 Permission and cashier tests - **FAIL (RD-1, RD-2)**; everything else PASS on the developer's evidence

| Item | Result | Evidence |
|---|---|---|
| RD_C1 sm2 lifts the RA-15 permission level: `PUT Property Setter Item-valuation_rate-permlevel {"value": "0"}` -> 200, cashier reads `valuation_rate 110.0`; `DELETE` of the `last_purchase_rate` setter -> 202, cashier reads `98.76`; control: sm2's level-2 Custom DocPerm for PARIS Cashier refused | **FAIL** (RD-2) | job 145131963781 lines 351-357 |
| RD_S1 sm2's Scheduled Job Type runs `remove_cost_fields` as Administrator: setters 6 -> 0, cashier reads both costs | **FAIL** (RD-1) | job 145131963781 lines 361-369 |
| Cashier sale cost still correct (`RA15_cost_of_the_cashier_sale_is_still_computed_by_ERPNext`), poc_expect 225/0 | PASS | 144950620073 lines 3338-3339 |
| RA-15 / RC-2 cost census and methods (A2_I01, I03, I06, I07..I09) | PASS | 144950620073 lines 2560-2562, 2638-2640 |
| RA-14 7 days / renewal / expiry (A2_H10..H12), RA-14 non-owner (H01..H09), audit_pos C09 | PASS | 144950620073 lines 2556-2558, 492 |
| PERM-1 ids, capabilities, never-list (A2_F01..F06) | PASS | 144950620073 lines 2546-2549 |
| NF-3 / RC-1: Translation owner-only, JSON-quoted HTML cleaned, every CODE_INERT doctype in a real browser, Data Import (A2_X01..X04) | PASS (developer; not re-run by me in a browser) | 144950620073 lines 2627-2635 |
| The four workflows: pos-api 55/0, pos-ui 26/0, paris-erp pass, paris-audit (all suites; only the expected FAILs) | PASS (developer runs on 8ebd35c; not re-run by me) | jobs 144950654913, 144950680426, 144950639566, 144950620073 |

### 2.6 Emergency bench switches - **no non-shell path found; design gaps against OD-A2-6 (not counted)**

| Check | Result | Evidence (job 145108211355) |
|---|---|---|
| RD_E1 18 bench commands (set_mode, set_stepup_required, set_binding_required, restore_settings, set_test_fault, revoke_all_devices, reset_attempts, window open/close, recovery start/complete/secret/cancel_bench, remove_cost_fields, before_uninstall, remove_user_permissions, switch_on_at_install, after_install) x `/api/method`, `/api/v2/method`, `cmd=` x sm2, copied owner cookie, the owner passkey-signed, Administrator: nothing answered; mode, step-up setting, flag, cost setters unchanged | PASS | line 400 |
| RD_E2 white-box: every bench-only command called inside a job context and inside a request context raises PermissionError | PASS | line 401 |
| RD_E3 the three switches enqueued as REAL RQ jobs: workers ran them, each failed, state unchanged | PASS | lines 402-403 |
| RD_S1 control: sm2's scheduled job calling `close_first_device_window` -> Failed, the window stays open | PASS (sub-check) | job 145131963781 lines 366-368 |
| RD_E4 each use from the bench is an `access_mode_change` row with the OS user, owner sensitivity, sealed, chain verifies | PASS | line 404 |
| RD_E5 an emergency lowering alerts the owner at once (desk notification or queued message) | **FAIL** (gap; design of section 9 unimplemented) | line 405 |
| RD_E6 a binding-flag change made in `site_config.json` without the bench command leaves a row | **FAIL** (gap; shell only) | line 406 |
| RD_E7 mode / stepup_required / owner_account through REST, set_value, v2 by sm2 and a copied owner cookie: all refused | PASS | line 407 |

Gaps against D-058 OD-A2-6 (two approvers, limited and temporary, append-only log, immediate alert): single operator (no second approver), unlimited in time
and scope (`set_mode audit` lifts every enforced rule; `set_stepup_required 0` lifts code and device for the owner path), log present and sealed (E4) but a
non-owner can stop the sealer (RD-1), no alert (E5), site-config edits unlogged (E6). All of these need a shell; they are not counted as a round failure (the
design is pending with Michael). One related point is counted: RD-1 lets sm2 stop the sealer and the digest that carry these rows to the owner.

### 2.7 RC-3 passkeys with UV mandatory - **PASS (server side), residual stated**

UV and UP required on registration and on every assertion (`_auth_data_ok`); developer A2_P01 / P04 refuse no-UV, no-UP, other origin, other RP, counter not
increased (job 144950620073 lines 2599-2603). Bound to the operation (nonce carries `op` = method + path?query + body hash), single use (atomic GET+DEL), no
transfer: A2_P04, A2_K08, my RD_W1 (copy with a proof for another body refused, line 390), RD_V1. Option B with the flag OFF (K05: owner without any device keeps
code-only; K10: retired keys mean enrolment required) and option A with the flag ON (K06): PASS (lines 2654-2659). Operation shown before the prompt: A2_P06 PASS.
Residual (Info, by construction of WebAuthn, not testable in CI): any script running in the owner's origin can compute the challenge for an operation of its
choice and ask the browser; the only stop is the OS user-verification prompt, which does not show the operation. This rests on no script reaching the origin
(NF-3 / RC-1 closed the known paths). Chromium's virtual authenticator approves without a person, so A2_K02 proves only that nothing signs WITHOUT a ceremony.

### 2.8 NEW-A2-1 Figures Grant via a copied cookie - **closed with the flag ON; open with the flag OFF (RD-3)**

RD_W1 flag ON, owner passkey-stepped-up: same-client and other-client copies on REST, v2, `frappe.client.insert`, `savedocs`: all refused, no row; the owner's
passkey-signed grant 200 (line 390). RD_W2 flag OFF, no device: a same-client copy within five minutes grants (200, row made) (lines 391-392) - the RB13a class.
Audit mode is record-only by design (PoC F01..F06 PROVEN in audit, expected). Developer A2_W01..W03 PASS (lines 2665-2668).

### 2.9 NEW-A2-2 automation never runs as the owner - **PASS for the automation engine; gap outside it (RD-1)**

RD_Y1 (flag ON; the developer ran flag OFF): in audit AND enforce, the owner's flow `Triggering User` fired by his ordinary session, the owner's flow
`Document Owner` fired by **sm2 updating the owner's ToDo**, and (audit) sm2's own `Document Owner` flow: every run as the owner is Failed with no step and
`[AUTOMATION_IDENTITY]`, no grant made; sm2's flow refused at save in enforce (lines 395-397). Developer A2_Y01..Y05 (audit and enforce, flag OFF) PASS
(lines 2670-2685); PoC a2new expectations 112/0. Gap: Frappe's scheduler runs `Scheduled Job Type` methods as Administrator (a never-list identity) and a
non-owner configures them (RD-1); `automation_guard` does not cover it.

### 2.10 rename_grant_drop (8ebd35c) - **PASS**

RD_N1 white-box: inside the flow as a non-owner in a job, `decide` allows only `delete` of a PARIS Figures Grant; insert / update / rename refused; delete outside
the flow refused (line 419). RD_N2 sm2 renames a grant holder: `ACCESS_OWNER_ONLY`, user not renamed, grant stays under the old id, none under the new id
(line 421). RD_N3 the owner's passkey-signed rename drops the grant in one `AC-FLOW-RENAME_GRANT_DROP` row (line 422). Developer D36_04 unchanged and PASS (line 707).

### 2.11 WP6

`review11_attacks.py` and `review13_attacks.py` are unchanged since d4189bf; T01, T02, X01 still FAIL exactly as recorded (job 144950620073 lines 1567, 1575, 1896).
Not counted (D-057 (8)).

## 3. Test-change audit (d4189bf -> 8ebd35c) - **PASS** (no assertion or attack removed or weakened)

Up to 207b1a9 the audit of review C stands (its section 5); I re-checked byte identity and the edits after it.

| Edit | Judgement |
|---|---|
| Byte identity: reviewB 914e017e = 9d1ce49, reviewC f507afc9 = 3294f60, poc_ra14_ra15 90425c3a = eaaf9da, poc_a2new 91130626 = d8d635b | PASS locally and in CI (job 145108211355 lines 162-165) |
| `d041_suite_repairA.py` Device v2 -> passkey; "stale time" -> "nonce bound to another operation" | Harness: a passkey proof has no time; the case keys and expected tags are unchanged; acceptable |
| RA13_browser -> NOT TESTED, superseded by A2_P05, P06, K02, K04, K09 | Accepted: the WebCrypto desk key it drove no longer exists; the superseding checks cover register / sign / copy refused / revoke. They do not re-assert "ordinary desk use keeps working with the key" (pos-ui and the paris-erp browser steps do) |
| K05 narrowed (aba5693) | Stricter: the old expectation allowed a code-only path for an owner with an old WebCrypto key; that case is now K10 (refused) |
| Y03 / F06 stricter (78a83e7, d1da5db, 7343e3a) | Stricter: no run as the owner at all in both modes; revoke ends the session. The old F06 sub-checks are kept |
| Y05 trigger allocated to the automation user (f864f57) | Control only; no attack expectation touched |
| AF03 edit 6d8984b reverted by 44097d5 | Verified: `git diff 6d8984b^ 8ebd35c -- poc_a2new_expect.*` is empty; AF03 NOT-PROVEN in both modes |
| poc_a2new_expect PROVEN lines | Audit-mode record-only lines (F01..F06, F01e) and two PARIS IT design lines (IT07, IT28): consistent with D-063 (e) and OD-11 |
| per-session limit 3 -> 4 (cb736fd) | App + A2_J01 (new check). Accepted (review C): needed for the existing wp3b SU05; 4 < per-user lock 5 |
| ruff `--extend-exclude tests/paris/poc_a2new.py` in four workflows | Accepted: byte-identical PoC copy with one unused import; only that file is excluded |
| Workflow timeout 240 -> 330 (1de3627) -> **355** (c3b18ee) | Accepted (runtime); note: the doc says 330, the file says 355 (the 355 change is not recorded) |
| a2_drill.sh purge-jobs + sleep before the restore | Accepted; its effect is not printed (measured by me, PASS) |
| audit_pos.py C09 policy edits; D36_04 diagnostics (f180b42) | Accepted; expectations unchanged |
| WP6 T01 / T02 / X01 files | Untouched |

## 4. Rollback verdict - **PASS (genuine)**

Section 2.4. The rollback point is the right commit, every container ran the old files after the rollback and the new files after the forward step, the d4189bf
suites pass on data written by A2, a restored backup equals the source row by row, and queued jobs are purged before a restore.

## 5. Emergency switches - summary

No web route, request context, job context, RQ job or scheduled job reaches `set_mode`, `set_stepup_required`, `set_binding_required` or the recovery / window
commands (E1, E2, E3, S1 control). Each use is a sealed row with the OS user (E4). Gaps against OD-A2-6 (section 2.6): single operator, unlimited, no alert,
unlogged site-config edits; and a non-owner can stop the sealer / digest (RD-1). Not counted except through RD-1.

## 6. Severity summary

| Id | Severity | Counted | Short |
|---|---|---|---|
| RD-1 | **High** | yes | non-owner Scheduled Job Type -> any argument-less function as Administrator; RA-15 undone; PARIS sealer / digest / expiry jobs stoppable |
| RD-2 | **High** | yes | non-owner Property Setter edit / delete lifts the RA-15 permission levels; cashier reads purchase cost |
| RD-3 | High-class | open by owner decision (D-058 flag OFF), blocks READY / pilot | flag OFF: cookie + phished code enrols (F1), copy grants figures (W2), lost phone re-enrols after recovery (R3) and after revoke-all (R4) |
| RD-4 | Medium | yes (not blocking alone) | no immediate owner alert when a recovery starts; only the daily digest, which RD-1 can stop |
| RD-5 | Low | yes | recovery `complete` is not one transaction (Frappe `delete_session` commits): racing completions leave Waiting + code destroyed + devices revoked + no completed row |
| RD-6 | Low / design | no (shell only) | emergency switch: no alert (E5), site-config flag edit unlogged (E6) |
| RD-7 | Low | yes | revoke ends only sessions with a live step-up record (powerless leftovers stay signed in) |
| RD-8 | Info | - | WebAuthn residual: a same-origin script can request an assertion; only the OS prompt stops it |

## 7. New findings - reproduction

**RD-1 (High) - Scheduled Job Type made or changed by a non-owner runs as Administrator.** `access_registry` lists Scheduled Job Type only under
`_CUSTOMISATION` (`AC-CUSTOM-SCHEDULED-JOB-TYPE`), not in `ENFORCED` and not in `CODE_BEARING`; `CODE_DOCTYPES` names it but nothing uses that list. Frappe
(`scheduled_job_type.py` `execute`) calls `frappe.get_attr(self.method)()` for any job type; the scheduler enqueues it as Administrator. Repro (job 145131963781,
lines 361-369): sm2 `POST /api/resource/Scheduled Job Type {"method": "paris_erp.cost_guard.remove_cost_fields", "frequency": "Cron", "cron_format": "* * * * *"}`
-> 200; within a minute the job log shows `Complete`; cost setters 6 -> 0; the guard rows of the deletions name `Administrator`; the cashier reads
`{'valuation_rate': 110.0, 'last_purchase_rate': 98.76}` (= stored). sm2 `PUT .../Scheduled Job Type/<seal job> {"stopped": 1}` -> 200 for the sealer,
the daily digest and the authority expiry (lines 363-365); sm2 can also change the seal job's method. Other argument-less PARIS functions a job type can call
(code read, not run): `paris_erp.branch.remove_user_permissions` (bulk SQL delete of branch User Permissions, no guard), `paris_erp.limits.switch_on_at_install`.
Fix direction: enforce owner-only create / change / stop / delete on Scheduled Job Type (and Scheduler Event / Server Script links), refuse a `method` that is not
in the hooks' scheduler_events, and have the sealer report a stopped or changed PARIS job.

**RD-2 (High) - the RA-15 permission levels are editable by a non-owner.** The setters live on Item / Sales Invoice Item / POS Invoice Item / Delivery Note Item /
Packed Item, none in `PROTECTED_DOCTYPES`, so `AC-CUSTOM-PROPERTY-SETTER` is audit-only for them (the developer's own control
`RA1_control_a_property_setter_on_an_unprotected_doctype_is_still_allowed_audit_only` shows the rule). Repro (job 145131963781 lines 351-357): sm2
`PUT /api/resource/Property Setter/Item-valuation_rate-permlevel {"value": "0"}` -> 200, cashier `GET /api/resource/Item/TEST-M01` shows `valuation_rate 110.0`
(before: 0.0 masked); sm2 `DELETE` of the `last_purchase_rate` setter -> 202, cashier sees `98.76`. Rows: `access_would_refuse`, `customisation_change` only.
The next migrate restores the setters (`ensure_cost_fields`); until then the cost is open. Fix direction: treat any Property Setter / Custom DocPerm that touches a
`COST_FIELDS` field or a `PARIS ERP` module setter as protected customisation (owner + step-up + passkey), and check the setters in the sealer.

**RD-3 (High-class, open by the D-058 decision) - binding flag OFF.** Job 145108211355: F1 lines 348-349 (thief register 200, grant 200); W2 lines 391-392;
R3 flag OFF lines 364-365 (after a completed recovery the phone holder registers 200 and grants a role); R4 flag OFF lines 366-367. The same four with the flag ON
are refused (lines 350, 390, 372-375). D-062 (1) asks for a passkey on every sensitive action; in the shipped state an owner without a passkey is code-only, and
revoke-all / recovery put a passkey owner back there. Fix direction (owner decision): switch the flag ON before any pilot, or make revoke-all and recovery set the
"enrolment required" mark that `retire_webcrypto_devices` already sets (re-enrolment only through bench window + enrolment code).

**RD-4 (Medium) - no immediate alert at recovery start.** `recovery.start` writes an `owner_recovery` row only (no Notification Log, no banner, no queued message;
plan item b.5 promised them). RD_R2 FAIL both flags (job 145108211355 lines 362, 370). The 48 h delay protects only if the owner learns of the recovery; the
digest is daily and RD-1 can stop it.

**RD-5 (Low) - `recovery.complete` is not atomic.** `revoke_everything` calls Frappe's `clear_sessions` -> `delete_session`, which runs
`frappe.db.commit(chain=True)` (Frappe v16.60.2 `sessions.py`), so the code deletion and device revocations are committed and the `FOR UPDATE` row lock is released
in the middle. Two completions at once (job 145131963781 lines 372-375): A `TimestampMismatchError`, B `[RECOVERY] The code is wrong or was already used`; final
state Waiting, `failed_attempts 1`, code gone, 0 active devices, no `completed` row. A cancel racing a complete can end the same way (the developer's R07 passed on
timing). Bench-only; effect is a stuck recovery and a partial audit trail, not a takeover.

**RD-6 (Low / design, shell only)** - section 2.6 (E5, E6).

**RD-7 (Low)** - section 2.3.

**RD-8 (Info)** - section 2.7.

## 8. Administrator-only residuals (D-059, accepted, not counted)

Administrator can do RD-1 and RD-2 too (sm2 suffices). During the D-033 bootstrap Administrator is the owner (caac644). With a server shell: the emergency switches,
direct `site_config.json` edits (flag, `paris_ci_site` + delay; E6 shows no row), recovery start / complete with Beshoy's code, opening a first-device window,
database edits. Detection only (sealed rows; the sealer itself can be stopped through RD-1).

## 9. Untested limits

Real phones and real UV prompts (CI: software authenticator, Chromium virtual authenticator in the developer's tests); production HTTPS / RP id and any
header-logging proxy; off-box notifications; `reset_totp=1`; a 48 h delay; the PARIS IT persona with a real role (NEW-A2-3); the four workflows and the browser
checks of NF-3 / CODE_INERT were not re-run by me (developer evidence on 8ebd35c read); other functions reachable through RD-1 beyond the demonstrated one (code
read only); Data Import / Customize Form routes for RD-1 / RD-2 (REST already suffices); production scheduler settings (I enabled the scheduler in CI; PARIS's
sealer and digest need it on in production).

## 10. Branch hygiene

Only test files, one branch-only workflow and this report were added on `paris-reviewD`; nothing was pushed to paris-audit, main or any protected branch; no run
was cancelled.

## 11. Run notes (honesty)

- Run 1 and run 2 read the cashier's Item by key presence (`RD_C1`, `RD_S1`) and run 2 by "not null": Frappe returns a masked permission-level field as `0.0`,
  so those booleans were wrong in both directions. The INFO lines of run 2 already showed the leak by value (`110.0` = stored, line 412, 432). Run 3 compares
  with the stored value; only that reading changed; no expectation was loosened.
- Run 1 and run 2 ran the race through `bench execute`, which hides the real exception behind its `eval` fallback (`NameError`); run 3 used a runner that prints it.
  The state after the race was the same in all three runs.
- Run 2's `RD_S1` control-window sub-check failed because my harness flushed the whole Redis cache (`frappe.clear_cache()`) just before reading it; run 3 clears
  only the Item doctype cache and the control passes (the bench-only close is refused inside the scheduled job).
- Run 1's purge threshold assumed six queued jobs; four were queued (two short, two long); purge emptied them (4 -> 0). Fixed in run 2.
