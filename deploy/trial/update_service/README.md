# The server half of «ركّب التحديث»: draft for the build thread to review, commit under deploy/trial/update_service and lab-test

NOT installed on the trial copy. Installing it there needs مايكل's own yes at that time.
## Tests (29 Dec 2026)
Logic, fakes only: `python3 -m unittest test_service` = 44 pass.
Real run in the server thread's own workspace (x86 container, full lab copy with fake data, from ba65007; scripts in real-run/). REAL: containers, database,
dump, bootstrap.sh, trial_up.sh, go_back(). STUBS: GitHub's answers, apt, systemd, firewall, SSH, Caddy/HTTPS.
"Same" = tables, sales count and sum, ledger rows, users, password hashes, languages, custom fields, doctypes, program code, apps.txt, login 200.
| case | result |
|---|---|
| no room for the backup: refused, open again, same | PASS |
| fails after the new program and tables went in: returned, same | PASS (341 s) |
| migration deletes 50 sales, then fails: returned, the sales are back, same | PASS (281 s) |
| version adds an app, changes every price, fails: returned, same; only an unused folder apps/paris_extra stays in the containers, not in apps.txt | PASS (436 s) |
| the new program's hooks.py is damaged, then fails: returned, same | PASS (364 s) |
| everything killed in the middle of the install, start as after a reboot, next run: returned, same | PASS |
| good install ba65007 -> a8ccbf1 | PASS (172 s) |
| dump damaged before going back: stuck, closed, nothing dropped (870 tables); opened by hand: closed again; bootstrap by hand: mark clears | PASS |
| page + service together at 76aefdf: press by the owner over HTTP | FAIL: every press is EXPIRED (site time read as UTC, 2 hours off) |
| the same with proposed-fix-trial_update-time-zone.diff (on ea489b4): press -> done; press on a bad version -> returned, row back, not started again | PASS |
NOT TESTED: systemd timer and unit, a real reboot, Caddy, GitHub's real answers, Arm, the page in a phone's browser, "failed twice" in a real run.
## After the independent review (29 Dec, second real run, from 7296c0d = ea489b4 + time-zone fix)
| review point | change | result |
|---|---|---|
| 1 "untouched" can be wrong | go_back() always does the whole way | PASS: no mark, commit unchanged, code changed + 50 sales deleted -> returned, same (228 s) |
| 2 a reboot opens half-new code | paris-trial.service gets the ExecStartPre below; the service starts the program itself after a cut | PASS: killed mid-install, boot unit blocked, site closed -> returned, same (195 s). PASS: cut during the backup, containers down -> started, refused, same. systemd itself NOT TESTED |
| 3 configurator wait | 180 s, then the step fails | runs in every case above |
| 4 failed twice | refused in check() too | PASS (seen in the real run) |
| 5 time limit | unit 6 h; every step has its own limit | sum of the limits is about 5 h |
| 6 load and dump | 30 minutes each, then killed | logic test |
| 7 another image | image of every container compared first: different = stuck, closed, nothing dropped | PASS |
| found while testing 7 | containers made new have lost the apps' code: put back in two rounds | PASS: returned, same (361 s) |
Good install with the final code: PASS (204 s). The final service.py ran the good install, containers-made-new and other-image cases; the other rows ran before the last change (images, two rounds).

