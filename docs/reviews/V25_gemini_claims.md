# V25 — Gemini's second-opinion review of F25 (13 Dec 2026, verdict FAIL): each claim proven or disproven by real tests

Branch `paris-f-cash-handover`. Test file `tests/paris/f25g_runtime_attacks.py` (`CHECK paris_f25g ...`), run by paris-features on a
real ERPNext 16.60.0 / Frappe 16 site with fake data only. Written before any fix (red commit 7671cd2).

## How the HTTP tests were done (real HTTP)

The script runs inside the backend container (bench console) and talks **over real HTTP** to the site's own gunicorn web server at
`http://127.0.0.1:8000` (found by `/api/method/ping`; check `setup_real_http_server_reachable`). Each test user **logs in with his
password** (`POST /api/method/login`, check `http_*_logged_in_positive_control` proves the session is that user, not Guest), then calls
the routes with a `requests` session (cookies), exactly as a browser or a script would. So every Frappe `before_request` hook, the PARIS
route guards (`blind.before_request`, `cash_handover.before_request`), `has_permission` hooks and query conditions run on the normal
request path. The console commits its fake data before each HTTP call. No werkzeug test client and no mock were used.

The attacker is a TEST user with the **System Manager role only** (no Accounts role), after an owner is designated (this run designates a
TEST owner when the site has none; check `d036_owner_designated`, `d036_sysmgr_is_a_non_owner_non_accountant_system_manager`).
Every refusal check has a **positive control**: the same request by an Accounts Manager returns the handover (its note marker / amount),
so a refusal proves something.

## Evidence runs (paris-features)

| Run | Head | Result |
|---|---|---|
| 49158286750 | 7671cd2 (tests only, no fix) | claims 1, 2, 3a, 4(none) PASS; **3b and 4(other branch) FAIL** -> PROVEN |
| 49158899482 | dd5a90f (fix) | f25g 85/85 PASS; the old f25 test stopped at its first send because the CI branch cash book is 0 (setup) |
| 49159666201 | ec18e80 (f25 setup funds the cash, D-072) | **green**: f25 110/110, f25g 85/85, unit PASS |
| 49160570274 (paris-erp) | ec18e80 | green |
| 49160572301 (paris-pos-api) | ec18e80 | green |

## Claim 1 (FAIL claim): a non-owner System Manager reads PARIS Cash Handover through routes the guards miss — **DISPROVEN**

Every route answered 403 (or an empty answer) to the System Manager, while the accountant's same request returned the data (run 49158286750,
before any change, and again in 49159666201):

- `/api/resource/PARIS Cash Handover` list and document: `c1_http_sysmgr_resource_list_hidden`, `c1_http_sysmgr_resource_document_hidden`
- `/api/v2/document/...` document and list: `c1_http_sysmgr_v2_document_hidden`, `c1_http_sysmgr_v2_list_hidden`
- `frappe.desk.reportview.get`: `c1_http_sysmgr_reportview_get_hidden`
- `frappe.client.get_list / get_value / get_count / get`: `c1_http_sysmgr_client_get_list_hidden`, `c1_http_sysmgr_client_get_value_hidden`,
  `c1_http_sysmgr_client_get_count_zero_or_refused`, `c1_http_sysmgr_client_get_hidden`
- `frappe.desk.form.load.getdoc`: `c1_http_sysmgr_form_load_getdoc_hidden`
- print: `/printview` page `c1_http_sysmgr_printview_page_hidden`; `frappe.www.printview.get_html_and_style`
  `c1_http_sysmgr_printview_html_and_style_hidden`
- search: global search by note, name and amount `c1_http_sysmgr_global_search_{note,name,amount}_hidden`, with a doctype
  `c1_http_sysmgr_global_search_in_doctype_hidden`, link search `c1_http_sysmgr_search_link_hidden`; and the doctype is not indexed in
  global search at all (`c1_handover_not_indexed_in_global_search`)
- the module's own method: `c1_http_sysmgr_module_method_pending_list_refused`
- the linked **Journal Entry and GL rows**: `c1_http_sysmgr_je_resource_document_hidden`, `..._je_v2_document_hidden`,
  `..._je_resource_list_hidden`, `..._je_client_get_list_hidden`, `..._je_client_get_value_hidden`, `..._je_reportview_get_hidden`,
  `..._je_printview_html_and_style_hidden`, `..._je_printview_page_hidden`, `..._gl_resource_list_hidden`, `..._gl_client_get_list_hidden`,
  `..._gl_reportview_get_hidden` (ERPNext gives System Manager no role permission on Journal Entry / GL Entry)
- positive controls: every `c1_http_accountant_*_positive_control`, `c1_http_owner_reads_the_handover_positive_control`.

Fixed: nothing (no code change was needed).

## Claim 2 (minor): a difference (sent 1000, counted 900) — **DISPROVEN as a silent loss** (the description itself is correct)

