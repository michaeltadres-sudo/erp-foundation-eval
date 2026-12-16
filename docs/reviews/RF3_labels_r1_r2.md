# RF3 r1 r2 - Re-review round 2 (D-072) of F3 bulk barcode labels, branch paris-f-labels

Reviewer: RF3 agent (did not write F3). Scope: commits after 8e9f306 (f661f51, 7e70c63, be5a234, 6760132, 6a0c6f8). No code changed by this review.
Evidence: git diff 8e9f306..HEAD; D-079 / D-093 / D-097 (origin/main). CI at HEAD 6a0c6f8: paris-features run 48798307137 (headSha = 6a0c6f8): unit PASS, f3_runtime_attacks `checks=38 failed=0 tracebacks=0`; paris-erp 48799707788 and paris-pos-api 48799712137 both success (so the ruff static job is green).

## Verdict: PASS WITH FIXES

No security, permission, data-leak, money or stock defect found. Every finding of RF3_labels_r1.md is fixed with a real test. Remaining items are minor.

## Round-1 findings: status
| # | Status | Evidence |
|---|---|---|
| M1 ruff F401 (`flt`) | FIXED | labels.py:14 now `cint, getdate, today`; paris-erp and paris-pos-api runs succeed at head. |
| m2 Purchase Invoice runtime check | FIXED | CHECK purchase_invoice_update_stock_prints, attack_purchase_invoice_without_stock_refused, attack_purchase_invoice_branch_scope all PASS (run 48798307137). |
| m3 jenv dead branch | FIXED | labels.py ensure_print_formats template always calls labels_fragment; CHECK print_format_has_no_dead_jenv_branch PASS; jenv method still covered by attack_jenv_method_branch_scope_labels_message. |
| m4 self-grant check | FIXED, and it found a real hole | New check attack_user_cannot_set_or_clear_own_stk_labels_decision PASS. It first failed (a branch user could write his own decision row through frappe.client.insert of a DefaultValue with a parent). Fixed in child_guard.py (`protected_decision_row`, `decision_rows_changed`, called from `refuse_alone`): only Administrator or install/migrate/patch code may write or delete `paris_cap_*` rows, also via a User save. The check was not weakened: it uses no rollback, tries client insert/save/set_value/delete/User set_value, as a blocked user (cannot clear or flip the block) and as an undecided user (cannot create a grant), and asserts the final state. |
| m5 zero price | FIXED | labels_logic.pick_price skips rows with a rate <= 0 (no price note instead); unit test test_zero_or_missing_rate_is_no_price (unit PASS). |
| m6 real Xprinter scan | OPEN (accepted) | Cannot be tested in CI; required before a pilot. |

Round-0 findings (RF3_labels.md) F1-F7 stay fixed (confirmed in r1; their checks still PASS in the 38-check run). Checked again: ERPNext core untouched (diff only apps/paris_erp, tests, docs); no cost field read (attack_no_buying_price_printed PASS); no test deleted or weakened; the .src and its base64 stub were regenerated together. The diagnostic prints added in be5a234/6760132 change no assertion.

## Findings

### m7 - MINOR - the decision-row guard names only Administrator
child_guard.py `refuse_alone`: `frappe.session.user != "Administrator"` means a PARIS Owner / System Manager user who is not literally Administrator cannot write decisions until the owner permissions screen exists. This is safe (fail-closed) and matches D-097 ("only he holds owner / Administrator"), but the grant store must be reached by the owner permissions screen with an explicit owner check. Fix: when that screen lands, replace this test with the single owner check and move the store out of user defaults.

### m8 - MINOR - guard is by key prefix, not by route
The self-grant check covers the client routes (insert, save, set_value, delete, User set_value). Other writers of user defaults (e.g. frappe.defaults.set_user_default via other whitelisted methods) were not enumerated. The guard sits on the DefaultValue and User documents, so those routes are covered when they go through the document layer; a raw frappe.db write is not reachable by a user. Fix: a one-line check that the "set default" desk route also fails, when the owner screen is built.

### m6 (carried) - real Xprinter scan test before pilot.

## Required before merge
Nothing blocking. m7/m8 with the owner permissions screen; m6 before a pilot.
