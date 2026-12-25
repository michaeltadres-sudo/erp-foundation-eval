# Trial copy on Oracle (TRIAL-HOST, D-135): the server PULLS one exact commit (23 Dec, after the key could not go to GitHub)

No key or secret in GitHub and no deploy from GitHub Actions: the server fetches one exact commit of this PUBLIC repository over HTTPS (read
only, no credential) and installs it. A later push to any branch changes nothing on the server; only a new run with a new commit id updates it.
The server's private key stays in his Oracle Cloud Shell. The server's address is never written in this repository.

## The commands (run from his Oracle Cloud Shell; <ID> = the 40-character commit id the Duet thread gives; <HOST> = the IP with dashes + .sslip.io)
1. Build (about an hour; in the background, so a closed Cloud Shell does not stop it):
   ssh ubuntu@<IP> "curl -fsSL https://raw.githubusercontent.com/michaeltadres-sudo/erp-foundation-eval/<ID>/deploy/trial/bootstrap.sh -o /tmp/bootstrap.sh && echo '<SHA256>  /tmp/bootstrap.sh' | sha256sum -c - && sudo setsid nohup env TRIAL_COMMIT=<ID> TRIAL_HOSTNAME=<HOST> bash /tmp/bootstrap.sh > /home/ubuntu/bootstrap.log 2>&1 < /dev/null &"
   (<SHA256> = the fingerprint of bootstrap.sh at <ID>, given by the Duet thread with the id: the file is checked before it runs as root)
   Progress: ssh ubuntu@<IP> tail -5 /home/ubuntu/bootstrap.log   (finished when the last line ends "DONE: https://..."; a line with STOP says why it stopped)
