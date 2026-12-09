# PARIS ERP: release policy, three lanes (D-071)

Status: **review file for D-071** (the six points the decision asks for, plus risks, open questions and cost). Docs only: nothing in this file is set up, created or switched on. Code facts are taken from `paris-audit` at **65ad347**; decision facts from `docs/PARIS_MASTER_PLAN.md` and `docs/PARIS_CHANGE_LEDGER.md` on `main` (8e51975). Written 9 Dec 2026.

---

## 0. ملخص للمالك (بالمصري)

- **القرار D-071 اتسجل.** عندنا 3 حارات:
  - **الأخضر شغال دلوقتي:** الشغل على فروع التجربة وبيئة التجربة (Owner Lab) بيمشي من غير ما نستناك، بشرط الاختبارات تنجح والمراجع المستقل يوافق.
  - **الأصفر مقفول:** ما يتفتحش إلا بعد أول تشغيل حقيقي (go-live) إنت توافق عليه بنفسك. ولما يتفتح، التعديلات العادية بس هي اللي تنزل لوحدها بالليل بعد قفل المحلات، ولو حصلت مشكلة يرجع **الكود بس**، عمره ما يرجّع الداتا أو الفواتير أو الحركات أوتوماتيك.
  - **الأحمر = موافقتك إنت:** أي حاجة تلمس الصلاحيات، حساب المالك واسترجاعه، الفلوس والدرج، المخزون، سجل المراجعة، أو أي تعديل في الداتا الحقيقية أو أي تكلفة جديدة.
- **مين يقرر الحارة؟** مش الوكيل (الـ agent). سكريبت في الـ CI بيبص على الملفات اللي اتغيرت: لو لمس أي ملف من قايمة الملفات الحساسة، أو ضاف دالة جديدة مفتوحة للنت، أو صلاحية جديدة، أو patch، أو تغيير في شكل قاعدة البيانات → **أحمر أوتوماتيك**. وأي ملف جديد مش معروف = أحمر لحد ما إنت تضيفه بنفسك لقايمة.
- **حقيقة مهمة:** لما راجعنا الكود (65ad347) لقينا إن **تقريباً كل ملفات البرنامج حساسة** (فلوس، صلاحيات، مخزون، حماية). يعني حتى بعد ما الأصفر يتفتح، أغلب التعديلات هتفضل أحمر وتيجي لك. ده طبيعي في برنامج كاشير وفلوس، ومش عيب.
- **إزاي الكود يوصل للسيرفر الحقيقي؟** السيرفر هو اللي **يسحب** النسخة (pull)، مش GitHub اللي يزقها. السيرفر ما يصدقش أي نسخة إلا لو: عليها توقيع من خط الإنتاج الرسمي بتاعنا، وطالعة من فرع محمي، وكل الاختبارات والمراجعة نجحت، وفيه إثبات إن النسخة الاحتياطية اترجعت بنجاح. ولو النسخة حمرا لازم يكون عليها **موافقتك ببصمتك (passkey) من موبايلك**. غير كده بيرفضها.
- **الأسرار (كلمات السر والمفاتيح)** تفضل على السيرفر بس، عمرها ما تتحط على GitHub. الدخول على السيرفر بمفتاح معاك إنت بس، والسيرفر مفتوح للناس من باب واحد بس (HTTPS 443). النسخ الاحتياطية تتشفّر وتتحفظ برّه السيرفر، ونجرّب نرجّعها بشكل دوري.
- **التكلفة:** التصميم ده **مجاني** (أدوات مفتوحة المصدر وGitHub مجاني للمستودع العام). الحاجات اللي ليها تمن (السيرفر نفسه، مكان تخزين النسخ الاحتياطية برّه السيرفر، VPN مدفوع لو احتجنا) **مش متوافق عليها** ولازم تيجي لك بقرار منفصل.
- **المطلوب منك دلوقتي:** ولا حاجة إجباري. لما تحب، الأسئلة المفتوحة في القسم 8 (أهمها: هل نعتمد البصمة من موبايلك كتوقيع موافقتك، وهل تعمل حماية لفرع `main`).

---

## 1. Decision number and status

