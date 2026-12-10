# Agent status (branch paris-d075)

## R1: independent review (D-072) of D-075 part 1, D-076 agent, 10 Dec 2026
**Done**
- Reviewed `bb4e25f..44f74c3` against D-075 (origin/main master plan) and the CI runs for HEAD 44f74c3. No code changed.
- Report: `docs/reviews/R1_D075_part1.md`. **Verdict: FAIL.** Findings: 1 BLOCKER, 5 MAJOR, 8 MINOR.
  - B1: the sender can forge the receipt-confirmation fields (they are read_only in the form only), so the real receiver cannot record a shortfall.
  - M1: the keeper can submit Material Issue / Receipt / Repack in his own branch, with nothing logged.
  - M2: the write check looks only at the new state, so a keeper can rewrite another branch's draft he can read.
  - M3: cost in write responses and prints has not been checked.
  - M4: the keeper can read Project, which carries purchase cost.
  - M5: the attack tests are pure-function tests only, they are not in CI, and CI static is red (ruff E402 at cost_guard.py:23).
- Holding in the code: deny-by-default, the D-057 role allow-list, owner-only keeper assignment, and the receipt rule logic (apart from B1).

**Left (for the D-075 implementer, then a re-review)**
- Fix B1, M1 to M5. Wire `tests/paris/test_stock_keeper_logic.py` into CI. Write and run the live REST keeper attack script.
- Check the paris-audit run 48509768723 (integration was still running at review time) and the A2_I09 census for `paris_erp.stock_transfer.confirm_receipt`.
- Part 2 of D-075 (owner-only chain-wide stock permission) has not started.