2. His own password (the set-up leaves the owner account, and the technical Administrator account, with random passwords stored nowhere and
   shown to nobody). HE types in his Oracle Cloud Shell one short line:   ssh -t ubuntu@<IP> paris-password
   (paris-password is put on the server by the set-up; it runs deploy/trial/pw_tty.sh at the installed commit.) It asks for the new password
   twice on the server's terminal, hidden as he types, refuses under 12 characters or two different ones, and hands it on standard input to
   deploy/trial/set_owner_password.sh, which sets it with the program's own tool inside the container and signs out his other sessions. It
   never goes on a command line, in a file, an environment variable or a log, and never through any chat or Claude session. It answers in
   plain Arabic that it worked or why not. He then signs in at https://<HOST>/login as lab.owner@test.example with that password. He can run it
   again at any time (also after a lab reset, which brings back the lab's own unknown password). Spare way, if something can be put in his
   Cloud Shell: deploy/trial/owner_password.sh as ~/pw.sh with the IP in ~/.paris_trial_ip, then  bash pw.sh  (the same, from Cloud Shell).
3. Update: step 1 again with a newer commit id, using /home/ubuntu/paris/deploy/trial/bootstrap.sh (a database backup is taken first; the data
   and his login stay; a version that would set the copy up again from scratch stops instead). Roll back = restore that backup with the older
   commit (tables only move forward), then rm /home/ubuntu/paris/lab_state/update_incomplete (else every later stop still says HALF-UPDATED),
   done by the Duet thread or his other Claude, not by hand.

## What gets installed
Hardening (SSH key only, no root login, automatic security updates), the firewall inside Ubuntu with only 22/80/443 open (kept after reboots),
Docker, Caddy (free HTTPS certificate from Let's Encrypt for <ip-with-dashes>.sslip.io, a free name that points at the server's own IP: Safari
shows a normal padlock), ERPNext 16.60.0 + paris_erp with the Owner Lab's FAKE data (300 variants, 30 days of history, one user per role), and a
start-again-after-reboot service. Until the copy is built AND the owner and technical accounts are locked, the https name shows only a holding page (503) for
everything; the program is opened as the very last step (and closed again at the start of a rebuild, kept closed after a build that stops or a
reboot in the middle of one). The site is also created with a random Administrator password, not the default "admin". The database's own
root password stays the image's default: the database publishes no port at all (only the web port, on the server itself), so it is reachable
only from inside its own containers and by someone already signed in on the server. Before the long build the HTTPS certificate is checked (a refused certificate stops in minutes). Gemini: not set (the AI page shows the ready answers).

## Not needed any more for the trial copy
The GitHub secrets (TRIAL_SSH_KEY, TRIAL_HOST, TRIAL_OWNER_PW) and the deploy workflow draft (trial-deploy.yml.draft, kept only for later).
His other Claude's only remaining step is the version pins for the program update (docs/briefs/TRIAL_HOST_workflow_steps.md, step 3).

## Earlier (push) design, kept for the record
Ready on branch `paris-trial-host` (Duet thread, 23 Dec):
- `server_setup.sh`: hardening (SSH key only, no root login), automatic security updates, firewall with only 22/80/443 open from outside and the
  program's port 8080 closed even though Docker publishes it, 4 GB swap, Docker, Caddy with a free Let's Encrypt certificate on `<ip>.sslip.io`.
- `trial_up.sh`: the same Owner Lab stack and fake data as paris-lab (ERPNext 16.60.0 images exist for Arm), the passkey origin and host name set
  to the server's https name, the Gemini key through stdin only; `--rebuild` starts again from scratch.
- `Caddyfile.tmpl`, and `trial-deploy.yml.draft`: the deploy workflow (by hand, and by itself after owner-lab passes on paris-lab).

Checked here: shell syntax, the YAML parses, the Arm images exist (frappe/erpnext v16.60.0: amd64 and arm64). NOT tested: a real Oracle
server (none exists yet). The first run on the real server is the test; its CHECK lines decide.

The repository is PUBLIC: every run log and summary is readable by anyone, so no password, key or code is ever printed (checked by the
review of 6f07cbd and its fixes). Independent review: 23 Dec, 1 High and 5 Medium, all fixed in the second commit (workflow on main; the
web port bound to 127.0.0.1 plus a guard on the outside interface; the image's rules file edited instead of saving Docker's chains; the
server's host key pinned after the first run; the tested commit deployed; keep-alive on the long SSH session; restart at boot).

Missing, and who:
1. **Michael** (Part A, with the main chat): the Oracle account, one A1.Flex server (2 OCPU, 12 GB, Ubuntu 24.04 Arm, 100 GB), and in the
   server's network "security list" two more ingress rules: TCP 80 and TCP 443 from 0.0.0.0/0 (Oracle opens only 22 by default).
2. **Michael**, by his own hand only: four repo secrets at https://github.com/michaeltadres-sudo/erp-foundation-eval/settings/secrets/actions:
   `TRIAL_SSH_KEY` (the private key file's text), `TRIAL_HOST` (the server's public IP), `TRIAL_OWNER_PW` (his own password for the trial
   copy's owner account, 12 characters or more; option (a), the working default), and optionally `GEMINI_API_KEY`. Never in any chat.
3. **His other Claude** (the Duet thread may not write workflows): the steps are in docs/briefs/TRIAL_HOST_workflow_steps.md on main.
4. **Open, later**: the owner's passkey (needed only for his sensitive owner changes; reading and selling work without it). The first-device
   window prints a one-time code on the server console only (D-065), which he cannot see from a phone; a safe way to hand it to him is a
   design change for him to decide, not built.

How updates work: a deploy after owner-lab passes on paris-lab UPDATES the copy (new code and its tables; his login, the other users and the
data stay). `--rebuild` (a box in the "Run workflow" form) starts from scratch with new fake data and new passwords for the other users. The
pinned host key lives in the workflow cache: unused for 7 days it expires and the next run records it again (trust on first use).

## Pull set-up review (23 Dec, bae9586): 1 High, 5 Medium, 6 Low
Fixed in the next commit: H1 the reset link would be refused by the program's own protection (a Guest may not reset the owner's password, and
this is right): replaced by a starting password shown once and changed by him at once; M3 one run at a time (lock) and the login step only
after the build is DONE; M4 an update that would set the copy up again from scratch stops, and a database backup comes first; M5 rollback is
restore + older commit; M6 the certificate is checked before the build; L7 the verified copy of bootstrap.sh is used after the first run;
L8 tracked folders cleaned; L9 the commit must be on paris-trial-host or paris-lab (GitHub compare); L12 setsid and no input.
Open (fake data only): the starting password passes once through the session that runs step 2 and the chat until he changes it; L10 the
session cookie is not marked Secure (HSTS is on; the frontend does not trust the forwarded https yet); L11 the client IP is the Docker
gateway's (audit rows, rate limits); sslip.io names share Let's Encrypt's weekly limit with everyone (checked before the build).

## Re-review (23 Dec, b867d59): 1 High, 2 Medium, 4 Low, fixed in the next commit
H1 the password is changed on /update-password (My Settings needs the passkey); M2 the setup number is compared before the checkout, the code
goes back to the previous commit on any failure, and a reboot (--start) never sets the copy up again; M3 the bootstrap file's fingerprint is
checked before it runs as root on the first run; L4 the containers are started before the backup; L5 every stop says why (ERR trap), apt
waits for its lock; L6 a GitHub non-answer is named as such. Not tested: the owner's change on /update-password on a real site (an owner-lab
check is a next step); the whole bootstrap on a real server (the first run is the test).

## Re-review of 53a8dd7 (23 Dec, coordinator: no password may pass through any session or the chat)
The starting-password step is removed: nothing prints a password. The first build replaces the owner's lab password with a random one that is
stored nowhere (users.json and DEMO_LOGIN.txt no longer hold it), and he sets his own with `bash pw.sh` (above). Tested: tests/paris/
test_trial_owner_password.py (fake ssh/docker: the password reaches the program only on stdin, in no argument list, file or output; under 12
and two different ones refused on both sides) and owner-lab (the script sets the owner's password on a real site, the old one stops working,
under 12 refused, the new password in no container log or lab file).

## Re-review of 4d7f34a (independent, 23 Dec)
H: nothing can be put in his Cloud Shell for him, and he cannot paste: the prompt now runs on the server (`ssh -t ubuntu@<IP> paris-password`).
M1 the lock is checked (exact answer, then the old lab password must get 401, sent to curl on stdin; else STOP) before the files are cleaned;
M2 no `sg` (it would read his password as a group password): a docker-group check with a clear message instead; M3 the old secrets-on-stdin
path is removed, the Administrator password is locked too and the owner's second-factor key is taken out of DEMO_LOGIN.txt (kept only in
lab_state/owner_totp, 600); the lab's own passwords are on a command line for a moment during the first build, before both are locked (a
one-user server; they stop working right after); M4 tests: the fake ssh runs the real remote command, the server prompt is tested on a pseudo
terminal, owner-lab also reads the bench logs. L: a trace on his user record; one temp file name per run; an Arabic hint when the server does
not answer. Not tested: the lock on a real server (it checks itself at run time and stops if the old password still works); Cloud Shell's own
terminal recording.

