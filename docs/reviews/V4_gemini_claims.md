# V4 — Gemini's second-opinion notes on F4 stocktake (13 Dec 2026, verdict PASS WITH FIXES, all minor): each claim proven or disproven by real tests

Branch `paris-f-stocktake`. Test file `tests/paris/f4g_runtime_attacks.py` (`CHECK paris_f4g ...`), run by paris-features on a real
ERPNext 16.60.0 / Frappe 16 site with fake data only; pure tests added to `tests/paris/test_stocktake_logic.py` (`test_v4_*`). The checks
were written and pushed before any fix (red commit ea0e61b; two setup-only fixes of the new file d27353a and 980662d, reasons in their
commit messages, D-072; no old check changed).

## How it was tested

- **Real HTTP** (claims 2 and 3): the script runs in the backend container and logs each test user in **with his password** over HTTP
  (`POST /api/method/login`) to the site's own gunicorn at `http://127.0.0.1:8000` (`setup_real_http_server_reachable`); the sessions are
  proven to be those users (`http_counter_logged_in_positive_control`, `http_stock_reader_logged_in_positive_control`). Every
  before_request guard, has_permission hook and query condition of the real request path runs. Data are committed before each call.
- **Concurrency** (claim 4): two database connections in two threads, each in its own Frappe context as the owner, released together by a
  barrier; each transaction has read before the race (as a request does) and both stay open until both inserted. Not over HTTP: the
  owner's password is not known on the CI site (no owner is designated there; the owner is Administrator, D-033).
- In-process (claims 1, 5): the module's own functions as the test users (`as_user`).
- **Every refusal has a positive control** (named `*_control`): the same request by a user allowed to see it shows it, or the same user
  without the condition under test succeeds.

## Evidence runs

| Run | Workflow | Head | Result |
|---|---|---|---|
| 49162526371 | paris-features | ea0e61b (tests only) | f4g stopped at setup (a user can have one default POS profile); unit FAIL (the new red pure tests) |
| 49163340578 | paris-features | d27353a (tests only, setup fixed) | **claims 1, 3, 4 FAIL = PROVEN**; claim 2 every counter check PASS; 2 SLE positive controls FAIL (setup: the control user had no Stock Ledger Entry role); claim 5 checks PASS |
| 49164247522 | paris-features | 794c68a (fixes) | **green**: f4 172/172, f4g 63/63, unit PASS |
| 49164929484 | paris-erp | 794c68a | **green** (dispatched) |
| 49164931691 | paris-pos-api | 794c68a | **green** (dispatched) |

## Claim 1: count_items(start=0) during a Recount only searches the first 50 items — **PROVEN, fixed**

Setup: one TEST item group of 60 items; 10 pieces of the 60th in a TEST branch; a first count that misses them sends that item (only)
to the second count (`c1_setup_item_60_sent_to_second_count`).

- Before the fix (run 49163340578): `c1_recount_grid_start_0_finds_item_60` = FAIL `status=Recount items=[]` — the grid's first page was
  the first 50 items of the master, filtered afterwards, so the one item to recount was not shown.
- After the fix (run 49164247522): PASS `items=['TEST-F4G-R-...-060']`.
- Controls: `c1_grid_counting_first_page_50_items_control` (50), `c1_grid_counting_second_page_10_items_control` (10),
  `c1_recount_grid_search_finds_item_60_control`, `c1_recount_grid_shows_no_item_off_the_list`, `c1_recount_item_60_countable_control`.

Fix (commit 794c68a, `stocktake.count_items`): during a Recount the query asks for the second-count items only (`name in` the list);
paging and search work on that list. **Visible to users**: during a second count the grid now opens on the items to recount (before, it
could open empty when those items were not among the first 50 of the item group).

## Claim 2: STK_BLIND read routes missing from STOCK_LEVEL_METHODS let a blind counter see expected quantities — **DISPROVEN**

The named counter (a branch manager on an open count of his branch, marker quantity 4373 in that branch) called each route over HTTP;
every one answered **403 [STK_BLIND]**, both before and after the fixes (runs 49163340578 and 49164247522). The routes are not in
`STOCK_LEVEL_METHODS`, but the route guard also refuses any request that names a stock doctype (Bin, Stock Ledger Entry, Quick Stock
Balance, Stock Reconciliation ...) in `doctype` / the path, which covers them.

