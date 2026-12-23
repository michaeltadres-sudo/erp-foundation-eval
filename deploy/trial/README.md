# Trial copy on Oracle (TRIAL-HOST, D-135): what is ready, what is missing, who does it

Ready on branch `paris-trial-host` (Duet thread, 23 Dec):
- `server_setup.sh`: hardening (SSH key only, no root login), automatic security updates, firewall with only 22/80/443 open from outside and the
  program's port 8080 closed even though Docker publishes it, 4 GB swap, Docker, Caddy with a free Let's Encrypt certificate on `<ip>.sslip.io`.
- `trial_up.sh`: the same Owner Lab stack and fake data as paris-lab (ERPNext 16.60.0 images exist for Arm), the passkey origin and host name set
  to the server's https name, the Gemini key through stdin only; `--rebuild` starts again from scratch.
- `Caddyfile.tmpl`, and `trial-deploy.yml.draft`: the deploy workflow (by hand, and by itself after owner-lab passes on paris-lab).

Checked here: shell syntax, the YAML parses, the Arm images exist (frappe/erpnext v16.60.0: amd64 and arm64). NOT tested: a real Oracle
server (none exists yet). The first run on the real server is the test; its CHECK lines decide.

Missing, and who:
1. **Michael** (Part A, with the main chat): the Oracle account, one A1.Flex server (2 OCPU, 12 GB, Ubuntu 24.04 Arm, 100 GB), and in the
   server's network "security list" two more ingress rules: TCP 80 and TCP 443 from 0.0.0.0/0 (Oracle opens only 22 by default).
2. **Michael**: three repo secrets at https://github.com/michaeltadres-sudo/erp-foundation-eval/settings/secrets/actions:
   `TRIAL_SSH_KEY` (the private key file's text), `TRIAL_HOST` (the server's public IP), and optionally `GEMINI_API_KEY`.
   Never in any chat.
3. **Someone allowed to write workflows** (his other Claude, or Michael): copy `trial-deploy.yml.draft` to `.github/workflows/trial-deploy.yml`
   on paris-lab, and merge `paris-trial-host` into paris-lab. The Duet thread cannot write workflows.
4. **Michael's decision** before the first run: how he receives his first owner login. The lab writes random passwords and the owner's
   authenticator key to a file on the server only, which he cannot open from a phone. Options:
   a) he sets his own owner password as one more secret (`TRIAL_OWNER_PW`), and the owner's second factor is enrolled on the phone through
      the program's own first-device window (the production path, D-065) - needs a small change in lab_up.sh, then tested on paris-lab;
   b) the deploy run puts the logins in the run's private summary once (visible to anyone with access to the repo; against "secrets never in
      logs", so not recommended).
5. **Next, after the first run**: an update that keeps the logins and the data instead of a full rebuild (today every automatic deploy rebuilds,
   about an hour on 2 Arm cores, with new fake data and new passwords).
