# RB3: independent review of B3 point-in-time recovery (D-072, D-093, D-106 (4))

- Reviewer: Claude (Opus), PARIS queue agent, task RB3. Did not build B3 (no one reviews their own work).
- Branch `paris-f-backup`. Code reviewed at **cf8de4c** (B3 commits b890433, d09bb76, cf8de4c; 6c62715 changes only the status file).
- **No code was changed in this review.** Only this file and `docs/AGENT_STATUS.md` were written.
- Decisions read on origin/main: D-088 to D-108. The ones that apply here: D-093 (severity), D-097 (configurable capabilities), D-103/D-104 (two locations, PITR), D-106 (study/test only, mandatory tests, independent review).

## Verdict: **FAIL**

There is one **major** finding (F1). For any time older than about 48 hours, the restore picks a full backup that B1/B2 retention has already deleted. The binlog retention also deletes segments that the promised 14-day window still needs. Within the window that the documents promise ("every minute of the last 14 days can be restored"), most minutes older than 2 days cannot be restored. Some of the data they need is deleted for good by the pruning job.

This is not a minor finding, so D-093 does not allow PASS WITH FIXES. Backup is a sensitive feature (D-093 (2)). Everything else is sound. CI is green (b1 58/58, b2 45/45, b3 56/56, unit 176). The CI checks really prove second-accurate PITR, tamper refusal and alerting, sealed shipping, and no restore over the live site. The remaining findings are minor.

## CI evidence used

| Run | Commit | Result |
|---|---|---|
| paris-features **48972035594** | cf8de4c | success: unit pass (176), `b1_runtime_attacks` 58/58, `b2_runtime_attacks` 45/45, `b3_runtime_attacks` 56/56. The harness line `CHECK paris_features b3_runtime_attacks=PASS checks=56 failed=0 tracebacks=0 exit=0` and the same for b1/b2 |
| paris-features 48971024140 | d09bb76 | failure: the InnoDB check's first run found 3 Frappe MyISAM tables. The check was corrected with the reason recorded in the test (allow-list of exactly those 3 non-business tables). I checked this is not a weakening: any business table or other table that is not InnoDB still fails |
| paris-erp 48972940323, paris-pos-api 48972942080 | cf8de4c | success |

I searched the CI log: no `Traceback` in the test output, and no password, `drill_key` or `encryption_key` value in it. The only hits are CHECK names.

## What was verified, point by point