| Route (payload) | Counter, over HTTP | In-process guard | Positive control (a stock reader who counts nothing) |
|---|---|---|---|
| frappe.client.get_value (Bin actual_qty) | `c2_http_counter_client_get_value_bin_hidden` 403 | `c2_guard_refuses_client_get_value_bin_for_counter` | `..._positive_control` 200 `actual_qty 4373.0` |
| frappe.client.get_value (Stock Ledger Entry qty_after_transaction) | `c2_http_counter_client_get_value_sle_hidden` 403 | `c2_guard_refuses_client_get_value_sle_for_counter` | 200 `4373.0` (run 49164247522) |
| frappe.client.get_single_value (Quick Stock Balance qty) | `c2_http_counter_client_get_single_value_quick_stock_balance_hidden` 403 | `c2_guard_refuses_..._quick_stock_balance_for_counter` | 200 `4373.0` |
| frappe.desk.reportview.get (Bin) | `c2_http_counter_reportview_get_bin_hidden` 403 | `c2_guard_refuses_reportview_get_bin_for_counter` | 200 `[[item, 4373.0]]` |
| frappe.desk.reportview.get (Stock Ledger Entry) | `c2_http_counter_reportview_get_sle_hidden` 403 | `c2_guard_refuses_reportview_get_sle_for_counter` | 200 `[[4373.0]]` (run 49164247522) |
| frappe.desk.reportview.get_count (Bin, actual_qty = 4373: a probe) | `c2_http_counter_reportview_get_count_bin_probe_zero_or_refused` 403 | `c2_guard_refuses_reportview_get_count_bin_probe_for_counter` | 200 `1` |
| frappe.client.get_count (same probe) | `c2_http_counter_client_get_count_bin_probe_zero_or_refused` 403 | `c2_guard_refuses_client_get_count_bin_probe_for_counter` | 200 `1` |
| erpnext.controllers.queries.item_query | `c2_http_counter_item_query_shows_no_quantity` 200 without any quantity | not needed | `c2_http_item_query_answers_with_the_item_positive_control` (the item, no quantity: the route never returns stock) |

Plus `c2_guard_not_refusing_a_non_counter_control` (the guard leaves a branch manager who is not counting alone).
The two SLE positive controls failed in run 49163340578 only because the control user (System Manager + Stock Manager) had no read on
Stock Ledger Entry on this site; the control user was given Stock User and Accounts Manager (commit 980662d, D-072); the counter's checks
were not touched and passed in both runs.

Fixed: nothing (no code change needed).

## Claim 3: check_qty / thresholds accept JSON true / false as 1 / 0 — **PROVEN, fixed**

- Pure (red in ea0e61b): `test_v4_qty_refuses_json_booleans[True|False]`, `test_v4_thresholds_refuse_json_booleans[...]` (5 cases);
  control `test_v4_numbers_still_accepted_control`.
- Runtime before the fix (run 49163340578): `c3_http_add_count_json_true_refused` FAIL — HTTP 200, a count entry of 1 piece was added from
  `{"qty": true}`; `c3_http_add_count_json_false_refused` FAIL — an entry of 0; `c3_owner_limits_json_pieces_true_refused`,
  `c3_owner_limits_json_percent_true_refused`, `c3_owner_limits_json_percent_false_refused` FAIL — `set_limits` accepted them.
- After the fix (run 49164247522): all PASS — HTTP 417 `[BAD_PAYLOAD]`, no entry added; limits refused `[BAD_PAYLOAD]`, limits still (3, 1).
- Controls: `c3_http_add_count_json_number_positive_control` (200, one entry), `c3_owner_limits_numbers_positive_control`.

Fix (commit 794c68a, `stocktake_logic.check_qty` / `thresholds`): a bool is refused. Not visible to a person using the screens (they send
numbers); only a script sending true / false is refused now.

## Claim 4: two identical PARIS Permission Rules can be inserted concurrently — **PROVEN, fixed**

- Before the fix (run 49163340578): `c4_two_identical_rules_at_once_one_kept_every_branch`, `..._second_round`, `..._one_branch` FAIL —
  `rows=2`, both saves `ok`, three rounds out of three.