| Item | Value |
|---|---|
| Decision | **D-071**, 9 Dec 2026 03:09 (Michael) |
| Green lane | **ACTIVE** for test branches (`paris-audit`, `paris-integration`, `paris-trial`, `paris-study`, lab branches) and the Owner Lab / trial environments, on condition that CI and the required tests pass and each batch passes an independent review |
| Yellow lane | **INACTIVE** until the first real go-live approved by Michael and its conditions met (section 5) |
| Red lane | **Michael's approval**, batched (section 6) |
| Production deploy design | **NOT approved.** This file is the design for review; nothing is set up or activated for production before a security design review with setup plan, cost and risks |
| D-070 | Unchanged, exactly as recorded (API key in the test environment only, until 22 Dec 2026). Nothing here touches it |
| Earlier security decisions | Unchanged. D-071 only amends the merge/deploy prohibitions for TEST branches and environments (D-037, D-038, D-053, D-057, D-058, D-063, D-064, D-069 (D)). An agent may never classify a sensitive change as ordinary to avoid approval |
| Ledger | P-08 in `docs/PARIS_CHANGE_LEDGER.md` |

## 2. The fixed list of sensitive paths (red lane)

All paths below were checked to exist at `paris-audit` 65ad347 (`git ls-tree -r 65ad347`). `APP` = `apps/paris_erp/paris_erp`.

### 2.1 Permissions and access

| Path | Why red |
|---|---|
| `APP/access_control.py` | Access modes, enforcement |
| `APP/access_registry.py` | Registry of guarded methods / doctypes |
| `APP/guarded_methods.py` | Wrapper list (1 whitelisted method) |
| `APP/overrides.py` | 23 whitelisted wrappers that replace Frappe/ERPNext report, export, aggregate and closing methods; `PARISCompany` class override (D-036) |
| `APP/roles.py` | Roles (1 whitelisted method) |
| `APP/capabilities.py` | Capability model |
| `APP/branch.py` | Branch separation, `has_permission` / `permission_query_conditions`, branch authorities expiry (1 whitelisted method) |
| `APP/blind.py` | `before_request` / `auth_hooks` checks (1 whitelisted method) |
| `APP/pos_guard.py` | Closings only through `close_shift` (1 whitelisted method) |
| `APP/child_guard.py` | Refuses child rows written alone (R8-1/R8-2) |
| `APP/xss_guard.py` | Output / script injection guard |
| `APP/scheduler_guard.py` | Scheduler job identity |
| `APP/automation_guard.py` | NEW-A2-2: automations never run as the owner |
| `APP/alias_scan.py`, `APP/dispatch_scan.py` | Alias / dispatch scans of exposed methods |
| `APP/audit_access.py` | Who reads the audit log |
| `APP/capture_tools.py` | NF-1: Recorder and capture tools closed, secrets scrubbed from logs |
| `APP/settings_read.py` | Raw read of the guard's own switches (RA-1/3/4) |
| `APP/integrity.py` | Checks and restores its own protections every 5 min (RD-1/RD-2) |

### 2.2 Owner account, recovery, step-up, emergency

| Path | Why red |
|---|---|
| `APP/owner.py`, `APP/owner_guard.py` | Owner designation and protection |
| `APP/stepup.py` | Step-up / passkey device proof (6 whitelisted methods) |
| `APP/recovery.py` | Lost-device recovery, Beshoy share + 48 h (D-058) (1 whitelisted method) |
| `APP/emergency.py` | Emergency bench switches, two approvers, 4 h (D-066) (5 whitelisted methods) |
| `APP/public/js/paris_stepup.js` | Owner step-up dialog in the desk |
| doctypes `paris_owner_device`, `paris_owner_recovery`, `paris_emergency_request`, `paris_emergency_approver`, `paris_figures_grant`, `paris_branch_authority`, `paris_settings` | Owner devices, recovery, emergency, figures grant, branch authority, the protection flags |

### 2.3 Money and drawer

