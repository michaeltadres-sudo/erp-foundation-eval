# PARIS ERP: production transfer runbook (CI-2, design D-053 section 7)

> **REHEARSE ON STAGING FIRST. PRODUCTION ONLY WITH MICHAEL'S APPROVAL.**
> Nothing in this file has been run on production, and nothing here may be. Every section is first run on a throw-away staging server built from the same release-candidate (RC) image, with synthetic data, including the restore. A step that was not rehearsed is not allowed on production. Production deployment and any production data change are reserved for Michael (D-038, D-053, master plan section "reserved decisions").

Status: written on branch `paris-ci` together with the integration CI (`.github/workflows/integration-ci.yml`, `scripts/release/`). The commands are exact but were **not yet executed on a server**: the staging rehearsal (section 12) is what turns this text into a proven procedure. Where a command comes from frappe_docker, the source file is named; the frappe_docker commit is pinned (`cf568a829790ef658d232daa75457dadf4e1ecc9`).

## 0. ملخص للمالك

1. الصورة اللي هتشتغل في التشغيل الفعلي هي نفس الصورة اللي اتجرّبت: صورة Docker واحدة بتتحدد بالبصمة (digest) المكتوبة في ملف الـ manifest، مش بالاسم. مفيش بناء جديد للإنتاج.
2. الخطوات كلها بتتجرّب الأول على سيرفر تجريبي (staging) ببيانات وهمية، وبتشمل النسخة الاحتياطية والاسترجاع منها.
3. اللي بتعمله انت بنفسك: تعيين حساب المالك، تفعيل التحقق بخطوتين، وتسجيل الجهاز (القسم 7). مفيش فني بيعمل ده بدالك.
4. مفيش حاجة بتتعمل على الإنتاج غير بموافقتك، وكل مرحلة بتتسجل في سجل التغييرات.

## 1. What is deployed, and what must be in hand

| Item | Where it comes from |
|---|---|
| RC manifest `RC-manifest.json` | artifact `rc-manifest` of the integration-CI run (later committed as `release/RC-<n>.json` on `paris-integration`) |
| RC image, **by digest** | `rc_image.ghcr.pull_by_digest` in the manifest, e.g. `ghcr.io/michaeltadres-sudo/paris-erp@sha256:<64 hex>` |
| Commit of the RC | `source.commit` in the manifest (= the integration commit of build n) |
| Pinned upstream | Frappe v16.60.2, ERPNext v16.60.0, MariaDB 11.8, Redis 8.6 (compose files of the pinned frappe_docker commit) |
| Evidence | all four suite workflows green, upgrade test and rollback test green, independent review report: `suites`, `upgrade_test`, `rollback_test`, `verdict` in the manifest |
| Michael's approval | for staging: not needed (synthetic data). For production: written approval of this exact digest |

Stop conditions: `verdict.ready_for_independent_review` is false, the digest in the manifest is empty, or the image you pulled has another digest than the manifest. If the image could not be pushed to a registry (`rc_image.pushed_ghcr` false), build it on the staging host from the recorded recipe (section 3.2) and compare the digest with the manifest before going on; document the comparison.

Placeholders used below (replace them before running a command): `<SITE>` the site name (the domain, e.g. `erp.example.com`), `<DIGEST>` the `sha256:` digest, `<COMMIT>` the RC commit, `<OWNER>` the registry owner (`michaeltadres-sudo`).

## 2. Server (staging and production alike)

Ubuntu LTS server in the hosting account that Michael owns (D-041 E.5). Admin access follows D-041: owner-held credentials, no technician shell on production.

```bash
# 2.1 Docker engine and compose plugin: follow https://docs.docker.com/engine/install/ubuntu/ (apt repository method), then:
docker --version && docker compose version
# 2.2 Firewall: only SSH, HTTP, HTTPS. The database (3306), Redis (6379) and the backend (8000, 9000) are never published.
sudo ufw default deny incoming && sudo ufw allow OpenSSH && sudo ufw allow 80/tcp && sudo ufw allow 443/tcp && sudo ufw --force enable
# 2.3 A deploy folder
sudo mkdir -p /srv/paris && sudo chown "$USER" /srv/paris && cd /srv/paris
```

