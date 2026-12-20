# Independent review of Duet's 17 Dec work (Claude, integrator), before paris-lab

Reviewer: Claude (Opus 5.5). It did not build any of these items; Claude Duet built them. This review reads the diffs. It does not repeat Duet's runtime runs. The tests that decide are the full regression and paris-features on paris-integ after the merge (17 Dec).

Merged into paris-integ (integ-b):
- paris-integ-x28 (159b5ec)
- paris-integ-t23 (ab9e1b4)
- paris-integ-h2 (8c77680)
- paris-integ-filedel (a3c4b14)
- paris-f-salesteam (80bb2a7, T5)
- paris-audit-basereg (d19b7b8)

F37b and X25 were already in paris-integ from the batch merge.

## X28 / D-122: the campaign code above the cashier cap
Verdict: **PASS**.

- `DS.evaluate(..., campaign_pct)` measures the caps (the cashier's, the user's, the approver's, and the PIN path) on `DL.capped_part`, which is the line discounts only.
- The price floor is still measured on the whole plan, with the code's percent included.
- `campaign_pct` comes from the server's `campaigns` check, never from the client.
- A payload whose invoice discount differs from the code's percent, or that adds an amount, is refused with `BAD_PAYLOAD`. So the code is the only invoice discount, as D-122 requires.
- Note for Michael (business, not a defect): a cashier may still give a line discount within his own cap on top of the campaign percent. For example, a 20% code plus a 5% line discount. This is what D-122 says ("any OTHER discount keeps every F37 cap"), and the floor still stops the sale going below cost. If Michael wants "campaign code = no other discount at all", that is one more condition he would decide.
- f37b `bo_floor_refusal_shows_no_cost`:
  - The "95" was inside Frappe's random `__frappe_exc_id` (hex). It was not the item's cost.
  - Removing the id before the search does not weaken the check: the message text is still searched for 95.
  - I took this version over my diagnostic one.

## T23: two approvals of one size split at the same moment
Verdict: **PASS**.

The locking read (`for update`) on the approval row is the right fix under REPEATABLE READ. A deadlock or snapshot conflict is refused as "already approved", which fails closed.

## INT-H2: the point-in-time restore dropped the full backup's files
Verdict: **PASS, with one hardening note (low)**.

The new `files_tar_rel` / `extract_files_tar`:
- refuses absolute paths, `..`, backslashes and NUL bytes;
- writes only regular files under `<site>/<folder>/files`;
- does not follow links;
- writes through a temporary file and an atomic replace.

Note: `os.makedirs(os.path.dirname(dst))` runs BEFORE the realpath containment check. If the restored site already held a symlinked sub-folder under files/, empty folders could be created outside the files folder. No file is written there, because the check that follows skips it. Suggested: check the containment of the parent first, then create it.

The two byte-less File rows were fixed at their source (f9 and f12g fixtures). This is not hidden in the check.

## T5: salesperson locked after submit
Verdict: **PASS**.

- `PARISCustomizeForm.update_in_custom_field` puts the Custom Field that is about to be written through `access_control.guard(..., "validate")`. This closes the Customize Form route, which writes with `db_update` and runs no document event.
- `LOCKED_FIELDS` join the protected pairs.
- The merged hooks keep both overrides: Company and Customize Form.
- The positive control (an unrelated Customize Form save still works) is present.

## BASE-REG
Verdict: **PASS (test harness only, no application change)**.

- `d041_fixtures.compose` approves, through the REAL passkey approval path, only the listed end-of-suite lowerings of the byte-identical reviewer files. These are pre-D-066 files whose lowering request could never be approved.
- No attack, check or expectation is changed, and every other lowering stays an unapproved request.
- This is the same pattern as coordinator decision B.
- 10 checks remain red:
  - T01, T02 and X01 are open WP6 findings.
  - 7 are out-of-date reviewer expectations. Changing them needs a separate D-072 decision, and Duet correctly did not touch them.

## FDEL (paris-integ-filedel)
Tests and documentation only (proof checks). No behaviour change, so it is safe to merge. Its fix options are recorded for a later decision.

## RF37b: F37b back-office discount caps
Verdict: **PASS**.

- `desk_before_submit` runs on Sales Invoice before submit for every path outside the cashier API (desk, REST, import).
- Returns are skipped; returns have their own controls.
- The owner passes.
- A refusal is logged with before/after details.
- POS Invoice stays under `pos_guard`.
- The approval is marked Used under the writing guard, so it cannot be used twice.
- The client JS is a convenience only; the server decides.

## RX25: shortage booked on the sender (D-121)
Verdict: **PASS**.

- The waiver is owner-only: is_owner, then, in enforce mode with an owner designated, `_owner_himself` and step-up. No permission rule hands it over.
- Booking is refused to the sender himself (`same_user`) and needs HO-BOOK for the branch.
- The read endpoints (`payroll_deductions`, `unbooked_differences`, `difference_list`):
  - check `_not_blind`;
  - check read permission;
  - scope to the caller's branches.
- The amounts to deduct come from the GL balance that is still held, not from the handover rows. A waived or repaid shortage is not deducted twice.

## Addendum 18 Dec: H2-HARD, T29b, FDEL-FIX (Duet) reviewed by Claude before merging into paris-integ
- **H2-HARD — PASS**: each part of a member's folder is checked (a real folder, not a link, inside files/) before it is made; test with a pre-existing symlinked sub-folder.
- **T29b — PASS**: the refusal was ERPNext core (`_get_item_details` checks Item read as the saver); the T29 fixture's buyer lacked Purchase User. The fixture
  now uses the standard ERPNext buyer (D-072 reason in the test); no permission or hook was loosened, and a buyer with Purchase Manager alone is still refused
  (proven). New rule in auto_po.before_submit_purchase_order: the person who made a PARIS PO draft does not approve it (FOUR_EYES), the owner may; refused
  attempts logged. Stricter than before - flagged to Michael as an open question (D-072: the stronger option stays until he answers).
- **FDEL-FIX (D-124 A + C) — PASS, one low hardening note**: PARISFile.on_trash runs the paris_erp File guards (hooks order + REQUIRED_GUARDS) before
  Frappe's File.on_trash, so a refused delete never queues `_delete_file_on_disk`; other apps' hooks keep their place; the doc_events guards still run after
  the controller (checks only, so the second run changes nothing). Frappe's on_trash is pinned (16.60.2 source + signature) and checked on every run.
  Merged overrides: Company, Customize Form, File. Daily check (cron 06:20) only reads, writes one audit row + one Pending owner alert per day per finding.
  Restore: owner + step-up + backup reader, never over an existing path (lexists), bytes must match the File row (size / content hash), from MAC/checksum
  verified backups only, logged including refusals.
  Note (low): `_full_backup_files` uses `tarfile.extractall` after checking flat names only; a member could still be a link/device. The tar comes from a
  checksum-verified PARIS backup and the copied bytes must match the File row's hash, so no foreign bytes can be placed; still, `extractall(ex, filter="data")`
  (or skipping non-regular members) would make it robust. Suggested as a follow-up, not a merge blocker.

## Addendum 18 Dec evening: GEM-1 and FDEL-HARD (Duet) reviewed by Claude
- **GEM-1 — PASS**. Gemini's G4 was a real defect, proven by a test: Frappe 16.60.2 decides a disk delete by content_hash only, so deleting a twin row on the
  same file_url with another or no hash erased a protected file's bytes. `PARISFile._delete_file_on_disk` keeps the bytes while any other File row
  points at the path (only the thumbnail goes); the last row deletes them as Frappe does; positive control proves an unshared file still loses its bytes.
  G1 proven too (the refusal's commit also committed the caller's pending writes): refusals now use `audit_log.defer`, the only commit left is the
  scheduled job's. G2 disproven (no doubled rows). Old test changes carry D-072 reasons (they required the commit that was the defect).
- **FDEL-HARD — PASS**: `extract_flat_tar` validates every member before writing (regular, flat, unique), writes with O_EXCL|O_NOFOLLOW into a real
  folder, and refuses the whole backup otherwise; the caller skips that source.

## Addendum 19 Dec: PAI-1 ("اسأل باريس", incl. Q10 sales comparison, Q11 "إحنا فين دلوقتي؟") and PAI-2 (free Gemini, voice button) — Claude
- **PAI-2 — PASS, two notes.** Off by default; only the owner switches it on (own session + step-up when enforcing), both directions logged. Key and
  model in site config only, key in a header. Facts = PAI-1 answers built as the asking person, narrowed to his branches, then `safe_facts`: figures
  only (no sentences), per-question allow-lists, cost/margin/personal-looking values dropped; margin and the owner's money picture never sent.
  No tool; temperature 0.2; every number of the answer must be a fact number, otherwise the ready answers are shown; outage/quota/blocked -> ready
  answers; every question logged (owner sensitivity).
  Notes: (1) the person's own question is sent as typed (phones/e-mails removed); a customer name typed into the question would reach Google -
  the page should say "don't write customer names" (small follow-up). (2) Numbers written in words are not checked (documented limit).
- **PAI-1 — PASS** (Duet's runs: pai1 105/105, audit = base set). The per-question builders reuse each feature's own read as the person.

## Addendum 20 Dec: WP6, OPS-1, OPS-2, PAI-2b (Duet) — Claude
- **WP6 — PASS**: T01 (server templates with Jinja are the owner's alone to create/change/delete, stored text counts, plain-text templates stay
  ordinary), X01 (Notification preview methods owner-only on every route incl. run_doc_method spellings and /api/v2), T02 (Stock Ledger / Stock Balance
  and any report over a volume doctype closed for owner-only-figures users on run/export/prepared/attachment). Duet's audit: base set minus T01/T02/X01.
- **OPS-1 — PASS** (cashier UI e2e 32/32 incl. phone size; report for Michael). **OPS-2 — PASS** (stocktake plan + 1500-item dry run, phone-camera
  counting). **PAI-2b — PASS** (page warning; the server also removes known customer/supplier names from the question before sending).

## Addendum 20 Dec evening: SHIFT-1, EXCH-1, HOST-1 (Duet) - Claude
- **SHIFT-1 - PASS**: open_shift checks the caller is a PARIS Cashier listed on the profile, branch of the profile is his, same company, no open shift (locking reads on user+profile), opening rows valid; insert+submit only inside the writing guard; the same check runs on every other route as doc_events; owner/accounts paths unchanged.
- **EXCH-1 - PASS**: one exchange = return of old lines + new sale linked; value of the returned pieces -> the customer store-credit card; N>=R difference paid in, never money out (online+offline); N<R online only: credit default or cash under return rules (cash-paid original, window, four-eyes above the cash limit); original invoice row locked FOR UPDATE, already-returned checked across branches; offline queued and re-checked once at sync, failures become sync issues for review; offline limit per shift.
- **HOST-1 - PASS** (paper runbook, nothing rented).
