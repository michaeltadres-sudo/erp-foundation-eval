# RB3 round 2: independent re-review of B3 point-in-time recovery (D-072, D-093, D-106 (4))

- Reviewer: Claude (Opus), PARIS queue agent, task RB3r1r2. I did not build B3 or either of its fix rounds.
- Branch `paris-f-backup`. Code reviewed at **3beb908**. This is the fix round for `docs/reviews/RB3_r1.md` (n1, n2, n3 and the test-strength nit). Earlier rounds: `RB3.md` (FAIL, cf8de4c) and `RB3_r1.md` (PASS WITH FIXES, 77a10c7).
- **No code was changed in this review.** I wrote only this file and `docs/AGENT_STATUS.md`. The red-first check ran in a temporary worktree outside the repository, and that worktree was then removed.
- Decisions read on origin/main: D-088 to D-108. The ones that apply here: D-093 (severity; at most 2 re-review rounds; minor-only findings get one fix task and a Sonnet re-check at phase end), D-097 (configurable capabilities: the fix adds no permission check, and `BKP-RESTORE`/`BKP-VIEW` are unchanged), D-103/D-104 (two locations, PITR, 14-day window), D-106 (study/design/test only).

## Verdict: **PASS WITH FIXES**

- All three RB3_r1 minors (n1, n2, n3) are fixed in the code, and so is the nit.
- RB3 F1 (major) stays fixed.
- The CI run on the reviewed commit is green: unit tests, b1 58/58, b2 45/45, b3 61/61.
- No security, data-leak or correctness defect is open.

What is left is all minor, plus one nit:
- **r2-1 (minor, test strength):** the new runtime CHECK for n3 cannot fail. It would also pass on the code from before the fix. I checked the n3 fix by reading the code, and it is correct, but no test proves it yet.
- **r2-2 (nit):** an accuracy note on the owner's "restorable from" date.
- **RB3 m1–m5** are still open, as D-093 allows (phase-end task). **m1 (TLS for the stream / plain copy on the stream host) must be closed before any second host or go-live.**

## CI evidence used

| Run | Commit | Result |
|---|---|---|
| paris-features **48979484495** | **3beb908** (HEAD before this review) | **success**. Unit: `190 passed` (185 before + 5 new: 4 parametrized `test_rb3r1_n1_*` and 1 `test_rb3r1_n2_*`). Harness: `CHECK paris_features b1_runtime_attacks=PASS checks=58 failed=0`, `b2_runtime_attacks=PASS checks=45 failed=0`, `b3_runtime_attacks=PASS checks=61 failed=0` (60 before + `rb3r1_n3_prune_deletes_nothing_when_the_anchor_lookup_fails`). There were 0 `=FAIL` lines. The log has no `Traceback` other than the harness's own grep commands, and the "Server errors" step printed nothing. A search for `drill_key=`, `encryption_key=` and `BEGIN PRIVATE` finds only CHECK names, no values |
| paris-erp 48978458912, paris-pos-api 48978461350 | 3beb908 | success |

**Process note.** paris-features had **not** run on 3beb908 at all. The fix round reported its runtime result as "read paris-features", but the last paris-features run on this branch was 48975766455 at ce552ac, before the fix. I started 48979484495 myself with `gh workflow run paris-features --ref paris-f-backup`, without editing any workflow file. Every runtime claim in this review comes from that run. A fix round should not call itself done until paris-features has run on its own commit.

**Red first, checked locally.** At HEAD, `tests/paris/test_b3_pitr.py` gives 39 passed. I then ran the same test file against the code at 2e7b79e, the commit before the fix. **6 failed**:
- the 4 hourly n1 cases failed on behaviour, not on a missing function: `7 == 0`, `7 == 0`, `17 == 0`, `23 == 0`;
- the n2 test failed because `restorable_from` does not exist there;
- the changed old assertion failed with `set() == {'n20'}`.

## RB3_r1 findings: fixed?

