# RF3 r1 - Re-review (D-072) of F3 bulk barcode labels, branch paris-f-labels

Reviewer: RF3 agent (did not write F3). Scope: fixes after docs/reviews/RF3_labels.md (commits 7930fd2..8fd3320). No code changed by this review.
Evidence: git diff 3178e49..HEAD, D-079 / D-093 / D-097 (origin/main), CI: paris-features run 48789161507 (head 2b550f2; HEAD 8fd3320 only adds docs): unit PASS, f3_runtime_attacks 33 CHECK paris_f3 all PASS, 0 failed, 0 tracebacks. paris-erp 48790307083 and paris-pos-api 48790310930 (head 8fd3320): integration jobs pass, static job FAILS (ruff, see M1).

## Verdict: PASS WITH FIXES

No security, permission, data-leak, money or stock defect found. All three round-0 MAJORs are fixed with real tests. One lint failure (M1) and minor items remain; none is a D-093 FAIL item.

## Round-0 findings: status
| # | Status | Evidence |
|---|---|---|
| F1 capability (D-097) | FIXED | capabilities.py adds `STK-LABELS`, `decision()` (grant/ask/block per user) and `set_decision()`; labels.py:_load calls `L.access_allowed(C.decision(...), role default)` BEFORE the document lookup; roles are only the default; `scope_allows` stays fixed after it (a granted role-less user is still own-branch only). CHECKs PASS: attack_blocked_user_refused_despite_role_and_own_branch, attack_ask_is_refused_until_approved, role_default_still_prints_after_decision_cleared, granted_user_without_roles_prints_own_branch_only (own branch prints, other branch refused with the labels text). Unit tests of access_allowed added. |
| F2 vacuous attack checks | FIXED | `raises(fn, exc, text)` now returns True only for the expected class AND message text, else None; `step` passes only on `r is True`; `refused_print` accepts only PermissionError. All attack checks pass an expected message ("own branch", "No permission", "Sign in", "submitted", ...). New: own receipt via print_labels endpoint (positive control), jenv method refusal carries the labels text, missing document = same refusal as foreign. The earlier `PASS wrong error:` line is gone from the log. This tightens old helpers (reason recorded in AGENT_STATUS); no attack weakened. |
| F3a price row | FIXED | labels_logic.pick_price: no customer, no batch, packing_unit <= 1, uom empty or stock UOM, in date, latest valid_from then modified. Runtime check attack_box_uom_and_min_qty_prices_not_used_on_piece_label (Box row 900 and packing_unit 10 row 800 inserted, label still 150) PASS. Unit tests added. |
| F3b Stock Entry qty | FIXED | label_qty uses transfer_qty for Stock Entry, stock_qty otherwise. Runtime check stock_entry_in_box_uom_prints_pieces_not_boxes (1 Box = 12 labels) PASS. |
| F4 existence oracle | FIXED | role gate first; a restricted user gets the same "own branch" refusal for missing and foreign documents (check attack_missing_document_same_refusal_as_foreign PASS). |
| F5 role gate | FIXED | read permission alone no longer enough; default = listed roles or chain-wide roles; documented in AGENT_STATUS. |
| F6 first barcode | FIXED | pick_barcode prefers empty-uom / stock-UOM barcode (unit-tested). |
| F7 docs / format overwrite | PARTLY | status text corrected; Print Format no longer overwritten when edited by someone other than Administrator (labels.py ensure_print_formats). Jenv dead path and Purchase Invoice runtime check still open (m2, m3). |

Also re-checked: ERPNext core untouched (diff only apps/paris_erp, tests, docs); no cost field read (only Item Price.price_list_rate of a selling-only enabled list; attack_no_buying_price_printed PASS); the Item-read gate was dropped, which is fine because STK-LABELS plus branch scope now decide; no existing test deleted or weakened; the workflow file change in the range is the main-line D-092 commit, not the F3 author's.

## Findings

### M1 - MINOR (CI) - ruff fails on the branch head
apps/paris_erp/paris_erp/labels.py:14 `from frappe.utils import cint, flt, getdate, today`: `flt` is now unused (F401). Evidence: paris-erp 48790307083 and paris-pos-api 48790310930 static job `CHECK paris_static ruff=FAIL`. It blocks the full regression gate before merge, not a runtime defect. Fix: drop `flt` from the import (ruff --fix).

### m2 - MINOR - Purchase Invoice path has no runtime check
Only PR and Stock Entry are exercised at runtime; the `update_stock` rule for Purchase Invoice is unit-tested only. Fix: add a runtime check (PI with update_stock=1 prints, without refused), as the author already lists.

### m3 - MINOR - jenv dead path
The format template's `paris_labels is defined` branch is never taken on the CI site (diag line: global=False). Remove it or test it. The jenv method itself is covered directly by attack_jenv_method_branch_scope_labels_message.

### m4 - MINOR - no self-grant attack check for the decision store
`decision()` reads a per-user DefaultValue (key paris_cap_stk-labels). child_guard allow-lists DefaultValue for standalone writes. I could not find a route for a user to write his own row (frappe.client.set_value / insert resolve DefaultValue through its `__default` parent and fail), but no test proves "a branch user cannot grant or clear his own STK-LABELS decision" (D-097: nobody grants himself more than he has). Fix: add an attack check that a non-owner cannot set or clear his own decision through the REST/client routes; move to the real grant store when the owner permissions screen lands.

### m5 - MINOR - price 0 printed
pick_price returns 0.0 for a row with an empty rate, which prints a 0 price instead of "no price". Treat a missing or zero rate as no price (the no_price note).

### m6 - MINOR (carried) - real Xprinter scan test
Barcode scannability on the real printer is unverified; required before a pilot, acceptable for the test build.

## Required before merge
M1 (one-line lint fix, then paris-erp / paris-pos-api static green). m2-m6 may follow.
