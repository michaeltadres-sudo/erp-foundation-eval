# V12 — Gemini's second-opinion review of F12 branch expenses (13 Dec 2026, verdict PASS WITH FIXES, all minor): each claim proven or disproven by real tests

Branch `paris-f-expenses`. Test file `tests/paris/f12g_runtime_attacks.py` (`CHECK paris_f12g ...`), run by paris-features on a real
ERPNext 16.60.0 / Frappe 16 site with fake data only, plus pure cases in `tests/paris/test_expense_logic.py`. Written before any fix
(red commit 2eaa44f; two setup fixes of my own new file, a2c21ba and 4f28ce9, changed no check).

## How it was tested (real HTTP, as V25)

The script runs inside the backend container (bench console) and talks **over real HTTP** to the site's own gunicorn
(`http://127.0.0.1:8000`) and, for the file paths, also through the **nginx front** (`http://frontend:8080`)
(`setup_real_http_server_reachable`: `app=http://127.0.0.1:8000 front=http://frontend:8080`). Each TEST user **logs in with his
password** (`POST /api/method/login`) and the session is checked to be that user (`http_*_logged_in_positive_control`). Every
before_request / route guard / has_permission hook / query condition of the real request path runs. Concurrency uses **two HTTP
sessions started at the same moment** (a thread barrier), three rounds each. File paths are sent **raw with http.client**, so no client
library decodes `%2e` or removes dot segments on the way. Every refusal check has a **positive control** (the same request by the
person who may, or on his own data, succeeds), so no check can pass vacuously. Data are committed before each HTTP call.

## Evidence runs

| Run | Head | Result |
|---|---|---|
| 49162559789 (paris-features) | 2eaa44f (tests only) | setup error of my new file: the HTTP records named no cash account (fixed a2c21ba, no check changed) |
| 49163201294 (paris-features) | a2c21ba (tests only) | setup error: uploaded photos not committed before the HTTP call (fixed 4f28ce9, no check changed); claims 1 and 2 already red |
| **49164093277** (paris-features) | 4f28ce9 (tests only, **no fix**) | **red**: claims 1, 2 (lists), 3, 4 FAIL -> PROVEN; claim 2 reads and claim 5 all PASS -> DISPROVEN |
| 49164935513 | 290df5b (fix 1-3) | cancelled by the next push |
| **49164967632** (paris-features) | **a4ac437** (fixes) | **green**: f12g 73/73, f12 141/141, unit PASS |
| **49165782706** (paris-erp, dispatched) | a4ac437 | **green** |
| **49165784924** (paris-pos-api, dispatched) | a4ac437 | **green** |

## Claim 1: the same receipt photo used by two expenses recorded at the same moment — **PROVEN, fixed**

- Red (49164093277): `c1_two_sessions_same_receipt_at_once_second_refused_receipt_used` = `[([200, 200], 2), ...]` three rounds out of
  three: two expenses on one photo. `_check_receipt` read the photo's File rows with a plain read, and the second request did not see the
  first request's expense.
- Fix 290df5b (`expenses._check_receipt`): the photo's File rows are locked by primary key in a fixed order (`for update`) and judged on that
  locking read (the latest committed state, not the transaction's snapshot); the expense they are attached to is checked with a locking read
  too. The second request waits for the first commit, then is refused `[RECEIPT_USED]`.
- Green (49164967632): `[([200, 417], 1, '... [RECEIPT_USED] This receipt photo belongs ...'), ...]` x3.
- Controls: `c1_http_manager_records_with_his_fresh_receipt_positive_control`, `c1_http_same_receipt_one_after_the_other_refused_receipt_used_control`.
- What a user notices: the second of two simultaneous saves with the same photo now gets "This receipt photo belongs to another expense".

## Claim 2: q_file lists File rows of another branch's receipt when they are not attached to it — **PARTLY: listing PROVEN and fixed; reading / downloading DISPROVEN**

- Setup: branch B's manager records an expense with his photo; three File rows pointing at that photo are written **directly into the
  database** (unattached; attached to a Customer; the file name in upper case), owned by branch A's manager. No route makes such a row:
  `c2_http_pointer_row_insert_to_branch_b_receipt_refused` (REST insert of a File row with that `file_url`: 403, row count unchanged), with the
  control `c2_http_pointer_row_to_his_own_file_positive_control`. So they stand for rows from before F12 or a direct import.
- Red (49164093277): branch A's manager **listed all three** (`/api/resource/File`, `frappe.client.get_list`, `frappe.desk.reportview.get`,
  a `file_url like` filter, `get_count` = 3, in-process `get_list`): checks `c2_http_manager_a_{resource_list,client_get_list,reportview_get,
  by_url_resource_list}_lists_no_pointer_to_branch_b_receipt`, `c2_http_manager_a_count_of_pointers_zero`, `c2_in_process_manager_a_lists_only_his_own_file`.
  What leaked: the receipt's file name / path and the row, not the photo.
