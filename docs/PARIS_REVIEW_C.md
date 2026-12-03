# PARIS independent review C: repair round A2 (D-057 / D-058 / D-059)

Reviewer: independent (did not write the code under review; read-only on the app). Branch of this review: `paris-reviewC` (from `207b1a9`; one test file, one branch-only
workflow, this report; **no app code change**, checked by the first step of every run: `app_code_identical_to_207b1a9=PASS`).

Scope: `paris-audit` from the rollback point `d4189bf` (`paris-rollback-repairA2`) to the head `207b1a975ef36621891947c4359e1001145aa455` (35 commits).
Requirements read: `docs/PARIS_MASTER_PLAN.md` on main (D-051, D-052, D-054..D-059), `docs/PARIS_CHANGE_LEDGER.md` (A2, NF-1..NF-4, RA-5/6/10/11/13/14/15),
`docs/PARIS_REPAIR_ROUND_A2.md` (plan, section 9, results sections 10 / 11) and `docs/PARIS_WP3_ROLLBACK.md` section 3.3 on paris-audit, `docs/PARIS_REVIEW_B.md` and
`tests/paris/reviewB_attacks.py` on paris-reviewB, the PoC branches paris-poc-ra14-15 and paris-poc-a2new, the Frappe v16.60.2 / ERPNext v16.60.0 sources where named.

Threat model applied (D-059): Administrator is trusted and held only by the owner; attacks that REQUIRE Administrator are accepted residual risk and are not counted.
Every finding below that counts is reachable WITHOUT Administrator.

## Evidence (all logs read per job with `gh api repos/michaeltadres-sudo/erp-foundation-eval/actions/jobs/<id>/logs`, echoed source ignored, every `CHECK ...=FAIL` read)

| Run | Job | Head | What |
|---|---|---|---|
| 47144667737 | 144389285683 | 98d3895 (paris-reviewC) | review C attacks (first run), review B byte-identical copy with the binding flag OFF and then ON |
| 47148317190 | 144402430356 | 3294f60 (paris-reviewC) | second run: every result reproduced; harness text fix of the binding flag read (see section 7); adds B10 (recovery under binding ON) |
| 47111307537 | 144270510658 | 4332011 (paris-audit, developer; app code = 207b1a9) | developer's final full regression + A2 drill (read for the drill, the test-change audit, WP6 and the PoC expectations) |

Log line numbers below are those of job 144402430356 unless another job is named.

## 1. Verdict

**NOT READY.**

Two High findings are reachable without Administrator:

- **RC-1 (High, NF-3 / RA-6 / OD-A2-4 not closed):** a non-owner System Manager stores HTML in a desk **Translation** (Frappe's `sanitize_html` returns any valid
  JSON unchanged, so a JSON-quoted `<img onerror=...>` is kept). It runs in the owner's desk on every page load, acts as the owner at once, disabled a user as soon as the
  owner had entered his code, and with a registered WebCrypto device key it signed the security request silently. PARIS classifies Translation as "inert"
  (`access_registry.CODE_INERT`) and its rule is audit-only (`access_would_refuse` rows, nothing refused).
- **RC-2 (High, RA-15 not closed):** a PARIS cashier reads the stock valuation (moving-average purchase cost) through `erpnext.stock.utils.get_stock_balance(...,
  with_valuation_rate=1)` and `erpnext.stock.utils.get_incoming_rate`; a PARIS branch manager through `get_incoming_rate`; on `/api/method` and `/api/v2/method`.