| Question | Result | Evidence |
|---|---|---|
| Does a PITR restore land at the chosen moment? | **Yes, to the second, at the `restore()` level.** | Runtime: docs A at T−2.2 s, T, docs B at T+2.2 s, BAD at T+3.3 s. Restore to T into a new site: A present, B/BAD/C/E absent (`PITR_documents_created_before/after...`). Restore to just before the BAD GTID: B present, BAD absent. The monthly drill at T with a 1-second band PASSes. `replay_argv` sets `TZ=UTC`. `--stop-datetime` stops at the first event at or after T. Shop time to UTC is unit-tested (`test_local_time_to_utc`). Gap: m4(a). **But only within about 48 h; see F1** |
| Are gaps detected and alerted? | Yes | `files_to_ship` reports a purged or reset file. Runtime `gap_detected_when_the_server_purged_an_unshipped_file_alert_and_new_backup` (real `PURGE BINARY LOGS`): a WhatsApp alert, a new full backup enqueued, the chain restart reported, and a restore after the gap uses the new base. Missing seq, changed records and non-following files are reported by `chain_problems` (unit) |
| Is tampering detected and alerted? | Yes at restore and drill time. Only size is checked in between (m2) | Before replay, each segment must pass, in order: the recorded SHA-256 of the sealed file, the MAC, the sealed context against the owner-only record (seq, file, prev, chain, plain SHA), the plain SHA-256, and the CRC32 of every event. Runtime: a bit flip on location 1 makes the restore use location 2 and raises a DAMAGED alert. A forged seal on location 1 plus a flip on location 2 makes the restore refuse and say how far it can go. The owner can accept the last good point. A missing file is caught by the deep check, gets status `Missing` and an alert |
| Are binlogs encrypted before they leave the server? | **Yes for the shipped segments. No for the continuous stream (m1)** | `_fetch` reads into a 0700 temp folder. `_seal_and_record` seals the segment (owner key + drill key) before any upload. Only the sealed file goes to the spool and the locations. Runtime `segments_on_the_location_are_sealed_no_document_text_in_clear` (marker text absent, PARISBK magic in every object). The stream (`scripts/paris_binlog.sh stream`) copies **plain** binlogs to "the standby / backup host". TLS is not required, and the copy is stored there in plain text for 48 h |
| Does the key never appear in logs? | Yes (no path found). Test coverage is partial (m4(d)) | The drill key is read from the password store and used only in memory. The replication login is only in 0600 defaults files inside 0700 temp folders, which are removed (`no_defaults_file_left_behind...`). Errors pass through `safe()`, which scrubs the DB passwords and the S3 keys. Runtime `the_replication_login_password_is_in_no_row_log_alert_or_message`. Already known (RB1 M2): `bench new-site` / `drop-site` take the DB admin password as an argument |
| Does a restore never overwrite the live site? | Yes | `Runner` refuses the live site name and any existing site folder. It refuses the live DB name after `new-site`. `replay_argv` refuses src == dst. The replay prefix is `sql_log_bin=0`. Runtime: `restore_to_a_time_goes_into_a_NEW_site_never_the_live_one`, `live_site_untouched_by_the_restore`, `never_over_the_live_site_or_database`. The new site gets scheduler paused, maintenance mode on and the backed-up encryption_key. Hardening: m3 |
| Are retention and quota correct? | **Retention: NO (F1).** Quota: yes in the code, not runtime-tested for segments (m4(b)) | Segments go through `quota_allows` on location 2. `quota_report` counts every object (segments included). The 80% alert comes from B2 |
| Are the B1/B2 checks still green? | Yes | b1 58/58 and b2 45/45 in 48972035594. The B1 RB1-final and B2 RB2 minor items stay open as recorded (phase-end fix task) |
| Is the RPO/RTO statement honest? | Mostly. One false promise (F1) | `docs/PARIS_DATA_PROTECTION.md` §4 states: the stream is asynchronous (a confirmed sale can be lost in the last second); without a second host it does not cover losing the server; shipping only gives 1–2 min, up to 15 min before the alert if shipping fails, worst case ≤ 6 h; the CI RTO (about 1 min) is not valid; real RTO estimate 1–3 h, unmeasured. That is honest. **False**: §2.5 "every minute of the window can be restored" (F1). §1 "each piece is protected the same way" does not hold for the stream copy (m1) |
| D-097 | OK | `BKP-RESTORE` / `BKP-VIEW` go through `B._need` (configurable per person), plus the owner-reader rule and step-up. Runtime: SM, cashier and guest are refused. The owner is refused without step-up and allowed with it. The request is an audit row and an alert |

## Findings (D-093 severity)

### F1: MAJOR (blocks the verdict): restore and binlog retention use full backups that retention has already deleted

**Where.** `binlog.bases(slot)` builds the list of restore bases from `B.success_rows(slot)`, which means every Backup/Copy Run row with status Success. B1/B2 `backup.prune()` deletes old full backups from the location. Their Run rows stay `Success`, because nothing marks them as pruned. Both `binlog_logic._base_for` (restore) and `binlog_logic.prune_seqs` (segment retention) then treat deleted backups as if they were still there.

**Effect.**
1. **Restore older than about 48 h fails.** With a full backup every 6 h, `to_prune_intraday` keeps all of them for 48 h, then only the newest of each day (and weekly/monthly). A restore to 15:00 five days ago picks that day's 12:00 base, which has been deleted. `_base_parts` fails on both locations and the restore stops ("could not be used from any location"). There is no fallback to the older base that still exists.
2. **Segment retention deletes data the window needs, permanently.** The anchor is "the newest base taken before now − 14 days", which is usually a deleted intraday backup. Every segment before it is deleted. The surviving base that a restore near the window edge must start from is older than the anchor, so its segments are gone. Minutes inside the promised 14-day window can then never be restored. On location 2 (retention 7/4/6) this happens even more.
3. The monthly drill only tests the last 24 h, and the CI test runs within minutes, so neither can see this. The unit test `test_retention_keeps_everything_back_to_the_base_that_covers_the_window` assumes every base still exists.

