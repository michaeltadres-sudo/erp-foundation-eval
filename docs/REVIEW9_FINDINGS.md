# Independent review 9 — running notes

Target: paris-audit @ 3df81d3562c019fbb7dff77e72adbdfcb72f19c5. Reviewer branch: paris-review9 (from paris-review2 @ efda027).
Tests: tests/paris/review9_attacks.py. Workflow: paris-audit.yml on paris-review9 (developer's audit_pos.py and review3_attacks.py are
taken from the app commit; review8_attacks.py is the reviewer's unchanged file from efda027).

Runs: 46295478395 = INVALID (fixtures missing: the review files need the TEST modes of payment that audit_pos.py creates; no result).
46296110741 = first valid run (app 3df81d3): paris_audit 110/0/8, review8 13/2 (K03, S02), review3 11/0, review9 3 pass / 10 fail / 2 not tested.
46297180250 = rerun (app 3df81d3, same tests + fixes of test defects): paris_audit 110/0/8, review8 13/2, review3 11/0, review9 4 pass / 9 fail / 1 not tested.
R9-1 .. R9-6 below were reproduced in BOTH runs (46296110741 and 46297180250) = confirmed on 3df81d3.

## Findings (confirmed in two runs on 3df81d3)

R9-1 HIGH/CRITICAL — the status of a submitted shift can be rewritten (check A02)
  PUT /api/resource/POS Opening Entry/<name> {"status": "Closed"} answers 200 for a PARIS Cashier on his own submitted shift, for a
  selling branch manager on his own shift, and for a cashier on a COLLEAGUE's shift of the same branch. ERPNext marks status (and
  pos_closing_entry) allow-on-submit, PARIS Cashier has write on POS Opening Entry, and no PARIS hook guards an update after submit.
  Measured: the selling manager (blind before: refused) then read the branch total 15953.0 and his own shift's payments total 620.0
  (= what he sold); close_shift answers NO_OPEN_SHIFT for that shift (it can no longer be closed and matched on the cashier screen);
  a second POS Opening Entry was accepted while the first was never closed. Breaks D-032 (3) / D-035 (blind while a shift is active)
  and lets a shift escape the closing / cash-difference control. Log lines: "INFO paris_review9 A02 ...", "CHECK paris_review9 A02_...=FAIL".

R9-2 HIGH — a System Manager who is not the owner (and Administrator) becomes the owner (check H02)
  PUT /api/resource/User/<owner account> {"new_password": ...} answers 200 for sm2 and for Administrator; they sign in as the owner
  account and create a PARIS Figures Grant. The audit row names the owner account as the user. owner_account itself cannot be changed
  by them (all five routes OWNER_ONLY) — but the designation is only as strong as the account's password. D-033 (2) / D-034.

R9-3 MEDIUM/HIGH — a grant follows the user ID, not the person (check G04)
  The grant document's name is the user id at grant time. sm2 (not the owner) renamed the granted user, then renamed a never-granted
  cashier to the old id: that cashier read the branch figures (16293.0). No owner action, no figures_grant log row. D-034.

R9-4 MEDIUM — other branches' document counts for a branch manager and for a granted user (checks H01, G02)
  frappe.desk.notifications.get_open_count(doctype=Customer, name=<customer of another branch>, items=["Sales Invoice"]) answered 2
  for a BR4 branch manager and for a granted BR4 cashier, while their own list of that customer's invoices is empty (0). ERPNext counts
  with frappe.get_all (no permission filter, capped at 100). The app refuses only doctype Company. D-033 (1), D-034 (own branch only).

R9-5 LOW — rules that exist only in before_request do not apply on the legacy cmd route (checks C01, P01)
  POST / with cmd=<method> is run by frappe.handler for any path; blind.before_request returns early unless the path starts with
  /api/ or /printview. Measured for a blind cashier: Mode of Payment list answered (refused on /api), print HTML of his POS Opening
  Entry answered (refused on /api and /printview). Aggregates, reports, balances, customer overview, set_advances were all still
  refused on that route (method-level / query-level guards hold).

R9-6 LOW — an export route is open to a blind cashier (check P01)
  frappe.core.doctype.data_import.data_import.download_template(doctype=Sales Invoice, export_records=all) answered a CSV of invoice
  ids and paid amounts, while reportview.export_query and query_report.export_query are refused. (Row data, not a total.)

Open questions for the rerun: B01 "the refused role-profile edit is in the audit log" was False (R8-7) — needs the response text;
D01 owner + setup mode customer case (probably a missing Customer permission of the TEST owner = test defect).

