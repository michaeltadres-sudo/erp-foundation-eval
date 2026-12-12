# Agent status — F35 owner home screen (branch paris-f-owner-home)

## Done
- /paris-home page (Arabic RTL, phone-first, installable: manifest + icons), one GET call `paris_erp.owner_home.get_home`, owner only (fixed,
  D-036), refusals logged, opens on the owner's login; cards for sales vs last week, cash/bank and differences, approvals, alerts, shortcuts.
- Feature detection of F7, F10, F15, F19, F25 (and F29 / B4 by an `owner_home_card()` contract); absent ones skipped cleanly.
- Tests: tests/paris/test_owner_home.py, tests/paris/f35_runtime_attacks.py. Docs: docs/features/F35.md, docs/design/owner_home.md.

## Left
- F29 / B4: expose `owner_home_card()` when they are built (see docs/features/F35.md, merge points).
- Michael's review of the layout (D-089 asked for a mockup first).

## Not tested
- The cards of F7/F10/F15/F19/F25 with those branches merged (they are absent on this branch; only their absence is tested).
- Installing on a real phone (Chrome / Safari "Add to Home screen") and the 10-second reading; no screenshots.
- A real backup file (CI has none: the backup line shows red).
