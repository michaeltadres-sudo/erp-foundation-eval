# RB3 round 1: independent re-review of B3 point-in-time recovery (D-072, D-093, D-106 (4))

- Reviewer: Claude (Opus), PARIS queue agent, task RB3r1. Did not build B3 or its fix round.
- Branch `paris-f-backup`. Code reviewed at **77a10c7**. The fix round is d044b5a (code, tests, doc) and ce552ac (runtime test fix); 77a10c7 changes only `docs/AGENT_STATUS.md`. The first review, `docs/reviews/RB3.md`, reviewed cf8de4c.
- **No code was changed in this review.** Only this file and `docs/AGENT_STATUS.md` were written. The simulation scripts named below were kept outside the repository.
- Decisions read on origin/main: D-088 to D-108. The ones that apply here: D-093 (severity, max 2 rounds), D-097 (configurable capabilities; unchanged by the fix), D-103/D-104 (two locations, PITR, 14-day window), D-106 (study/test only, independent review).

## Verdict: **PASS WITH FIXES**

**RB3 F1 (major) is fixed.** A full backup that retention deleted is no longer used as a restore base or as the binlog anchor. The base that anchors the window is never deleted. If a base cannot be fetched, the restore falls back to the next older base, and the owner gets an alert. The new unit tests failed on the old code and pass on the new code. The 4 new runtime CHECKs pass on CI, and b1, b2 and the old b3 checks are all still green. No old check was weakened.

There is one remaining edge case, **n1**. I found it with a day-by-day simulation that uses the real retention functions. For roughly the **first 1–3 weeks after PITR is switched on**, some minutes at the far (oldest) end of the 14-day window still cannot be restored. After that period there are 0 failures. No data is lost, because every one of those minutes is inside the newer full backups. Only the ability to restore to that exact old minute is missing. So under D-093 this is **minor**. It still makes the doc sentence "every minute of the last 14 days can be restored" untrue during that start-up period, so it must be fixed or documented (see n1). n2 and n3 are also minor. The RB3 minor items m1–m5 are still open, as allowed (phase-end task, D-093). m1 must still be closed before any second host is used.

## CI evidence used

| Run | Commit | Result |
|---|---|---|
| paris-features **48975766455** | ce552ac (code identical to HEAD 77a10c7; only the status file differs) | success. Unit: `185 passed` (176 before + 9 new `test_f1_*`). Harness lines: `CHECK paris_features b1_runtime_attacks=PASS checks=58 failed=0`, `b2_runtime_attacks=PASS checks=45 failed=0`, `b3_runtime_attacks=PASS checks=60 failed=0` (56 before + 4 new `f1_*`) |
| paris-features 48974734952 | d044b5a | failure: `f1_restore_falls_back_to_the_next_older_base_when_one_cannot_be_fetched=FAIL` (and `script_finished`). Cause: the test deleted the base only from location 1, so the restore correctly took it from location 2. ce552ac deletes it from location 2 too. I checked this change: it makes the check **stricter**, because the fallback path is now really exercised. The reason is recorded in the commit message and in a comment in the test. It is not a weakening |
| paris-erp 48976531187, paris-pos-api 48976533288 | 77a10c7 | success |

