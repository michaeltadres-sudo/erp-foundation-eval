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
4. The save is written to the PARIS Audit Log as `limit_change` (fields, before and after, the reason). Nobody else can do this: a System Manager who is not the owner, and Administrator while an owner is designated, are refused (`[OWNER_ONLY]`).

Switching to `enforce` is the same screen with the value `enforce`.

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

Not available in this work package (planned later): the PARIS owner recovery mechanism with a delay and a second person (D-043: OD-16 is deferred). Until it exists the bench is the only recovery.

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