## Re-review of 40de18e (independent, 23 Dec): earlier findings all confirmed fixed; two Medium fixed in the next commit
M1 a lock that stopped once was never retried (the copy already counted as built): the lock now runs whenever lab_state/owner_locked is
missing, its answer is matched exactly, and the marker is written only at the very end. M2 a lab reset would bring back the lab's own owner
and Administrator passwords: the clean snapshot is taken again right after the lock. L: the Administrator's old password must get 401 too; the
spare Cloud Shell way keeps the server's own failure reason; lengths counted in characters (UTF-8); stale comments fixed; a test runs the
cleanup on a copy in the lab's real format.

## Coordinator's finding on fc759c6 (23 Dec): the default Administrator password during the first minutes of a build
Caddy forwarded the public name to the program from the start, while the site still had the default "admin" password until LAB 0. Fixed:
Caddy now serves the program only while /var/lib/paris-trial/open exists, written by trial_up.sh as its very last step (after the build, the
lock and the https names, and the check that no port is published on every interface); removed first whenever lab_state/owner_locked is
missing, and at the start of --rebuild. The certificate check before the build still works (it accepts the holding page). Second layer: the
site is created with a random Administrator password. Tested: tests/paris/test_trial_holding_page.py runs trial_up.sh with a fake build behind
the real Caddy and this Caddyfile: 503 before any build, during the build, after a build that stops, after a reboot in the middle of one and
after a rebuild that stops; the program only after a good build, at the very end.

