# AGENT STATUS (branch paris-f-cash-handover)

## X25 — booking cash handover differences (D-121, fix for RF25 Q1), built by Claude Duet from 4858173

Done
- Tests first (34a40c7): `tests/paris/test_handover_difference_logic.py` (56 pure / static tests) and an X25 block in
  `tests/paris/f25_runtime_attacks.py` (`CHECK paris_f25 x25_*`). Red run 49716977172: unit 56 failed, the runtime X25 block did not run
  (`script_completed=FAIL`, the settings fields did not exist); the old f25 (110) and f25g (87) checks stayed green.
- Code (3ec5055, 7d6482d): on confirm with a difference, in the same transaction: shortage -> Journal Entry Dr staff-shortage account with the
  sender as Employee party / Cr branch cash; excess -> Dr branch cash / Cr cash over; linked to the handover (`difference_entry`,
  `difference_status`, remark). If it cannot be booked (no single Active employee record of the sender in the handover's company, an account
  not set, ERPNext refused) the confirmation stands, `difference_status = Not Booked` with the reason, logged, owner desk alert.
  `book_difference` (action HO-BOOK, Accounts Manager by default, never the sender, own branches) books it later. `waive_difference`: owner
  only (D-036 blind, own session, step-up, no API key), reason, never twice, refused if already deducted; books the shortage to the
  cash-shortage expense (from the employee, or from the branch cash when it was Not Booked); logged and the sender notified. The new entries
  are as final as the handover's (ledger guard). F16 link `payroll_deductions`, F17 link `unbooked_differences` (scoped like the handover
  lists); desk page section فروق التسليم; three owner-only settings (permlevel 1, `HANDOVER_OWNER_FIELDS`, account-type checks).
- Finding (proven, run 49717929954): an employee record linked by its User field gives the user ERPNext's Employee role, which D-032's
  sales-screen allow-list refuses. The sender's record is therefore also found by its company email (7d6482d); D-032 not changed; check
  `x25_d032_employee_user_link_refused_for_a_sales_screen_user` keeps the proof.
- d025dda: my own new runtime checks commit each confirmed handover before their refusal checks roll back (run 49719115398 lost the
  shortage handover to a rollback: 13 x25 checks failed for that test reason). No check weakened; none was ever green before.
- paris-features 49720250215 green on d025dda: f25 207 checks (97 x25) 0 failed 0 tracebacks, f25g 87/87, unit 216 passed.
- `docs/features/F25.md`: Differences section, settings, permissions, tests, known limits, merge points for F16 / F17.

Left
- Owner questions (in the X25 report): Employee role on sales screens vs the company-email link; staff employed by another company of the
  group; HO-BOOK default (Accounts Manager); the staff-shortage account type (follows ERPNext's Party Type Employee, Payable in the standard
  setup).
- Owner setup before use: the three X25 accounts in PARIS Settings, and an employee record (company email) for each sender.
- F16 / F17 are not merged into this branch (established practice: documented merge points, see F25.md); their screens must call the links.
- Review RX25.

Not tested
- The desk page section in a browser (static checks only).
- `waive_difference` / `book_difference` over real HTTP (tested by direct calls as each user; the Administrator route guard by refuse_request).
- Two waivers at the same moment from two sessions (row lock; tested sequentially).
- The account type ERPNext gives Party Type Employee on CI is read at run time, but the INFO line is not shown in the CI log.

## F25 CASH HANDOVER FROM BRANCHES TO THE MAIN TREASURY (D-085), built by Claude Duet from paris-audit d51a473

