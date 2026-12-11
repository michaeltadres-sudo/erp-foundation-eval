# AGENT STATUS (branch paris-f-monthclose)

## F17 PRE-MONTH-CLOSE CHECKLIST (D-083), built by Claude Duet (D-094) from paris-audit f157429

Done
- Tests first: `tests/paris/test_month_close_logic.py` (red commit 13526f2), `tests/paris/f17_runtime_attacks.py` (committed before the code).
  One change to my own new pure test before it was ever green: its ACTIONS reader read `B.MANAGER_ROLE` as its module name (a reader bug, no
  check loosened).
- `month_close_logic.py` (pure: lines, defaults, feature registry, scoping, waivers, close / reopen plans), `month_close.py` (Frappe side:
  counters, `checklist`, `close_month`, `reopen_month`, `explain_cash_difference`, the Accounting Period guard), desk page `paris-month-close`
  (Arabic, RTL), PARIS Settings field `month_close_blocking` (owner only through `limits.MCL_OWNER_FIELDS`, step-up, reason, logged), hooks.
- The lock is ERPNext's Accounting Period with no exempted role (why not the frozen date: docs/features/F17.md). Proven on the real site:
  Sales Invoice, Payment Entry, Journal Entry, Stock Entry dated in the closed month are refused for an accountant, Administrator and the owner.
- D-097: `permission_rules.py` and the PARIS Permission Rule doctype copied byte-identical from `paris-f-cheques` (F10); actions MCL-VIEW,
  MCL-EXPLAIN, MCL-CLOSE, MCL-REOPEN. A Grant for close / reopen does not replace the owner's step-up ([OWNER_STEPUP]).
- No new doctype (no new DocShare / Version / child-row surface). No core change.
- `docs/features/F17.md`.

Left
- Open questions for Michael: may anyone but him close a month (that person would have no step-up code)? Should he keep a bypass for posting
  in a closed month (today nobody has one)?
- F12 / F4 lines use guessed doctype names (`PARIS Expense`, `PARIS Stocktake`), read through the meta; check them when those features merge.
  When F7 / F9 / F10 / F13 merge, their lines switch on by themselves (feature detection); their counts were written from their doctypes only.
- When F10 merges, `permission_rules.py` and PARIS Permission Rule arrive twice with the same bytes (no conflict expected).

Not tested
- The F7 / F9 / F10 / F13 counters against those features' real data (only "missing" and a simulated source are tested here).
- Two closes of the same company at the same second (the Company row is locked `for update`, not exercised concurrently).
- The page in a real phone browser (the server answers are tested; the JS is not run in CI).
