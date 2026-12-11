# Agent status: paris-f-version-guard (DVG, D-098)

Branch from `paris-audit` f157429. Test repository, fake data only. Nothing on main, nothing in agent/queue.json.

## Done
- D-098: the change history (Version rows) of PARIS Settings is the owner's alone, on every route: query condition (lists, counts, group-by,
  Administrator too), has_permission hook (by name; only refuses), route guard before_request / after_auth (Administrator, D-036), the form's
  docinfo and Frappe 16 activity timeline (wrappers of getdoc / get_docinfo / get_activity_timeline), no DocShare of such a row.
  Code: apps/paris_erp/paris_erp/version_guard.py, hooks.py (appended; no existing hook replaced). Doc: docs/features/DVG.md.
- Tests first: tests/paris/dvg_runtime_attacks.py (first run b1a46de proved the leak on every route; the guard run is green),
  tests/paris/test_version_guard.py (pure).
- Decided by test: the 11 other PARIS doctypes with track_changes 1 are not guarded (their history shows nothing the non-owner System Manager
  cannot read in the documents; no higher-level fields).

## Left
- Question for Michael: should the grant documents themselves (PARIS Figures Grant, PARIS Emergency Approver, PARIS Branch Authority) be the owner's
  only? Today System Manager (and Accounts Manager for two) reads them by DocType permission. If yes, a separate change; their history then joins
  `version_guard.GUARDED`.

## Not tested
- A real browser session (the desk form) and real HTTP requests: the runtime test calls the route guard and the whitelisted wrappers the way the
  request handler does (override hook resolved first), inside `bench console`.
- API key / token requests (after_auth path): same function as before_request, not exercised on its own.

## Merge notes
- Overlap with F9 (`paris-f-bank`): F9 assigns `permission_query_conditions["Version"]` and `has_permission["Version"]` (bank_rec.q_version /
  version_permission) instead of appending. Merged as is, the later assignment replaces this branch's hooks (or the reverse). Fix on merge: make
  F9's two lines append like hooks.py here, or move F9's three doctypes into `version_guard.GUARDED` and drop F9's own Version hooks and
  `_refuse_version` (the route guard here also checks names and any parameter). Re-run both runtime tests after the merge.
- `override_whitelisted_methods` for frappe.desk.form.load.getdoc / get_docinfo and frappe.desk.form.activity.get_activity_timeline are set with
  setdefault: a later feature that wraps the same methods must call these wrappers (or strip_docinfo / _drop_versions) itself.
