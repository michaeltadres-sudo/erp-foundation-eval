# AGENT STATUS (branch paris-h-offline)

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