## Review of bc6eeb1 (independent, 23 Dec): no High or Medium
L1 fixed: when a brand-new site is to be built, an old lock mark is removed first (it could have kept the program open during that build).
Noted, not changed: a manual lab reset run at the same moment as the lock could re-snapshot an earlier state (its passwords are random, not the
default); a rebuild cut by a reboot before its first step reopens the old, still locked copy. (Corrected 24 Dec, review of f2c11d2 M2: an
UPDATE that fails does NOT go back to the holding page: the site stays open, and if it failed after the new program went into the containers
the server is half-updated; see "HALF-UPDATED" below.) Not tested: Ubuntu's own Caddy package (the tests used Caddy 2.8.4).

## The easy way for his first password: a one-time page on the phone (23 Dec; his yes on a call to opening it once it passes)
1. The server thread runs on the server:  sudo paris-first-password-open   (prints the link https://<HOST>/first-password/<random part>,
   a new one each time it is run; refused until
   the copy is built, locked and open, and once the password was set through it).
2. He opens the link in Safari. It shows a 6-digit number in Arabic; he tells Claude the number (the number is not a secret).
3. The server thread runs:  paris-first-password-confirm <the number>   (answers CONFIRMED). Only the browser that shows that number gets
   the form; any other browser, or anyone who only knows the number, gets nothing.
4. He types his new password twice (hidden, 12 or more; iCloud Keychain can suggest and save one) and presses احفظ. The password goes on
   standard input to set_owner_password.sh, the page closes for good and its service stops. He signs in at https://<HOST>/login.
Limits: 3 live sessions, 10 new an hour, a session lives 30 minutes, the page closes 24 hours after it was opened. No JavaScript, no
access log (Caddy writes none; the service logs events only). The page service listens on 127.0.0.1:8091; Caddy forwards /first-password
only while /var/lib/paris-trial/first-password-open exists. Tested: tests/paris/test_trial_first_password.py and the Caddy route test in
test_trial_holding_page.py; owner-lab runs it end to end on a real site and checks the home-screen manifest, icons and Apple tags of
/paris-home (adding it to the home screen on a real iPhone is his to try: Safari, Share, Add to Home Screen, on /paris-home).

### Review of e998d6b (independent, 23 Dec): no High; fixed in the next commit
M1 anyone could fill the session slots (the path was public): each opening now has its own random link, and nobody may start a session
once one is confirmed (if the page says to wait, `sudo paris-first-password-open` again gives a new link and ends the old one); M2 the
cookie is SameSite=Lax, so a tap on the link from the Claude app keeps the same number; M3 the page runs as its own user (paris-fp) with
no Docker access, reaching the password tool only through one sudo rule (/etc/sudoers.d/paris-fp: set_owner_password.sh as ubuntu, the
password on standard input); its open file and done mark are in /var/lib/paris-trial/fp, the confirm channel in /var/lib/paris-trial/
fp-confirm (setgid, group ubuntu). L: a double tap saves once; utf-8 and no traceback around the password tool; the page closes even if its
done mark cannot be written; the confirm command refuses sudo; a visible-but-offscreen username field for iCloud Keychain. Not tested: the
sudo rule and the systemd unit themselves (no systemd here; the lab runs the same service without them), a real iPhone.

