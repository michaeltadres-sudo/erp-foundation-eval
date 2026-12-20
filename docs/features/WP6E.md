# WP6E: the three old open findings closed early (review 11 T01, T02; review 13 X01)

**Decision:** Michael, 18 Dec 2026 (relayed by the main chat): close T01, T02 and X01 now, on test copies only (fake data), with tests first and an
independent review, before WP6. **WP6 must not redo these three**: it starts from this branch's rules. The ERPNext test-update run-file changes stay
with the lead Claude (docs/reviews/UPG_v16_64.md).

Branch: `paris-f-wp6` (from paris-integ 98e0feb). review11_attacks.py and review13_attacks.py are **not changed**: they are the acceptance tests.

## What was open (BASE-REG, run 48461556096)

| Finding | Hole | Who |
|---|---|---|
| T01 | An Email Template with Jinja (`{{ frappe.db.sql(...) }}`) rendered by `get_email_template` returned the company's sales count and total | sm2 (System Manager), Administrator |
| T02 | The Stock Ledger report (query_report.run) and a REST Prepared Report of it answered for Administrator: its rows carry the valuation and sales volume | Administrator once an owner is designated |
| X01 | `run_doc_method` with a Notification **body** (not saved) ran `preview_message` and rendered the caller's own Jinja | sm2 |

## The rules now

1. **Jinja templates are code (T01).** `Email Template`, `Address Template` and `Terms and Conditions` are in `access_registry.CODE_BEARING` with the
   condition `template_has_jinja`: when the new **or stored** text of a Jinja field (`template_guard_logic.JINJA_FIELDS`) carries `{{`, `{%` or `{#`,
   creating, changing or deleting it is the designated owner's alone (access_control enforce mode, same path as Print Format / Letter Head). A template
   with plain text stays an ordinary document. Removing the Jinja from a stored template, or deleting it, is still a change of code.
2. **Notification preview is the owner's (X01).** `template_guard.request_rule`, called from `blind.apply_rules` for every signed-in user
   (Administrator included, before the Administrator early return), refuses `preview_message`, `preview_subject` and `preview_meets_condition` of a
   Notification on every route: `run_doc_method` (v1 `docs`, v2 `document`, by `dt`/`dn`, the deprecated alias `runserverobj`), the v1 resource route
   with `run_method`, and `/api/v2/document/Notification/<name>/method/<method>`, also as a dispatcher's inner call. The refusal is a PermissionError
   `[OWNER_TEMPLATE]` with no figure, logged as `control_change_refused` with rule `WP6E-TEMPLATE-PREVIEW`.
3. **Stock volume reports are closed to the owner-only figures users (T02).** `blind._company_report_blocked` closes a report whose module is
   Accounts / Selling, or whose reference doctype is a money **or volume** doctype (Stock Ledger Entry: Stock Ledger, Stock Balance). It is used by
   `company_wide_guard` (report methods, Prepared Report attachment, /private/files of a Prepared Report) and `report_doc_guard`. Who: D-036
   (`owner_only_figures`): Administrator and a System Manager who is not an accountant, once an owner is designated. The owner and accountants keep
   them. A stock report over Item (Stock Projected Qty) stays open. The blind branch rules (`check_method`) are unchanged: they keep `_report_blocked`
   and their allow-list.

## Limits (recorded, not closed)

- Listing Stock Ledger Entry rows one by one (no total, no grouping) is still possible for those users: adding them by hand, accepted as for D02.
- Contract Template and Dunning Type also render server Jinja; they have no registry row and PARIS does not use them (left for WP6).
- A capability holder (POS profile / docshare capabilities) still cannot preview a Notification: preview is the owner's alone.
- The stored templates the owner writes still render as whoever triggers them: that is the owner's own choice of content.

## Tests

- `tests/paris/test_wp6e_templates.py` (29, pure + static, written first and red first).
- `tests/paris/wp6e_runtime_attacks.py` (suite `paris_wp6e`): console checks of the rules for Administrator, a non-owner System Manager, the owner and
  an accountant; HTTP checks (System Manager: Jinja Email Template / Terms refused, plain allowed, adding Jinja to a plain one refused; every preview
  route refused with no figure; Stock Ledger report and Prepared Report refused; the owner previews).
- Acceptance: review11 T01 (Email Template part), T02 and review13 X01 in the full regression (paris-audit).