I searched the green log. There is no `Traceback` in the test output (the only hits are the harness's own grep commands). There is no `drill_key`, `encryption_key`, DB or S3 password value anywhere outside CHECK names.

Locally, `tests/paris/test_b3_pitr.py` gives 34 passed. **Red first, checked:** I ran the same test file against `binlog_logic.py`/`backup_logic.py` from 24d9cbe (the code before the fix), and all 9 new tests fail. `test_f1_gtid_restore_skips_a_deleted_base` fails on behaviour (`'b' == 'a'`), not only because a function is missing.

## RB3 findings: fixed?

| RB3 item | Status | Evidence |
|---|---|---|
| F1 (a) only bases that still exist | **Fixed** | `backup.prune` calls `mark_pruned(n, slot)` for every deleted backup (Backup rows for slot 1, Copy rows for slot 2). The row stays `Success` as history, and `detail.pruned=1` is set. `binlog.bases` carries the flag. `binlog_logic.alive()` filters it out in `_base_for`, `anchor_base`/`prune_seqs` and `base_before_gtid`. Runtime: `f1_a_deleted_backup_is_flagged_and_no_longer_a_base=PASS` |
| F1 (b) anchor on a surviving base and never delete it | **Fixed in steady state; start-up edge n1** | `anchor_base` = the newest alive base at or before now − keep_days. `backup.prune` removes `protected_bases(slot)` from its delete list. Unit: `test_f1_protected_base_is_the_newest_surviving_one_before_the_window` |
| F1 (c) fall back to an older base | **Fixed** | `restore` catches the `_base_parts` failure, alerts the owner (`Restore: the full backup … could not be used …; trying the next older one`), and calls itself again with that base excluded. Each retry excludes one more base, so it always ends. It never falls back for a restore to a GTID, which is correct, because "just before transaction X" must not silently change its base. The temp folder of each attempt is removed by `finally`. The site is created only after the base is opened, so a failed attempt leaves no site. Runtime: `f1_restore_falls_back_to_the_next_older_base_when_one_cannot_be_fetched=PASS` (base deleted from both locations, flag removed). A tampered base takes the same path: alert per location, then the older base |
| F1 (d) red-first unit test with both retentions | **Fixed** | `test_f1_restore_after_both_retentions_uses_a_base_that_still_exists` with 14/8/12 and 7/4/6 × restore to 3, 5 and 13.9 days ago, plus `test_f1_a_deleted_base_is_never_chosen` and `test_f1_gtid_restore_skips_a_deleted_base`. Limit: the retention is applied **once**, at day 30. The real job runs every hour, which is why the test cannot see n1 |
| F1 (e) runtime CHECK | **Fixed** | Section 13b: two backups; base n4 is deleted the way `prune` does it and flagged. A restore to a second between n4 and n5 uses an older surviving base, P0 is present, P1 is absent, and `ok` is true. Then the same with no flag (only the fetch fails) |
| F1 (f) doc §2.5 | **Fixed, but n1 makes one sentence untrue for the first weeks** | §2.5 now describes the pruned flag, the protected anchor and the fallback, plus the advisory sentence about a transaction cut at T. §1 now says the stream copy is not sealed |
| m1 stream is plain text / no TLS | Open (allowed: phase-end task). Only the doc wording was fixed | `scripts/paris_binlog.sh` is unchanged. **Must be closed before any second host is used** |
| m2 segments checked by size only between restores | Open (allowed) | |
| m3 replay runs as DB admin | Open (allowed) | |
| m4 test gaps (a)–(d) | Open (allowed) | |
| m5 stream tail not authenticated | Open (documented, owner choice) | |

### Retention simulation (pure functions from the branch, no site)

Setup: a full backup every 6 h and 1 segment per minute for 45 days. Every simulated **hour**, the steps run in the real order: `protected_bases` → `to_prune_intraday` (48 h intraday) minus the protected base → `mark` pruned → `prune_seqs`. From day 16, once a day, there are 200 random restore targets in the last 14 days. A target passes if an alive base exists at or before it and no segment from that base to the target has been deleted.

| Code | Week starts | 14/8/12 failures | 7/4/6 failures |
|---|---|---|---|
| before the fix (24d9cbe) | Thursday | 608 / 5800 | 1470 / 5800 |
| **HEAD** | Thursday | **35 / 5800 (days 16–17 only)** | **31 / 5800 (days 16–17 only)** |
| **HEAD** | Monday | **107 / 5800** | **188 / 5800** |
| HEAD + the rule suggested in n1 | both | 0 / 5800 | 0 / 5800 |

Every failure on HEAD is of the same kind: **no surviving base at or before the target**. Segments that a surviving base needs are never deleted on HEAD. From the first weekly base that crosses the cutoff onwards, there are 0 failures on every day up to day 45.

## What was verified, point by point (round 1)

| Question | Result | Evidence |
|---|---|---|
| Does a PITR restore land at the chosen minute? | Yes, to the second, and now also when a newer base has been deleted | Unchanged and green: `PITR_documents_created_before_the_time_exist`, `…after_the_time_do_not_exist`, the restore just before a chosen transaction, `monthly_pitr_drill_passes_on_the_real_site`. New: `f1_restore_after_a_deleted_base_…_gives_the_right_documents` (P0 present, P1 absent). m4(a) is still open (the owner's shop-time path is not compared end to end) |
| Are gaps and tampering detected and alerted? | Yes | Green: `gap_detected_when_the_server_purged_an_unshipped_file_alert_and_new_backup`, `restore_after_a_gap_uses_the_new_base`, `forged_and_corrupted_on_both_locations_restore_is_refused_and_says_how_far_it_can_go`, the bit flip on location 1 → location 2 plus a DAMAGED alert. New: a base that cannot be fetched or is damaged gives a per-location alert plus a "trying the next older one" alert. Note: the gap code in `ship()` still looks at all bases, including flagged ones. That is harmless, because it uses the newest base whose file is still on the server, and retention never deletes the newest or any backup from the last 48 h |
| Are binlogs encrypted before they leave the server? | Shipped segments: yes. The continuous stream: no (m1, still open) | `segments_on_the_location_are_sealed_no_document_text_in_clear=PASS`, `owner_key_opens_a_segment_and_it_is_a_valid_binlog=PASS` |
| Does the key never appear in logs? | Yes (no path found, nothing in the CI log). Coverage is still partial (m4(d)) | `the_replication_login_password_is_in_no_row_log_alert_or_message=PASS`. The new alert text uses `safe()` |
| Does a restore never overwrite the live site? | Yes | `restore_to_a_time_goes_into_a_NEW_site_never_the_live_one`, `live_site_untouched_by_the_restore`, `never_over_the_live_site_or_database`, `new_site_has_its_scheduler_paused_…` all PASS. The retry uses the same `Runner` before `create()`, so it never makes a second site. m3 is still open (hardening) |
| Are retention and quota correct? | Retention: yes in steady state, start-up edge n1. Quota: unchanged (m4(b) still open) | Simulation above. The protected anchor keeps at most one extra full backup per location. On location 2, uploads still go through `quota_allows`, so the extra backup cannot push the bucket past its quota |
| Are the B1/B2 checks still green? | Yes | b1 58/58 and b2 45/45 in 48975766455. `success_rows` gained a `name` field (it is only added). B1/B2 callers read the fields by key and are not affected |
| Is the RPO/RTO statement honest? | Yes, except n1 | §4 (RPO/RTO) is unchanged and still honest. §2.5 "every minute of the last 14 days can be restored" does not hold in the first 1–3 weeks (n1). The owner status card "restorable from" date counts deleted bases (n2) |
| D-097 | Unchanged, OK | `BKP-RESTORE`/`BKP-VIEW` still go through `B._need` plus step-up. No new permission was added |

## New findings (D-093 severity)

### n1: MINOR: start-up edge, the window's oldest minutes have no base until a surviving base crosses the cutoff

**Where.** `binlog_logic.anchor_base`/`protected_bases` protect a base only once it is **before** now − 14 d. In the first weeks after PITR is switched on, no surviving base is that old yet. Meanwhile the daily rule (`keep_daily` = 14 on location 1, 7 on location 2) deletes each day's last backup at about the moment it would become the anchor. Nothing is protected, so the oldest part of the window has no base. On location 1 that is up to about 1–2 days; on location 2 it can be several days. This lasts until the first **weekly** survivor crosses the cutoff, which is up to about 3 weeks after switch-on, depending on the weekday.

**Effect.** A restore to such a minute fails with "no full backup" (`PlanError`). No data is lost: the segments are not deleted while there is no anchor, and newer full backups hold all that data. But the doc promise is untrue in that period, and the unit test cannot see it, because it prunes only once, at day 30.

**Fix (tests first).**
- (a) In `protected_bases`, if there is no anchor yet, protect the **oldest alive base** (with a binlog file). The rule I tested outside the repo is: `anchor or oldest alive`. It gives 0 / 5800 failures in both retentions and with both week starts.
- (b) Add an hourly-iterated red-first unit test like the simulation above (45 days, both retentions, Thursday and Monday week starts).
- (c) Alternatively, document the start-up period in §2.5.

### n2: MINOR: the owner status "restorable from" counts deleted bases

`binlog.status_block()` reports `restorable_from = bases(slot)[0]["at"]`. That list includes bases flagged `pruned`, so the owner sees an earlier date than can really be restored. This was already wrong before F1; now that the flag exists it is easy to fix. Fix: use the oldest alive base whose segments are all still `Shipped` on that location, and add a unit test. The same filter is good hygiene in `run_pitr_drill` (`bs[0]["at"]`, harmless there because the drill stays inside 24 h) and in `restore` (`bases(slot) or bases(3 - slot)`: if location 1 lists only flagged bases, it does not switch to location 2's list).

### n3: MINOR: if the anchor lookup fails, `backup.prune` deletes without protection and only writes an error log

In `backup.prune`, any exception from `binlog.protected_bases` gives `keep_names = set()`, and pruning goes ahead. `frappe.log_error` is written, but the owner gets no alert. If the anchor is deleted that way, `prune_seqs` re-anchors on an older surviving base, and the window edge comes back only when the next weekly base crosses the cutoff. Fix: when PITR is on and the lookup fails, skip that prune run and send an owner alert (`B.alert`). Pruning can safely wait an hour.

### Test-strength note (nit, no change required)

The second runtime check (`f1_restore_falls_back_…`) does not assert `res.get("ok")` or that the "trying the next older one" alert was raised. The first `f1_*` check asserts `ok`. Adding both assertions would make the check stronger.

## What is left

- n1, n2, n3 (minor) plus RB3 m1–m5 go to the B3 phase-end fix task with a Sonnet re-check (D-093). **m1 (TLS for the stream, plain copy on the stream host) must be closed before any second host or go-live.** n1 should be closed, or documented, before the 14-day promise is shown to the owner.
- D-106 still applies: this is study/design/test approval only. Fake data in CI is not proof of production readiness. RTO on real data is still unmeasured.