| Path | Why red |
|---|---|
| `APP/cash_logic.py`, `APP/cash_difference.py` | Drawer arithmetic, cash-difference posting and reversal (1 whitelisted method) |
| `APP/drawer.py`, `APP/shift_guard.py` | Drawer and shift rules |
| `APP/credit_guard.py` | Customer credit |
| `APP/gift_card.py` | Gift cards |
| `APP/limits.py`, `APP/pricing.py`, `APP/returns.py` | Discount / cash-out limits, prices, returns |
| `APP/cost_guard.py` | RA-15 cost / valuation hiding (5 whitelisted methods) |
| `APP/api/pos.py` | Cashier API, **the whole file** (24 whitelisted methods; sales, payments, returns, cash moves, offline sync, bootstrap; OFF-1) |
| `APP/pos_logic.py` | Pure cashier rules fed by `api/pos.py` |
| `APP/reason.py`, `APP/reason_rules.py` | Out-of-policy reasons, return approvals |
| `APP/exceptions_report.py` | Owner's daily exceptions digest (2 whitelisted methods) |
| `APP/public/js/pos_closing_entry.js`, `APP/public/js/journal_entry.js` | Desk cancel buttons for closings / journal entries |
| `APP/paris_erp/page/paris_pos/paris_pos.js`, `paris_pos.json` | The cashier screen |
| `APP/public/js/paris_pos_sw.js`, `APP/sw.py` | Cashier service worker (offline cache; OFF-1 data exposure) |

### 2.4 Stock

| Path | Why red |
|---|---|
| `APP/inventory.py` | Stock rules (1 whitelisted method) |
| stock entries of `hooks.py` | Branch filters on Stock Ledger Entry, Bin, Stock Entry, Delivery Note, Sales Order, Stock Reconciliation, Purchase Receipt, Material Request (whole `hooks.py` is red anyway) |

### 2.5 Audit chain

| Path | Why red |
|---|---|
| `APP/audit_log.py`, `APP/audit_chain.py`, `APP/jobproof.py` | Append-only log, seals, chain, job proof |
| doctypes `paris_audit_log`, `paris_audit_log_access`, `paris_audit_seal` | Log rows, read access, seals |

### 2.6 Wiring, schema, patches, fixtures, install

| Path | Why red |
|---|---|
| `APP/hooks.py` | Every hook: `doc_events`, `before_request`, `auth_hooks`, `before_job`, scheduler, `has_permission`, `override_whitelisted_methods`, `override_doctype_class`, fixtures |
| `APP/patches.txt`, `APP/patches/**` | 5 patches at 65ad347 incl. `d065_binding_on.py` (turns owner device binding ON), `audit_chain_genesis.py`, `arm_setup_mode_expiry.py` |
| `APP/fixtures/**` | Only `custom_field.json` exists. It holds **no Role / DocPerm / Custom DocPerm fixture**, but its 23 custom fields carry money settings (cash-difference / cash-move accounts on Company, discount and cash-out caps on POS Profile, credit-limit reason on Customer, gift-card links on Journal Entry). Any fixture change is red |
| `APP/install.py` | `after_install` steps (defaults incl. D-025 limits, locking indexes) |
| `APP/paris_erp/doctype/**` | **All 19 doctypes** (each JSON carries a `permissions` block or is deliberately permission-less). Money / permission holders: Cash Move, Cash Move Reason, Gift Card, Gift Card Entry, Price Change, Return Approval, Figures Grant, Branch Authority, Settings, Sync Issue, Exceptions Digest, plus those in 2.2 and 2.5. Also WhatsApp Message (customer phone data) |
| `APP/modules.txt`, `apps/paris_erp/pyproject.toml` | Module map, Python dependencies |

### 2.7 Release gates (CI and test harness)

