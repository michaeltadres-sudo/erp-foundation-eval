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

Fable review (11 Dec, static, B1-B3 + should-fix + test gaps): fixed, tests first (commit 982f549 red, then the fixes)
- B1 a foreign Accounting Period (even with an exempted role) is no PARIS close ([PERIOD_OVERLAP] names it); is_locked / page read only our
  period; other periods over a PARIS-closed month: no exempted role (anyone), insert / change by the owner only; REST / set_value / delete /
  delete_items / Closed Document row routes tested.
- B2 / B3 guard_document on every locked doctype (ERPNext's period-closing list + POS Invoice / Opening / Closing): save, submit, cancel,
  update after submit, re-date and delete in a closed month refused ([MONTH_CLOSED]), Administrator and owner included; amend refused.
- Should-fix: failing probe -> errored and open; guessed F12 / F4 status words checked against the field; new blocking line pos_unposted;
  F17.md step-up wording, waived drafts (on_trash guard, tested).
- Changed checks (D-072, reasons in commit 982f549): failing probe test, wider-foreign-period test (both stricter), default blocking set
  (+pos_unposted), explain_in_closed_month_refused now uses a real PARIS lock.

Left
- Open questions for Michael (F17.md): Accounting Periods owner-only; a branch manager explaining his own shift's difference (allowed today);
  payment reconciliation in a closed month (refused today); closing months out of order (allowed today); anyone else closing; an owner bypass.
- F12 / F4 lines use guessed doctype names (`PARIS Expense`, `PARIS Stocktake`), read through the meta; check them when those features merge.
  When F7 / F9 / F10 / F13 merge, their lines switch on by themselves (feature detection); their counts were written from their doctypes only.
- When F10 merges, `permission_rules.py` and PARIS Permission Rule arrive twice with the same bytes (no conflict expected).

Not tested
- A Landed Cost Voucher through its full ERPNext save (the PARIS guard is called directly; ERPNext's validate hook covers it as well).
- Payment reconciliation and a shift that spans the month end against a closed month (behaviour documented, not run).
- POS Invoice consolidation (the unposted line is proven with a closing marked Failed; the POS Invoice query is the same filter shape).
- The F7 / F9 / F10 / F13 counters against those features' real data (only "missing" and a simulated source are tested here).
- Two closes of the same company at the same second (the Company row is locked `for update`, not exercised concurrently).
- The page in a real phone browser (the server answers are tested; the JS is not run in CI).