The confirmation (over HTTP by the receiver) posts only the counted 900; the books stay balanced and the 100 is never silent:
`c2_receiver_confirms_900_of_1000_over_http`, `c2_journal_posts_the_counted_amount_only`, `c2_journal_entry_balanced`, `c2_gl_rows_balanced`,
`c2_company_books_balanced` (all company GL debit = credit), `c2_branch_cash_down_by_the_counted_amount_only_shortage_stays_in_branch_cash`
(the 100 stays in the branch cash account's books, equal to the document's difference), `c2_owner_reads_the_difference` (owner over HTTP),
`c2_owner_lists_every_handover_with_a_difference`, `c2_owner_desk_alert_with_both_amounts`, `c2_owner_whatsapp_queued_pending_with_the_difference`,
`c2_difference_logged_with_the_amount`, `c2_owner_reads_the_difference_log`, `c2_sender_told_of_the_difference`, and the control
`c2_exact_confirmation_raises_no_difference_alert_control`.

Fixed: nothing. Still the owner's decision (unchanged, D-014 pending): where the shortage is booked; today it stays in the branch cash until
someone books it.

## Claim 3 (minor): concurrency — **3a DISPROVEN, 3b PROVEN and fixed**

- 3a, the same handover confirmed by two HTTP sessions of the receiver at the same moment (barrier, 3 rounds): one 200 and one 417
  (`BAD_MOVE`) each time, one Journal Entry: `c3_two_sessions_confirm_the_same_handover_once_one_journal_entry` (PASS before any change).
- 3b, two sends that together exceed the branch cash: before the fix both were accepted (run 49158286750: two sends of 28,620.86 out of
  47,701.44 available, `[200, 200]`, pending 57,488.72 > book 47,948.44). After the fix: `c3_two_simultaneous_sends_over_the_branch_cash_second_refused`
  (`[200, 403]`, `OVER_BRANCH_CASH`), `c3_send_over_what_is_left_of_the_branch_cash_refused`, control `c3_send_within_the_branch_cash_positive_control`.

Fix (commit dd5a90f, pure rule `handover_logic.over_cash`, pure tests 5756b3a): `send()` locks the branch cash account row (one send per
cash account at a time) and reads the pending handovers of that account and its GL balance with locking reads; a handover whose amount plus
the pending ones exceeds the book balance is refused `OVER_BRANCH_CASH` (no balance in the message, D-035) and logged `handover_over_cash`.

## Claim 4 (minor): pending_list for a branch-restricted manager — **PROVEN (half) and fixed**

- `pending_list()` without a branch already gave his branch only: `c4_http_manager_pending_list_none_gives_his_branch_only` (PASS before).
- `pending_list(branch=<other branch>)` answered an empty list instead of a refusal (run 49158286750,
  `c4_http_manager_pending_list_other_branch_refused=FAIL 200 rows []`). Fixed in dd5a90f: refused `NOT_YOUR_BRANCH`:
  `c4_http_manager_pending_list_other_branch_refused`, `c4_manager_pending_list_other_branch_refused_in_process`; controls
  `c4_http_manager_pending_list_own_branch_positive_control`, `c4_http_accountant_pending_list_other_branch_positive_control`.

## Consequences of the fix that Michael should know (no decision taken for him)

- A send is now limited by the branch cash **in the books**. Cash sales of an open POS shift reach the books only at the shift closing, so a
  handover of today's takings before the shift is closed can be refused. This fits F25's rule that a handover is cash outside an open drawer,
  but it is a new limit (the CI branch cash book was 0 until a TEST entry funded it).
- The refusal shows no figure, but someone who may send can still narrow down the branch's book cash by trying amounts; every refused try is
  logged (`handover_over_cash`). If Michael prefers no limit, or only an owner alert instead of a refusal, it is a one-line change.

## Not tested

- The `/desk/paris-cash-handover` page in a browser; Administrator over HTTP (not in this review; the route guard is tested by call in f25).
- Concurrency on a real multi-server deployment (CI has one backend container with gunicorn workers/threads).


## After the review: D-113 (14 Dec 2026)

Michael chose an alert instead of the refusal. A send over the branch cash is now kept (Pending) and the owner is alerted (desk alert,
WhatsApp queued Pending, audit `handover_over_cash`); the lock stays. The refusal checks of claim 3b are replaced (D-072) by
`c3_two_simultaneous_sends_over_the_branch_cash_both_kept_exactly_one_owner_alert`, `c3_send_over_what_is_left_of_the_branch_cash_kept_pending_and_owner_alerted`,
`c3_over_cash_answer_to_the_sender_shows_no_book_balance_d035`, `c3_over_cash_alert_goes_to_the_owner_not_the_sender` and the control
`c3_send_within_the_branch_cash_positive_control_no_over_cash_alert`. Green: paris-features 49180548467 (commit 7aebb4c).
