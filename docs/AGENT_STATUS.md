# AGENT STATUS (branch paris-f-salesteam)

## T5 (RF5 t1) THE LINE SALESPERSON IS LOCKED AFTER SUBMIT, built by Claude Duet

Done
- Tests first: `tests/paris/t5_runtime_attacks.py` (9cf8519, fcbb444, 9bffd4a): 258 runtime checks over real HTTP, every save route x
  manager / accountant / System Manager / System Manager + accountant x POS sale / desk invoice, Administrator in the console, the
  customisation routes, a salesperson merge, positive controls. Result in `docs/reviews/T5_sales_person_lock.md`.
- PROVEN (runs 49777616505, 49779893351): a System Manager made the field allow-on-submit (Property Setter, or Customize Form, which writes
  the Custom Field with db_update and no document event) and the line of a submitted sale was then changed. DISPROVEN for every direct route.
- Fix 3096b71: `access_control.paris_protection` covers a Property Setter on `sales_team.LOCKED_FIELDS`; `overrides.PARISCustomizeForm`
  puts a Custom Field changed by Customize Form through `access_control.guard` before Frappe writes it.
- CI paris-features GREEN on 3096b71 (run 49781769337): t5 258 / 0 FAIL / 0 tracebacks, f5 140 / 0, unit PASS. paris-erp and
  paris-pos-api: on the docs head, in the hand-back report.

Merge notes
- `access_control.py` (shared): `paris_protection` imports `sales_team.LOCKED_FIELDS` and adds it to the pairs (three lines).
- `hooks.py`: `override_doctype_class` gets `"Customize Form": "paris_erp.overrides.PARISCustomizeForm"` beside Company (D-036); a branch
  that overrides Customize Form too must merge the two classes. `overrides.py`: the class appended at the end.

Not tested / open
- ERPNext `update_child_qty_rate` on a Sales Invoice; the general class stays audit-only (WP6): a System Manager can make any STANDARD Sales
  Invoice field allow-on-submit with a Property Setter.

## F5 SALESPERSON PER LINE, MONTHLY TARGETS, COMMISSIONS (D-080, D-091, D-097, D-036), built by Claude Duet (D-094) from paris-audit d51a473

Done
- Tests first: `tests/paris/test_sales_team_logic.py` (red commit 7680be0) and `tests/paris/f5_runtime_attacks.py` (red commit 7ce5fcc),
  then the code (3bf7de8). No existing test changed.
- `sales_team_logic.py` (pure), `sales_team.py` (save_sales_person, list_sales_people, set_commission_rule, set_target,
  sales_team_report, my_sales, list_rules; Sales Person field guard; list / document / DocShare / Version hooks; route guard), doctypes
  PARIS Commission Rule and PARIS Sales Target (read-only, untracked, written by the module only), custom fields
  `Sales Invoice Item.paris_sales_person`, `Sales Person.paris_branch`, `Sales Person.paris_user`.
- Cashier API (`api/pos.py`): bootstrap `sales_people` + `profile.salesperson_required`; per-line salesperson on submit (online required
  when the branch has salespeople; offline sync posts and logs a missing one, sends another branch's to review); review drafts keep this
  branch's salespeople; returns carry the original line's salesperson. A branch with no salespeople sells as before.
- Cashier screen (`paris_pos.js/css`): invoice salesperson button (البائع), per-line button (👤), line label, local check, Arabic messages.
- D-097: `permission_rules.py` and PARIS Permission Rule copied byte-identical from w10; actions SALES-TEAM-SETUP, SALES-TARGET-SET,
  SALES-COMMISSION-SET, SALES-REPORT, SALES-OWN-VIEW.
- `docs/features/F5.md`.
- CI paris-features GREEN on 3bf7de8 (run 48984345284): f5_runtime_attacks 140 checks, 0 failed, 0 tracebacks; unit PASS.
  paris-erp and paris-pos-api dispatched once on the docs commit (api/pos.py changed); results in the hand-back report.

Left
- Open for Michael (F5.md "Known limits"): may a salesperson see his own commission amount (now hidden by the blind drawer rule); payroll
  hand-off of `commission_due`; a desk page for the report and the salesperson on the printed receipt.

Merge notes (additive)
- `hooks.py`: F5 block sets permission hooks for the two new doctypes, prepends DocShare validate, appends Version permission hooks,
  Sales Person validate, before_request, auth_hooks; inserts `permission_rules.flush_asks` if absent (same as F4 / F10).
- `api/pos.py`: bootstrap (two keys), `_build_and_submit` (after the discount checks, before the stock check), `_submit_return` (one line),
  `_review_draft` (one field). `fixtures/custom_field.json`: three fields appended.

Not tested
- The cashier screen JS in a browser (paris-pos-ui not run; syntax checked with node only); API-key requests through `after_auth` (same
  guard as before_request, tested directly); a return made in another branch of a salesperson's sale (code path only); months other than
  the current one with real invoices (pure tests only).