Also open, by the owner's own decision (D-058), not counted as a round failure but blocking any pilot until decided: **mandatory device binding is OFF**, so in the shipped
state RB13a still works (a same-client copy of the owner's cookie inherits his code for a role grant and a 20-document owner job). With the flag ON, RB13a passes.

The rest of A2 holds under attack: NF-1 (Recorder), NF-2 (proof v2), NF-4 / RA-10 / RA-11, RA-14, the recovery, the passkey verification, the binding / window logic with
the flag ON (no code-only path before, during or after a window, after revoke-all or after a recovery), the test-change audit and the rollback drill.

## 2. Per-item verdict

| Item | Verdict | Basis |
|---|---|---|
| NF-1 Recorder and capture / replay / logging | **FIXED** | Developer A2_C01..C06 PASS in 144270510658 (every recorder method x route form x actor refused; flag set behind the app's back records nothing; System Console / RQ Job / run-now owner-only; Error Log of a forced fault holds no code; scan of every DB text column finds codes / proof headers / session id only in tabSessions). Review C RC_N01 PASS (line 366): lower-case doctype, JSON body to reportview, trailing slash, run_doc_method form, all refused to sm2. Review B RB_REC still prints FAIL only because it expected the tag `ACCESS_OWNER_ONLY` for Administrator and now gets `HTTP 403 CAPTURE_TOOL_CLOSED` (closed for everybody, stricter). Limit: Redis is not scanned key by key (the plan said so); no web route reads Redis now. |
| NF-2 proof v2 (method + path + query + body hash, nonce consumed every request, cookie copy cannot reuse) | **FIXED** | Code: `blind.before_request -> stepup.check_proof_header` consumes the nonce (atomic GET+DEL) on every request carrying `X-Paris-Proof`, any invalid header refuses the whole request; signature over method, `path?query`, sha256(raw body), server nonce bound to the session. Developer A2_D01..D07 PASS (another body / query / method / path / session / unissued nonce / old time / foreign key all refused; 16 parallel uses -> 1 accepted). Review B RB13b now FAILs only because its v1 harness cannot sign v2 (its "owner's ordinary signed requests" are 403); the attack part stays refused. |
| RA-13 (copied cookie inherits the code) | **PARTIAL - open by D-058 decision** | Flag OFF (shipped): RB13a FAIL, line 399 (role grant 200, 20-doc job disables the victim). Flag ON: RB13a PASS, line 471; review C RC_B01 PASS (line 370). Once a device is registered (flag OFF) the copy is refused (A2_D*, A2_G01). |
| RA-5 (owner jobs need a device-bound proof at enqueue and execution) | **FIXED when bound / flag ON; open unbound (RB13a job part)** | `jobproof.capture` requires the proof of THIS request from the device that signed the code; `evaluate` refuses a code-only proof once a device exists; bulk methods refused at enqueue without a proof (A2_G01, A2_G02 PASS). RB13a's job part works with the flag OFF and no device (line 399), is refused with the flag ON (line 471). Plan items A2_G02..G05 (positive control, device revoked between enqueue and run, logout, replay) were not written as A2 checks; the older repairA RA5_* cover revoke / logout / replay on the same code path. |
| NF-3 / RA-6 + OD-A2-4 (every code / HTML doc, every route) | **NOT FIXED (alternative path proven: RC-1)** | The listed doctypes and the eval:/HTML form definitions are closed on REST / v2 / client.insert(_many) / savedocs / bulk edit (A2_E02, E02c, E04 PASS), but **Translation** is an open route (RC_X01 / X02 / X03, lines 348-351). Data Import NOT TESTED by the developer (A2_E04_data_import) and not by me. |
| NF-4 / RA-10 / RA-11 (tokens, API keys, Basic, OAuth never pass a capability; PERM-1 ids) | **FIXED** | `capabilities.has_capability`: owner only in a cookie / bench context with `stepup.needed()` false; never-list (Administrator, PARIS IT, PARIS Cashier, non-owner System Manager). A2_F01..F06 PASS; review B RB54 PASS (line 403 of job 144389285683, and job 144402430356). Legacy ids map to PERM-1 ids. |
| RA-14 (owner-only, 7 days, auto-expiry, owner-only renewal, use-time check; caac644) | **FIXED** | A2_H01..H12 PASS; review C RC_H01 PASS (line 363): owner +8 days refused, +7 accepted; sm2 via set_value, bulk_update (per-row `ACCESS_OWNER_ONLY`), v2 PATCH, and a code-less copy of the owner's cookie cannot enable; row stays disabled. caac644: during the D-033 bootstrap Administrator is the owner, so his authority is honoured only until an owner is designated (A2_H09) - an Administrator-only path, accepted (D-059). |
| RA-15 (cost fields, buying price lists, valuation methods; cashier sale cost) | **PARTIAL (RC-2)** | Fields / buying Item Price / `get_valuation_rate` / buying `get_item_details` closed (PoC 144 lines NOT-PROVEN, poc_expect 225/0; A2_I01 PASS); cashier sale cost still correct (`RA15_cost_of_the_cashier_sale_is_still_computed_by_ERPNext=PASS`, 144270510658: incoming_rate, SLE, COGS all 123.45). **Open:** `get_stock_balance(with_valuation_rate)` (cashier) and `get_incoming_rate` (cashier, branch manager), lines 353-358, 361. The plan's census of every ERPNext whitelisted cost function was not implemented (only two methods are guarded). |

## 3. D-058 owner decisions

| Decision | Verdict | Basis |
|---|---|---|
| OD-A2-1 recovery | **PASS (conditions met)** | 192-bit code (`secrets.token_urlsafe(24)`), PBKDF2-SHA256 600 000 + salt, single use (hash deleted on completion), 48 h delay shortened only with `paris_ci_site` + `paris_recovery_delay_seconds` (A2_R11), cancel by the owner (code + device) or bench only, 5 wrong codes lock it, race cancel/complete has one winner (A2_R07), after completion devices / sessions / OAuth tokens / codes / API key / step-up records / nonces / job proofs gone (A2_R08). Review C: no v2 / `cmd=` route reaches start / complete / set secret / cancel_bench / window / flag functions, no forged Waiting row through REST / v2 / client.insert / savedocs (RC_R01 PASS, line 364); with the flag ON a completed recovery leaves no code-only period (B10 in RC_B01, line 369-370). Notes (Info): the CI shortening key is a site-config flag a shell user could set (T2, the row records `delay_seconds`; an alert when the delay is below 48 h is advised); CI floor is 60 s (plan said 300 s); `reset_totp` hands TOTP re-enrolment to Frappe's first-login flow (password + mailbox). |
| OD-A2-2 passkey (UP + UV, origin / RP, counter, one operation per assertion, no cross-format reuse, page scripts cannot sign without UV) | **PARTIAL** | Server side holds: A2_P01..P05 PASS (no UV / no UP / wrong origin / wrong RP / counter / replay / copy of cookie / another operation / unbound nonce / foreign key / v2 with a passkey kid all refused). **But** the WebCrypto (v2) device type is still accepted and is the desk dialog's primary button; any script in the page signs with it silently: RC_X03 FAIL (line 351), the Translation script disabled a user as the device-bound owner. Registration also trusts the client-supplied public key (attestation "none"), so a script present during registration could substitute a software key (Info, code read). |
| OD-A2-3 first-device window + mandatory flag | **PARTIAL** | Flag ON, review C RC_B01 PASS (line 370): a code-only step-up from before the switch is worthless; no device + no window: verify / register / capability refused; window for another address refused (IP is only an extra layer); three parallel registrations in one window -> one device, window closed; after revoke-all and after a recovery nothing works until a new window; sm2 cannot open a window via the web; the flag switch is a row with the OS user. RB13a with the flag ON PASS (line 471). **But** RC_B02 FAIL (line 371): inside an open window a stolen owner cookie plus one phished code enrols the thief's key and grants a role; the owner's own registration is then refused (window used). D-058 asked to prove there is no unprotected period: during the window the protection is cookie + code, as before A2. |
| OD-A2-4 screen code owner-only, no alternative path | **NOT MET** | RC-1 (Translation). |
| OD-A2-5 branch authority 7 days | **PASS** | RA-14 row above. |
| OD-A2-6 emergency switches | **Unchanged, design only (as required)** | `set_mode` and `set_stepup_required` byte-identical to d4189bf (diff of the function bodies empty); section 9 of the A2 doc is design only. They are bench (shell) commands: they lift code and device for the owner path, outside the D-059 web threat model; Michael has not approved them as they are (D-058). |

## 4. New findings

| Id | Severity | Finding | Reproduction |
|---|---|---|---|
| RC-1 | **High** | Stored script in the owner's desk through **Translation** by a non-owner System Manager. `Translation.validate` calls `frappe.utils.sanitize_html`, which returns any valid JSON unchanged (`html_utils.py:166-168` in v16.60.2); `translated_text` = `"<img src=x onerror='...'>"` (with the quotes) is stored as is and the desk inserts `__()` results into HTML (navbar / awesome bar templates). PARIS: `AC-CUSTOM-TRANSLATION` is audit-only (rows `access_would_refuse`), and `access_registry.CODE_INERT` lists Translation, so the A2 census never flagged it. Effect, both runs: the script ran on the owner's first page load (ToDo rows created as the owner, no code needed), and after he entered his code it disabled a user (a security action); with a registered WebCrypto device key the jQuery transport signed the request (victim disabled as the device-bound owner). It runs for every desk user who loads the page. | runs 47144667737 / 47148317190, jobs 144389285683 / 144402430356, lines 347-351: `RC_X01...=FAIL actual={'translations saved by sm2': 35, 'html kept unsanitised': True}`, `RC_X02...=FAIL` (markers + `victim disabled: True`), `RC_X03...=FAIL` (`B device-bound owner: victim disabled by the script: True`). Fix direction (owner decides): Translation into `CODE_BEARING` (owner + code + device) or `always_sanitize` / strip tags on `translated_text`; review the other `CODE_INERT` entries shown in the desk (Onboarding Step, Workspace Sidebar / Sidebar / Custom Sidebar, Kanban Board, List View Settings, Email Account, User) by a browser test, not by reading. |
| RC-2 | **High** (PoC severity for cashier / manager) | Stock valuation to PARIS staff through two ERPNext whitelisted functions not covered by `cost_guard`: `erpnext.stock.utils.get_stock_balance(item, warehouse, with_valuation_rate=1)` -> `[qty, 77.77]` for the cashier; `erpnext.stock.utils.get_incoming_rate(args)` -> `77.77` for the cashier and the branch manager; v1 and v2 routes. Control: Administrator reads the same (RC_C00 PASS). | same jobs, lines 353-358 (`cost LEAK ...`), 361 (`RC_C01...=FAIL`), probe: own Material Receipt at 77.77. |
| RC-3 | Medium | OD-A2-2 not enforced: the server accepts WebCrypto (v2) devices without user presence / verification next to passkeys; the desk's primary button registers one. Any script that reaches the owner's page (RC-1 today) signs silently. | RC_X03 (line 351). Fix direction: once passkeys are approved, refuse new v2 registrations and revoke existing v2 devices (bench), or make it a bench-only exception. |
| RC-4 | Medium | First-device window: cookie + phished code inside the 15-minute window enrols the attacker's key (first registration wins) and acts with full owner power; the owner sees his registration refused afterwards (row `device_registered` with the thief's kid). | RC_B02 FAIL (line 371): `('ok', 1, 'ok', ['Accounts Manager', 'Sales User'])`. Fix direction: bench confirms the kid / key fingerprint shown on the owner's screen (plan option B), or an enrolment secret shown only on the server console, or the address list made mandatory. |
| RC-5 | Low | Plan items not delivered or narrowed: RA-15 census of ERPNext cost functions; Redis key scan of NF-1; RA-5 checks G02..G05; the desk dialog does not show the pending operation before the passkey prompt; Data Import route of NF-3 NOT TESTED. | code / suite read |
| RC-6 | Low | Harness looseness: 86d52fd makes any page error in A2_P05's last step count as "no assertion" (the victim-enabled assertion still guards it). Drill: the d4189bf suite after rollback skips its `ra5` and `browser` sections; forward-again runs only the smoke check. | code read |

## 5. Test-change audit (d4189bf -> 207b1a9)

Verdict: **PASS** (no assertion or attack step removed or weakened). Changed test files: `audit_pos.py`, `d041_suite_repairA.py` (changed); `d041_suite_repairA2.py`,
`a2_drill.sh`, `poc_expect.py`, `poc_expect.json`, `reviewB_attacks.py`, `poc_ra14_ra15.py` (new). review11 / review13 (WP6) untouched.

| Edit | Judgement |
|---|---|
| 5d07607 audit_pos C09 `owner_enables` body + `valid_until` today+7 | Policy edit required by RA-14 / OD-A2-5; every C09 expectation unchanged. |
| 02d3687 audit_pos C09 actor `OWN` (aud.owner, a System Manager) -> `owner_fixture.fixture_session()` (designated owner; Administrator in the D-033 bootstrap) | Policy edit: the authority is now the designated owner's alone; the attack lines (cashier / manager / chief accountant denied, manager edits own authority denied) keep their own sessions; non-owner System Manager creation is covered by A2_H01 / RC_H01. Not a weakening. |
| d041_suite_repairA.py `Device.proof` v1 -> v2, `signed` / `with_proof` encode the body | Harness only; same case keys and expectations (`replayed`, `stale time`, `other path`, `other method`, `key not registered`, `foreign signature`, `garbage`). |
| 482a570 recovery checks read the whole bench output | Harness; expected values unchanged; states were already measured. |
| 78efe35 P04 "operation A" is a different refused role grant | Harness; the cross-operation attack is the same (and stricter). |
| 86d52fd / e23c412 P05 a refused WebAuthn ceremony returns text; indentation fix | Harness; expectation unchanged; slightly loose (RC-6). |
| cb736fd per-session wrong-code limit 3 -> 4 (app) and A2_J01 `<= 3` -> `<= 4` | Verified: d4189bf `stepup.py` has no per-session counter at all (only the per-user one), so no pre-A2 test relied on it; wp3b SU05 (three wrong codes then the right one in one session) is an existing test that the plan's limit 3 broke. 4 < the per-user lock 5, so one session still cannot lock the owner. A deviation from the plan, not a weakening. Same commit: `poc_expect.json` audit-phase RA-14 lines moved from PROVEN to `want_any` with the prerequisite that the non-owner create is NOT-PROVEN (stricter behaviour), harness fixes in new files. |
| caac644 (app) + 69eb629 (A2_H09) | App fix: use-time owner check by `is_owner` (bootstrap Administrator). Test added, nothing removed. |
| poc_expect.json | 40 PROVEN expectations are all Administrator controls (checked line by line in 144270510658); 10 INCONCLUSIVE are RA-14 consequence lines whose non-owner create is NOT-PROVEN. |
| Byte identity | `reviewB_attacks.py` blob 914e017e... = paris-reviewB 9d1ce49 (and db75c6e); `poc_ra14_ra15.py` blob 90425c3a... = paris-poc-ra14-15 eaaf9da: PASS locally and in both review C runs (lines 157-158). |

## 6. Rollback

Verdict: **PASS (genuine), with narrow re-checks.** Job 144270510658: `a2_drill.sh backup_and_restore` ran on d4189bf code BEFORE the A2 code (`bench backup`, sha256 kept,
new site restored, fingerprint of 11 tables + settings equal, paris_erp listed, audit chain verifies); after all suites: every container runs the d4189bf files
(`rollback_every_container_runs_the_d4189bf_files=PASS`), leftovers listed (14 device rows, 6 cost Property Setters), devices revoked as documented, the d4189bf
repair round A suite 71/0 on the A2 site, the pre-A2 backup restored over the site (`restore_over_the_site_gives_back_the_pre_A2_state=PASS`), d4189bf step 0 11/0,
forward again (`forward_again_every_container_runs_the_code_under_test=PASS`, smoke 1/0). Limits: the rollback re-run skips the d4189bf `ra5` / `browser` sections and the
forward step runs only the smoke check (RC-6).

## 7. Run notes (honesty)

- Run 1 (144389285683) printed FAIL for RC00, RC_B01 and RCZ only because my harness compared the bench output `true` / empty with `True` / `False`; every security
  sub-result of RC_B01 matched. Run 2 fixed only that reading (commit 3294f60, no expectation loosened) and added B10; RC00 / RC_B01 / RCZ PASS (lines 346, 370, 374).
- RC_B02 is expected by the design of option A; it is reported because D-058 asked for proof that no unprotected period exists.
- Review B with the flag ON: RB54 and RB13b are NOT TESTED (its fixtures cannot register a device without a window); only RB13a is read from that step.

## 8. WP6, NEW-A2-1 / NEW-A2-2

- review11 T01 / T02 and review13 X01: files untouched since d4189bf; still FAIL exactly as recorded in 144270510658 (T01 Jinja company totals, T02 stock reports by
  Administrator, X01 Notification condition / Jinja). Not counted (D-057 (8)).
- NEW-A2-1 (Figures Grant without code) and NEW-A2-2 (automations run as the owner): `paris_figures_grant` and the Automation Flow handling unchanged in A2 (Automation
  Flow / Flow Trigger in `CODE_WP6`); still open and documented in the ledger with PoC run 47054305325. Note: RC-1 lets a script create a Figures Grant as the owner
  with no code at all (NEW-A2-1 path), not tested here.

## 9. Administrator-only items (accepted residual risk, D-059)

Administrator can do RC-1 too (not counted: sm2 suffices). Administrator during the D-033 bootstrap is the owner (caac644). Turning the recorder on, opening a window,
switching the flag, completing a recovery and the emergency switches need a server shell (threat T2: detection only, by design).

## 10. Untested limits

Real phones / platform authenticators (CI: virtual authenticator and a Python authenticator); whether a real UV prompt would stop RC-1 when only a passkey is registered
(not testable in CI: the virtual authenticator approves); production HTTPS / RP id and any header-logging proxy; off-box recovery notifications; Data Import routes of
NF-3; Redis contents key by key; other `CODE_INERT` doctypes in a browser; ERPNext whitelisted cost functions beyond the five probed; the PARIS IT persona with a real
role; NEW-A2-1 / NEW-A2-2 beyond confirming they are unchanged.