| Path | Why red |
|---|---|
| `.github/workflows/**` | All 10 workflows; `paris-audit.yml` is the integration gate today |
| `tests/paris/**` | Every suite and harness `paris-audit.yml` runs (e.g. `audit_static.py`, `audit_pos.py`, `a2_drill.sh`, `d041_*`, `review*_attacks.py`, `poc_*`, `emergency_harness.py`, `stepup_auto*.py`, `aggregate_scan_*`, `test_*`), and the helpers `soft_passkey.py`, `owner_fixture.py`. Editing or weakening any of these changes what "passed" means (D-064 (3)) |
| `tests/common.py`, `tests/erp_api.py`, `tests/erpnext_load.py`, `tests/erpnext_pos.py`, `data/generate.py` | Shared test helpers and dataset used by the gates |
| `scripts/app_runtime.sh`, `scripts/erpnext_setup.sh`, `scripts/demo_up.sh` | Install / runtime scripts the gates execute |
| `trial/TARGET`, `trial/EXTRA_APPS`, `.devcontainer/**` | Target versions and extra apps (installing apps is prohibited by D-069 (D)) |
| The classifier and its lists (proposed: `.github/paris-lanes/**`) | Self-protection: changing the rules is itself red |

### 2.8 What is left outside the lists

At 65ad347 the only app files not matched by the glob list are: the package `__init__.py` (docstring and `__version__` only), three empty `__init__.py` files, `public/.gitkeep` and `page/paris_pos/paris_pos.css` (6 of 127 files under `apps/paris_erp`, checked by script). **Finding: practically the whole app is red.** Under the default-red rule (2.10) even these stay red until Michael puts them on an ordinary list. The yellow lane would therefore, today, carry almost nothing from `apps/paris_erp`; it is useful mainly for docs, CSS and future non-sensitive modules (for example reports that only read already-permitted data) that Michael chooses to list as ordinary.

### 2.9 Machine-checkable form (glob list)

Proposed file `.github/paris-lanes/red_globs.txt` (not created; content for review):

```
# PARIS red globs (D-071). Any changed path (added, modified, deleted, renamed from/to) matching a line is RED.
apps/paris_erp/paris_erp/hooks.py
apps/paris_erp/paris_erp/patches.txt
apps/paris_erp/paris_erp/patches/**
apps/paris_erp/paris_erp/fixtures/**
apps/paris_erp/paris_erp/install.py
apps/paris_erp/paris_erp/modules.txt
apps/paris_erp/pyproject.toml
apps/paris_erp/paris_erp/paris_erp/doctype/**
apps/paris_erp/paris_erp/paris_erp/page/paris_pos/paris_pos.js
apps/paris_erp/paris_erp/paris_erp/page/paris_pos/paris_pos.json
apps/paris_erp/paris_erp/api/**
apps/paris_erp/paris_erp/access_control.py
apps/paris_erp/paris_erp/access_registry.py
apps/paris_erp/paris_erp/guarded_methods.py
apps/paris_erp/paris_erp/overrides.py
apps/paris_erp/paris_erp/roles.py
apps/paris_erp/paris_erp/capabilities.py
apps/paris_erp/paris_erp/branch.py
apps/paris_erp/paris_erp/blind.py
apps/paris_erp/paris_erp/pos_guard.py
apps/paris_erp/paris_erp/child_guard.py
apps/paris_erp/paris_erp/xss_guard.py
apps/paris_erp/paris_erp/scheduler_guard.py
apps/paris_erp/paris_erp/automation_guard.py
apps/paris_erp/paris_erp/alias_scan.py
apps/paris_erp/paris_erp/dispatch_scan.py
apps/paris_erp/paris_erp/audit_access.py
apps/paris_erp/paris_erp/capture_tools.py
apps/paris_erp/paris_erp/settings_read.py
apps/paris_erp/paris_erp/integrity.py
apps/paris_erp/paris_erp/owner.py
apps/paris_erp/paris_erp/owner_guard.py
apps/paris_erp/paris_erp/stepup.py
apps/paris_erp/paris_erp/recovery.py
apps/paris_erp/paris_erp/emergency.py
apps/paris_erp/paris_erp/cash_logic.py
apps/paris_erp/paris_erp/cash_difference.py
apps/paris_erp/paris_erp/drawer.py
apps/paris_erp/paris_erp/shift_guard.py
apps/paris_erp/paris_erp/credit_guard.py
apps/paris_erp/paris_erp/gift_card.py
apps/paris_erp/paris_erp/limits.py
apps/paris_erp/paris_erp/pricing.py
apps/paris_erp/paris_erp/returns.py
apps/paris_erp/paris_erp/cost_guard.py
apps/paris_erp/paris_erp/pos_logic.py
apps/paris_erp/paris_erp/reason.py
apps/paris_erp/paris_erp/reason_rules.py
apps/paris_erp/paris_erp/exceptions_report.py
apps/paris_erp/paris_erp/inventory.py
apps/paris_erp/paris_erp/audit_log.py
apps/paris_erp/paris_erp/audit_chain.py
apps/paris_erp/paris_erp/jobproof.py
apps/paris_erp/paris_erp/sw.py
apps/paris_erp/paris_erp/public/js/**
.github/**
tests/**
data/**
scripts/**
trial/**
.devcontainer/**
```