DNS: an `A` record `<SITE>` pointing at the server (needed for Let's Encrypt in section 4). Staging may use the no-proxy override and an SSH tunnel instead (4.3).

## 3. The image, by digest

### 3.1 Pull and check

```bash
cd /srv/paris
# The package is private by default: log in with a token of the owner that has only the read:packages scope
# (the owner creates it; never paste it in a chat or a file in git).
echo "$GHCR_READ_TOKEN" | docker login ghcr.io -u <OWNER> --password-stdin
docker pull ghcr.io/<OWNER>/paris-erp@<DIGEST>
# The digest the registry reports must be the digest in the manifest:
docker image inspect ghcr.io/<OWNER>/paris-erp@<DIGEST> --format '{{index .RepoDigests 0}}'
# The image says which commit it was built from, and holds the versions that were tested:
docker image inspect ghcr.io/<OWNER>/paris-erp@<DIGEST> --format '{{index .Config.Labels "org.opencontainers.image.revision"}}'   # = <COMMIT>
docker run --rm --entrypoint bash ghcr.io/<OWNER>/paris-erp@<DIGEST> -c 'cd /home/frappe/frappe-bench && ls apps && bench version'
# expected apps: erpnext frappe paris_erp ; bench version: frappe 16.60.2, erpnext 16.60.0, paris_erp <version>
```

### 3.2 If the image is not in a registry (build from the recorded recipe)

The recipe is `rc_image.recipe` in the manifest and `scripts/release/build_rc_image.sh` (frappe_docker `images/custom/Containerfile`, `apps.json` passed as the BuildKit secret `apps_json`). On the build host:

```bash
git clone https://github.com/michaeltadres-sudo/erp-foundation-eval && cd erp-foundation-eval && git checkout <COMMIT>
TARGET=<COMMIT> REPO_URL=https://github.com/michaeltadres-sudo/erp-foundation-eval GHCR_OWNER=<OWNER> PUSH=no scripts/release/build_rc_image.sh
# prints the image id and writes /tmp/release/rc_image.json; compare image_id and local_registry_digest with the manifest.
```

A rebuild is **not** guaranteed to give the same digest (build timestamps, unpinned base image `python:3.14-slim-trixie`, package index state). If the digest differs, the rebuilt image is a new candidate: it needs its own integration-CI run. Do not put it on production under the old manifest.

## 4. Compose project and configuration

```bash
cd /srv/paris
git clone https://github.com/frappe/frappe_docker && cd frappe_docker
git checkout cf568a829790ef658d232daa75457dadf4e1ecc9      # the pinned commit (detached HEAD is expected)
```

### 4.1 Environment file (secrets stay on the server, mode 600, never in git)

```bash
umask 077
cat > rc.env <<'ENVFILE'
ERPNEXT_VERSION=v16.60.0
CUSTOM_IMAGE=ghcr.io/<OWNER>/paris-erp
CUSTOM_TAG=<COMMIT>
PULL_POLICY=missing
DB_PASSWORD=REPLACE_WITH_A_GENERATED_PASSWORD
LETSENCRYPT_EMAIL=<owner email for certificate notices>
SITES_RULE=Host(`<SITE>`)
GUNICORN_WORKERS=2
GUNICORN_THREADS=4
ENVFILE
# generate the database password and put it in the file (no quotes, no / + = characters):
sed -i "s/^DB_PASSWORD=.*/DB_PASSWORD=$(openssl rand -base64 24 | tr -d '/+=')/" rc.env
chmod 600 rc.env
# then edit <OWNER>, <COMMIT>, <SITE> and the e-mail in the file (nano rc.env)
```

Keep a copy of `rc.env` (the database root password is in it) in the owner's password manager. Without it a restore on a new server needs a new root password and a manual user fix.

### 4.2 Pin every service to the digest

The frappe_docker compose file builds the image name from `CUSTOM_IMAGE` and `CUSTOM_TAG` (a tag). A tag can be moved; a digest cannot. This override replaces it by the digest for every service that runs the app:

```bash
cat > rc-digest.yaml <<'YAMLFILE'
services:
  configurator: { image: "ghcr.io/<OWNER>/paris-erp@<DIGEST>" }
  backend:      { image: "ghcr.io/<OWNER>/paris-erp@<DIGEST>" }
  frontend:     { image: "ghcr.io/<OWNER>/paris-erp@<DIGEST>" }
  websocket:    { image: "ghcr.io/<OWNER>/paris-erp@<DIGEST>" }
  queue-short:  { image: "ghcr.io/<OWNER>/paris-erp@<DIGEST>" }
  queue-long:   { image: "ghcr.io/<OWNER>/paris-erp@<DIGEST>" }
  scheduler:    { image: "ghcr.io/<OWNER>/paris-erp@<DIGEST>" }
  migrator:     { image: "ghcr.io/<OWNER>/paris-erp@<DIGEST>" }
YAMLFILE
# replace <OWNER> and <DIGEST> in the file by the real values (the heredoc is quoted: nothing was substituted), then check:
grep -c '<' rc-digest.yaml        # must print 0
```

The command line used from here on (a shell variable, so every step uses the same set of files):

```bash
cd /srv/paris/frappe_docker
export DC="docker compose --project-name paris --env-file rc.env -f compose.yaml -f overrides/compose.mariadb.yaml -f overrides/compose.redis.yaml -f overrides/compose.https.yaml -f overrides/compose.migrator.yaml -f rc-digest.yaml"
$DC config | grep -E 'image:' | sort | uniq -c        # every app service must show @<DIGEST>; db and redis show their own pinned tags
```

### 4.3 Staging without a domain

Replace `overrides/compose.https.yaml` by `overrides/compose.noproxy.yaml` in `DC` and reach the site through an SSH tunnel (`ssh -L 8080:localhost:8080 <staging host>`), with `FRAPPE_SITE_NAME_HEADER=<SITE>` set in `rc.env` so the site name does not depend on the host header.

### 4.4 The address the app sees (important for `admin_login_ips`)

PARIS reads the client address as `frappe.local.request_ip`, i.e. what the proxy passes on (docs/PARIS_WP3_ROLLBACK.md section 4). Behind Traefik the frontend container must trust the proxy's forwarded header, otherwise every request looks like it comes from the proxy and `admin_login_ips` cannot work as intended. The variables are in the frontend service of `compose.yaml` (`UPSTREAM_REAL_IP_ADDRESS`, `UPSTREAM_REAL_IP_HEADER`, `UPSTREAM_REAL_IP_RECURSIVE`). **Rehearse on staging**: sign in as Administrator from an address that is not in the list and from one that is, and read the `ip` column of the `PARIS Audit Log` rows; set the variables so that the real client address is what is logged. Do not go to production before the logged address is the real one.

## 5. Start the stack and create the site (NEW site)

```bash
$DC up -d db redis-cache redis-queue configurator && sleep 20
$DC ps                                   # db healthy, configurator exited 0
$DC up -d backend frontend websocket queue-short queue-long scheduler proxy
```

### 5.1 Create the site with ERPNext, then the PARIS app

```bash
DBROOT=$(grep '^DB_PASSWORD=' rc.env | cut -d= -f2)
read -rsp "Administrator password for the new site (typed here, not stored in a file): " ADMINPW; echo
$DC exec backend bench new-site <SITE> --mariadb-user-host-login-scope='172.%.%.%' --db-root-password "$DBROOT" --admin-password "$ADMINPW" --install-app erpnext --set-default
$DC exec backend bench --site <SITE> install-app paris_erp
unset ADMINPW DBROOT
$DC exec backend bench --site <SITE> list-apps          # frappe, erpnext, paris_erp
$DC exec backend bench --site <SITE> migrate            # must report no pending patches and exit 0
```

`install-app` records every patch in `patches.txt` as already applied (the schema is created by the app's doctypes), so a new site starts with one `Patch Log` row per patch (section 9.1 checks it).

### 5.2 Site configuration

Only the keys the manifest lists under `required_site_config_keys` are PARIS keys. Set them with bench (it writes `sites/<SITE>/site_config.json`):

```bash
# addresses from which the Administrator account may sign in besides the server itself; one entry per address or network. Empty = the server only.
$DC exec backend bench --site <SITE> set-config admin_login_ips "<owner office or VPN address>"
# paris_ci_mode (CI fault injection) must NEVER be set on a production site. Check it is absent:
$DC exec backend bench --site <SITE> execute frappe.get_site_config | tr ',' '\n' | grep -c paris_ci_mode      # must print 0
```

Optional (can only make the owner step-up shorter): `paris_stepup_window`, `paris_stepup_ticket` (seconds).

The site's `encryption_key` is created on first use and protects stored secrets (2FA seeds, API secrets). **Back up `sites/<SITE>/site_config.json` together with every database backup**: a restore without the key cannot decrypt them. It is in the sites volume (`/home/frappe/frappe-bench/sites/<SITE>/site_config.json` in the backend container); Frappe also writes `-site_config_backup.json` next to each database backup.

### 5.3 Company set-up

The set-up wizard and the real company data are done by Michael / the lead in the browser under the approved procedure; they are not part of this runbook's automation. On **staging only**, the synthetic company of the CI is created with the same call as `scripts/erpnext_setup.sh`:

```bash
# STAGING ONLY, synthetic company
$DC exec backend bench --site <SITE> execute frappe.desk.page.setup_wizard.setup_wizard.setup_complete --kwargs "{'args': {'currency': 'EGP', 'full_name': 'Test Admin', 'company_name': 'TEST PARIS GROUP', 'timezone': 'Africa/Cairo', 'company_abbr': 'TPG', 'country': 'Egypt', 'fy_start_date': '2026-01-01', 'fy_end_date': '2026-12-31', 'language': 'English', 'company_tagline': 'Testing', 'email': 'test.admin@example.com', 'password': '<throw-away password>', 'chart_of_accounts': 'Standard'}}"
```

### 5.4 Verify that the stack answers

```bash
curl -s https://<SITE>/api/method/ping            # {"message":"pong"}
$DC exec backend bench version                    # frappe 16.60.2, erpnext 16.60.0, paris_erp
```

## 6. EXISTING site: backup, migrate, rollback point

Use this instead of section 5.1 when a site already runs an earlier RC (or the staging copy of it). It is the procedure the upgrade test of the integration CI runs (`scripts/release/upgrade_rollback.sh`), with the compose migrator service of frappe_docker (docs/11-how-to/11-automate-site-migrations.md).

```bash
cd /srv/paris/frappe_docker
# 6.1 Pause users (maintenance mode) and write the rollback point
$DC exec backend bench --site <SITE> set-maintenance-mode on
$DC exec backend bench --site <SITE> backup --with-files
$DC exec backend bash -c 'ls -lt sites/<SITE>/private/backups | head -6'    # note the files: -database.sql.gz, -files.tar, -private-files.tar, -site_config_backup.json
# 6.2 Copy the backup OFF the server before going on (section 8.2), and write its sha256 in the change record
$DC exec backend bash -c 'cd sites/<SITE>/private/backups && sha256sum $(ls -t | head -4)'
# 6.3 Keep the previous image digest for the rollback
cp rc-digest.yaml rc-digest.previous.yaml && cp rc.env rc.previous.env
# 6.4 Edit rc-digest.yaml and rc.env to the NEW digest and commit id, then
$DC pull configurator migrator
$DC run --rm -T -e MIGRATE_SITES=true migrator       # must print "[migrator] Migrating all sites" and exit 0
$DC up -d --force-recreate backend frontend websocket queue-short queue-long scheduler
# 6.5 Check the migration (section 9.1) and run the verification (section 9), then
$DC exec backend bench --site <SITE> set-maintenance-mode off
```

Nothing is changed by hand in the database: every schema or data change is a `paris_erp` patch in `patches.txt` (design section 5). Each patch carries a documented rollback (inverse patch or this restore).

### 6.6 Rollback after a failed migration or a failed verification

```bash
# a) the previous image back, b) the database back to the backup of 6.1
cp rc-digest.previous.yaml rc-digest.yaml && cp rc.previous.env rc.env
$DC up -d --force-recreate backend frontend websocket queue-short queue-long scheduler
DBROOT=$(grep '^DB_PASSWORD=' rc.env | cut -d= -f2)
B=sites/<SITE>/private/backups/<timestamp>          # the common prefix of the four files written in 6.1
$DC exec backend bench --site <SITE> restore $B-database.sql.gz --with-public-files $B-files.tar --with-private-files $B-private-files.tar --db-root-username root --db-root-password "$DBROOT" --force
$DC exec backend bench --site <SITE> clear-cache && $DC restart backend frontend websocket queue-short queue-long scheduler
# c) prove it: ping, bench version shows the previous paris_erp, the Patch Log equals the one recorded before (9.1), then
$DC exec backend bench --site <SITE> set-maintenance-mode off
```

Restore replaces the whole database: everything entered after the backup is lost. This is why section 6.1 sets maintenance mode first; if users worked on the site between 6.1 and the rollback, losing that work is a decision for Michael. The audit chain after a restore continues from the restored rows; record the restore (time, backup file, reason) in the ledger.

## 7. Owner steps: done by Michael himself

D-041 and D-046/D-047: the owner account, the second factor and the device are set up by the owner, not by an operator. The server-side commands that exist are in `docs/PARIS_WP3_ROLLBACK.md` (mode switch section 2, lock-out recovery section 3, Administrator sign-in section 4). The order on a new site:

1. Administrator signs in once (from the server, or from an address listed in `admin_login_ips`) and designates the **owner account** in `PARIS Settings > Owner account` (until an owner exists, Administrator is the owner, D-033).
2. The owner signs in with that account, enrols the authenticator app (2FA) and, where the app offers it, registers the device.
3. The owner switches `PARIS Settings > Access guard mode` to `enforce` with a reason (docs/PARIS_WP3_ROLLBACK.md section 2.1), or the lead does it from the bench with Michael present (section 2.2). `audit` is the default after install.
4. Second-person recovery for the owner account (Beshoy, D-043 / OD-16) is **not available yet**: until it exists the bench on the server is the only recovery path; keep the server credentials with Michael.

Do not enter real users or real data before steps 1 to 3 are done.

## 8. Backups and the restore drill

### 8.1 Backup schedule (frappe_docker docs/11-how-to/04-create-backups.md)

```bash
# nightly database + files backup inside the running backend container
crontab -e
# add this one line (one line in the crontab):
# 15 2 * * * cd /srv/paris/frappe_docker && docker compose --project-name paris --env-file rc.env -f compose.yaml -f overrides/compose.mariadb.yaml -f overrides/compose.redis.yaml -f rc-digest.yaml exec -T backend bench --site all backup --with-files > /dev/null 2>&1
```

Frappe keeps the newest 3 backups per site by default (`backup_limit` in the site config); for 7 daily copies: `bench --site <SITE> set-config backup_limit 7`.

### 8.2 Off-site and encrypted

Backups hold personal and financial data: they never leave the server unencrypted.

```bash
# on the server, after a backup: encrypt with the owner's public key (age) and copy to storage the owner controls
sudo apt-get install -y age
docker cp paris-backend-1:/home/frappe/frappe-bench/sites/<SITE>/private/backups /srv/paris/backup-out
tar -C /srv/paris -c backup-out | age -r <owner age public key> > /srv/paris/paris-$(date +%F).tar.age
sha256sum /srv/paris/paris-$(date +%F).tar.age
# then copy the .age file (and nothing else) off the server to storage the owner controls
# (frappe_docker's backup job in docs/11-how-to/04-create-backups.md shows restic with an S3 bucket as an alternative)
```

The age private key and the `rc.env` secrets are held by the owner, not on the server. The site's `site_config.json` (encryption key) is inside the backup folder as `-site_config_backup.json`.

### 8.3 Restore drill (on staging, on a schedule, and before the first production go-live)

1. Build a fresh staging stack (sections 2 to 5.1, without the company wizard).
2. Decrypt and put the backup files in `sites/<SITE>/private/backups/` of the backend container (`docker cp`).
3. Restore as in 6.6 b), then `bench --site <SITE> migrate` only if the image is newer than the backup.
4. Prove it: run the probe and compare with the one taken before the backup:

```bash
# from a clone of the repository at <COMMIT>; prints one "PROBE {json}" line: save it as before.json (before the backup) and after.json (after the restore)
$DC exec -T backend bash -c 'cd /home/frappe/frappe-bench/sites && ../env/bin/python - <SITE>' < scripts/release/site_probe.py
python3 scripts/release/compare_probe.py before.json after.json restore      # every line must say PASS
```

(Strip the leading `PROBE ` from each line before saving it as JSON.) Record: backup file names and sha256, restore time, probe comparison, who did it.

## 9. Verification

### 9.1 After a new site or a migration (read-only)

```bash
$DC exec backend bench --site <SITE> list-apps
$DC exec backend bench version
# every patch of the RC applied exactly once (the probe prints the Patch Log of paris_erp as "patches": {name: rows}):
$DC exec -T backend bash -c 'cd /home/frappe/frappe-bench/sites && ../env/bin/python - <SITE>' < scripts/release/site_probe.py
# compare with the patch list of the manifest (patches[*].patch): every name present with the value 1, none missing, none twice
$DC exec backend bench --site <SITE> execute paris_erp.alias_scan.report            # read-only: NONE expected (every alias of a guarded function is guarded)
```

### 9.2 Security scans that are read-only on production

```bash
# D-032 (1): aggregate / onload scan of the installed Frappe, ERPNext and paris_erp, compared with the baseline of the RC
$DC exec -T backend bash -c 'cd /home/frappe/frappe-bench/apps && python3 - . frappe erpnext' < tests/paris/scan_aggregates.py > /tmp/scan.json
python3 tests/paris/aggregate_scan_check.py /tmp/scan.json
```

### 9.3 Suites: staging only

The suites in `tests/` create users, sales and shifts (synthetic) and assume `http://localhost:8080`, the CI's Administrator password (`ERP_ADMIN_PW` overrides it) and, for some, `docker compose -f frappe_docker/pwd.yml` from the repository root (`COMPOSE` overrides it). They are run on **staging only, never on production**, on the staging host itself (copy the repository at `<COMMIT>` there; the staging site name must be reachable as `localhost:8080`, see 4.3):

```bash
ERP_ADMIN_PW='<staging admin password>' python3 tests/erpnext_load.py        # synthetic dataset
ERP_ADMIN_PW='<staging admin password>' COMPOSE="$DC" python3 tests/paris/pos_api_test.py
ERP_ADMIN_PW='<staging admin password>' COMPOSE="$DC" python3 tests/paris/audit_pos.py
```

Some suites also hard-code the CI site name `frontend` in their `bench --site frontend` calls: on staging name the site `frontend`, or rehearse the suites through the integration CI instead (it runs exactly the same suites on the same image recipe).

On production the verification is: 9.1, 9.2, the owner signing in and doing one read-only check of each screen he cares about, and the owner confirming that the audit log shows his own sign-in with the right address.

## 10. Data load (not part of this runbook)

Loading real data (for example from Sahl) is a separate, approved import procedure in setup mode (D-032), logged, with its own rehearsal on staging and its own backup before and after. Do not start it from this runbook.

## 11. Evidence to record in the ledger for every run of this runbook

| Field | Value |
|---|---|
| Environment | staging / production |
| RC label, commit, image digest | from the manifest |
| Date, time (Cairo), operator | |
| Backup taken (file names, sha256, off-site copy done) | |
| Migration output (exit code, patches applied) | |
| Verification results (9.1, 9.2, and for staging 9.3) | |
| Restore drill result | |
| Deviations from this text | |
| Michael's approval (production only): date, what exactly he approved | |

## 12. Staging rehearsal checklist (all must be ticked before a production request)

- [ ] 3.1 image pulled by digest; digest equals the manifest
- [ ] 4.2 `$DC config` shows the digest on every app service
- [ ] 4.4 the audit log shows the real client address behind the proxy
- [ ] 5.1 new site created, patches recorded once each
- [ ] 5.2 `admin_login_ips` set, `paris_ci_mode` absent
- [ ] 6 upgrade from the previous RC on a populated staging site, then the rollback of 6.6, probe comparison PASS
- [ ] 7 owner designation, 2FA enrolment, `enforce` on, lock-out recovery of PARIS_WP3_ROLLBACK section 3 exercised once
- [ ] 8.2 encrypted off-site copy made; 8.3 restore drill on a fresh stack passes
- [ ] 9.3 suites green on staging
- [ ] the integration-CI run for this exact commit is green (manifest `verdict`)

## 13. Known limits of this version

- The commands of sections 2 to 9 have not been executed on a server yet. The CI proves the upgrade, the backup and the restore on the docker-compose test stack (stock image plus the copied app), not the custom RC image under Traefik/HTTPS, the GHCR pull, the cron job or the off-site copy.
- The RC image is built from `images/custom/Containerfile`; its base image `python:3.14-slim-trixie` and the OS packages are not pinned, so the same recipe may produce a different image later. The digest of the tested image is what is deployed.
- `paris_erp` is built into the image from a one-commit repository derived from `apps/paris_erp` (the app is not at the root of the repository). The tree hash is recorded and checked equal to the commit's `apps/paris_erp` tree.
- The GHCR package is private unless the owner changes its visibility; pulling needs a read token held by the owner.
- The owner recovery with a delay and a second person (D-043 / OD-16) does not exist yet (section 7, step 4).
