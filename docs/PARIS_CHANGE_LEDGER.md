# PARIS Master Change Ledger

The single record of every feature, fix and decision that changes the PARIS ERP code, and of what is in each integration build.
Decisions themselves live in `docs/PARIS_MASTER_PLAN.md` (D-numbers); this file tracks their code, evidence, review and build status.
**Rule (D-037): no change counts as administratively complete until its row here is updated.**

Repository: `michaeltadres-sudo/erp-foundation-eval`. Last full update: 29 Nov 2026 22:30 Cairo, by the lead.

## How to read the status

| Status | Meaning |
|---|---|
| `DEV` | Being developed on `paris-audit` |
| `IMPL` | Implemented on `paris-audit` with the developer's red/green runs; not yet independently verified |
| `VERIFIED` | An independent reviewer attacked this item and it held (item level). The whole build may still be NOT READY because of other items |
| `REOPENED` | An independent review found a defect in it; a fix is in progress (see the R-number) |
| `BUILD-n` | Included in integration build n on `paris-integration` (none yet). Being in a build does not mean the fix is approved (D-038) |

**Build states (D-038):** `CANDIDATE` (assembled, not yet reviewed as a whole) → `VERIFIED` (independent review of the build itself + full test suite passed) → `APPROVED-TEST` (Michael approved it as a trial version). A failed build is never rewritten: the problem is fixed and a new build is made. Production is out of scope.

**Rollback points:** each build gets a branch `paris-build-<n>` at its reference commit, never moved or deleted. Protected by GitHub ruleset `protect-builds` (id 28352356, created by Michael 29 Nov 2026 22:51, Active): targets `paris-integration` and `paris-build-*`; rules: restrict deletions, block force pushes (verified via the API by the lead).

## Branch map (as of 29 Nov 2026 22:30 Cairo)