## After review 1 of the repo version (30 Dec, third real run, base = paris-update-svc 6165338 + proposed-going-back-flag.diff)
| point | change | result |
|---|---|---|
| 1, 11 scheduler on the restored data, and during the dump | pause_scheduler is set after the site closes and stays until the old code is back (or the update ended) | PASS: watched every second: paused whenever closed, until the old code was in; on again at the end |
| 2 config files | site_config.json and common_site_config.json are copied at dump time and put back | PASS: a key the bad version added was gone |
| 3 going back without internet | PARIS_GOING_BACK=1 to server_setup.sh (apt skipped) and trial_up.sh (https check becomes a note): needs the diff. The apps' build package flit_core is fetched into the containers BEFORE anything closes; no internet then = refused | PASS: https and apt cut off right after the failed install -> returned, same (320 s). PASS: package not fetchable -> refused, nothing closed |
| 4 the service replaces itself | done: service.py.next is taken if Python can read it; otherwise and after going back it is dropped | PASS: replaced after a good install, kept after going back |
| 5 links in ubuntu's folders | open flag, .trial_commit and the mark are written as ubuntu | runs in every case |
| 6 automatic server updates | a request waits while dpkg is locked; the two apt timers are stopped for the time of an update (a reboot starts them again) | PASS for the lock; timers are a stub here |
| 7 cut right after going back | open + no mark = recorded as returned | logic test only |
| 8 bootstrap.sh by hand in the gap | going back waits up to 10 minutes for the lock | logic only |
| 10 server name | hidden in `detail`; passed through the environment | logic test |
| asked: does the time limit reach the children under sudo's pty | yes: all children gone, lock free | PASS |
Also PASS with this code: good install (187 s); killed mid-install with the containers down -> returned, same (206 s).
NOT TESTED: systemd, a real reboot, Caddy, GitHub's real answers, Arm, the real download of flit_core, a phone's browser.
Known: a pause_scheduler that was set by hand before an update is taken off by it.

## After review 2 of the repo version (30 Dec, fourth real run, base = paris-update-svc e84cea2 + proposed-copy-only.diff)
| point | change | result |
|---|---|---|
| 1 start after a cut without internet | cut() always starts with PARIS_GOING_BACK | PASS: cut in the backup, containers down, https cut off -> started, refused, same |
| 2, 3 flit_core | one exact wheel (3.12.0, sha256 in service.py) on the server's disk, checksum checked at every use, installed with --no-index where it is missing, also while going back | PASS: really downloaded; all program containers made new, the package removed, internet cut -> returned, same (390 s) |
| 4 apt after a cut | quiet_apt() in install() (5 minutes, then BUSY) and cut() (30 minutes, then on); also sees the running apt services, not only the lock | logic test; systemctl is a stub |
| 5 jobs left paused | `unpause` mark, tried every minute | logic test |
| 6 installed version without the way back | refused REBUILD_REFUSED: PARIS_GOING_BACK in both scripts and APP_COPY_ONLY in app_runtime.sh must be there | logic test; the real runs passed this check |
| 7 service.py.next | read once, compiled, written with fsync, replaced | PASS in the good install |
| 9 config files | read back: content, owner, mode must be equal, else the step fails | runs in every case above |
| 10 one app migrating beside the failed version of another | every app's code first (APP_COPY_ONLY=1), then the migrations | PASS: order in the log is copy, copy, migrate, migrate |
| 11 IPv6 | hidden | logic test |
| 12 | paused(), checksum, addresses have tests; the rest only runs for real | |
Also PASS with this code: good install (199 s); killed mid-install with the containers down -> returned, same (259 s).
In the "all containers new" run the watcher shows "on" once in the middle: it also prints that when the backend container does not exist for a moment.
NOT TESTED: systemd, a real reboot, whether apt-daily fires at boot, Caddy, GitHub's real answers, Arm, this image's sudoers on the server, a phone's browser.

## After review 3 (30 Dec, fifth real run; service.py only)
| point | change | result |
|---|---|---|
| 1 the wheel file is asked for although every container has the package | only for a container that lacks it; a container that is still starting is looked at again | PASS: file gone and internet cut -> returned, same (378 s) |
| 2 a passing fault while going back | every app's step gets a second try | PASS in the same run: one migrate failed once |
| 3 APP_COPY_ONLY in root's environment | dropped, PARIS_GOING_BACK too | logic test |
Good install: PASS (193 s). After these two runs only the "still starting" look was added: logic test and a short real check (package put back into a restarted container).
Known limits: the wheel is not checked again inside the container (the frappe user owns that environment anyway); clean() can hide harmless text that reads as an address; a systemctl
timeout fails one tick; cut() can wait 30 minutes for the server's own updates; the unpause mark overrides a pause set by hand; apt runs outside the two apt-daily services are seen only
by the lock; the systemd unit and timer files are replaced during an update; a bootstrap.sh by hand can slip in just before the service's own.