| Item | Status | Evidence |
|---|---|---|
| n1: start-up edge, the oldest minutes have no base | **Fixed** | `binlog_logic.protected_bases`: if there is no anchor yet, it protects the **oldest alive base that has a binlog file**. This is the rule RB3_r1 tested (0/5800 failures). I checked how it interacts with the other rules. The protected oldest base is the first base to cross the cutoff, so it becomes the anchor. From then on, the normal rule protects the newest alive base before the cutoff. `prune_seqs` still deletes nothing while there is no anchor. The extra space used is at most one full backup per location, and on location 2 uploads still go through `quota_allows`. New test: `test_rb3r1_n1_every_minute_of_the_window_has_a_base_from_day_one_hourly_retention`. It runs the hourly real-order retention for 45 days, with both retentions (14/8/12 and 7/4/6) and two week starts. It is red on the old code (7–23 failures) and green now. §2.5 of the doc now describes the start-up rule |
| n1: old assertion changed | **Accepted, not a weakening** | `test_f1_protected_base_is_the_newest_surviving_one_before_the_window`: `set()` → `{"n20"}`. The old value expected "nothing protected", which is exactly the n1 gap. The new value protects more. The reason is recorded in the test comment and in AGENT_STATUS (D-072) |
| n2: "restorable from" counts deleted bases | **Fixed** | `BL.restorable_from` takes the oldest **alive** base, and `status_block` uses it. `run_pitr_drill` uses `BL.alive(bases(slot))`. `restore` uses `BL.alive(bases(slot)) or BL.alive(bases(3 - slot))`, so if location 1 lists only deleted bases, it now falls through to location 2's list. `bases()` returns only rows with a binlog file, so a backup taken before PITR was switched on is never counted. Unit test `test_rb3r1_n2_restorable_from_ignores_deleted_bases` is red on the old code and green now. See r2-2 for a remaining accuracy note |
| n3: prune deletes without protection if the anchor lookup fails | **Fixed in code; the runtime test cannot fail (r2-1)** | `backup.prune`: on any exception it writes `frappe.log_error` (title only plus the message, cut to 300 characters) and sends `alert("Backup clean-up skipped", …, dedupe="prune-anchor-<slot>")`. Then it **returns `[]` before any delete or `mark_pruned`**. The alert text holds no exception text and no secret. When PITR is off, `protected_bases` returns an empty set and raises nothing, so ordinary B1/B2 pruning gets no false alert. b1 `retention_pruned_the_old_ones_…` and the b2 prune checks are still green |
| nit: the fallback check did not assert `ok` | **Fixed** | `f1_restore_falls_back_…` now also asserts `res.get("ok")`, and it passes. The "trying the next older one" alert is still not asserted, and AGENT_STATUS says so openly |

## RB3 findings: fixed?

| RB3 item | Status |
|---|---|
| F1 (a)–(f) (major) | **Still fixed.** All four `f1_*` runtime CHECKs PASS on 3beb908, and the `test_f1_*` unit tests pass. The n1/n2 changes only add protection or filtering on top of F1 |
| m1: the stream is plain text / no TLS | Open (allowed by D-093: phase-end task). `scripts/paris_binlog.sh` has not changed since RB3. **It must be closed before any second host or go-live** |
| m2: segments checked by size only between restores | Open (allowed) |
| m3: replay runs as the DB admin | Open (allowed) |
| m4 (a)–(d): test gaps | Open (allowed) |
| m5: stream tail not authenticated | Open (documented as an owner choice) |
| Advisory (transaction cut at T, RTO unmeasured, attachments ≤ 6 h) | Documented in §2.5, §4 and §6 of `PARIS_DATA_PROTECTION.md` |

## What was verified, point by point (round 2, on 3beb908 / run 48979484495)