- Already refused before any fix (DISPROVEN): opening each row `c2_http_manager_a_reads_pointer_{unattached,attached_elsewhere,case_variant}_refused`
  (file_permission matches the receipt by its normalised name), and the photo's bytes `c5_http_manager_a_downloads_branch_b_receipt_plain_path_refused`.
- Fix 290df5b (`expenses.q_file`): the File list condition also hides any row whose file name (lower case) is the receipt file name of an
  expense the user may not view, whatever the row is attached to (the same match `_expenses_of_url` / `file_permission` use).
- Green (49164967632): all PASS; controls `c2_http_manager_a_*_lists_his_own_file_positive_control`, `c2_http_manager_a_reads_his_own_file_positive_control`,
  `c2_http_manager_b_lists_his_receipt_positive_control`.

## Claim 3: a D-097 grant (EXP-RECORD / EXP-REPORT) to a person without the PARIS Branch Manager role does not work — **PROVEN against D-097, fixed (methods)**

- What D-097 requires (docs/PARIS_MASTER_PLAN.md on main, D-097, Michael 11 Dec): "Every permission a feature checks is CONFIGURABLE by the
  owner per person (grant, ask, block) ... every later feature's role rules are DEFAULTS that the owner can change per person"; fixed only:
  the owner, no self-grant, branch isolation, logging, D-036. So a Grant must work for a person without the default roles.
- Red (49164093277): a PARIS Cashier given the owner's Grant was refused "does not have doctype access via role permission" for record,
  report and approve: `c3_http_granted_cashier_records_his_branch_expense`, `c3_http_granted_cashier_report_his_branch_only`,
  `c3_http_granted_cashier_approves_a_colleagues_expense` (and withdraw), and the old f12 check (below). The cause: the methods called
  `frappe.has_permission`, i.e. the DocType role table, which knows only the default roles.
