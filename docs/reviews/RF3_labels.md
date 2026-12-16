# RF3 - Independent review (D-072) of F3 bulk barcode labels, branch paris-f-labels

Reviewer: RF3 agent (did not write F3). Scope: commits 54a9dcf..a80f6be (F3 only; base paris-audit). No code changed by this review.
Evidence read: labels.py, labels_logic.py, hooks.py / install.py diff, tests/paris/test_labels_logic.py, test_labels_stub.py, f3_labels_checks.src, CI run 48779520587 (paris-features, success: pytest 111 passed, 24 CHECK paris_f3 all PASS), D-079, D-093, D-097 (origin/main).

## Verdict: FAIL

Per D-093 a permission defect or a money-correctness defect is not a "PASS WITH FIXES" item. No exploitable cross-branch read or cost leak was found (see "What is right"), but the items below (F1, F2, F3) must be fixed and re-reviewed.

## What is right (checked)
* ERPNext core untouched: the diff touches only apps/paris_erp (labels.py, labels_logic.py, hooks.py +3 lines, install.py) plus docs/tests. No workflow edited. No existing test file changed or weakened (all test changes are additions).
* Cost: only `Item Price.price_list_rate` of a selling-only, enabled price list (POS Profile of the label's warehouse) is read; `Item` fields read are name/item_name; no valuation/rate field is touched. Check `attack_no_buying_price_printed` looks for 11.11 / 7.77 in real output and is meaningful.
* Branch scope: `_load` runs `scope_allows` before the docstatus checks; one foreign warehouse refuses the whole document; empty / None warehouse and a user with no branch are refused (unit-tested, test_labels_logic.py:95-101). Stock Entry uses the receiving warehouse. Doc is read with ignore_permissions only after the check.
* Output escaping: every value goes through html.escape; size reaches CSS only as two validated numbers (`parse_size` regex + range); fragment/page title escaped. EAN-13 / Code128 maths is unit-tested (check digit, set C, known checksum).
* Draft, cancelled, return, non-transfer Stock Entry, PI without update_stock, Guest, other doctypes are refused.

## Findings

### F1 - MAJOR (D-097, permission) - who may print is hard-coded, no capability id
labels.py:28 `PRINT_ROLES = (...)` and labels.py:45-47 gate by role tuple + `B.CHAIN_WIDE_ROLES`. D-097 (11 Dec 12:33): every permission a feature checks is configurable per person by the owner and read through one check in capabilities.py (named capability ids). F3 registers no capability (capabilities.py has none for labels) and does not call `has_capability`. The branch-isolation rule itself may stay fixed (D-097 exception), but "who may print labels at all" is a role default, not an owner-configurable grant.
Fix: add a capability id (e.g. `STK-LABELS`) to `CAPABILITIES`, make the role tuple only the DEFAULT for the check, and route `_load` through one function that consults the capability (grant / ask / block) while keeping `scope_allows` fixed. Add a runtime check: a user blocked on the capability is refused even with a Stock User role; a user granted it without those roles is allowed inside his own branch only.

### F2 - MAJOR (D-072, tests vacuous) - attack checks pass on the wrong error
f3_labels_checks.src `step()` uses `bool(r)`; `raises()` (src:~27) returns the truthy string `"other:<ExcName>"` when a different exception is raised, and `refused_print()` returns the truthy string `"wrong error: ..."`. All of these count as PASS.
Evidence in the CI log: `CHECK paris_f3 attack_print_format_branch_scope=PASS wrong error: ` (empty message). So the check recorded a wrong/unknown refusal and still passed; the commit message "checks the refusal reason" is not what the test does. The same weakness applies to every `raises(...)` attack check (draft, other doctype, bad size, branch scope, guest): an AttributeError / setup error would show PASS. The empty-message error is most likely raised by frappe.get_print's own print-permission check for the other branch's receipt, i.e. before labels.py runs, so the print format's own scope path is not proven.
Also missing: a positive control for the print format as a branch user (own branch prints through the native format), so a broken format cannot be told from a refusal.
Fix: `raises` must return False unless the exception is of the expected class (and, for branch scope, the message contains the labels refusal text); treat "other:" / "wrong error" as FAIL; add positive control `branch_a_prints_own_receipt_via_print_format`; add a refused-via-print-format case whose reason is the labels message (e.g. user with read permission on the document through a role but the other branch - or call `LB.paris_labels` directly).

### F3 - MAJOR (money / stock correctness) - price row choice and Stock Entry quantity
a) labels.py:`_prices` takes any Item Price of the list that has no customer and is in date. It ignores `uom`, `min_qty`, `batch_no` (and currency). An Item Price for another UOM (e.g. a Box price) or a quantity-tier row overrides the piece price (ordered only by valid_from; ties are undefined). The tag could carry a price the till would not charge. Fix: only rows with uom in (None, "", item stock_uom), min_qty <= 1, no batch_no; on a tie pick the latest `valid_from`, then latest `modified`; add a runtime check with a Box-UOM row and a min_qty row.
b) labels.py:`collect` reads `r.get("stock_qty")`; Stock Entry Detail has no `stock_qty` (it has `transfer_qty`), so for a Stock Entry the row `qty` (row UOM) is used. A transfer in a UOM other than the stock UOM prints the wrong number of labels. Fix: use `transfer_qty` for Stock Entry, `stock_qty` for PR / PI; add a check with conversion_factor != 1.
(Purchase Invoice path also has no runtime check - already listed as "left" by the author; it is a gate for the update_stock rule.)

### F4 - MINOR - existence oracle before permission
labels.py:41-44: `frappe.db.exists` answers "not found" (DoesNotExistError) vs a permission error, so any signed-in user holding Item read can probe which receipt / transfer names exist in other branches. Names only, no content. Fix: run the role gate first and answer the same refusal for "missing" and "not yours" to a restricted user.

### F5 - MINOR - weak role gate wording / reach
labels.py:45: `frappe.has_permission(read) or roles & (PRINT_ROLES|CHAIN_WIDE_ROLES)`. A branch-restricted user with a print role but no read on the document is allowed to see labels of own-branch documents - intended, but it should be a documented decision (and folds into F1).

### F6 - MINOR - first barcode only
labels.py:`_item_info` takes the first Item Barcode by idx and ignores `uom`; an item with an unrelated first barcode (e.g. pack barcode) prints that one. Prefer a barcode with empty uom or the stock UOM.

### F7 - MINOR - docs / status
* AGENT_STATUS says the print-format branch attack "checks the refusal reason": not true (see F2).
* AGENT_STATUS notes the jenv hook is not a Jinja global on the CI site and the formats always use the frappe.call fallback; the jenv branch of the template is therefore untested. Either remove the dead path or test it.
* Print Format is overwritten on every migrate (`ensure_print_formats` set_value): an owner edit of the format is lost; document or skip when `modified_by` differs.
* Barcode scannability on a real Xprinter is not verified (author lists it as left): acceptable for a test build, required before a pilot.

## Required before PASS
F1, F2, F3 fixed with red-first tests, CI paris-features green with the stricter checks, then a short re-review. F4-F7 may follow.