Content rules, applied to the diff text, each one RED on its own whatever the path:

| Rule | Detection over the diff |
|---|---|
| New whitelisted method | an added line matching `@frappe.whitelist` or `frappe.whitelist(`; any added key in `override_whitelisted_methods`; any new `allow_guest` |
| New doctype permission | any change inside a doctype JSON `permissions` array; any `Custom DocPerm`, `DocPerm`, `Role`, `Role Profile`, `User Permission` or `Module Profile` record in fixtures; any added `has_permission` / `permission_query_conditions` entry |
| Patch | any change under `patches/` or to `patches.txt` |
| DB schema change | any changed doctype JSON `fields`; any custom field / property setter fixture; any `add_index`, `ALTER`, `CREATE`, `DROP`, `frappe.db.sql_ddl`, `frappe.db.add_index`, `add_unique` in added lines |
| Platform change | any change of the pinned ERPNext / Frappe / frappe_docker versions or of installed apps |
| Rename / delete | a red path deleted or renamed counts as touching it |

### 2.10 Classification rule

1. **A change set that touches any listed path, or adds a new whitelisted method, a new doctype permission, a patch, or a DB schema change, is RED automatically.**
2. **Classification is done by a CI script over the diff, never by agent judgement.** The script's verdict is recorded in the release manifest; an agent may not override, re-label or split a change to change the verdict.
3. **Unknown or new files default to RED** until Michael adds them to a list (red or ordinary). The ordinary list (`.github/paris-lanes/ordinary_globs.txt`, proposed) starts **empty**; only Michael fills it, and editing it is itself red.
4. The diff base is **the commit of the last release that reached production** (from its signed manifest), not the pull-request base, so a red change cannot be slipped in as several small "ordinary" steps.
5. A path that is on neither list → RED. A path on both lists → RED.
6. Any failure of the classifier (crash, missing base, unreadable diff) → RED.

## 3. Release pull and signature design

### 3.1 Flow

```
paris-audit (dev) --review--> paris-integration (protected) --release workflow--> signed release manifest
                                                                                         |
           production server (puller, read-only)  <---- polls the public repo / releases ----+
           verify signature + identity + manifest + reachability + lane + approvals + yellow flag
           -> backup -> verify restore marker -> maintenance window -> bench migrate -> smoke -> (code-only rollback on smoke failure)
```

1. **Tags only from a protected branch, after all gates.** A release workflow (proposed `.github/workflows/paris-release.yml`, not created) runs only on the protected release branch (proposed: `paris-integration`, already protected by ruleset `protect-builds` against deletion and force push; a required-review rule would be added by Michael). It refuses unless: the full suite of `paris-audit.yml` passed on that exact commit, the independent review row for the commit exists in the ledger, a backup-restore proof id exists, and the lane classifier ran. It then writes the manifest and signs it.
2. **Release manifest** (JSON, one per release):

```
{ "release": "paris-r<N>", "commit": "<40-hex>", "branch": "paris-integration",
  "previous_release_commit": "<40-hex>", "lane": "green|yellow|red",
  "classifier": {"version": "<sha of the classifier>", "red_reasons": [...]},
  "test_runs": [<GitHub run ids>], "review_id": "<ledger row / review name>",
  "backup_restore_proof": "<drill run id + restored-site checksum>",
  "migrations": [<patch names new since previous release>],
  "approvals": [{"by": "Michael", "kind": "red|go-live", "text": "<quoted>", "decision": "D-xxx", "passkey_assertion": "<b64>"}],
  "created_at": "<UTC>" }
```

