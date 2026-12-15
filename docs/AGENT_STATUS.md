# AGENT STATUS (branch paris-h-offline)

## D-115 DEVICE CLOCK AT SYNC (owner decision 15 Dec 2026; design and test only), built by Claude Duet on top of H3

Done
- Tests first 5eaae70 (pure PU29*, runtime d115_* in `tests/paris/h3_runtime_attacks.py`; test devices now stamp device_now on every
  sync, D-072 reason in each changed helper: h3, pos_api_test, audit_pos, review4_attacks): red run 49548138103 (25 pure + 11 runtime FAIL,
  every older H3 check PASS).
- Code 37621ce: `pos_logic.device_clock_problem`, `api/pos.py _check_device_clock` (DEVICE_CLOCK_MISSING / SKEW / BACKWARDS -> review,
  Sync Issue Timestamp, the existing one owner alert per issue, D-116 unchanged), PARIS Settings `offline_clock_tolerance_minutes`
  (default 5, permission level 1, a logged limit), `paris_pos.js syncNow` stamps device_now.
- Green on 37621ce: paris-features 49549705207 (93/93, unit PASS), paris-erp 49549787983, paris-pos-api 49549791927 (132, 0 FAIL),
  paris-pos-ui 49549796111 (45, 0 FAIL).
- Docs: `docs/reviews/H3.md` (question 1 answered by D-115, D-116 noted, "D-115 follow-up" with the rule, threshold reasons, before /
  after table), `docs/PARIS_POS_API.md` sync section and error table.

Left
- Merge / production: not approved (D-115 is design and test only). Independent review of this change.

Not tested
- A clock set wrong for a sale and set right again before the sync (not detectable by this rule; documented limit); a forged payload;
  a wrong browser clock in the real screen (U17 runs with a right clock); device and server in different time zones.


## H3 OFFLINE END-TO-END (Gemini risk 3, pre-pilot hardening D-112), built by Claude Duet from paris-audit d51a473

Done
- Tests first: `tests/paris/h3_runtime_attacks.py` (real HTTP, 73 checks), red commit a5d2244 (run 49168447455), test-only update
  b98ab19 (reasons in its commit message; no check weakened).
- Fixes 175a7a9 and 7b10bb1 in `api/pos.py` and `exceptions_report.py`: owner alert + audit row for every Sync Issue, locking stock
  read, resend of a held sale stays in review, deadlock / lock-timeout answers, a resend racing a posted sale answers retry.
- Per-risk verdicts and evidence: `docs/reviews/H3.md` (R1 duplicates DISPROVEN, resend second issue PROVEN; R2 loss DISPROVEN, wrong
  answer PROVEN; R3 DISPROVEN; R4 oversell DISPROVEN, wrong label PROVEN; R5, R6, R8 DISPROVEN; R7 PROVEN).
- Green on 7b10bb1: paris-features 49170528247 (73/73, unit PASS), paris-erp 49171103427, paris-pos-api 49171105748 (131/131).
- `docs/PARIS_POS_API.md` sync section updated (owner alert, retry and review answers).

Left
- Owner decisions listed in `docs/reviews/H3.md` ("For Michael"): clock-skew measurement, alert volume, offline returns /
  exchanges / closing design (A13.3, A13.6), freezing held sales.
- Marking H3 done in agent/queue.json on main (left to the session, by its brief).

Not tested
- Browser offline queue (IndexedDB / service worker); offline returns, exchanges and closing as features (not designed);
  a shift across midnight; more than two concurrent tills per branch; the deadlock check against the pre-fix code (run cancelled);
  email delivery of the owner's alert.
