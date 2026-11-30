# Independent review 11 — running notes

Target: paris-audit @ df51ce18b6311853b2b64bac399c98e9a179c856 (review 10 fixes R10-1/R10-3, R10-2, R10-5..R10-8). Reviewer branch: paris-review11
(from paris-review10 @ f42a760). Tests: tests/paris/review11_attacks.py. Workflow: paris-audit.yml on this branch = the developer's workflow plus a
review 11 step and a TI-1 proof step; with app_commit the app AND tests/paris/* come from that commit (only review11_attacks.py from this branch).
Out of scope: R10-4 / review 10 D01 (waiting for the owner's decision).

## Static checks (done before any run)
- Test integrity: tests/ diff c3da39c..df51ce1 = audit_pos.py +223 / -0 and review10_attacks.py added; no pre-existing line removed.
  review10_attacks.py @ df51ce1 (blob 08e47d8) == paris-review10 @ f42a760. review2/4/5/6/7, review3_runtime == paris-review2; review9 == paris-review9;
  review8 = 5fca715 (owner-authorised 0ba2529, unchanged); review3 = db7baf7 (accepted fixture edit, unchanged).
- Inside the round the developer removed one assertion of his own R10_02 (e243346: "cashier: print of his shift via cmd on /api/method/frappe.ping",
  doc=POS Opening Entry). His R10_05 does NOT cover that exact case (R10_05 sends get_html_and_style on /api/method directly, not as cmd on another
  path). The case is covered by review 10 X01 ("pc: print of his shift opening via cmd on /api path"), which the developer's run passes. Test defect
  (inaccurate claim), no coverage lost.
- TI-1 at df51ce1: tests/paris/audit_static.py ends with sys.exit(0) ("the audit job does not stop on them") and the step's last command is
  `grep ... || true`. A CHECK FAIL of the static security checks cannot fail the static job. Reproduced locally on a copy of the df51ce1 app with one
  planted f-string SQL line: CHECK no_sql_built_from_variable_text=FAIL, step exit 0. Proof run: see below.

## Runs
(see below)
