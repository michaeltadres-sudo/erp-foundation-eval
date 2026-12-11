# Agent status (branch paris-f-labels)

## F3 Bulk barcode labels (top-15 #6)
Done
* `labels_logic.py` (pure: sizes 40x25 / 40x30 / 38x25 / 50x30 / custom, EAN-13 vs Code128 as SVG, one label per piece, escaping, branch-scope decision).
* `labels.py`: `print_labels` (printable page), `label_rows` (JSON), native Print Formats `PARIS Labels PR/PI/ST` (jenv `paris_labels`, created by install / migrate).
* Tests first: `tests/paris/test_labels_logic.py`, `test_labels_stub.py` (pytest); `tests/paris/f3_runtime_attacks.py` (source `f3_labels_checks.src`; regenerate the base64 stub when the source changes).
* Doc: `docs/PARIS_LABELS.md` including the Xprinter label-size how-to (D-079).
No existing test was changed.
Result: `paris-features` run 48779520587 on paris-f-labels = success (unit + 24 runtime CHECKs, incl. attack checks: branch scope for receipts / transfers / print format, no buying price, draft, guest, bad size).
Notes
* Pushes to this branch did not start `paris-features` by themselves here; it was started with `gh workflow run paris-features.yml --ref paris-f-labels`.
* The jenv hook `paris_labels` is loaded (hook present) but not visible as a Jinja global on the CI site; the Print Formats therefore fall back to the whitelisted `labels_fragment` via frappe.call (same checks). The runtime check runs it under a werkzeug request because the console has none.
Left
* Purchase Invoice (update stock) path is implemented but has no runtime check yet.
* Real Xprinter test with the owner's model and label roll (docs/PARIS_LABELS.md has the setup steps); optional `paris_season` Item field if the owner wants season not as an attribute.
* Browser-level check of the printed page (barcode scannability) on a real label.

## RF3 review of F3 (paris-f-labels)
Done: docs/reviews/RF3_labels.md written. Verdict FAIL (D-093): F1 labels permission hard-coded, not a D-097 capability; F2 attack checks pass on wrong errors (vacuous, e.g. 'wrong error: ' counted PASS); F3 price row ignores uom/min_qty, Stock Entry uses qty not transfer_qty. No cost leak or cross-branch read found; core untouched.
Left: F3 author fixes and a re-review.