3. **Signing options compared** (cost 0 preferred):

| Option | How | Pros | Cons |
|---|---|---|---|
| **A. Sigstore / cosign keyless via GitHub OIDC** (or GitHub artifact attestations, which use Sigstore) | The release workflow signs the manifest with a short-lived certificate bound to the workflow identity `https://github.com/michaeltadres-sudo/erp-foundation-eval/.github/workflows/paris-release.yml@refs/heads/paris-integration`; the server verifies with `cosign verify-blob --certificate-identity <exact> --certificate-oidc-issuer https://token.actions.githubusercontent.com` | Free; no long-lived key to lose or leak; proves the manifest came from **our** workflow on **the protected branch**; a workflow on any other branch or fork gets a different identity and is refused; public transparency log | Proves *provenance*, not *Michael's consent*; anyone who can get code into the protected branch can produce a valid signature, so branch protection is load-bearing; verification needs the Sigstore trust root (bundle can be verified offline after the root is fetched); the log is public (fine for a public repo) |
| **B. SSH / GPG signing key held offline by Michael** | Michael signs the tag or manifest himself | Proves Michael's consent; free; simple to verify (`ssh-keygen -Y verify`) | Michael works from a phone, no laptop: signing with an offline key is impractical; key loss or theft is a single point of failure; key ceremony, backup and rotation burden; agents must never hold it |
| **C. Michael's passkey (WebAuthn) assertion over the manifest hash** | Same kind of passkey as D-062 (fingerprint / screen lock on his phone): Michael opens an approval page showing the manifest summary, his phone signs the manifest SHA-256 as the WebAuthn challenge; the server verifies with his registered public key, stored root-owned on the server | Proves Michael's consent with user presence and verification; phone-friendly; free; no exportable private key; reuses an approved mechanism (D-062 / D-065) | Needs a small approval page and verifier (design + review); the verifying public key must be installed on the server by Michael himself; lost phone → D-058 recovery path, and production red releases wait meanwhile |

**Recommendation:** **A for every release** (provenance) **plus C for red releases, the go-live approval and the yellow flag** (consent). B kept only as a fallback if C cannot be built. All three cost 0.

4. **Puller checks** (runs on the production server; refuses on any failure, logs the reason, alerts Michael):
   - the manifest's Sigstore signature is valid and the certificate identity and issuer are **exactly** the expected ones (no wildcard);
   - the certificate's source-repository ref is `refs/heads/paris-integration` and its commit SHA equals `manifest.commit`;
   - `manifest.commit` is reachable from the protected branch head (checked in its own clone: `git merge-base --is-ancestor <commit> origin/paris-integration`) and is a descendant of the currently deployed release (no downgrade without a red approval);
   - the lane re-computed **by the puller itself** with the classifier at the pinned classifier version, over `previous_release_commit..commit`, equals or is stricter than `manifest.lane`;
   - lane `red` or a go-live: a valid Michael passkey assertion over this exact manifest hash, not used before (single-use, recorded);
   - lane `yellow`: the yellow flag (section 5) is present and valid; lane `green` is never deployed to production;
   - test run ids, review id and backup-restore proof are present (their content is verified in CI; the puller checks presence and format).
5. **Least-privilege pull.** The repo is public, so the puller needs **no token** to read code or releases; no GitHub credential is stored on the server, and GitHub holds **no production secret and no deploy key**. The server pulls; GitHub never pushes to it and has no inbound path to it. The puller never runs code from the repo before verification (it fetches into a quarantine directory, verifies, then installs the verified commit).
6. **Staged deploy** (only in the approved window, default at night after the shops close):
   1. full backup (`bench backup --with-files`), encrypted, copied off-server;
   2. **verify the restore marker**: the backup is restored into a scratch site on the same server and a checksum / row-count marker compared; no marker → stop;
   3. maintenance mode on; `bench get-app`/checkout of the verified commit; `bench migrate`;
   4. smoke tests (login, cashier bootstrap, a test sale and return on a test POS profile flagged as test, owner step-up check, audit chain verify, integrity check, error log empty);
   5. smoke pass → maintenance off, deploy logged. Smoke fail → **automatic rollback of code only** (previous commit checked out, assets rebuilt, services restarted) and an immediate alert;
   6. **never an automatic database rollback.** If a migration already ran, restoring the backup is a production data action: red, Michael only (D-071).
   Releases with new patches are red by rule (2.9), so an automatic code rollback never runs against an unapproved schema change.

