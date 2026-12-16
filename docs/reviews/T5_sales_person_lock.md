# T5: the line salesperson of a submitted sale cannot be changed (RF5 t1)

Branch `paris-f-salesteam`. Built by Claude Duet. Claim tested: "paris_sales_person of a submitted Sales Invoice / POS Invoice line can be
changed (form save, set_value, frappe.client) by a manager, an accountant or a System Manager".

## Result

**PROVEN and fixed for one route class (customisation by a System Manager), DISPROVEN for every direct save route.**

A System Manager could not change the line himself, but he could make the field changeable after submit, and then he (when he also holds an
accountant role) or the accountant changed the line of a submitted sale. Two routes did it:

| Route | Before the fix (runs 1 and 2) | After the fix (run 3) |
|---|---|---|
| Property Setter `allow_on_submit = 1` on `Sales Invoice Item.paris_sales_person` (`frappe.client.insert`) by a System Manager | FAIL: created (200), then the line changed SA1 -> SA2 | PASS: 403 `[ACCESS_OWNER_ONLY] AC-CUSTOM-PROPERTY-SETTER`, line unchanged |
| Customize Form `save_customization` with `allow_on_submit = 1` on the field, by a System Manager | FAIL (run 2): 200, the Custom Field written with `db_update` (no document event), then the line changed | PASS: 403 `[ACCESS_OWNER_ONLY] AC-CUSTOM-CUSTOM-FIELD`, line unchanged |

The fix (apps/paris_erp only):
- `access_control.paris_protection`: a Property Setter on a field in `sales_team.LOCKED_FIELDS` (the line salesperson) is a PARIS
  protection, so creating, changing or deleting one is the owner's (code + step-up), the D-064 RD-2 rule already used for the cost fields and
  the company figures.
- `overrides.PARISCustomizeForm` (`override_doctype_class["Customize Form"]`): Frappe's Customize Form writes a changed Custom Field with
  `db_update`, so no document event ran and the D-064 RD-2 rule (a Custom Field of module PARIS ERP is the owner's) and the D-058 screen-code
  rule never saw it. The Custom Field as Frappe is about to write it now passes `access_control.guard(..., "validate")`, exactly as its own
  save would: refused, logged (audit-only rules) or allowed (the owner) the same way. The check runs before Frappe writes the row and before
  any schema change of the field.

## Direct save routes: DISPROVEN

Every attack below was refused and the stored value read back from the database was unchanged (one `salesperson_change_refused_*` and one
`salesperson_unchanged_*` check each), on a POS sale (`Sales Invoice` with `is_pos = 1`, made through the cashier API; the cashier never
posts a `POS Invoice`) and on a desk Sales Invoice, both submitted with a salesperson on every line. Real HTTP sessions (cookie login) for
the four roles; Administrator in the console (no HTTP session for him).

| Route | Branch Manager | Accountant (Accounts Manager + User) | System Manager | System Manager + accountant | Administrator |
|---|---|---|---|---|---|
| `frappe.desk.form.save.savedocs` (Update) | 403 no access | POS: 403 `[EXCEPTION_REASON_REQUIRED]`; desk: 417 UpdateAfterSubmitError | 403 no access (D-036 blind) | as accountant | as accountant |
| `frappe.client.set_value` on the row | same | same | same | same | same |
| `frappe.client.set_value` on `items` | same | same | same | same | same |
| `frappe.client.save` (also with `flags`) | same | same | same | same | same |
| `frappe.client.bulk_update` (row) | failed: no access | `[CHILD_ROW_ALONE]` | failed: no access | `[CHILD_ROW_ALONE]` | not run |
| `frappe.client.bulk_update` (parent with `items`) | failed_docs=1 | failed_docs=1 | failed_docs=1 | failed_docs=1 | failed_docs=1 |
| REST `PUT /api/resource/Sales Invoice/<n>` (`items`) | 403 | 403 / 417 | 403 | 403 / 417 | not run |
| REST `PUT /api/resource/Sales Invoice Item/<n>` | `[CHILD_ROW_ALONE]` | `[CHILD_ROW_ALONE]` | `[CHILD_ROW_ALONE]` | `[CHILD_ROW_ALONE]` | not run |
| `PATCH /api/v2/document/Sales Invoice/<n>` | 403 | 403 / 417 | 403 | 403 / 417 | not run |
| `frappe.desk.doctype.bulk_update.bulk_update.submit_cancel_or_update_docs` (Update, `child_table_updates`) | failed | failed | failed | failed | failed |

Frappe's `_validate_update_after_submit` is not a permission check, so it binds Administrator too; no D-036 route guard was needed for him.
Also checked: making the field changeable through the Custom Field itself (`frappe.client.set_value` on Custom Field) is refused for all four
roles (`[ACCESS_OWNER_ONLY] AC-CUSTOM-CUSTOM-FIELD` for a System Manager, no access for the others); merging two salespeople
(`update_document_title` with merge, which would rewrite the lines' link) is refused for all four roles (Sales Person write is Sales Master
Manager only, which no PARIS role holds) and the lines are unchanged.

## Positive controls (all PASS in run 3)
- On a DRAFT, the accountant sets the line salesperson through every non-row-alone route (8 checks; row-alone routes are closed on a draft
  too: 2 checks). In run 1 the 8 draft controls FAILED because Accounts Manager alone cannot read Item / Warehouse; the accountant now holds
  Accounts User as well (reason written in the test, D-072). Not a defect.
- On the SUBMITTED desk sale, the accountant changes an allow-on-submit field (`po_no`, or the row's `page_break`) through each route and the
  salesperson stays (14 checks).
- A System Manager still creates a Property Setter on an unrelated field of the row; still loads and SAVES Customize Form of the row doctype
  changing an unrelated standard field (the salesperson's Custom Field passes through the new check unchanged, nothing is refused).
- The field is back to not-allow-on-submit after the run.

## Runs (paris-features)
- 49777616505 on 9cf8519 (tests first): t5 197 checks, 10 FAIL (8 draft controls, setup; 2 the defect: property setter by System Manager).
- 49779893351 on fcbb444 (tests, run 2): t5 256 checks, 8 FAIL (property setter and Customize Form, System Manager and System Manager +
  accountant: the defect).
- 49781769337 on 3096b71 (fix): t5 258 checks, 0 FAIL, 0 tracebacks; f5 140 / 0; unit PASS.

## Not tested / notes
- `POS Invoice` has no salesperson field (checked: `structure_pos_invoice_line_has_no_salesperson`); the cashier posts Sales Invoices.
- ERPNext `update_child_qty_rate` (whitelisted, rewrites or deletes rows of a submitted order) was not tried on a Sales Invoice.
- The general class stays audit-only as decided (WP6): a System Manager can still make any STANDARD Sales Invoice field allow-on-submit with a
  Property Setter; only the PARIS-locked field and PARIS custom fields are the owner's.
- Customize Form now passes every changed custom field through the access rule; on a non-protected custom field that is an audit row
  (`access_would_refuse` / allowed), where before there was none.