## First time on a server
The version that brings this service in goes on by hand with bootstrap.sh, as every version until now. The button works from the version after it: an installed version
without the way back is refused with REBUILD_REFUSED.

## To add
server_setup.sh, as root (nothing of it uses the ubuntu checkout after this):
    install -d -o root -g root -m 700 /var/lib/paris-update
    install -d -o root -g root -m 755 /usr/local/lib/paris-update
    install -o root -g root -m 644 "$(dirname "$0")/update_service/service.py" /usr/local/lib/paris-update/service.py
    install -m 644 "$(dirname "$0")/update_service/paris-update.service" "$(dirname "$0")/update_service/paris-update.timer" /etc/systemd/system/
    systemctl daemon-reload && systemctl enable --now paris-update.timer
  In paris-trial.service, before ExecStart (no "-" in front; the update service then starts or goes back by itself):
    (two plain ExecStartPre tests, as in the repository)
  Never `systemctl restart` or `stop` paris-update.service there: server_setup.sh runs INSIDE it during an update.
trial_up.sh, beside host_name: `bench --site frontend set-config paris_trial_update 1`.
deploy/trial/WHATS_NEW.txt: plain Arabic, updated with each group.

## Changes from the interface note
- The service's state is in /var/lib/paris-update (root only), not under /var/lib/paris-trial, which ubuntu owns.
- Going back does not use bootstrap.sh and needs no GitHub: old commit from disk, dump put back, old code into the containers, old server_setup.sh,
  `trial_up.sh --start`. Reason: bootstrap needs a program that answers and GitHub, and a broken new version may give neither.
- If the run is cut (power, reboot, 3 hours), the next run goes back; cut while going back = `stuck`.
- When `stuck` the site is CLOSED, so the program cannot show the text: the open page itself should say «كلّم كلود» after about 20 minutes with no answer.
- A backup that fails: nothing was changed, the site opens again, `refused` + `BACKUP_FAILED`.
- pending() is called about once a minute; please keep it to one light query.

## Repair by hand after `stuck`
Log: /var/lib/paris-update/logs. Dump: /var/lib/paris-update/dumps. If the program answers on 127.0.0.1:8080: run bootstrap.sh by hand to a good end; the `stuck` mark then clears by itself.
If it answers 500 because the apps' code is missing: first, as ubuntu, `bash scripts/app_runtime.sh apps/<app> <app>` for every app, twice over (the first round may fail), then bootstrap.sh.
A reboot while `stuck` does not start the program (ExecStartPre): start it with `trial_up.sh --start` as ubuntu; the service closes the site again within a minute.

## For the reviewer to look at hard
1. go_back(): it drops and reloads the database. Order, and what happens when an app was ADDED by the failed version (left-over folder, apps.txt).
2. The fake daily sales: topup.sh runs in a normal update, not in `--start`, so after going back yesterday's may be missing until the next update.
3. The checkout's scripts run as root exactly as today; the service adds a trigger, not a new right. Whoever can push to paris-trial-host decides what runs.

## Answers to the build thread's review (29 Dec)
1. The dump is read whole right after it is made and again before anything is stopped or dropped (gzip end, header names this database, 100+ tables, ends with "Dump completed").
2. The database name is checked again before it goes into SQL.
3. `git clean -ffd` on those folders is the line bootstrap.sh already runs on every update; without -x it leaves ignored files (data/out, lab_state, .demo_ready). Not listed on the server itself.
4. Uploaded files are not in the dump. The site is closed from before the dump until after going back, so none can be added in between by people.
5. Power cut: see review point 2 above.
