# Trial copy on Oracle (TRIAL-HOST, D-135): the server PULLS one exact commit (23 Dec, after the key could not go to GitHub)

No key or secret in GitHub and no deploy from GitHub Actions: the server fetches one exact commit of this PUBLIC repository over HTTPS (read
only, no credential) and installs it. A later push to any branch changes nothing on the server; only a new run with a new commit id updates it.
The server's private key stays in his Oracle Cloud Shell. The server's address is never written in this repository.

## The commands (run from his Oracle Cloud Shell; <ID> = the 40-character commit id the Duet thread gives; <HOST> = the IP with dashes + .sslip.io)
1. Build (about an hour; in the background, so a closed Cloud Shell does not stop it):
   ssh ubuntu@<IP> "curl -fsSL https://raw.githubusercontent.com/michaeltadres-sudo/erp-foundation-eval/<ID>/deploy/trial/bootstrap.sh -o /tmp/bootstrap.sh && sudo nohup env TRIAL_COMMIT=<ID> TRIAL_HOSTNAME=<HOST> bash /tmp/bootstrap.sh > /home/ubuntu/bootstrap.log 2>&1 &"
   Progress: ssh ubuntu@<IP> tail -5 /home/ubuntu/bootstrap.log   (finished when it ends with "DONE")
2. His password link (seconds; printed once on the console, never in a file):
   ssh ubuntu@<IP> "sudo TRIAL_COMMIT=<ID> TRIAL_HOSTNAME=<HOST> TRIAL_OWNER_LINK=1 bash /tmp/bootstrap.sh"
   It prints OWNER_USER and OWNER_LINK. He opens the link on his phone within 30 minutes, chooses his password (Frappe's own page), then signs
   in at https://<HOST>/login. The link works once; a new run makes a new one and the old one stops working.
3. Update or roll back: step 1 again with another commit id (the code changes; the fake data and the logins stay; tables follow the newer code).

## What gets installed
Hardening (SSH key only, no root login, automatic security updates), the firewall inside Ubuntu with only 22/80/443 open (kept after reboots),
Docker, Caddy (free HTTPS certificate from Let's Encrypt for <ip-with-dashes>.sslip.io, a free name that points at the server's own IP: Safari
shows a normal padlock), ERPNext 16.60.0 + paris_erp with the Owner Lab's FAKE data (300 variants, 30 days of history, one user per role), and a
start-again-after-reboot service. Gemini: not set (the AI page shows the ready answers).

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
