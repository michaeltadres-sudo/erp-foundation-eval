# AGENT STATUS (branch paris-f-anomaly)

## F15 ANOMALY DETECTION (D-083), built by Claude Duet (D-094) from paris-audit f157429

Done
- Tests first: `tests/paris/test_anomaly_logic.py` (red commit 9ef861e, then green) and `tests/paris/f15_runtime_attacks.py`.
- `anomaly_logic.py` (pure rules), `anomaly.py` (run, visibility, route guard, settings guard), doctypes PARIS Anomaly / PARIS Anomaly Person,
  PARIS Settings fields (owner only), daily job 07:30, desk alert + queued WhatsApp count, `permission_rules.py` (D-097, same file as F10).
- Fable design review after the first push: 3 blockers and 7 should-fix points, all fixed in 361d7c1 with a runtime check each
  (blank setting = change; defaults on a fresh install; Administrator / System Manager refused on every route; lookups by filters refused;
  branch rules; opening stock only in setup mode; flat discounts; closings bounded; run count for Michael only).
- `docs/features/F15.md`.

CI
- paris-features run 48782883705 on 450d273: green, 110 checks.

Left
- Phone screen for the list (server method `anomaly_list` only today).
- The merge with F7 / F8 / F10 must keep one copy of `permission_rules.py` and the before_request list.

Not tested
- A stock receipt listed as a cost row outside setup mode: the CI site runs in setup mode, so only the setup-mode path (receipt not listed) ran; the outside-setup path is covered by the pure test only.
- Shifts (POS Opening Entry) on the CI site; time-zone edges around midnight beyond the pure test; a stocktake (no doctype yet).