- After the fix (run 49164247522): PASS — `rows=1`, one save `ok`, the other `[DUPLICATE] ... already has a rule for this action and
  branch`, three rounds.
- Controls: `c4_sequential_duplicate_refused_control` (the existing one-at-a-time refusal), `c4_same_action_other_branch_allowed_control`
  (a rule for the same action in another branch is still allowed).

Impact before the fix was small: `decide()` already took the strictest decision of two same-level rules, so a duplicate never widened a
permission; it left two rows for one choice. Fix (commit **6404782**, message starts `permission_rules:`):
`permission_rules.duplicate_rule()` locks the person's User row, then looks for the existing rule with a locking read (it sees a rule the
other save has just committed; a plain read keeps the transaction's older snapshot). The PARIS Permission Rule doctype's validate calls it
in place of its plain look-up. **Both shared files changed** (they are byte-identical across the feature branches):
`apps/paris_erp/paris_erp/permission_rules.py` and
`apps/paris_erp/paris_erp/paris_erp/doctype/paris_permission_rule/paris_permission_rule.py` — the controller holds the duplicate check, so
the fix cannot live in permission_rules.py alone; another branch must copy both files to get it. Not visible to users: the owner's second,
identical save is refused as it already was when saved one after the other.

## Claim 5: missing runtime tests — **PROVEN (they were missing), added; the behaviour they test was already right**

- **D-075 stock keeper scope** (role `PARIS Stock Keeper`, made by the run when missing; D-075's `PARIS Stock Keeper` doctype is on
  paris-d075, not merged, so the keeper has no branch here, and a keeper cannot be on a POS Profile, roles.py D-032):
  `c5_keeper_role_default_grants_stk_count_control`, `c5_keeper_role_default_grants_stk_view_control` (the role defaults apply),
  `c5_keeper_without_a_branch_cannot_be_named_counter` (`STK_NOT_A_COUNTER`) with `c5_manager_alone_is_a_valid_counter_control` (the same
  call without the keeper passes the counter check), `c5_keeper_cannot_open_a_count`, `c5_keeper_cannot_submit`,
  `c5_keeper_cannot_count_in_a_count_of_a_branch_not_his`, `c5_keeper_count_items_of_a_branch_not_his_refused`,
  `c5_keeper_lists_no_stocktake_of_a_branch_not_his`, `c5_keeper_lists_no_count_entry_of_a_branch_not_his` with
  `c5_manager_lists_his_branch_count_control`, `c5_keeper_grant_rule_never_opens_a_branch_he_has_not` (an owner Grant of STK-COUNT for a
  branch does not make it his). All PASS in both runs.
- **Percent cap 1 % making a count LARGE**: 200 in stock, 198 counted (2 short, within the 3-piece limit; 2 / 198 = 1.01 %):
  `c5_percent_cap_1_makes_count_large_items_within_3_pieces` (Large, not moved during the count); control 300 / 298 (0.67 %):
  `c5_percent_within_cap_small_control` (Small); `c5_percent_large_needs_owner_manager_refused` (`NOT_ALLOWED` for the manager). PASS in
  both runs.
- **Recount grid beyond the first 50**: claim 1's checks (this one found the bug).

## NOT TESTED

- The keeper's own branch from D-075's `PARIS Stock Keeper` row (`_keeper_branch` reading that doctype): the doctype is not on this
  branch. To test when paris-d075 is merged.
- Claim 4 over two HTTP sessions of the owner (the owner's password is unknown on CI); tested with two database connections instead.
  MariaDB lock-wait time-outs under heavy load were not tested.
- Claim 2: only the routes Gemini named plus the stock doctypes. Not tested: stock figures copied onto other documents at the time they
  were made (for example "Available Qty" on a sales invoice line, Stock Entry Detail actual_qty) that a counting manager might read on his
  own branch's documents. This is an untested question, not a finding.

## For Michael (no decision taken for you)

- Nothing here needs a decision. Two small behaviour changes a person could notice: the second-count grid now lists the items to recount
  (claim 1), and a duplicate permission rule saved twice at the same moment is refused like one saved twice in a row (claim 4).
- Optional: whether to test the "copied stock figure" question above (claim 2, NOT TESTED).
