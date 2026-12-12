# Agent status — paris-f-cashflow (F26, Claude Duet)

## Done
- F26 30-day cash flow forecast (D-085): `cashflow.py`, `cashflow_logic.py`, phone page `/paris-cashflow`, owner minimum balance
  (`cashflow_min_balance`), D-097 action `CASHFLOW-VIEW` (owner only by default), fixed D-036 / branch-staff guards. Docs: docs/features/F26.md.
- Tests: tests/paris/test_cashflow_logic.py (pure), tests/paris/f26_runtime_attacks.py (runtime).

## Left
- Wire employee advances (F16), payroll and fixed obligations (F34) when they exist; owner alert (F20 / F35 link).

## Not tested
- Real browser rendering of /paris-cashflow on a phone (the page render is tested server-side: status, CSP nonce, no figure in it).
- Multi-currency companies; F10 / F12 / F7 sources on a merged build (absent on this base, feature detection only, logic unit-tested).
