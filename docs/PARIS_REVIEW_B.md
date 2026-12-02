# PARIS independent review B: repair round A (D-051 / D-052)

Reviewer: independent (did not write the code under review; read-only on the app). Branch of this review: `paris-reviewB` (test files and a branch-only workflow; **no app code change**, checked by the first step of every run: `app_code_identical_to_d4189bf=PASS`).

Scope: `paris-audit` from the rollback point `02df3110a9e4f36bc7822c71179adf724192485f` to the head `d4189bf573de7922d42368c182ef62f49540a7dc` (34 commits). Requirements read: `docs/PARIS_MASTER_PLAN.md` on main (D-051, D-052, D-054, D-055, D-056), `docs/PARIS_CHANGE_LEDGER.md` (RA-1..RA-15), `docs/PARIS_PERMISSION_MATRIX.md` (main), `docs/PARIS_REPAIR_ROUND_A.md` and `docs/PARIS_WP3_ROLLBACK.md` (paris-audit).

Evidence (all read per job through `gh api .../actions/jobs/<id>/logs`, every `CHECK ... =FAIL` line read, echoed source lines ignored):

| Run | Job | Head | What |
|---|---|---|---|
| 46878023673 | 143449270513 | 5b4663f (paris-reviewB) | review B attacks (first run), rollback to 02df311 + old step 0 / WP3 / WP3b, rollback verification, forward again |
| 46883069786 | 143466949795 | 9d1ce49 (paris-reviewB) | second run: same results reproduced, plus the Web Form route (RB6b) and the corrected RA-7 expectation; see section 7 |
| 46845606382 | 143336979811 | 4f63668 (paris-audit, developer) | full regression incl. repairA 76/0 and reviewA 26/0/1 (app code identical to d4189bf: d4189bf changes only the workflow) |
| 46867518347 | 143412711081 | d4189bf (paris-audit, developer) | repairA 76/0, reviewA W00 only (`only=ZZZ`), rollback phase green |

## 1. Verdict