## Passed in run 46296110741
A01 (R8-1: payment / opening rows after submit, 20 routes x 2 doctypes x cashier and Administrator + parent routes: nothing accepted,
rows and expected drawer 2500.0 unchanged), E01 (digest: delete / change / rename / forge by Administrator, sm2, owner: refused;
audit log row delete / change refused), G01 (grant routes incl. savedocs, cmd route, bulk, rename, Data Import: only the owner),
B01 allow-list part (acm / sm2 / Administrator cannot list xf or smx on any route; sm2 cannot list himself; the owner can; ly never
got Stock Manager), G02 own-branch totals (other branch 0.0, child rows 0.0), G03 shift boundary (all 10 routes refused at once after
opening, after a sale, after a draft / failed closing; revoke during the shift holds after closing; re-grant restores), D01 non-owner
cannot switch on / extend / move the end date; the mode counts as off past its end date and the job switches it off with a log row.

## Review of the developer's fixture edit in tests/paris/review3_attacks.py (3df81d3 vs efda027)
Diff = 7 added lines: Administrator designates the TEST owner `own` before `ensure_profile(P4O, W, ["own"])`, and `own` clears the
designation at the end. No assertion or expected value changed. Run 46296110741: review3 11/0 with that file. Not weakened.

## K03 / S02 (review 8, unchanged file) in run 46296110741
K03 actual: 'sm2 lists a System Manager + Stock Manager + Accounts Manager': 'CASHIER_ROLES' (old expectation 'ok') — the bypass
attempt is rejected for a non-designated System Manager. S02: see the final report.

## Added by run 46297180250
- R9-1 also for a GRANTED cashier with an open shift (D-035): after PUT status=Closed on his own shift he read the branch total 16413.0
  and his own shift's payments total 360.0 (= sold). No PARIS Audit Log row is written for any of these status changes ([]).
- G03: a cancelled closing (owner, exception_action) reopens the shift and the granted user is blind again on all 10 routes (PASS part).
- D01 PASS (owner-only setup mode; non-owner System Manager first configuration without reason = LIMIT_REASON_REQUIRED, owner = ok).
- Test defects found and fixed, NOT app defects: B01 role-profile edit hit Frappe's DocumentLockedError (417) so R8-7's log row was
  not exercised; D01 "owner creates a customer" (the TEST owner has no Customer permission); G03 expected "ok" where the helper
  returns "ACCEPTED".
- K03 / S02 (unchanged review 8 file): actual 'sm2 lists a System Manager + Stock Manager + Accounts Manager': 'CASHIER_ROLES';
  'sm2 first configuration of an existing profile, no reason': 'LIMIT_REASON_REQUIRED', '[SETUP_LOAD] by sm2': False. The original
  bypass attempts are rejected for a non-designated System Manager; the two checks fail only on their pre-D-033 expectation.

## Scope extension: paris-audit @ dceb416 (developer's D-035 head)
App delta 3df81d3..dceb416 = apps/paris_erp/paris_erp/audit_log.py only (defer() enqueues the refusal row when there is no request).
review8 diff efda027..dceb416: only the two expected values of K03 / S02 are replaced; every original request is still sent; steps
were added (designate an owner, repeat as the owner, clear). Runs against dceb416: see the final report.

## Final runs (tests @ 2d9f7a0)
- 46298176811, app 3df81d3: paris_audit 110/0/8; review8 (unchanged) 13/2 (K03, S02); review8 from the app commit 13/2 (same file);
  review3 (developer's fixture) 11/0; RESULT paris_review9 pass=7 fail=8 not_tested=1 blocked=0.
- 46298188092, app dceb416: paris_audit 121/0/8 (D35_01..06 PASS); review8 (unchanged) 13/2 (K03, S02); review8 as updated by the
  developer 15/0; review3 11/0; RESULT paris_review9 pass=7 fail=8 not_tested=1 blocked=0.
Same 8 failing checks on both heads: A02, G03 (R9-1), H02 (R9-2), G04 (R9-3), H01, G02 (R9-4), C01 (R9-5), P01 (R9-6).
Passing on both heads: A01, B01 (incl. R8-7 log row, after the test-defect fix), D01, E01, G01, G05, G06.
G05 (Data Import after Administrator makes the doctype importable with a Property Setter): Administrator's jobs end in Error, sm2 /
acm / the owner cannot create the Data Import; no grant made or changed. Recorded, not asserted: 0 control_change_refused rows for
the import attempts were visible 20 s later on both heads (the developer's D35_05 covers that log; possible queue timing).
G06: a granted approver with his own shift is blind on all 10 routes; a second shift on another profile is refused by ERPNext; a
shift in another user's name is refused by ERPNext.
Not tested: F01 (rejections vs mutual approvals) not attacked afresh — review 8 A01 passes unchanged in every run; G03b covered inside
G03 from run 46297180250 on (cancelled closing -> blind again).
Verdict for the reviewed scope: NOT READY (R9-1, R9-2, R9-3).