## 4. Production server and secrets protection

| Area | Design |
|---|---|
| Secrets | Only on the server: `sites/<site>/site_config.json`, `common_site_config.json` and env files, owned by the Frappe service user, mode 600; DB root password and encryption key never in Git, CI, logs or chat. No production secret in GitHub (repo or Actions secrets). The D-070 API key never goes to production |
| Users | `frappe` (runs bench, owns the site); `paris-puller` (separate, low-privilege: fetches and verifies into a quarantine directory, cannot read `site_config.json`, cannot write the bench); the deploy step runs as `frappe` via one fixed, root-owned script started by a narrow sudo rule that takes only a verified manifest path. No agent account on the server |
| SSH | Key-only, no passwords, no root login, `AllowUsers` limited to Michael's admin user, fail2ban or equivalent, non-default port optional; admin access only through the VPN or with Michael's key |
| Network | Firewall default deny; **only 443 public** (80 only to redirect, optional); SSH, DB (MariaDB 3306), Redis bound to localhost or VPN only; a free self-hosted VPN (WireGuard) is the proposed admin path |
| TLS | Free certificates (Let's Encrypt) |
| Backups | Encrypted (e.g. `age` or GPG with a key whose private half Michael holds), copied to off-server storage, retention policy; **restore test** monthly and before each red release, recorded |
| Audit of deploys | Every puller decision (accept / refuse + reason) and every deploy step appended to a root-owned log and to the PARIS audit chain; alert to Michael on refusal, failure or rollback |
| OS updates | Unattended security updates; reboot window at night |
| D-059 trust model | Administrator = Michael only, accepted residual risk for attacks that need Administrator. Consequences: the Administrator password is not stored for the puller or any automation; deploy uses bench as the `frappe` OS user, not the Administrator web login; nobody else (PARIS IT included) gets server root or Administrator. Honest limit (D-066): anyone with root on the server or DB access can bypass software controls; this design makes it harder and visible, not impossible |
| D-066 | A direct `site_config.json` edit of the binding flag is detected and alerted; the puller must not be a path that edits that flag |

## 5. Green → yellow conditions and the hard block

**Hard block.** Yellow stays **disabled in code and configuration**:
- The puller accepts a yellow (or any production) release only if a **yellow-flag file** exists on the server (proposed `/etc/paris/golive-approval.json`, root-owned, read-only to the puller) containing the go-live decision number, the approved commit, the date and Michael's **passkey assertion** (section 3, option C) over that content. Only Michael can create a valid one; agents and CI cannot.
- No file, an invalid signature, or a commit that is not a descendant of the approved go-live commit → **refuse every production deploy**.
- The release workflow also refuses to label any manifest `yellow` while the go-live decision row is absent from `PARIS_MASTER_PLAN.md` (defence in depth only; the server check is authoritative because repo content can be edited by agents).
- The first go-live itself is a **red** release.

**Go-live checklist** (all items with evidence, then Michael's approval):

| # | Item |
|---|---|
| 1 | A2 complete and independent review E passed; no unresolved Critical or High finding (D-057 (11)) |
| 2 | Pilot branch plan approved (D-059 (2)) and pilot results reviewed: sales, returns, drawer closing, stock, permissions, offline behaviour (OFF-1 proven or disproven, D-069 C7) |
| 3 | Opening balances (cash, stock, customer balances, gift cards) loaded and reconciled, signed off by Michael / the accountant |
| 4 | Backup and restore drill **on the real production server**, restore timed and verified |
| 5 | Code rollback drill on the real server (deploy N, roll back to N-1, smoke tests pass) |
| 6 | Monitoring and alerting live: uptime, disk, backup success, puller refusals, error log, audit-chain check, integrity check |
| 7 | Server hardening of section 4 verified by an independent review |
| 8 | Owner device binding ON (D-065), Michael's passkey and Beshoy's recovery share registered (D-058) |
| 9 | Independent review of this release policy, the classifier and the puller |
| 10 | Costs of the server, off-server storage and anything else approved by Michael |

## 6. Red-approval batching

- **One message per batch** to Michael, containing for each change: **change** (what, files, commit), **reason**, **impact** (screens, permissions, money / stock effect, migration yes/no), **tests** (run ids, pass/fail), **independent review** (reviewer, result, evidence), **rollback plan** (code-only possible? backup id; data effect).
- **How it is assembled.** Each red item already has a ledger row (`PARIS_CHANGE_LEDGER.md`); a script (proposed) reads the classifier output, the ledger rows and the run ids and generates the summary, with an Arabic summary at the top in plain Egyptian Arabic. The lead checks it against the manifest before sending.
- **Cadence.** As needed, when a batch is ready; never blocking green work, which continues meanwhile. Urgent security fixes may be sent alone.
- **Recording Michael's approval.** His approval text is quoted verbatim in a new decision row in `PARIS_MASTER_PLAN.md` and in the ledger row(s); the manifest `approvals` field carries the decision number and the quoted text; for production, his passkey assertion over the manifest hash is the binding proof. A partial approval approves only the items named. No reply = not approved (D-064).

## 7. Risks

| # | Risk | Mitigation / note |
|---|---|---|
| R1 | Agents push with a GitHub identity linked to Michael's account, so a GitHub-side "approval" may not prove Michael acted | Michael's consent is proven by his passkey (option C), not by GitHub UI actions |
| R2 | Branch protection of the release branch is the root of trust for option A | Ruleset with required review and status checks, no bypass; changes to rulesets only by Michael |
| R3 | Almost the whole app is red, so the yellow lane brings little speed | Accepted; it is the honest result of a cashier / money app. Michael may list non-sensitive future modules as ordinary |
| R4 | Classifier bug marks a red change yellow | Default-red on unknown / error; puller re-computes the lane; classifier itself red; tests for the classifier with planted red changes (like TI-1) |
| R5 | Migration succeeds but breaks data; code rollback cannot undo it | Every patch is red; backup + verified restore before migrate; DB restore only with Michael |
| R6 | Sigstore service unavailable at release time | Release waits; no unsigned fallback |
| R7 | Lost phone blocks red releases | D-058 recovery; production stays on the last good release meanwhile |
| R8 | Server root compromise bypasses all checks | Hardening, VPN, audit log off-box, alerts; accepted limit (D-066) |
| R9 | Public repo exposes code and security logic | Already the case; security does not rely on secrecy of code; no secrets in repo |

## 8. Open questions for Michael (none blocks green work)

1. Approve option C (passkey over manifest hash) as the form of his red / go-live approval and of the yellow flag?
2. Which branch is the protected release branch: `paris-integration` (proposed) or `main`? Add a ruleset requiring review and passing checks to it?
3. Which server (cloud or office) and which off-server backup storage? (cost decision)
4. Deploy window: which hours count as "after the shops close"?
5. Should any path be put on the ordinary list now (e.g. `paris_pos.css`, docs)?

## 9. Cost

**Cost of this design: 0.** cosign / Sigstore, GitHub Actions on a public repo, WireGuard, Let's Encrypt, `age`, fail2ban and the scripts are free. Costs that would come later and are **not approved** (D-071: no new cost without approval): the production server, off-server backup storage, any paid VPN or monitoring. Each needs a separate decision.

## 10. Facts not verified while writing this file

- Whether `main` or `paris-integration` currently has a required-review rule (the ledger records only `protect-builds`: no deletion, no force push on `paris-integration` and `paris-build-*`; not re-checked via the API).
- Whether GitHub environment reviewers / artifact attestations are free for this public personal repo (believed yes; not needed by the recommended design).
- The GitHub identity agents push with (commits show `Claude <noreply@anthropic.com>`; the pushing account was not checked).
- No release tags exist in the repo today (checked with `git ls-remote --tags`: none).
- No production server exists; all server items are design only.
