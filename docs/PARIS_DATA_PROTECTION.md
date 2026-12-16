# PARIS data protection: full backups, continuous transaction logs, point-in-time recovery

Status: **study / design / test build only (D-106).** Not approved for operation or merge. Everything below was tested on a CI test stack (ERPNext 16.60.0, MariaDB 11.8) with **fake data and fake storage locations**. Michael asked for this explicitly: tests on fake data are **not** proof of production readiness.

Decisions: D-087 (B1 daily backup), D-103 (two locations), D-104 (PITR), D-105 (standby server, later task B4), D-106 (owner conditions), D-097 (permissions configurable per person).
Code: `apps/paris_erp/paris_erp/binlog.py`, `binlog_logic.py` (pure), `backup.py`; deployment: `scripts/paris_binlog.sh`; tests: `tests/paris/test_b3_pitr.py`, `tests/paris/b3_runtime_attacks.py`.

---

## 1. Full backup vs continuous transaction logs (plain explanation)

| | Full backup (B1/B2) | Transaction log (binary log, B3) |
|---|---|---|
| What it is | A complete copy of the database + files at one moment | A diary of every change the database commits, in order |
| How often | Every 6 hours + after the last shift closes (D-104) | Every commit, continuously (seconds) |
| Alone it gives | The shop as it was at 02:00, 08:00, 14:00 ... | Nothing: a diary needs a starting point |
| Together | **Start from the last full backup, then replay the diary up to any chosen second.** That is point-in-time recovery (PITR). | |
| Protects against | Server lost, disk dead, ransomware, wrong update | The same, plus: "restore to 10:41, just before somebody deleted the invoices" |

Example: the server dies at 13:20. Without B3 the newest full backup is 08:00, so **5 h 20 min of sales are gone**. With B3, the 08:00 backup is loaded into a new site and the diary is replayed from 08:00 to 13:19:59. The loss is the last seconds (with the continuous stream on a second host) or the last minute (shipping only).

Each shipped piece is protected the same way as B1/B2 (the continuous stream copy is NOT sealed: it is plain text on the standby / backup host, so that host must be trusted like the database server, with an encrypted disk; TLS for the stream is still to be required before a second host is used, RB3 m1): sealed with the owner's key (and the drill key), SHA-256 checked, stored in **both** locations (the owner's Google Drive and the S3 bucket). Each segment is also bound into a hash chain (`chain(n) = SHA-256(chain(n-1) | n | file name | SHA-256 of the plain file)`, inside the MAC-covered header), so a renamed, swapped, reordered, cut, forged or missing segment is detected.

## 2. The layers that are built

1. **MariaDB writes a binary log** (row format, GTID, CRC32 per event, `sync_binlog=1`, expiry 14 days). Config: `scripts/paris_binlog.sh cnf`. Turned on in the test stack by `scripts/erpnext_setup.sh` → `paris_binlog.sh enable-compose`.
2. **Continuous stream (D-106 (1))**: `scripts/paris_binlog.sh stream <defaults-file> <dir>` runs
   `mariadb-binlog --read-from-remote-server --raw --stop-never` on the standby / backup host. It receives every committed event within about a second, restarts itself if it stops, resumes from the newest file it has, and removes plain files after 48 h (by then they are shipped sealed). The login is read from a 0600 defaults file and never appears on a command line.
