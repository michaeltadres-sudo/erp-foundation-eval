# Independent review 9 — running notes

Target: paris-audit @ 3df81d3562c019fbb7dff77e72adbdfcb72f19c5. Reviewer branch: paris-review9 (from paris-review2 @ efda027).
Tests: tests/paris/review9_attacks.py. Status: IN PROGRESS (nothing below is a confirmed finding until a run id is given).

## Candidates from reading the code (to be confirmed or dropped by a run)

1. `blind.before_request` returns early unless the path starts with `/api/` or `/printview`. Frappe 16.60.2 (`frappe/app.py`) still runs
   `frappe.handler` for ANY path when the request carries `cmd=<method>`. Rules that live only in before_request (aggregates on child
   money doctypes such as Sales Invoice Payment, NO_READ doctypes, blind document methods of R8-3, shift prints) may not apply on that
   route. Check C01.
2. `POS Opening Entry.status` and `.pos_closing_entry` are allow-on-submit in ERPNext; PARIS Cashier has write on the doctype and no
   PARIS hook guards an update after submit of an opening. `blind.sells_now` and `api._open_shift` read status = Open. Check A02.
3. The grant is looked up by document NAME (= user id when granted); User can be renamed by a System Manager. Check G04.
4. The owner designation is one account, but a System Manager can set that account's password through the User document. Check H02.
5. `frappe.desk.notifications.get_open_count` counts with `frappe.get_all` (no permission filter); the app refuses it only for
   doctype Company (and for blind users). Check H01 / G02.
6. For a granted user the aggregate rule is lifted on child money doctypes too (Sales Invoice Payment / Item), which have no branch
   permission condition of their own. Check G02.

## Review of the developer's fixture edit in tests/paris/review3_attacks.py (3df81d3 vs efda027)
Diff = 7 added lines: Administrator designates the TEST owner `own` before `ensure_profile(P4O, W, ["own"])`, and `own` clears the
designation at the end. No assertion or expected value changed. Under D-033 a System Manager can be listed on a sales screen only if he
is the designated owner, so the fixture needs it. Not weakened.
