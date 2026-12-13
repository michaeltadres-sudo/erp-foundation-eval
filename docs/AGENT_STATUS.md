# AGENT STATUS (branch paris-h-entities)

## H4 MULTI-ENTITY BOUNDARIES (D-112 pre-pilot hardening, Gemini risk 9, D-068 (6) / D-069 / D-081), built by Claude Duet from paris-audit d51a473

Done
- Checks first (red commit 48dbd49, run 49168651382: 12 FAIL), then the code (ba0a2ad). Review with check names, run ids and method:
  `docs/reviews/H4.md`. Behaviour: `docs/features/H4.md`.
- `tests/paris/h4_runtime_attacks.py` + `tests/paris/h4b_runtime_attacks.py` (one script in two parts so the CI shows every line): 315 checks
  over real HTTP with two users scoped by a User Permission on Company to two TEST companies, each refusal with two positive controls.
  Pure: `tests/paris/test_h4_entities.py` (D-081 code side), `tests/paris/test_h4_entity_logic.py` (inter-entity rule).
- R1 reads (REST / reports / print): PARTLY PROVEN: `get_outstanding_reference_documents` leaked B's open invoices to an A user; fixed by
  `paris_erp.entity.check_method_company` in `overrides._guarded_original` (`[NOT_YOUR_ENTITY]`). Everything else already held.
- R2 posting against another entity: DISPROVEN (refused already).
- R3 inter-entity invoices: PROVEN (counterpart price / quantity / extra line / second full counterpart / reverse price / cancel of the
  origin all posted with ERPNext alone); fixed by `paris_erp.entity` + `paris_erp.entity_logic` doc events on Sales / Purchase Invoice.
- R4 BELLA link: DISPROVEN.
- Test-setup changes before the first green (D-072): see commit 7e51e0a and the review.
- Green on ba0a2ad: paris-features 49169780039, paris-pos-api 49170659336, paris-erp 49170656758.

Left
- Owner decisions: the cancel order of an inter-entity pair (counterpart first) and the 1-cent price tolerance; every single-entity
  accountant needs a User Permission on Company (without one a user sees all entities).
- agent/queue.json on main: set by the coordinating session (not this branch).

Not tested
- The BELLA instance itself; a real PDF (Chromium does not start in CI: the PDF route is tested to its permission check); inter-entity
  returns, taxes and multi-currency pairs; report exports / prepared reports for a scoped user; a third company; a user scoped to two
  entities; methods that take a company argument and are not wrapped by paris_erp.
