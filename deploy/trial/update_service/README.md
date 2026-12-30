# The server half of «ركّب التحديث»: draft for the build thread to review, commit under deploy/trial/update_service and lab-test

NOT installed on the trial copy. Installing it there needs مايكل's own yes at that time.
## Tests (29 Dec 2026)
Logic, fakes only: `python3 -m unittest test_service` = 32 pass.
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

## To add
server_setup.sh, as root (nothing of it uses the ubuntu checkout after this):
    install -d -o root -g root -m 700 /var/lib/paris-update
    install -d -o root -g root -m 755 /usr/local/lib/paris-update
    install -o root -g root -m 644 "$(dirname "$0")/update_service/service.py" /usr/local/lib/paris-update/service.py
    install -m 644 "$(dirname "$0")/update_service/paris-update.service" "$(dirname "$0")/update_service/paris-update.timer" /etc/systemd/system/
    systemctl daemon-reload && systemctl enable --now paris-update.timer
  In paris-trial.service, before ExecStart (no "-" in front; the update service then starts or goes back by itself):
    ExecStartPre=+/usr/bin/test ! -e /var/lib/paris-update/current.json -a ! -e /var/lib/paris-update/stuck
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
