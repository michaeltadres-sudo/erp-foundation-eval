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
3. **Shipping of closed segments every minute** (owner setting `binlog_ship_minutes`, 1–15, default **1**; D-104 said 5, D-106 tightened it): the active log is closed when it holds new data (`FLUSH BINARY LOGS`). Each closed file is checked event by event, sealed, chained, recorded (*PARIS Binlog Segment*, owner-only), and uploaded to **both** locations. Each upload is verified on its own (size, fetched back, SHA-256). A failed upload stays in a private spool and is retried every minute until it lands. Location 2 is inside the B2 quota guard (refused + alert instead of passing the quota).
4. **Base**: with PITR on, every full backup's database part is a consistent dump with its binary log position (`mariadb-dump --single-transaction --master-data=2 --gtid`). Replay always starts exactly where the base stops.
5. **Retention**: on each location, all segments of the last `binlog_keep_days` (default **14**) are kept, **extended back to the full backup that anchors the window**: the newest full backup that **still exists on that location** and was taken before "now − 14 days". The full-backup retention (B1/B2) never deletes that anchor, and a deleted full backup is flagged `pruned` in its Run row and is never used as a restore base (RB3 F1). A restore takes the newest full backup that still exists before the chosen time; if it cannot be fetched from either location, the next older existing one is tried (with its own segments). So every minute of the last 14 days can be restored even though intraday full backups older than 48 h are deleted. Until a surviving full backup is older than the window (first weeks after switch-on), the OLDEST surviving full backup is protected instead, so the oldest minutes of the window still have a base (RB3r1 n1). Nothing is pruned while no full backup is older than the window. If the anchor cannot be worked out, backup clean-up is skipped and the owner is alerted (RB3r1 n3). Older weekly/monthly full backups stay restorable as a whole, but not to any minute. A transaction that started before the chosen time but committed after it is not in the restore (it is cut).
6. **Restore tool**: base + replay up to (a) a chosen date/time, (b) **just before** a chosen transaction (the owner lists the transactions around a time: id, time, tables, no row data), or (c) the last available point, optionally including the not-yet-shipped tail of the continuous stream. It **always goes into a NEW site** (`bench new-site`, random name) and never over the live site or database. The code refuses an existing site name and the live database name. The new site gets the backed-up encryption key, the files as of the full backup, **scheduler paused** and **maintenance mode on**.
7. **Consistency check after every restore** (section 5).
8. **Alerts to the owner** (desk + queued WhatsApp + audit row, like B1): shipping late > 15 min (each location on its own); a segment missing or changed on a location; a damaged segment; a **gap** (the server purged a file before it was shipped, which also starts a new full backup so a new chain begins); the continuous stream behind the server by more than 2 min; the shipping job not running for 15 min; any restore requested, done or failed.
9. **Monthly drill**: one restore to a **random whole minute of the last 24 h** into a throwaway site, alternating between the two locations. It checks that documents created before that minute exist, that none created after it exist, and runs the consistency check. The site is always dropped. FAIL alerts the owner.
10. **Who**: capability `BKP-RESTORE` (restore, list transactions) and `BKP-VIEW` (status). Both are owner-only by default and configurable per person (D-097). A restore also needs the owner's **step-up** (second factor). Every request is an audit row and an owner alert.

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
| **Files (attachments)** | **Not in the binary log.** Files uploaded after the full backup are missing on the restored site (their *File* rows exist) | Honest limit: at most 6 h of attachments (a shop has few). Noted for the standby (B4), which copies files too |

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

## 7. Production setup (for the programmer, at go-live, after Michael's approval)

1. `scripts/paris_binlog.sh cnf 14 1 > /etc/mysql/mariadb.conf.d/60-paris-binlog.cnf`, restart MariaDB, check `select @@log_bin, @@binlog_format, @@server_id`.
2. Create a replication login with only: `REPLICATION SLAVE, BINLOG MONITOR, RELOAD` on `*.*` and `SELECT, SHOW VIEW, TRIGGER, LOCK TABLES, EVENT` on the site database. Put it in the bench-only site config (`paris_binlog_db_user`, `paris_binlog_db_password`), typed on the server, never in chat, mail or the repo. Restores also need the B1 database admin login (`paris_backup_drill_db_root_user/password`).
3. On the second host: a 0600 defaults file with that login, and `scripts/paris_binlog.sh stream <file> <dir>` as a system service (restart always). Until a second host exists, run it on the same server and set `paris_binlog_stream_dir`. That protects against database mistakes, **not** against losing the server.
4. The owner switches on "Ship the database's binary log" in the backup settings (a full backup starts at once and becomes the first base).
5. First week: watch segment sizes against the location-2 quota (segments are sealed **uncompressed**; row logs of a busy day may be tens to hundreds of MB).

**Restore runbook**: the owner (step-up) calls `paris_erp.binlog.start_restore` with a time, a transaction id from `paris_erp.binlog.transactions`, or nothing (= last point). The programmer can also run it from the bench (`paris_erp.binlog.run_restore`). Then:
1. Read the Run row: consistency verdict, restored-until time.
2. Check the new site (it is in maintenance mode; log in from the bench).
3. Review pending Email Queue / PARIS WhatsApp Message rows; run `bench --site <new> rebuild-global-search` (the MyISAM search index).
4. Only then switch the shop's address over, set `maintenance_mode` 0 and `pause_scheduler` 0.

The old site is kept until the owner decides. **Disaster with only the owner's key**: download the segments folder and run `python3 -I binlog_logic.py open-chain <folder> <out> <keyfile>` (needs only `backup_logic.py` next to it). It opens and checks the chain and stops at the first missing or damaged segment.

## 8. Later option: live replica on a second server (D-105, task B4)

PITR always means a restore (RTO hours) and an asynchronous stream (a last-second loss is possible). A **live replica** on a second server in another data centre, kept in step by semi-synchronous replication (`rpl_semi_sync_master_wait_point=AFTER_SYNC`), means a sale is only confirmed after the second server has it (loss ≈ zero), and switch-over takes minutes with an owner-approved split-brain guard. The binary log, GTID and row format set up here are exactly what that replica needs. **It costs a second server every month and needs Michael's approval for that cost at go-live (D-105/D-106).** The design, the comparison with async / semi-sync / Galera / storage-level replication, and the "standby down or slow" policy belong to B4/B5. Nothing is rented and nothing in production changes without Michael's approval.

## 9. Known limits and open items

- Study/test only (D-106); fake data only; real Drive/Backblaze never contacted.
- RTO on real data not yet measured (do one timed restore on the real server before go-live).
- Attachments uploaded after the last full backup are not restored (≤ 6 h).
- The stream is asynchronous (see RPO). Until a second host exists, the "seconds" RPO does not cover losing the whole server.
- Segments are not compressed (MariaDB `log_bin_compress` would change the event types the checker reads; not built, not tested).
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