3. **Shipping of closed segments every minute** (owner setting `binlog_ship_minutes`, 1–15, default **1**; D-104 said 5, D-106 tightened it): the active log is closed when it holds new data (`FLUSH BINARY LOGS`). Each closed file is checked event by event, sealed, chained, recorded (*PARIS Binlog Segment*, owner-only), and uploaded to **both** locations. Each upload is verified on its own (size, fetched back, SHA-256). A failed upload stays in a private spool and is retried every minute until it lands. Location 2 is inside the B2 quota guard (refused + alert instead of passing the quota) and, since H2, gives the same early warning at 80 % as a full-backup copy. Since H2 each segment is **compressed (gzip) before it is sealed**; the header (inside the MAC) says so, the chain and checksums stay those of the plain file, and segments sealed before H2 still open.
4. **Base**: with PITR on, every full backup's database part is a consistent dump with its binary log position (`mariadb-dump --single-transaction --master-data=2 --gtid`). Replay always starts exactly where the base stops.
5. **Retention**: on each location, all segments of the last `binlog_keep_days` (default **14**) are kept, **extended back to the full backup that anchors the window**: the newest full backup that **still exists on that location** and was taken before "now − 14 days". The full-backup retention (B1/B2) never deletes that anchor, and a deleted full backup is flagged `pruned` in its Run row and is never used as a restore base (RB3 F1). A restore takes the newest full backup that still exists before the chosen time; if it cannot be fetched from either location, the next older existing one is tried (with its own segments). So every minute of the last 14 days can be restored even though intraday full backups older than 48 h are deleted. Until a surviving full backup is older than the window (first weeks after switch-on), the OLDEST surviving full backup is protected instead, so the oldest minutes of the window still have a base (RB3r1 n1). Nothing is pruned while no full backup is older than the window. If the anchor cannot be worked out, backup clean-up is skipped and the owner is alerted (RB3r1 n3). Older weekly/monthly full backups stay restorable as a whole, but not to any minute. A transaction that started before the chosen time but committed after it is not in the restore (it is cut).
6. **Attachments (H2, D-112)**: receipt photos and other attachments are files on disk, not in the binary log. Every 1–5 minutes (owner setting `files_sync_minutes`, default **1**) the files of `public/files` and `private/files` written since the full backup that anchors the window (its files time, `files_from`, recorded with the base) and not yet synced are packed into one batch, **sealed with the same owner + drill key**, chained, recorded (*PARIS File Segment*, owner-only) and uploaded to **both** locations with the same verification, spool, retry, quota guard and late alert as the segments. A restore to a minute writes, after the full backup's files, the newest synced version of every file written **before** that minute; the consistency check then proves every *File* row has its bytes (section 5).
7. **Restore tool**: base + replay up to (a) a chosen date/time, (b) **just before** a chosen transaction (the owner lists the transactions around a time: id, time, tables, no row data), or (c) the last available point, optionally including the not-yet-shipped tail of the continuous stream. It **always goes into a NEW site** (`bench new-site`, random name) and never over the live site or database. The code refuses an existing site name and the live database name. The new site gets the backed-up encryption key, the files as of the full backup plus the synced attachments up to the chosen minute (H2), **scheduler paused** and **maintenance mode on**.
8. **Consistency check after every restore** (section 5).
9. **Alerts to the owner** (desk + queued WhatsApp + audit row, like B1): shipping late > 15 min (each location on its own); a segment missing or changed on a location; a damaged segment; a **gap** (the server purged a file before it was shipped, which also starts a new full backup so a new chain begins); the continuous stream behind the server by more than 2 min; the shipping job not running for 15 min; any restore requested, done or failed. The same for the attachments' sync (late per location, batch missing / damaged, chain, job not running, quota).
10. **Monthly drill**: one restore to a **random whole minute of the last 24 h** into a throwaway site, alternating between the two locations. It checks that documents created before that minute exist, that none created after it exist, and runs the consistency check (including the attachments' `files` check). The site is always dropped. FAIL alerts the owner.
11. **Who**: capability `BKP-RESTORE` (restore, list transactions) and `BKP-VIEW` (status). Both are owner-only by default and configurable per person (D-097). A restore also needs the owner's **step-up** (second factor). Every request is an audit row and an owner alert.

## 3. Compatibility: MariaDB and ERPNext (D-106 (1))

| Point | Why it matters | How it is handled / verified |
|---|---|---|
| **InnoDB** | `--single-transaction` gives a consistent snapshot, and replay is exact, only for transactional tables | Every business table is InnoDB. **Found by the CI check (run 48971024140): Frappe 16 creates exactly three tables as MyISAM by design**: `tabError Log`, `tabData Import Log` (logs that must survive a rollback) and `__global_search` (full-text index). They hold no business data. The binary log still records their rows, but their copy in the base dump may be a few seconds off the snapshot. Harmless; rebuild the search index after a restore. Runtime CHECK `every_business_table_is_InnoDB_only_frappe_logs_and_search_index_are_not_and_row_image_is_FULL` fails on any other non-InnoDB table |
| **Row-based binlog** (`binlog_format=ROW`, `binlog_row_image=FULL`) | Statement logging can replay differently (NOW(), RAND(), UUID, LIMIT without order); ERPNext uses all of these | ROW + FULL in the config; CHECKs `server_binary_log_is_on_in_row_format`, the InnoDB/FULL check above |
| **GTID** (`gtid_strict_mode=ON`) | A transaction id that is the same on any copy: "stop just before transaction 0-1-48213", and later the standby (D-105) | Base dump records its GTID; replay strips `gtid_seq_no` so the new server numbers its own; CHECK `restore_to_just_before_a_chosen_transaction` |
| **Durability** (`sync_binlog=1`, `innodb_flush_log_at_trx_commit=1`) | A commit the cashier saw must be on disk in both the data and the log | In the config. Costs a little write speed; fine for a shop's volume |
| **CRC32 per event** | Detects a damaged file before it is replayed | Every event is checked by `parse_binlog` before shipping and before replay |
| **Database name** | The new site has a different database name | Replay rewrites the database (`--rewrite-db`), checked by the PITR CHECKs |
| **Time zone** | Binlog times are UTC; the owner thinks in Cairo time | All owner inputs/outputs are in the shop's time zone; replay runs in UTC |
| **Frappe scheduler after restore** | A restored site would otherwise start sending reminders, auto-repeat invoices, backups (to the same locations!) and WhatsApp messages | `pause_scheduler=1` and `maintenance_mode=1` are set on the new site. CHECK `new_site_has_its_scheduler_paused_web_logins_closed_and_the_backed_up_encryption_key` |
| **Frappe queues (RQ / Redis)** | Background jobs live in Redis, not in the database, so they are **not** restored. Work recorded in the database as "Queued" (e.g. *Repost Item Valuation*, *Email Queue* "Not Sent", *PARIS WhatsApp Message* "Pending") **is** restored and will run when the scheduler is switched on | Before switching the scheduler on, the operator reviews pending Email Queue / WhatsApp rows (risk of sending a customer the same message twice) and lets reposts run. In the runbook (section 7) |
| **Cache** | Redis cache of the old site is not valid for the new one | `bench --site <new> clear-cache` runs at the end of the restore |
| **Naming series** | A restored counter behind an existing name would create duplicate document names | Consistency check `naming_series` (section 5) |
| **Encryption key** | Without the site's `encryption_key`, stored passwords and 2FA secrets cannot be read | Sealed inside the full backup (B1 F3) and put into the new site's config |
| **Files (attachments)** | **Not in the binary log.** Without H2, files uploaded after the full backup were missing on the restored site (their *File* rows exist) | **H2**: continuous sealed file sync every 1–5 min to both locations, restored up to the chosen minute, `files` check after every restore. Loss window for attachments = the sync interval (default 1 min) + upload time, like the segments. CHECKs `receipt_uploaded_after_the_last_full_backup_has_its_File_row_AND_its_bytes_in_the_restored_site`, `drill_restores_the_receipt_uploaded_after_the_last_full_backup_and_checks_it_from_location_2` |

## 4. RPO / RTO: honest numbers

RPO = how much recent data can be lost. RTO = how long until the shop works again.

| Failure | RPO (data lost) | Notes |
|---|---|---|
| Server lost, **continuous stream running on a second host** | **Seconds** (what was committed but not yet received, normally < 1 s) | The stream is **asynchronous**: a sale already confirmed to the cashier can be lost in that last second. Only a semi-synchronous standby (D-105 / B4) closes that window. |
| Server lost, **no second host yet** (shipping only) | **About 1–2 minutes** (ship interval 1 min + upload time) | The situation until a second host exists. If shipping was failing, up to 15 min before the owner is alerted, and in the worst case back to the last full backup (≤ 6 h) |
| Bad action (deleted documents, wrong import) | **0**: restore to just before that transaction | The good work done after it must be re-entered or copied from the live site by hand |
| A segment damaged on both locations | Everything after the last good segment (the tool says the exact time) | The owner can accept "the last good point". Tested |
| One location down | 0 (the other location has everything; the late alert fires after 15 min) | Tested |

**RTO** (from decision to a working restored site), measured honestly:
- On the CI test site (near-empty database), a full restore (new site + base + replay + consistency check) takes **about a minute**. That number is **not** valid for the real shop.
- Estimate for a pilot shop (database 1–3 GB, up to 6 h of logs to replay): **30–90 minutes** of machine time (download + decrypt, loading the dump is the slowest part, replay usually minutes, consistency check a few minutes), plus the human part: deciding, checking the restored site, pointing the shop's address at it. **Realistic RTO: 1–3 hours.** If the server itself is gone, add the time to rent and set up a new one (unknown until go-live; a prepared standby, D-105, would bring this down to minutes).
- To be measured on the real server before go-live (open item below).

## 5. Consistency check after every restore (D-106)

Runs on the restored database. In the drill and during the tests it is compared with the live database: a problem present only in the restore = **FAIL**; the same problem also in the live data = **WARN** (a live data problem, reported to the owner on its own). In a real disaster (no live copy) every problem is a FAIL.

| Check | What |
|---|---|
| `trial_balance` | Per company, total debit = total credit of every non-cancelled GL row |
| `voucher_balance` | Every voucher's GL rows balance |
| `bin_vs_stock_ledger` | Each item/warehouse Bin quantity = quantity after the last stock ledger row |
| `stock_ledger_vs_gl` | Per company, stock value in the stock ledger = balance of the Stock accounts in the GL |
| `sales_invoice_totals`, `purchase_invoice_totals` | Invoice total = sum of its lines |
| `sales_invoice_outstanding`, `purchase_invoice_outstanding` | Outstanding = invoice minus payments (payment ledger) |
| `treasury` | Every cash and bank account balance up to the restore time = the live balance up to that time |
| `naming_series` | Every naming-series counter is at or ahead of the highest existing number (so no duplicate document names) |
| `files` (H2) | Every *File* row of this site (`/files/…`, `/private/files/…`) has its bytes in the restored site, with the recorded size. Missing only in the restore = FAIL; missing in the live site too = WARN. CHECK `files_check_is_not_blind_it_fails_without_the_bytes_and_passes_with_them` |

CHECK `consistency_check_catches_an_unbalanced_voucher_and_a_wrong_bin` proves the check is not blind: it breaks a restore on purpose and expects FAIL.

## 6. Tests (fake data, fake locations, no network)

- `tests/paris/test_b3_pitr.py` (pytest): binlog parser and CRC, chain and gap detection, shipping order, 1-minute flush, 15-min lateness, retention anchor, restore plans (time / before a transaction / last point / old backup / damaged or missing segment), replay command, drill minute, consistency verdict, offline open-chain tool.
- `tests/paris/b3_runtime_attacks.py` (real ERPNext site + MariaDB with binlog, paris-features CI), CHECK names, including the D-106 mandatory list:
  - continuous stream holds a commit within 5 s without any flush; last streamed second restored
  - shipping to both locations, sealed, checksums match, chain complete
  - **PITR correctness**: create documents, note the time, create more, restore to the time in a NEW site: before = present, after = absent; live site untouched
  - **corrupted segment** (one location → other used; both → refused with the last good point; owner may accept it)
  - **missing segment** (detected and alerted; restore from the other location)
  - **one storage location down** (other gets everything; late alert for that one only; spool catches up when it returns; restore from the one that is up)
  - **gap** (server purged an unshipped file: alert + new full backup + new chain)
  - **restoring an old backup**; **restoring to the last available point**
  - monthly drill on the real site; owner-only + step-up; never over the live site; no password in any row, log, alert or message
  - MariaDB/ERPNext compatibility: business tables InnoDB (only Frappe's 2 log tables and search index are MyISAM), ROW + FULL, GTID strict, expiry
- `tests/paris/test_h2_files.py` (pytest, H2): file scan / what is new / still being written, path safety, batch pack + seal + chain + open, swapped / forged / flipped batch refused, choosing files up to a moment, checked extraction (crafted tar cannot write outside the files folders), files check not blind, batch retention; compressed segments (smaller, exact, old ones still open, compression not declared refused, gzip bomb refused, offline tool).
- `tests/paris/h2_runtime_attacks.py` (real site, paris-features CI, review `docs/reviews/H2.md`): a receipt uploaded over **real HTTP** by an accountant after the last full backup → synced sealed to both locations → restore to a minute after it (NEW site) has the File row **and** the bytes; restore to a minute before has neither; the drill from location 2 checks it; multi-MB segments compressed and inside the location-2 quota; an incompressible multi-MB segment refused on location 2, kept on location 1 and in the spool, alerted, uploaded when there is room; the 80 % warning for segments; the file sync's quota guard and late alert; owner-only records over HTTP.

## 7. Production setup (for the programmer, at go-live, after Michael's approval)

1. `scripts/paris_binlog.sh cnf 14 1 > /etc/mysql/mariadb.conf.d/60-paris-binlog.cnf`, restart MariaDB, check `select @@log_bin, @@binlog_format, @@server_id`.
2. Create a replication login with only: `REPLICATION SLAVE, BINLOG MONITOR, RELOAD` on `*.*` and `SELECT, SHOW VIEW, TRIGGER, LOCK TABLES, EVENT` on the site database. Put it in the bench-only site config (`paris_binlog_db_user`, `paris_binlog_db_password`), typed on the server, never in chat, mail or the repo. Restores also need the B1 database admin login (`paris_backup_drill_db_root_user/password`).
3. On the second host: a 0600 defaults file with that login, and `scripts/paris_binlog.sh stream <file> <dir>` as a system service (restart always). Until a second host exists, run it on the same server and set `paris_binlog_stream_dir`. That protects against database mistakes, **not** against losing the server.
4. The owner switches on "Ship the database's binary log" in the backup settings (a full backup starts at once and becomes the first base).
5. First week: watch segment and attachment-batch sizes against the location-2 quota (segments are compressed since H2, typically to a fifth or less; photos do not compress). The owner is warned at 80 % of the quota.

**Restore runbook**: the owner (step-up) calls `paris_erp.binlog.start_restore` with a time, a transaction id from `paris_erp.binlog.transactions`, or nothing (= last point). The programmer can also run it from the bench (`paris_erp.binlog.run_restore`). Then:
1. Read the Run row: consistency verdict, restored-until time.
2. Check the new site (it is in maintenance mode; log in from the bench).
3. Review pending Email Queue / PARIS WhatsApp Message rows; run `bench --site <new> rebuild-global-search` (the MyISAM search index).
4. Only then switch the shop's address over, set `maintenance_mode` 0 and `pause_scheduler` 0.

The old site is kept until the owner decides. **Disaster with only the owner's key**: download the segments folder and run `python3 -I binlog_logic.py open-chain <folder> <out> <keyfile>` (needs only `backup_logic.py` next to it). It opens and checks the chain and stops at the first missing or damaged segment.

## 8. Later option: live replica on a second server (D-105, task B4)

PITR always means a restore (RTO hours) and an asynchronous stream (a last-second loss is possible). A **live replica** on a second server in another data centre, kept in step by semi-synchronous replication (`rpl_semi_sync_master_wait_point=AFTER_SYNC`), means a sale is only confirmed after the second server has it (loss ≈ zero), and switch-over takes minutes with an owner-approved split-brain guard. The binary log, GTID and row format set up here are exactly what that replica needs. **It costs a second server every month and needs Michael's approval for that cost at go-live (D-105/D-106).** The design, the comparison with async / semi-sync / Galera / storage-level replication, and the "standby down or slow" policy are in sections 10-17 (B4, built and tested in the CI stack). Nothing is rented and nothing in production changes without Michael's approval.

## 9. Known limits and open items

- Study/test only (D-106); fake data only; real Drive/Backblaze never contacted.
- RTO on real data not yet measured (do one timed restore on the real server before go-live).
- Attachments (H2): synced every 1–5 min; a file uploaded in the last minute(s) before a total loss of the server can be missing, as a sale in the last minute without a second host. A file that was **changed in place** is synced as a new version (Frappe normally writes new files). A restore from an older base than the window's anchor (only when the newer one is unusable) may miss files whose batches were pruned: the `files` check then says FAIL. Files are read from the application server (also with a standby, B4).
- The stream is asynchronous (see RPO). Until a second host exists, the "seconds" RPO does not cover losing the whole server.
- Segments are compressed by PARIS with gzip after they are closed and checked (H2), not by MariaDB's `log_bin_compress` (that would change the event types the checker reads; not used).
- `bench new-site` takes the database admin password as an argument (visible in the container's process list while it runs; same as B1 RB1 M2).
- Owner screens (status card, restore form) belong to F35; only the API exists.

---

# B4: live standby server (D-105, owner conditions D-106, policy D-107)

Status: **study / design / test build only (D-106).** Built and tested in the CI test stack with fake data. The real second server is rented only at go-live, priced and approved by Michael. Nothing here is approval to operate or merge.

## 10. Comparison of replication methods (written BEFORE building, D-106 (2))

The question: when the till says "sale done", where must that sale already exist, and what happens when the second copy is down, slow or unreachable?

| | **A. Asynchronous replication** | **B. Semi-synchronous, lossless (`AFTER_SYNC`)** | **C. Galera (virtually synchronous cluster)** | **D. Storage-level replication** (DRBD, provider block replication) |
|---|---|---|---|---|
| How it works | The primary commits, answers the till, and sends the change to the standby afterwards | The primary writes the sale to its binary log, **waits until the standby has received and saved it to disk** (ack), only then commits and answers the till | Every commit is certified by all nodes of a cluster (at least **3**: 2 data + 1 arbitrator, or 3 data) before it is accepted; a node that loses the majority (quorum) stops accepting writes | The disk blocks are copied to a second disk (synchronously with DRBD protocol C); the database does not know |
| Data lost if the primary dies (RPO) | The last moments (normally < 1 s, after a network hiccup minutes) of **already confirmed** sales | **0 confirmed sales** while the standby is connected (a sale the till saw as done is on the standby's disk). While the standby is down: as A (see policy, section 12) | 0 confirmed sales while a majority is up | 0 with synchronous mode, but only if the copy is not corrupted with the original (see "corruption") |
| Speed cost per sale | None | One network round trip to the standby per commit (Cairo ↔ European data centre about 40–70 ms; same country 5–20 ms). A shop does a few sales a minute per till: not noticeable | Round trip to the furthest node **on every commit**, plus certification conflicts on hot rows | One round trip per disk write (many per sale): heavier than B over a long distance |
| Standby down / slow | No effect, no protection, often nobody notices | Configurable: the primary waits up to a timeout, then continues without protection (our "degrade" mode, alerted and marked) or we refuse to sell (our "strict" mode) | With 3 nodes one may fail; a 2-site setup without a third site **stops all writes** when the link breaks (no quorum) | DRBD over a long-distance link is slow or falls back to asynchronous |
| Split-brain (two primaries) | Must be prevented outside (fencing) | Must be prevented outside (fencing): **we add a witness + lease + boot-read-only** (section 13) | Built in by quorum (if the 3 nodes are in 3 places) | Must be prevented outside (DRBD fencing, STONITH) |
| Corruption on the primary | Not copied (the standby re-executes row changes; a broken data page is not replicated) | Not copied (same) | Not copied | **Copied** (broken blocks are copied as they are): a corrupted disk is corrupted on both |
| Wrong action (deleted invoices, bad import) | Copied instantly | Copied instantly | Copied instantly | Copied instantly |
| ERPNext / Frappe compatibility | Full (standard MariaDB) | Full (standard MariaDB; built into MariaDB since 10.3, no plugin; our binary-log settings from B3 already fit) | **Risky**: Galera needs a primary key on every table and works best with InnoDB only (Frappe 16 has 3 MyISAM tables, B3 section 3: they are not replicated by Galera); `LOCK TABLES`, `GET_LOCK` and large transactions (stock reposting, big imports, patches during `bench migrate`) can fail or be rolled back by certification conflicts; DDL during migrate blocks the whole cluster (TOI); ERPNext is not tested or supported on Galera by Frappe | Full (the database does not know) |
| Servers | 2 | 2 (+ a very small witness, section 13) | **3** (third can be a small arbitrator `garbd`, but in a third location) | 2 + special disk setup the provider must allow |
| Operation complexity | Low | Medium | High (cluster bootstrap, state transfers, conflict handling) | High (kernel module, block devices, one-way at a time) |

**Recommendation: B, semi-synchronous lossless replication (`rpl_semi_sync_master_wait_point = AFTER_SYNC`) to one standby in another data centre, with a small witness in a third place, owner-approved switch-over, and the standby-down policy as an owner setting (default "degrade", D-107).** Reasons: zero loss of confirmed sales while the standby is connected; standard MariaDB that ERPNext already runs on (no compatibility risk); two servers (plus a tiny witness) instead of three full ones; physical corruption is not copied; it reuses the B3 binary-log setup. Galera is rejected for now because of the ERPNext compatibility risks above and the third full node; storage-level replication is rejected because it copies corruption and costs more over a long distance. Asynchronous replication alone is rejected because a confirmed sale can be lost. Nothing in B protects against a wrong action: that is B3's point-in-time recovery (section 15).


## 11. What was built (B4, test stack, fake data)

| Piece | Where | What it does |
|---|---|---|
| MariaDB settings | `scripts/paris_replica.sh cnf <server_id>` (text from `replica_logic.server_cnf`, unit-tested) | Identical on both servers except `server_id`: binary log ROW / FULL / GTID strict, `log_slave_updates`, `sync_binlog=1`, semi-sync master **and** slave on (either server can be primary), `rpl_semi_sync_master_wait_point=AFTER_SYNC`, wait time from the owner's policy, `relay_log_recovery`, TLS certificate, **boots READ-ONLY** |
| Encrypted replication | `paris_replica.sh certs` + `clone` | Private CA + server certificate; the replication login is `REQUIRE SSL` (the server refuses it without TLS); the standby connects with `MASTER_SSL=1`, `MASTER_SSL_VERIFY_SERVER_CERT=1` (certificate and host name checked), GTID position (`MASTER_USE_GTID=slave_pos`) |
| Standby | `paris_replica.sh clone <primary> <standby>` | One consistent dump of the primary with its GTID (users first, then data; the load is not written to the standby's own binary log), replication started, waits until semi-sync is ON |
| Witness (split-brain guard) | `scripts/paris_witness.py` (rules in `replica_logic.Witness`, unit-tested) | A small service in a **third** place: one primary per epoch, 30-second lease, promotion only with the owner's switch-over code (RFC 6238, each code once) and only after the old primary's lease ended or the owner confirms it is fenced; state survives a restart |
| Watchdog | `scripts/paris_watchdog.sh` on every database host | While its server is writable: renews the lease every 3 s; on DENY (someone else was promoted) it makes the server read-only **at once**; without an answer for 20 s it makes it read-only (before the 30-second lease can end) and ends the application's sessions |
| Switch-over | `paris_replica.sh promote / fence / point-app / rebuild` | Section 14 |
| Application | `paris_erp/replica.py` | Sale guard (before submit of Sales Invoice and POS Invoice) and after-commit check, per-minute monitor and alerts, owner settings (capability `BKP-REPLICA`), switch-over request (`BKP-SWITCHOVER`), "not protected" periods (`PARIS Protection Gap`, owner-only), standby block on the owner's card |
| Test stack | `paris_replica.sh compose-up` | Second MariaDB container `paris-db2`, witness container, networks `paris_repl` (replication only) and `paris_wit` (witness only) so a link can be cut alone; a CI agent on the runner lets the in-container test kill, pause, stop, cut, corrupt, promote, fence, rebuild |

Logins (bench-only site config, never in the repo, never printed): `paris_replica_host` (standby address), `paris_replica_monitor_user/password` (monitoring login: `SLAVE MONITOR, BINLOG MONITOR, REPLICATION MASTER ADMIN`; it reads no shop data). The replication login's password exists only on the two database servers.

## 12. Standby down or slow: the owner's policy (D-106 (2), D-107)

Owner setting **"When the standby is down or slow"** (capability `BKP-REPLICA`, owner step-up; every change is logged and alerted):

- **degrade (default, Michael's decision D-107)**: the main server waits for the standby's acknowledgement at most `replica_slow_ms` (default 2000 ms) per sale; then it commits without it. **Selling continues.** The owner is alerted **at once** (desk notification + queued WhatsApp + audit row, so it is also in the daily owner report), and a **"not protected" period** is recorded (`PARIS Protection Gap`: from, to, why, sales counted). The period closes only when the standby is back **and caught up**; that is also alerted. It is shown on the owner's card (`standby.not_protected_since`, `recent_gaps`). Sales made in the period are on the main server only until the standby catches up: if the main server is destroyed in that window they are lost (section 15).
- **strict**: the main server waits for the acknowledgement **without limit** (`rpl_semi_sync_master_timeout` = the MariaDB maximum), so **MariaDB itself never finishes a commit the standby does not have**, and the app refuses a new sale at once while no standby acknowledges ("the sale is not saved"). **Honest consequence:** while the standby is down, EVERY write of the application waits (logins, any save), not only sales: the system stops until the standby is back. The owner sees the alert on his screen at once; its record (audit row, WhatsApp queue) is written when writes resume (it is held in Redis meanwhile, because a database write would wait too). A request that was already committing when the standby died waits; when the standby returns it finishes and is on both servers (tested). A request that timed out at the till (browser / proxy timeout) may still finish later: the till must treat "no answer" as "check before re-entering" (the cashier API's offline queue already uses idempotent ids).

How "the till does not report a sale before the protection level is met" is enforced: **AFTER_SYNC** is a MariaDB rule, not app code: the main server writes the sale to its binary log, waits for the standby to write it to its own disk (relay log) and acknowledge, and only then commits and answers the application, which only then answers the till. Tested: immediately after each sale returned, the standby's received position (`Gtid_IO_Pos`) already contained that sale's GTID (no waiting).

## 13. Split-brain guard

Two primaries writing at once must never happen. Three rules together:
1. **Every server boots read-only** (`read_only=ON` in its settings). A crashed and restarted old primary can never take writes by itself.
2. **Lease at the witness**: a server is writable only while its watchdog holds the lease for the current epoch. It makes itself read-only after 20 s without the witness (lease 30 s). The witness promotes another server only after the old lease ended (or with the owner's explicit FENCED confirmation), and raises the epoch, so the old primary can never get a lease back (DENY → read-only at once).
3. **Owner approval**: a promotion needs the owner's 6-digit switch-over code, checked by the witness (not by the app: it must work when the main server is dead). Nobody, not the programmer either, can promote without him. A planned switch-over is also recorded in the app (`request_switchover`, owner + step-up, alerted).

Honest limits: the witness must be in a **third place** (if it sits with the primary, a data-centre loss takes both and the owner must use FENCED after confirming at the provider that the old server is off). If the primary's data centre loses only its link to the witness, the primary stops taking writes after 20 s even though it works: that is the price of never having two primaries. Clocks: the lease uses each machine's own clock rate over 30 s; a 10-second margin covers normal drift. **The witness is needed for writing**: if the witness itself is down (or unreachable from the primary) for more than 20 s, the primary makes itself read-only and **selling stops, in degrade mode too**, until the witness is back and the owner re-enables the primary (`promote` with his code). So the witness must be a reliable host, watched like the servers; a later option is three witnesses with a majority (decision for Michael, not built). After a standby comes back, "protected" is reported again with the next write the standby acknowledges (in a quiet shop: the next sale).

## 14. Runbook: switch-over and switch-back (all with the owner's code)

Unplanned (the main server died or is unreachable):
1. Owner is alerted ("the main database server does not answer"). Programmer confirms with `scripts/paris_replica.sh status db1 db2`.
2. If the old server still answers: `paris_replica.sh fence db1` (read-only, sessions ended). If it does not: power it off / isolate it at the provider's panel, or wait 30 s for its lease to end.
3. Owner gives the 6-digit switch-over code from his authenticator app: `paris_replica.sh promote db2 <code>` (add `FENCED` only if he confirms the old server is off). The script first applies everything the standby **received**, then asks the witness, then makes db2 writable, starts its watchdog and points the application at it (`db_host`), and the backups at the remaining server.
4. Until a new standby exists the shop runs **not protected** (degrade: selling goes on, the period is recorded; strict: selling stops - the owner can switch the policy to degrade for that time).
5. When the old server is back (it comes up read-only): `paris_replica.sh rebuild db1 db2`. Transactions only the old server has (only possible for sales made without protection) are **saved to a file for the owner's review first**, then it is re-cloned as the new standby. Protection is back when the monitor says so (alert).
6. Then take a fresh full backup (B1): the binary-log chain (B3) starts again on the new primary.

Planned switch-back: owner records it (`request_switchover`), `fence db2`, `promote db1 <code> FENCED`, `rebuild db2 db1`. Tested with count + hash of every sale before and after: no sale lost, none duplicated.

Backups from the standby (B1-B3): `point-app` sets `paris_binlog_db_host` to the standby, so the consistent base dump and the binary-log stream / segments (B3) read from the standby, not from the main server (tested: the base dump came from server id 2 with its GTID position). Files (attachments) are still read from the application server. After a switch-over the binary-log files have other names: B3 reports a gap and starts a new base (by design).

## 15. RPO / RTO with the standby (honest)

| Failure | Data lost (RPO) | Back to work (RTO) |
|---|---|---|
| Main server dies, standby connected (protected) | **0 confirmed sales** (AFTER_SYNC; tested by count + hash) | **Minutes**: about 5-15 min with a person awake (alert, owner code, promote, app restart); the scripted promotion itself is under a minute |
| Main server dies during a "not protected" period (degrade) | The sales of that period not yet received by the standby (the period is listed; normally seconds to minutes) | Same |
| Standby down / slow | 0 (nothing lost); degrade: protection reduced, recorded; strict: selling stopped | - |
| Network partition (primary cut from standby and witness) | 0 confirmed **protected** sales. A sale made in the first seconds without protection (degrade) is on the old server only and is **saved for the owner** by the rebuild (tested) | Minutes |
| Physical corruption of the main server's data | 0: corrupted pages are not replicated (row-based replication; tested: standby table check OK, count + hash unchanged) | Minutes (switch-over), then rebuild the damaged server |
| **Wrong action** (deleted invoices, bad import, a bad update) | **Copied to the standby instantly.** The standby does NOT protect against it: use B3 point-in-time recovery to just before that transaction (into a new site) | Hours (B3) |
| Both data centres lost | B2 off-site backups + B3 logs: about 1-2 min | Hours + new servers |
| Ransomware / an attacker with admin rights on the main server | May reach the standby (same logins replicate); the off-site backups sealed with the owner's key (B1/B2) are the defence | Hours |

**What is NOT protected by the standby:** a wrong action (above); bugs that write wrong data; attachments/files (they live on the application server; B1/B2 backups cover them every 6 h); the application server itself (only the database is doubled; a second application server is a separate decision); a period marked "not protected"; the time to switch over (sales are not possible for those minutes).

## 16. Tests (CI, fake data) and what they do NOT prove

Unit (`tests/paris/test_b4_replica.py`, no database): policy values and default degrade, wait time per policy, every health problem, sale decision, period open/close, alerts, RFC 6238 code and one-time use, witness (lease, epoch, refusal while the lease runs, FENCED, junk input, restart), watchdog timing, promotion check, GTID compare, errant transactions per server id, count + hash compare (lost / duplicated / changed / unexpected), server settings text.

Runtime (`tests/paris/b4_runtime_attacks.py`, real ERPNext 16.60.0 site, two real MariaDB 11.8 servers and a witness in the CI stack): setup checks (semi-sync AFTER_SYNC on, TLS with verified certificate, replication login REQUIRE SSL, standby read-only and refusing the app's writes), owner-only settings and switch-over request (System Manager and cashier refused), backups from the standby, protected sales (on the standby's disk when "done"), **standby slow** (degrade), **standby down** (strict: sale refused, commits wait, finish on both when back), **sudden primary failure** (kill; promotion refused during the lease; promoted; count + hash; app works; old primary read-only; rebuilt), **switch-back**, **link to the standby lost**, **network partition** (self-fence, no split-brain, unprotected sale saved by the rebuild), **database corruption on the primary**.

Not proven by these tests (D-106: fake data is not proof of production readiness): real distance between data centres (latency per sale over 40-70 ms), a real provider's network failures, real database size (clone time, catch-up time), MariaDB crashes in the middle of a commit under load, long runs (weeks), the owner's real authenticator app, the real application servers' restart. These are go-live checks (section 17).

## 17. Go-live: servers, places, costs to expect (to be priced and approved by Michael; nothing rented before)

- **Standby server**: same size as the main database server, in a **different data centre and a different city/country** from the main one (for example main in Frankfurt, standby in Amsterdam or Paris; or both with an Egyptian provider in two different cities if latency to the branches matters more). The farther apart, the slower each sale (one round trip per sale): measure before choosing.
- **Witness**: the smallest VPS available, in a **third** place (another provider or region). It only answers one line a few times a minute.
- **Expected monthly cost (to be priced at go-live, not a quote)**: standby server roughly the same as the main server (for a pilot, a 2-4 vCPU / 4-8 GB VPS is typically in the range of 10-40 USD/month at European VPS providers); witness 3-6 USD/month; traffic between data centres usually included at this volume. Plus setup time of the programmer and a monthly switch-over drill.
- **Before go-live**: run the full drill of section 14 once on the real servers with a copy of real data; measure clone time, catch-up time, the time per sale with the real distance, and the switch-over time; enrol the owner's switch-over code on the witness in front of him (`paris_replica.sh witness-enrol`, shown as a QR code once); put the certificate authority's private key offline; decide degrade/strict with Michael (default degrade, D-107).

# B6 (16 Dec 2026)

## 18. Part ALERT: alerts that leave the system (RB5 R5-03, RB4 F5)

Study / test build only (D-106). Before B6 every owner alert of B1-B4 was a database row (desk notification, Backup Run row, audit row, a WhatsApp message queued but never sent). Nothing left the system, and when the main database was down or read-only (fenced) nothing was recorded at all.

**What changed**
- **E-mail to the owner (SMTP), OFF by default.** Owner-only fields at the end of **PARIS Backup Settings** (on/off, 1-3 recipients, sender, SMTP server, port, login, "STARTTLS required", default on). They are in PARIS Backup Settings, not in PARIS Settings as the task text said, because PARIS Settings is readable by System Managers and Accounts Managers; PARIS Backup Settings is the owner's alone (B1). Changed only through `paris_erp.alert_mail.save_alert_settings` (capability BKP-SETTINGS = the owner with his step-up code, the same `_need` pattern as every B1-B4 owner setting); a desk / REST save is refused; every change is an audit row (`limit_change`) and an alert, mailed to the **old** recipient too when the recipient changes or the e-mail is switched off. The SMTP password is in Frappe's encrypted password store (`save_alert_password`, or `set_alert_password` at the bench), never in the settings, a reply, a log, an audit row or a message. A test-send method for the owner (`send_test_email`) and a status (`alert_status`: shows only whether a password is set).
- **Safe sending.** The login is sent only after STARTTLS with a **verified** certificate (system trust store, or a CA file given in the bench-only site config `paris_alert_smtp_ca_file`, never settable from the web). A server without STARTTLS or with an untrusted certificate gets nothing, not even the login. A login without STARTTLS is refused when saving and when sending. Every text that leaves (subject, body, error) is scrubbed of all secrets (S3 keys, SMTP password); `backup.alert` now scrubs the alert text before any copy (row, audit, notification, WhatsApp queue, e-mail).
- **`backup.alert` mails first, with no database write needed.** On a READ-ONLY database the e-mail still goes, `alert()` no longer raises (its error logging could itself fail), and the alert row is kept in Redis and written by the minute job when writes are back (without a second mail).
- **No alert storm (RB2 m6).** The same alert (numbers and times ignored) is mailed at most once per 30 minutes; at most 20 alert mails an hour; the held-back count is told in the next mail. Every alert is still recorded as before.
- **RB4 F5.** `primary_read_only` is now a problem in `replica_logic.evaluate` and a protection problem: a self-fenced primary with a healthy standby is **not** "protected" (state `read_only`). The standby monitor does not write anything in that case: it holds the alert in Redis, shows it on the owner's screen and **mails it**, and records it when writes are back. Held strict-mode alerts are mailed too.
- **Heartbeat.** While the alert e-mails are on, the minute job writes `PARIS Alert Heartbeat` row `app` (UNIX time, database clock). New owner-only doctype, no role permission.
- **Outside (dead-man) monitor**: `scripts/paris_alert_monitor.py` (stdlib only; logic in `paris_erp/alert_logic.py`, unit-tested). Runs on the standby or the witness host, every minute from cron, and mails once when a problem starts and once when it is over (state file 0600): the site does not answer `ping`; the main database cannot be reached; it is READ-ONLY; the witness port does not answer (a plain TCP probe, so part NET can change the witness protocol); the heartbeat is older than N minutes. `confirm_runs` (default 2) avoids a mail for a single blip. A mail that could not be sent is tried again next run. The config holds the SMTP password and must be mode 0600 (refused otherwise); the database login is in a separate MySQL defaults file, never on a command line, and needs only `GRANT SELECT ON <db>.\`tabPARIS Alert Heartbeat\``.

Config example (`/etc/paris/alert_monitor.ini`, mode 0600, owned by the user cron runs it as):

```
[monitor]
name = standby-amsterdam
site_url = https://erp.example.com
site_host =
db_host = 10.0.0.11
db_port = 3306
db_name = _site_database_name
db_defaults_file = /etc/paris/alert_monitor_db.cnf      ; [client] user=... password=... (0600)
db_client = mariadb
db_ssl_ca =                                              ; set when the database requires TLS (part NET)
witness_host = 10.0.0.21
witness_port = 7000
heartbeat_max_minutes = 5                                ; 0 = do not check (alert e-mails off in the app)
confirm_runs = 2
state_file = /var/lib/paris/alert_monitor.state.json
timeout = 5

[smtp]
host = smtp.example.com
port = 587
user = alerts@example.com
password = (the owner's SMTP password)
starttls = 1
sender = alerts@example.com
to = owner@example.com
ca_file =
```

cron: `* * * * * python3 -I /opt/paris/scripts/paris_alert_monitor.py /etc/paris/alert_monitor.ini >> /var/log/paris_alert_monitor.log 2>&1`; first run `--test-mail`. When the script is copied alone, set `PARIS_ALERT_LOGIC` to the path of `alert_logic.py`.

**What is proven, by which CHECK** (unit `tests/paris/test_b6a_alert.py`, runtime suite `b6a` = `tests/paris/b6a_runtime_attacks.py`; a fake SMTP server `tests/paris/smtp_sink.py` with a throw-away test CA runs inside the backend container; no real account, nothing relayed)
- Off by default, nothing sent: `alert_email_is_OFF_by_default_STARTTLS_required_by_default_and_an_alert_sends_nothing`.
- Owner only, with positive controls: `system_manager_cannot_change_set_the_password_test_send_or_read_the_alert_e_mail_settings`, `cashier_cannot_...`, `system_manager_over_real_HTTP_is_refused_positive_control_the_same_session_writes_its_own_ToDo`, `guest_over_real_HTTP_is_refused_positive_control_ping_answers`, `desk_save_of_the_alert_fields_by_a_system_manager_is_refused`, `owner_cookie_session_without_step_up_is_refused_with_step_up_the_change_is_saved`.
- Values and secrets: `bad_values_refused_login_without_STARTTLS_refused_and_the_CA_file_or_password_cannot_be_set_through_the_settings_call`, `owner_saves_the_settings_and_the_password_logged_password_only_in_the_password_store_never_returned_or_logged`, `a_secret_inside_an_alert_text_is_redacted_in_the_mail`, `no_secret_in_any_mail_or_any_outside_monitor_output`.
- Delivery: `owner_test_e_mail_reaches_the_fake_SMTP_over_STARTTLS_with_the_login_and_no_secret_in_it`, `server_without_STARTTLS_gets_nothing_not_even_the_login_password_never_sent_in_clear`, `server_with_an_untrusted_certificate_gets_nothing_not_even_the_login`, `a_backup_failure_alert_reaches_the_fake_SMTP`, `a_refused_attempt_on_the_settings_is_mailed_to_the_owner`, `the_same_alert_is_mailed_once_every_one_is_still_recorded_and_the_held_back_count_is_told_in_the_next_mail`.
- Read-only database (`SET GLOBAL read_only=1` on the application's server, then back): `read_only_database_the_alert_e_mail_still_goes_and_alert_does_not_raise`, `RB4_F5_self_fenced_primary_with_a_healthy_standby_is_NOT_protected`, `RB4_F5_the_standby_monitor_mails_the_read_only_primary_without_any_database_write`, `writes_back_the_alerts_of_the_read_only_period_are_recorded_without_a_second_mail`.
- Heartbeat and outside monitor (run as a separate process with its own database login): `the_app_heartbeat_is_written_every_minute_while_e_mail_alerts_are_on`, `outside_monitor_refuses_a_config_that_others_can_read_nothing_sent`, `outside_monitor_healthy_site_primary_witness_and_heartbeat_no_mail_positive_control`, `outside_monitor_dead_site_unreachable_primary_address_and_silent_witness_port_one_mail_each`, `outside_monitor_second_run_with_the_same_problems_sends_nothing_more`, `outside_monitor_recovery_one_mail_each_then_nothing`, `outside_monitor_read_only_primary_one_mail_and_one_recovery_mail`, `outside_monitor_old_app_heartbeat_one_mail_and_one_recovery_mail`, `the_monitor_login_reads_the_heartbeat_table_only_not_users_or_sales`.
- Stack left as found: `stack_left_as_found_primary_writable_e_mail_alerts_off`.

CI: red first (tests only, e172995): paris-features 49687125692 (b6a 14/15 FAIL, unit collection error); green with the code (3ca29e4): paris-features 49691198137 (b6a 34/34 PASS, b1-b4 and h2 unchanged and green, 309 unit tests); paris-erp 49695045320 and paris-pos-api 49695049323 green.

**NOT TESTED**
- A real SMTP provider (Gmail / Outlook / a hosting mailbox): its login rules (app passwords, OAuth-only accounts), sending limits, spam filtering and delivery delay. No account was chosen (owner decision).
- The real cron on a real standby / witness host, the real distance and a real network cut between hosts; in CI the monitor runs inside the backend container against the CI stack and local ports.
- The real scheduler calling `alert_mail.every_minute` (CI calls it in-process with the scheduler paused, as in B2-B4).
- The background-thread send used in a web request (CI sends from the console, synchronously); a gunicorn worker restarted in the middle of a send.
- The database completely down for the application: the app cannot read its own mail settings then, so the app's alert cannot go; only the outside monitor covers that case (tested with an unreachable address).
- A database that requires TLS for the monitor's login (part NET): `db_ssl_ca` is there but not exercised.
- Alerts held back by the rate limit are told as a count in the next mail; if no further alert comes, the count is only in the app's records.
