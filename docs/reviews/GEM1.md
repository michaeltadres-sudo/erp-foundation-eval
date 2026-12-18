# GEM-1: three points from Gemini's review of FDEL-FIX, proven or disproven by runtime tests (18 Dec 2026)

Branch `paris-integ-gem1` from `paris-integ` 0a46145. Tests first: d45dd7b (red). Fix: 661e1df.
Runtime suite `tests/paris/gem1_runtime_attacks.py` (CHECK paris_gem1 ...), pure tests `tests/paris/test_gem1.py`.

## Results on the red commit (paris-features 50258531638, d45dd7b)

| Point | Claim | Test | Result |
|---|---|---|---|
| G1 | `_gate()` and `restore_missing_file.refuse()` commit the caller's pending writes before throwing | server code inserts a ToDo (not committed), calls the owner-only list / restore as a non-owner (and restore of an unknown file with the access checks patched out), is refused, rolls back; is the ToDo still there? Positive control: a committed ToDo is found | PROVEN: 3 FAIL ("COMMITTED by the refusal"). The refusal row itself was written (2 PASS) |
| G2 | PARISFile.on_trash runs the File guards and the doc_events run them again: doubled rows | allowed delete of an unprotected file attached to a ToDo: count Comment, Deleted Document, PARIS Audit Log and deferred rows per kind; refused delete of a protected file: at most one row per event | DISPROVEN: 1 Comment, 1 Deleted Document, no audit row, no deferred row; the refused delete records nothing twice. No change |
| G4 | a non-protected File row sharing a protected row's file_url is deleted: are the protected bytes kept? | for one protected file per guard, a twin row with the same file_url in 3 states (as Frappe makes it / another content_hash / no content_hash) is deleted. Positive control: an unshared unprotected file loses its bytes | PROVEN for one state: a twin with ANOTHER content_hash on the bank statement file was deleted and the statement's bytes were LOST. As Frappe makes it (same hash) and with no hash: kept. The other guards refuse the twin at insert (statements, expenses, season pack, obligations) or refuse its delete (damaged, shortage claim) |

Why G4 happens: Frappe 16.60.2 `File._delete_file_on_disk` deletes the bytes when no OTHER row has the same content_hash; it never looks at file_url.
A twin with a different or new hash on the same path is therefore "not shared". In the test the different hash was written with db.set_value; on a
real site it can come from server code, a data import, or an old row with no hash next to a newer one.

## Fixes (661e1df, apps/paris_erp only)

- G1: `file_guard._defer_refusal(event, reason, details, target)` writes the refusal row with `audit_log.defer` (same fields as before: File,
  branch "(files)", sensitivity owner, outcome refused, rule FDEL-FIX). `_gate()` and `refuse()` no longer call `frappe.db.commit()`.
  Inside a request the row is written after the rollback in its own commit; outside a request a worker writes it.
  The only commit left in file_guard.py is the daily scheduled job's.
- G4: `PARISFile._delete_file_on_disk`: while any other File row still points at the same file_url, only the thumbnail is removed and the bytes
  stay; the last row deletes them as Frappe does (the positive control still loses its bytes).
- G2: nothing.

## Old tests changed (D-072, reasons in the comments)

- `tests/paris/test_fdel_fix.py`: the gate check required `frappe.db.commit()` in `_gate`; it now requires `_defer_refusal(G.EVENT_REFUSED`
  and NO commit (the commit was the G1 defect).
- `tests/paris/fdelfix_runtime_attacks.py`: `console()` (access checks) and `attempt()` (restore checks) run with frappe.flags.in_test and call
  `audit_log.flush_deferred()` after their rollback, as the F10/F25/T3 suites do. They still require the refusal row.

## Green runs on 661e1df

- paris-features 50266847749: success. paris_gem1 32 PASS / 0 FAIL (the 3 G1 checks and the G4 bank-statement twin now PASS; cleanup PASS),
  paris_fdelfix 77/0, paris_fdel 32/0, paris_h2 35/0, unit PASS. No FAIL line in any of the 56 runtime scripts.
- paris-erp 50266852118: success. paris-pos-api 50266856294: success.
- paris-audit 50266859946: see docs/AGENT_STATUS.md (it was still running when this was written).
- Pure tests: tests/paris/test_gem1.py 6 passed; all tests/paris/test_*.py 2558 passed, 1 skipped. Ruff (CI options): clean.

## Not tested / left

- A real HTTP request path for G1 is covered by the fdelfix access checks over HTTP (the row is written by the after_request flush); the
  worker path (outside a request, no in_test) is not run in CI.
- G4 with two PROTECTED rows on one path, or with File rows on another site folder, is not tested; the rule (keep while any row points at the
  path) covers them.
- Independent review by Claude, then the merge into paris-integ (not mine).
