# Agent status (branch paris-f-import)

## F6 — data import from Sahl or any other program (G11, D-080, D-032 (5), D-097)
Done (tests first; see docs/features/F6.md): pure `import_logic.py` (native .xlsx reader/writer + .csv, mapping, Sahl preset template marked NOT confirmed, validation report, FIFO opening lots D-F10, safety rules), Frappe `data_import.py` (upload, set_mapping, preview, dry_run on a copy = rolled-back savepoint, commit all-or-nothing, reverse, runs log, presets), doctypes PARIS Import Run / PARIS Import Preset (owner-only), capabilities IMP-RUN / IMP-REVERSE / IMP-PRESET, tests `tests/paris/test_f6_import.py` (55 pass locally; all tests/paris/test_*.py 153 pass; ruff and audit_static clean) and `tests/paris/f6_runtime_attacks.py`, fake samples in `tests/paris/fixtures_f6/`.

Left / open:
- The runtime test could not run locally (no bench): read `gh run list -b paris-f-import` and fix what it shows (first suspects: Item variant insert with explicit item_code, Stock Entry "Material Receipt" with is_opening, Journal Entry Opening Entry accounts on the CI company, deleting items/customers linked to cancelled entries, which falls back to disabling).
- No desk page yet: the wizard is the whitelisted API (`paris_erp.data_import.*`); the screen belongs with the owner-home-screen feature (F35). Upload sends the file as base64 in the request (20 MB limit).
- The Sahl preset is a guess of typical headings; confirm it against a real Sahl export before go-live (the report and preview show every unmapped column).
- Season is stored only when the Item has a `season` field (feature F1, branch paris-f-seasons); otherwise a warning says so. Merge order: F1 first.
- Out of scope / decisions for Michael: cut-over date and how much history to bring (only balances and stock are imported, no invoice history); sign convention of Sahl balances is unknown (negative balances are warned, not blocked); branch split of lots is the pro rata proposal D-F10 (an assumption).
- Reverse leaves cancelled Journal/Stock Entries as history; attribute values added to an existing "PARIS Size/Color" attribute are not removed.
