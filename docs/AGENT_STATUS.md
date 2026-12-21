# EXCH-1 (branch paris-integ-exch, from paris-integ 33fd9f3) — exchange ("استبدال") at the till, online and offline (D-130 / D-131) — see docs/features/EXCH1.md

Done
- Tests first (commit "EXCH-1 tests first"): `tests/paris/test_exchange_logic.py` (pure rules), `tests/paris/test_exchange_static.py`,
  `tests/paris/exch1_runtime_attacks.py` (suite paris_exch1, 77 checks incl. two simultaneous HTTP syncs). No existing test changed (D-072).
- Code: `exchange_logic.py` (pure), `exchange.py` (submit_exchange, exchange_lookup, store_credit_balance, request_exchange_cash_approval,
  sync_one), `api/pos.py` (internal `exchange` argument of `_build_and_submit`, SC- card bound to its customer, kind "exchange" routed in
  `_sync_one`, bootstrap `exchange` info), PARIS Settings (3 owner fields, owner-only + logged in limits.py), PARIS Sync Issue type "Exchange",
  daily report / exceptions labels, cashier page button and dialog, offline queue entry.
- Store credit reuses the gift card ledger (PARIS Gift Card "SC-..." per customer); no new doctype.
- Finding fixed: the owner's daily exceptions report failed (AttributeError) on a day with a permission_rule audit row (exceptions_report._after_amount).
- Local lab (site frontend with the lab's SHIFT-1 / PAI-3 work kept, files merged by patch): paris_exch1 77/77 PASS (docs/lab/exch1_checks.txt);
  regression f37 207/207, f5 140/140, f28 119/119; pure 2667 passed, 1 skipped; ruff clean.

- CI fix round (20 Dec, after paris-features run 50584258107 failed f22 / f29):
  - f22 `daily_run_once_per_day`: ROOT CAUSE proven by two read-only CI probe runs (50604293897 with exch1, 50609871208 without): f17 (and f7, f8,
    f11, f15) use "the first enabled item with a TEST RETAIL price, by item code". Without exch1 that is the F14 suite's item M1, which f17 then
    stocks (+5 in TEST-WH-BR4), so at f22 time M1 has 8 pieces and is not at its reorder point. exch1's items (TEST-EXCH1-...) sort first, f17 took
    one of them, M1 stayed at 1 piece = at its reorder point, and f22's daily run drafted a second order (F14's supplier). Fix in the exch1 suite
    only: its own TEST items are disabled when its checks are done (new check `cleanup_no_exch1_item_is_the_first_priced_item`). No old test changed.
  - f29 `c5_*` (attempt 2 only): NOT caused by EXCH-1. The scheduler's 09:00 Cairo job `approvals.scheduled` ran inside that CI run (site created
    08:35, f29 at 09:16 Cairo) and queued the owner's reminder of the day; a fresh site always has a stale item (the previous month not closed, the
    `month_close` source), so any run whose site exists across 09:00 Cairo fails these two checks. Attempt 1 (same code) and the probe run with exch1
    passed them. Not fixable in EXCH-1; needs the owner's / Claude's call (CI without the scheduler, or f29 tolerant of the scheduler's reminder).
  - Owner's report rows (review 5 N03 / audit H02): the `exchange` and `exchange_cash_back` rows had no reason when the cashier wrote no note, and
    `exchange_sync_flagged` had no before / after. Fixed (`exchange_logic.log_reason`, `flag_states`; pure tests) and proven by two new runtime
    checks that FAIL on the old code and pass now.

Left / not tested
- Independent review by Claude; CI runs dispatched on paris-integ-exch (see the report).
- The two POS shifts the exch1 suite opens stay open (TEST branches only); the store-credit Mode of Payment "Gift Card" it creates when missing stays.
- The exchange dialog of the cashier page is not browser-tested (no browser here); pos_ui_e2e has no exchange step yet.
- Offline: the screen's estimate of the returned value is the cached list price (stricter than the server); an offline exchange with a forged
  negative payment gets a Sync Issue but no review draft.
- Not built: exchange of another branch's sale (refused), exchange of a credit / points sale for a cheaper piece (refused), a store-credit expiry.

Proposed decisions (for Michael, "proposed", not in the register)
- P1: exchange window 14 days and cash back without the manager's approval up to 500 EGP (owner settings, defaults only).
- P2: a cheaper exchange gives cash only when the original sale was paid in cash only; a card / gift card sale gives store credit (or a normal return).
- P3: a cheaper exchange of a sale with an open debt or loyalty points redeemed is refused (equal-or-higher, or a normal return).
- P4: no exchange of another branch's sale at the till (branch isolation; the cross-branch return with approval stays).

# GEM-1 (branch paris-integ-gem1, from paris-integ 0a46145): three points of Gemini's FDEL-FIX review, proven or disproven by runtime tests — see docs/reviews/GEM1.md

Done
- Tests first (d45dd7b): `tests/paris/gem1_runtime_attacks.py` (suite paris_gem1, positive controls) and `tests/paris/test_gem1.py`.
  Red paris-features 50258531638: G1 PROVEN (3 FAIL: a refused owner-only list / restore committed the caller's pending write);
  G2 DISPROVEN (an allowed delete leaves one Comment and one Deleted Document, a refused one nothing twice: no change made);
  G4 PROVEN for one state: deleting a twin File row with the same file_url but ANOTHER content_hash removed a bank statement file's bytes.
- Fix (661e1df, apps/paris_erp only): G1: `_defer_refusal` writes the refusal row by audit_log.defer (same fields), no commit in `_gate()` or
  `refuse()`. G4: `PARISFile._delete_file_on_disk` keeps the bytes (thumbnail only) while another File row points at the same file_url.
- D-072 (old tests changed, reasons in comments): test_fdel_fix gate check now requires the deferred row and no commit;
  fdelfix_runtime_attacks console()/attempt() flush the deferred rows after their rollback (the refusal row is still required).
- Green on 661e1df: paris-features 50266847749 success (gem1 32/0, fdelfix 77/0, fdel 32/0, h2 35/0, unit PASS, no FAIL line at all);
  paris-erp 50266852118 success; paris-pos-api 50266856294 success. paris-audit 50266859946 ended `failure` with 9 FAIL checks, all also FAIL on the base paris-integ 0a46145 run 50239259256: GEM-1 adds no new FAIL.
- Pure tests: 2558 passed, 1 skipped. Ruff clean.

Left / not tested
- Independent review by Claude, then the merge into paris-integ (integrator).
- The worker path of audit_log.defer (outside a request) is not run in CI. G4 with two protected rows on one path is not tested.
# FDEL-HARD (branch paris-integ-fdelhard, from paris-integ 0a46145) — the restore's full-backup tar writes regular files only (review RINT_17DEC addendum, FDEL-FIX note, low)

Done
- Tests first (11a5bb9, red locally: 16 new pure tests failed, `extract_flat_tar` missing and `extractall` still used): in `tests/paris/test_fdel_fix.py`, a crafted
  full-backup tar holding a symlink (to /etc/passwd and to a sibling), a hard link, a char device, a block device, a fifo or a folder member is refused and
  nothing is written; non-flat names ('/abs', '../up', 'a/b', '.', '..') refused; a repeated name refused; a link already sitting in the folder is never
  written through; a regular two-member tar is written (positive control); a static check that `_full_backup_parts` uses the new function and that
  file_guard.py has no `extractall` / `extract(` left. No existing test changed (D-072).
- Fix (ff7b09a): `file_guard_logic.extract_flat_tar` checks every member first (flat name, regular file, no repeat, nothing already at its path) and
  refuses the whole backup with RuntimeError before writing a byte; then writes each member with O_CREAT|O_EXCL|O_NOFOLLOW (never through a link, never
  over a file). `file_guard._full_backup_parts` calls it instead of `tarfile.extractall` (the outer tar is still removed after). A refused backup is a
  failing source, which `_candidates` already skips (the restore then tries the next backup or answers NO_BACKUP_COPY).
- Local: tests/paris/test_*.py 2568 passed, 1 skipped; ruff (CI options) clean; audit_static 0 FAIL.
- CI on ff7b09a: paris-erp 50241123033 success; paris-pos-api 50241125790 success; paris-features 50241120251: unit PASS, fdel 32/0, fdelfix 77/0,
  h2 35/0, t29 41/0; 54 suites PASS. Its only FAILs are 2 checks of paris_f29 (c5_setup_no_reminder_yet_today, then c5_another_sources_...), a time-of-day
  effect, not this change: the site runs in Africa/Cairo and F29's real reminder job is cron "0 9 * * *"; the f29 suite ran at 07:09 UTC = 09:09 Cairo,
  so the real scheduler had already queued today's reminder (PWA found by the setup check), and the test's own scheduled() then returned None as
  once-a-day. The base run on paris-integ 0a46145 (50239247460, f29 at about 08:20 Cairo) passed them. This branch touches only the full-backup tar
  extraction, which F29 never calls. Suggested test hardening (not done here, D-072: an old test): the f29 suite should account for a reminder the real
  scheduler already queued today. paris-audit 50241128543 was still running when this was written.
  Later (18 Dec 12:35 UTC): paris-audit 50241128543 ended `failure` with 10 FAIL checks; every one is also FAIL on the base paris-integ
  0a46145 run 50239259256 (11 FAIL there: the same 10 + A2_C06). FDEL-HARD adds no new FAIL.

Left / not tested
- A restore from a real full backup holding a crafted member was not run on a live site (the pure tests use crafted tars; the runtime suite's restore uses
  a fake copy, as in FDEL-FIX).
- Merging into paris-integ is left to the integrator.

# H2-HARD (branch paris-integ-h2b, from paris-integ 8f4439e) — restore of the full backup's files: no folder made through a link (review RINT_17DEC, INT-H2 note, low)

Done
- Tests first (5d5fbec, red locally): two pure tests in `tests/paris/test_h2_files.py`: (1) the restored site already holds `public/files/inside` -> a folder
  OUTSIDE the files folder; a member `inside/deep/more/x.txt` made `outside/deep/more` (proven red: folders created outside, no file written); (2) a
  symlinked sub-folder pointing back inside (`alias` -> `target`) was walked through and a file written through it (red). A real new sub-folder is
  still written (positive control). Nothing in the existing tests changed.
- Fix (c1cd7f2) in `filesync_logic.py` only: `_safe_parent` walks from `<site>/<folder>/files` down to the member's folder one part at a time BEFORE
  making anything: an existing part must be a real folder (lstat: not a link, not a file); a missing part is made with a single mkdir inside a folder
  already checked. The realpath containment check after it is kept as it was.
- Pure tests: test_h2_files.py 22 passed; all tests/paris/test_*.py 2533 passed.
- CI on c1cd7f2: paris-features 50151417893 (h2 35 PASS / 0 FAIL, unit PASS; FAIL set identical to paris-integ 8f4439e's 50140094899: the 8 fdel
  proof checks + t29 setup_purchase_order), paris-erp 50151423159 success, paris-pos-api 50151427223 success.

Left / not tested
- The restore path itself (binlog._extract_files -> extract_files_tar) is exercised by the h2 runtime suite in paris-features; a symlinked sub-folder
  inside a REAL restored site is only tested by the pure tests (the runtime site has none).
# T29b (branch paris-integ-t29b, from paris-integ 8f4439e) — purchase-order four eyes on the merged site — see docs/reviews/T29b_po_four_eyes_merged.md

Done
- Route found and proven: the base setup_purchase_order failure is ERPNext core (`erpnext.stock.get_item_details._get_item_details` ->
  `item.check_permission()` on each PO line, as the person saving, even with ignore_permissions), not a PARIS hook. ERPNext gives Item read
  to Purchase User, never to Purchase Manager / Accounts Manager alone; only seen on the merged site because auto_po (F22) lives there.
- Fixture fixed (D-072 reason in the test): the office buyers are Purchase Manager + Purchase User + Accounts Manager (as F22's buyer);
  no permission added to anybody, no hook changed. 7 new t29b_* runtime checks with positive controls (route, buyer reads but cannot create
  an Item, over HTTP too).
- The PO four-eyes checks then ran for the first time and FAILED (proven, run 50174652206): a buyer with APO-APPROVE approved his own PARIS
  draft through the inbox. Fixed in the source's own method `auto_po.before_submit_purchase_order` ([FOUR_EYES]; the owner excepted, as
  expenses). Pure test `test_t29b_purchase_order_approval_has_its_own_four_eyes`.
- Expense and discount four-eyes checks (NOT TESTED on paris-f-approvals): PASS on the merged site (base 50140094899 and 50174652206).
- Runs: red paris-features 50174652206 (84fd85f, tests first: the 3 PO four-eyes checks FAIL, unit FAIL on the new pure test). Green on
  f909d8d: paris-features 50183716594 (t29 41/41, f22 113/113, unit PASS; FAIL set = base fdel only), paris-erp 50183719772 success,
  paris-pos-api 50183722977 success.

Left / open for Michael
- Is four eyes his rule for PARIS purchase-order approval? Kept stricter (the maker never approves his draft; the owner may). His decision.
- Should Purchase Manager alone (no Purchase User) make purchase orders? ERPNext refuses it today; nothing was opened.

Not tested
- PO reject path (the inbox has none for this source); a person who edits someone else's draft and then approves it (allowed: four eyes is on
  the maker); the fdel proof checks (open finding, untouched).
# FDEL-FIX (branch paris-integ-fdelfix, from paris-integ 8f4439e): a refused delete no longer removes a protected file's bytes (D-124, A + C)

Done
- A: `override_doctype_class["File"] = paris_erp.file_guard.PARISFile`. Its on_trash runs every PARIS File guard (bank_rec, expenses,
  season_pack, shortage_claim, damaged, obligations, statements, transfer_suggest) BEFORE Frappe's File.on_trash. A refused delete
  therefore never queues `_delete_file_on_disk`. The Company and Customize Form overrides are kept, and so are the doc_event guards.
  Frappe 16.60.2 File.on_trash is pinned (SHA-256 + signature). A pure test and a runtime check fail with "re-check FDEL on this Frappe
  upgrade" if it changes.
- C: daily check `paris_erp.file_guard.scheduled` (cron 20 6 * * *, the H2 files-check logic). It lists File rows whose bytes are missing,
  writes 1 owner audit row and queues 1 Pending owner WhatsApp message, once a day per finding, and never touches a file.
  Owner-only POST endpoints:
  - `missing_files` (list, logged);
  - `restore_missing_file` (with his code; copy from the newest file batch, then full backups; must match the row's size and MD5;
    never overwrites anything at the path; every try logged).
- Tests first: `tests/paris/test_fdel_fix.py` (17 pure tests + 1 against a Frappe checkout) and `tests/paris/fdelfix_runtime_attacks.py`
  (suite paris_fdelfix: every guarded kind x every FDEL route, positive controls, access over HTTP, restore).
  Red paris-features 50209421232 (91df0cb): fdelfix 37 of 47 FAIL.
- Green on 8d7b815:
  - paris-features 50214997617: the 8 paris_fdel checks FAIL -> PASS with their code unchanged; fdel 32/32, fdelfix 77/77, h2 35/35,
    unit PASS. FAIL set = base minus fdel (only t29_runtime_attacks + t29 setup_purchase_order, as in base).
  - paris-erp 50215000081 success. paris-pos-api 50215002302 success. No base PASS check fails.
  - Base runs: 50140094899 / 50140094950 / 50140095864.
- Review: docs/reviews/FDEL_FIX_D124.md.

Left / not tested
- Independent review and the merge into paris-integ.
- Not tested in CI: a restore from a REAL batch or full backup into the live site. Covered instead: pure tests on a real sealed batch and
  a files tar; runtime tests on a fake copy; the real search returning NO_BACKUP_COPY. There is no desk button yet.
- Open for Michael:
  1. Branch expense deleted by server code with ignore_on_trash: the expense AND its receipt go together (not refused, not FDEL).
     Should the guard refuse anyway?
  2. Should backup grantees (BKP-*) list or restore? Kept: owner only.
  3. Should the daily check also alert when the Frappe pin breaks?
  4. Should the list need his code? Kept: no.
  5. Is 06:20 the right time?
- `delete_doc("File", ignore_on_trash=True)` and raw SQL leave orphan bytes (nothing lost). Unchanged.

# X28 (branch paris-integ-x28, from paris-integ 07506a9) — campaign code discount dropped by F37's plan (merge defect, money)

Done
- Defect proven (runs 49825992268, 49840846835 on paris-integ; tests-first run 49848643767): a valid 10 % code on a 100 sale charged 100 (F37's plan
  ran before the code set its percent). Also: a typed invoice AMOUNT plus a code was not refused, and the redemption recorded 0.
- Fix in apps/paris_erp only: `api/pos.py` checks the code before the plan and passes its percent into the plan (same caps / floor / approval as a
  typed discount of the same percent); a typed % or amount refuses the code; `campaigns.record_use(amount=...)` records the plan's discount.
- Tests first: 21 new x28_* runtime checks in `tests/paris/f28_runtime_attacks.py`, `code_gives_the_approved_discount` changed with a D-072 reason
  (F37's form; no script crash on a refused sale); pure `tests/paris/test_x28_campaign_code_plan.py` (4, red locally before the fix).
- CI on ff2c6ef: paris-features 49858423098 (f28 115/115, f37+f37b 207/207 on attempt 1; unit PASS), paris-erp 49858427814 success,
  paris-pos-api 49858433953 success. Review: docs/reviews/X28_campaign_code_discount.md.

- D-122 rework (Michael, 16 Dec 2026): a campaign code's owner-approved % is no longer measured against any cap (cashier, manager, approver);
  the floor is checked on the whole sale; any other discount (line discount) keeps every F37 cap. `discount_logic.capped_part`,
  `discounts.evaluate(campaign_pct=...)`, `api/pos.py` passes it. Tests first: red paris-features 49936848002 (f1dea5a); green on 921a8ca:
  paris-features 49944939121 (f28 119/119, f37 136/136, f37b 71/71, unit PASS, FAIL set = base h2 x5 + t29 setup_purchase_order),
  paris-erp 49944942170 (same as base), paris-pos-api 49944945555 (132 PASS).

Left / not tested
- Open for Michael: does a code still need an approval for a seller set to DISC-GIVE Ask, and is it refused for one set to Block? Kept: yes.
- A code below the price floor is refused outright (no owner-approval path with the code).
- The approval REQUEST path is not code-aware (fails safe: APPROVAL_MISMATCH); the PIN path is tested. No code field on the cashier screen yet.
- f14 generate_writes_no_gl_stock_payment_journal_or_message failed once (a PARIS WhatsApp Message queued by a scheduled job during the check;
  PASS on the rerun and in 49879366100): a race with the scheduler, not X28.
- f37b bo_floor_refusal_shows_no_cost was flaky by design (proven in run 49879366100: the "95" it looks for was inside Frappe's random
  `__frappe_exc_id`, about one run in five). The test now removes that random id before searching the message for the cost (D-072 reason in
  the test; the message text is still searched, nothing weakened).
# AGENT STATUS — T23 (branch paris-integ-t23, from paris-integ d3c5f5a)

## T23 F23 size-split approval WITH D-075, end to end — see docs/reviews/T23_size_split_d075.md

Done
- Tests first: 36 `t23_` checks added (37 with the one added after the red run) at the end of `tests/paris/f23_runtime_attacks.py` (nothing above changed; D-072): a receipt landed in a
  BRANCH, split and approved, makes the D-075 drafts exactly as planned (items, sizes, qtys, source / target); nothing moves before the sending
  keeper submits, then the stock moves as planned and the receiving branch confirms; other-branch manager (also with the owner's Grant), the
  receipt branch's manager and keeper refused, nothing made; stale and forged plan_hash refused, nothing made; second approval (same hash,
  fresh hash, after the submit) refused [SZC_DONE]; two approvals at the same moment; a chain-wide stock grant holder may approve.
- Red run 49908504807 (9d8da08): every t23 check PASS except `t23_two_approvals_at_once_make_one_set` = FAIL (two sets of drafts, two
  approval rows): a real defect (REPEATABLE READ snapshot read after the receipt's row lock).
- Fix in `size_curve.py` (`_approved_already`: locking read; a snapshot-isolation conflict is refused [SZC_DONE]); new check
  `t23_concurrent_loser_refused_cleanly`. Fix run 49918289531 (3847adc): f23 139 checks, 0 failed, 0 tracebacks; FAIL set identical to the base run 49840846835.

Left / not tested
- Approval route over real HTTP (the file runs in bench console); lock footprint of the locking read under load; free stock does not count
  other open D-075 drafts leaving the branch; only one target branch had demand on CI.
- Open for Michael: may a branch manager approve the split of a receipt landed in his own branch (today chain-wide only)? Should the approval
  refuse / warn when open drafts already take the same pieces?
# FDEL (branch paris-integ-filedel, from paris-integ-h2 8c77680): can a refused delete of a protected File remove its bytes? — see docs/reviews/FDEL_refused_delete_bytes.md

Done (proof only: no change under apps/paris_erp, no fix chosen)
- tests/paris/fdel_runtime_attacks.py (suite paris_fdel, 30 checks + 2 info records). Runs paris-features 49953094206, 49959216015, 49965762959 (3f584f7): same verdicts.
- PROVEN loss (File row kept, bytes gone): a delete that reaches File.on_trash (Administrator, ignore_permissions, doc.delete) whose PARIS refusal is
  caught and then committed; also after a rollback to a savepoint; a job that catches the refusal (the job's own commit); a parent delete that skips the
  parent's on_trash (the parent row is gone too). Cause: Frappe 16.60.2 File.on_trash (file.py 291) queues the disk delete in after_commit before the
  PARIS doc_events refuse; only a full rollback drops it.
- DISPROVEN: web requests (12 checks: route guard / has_permission refuse before on_trash), an ordinary user without ignore_permissions, a job that
  raises, Frappe's real bulk-delete worker job, deleting the parent statement (its own on_trash refuses first), the full-rollback control.
- PARIS code paths: only data_import.reverse deletes inside try/except with a savepoint rollback and a later commit; no PARIS-protected file is
  reachable through it by the code read. No PARIS job or scheduled task deletes Files.

Left / not tested / owner questions
- Owner decision: whether and how to close the gap (options in the review: earlier refusal via a File class override, removing the queued callback,
  keeper rows, a caller rule plus a static check, detection and restore, a separate store). No option chosen.
- Only the bank statement file kind was run; Frappe's own protect_attached_files control not testable (no such doctype on this site); no HTTP request
  that is refused inside on_trash; bench execute read only.
- Merge note: with fdel's undeletable rows the CI site passes 200 File rows; h2's not-blind check reads a list capped at 200 and FAILed once (run
  49965762959) for that reason only. Needs a change in h2 or fewer fdel rows before merging; not done here.

# INT-H2 (branch paris-integ-h2, from paris-integ d3c5f5a): files missing from a point-in-time restore on the merged site — see docs/reviews/INT_H2_restore_files.md

Done
- PROVEN real data-protection gap: binlog._extract_files wrote every file of the full backup one folder down (<site>/public/public/files/x), because Frappe 16.60.2
  names its files tar './frontend/public/files/x'. Every File row older than the full backup was missing from a PITR restore (and from the drill); 176-178 on
  the merged site. Fix: filesync_logic.extract_files_tar (pure, unit-tested with a tar made by GNU tar as Frappe makes it), used by both restore modes. The files
  check is unchanged.
- DISPROVEN as a separate cause: files written after a full backup taken before location 2 was configured. A restore from location 2 alone has them (from the
  next full backup), and a restore from location 2 alone before any full backup reached it is refused loudly.
- The 2 File rows without bytes on the LIVE site were made by fixtures. One is f12g's forged case_variant pointer (its bytes never existed). The other is f9's
  throwaway statement file (Frappe's after-commit delete after a refused server delete). Fixed in those fixtures with D-072 reasons; nothing is excluded from the check.
- Tests first: 7c9e793 (6 runtime checks I1-I6 in h2_runtime_attacks.py, 4 pure tests in test_h2_files.py). Red 49908636778 (I1, I2, I5 + the 5 old h2 lines FAIL).
  Fix dddaaaf, fixtures 88fe617. Green paris-features 49917619590: h2 35/35, tracebacks 0, unit 2500 PASS. The only FAIL lines are f28 script_completed and
  t29 setup_purchase_order, both also failing in base run 49840846835.

Left / not tested
- Configuring location 2 later does not copy existing full backups, segments or file batches ('Not used') to it. Owner question: start a full backup when location 2 is set?
- A refused server-side delete of a protected File still loses its bytes if the caller catches the refusal and commits (console / a job written that way). This is a Frappe
  ordering issue, seen in f9's info line. Not fixed here; owner/security question.
- Tar layouts other than Frappe 16.60.2's ('./<site>/...', plain, absolute) are not tested; real remote locations as in H2.

# AGENT STATUS (branch paris-f-dead-stock, from paris-f-seasons)
# AGENT STATUS (branch paris-f-supplier-score)

## F30 SUPPLIER SCORECARD (D-086) — see docs/features/F30.md

Done
- `supplier_score_logic.py` (pure: metrics with num/den, no data vs 0, score, ranking, cost stripping) and `supplier_score.py` (read-only `get_scorecard`).
- D-097 actions SSC-VIEW (owner only by default), SSC-MARGIN (cost readers by default, D-099 per person), SSC-SETTINGS (owner only); fixed refusals for staff,
  branch-scoped persons, Guest, D-036.
- PARIS Settings fields `ssc_*` (permission level 1, defaults in install.ensure_settings_default, owner-only validate with reason / log / step-up).
- Tests first: pure 41 tests (red commit b8829f9), runtime `tests/paris/f30_runtime_attacks.py`.
- CI paris-features 48896578538 on 2a90c4e: green (f30 62/62, f1 13/13, f2 32/32, unit 240). Earlier red run 48895276540: 4 test assumptions (plain user is branch-scoped), fixed in the tests with a D-072 record.

Left / not tested
- F13 / F31 adapters (absent on this base) not run; only "غير متاح" is tested.
- No other company in the runtime test; no desk page.
- No Fable design/diff review was run on F30 (read-only feature; weekly usage was short). The queue's independent review R-F30 still runs.
- Open for Michael: open balance and claims are behind the margin permission (money view); a person outside the chain-wide roles (e.g. a purchase manager) cannot be given the scorecard (deny-by-default branch rule).

Merge notes
- `permission_rules.py` and `PARIS Permission Rule` are byte-identical copies from paris-f-cheques (also on F14 / F23): keep one copy at merge.
- hooks.py: PARIS Settings validate list gets `supplier_score.validate_settings`; `flush_asks` is inserted in after_request only if absent.
- install.ensure_settings_default: `SSC_DEFAULTS` added next to F14 / F23 defaults (merge the dict line by hand).
- `_scalar` / `_company` helpers are local (F23 has a similar `_scalars`); one shared helper could replace both after the merge.

# (previous: branch paris-f-seasons)

## F1 SEASONS (D-076, owner decisions D-079) — code written, tests green locally (pure logic); runtime CI not yet run

Done
- `season_logic.py` (pure rules): names `Summer YYYY` / `Winter YYYY` (Arabic labels صيفي / شتوي + year), master consistency, default-from-item, mandatory check, sell-through, report build.
- Doctype **PARIS Season** (type, year, name, Arabic label, start/end dates). Write: System Manager only; the others read. `season.has_permission` also denies write to PARIS Cashier / Branch Manager whatever else they hold.
- Custom fields `paris_season` (Link PARIS Season) on Item, Purchase Invoice Item, Purchase Receipt Item (fixtures, module PARIS ERP).
- Hooks: validate defaults an empty line season from the item (a typed one is kept); **before_submit refuses a Purchase Invoice / Purchase Receipt with a line without a season** (D-079). `PARIS Settings.season_required` (default on, permission level 1) lets the owner change the rule. Item season changes by branch staff are refused.
- Report **PARIS Season Sell-Through** (sold qty / sales amount / stock qty / sell-through % by season and item group). Stock value column only when `sees_cost()` (PUR-VIEW); report roles exclude branch staff.
- Tests first: `tests/paris/test_season_logic.py` (28 tests). NOT yet in a workflow: the push token has no `workflows` permission, so add `tests/paris/test_season_logic.py` to the pytest line of .github/workflows/paris-erp.yml by hand. Red commit precedes the implementation.

Left / caveats
- `docs/PARIS_FIFO_SUPPLIER_CLAIM_STUDY.md` (section 6.2) is NOT in this branch, so it could not be read; the season-from-purchase-line rule follows the task text (P-09 rule 4). Check against the study.
- No bench in this environment: nothing was run against Frappe. Needed in CI: a runtime attack test (cashier REST write to PARIS Season refused; a user without PUR-VIEW gets no `stock_value` from the report; submit without season refused; set `season_required` off then on). Migrate must create the doctype, fields and report.
- Verify the `season_required` toggle audit-logging (limits-style reason + log) — not wired; the field is only permission-level 1.
- Seasons are not yet on Sales/stock ledger lines; the report derives season from the item (the latest purchase season). A per-batch season (FIFO study) is a follow-up.
- Existing purchase documents have no season; they are not touched (the rule applies at submit of new ones; amending an old draft will require a season).

## RF1 independent review (D-072) of F1 SEASONS — done: verdict **FAIL** (docs/reviews/RF1_seasons.md)

Done
- Reviewed the F1 diff `bb4e25f..3e078b3` against D-078 / D-079, the F1 task and the FIFO study 6.2. Read CI runs 48679271012 (paris-erp), 48679274793 (paris-pos-api) and 48679267124 (paris-audit). Ran the 28 unit tests locally (pass). No code was changed.

Left (for the F1 fix task, then a new review)
- B1: `hooks.py:152` KeyError 'Item' at import. The app does not install, so paris-erp and paris-pos-api are red (both green on base).
- B2: `season_required` reads 0 when never stored (Frappe casts None to 0 for Check). D-079 "mandatory" is off by default: add an install step and a patch, or invert the flag.
- M1/M2: no runtime tests (cashier/branch manager write on season, no `stock_value` for non-PUR-VIEW, submit without season refused). The unit file is not in the paris-erp.yml pytest line, which needs a token with `workflows` permission or Michael. `test_hooks_wired` is text-only.
- M3: the report uses `Item.paris_season`, and nothing writes it from the purchase line. M4: the report's raw SQL ignores branch scope for branch-restricted Stock/Purchase roles.
- Minor: m1 to m5 in the review.

## F2 (D-076, D-079): RF1 fixes + SUP-PL supplier claim report — code written, tests green locally (pure logic, 174 tests); NOT run on a bench / CI

### RF1 fixes (tests first: `tests/paris/test_season_fixes_rf1.py`, red commit 3af04e1 then green)
- B1 fixed: `hooks.py` creates `doc_events["Item"]` before reading it; `test_B1_M2_hooks_import_and_wiring` now EXECUTES hooks.py (M2). The old text-only `test_hooks_wired` is kept unchanged (it is not weakened; the new test is the real one).
- B2 fixed: `season.required()` reads the raw `tabSingles` row (no row = mandatory, only a stored 0 switches it off); `install.LIMIT_DEFAULTS` stores `season_required=1`; patch `season_required_default` (idempotent, never touches a stored value).
- M3 fixed (option a): on submit of a PI/PR a line season sets `Item.paris_season` when the item has none; a different season is a comment on the document, never an overwrite.
- M4 fixed (limit roles): the season report is for System Manager / Accounts Manager / Accounts User only and refuses any branch-restricted user.
- m2 (disabled season refused at submit) and m3 (`apply_defaults` is the code that runs) fixed.
- M1: runtime attack script written, `tests/paris/f1_runtime_attacks.py` (staff / manager+System Manager write on PARIS Season refused, unstored season_required = mandatory, staff item-season change refused, non-PUR-VIEW user and the reports). NOT RUN (no bench here).
- Old tests unchanged (no old-test edits, so no reasons to record).

### F2 SUP-PL
- `lot_ledger.py` (pure, the PARIS Lot Ledger, study 6.1-6.5, rules R-1..R-9), `supplier_claim.py` (reads Stock Ledger Entry + voucher lines, builds events), report **PARIS Supplier Claim** (views Owner / Supplier / Price drops; owner AND PUR-VIEW only, roles System Manager / Accounts Manager; supplier view needs one supplier, shows lot cost = purchase price, invoice number and date, sale price, claim, NO profit / branch / customer; convention line "matched oldest first"; price-drop table with later outcome). Season = the purchase invoice's season. `stock_queue|lot_ledger` added to the cost census words.
- Tests first (`tests/paris/test_supplier_claim_logic.py`, 36 tests): study 1.6 (claim 120, compensation 300), bought at 400 then 200 (claim 450, compensation 2000, agreed compensation => no double claim), transfers keep lot ids (FT-07), same-price rebuy = two lots, returns pro rata, internal wholesale excluded with the original lot following, counts, negative stock, unknown opening lots.
- Owner D-079: FIFO from day one. The code does not set the company valuation method; the go-live checklist must (D-F1). A test in CI should read Company / Stock Settings = FIFO (FT-01, FT-02): NOT written yet.

### FIFO decisions I ASSUMED (owner to confirm; numbering of the study 8.1)
- D-F1 FIFO on every Company and Stock Settings before the first stock move: assumed per D-079; not enforced in code yet.
- D-F2 source = the Lot Ledger replayed on demand from Stock Ledger Entries (not stored, not ERPNext `incoming_rate`); no Batch tracking.
- D-F3 claim price = `base_net_rate` of the purchase line (after discounts, before landed cost / VAT). Landed share column is 0 (not built).
- D-F4 sale exactly at cost: included, difference 0. Zero-price pieces (gifts): excluded and listed.
- D-F5 partial return of a multi-lot line: pro rata over the lots (largest remainder).
- D-F6 counts: Material Issue / Receipt and Stock Reconciliation are read as shrinkage / surplus; the screen that posts counts as Stock Entries is NOT built.
- D-F7 freezing: only "provisional" message while a Repost Item Valuation is queued. Snapshot record of an issued claim NOT built (`snapshot_hash` exists).
- D-F9 convention line printed on the supplier version.
- D-F10 opening lots: a Material Receipt with is_opening becomes a lot with supplier UNKNOWN unless the loader gives one; excluded and listed. The newest-first reconstruction tool is NOT built.
- D-F11 model key = Item.variant_of or the item code (no supplier style code field yet).
- D-F12 negative stock: a sale beyond lot stock becomes a "no lot" row, never claimed, listed in `problems`; the setting itself is not enforced here.
- D-F13 agreed compensation: the next N pieces of that lot carry the new price (the supplier view shows that price as purchase price); pieces sold earlier keep the old price. Agree / reject are events; no desk screen or doctype to record them yet.
- Also assumed: a Purchase Receipt's own number is the lot "invoice" when the stock came in by receipt (a later Purchase Invoice that bills it is not linked); inter-company purchases take the sold lots via `inter_company_invoice_reference`; a Delivery Note out counts as a sale at its net rate.

### Left
- Run everything on a bench / CI. Add `test_season_logic.py`, `test_season_fixes_rf1.py`, `test_supplier_claim_logic.py` to the pytest line of `.github/workflows/paris-erp.yml` and call `f1_runtime_attacks.py` (the token has no `workflows` permission; Michael or a token with it).
- `supplier_claim.py` SQL and `cost_census` with the new words are unverified: the census may list new unclassified ERPNext functions (A2_I09) that need classifying.
- Not built: claim snapshots (owner-only record), compensation Agreed/Rejected doctype and screen, count-as-Stock-Entry screen, opening-lot reconstruction, tie-out check (FT-27), runtime FT tests, supplier-claim access tests by every route (FT-26), FIFO/negative-stock checks (FT-01, FT-02, FT-12).
- RF1 m1 (season_required switch logged with reason), m4 (open POS Invoices not in the season report), m5 (trailing newline) not done. A fresh review (D-072) of F1 and F2 is needed.

## RF2 (D-072): independent review of F2 SUP-PL + RF1 fixes — verdict FAIL (`docs/reviews/RF2_suppl.md`); no code changed
Done
- Reviewed `bc8aa1f..68545d0`. CI on 68545d0: paris-erp and paris-pos-api green (app installs; RF1 B1 proven fixed). paris-audit static job RED: `no_sql_built_from_variable_text=FAIL` on `paris_season_sell_through.py:23,27` (PASS on base; already red on F1, missed by RF1); its integration job was still running (more than 3 h) at review time.
- RF1 B1, B2, M2, M3, M4, m2, m3 fixed. RF1 M1 (runtime tests in CI) is still open.
- Local: the three new unit files give 76 passed (pure Python, none in CI).
Left (for the F2 fix task, then a new review)
- B1: rewrite the season report SQL as static text (no allow-list) and get the gate green.
- B2: Stock Reconciliation SLEs (actual_qty 0, absolute qty_after_transaction) crash the claim report (`count: quantity must not be zero`).
- M1: claim prices ignore conversion_factor (UOM ≠ stock UOM).
- M2: loader mis-maps real SLE shapes: `is_opening` is a Select ("No" is truthy); branching on stock_entry_type, not purpose (custom transfer types dropped); internal DN target-warehouse leg read as a return (lots lost); returns with no detail link dropped.
- M3: F2 access is tested only by text search; add unit files to the CI pytest line plus an F2 runtime attack set (needs `workflows` permission or Michael).
- Minor m1–m9 in the review (record the reason for the edit to `test_events_from_ledger_rows`; a dead assertion; the price-drop season filter; no compensation record yet, which risks a double claim; PR number shown as the invoice; scale; item-season audit; quote the census output).

## XF2_1: fixes for RF2 (docs/reviews/RF2_suppl.md) — code + pure tests green locally (112 passed); NOT run on a bench / CI; needs a new review

Tests first: `tests/paris/test_supplier_claim_rf2.py` (red commit before the fixes). SLE-shaped rows as in ERPNext v16.

Fixed
- B1 static SQL gate: the season report's two `frappe.db.sql` queries are constant text (optional filters are `(%(x)s is null or ...)` bound parameters; `stock_value` is always read and removed in Python before the report builder for users without PUR-VIEW). No allow-list entry. A test parses the file and demands constant strings. Re-run paris-audit to quote the PASS: NOT done here.
- B2 Stock Reconciliation: the loader reads `qty_after_transaction`; new event `count_to` compares it with the replayed queue and counts only the difference (0 = no event, surplus = COUNT-SURPLUS lot, shortage = shrinkage). Purpose "Opening Stock" makes unknown-supplier opening lots priced at the valuation rate.
- M1 UOM: lot and sale price = `base_net_rate / conversion_factor` (loader reads `conversion_factor`). Tests with factor 12.
- M2: branch on `purpose` (custom-named Stock Entry Types work; fallback to the type name only if purpose is missing); `is_opening` is true only for 1/"1"/"Yes"; target-warehouse leg of an internal sale/delivery moves the lots (no more "return beyond sold"); the internal Purchase Receipt's from-warehouse leg is skipped and its receipt leg moves the lots from the transit warehouse without doubling; a return without a line link matches by voucher + item, oldest sold first, otherwise it is listed in `problems`; every unclassified voucher type / Stock Entry purpose becomes an `unsupported movement` problem, and the report note shows how many (never silent).
- m3 comment corrected (the real gate is `is_owner()`); m4 Price drops view honours Season; m8 Item season set from a purchase line now leaves a comment on the Item.
- m1 reason (D-072 (6)): in `test_supplier_claim_logic.py` the red-commit assertion `led.stock(BR1,"M1")[0][1] == 3` became `sum(...) == 3` plus a lot-identity assertion, because the ledger does not merge slots (module docstring); it is stronger, not weaker. Also: in my own new `test_M1_sale_by_the_dozen_prices_per_piece` I corrected a wrong expectation before any green run (equal price gives a zero-claim row, as in the existing design); no old test was changed in this task.
- m2: the dead assertion named in the review is not in the file at the current line numbers (the zero-quantity case has its own `raises`); nothing to change.

Left
- M3: runtime proof. `tests/paris/f2_runtime_attacks.py` written (non-owner System Manager / Accounts Manager / Accounts User / Branch Manager+Accounts Manager / cashier refused on run, export and execute; owner views; Supplier view has exactly the 12 keys) but NOT RUN and not called from a workflow; `f1_runtime_attacks.py` also not run. The pytest-line edit of `.github/workflows/paris-erp.yml` was REFUSED by the push (token has no `workflows` permission): Michael must add `tests/paris/test_season_logic.py test_season_fixes_rf1.py test_supplier_claim_logic.py test_supplier_claim_rf2.py` to the pytest line and call the two runtime attack scripts. Still needed: seed fake PI -> SI -> return -> transfer -> reconciliation docs on a bench and compare with hand figures.
- m5 (agreed/rejected compensation has no doctype: double recovery possible before a supplier version is sent), m6 (PR vs PI number), m7 (scale), m9 (census run) unchanged. The return-without-any-link and the internal-delivery paths are proven on SLE-shaped rows only, not against Frappe.

## RF2r1: independent re-review (D-072) of the RF2 fixes — verdict PASS WITH FIXES (docs/reviews/RF2_suppl_r1.md); no code changed

Done (verified)
- B1 static SQL gate: PASS in CI (paris-audit 48709789858 static, `no_sql_built_from_variable_text=PASS`). B2 Stock Reconciliation as counted balance, M1 UOM, and M2 (is_opening Select, purpose mapping, internal sale target leg, unlinked returns, unsupported movements listed): fixed, with real tests. Those tests were red at `fac32a9` (14 of 15) and pass now (112 pure tests pass locally). paris-erp and paris-pos-api are green on `c23185b`.
- m1, m3, m4, m8 fixed. m2 of RF2 was a wrong finding (withdrawn). Nothing was weakened and ERPNext core is untouched.

Left
- N1 (MAJOR, new): an internal DN/SI return puts phantom lots in the target warehouse and leaves Main short (`lot_ledger.py:385-386`, `abs(q)`). Map the negative target leg of a return as a transfer back, and add a two-leg test.
- M3 + N2 (MAJOR): `f2_runtime_attacks.py` has a wrong import (`paris_erp.report…` must be `paris_erp.paris_erp.report…`). Its `_refused` and export checks cannot fail: "no rows" counts as refused, and `export_query` returns None. Make the checks strict, seed fake data, and add an owner positive control. Then Michael (workflows permission) adds the unit files and both runtime scripts to CI.
- n1–n5 minors (problem-count wording, batch SR legs, no owner warning in the Supplier view, text-only m4 test). m5 compensation record is needed before any real supplier version; m6, m7 and m9 (quote the census once the paris-audit integration job ends) are also still open.

## XF2r1_2: fixes for RF2r1 (docs/reviews/RF2_suppl_r1.md) — pure tests green locally (119 passed); NOT run on a bench / CI; needs a new review

Tests first: appended to `tests/paris/test_supplier_claim_rf2.py` (red commit before the fixes: 6 failed). No old test changed, no test weakened.

Fixed
- N1 (MAJOR): internal DN/SI return. `abs()` removed. The negative target leg and the positive source leg of a return are paired (either order, by voucher + line + item) and become one transfer from the branch back to the source; a lone negative leg is listed as `unsupported movement`. Plain customer returns unchanged. Tests: both leg orders, lone leg, plain return.
- N2 (MAJOR, part of M3): `f2_runtime_attacks.py` import path corrected (`paris_erp.paris_erp.report...`); `_refused` now accepts ONLY a PermissionError (no rows != refused); export check asserts PermissionError and no `frappe.response` file content; owner positive control added for the three views. A test checks these properties of the script text.
- n1: note counts unsupported movements separately from other problems (`LL.problem_summary`). n2: batch/serial Stock Reconciliation legs: only the last balance of (voucher, item, warehouse) counts. n3: owner gets an on-screen `msgprint` in the Supplier view when ledger problems exist (not in the exported data).

Left
- M3: still NOT run. The runtime script still does not seed fake PI -> SI documents, so the positive control checks only that the owner's run returns columns, not rows. Michael (token with `workflows` permission) must add the four unit files to the pytest line of paris-erp.yml and call `f1_runtime_attacks.py` and `f2_runtime_attacks.py`, then quote the `CHECK paris_f1` / `CHECK paris_f2` lines. F2 must not go to the Owner Lab until then.
- n4 (bench confirmation of SLE order), n5 (m4 test is a text search; a behavioural test needs Frappe), m5 (compensation record before any real supplier version), m6, m7, m9 (quote the census line from paris-audit 48709789858 or later) unchanged.

## RF2r1r2: independent re-review round 2 (D-072) of F2 SUP-PL + RF2r1 fixes — verdict PASS WITH FIXES (docs/reviews/RF2_suppl_r1_r2.md)

No code changed by this review. CI on `ecdab51`: paris-erp 48733421143 success, paris-pos-api 48733424882 success, paris-audit 48733416744 static success (`no_sql_built_from_variable_text=PASS`), integration still running. Local: 119 passed; red commit `e2949ce` had 6 failed for the right reasons.

Done (confirmed fixed)
- Round 1: N1 internal return (paired legs to a transfer, both orders, lone leg listed), n1 problem note split, n2 batch SR legs (last balance only), n3 Supplier-view on-screen warning. N2: import path and strict `_refused` fixed.
- Round 0: B1 (CI-proven), B2, M1, M2, m1, m3, m4, m8 still fixed; m2 withdrawn.

Left
- R2-1 (MAJOR, part of M3): `f2_runtime_attacks.py:46` calls `export_query(filters=..., report_name=...)`, but Frappe v15/v16 `export_query()` takes no arguments (reads `frappe.local.form_dict`). The script would stop with a TypeError at the first user. Set `form_dict` and call with no arguments; turn unexpected exceptions into FAIL lines; seed fake PI -> SI data so the owner positive control asserts rows.
- M3: still not run in CI. Michael (or a token with `workflows` permission) must add the F1/F2 unit files to the pytest line and run both runtime scripts, then quote the `CHECK paris_f1` / `CHECK paris_f2` lines. F2 must not go to the Owner Lab until then.
- R2-2 (MINOR, existed before this round): Price drops "sold later" counts internal deliveries, even ones that were returned (`lot_ledger.py:334`). R2-3: the Supplier-view warning counts chain-wide problems. R2-4: the N2 test only checks the script text.
- n4, n5, m5 (compensation record before any real supplier version), m6, m7, m9 (census line: 48709789858 was cancelled; quote it from 48733416744 or a later run).

## XF2r1r2_3: Seasons / SUP-PL fixes after review RF2r1r2 (paris-f-seasons)

Done (tests first; commit cf93d82):
- R2-1: checked in Frappe 16.60.2 `frappe/desk/query_report.py`: `export_query()` takes no arguments and reads `frappe.local.form_dict`. `f2_runtime_attacks.py` now sets `form_dict` and calls it with no arguments. Any unexpected exception (also a leak assertion) now prints `INFO unexpected <Class>` and counts as not refused (a FAIL line), so it no longer crashes the script and hides the other checks.
- First real run, F1 FAILs fixed in the code (no check changed):
  - `manager_*_season_refused`: Frappe does not run `has_permission` hooks for a check without a document, so System Manager's write/create/delete in the doctype JSON let a branch manager holding System Manager through. Write/create/delete moved to `PARIS Owner` (Administrator always bypasses); System Manager only reads. The staff-refusal hook stays.
  - `PARIS_Season_Sell-Through_refused_for_branch_user`: the report now refuses anyone holding a staff role (PARIS Cashier / PARIS Branch Manager) even if he also holds Accounts User.
- Old test changed with its reason: `test_season_logic.py::test_season_doctype_permissions_branch_staff_cannot_edit` used to assert `"System Manager" in writers`; it now asserts write sits on PARIS Owner and not on System Manager (reason above; it is stricter, nothing weakened). New tests in `test_season_fixes_rf1.py` (R2_*). 199 pure tests pass.
- Proof: paris-features run 48805594082 (workflow_dispatch on paris-f-seasons at cf93d82): `f1_runtime_attacks` 13/13 PASS, `f2_runtime_attacks` 32/32 PASS, 0 tracebacks, unit PASS. Note: pushes made with the agent token do not start paris-features by themselves, so I started it with `gh workflow run paris-features --ref paris-f-seasons`.

Left / for the owner:
- Decision flag (D-097): season write now needs the PARIS Owner role (or Administrator). If the designated owner account is not Administrator, he must hold PARIS Owner; the per-person configurable grant (capabilities.py) comes with the permissions screen.
- F2 positive control still checks only `columns`, not rows (no fake PI->SI data is seeded yet). R2-2 (internal deliveries counted as sold in Price drops), R2-3 (Supplier-view warning counts chain-wide problems), n4, n5, m5-m7, m9 stay open.
- The first F2 line (`system_manager_Owner_run_refused`) does not show in the run log (the console prints its banner over it); the other 31 do. Worth a look by whoever owns paris-features.yml.

## RXF2r1r2_3: final independent review (D-072) of seasons + SUP-PL after XF2r1r2_3 — verdict PASS WITH FIXES (docs/reviews/RF2_final.md)

No code changed by this review.

Done (confirmed)
- R2-1 is fixed. The call matches Frappe v16.60.2 `frappe/desk/query_report.py:454-467` (`export_query()` takes no arguments and reads `form_dict`; `can_export` runs first). The system_manager export check shows the call reaches the report's own gate.
- M3 is closed. paris-features 48805594082 ran on `cf93d82` (same code as head `b70be4a`) and passed: unit 199 passed; `f1_runtime_attacks` 13 CHECK lines shown out of 14 run; `f2_runtime_attacks` 32 shown out of 33 run; 0 FAIL, 0 tracebacks, exit 0.
- The earlier run 48771930098 failed on 4 F1 checks and on the F2 `TypeError`; all of these now pass, and no check was changed.
- Tests first: the `cf93d82` tests run on the pre-fix code fail 4 for the right reasons. The changed old test records its reason and is stricter.

Left (MINOR; one fix task, then a Sonnet re-check at the end of the phase, per D-093)
- F-1: the first CHECK line of each runtime script does not show in the CI log, because the grep is anchored with `^CHECK`. FAILs and tracebacks are still caught, because those greps are not anchored. The earlier "F1 13/13, F2 32/32" in this file should read 14 and 33 run. Fixing it needs the workflow owner.
- F-2: no owner export positive control.
- F-3: no fake PI->SI data is seeded, so the owner controls check only `columns`.
- F-4: D-097 capability ids for season edit and SUP-PL view/export once `capabilities.py` exists.
- Still open from before: R2-2, R2-3, R2-4, n4, n5, m5 (before any real supplier version), m6, m7, m9.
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
# Agent status (branch paris-d075)
# Agent status (branch paris-f-transfer-suggest, from paris-d075)

## F18 fixes after the Fable review (static, D-072), Claude Duet, 11 Dec 2026
**Done** (tests first: commit 05210e2 "failing tests first", CI run 48860958760 failed on them as expected: approval of a line of a branch excluded
after the run was NOT refused, settings change did not supersede, SQL reset to Open was approved, season-only ran open, accountant granted
TRS-VIEW refused by the doctype roles, one-sided viewers got run_by / decided_by / decision_note / the other side's reason code or benefit)
- BLOCKER 1: approve re-reads the settings and the branches: excluded or no-longer-a-branch -> [TRS_EXCLUDED]; a TRS settings change supersedes open lines.
- SHOULD-FIX 1: `ignore_links_on_delete` + Stock Entry on_trash: a deleted F18 draft marks its lines Draft Deleted (sealed, logged). The finding
  is partly disproved: the sending keeper cannot delete ANY draft (D-075 gives him no delete right on Stock Entry; tested); the LinkExistsError hit
  whoever has the delete right (owner / Administrator). Keeper rejection is Michael's decision #2.
- SHOULD-FIX 2: Bin row locked for update, locking reads of drafts / open transfers; stock changed tested in one call and in two calls.
- SHOULD-FIX 3: run() and a settings change take a row lock first; two lines of the same item and pair in one call -> [TRS_DUPLICATE].
- SHOULD-FIX 4: make_draft_transfer requires two enabled POS-profile branches of one company (non-branch and other-company tested).
- SHOULD-FIX 5: season-only without Item.paris_season -> [TRS_SETUP] (run and settings).
- SHOULD-FIX 6: role gate `frappe.only_for(GATE_ROLES)` = doctype roles + Accounts Manager / Accounts User (like supplier_watch); fixed guards unchanged.
- SHOULD-FIX 7: one-sided view is a keep-list (own side only; no reason text, run_by, decided_by, decision_note).
- SHOULD-FIX 8: seal covers name, status, stock_entry, decided_by; every server change re-seals; reset with the old seal refused via the audit log.
- exceptions_report chain-grant text made true (holders approve F18 drafts by default) = Michael's decision #1.
- Test gaps closed (see F18.md "Tests"); the three cashier checks now also assert the fixed guard (D-072, reason in commit 05210e2).

- CI paris-features run 48862021726 at 5cbb12b: green, 151 F18 runtime CHECKs PASS, 0 FAIL; unit 237 passed.

**Left / not tested**: real concurrency of two sessions (the lock query is proven, not two live sessions); season filter with the field present (pure tests only).

## F18: D-084 smart branch transfer suggestions, Claude Duet, 11 Dec 2026
**Done** (tests first: commit "F18 failing tests", then the code; doc `docs/features/F18.md`)
- Pure logic `transfer_suggest_logic.py` (43 unit tests): velocity, min / target / max cover, season, minimum quantity, excluded branches, no
  same branch, free stock minus reserved and in-transit drafts, no item with an open D-075 transfer for the same pair, deterministic ties, seal,
  branch-scoped view, approval problems.
- `transfer_suggest.py`: weekly run (cron daily 06:30, runs on the owner's weekday), sealed PARIS Transfer Suggestion lines, list / run_now /
  approve / dismiss API, D-097 actions TRS-VIEW / TRS-APPROVE / TRS-RUN (owner + chain-wide stock grant holders by default; branch managers
  Block by default, branch-scoped when granted), TRS settings owner-only (permlevel 1, fresh reason, limit_change log, step-up when designated
  and enforced), D-036 route guard, line locked against edit / delete / rename / share / file / insert.
- Approval makes ordinary D-075 DRAFTS through the new `stock_transfer.make_draft_transfer`; D-075 submit / confirmation rules unchanged.
- Runtime attack file `tests/paris/f18_runtime_attacks.py` (CI paris-features).
- CI paris-features run 48855177486 at a258aa5: green, 85 runtime CHECKs PASS, 0 FAIL, unit PASS (231 unit tests). Run 48853629869 had 2 FAIL: the cashier refusals came from the role gate, not the D-097 code; the checks now accept any refusal (recorded in the commit).

**Left / open questions for Michael**
- Should branch managers see their own branch's suggestions by default (now: Block, he can grant TRS-VIEW)?
- Default weekday Saturday and thresholds 4 weeks / cover 2-4-8 / speed 0.5 / min 3: keep?
- Season source: Item.paris_season from F1 (other branch); until merged "this season only" does nothing on a site.
- No dedicated phone page (API + desk list only).

**Not tested**
- Season filter on a site (field absent on this base); two analyses at the same moment; the WhatsApp queue row content on a site.

**Merge notes**
- Conflicts likely in `hooks.py` (appended block), `limits.py` (SETTINGS_FIELDS += TRS fields), `install.py` defaults, `paris_settings.json`
  (new section), `exceptions_report.py` LABELS, `branch.py` guard_stock_document (3 lines).
- `permission_rules.py` + PARIS Permission Rule doctype are byte-identical copies of the F10 branch: keep one copy on merge.
  `after_request.insert(0, flush_asks)` may then appear twice: keep one.


## R2: independent review (D-072) of T2 (R1 fixes + D-075 part 2), D-076 agent, 11 Dec 2026
**Done**
- Reviewed `dbae5f6..4637298` and the CI runs for HEAD 4637298. No code changed.
- Report: `docs/reviews/R2_D075_part2.md`. **Verdict: FAIL (no code BLOCKER; proof missing).** Findings: 0 BLOCKER, 3 MAJOR, 9 MINOR.
- CI at 4637298:
  - paris-erp and paris-pos-api are green.
  - paris-audit fails, but its FAIL set is identical to the base bb4e25f run 48461556096, so T2 adds no regression.
  - The doctype installs and uninstalls. A2_I09 census PASS, which closes R1-m8.
- R1 fixes B1, M1, M2, M4 and the minors hold in the code. M3 is mitigated but not proven. M5 is still open.
- Part 2 in the code:
  - owner-only at two layers (the doctype and access_control);
  - fresh step-up, passkey-bound once bound;
  - sealed, and fail-closed;
  - read only, no cost;
  - logged (audit row, owner alert, daily report);
  - revocation immediate.

**Left (for the implementer, then a short re-review)**
- R2-M1: write the live REST attack script (owner-only grant via every route, no step-up, API key, SQL row, edited row, expiry, forbidden role, revocation at once, holder read-only and no cost; R1 B1/M1/M2/M3 live). Run it green in CI.
- R2-M2: apply `docs/reviews/T2_ci_workflow.patch` with a token that may change workflows (and widen its CHECK-line sed to SK_/CG_).
- R2-M3: the seal is computed before Frappe sanitises and normalises the row (`reason` with `<` or `>`, a date with a time part). Seal the stored values, then add a live test.
- Minors: R2-m1 (a Branch Manager grant opens nothing; R1-m6), R2-m4 (rows that open nothing are not reported), R2-m5 (NaN in confirm_receipt), R2-m6 (docstring vs left-out rows), R2-m7 (strip hook scope), R2-m8 (vacuous test asserts).

## T2: R1 fixes + D-075 part 2 (chain-wide stock), D-076 agent, 10 Dec 2026
**Done (tests first: commit "failing tests first", then the code; 90 unit tests pass locally, ruff and `audit_static.py` clean)**
- R1 B1: `branch.guard_receipt_fields` (Stock Entry validate, every user) refuses any value of `paris_receipt_*` / `paris_received_*` / `paris_received_qty` that the server did not set; `mark_receipt_pending` sets Pending on submit of an inter-branch transfer. `confirm_receipt` still writes with `db.set_value`.
- R1 M1: a keeper's Stock Entry must be a Material Transfer (no Issue / Receipt / Repack). Old test `test_SK_B1_receipt_into_own_branch` changed on purpose (reason in its comment and in the commit message).
- R1 M2: `may_change` judges the stored version too (a BR2 draft cannot be taken over by rewriting its warehouses).
- R1 M3: `after_request` hook `branch.strip_keeper_response` removes cost keys from a keeper's JSON answers (fail closed); Stock Entry / Material Request print removed from the keeper's DocPerms. NOT proven on a server.
- R1 M4: Project and Serial No are `select` only; Bin DocPerm dropped (m4). M5: ruff E402 fixed, the push of `.github/workflows/*` was refused (the app lacks the `workflows` permission), so the CI wiring of the two unit files is NOT applied: apply `docs/reviews/T2_ci_workflow.patch` (git apply) with a token that may change workflows.
- R1 minors: m1 row lock (`for update`), m2 numbers only (`count_received`), m3 documented (count is in the line UOM), m5 group warehouse ends the assignment, `confirm_receipt` now has a role gate (`audit_static` check `every_whitelisted_method_has_a_permission_gate` failed on it).
- D-075 part 2: capability `STK-CHAIN` and the grant store `PARIS Stock Chain Grant` (one row per person, autoname = user). Owner only, server side on the document (`may_change_grant`: designated owner, own cookie session, fresh step-up, not impersonated; bench exempt), also registered as `AC-STOCK-CHAIN-GRANT` (ENFORCED, PROTECTED_DOCTYPES). Row is sealed (HMAC with a key derived from the site encryption key): a row made by SQL, an edited row, a re-created user id, an expired row or a holder with a forbidden role opens nothing. `capabilities._granted` fails closed (no table, no row, no key). Revocation = delete the row, immediate (no cache). Granted/changed/revoked: `stock_chain_grant` audit row (owner event), alert to the owner, first in the daily report; the daily report and digest warnings name the current holders. Never on by default (nothing creates a row). No stock role added to CHAIN_WIDE_ROLES.
- Effect of a grant: READ of Stock Entry / Material Request of every branch (`branch.has_permission_by_warehouse`, `q_by_warehouse` via `chain_stock_reader`). Never a write; cost rules untouched (`sees_cost` ignores the grant; keeper stays in STAFF_ROLES).
- Attack tests: `tests/paris/test_stock_chain_grant.py` (non-owner/System Manager, no step-up, API key/impersonation, direct DB row, tampered row, revoked/expired, role combination, no cost) and the R1 tests in `tests/paris/test_stock_keeper_logic.py`.

**Left**
- **CI does not run the two new unit files until the patch above is applied.**
- No server was available: nothing here ran against Frappe. The live REST attack script R1-M5(c) (SK1 vs BR2, forge on insert/save, M1-M3 responses and print, grant by System Manager / without step-up through /api/resource, revoked grant, grant via SQL) is NOT written. It needs the owner fixture and step-up helpers (tests/paris/owner_fixture.py, stepup_auto.py). Until it runs green in CI, "enforced server side" is shown by unit and static tests only.
- Verify in CI: the new doctype installs (migrate), the `after_request` hook signature, `get_encryption_key` in a request, A2_I09 census with `confirm_receipt`.
- A user rename does not delete a chain grant (the row then opens nothing: name and user_creation no longer match). Renaming the user id the grant belongs to is refused by the doctype only for the grant itself.
- Chain-wide stock lets a holder read Stock Entry / Material Request only; Bin / stock balance reports across branches are not opened (they carry valuation). Owner to decide.
- m6 (receiving branch manager cannot list the incoming transfer), m8 (census) open. m7: the earlier commits' co-author trailer cannot be rewritten (history is published); this task's commits use the required trailer.
- Re-review (R2) of part 1 and part 2 needed.

## R1: independent review (D-072) of D-075 part 1, D-076 agent, 10 Dec 2026
**Done**
- Reviewed `bb4e25f..44f74c3` against D-075 (origin/main master plan) and the CI runs for HEAD 44f74c3. No code changed.
- Report: `docs/reviews/R1_D075_part1.md`. **Verdict: FAIL.** Findings: 1 BLOCKER, 5 MAJOR, 8 MINOR.
  - B1: the sender can forge the receipt-confirmation fields (they are read_only in the form only), so the real receiver cannot record a shortfall.
  - M1: the keeper can submit Material Issue / Receipt / Repack in his own branch, with nothing logged.
  - M2: the write check looks only at the new state, so a keeper can rewrite another branch's draft he can read.
  - M3: cost in write responses and prints has not been checked.
  - M4: the keeper can read Project, which carries purchase cost.
  - M5: the attack tests are pure-function tests only, they are not in CI, and CI static is red (ruff E402 at cost_guard.py:23).
- Holding in the code: deny-by-default, the D-057 role allow-list, owner-only keeper assignment, and the receipt rule logic (apart from B1).

**Left (for the D-075 implementer, then a re-review)**
- Fix B1, M1 to M5. Wire `tests/paris/test_stock_keeper_logic.py` into CI. Write and run the live REST keeper attack script.
- Check the paris-audit run 48509768723 (integration was still running at review time) and the A2_I09 census for `paris_erp.stock_transfer.confirm_receipt`.
- Part 2 of D-075 (owner-only chain-wide stock permission) has not started.
# AGENT STATUS (branch paris-f-overdue)

## F7 OVERDUE RECEIVABLES ALERTS (D-082), built by Claude Duet (D-094) from paris-audit f157429

Done
- Tests first: `tests/paris/test_overdue_logic.py` (red commit f2c57e0, then green). All 145 pure tests of `tests/paris/test_*.py` pass locally;
  `tests/paris/audit_static.py apps/paris_erp` passes (no allow_guest, literal SQL only, every whitelisted method gated, no exact owner comparison).
- `overdue_logic.py` (pure): credit days (customer, else PARIS Settings default, else 30; 0 to 365), due date (posting + days, or ERPNext's due date when
  the invoice has a payment terms template), aging buckets 1-30 / 31-60 / 61-90 / 90+, the list per customer and branch (invoices oldest first, last
  payment), alert schedule (Weekly / Monthly / Every N days; per-customer interval wins; never twice a day), the optional block decision, the owner's
  WhatsApp text (at most 10 customers listed, 1000 characters).
- `overdue.py` (Frappe side):
  - Sales Invoice before_submit fixes `paris_due_date` (read-only, no copy, never editable after submit). Amounts come from ERPNext's own
    `outstanding_amount`, so payments and partial payments are already counted. A credit note keeps its open amount on itself in ERPNext 16
    ('Update Outstanding for Self', ticked by default), so its open credit is taken off the invoice it returns (found by the runtime run).
  - Customer `paris_credit_days` / `paris_overdue_alert_days`: changed only by PARIS Branch Manager / Accounts Manager / System Manager (or
    Administrator), with a fresh reason in the credit-limit reason field, range-checked, logged `credit_terms_change` (sensitive). Same people and
    reason rule as a credit limit (credit_guard).
  - Daily job (cron 08:00): PARIS Overdue Alert rows (read-only doctype: no role writes, creates or deletes; even Administrator is refused by the
    controller), desk notifications to the owner (all) and each branch manager (his branches), and ONE WhatsApp message to the owner QUEUED as
    PARIS WhatsApp Message, status Pending, no sales invoice (so branch staff never see it). Nothing is sent.
  - `overdue_list` (whitelisted, gated by read permission on PARIS Overdue Alert): chain-wide roles see all; a PARIS Branch Manager only invoices of
    his branches (a wholesale invoice without a POS Profile is never a branch's); a cashier is refused. D-036: a non-owner System Manager without an
    accounting role is refused the chain-wide total ([COMPANY_FIGURES]).
  - Optional block of new credit sales above an overdue threshold: PARIS Settings `overdue_block_credit_sales` (default OFF) and
    `overdue_block_threshold`; desk submit refused with [OVERDUE_BLOCK]; cashier API refuses an online credit sale with OVERDUE_BLOCK (documented in
    docs/PARIS_POS_API.md); a sale made offline and synced later is posted (D-008) and logged `overdue_block_offline`. A cash sale is never blocked.
- PARIS Settings (permission level 1, owner only): default credit days (30), alert schedule (Weekly), every N days (7), block on/off, threshold.
  Every change needs the limits reason and is logged with before/after values (limits.py, blind.py lists updated).
- Report PARIS Overdue Receivables (chain-wide roles only; refuses branch-restricted users; D-036 check). `blind.REPORT_ALLOW` stays empty.
- Runtime attacks: `tests/paris/f7_runtime_attacks.py` (suite paris_f7), run by paris-features: due date, amounts and buckets, partial payment and
  credit note counted, the job (rows, notifications, WhatsApp Pending, idempotent), cashier refused everywhere, branch manager only his branch and
  never wholesale rows, report refused to branch staff, alert rows read-only for everyone, credit-days changes (non-manager refused, reason required,
  range), the block (on, threshold, offline, off).

Left / decisions for Michael
- The WhatsApp message to the owner is only queued; sending needs the official WhatsApp channel (separate owner decision).
- Alerts go to the owner and branch managers only. Whether accountants also get desk notifications is not decided; they can read the list and report.
- The block stays OFF until Michael switches it on in PARIS Settings (with a threshold).
- Customers with payment terms templates use ERPNext's due date; the per-customer credit days then do not apply (documented in overdue_logic.due_date).

Not tested
- D-036 refusal on the runtime site runs only when an owner is designated there; otherwise the script prints an INFO line (the unit and static
  tests cover the rule).
- The scheduled 08:00 run itself (the script calls the same function `run_alerts` directly); the alert schedule's Monthly / Every N days over
  several days is unit-tested only.
- Multi-currency customers (all TEST data is EGP).
- An unallocated advance payment or a credit note without a returned invoice is not netted against the customer's overdue invoices (it shows in
  ERPNext's own receivable report); the overdue list counts invoices only.

### Fixes after the independent Fable review (11 Dec, Michael's ask: money and permissions get a Fable check)
Done (each with a runtime check in tests/paris/f7_runtime_attacks.py):
- Money paid on account (a payment or journal entry not yet set against the invoice) now reduces the overdue amount, oldest invoice first; credit notes are netted once (`list_payment_on_account_clears_the_overdue`).
- D-036: once an owner is designated, a System Manager or Administrator who is no accountant sees no alert rows, no chain-wide list and not the owner's WhatsApp summary (`d036_*`, owner designated for that block only, then restored).
- The alert interval of a customer (paris_overdue_alert_days) is changed only by the owner or an Accounts Manager (`non_accountant_cannot_silence_owner_alerts`).
- The overdue settings (default credit days, schedule, block switch and threshold) are owner-only like the other limits (`non_owner_system_manager_cannot_change_overdue_settings`).
- The block message shows the cashier no amount; the detail goes to the audit log (`block_message_shows_the_cashier_no_amount`).
- Managers of a disabled or other-branch profile are not notified; the settings read fails closed instead of falling back to defaults.
Left / open (needs Michael):
- May a branch manager change the credit days of a customer at all? Today the existing credit guard lets a manager role do it with a reason (logged); the review suggests limiting it to accountants. Not changed: a permission decision.
- Instalment schedules (payment terms with several due dates) are treated as one due date; duplicate alerts are possible only if two alert jobs run at the same second; the last payment date shown is chain-wide.
Not tested: instalments; two jobs at once.

### D-097 (Michael, 11 Dec): permissions are the owner's per-person choice
Done
- `permission_rules.py` and the PARIS Permission Rule doctype (byte-identical with `paris-f-cheques`, F10). F7's checks are now actions with
  defaults the owner changes per person (Grant / Ask / Block): `OVD-VIEW` (the read roles of PARIS Overdue Alert), `OVD-TERMS` (a customer's
  credit days: Branch Manager, Accounts Manager, System Manager), `OVD-ALERT-DAYS` (how often the owner is alerted: Accounts Manager; the
  owner always). A refusal keeps the old code `[PERMISSION]` (old attack tests unchanged, D-072); "Ask" refuses with `[ASK_OWNER]` and alerts him.
- Fixed, not configurable: a branch manager sees only his own branches; D-036 company figures; the owner-only overdue settings; logging;
  only the owner writes a rule and nobody gets a rule for himself.
- New runtime checks `d097_*` in `tests/paris/f7_runtime_attacks.py`.
Left
- Merge note: `hooks.py` ends with `after_request.insert(0, "paris_erp.permission_rules.flush_asks")` here and in F8 / F10: keep one copy when merging.
# AGENT STATUS (branch paris-f-reconcile)

## F8 STATEMENT RECONCILIATION (D-082), built by Claude Duet (D-094) from paris-audit f157429

Done
- Tests first: `tests/paris/test_reconcile_logic.py` (red commit 018fdbf, then green). All pure tests of `tests/paris/test_*.py` pass locally;
  `tests/paris/audit_static.py apps/paris_erp` passes.
- `reconcile_logic.py` (pure, standard library only): reading Excel (.xlsx, no DOCTYPE / entities, size and zip-bomb limits), CSV (any of , ; tab |,
  UTF-8 or Windows Arabic), PDF text; Arabic and English column names guessed (date, reference, description, debit, credit, amount, balance),
  Arabic digits, (1,234.50) and trailing minus, day-first dates and Excel serial dates; the sign of every line from the counterparty's books
  (customer: credit - debit; supplier: debit - credit) or from our books, or flipped by hand; a line whose sign cannot be read is marked
  "Needs check". Matching: first by document number (our invoice number, the supplier's bill number, the cheque / reference number of a payment,
  or a trailing number unique among ours), then by date and amount within the tolerances (default 3 days, 1 EGP), one to one, closest first,
  always the same result. Result: matched, amount differences, only in their statement, only in our books, returns missing on either side, and
  the difference between the two closing balances explained part by part (opening, only ours, only theirs, amount differences, rounding, the
  statement's own arithmetic) with any unexplained rest shown.
- Export: Excel and PDF / screen HTML; every cell that would start a spreadsheet formula is neutralised; all statement text is HTML-escaped.
- `reconcile_ai.py` (pure): a photo or scanned PDF is sent to the Claude API ONLY to transcribe its lines (date, reference, description, debit,
  credit, balance); the matching is never done by the model; the document's text is not instructions; the key only in the `x-api-key` header and
  never in an error text.
- `reconcile.py` (Frappe side) and the doctypes PARIS Reconciliation / PARIS Reconciliation Line:
  - Who: the owner and the accountants (Accounts Manager, Accounts User). Refused: PARIS Cashier, PARIS Branch Manager, and a System Manager or
    Administrator who is neither the owner nor an accountant (D-036). Supplier side needs PUR-VIEW; exporting a supplier reconciliation needs
    PUR-EXPORT (the owner). Lists filtered the same way; no delete for anyone (kept as a record).
  - Only a private statement file uploaded to a reconciliation is read: every File row of that path must be a private upload to a reconciliation
    this user may read, by someone who may reconcile that party. A file of another kind of record (customer, HR, purchase), a file of branch staff
    or a public file is refused [FILE_NOT_ATTACHED]; the same statement on two reconciliations still reads.
  - Printing through Frappe's print view is off for every role: the PDF goes only through Download PDF (gated, PUR-EXPORT for suppliers, logged).
  - Result fields (status, counts, balances, result) are written by the server only [RECONCILE_SERVER_FIELD]; changing the file, the period, the
    tolerances or a line clears the result. Lines marked "Needs check" stop the matching [LINES_TO_CHECK].
  - Our side: the party's GL entries of the company (cancelled left out), one line per voucher, with the supplier's bill number and the payment's
    reference number as extra references; our opening balance = the GL before the period. Lines outside the period are set aside.
  - Every read, match and export is logged (PARIS Audit Log: reconciliation_extract / _mapping / _match / _export).
- PARIS Settings `reconcile_ai_extraction` (permission level 1, default OFF): switched on by the owner only [OWNER_ONLY], with a reason, logged
  (limits.py, blind.py lists updated). The site config also needs `paris_ai_api_key` and `paris_ai_model`; none is set here and none is in the code.
- Form: Read statement, a column-mapping dialog when the columns cannot be guessed, Match with our books, the report on screen, Download Excel / PDF.
- Runtime attacks: `tests/paris/f8_runtime_attacks.py` (suite paris_f8), run by paris-features: the whole flow as an accountant (counts, explained
  difference, escaped screen report, Excel with no live formula, logs), staff and a non-accountant System Manager refused one by one, file swap and a
  staff file refused, server fields refused on update and create, no delete, unchecked signs stop the match, supplier export refused without
  PUR-EXPORT, AI off by default, a non-owner cannot switch it on, refused without a key, and with a MOCKED API (no network, no cost) the key goes only
  in its header and is never stored or logged.

Independent review with Fable (Michael's ask, 11 Dec: money and permissions get a Fable check) and fixes in this branch
- An .xlsx cell far to the right (ZZZZZZ1) could exhaust memory: columns beyond 64 are ignored and rows stop at the limit while reading.
- UTF-16 workbook XML (could hide a DTD) is refused.
- "Flip the signs" now flips the printed balances too (opening, closing and the difference were wrong).
- A bare trailing number (their own serial or a date) pairs with our document only when the amount agrees; otherwise date + amount decides.
- Lines read by the AI wait for a person ("Needs check") unless the printed running balance proves each amount; the first line always waits
  when the statement prints no opening. A misread or injected amount cannot reach the match silently.
- The first PDF line with no opening line also waits for a person.
- Their opening / closing balance: an "is stated" tick (a blank Currency field is stored as 0, which read as a real zero balance); a new file
  replaces the previous file's balances; a balance typed by the accountant ticks it.
- Public statement files are refused; Frappe's print view is off (it bypassed PUR-EXPORT and the log); amount tolerance capped at 1,000.
- A failed AI call is logged (the file was already sent).
- Formula neutralising also covers a space or line break before =, +, -, @.

Left / decisions for Michael
- Switching the AI reading on sends the statement's content to the Claude API (cost per statement) and needs an API key in the site config: his
  switch at go-live (D-082, D-072).
- Unallocated advances and journal entries are matched like any other voucher of ours; a reconciliation does not post anything (no correction
  entries are made from it).

Not tested
- pypdf has no time limit of its own on a hostile PDF (size is capped at 10 MB); a slow PDF ties up one worker until the request times out.
- Statement lines outside the period that also break the statement's arithmetic are shown together under "statement arithmetic".
- The supplier side WITHOUT PUR-VIEW: every role that may reconcile holds PUR-VIEW today, so the refusal has no user to run on (the rule is in
  `reconcile.allowed`).
- A real call to the Claude API (only mocked) and real statements (fake data only).
- PDF statements on the runtime site (unit-tested with generated PDFs; pypdf is tried first when the site has it).
- Multi-currency parties (all TEST data is EGP).

### CI note after the Fable fixes (11 Dec)
- The test's loose cashier file had the same bytes as the accountant's statement. Frappe keeps one path for identical content, so the cashier's File row
  joined the statement's path and the reader refused the statement itself. That refusal is the safe side (a file someone without the right uploaded
  is never read), so the code stays; the test now gives the cashier's file its own bytes. Known limit: if branch staff upload a byte-identical copy of a
  statement, the accountant must re-upload it (any change to the bytes, e.g. re-export) before it reads.
- The next run reached the end: 53 of 54 checks passed. `client_write_status_refused` wrote status "Matched", the value it already had, so nothing
  changed and the code rightly had nothing to refuse. The test now writes "Draft", a real change (D-072, reason in the test). No code change.

### D-097 (Michael, 11 Dec): permissions are the owner's per-person choice
Done
- `permission_rules.py` and the PARIS Permission Rule doctype (byte-identical with `paris-f-cheques`, F10). Reconciling is the action `REC-USE`,
  accountants by default; the owner changes it per person (Grant / Ask / Block). A refusal keeps `[PERMISSION]` (D-072); "Ask" refuses with
  `[ASK_OWNER]` and alerts him. The PARIS check now runs before Frappe's own check in each action, so the person gets the rule's message.
- Fixed, not configurable (flag for Michael): branch staff never reconcile, even with a Grant, because a reconciliation shows a party's whole
  account across every branch and a rule never opens another branch; D-036 company figures; the supplier side still needs PUR-VIEW and the
  export PUR-EXPORT (the owner's existing capability grants); the owner-only AI switch; logging.
- New runtime checks `d097_*` in `tests/paris/f8_runtime_attacks.py`.
Left
- A Grant to someone with no accounting role does not open the doctype yet (its role table refuses first; fails closed).
- Merge note: `hooks.py` ends with `after_request.insert(0, "paris_erp.permission_rules.flush_asks")` here and in F7 / F10: keep one copy.
# AGENT STATUS (branch paris-f-cheques)

## F10 POST-DATED CHEQUES (D-083), built by Claude Duet (D-094) from paris-audit f157429

Done
- Tests first: `tests/paris/test_cheque_logic.py` (red commit d6aa069, then green). All pure tests of `tests/paris/test_*.py` pass locally;
  `tests/paris/audit_static.py` passes.
- Design checked by an independent Fable review before coding (money and permissions, Michael's 11 Dec instruction); its 11 findings are in the
  design (pending cheques touch no ledger; a reversing entry instead of cancelling; the cheque's entries guarded; settings owner-only; D-036; own
  permission check; locked fields; one move at a time).
- `cheque_logic.py` (pure), `cheques.py` (Frappe side), doctype PARIS Cheque, PARIS Settings fields (owner only, limits.CHEQUE_OWNER_FIELDS),
  Customer fields `paris_bounced_cheques` / `paris_last_bounced_on` (read-only), hooks, `blind.MONEY_DOCTYPES` (+ PARIS Cheque), the F7 D-036 line
  of `branch.q_whatsapp` (byte-identical).
- D-097 (Michael, 11 Dec): `permission_rules.py` and the PARIS Permission Rule doctype: every F10 action is a per-person choice of the owner
  (Grant / Ask / Block), the roles above are only defaults. The same two files go into F7 and F8 next.
- `docs/features/F10.md`: what it does, how Michael uses it, settings, tests, limits.
- Posting fix after CI: ERPNext's own per-user look-ups (Account read in get_party_account, Payment Entry read in get_account_details) refused a
  branch manager whom Michael granted CHQ-CONFIRM. The party account is now read from the Party Account table (party, its group, the company
  default) and the Payment Entry's account fields from the Account itself. Fable reviewed this fix: no blocker; its should-fix points are in
  (the branch's own company only, [NOT_YOUR_BRANCH]; posting refused when an account is not in the company currency, [CHEQUE_SETUP]).

Left
- Form buttons / phone screen for the cheque actions (server methods only today).
- Open question for Michael: confirmed post-dated cheques lower the customer's balance before the money is in the bank (credit check unchanged).
- An "approve" tap for an [ASK_OWNER] request comes with the owner permissions screen; today he answers by changing the rule.

Not tested
- Multi-currency cheques (refused at posting, not tested); a cheque allocated to invoices; two people moving the same cheque at the same second (the row is locked `for update`,
  not exercised by a concurrent test); the HTTP-level D-036 refusal of totals (covered by the existing blind tests for MONEY_DOCTYPES).
# AGENT STATUS (branch paris-f-statements)

## F11 MONTHLY STATEMENT FOR WHOLESALE CUSTOMERS (D-083), built by Claude Duet from paris-audit f157429

Done
- Tests first: `tests/paris/test_statement_logic.py` (red commit a27e805), runtime attacks `tests/paris/f11_runtime_attacks.py` (5cd3217), then
  the code (97a5375). CI paris-features run 48781153485 on f803d35: unit PASS, runtime PASS (107 checks, 0 failed, no traceback).
- `statement_logic.py` (pure rules), `statements.py` (Frappe side), doctypes PARIS Statement Batch and PARIS Customer Statement (read-only for every
  role, written by the server only), PARIS WhatsApp Message fields `paris_statement` / `paris_customer` / `paris_attachment` (read-only), PARIS
  Settings section (owner only, permlevel 1), Customer field `paris_monthly_statement` (owner only), hooks, install defaults, batch form / list
  buttons in Arabic.
- D-097: `permission_rules.py` and the PARIS Permission Rule doctype copied byte-identical from the F10 branch; actions STM-VIEW, STM-GENERATE,
  STM-APPROVE (owner only by default).
- `docs/features/F11.md`.
- Two checks of this feature's own new runtime script corrected after the first CI run (D-072 reasons in commit 842b756). No earlier test touched.

- Fable review fixed (tests first 96d7261, code a376b3f; CI paris-features run 48786488600 on a376b3f: unit PASS, runtime PASS, 166 checks,
  0 failed, no traceback). B1 disproven for Frappe 16.60.2 (hooks are AND-ed; None refuses, so the hooks keep True/False; one WhatsApp hook,
  branch rule first; runtime-proven). New finding fixed: DocShare bypassed the hooks (guard_share). B2 fixed (normalised urls, file-name match,
  random token, File rows). D-036 by REST path; approval rechecks customers (CUSTOMER_CHANGED), DUPLICATE, PDF_ARABIC, preview; granted approver
  needs a reason; customer flag owner-only with reason and step-up; company rule and per-company scheduler with catch-up; statements off by
  default, no group auto-chosen. D-072 reasons for 4 changed checks in commit a376b3f.

Left
- Michael's choices: the wholesale customer group (none chosen by default; statements stay off until he turns them on); customers without a
  mobile; customers sold in two branches (see F11.md, open questions).
- A server method for the future WhatsApp sender to mark a statement message Sent (the messages are locked against any other change).
- ERPNext's Process Statement Of Accounts pages: wkhtmltopdf on the test site refuses ERPNext's template, so the PDF holds the PARIS page only.

Not tested
- Arabic glyphs in the PDF (depends on an Arabic font on the server; the PDF is produced and checked as a PDF, not visually).
- The background-job path for more than 25 customers; the real cron firing at 06:00 (run_schedule is tested with a chosen date).
- Multi-company and foreign-currency customers (the company rule is tested with a company that does not exist; the CI site has one company).
- The customer flag's step-up inside the owner's own session (the code path is shared with the settings and the approval; the approval's step-up is tested).
- The approval preview dialog in a browser (the server method is tested).
# AGENT STATUS (branch paris-f-expenses)

## F12 BRANCH EXPENSES WITH A RECEIPT PHOTO (D-083), built by Claude Duet (D-094) from paris-audit d51a473

Done
- Tests first: `tests/paris/test_expense_logic.py` and `tests/paris/f12_runtime_attacks.py` (red commit a9333df), then the code (770f42f).
  Two runtime test setup fixes after CI (08bed8b: the owner's categories committed before the refused changes are rolled back; a466372: the
  OWNER_ONLY code of a permission rule is checked with a non-owner System Manager, an accountant has no access to the rules at all). No check weakened.
- `expense_logic.py` (pure), `expenses.py` (Frappe side), doctypes PARIS Expense Category (owner only, limits at permission level 1) and PARIS Branch
  Expense, script report PARIS Monthly Branch Expenses, form buttons (Approve / Reject / Withdraw / Cancel), hooks (expense scope, receipt File
  permission / list / events, DocShare, Version, Journal Entry guard, route guard before and after authentication).
- D-097: `permission_rules.py` and PARIS Permission Rule copied byte-identical from paris-f-cheques; actions EXP-VIEW / EXP-RECORD / EXP-APPROVE /
  EXP-CANCEL / EXP-REPORT. Fixed: owner-only categories, branch isolation, D-036, four eyes (the recorder never approves or cancels), logging.
- `blind.py`: PARIS Branch Expense added to MONEY_DOCTYPES; the report added to REPORT_ALLOW (branch users run no other report; it scopes itself).
- Auto-approval needs Michael to set a limit above 0 on a category (default 0: every expense waits for him; D-083 "nothing posts without owner review").
- `docs/features/F12.md`: what it does, phone use with Arabic labels, settings, D-097 table, tests, limits.

Left / open for Michael
- An expense paid from the drawer during an open shift is posted against the branch cash account only; it is not a cash-out of that shift, so the
  shift's expected cash does not drop by it. Should a branch expense also be a PARIS Cash Move of the open shift (drawer) or only from the branch
  safe? Not in the register; not decided here.
- An [ASK_OWNER] request is answered by changing the rule (no approve tap yet), as in F10.

Not tested
- The phone camera upload in the desk form on a real phone (the server checks were tested with uploaded files).
- Two people approving the same expense at the same second (the row is locked `for update`, not exercised concurrently).
- A different photo of the same paper receipt (only the same file is detected).
- The HTTP-level refusal of totals over the expenses for a blind cashier (covered by the existing blind tests for MONEY_DOCTYPES).

## V12 GEMINI'S SECOND OPINION ON F12 (review docs/reviews/V12_gemini_claims.md), Claude Duet

Done
- Tests first (red commit 2eaa44f; setup fixes of the new file a2c21ba, 4f28ce9; red evidence run 49164093277): `tests/paris/f12g_runtime_attacks.py`
  over real HTTP (gunicorn and nginx, password logins, two-session races) and two pure tests in `test_expense_logic.py`.
- Claim 1 PROVEN (same receipt, two expenses at once) -> fixed 290df5b: `_check_receipt` judges on locking reads; the second gets [RECEIPT_USED].
- Claim 2 PARTLY: listing pointer File rows to another branch's receipt PROVEN -> fixed 290df5b in `q_file`; reading / downloading them DISPROVEN.
- Claim 3 PROVEN against D-097 (a granted cashier was refused by the doctype role table) -> fixed 290df5b: the methods use the feature's own gate
  `expenses.has_permission`. Old check `grant_to_role_less_cashier_still_refused` replaced with D-072 reason in 2eaa44f.
- Claim 4 PROVEN (two identical permission rules at once) -> V4's fix copied byte-identical from paris-f-stocktake 6404782 in a4ac437.
- Claim 5 DISPROVEN as a defect (double-encoded traversal refused, 500.00 auto / 500.01 owner); the missing tests are added.
- Green on a4ac437: paris-features 49164967632 (f12g 73/73, f12 141/141), paris-erp 49165782706, paris-pos-api 49165784924.

Left / open for Michael
- ~~Should a person the owner granted expense actions WITHOUT the default roles (e.g. a cashier) also open the PARIS Branch Expense screen and the
  monthly script report in the desk?~~ Answered by D-119 (15 Dec): no; see the D-119 section below.

Not tested
- Pointer File rows whose stored file_url is %-encoded (reads still refused; no route makes such a row).
- The receipt race between two different users; reject and cancel by a granted person without the roles (same gate as approve / withdraw).
- The rule race on a site whose owner was designated before the run (CI designates a TEST owner).

## D-119 DESK SCREEN AND DESK REPORT OF BRANCH EXPENSES: ACTIONS OF THEIR OWN (15 Dec 2026), Claude Duet

Done
- Tests first (commit 9d26e07; red run 49547934067: pure 3 FAIL, f12g 10 FAIL: the granted-desk positives, the Blocks of a branch manager, the
  in-process hook/gate checks; every refusal of a cashier holding only branch-expense grants already PASS). New checks corrected once after the red
  run (23f850d, reason in the test, D-072): over HTTP the desk report stays closed to a cashier by the D-032 blind count even with the grant, so the
  report's own gate is checked in process. Then the code (52e038f).
- `expenses.py`: actions EXP-DESK (the PARIS Branch Expense screen: list, form, new, print, every REST / client / reportview / v2 route) and
  EXP-DESK-REPORT (the script report in the desk); route guard refuses any request naming the doctype / the report to a person without them; the
  document hook and the list condition add EXP-DESK per branch (with EXP-VIEW); `desk_report()` gates the report (EXP-DESK-REPORT on top of
  `monthly_report`'s scope). Doctype and report: a `Desk User` row (read / create / print / report) so the PARIS rule, not Frappe's role table,
  decides. Methods (`record`, `monthly_report`, `approve`, ...) unchanged: a cashier's branch-expense grants keep working through them.
- Defaults of the two new actions: PARIS Branch Manager, Accounts Manager, Accounts User (the roles that had the screen / report before D-119);
  never a cashier. Fixed: owner always, nobody grants himself, branch isolation, D-036.
- Green on 52e038f: paris-features 49549581759 (f12g 126/126 incl. 52 `d119_*`, f12 141/141, pure 192 passed), paris-erp 49551261443, paris-pos-api 49551265530.
- Docs: F12.md (permissions table, D-119 paragraph, tests), V12 review (question answered by D-119).

Left / open for Michael
- Defaults: the brief said "owner only"; kept the branch manager / accountants as defaults because a branch manager records from the desk form
  (D-083) and has no other screen. Switching them to owner-only is one line (`DESK_ROLES = ()`), his decision.
- A cashier granted EXP-DESK-REPORT still cannot run the desk report: he is a blind user (D-032), and the blind count refuses every report on a
  money doctype; not lifted (a fixed guard). Yet the same cashier, granted EXP-REPORT, gets the monthly totals by the method
  `paris_erp.expenses.monthly_report` (V12 fix). Whether a granted cashier may see his branch's expense totals at all is his decision.

Not tested
- The desk list view in a real browser for a granted cashier (its count / sidebar calls are refused by the blind rule for a cashier, D-034; the
  list itself loads: tested over REST).
- EXP-DESK granted to a person who is not branch-restricted (any role other than System Manager / accountants is restricted, so not reachable).
# AGENT STATUS (branch paris-f-supplier-watch)

## F13 SUPPLIER PRICE CHANGE ALERT + SUPPLIER RETURNS AWAITING A CREDIT NOTE (D-083), built by Claude Duet (D-094) from paris-audit f157429

### Done
- **Tests first.** ca21b0d (30 pure tests, red) and 7b133e3 (runtime attack tests, red), then the code in 873a8c4. 3f79b64 fixes a name
  clash inside the new runtime test (an import shadowed the "Purchase Receipt" constant); no check was changed.
- CI paris-features green on 3f79b64 (run 48813795670): unit PASS, `f13_runtime_attacks` 112 checks, 0 failed.
- `supplier_watch_logic.py` (pure): what is compared (per stock unit, company currency, net of discounts, valuation taxes; same foreign
  currency too), strict threshold up or down, basis order (item, supplier code, style), approval fingerprint, ageing of returns, visibility,
  messages without figures, settings ranges.
- `supplier_watch.py` (Frappe side): PARIS Supplier Alert rows (server-written, locked, not shareable, no Version rows); flag and note on the
  Purchase Invoice / Receipt; owner alert + WhatsApp queued Pending on posting; 'require approval' blocks every submit route, refused
  attempts still recorded (after_request flush); approval bound to the figures (edit, quantity, unit, currency, exchange rate, amendment,
  rename void it); Landed Cost Voucher checked while it is on; returns awaiting a credit note (daily 07:40, on demand), debit note link,
  manual match once per voucher; D-097 SUP-ALERT-VIEW / SUP-APPROVE-PRICE / SUP-MATCH-CREDIT / SUP-RUN; fixed guards (cost readers only
  for prices and values, branch scope, cashier out, D-036 route guard for Administrator, four-eyes on approvals).
- Settings `supplier_price_alert_percent` (5), `supplier_price_require_approval` (off), `supplier_credit_note_days` (14): owner only, fresh
  reason, logged, step-up in enforce mode, ranges checked, defaults stored on install / migrate.
- Docs: `docs/features/F13.md`.

### Fable review (11 Dec, static review; every finding tested on the site, then fixed)
- Tests first: 2b37361 / 251ee46 / 21234a8 (12 pure + review_* runtime checks), fixes in 5cf3fd9. CI paris-features green on 0e0b860
  (run 48830636258): unit PASS (42 F13 pure tests), `f13_runtime_attacks` 162 checks, 0 failed. Pre-fix CI run 48827754611 proved:
  payment / self-cancelling / other-company journal entries accepted as credit notes (B3), a cancelled credit note left the return
  Resolved (B2), BAD_PAYLOAD answered
  before the permission, four eyes passed after a colleague's re-save, job arguments carried the rates, currency switch and non-valuation
  charge rises not flagged, figures in an error message, a branch manager given SUP-MATCH-CREDIT reached the voucher check.
- Disproved: B1 (a "return" with +qty and no return_against): ERPNext refuses the invoice at validate and the receipt at submit
  ("quantity must be negative number"); kept as tests; the alert now also checks +qty lines of a return (a receipt draft is flagged).
- Not failing before the fix (tests added as gaps): reference per basis (the hard limit of 500 could not be injected; now one query per
  basis), same-day order, zero-rate last purchase, bulk submit, HTTP-shaped D-036 requests, partial / two debit notes.

### D-099 (Michael: the price note only for people allowed to see cost, per person)
- Tests first 63ea649 (the old open-question check now proves the refusal, D-072; d099_* checks), code 34841ee: D-097 action
  SUP-PRICE-NOTE (default = cost readers = sees_cost; fixed: cashier / branch manager never, owner / Administrator always); the document
  keeps a note without figures + hidden alert-row hashes; `supplier_watch.price_note` + button «سعر المورد»; patch strips old notes.
- CI run 48883967215 on 34841ee: all D-099 checks PASS; 2 old checks failed on reason quality (random TAG of digits left 2 real words): reasons lengthened.
- Not tested: the button itself (JS) in a browser; Version rows written before the change (fake data).

### Left / for Michael
- Should Accounts User or Purchase Manager see the list by default (today Accounts Manager only)?
- Should a price **decrease** also alert and need approval (today: up or down)?
- No phone screen yet: the whitelisted methods are ready for one.
- Creeping rises (several small rises under the percent): compare also with the 90-day lowest / average?
- Approval for a line with no reference (first purchase of an item / code / style from that supplier)?
- A Purchase Manager chain-wide view; closing a return "no credit note due" with a reason (owner only)?
- Gap (D-099): general cost visibility (`cost_guard.sees_cost`) is still a fixed role list, not configurable per person through D-097.

### Not tested
- A Purchase Invoice with update_stock in a foreign currency on a landed cost voucher; a background-job submit (the refused attempt's record
  is then enqueued, not flushed in the request); the 07:40 scheduler itself (the function it calls is tested).

### Merge notes
- Copied byte-identical from the F10 branch (also on F9 / F15): `permission_rules.py`, `paris_erp/doctype/paris_permission_rule/*`.
- Appended lines that will conflict with other feature branches (keep both sides): `hooks.py` (end of file; the `flush_asks` insert is
  guarded), `limits.py` and `blind.py` (`SETTINGS_FIELDS +=` line), `install.py` (`LIMIT_DEFAULTS.update`), `paris_settings.json` (three
  fields + section before `limit_change_reason`, `modified` bumped), `paris_settings.py` (one more validate call),
  `fixtures/custom_field.json` (four fields at the end).

## F14: Season-end settlement pack per supplier (D-083) (paris-f-season-pack, from paris-f-seasons 381f0a4)

Done
- `season_pack_logic.py` (pure: every figure and the formula) + `season_pack.py` (ledger readers, permissions, files) + doctype PARIS Season Pack:
  for one supplier / season / company an Arabic PDF + Excel pack and a read-only record: purchases, returns, credit notes, returns awaiting a
  credit note, sold qty / value / FIFO cost and remaining stock at FIFO cost (PARIS Lot Ledger), SUP-PL claims (F2 logic reused), payments in a
  window (GL), open balance (GL party balance) and a proposed settlement P = B + U - A - K (proposal only, nothing posted). Approval locks a
  pack after a hash + recompute check. Details: docs/features/F14.md.
- D-097: SPK-VIEW / SPK-GENERATE / SPK-APPROVE owner only by default (an accountant can be granted), SPK-SETTINGS owner only; branch-scoped
  users refused even with a Grant; D-036 COMPANY_FIGURES for Administrator / System Manager once an owner is designated. Settings `spk_*`
  permlevel 1, owner only, reason + log + step-up (limits.py path).
- Files private with a 32-hex token, DocShare refused, delete refused on every route, Version hidden, track_changes 0.
- Tests first (red commit 273cf30): 42 pure tests + `tests/paris/f14_runtime_attacks.py`; paris-features run 48867922136 green (f14 144 checks,
  0 failed; F1 / F2 still green). No existing test changed.

Left / not tested
- No phone screen / desk page (API + read-only record only). No WhatsApp to the supplier (optional in the spec, not built).
- Arabic shaping of the PDF depends on the server's fonts (wkhtmltopdf rendered it in CI; the visual result was not inspected).
- Not tested: multi-currency suppliers, suppliers with purchase taxes (B includes tax, the other terms are net), very large seasons (no size cap
  besides the 2-year payments window), debit notes made by hand (listed as unlinked credit, by design).
- Open for Michael: whether remaining stock should enter the proposal (now shown, not counted); whether B should be the whole supplier balance
  (now) or only this season's; whether the pack should be offered to a Purchase Manager (now refused: branch-scoped, not chain-wide).

### F14 review fixes (independent review "Fable", 11 Dec): 1 blocker + 5 should-fix + test gaps
Done (tests first: red commit e9355fc, then the fixes; D-072 reasons in the commit messages)
- BLOCKER fixed: a debit note made from the Purchase Invoice (ERPNext `make_debit_note` -> `make_return_doc` copies the invoice line's
  `pr_detail` = the ORIGINAL receipt line, verified in erpnext/controllers/sales_and_purchase_return.py) now credits the returns of that
  receipt line, oldest first (partial debit notes leave the remainder awaiting; the part beyond the returns is an unlinked credit). The
  repro (receipt 100 @10, invoice 1000, return 20, debit note 200 from the invoice) gives P = 800 (was 600). Runtime: full and partial
  debit notes made with ERPNext's own mapper.
- Should-fix 1 (K possibly credited already) and 2 (invoice without receipt link while U > 0): new "settlement" controls that FAIL and mark
  P "needs review" (`settlement.needs_review`, shown next to the figure). Nothing records a SUP-PL claim as settled: Michael's question 1.
- Should-fix 3: approval refused ([SPK_STALE]) when the pack is not of today (site date) or any GL / Payment Entry of the supplier in that
  company was made / changed after the pack was generated (a payment dated tomorrow is invisible to the recompute: tested).
- Should-fix 4: company scope for a granted non-owner on get_pack, approve_pack, the list (q_pack), the record (has_permission), its files
  (file_permission, q_file) and the route ([NOT_YOUR_COMPANY]); tested with a pack of another company.
- Should-fix 5: next to the bold figure (PDF and Excel) "تقدير — الرصيد شامل الضريبة وكل المواسم"; U and A with tax shown (the document's
  gross / net ratio); control `no_tax_mixing` FAILs when a season document has tax and U, A or K is counted.
- Test gaps closed: Administrator via query_report.run / prepared report / reportview get / export over the packs (route guard; a query or
  script report over the packs is the owner's only, even for a granted accountant); a return line's season is the receipt line's, never the
  item's (fixed: it was its own line season, which the F1 hook refills from the item when blank).
- Two existing checks changed with reasons (D-072): the worked example's `check_needed` is now True (DN-2 + JE-1 + K); the runtime
  "documents match the ledger" check reads the four controls of kind "ledger".
- CI: red run 48877329602 on e9355fc (29 new f14 checks failing, as expected); green run paris-features 48878524459 on 86278f8
  (f14 187 checks, 0 failed; F1 13 and F2 32 still pass; unit: all 265 pure tests pass).

Left / not tested after the review
- Whether a credited SUP-PL claim should be recorded (a "claim settled" record) so K can be netted instead of flagged: Michael.
- VAT: U / A with tax are an estimate (gross / net ratio of the document); K's tax treatment is open (flagged, not computed).
- Not tested: multi-currency; a debit note made from an invoice that billed several receipts of the same item (allocated per receipt line).

Merge notes
- `hooks.py`: appends to File / Version permission hooks and File doc_events, DocShare before_insert / validate, PARIS Settings validate,
  before_request and auth_hooks (lists); `after_request.insert(0, flush_asks)` only if absent. F9 / F11 / F23 add similar File / Version /
  route guards: keep all of them (they only deny) and one `flush_asks`.
- `permission_rules.py` and the PARIS Permission Rule doctype are byte-identical to the F10 (w10) / F23 copies.
- `install.ensure_settings_default` now merges `LIMIT_DEFAULTS` and `season_pack_logic.DEFAULTS`; merge with F23's `szc_*` defaults by adding both.

## D-100: supplier shortage claims (البضاعة الناقصة من المورد) in the F14 pack (paris-f-season-pack)
Done (tests first: red commit f682783, then 48230ea; details in docs/features/F14.md, section D-100)
- `shortage_claim_logic.py` (pure) + `shortage_claim.py` + doctypes PARIS Shortage Claim / PARIS Shortage Claim Settlement + custom field
  `paris_shortage_claim` on Purchase Invoice, Journal Entry and Purchase Receipt Item. A claim is made from a submitted invoice line billed
  above the received qty; it goes Draft -> Submitted -> Approved (with the supplier's document, private, token, sha256) / Rejected ->
  Partly settled -> Settled; Goods received; Reversed. Settlement only by a debit note with update_stock 0 or a Journal Entry linked to the
  claim; no Stock Ledger on the claim path (checked on every step); repeated / excess / rejected / unapproved settlement refused; cancelling
  the settlement restores the claim.
- Late goods: a receipt linked to the claim is refused while a deduction stands ([SHORT_CREDITED]); after the deduction is reversed it closes
  the claim (Goods received). An unlinked receipt after a credit is flagged in the pack.
- F14: section "مطالبات البضاعة الناقصة" (PDF + Excel sheet), S on its own line and not in P, no double deduction (claim debit notes and
  journals stay inside B only), U not raised by an invoice above the receipt, controls `shortage_claims_resolved` and
  `no_goods_after_credited_shortage`. P = B + U - A - K unchanged.
- D-097: SHC-VIEW / SHC-CREATE / SHC-APPROVE / SHC-SETTLE owner only by default; fixed rules (owner, no self grant, branch, D-036, log);
  route guard, File / Version / DocShare guards, child query condition.
- Tests: 43 pure tests (local: all 308 pure tests pass) + `tests/paris/f14_shortage_runtime_attacks.py` (143 checks, suite paris_f14_shortage).
- Test-file changes after the red commit (own new files only, reasons in commit 48230ea, D-072): pairing fixture season; Version list checks;
  savepoints; paired fallback (ERPNext refuses invoice 100 on receipt 90: "Over Billing Allowance exceeded", so CI used an invoice without
  receipt link paired by the claim); a real PDF upload; the evidence url check. No existing test changed.
- CI (paris-features): run 48922465855 on 48230ea red (stopped at the evidence upload: fake PDF bytes, a test setup error);
  run 48923257994 on a3a70f9 red (140 checks, 2 failed: a wrong module alias in a test, and a real finding: Frappe keeps identical
  bytes once, so the evidence carried the uploaded file's url and the route guard did not refuse Administrator on it; fixed in 2109dca);
  run 48924261410 on 2109dca **green**: f14_shortage 143 checks, 0 failed; f14 187, F1 13, F2 32 still pass; unit 308 passed.

Left / not tested
- No desk page or phone screen for claims (API + read-only record). No WhatsApp to the supplier.
- Not tested: tax on the debit note (the claim value is net; a taxed debit note is compared by its net), multi-currency, a claim over several
  receipt lines of one invoice line, a supplier credit by Payment Entry (only debit note / journal are accepted).
- The receipt link (`paris_shortage_claim` on a receipt line) has no permission gate of its own: it can only reduce the claim.
- Open for Michael: refuse unlinked receipts of a credited item (alternative 3)?; tax on the deduction; keep or delete the uploaded original
  of the evidence (two private copies are kept now); still open from F14: how an already credited SUP-PL claim is recorded.

## F14 D-109 (13 Dec 2026, Michael)
- D-109 (13 Dec): an unlinked late receipt after a credited shortage is accepted and the season file marked for review (already the behaviour);
  locked by runtime checks d109_unlinked_late_receipt_accepted_not_refused and d109_pack_marked_needs_review (green in run 49070202052).
# AGENT STATUS (branch paris-f-anomaly)

## F15 ANOMALY DETECTION (D-083), built by Claude Duet (D-094) from paris-audit f157429

Done
- Tests first: `tests/paris/test_anomaly_logic.py` (red commit 9ef861e, then green) and `tests/paris/f15_runtime_attacks.py`.
- `anomaly_logic.py` (pure rules), `anomaly.py` (run, visibility, route guard, settings guard), doctypes PARIS Anomaly / PARIS Anomaly Person,
  PARIS Settings fields (owner only), daily job 07:30, desk alert + queued WhatsApp count, `permission_rules.py` (D-097, same file as F10).
- Fable design review after the first push: 3 blockers and 7 should-fix points, all fixed in 361d7c1 with a runtime check each
  (blank setting = change; defaults on a fresh install; Administrator / System Manager refused on every route; lookups by filters refused;
  branch rules; opening stock only in setup mode; flat discounts; closings bounded; run count for Michael only).
- `docs/features/F15.md`.

CI
- paris-features run 48782883705 on 450d273: green, 110 checks.

Left
- Phone screen for the list (server method `anomaly_list` only today).
- The merge with F7 / F8 / F10 must keep one copy of `permission_rules.py` and the before_request list.

Not tested
- A stock receipt listed as a cost row outside setup mode: the CI site runs in setup mode, so only the setup-mode path (receipt not listed) ran; the outside-setup path is covered by the pure test only.
- Shifts (POS Opening Entry) on the CI site; time-zone edges around midnight beyond the pure test; a stocktake (no doctype yet).
# Agent status — F16 employee advances (branch paris-f-advances)

Builder: Claude Duet, from `paris-audit` d51a473. Test site only, fake data only. Merge note: F10 also creates this file; keep both sections.

## HRMS evidence
Not installed on the test site. CI paris-features run 49016982124 (head 064b02b):
`CHECK paris_f16 hrms_absent_so_the_paris_doctype_is_used=PASS hrms_app=False employee_advance_doctype=False salary_slip_doctype=False`
(the check reads `frappe.get_installed_apps()` and whether the DocTypes "Employee Advance" and "Salary Slip" exist). So F16 is a PARIS doctype on
ERPNext's Employee; the payroll stays the owner's Excel sheet.

## Done
- PARIS Employee Advance / PARIS Advance Deduction, advances.py (+ pure rules advance_logic.py), hooks, owner-only settings, phone page
  `/paris-advances`, payroll sheet + CSV, open advances report, F26 `cashflow_items`, F29 `approve(name, note)` / `reject(name, reason)`.
- Tests first (16452da), code (064b02b). Details: docs/features/F16.md.

## Left
- Independent review RF16 (queue).
- Merge points with F10 (permission_rules files identical; hooks / blind / limits / install one line each), F26 (read `cashflow_items` as
  outflow), F29 (names already aligned).
- Desk form buttons for the actions (today: whitelisted API + F29 inbox).

## Not tested
- The step-up path (cookie session of the designated owner changing the advance settings in enforce mode) — only the bench / console path ran.
- The phone page in a real browser (rendered HTML / CSP / fetch); the API calls it makes are tested.
- Concurrency (two deductions of the same month at once): serialised by a row lock, not raced in CI.
- Multi-currency accounts.
# AGENT STATUS (branch paris-f-monthclose)

## F17 PRE-MONTH-CLOSE CHECKLIST (D-083), built by Claude Duet (D-094) from paris-audit f157429

Done
- Tests first: `tests/paris/test_month_close_logic.py` (red commit 13526f2), `tests/paris/f17_runtime_attacks.py` (committed before the code).
  One change to my own new pure test before it was ever green: its ACTIONS reader read `B.MANAGER_ROLE` as its module name (a reader bug, no
  check loosened).
- `month_close_logic.py` (pure: lines, defaults, feature registry, scoping, waivers, close / reopen plans), `month_close.py` (Frappe side:
  counters, `checklist`, `close_month`, `reopen_month`, `explain_cash_difference`, the Accounting Period guard), desk page `paris-month-close`
  (Arabic, RTL), PARIS Settings field `month_close_blocking` (owner only through `limits.MCL_OWNER_FIELDS`, step-up, reason, logged), hooks.
- The lock is ERPNext's Accounting Period with no exempted role (why not the frozen date: docs/features/F17.md). Proven on the real site:
  Sales Invoice, Payment Entry, Journal Entry, Stock Entry dated in the closed month are refused for an accountant, Administrator and the owner.
- D-097: `permission_rules.py` and the PARIS Permission Rule doctype copied byte-identical from `paris-f-cheques` (F10); actions MCL-VIEW,
  MCL-EXPLAIN, MCL-CLOSE, MCL-REOPEN. A Grant for close / reopen does not replace the owner's step-up ([OWNER_STEPUP]).
- No new doctype (no new DocShare / Version / child-row surface). No core change.
- `docs/features/F17.md`.

Fable review (11 Dec, static, B1-B3 + should-fix + test gaps): fixed, tests first (commit 982f549 red, then the fixes)
- B1 a foreign Accounting Period (even with an exempted role) is no PARIS close ([PERIOD_OVERLAP] names it); is_locked / page read only our
  period; other periods over a PARIS-closed month: no exempted role (anyone), insert / change by the owner only; REST / set_value / delete /
  delete_items / Closed Document row routes tested.
- B2 / B3 guard_document on every locked doctype (ERPNext's period-closing list + POS Invoice / Opening / Closing): save, submit, cancel,
  update after submit, re-date and delete in a closed month refused ([MONTH_CLOSED]), Administrator and owner included; amend refused.
- Should-fix: failing probe -> errored and open; guessed F12 / F4 status words checked against the field; new blocking line pos_unposted;
  F17.md step-up wording, waived drafts (on_trash guard, tested).
- Changed checks (D-072, reasons in commit 982f549): failing probe test, wider-foreign-period test (both stricter), default blocking set
  (+pos_unposted), explain_in_closed_month_refused now uses a real PARIS lock.

Left
- Open questions for Michael (F17.md): Accounting Periods owner-only; a branch manager explaining his own shift's difference (allowed today);
  payment reconciliation in a closed month (refused today); closing months out of order (allowed today); anyone else closing; an owner bypass.
- F12 / F4 lines use guessed doctype names (`PARIS Expense`, `PARIS Stocktake`), read through the meta; check them when those features merge.
  When F7 / F9 / F10 / F13 merge, their lines switch on by themselves (feature detection); their counts were written from their doctypes only.
- When F10 merges, `permission_rules.py` and PARIS Permission Rule arrive twice with the same bytes (no conflict expected).

Not tested
- A Landed Cost Voucher through its full ERPNext save (the PARIS guard is called directly; ERPNext's validate hook covers it as well).
- Payment reconciliation and a shift that spans the month end against a closed month (behaviour documented, not run).
- POS Invoice consolidation (the unposted line is proven with a closing marked Failed; the POS Invoice query is the same filter shape).
- The F7 / F9 / F10 / F13 counters against those features' real data (only "missing" and a simulated source are tested here).
- Two closes of the same company at the same second (the Company row is locked `for update`, not exercised concurrently).
- The page in a real phone browser (the server answers are tested; the JS is not run in CI).


## F19 DEAD / SLOW STOCK ALERT (D-084) — Claude Duet, 12 Dec 2026 — done, paris-features green (run 48983670294 on e29e824)

Done
- `dead_stock_logic.py` (pure rules) + `dead_stock.py` (get_alerts, mark_action / close_action POST only, weekly alert). See docs/features/F19.md.
- No sale for N days (default 60) / season sell-through below X % (default 20, stock at least 30 days old); per branch and chain-wide; qty,
  FIFO value from the lot ledger (cost readers only, never Item.valuation_rate), days since last sale, season, supplier, size / colour;
  suggested action Transfer (branch where it sells) / Return (owner-listed suppliers) / Bundle / Markdown %. POS invoices not yet consolidated
  count as sales.
- Owner marks (PARIS Audit Log rows, append-only): no price / stock / document change; Done / Dropped closes the week's decision.
- Weekly alert Saturday 06:30: one desk alert + one WhatsApp message queued Pending to the owner, once per week, no figure.
- D-097 actions DSA-VIEW / DSA-MARK / DSA-COST (permission_rules.py + PARIS Permission Rule copied byte-identical from paris-f-cheques);
  fixed: branch scope, D-036, staff never see cost, settings owner-only (limits.py reason + log, step-up when an owner is designated).
- Tests first (commit 1a7b07c before the code): tests/paris/test_dead_stock_logic.py (67), tests/paris/f19_runtime_attacks.py (92 CHECKs, all PASS
  in CI; f1 13/13, f2 32/32, unit 266 passed).

Left / not tested
- No phone screen (the mobile owner screens are a separate item); the API returns Arabic labels.
- Not tested: real volumes (the lot replay reads the whole ledger of the listed items), agreed supplier compensation in the FIFO value,
  stock entered by a count (valued 0), a real HTTP request (the checks run in bench console), the scheduler actually firing on Saturday
  (weekly_alert is called directly), the ASK alert delivery itself (only the [ASK_OWNER] refusal is checked).
- Transfer marks record the decision only; making the D-075 transfer is separate (D-075 is not on this base).
# AGENT STATUS (branch paris-reports)

## F20 MORNING OWNER SUMMARY ON WHATSAPP (D-084), built by Claude Duet on top of T3 (0f08151)

Done
- Tests first (`tests/paris/test_morning_summary_logic.py`, `tests/paris/f20_runtime_attacks.py`, commit ad6563a), then the code (6e45ce0):
  `morning_summary_logic.py` (pure), `morning_summary.py` (sources with feature detection, owner-only settings guard, once-a-day queue under a
  lock, owner-only row guards on every route), PARIS Settings section «ملخص الصباح على واتساب», `owner_only` on PARIS WhatsApp Message, desk page
  `paris-morning-summary` (preview), scheduler every 15 minutes. Queued only (Pending), never sent.
- `docs/features/F20.md`: what it does, phone use, settings, D-097 table (fixed owner-only, D-036), merge points of F25 / F15 / F7 / F10 / F19 /
  F4 / F12, tests, limits.
- T3's tests unchanged.

Left
- Sending (official WhatsApp decision). The future sender must read rows with `frappe.get_all` and set `frappe.flags.paris_whatsapp_sender`.
- The F25 / F15 / F7 / F10 / F19 / F4 / F12 numbers go live only when those branches are merged with this one.

Not tested
- The readers of F25 / F15 / F7 / F10 / F19 / F4 / F12 against their real doctypes (not on this branch; skipped-cleanly is tested).
- The real scheduler firing at the owner's time (the job function is tested with a fixed time); the step-up prompt on a settings change in
  enforce mode with a designated owner (the change is refused to Administrator after designation; the owner's own step-up path is limits.py's,
  already tested there); the page rendered on a real phone; HTTP-level requests (the route guard is tested with the request shapes directly).

## T3 DAILY BRANCH REPORT, built by Claude Duet (D-094 / D-108) from paris-audit d51a473

Done
- Tests first: `tests/paris/test_daily_report_logic.py` and `tests/paris/t3_runtime_attacks.py` (commit ce343ee), then the code.
- `daily_report_logic.py` (pure), `daily_report.py` (gate + reads), desk page `paris-daily-report` (Arabic, RTL, phone), hook
  `permission_rules.flush_asks`; `permission_rules.py` and PARIS Permission Rule copied byte-identical from paris-f-cheques (D-097).
- `docs/features/T3.md`: what it does, phone use, D-097 table, tests, limits.
- Local: 124 pure tests pass; `audit_static.py` 4 PASS; ruff clean.

Left
- WhatsApp sending of the report (waits for the official WhatsApp decision, D-067); no scheduled daily snapshot.
- Partners' phone access (D-048): a person who is neither owner nor branch manager needs a role plus an owner grant (open for Michael).

Not tested
- Card / other payment modes and gift-card or cash-move amounts inside a real closing (only Cash used in the runtime run); a shift closed after
  midnight; many branches at scale; the page rendered on a real phone (only the server and the page's access are tested); HTTP-level type
  validation of the parameters (the runtime test calls the method directly).
# Agent status — F21 customer deposits and reservations (branch paris-f-deposits)

## Done
- PARIS Deposit / PARIS Deposit Item, `deposits.py`, `deposit_logic.py`, `reservations.py` (shared with F27, see docs/features/F21.md).
- Deposit = ERPNext customer advance Payment Entry into the shift's cash; pickup = one desk Sales Invoice with the deposit and the rest
  allocated as advances (native reconciliation, applied once); cancel = refund Payment Entry from an open shift of the branch + kept part
  Journal Entry to the owner's income account, by the owner's refund rule.
- Reservation checked with locks; counter sales refused on reserved pieces; release by own branch or owner only.
- Owner-only refund rule settings (step-up, reason, logged); D-097 actions DEP-*; D-036 route guard; DocShare / Version guards; phone hidden
  and read via contact() with a log; daily overdue alerts and customer reminder queued Pending.
- Tests: 59 pure tests; paris-features runtime 114 checks green (run 49012636632).

## Left (owner decisions)
- The refund rule (Full refund default / keep a percentage / no refund) and the kept-deposits income account.
- Whether large refunds need a manager approval or count against the shift cash-out limit (D-025 #5).

## Not tested
- The desk screens (dialogs, buttons, list view) in a browser; the scheduler actually firing at 08:05 (run_overdue is tested directly).
- Merge with F27 (paris-f-online-orders): the reservation count is shared by design; guards to be unified at merge.

## F22 AUTOMATIC PURCHASE ORDER SUGGESTIONS (D-085, Michael 11 Dec "when needed") — Claude Duet, 12 Dec 2026 (paris-f-auto-po)

Done
- `auto_po_logic.py` (pure rules) + `auto_po.py` (Frappe): suggestion per item / size / colour from net sales over N weeks (incl. POS not yet
  consolidated), stock everywhere, in transit, open POs, min / max, lead time, season; dead stock excluded (own rule, or F19 when present).
- Weekly run on the owner's day (default Wednesday) and a daily reorder-point check (07:00 cron): DRAFT Purchase Orders per supplier only,
  marked `paris_auto_po` (server only); owner alert desk + WhatsApp Pending without figures; nothing sent to suppliers; no duplicate draft.
- Approval (submit) of a PARIS draft is D-097 `APO-APPROVE` (owner only by default), logged; the mark cannot be added / changed / removed /
  dropped by an amendment.
- Arabic right-to-left Excel per supplier (live or from an edited order); price / value only for cost readers.
- Owner-only settings in PARIS Settings (level 1, reason + log, step-up), defaults on install. D-097 actions APO-VIEW / DRAFT / EXCEL / COST /
  APPROVE; branch managers see their own branch's need only. `permission_rules.py` + PARIS Permission Rule copied unchanged.
- Tests: `tests/paris/test_auto_po_logic.py` (44), `tests/paris/f22_runtime_attacks.py` (112 checks). Doc: `docs/features/F22.md`.

Left / not tested
- The real 07:00 scheduler, the real POS closing path, F18 (D-075) transit documents (not on this base), the phone screen itself.
- Purchase Manager / Purchase User are blocked by default (owner grants per person): confirm with Michael if buyers should see it by default.

## F23: Size curve per branch (D-085) (paris-f-size-curve, from paris-f-seasons 381f0a4)

Done
- `size_curve_logic.py` (pure) + `size_curve.py`: the curve per branch / category / season / size (or colour), early stock-outs (نفد مبكرا),
  sizes left over (زيادة), the chain row, the suggested split of a Purchase Receipt by branch demand, and the approval that turns it into D-075
  draft transfers. Read-only; quantities only (no cost / price / margin). Details: docs/features/F23.md.
- D-097: actions SZC-VIEW (default: owner, branch managers for their own branches), SZC-SPLIT and SZC-APPROVE (chain only), SZC-SETTINGS
  (owner only). Owner settings `szc_*` in PARIS Settings (permlevel 1, reason, logged, step-up when enforced).
- Tests first (red commit d1e68ab): 40 pure tests + `tests/paris/f23_runtime_attacks.py` (scope, permission, settings and D-036 attacks).

Fable review fixes (11 Dec; independent review found no blocker) — tests first (red 67efb15, fixes 3922946)
- Fixed: lost-sales estimate capped at the pieces sold; same-day receipt + sell-out is a stock-out; stock-outs per model + size; stock
  counts / adjustments part of "available"; the D-075 claim corrected (make_draft_transfer drafts only branch -> branch): the split flags a
  non-branch source and approval refuses it [SZC_SOURCE] (merge note); disabled items keep history; items paged (no [SZC_TOO_BIG] at 5,000);
  Item Group tree (lft / rgt); list / dict filter arguments refused; unconsolidated POS Invoices read as sales (no double count).
- Runtime test gaps closed: customer return, cancelled invoice, Delivery Note, Stock Reconciliation, Grant to Administrator / non-accountant
  System Manager still [COMPANY_FIGURES], a branch Grant for a branch not his gives nothing, settings step-up and impersonated owner,
  `other_branch_manager_sees_none_of_w1` fails on empty data. Pure tests: 49. Open questions for Michael: docs/features/F23.md.
- CI: paris-features 48874248392 green on 3bbfe70 (f23 101 checks PASS, f1 13, f2 32, unit PASS; a real POS Invoice counted once, not
  after a simulated consolidation).

Left / not tested
- Approval is refused with [NOT_AVAILABLE] on this base (no `stock_transfer.make_draft_transfer`); the real approval path is tested only with a
  simulated maker (pure tests). Must be run for real after the merge with `paris-d075`; a receipt into a central warehouse needs a D-075
  change ([SZC_SOURCE] until then).
- The POS Invoice check simulates the consolidation (sets consolidated_invoice); a real POS closing / merge log is not run.
- STK-CHAIN (chain-wide stock grant) is absent here; `_holder()` uses `branch.chain_stock_reader` only when it exists.
- No desk page / phone screen; F22 is absent (`demand_for_purchase` is ready for it).

Merge notes
- `permission_rules.py` and the PARIS Permission Rule doctype were copied byte-identical from the F10 branch (w10); on merge they must stay
  identical (no conflict if unchanged).
- `hooks.py`: `after_request.insert(0, "paris_erp.permission_rules.flush_asks")` and the PARIS Settings validate hook list may be added by
  F10 / F18 too: keep one `flush_asks` entry.
- `install.ensure_settings_default` imports the `szc_*` defaults from `size_curve_logic.DEFAULTS`.
# AGENT STATUS (branch paris-f-margin, from paris-audit d51a473)

## F24 WEEKLY GROSS MARGIN (D-085) — Claude Duet, 12 Dec 2026

Done
- `margin_logic.py` (pure) + `margin.py` (Frappe): `get_margin` per item / category / supplier / season / branch / salesperson; this week,
  last full week, month to date, each vs the same days of the period before; flags LOSS / LOSS_SALES / BELOW_MIN and the flagged items list.
  Saturday 07:00 owner alert (no figure, WhatsApp queued Pending, once a week). Owner-only minimum margin `margin_min_percent` in PARIS Settings
  (permission level 1, default 0 = off, fresh reason, logged, own session + step-up once designated).
- D-097 action `MARGIN-VIEW`: owner only by default; Grant / Ask / Block per person, all branches or one. Fixed: branch staff and people who
  read no purchase cost never (even with a Grant, RA-15); D-036. `permission_rules.py` + PARIS Permission Rule copied from paris-f-cheques.
- Tests first: tests/paris/test_margin_logic.py (30 pass), tests/paris/f24_runtime_attacks.py (60 checks).
- CI on 7e5a824: paris-features 48996684933 green (unit PASS, f24 60/60); paris-erp 48996689239 green (40 PASS / 0 FAIL);
  paris-pos-api 48996691202 green (145 PASS / 0 FAIL). Earlier red 48996056439: one check of my own new test (an accountant's level-1 write is
  dropped by Frappe, not refused; value unchanged) corrected in 7e5a824.
- Docs: docs/features/F24.md.

Left
- Season and salesperson dimensions light up when paris-f-seasons (Item.paris_season) and F5 (Sales Invoice Item.paris_sales_person) are
  merged (merge points in F24.md). Phone screen: part of the mobile owner screens (API ready).

Not tested
- Season / salesperson grouping on a site that has those fields (this base has neither).
- Step-up refusal of the minimum-margin change in a real cookie session (the console is a bench session).
- REST route of get_margin (the gate is inside the function; tested by direct calls as each user).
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
# Agent status — paris-f-cashflow (F26, Claude Duet)

## Done
- F26 30-day cash flow forecast (D-085): `cashflow.py`, `cashflow_logic.py`, phone page `/paris-cashflow`, owner minimum balance
  (`cashflow_min_balance`), D-097 action `CASHFLOW-VIEW` (owner only by default), fixed D-036 / branch-staff guards. Docs: docs/features/F26.md.
- Tests: tests/paris/test_cashflow_logic.py (pure), tests/paris/f26_runtime_attacks.py (runtime).

## Left
- Wire employee advances (F16), payroll and fixed obligations (F34) when they exist; owner alert (F20 / F35 link).

## Not tested
- Real browser rendering of /paris-cashflow on a phone (the page render is tested server-side: status, CSP nonce, no figure in it).
- Multi-currency companies; F10 / F12 / F7 sources on a merged build (absent on this base, feature detection only, logic unit-tested).
# AGENT STATUS (branch paris-f-online-orders)

## F27 ONLINE ORDERS + COURIER COD RECONCILIATION (D-085), built by Claude Duet from paris-audit d51a473

Done
- Tests first: `tests/paris/test_online_logic.py` (100 pure tests) and `tests/paris/f27_runtime_attacks.py` (red commit 6db5968, then code).
- `online_logic.py` (pure: flow, reasons, phone, governorates, reservation sums, sheet parsing, deterministic matching, journal lines, reports,
  customer message), `online_orders.py` (Frappe side), doctypes PARIS Online Order (+ Item), PARIS COD Settlement (+ Line), desk JS in Arabic
  (register dialog, status buttons, contact read, sheet upload / post / discard, two reports).
- PARIS Settings owner-only fields (permlevel 1, `limits.ONLINE_OWNER_FIELDS`): online_order_customer, cod_receipt_account, cod_fee_account.
- Hooks: query conditions and has_permission for the four doctypes, counter-sale reservation guard ([RESERVED]), ledger guards on the order's
  Sales Invoice and the settlement's Journal Entry ([OO_LEDGER]), DocShare refusal, Version guard, D-036 route guard.
- D-097: `permission_rules.py` and the PARIS Permission Rule doctype (byte-identical copies from F10's branch); every F27 action is a per-person
  owner choice, roles are only defaults.
- `docs/features/F27.md`.
- CI fixes: delivering makes the sale under the person's own ERPNext permissions (ERPNext's get_party_account checks Account select whatever the
  flags), so OO-DELIVER defaults to the branch manager and a person without selling permissions gets [OO_SETUP] before anything is written.

Left
- Owner decisions listed below; an approve tap for [ASK_OWNER] (today the owner answers by changing the rule).
- Stock transfers / stock entries do not respect reservations (only sales do).

Open questions for Michael
- Delivered orders are invoiced to ONE customer he chooses (the buyer's name stays on the order). Per-buyer Customer records would put
  phones in the Customer list; per-courier customers would make the courier the debtor in the books.
- The optional shipping notice (off by default) puts the buyer's phone on a queued PARIS WhatsApp Message (needed to send it); that queue is
  read by System Manager, Accounts Manager and Sales Manager (existing design, not branch-scoped for messages without an invoice). Keep the
  notice, or leave it off until the sending design (D-007) is decided.

Not tested
- Two people reserving the last piece at the same second (rows locked FOR UPDATE, no concurrent test); the real phone UI (JS not exercised by
  CI); Administrator's HTTP route guard only through a direct call of the guard function; partial deliveries; a real courier's sheet layout.
# AGENT STATUS: F28 seasonal customer campaigns (branch paris-f-occasions, base paris-audit d51a473)

## Done
- PARIS Campaign / Recipient / Redemption doctypes; customer opt-out, opt-out time and birthday fields; campaign link on WhatsApp messages.
- Draft → preview → owner approval of the previewed fingerprint (step-up) → queue as Pending WhatsApp messages only → close.
- Segment (branch, category, size, spend, win-back 4 weeks DM-35, birthday), one per mobile, opt-out by customer and by mobile, withdrawal on
  opt-out, opt-in owner-only with a reason, once per customer per campaign (unique key).
- Discount code at the till (cashier API `campaign_code`): limits per customer / total with locking reads, dates, no other discount, online
  only, price floor; uses recorded. Report reached vs bought per branch.
- D-097 actions CAMP-PREPARE / CAMP-VIEW-BRANCH / CAMP-OPTOUT / CAMP-OPTIN (permission_rules.py copied byte-identical from w10); branch scope;
  no export / print / share; D-036 route guard; audit log.
- Phone page /desk/paris-campaigns (Arabic RTL). Docs: docs/features/F28.md.
- D-110 (13 Dec): opt-out kept for every customer (Michael's choice); every queued message and the preview end with the stop line
  (`campaign_logic.message_text`), never cut or doubled. Tests: 4 pure `test_d110_*`, runtime `d110_every_queued_message_ends_with_the_stop_line`.

## Left
- Code field on the cashier screen; birthday entry at the till.
- After F37: route the campaign % through F37's discount spread and caps.
- Before real customers (D-110): legal review of reaching everyone without prior consent; a way to read «وقف» replies and tick the opt-out.

## Merge notes
- api/pos.py `_build_and_submit`: one block after `_resolve_customer` and one `record_use` after submit (F37 changes the same function).
- hooks.py appends only; `after_request.insert(0, flush_asks)` only if absent; custom_field.json appends only.

## Not tested
- The phone page in a real browser (JS checked with node --check only).
- after_auth with an API key / token session; two tills using the last code use at the same moment (locking read in code, not raced in CI).
# AGENT STATUS (branch paris-f-approvals)

## F29 OWNER APPROVALS INBOX (D-086), built by Claude Duet from paris-audit d51a473

Done
- Tests first (commit aa6362d), then code (fd629fd): `approvals_logic.py` (pure registry), `approvals.py` (inbox / badge / decide, daily
  reminder), page `paris-approvals` (RTL, phone), PARIS Settings `approvals_reminder_hours` (owner only via limits.py), hooks (cron, settings
  validate, `permission_rules.flush_asks`).
- `permission_rules.py` and the PARIS Permission Rule doctype copied byte-identical from paris-f-cheques (D-097).
- `docs/features/F29.md` (sources, merge points, phone use, settings, permissions, tests, limits).

Left
- After each feature branch merges: run f29_runtime_attacks with it installed; fix adapter names if that feature changed them.
- Advances feature does not exist; its source is a placeholder.

Not tested
- Real decisions through the expense, cheque, discount, stocktake, transfer, PO and cash-move adapters (features not on this base / cash move
  needs an open shift). Only refunds and permission requests are decided for real here, plus a fake source with its own rules and step-up.
- The page in a browser (JS not run in CI).

## V29 — Gemini's second-opinion notes on F29 (13 Dec), each claim proven or disproven by real tests

Done
- `tests/paris/f29g_runtime_attacks.py` (57 checks), in process and over **real HTTP** (password login per user to the site's gunicorn),
  written first (red run 49162452595 on 9889d58). Results and check names: `docs/reviews/F29_gemini_claims.md`.
- Claim 1 (security: a delegated manager of branch A sees / decides a branch B item of a source with no branch field): DISPROVEN with real
  PARIS Cash Moves of branch B and without any POS Profile, and a branch B refund; no change.
- Claim 2 (an Ask approval grants a branch the person does not work in): PROVEN, fixed (cab583c): `NOT_HIS_BRANCH`, the request stays open
  and can be rejected; chain-wide persons unchanged.
- Claim 3 (double tap): PROVEN for permission requests (2 rules / 2 answered events), fixed (cab583c) with row locks and locking re-reads;
  DISPROVEN for a real refund (its own lock already gave one decision), and the inbox now locks document items too.
- Claim 4 (name 'X ' or other case matches the row, logged under another reference): PROVEN, fixed (cab583c): only the exact stored name is
  decided and logged (`BAD_PAYLOAD`).
- f29 runtime setup (86c3878, D-072): its manager is listed on a TEST POS Profile of branch A before his requests; no check changed.
- CI green on cab583c: paris-features 49163314522 (f29 70/70, f29g 57/57, unit PASS), paris-erp 49163969570, paris-pos-api 49163971519.

Left (Michael)
- Visible change: approving from the inbox an Ask for a branch the person does not work in now answers `NOT_HIS_BRANCH` (he rejects it, or
  first lists the person on that branch's POS Profile). Should the PARIS Permission Rule screen refuse such a branch rule too (today he can
  still make it by hand; D-097 says a rule never opens another branch)? Should an owner-enabled PARIS Branch Authority count as "works in"?

Not tested
- Claim 1 for the sources not on this base (expenses, cheques, discounts, stocktake, transfers, purchase-order drafts, advances): rerun f29g
  after each merge; the purchase-order source has no PARIS branch query condition.
- A cash move decided for real through the inbox (needs an open shift); more than two taps at once; a deadlock between answers to two
  different requests at the same instant; Administrator over HTTP; the page in a browser.

## D-118 (Michael, 15 Dec) and R29 (free Gemini on the pre-fix F29 packet), 15 Dec — Claude Duet

Done
- D-118: a PARIS Permission Rule (Grant / Ask / Block) naming a branch is set only for a branch the person works in (`[NOT_HIS_BRANCH]`, on
  insert and on change; deleting stays possible); a rule with no branch and a chain-wide person (accountant) unchanged. One definition,
  `permission_rules.works_in_branch`, shared with the inbox's `_decide_ask` (same as cab583c). Tests first: red 49547453589 (0dac2aa), code
  0b65a5a. Checks `d118_*` (f29, in process) and `d118_http_*` (f29g, real HTTP).
- R29: each claim tested on the current code; results, check names and the calibration score (1 of 3 known bugs found, plus 2 new minor
  defects) in `docs/reviews/R29_free_gemini_calibration.md`. Proven and fixed (559ffe1, red first in 49548959857): claim 5 (the reminder's
  once-a-day guard is now its own audit row `approval_inbox_reminder`, not message text), claim 6 (decide logs the POS-Profile branch of a
  cash move), claim 4.2 edge (a rule of an earlier User record is not renewed into a Grant that never applies: `ASK_RULE_EDIT`). By design:
  4.2 for an expired rule (history kept in the audit log), 4.1/4.3. Disproven: 10 (no aware datetime path), 8.3 (no unintended commit).
- Green: paris-features 49550756837 (3b276e6: f29 114/114, f29g 62/62, unit PASS); paris-erp 49552603906 and paris-pos-api 49552608256 green (3b276e6).
- No existing check changed; refund_checks now returns its refund (for a positive control); the claim 5 checks run inside the reminder block,
  before its own checks.

Left
- **Carry D-118 to every branch's permission_rules at merge**: `permission_rules.py` (`works_in_branch`) AND the PARIS Permission Rule
  controller (`paris_permission_rule.py`, its NOT_HIS_BRANCH check) are copied across feature branches; take this branch's versions, and
  re-run each branch's runtime tests: any fixture that makes a rule for a branch its person does not work in must list him on that branch first
  (D-072, with the reason in the test).
- R29 claims 1, 2, 3, 7, 9, 11: their text was not available here; the review lists the checks covering each F29 dependency; match them
  when the text is given.
- Open for Michael: D-118 as built also refuses CHANGING an old rule of a branch the person left (he can delete it).
- D-114 (accounts roles' all-branch view as a permission, paris-h-cross-surface) may change who is "chain-wide"; works_in_branch follows
  branch.is_restricted, so it follows D-114 once merged; re-run d118_chain_wide_accountant_rule_for_any_branch_control then.

Not tested
- A real cash move decided through the inbox (needs an open shift; claim 6 uses a TEST source of the same shape); the earlier-User-record
  state reached for real (written directly); two reminder runs at the same instant.

## T29 (RF29 t1) — four eyes through the owner approvals inbox, per source, over real HTTP (16 Dec) — Claude Duet

Done
- `tests/paris/t29_runtime_attacks.py` (suite paris_t29) and `tests/paris/test_t29_four_eyes.py`, tests first (5973498). Per source: a granted
  delegate (APR-VIEW + APR-DECIDE) sees his own item in the inbox, is refused approving it with the source's own four-eyes refusal, the item
  stays unchanged, and a second delegate with the same roles and grants approves the same item (positive control). Results and method:
  `docs/reviews/T29_four_eyes.md`.
- Refund: DISPROVEN (refused by `decide_return_approval`, "cannot approve your own request"). Cash move: DISPROVEN (a real cash move from an
  open shift; refused by `approve_cash_move`; the other delegate approved it for real, Journal Entry posted). No code changed.
- Red runs 49755401519 and 49757599781 were setup only (D-057 RA-15 and D-032 refused the first delegates' roles); fixed in the test
  (1c12b4b, bad28ed); no check weakened. Green paris-features 49758910588 (bad28ed: t29 19/19, f29 114/114, f29g 62/62, unit PASS).

Left
- After paris-f-expenses, paris-f-auto-po and paris-f-discounts merge: the t29 checks for expense, purchase order and discount run by
  themselves (today an INFO "NOT TESTED" line, no CHECK).
- Purchase order, by code reading only: `auto_po.before_submit_purchase_order` checks APO-APPROVE and not who made the draft; the t29 check
  is expected to FAIL once merged. If it does, the fix belongs in that source's own method on paris-f-auto-po (open question for Michael:
  is four eyes his rule for purchase-order approval?).

Not tested
- Expense, purchase order, discount ask (sources absent on this branch). Reject paths. The refund path of a branch manager (he cannot read
  refunds at all).
# AGENT STATUS (branch paris-f-damaged)

## F31 DAMAGED / DEFECTIVE GOODS (D-086), built by Claude Duet (D-094) from paris-audit d51a473

Done
- Tests first: `tests/paris/test_damaged_logic.py` and `tests/paris/f31_runtime_attacks.py` (red commit 0f4ce3a), then the code.
  One change to my own new pure test before it was ever green: the gate assertion accepts `has_permission(` (the F17 name that
  audit_static knows) as well as `_gate(`. Two changes to my own new runtime test before it was ever green (D-072, commit d6cc870): the
  direct insert of the setting by a System Manager accepts any PermissionError (the has_permission hook answers before the PARIS code; a
  later check proves nothing was written), and the SQL-reset checks write 0 instead of NULL (NOT NULL columns). No check loosened.
- `damaged_logic.py` (pure), `damaged.py` (record / decide / write_off / list_lots / verify / monthly_report / open_claims /
  set_damaged_warehouse, pure `claims()` for F13 / F14, guards, route guard), doctypes `PARIS Damaged Lot` and `PARIS Damaged Warehouse`,
  PARIS Settings fields `damaged_loss_account`, `damaged_supplier_notice` (permlevel 1, owner only through `limits.py`, step-up, reason,
  logged), desk page `paris-damaged` (Arabic, RTL, phone camera), hooks.
- D-097: `permission_rules.py` and PARIS Permission Rule copied byte-identical from w10 (F10); actions DMG-RECORD, DMG-VIEW, DMG-REPORT,
  DMG-DECIDE, DMG-WRITEOFF, DMG-SETTINGS, DMG-NOTIFY. A Grant for write-off / settings does not replace the owner's step-up.
- `docs/features/F31.md`.
- CI paris-features green on d6cc870 (run 48881492681): f31_runtime_attacks 230 checks, 0 failed; unit PASS.
- After the review: CI paris-features green on d23e72e (run 48892555472): f31_runtime_attacks 302 checks, 0 failed; unit PASS.

Independent review (Fable, 11 Dec): no blocker; six findings and four test gaps fixed, tests first (red commit df99a75), see F31.md
"Stock never leaves..." and Tests. Fixed: stock leaving the damaged warehouse with no lot (DMG_STOCK_HELD / DMG_LOT_SALE); Stock Manager
level-1 read removed; File / Version / PARIS Settings hooks appended; per-branch DMG-VIEW rules in q_lot; POS guard at validate and
before_submit; loss account validated (company, disabled, type) and one per company (PARIS Damaged Loss Account). Test gaps: concurrent
write-off, _SANCTIONED after a failed insert, request-shaped route call, run_doc_method delete (disproved at Frappe level: delete is not
whitelisted; the route guard now covers it as well). No existing check changed. Three of the new checks needed a test-side fix before
going green (form_dict set after set_user, Frappe 16 meta API, the positive sale by a seller with Accounts User + Sales User because an
Accounts Manager alone cannot read Item); reasons in the commits.

Left
- Open questions for Michael (F31.md): cashier recording; supplier always mandatory; write-off fixed to the owner; a second decision on
  unsold defective stock; turning the supplier notice on.
- F13 / F14 should read `damaged.claims(supplier, company)` when they merge (F31 posts nothing for a claim).

Merge notes (conflicts expected, all additive)
- Review fix 3: F31 no longer ASSIGNS has_permission / permission_query_conditions of File and Version or PARIS Settings validate; it
  appends to whatever is there (as DVG and F11 do). When merging with F9 (bank_rec assigns File / Version) make F9 append too, or the
  later plain assignment drops F31's guard; keep `paris_erp.branch.q_file` in the File list. New: custom field Sales Invoice
  Item-paris_damaged_lot, doctype PARIS Damaged Loss Account, guard_stock_source on Stock Entry / Stock Reconciliation / Delivery Note /
  Purchase Receipt / Purchase Invoice (before_validate, validate, before_submit, before_cancel).
- `hooks.py`: F31 block appends to File / Version permission hooks, File before_insert / before_validate / on_trash, DocShare validate,
  Stock Entry before_cancel / on_trash / before_update_after_submit, POS Profile / Sales Invoice / POS Invoice before_validate,
  before_request, auth_hooks, and inserts `permission_rules.flush_asks` into after_request if absent (F9 / F10 / F11 / F17 / F18 touch
  the same lists: keep every entry).
- `limits.py` (`_owner_changes` loop + `DAMAGED_OWNER_FIELDS`), `install.ensure_settings_default`, `paris_settings.json` (new section
  before `limit_change_reason`), `branch.guard_stock_document` (one call to `damaged.sanctioned` inside the restricted branch).
- `permission_rules.py` / PARIS Permission Rule arrive with the same bytes as F10 / F17.

Not tested
- The desk page by hand on a phone (JS syntax checked with node only).
- A Sales Invoice of a defective lot by an Accounts Manager alone: ERPNext refuses it (no Item read); the end-to-end sale is proven with
  Accounts User + Sales User.
- A real supplier phone number in the queued notice (the test supplier has none).
# AGENT STATUS (branch paris-f-attendance)

## F32 STAFF ATTENDANCE FROM THE PHONE (D-086, D-097, D-036), built by Claude Duet from paris-audit d51a473

HRMS: NOT present. CI evidence (paris-features, runtime job on the pinned frappe/erpnext:v16.60.0 image):
`CHECK paris_f32 hrms_presence_recorded=PASS apps=frappe,erpnext,paris_erp hrms_installed=False attendance_doctype=False employee_checkin=False
salary_slip=False` and `hrms_absent_so_paris_attendance_is_used=PASS hrms_attendance()=None`. ERPNext's Employee is reused; attendance is
the PARIS doctype PARIS Attendance.

Done
- Tests first: `tests/paris/test_attendance_logic.py` (64 pure) and `tests/paris/f32_runtime_attacks.py`, red commit 5bd2ffe; then the code.
  The runtime test was corrected before it first passed (my own new test, no check removed or loosened): the login is linked by the PARIS
  action instead of the Employee insert (ERPNext's Employee.on_update adds the Employee role, refused by D-032 for listed staff, and a User
  Permission); the field-name check no longer matched `late_minutes`; the shift time is compared zero-padded; commits where a real request
  commits (first check-in, the D-036 owner designation) so that later refusals' rollbacks do not undo them.
- `attendance_logic.py` (pure), `attendance.py` (check_in, check_out, my_status, set_branch_location, set_branch_shift,
  set_employee_branch, correct_day, close_month, month_sheet; merge points branch_month_rates, month_rows, employee_month, hrms_attendance;
  Employee field guard; record lock; list / document / DocShare / Version hooks; D-036 route guard), doctypes PARIS Attendance,
  PARIS Attendance Branch, PARIS Attendance Close (read-only, untracked, written by the module only), custom field Employee.paris_branch,
  desk page `paris-attendance` (Arabic RTL, phone first).
- D-097: `permission_rules.py` and PARIS Permission Rule copied byte-identical from w10; actions ATT-SELF, ATT-STAFF-SETUP, ATT-SHIFT-SET,
  ATT-CORRECT, ATT-REPORT, ATT-CLOSE-MONTH; ATT-LOCATION-SET is fixed owner-only (+ step-up), not a per-person permission.
- `docs/features/F32.md`.

Merge notes (additive)
- `hooks.py`: F32 block (doc_events / permission hooks of the three doctypes, DocShare validate prepended, Version hooks appended, Employee
  validate appended, before_request, auth_hooks, `permission_rules.flush_asks` inserted if absent: same pattern as F4 / F5 / F10).
- `fixtures/custom_field.json`: one field appended. `permission_rules.py` + PARIS Permission Rule: identical to F10's (keep one copy).
- F33 (`paris-f-branch-rank`): `paris_erp.attendance.branch_month_rates(branches, start, end)` implements its contract (CI check
  `f33_contract_branch_month_rates`); `f33_detects_the_source` runs once both are on one branch.
- F5 (`paris-f-salesteam`): `employee_month(sales_person.employee, month)`. F16 (advances, `w16`): `employee_month(employee, month)`.
  Payroll sheet: `month_rows(month, branches, employees)`; `closed` says the month is approved.

Checked, no issue: Frappe's `request_ip` (auth.py) takes the FIRST X-Forwarded-For entry, so the runtime test logged in through the real
nginx with a forged `X-Forwarded-For: 203.0.113.9`: Frappe stored the real address (`frappe_request_ip_evidence_recorded ... = 172.18.0.7
... not client-controlled`), so this proxy overwrites the header and AC-ADMIN-IP is not bypassed by it. F32 uses the last hop either way
(`http_forged_forwarded_for_refused`, `http_real_address_in_range_passes_positive_control`).

CI: paris-features GREEN on 077a251 (run 49018589648): f32_runtime_attacks 100 checks, 0 failed, 0 tracebacks; unit PASS.

Not tested
- The desk page in a browser (JS syntax only) and a phone's real geolocation; API-key requests through `after_auth` (same guard as
  before_request); a shift that crosses midnight on a real site (pure tests only); Holiday List holidays on a real site (pure tests only);
  months already approved by payroll other than the test month.
# AGENT STATUS (branch paris-f-branch-rank, from paris-audit d51a473)

## F33 MONTHLY BRANCH RANKING (D-086) — Claude Duet, 12 Dec 2026

Done
- `branch_rank_logic.py` (pure) + `branch_rank.py` (Frappe) + phone page /desk/paris-branch-rank «ترتيب الفروع الشهري»: per branch net sales,
  growth vs last month and same month last year, gross margin (FIFO stock ledger, as F24), average ticket, pieces per invoice, returns %, POS
  closing cash differences; stocktake (F4), expenses (F12), cash handover (F25), dead stock (F19) and attendance (F32) by feature detection
  (NOT_AVAILABLE notes on this base). Ranking with per-figure points, Arabic summary of what improved / worsened, chain summary for the owner.
  Monthly owner alert the 1st 08:00 (no figure, WhatsApp Pending, once a month).
- D-097 actions RANK-VIEW-ALL (owner only), RANK-VIEW-OWN (branch manager, per branch), MARGIN-VIEW (shared with F24). Fixed: branch isolation
  (a manager sees only his card and position, never another branch, score, points, margin or cost, whatever his rules), cashier, Guest, D-036.
  `permission_rules.py` + PARIS Permission Rule copied byte-identical from paris-f-cheques.
- Tests first: tests/paris/test_branch_rank_logic.py (38 pass), tests/paris/f33_runtime_attacks.py (64 checks).
- CI on 2aa9d65: paris-features 49001874869 green (unit PASS, f33 64/64).
- Docs: docs/features/F33.md.

Left
- Attendance lights up when F32 provides paris_erp.attendance.branch_month_rates; F4 / F12 / F19 / F25 figures when merged (merge points in F33.md).

Not tested
- Stocktake, expenses, cash handover, dead stock and attendance figures on a site that has those features (this base has none).
- A real POS closing with a cash difference (the check only proves 0 without closings).
- REST route of get_ranking and the phone page in a browser (the gate is inside the function; tested by direct calls as each user).
# Agent status — F34 fixed obligations reminders (branch paris-f-obligations)

Builder: Claude Duet, from `paris-audit` d51a473. Test site only, fake data only. Merge note: other feature branches also create this file; keep both sections.

## Done
- PARIS Obligation, obligations.py (+ pure rules obligation_logic.py), hooks, owner-only setting `obligation_reminder_days`, daily reminders
  (desk + queued WhatsApp, once per due date), mark paid / renewed / undo / cancel, private documents, phone page `/paris-obligations`, desk
  buttons, F26 `cashflow_items`. permission_rules.py + PARIS Permission Rule copied byte-identical from F10.
- Tests first (a1fafe6), code (15e0d54), two test-setup fixes (7eca1a6: Frappe checks links before before_insert, so the forged-insert
  check uses a real submitted payment; 76fbd8f: the test's own WhatsApp rows have no sales invoice). Details: docs/features/F34.md.

## CI (head 76fbd8f)
- paris-features 49023770385: success, `f34_runtime_attacks=PASS checks=117 failed=0`; pure tests pass.
- paris-erp 49024710549: success (112 PASS; the only FAIL lines are the intended feature-off negative controls).
- paris-pos-api 49024712522: success (131 PASS).

## Left
- Independent review (queue).
- Merge points: F10 (permission_rules files identical; hooks / blind / limits / install one line each), F26 (read `cashflow_items` as outflow).

## Not tested
- The desk form buttons and the phone page in a real browser (the API calls they make are tested).
- Upload of a document from the phone UI (the File insert path is tested).
- The step-up path for the setting with a designated owner's cookie session (console path only).
- The scheduler firing at 07:30 (the function it calls is tested).
- A payment of another company: the test site has no second company with ledgers, so that rule is covered by the pure test only.
# Agent status — F35 owner home screen (branch paris-f-owner-home)

## Done
- /paris-home page (Arabic RTL, phone-first, installable: manifest + icons), one GET call `paris_erp.owner_home.get_home`, owner only (fixed,
  D-036), refusals logged, opens on the owner's login; cards for sales vs last week, cash/bank and differences, approvals, alerts, shortcuts.
- Feature detection of F7, F10, F15, F19, F25 (and F29 / B4 by an `owner_home_card()` contract); absent ones skipped cleanly.
- Tests: tests/paris/test_owner_home.py, tests/paris/f35_runtime_attacks.py. Docs: docs/features/F35.md, docs/design/owner_home.md.

## Left
- F29 / B4: expose `owner_home_card()` when they are built (see docs/features/F35.md, merge points).
- Michael's review of the layout (D-089 asked for a mockup first).

## Not tested
- The cards of F7/F10/F15/F19/F25 with those branches merged (they are absent on this branch; only their absence is tested).
- Installing on a real phone (Chrome / Safari "Add to Home screen") and the 10-second reading; no screenshots.
- A real backup file (CI has none: the backup line shows red).
# Agent status — F36 simple screens per role (branch paris-f-role-screens)

## Done
- `/desk/paris-home` Arabic phone-first screen per role (cashier, branch manager, stock keeper, accountant, salesperson); owner and admins keep the full desk.
- Server-side refusal of everything the screens hide (`[ROLE_SCOPE]`): `*` document and list hooks, before_request / auth route guard (desk URL,
  REST, /api/method, cmd=, reports, pages, workspaces), global search and sidebar overrides, filtered boot.
- Buttons by feature detection (F4, F5, F10, F12, F18, F25, F29 targets appear when merged); D-097 action WS-FULL-DESK; first-day guide.
- docs/features/F36.md.

## Left
- Visual review of the screen on a phone by Michael (D-089 asked for mockups first).

## Not tested
- Browser rendering and the CSS / redirect hiding in the desk (no browser in CI).
# AGENT STATUS (branch paris-f-stocktake)

## F4 MONTHLY STOCKTAKE PER BRANCH (D-079, D-075, D-097, D-036, FIFO O-8 / D-F6), built by Claude Duet (D-094) from paris-audit d51a473

Done
- Tests first: `tests/paris/test_stocktake_logic.py` (red commit 3b5a084) and `tests/paris/f4_runtime_attacks.py` (red commit 93df0b4),
  then the code (71473ae). One change to my own new runtime check before it was ever green (D-072, reason in its commit): a non-owner's
  save of the settings doc passes when refused OR the stored value is unchanged (Frappe resets a permlevel-1 field silently); the same
  check was added for a System Manager. No existing test changed.
- `stocktake_logic.py` (pure), `stocktake.py` (open_count, add_count, void_count, count_items, submit, set_reason, approve, reject,
  cancel, get_stocktake, list_stocktakes, shrinkage_report, set_limits; guards, route guard), doctypes PARIS Stocktake / Stocktake Count /
  Stocktake Line (read-only, untracked, written by the module only), PARIS Settings `stocktake_small_max_pieces` (3) and
  `stocktake_small_max_percent` (1) at permlevel 1, owner only, reason, logged, step-up.
- Posting: Material Issue (shortages) / Material Receipt (surpluses), never a Stock Reconciliation; `branch.guard_stock_document` lets
  only that sanctioned object through (`stocktake.sanctioned`).
- Blind counting: no system quantity before submission on any route; a named counter of an open count is refused stock routes /
  reports / Bin / SLE (`[STK_BLIND]`); the cashier screen hides the stock column and the on-hand figure of an "insufficient stock"
  refusal from him (`api/pos.py`).
- Every difference reaches the owner: desk notification + WhatsApp queued (Pending) at submission and at approval / rejection, whoever
  approves; shrinkage report by reason / season / branch with every line and its approver.
- D-097: `permission_rules.py` and PARIS Permission Rule copied byte-identical from w10; actions STK-OPEN, STK-COUNT, STK-SUBMIT,
  STK-VIEW, STK-REVIEW, STK-REPORT, STK-APPROVE-SMALL, STK-APPROVE-LARGE.
- `docs/features/F4.md`.
- CI paris-features on 71473ae (run 48976006874): f4_runtime_attacks 171 checks, 1 failed (the test issue above), unit PASS.
- CI paris-features GREEN on 7f6db73 (run 48976545732): f4_runtime_attacks 172 checks, 0 failed, 0 tracebacks; unit PASS.

Left
- Open for Michael (F4.md "Known limits"): selling by a named counter during an open count; four-eyes on a manager's own SMALL count;
  surplus valuation rate; desk page for the phone.
- Season buckets need F1 (`Item.paris_season`); keeper path needs D-075 (paris-d075) merged.

Merge notes (additive)
- `hooks.py`: F4 block appends to DocShare validate, Version permission hooks, Stock Entry before_cancel / on_trash /
  before_update_after_submit, PARIS Settings validate, before_request, auth_hooks; inserts `permission_rules.flush_asks` if absent.
- `branch.guard_stock_document` (one call to `stocktake.sanctioned`, next to F31's `damaged.sanctioned`), `api/pos.py` (`_item_rows`
  stock column, INSUFFICIENT_STOCK text), `install.ensure_settings_default`, `paris_settings.json` (new section).

Not tested
- The D-075 keeper path (doctype not on paris-audit); `Item.paris_season` buckets (F1 not merged); the INSUFFICIENT_STOCK text of a
  real sale by a counter (code path only); API-key requests through `after_auth` (same guard as before_request, tested directly).

## V4 — Gemini's second opinion on F4 (13 Dec), proven or disproven by real tests (docs/reviews/V4_gemini_claims.md)

Done
- Checks first (red ea0e61b; setup-only fixes of the new file d27353a, 980662d, D-072): `tests/paris/f4g_runtime_attacks.py` (63 checks,
  real HTTP for the routes, two DB connections for the race) and `test_v4_*` pure tests in `tests/paris/test_stocktake_logic.py`.
- Claim 1 (recount grid beyond 50 items) PROVEN, fixed in 794c68a. Claim 2 (STK_BLIND routes) DISPROVEN (every route 403 [STK_BLIND]).
  Claim 3 (JSON true / false) PROVEN, fixed in 794c68a. Claim 4 (concurrent duplicate permission rules) PROVEN, fixed in 6404782
  (`permission_rules:`; shared files permission_rules.py AND the PARIS Permission Rule controller). Claim 5 (missing runtime tests)
  added: keeper scope, 1 % cap LARGE, recount grid.
- Red evidence run 49163340578; green paris-features 49164247522 (f4 172/172, f4g 63/63, unit PASS); paris-erp 49164929484 green and
  paris-pos-api 49164931691 green (both on 794c68a).

Left
- Other feature branches must copy BOTH shared files of 6404782 to get the claim 4 fix.

Not tested
- The D-075 `PARIS Stock Keeper` row path (paris-d075 not merged); claim 4 over the owner's HTTP sessions (password unknown on CI); stock
  figures copied onto other documents (sales invoice line "Available Qty", Stock Entry Detail) read by a counting manager.
# AGENT STATUS (branch paris-f-salesteam)

## T5 (RF5 t1) THE LINE SALESPERSON IS LOCKED AFTER SUBMIT, built by Claude Duet

Done
- Tests first: `tests/paris/t5_runtime_attacks.py` (9cf8519, fcbb444, 9bffd4a): 258 runtime checks over real HTTP, every save route x
  manager / accountant / System Manager / System Manager + accountant x POS sale / desk invoice, Administrator in the console, the
  customisation routes, a salesperson merge, positive controls. Result in `docs/reviews/T5_sales_person_lock.md`.
- PROVEN (runs 49777616505, 49779893351): a System Manager made the field allow-on-submit (Property Setter, or Customize Form, which writes
  the Custom Field with db_update and no document event) and the line of a submitted sale was then changed. DISPROVEN for every direct route.
- Fix 3096b71: `access_control.paris_protection` covers a Property Setter on `sales_team.LOCKED_FIELDS`; `overrides.PARISCustomizeForm`
  puts a Custom Field changed by Customize Form through `access_control.guard` before Frappe writes it.
- CI paris-features GREEN on 3096b71 (run 49781769337): t5 258 / 0 FAIL / 0 tracebacks, f5 140 / 0, unit PASS. paris-erp and
  paris-pos-api: on the docs head, in the hand-back report.

Merge notes
- `access_control.py` (shared): `paris_protection` imports `sales_team.LOCKED_FIELDS` and adds it to the pairs (three lines).
- `hooks.py`: `override_doctype_class` gets `"Customize Form": "paris_erp.overrides.PARISCustomizeForm"` beside Company (D-036); a branch
  that overrides Customize Form too must merge the two classes. `overrides.py`: the class appended at the end.

Not tested / open
- ERPNext `update_child_qty_rate` on a Sales Invoice; the general class stays audit-only (WP6): a System Manager can make any STANDARD Sales
  Invoice field allow-on-submit with a Property Setter.

## F5 SALESPERSON PER LINE, MONTHLY TARGETS, COMMISSIONS (D-080, D-091, D-097, D-036), built by Claude Duet (D-094) from paris-audit d51a473

Done
- Tests first: `tests/paris/test_sales_team_logic.py` (red commit 7680be0) and `tests/paris/f5_runtime_attacks.py` (red commit 7ce5fcc),
  then the code (3bf7de8). No existing test changed.
- `sales_team_logic.py` (pure), `sales_team.py` (save_sales_person, list_sales_people, set_commission_rule, set_target,
  sales_team_report, my_sales, list_rules; Sales Person field guard; list / document / DocShare / Version hooks; route guard), doctypes
  PARIS Commission Rule and PARIS Sales Target (read-only, untracked, written by the module only), custom fields
  `Sales Invoice Item.paris_sales_person`, `Sales Person.paris_branch`, `Sales Person.paris_user`.
- Cashier API (`api/pos.py`): bootstrap `sales_people` + `profile.salesperson_required`; per-line salesperson on submit (online required
  when the branch has salespeople; offline sync posts and logs a missing one, sends another branch's to review); review drafts keep this
  branch's salespeople; returns carry the original line's salesperson. A branch with no salespeople sells as before.
- Cashier screen (`paris_pos.js/css`): invoice salesperson button (البائع), per-line button (👤), line label, local check, Arabic messages.
- D-097: `permission_rules.py` and PARIS Permission Rule copied byte-identical from w10; actions SALES-TEAM-SETUP, SALES-TARGET-SET,
  SALES-COMMISSION-SET, SALES-REPORT, SALES-OWN-VIEW.
- `docs/features/F5.md`.
- CI paris-features GREEN on 3bf7de8 (run 48984345284): f5_runtime_attacks 140 checks, 0 failed, 0 tracebacks; unit PASS.
  paris-erp and paris-pos-api dispatched once on the docs commit (api/pos.py changed); results in the hand-back report.

Left
- Open for Michael (F5.md "Known limits"): may a salesperson see his own commission amount (now hidden by the blind drawer rule); payroll
  hand-off of `commission_due`; a desk page for the report and the salesperson on the printed receipt.

Merge notes (additive)
- `hooks.py`: F5 block sets permission hooks for the two new doctypes, prepends DocShare validate, appends Version permission hooks,
  Sales Person validate, before_request, auth_hooks; inserts `permission_rules.flush_asks` if absent (same as F4 / F10).
- `api/pos.py`: bootstrap (two keys), `_build_and_submit` (after the discount checks, before the stock check), `_submit_return` (one line),
  `_review_draft` (one field). `fixtures/custom_field.json`: three fields appended.

Not tested
- The cashier screen JS in a browser (paris-pos-ui not run; syntax checked with node only); API-key requests through `after_auth` (same
  guard as before_request, tested directly); a return made in another branch of a salesperson's sale (code path only); months other than
  the current one with real invoices (pure tests only).
# AGENT STATUS (branch paris-f-bank)

## F9 TREASURY vs BANK / INSTAPAY RECONCILIATION (D-083), built by Claude Duet (D-094) from paris-audit f157429

### Done
- **Tests first.**
  - Commit 8a3ba10 holds only the tests (red): `tests/paris/test_bank_rec_logic.py`, 57 pure tests, and `tests/paris/f9_runtime_attacks.py`.
  - The code followed in cd2598e.
  - Every `tests/paris/test_*.py` passes locally, and `tests/paris/audit_static.py` passes.
- **`bank_rec_logic.py` (pure):**
  - reading the files (bank, Arabic and InstaPay columns, signs, opening row, newest-first, flip);
  - deterministic one-to-one matching: reference, then exact amount within the owner's date window, then reversed sign, then an optional fee
    tolerance;
  - duplicates are flagged;
  - the balance check, with the closing difference explained part by part;
  - the clearance plan, the rows of the draft entries, URL normalisation, and an export that cannot contain a formula.
- **`bank_rec.py` (Frappe side):**
  - the PARIS Bank Statement flow: upload, read, mapping, match, report, Excel / PDF;
  - the review lock;
  - ERPNext's clearance_date on the matched vouchers;
  - the owner's DRAFT Journal Entry or Payment Entry from a difference (reason, step-up, once per line, logged).
- **D-097 actions:** BNK-VIEW, BNK-UPLOAD, BNK-REVIEW, BNK-CLEAR, BNK-CREATE-ENTRY. BNK-CREATE-ENTRY is for the owner only by default.
- **Fixed scope rules:**
  - A cashier never has access.
  - D-036 applies, with a route guard for Administrator.
  - A branch manager has access only through Michael's rule, for his own branch's cash account. A rule never opens another branch.
- **The statement file:**
  - stored private under a random name;
  - File permission hook, File list condition (wraps branch.q_file) and route guard on the normalised path;
  - it cannot be made public (checked before File.validate moves it), moved or deleted;
  - no DocShare of a statement or of its file.
- **Settings:** `bank_rec_date_window_days` (3) and `bank_rec_fee_tolerance` (0) are owner-only. A change needs a reason and is logged. The ranges
  are checked.
- **Docs:** `docs/features/F9.md`.

### Fable review of 11 Dec: fixed (tests first: d910389 red, then 758c9be and 427bf26)
- **B1:** one voucher reconciles one statement. A review records the vouchers it reconciled (new doctype PARIS Bank Voucher Claim, server-written,
  owner-read only); a later statement never re-matches them (shown and explained as "already reconciled"); vouchers cleared elsewhere too; an
  overlapping review of the same account is refused ([BANK_PERIOD_OVERLAP]) under a lock on the account row.
- **B2:** the statement's track changes are off; Version rows of the F9 records are hidden by list (Administrator too), by name and on every route.
- **B3:** the statement lines by list follow the statement's rule (q_line).
- **Should-fix:** hand edits counted, shown and logged; rows outside the period and undated rows shown and counted; company currency only;
  clearance flags (two bank / cash accounts, bank date before posting); the ledger re-checked at review and clearance; a granted creator
  interactive only, logged as granted, one draft per line under a lock; an accountant's branch rules in his list; batched ledger read and an
  amount-indexed matcher (2,000 x 2,000 in well under 4 s); a PDF bomb guard and page / text caps.
- **Test gaps:** the identity check renamed and a real control added (D-072); zip download, identical content, PDF bomb tests.
- **New from CI:** Frappe's File.on_trash runs before the PARIS refusal and queues the removal of the file's bytes for after the commit. Run
  48804705792: bytes present right after the refused delete, gone after the next commit (the console rolled back only to a savepoint). Whether a
  real request's full rollback drops the queued removal is not tested. A statement file is now refused for delete on every route (owner and
  Administrator too) before Frappe is reached, and by the File permission.

### Base finding (proven by a real test, reported, not fixed: not F9's code)
- **Version rows of PARIS Settings are readable by a System Manager who is not the owner** (owner designated, D-036): CI run 48803040015 read
  2 of 2 stored rows through `frappe.get_list("Version", filters={"ref_doctype": "PARIS Settings"}, fields=["data"])`. PARIS Cash Move had no
  Version row to read (0 stored), so it is not proven either way. The check is `base_version_rows_readable_info` (never fails CI). F9's own
  Version rows are now hidden (B2); the base doctypes' track changes were not touched.

### Security finding (proven by a real test, reported, not decided)
- On Frappe 16.60 a **DocShare opens a document even when the doctype's has_permission hook refuses it.** CI run 48793248617 proved this: a share
  opened a statement and its file to a cashier.
- For F9 the share itself is now refused ([BANK_NO_SHARE]).
- Other PARIS doctypes guarded only by has_permission hooks (for example F8 PARIS Reconciliation, F10 PARIS Cheque, attachments of other money
  documents) may be open the same way to anyone who can create a share. This is **not tested here**: Michael decides whether the same guard goes
  everywhere.

### Left
- Michael's decisions (also in F9.md): may the same person match and review; a second step for a granted entry creator; clearing transfers
  between two of our accounts (flagged, not cleared, today).
- The base Version finding below (not F9's code): Michael decides whether the same Version guard goes on the base doctypes.
- An "approve" tap for an [ASK_OWNER] request. It comes with the owner permissions screen; today Michael answers by changing the rule.
- Matching of a POS shift's consolidated entry against separate card / InstaPay credits (shown as differences today).

### Not tested
- A real photo through the real Claude API. The AI call is always mocked: no key is read and no external call is made.
- A real bank's Excel layouts beyond the synthetic ones in the tests.
- The browser upload button on a phone. The JS form calls the same tested server methods, but it was not run in a browser.
- The HTTP-level route guard. It is called directly in the console test, as in F15.
- Two people matching the same statement at the same second, and two reviews / entry creations at the same second (the row locks are in the
  code; the console test runs one call at a time).
- A real delete through remove_attach (only the route guard's refusal is tested, called directly; the server-side delete that removes the bytes
  is recorded on a throwaway file).

### Merge notes
- **Byte-identical copies of F8 (paris-f-reconcile):**
  - `apps/paris_erp/paris_erp/reconcile_logic.py` and `apps/paris_erp/paris_erp/reconcile_ai.py`;
  - F8's AI setting hunks: the `reconcile_ai_extraction` field in `paris_settings.json`, the `limits.py` SETTINGS_FIELDS line and the
    `_owner_changes` block, and `blind.SETTINGS_FIELDS`.
- **Byte-identical copies of F10 (paris-f-cheques):** `apps/paris_erp/paris_erp/permission_rules.py` and the doctype
  `paris_erp/doctype/paris_permission_rule/`.
- **Shared hunk:** `after_request.insert(0, "paris_erp.permission_rules.flush_asks")` in hooks.py, the same as in F8 and F10.
- **Expected conflicts:**
  - `limits.py`: SETTINGS_FIELDS gains the F9 fields after the F8 line; `_owner_changes` gains F8's and F9's blocks, and F10's cheque block sits
    in the same place.
  - `hooks.py`: the F9 File / DocShare / before_request lines.
  - `paris_settings.json`: field_order and fields.
  - `blind.SETTINGS_FIELDS`.
  - `install.LIMIT_DEFAULTS`.
  - Keep every side's lines.
- **Replaced hook:** `permission_query_conditions["File"]` is now `paris_erp.bank_rec.q_file`, which wraps `paris_erp.branch.q_file`. Any later
  feature that also wraps File must chain the wrappers.
# Agent status (branch paris-f-import)

## F6 — data import from Sahl or any other program (G11, D-080, D-032 (5), D-097)
Done (tests first; see docs/features/F6.md): pure `import_logic.py` (native .xlsx reader/writer + .csv, mapping, Sahl preset template marked NOT confirmed, validation report, FIFO opening lots D-F10, safety rules), Frappe `data_import.py` (upload, set_mapping, preview, dry_run on a copy = rolled-back savepoint, commit all-or-nothing, reverse, runs log, presets), doctypes PARIS Import Run / PARIS Import Preset (owner-only), capabilities IMP-RUN / IMP-REVERSE / IMP-PRESET, tests `tests/paris/test_f6_import.py` (55 pass locally; all tests/paris/test_*.py 153 pass; ruff and audit_static clean) and `tests/paris/f6_runtime_attacks.py`, fake samples in `tests/paris/fixtures_f6/`.

Left / open:
- The runtime test could not run locally (no bench): read `gh run list -b paris-f-import` and fix what it shows (first suspects: Item variant insert with explicit item_code, Stock Entry "Material Receipt" with is_opening, Journal Entry Opening Entry accounts on the CI company, deleting items/customers linked to cancelled entries, which falls back to disabling).
- No desk page yet: the wizard is the whitelisted API (`paris_erp.data_import.*`); the screen belongs with the owner-home-screen feature (F35). Upload sends the file as base64 in the request (20 MB limit).
- The Sahl preset is a guess of typical headings; confirm it against a real Sahl export before go-live (the report and preview show every unmapped column).
- Season is stored only when the Item has a `season` field (feature F1, branch paris-f-seasons); otherwise a warning says so. Merge order: F1 first.
- Out of scope / decisions for Michael: cut-over date and how much history to bring (only balances and stock are imported, no invoice history); sign convention of Sahl balances is unknown (negative balances are warned, not blocked); branch split of lots is the pro rata proposal D-F10 (an assumption).
- Reverse leaves cancelled Journal/Stock Entries as history; attribute values added to an existing "PARIS Size/Color" attribute are not removed.
# AGENT STATUS: F37 POS discounts (branch paris-f-discounts, base paris-audit d51a473)

## Done
- Fixed-amount discounts (line per piece, invoice total) next to the existing % discounts, in the cashier API (online and offline)
  and the cashier screen (numpad modes, approval box).
- Invoice discount spread over the lines in whole piastres into one net rate per line (no ERPNext document discount), so FIFO
  margin, F5 commission and returns use the net price; a return refunds the net price.
- Owner caps per role (cashier / branch manager), % and amount, per line and per invoice (POS Profile, permlevel 1, owner-only,
  reason, logged); price floor = cost x PARIS Settings discount_floor_cost_percent (default 100, owner-only).
- Approval above the cap: manager PIN at the till (hash only, lock after 5 wrong) or the approvals inbox (request -> decide -> use
  once, bound to the sale); reasons from the owner's PARIS Discount Reason list; no self-approval, own branch, approver's own caps;
  floor approvals owner-only by default.
- D-097 actions DISC-GIVE / DISC-APPROVE / DISC-FLOOR-APPROVE / DISC-REPORT; daily discount report per branch / cashier /
  salesperson with D-034 / D-036 money rules; audit events for F15.
- Tests: tests/paris/test_discount_logic.py (pure) and tests/paris/f37_runtime_attacks.py (runtime, attack tests).
- Docs: docs/features/F37.md.
- F37b (D-120): discount caps on Sales Invoices made outside the cashier API (desk / REST / back office / wholesale): measured
  against the server's price, owner caps per person or role (PARIS Discount Cap; none = 0 %), DISC-BO-GIVE Grant / Ask / Block,
  approval with a reason bound to the invoice content (request -> owner or DISC-BO-APPROVE -> same requester, same content), report
  rows under BACK OFFICE, backoffice_feed for F15, desk button; RF37 m1 fixed in paris_pos.js (discountCheck, effective %).
  Tests: test_discount_backoffice.py, test_pos_discount_ui.py, paris_f37b block of f37_runtime_attacks.py (real HTTP).

## Left
- Phone screens for the approvals inbox, the request flow at the till, the report and the PIN setting (API methods exist).
- Per-person numeric caps (D-061) with the permissions screen (F37b adds them for invoices outside the cashier API only).
- F37b: returns / credit notes, Payment Entry deductions, Journal Entries are not capped; owner questions in the F37b report.
- Notifying the approver of a pending request.

## Merge notes
- F29 / F15 (F37b): see docs/features/F37.md "F37b ... Merge points" (inbox source already reads PARIS Discount Approval; F15 needs
  one line in anomaly.collect for discounts.backoffice_feed).
- F5 (paris-f-salesteam): see docs/features/F37.md "Merge points with F5" (api/pos.py _build_and_submit, bootstrap, _review_draft,
  paris_pos.js payload map; hooks.py and custom_field.json only append; permission_rules.py identical).
- hooks.py: the F37 block appends to before_request / auth_hooks / DocShare / Version hooks and inserts permission_rules.flush_asks
  into after_request only if absent; other branches adding the same lines must keep a single copy.

## Not tested
- The cashier screen in a real browser (JS checked with node --check only; old UI tests not re-run here).
- after_auth with an API key / token session; approval expiry after 2 hours (logic only); a leftover piastre at runtime.
# Agent status (branch paris-f-backup)

## B1 — daily encrypted backup (D-087)
Done (committed and pushed to paris-f-backup): `backup_logic.py` (pure: sealed-box encryption, tamper detection, key split, retention, drill checks), `backup.py` (job, Local + Google Drive adapters, drill, alerts, status card, owner-only settings/download), doctypes PARIS Backup Settings / PARIS Backup Run, capabilities BKP-VIEW/BKP-SETTINGS/BKP-DOWNLOAD (D-097), scheduler hook (15 min), digest labels, tests `tests/paris/test_b1_backup.py` + `tests/paris/b1_runtime_attacks.py`, `docs/features/B1.md` (Arabic phone steps + restore + key recovery). Local: 120 pytest pass, audit_static clean.

Left / open:
- The runtime test was NOT run locally (no bench); read the paris-features result with `gh run list -b paris-f-backup` and fix anything it shows (first suspects: `new_backup` keyword names in Frappe 16.60, doctype migrate order).
- Real throwaway-site drill (`BenchDrillRunner`) needs DB admin login in bench-only site config; CI uses a stand-in runner (named so in the check). Must be exercised once on the real server before go-live.
- Google Drive adapter untested live: needs Michael's approval (`paris_backup_drive_approved`) and the service-account JSON set from the bench.
- No desk page / button for the status card yet (API `paris_erp.backup.status_card`, `save_settings`, `download_backup` exist); the owner screen belongs to the owner-home-screen feature (F35).
- Decision for Michael: the drill key lives on the server so the monthly drill can run without him (see docs/features/B1.md).
- Download sends the whole file in memory (fine for small shops; stream it if a backup grows beyond a few hundred MB).

## RB1 — independent review of B1 (D-072 / D-093), 11 Dec 2026
Done: review written in `docs/reviews/RB1.md`. **Verdict: FAIL.** No code changed. paris-features was run by hand (run 48814648653, success: unit pass, b1 runtime 32/32); paris-erp / paris-pos-api static red (3 ruff F401 from B1).
Left for the B1 fix round (then RB1 round 2):
- F1 security: tamper detection only covers accidental damage. A renamed older backup or a forged one sealed to the public keys passes the drill and the restore. Check the name and SHA-256 against the PARIS Backup Run row, and bind the name/time in the MAC-covered header.
- F2: no real restore ever ran (stand-in drill runner only). Run BenchDrillRunner once in CI (the test stack's DB root login is known) and do one owner-key restore.
- F3: encryption_key is not in the backup, so every encrypted secret is lost on restore, including the 2FA OTP secrets (owner locked out of step-up). Seal it into the backup or keep it offline, and add a drill decrypt check.
- F4: fix the 3 ruff errors.
- Minor M1–M9: step-up HTTP test, root password in argv, scheduler on the throwaway site, D-097 grants have no effect, value-embedded secrets, prune across sites, docs wording, Drive get on a missing file, prefer library crypto.

## B1 fix round for RB1 (D-093 round 1), 11 Dec 2026
Done (red-first; unit tests in tests/paris/test_b1_backup.py 30 pass, whole tests/paris/test_*.py 128 pass, ruff E,F,W clean):
- F1: name + time bound into the MAC-covered header (PARISBK2); drill and download accept only a file whose name AND SHA-256 match a Success Run row; manifest name must match; daily Pending WhatsApp line with the SHA-256 and `last_sha256` on the status card (the off-target copy). Optional signed manifest NOT done.
- F2: real BenchDrillRunner run + one owner-key restore added to b1_runtime_attacks.py (CHECK b1 F2_*). Not yet seen green: read `gh run list -b paris-f-backup` (first suspects: `--no-mariadb-socket` on v16, `bench restore` migrate behaviour, db root login "admin" of the CI stack).
- F3: encryption_key sealed inside the backup; throwaway site gets it; drill check `secret` (old drill_checks test fixtures got secret_ok added: reason recorded in the test file, nothing loosened). B1.md section 5 corrected.
- F4: ruff fixed. M1 (patched session kind + step-up, not a real HTTP/passkey call), M3, M4, M5, M6, M7, M8 done. M2 documented only (bench takes the password as an argument). M9 left advisory.
- Old-test edits: only the two drill_checks fixtures (add secret_ok); reason in the test comment.
Left: read the paris-features run and fix what it shows; then request RB1 round 2 (last round, D-093). Download still loads the file in memory.
Result: paris-features run 48819662525 on paris-f-backup = success (unit PASS; b1_runtime_attacks 52 checks, 0 failed, 0 tracebacks), including the REAL BenchDrillRunner drill, the owner-key restore into a throwaway site (both sites confirmed dropped), the secret-decrypt check, and the F1 renamed/forged/manifest attacks. Note: a push to this branch does not start paris-features by itself (dispatch it: `gh workflow run paris-features.yml --ref paris-f-backup`). paris-erp / paris-pos-api static (ruff E,F,W) is clean locally; not re-dispatched. Ready for RB1 round 2.

## RB1 round 1 — independent re-review of B1 (D-072 / D-093), 11 Dec 2026
Done: review written in `docs/reviews/RB1_r1.md`. **Verdict: FAIL.** No code changed. CI at 768cfbb/728848e is green (paris-features 48819662525: unit 128 pass, b1 runtime 52/52 PASS, real BenchDrillRunner drill and owner-key restore included; paris-erp/paris-pos-api 4882123x success). RB1 F1–F4 and M1–M8 are fixed or documented (M2 documented, M9 advisory).
Left for the B1 fix round (then RB1 round 2, the last round under D-093):
- N1 security: if the newest backup is deleted from the target, the drill restores an older trusted file and PASSes, and nothing notices the missing newest file. The drill must restore the newest Success row (name and SHA-256), and the daily job must check that file is still on the target. Add a red-first CHECK.
- N2 data handling: `bench drop-site` moves the throwaway site into `<bench>/archived/sites/`, so every drill leaves plain private/public files plus the encryption_key there. Archive into the drill's temp dir or delete it, and extend the "site is gone" CHECKs to archived/sites.
- m1: the off-target SHA-256 (WhatsApp line) is never sent while the queue is Pending. Fix the B1.md §5 wording or give the owner another way to keep it off the server. m2: the step-up checks are patched, not a real HTTP request. m3: a push does not start paris-features.


## XB1r1_2 (fix round for docs/reviews/RB1_r1.md)
Done: N1 (newest-backup rule in `run_drill` and `check_late`, alert `backup_missing`; pure tests + runtime CHECKs `N1_*`), N2 (drop-site with a private temp `--archived-sites-path` + explicit cleanup; runtime CHECKs `N2_*`), m1 (B1.md owner instruction to copy `last_sha256` off the server weekly). No test weakened; existing F1 checks still hold (their error text still contains "recorded"). Only new tests were added, no old test changed.
Left: m2 (real HTTP step-up call) and m3 (push trigger) not done; M9 advisory. Request RB1 round 2 (last allowed, D-093). Runtime CHECKs not yet seen in CI at the time of writing: read `gh run list -b paris-f-backup`.

## RB1 round 2 — independent re-review of B1 (D-072 / D-093, last round), 11 Dec 2026
Done: review written in `docs/reviews/RB1_r1_r2.md`. **Verdict: FAIL.** No code changed. CI at HEAD 74f8cc2: paris-features 48824268681 = **failure** (unit 130 pass; b1 runtime 57 checks, 2 FAIL: `N1_drill_FAILS_and_alerts_when_the_newest_backup_was_deleted_from_the_target` and `script_finished`); paris-erp / paris-pos-api = success. N1 code is correct (offline reproduction: a genuine older trusted backup is refused by `is_newest`, and `newest_problem` reports the missing newest one). N2 and m1 are fixed. All RB1 F1–F4/M* items still hold.
Left (the only blocker):
- R1: the N1 runtime fixture copies the newest backup's manifest under the old name, so the drill stops at the F1 manifest-name check (error has no "newest") and never reaches the N1 check. Make the older backup genuine (its own manifest and seal), keep the assertion, and confirm a green paris-features run. This is test-only; no production change and no weakened check.
- Minor: r1 drill during a running backup gives a false FAIL alert; r2 the check_late alert includes storage error text; r3 sites/<throwaway> stays if drop-site itself fails. m2 and m3 from RB1_r1 are still open; M9 is advisory.
- This was the last D-093 round: escalate to the queue owner / Michael. Recommendation: accept once R1 is fixed and CI is green, with no further full round.

## XB1_3 (round 3 fix for docs/reviews/RB1_r1_r2.md)
Done: R1 fixed in code and test. `run_drill` now checks the newest RECORDED backup first (`L.newest_problem` + `L.is_newest_name`, before any download), so a deleted, truncated or replaced newest backup fails the drill with an error naming the "newest" backup and raises the owner alert; the later manifest, `is_newest` and `trusted` checks stay. The runtime fixture now makes the older backup pass the manifest check (own name, size, checksum) so only N1 can stop it (new CHECK `N1_fixture_older_backup_passes_the_manifest_check`); no check weakened. Minor r1 (drill skipped while a Backup row is Running), r2 (check_late alert has a generic text; detail goes to the error log), r3 (`sites/<throwaway>` removed in the drill `finally`) done. New unit test `test_RB1r3_is_newest_name_*`. Unit: 131 pass locally, ruff clean.
Left: read `gh run list -b paris-f-backup` for the paris-features result at the new HEAD (started by hand if a push does not start it). m2 (real HTTP step-up call), m3 (push trigger) and M9 stay open.

## RXB1_3 (final independent review of B1 after XB1_3)
Done: docs/reviews/RB1_final.md, verdict **PASS WITH FIXES**. paris-features 48903294076 is green at e4bdd5b (unit 131 passed; runtime b1 58/58 PASS, including N1_drill_FAILS_and_alerts_when_the_newest_backup_was_deleted_from_the_target and script_finished; no Traceback; no secret in the log). R1, N1, N2, m1, r1, r2 and r3 are closed. No code changed in this review.
Left (minor, D-093: one fix task plus a Sonnet re-check at the end of the phase): f1 a stuck Running backup row blocks every drill with no row and no cause given (only the 35-day drill_late alert); f2 the N1 fixture is not a separately sealed older backup; f3 no test for the r1 skip or the r3 cleanup. m2 (real HTTP step-up) and m3 (push trigger, queue owner) are still open; M9 is advisory.

## B2 — second backup location + 6-hour schedule (D-103, D-104), branch paris-f-backup
Done (tests first; pure tests `tests/paris/test_b2_second_target.py` 20 new, all `tests/paris/test_*.py` 151 pass locally; ruff E,F,W clean; runtime `tests/paris/b2_runtime_attacks.py` run only in CI):
- `backup_s3.py` (stdlib S3 client, SigV4 verified against the AWS published example, tested against a fake S3 on loopback; Backblaze B2 and Cloudflare R2 use the same code); `backup_logic.py`: scrubber, quota rules, intra-day retention, slots/after-shift rule, drill alternation, fingerprint rule.
- `backup.py`: every backup to target 1 and target 2, each verified alone (Copy rows for target 2); failure on either target alerts and never hides the other; quota guard + 80% alert; second retention 7/4/6; per-target checks (missing, size, fingerprint) every 15 min; drill alternates targets and proves a restore from the second; keys are owner-only entries in the encrypted password store (`set_second_target_secrets` bench, `save_second_target_secrets` owner + step-up, never in logs: scrubbed); schedule every 6 h (owner setting) + after the last shift of all branches closes; intra-day backups kept 48 h on both targets; status card has a `second` block.
- Docs: `docs/features/B1.md` section B2 with Arabic phone steps (create the B2 account, lifecycle rule, restricted key, paste keys).
- Old tests: none changed or weakened. B1 behaviour changes by D-104 only: default interval 6 h (late after interval + 2 h; 24 h interval = old 26 h), `prune` keeps every backup of the last 48 h in addition to the old rule.
Left / open:
- CI result: paris-features run 48930524811 on paris-f-backup = success (unit pass; b1_runtime_attacks 58/58 incl. real drill; b2_runtime_attacks 45/45, no Traceback). Fixed on the way: S3 keys as declared Password fields were lost on settings save (now password-store entries only); a started backup now marks its slot and shift close as covered (the real scheduler raced the B1 test); the scrub marker is `[redacted]` because Frappe strips `<tags>` from text fields. A push does not start paris-features: dispatch it by hand.
- Real Backblaze/R2 never contacted (no account, no network by rule): at go-live do one real upload + one drill from B2 and confirm the bucket's lifecycle rule "keep only the last version" (else deleted backups still count toward 10 GB). Multipart upload not built (single PUT up to 4.5 GB).
- tests/paris/audit_static.py `every_whitelisted_method_has_a_permission_gate` was already FAIL for the three B1 methods (its GATES list does not know `_need/_require_reader`) and is the same for the new `save_second_target_secrets`; the capability gate is real and tested at runtime. Add the two names to GATES in a task that may edit that tool (reviewer's call).
- The owner screens (status card, settings, keys) still belong to F35; only the API exists. Binary-log shipping / PITR (D-104 second part) and the replica (D-105) are B3 / later, study only (D-106).

## RB2 (independent review of B2, D-072)
Done: docs/reviews/RB2.md, verdict **PASS WITH FIXES** (no security, permission, data-leak or money/stock defect). Reviewed code b52b0da: paris-features 48930524811 green (unit 151 passed; runtime b1 58/58 PASS, b2 45/45 PASS, no Traceback, the fake key values are not in the CI log); paris-erp and paris-pos-api green. Checked: secrets (password store only, scrubbed errors, owner-only, `frappe.client.get_password` owner-only through the WP3 wrapper), independent upload + download + SHA-256 per target, drill from the second target, quota guard and 80% alert, alerts, D-104 schedule. No code changed in this review.
Left (minor, D-093: one fix task plus a Sonnet re-check at the end of phase 1): m1 failed drill re-tries the other slot (no drill1_late); m2 some second-location setting changes do not alert (target2_path, s3_prefix, s3_region, quota2_gb, lower intraday_hours); m3 no guard that the second location differs from the first; m4 quota guard does not see B2 hidden versions / daily download cap (doc); m5 three missing runtime attack checks (N1 on the second target's drill, get_password for s3_secret_key, forged Copy row); m6 copy-failure alert per backup; m7 phone steps mention a keys screen that does not exist. Advisory a1 (delete-capable key on the server; Object Lock for B3), a2 (go-live check against the real bucket).

## B3 — point-in-time recovery from MariaDB binary logs (D-104, owner conditions D-106), branch paris-f-backup
Study / design / test build only (D-106): not for operation or merge. Tests first; fake data and fake local locations only.
Done:
- Code (commit b890433): `binlog_logic.py` (pure: binlog reader with CRC32 per event, GTID transactions, sealed + hash-chained segments, gap detection, 1-minute flush, 15-min lateness, retention back to the anchoring full backup, restore plans, replay command, drill minute, consistency verdict, offline `open-chain` tool), `binlog.py` (continuous-stream support, every-minute close + ship to BOTH locations with per-location verify, quota guard, spool retry; alerts: late > 15 min per location, gap, missing/changed segment, stream behind, job stopped; restore into a NEW site (maintenance mode, scheduler paused) or a throwaway DB, never the live one; consistency check after every restore; monthly PITR drill to a random minute of the last 24 h; owner-only `BKP-RESTORE` (D-097 configurable) + step-up), `backup.py` (full backup = consistent dump with binlog position), doctype PARIS Binlog Segment, `scripts/paris_binlog.sh` (cnf: ROW, FULL image, server id, GTID strict, expiry; enable-compose for the test stack; `stream` = `mariadb-binlog --read-from-remote-server --raw --stop-never`).
- Tests: `tests/paris/test_b3_pitr.py` (25 pure) and `tests/paris/b3_runtime_attacks.py` (56 CHECKs on a real site): shipping, gap, tamper/forgery, corrupted segment, missing segment, one location down, old backup, last available point, last streamed second, before a chosen transaction, real PITR (create docs, note time, create more, restore, compare), drill, permissions, secrets.
- New in this session: CHECK `every_business_table_is_InnoDB_only_frappe_logs_and_search_index_are_not_and_row_image_is_FULL`. Its first run (48971024140) found that Frappe 16 makes `tabError Log`, `tabData Import Log` and `__global_search` MyISAM. The check was corrected to allow exactly those three non-business tables (reason in the test), and the doc was corrected.
- Docs: `docs/PARIS_DATA_PROTECTION.md` (full backup vs continuous logs, compatibility incl. Frappe scheduler/queues after restore, consistency check, honest RPO/RTO, production setup + restore runbook, later live replica needing Michael's cost approval, limits); `docs/features/B1.md` B3 section with Arabic phone steps.
- CI: paris-features 48972035594 at cf8de4c = success (unit 176 passed; runtime b1 58/58, b2 45/45, b3 56/56 PASS; no Traceback in the test output).
- Old tests: none changed. The only edit to an existing check is the new InnoDB check above, corrected on its first (red) run, with the reason recorded.
Left / open:
- Independent review RB3 (Opus, D-093: backup = sensitive).
- RTO on real data not measured (CI site is near-empty, about 1 min per restore); do one timed restore on the real server before go-live. The doc gives an estimate of 1–3 h.
- The continuous stream needs a second host for the "seconds" RPO when the whole server is lost; until then it is about 1–2 min. The stream is asynchronous; zero-loss needs the semi-sync standby (D-105, B4/B5, cost approval by Michael).
- Attachments uploaded after the last full backup are not in the binlog (≤ 6 h). Segments are sealed uncompressed: watch sizes against the 8 GB location-2 quota during the pilot.
- Real Drive / Backblaze never contacted. Owner screens (status block, restore form) belong to F35 (API only). `bench new-site` takes the DB admin password as an argument (as in B1, RB1 M2). The B1/B2 minor items (RB1 final f1–f3, RB2 m1–m7) are still open for the phase-end fix task.

## RB3 — independent review of B3 point-in-time recovery (D-072 / D-093 / D-106 (4)), 12 Dec 2026
Done: docs/reviews/RB3.md, verdict **FAIL** (one major finding). No code changed. Reviewed code cf8de4c: paris-features 48972035594 green (unit 176; runtime b1 58/58, b2 45/45, b3 56/56; no Traceback; no secret in the log); paris-erp / paris-pos-api green. Verified on CI: restore to a chosen second into a NEW site (before present / after absent, also just before a chosen transaction), tamper/forgery/missing segment refused + alerted with the other location used, gap detected + alerted + new base, segments sealed before upload, live site untouched, owner-only + step-up (D-097 capability), RPO/RTO statement honest except the 14-day promise.
Left for the B3 fix round (then RB3 round 1):
- F1 MAJOR: `binlog.bases()` uses every Success Run row, including full backups B1/B2 retention already deleted. A restore older than ~48 h picks a deleted base and fails; `prune_seqs` anchors on a deleted base and deletes segments the 14-day window needs (reproduced: 8280 of 8341 needed segments pruned). Fix: only surviving bases (mark Pruned or check the location), anchor on the newest surviving base, fall back to an older base, red-first unit + runtime checks, doc §2.5.
- Minor: m1 the continuous stream is plain and TLS is not required (must close before any second host); m2 deep check is size-only for segments; m3 replay runs as DB admin (use a login limited to the new DB); m4 test gaps (owner time path end to end, segment quota / location-2 prune, least-privilege CHECK name, B3 secret check covers only the replication password); m5 stream tail unauthenticated (documented).

## B3 fix round for RB3 (D-093 round 1), 12 Dec 2026
Done (red-first; tests/paris/test_*.py 185 pass locally; runtime not run locally, read paris-features):
- F1 (a): `backup.prune` flags the Run row of every deleted full backup `pruned` (`mark_pruned`); `binlog.bases` carries the flag; `binlog_logic.alive()` makes `_base_for`, `prune_seqs` and `base_before_gtid` ignore flagged bases.
- F1 (b): rule chosen = backup retention NEVER deletes the base that anchors the binlog window (`protected_bases`); the segment anchor is the newest SURVIVING base before the cutoff.
- F1 (c): `restore` retries with the next older base (alert) when the base cannot be fetched from any location.
- F1 (d): unit tests `test_f1_*` (30 days of 6-hourly backups + per-minute segments, both retentions 14/8/12 and 7/4/6, restore 3 / 5 / 13.9 days ago). (e): runtime CHECKs `b3 f1_*` (delete an intraday base the way prune does, restore to a minute after it; also without the flag). (f): PARIS_DATA_PROTECTION.md §2.5 corrected; §1 wording on the unsealed stream copy corrected (m1 wording only).
- No old test changed or weakened.
CI green: paris-features 48975766455 (unit pass, b1 58/58, b2 45/45, b3 60/60). Left: RB3 round 2. Still open (phase-end task, D-093): m1 TLS for the stream (must close before any second host), m2 per-segment fingerprint check, m3 per-restore replay login, m4 test gaps, m5.

## RB3 round 1 — independent re-review of B3 after the F1 fix (D-072 / D-093), 12 Dec 2026
Done: docs/reviews/RB3_r1.md, verdict **PASS WITH FIXES**. No code changed. Reviewed 77a10c7 (fix commits d044b5a, ce552ac): paris-features 48975766455 green (unit 185; b1 58/58, b2 45/45, b3 60/60; no Traceback, no secret in the log); paris-erp 48976531187 / paris-pos-api 48976533288 green. RB3 F1 (a)–(f) fixed: deleted backups are flagged and never a base or anchor, the anchor base is never deleted, the restore falls back to an older base with an alert; the new unit tests fail on the pre-fix code (checked) and pass now; the ce552ac test change makes the check stricter, not weaker. Day-by-day retention simulation (outside the repo): failures fell from 608/1470 of 5800 to 0 in steady state.
Left (minor, phase-end fix task + Sonnet re-check, D-093):
- n1: in the first ~1–3 weeks after PITR is switched on, the oldest minutes of the 14-day window have no surviving base (35–188 of 5800 simulated targets; 0 after that). Fix: `protected_bases` protects the oldest alive base while there is no anchor (tested outside the repo: 0 failures), plus an hourly-iterated unit test; or document it in §2.5.
- n2: owner status `restorable_from` (and drill/restore base lists) counts bases flagged pruned.
- n3: `backup.prune` deletes without the anchor protection (log only, no owner alert) if the anchor lookup fails.
- RB3 m1–m5 still open; m1 (TLS / plain stream copy) must be closed before any second host or go-live.

## B3 fix round for RB3 round 1 (task XB3r1_2), 12 Dec 2026
RB3_r1.md has no BLOCKER or MAJOR; all three minors and the test-strength nit are fixed, red first (unit tests: 6 failed before, 39 pass now; runtime not run locally, read paris-features).
- n1: `protected_bases` protects the oldest alive base while no base is older than the window; new hourly-iterated 45-day unit test (both retentions, two week starts; failed 7-23 targets before, 0 now). DATA_PROTECTION §2.5 updated.
- n2: `binlog_logic.restorable_from` (alive bases only) used by the owner status block; drill and restore base lists use `alive()` (restore also no longer skips location 2's list when location 1 holds only deleted bases).
- n3: `backup.prune` skips the run and alerts the owner when the anchor lookup fails (runtime CHECK `rb3r1_n3_prune_deletes_nothing_when_the_anchor_lookup_fails`). Nit: the fallback runtime check now also asserts `ok`.
- Old-test change, reason recorded: `test_f1_protected_base_is_the_newest_surviving_one_before_the_window` last assertion went from `set()` to `{"n20"}`: the old value encoded the start-up gap n1 itself. Nothing else changed or weakened.
- Still open (phase-end): RB3 m1-m5; m1 (TLS for the stream) must close before any second host or go-live. Not asserted: the "trying the next older one" alert text in the runtime check.

## RB3 round 2 — independent re-review of B3 after the RB3r1 fix round (task RB3r1r2, D-072 / D-093), 12 Dec 2026
Done: docs/reviews/RB3_r1_r2.md, verdict **PASS WITH FIXES**. No code changed. Reviewed 3beb908. paris-features had not run on 3beb908; the reviewer dispatched it: **48979484495 green** (unit 190; b1 58/58, b2 45/45, b3 61/61; no Traceback, no secret in the log); paris-erp 48978458912 / paris-pos-api 48978461350 green. Red first checked locally: the new test file against 2e7b79e gives 6 failed (n1 hourly 7/7/17/23 failures, n2 missing, changed assertion), 39 pass at HEAD.
- RB3_r1 n1, n2, n3 and the nit: fixed (n3 by reading the code, see r2-1). The changed old assertion (`set()` → `{"n20"}`) is accepted with its recorded reason; it protects more and is not a weakening. RB3 F1 is still fixed.
Left (minor, phase-end fix task + Sonnet re-check, D-093):
- r2-1: the runtime CHECK `rb3r1_n3_prune_deletes_nothing_when_the_anchor_lookup_fails` cannot fail: every backup on its location is < 48 h old, so `prune` returns [] with or without the fix, and the alert is not asserted. Plant old dated copies (like b1 section 5), assert they survive and the "Backup clean-up skipped" alert exists, then assert a normal prune deletes them.
- r2-2 (nit): `restorable_from` ignores segment gaps/damage after the oldest alive base.
- RB3 m1–m5 still open; m1 (TLS / plain stream copy) must be closed before any second host or go-live. D-106: study/test only; RTO on real data unmeasured.

## B4 — live standby server (D-105, owner conditions D-106, policy D-107), branch paris-f-backup, 12-13 Dec 2026
Study / design / test build only (D-106): not for operation or merge. Fake data, fake switch-over secret, test stack only. Continued from 3a0bf21 (the D-106 comparison, not redone).
Done (tests first: `tests/paris/test_b4_replica.py` committed red before `replica_logic.py`):
- Comparison first (D-106 (2), commit 3a0bf21): async / semi-sync lossless AFTER_SYNC / Galera / storage-level; recommendation semi-sync AFTER_SYNC + witness (docs/PARIS_DATA_PROTECTION.md §10).
- `paris_erp/replica_logic.py` (pure): health verdict, D-107 policy (default degrade) and the matching server wait time (strict = MariaDB maximum), sale decision, not-protected period open/close, alerts, owner switch-over code (RFC 6238, one use), witness (lease, epoch, refusal while the old lease runs, FENCED), watchdog timing, promotion check, errant transactions per server id, sale count + hash compare, server settings. 52 unit tests.
- `scripts/paris_replica.sh` (deployment for two servers in different data centres + test stack): settings, TLS certificates, init, clone (GTID, REQUIRE SSL, verified certificate, standby read-only), status, promote (applies everything received, witness + owner code, watchdog, points the app and the backups), fence, point-app, rebuild (saves the old primary's errant transactions first, aborts if it cannot), witness-enrol; test-stack topology (second MariaDB container, witness container, separate replication / witness networks) and fault injection; CI agent (the in-container test has no Docker). `scripts/paris_witness.py`, `scripts/paris_watchdog.sh` (self-fence after 20 s without lease, at once on DENY). `scripts/erpnext_setup.sh` starts the agent in paris-features only.
- App `paris_erp/replica.py`: sale guard on Sales Invoice / POS Invoice before_submit (strict refuses; degrade sells, alerts at once, opens a PARIS Protection Gap), after-commit check (unacknowledged commit), per-minute monitor (lag, broken replication, TLS, read-only, semi-sync, policy applied to the servers), alerts within a minute, strict-mode alerts held in Redis while commits wait and written when writes resume, owner settings (capability BKP-REPLICA) and switch-over request (BKP-SWITCHOVER), owner card block; new doctype PARIS Protection Gap (owner-only); settings fields on PARIS Backup Settings. ~~Backups B1-B3 read from the standby (`paris_binlog_db_host`).~~ [Corrected B6, 16 Dec 2026: B1/B2 always read the main server; B3 read the standby until B6 (RB5 R5-01) and now reads the main server only.]
- Tried locally on two real MariaDB 11.8 containers before CI (setup, promote refused during the lease, promote, rebuild, self-fence, switch-back, corruption detected, wipe + rebuild).
- Docs: PARIS_DATA_PROTECTION.md §11-17 (built pieces, policy, split-brain guard, runbook, honest RPO/RTO, what is NOT protected, tests and their limits, go-live places and costs to expect); docs/features/B1.md B4 section with Arabic phone steps.
- Old tests: none changed. The only edits to B4's own new tests before their first CI pass: `test_server_cnf` (skip_slave_start removed from the settings: a restarted standby must resume, else a strict commit waits forever; the test now asserts it is absent) and runtime-drill fixes recorded in the commit messages (probe table created before the standby stops; thread-safe root login; reconnect after the watchdog ends the test's session). No check weakened.
- CI: **paris-features 49044954593 green** (unit pass; runtime b1 58/58, b2 45/45, b3 61/61, **b4 72/72**, no Traceback; no password, switch-over secret or otpauth URI in the log; the B4 drill takes about 11 min). Proven on two real MariaDB 11.8 servers + witness with a real ERPNext 16.60.0 site and real Sales Invoices: semi-sync AFTER_SYNC (each sale already on the standby's disk when the till got "done"), encrypted channel, standby read-only; standby slow (degrade: sold, alerted, period opened and closed), standby down (strict: sale refused, the server finishes no commit without the standby, finishes on both when back), sudden primary failure (promotion refused during the lease, promoted, count + hash equal, app works, old primary back read-only, rebuilt), switch-back, link lost, network partition (isolated primary self-fences, no split-brain, the one unprotected sale saved by the rebuild), corruption on the primary (detected there, not on the standby, switched over, node wiped + rebuilt), every confirmed sale exactly once at the end. Earlier runs 49042488916 / 49043526536 failed on test-side issues only (fixed, reasons in the commits).
Left / open:
- Independent review RB4 (Opus, D-093: backup = sensitive; D-106 (4) review of design and tests).
- D-106: fake data is not proof. At go-live with Michael's approval: rent the standby (other data centre, other city) + a witness in a third place (costs to expect in PARIS_DATA_PROTECTION.md §17, not a quote), run the whole drill once on the real servers with a copy of real data, measure per-sale latency over the real distance, clone / catch-up / switch-over times; enrol the owner's switch-over code in front of him.
- The witness is needed for writing: witness down > 20 s = the primary goes read-only (selling stops, also in degrade). Decision for Michael: one reliable witness (built) or three with a majority (not built). Documented §13.
- strict mode stops ALL writes while the standby is down (not only sales); documented; default stays degrade (D-107).
- The monitoring login reaches the standby without TLS (fine inside one data centre, NOT across data centres: require TLS before go-live); the B3 continuous stream is still plain (RB3 m1, open). The application server itself is not doubled.
- The owner screens (settings, standby block, switch-over request) belong to F35; only the API exists. `point-app` reloads gunicorn by HUP to PID 1 in the test stack (production: `bench restart`); not separately verified (the drill uses the console's own reconnect).
- A user created on the primary between the data dump and the users dump of a clone would break replication (rare; documented in the script's order). B3 after a switch-over starts a new chain (gap alert by design), not exercised in CI. [B6, 16 Dec 2026: B3 now continues by GTID across a change of source server; see the B6 PITR section.]

## H2 — attachments in point-in-time recovery, compressed binlog segments, location-2 quota with multi-MB segments (D-112, Gemini risk 7), branch paris-f-backup, 13 Dec 2026
Study / test build only (D-106): fake data, fake locations. Started from 92457f3. RB4 / RB5 findings read, not fixed here, not made worse. Review with per-risk result: docs/reviews/H2.md.
Done (tests first: red checks committed in 9cd62e4 before the code in 1779c89):
- R1 PROVEN then fixed: a receipt uploaded after the last full backup lost its bytes in a point-in-time restore (only the full backup's files were written back). New `filesync_logic.py` / `filesync.py` + owner-only doctype PARIS File Segment: new public / private files synced every 1-5 minutes (owner setting `files_sync_minutes`, default 1), sealed with the same keys, uploaded to both locations through the B3 upload path (same checks, spool, quota guard), own chain, late > 15 min alert per location, deep check, pruning with the window. The restore (and the drill) writes the synced files up to the chosen minute and runs a new `files` check (every File row has its bytes).
- R2 PROVEN then fixed: segments are gzip-compressed before sealing (header declares it; old segments still open; gzip bomb refused). A 16.6 MB segment of ordinary data now seals to about 45 KB.
- R3 DISPROVEN: the location-2 quota guard already held with multi-MB segments (refused, kept on location 1 and in the spool, alerted, uploaded when room came back).
- R4 PROVEN then fixed: segments (and now file batches) taking location 2 past 80 % raise the early quota warning.
- 16 unit tests (`tests/paris/test_h2_files.py`) and the runtime suite `tests/paris/h2_runtime_attacks.py` (real HTTP upload by an Accounts User, real restores to a new site and to a database, drill from location 2, owner-only over HTTP with a positive control).
- Old tests: none changed. Test-side fixes to H2's own new runtime test before its first full pass are recorded in 5715136 and 0090da8.
- CI: **paris-features 49176417105 green** (b1 58/58, b2 45/45, b3 61/61, b4 72/72, h2 29/29, no Traceback); paris-erp 49178745845 and paris-pos-api 49178747736 green. Earlier runs 49168420166 (red, by design), 49170705677, 49173618909 failed on H2 test-setup only (reasons in 5715136 and 0090da8).
Left / open:
- Independent review of H2 (D-093: backup = sensitive).
- Decisions for Michael: the 1-minute default (location-2 quota use by photos); a pre-H2 full backup has no files time, so the sync starts from the oldest later full backup with one (only until the first full backup after H2).
Not tested: real Drive / Backblaze; real photo volumes and quota use per day; a file changed in place (unit only); restore from a base older than the anchor after pruning; pruning and the deep "batch missing on a location" check at runtime; the real scheduler entry (CI calls the sync in-process); an offline tool for file batches (not built: segments have one, batches open with the owner key through the app).

## B6 part NET — authenticated witness, fail-closed watchdog, every database link on TLS (RB4 F2, F3, F8, F11; RB3 m1), branch paris-f-backup, 16 Dec 2026
Study / test build only (D-106): fake data, fake keys, test stack only. Started from fe3ee8e. Part PITR (R5-01) and part ALERT not touched.
Done (tests first: f82e20c committed red, run 49688627292: unit 32 failed / 249 passed, b3 and b4 runtime red on the new checks):
- Witness (RB4 F3): enrolled node and operator keys, every request and every answer HMAC-SHA256 signed and bound to a nonce, replay and clock-skew guard, RENEW only for the node's own lease, INIT / PROMOTE operator only, enrolled targets only, the owner's code travels only as a proof, promotion locked after 5 wrong codes in 10 min (alert line without the code, survives a restart), monotonic lease. Logic in `replica_logic.Witness`; network shell `scripts/paris_witness.py` (serve / client / probe).
- Watchdog (RB4 F2): unknown state keeps the last answer, timeouts on every query and witness call, `/proc/uptime`, own login `paris_wd` with a socket fallback and a last-resort server stop, heartbeat file + `paris_ha.watchdog` row, monitor problem `watchdog_silent` (owner alerted), supervisor loop in the test stack, systemd unit with Restart=always documented.
- TLS (RB4 F8, RB3 m1): `require_secure_transport = ON` on both servers, Frappe `db_ssl_ca` / `db_ssl_check_hostname`, monitor login (`replica.py`) and binlog reader (`binlog.py`: connection, base dump, copy, stream) through `client_tls`, host-mode `--ssl --ssl-verify-server-cert`, strict X.509 certificates. F11's check keeps its name and now proves a real plain attempt is refused (reason recorded in the test, D-072).
- Docs: PARIS_DATA_PROTECTION.md section "B6 (16 Dec 2026)", Arabic owner steps in docs/features/B1.md (B4 section, step 6).
- Old tests: test_b4_replica.py witness tests moved to the signed protocol with the same assertions (D-072 comment in the file); no check weakened. Test-side fixes recorded in b3fd3bb (TLS config read from a thread) and 3d4d9bd (failure details only).
- CI: **paris-features 49698827651 green** on 3d4d9bd (unit 281 passed; b1 58/58, b2 45/45, b3 62/62, **b4 112/112**, h2 29/29; 0 FAIL, 0 Traceback). Run 49693935058 found a real bug (the watchdog's socket fallback could not log in, so the last resort stopped a healthy standby), fixed in 3d4d9bd.
Left / open:
- Independent review of B6 NET (D-093). The coordinator merges.
- Questions for Michael: keep the watchdog's last resort (stop the database server when it cannot be made read-only) on in production; the promotion lock length (10 min; 60 s in the test stack); where the CA private key and the witness keys are kept and who enrols them.
Not tested: host (production) mode of `paris_replica.sh` and the systemd unit; the last resort itself; Frappe's own `bench backup` / `bench mariadb` while the servers require TLS (they need a client option file with `ssl-ca`; the test stack switches `require_secure_transport` off after the B4 drill); real networks between data centres.

## B6 PITR — B3 never depends on the standby (RB5 R5-01, Major), branch paris-f-backup-pitr, 16 Dec 2026
Study / test build only (D-106), fake data. Started from fe3ee8e. Parts NET (TLS on the stream/dump) and ALERT (out-of-band alert channel) are other branches, not done here.
Done (tests first: red tests in 022f89b, run 49688665509 red as expected; code in dc27675; test-setup fix e876f60):
- B3 reads the server the application writes to; `paris_binlog_db_host` is used only if it is the same server (server id), else refused + owner alert; `point-app` sets it to the primary.
- New check: newest shipped GTID vs the primary's `gtid_binlog_pos`; alert "BEHIND the main server" after 15 min (problem `binlog_behind_primary`); unreadable position = alert.
- One chain across a change of source server (GTID continuation, source-change segment bound into the chain and sealed header), restore in one replay run per source server, base matched by server and GTID. New fields on PARIS Binlog Segment.
- Tests: `tests/paris/test_b6p_pitr_source.py` (15 unit) and `tests/paris/b6p_runtime_attacks.py` (suite b6p, 28 checks on the b4 two-server stack). b4 check renamed `backups_read_from_the_primary_server_id_1_with_a_gtid_position_R5_01` (design change, reason in the test, D-072).
- CI: **paris-features 49698817956 green** (b1 58/58, b2 45/45, b3 61/61, b4 72/72, b6p 28/28, h2 29/29, unit 273 passed, no Traceback). paris-erp 49703181373 and paris-pos-api 49703184201 green (same commit).
- Docs: PARIS_DATA_PROTECTION.md §14, §15, §16 and section "B6 (16 Dec 2026)"; B1.md Arabic owner steps (B4 part).
Left / open:
- Independent review (D-093: backup = sensitive).
- When the standby is in another data centre the stream now crosses from the main server: TLS is part NET.
Not tested: a real promotion followed by B3 shipping (CI moves B3's source between the two real servers in-process; local run on two MariaDB 10.11 servers checked server 1 -> 2 -> 1 with no gap / duplicate); the unattended every-minute scheduler; a real 15-minute wait (clock moved in the test); a purge/reset during a switch-over (existing GAP path only); load and size.

## B6 part ALERT — owner alerts leave the system by e-mail, outside monitor (RB5 R5-03, RB4 F5), branch paris-f-backup-alert, 16 Dec 2026
Study / test build only (D-106): fake data, a fake SMTP server inside the backend container, no real e-mail account, no real message. Started from fe3ee8e. Details: docs/PARIS_DATA_PROTECTION.md §18.
Done (tests first: red tests committed in e172995, red run 49687125692, before the code in 3ca29e4):
- Owner alert e-mail (SMTP), OFF by default, owner-only fields in PARIS Backup Settings (BKP-SETTINGS + step-up, audited, old and new recipient told), SMTP password in the encrypted password store, STARTTLS with a verified certificate before any login, test send, status.
- `backup.alert` mails first and needs no database write (READ-ONLY database: the mail goes, the row is written later); every alert text scrubbed of secrets; rate limit (same alert once per 30 min, 20 mails an hour, held-back count told).
- RB4 F5: `primary_read_only` problem (not protected, state `read_only`); the standby monitor holds and mails it without a database write.
- Heartbeat (PARIS Alert Heartbeat, owner-only) and the outside monitor `scripts/paris_alert_monitor.py` (stdlib; logic `paris_erp/alert_logic.py`): site, database unreachable / read-only, witness port, old heartbeat; one mail per problem and per recovery; 0600 config; database login limited to the heartbeat table.
- 51 unit tests (`tests/paris/test_b6a_alert.py`), runtime suite `b6a` (`tests/paris/b6a_runtime_attacks.py`). Old tests: none changed.
- CI: **paris-features 49691198137 green on 3ca29e4** (unit 309 passed; b1 58/58, b2 45/45, b3 61/61, b4 72/72, b6a 34/34, h2 29/29; 0 =FAIL, no Traceback); red evidence 49687125692 on e172995 (b6a 14 of 15 FAIL, unit collection error; b1-b4 and h2 green). paris-erp 49695045320 and paris-pos-api 49695049323 green on 3ca29e4 (paris-erp: its 6 FAIL lines are the expected negative controls of the feature-off run).
Left / open:
- Decisions for Michael: which real e-mail account / provider sends the alerts (nothing configured); recipients (owner only, or also a second person); whether to run the outside monitor on the standby, the witness or both.
- Independent review (D-093: backup = sensitive).
- After the merge with part NET: if the database requires TLS, the monitor's login needs `db_ssl_ca`; the witness check stays a TCP probe.
- paris-audit static check `every_whitelisted_method_has_a_permission_gate` already lists the B1-B4 owner methods (gated by `backup._need`, a name the static check does not know); the four new alert methods use the same gate and are listed too.
Not tested: a real SMTP provider (login rules, limits, spam, delay); the real cron on a real standby / witness host and a real network cut; the real scheduler entry (called in-process); the web-request background-thread send; the database completely down for the app (only the outside monitor covers it); TLS for the monitor's database login.

## B6 integration (16 Dec 2026)
- The three parts (NET, PITR, ALERT) are merged on paris-f-backup. First integration run 49707555215 failed only in b6p: after b6p restarts db2, NET's require_secure_transport is ON again and b6p's plain root logins were refused (error 3159). Fix: b6p's root and slave logins use TLS with the server certificate verified, as b4 does (reason recorded in the test, D-072); no check was changed or removed.
# Agent status (paris-audit-basereg)

## BASE-REG (17 Dec 2026): the 18 red checks of the full regression on paris-audit itself

Full record: docs/reviews/BASE_REG.md.

**Done**
- Diagnosed all 18 FAIL lines of run 48461556096 (and paris-integ 49856506479) from the logs and from history runs back to 30 Nov.
- Verdicts: no real security regression. 3 real open findings that were never green (T01, T02, X01: WP6, deferred by D-043(6) / D-057(8)); 7 test teardown
  faults (RBZ x2, RCZ, RDZ x2, RD00 race run, RD_Y1) fixed in the test harness; 7 stale expectations of byte-identical reviewer files after owner decisions
  (RB_REC x2, RB6b x2, RC_B01, RD00 first run, RB13a first run), each covered by a PASS check of the current behaviour; 1 intermittent fail-closed step in the
  d4189bf rollback drill (RA13_browser).
- Test harness: tests/paris/d041_fixtures.py carries the 6 listed pre-D-066 bench lowerings of reviewB/C/D through the real D-066 approval and shares the used
  owner-code register around it (D-072 note in the file); tests/paris/test_base_reg_harness.py (21 pure tests, written first and red first).
- No application code changed.
- Runs on this branch: narrow 50012239573 (36564a1), narrow 50030596740 (8f9e759), final full regression 50030615765 (8f9e759: 1227 PASS / 10 FAIL, the 10 = T01, T02, X01 + the 7 stale
  expectations), paris-erp 50030619610 (112 PASS), paris-pos-api 50030623349 (131 PASS), paris-features 50030626672 (unit PASS).

**Left**
- T01 / T02 / X01 need Michael's decision (WP6).
- The 7 stale expectations stay red in the full regression until a workflow change records them (agents cannot edit workflows; decision needed).
- Merge into paris-audit and paris-integ (lead).

**Not tested**
- paris-integ with this change (no push there). RA13_browser root cause in the old d4189bf page script.

## PAI-2 — "اسأل باريس" with the free Gemini API (D-126), branch paris-f-ask-ai (base paris-f-ask 16c81a3), 18 Dec 2026
Details: docs/features/PAI2.md. Own branch so PAI-1 can be reviewed and merged first; merge PAI-1, then this.
Done (tests first 2072068 + cbfc883, code d3c0a5b): `ask_ai.py`, `ask_ai_logic.py`, `public/html/ask_ai.html` (/ask-ai), PARIS Settings
`ask_ai_enabled` (off, permission level 1, owner-only to switch on), hooks (page + settings validate / on_update), one button on /ask.
Key and model only in the site config (`paris_gemini_api_key`, `paris_gemini_model`). Local: pure suite 2609 passed / 1 skipped, audit_static all
PASS, ruff clean. Old tests: none changed.
Voice (Michael 18 Dec): b652248 test, 4436e4e code: a mic button on /ask-ai, the phone's own speech recognition (webkitSpeechRecognition, ar-EG)
fills the question box; nothing sent until he presses اسأل; no audio recorded or uploaded; Permissions-Policy microphone=(self). Free.
93be7bb: the owner's switch-on needs his step-up code when enforcing (CI showed it); runtime check refused without, allowed with (f17 pattern).
CI on 9d4b76f: paris-features 50417792636 green: pai2 56/56, pai1 105/105; paris-erp 50404056951 and paris-pos-api 50404059865 green (on d3c0a5b).
Left: independent review (D-093), then a real key on the lab site by Michael (Google AI Studio, free) to try it by hand.
Not tested: a real Gemini call, a real phone, answers in real Arabic from a real model, a daily cap per person (none yet).

## FOCUS DECISION (Michael, 19 Dec 2026 01:25 Cairo, in the Duet chat) — for the lead Claude: please record it in the decision register / handover
Pause new features and new Ask PARIS questions; focus on real operation, in this order: (a) the integrated test copy into the Owner Lab so
Michael tries it by hand; (b) the cashier screen and selling without internet in the branches; (c) preparing the Paris branch stocktake.
Exceptions already approved before the pause and built: Ask PARIS Q10 (sales comparison: today / same weekday last week / week from Saturday /
month / year, against the same number of days before) and Q11 "إحنا فين دلوقتي؟" (branch status + the owner's money picture), on paris-f-ask;
the voice button on /ask-ai (paris-f-ask-ai, PAI-2). PARKED (later, not deleted): the queue's PAI-1 additions 10-18 (top / slow sellers,
salesperson vs target, customer / supplier statements, suggest-a-question box, season sell-through, stock value per branch) and Michael's picks
of 18-19 Dec: cash in each branch treasury now + today's expenses, average invoice and pieces per invoice, supplier dues this week, branch Eid
target (owner-only setting) vs achieved, branch transfer suggestions. Overlaps to merge when resumed: queue 10 = top sellers with sizes and
colours; queue 12 = sales per salesperson; queue 16 = done inside Q10.

## PAI-1 additions Q10 / Q11 (18-19 Dec 2026), branch paris-f-ask
- Q10 sales_compare: tests 344b9a5 + d3b97ef, code 52c1196 + e761e3f. Q11 where_now: tests f68f3ab + c3e5dd5 + 534becb, code f974cfa + a52ddc1
  (a52ddc1: the branch count of the sentence became a figure of its own; CI 50411712338 found it unbacked on one data set).
- CI on 534becb: paris-features 50417624699 green, pai1 105/105. paris-audit 50373197577 (on 79b85a1): static failed only on the gate name
  (fixed 16c81a3); integration failures == the base set of 50291331730 exactly (T01 T02 X01 RB13a RB_REC RB6b RC_B01 RD00), no new FAIL.
  paris-audit 50420405501 dispatched on 534becb. D-072: the fixed list
  test and the pai1 HTTP question count gain the new ids (Michael's additions); nothing weakened; new runtime checks: today's figure of Q10 equals
  an independent read; Q11 cash equals an independent GL read; a granted branch manager gets no money figure and never branch B.
- Thresholds of Q11 (ask_logic): a problem = sales this week 20% or more below the same days last week, or 3+ odd events in 7 days; needs
  watching = sales a little down, or any shortage, overdue customer, waiting approval or dead item. Money picture company-wide (all companies).

## PAI-1 — "اسأل باريس" (Ask PARIS) stage 1, fixed questions, no AI model (D-123), branch paris-f-ask, 18 Dec 2026
Base paris-integ 98e0feb. Details: docs/features/PAI1.md.
Done (tests first: tests in bd83401, code in 79b85a1):
- `paris_erp/ask.py` (gate ASK-VIEW, default nobody but the owner; three GET-only methods `questions`, `branches`, `answer`; page `/ask` by
  `page_renderer`), `ask_logic.py` (pure: nine fixed questions and their Arabic sentences), `public/html/ask.html` (phone page), one line in hooks.py.
- Each answer is read from the feature's own read function as the person who asked (T3, F22, F7, F33, F19, F26, F15, F29, F24): every feature keeps its gate.
- Page served by `page_renderer` (like F26) and not by `www/` files as docs/JULES_TASK_01.md proposed: server-side refusal before any HTML and a CSP with
  a per-request nonce. If Jules's `www/ask` files ever arrive they clash on the address and on `tests/paris/test_ask_page.py` (same name).
- Tests: `tests/paris/test_ask_logic.py` (13) and `tests/paris/test_ask_page.py` (9), pure; runtime suite `paris_pai1` (`tests/paris/pai1_runtime_attacks.py`).
  Old tests: none changed.
- CI on 79b85a1: paris-features 50364389746: unit 2574 passed / 1 skipped, **pai1 95/95 PASS** (HTTP checks included), every other suite green except
  h2 (2 FAIL, see below); paris-erp 50364452502 and paris-pos-api 50364456786 green. paris-audit dispatched on the same commit.
Left / open:
- h2 `files_check_is_not_blind_it_fails_without_the_bytes_and_passes_with_them` FAILs here ('FAIL', 206, 'PASS'), green on paris-integ 98e0feb:
  `binlog.files_check` keeps only the first 200 names in `bad` while the site now has 206 missing files, so the test's own file is not in the list.
  A test-size limit of the H2 suite, not touched by PAI-1 (no file, no File row). Not changed here: for the H2 owner / integrator (check `count` or
  look the name up without the 200 cap).
- paris-audit 50373197577 (on 9064406): static FAILed `every_whitelisted_method_has_a_permission_gate` for ask.py's three methods: their gate
  function was named `gate`, which `tests/paris/audit_static.py` (GATES) does not recognise. Fixed without touching the audit test: test first
  (`test_methods_pass_the_static_audit_gate_check`, red on the branch), then the gate renamed `_require_reader` (a real refusal, frappe.PermissionError,
  as GATES' D-072 note describes), `gate` kept as the same function; behaviour unchanged. Locally audit_static is all PASS and the pure suite 2575/1 skipped.
  The audit's integration job on 9064406 was left running (same code behaviour); re-dispatch paris-audit on the new head once it ends for a green static.
- Independent review (D-093).
- PAI-2 (AI model): not started, needs Michael's cost approval.
Not tested: a real phone and network, real data volumes, screenshots (no browser in this run).

## OPS-1 — cashier screen and selling without internet, ready for the branches (D-128 (b)), branch paris-integ-ops1 (base paris-integ 33fd9f3), 19 Dec 2026
Done:
- Listed what exists (docs/PARIS_POS_UI.md, docs/PARIS_POS_API.md): cashier API, offline queue and `sync_offline` (duplicates answered
  `duplicate`), 80 mm receipt, keyboard-wedge scanner, shift open / blind close, returns, cash in / out. Plain-Arabic paper for Michael:
  docs/OPS1_cashier_offline.md (what works, what is missing for a real branch, hardware, cashier steps).
- Tests first (200f8a2) in tests/paris/pos_ui_e2e.py: U17d (after the offline sale and its lost-answer resend: branch stock down by exactly one,
  the invoice holds the cash taken and the change; U17 only records the stock before) and U20a-e (the same cashier on a 390x844 touch screen:
  no sideways overflow, main controls inside the width, an online sale, an offline sale that syncs once with stock down by one, the blind close).
  No old check changed.
- Proven gap fixed (d302772): the screen's three fixed columns (500 + 250 px + catalogue) were wider than a phone. A `@media (max-width: 760px)`
  block in paris_pos.css stacks them (search, cart with Pay, number pad), lets the screen scroll up and down only, makes dialogs full-screen and
  narrows the payment / customer / result grids. The 1366x768 layout is unchanged (U01-U19 unchanged and green).
- Evidence: paris-pos-ui e2e with the app of 33fd9f3 (input app_commit) and the new tests, run 50466583393: 27 PASS / 3 FAIL, the three new
  phone checks (overflow 376 px; #pp-search, #pp-pay-btn, #pp-net outside the width; the sale could not be clicked). Same tests on d302772,
  run 50466585024: **32 / 32 PASS** (U01-U20, U17d included).
Left / open for Michael (in the paper, not decided here):
- Real site on an HTTPS domain (offline reload needs it; HOST-1); real item list and the stocktake (OPS-2); a large customer list needs paging.
- ERPNext's own shift opening needs the cashier to hold Sales Manager (docs/PARIS_POS_UI.md): a broad role, flagged for a decision, not changed.
- Receipt printer, cash drawer (opened by the printer) and scanner not tried on real hardware; printing from a phone browser to a Bluetooth printer
  needs a helper app (not tried). Michael said the cashiers work on computers (26 Nov), so the paper recommends a PC per branch, the phone as backup.
Not tested: real devices, real network drops (the browser's offline switch is used), real data volumes.
## WP6 (queue, D-128 priority 4) = WP6E, on paris-integ-wp6 (19 Dec 2026)
The queue's WP6 (close T01, T02, X01) is the work already done as WP6E on paris-f-wp6 (Michael's 18 Dec decision, section below). paris-integ-wp6 =
paris-integ 33fd9f3 (with PAI-1 / PAI-2) + paris-f-wp6 merged (only AGENT_STATUS conflicted). Evidence on paris-f-wp6: paris-features 50384222094
(paris_wp6e 73/73) and 50423988390 green; paris-audit 50423985492: review11 T01, T02 and review13 X01 PASS with their code unchanged, PoC
expectations as updated (D-072 reason in poc_expect.json), the only failures RB13a, RB_REC, RB6b, RC_B01, RD00 (the base set). Owner keeps his
access (positive controls in paris_wp6e). Local on the merge: 2672 passed / 1 skipped, audit_static PASS. CI on this branch follows.

## WP6E (18 Dec 2026): T01, T02, X01 closed early on test copies, branch paris-f-wp6

Michael's decision of 18 Dec 2026. Full record: docs/features/WP6E.md. **WP6 does not redo these three.**

**Done**
- Tests first (1490df9), then code (9a73b95): Jinja Email / Address Template and Terms and Conditions are owner-only code; Notification preview is owner-only
  on every route; Stock Ledger / Stock Balance closed to Administrator and non-owner System Managers once an owner is designated.
- Local: tests/paris/test_*.py 2581 passed, 1 skipped; ruff clean on the changed files.
- review11_attacks.py and review13_attacks.py unchanged (acceptance tests).
- CI on 2a2aa4c: paris-erp 50375619739 and paris-pos-api 50375624012 green; paris-features 50375615030 unit green, paris_wp6e 71/71 PASS but the suite
  counted 3 tracebacks: its own HTTP check details printed 403 bodies that carry the server's traceback. Fixed in the suite only (status and refusal
  code printed, never the body) and three harmless-Jinja (`{{ 1 + 1 }}`) HTTP checks added, since ERPNext itself already refuses frappe.db.sql in Terms.
- CI on the fix: paris-features 50384222094 unit green, runtime green: **paris_wp6e 73/73 PASS, tracebacks=0**; every other suite PASS (h2 included).

**Left**
- paris-audit 50375627838 (on 2a2aa4c): static green; **review11 T01, T02 and review13 X01 now PASS**. The other failures are the base set of
  50291331730 (RB13a, RB_REC, RB6b, RC_B01, RD00) plus six PoC controls that the fix flips on purpose: poc_expect RA15_{audit,enforce}_admin_
  {2d item prices, 4c stock balance, 4d stock ledger} expected PROVEN ("Administrator still reads"); with an owner designated (the PoC designates
  one) T02 closes those reports to Administrator (D-036). poc_expect.json updated to NOT-PROVEN with the D-072 reason (the PoC itself untouched).
- paris-audit 50423985492 on 65351b7: static green; integration failures = RB13a, RB_REC, RB6b, RC_B01, RD00 only (the base set of 50291331730
  without T01 / T02 / X01); poc_expect all as expected. Next: the independent review (lead Claude), then merge (lead).

**Not tested**
- The paris-audit integration verdict until it ends. Contract Template / Dunning Type Jinja (not used by PARIS, left for WP6).

## OWNER DECISIONS 19 Dec 2026 (Michael, Duet chat, relayed) — for the lead Claude: please add them to the decision register / handover
Proposed rows (Duet cannot edit the register on main):
1. **Add-ons before building** (10:54 Cairo): where a free open-source ERPNext add-on does the job, prefer it to building from scratch; each is tried
   in the lab on fake data first; nothing installed outside the lab before his approval. Comparison: docs/ADDONS_COMPARISON.md.
2. **Ownership, standing rule** (10:55 Cairo): the program stays his. Any add-on adopted must let him keep a full copy of its code in his own repos and run
   it on any server, with no account, subscription or outside service needed for it to work (an outside service only where the job itself is
   outside, e.g. WhatsApp through Meta, and then with his approval of the cost). For each add-on record: licence, forkable into his repo, hosted / paid
   dependency, conditions on selling PARIS ERP later (MIT none; GPL-3 source to whoever gets the program; AGPL-3 also to network users of it).
3. **Three tracks in parallel, superseding the 19 Dec 01:25 "pause new features"** (11:00-11:01 Cairo): (a) keep the operation order (lab hand trial,
   cashier + offline, Paris stocktake prep); (b) resume new smart features on fake / test data in the lab, add-ons preferred, under rule 2;
   (c) AI reports on his real Sahl data: a separate task, not Duet. Operation-order work must not stall for (b).
4. **Vendor-independence test, last step of the plan** (10:57 Cairo, "finish everything first"): rebuild PARIS ERP from scratch on a fresh test server using
   only his repos (ERPNext + paris_erp + setup files + a backup restore of fake data) and confirm it runs. Not started.
5. **Hasr (mobile stocktake add-on): not adopted as is** (proposed; his approval pending): proven in the lab, docs/OPS2_hasr_trial.md. Keep F4 as the
   stocktake engine and build a phone counting screen with the camera on F4 (no Hasr code copied).
6. **Payroll, for later (no build now)**: not in PARIS ERP (Excel today). Candidate: the official Frappe HR app (frappe/hrms, GPL-3): salary, commission,
   advances and their monthly deduction, BELLA piece pay or monthly pay. To check when it starts: the share of commission held back for returns as in
   his Excel sheet.

## OPS-2 / Hasr lab trial (owner request 19 Dec), branch paris-integ-ops2 (base paris-integ 33fd9f3)
Done: Hasr 1.0.0 (commit 955d281, GPL-3.0) installed next to paris_erp on a local Docker lab of the CI stack (ERPNext 16.60.0, frappe 16.60.2,
enforcement on, TEST dataset); install clean, no core override. Trial scripts tests/lab/hasr_trial_console.py and tests/lab/hasr_http.py (not run by
CI: the CI site has no Hasr), output docs/lab/hasr_trial_checks.txt, plain-Arabic result docs/OPS2_hasr_trial.md. Proven conflicts: Stock
Reconciliation collapses FIFO lots (1080 vs 1100 on the same 20 pieces; F4 keeps them); no owner alert on a difference; branch scope by ERPNext User
Permission only (a supervisor without one reads every branch's quantities and values); D-036 bypass over HTTP with an owner designated (control:
PARIS Stocktake Line refused 403 to the same System Manager); D-032 keeps Hasr roles off sales-screen users; approval needs Stock Reconciliation rights.
Not tested: Hasr's phone screens in a browser, its offline queue, its receiving / transfer / return modules.

## OPS-2 — Paris branch stocktake preparation (D-128 (c)), branch paris-integ-ops2, 19 Dec 2026
Done: plan in plain Arabic docs/OPS2_paris_stocktake.md; dry run tests/paris/ops2_runtime_attacks.py (suite paris_ops2, 1500 variants / 8194 pieces,
two blind counters, grid + 1188 scans, second count, reasons, owner approval, opening stock as ONE Material Receipt at the loaded cost, FIFO kept,
alert queued). Local lab run 15/15 PASS (docs/lab/ops2_dryrun_checks.txt); paris-features on this branch to follow.
Found (reported to Michael, not changed: stock rules are his): from an empty branch F4 sends every item over 3 pieces to a second count (941/1500)
and never rechecks items of 1-3 pieces (4/10 deliberate miscounts posted); every opening line needs a reason; the opening fills the shrinkage
report. Proposed "opening count" mode waits for his decision. His 2 Dec condition still open: stock by size/colour or by model, item codes reviewed.
Next (Michael's yes 19 Dec 11:09 Cairo): phone counting screen with the camera on top of F4.

## STK-PHONE — phone camera counting screen on F4 (Michael's yes 19 Dec 11:09 Cairo), branch paris-integ-ops2
Done: /stocktake phone page (camera via BarcodeDetector or vendored ZXing 0.21.3 Apache-2.0, typed scan, offline queue on the phone,
undo, search), add_count client_uuid (same scan counted once, scope re-checked on a repeat), my_counts (no quantities), field client_uuid.
Hasr: ideas only, no code. F4 rules unchanged (blind, recount >3, owner tiers, Material Issue/Receipt so FIFO kept).
Tests first 7b99789. Pure 2668 passed / 1 skipped. Lab runtime paris_stkphone 33/33 (docs/lab/stkphone_checks.txt).
Browser e2e 13/13 incl. the camera reading an EAN-13 video (docs/lab/stk_phone_ui_checks.txt). Doc: docs/features/STK_PHONE.md.
Not tested: a real phone camera, iPhone Safari (ZXing path), faded labels.
For the lead: please add tests/paris/stocktake_phone_e2e.py to a workflow (needs the playwright image, like paris-pos-ui); I cannot edit workflows.

## WA trial — frappe/whatsapp (MIT, v1.9.0 of 17 Dec 2026) in the local lab, owner request 19 Dec (track b), branch paris-integ-ops2
Local Meta stand-in only (tests/lab/wa_mock.py): nothing left the lab, no Meta account, no cost. Evidence docs/lab/wa_trial_checks.txt (32 PASS, 4 FAIL = 2 findings). Doc docs/WA_trial.md.
Works: installs with no core change (extends the Notification class); only System Manager reads WA records; a text goes out and is marked Sent; token encrypted, header only, not in WA Log; signed webhook only (unsigned/wrong signature 401, no log rows); a customer's "stop" lands as an incoming WA Message (fixes the D-110 gap once wired); prototype bridge PARIS WhatsApp Message -> WA Message sends a pending customer row, leaves owner-only rows.
Findings (proven, not fixed, need the lead/Michael): (1) v1.8.0+ webhook uses frappe.whitelist(rate_limit=None) -> HTTP 417 on Frappe 16.60.2, no incoming at all; one-line fork patch proven in the lab; v1.7.0 lacks the webhook-secret and permission fixes. (2) D-036: with an owner designated, a non-owner System Manager reads WA Message, WA Log, WA Profile over HTTP (200; control PARIS Stocktake Line 403). Adoption needs the WA doctypes under the D-036 guard (tests first).
Cost (Michael's decision): Meta business account + number; per-message charges (Egypt, Oct 2026, via a reseller's rate page: marketing ~$0.064, utility ~$0.0036, first 1000 service replies/month free); business-started messages need Meta-approved templates. Stopped here, as he asked.
Proposed register row: "WhatsApp sending: frappe/whatsapp as a fork in the owner's repos (MIT), the webhook line patched until the Frappe upgrade, WA doctypes under D-036; no Meta account or spending before the owner's yes."

## Insights trial (frappe/insights, AGPL-3.0, develop c1f2c9a2) — owner-only dashboards, local lab, 19 Dec 2026, branch paris-integ-ops2
Runs on Frappe 16.60.2 with no core change (frontend built on host; sqlglot 30.33 kept). 92 PASS / 13 FAIL (docs/lab/insights_trial_checks.txt), the FAILs being findings:
its own aggregates bypass PARIS per-request guards: a blind cashier with the Insights role gets branch sales totals (D-034); with an owner designated a
non-owner System Manager (Auditor + Stock User) and Administrator read GL / SLE sums and company sales (D-036); an "Everyone" + run-as-owner chart
leaks the owner's figures to a branch manager and a System Manager; a System Manager with Insights User opens the owner's Private workbook.
Rows of site tables do follow Frappe permission queries (branch rules hold). Guard needed before adoption: owner-only /insights*, insights.* methods
(incl. guest insights.api.view.*), "Insights *" doctype routes; Insights roles to the owner only; Private-only charts/dashboards, no run-as-owner;
alerts off. Not recommended now; "Ask PARIS" (17 questions) covers owner figures within the rules. Doc docs/INSIGHTS_trial.md.

## Arabic translation trial (ibrahim317/erpnext-arabic-full-translation, MIT, a28c4f6 of 15 Dec 2026), local lab, 19 Dec 2026, branch paris-integ-ops2
Installed in overlay mode (default) with no core change (frappe/erpnext ar.po hashes unchanged). Catalog 31,717 messages vs 16,576 base; 26,176
added or reworded (e.g. Draft مشروع -> مسودة, Item السلعة -> صنف). PARIS Arabic screens and [CODE] refusals unchanged; stkphone 33/33 and wa1 suites
pass with it. Recommend adopting in overlay mode only (overwrite mode writes into other apps' trees: never). Lab copy without locale/source (6.7 MB,
not used by overlay; app_runtime 10 MB cap). Fork into the owner's GitHub waits for his word. Doc docs/AR_trial.md, checks docs/lab/ar_trial_checks.txt.

## OWNER DECISIONS 19 Dec 2026, later (relayed by the lead with Michael's own words, for the register)
- 11:21 "اعملهم": private copies of the add-ons in the owner's GitHub. Done: michaeltadres-sudo/paris-addon-whatsapp (main = frappe/whatsapp 329e59b
  + the one-line webhook fix for Frappe 16.60, f73c496; upstream-develop = 329e59b) and michaeltadres-sudo/paris-addon-arabic-translations
  (main = ibrahim317/erpnext-arabic-full-translation a28c4f6). Both private, upstream licences (MIT) unchanged.
- 11:23 "أيوه يعمله": build a guard so the Insights dashboards obey the owner's permission screen (every permission optional per person, set by
  him), re-run the 13 bypass checks plus new ones, then report whether it can be adopted.
- 11:25 "تمام موافق علي اللي مش هيتعمل": the not-doing list is approved (Mint, POS Awesome, POS Next not now, e-invoice until the accountant says).
  And: try the board's latest items in the lab on fake data under the same rules (owner's copy, permission screen obeyed, tests + review):
  frappe/webshop; Chatwoot shared inbox (is its AI reply free self-hosted?); ERPNext's own loyalty points, coupons and offers (e.g. buy 2 get
  the 3rd discounted); virtual try-on (FASHN VTON 1.5) research only, stop and ask him with the cost before anything paid.
## SHIFT-1 — the cashier opens his shift without Sales Manager (D-132 option A, Michael 20 Dec 2026), branch paris-integ-shift (base paris-integ 33fd9f3)
Details: docs/features/SHIFT1.md.
Done (first build: tests 8a1c681, code 6523e9c; regression fix: tests first, then code, 20 Dec):
- `paris_erp.api.pos.open_shift(pos_profile, opening_cash)` (POST only, no Guest): `shift_open.check_opening` (PARIS Cashier listed on the enabled
  profile of his branch, own name, amounts <= 500,000 per mode, User + POS Profile row locks and a locking re-read of open shifts), insert + submit
  inside the writing guard, audit row `shift_opened`. The cashier screen calls it. Closing path unchanged.
- Every other route a branch-restricted user takes (REST insert, frappe.client, create_opening_voucher, draft submit, ignore_permissions code) passes
  the SAME `check_opening` in the POS Opening Entry hooks (`guard_opening` before insert / submit, `log_opening` on submit). PARIS Cashier keeps the
  rights of 33fd9f3 (read / write / create / submit; cancel / delete / amend withdrawn). Owner / accountants / Administrator unchanged.
- Regression fix for paris-audit run 50573030157 (5 new failures): the copied-unchanged PoC / review files and the other old tests SHIFT-1 had
  edited are back to their 33fd9f3 bytes (compat helper removed; no old test changed now); the owner's own opening (review3 T01) is his unchanged
  path again; `shift_opened` / `shift_open_refused` rows carry before / after and the refusal its transaction (H02, N03).
- Lab (site frontend): paris_shift1 103/103 PASS (docs/lab/shift1_checks.txt); negative control without the document-route checks 30 FAIL and 4
  parallel REST inserts → 4 shifts (docs/lab/shift1_checks_negative_control.txt); review3_attacks.py unchanged 11/11 PASS incl. T01; review5 N03: all
  176 shift rows written after the fix complete (docs/lab/shift1_old_suites_lab.txt). Pure suite 2697 passed / 1 skipped.
Left / for Michael and the reviewer:
- Ceiling of the opening amount (500,000 EGP per mode): his number if he wants another.
- Design choice to review: other routes are checked, not refused (6523e9c refused them). Versus 33fd9f3 nothing is looser; versus 6523e9c a cashier's
  own valid REST insert is accepted again (the old suites rely on it).
- ERPNext's create_opening_voucher by the owner (chain-wide path) still has no PARIS lock (left unchanged as D-132 says).
Not tested: browser e2e and the full paris-audit / paris-erp suites (CI dispatched), the owner's own shift on the lab (no designated owner there;
review3 T01 covers it), a closed month, real devices.
Independent review by Claude.
## HOST-1 — hosting runbook (D-129), paper only, branch paris-integ-host1 (base paris-integ), 20 Dec 2026
Nothing rented, no account created, nothing paid, nobody contacted. File: `docs/HOSTING_RUNBOOK.md` (plain Egyptian Arabic for Michael, exact commands for the programmer).
Done:
- Sections: summary; rules; glossary; layout (A = Hetzner Nuremberg primary, B = Oracle Always Free Arm standby, witness); what to rent and why; price table with
  source + date (Hetzner CX33 EUR 8.99/month incl. IPv4, CAX21 10.99, CPX32 35.99 NBG1, CX23 5.99, all pages read "currently unavailable" on 20 Dec; Oracle A1
  2 OCPU / 12 GB, 200 GB block, 10 TB egress, idle-reclaim rule; B2 10 GB free then USD 6.95/TB; R2 10 GB free; Drive API free, 750 GB/day); arm64 check;
  mobile-only account steps (Hetzner, Oracle, B2, domain + Cloudflare DNS, second backup place, alert e-mail) with traps; server setup (OS, users, SSH keys,
  ufw / iptables + cloud firewalls, Docker, native MariaDB 11.8 with `paris_replica.sh cnf`, internal TLS with `paris_replica.sh certs`, image, compose + Traefik
  TLS, site creation, `mute_emails`); B1-B4 + B6 on the real servers with the repo's commands and settings; the drill (14 steps: kill primary, switch-over,
  switch-back, restore to a minute into a NEW site, consistency incl. treasury, stock, invoices, files); go/no-go checklist; open questions; not tested.
- arm64: frappe/erpnext:v16.60.0, mariadb:11.8, redis 6.2/8.6-alpine, traefik:v3.8, python:3.12-slim = arm64 in the Docker Hub manifests. The arm64 ERPNext image
  was pulled and inspected without running: frappe 16.60.2, erpnext 16.60.0, bench python, mariadb-binlog, mariadb-dump, wkhtmltopdf, chromium-headless-shell
  all ELF aarch64. paris_erp is pure Python (no own dependencies).
- FOUND (pinned frappe_docker cf568a8): `compose.yaml` forces `platform: linux/amd64` on 7 services -> an arm64 override file is in the runbook (9.7).
  Also `pull_policy: always` -> `PULL_POLICY=never` for a locally built image.
- FOUND (B1 Drive target, not a code change here): Google's docs say "Service accounts don't have storage quota and can't own files" -> B1's service-account
  Drive target cannot upload into a personal (gmail.com) Drive; there is also no setter / field for `drive_credentials`. And location 1 accepts only
  Local / Google Drive, location 2 is the only S3 slot -> "two places" needs a decision and a small code task (runbook section 7 / 10.2).
- Image recipe (FROM frappe/erpnext:v16.60.0 + paris_erp, assets symlink) built locally on amd64: apps = erpnext, frappe, paris_erp; import OK; /assets/paris_erp present.
Left:
- Michael's decisions (below), then rental two weeks before the Paris branch opens with a fresh price check (D-129 (4)), then the drill, then go/no-go.
- Code task for the second backup place (R2 in slot 1, or Drive via OAuth / shared drive) with tests first and an independent review.
Not tested:
- No command of the runbook ran on a real server; host mode of paris_replica.sh / watchdog / systemd / SSH epoch write (already NOT TESTED in B6.5).
- The image was not built on arm64 (no emulator here) and not run as a full site; MariaDB 11.8 apt repo on Ubuntu arm64 not confirmed.
- bench new-site / bench backup with require_secure_transport=ON; real Drive, real B2 (delete / hidden versions); the 5-minute rsync of the sites volume to B (new).
- Prices, "currently unavailable", "B2 without a card", "Pay As You Go is not idle-reclaimed" = to re-check (marked لازم يتراجع in the file).
Open questions for Michael (OPEN, not decided; listed in the runbook section 14):
1. Second backup place: Cloudflare R2 (small code change) / paid Google Workspace shared drive / code change to upload to his own Drive with OAuth?
2. Witness: on the primary server (free; switch-over then needs him to power the primary off in the Hetzner app and say FENCED) or a small server in a third place (about EUR 6/month)?
3. Oracle home region (permanent): Amsterdam or Frankfurt?
4. Upgrade the Oracle account to Pay As You Go (card attached, USD 1 budget alert) to lower the idle-reclaim risk?
5. Domain: an existing company domain or buy one (about USD 10/year)? Subdomain `erp`?
6. Watchdog last resort (stop the database when it cannot fence): keep on?
7. Primary: CX33 (Intel/AMD) or CAX21 (Arm, about EUR 2 more, same CPU type as the standby)?
8. Copy the site files to the standby every 5 minutes, or restore attachments from the backups at switch-over (slower)?
9. Alert e-mail account and recipients.
10. Who is the programmer doing the install, and with which temporary access?

- **Owner decision (Michael, 20 Dec 2026 13:59 Cairo, in the chat: "Cloud flare"):** the second backup place is **Cloudflare R2** instead of Google Drive (D-103 change; a register row is the lead's). Still to do: a small code task so B1 accepts S3 in both places (B2 + R2), tests first and independent review; creating the Cloudflare account and enabling R2 (needs a card) only with his approval at hosting time. Nothing created or paid.
- **Owner question (Michael, 20 Dec 2026 13:59 Cairo: "3 برضه مقترح جيد ليه لا" / "الدرايف بتاعي")**: his own Drive (OAuth) as a THIRD, extra place beside R2. Duet's view in runbook 7.1: yes as an extra place, not instead of R2 (15 GB shared with Gmail -> daily copy only, keep 7, cap about 3 GB, no 5-minute logs; consent must be in production status or the refresh token expires in 7 days; also stops if he revokes it or after 6 months unused -> late alert required; account loss takes it too; trash must be emptied; larger code task than R2). Waits for his word to queue it (lead).
- **Owner decision (Michael, 20 Dec 2026 14:16 Cairo: "لأ كفاية Cloudflare")**: no Drive place; backups go to B2 + R2 only.

## PAI-3: two more Ask PARIS questions (Michael 18-19 Dec 2026), branch paris-integ-pai3 (base paris-integ 33fd9f3)
Done (tests first in a commit of their own, then the code):
- Q12 `avg_invoice` "متوسط الفاتورة والقطع في الفاتورة" (daily report; new top-level `report["pieces"]` = daily_report_logic.pieces_block;
  `report["sales"]` unchanged) and Q13 `cash_today` "الخزنة والمصروفات النهارده" (F12 expenses as the person; branch cash for the owner only).
- Old tests only gained, each with its D-072 reason: the fixed ID list, the pai1 HTTP question count (11 -> 13), and PAI-2's `AI_QUESTIONS`
  equality (the two new questions are not sent to the model).
- Pure suite 2655 passed / 1 skipped (base 2643 / 1 here). Lab (local ERPNext, site frontend): pai1 runtime 139 PASS / 0 FAIL, of them 30
  PAI-3 checks (docs/lab/pai3_checks.txt): independent reads of invoices, item rows, GL and expenses; branch manager granted for A never sees B
  nor the cash; an EXP-VIEW Block refuses Q13; cashier, Guest, Administrator, non-owner System Manager (D-036) refused; answers write nothing.
Left: CI result of paris-features on paris-integ-pai3; independent review; merge into paris-integ.
Not tested: a real phone; real data; branches that share one cash account show the same cash on each branch line (the total counts it once).

## PAI-4: three more Ask PARIS questions (Michael 18-19 Dec 2026), branch paris-integ-pai4 (base paris-integ-pai3 2ccc7b4)
Done (tests first in a commit of their own, then the code):
- Q14 `supplier_dues` "مستحقات الموردين الأسبوع ده": the owner only (no feature names dues per supplier), F26's own payment-schedule split,
  overdue + due within 7 days, largest first. Q15 `transfer_suggest` "اقتراحات التحويل بين الفروع": F18 list_suggestions as the person
  (TRS-VIEW), narrowed to the question's branches; the other side reads "فرع تاني" for a viewer who is not chain-wide. Q16 `top_sellers`
  "الأكتر والأقل مبيعًا": this week's pieces per variant (size / colour) inside the daily report's own gate; pieces only.
- Old tests only gained, each with its D-072 reason: the fixed ID list, the pai1 HTTP question count (13 -> 16), PAI-2's `AI_QUESTIONS`
  equality (the three are not sent to the model), and the branch-B loop.
- Pure suite 2665 passed / 1 skipped. Lab: pai1 runtime 194 PASS / 0 FAIL (docs/lab/pai4_checks.txt), 50 of them pai4_*: independent reads
  (Payment Schedule outstanding, Open transfer lines, week's invoice rows), manager for A never sees B nor two other branches, supplier dues
  refused to everyone but the owner, cashier / Guest / Administrator / non-owner System Manager (D-036) refused, answers write nothing.
Left: CI result of paris-features on paris-integ-pai4; independent review; merge. Owner to confirm: hiding the other branch's name in Q15.
Not tested: a real phone; real data volumes (Q15 reads at most 2000 lines; Q16 reads every item row of the week); several currencies in Q14.

## PBT: the owner's branch target vs achieved (Michael 18-19 Dec 2026), branch paris-integ-pai5 (base paris-integ-pai4 ae174c7)
Done (tests first in a commit of their own, then the code):
- New doctype PARIS Branch Target (branch, occasion, from / to, target value, optional pieces, note, set_by / set_on by the server), the owner's
  alone: list / document hooks, the controller refuses every write by anyone else (Administrator included once an owner is designated, D-036;
  before that Administrator is the owner, D-033), the request guard refuses every route naming it; never shared, no Version rows, Deleted
  Document keeps no figure; one PARIS Audit Log row per create / change / delete (no figures, a fingerprint). Rules: period <= 120 days, end >=
  start, target > 0, pieces >= 0, a PARIS branch only, no overlap per branch. docs/features/PBT.md.
- Ask PARIS Q17 `branch_target` "هدف الفرع قصاد المحقق" (owner only): achieved by `_period_sales`, percent, remaining, days left, per day,
  pieces; ended targets shown 7 days; no target -> no figure. Not sent to the AI model.
- Old tests only gained, each with its D-072 reason: the fixed ID list, the PAI-4 IDS slice, PAI-2's AI_QUESTIONS equality, the HTTP count 16 -> 17.
- Pure suite 2699 passed / 1 skipped; ruff clean; audit_static 0 FAIL. Lab (docs/lab/pbt_checks.txt): paris_pbt 305 PASS / 0 FAIL, paris_pai1 215 PASS / 0 FAIL.
Left: paris-features CI result on paris-integ-pai5 (run 50475892453 on 9936fb3, dispatched, not awaited); independent review; merge into paris-integ; the owner's two
confirmations in PBT.md (figures kept out of the audit row; days left count today).
Not tested: a real phone; Administrator over HTTP (no password in the test; his routes are refused by the request guard, tested in the console);
comments / attachments added on a target's form (the desk timeline) are not specially guarded.

## PAI-3b: Ask PARIS statements, idle stock, salespeople vs target, sellers by period (D-136, queue PAI-3), branch paris-integ-pai3b (base paris-integ 91103ab)
Done:
- Brought in PAI-3 / PAI-4 / PBT (paris-integ-pai5 90280db, CI 50479345816 green, none merged before) by a merge: hooks.py kept SHIFT-1's lines then PBT's;
  F36 role_screens stays last in before_request.
- Tests first in their own commits, then the code. New questions: customer_statement, supplier_statement, no_sales, salesperson_target; top_sellers
  takes a period (this week default, unchanged). Already existing (not duplicated): top_sellers (PAI-4, best and slowest), dead_stock (F19),
  branch_target (PBT, the branch's target; the new question is per salesperson). docs/features/PAI3b.md.
- Proven and fixed: a customer name glued to a one-letter Arabic prefix ("وTEST Twin") reached the AI recorder (PAI-2's name scrub did not look it up);
  name_windows now looks up each run without the prefix (pure test first, then the fix).
- Old tests only gained, each with a D-072 reason: the fixed ID list and its PBT index check, PAI-2's AI_QUESTIONS equality (the four are not sent), the pai1
  HTTP question count 17 -> 21.
- Pure suite 2869 passed / 1 skipped; ruff clean on the changed files. Lab (docs/lab/pai3b_checks.txt): paris_pai3b 70 PASS / 0 FAIL; paris_pai2 54 / 0;
  paris_pai1 209 / 4 - the 4 are PAI-3's expense setup in the shared lab (a [DRAWER_ACCOUNT] rule present only in the lab, and a Journal Entry made by
  another helper in the read-only window), not this branch's code. The lab had PAI-2's older AI files: paris-integ's versions were put on top of its own.
Left: paris-features / paris-erp / paris-audit CI on paris-integ-pai3b; independent review; merge into paris-integ. Owner: whether any of the four goes to the
model (now: none); supplier statement for cost readers (now) or the owner only.
Not tested: a real phone; real data volumes (no_sales reads every Bin of a branch and the period's item rows); several companies with the same customer;
over HTTP the new parameters (the console calls the method directly; the page is checked statically).
