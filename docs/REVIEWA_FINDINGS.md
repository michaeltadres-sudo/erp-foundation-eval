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

## Findings
(filled in as findings are confirmed)