### Re-review of 34f325c (independent, 23 Dec): earlier findings fixed; no High; fixed in the next commit
M1 the open file is written in a root-only place and renamed into fp (a link put there by the page's user is replaced, never followed);
M2 a rebuild removes the done mark, so the page can be opened again for the rebuilt copy. L: a new site over an old lock mark also closes
the page; a double tap's "wait" page refreshes to the success page; no second save after a success; the password tool's time limit is
10 minutes; AF_NETLINK allowed for sudo's audit message. Not tested here (no systemd or root): the sudo rule and the unit on Ubuntu 24.04.

## A password for ONE fake cashier, and the clearer Arabic translation (24 Dec; his yes to both, through the coordinator)
Why: the owner account cannot open a shift (it holds no cashier role and is on no POS Profile), so he cannot try a sale, a return or closing a
shift; the fake cashiers' passwords are random and shown to nobody, and changing a cashier's password in the program needs the owner's
passkey or code, which the trial copy does not have set up. So the same one-time page now also sets the password of ONE fake cashier,
lab.cashier.br1@test.example (BR1), with the same protections: a random link per opening, the 6-digit number confirmed from the server,
the password on standard input only, one success closes it, 24 hours at most.
- Open:   sudo paris-cashier-password-open        (prints the link; it ends any open link, also the owner's; the owner's page is not reopened)
- Confirm: paris-first-password-confirm <number>  (the same command as for the owner)
- deploy/trial/set_cashier_password.sh sets that one user only (no argument chooses it) and refuses unless it is enabled, is not the owner and
  holds no role but PARIS Cashier. The page's user may run it as ubuntu through one more sudo rule, and nothing else.
- Each opening allows one success; it can be opened again later (for example after a lab reset, which brings back the lab's own unknown password).
- Arabic: apps/arabic_translations (the add-on tried in the lab on 19 Dec, MIT, pinned copy, see its VENDORED.md) is listed in trial/EXTRA_APPS
  after paris_erp. Overlay mode only: Frappe's and ERPNext's own files are not changed. An update installs it on the existing site
  (trial_up.sh), and a lab reset installs it again after the snapshot comes back (lab/reset.sh). A user sees Arabic when his own language is
  Arabic; the owner's was set to Arabic on 24 Dec from the server console. New lab users are still made in English.
- Tested in the Owner Lab (lab/lab_check.py): cashier_page_* (number, confirm, the form names the cashier only, saved, the cashier signs in with
  it, the old one refused, the owner's password unchanged, no role added, closed after one use, not in any log, an unknown name opens nothing,
  the tool refuses under 12), arabic_* and desk_* (installed after ERPNext and PARIS, overlay, Draft = مسودة and Item = صنف, more than 25,000
  messages, PARIS refusal codes stay first, Frappe/ERPNext translation files the same as in the stock image, the desk opens with lang="ar"
  and right to left, the PARIS pages open for an Arabic user). Not tested here: the sudo rule and the unit on the real Ubuntu server, a real
  iPhone, the update of an already built copy (the lab builds from scratch), print formats in Arabic, and our own screens still in English.

## 24 Dec, later: the daily report fix, the fake sales top-up, and the review of 987859e
- The daily report page never opened (his screenshot: [NOT_YOUR_BRANCH] for the owner): the page sent branch="" for "no choice" and the
  server refused it as a branch that is not his. Fixed on paris-trial-fix (283b00a tests, ea87d0b fix, 31a917c test set-up) and merged here.
  The page now sends no empty choice and shows the Arabic reason of a refusal; the server takes an empty value as no choice; any other
  branch is checked and logged as before. A new phone-size browser test (tests/paris/pages_phone_e2e.py, run by lab/lab_check.py) opens
  every screen each person reaches from his home page, in Arabic and English, and fails on a refusal or an error.
- Fake sales up to today:  bash deploy/trial/topup.sh  (as ubuntu in /home/ubuntu/paris; also run by every update). The same shape and tag as
  the fake history, never twice for one day, refused on any site that is not the lab or the trial copy, nothing removed (his own entries
  stay). After a lab reset the history ends where it ended at the build again: run it once more. A daily timer is possible and costs nothing,
  but it does not keep Oracle from seeing the server as idle (its rule looks at a week of CPU, network and memory use, which a few minutes a
  day do not change), so it is not set up.
- Review of 987859e (Medium fixed): the lab check now reads the cashier's roles through the User record. Lows fixed: the cashier tool is
  tested in the lab with an extra role (refused, password unchanged); the page's user (paris-fp) can reach the owner's tool only while
  the owner's password was never set through the page, and the cashier's tool only while the cashier's page is open.

## Review of f2c11d2 (independent, 24 Dec): PASS WITH FIXES; all fixed in the next commits
- M1: the page's user (paris-fp) owns its own folder (/var/lib/paris-trial/fp), so nothing there decides any more whose turn it is. `sudo
  paris-first-password-open [--cashier]` (root) writes /var/lib/paris-trial/fp-turn/turn (a root-only folder): owner or cashier, the opening id
  (sha256 of the link's random part) and the opening time. The two password tools, when called by the page's user (SUDO_USER=paris-fp), run
  only if that turn names them, is younger than 24 hours, names the opening the page's open file shows, and was not used yet; after DONE they
  write the used mark in /var/lib/paris-trial/fp-used (ubuntu's): owner-<id> or cashier-<id>, and for the owner also `owner` (his page stays
  closed until a rebuild or a lab reset). The page's service follows the same turn, and systemd ends it 24 hours after it started
  (RuntimeMaxSec). The server's own admin path (paris-password over SSH as ubuntu) and the Owner Lab are not limited by it. The guard is
  deploy/trial/fp_guard.sh; a tool without it refuses. An update over a copy whose owner password was already set through the page carries
  that over (fp/password-set -> fp-used/owner). A page opened BEFORE this update has no turn: open it again after the update.
- M2 HALF-UPDATED: trial_up.sh writes lab_state/update_incomplete (the commit) just before the first app goes in and removes it only at the end
  of a good update. While it is there, every stop prints "STOP: HALF-UPDATED: ..." with what to do: run the same update again (safe), or restore
  the backup taken at its start together with the older commit, then rm /home/ubuntu/paris/lab_state/update_incomplete (review 25 Dec, N3: a
  rollback by hand leaves the marker, and it would keep saying HALF-UPDATED). bootstrap.sh still says "the code is back on <older commit>" after a stop: that
  is the checkout on disk only, not the containers (the STOP line says so). A start after a reboot says it first, also from
  /usr/local/sbin/paris-trial-half-check (outside the checkout, run by the paris-trial unit before trial_up.sh). Check by hand:
  ls /home/ubuntu/paris/lab_state/update_incomplete  (no such file = not half-updated). One rare case the marker does not cover: when a
  container was recreated, demo_up.sh's self-heal (run before the marker is written) copies the new commit's app code into it before the marker
  exists; a stop between that self-heal and the marker (only the steps of demo_up.sh after it) is then not reported as HALF-UPDATED although that
  container already runs the new code. Running the same update again is safe in that case too.
- L1 the top-up makes fake sales only up to YESTERDAY (never today, so his own sales today as lab.cashier.br1 are not mixed with made-up ones);
  L2 one top-up at a time (lab_state/topup.lock) and its own temp names per run; L3 tested: refused, writing nothing, on any site that is not the
  lab or the trial copy; L4 a lab reset removes the pages' done marks (fp/password-set, fp/cashier-password-set, fp-used/owner), so the owner's
  and the cashier's pages can be opened again on purpose; L5 the tools and the page read the open file by one rule (tested side by side);
  L6 a password with a NUL or any control character is refused (not cut), and the cashier's success page no longer says it never opens again.
  Not changed: the trace of a cashier password set from the server stays a Comment on that user.

## Review of the first-password page (independent, 25 Dec): N1-N3 and nits fixed
- N1: a password tool claims its opening (fp-used/<who>-<id>, and for the owner fp-used/owner) after the password passed its own checks and
  before the program is reached; the claim is given back only when the run ends cleanly with nothing changed (the program is not running, or
  it answered FAILED). A run killed after the program saved leaves the opening used: the same link never saves twice.
- N2: a turn counts only when it was made after lab_state/owner_locked was last written (a --rebuild locks the new copy again), so a page opened
  on the old copy cannot set the rebuilt copy's passwords; no lock mark is no turn. A turn made in the very same second as the lock is refused
  too: open the page again.
- N3: the rollback steps above end with removing lab_state/update_incomplete; the self-heal case is written down under M2.
- Nits: the lock waits 60 seconds at most; the top-up comment says yesterday; a lab reset says the pages may be opened again only when their
  marks were removed.
