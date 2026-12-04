# PARIS WP3 (access enforcement): rollback and recovery

Owner decision D-046. Written and proven in CI BEFORE any enforcement code was added (commit "STEP 0"). Test environment only: nothing here is deployed.

## 1. The rollback point

- Code: the last commit before enforcement is **`0f59e06c9aa0e38e06d300438644c72e0b00dbc5`** on branch `paris-audit` (WP2 final, accepted: audit-only layer, nothing refused).
- To go back in code: `git checkout 0f59e06` (or `git revert` the WP3 commits, newest first), then redeploy that commit to the test site. The PARIS Settings field `access_guard_mode` is left in place by a code rollback; with that code it has no effect.
- Audit rows written during enforcement are kept (the PARIS Audit Log is never edited or deleted by a rollback).

## 2. The switch: `PARIS Settings` > `Access guard mode`

| Value | Meaning |
|---|---|
| `audit` (default after install) | the WP2 behaviour: every change that the owner-only rule would refuse is logged as `access_would_refuse`; nothing is refused by the new layer |
| `enforce` | only the designated owner account changes users, roles, Role / Module Profiles, User Permissions, Custom DocPerms, sensitive shares, passwords by key, API keys, 2FA of other accounts; Administrator signs in only from the server or an address in `admin_login_ips` |

### 2.1 Back to audit-only as the owner (desk, no server access)

1. Sign in as the **designated owner account** (PARIS Settings > Owner account).
2. Open `PARIS Settings`. Set `Access guard mode` to `audit`.
3. Write a reason (at least 10 characters, a new one) in `Reason for limit change`. Save.
3a. **D-047 WP3b: lowering the mode from `enforce` to `audit` also needs a code of your authenticator app entered for this action alone**, even when you entered one a minute ago. The save is refused with `[STEP_UP_REQUIRED:lower_mode]`; the desk dialog asks for the code and repeats the save (without the dialog: call `paris_erp.stepup.verify` with `otp` and `purpose=lower_mode`, then save within 2 minutes). The code is single use and belongs to the session that entered it. A save without a reason does not use it up.
4. The save is written to the PARIS Audit Log as `limit_change` (fields, before and after, the reason). Nobody else can do this: a System Manager who is not the owner, and Administrator while an owner is designated, are refused (`[OWNER_ONLY]`).

Switching to `enforce` is the same screen with the value `enforce`; it needs the reason and the owner's own session, but no code. Both ways write an `access_mode_change` row (who, the reason, before and after, whether a code was used) next to the `limit_change` row; no role can edit or delete it, and a change made behind the application's back (SQL) is found by the audit chain check.

### 2.2 Back to audit-only from the bench (last resort, server access)

```
bench --site <site> execute paris_erp.access_control.set_mode --kwargs "{'mode': 'audit', 'reason': 'why, in one sentence'}"
```

It is not a web route (it is not whitelisted and refuses to run inside a request or a job). It writes one `access_mode_change` row that names the operating-system user. To switch on again, the same command with `'mode': 'enforce'`.

## 3. The owner is locked out (lost password, lost device, wrong designation)

All paths need a shell on the server (the bench). None is available from the web.

1. **Stop the enforcement first** (section 2.2). With `audit`, any System Manager can repair accounts again, as before WP3.
2. **Reset the owner's password**: `bench --site <site> set-password <owner-user-id> <new password>`; or, from the console, `bench --site <site> console` and `frappe.utils.password.update_password("<owner-user-id>", "<new password>"); frappe.db.commit()`.
3. **The designation is wrong** (typo, account deleted): clear it, then Administrator is the owner again (D-033): `bench --site <site> execute frappe.db.set_single_value --args "['PARIS Settings', 'owner_account', None]"`. Sign in as Administrator (section 4) and designate the right account with a reason.
4. **Administrator cannot sign in** (address not allowed): section 4.
5. After the repair, switch `enforce` on again (section 2.1 as the owner, or 2.2).

### 3.1 The second-factor device is lost, or the step-up is locked (D-047 WP3b)

