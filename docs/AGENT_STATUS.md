# Agent status (branch paris-f-labels)

## F3 Bulk barcode labels (top-15 #6)
Done
* `labels_logic.py` (pure: sizes 40x25 / 40x30 / 38x25 / 50x30 / custom, EAN-13 vs Code128 as SVG, one label per piece, escaping, branch-scope decision).
* `labels.py`: `print_labels` (printable page), `label_rows` (JSON), native Print Formats `PARIS Labels PR/PI/ST` (jenv `paris_labels`, created by install / migrate).
* Tests first: `tests/paris/test_labels_logic.py`, `test_labels_stub.py` (pytest); `tests/paris/f3_runtime_attacks.py` (source `f3_labels_checks.src`; regenerate the base64 stub when the source changes).
* Doc: `docs/PARIS_LABELS.md` including the Xprinter label-size how-to (D-079).
No existing test was changed.
Left
* Runtime result of `paris-features` on this branch (gh run list -b paris-f-labels) - fixture details (POS Profile / Purchase Receipt creation on the CI site) may need adjusting.
* Purchase Invoice (update stock) path is implemented but has no runtime check yet.
* Real Xprinter test with the owner's model and label roll; optional `paris_season` Item field if the owner wants season not as an attribute.