**Reproduction** (pure functions, no site; script kept outside the repo). Setup: a full backup every 6 h for 20 days, 1 segment per minute, B1 default retention 14/8/12 with 48 h intraday:
```
full backups pruned by B1 retention: 60 of 81
restore to 5 days ago 15:00 picks base paris-site-20261207-120000 -> still on the location? False
restore to 14 d - 1 h ago with a SURVIVING base needs 8341 segments; pruned among them: 8280
```

**Fix (tests first).**
- (a) A base must be a backup that is **still on that location**. Either mark Run rows `Pruned` when `backup.prune` deletes them, or check them against `target.names()`. `bases()`, `base_before_gtid` and the drill must use only those.
- (b) `prune_seqs` anchors on the newest **surviving** base taken before the cutoff. Alternatively, `backup.prune` never deletes the base that anchors the binlog window (pick one rule and document it).
- (c) If a base cannot be downloaded, `restore` tries the next older surviving base before failing.
- (d) Add a red-first unit test that combines `to_prune_intraday` with `prune_seqs` / `plan_restore` (20 days of 6-hourly backups, both locations' retention, restore to 3, 5 and 13.9 days ago).
- (e) Add a runtime CHECK: delete an intraday base the way `backup.prune` does, then restore to a minute after it. The restore must use the surviving older base and give the right documents.
- (f) Correct `PARIS_DATA_PROTECTION.md` §2.5.

### Minor findings

- **m1: the continuous stream leaves the server in plain text.** The script does not set `ssl`/`ssl-verify-server-cert` in the defaults file. The documented replication login has no `REQUIRE SSL`. The second host keeps every plain binlog for 48 h, which means all customer and sales data. In this test build the stream runs on the same host, so nothing leaves the server. Nothing runs in production (D-106). That is why this is minor and not FAIL, but it **must be closed before a second host is used**. Fix: require TLS (defaults file `ssl-verify-server-cert`, `REQUIRE SSL` on the login, and the stream refuses to start without TLS). In the doc, state that the stream host holds plain data and must be trusted like the database server (encrypted disk). Correct §1 "each piece is protected the same way". Also: the script's own hourly `find -delete` removes plain files older than 48 h even when they were never shipped. `prune_stream` only removes shipped ones. Make them agree.
- **m2: between restores, the stored segments are checked by size only.** The deep check does not catch a same-size change. It is only found when a restore or drill opens that segment, and the drill only reaches the last 24 h. Nothing bad is ever replayed (the restore refuses it and alerts). But a damaged older segment on one location is only noticed when it is needed. Fix: a fingerprint check per segment (md5/ETag, as B2 does for full backups), or a slow rolling SHA-256 verify of the window.
- **m3: the replay runs as the DB admin login.** `--rewrite-db` rewrites row events and `USE`. It does not rewrite a database name written inside a statement's text. A statement event that names the live database explicitly would be run against the **live** database. I found no ERPNext/Frappe path that writes such a statement in ROW mode, so this is hardening only. Fix: replay (and load the base) with a login created per restore that has rights only on the new database.
- **m4: test gaps.**
  - (a) The owner path `start_restore(target_time in shop time)` is never compared end to end with the restored moment: the test fakes `enqueue` and does not assert the queued `target_ts == T`. The test also hard-codes "Africa/Cairo" where the code uses `clock.zone_name()`.
  - (b) For segments, the location-2 quota guard and `prune(2, …)` are not exercised at runtime.
  - (c) The CHECK `base_dump_ran_with_the_least_privilege_replication_login` only checks the DB name, not which login was used.
  - (d) The B3 secret check covers only the replication password, not the DB admin password or the drill key in the B3 rows, logs and alerts.
- **m5: the stream tail for "last streamed second" is not authenticated.** It is checked event by event only. This is documented. Keep it as an explicit owner choice (`use_stream`), which it already is.

### Advisory

- `--stop-datetime` gives a prefix in commit order: a transaction is in the restore if its events are stamped before T. A long transaction that started before T and committed after T is cut and rolled back. This is correct, but worth one sentence in the owner doc.
- RTO is still unmeasured on real data. It is honestly stated as an open item. Measure it before go-live, as the doc says.
- Attachments after the last base are not restored (≤ 6 h). This is documented.

## What a re-review (RB3 round 1) needs

F1 (a)–(f) fixed with red-first unit and runtime checks, and a green paris-features run showing b1, b2 and b3 all PASS. m1–m4 may go to the phase-end fix task (D-093), but m1 must be closed before any second host or go-live. No existing check may be weakened (D-072).