With enforcement on, the owner's security actions need a code (section 2.1, 3a). If his authenticator app is lost or broken he is refused those actions (`[STEP_UP_NO_DEVICE]` / `[STEP_UP_BAD_CODE]`), but he is never locked out of the system: reading and ordinary work are not affected, and the server path below always works (logged, with the operating-system user).

- **Five wrong codes in ten minutes lock the step-up** (an attacker with a stolen session can do this: it denies him nothing, but it stops the owner's step-up for ten minutes). Clear it: `bench --site <site> execute paris_erp.stepup.reset_attempts --args "['<owner-user-id>']"`.
- **A new device**: `bench --site <site> execute frappe.twofactor.reset_otp_secret --args "['<owner-user-id>']"` (or delete his `<user>_otpsecret` default) and let him set up the authenticator app again at his next sign-in; he then steps up with the new code. Until then use the next two lines.
- **Do the urgent change from the bench** (the bench is exempt, and logged): section 2.2 lowers the mode so that a System Manager can repair accounts; `bench --site <site> execute paris_erp.stepup.set_stepup_required --kwargs "{'value': 0, 'reason': '...'}"` switches the step-up off alone (the desk cannot: `stepup_required` is changed only here; a `access_mode_change` row names the operating-system user). Switch it on again with `'value': 1`.
- The step-up time can be made SHORTER from the site config (`paris_stepup_window`, seconds; `paris_stepup_ticket`, seconds); a value above 600 / 120 is cut to 600 / 120.
- The step-up window is now five minutes (D-052). Once the owner has registered a device (see 3.2) a copied cookie no longer inherits the code: the request must also carry a proof signed by the device key. Until the first device is registered the older limit stands: a copy of the cookie used from the same address with the same client string inherits the code inside the window.
- Until an owner is designated, Administrator is the owner (D-033, bootstrap) and no code is asked: designate the owner first.

Not available in this work package (planned later): the PARIS owner recovery mechanism with a delay and a second person (D-043: OD-16 is deferred). Until it exists the bench is the only recovery.

### 3.2 The owner device (D-052 RA-13, repair round A)

The owner registers his browser as a device (user menu, "Owner device (PARIS)", with a code). The private key is a non-extractable WebCrypto key kept in that browser; requests and step-up proofs are signed by it and verified by the server. **Go-live checklist: the owner registers a device immediately after enforcement is switched on, and a second device (another browser, approved from the first with a code) as a spare.** Until the first device exists the device binding is not active.

- **The device is lost or the browser data is cleared**: the owner can still sign in and read; his security actions are refused with `[DEVICE_PROOF_REQUIRED]`. Server path: `bench --site <site> execute paris_erp.stepup.revoke_all_devices --kwargs "{'reason': '...'}"` (logged with the operating-system user); the account returns to code-only step-up and he registers a new device at once. If the step-up is also locked: `reset_attempts` (3.1).
- **A planted or unexpected code/HTML setting** (Property Setter, Custom Field, Server Script and similar) that the owner did not make: remove it from the bench (`frappe.delete_doc(..., ignore_permissions=True)`); this was rehearsed in CI (suite drill DRILL1).
- **Background jobs** started by the owner carry a one-use proof bound to his step-up; a job queued long after the code (more than the window) is refused and is simply queued again after a new code.
- **Capability checks** (`paris_erp.capabilities.has_capability`) default to deny: only the owner, with a code, passes until grants exist. Nothing to configure now.
- **Rollback to the pre-repair code** (commit 02df311): proved in CI (workflow input `rollback=yes`): the repair app is replaced by 02df311 on the same site and the old WP3 suites are run against it. The `PARIS Owner Device` table stays and is harmless.

### 3.3 Repair round A2 (D-057): what changed for recovery and rollback

- **Device proof v2.** Every request the owner's desk signs carries a server nonce (`paris_erp.stepup.nonce`), used once, bound to his session; the signature covers the
  method, the path with the query string and the body. A proof that is present but not valid refuses the WHOLE request (`[DEVICE_PROOF_INVALID]`). A browser whose device
  was revoked stops signing by itself (the desk forgets the key when the server says it is not an active device); register it again afterwards. Binding is still
  opt-in until the owner decides OD-A2-3 (mandatory binding and first-device enrollment are NOT switched on in this round).
- **Lost device (D-058 OD-A2-1):** from the server only. Beshoy's recovery code is set once with `bench --site <site> execute paris_erp.recovery.set_second_person_secret
  --kwargs "{'reason': '...'}"` (shown once, >= 128 bits, stored as PBKDF2-SHA256 600 000). `paris_erp.recovery.start --kwargs "{'reason': '...'}"` opens a recovery that
  waits 48 hours (the owner, still holding his device, cancels it in the desk with his code: `paris_erp.recovery.cancel`); `paris_erp.recovery.complete --kwargs
  "{'recovery': 'POR-…', 'second_person_secret': '…'}"` after the delay revokes every device, session, OAuth token, API key, pending step-up record, nonce and job proof of the
  owner, and uses the code up (a new one must be set). Five wrong codes lock that recovery. `revoke_all_devices` (section 3.2) still works for the server operator.
- **Passkey (D-058 OD-A2-2):** the owner may register a WebAuthn platform passkey (user menu, Owner device (PARIS), "Register a passkey of this device"; user verification
  required). It signs ONE operation at a time (a nonce the server binds to the refused request). The site config key `paris_webauthn_origin` must be the exact origin the
  browser shows (`https://erp.example`); when empty, Frappe's own site URL is used. Rolling back to d4189bf: `revoke_all_devices` (the old code knows no passkeys).
- **Mandatory device binding (D-058 OD-A2-3), OFF by default.** Switched only from the server: `bench --site <site> execute paris_erp.stepup.set_binding_required
  --kwargs "{'value': 1, 'reason': '...'}"` (logged; `value: 0` switches it off again; the owner decides when). ON: no code-only step-up at all, the owner's security
  actions need a registered device. The FIRST device is registered only inside a first-device window: `paris_erp.stepup.open_first_device_window --kwargs "{'reason':
  '...'}"` (15 minutes at most, used by one registration of the owner with his own session and his code; optional `'ips': ['…']` is an extra layer, never the protection);
  `close_first_device_window`, `first_device_window_state`. Review C RC-4: the command prints a ONE-TIME ENROLMENT CODE (four groups of four characters) once;
  the owner types it on the device he enrols, with his authenticator code. Three wrong or missing enrolment codes close the window. Every enrolment is an owner row
  (`first_device_enrolled`) and a notification in his desk; if it was not him: `revoke_all_devices` at once. `revoke_all_devices` and a completed recovery close any open window; open a new one afterwards.
- **Review C (RC-1 / RC-2):** Translation, Onboarding Step, Studio App File, Flow Agent and Flow Skill are the owner's (with his code); HTML hidden in a JSON string
  is cleaned on every save (`paris_erp.xss_guard`). The stock cost methods of ERPNext listed in `paris_erp.cost_guard` (census: `bench --site <site> execute
  paris_erp.cost_guard.cost_census`) are refused or answered without the cost for users without PUR-VIEW. Rolling back to d4189bf removes all of this with the code
  (nothing to undo in the data).
- **D-062:** the owner's device is a passkey only. WebCrypto browser keys are retired at migrate; an owner who had only those must enrol a passkey through the
  first-device path (`open_first_device_window` prints the enrolment code) before any sensitive action. Automations: Automation Flow / Flow Trigger are the owner's to
  configure and never run as the owner or a never-list account; to stop the engine completely: `bench --site <site> set-config --parse automation_disabled 1`.
  Figures grants carry a duration (D-060) and alert the owner.
- **Recorder and capture tools** are closed for every user; nothing to configure. A recording made before the deploy is deleted at migrate and every five minutes.
  A profiler is a server tool (`bench --profile`), never a web route.
- **Branch authority:** only the owner (with his code) creates or enables one, with `Valid Until` at most 7 days ahead (D-058, `MAX_AUTHORITY_DAYS`; it switches itself off when it expires, `paris_erp.branch.expire_authorities` daily; the site config key
  `paris_max_authority_days` may only shorten it). Rows made before A2 grant nothing until the owner saves them again.
- **Purchase cost:** the cost fields are permission level 2 (Property Setters of module PARIS ERP). They go back to level 0 with
  `bench --site <site> execute paris_erp.cost_guard.remove_cost_fields` (uninstall does it too).
- **Bench reports:** `bench --site <site> execute paris_erp.access_control.list_tokens` (credentials of Administrator, the owner and sensitive accounts, never a secret) and
  `paris_erp.access_control.list_scripts` (every script / code-bearing document with code).
- **Rollback to d4189bf** (rollback point `paris-rollback-repairA2`): put the code of d4189bf back and migrate; then (1) `revoke_all_devices` (the old code cannot read v2
  proofs; the owner registers again with the old desk), (2) optionally `remove_cost_fields` (the old code works with them in place: proved by the CI drill, which runs the
  d4189bf repair round A suite on the A2 site), (3) the new PARIS Branch Authority fields stay (harmless). Proved in CI by `tests/paris/a2_drill.sh rollback_restore_forward`,
  together with the restore of a backup taken on d4189bf before the A2 code was installed.

## 4. Administrator sign-in (OD-10)

- With `access_guard_mode = enforce` Administrator signs in through the web only from the server itself (127.0.0.1, ::1) or from an address or network listed in the **site config** key `admin_login_ips` (comma, space or line separated, one address or CIDR each). The site config is a file on the server: only a shell can change it. Empty = the server itself only.
- Read: `bench --site <site> execute frappe.get_site_config` . Set: `bench --site <site> set-config admin_login_ips "203.0.113.7, 198.51.100.0/24"` . Clear: `bench --site <site> set-config admin_login_ips ""` .
- The address the backend sees is `frappe.local.request_ip` (the `ip` column of every PARIS Audit Log row). Behind nginx this is the address nginx puts in `X-Forwarded-For`. CI value: the Docker network gateway (printed by the step "D-041 WP0 ... admin_login_ips").
- The bench itself (console, `bench execute`) is not a web sign-in: it is not affected by `admin_login_ips`.
- The key is read from `site_config.json` at every sign-in of Administrator (Frappe keeps `frappe.conf` per worker process, so without this a change would reach a running site only after a restart). No restart is needed.
- In CI the backend sees the same address (the Docker gateway) for a normal request and for a request that carries a forged `X-Forwarded-For`: the forged header is not believed (measured, step 0 line `ADDRESS`).
- Impersonation (`impersonate`) is the designated owner's alone, and Frappe itself lets only Administrator impersonate: while an owner is designated nobody can impersonate; clear the designation (section 3, step 3) if it is ever needed.

## 5. What was proved in CI before enforcement was on (suite `tests/paris/d041_wp3_step0.py`, workflow step "D-041 WP3 step 0")

| Path | Proof |
|---|---|
| The owner signs in and uses the desk | the TEST owner is designated, signs in, reads and saves PARIS Settings |
| Mode switched by the owner in the desk (both ways) | `audit` to `enforce` to `audit` through the REST write the desk uses, reason required, `limit_change` rows |
| A non-owner cannot change the mode | a System Manager who is not the owner is refused, the value is unchanged |
| Mode switched from the bench | `set_mode('enforce')` then `set_mode('audit')`, `access_mode_change` rows with the OS user |
| Administrator signs in from the allowed address | login answers 200; the `ip` the backend recorded equals the configured `admin_login_ips` entry |
| Recovery from the bench | designation cleared by bench, Administrator is the owner again, a new designation is accepted |

The same paths are exercised again, with enforcement ON, in `tests/paris/d041_suite_wp3.py` (L01: a typo in the owner id locks every enforced change, the bench lowers the mode and repairs the designation; I01 / I02: Administrator from another address is refused, the owner and other users are not affected).