**NOT READY.** Ten of the thirteen findings are closed as specified, but the decision that matters most for the owner (D-052 (1): device binding as the *primary* protection of the owner's code) is not achieved, and three new attack paths were proven in CI, one of them giving a non-owner Administrator the owner's session and step-up **with device binding switched on**.

## 2. Per-finding verdict

| RA | Verdict | Basis |
|---|---|---|
| RA-1 Property Setter switches the guard off | FIXED | raw `tabSingles` read (`settings_read.mode`, unknown/missing = enforce); Property Setter / Custom Field on the 15 doctypes enforced. reviewA B02 PASS; repairA RA1_* PASS; review B: sm2 Property Setters with `paris settings`, `PARIS Settings ` (trailing space), `HAS ROLE` all refused, mode stays enforce (RB_N). |
| RA-2 guard fails open | FIXED | `fail_closed` in guard / decide / step-up / method rule / request rules / sign-in check; virtual fields no longer reach the SELECT. reviewA B04 PASS; repairA RA2_* (fault injection each component, bench exempt, audit-mode row) PASS. Residual (Info): a failed `access_change` row of a derived flow still only goes to the Error Log (`system_flow.__exit__`). |
| RA-3 Property Setter removes the designation | FIXED | raw owner, LOST sentinel; reviewA B03, repairA RA3 / RA4_wiped_settings PASS. |
| RA-4 Administrator deletes PARIS Settings | FIXED | `AC-SETTINGS-PROTECTED` on `on_trash` / `before_rename` for everybody incl. a permission-skipping job; LOST state + bench `restore_settings`. reviewA B05, repairA RA4_* PASS. |
| RA-5 owner job without a code | FIXED as specified (depends on RA-13) | proof captured at enqueue, bound to user + method + session + device + 2FA secret, expiry, single use; re-checked at execution. reviewA B01 / B01b / B11, repairA RA5_* PASS. **But** the proof is captured whenever `stepup.needed()` is false, so it inherits every RA-13 gap: RB13a proved a same-client copy of the owner's cookie enqueues a 20-document bulk update that runs with owner authority (victim disabled). |
| RA-6 non-owner Client Script acts as the owner | **PARTIAL** | Client Script / Server Script closed (repairA RA6_*, reviewA B09 PASS). The finding's attack (code of a non-owner runs in the owner's desk and acts as him) is still possible through other doctypes, **and the device key does not stop it**: RB6 proved a Query Report `javascript` saved by Administrator disabled a user when the device-bound owner opened the report. The plan names some residual doctypes (Custom HTML Block, Web Page, Print Format, Letter Head, Workspace, Notification) but not Report. (Web Form was also tried by sm2 in RB6b: refused by Frappe's role permission because sm2 has no Website Manager role; open to Administrator / Website Manager holders, not tested further.) |
| RA-7 OAuth token for a sensitive account | FIXED | `_token_is_sensitive` follows the target account. repairA RA7_*, reviewA B06a PASS; review B: Administrator planting an OAuth Authorization Code for the owner (refused `OWNER_ACCOUNT`) and for Administrator (refused `ACCESS_OWNER_ONLY`), guest exchange `invalid_grant`. |
| RA-8 admin_login_ips only at sign-in | FIXED | address rule in `request_rules` for every request whose user is Administrator (cookie in `before_request`, Authorization header in `after_auth`); no API key for Administrator. repairA RA8_* (key GET/write, cookie GET/write refused off-list), reviewA B06b / B07a / B07b PASS. |
| RA-9 refusal row lost (>140 chars) | FIXED | `_fit` before the hash, row-by-row savepoints, minimal row. reviewA A01, repairA RA9_* PASS. Not attacked further. |
| RA-10 read-only shares of money records | **PARTIAL** | module-based sensitivity; non-owners refused (reviewA B08, repairA RA10_*, review B: sm2 assignment of a Supplier to a user who cannot read it refused `ACCESS_OWNER_ONLY`, no share, assignee 403; cashier refused). **Gap (RB54):** the capability path (`decide` -> `_capability_for` -> `has_capability`) passes the owner on ANY authentication, so the owner's OAuth bearer token shares an Item read-only **without a code**, although the same token is refused for every enforced rule and the docs promise "only the owner, with a code". |
| RA-11 cashier listed through branch_sync | **PARTIAL** | non-owner routes refused (reviewA B10, repairA RA11_*, review B: sm2 through `client.insert` of the child row, `client.set_value`, `savedocs` all refused, 0 rows, 0 User Permissions). **Same gap (RB54):** the owner's bearer token listed a cashier on a POS Profile without a code; the derived flow ran and created User Permissions; the row reads `AC-POS-PROFILE-ACCESS: update by capability:cashier.link_pos`, `auth_method=oauth`. |
| RA-12 wrong-code lock not atomic | FIXED | one Lua script (INCR + EXPIRE), SET NX replay marker. reviewA E01, repairA RA12_* PASS. The per-session counter promised in the plan is not implemented (Low; once a device is registered the code is not even judged without the device proof). |
| RA-13 copied cookie inherits the code | **NOT FIXED in the default state, PARTIAL with a device** | see section 3. |

D-054 / D-056 capability ids: default deny holds (`_granted` returns False; CAP1 PASS) but the ids in code (`cashier.link_pos`, `purchase.share_ro`, ...) are not the ids of the reviewed matrix (`CASH-LINK`, `PUR-SHARE`, ...); a mapping will be needed when the grant store is built (Low). The matrix's never-list (PARIS IT, cashier, Administrator, non-owner System Manager) is not encoded in `has_capability` yet (no grant exists, so no effect today).

## 3. RA-13 in detail (D-052 (1))

What works: a non-extractable WebCrypto P-256 key (generateKey extractable=false, IndexedDB), registration with a code, approval of new browsers from a registered one, revocation, bench `revoke_all_devices`, 5-minute window (cap 300), every security request must carry a fresh `X-Paris-Proof` (time +-120 s, single-use nonce, kid of an active device), and a plain copy of the cookie without a header is refused (repairA RA13_*, browser test, and review B "copy without a header" refused).

What does not:

1. **Binding is opt-in.** Until the owner registers a device nothing changes from WP3b: the developer's own run shows it (`reviewA E02b_documented_limit_a_copy_with_the_same_client_string_inherits_the_code_confirmed=PASS expected={'inherits': True}`, job 143336979811), and review B RB13a proved the role grant and the background job through a same-client copy (job 143449270513, log line 337). Only the go-live checklist in `PARIS_WP3_ROLLBACK.md` 3.2 asks the owner to register. D-052 says device binding is the primary protection and "shortening the window is not a substitute": in the code it is optional.
2. **The proof does not cover the body or the session, and a nonce is consumed only when a security check runs.** The desk signs EVERY non-GET `/api/` request (list refreshes, form saves, set_value), and those nonces stay valid for 120 s. RB13b: with the device registered, a copy of the cookie took the header of the owner's own ToDo `frappe.client.set_value` and used it on `frappe.client.set_value` of a User (victim disabled), and the header of a ToDo form save on `savedocs` of a User (Accounts Manager granted). Plan option 3 itself said "signature over method + path + body hash + time".
3. **The header (and the session) can be read by Administrator.** See NF-1.
4. **Script in the page uses the key.** Non-extractable means "cannot be copied", not "cannot be used": RB6.

## 4. New findings

| Id | Severity | Finding | Reproduction |
|---|---|---|---|
| NF-1 | **Critical** | Frappe's Recorder (`frappe.recorder.start/get`, Administrator only, not guarded by PARIS) records every request's headers and `form_dict`. Administrator (NOT the owner, signed in from the allowed address) recorded the owner's `Cookie` (session id), the TOTP code he typed into `paris_erp.stepup.verify`, and his `X-Paris-Proof` headers; with only that data Administrator took the owner's session (`get_logged_user` = owner, also from another client string) and, replaying the recorded proof of an ordinary ToDo set_value, **disabled a user as the device-bound owner**. The password was not recorded. sm2, cashier and PARIS IT are refused by Frappe. | run 46878023673, job 143449270513, log line 370 (`RB_REC_...=FAIL`, actual `seen: owner session id True, owner code True, proof header True; chain: session taken True, victim disabled with the recorded proof True`); header names recorded logged on the INFO line before it. |
| NF-2 | High | Device proof replay across bodies (section 3 item 2). Needs the header (NF-1, a same-origin script, a header-logging proxy). | job 143449270513, log line 343 (`RB13b_...=FAIL`). |
| NF-3 | High (class known) | RA-6 class defeats device binding: a Query Report `javascript` saved by Administrator ran in the device-bound owner's desk and its `frappe.xcall` was signed by his key; victim disabled. Report creation was `customisation_change allowed` (audit-only rule). | job 143449270513, log line 373 (`RB6_...=FAIL`, actual `the report's script ran: ok, victim enabled: 0`). |
| NF-4 | Medium | The capability path passes the owner without a step-up whenever he is not in a cookie session (OAuth bearer): POS Profile cashier list and read-only shares of Buying / Stock records without a code (RA-10 / RA-11 gap). The token must first be minted by the owner with a code, but it is long-lived and refreshable. | job 143449270513, log line 341 (`RB54_...=FAIL`). |
| NF-5 | Low | Plan items not delivered: per-session wrong-code counter (RA-12), bench reports `list_tokens` / `list_scripts` (RA-6/7/8). `PARIS Owner Device` is not in `PROTECTED_DOCTYPES` (its Property Setters / Custom Fields stay audit-only; its controller refuses every write that is not the step-up's, so no direct effect found). | code read |
| NF-6 | Info | `PARIS IT` role does not exist on the CI site (fixture user got no role): the PARIS IT persona was effectively a no-role user. | INFO line "roles missing on this site: PARIS IT" |

## 5. Test-change audit (02df311 -> d4189bf)

Verdict: **PASS** (no assertion or attack step removed or weakened). Every changed test file keeps the same number of checks (audit_pos 150, wp3b 47, review6..13 unchanged counts); every removed line is listed below with its replacement.

| Edit | Judgement |
|---|---|
| wp3b SU02 / SU03 600 -> 300 | Stricter, matches D-052 (5 minutes). SU03's name still says "ten minutes" (cosmetic). |
| review8 K03 "sm2 lists the designated owner account" ok -> ACCESS_OWNER_ONLY | Stricter (RA-11 policy). The "owner account is exempt from the cashier-role rule" behaviour K03 used to show is still covered: audit_pos R8_08 control "the designated account itself is listed" = ('ok', True), and the CASHIER_ROLES refusals of R8_08 / K03 still answer first. |
| audit_pos R8_08 control actor Administrator -> owner session | Only the positive control moved; every attack line (Administrator, another System Manager, chief accountant) is unchanged and still uses its own session. |
| owner_fixture.py, erp_api.insert / audit_pos insert / put, review6..13 `FX()` for POS Profile fixtures | Fixtures only: the helper returns Administrator's `S` while no owner is designated, the owner's session otherwise; no attack step calls it (all attack steps keep `S`, `SS[...]`, `R8[...]`). It adds `Accounts Manager` to the TEST owner by SQL and sets a temporary password (hash restored): test-only side effects, noted. review8 S02 / review9 D01 profiles are now made by the owner (the INFO text still says Administrator); the attacked step (first configuration by sm2) is unchanged. |
| review5:223 (file NOT changed) | Expected value unchanged ("denied"); with RA-11 Administrator may now be refused by the access rule instead of the cashier-role rule. The cashier-role rule is still observed answering first in the same run (R8_08 Administrator lists ... = CASHIER_ROLES). Coverage kept. |
| workflow 26ff43b timeout 100 -> 240 | Infrastructure, no assertion. |
| workflow `regression` / `only` / `sections` / `rollback` inputs; `R13_ONLY` env removed from review 13 | Defaults run everything; review 13 now always runs all its attacks (stronger). |
| rollback phase: `paris_stepup_window` 600, `password_reset_limit` 200, sed on archived step 0 S0_07 | Legitimate for a re-run of the old suites on the same site: 600 is the old code's own cap (old SU02 expects it); no old test asserts the reset rate limit (G03/G04 failed only with 429 because the first run used the daily quota, job 143336979811); S0_07 still asserts exactly 2 rows, now only of its own run (`TAG` = HHMMSS of that run), so a missing or duplicated row still fails. |
| reviewA_attacks.py | **Byte-identical**: blob `859a07955943f2bab09d4d32187222aec25acf05` at every commit f792ad0..d4189bf and on paris-reviewA @ 3886587; also printed by review B's first step. |

## 6. Rollback

Verdict: **PASS.** Review B's own rollback (job 143449270513, same step as the developer's plus checks): the 02df311 files are what every container runs (`rollback_every_container_runs_the_02df311_files=PASS`: sha1 of 8 files in backend, frontend, queue-short, queue-long, scheduler), the repair's modules are gone (`settings_read`, `jobproof`, `capabilities` -> No module named), old step 0 11/0, old WP3 39/0/2, old WP3b 47/0/2 (SU02 600) on the site the repaired code and the review B attacks had just used. Forward again (d4189bf back on the same site) migrates and reads its settings (`forward_again...=PASS`, jobproof canary all true).

Leftover `PARIS Owner Device`: the old code's migrate **removes the DocType record** (orphan) but **keeps the table and its rows** (`DocType row [], table [true], device rows [[[2]]]`); `frappe.get_meta` of it fails under the old code. Harmless for the old code (nothing reads it); on roll-forward the doctype is re-created over the kept table, so registered devices come back (a revoked device stays revoked). The doc's sentence "the table stays and is harmless" is right; it should add that the DocType record is dropped by migrate. The explicit mode row stays (`enforce`), and the old code reads it correctly. During a rollback every repaired protection (raw reads, device binding, job proof, fail-closed) is of course absent again.

## 7. Second run (9d1ce49)

Run 46883069786, job 143466949795 (head 9d1ce49) reproduced every result of the first run (same verdicts, new TEST users and new owner):

| Check | Run 2 | Log line |
|---|---|---|
| RB13a unbound copy inherits the code (role grant 200, 20-doc job disables the victim) | FAIL (attack worked) | 337 |
| RB54 owner bearer token lists a cashier and shares an Item without a code | FAIL (attack worked) | 341 |
| RB13b proof header of an ordinary owner request reused with a User body | FAIL (attack worked) | 343 |
| RB_REC Administrator reads session id, code, proof; takes the session (also from another client string); disables a user as the device-bound owner | FAIL (attack worked) | 370 |
| RB6 Report javascript by Administrator acts as the device-bound owner | FAIL (attack worked) | 373 |
| RB6b Web Form client script by sm2 | refused by **Frappe's role permission** (sm2 has no Website Manager), `HTTP 403 ... does not have doctype access via role permission for document Web Form`; my check expected the PARIS tag, so it prints FAIL, but the attack did NOT work: **not a finding**. The route stays open to Administrator and to a holder of Website Manager (not tested further). | 375 |
| RB_N neighbouring routes and personas (RA-1 spelling variants, RA-7 authorization code, RA-10 assignment, RA-11 three routes, PARIS IT / cashier) | PASS | 382 |
| RESULT paris_reviewB | pass=3 fail=6 (5 real findings + RB6b expectation) | 385 |
| rollback: old step 0 11/0, old WP3 39/0/2, old WP3b 47/0/2; every container runs 02df311; repair modules gone; forward again PASS | PASS | 610, 611, 639 |
| rollback leftovers | `DocType row [], table [true], device rows [[[2]]]`; old code: `get_meta` -> "DocType PARIS Owner Device not found" | INFO lines after 611 |

The first run's step "rollback verification" ended with exit 1 only because my own script called `get_meta` on the leftover doctype under `pipefail` (fixed in run 2, where the step is green); its two CHECK lines were PASS in both runs.

## 8. Known and out of scope (confirmed still documented)

review11 T01 / T02 and review13 X01 (WP6): FAIL in job 143336979811 exactly as recorded. RA-14 / RA-15: PROVEN by the PoC (ledger lines RA-14 / RA-15, D-056), awaiting the owner; not counted here.

## 9. Untested limits

- Production deployment: the CI uses frappe_docker nginx; whether a production proxy logs request headers (another NF-2 capture vector) is not known.
- RA-13 browser checks ran in headless Chromium only; other browsers / mobile not tested.
- RA-9 and RA-8 were not attacked beyond the developer's and review A's cases.
- RA-5: only the paths the developer's selftest and review B's job test drive; a job that a whitelisted method enqueues with a caller-controlled `job_name` was not searched for.
- PARIS IT persona not really exercised (role missing on the CI site).
- Data Import routes (N01 / I03 in the older suites) remain NOT TESTED.
- No full regression run by review B (the developer's run 46845606382 on identical app code is the evidence).

## 10. What the owner should decide (no fix was made by the reviewer)

1. NF-1: guard `frappe.recorder.*` (owner only, or refused in enforce mode) and strip `Cookie`, `X-Paris-Proof`, `otp` from anything recorded.
2. RA-13 / NF-2: make device binding mandatory once an owner is designated (refuse security actions until a device is registered), sign a hash of the body and the session id, consume the nonce on every signed request.
3. RA-6 / NF-3: decide whether Report `javascript`, Web Form `client_script` and the other code/HTML doctypes are brought forward from WP6 (they defeat the device key).
4. NF-4: the capability path must require the owner's own cookie session with a fresh step-up (same as `_owner_himself`), or refuse non-cookie authentication.