Done
- Tests first: `tests/paris/test_handover_logic.py` and `tests/paris/f25_runtime_attacks.py` (red commit 534eb09), then the code (6a992cc).
- `handover_logic.py` (pure), `cash_handover.py` (send / confirm / reject / cancel / my_list / pending_list / options, morning alert, guards,
  route guard), doctype `PARIS Cash Handover` (not submittable, track_changes 0, read-only fields, written only by the module), PARIS
  Settings fields `handover_treasury_account`, `handover_owner_account`, `handover_transit_account`, `handover_late_hours` (permlevel 1,
  owner only through `limits.HANDOVER_OWNER_FIELDS`, reason, logged; default 24 h at install), desk page `paris-cash-handover` (Arabic, RTL),
  hooks (appended, never replacing other features' hooks), blind MONEY_DOCTYPES.
- D-097: `permission_rules.py` and PARIS Permission Rule copied byte-identical from paris-f-cheques; actions HO-VIEW, HO-SEND, HO-RECEIVE,
  HO-CANCEL.
- `docs/features/F25.md`.
- CI paris-features green on 55429ba (run 48979990720): f25_runtime_attacks 110 checks, 0 failed, 0 tracebacks; unit PASS
  (147 pure tests). The first run (48979042461, 6a992cc) had one failed check, fixed in the test as below.
- One change to my own new runtime test before it was ever green (D-072): `receiver_confirm_attempt_logged` sets `frappe.flags.in_test` and
  flushes the deferred audit row by hand, as F10 does (in bench console there is no request, so `audit_log.defer` hands the row to a worker).
  The code was right; no check loosened.

Left
- Owner decision: where a confirmed difference (shortage / excess) is booked; today the ledger posts only what arrived and the shortage stays in
  the branch cash account (tied to the accountant's opinion D-014, pending).
- Owner setup before use: the three accounts in PARIS Settings (main treasury, owner cash, cash in transit).
- Independent review (D-085 asks one per feature).

Not tested
- The desk page in a browser (static check only: method names, RTL).
- The 09:00 scheduler job itself (run_alerts is tested directly).
- Real HTTP requests through before_request / after_auth (the route guard is tested by calling refuse_request). [V25: now tested over real
  HTTP for a non-owner System Manager, see below; Administrator over HTTP still not.]
- Concurrent double confirmation from two sessions (guarded by a row lock; tested sequentially only). [V25: now tested with two HTTP sessions.]

## V25 — Gemini's second-opinion review of F25 (13 Dec), each claim proven or disproven by real tests

Done
- `tests/paris/f25g_runtime_attacks.py` (85 checks) over **real HTTP** to the site's gunicorn (password login per user), written first
  (red run 49158286750 on 7671cd2). Results and check names: `docs/reviews/V25_gemini_claims.md`.
- Claim 1 (D-036 leak through HTTP routes, handover and its Journal Entry / GL rows): DISPROVEN, no change.
- Claim 2 (difference is a silent loss): DISPROVEN (books balanced, difference on the document, owner sees it, logged, desk + WhatsApp Pending).
- Claim 3: two sessions confirming at once DISPROVEN (one confirmation, one Journal Entry); two sends over the branch cash PROVEN, fixed
  (dd5a90f): `OVER_BRANCH_CASH` under a lock of the cash account.
- Claim 4: `pending_list(branch=None)` was already right; `pending_list(branch=<other>)` gave an empty list: PROVEN, fixed (dd5a90f):
  refused `NOT_YOUR_BRANCH`.
- D-113 (14 Dec 2026, Michael chose alert over refusal): a send over the branch cash is kept, owner alerted (desk, WhatsApp Pending, audit
  `handover_over_cash`), sender told `over_branch_cash` with no balance. Tests first a2b12e5 (D-072: the two V25 refusal checks replaced,
  reason in the commit; unit test red before the code), code 7aebb4c. paris-features 49180548467 green (f25 110, f25g 87).
- f25 runtime setup funds the branch cash with a TEST entry (ec18e80, D-072: setup only, no check changed), because the CI branch cash book is 0.
- CI green on ec18e80: paris-features 49159666201 (f25 110/110, f25g 85/85, unit PASS), paris-erp 49160570274, paris-pos-api 49160572301.

Left
- Michael: is a send limit by the **book** cash what he wants (open-shift sales are not in the books until the shift closes; the limit could
  also be an owner alert instead of a refusal)? Someone allowed to send can narrow the book balance down by trying amounts (each try logged).
- Owner decision D-014 (unchanged): where a confirmed shortage is booked.

Not tested
- The desk page in a browser; Administrator over real HTTP (route guard tested by direct call in f25).
- Concurrency on more than one backend server (CI: one container, gunicorn workers and threads).