| Branch | Head | Role |
|---|---|---|
| `main` | docs only (no app code) | Plans, decisions, this ledger. Never receives app code without Michael's approval |
| `paris-erp-app` (PR #1 → main) | eddb016 | Original app foundation. Fully contained in `paris-audit` |
| `paris-pos-api` (PR #2 → PR #1) | 6508ce5 | Cashier backend. Fully contained in `paris-audit` |
| `paris-pos-ui` (PR #3 → PR #2) | 89030ee | Cashier screen. Fully contained in `paris-audit` |
| `paris-audit` | 957d525 (moving) | **Development branch.** One linear stack of 133 commits on top of main, holding PR #1–#3 and every fix since |
| `paris-review2` | efda027 | Independent reviewer branch (reviews 2–8). Developers never edit it |
| `paris-review9` | 671c06f | Independent reviewer branch (review 9) |
| `paris-audit-wip` | 9948d9a | Old unfinished work from the billing stop (28 Nov); superseded, not in `paris-audit`. Keep as a record; do not build on it |
| `merge-test-pr1` | b275016 | Old merge test of PR #1 (rollback reference a2963064). Superseded |
| `paris-pos-api-red2` | — | Old red-evidence branch. Record only |
| `paris-integration` | 7a8cce4 (= main, docs only) | Integration/test branch for cumulative builds (D-038). Created 29 Nov 2026 22:45; Build 1 waits for review 10 and the architecture report |

## Ledger

Commit = the commit where the item became green on `paris-audit` (all are ancestors of the current head). Runs are GitHub Actions run IDs.

### A. Foundation and cashier features

| ID | Item | Decision | Commit | Developer evidence | Independent review | Status |
|---|---|---|---|---|---|---|
| F-01 | Custom app `paris_erp` on ERPNext 16.60.0 / Frappe 16.60.2 | D-004 | eddb016 (PR #1) | paris-erp runs | Audit D-024 | VERIFIED |
| F-02 | Drawer shortage/surplus posting at closing + lock index | D-019 | in PR #1 | 46109783866 (red 46109706413) | Audit D-024 | VERIFIED |
| F-03 | Cashier backend API (sale, return, offline sync, close shift) | D-011 | 6508ce5 (PR #2) | pos-api 55/0 | Audit D-024 | VERIFIED (functional) |
| F-04 | Cashier screen `/desk/paris-pos` incl. offline | D-011, D-022 | 89030ee (PR #3) | pos-ui 26/0 | Audit D-024 | VERIFIED (functional) |

### B. Cashier audit fixes (D-024 / D-025 / D-026 / D-027 / D-029)

| ID | Item | Decision | Commit | Developer evidence | Independent review | Status |
|---|---|---|---|---|---|---|
| AUD-1 | Sales only through the cashier screen (server-enforced) | D-025 #1 | b7a9db9 | 46149875165 | Reviews 2–9 | VERIFIED |
| AUD-2..8 | Credit bypass, self-approval, sync issue edit, credit limit via REST, refund of credit sale, malformed numbers, gift card concurrency | D-024 | 54e1959.. | 46142799134 (red 46142793075) | Review 2 | VERIFIED |
| AUD-9 | Branch isolation (deny by default) | D-025 #2 | b7a9db9 → 5b115a5 | 46149875165 | Reviews 2, 3, 9 | VERIFIED (other-branch count leak: R9-4) |
| AUD-10 | Branch manager limited to his branch | D-025 #3 | b7a9db9 | 46149875165 | Review 2 | VERIFIED |
| A04 / C07 | Refund to original payment mode; cumulative cash-out limit | D-025 #4, #5 | b7a9db9 | 46149875165 | Review 2 | VERIFIED |
| D26 | 1,500 EGP shift limit, closing through our screen, owner exceptions | D-026 | 37497a1 | 46152959742 | Review 2 delta | VERIFIED |
| D27-A | Two-person rule for cross-branch returns | D-027 | 6ad6795 | — | Final review 28 Nov | VERIFIED |
| D27-B | Daily exceptions digest at 00:15 Cairo, tamper protection | D-027 | 6ad6795 | scheduler 46164359300 | Final review 28 Nov, review 9 (E01) | VERIFIED |
| D29 | Mandatory discount reason above cashier cap | D-029 | 6ad6795 | 46162931384 | Final review 28 Nov | VERIFIED online; offline path NOT TESTED |

### C. Independent review findings

| ID | Item | Fix commit | Developer evidence | Independent review | Status |
|---|---|---|---|---|---|
| R2 (P01, B02, Q01–Q06, C01, A01, …) | Review 2 findings | 6ad6795 | — | Review 3 | VERIFIED |
| F1–F6 | API v1/v2 bypass, role combos, control changes, filler reasons, Pricing Rule, digest deadlock | de69c1b (app 5b115a5) | — | Review 4/5 | VERIFIED except F1b/F2/F4 → fixed below |
| F1b, F2, F4 | Dict-syntax aggregates, listed-user roles (allow-list per D-032), Arabic filler | 7cc1674 | red 46180593434 → 46182004318 | Reviews 6, 7 | VERIFIED |
| R6-1, R6-3 | Number card / chart leak of shift total; tatweel | 0f96506 | — | Review 7 | VERIFIED |
| R7-1, R7-2 | Customer onload dashboard; account balances | ea160cc | red 46193674696 → 46196268547 | Review 8 | VERIFIED |
| R8-1 | Child rows inserted into submitted documents (drawer) | 6d2d0ee → 6517e5e | red 46252207835 → 46252178588 | Review 9 (A01) | VERIFIED |
| R8-2 | POS Profile User direct listing | 6517e5e | same | Review 9 (B01) | VERIFIED |
| R8-3 | Customer Overview | 6517e5e | same | Review 9 | VERIFIED |
| R8-4 | Setup Mode expiry | 6517e5e | same | Review 9 (D01) | VERIFIED |
| R8-5 | Digest deletion | 6517e5e | same | Review 9 (E01) | VERIFIED |
| R8-6 | Rejections counted as mutual approvals | 6517e5e | same | Review 8 A01 rerun only | IMPL (no fresh attack in review 9) |
| R8-7 | Role profile edit errors visible | 6517e5e | same | Review 9 (B01) | VERIFIED |
| R9-1 | Shift status forced to Closed via PUT (escapes blind count and closing) | 4140336, 48a602e (tests ffd4034) | red 46301544135 → green 46311895928 | Review 10 (run 46322418929) | VERIFIED |
| R9-2 | Non-owner resets the owner account's password | 1eee1ee, 1fe780b (tests ffd4034) | same | Review 10 (run 46322418929) | REOPENED by R10-1, R10-3 |
| R9-3 | Figures grant follows the user ID through rename | 649e437, 5853679 (tests b8bf9ca) | same | Review 10 (run 46322418929) | VERIFIED |
| R9-4 | get_open_count leaks other-branch counts | ef64a9f (tests ffd4034) | same | Review 10 (run 46322418929) | REOPENED by R10-6 |
| R9-5 | before_request skipped on the legacy cmd route | 7b80ee6 (tests ffd4034) | same | Review 10 (run 46322418929) | REOPENED by R10-2 |
| R9-6 | download_template exports invoice rows to a blind cashier | 2cce97e (tests ffd4034) | same | Review 10 (run 46322418929) | REOPENED by R10-7 |

| R10-1 | Owner account takeover via reset_password_key written by non-owner System Manager/Administrator | 051a67a (allow-list on the owner record; also covers R10-3) (tests 811f916, e530f1b) | red 46325046555 → green 46328261418 | Review 11 | IMPL |
| R10-2 | cmd= on an /api/ path skips before_request rules | e243346 (tests 811f916, e530f1b) | red 46325046555 → green 46328261418 | Review 11 | IMPL |
| R10-3 | Administrator inserts an OAuth Bearer Token for the owner | 051a67a (tests 811f916, e530f1b) | red 46325046555 → green 46328261418 | Review 11 | IMPL |
| R10-4 | System Manager gives himself accounting roles / creates accountant / sets passwords (review10 D01) | D-041 design; WP3 enforcement | 4388220.. | review10 D01 PASS in 46571667378 | Review A | IMPL |
| R10-5 | Company history via printview/print HTML/template; Sales Register via Prepared Report / Auto Email Report | e0d525c (tests 811f916, e530f1b) | red 46325046555 → green 46328261418 | Review 11 | IMPL |
| R10-6 | linked_with leaks other-branch counts and names | 5cd3a11 (tests 811f916, e530f1b) | red 46325046555 → green 46328261418 | Review 11 | IMPL |
| R10-7 | Export/print variants for blind cashier (export_records empty, get_html_and_style doc=, multi-PDF) | 3e1f1c1 (tests 811f916, e530f1b) | red 46325046555 → green 46328261418 | Review 11 | IMPL |
| TI-1 | Static security check FAIL lines did not fail the CI job | 6e4feb7 (code), 92a576d (enforcement + planted-failure self-test) | red: reviewer run 46339115120 → green 46352300620 (self-test PASS) | Review 12 | VERIFIED (review 12, run 46363321017) |
| R13-1 | MCP call_method runs owner-account methods for a System Manager with an accounting role | d7cda68, 3697845, 376056b (tests 68233fb, cba8a26) | red 46401833624 / 46412749816 → green 46412772344 | Review A | IMPL |
| R13-2 | R12-1 static check misses comparison shapes (test) | 1935e40 | red 46401833624 / 46412749816 → green 46412772344 | Review A | IMPL |
| R13-3 | R12_03 row 'not a method path' always passes (test) | R12_03 assertion fix | red 46401833624 / 46412749816 → green 46412772344 | Review A | IMPL |
| R12-1 | Owner renamed via upper-case / trailing-space id (exact-string compare) | e7b1e43, 60834e6 (static check) (tests 25658df, d8aef30) | red 46367619111 → green 46377201762 | Review 13 | VERIFIED (review 13, run 46396946756) |
| R12-2 | map_docs / make_mapped_doc dispatch any whitelisted method (blind count + D-036) | 32f1510 (+ dispatch scan) (tests 25658df, d8aef30) | red 46367619111 → green 46377201762 | Review 13 | VERIFIED (review 13, run 46396946756) |
| R12-3 | /api/method/<m>/<anything> runs <m>, PARIS checks '<m>/x' | be9eb7d, 52b1c4f (tests 25658df, d8aef30) | red 46367619111 → green 46377201762 | Review 13 | VERIFIED (review 13, run 46396946756) |
| R12-4 | Owner's roles changed without editing his profile (role disable/merge, Module Profile, Property Setter) | — | — | — | IMPL by WP3 (review12 P01 PASS in 46571667378); Review A |
| R11-1 | sm2 enables email-link login + own Email Account, reads owner's key from Email Queue; reset-password commits before refusal | — | — | — | OPEN (root fix via D-041; interim fix below) |
| R11-2 | Merge-rename another user into the owner moves tokens/permissions | 863e574 (tests 70b1a76) | red 46352318761 → green 46352300620 | Review 12 | VERIFIED for merge/rename into owner; REOPENED by R12-1 (rename OF owner by case variant) |
| R11-3 | Guarded functions reachable under alias module names (frappe.tests.* etc.) | 72124b5 (+ alias scan CI) (tests 70b1a76) | red 46352318761 → green 46352300620 | Review 12 | VERIFIED (review 12, run 46363321017) |
| R11-4 | Jinja templates (Email Template, Print Format, Letter Head) run SQL reads | — | — | — | OPEN (root fix via D-041 OD-3) |
| R11-5 | Role Profile guard checks only the owner's first profile | ac0dd19 (tests 70b1a76) | red 46352318761 → green 46352300620 | Review 12 | VERIFIED (review 12, run 46363321017) |
| R11-6 | Administrator runs Stock Ledger report via query_report.run / Prepared Report | — | — | — | OPEN (root fix via D-041) |
| CC6a | Concurrency test matches bare '1213'/'1205' substrings (test defect) | 4d3d638 (tests 70b1a76) | red 46352318761 → green 46352300620 | Review 12 | VERIFIED (review 12, run 46363321017) |
| R10-8 | Gift card total and Version counts to non-owner System Manager | c6f30f1 (tests 811f916, e530f1b) | red 46325046555 → green 46328261418 | Review 11 | IMPL |

### D. Owner decisions implemented in code

| ID | Item | Decision | Commit | Developer evidence | Independent review | Status |
|---|---|---|---|---|---|---|
| D32 | Blind count, allow-list, manager blind while selling, mutual approvals visible, setup load | D-032 | ea160cc | 46198522029 | Reviews 8, 9 | VERIFIED |
| D33-1 | Company-wide counts hidden from cashier and branch manager | D-033 | 6517e5e | 46252178588 | Review 9 (H01) | VERIFIED (other-branch leak R9-4) |
| D33-2 | Exemption only for the designated owner account | D-033 | 6517e5e, e18c1db | 46252178588 | Review 9 | REOPENED by R9-2 |
| D34 | Owner-only figures grant, own branch only | D-034 | 3df81d3 | red 46262528181 → 46262520333 | Review 9 (G01, G02) | VERIFIED (R9-3, R9-4 open) |
| D35 | Blind while the user has an open shift; revoke holds; Data Import closed | D-035 | dceb416 | 46296204391 | Review 9 (G03, G05, G06) | REOPENED by R9-1 |
| K03/S02 | Review 8 expectations updated to D-033 (no attack step removed) | D-035 | 0ba2529 | review8 15/0 on dceb416 | Review 9 (diff read) | VERIFIED |
| ARCH-1 | Auth: before_request guards re-applied after token/API-key login (auth_hooks) | D-036, D-039 #1 | 75334b5 (tests f21e443) | red 46309811936 → green 46311895928; OAuth NOT TESTED (needs interactive consent) | Review 10 (run 46322418929) | VERIFIED |
| ARCH-6 | /api/v2/doctype/<money>/count refused for non-owner System Manager | D-039 #6 | 76b07b1 (tests c0288f9) | red 46309811936 → green 46311895928 | Review 10 (run 46322418929) | VERIFIED |
| ARCH-2 | Upgrade Gate CI job (scan, stale names, shadowed overrides, version pin, allow-on-submit, guarded-route changes, compat tests); no upgrade now | D-039 #2 | — | — | — | APPROVED, queued |
| ARCH-3 | Clean stale guard names + Upgrade Watch-list (nothing removed without proof and tests) | D-039 #3 | — | — | — | APPROVED, queued |
| ARCH-4 | Per-request cache in frappe.local only | D-039 #4 | — | — | — | APPROVED, timing pending (see conflicts) |
| ARCH-5 | Cashier bootstrap: stop full-company customer-balance scan; keep accuracy, sync, offline | D-039 #5 | — | — | — | APPROVED, timing pending (see conflicts) |
| WP0 | Test harness for the access batch (tests/paris/d041_fixtures.py, 3 workflow steps) | D-043 | 8e53f42 | no red by design; green 46417685967 (job 141844458860: paris_audit 152/0/9, paris_d041 7/0/1 — H08 owner 2FA session NOT TESTED until WP3b) | Review A | REVIEW A: NOT READY (RA-1..RA-13 open) |
| WP1 | Audit log fields + per-row hash + PARIS Audit Seal chain (sealer outside the sale, never waits) + verify_day + daily head file (CI artifact) + secret mask | D-043 | 6ffcd59 (+ 6e9575f, 989ca40, ee4659a, 2aa76b7; tests bc58e06) | red 46423581132 → green 46448500683 (job 141952266706: paris_audit 153/0/9, wp1 14/0/1) | Review A (check R8_10 fixture restore in 989ca40) | REVIEW A: NOT READY (RA-1..RA-13 open) |
| WP2 | access_control choke point, audit-only mode; audit fields as Data snapshots; narrowed DocShare rule | D-043, D-045 | 176cb8d, 03dd8df, e08f52f, 861ed4a, 68b235e, 46f7f51, d0c1afe, 55723a3, 0f59e06 (tests 20fdb33, e047ee1) | red 46455733828, 46520759430 → green 46534191615 (job 142255681614: paris_audit 153/0/9, wp1 14/0/1, wp2 13/0/1, wp2b 9/0) | Review A | REVIEW A: NOT READY (RA-1..RA-13 open) |
| WP3 | Enforcement (server side): users, roles, Role/Module Profile, User Permission, Custom DocPerm, sensitive DocShare, passwords/keys/2FA/impersonate owner-only; Administrator login only from admin_login_ips; mode flag + rollback doc (docs/PARIS_WP3_ROLLBACK.md) proven before enforcement | D-046 | 4388220 + fixes up to 9de276d (tests 9bb2403, 8b887e0; step0 e952597) | step0 46544636466 (11/0); red 46549287839 (wp3 6/17) → green 46571667378 (job 142384060942: paris_audit 153/0/9, wp3 39/0/2, review10 14/0, review12 9/0/1) | Review A | REVIEW A: NOT READY (RA-1..RA-13 open) |
| WP3b | Step-up 2FA for owner security actions (10 min, per session, bound to address+client, replay and rate-limited); lowering the mode needs reason + single-use 2-min ticket + immutable row; no API keys on the owner (OD-8); stepup_required bench-only | D-047 | cfb47cf, 4658858, f5c9084, 02df311 (tests 0787735) | red 46612667613 (wp3b 10/34) → green 46645903256 (job 142636954356: paris_audit 153/0/9, wp3 39/0/2, wp3b 47/0/2) | Review A | REVIEW A: NOT READY (RA-1..RA-13 open) |
| WP4..WP11 | Remaining access work packages | D-042 plan | — | — | — | NOT APPROVED |
| WP2-F1 | Renaming a user rewrites Link fields of PARIS Audit Log rows (Frappe rename updates every Link column): audit content silently changes and the chain raises false tamper alarms (8 bad_hash rows) | — | — | — | IMPL (861ed4a; RENAME01–03 PASS) |
| VER-L01 | review11 L01 (email-link login as owner) became NOT TESTED after WP3: the refusal of the link itself must be verified directly | D-047 (3) | — | — | Review A | VERIFIED by review A (end to end: no key cached, no mail queued; control user works) |
| PROD-XFF | Administrator address-spoofing (X-Forwarded-For) test on the real server's nginx before production | D-047 (4) | — | — | — | OPEN (pre-production condition) |
| UI-1a | Step-up 2FA (WP3b stepup) to be generalised beyond the owner for mobile approvals (noted by the UI-1 design) | D-050 | — | — | — | NOTE for later |
| UI-0 | Cashier screen stays desktop/tablet three-column; no change during security stages | D-049 (1) | — | — | — | DECIDED |
| UI-1 | Mobile follow-up and management version (owner, partners, activity managers, branch responsibles), flexible per-person permissions (person, activity, branches, data type, operations); company-wide data owner-only unless explicitly granted; same protection system, never an alternative route | D-048, D-049, D-050 | — | — | — | DESIGN delivered (docs/PARIS_MOBILE_FOLLOWUP_DESIGN.md, 1 Dec); parked until security stages + review A; 14 open owner decisions; implementation not approved |
| RA-1 | CRITICAL: a Property Setter on PARIS Settings.access_guard_mode (type/fieldname) makes mode() read audit; sm2 then grants roles, no reason/code/row (B02) | — | — | — | Review A run 46669461551 (job 142720384136) | IMPL at paris-audit d4189bf (lead verified job logs: run 46845606382 job 143336979811 full regression incl. repairA 76/0, reviewA 26/0, audit 153/0; rollback re-run 46867518347 job 143412711081 green); awaiting independent review |
| RA-2 | CRITICAL: the guard fails open when its own code raises; sm2 adds a virtual Custom Field on Has Role, guard errors, save goes through, no PARIS row (B04) | — | — | — | Review A run 46669461551 (job 142720384136) | IMPL at paris-audit d4189bf (lead verified job logs: run 46845606382 job 143336979811 full regression incl. repairA 76/0, reviewA 26/0, audit 153/0; rollback re-run 46867518347 job 143412711081 green); awaiting independent review |
| RA-3 | CRITICAL: a Property Setter on owner_account removes the designation; Administrator becomes owner without step-up (B03) | — | — | — | Review A run 46669461551 (job 142720384136) | IMPL at paris-audit d4189bf (lead verified job logs: run 46845606382 job 143336979811 full regression incl. repairA 76/0, reviewA 26/0, audit 153/0; rollback re-run 46867518347 job 143412711081 green); awaiting independent review |
| RA-4 | CRITICAL: Administrator deletes PARIS Settings (REST/client.delete/delete_items): designation, mode and limits gone, no row (B05) | — | — | — | Review A run 46669461551 (job 142720384136) | IMPL at paris-audit d4189bf (lead verified job logs: run 46845606382 job 143336979811 full regression incl. repairA 76/0, reviewA 26/0, audit 153/0; rollback re-run 46867518347 job 143412711081 green); awaiting independent review |
| RA-5 | HIGH: step-up bypassed through a background job run as the owner (bulk_update with >=20 docs) from a copied owner cookie without a code (B01) | — | — | — | Review A run 46669461551 (job 142720384136) | REOPENED: FIXED as specified but inherits RA-13 gap (RB13a). Review B NOT READY (branch paris-reviewB db75c6e, runs 46878023673/job 143449270513 and 46883069786/job 143466949795, lead verified) |
| RA-6 | HIGH: a non-owner's Client Script runs in the owner's browser and acts as him (B09; design puts this class in WP6) | — | — | — | Review A run 46669461551 (job 142720384136) | REOPENED: PARTIAL: Query Report javascript by Administrator runs in owner desk (RB6). Review B NOT READY (branch paris-reviewB db75c6e, runs 46878023673/job 143449270513 and 46883069786/job 143466949795, lead verified) |
| RA-7 | HIGH: Administrator mints an OAuth Bearer Token for a sensitive account (OAuth rule audit-only) = impersonation by another route (B06a) | — | — | — | Review A run 46669461551 (job 142720384136) | IMPL at paris-audit d4189bf (lead verified job logs: run 46845606382 job 143336979811 full regression incl. repairA 76/0, reviewA 26/0, audit 153/0; rollback re-run 46867518347 job 143412711081 green); awaiting independent review |
| RA-8 | MEDIUM-HIGH: admin_login_ips checked only at password sign-in; Administrator's bearer token / pre-existing API key work from any address (B06b/B07b) | — | — | — | Review A run 46669461551 (job 142720384136) | IMPL at paris-audit d4189bf (lead verified job logs: run 46845606382 job 143336979811 full regression incl. repairA 76/0, reviewA 26/0, audit 153/0; rollback re-run 46867518347 job 143412711081 green); awaiting independent review |
| RA-9 | MEDIUM: a refusal row is lost when reference_name >140 chars (whole deferred batch rolled back) (A01) | — | — | — | Review A run 46669461551 (job 142720384136) | IMPL at paris-audit d4189bf (lead verified job logs: run 46845606382 job 143336979811 full regression incl. repairA 76/0, reviewA 26/0, audit 153/0; rollback re-run 46867518347 job 143412711081 green); awaiting independent review |
| RA-10 | MEDIUM: read-only shares of money records not covered (e.g. Purchase Invoice) by the sensitive-share list (B08) | — | — | — | Review A run 46669461551 (job 142720384136) | REOPENED: PARTIAL: owner bearer token passes capability rules without code (RB54). Review B NOT READY (branch paris-reviewB db75c6e, runs 46878023673/job 143449270513 and 46883069786/job 143466949795, lead verified) |
| RA-11 | MEDIUM: sm2 lists a cashier on a POS Profile (audit-only field) and branch_sync creates User Permissions without an owner decision (B10) | — | — | — | Review A run 46669461551 (job 142720384136) | REOPENED: PARTIAL: owner bearer token passes capability rules without code (RB54). Review B NOT READY (branch paris-reviewB db75c6e, runs 46878023673/job 143449270513 and 46883069786/job 143466949795, lead verified) |
| RA-12 | LOW: wrong-code lock not atomic (7-8 of 24 parallel codes checked before the lock) (E01) | — | — | — | Review A run 46669461551 (job 142720384136) | IMPL at paris-audit d4189bf (lead verified job logs: run 46845606382 job 143336979811 full regression incl. repairA 76/0, reviewA 26/0, audit 153/0; rollback re-run 46867518347 job 143412711081 green); awaiting independent review |
| RA-13 | INFO: WP3b-L1 confirmed: copied cookie with same User-Agent from same address inherits the code; address is the only real binding (E02b) | — | — | — | Review A run 46669461551 (job 142720384136) | REOPENED: NOT FIXED by default (binding optional until a device is registered, RB13a); PARTIAL with device (signature does not cover body, nonce not always consumed, RB13b). Review B NOT READY (branch paris-reviewB db75c6e, runs 46878023673/job 143449270513 and 46883069786/job 143466949795, lead verified) |
| WP3b-L1 | Known limit: a copy of the owner's cookie used from the same address and same client string within 10 min after a code inherits it (binding is session+address+client, not a device key) | D-047 | — | INFO SU04c | Review A | OPEN (accepted limit, for review) |
| WP3b-L2 | Stolen session can send 5 wrong codes and lock the owner's step-up for 10 min (denial of service; bench reset documented) | D-047 | — | — | Review A | OPEN (accepted limit, for review) |
| AUD-HMAC | Audit hash is plain sha256: a row inserted by raw SQL/DB access before the next seal is sealed as genuine (insertions undetected; edits/deletes detected). Option: keyed HMAC with key outside the DB | — | — | — | OWNER DECISION |
| CI-1 | Integration CI: full regression on paris-integration, upgrade-from-previous-build test, rollback test, RC manifest, pinned RC image build (D-053) | D-053 | — | — | — | BUILT on paris-ci @ 4edad45 (verified by lead from job logs, run 46790643342): upgrade+rollback PASS (rollback restores identical data, audit 153/0, pos 55/0), RC image built and pushed to private GHCR with matching app file hashes, manifest produced (ready_for_independent_review=false because paris-audit suite 106 pass / 30 fail at in-progress Repair Round A commit b22b47d: new owner-only POS Profile rule refuses suite setup; not an upgrade effect). Last fix 4edad45 not re-run. Not merged; runbook not run on any server |
| CI-2 | Production transfer runbook + staging rehearsal incl. backup/restore (D-053 §7) | D-053 | — | — | — | DESIGNED, not started |
| NF-1 | CRITICAL (Review B RB_REC): Frappe Recorder (Administrator-only, not PARIS-guarded) records the owner's session cookie, typed 2FA code and device proof headers; non-owner Administrator took over the owner session and replayed a proof | — | — | — | job 143449270513 | IN REPAIR ROUND A2 (D-057) |
| NF-2 | HIGH (RB13b): cookie copy reuses the owner's device proof header with another body (user disabled, role granted) | — | — | — | job 143449270513 | IN REPAIR ROUND A2 (D-057) |
| NF-3 | HIGH (RB6): Report javascript runs in owner desk signed by his device key (code-doctype class, overlaps WP6) | — | — | — | job 143449270513 | IN REPAIR ROUND A2 (D-057) |
| NF-4 | MEDIUM (RB54): capability path lets the owner through any login method incl. bearer token without a code | — | — | — | job 143449270513 | IN REPAIR ROUND A2 (D-057) |
| A2 | Repair Round A2 (D-057): NF-1..NF-4, mandatory device binding + owner recovery, RA-5/6/10/11/13 gaps, RA-14, RA-15; WP6 T01/T02/X01 stay outside | — | — | — | — | IMPL COMPLETE incl. Review C fixes and D-062/D-063 at paris-audit 8ebd35c (lead verified final run 47306459887 job 144950620073: audit 153/0, reviews 2-10/12 0 fail, wp1-wp3b 0 fail, repairA 75/0/1 (RA13_browser superseded, documented), reviewA 26/0, repairA2 104/0/1, poc_expect 225/0, poc_a2new_expect 112/0, drill 76/0, 11/0, 1/0, 50/0; cashier suites green). Only expected FAILs: WP6 T01/T02/X01; reviewB RB13a (flag OFF residual), RB_REC (Administrator-only), RB6b (tag), RC_B01 B5/B6 (protocol change). Independent Review D started; round NOT READY until it passes |
| NEW-A2-1 | Owner can create a PARIS Figures Grant without a code (copied owner cookie could grant figures access) — from code reading, NOT proven | — | — | — | — | IN REPAIR ROUND A2 (D-062) |
| NEW-A2-2 | Frappe Flow Trigger run_as / Auto Repeat / automation may run as a stored user, possibly the owner — from code reading, NOT proven | — | — | — | — | IN REPAIR ROUND A2 (D-062) Lead rejected policy edit 6d8984b (AF03 accepted as PROVEN in audit mode): job identity never inherits owner powers in ANY mode (D-063 #6); developer told to fix code, red/green |
| NEW-A2-3 | PARIS IT role missing on the CI site (untestable persona) | — | — | — | — | PARIS IT persona built from design (no app fixture exists): 28 attacks all refused in enforce on a2head; NOT-PROVEN overall (Low); IT positive tests and combination rule not implemented/tested |
| PERM-UI | Owner permissions screen: one unified grant model (figures + PERM-1 + mobile categories + per-person limits), mobile-first, templates, before/after summary with code+passkey, effective-access preview, SoD checks, expiry and monthly review (docs/PARIS_PERMISSIONS_SCREEN_DESIGN.md) | — | — | — | — | DESIGN APPROVED (D-060, D-061); phase 1 starts after A2 + review |
| RC-1 | HIGH (Review C): non-owner System Manager stores JSON-quoted HTML in a desk Translation (sanitize_html skips JSON); script runs in owner desk, acts as owner, signs with WebCrypto device key; Translation listed CODE_INERT (NF-3 not closed) | — | — | — | job 144402430356 RC_X01-03 | OPEN, fix in A2 (approved NF-3 scope) |
| RC-2 | HIGH (Review C): RA-15 partial — cashier/branch manager read valuation via erpnext.stock.utils.get_stock_balance(with_valuation_rate) and get_incoming_rate (v1 and v2) | — | — | — | job 144402430356 RC_C01 | OPEN, fix in A2 (approved RA-15 scope) |
| RC-3 | MEDIUM (Review C): server still accepts WebCrypto keys without user verification as the desk primary, so a page script can sign silently (D-058 OD-A2-2 condition) | — | — | — | RC_X03 | IN A2 (D-062). Lead interpretation (consistent with D-058): binding flag OFF = code-only allowed only while the owner has no device; once any device exists only passkey (UV, op-bound, single-use) is accepted; WebCrypto v2 rejected for sensitive actions and new WebCrypto registration refused. Binding flag ON = passkey always (no code-only); switching ON remains Michael's decision after Review D Lead decision (D-064, no protection reduction): an owner whose only devices were WebCrypto keys retired by migration does NOT fall back to code-only; he must enrol a passkey through the first-device path (bench window + enrolment code) with an owner alert. Implemented at paris-audit cf8ce7d+ (NEW-A2-1 4a112cf, NEW-A2-2 f1dedfe, RC-3 cf8ce7d) |
| RC-4 | MEDIUM (Review C): inside an open first-device window a stolen cookie plus one phished code enrols the attacker's key (D-058 OD-A2-3 'no unprotected period') | — | — | — | RC_B02 | OPEN, fix in A2 |
| RC-5/6 | LOW (Review C): undelivered plan items (Redis scan, A2_G02-G05, pending-operation display, NF-3 Data Import route), loose P05 harness, narrow drill re-checks | — | — | — | — | OPEN |
| RD-1 | HIGH (Review D, paris-reviewD bc9911d, lead verified job 145131963781 RD_S1): non-owner System Manager creates/changes Scheduled Job Type (recorded only, not enforced) -> scheduler runs PARIS functions as Administrator (removed RA-15 cost permlevels; can stop sealer, digest, authority-expiry) | — | — | — | job 145131963781 | FIXED at paris-audit 4a7b52b (lead verified final run 47385624914 job 145225081051); awaiting Review E |
| RD-2 | HIGH (Review D RD_C1): sm2 edits/deletes the RA-15 cost Property Setters (not protected) -> cashier reads valuation/last purchase rate | — | — | — | job 145131963781 | FIXED at paris-audit 4a7b52b (lead verified final run 47385624914 job 145225081051); awaiting Review E |
| RD-3 | HIGH-class, owner decision (Review D RD_F1/W2/R3/R4): with binding flag OFF a copied cookie + phished code enrols a passkey; after recovery or revoke-all the holder of the lost phone (password + authenticator) re-enrols at once. Flag ON refuses all four | — | — | — | job 145108211355 | DECIDED D-065: option A, binding mandatory (flag ON by default); implementation pending (after usage reset) |
| RD-4 | MEDIUM (RD_R2): starting a recovery gives the owner no immediate desk alert (only digest) — completes the approved D-058 design | — | — | — | job 145108211355 | FIXED at paris-audit 4a7b52b (lead verified final run 47385624914 job 145225081051); awaiting Review E |
| RD-5 | LOW (RD_R5): recovery.complete not one transaction (delete_session commits); bench-only race leaves inconsistent state | — | — | — | job 145131963781 | FIXED at paris-audit 4a7b52b (lead verified final run 47385624914 job 145225081051); awaiting Review E |
| RD-6 | INFO (RD_E5/E6): emergency switches shell-only and sealed, but single operator, no owner alert, direct site_config edit of the binding flag leaves no row — OD-A2-6 design pending Michael | — | — | — | job 145108211355 | DECIDED D-066: two-person approval (Michael or Beshoy passkey), 4h max auto-restore, immediate alerts, sealed log, no single-person bypass; implementation pending (after usage reset) |
| RA-14 | NEW (found by PERM-1 designer, not yet confirmed by a test): PARIS Branch Authority can be created by a non-owner System Manager and is not in the access registry, so it can widen a manager's branch scope | — | — | — | — | IN REPAIR ROUND A2 (D-057) |
| RA-15 | NEW side channels of purchase prices (Item last purchase rate, buying Item Price, Supplier dashboard totals, Bin valuation) | — | — | — | — | IN REPAIR ROUND A2 (D-057) |
| PERM-1 | Capability matrix for POS cashier management and purchase/stock view/share/export, owner-granted per user/role, scoped by activity/branch/doctype, default deny, immediate revocation, full audit (D-054) | D-054 | — | — | — | DESIGN approved with owner answers (D-055, D-056); implementation inside Repair Round A |
| ARCH-7 | Company figures protection: Property Setter vs class override duplication | D-039 #7 | — | — | — | DEFERRED |
| ARCH-8 | Split api/pos.py and paris_pos.js | D-039 #8 | — | — | — | DEFERRED |
| ARCH-9 | Return loyalty via Loyalty Point Entry doctype instead of raw SQL | D-039 #9 | — | — | — | DEFERRED (separate project, full financial tests) |
| D36 | Company volume indicators owner-only, incl. non-owner System Manager | D-036 | 69caa06, 0ad6f50, 722c7cf (tests 60f97b4) | red 46301544135 → green 46311895928 | Review 10 (run 46322418929) | REOPENED by R10-4, R10-5, R10-8 |

### E. Approved but not started

| ID | Item | Decision | Status |
|---|---|---|---|
| P-01 | Drawer permissions P1–P6 (design only) | D-030 | Design approved in principle; implementation needs separate approval |
| P-02 | Security coverage assessment of the whole system | D-031 | Later phase |
| P-03 | Offline shift closing, offline customer list, local recovery | D-022, D-023, D-029 | Design after the review |
| P-04 | Mission 01 alerts | — | Approved in principle, not started |
| P-05 | **OFF-1 (open finding, from reading the code, NOT yet proven by a test):** `api/pos.py` bootstrap caches every enabled Customer (name, mobile, balance) on every cashier device, which D-029 did not approve without controls. To be proven or disproven by an actual test in the independent offline security review before any decision | D-029, D-067 | Open; test plan to be prepared |
| P-06 | D-067 study projects: OWNER LAB, PARIS AI, website, HR (Frappe HR), manufacturing (BELLA), mobile for every role, offline A/B/C + off-server backup, WhatsApp Cloud API sender, activity layer, sellability | D-067, D-068 | Study delivered 9 Dec; nothing approved for implementation |
| P-07 | D-069 approved studies: OWNER LAB (gated on A2 + review E), Frappe HR study + install in the test environment only, manufacturing study + one-model BELLA trial (fake data), PARIS AI study (no API key), per-activity mobile study, website study (no development), OFF-1 test + independent offline security review; legal-entity-aware activity design; BELLA internal/external sales and inter-entity accounting study | D-069 | Approved for study / test environment only; implementation needs separate approval |
| P-08 | D-071 release policy: green lane active (test branches / environments); yellow inactive until first go-live approved by Michael; red = Michael's approval; production pull-release design and the review file (6 points) to be delivered; studies on branch paris-study: 40feb16 (OFF-1 plan), c3ec06c (entity / BELLA design) | D-071, D-069 | Green active; review file pending |
| P-09 | **SUP-PL: Supplier profit-and-loss / supplier claim report** (Michael, 9 Dec 13:15–13:21). Purpose: at season end, claim from the supplier for pieces sold at a loss or at the purchase (wholesale) price. Rules stated by Michael: (1) count sales to customers (retail and external wholesale) whose sale price is at or below the piece's purchase cost; (2) EXCLUDE transfers and internal sales to the group's branches at wholesale price — never charged to the supplier; (3) purchase cost = the model's purchase price; if bought once, that price; if the model was re-bought, the price of the LAST purchase; (4) season = Summer / Winter set on the model in the purchase invoice (needs a season field captured at purchase); (5) two versions: owner version (everything incl. revenue, margin, totals) and supplier version WITHOUT any profit column but WITH, per piece: model, size, colour, quantity, purchase price, actual sale price (wholesale or loss), difference, claim total — self-explanatory so the supplier (often an intermediate wholesale office that does not remember its prices) can check it without asking; returns netted. Owner-only (D-034); the supplier version leaves only with Michael's action. Deterministic report (no AI); shares calculators with the leakage hunter (PARIS AI use case 1); build in the green lane on fake data after Review E | D-034, D-071, D-072 | Requirement recorded; not started |

## Integration builds

| Build | Integration commit | Source (`paris-audit`) | Items included | Full-suite runs | Independent review | Rollback point | Owner approval |
|---|---|---|---|---|---|---|---|
| — | — | — | none yet | — | — | — | — |

## Change log of this file

| Date | Change |
|---|---|
| 29 Nov 2026 | Ledger created from the master plan, the branches and the commit history (D-037) |
| 29 Nov 2026 | Build states and rollback rules (D-038); paris-integration created at 7a8cce4 |
| 29 Nov 2026 | Architecture audit delivered (docs/PARIS_ARCHITECTURE_AUDIT.md, pinned 957d525); ARCH-1 added |
| 29 Nov 2026 | D-039: ARCH-1..ARCH-9 recorded (approved / deferred) |
| 29 Nov 2026 | D-040: order confirmed; ARCH-4/5 moved to Build 2 |
| 29 Nov 2026 | Ruleset protect-builds active on paris-integration and paris-build-* (verified) |
| 30 Nov 2026 | R10-4 → D-041 design study (no implementation) |
| 8 Dec 2026 | D-065/D-066 test strategy (lead, D-064): own suites ported to passkeys and request-then-approve; byte-identical files run unchanged after the harness approves the bench request with the test owner's passkey through the real approval path (no CI bypass key); bootstrap immediate effect only while no owner was EVER designated (sealed history), closed for good afterwards |
| 8 Dec 2026 | paris-trial fast-forwarded 2aa76b7 -> 4a7b52b (test-only trial branch, D-064 technical decision) after devcontainer-check 47585768167 passed (cashier login, not admin, items, /desk/paris-pos opens, stock untouched, READY after restart). Known trial limits: browser check flags getpage 403 and paris_stepup.js asset 404 in the Codespace (owner step-up dialog asset not built there); cashier flow unaffected |
| 4 Dec 2026 | Review D fixes verified at 4a7b52b (run 47385624914 job 145225081051): audit 153/0, repairA2 111/0/1, reviewD 27/6 + race 3/0 (remaining FAILs only RD-3 flag-OFF and RD-6 — decided D-065/D-066, implementation pending), poc 225/0, a2new 112/0, drill 76/0, 11/0, 1/0, 50/0, cashier suites green. Work paused for the owner's weekly usage limit; resumes Tue 8 Dec after reset with D-065 + D-066 implementation, then Review E |
| 4 Dec 2026 | Review D (paris-reviewD bc9911d; runs 47352471023/47359242245, lead verified jobs 145108211355, 145131963781): NOT READY — RD-1, RD-2 High (fixing per D-064); RD-3 awaits Michael (binding flag); RD-4 Medium, RD-5 Low fixing; RD-6 emergency-switch gaps await OD-A2-6 decision. Revocation, rollback/restore, rename_grant_drop, NEW-A2-1/2 with flag ON, RC-3 server side, test-change audit all PASS |
| 4 Dec 2026 | A2 final verified at 8ebd35c; Review D started (fresh reviewer) |
| 4 Dec 2026 | A2 D-062/D-063 work verified by lead (final run 47253894570 job 144776224541 at e16268e): RC-3 K01-K10, NEW-A2-1 W01-W03 + PoC 112/0, NEW-A2-2 Y01/Y02 + PoC AF* NOT-PROVEN in both modes, drill 76/0, 11/0, 1/0, 50/0, cashier suites green. Open: paris_audit D34_03 (audit row shape, app fix chosen) and D36_04 (owner rename of a granted user fails closed; diagnose, narrowly scoped removal-only system flow if confirmed), A2_Y03/Y04 real_author detail (defer fix), Y05 control (test design). repairA RA13_browser superseded by passkey checks (documented policy edit). Lead technical decisions per D-064 |
| 4 Dec 2026 | D-064: standing directive — independent work without waiting; technical decisions by the lead with recorded reasons; approval still required for production/deploy/merge, owner powers or recovery, reducing protection, changing approved security decisions, irreversible or data-risk actions |
| 4 Dec 2026 | D-062: passkey + UV mandatory for sensitive actions (old WebCrypto key removed); NEW-A2-1/2 added to A2; new independent review D required (recovery, first device, revocation, restore/rollback, permissions, cashier, emergency switches) |
| 3 Dec 2026 | Review C (paris-reviewC 980ec40, runs 47144667737/47148317190, lead verified job 144402430356): NOT READY — RC-1, RC-2 High; RC-3, RC-4 Medium; recovery PASS; binding flag ON closes RB13a; NF-1, NF-2, NF-4, RA-14 FIXED; test-change audit PASS; rollback PASS |
| 3 Dec 2026 | D-059: Administrator trusted and held only by Michael (Administrator-only attacks = accepted residual risk); single-branch pilot after A2 + review, plan to Michael first |
| 3 Dec 2026 | PoC A2new: NEW-A2-1 PROVEN (Medium), NEW-A2-2 PROVEN (High), NEW-A2-3 PARIS IT attacks refused in enforce (Low); awaiting Michael |
| 3 Dec 2026 | D-058: A2 owner decisions (recovery conditions, passkey, first device without IP as primary, eval: owner-only, authority 7 days, emergency switches redesign); PoCs for NEW-A2-1/2 and PARIS IT test approved; binding stays OFF until recovery approved |
| 3 Dec 2026 | D-057: Repair Round A2 approved with 11 conditions; started |
| 2 Dec 2026 | Review B: NOT READY. RA-1..4, 7, 8, 9, 12 fixed; RA-5 inherits gap; RA-6, 10, 11 partial; RA-13 not fixed by default; new NF-1 (Critical, Recorder) NF-2, NF-3 (High) NF-4 (Medium); test-change audit PASS; rollback PASS |
| 2 Dec 2026 | Repair Round A implemented at d4189bf; only pre-existing WP6 items review11 T01/T02 and review13 X01 still FAIL (named as not in this round); 7 policy/fixture test edits listed for the reviewer; independent review started |
| 2 Dec 2026 | PERM-1 matrix delivered; RA-14 and RA-15 recorded as new (not in Repair Round A scope until Michael decides) |
| 2 Dec 2026 | D-054: RA-10/RA-11 amended; PERM-1 design started |
| 2 Dec 2026 | D-053 CI/RC design; CI-1 started, CI-2 designed |
| 2 Dec 2026 | D-052 decisions recorded; Repair Round A implementation started |
| 2 Dec 2026 | D-051 Repair Round A: RA-1..RA-13 in scope; rollback point paris-rollback-repairA = 02df311 |
| 1 Dec 2026 | Review A NOT READY (run 46669461551): RA-1..RA-13 open; test-change audit all PASS; VER-L01 verified; awaiting Michael before any fix |
| 1 Dec 2026 | WP3b final at 02df311; VER-L01 verified; review A started |
| 1 Dec 2026 | D-047: WP3b started; review A after WP3b; VER-L01 and PROD-XFF recorded |
| 1 Dec 2026 | WP3 final at 9de276d; R10-4 and R12-4 closed by enforcement (to be verified in review A); review11 L01 now NOT TESTED; T01/T02/X01 still open (WP6) |
| 1 Dec 2026 | D-046: WP3 started; WP3b needs a new approval |
| 1 Dec 2026 | WP2 final at 0f59e06 (green 46534191615); stopped, WP3 awaits Michael |
| 30 Nov 2026 | D-045: WP2 completion approved (scope only); stop after WP2 |
| 30 Nov 2026 | WP2 stopped on new finding WP2-F1 (user rename rewrites audit rows); 3 test bugs; owner false positives to explain |
| 30 Nov 2026 | WP1 IMPL at 2aa76b7; AUD-HMAC option recorded; WP2 started |
| 30 Nov 2026 | WP0 IMPL at 8e53f42; WP1 started |
| 30 Nov 2026 | R13 round IMPL at 376056b (green 46412772344 job 141827660689: paris_audit 152/0/9; only owner-decision items fail); WP0 started |
| 30 Nov 2026 | D-043: WP0–WP3b approved (staged); WP4–WP11 not approved |
| 30 Nov 2026 | Review 13 NOT READY; R12-1..3 VERIFIED; R13-1..3 added |
| 30 Nov 2026 | Access implementation plan delivered (docs/PARIS_ACCESS_IMPLEMENTATION_PLAN.md), awaiting approval |
| 30 Nov 2026 | R12-1..R12-3 IMPL at dde49d9 (red 46367619111; green 46377201762 integration job 141707417903, paris_audit 151/0/9; review12 7/2/1: P01 = R12-4, S01 = reviewer scan defect); review 13 started |
| 30 Nov 2026 | Review 12 NOT READY (run 46363321017); R11-3/5, TI-1, CC6a VERIFIED; R12-1..R12-4 added |
| 30 Nov 2026 | R11-2, R11-3, R11-5, TI-1, CC6a IMPL at 6747976 (red 46352318761; green 46352300620/46352303147/46352305696/46352308145; only D01, L01, T01, T02 red = owner-decision items); review 12 started |
| 30 Nov 2026 | Review 11 NOT READY (run 46339115120); R11-1..R11-6 + CC6a added; R11-2/3/5, TI-1, CC6a sent to developer |
| 30 Nov 2026 | D-041 design delivered (docs/PARIS_IT_ROLE_DESIGN.md), awaiting OD-1..OD-16 |
| 30 Nov 2026 | R10-1..3, 5..8 IMPL at df51ce1 (red 46325046555, green 46328261418/46329329075/46328266513/46328268867; only review10 D01 = R10-4 red); TI-1 recorded; review 11 started |
| 30 Nov 2026 | Review 10 NOT READY (run 46322418929); R9-1, R9-3, ARCH-1, ARCH-6 VERIFIED; R9-2/4/5/6 and D36 REOPENED; R10-1..R10-8 added |
| 30 Nov 2026 | Round delivered at paris-audit c3da39c (R9-1..6, D-036, ARCH-1, ARCH-6 → IMPL); runs 46311895928/46311902884/46311909250/46311916714 verified by the lead; review 10 started |

| 9 Dec 2026 | D-067 strategic directive and D-068 technical choices recorded; P-05 (OFF-1 open finding) and P-06 (D-067 study projects) added; roadmap study delivered |

| 9 Dec 2026 | D-069 recorded (legal structure, BELLA, study approvals and limits); P-07 added |
| 9 Dec 2026 | D-070 recorded: API-key exception for the test environment until 22 Dec (credit expiry / Max renewal); Fable-dependent work front-loaded |
| 9 Dec 2026 | D-071 recorded (three-lane release policy; D-070 unchanged); P-08 added; paris-study holds the OFF-1 plan (40feb16) and the entity / BELLA design (c3ec06c) |
| 9 Dec 2026 | A2 final evidence verified by the lead at paris-audit 65ad347: run 48154514289 job 147790174922 (A2 123/0/1, paris_audit 153/0/9nt, repairA 75/0/1, reviewA 26/0/1, poc_expect 225/0, poc_a2new_expect 112/0, drill rollback 76/0 + restored 11/0 + forward 1/0 + forward_full 50/0); remaining FAILs = earlier WP6 (review11 T01/T02, review13 X01), documented byte-identical-file gaps (reviewB RB13a/RB_REC/RB6b/RBZ, reviewC RC_B01/RCZ, reviewD RD00/RD_Y1 audit half/RDZ) and NEW wp3 L01 harness lock-out (owner login 401 after the bench sets an invalid owner id; L01/N01/N02/Z01 not run; port proposed, awaits decision); cashier runs 48154519700/48154525213/48154531265 success; 48137025911 explained (same file-gap FAILs). Review E (independent) started |
| 9 Dec 2026 | D-072 recorded (development/test autonomy on all files incl. RED; RED = production gate only; test-edit and security-decision limits); PARIS AI design V1 (14bd677) and V2 (c2e51ff) on paris-study, V3 and independent Fable design review in progress |
| 9 Dec 2026 | PARIS AI independent design review round 2 (4225237, paris-study): v2 owner-only prototype phase 1 and v3 R0 + data-quality monitor READY FOR IMPLEMENTATION in test (fake data); real data NOT READY by design; Activity AIs NOT READY (PARIS Activity, grant store, DM-31, DM-33); market expert MI-0 READY WITH CONDITIONS, MI-1..3 NOT READY (MK-1..MK-9). Open: N-1, MK-1 (High), MK-2 (High). Owner (04:16): all six priority use cases important (leakage hunter, stock rebalancing, weekly purchase drafts first; markdown, BELLA reproduction, 9 am message next) |
| 9 Dec 2026 | P-09 SUP-PL supplier claim report requirement recorded (Michael's rules: losses and at-cost sales only, internal branch transfers excluded, last purchase price, season from the purchase invoice, supplier version without profit) |
| 9 Dec 2026 13:25 | P-09 SUP-PL: Michael confirmed the LAST purchase price rule even when earlier lots were bought cheaper (goal: minimise project losses); add purchase invoice number and date next to each model in the supplier version |
| 9 Dec 2026 13:48 | P-09 SUP-PL rule CHANGED by Michael (supersedes the 13:25 last-purchase-price rule): cost of each sold piece = the actual cost of the purchase lot it came from, oldest first (FIFO, ERPNext FIFO valuation), so a loss on an older dearer lot is never hidden by a later cheaper purchase; owner version shows lot cost and, beside it, the last purchase price; supplier version shows lot cost with the purchase invoice number and date. ADDED: a separate price-drop compensation table — when the same supplier lowers the price of a model, the remaining unsold stock bought at the old price × the price difference, for Michael to claim by agreement with the supplier |
| 9 Dec 2026 | Review E (independent, Fable; paris-reviewE 6ca3b06, docs/PARIS_REVIEW_E.md): verdict NOT READY (narrow) — 0 Critical, 0 High; developer evidence reproduced (run 48206457421: A2 123/0/1, poc 225/0, drill all pass); cashier runs success. Findings proven by failing checks (run 48293802677 job 148267814880, confirmed in 48293901545; RESULT paris_reviewE pass=10 fail=6, verified by the lead): RE-1 Medium (non-owner System Manager changes site time_zone → 4 h lowering stretched, recovery delay shortened; RE06/RE06b/RE11), RE-2 Medium owner decision (owner can set guard mode audit from the desk outside D-066, no deadline, no approver alert; RE07), RE-3 Medium (approver replaced inside an approved audit window; RE09), RE-4 Low (a refused disable still signs the user out; RE10). wp3 L01: no app defect; port recommended (RE08/RE08b pass). Next: fixes RE-1, RE-3, RE-4 and the L01 port under D-072; RE-2 to Michael |
| 9 Dec 2026 14:54 | D-073 recorded: RE-2 option B (owner's desk lowering kept but under D-066 limits: 4 h, approver alert, sealed rows) |
| 9 Dec 2026 14:57 | OFF-2 (requirement, agreed by Michael): restore must not lose synced offline/online sales made after the last backup — (1) cashier device keeps a copy of every synced invoice for 7 days and re-sends after a restore (client_uuid dedupe prevents duplicates; whether the device currently deletes synced items is UNVERIFIED); (2) hourly backups plus binlog point-in-time recovery; (3) encrypted off-server backup and a monthly restore test on a spare server; (4) red-lane: any real-data restore needs Michael's approval; (5) test: sell, restore an older backup, prove no invoice is lost. Part of the independent offline security review and the backup design before the pilot branch |
| 12 Dec 2026 04:31 | D-100 recorded: F14 supplier shortage rules (short qty never enters stock; claim on the supplier settled financially only by a credit note or approved settlement document linked to the claim; no double deduction; late arrival of the short goods after a deduction must not give a double benefit; 8 mandatory tests). Design and test decision only, not merge or production. Implementation on paris-f-season-pack |
| 12 Dec 2026 05:20 | Decision numbers corrected: Claude's D-098 (OFF-1 option A), D-099 (two backup locations), D-100 (6-hourly backups + point-in-time recovery), D-101 (standby server) renumbered D-102, D-103, D-104, D-105 because Claude Duet had already used D-098–D-100 (its rows keep them); content unchanged |
| 12 Dec 2026 05:11 | D-106 recorded: Michael's conditions on D-104/D-105 (continuous log streaming, consistency checks after restore, replication comparison, standby-down policy, split-brain guard, mandatory failure tests, independent review B5); approval for study, design and testing only; no server rental or production change without cost, plan and approval |
| 12 Dec 2026 14:15 | D-107 recorded: standby-down policy = degrade (keep selling, immediate owner alert, period marked not protected); default of the owner setting |
| 12 Dec 2026 14:20 | D-108: remaining 21 features moved to Claude Duet; queue keeps B4/B5 and all reviews/fixes. Duet's first 13 features done (F7–F18 set), reviews pending in the queue |
| 13 Dec 2026 07:06 | D-109 recorded: F14 unlinked late receipt after a credited shortage is accepted and the season file marked for review (Michael); runtime checks added on paris-f-season-pack |
| 13 Dec 2026 07:14 | D-110 recorded: F28 campaigns reach every customer until he says stop (Michael, after the PDPL warning); every queued message ends with a stop line; legal review before real customers; tests on paris-f-occasions |
| 13 Dec 2026 18:15 | D-111: API credit used up; queue paused; RB4 and B5 handed to Claude Duet (independent: it did not build B1–B4); Duet's own features await Claude/next credit for review |
| 13 Dec 2026 22:25 | D-112: Gemini whole-system review (not ready for real use; top-10 risks) turned into hardening tasks H1–H4 for Claude Duet; merge + full regression + production rehearsal (approval) before any pilot |
| 14 Dec 2026 01:42 | D-113 recorded: F25 cash handover over the branch cash is kept and the owner alerted instead of refused (Michael, after V25); tests on paris-f-cash-handover |
| 15 Dec 2026 12:36 | D-114–D-119 recorded (Michael accepted all proposals, with D-114 changed by him: Accounts Manager all-branches view is a permission he switches on/off). Implementation on paris-h-cross-surface, paris-h-offline, paris-f-expenses and the Permission Rule validation; D-116/D-117 keep current behaviour |
| 15 Dec 2026 | D-114, D-115, D-118, D-119 built and tested (green paris-features/erp/pos-api): D-114 on paris-h-cross-surface 3d04068 (ACC-ALL-BRANCHES); D-115 on paris-h-offline 37621ce (device clock, 5-min owner setting); D-118 on paris-f-approvals 3b276e6 (NOT_HIS_BRANCH on Permission Rule; carry at merge); D-119 on paris-f-expenses 52e038f (EXP-DESK, EXP-DESK-REPORT). R29 free-Gemini calibration: 1 of 3 known bugs found; claims 5 and 6 proven and fixed on paris-f-approvals. Independent review of these changes still to do |
| 16 Dec 2026 02:35 | RF37 by Claude: PASS WITH FIXES. D-120: back-office/wholesale invoice discounts get per-person caps via permissions (task F37b for Duet) |
| 16 Dec 2026 02:45 | RF25 by Claude: PASS WITH FIXES. D-121: handover shortage = receivable on the sender, deducted from pay (task X25 for Duet) |
| 16 Dec 2026 18:45 | D-122: campaign code percent applies above the cashier cap (Michael option A); folded into X28 |