| Question | Result | Evidence |
|---|---|---|
| Does a PITR restore land at the chosen minute? | Yes, to the second, including when a newer base has been deleted or cannot be fetched | `PITR_documents_created_before_the_time_exist`, `PITR_documents_created_after_the_time_do_not_exist`, `monthly_pitr_drill_passes_on_the_real_site`, `f1_restore_after_a_deleted_base_…_gives_the_right_documents`, `f1_restore_falls_back_…` all PASS. The 45-day hourly simulation in the unit tests now has 0 failures from day 16. m4(a) (the owner's shop-time path end to end) is still open |
| Are gaps and tampering detected and alerted? | Yes | `gap_detected_when_the_server_purged_an_unshipped_file_alert_and_new_backup`, `restore_after_a_gap_uses_the_new_base`, `chain_restarts_at_the_new_base_and_the_restart_is_reported`, `forged_and_corrupted_on_both_locations_restore_is_refused_and_says_how_far_it_can_go` PASS |
| Are binlogs encrypted before they leave the server? | Shipped segments: yes. The continuous stream: no (m1, open) | `segments_on_the_location_are_sealed_no_document_text_in_clear`, `owner_key_opens_a_segment_and_it_is_a_valid_binlog` PASS |
| Does the key never appear in logs? | Yes. No path was found and nothing is in the CI log. Coverage is still partial (m4(d)) | `the_replication_login_password_is_in_no_row_log_alert_or_message`, b1 `backup_never_contains_the_owner_private_key_or_the_drill_key` PASS. The new n3 alert and log hold no secret |
| Does a restore never overwrite the live site? | Yes | `restore_to_a_time_goes_into_a_NEW_site_never_the_live_one`, `live_site_untouched_by_the_restore`, `never_over_the_live_site_or_database`, `new_site_has_its_scheduler_paused_web_logins_closed_and_the_backed_up_encryption_key` PASS. The fix round did not touch the site-creation path |
| Are retention and quota correct? | Retention: yes, now also during start-up (n1). Quota: unchanged (m4(b) open) | `retention_prunes_only_before_the_anchoring_full_backup` PASS, the n1 hourly unit test passes, and b2's quota checks are green |
| Are the B1/B2 checks still green? | Yes | b1 58/58 and b2 45/45 in 48979484495 |
| Is the RPO/RTO statement honest? | Yes | §4 is unchanged: seconds only with a second host, about 1–2 min with shipping only, RTO an estimate of 1–3 h, "RTO on real data not yet measured" is listed as open. §2.5 "every minute of the last 14 days can be restored" now holds from day one (n1), and the doc names the start-up rule and the skipped clean-up on a failed anchor lookup |
| D-097 | OK | No new permission check. Restore and view still go through `B._need` (`BKP-RESTORE`/`BKP-VIEW`) plus step-up |

## New findings (D-093 severity)

### r2-1: MINOR (test strength): the n3 runtime CHECK passes on the old code too

`rb3r1_n3_prune_deletes_nothing_when_the_anchor_lookup_fails` makes `protected_bases` raise, then asserts that `B.prune(tg13[1], 1) == []`. The problem is the test's starting state. Its location 1 is a fresh folder (`target_path=a`, section 1), and every backup in that folder was made minutes earlier in the same run. `to_prune_intraday` keeps every backup of the last 48 h, so `prune` returns `[]` whether or not the fix is there. On 2e7b79e, where the code catches the exception and prunes without protection, this CHECK would also PASS. It does not assert that the owner alert was raised either. The code fix is correct (I read it), so this is a gap in the proof, not a defect. No security or correctness defect is open, so under D-093 it is minor.

**Fix (phase-end task).** Do what b1 section 5 does. Copy a backup on location 1 under 2–4 old dated names (for example `…20260101-020000`), make the anchor lookup raise, and assert:
- `prune` returns `[]`;
- the old copies are all still on the location, and none of them is flagged `pruned`;
- an Alert row "Backup clean-up skipped" exists (or a queued WhatsApp message).

Then restore the lookup and assert that the same `prune` does delete them. That shows the check can tell the two cases apart. Alternatively, add a pure unit test with `prune`'s dependencies mocked.

### r2-2: NIT: "restorable from" does not look at the segments

`BL.restorable_from` returns the oldest alive base. It does not check that every segment from that base onwards is still `Shipped` on that location. After a damaged or missing segment, or a gap, the owner card can show an earlier date than a minute-level restore could actually reach. `chain_problems` is shown on the same card, and a restore says exactly how far it can go, so nothing is hidden. It is only imprecise. Optional: limit it to the oldest alive base with an unbroken shipped chain on that location.

## What is left

- r2-1 (minor) and r2-2 (nit), together with RB3 m1–m5, go to the B3 phase-end fix task with a Sonnet re-check (D-093). This was the last re-review round D-093 allows for a FAIL. None of the remaining items blocks.
- **m1 (TLS for the continuous stream, and the plain copy on the stream host) must be closed before any second host or go-live.**
- D-106 still applies: this is approval for study, design and testing only. Fake data in CI is not proof of production readiness. RTO on real data is still unmeasured.