- Fix 290df5b: `record`, `monthly_report`, `approve`, `reject`, `withdraw`, `cancel` call the feature's own gate `expenses.has_permission(action,
  branch, doc)`, which applies exactly the PARIS rule the has_permission hook applies (EXP-VIEW for a document; the action at a branch; branch
  isolation fixed; Ask / Block = the owner's answer, logged).
- Green (49164967632), over HTTP as the cashier: records in his branch, monthly report of his branch only, approves a colleague's expense
  (approval_kind Granted), withdraws his own. Fixed guards still hold: `c3_http_granted_cashier_records_other_branch_refused`,
  `c3_http_granted_cashier_report_other_branch_refused`, `c3_http_granted_cashier_approves_other_branch_refused` (NOT_YOUR_BRANCH, with a
  general grant), `c3_http_granted_cashier_never_approves_his_own` (FOUR_EYES). Controls without the grant:
  `c3_http_cashier_without_grant_{records,report,approves}_refused_control`; a Block still refuses a branch manager:
  `c3_http_block_rule_still_refuses_a_branch_manager_control`.
- Old check changed (D-072, red commit 2eaa44f): `f12_runtime_attacks.py grant_to_role_less_cashier_still_refused` asserted the "known limit"
  that contradicts D-097; replaced by `grant_to_role_less_cashier_records_own_branch_d097` and `grant_to_role_less_cashier_other_branch_still_refused`.
  The refusals of a cashier WITHOUT a grant (`cashier_records_refused`, `cashier_report_refused`, `cashier_approve_refused`, `cashier_cannot_read`) are unchanged.
- **Left for Michael** (evidence `c3_known_limit_granted_cashier_desk_screen_still_refused_by_the_role_table`, 403): the desk screen of PARIS
  Branch Expense (list / form) and the script report still need one of the doctype's roles. A granted cashier uses the methods (record,
  report, approve, withdraw) but does not open the screen. Opening it would mean adding a role row to the doctype and the report so that only
  the PARIS rule decides; that widens the doctype for everyone the rule refuses, so it is his decision, not taken here.
- **Answered by D-119** (15 Dec 2026: proposal 7 "الكاشير ومصروفات المكتب: لأ، مصروفات المكتب وتقريرها يبقى ليهم صلاحية لوحدها", accepted by
  Michael with the other proposals, "موافق علي الكل"): no, a cashier granted the branch-expense actions does not get the desk screen nor the desk report; they are actions of
  their own, **EXP-DESK** and **EXP-DESK-REPORT** (D-097: the owner's Grant / Ask / Block per person; defaults = the roles that had them before;
  a cashier never by default). Built tests first on this branch (see docs/features/F12.md and the `d119_*` checks of `f12g_runtime_attacks.py`);
  the check above is unchanged and still PASS (the refusal now comes from the PARIS rule, not the role table).
- What a user notices: a person the owner granted an expense action now can do it (before, a refusal); nothing changes for anyone without a grant.
  A branch-restricted person naming a branch that is not his now gets [NOT_YOUR_BRANCH] at once (an unknown branch name included, before [BAD_PAYLOAD]).

## Claim 4: two identical PARIS Permission Rules saved at the same moment — **PROVEN, fixed by V4 (copied)**

- Red (49164093277): `c4_two_owner_sessions_same_rule_at_once_one_rule_only` = `[([200, 200], 2), ...]` x3: two rules each round (two owner
  HTTP sessions, the run's TEST owner logged in with his password).
- Fix: V4's, not mine (owner of the shared files): `permission_rules.duplicate_rule` (locks the person's User row, then a locking read) called by
  the doctype's validate. Copied **byte-identical** from origin/paris-f-stocktake 6404782 in a4ac437 (both files were identical to the stocktake
  copies before that commit): `apps/paris_erp/paris_erp/permission_rules.py`, `.../doctype/paris_permission_rule/paris_permission_rule.py`.
- Green (49164967632): `[([417, 200], 1, '... [DUPLICATE] ...'), ([200, 417], 1, ...), ([417, 200], 1, ...)]`. Control
  `c4_http_owner_rule_then_same_rule_refused_duplicate_control`.

## Claim 5: missing tests — double-encoded traversal and the auto-approve boundary — **DISPROVEN as defects (behaviour was right); tests added**

- Traversal to another branch's private photo, all refused in the red run before any change and again green, over gunicorn AND nginx, raw
  paths: `/files/%2e%2e/private/files/<name>`, `/files/%252e%252e/...`, `/files/%25252e%25252e/...` (three times), `/private/files/x/%252e%252e/<name>`
  and upper case `%252E`, double-encoded slashes `/files/%252e%252e%252fprivate%252ffiles%252f<name>`, a round trip
  `/private/files/%252e%252e/%252e%252e/private/files/<name>`, and the name itself double-encoded: checks `c5_http_{app,front}_*_no_bytes` (no
  byte of the photo; 403) and `c5_in_process_guard_*_refused` (route guard, and the normalised name is the receipt's). Controls: the branch's own
  manager downloads it on both servers (`c5_http_owner_of_branch_b_downloads_his_receipt_positive_control`, `c5_http_front_..._positive_control`).
  Pure: `test_double_encoded_traversal_is_resolved` (7 cases, incl. `/etc/passwd` which is no file path at all).
- Limit 500: `c5_http_expense_of_exactly_the_limit_500_00_posted_at_once` (Posted, Auto, Journal Entry), `c5_http_expense_of_500_01_waits_for_the_owner`,
  `c5_http_amount_500_004_stored_as_500_00_and_posted`; pure `test_exactly_the_auto_approve_limit` (500.00, 500.004, 499.99 auto; 500.01, 500.006 owner).

## Fix commits

- 290df5b `expenses`: claims 1, 2, 3.
- a4ac437 `permission_rules`: claim 4 (V4's fix, byte-identical copy of paris-f-stocktake 6404782).

## Not tested

- Pointer File rows whose stored `file_url` is %-encoded (e.g. `%2e` inside the name in the database): the list condition compares plain lower
  case names; opening such a row is still refused by file_permission (which decodes). No route can make such a row (tested for the plain path).
- The receipt race between two different users (another user's photo is refused RECEIPT_NOT_YOURS anyway) and the approve-twice race.
- reject and cancel by a granted person without the roles (approve and withdraw were tested; they use the same gate).
- The claim 4 race on a site whose owner was designated before the run (his password is unknown; the run designates a TEST owner on CI).
