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
Done: docs/reviews/RF3_labels.md written. Verdict FAIL (D-093): F1 labels permission hard-coded, not a D-097 capability; F2 attack checks pass on wrong errors (vacuous, e.g. 'wrong error: ' counted PASS); F3 price row ignores uom/packing_unit (Minimum Qty), Stock Entry uses qty not transfer_qty. No cost leak or cross-branch read found; core untouched.
Left: F3 author fixes and a re-review.

## F3 fixes after RF3 (paris-f-labels, round 1)
Done (tests first in tests/paris/test_labels_logic.py and f3_labels_checks.src; no old test weakened, no old test changed; the only edit to existing runtime-check helpers is making `raises` / `step` / `refused_print` strict, reason: RF3 F2 showed they passed on the wrong error):
* F1: capability `STK-LABELS` in capabilities.py with `decision()` / `set_decision()` (grant / ask / block per person, stored as a user default until the owner permissions screen brings the grant store). Roles are only the default; `ask` is a refusal until the approvals inbox exists; branch isolation stays fixed and also binds a granted user. Runtime checks: blocked, ask, role-less granted user (own branch only).
* F2: `raises` returns True only for the expected exception class AND message text; `step` passes only on `True`; `refused_print` accepts only PermissionError; new checks: own receipt via print format, labels refusal through the jenv method, missing doc = same refusal as foreign.
* F3: `labels_logic.pick_price` (stock UOM / no packing_unit (Minimum Qty) / no batch / no customer / in date; latest valid_from, then modified); `label_qty` uses `transfer_qty` for Stock Entry; runtime checks with Box UOM + min_qty rows and a 1 Box transfer (12 labels).
* F4: role gate first, missing document gives the same refusal as a foreign one for restricted users. F5: default = listed roles or chain-wide roles (read permission alone no longer enough; documented here). F6: `pick_barcode` prefers a piece barcode. F7: print formats edited by someone else than Administrator are no longer overwritten.
Result: `paris-features` run 48789161507 on paris-f-labels = success (pytest + 33 CHECK paris_f3 all PASS with the strict checks). Also: the redundant Item-read gate was removed from the endpoints (it refused branch managers before the labels rules ran). Found: a branch manager has no native print right on a Purchase Receipt (D-032 role mix), so the native Print Format works for chain-wide users and branch users use the print_labels page; the own-branch positive control is the endpoint.
Left: re-review by RF3; Purchase Invoice runtime check; jenv dead-path (not removed); real Xprinter scan test.

## RF3 r1 re-review of F3 (paris-f-labels)
Done: docs/reviews/RF3_labels_r1.md. Verdict PASS WITH FIXES: all RF3 findings F1-F6 fixed with real, strict tests (paris-features 33/33 CHECK paris_f3 PASS); F7 partly. No security / money defect.
Left (author): M1 ruff F401 unused `flt` import in labels.py:14 (paris-erp and paris-pos-api static jobs fail on the branch head); minor: Purchase Invoice runtime check, jenv dead path, self-grant attack check for the decision store, zero-rate price, real printer scan.

## F3 fixes after RF3 r1 (paris-f-labels, round 2)
Done (tests first; no old test changed or weakened):
* M1: removed unused `flt` import (CI ruff command run locally: pass).
* m5: `pick_price` skips rows with an empty / zero rate, so a missing rate is "no price" (note shown), never a printed 0; unit test `test_zero_or_missing_rate_is_no_price`.
* m2: runtime checks `purchase_invoice_update_stock_prints`, `attack_purchase_invoice_without_stock_refused`, `attack_purchase_invoice_branch_scope`.
* m3: dead jenv branch removed from the Print Format template (it always uses `labels_fragment`); the jenv method stays, covered by its direct check; check `print_format_has_no_dead_jenv_branch`.
* m4: `attack_user_cannot_set_or_clear_own_stk_labels_decision` (REST/client insert, save, set_value, delete as the branch user: a block stays, no self-grant appears; no rollback so a successful attack would be seen).
* Runtime source f3_labels_checks.src and its base64 stub f3_runtime_attacks.py regenerated together (test_labels_stub passes).
Left: read the paris-features result for this push (runtime checks not run locally: no site here); m6 real Xprinter scan test; move the decision store to the real grant store when the owner permissions screen lands.
Round-2 finding (by the new m4 check, run 48793326615): a branch user COULD write his own STK-LABELS decision row through the client routes (the DefaultValue allow-list in child_guard). Fixed in child_guard.refuse_alone: a DefaultValue row with key `paris_cap_*` can be written or deleted only by Administrator / install / bench code (guard on before_insert, validate, on_trash). The m4 check stays strict. Other capabilities' decisions use the same key prefix and are protected too.
Correction after the diagnostics run: the real route was frappe.client.insert of a DefaultValue with a parent (it appends the row to the User and saves the User, so no child hook runs). child_guard.refuse_alone now also refuses a User save by a non-Administrator whose capability-decision rows (`paris_cap_*`) differ from the database (`decision_rows_changed`). The diagnostics in the m4 check stay (printed lines only; the pass condition is unchanged).

## RF3 r1 r2 re-review of F3 (paris-f-labels)
Done: docs/reviews/RF3_labels_r1_r2.md. Verdict PASS WITH FIXES: all RF3 r1 findings (M1, m2-m5) fixed with real checks; paris-features 38/38 CHECK paris_f3 PASS at HEAD 6a0c6f8, paris-erp and paris-pos-api green. No security or money defect.
Left: m7/m8 (decision store behind the owner permissions screen), m6 real Xprinter scan before a pilot.
