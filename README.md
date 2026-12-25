# erp-foundation-eval

Isolated evaluation of ERPNext vs Odoo Community as a possible foundation for an ERP.

Rules for this repository:
- Synthetic data only. Every record name starts with TEST.
- No secrets, no keys, no connection strings, no link to any existing project or database.
- Both systems run in throwaway containers on GitHub-hosted runners and are destroyed after each run.
- A result counts only if a workflow run produced it. Evidence is attached to each run as an artifact.

Layout:
- `data/generate.py`: deterministic synthetic dataset and the expected numbers for the cashier scenario.
- `.github/workflows/boot-check.yml`: step 1, prove both systems start and record their exact versions and editions.

### Owner page after "no answer from the program" (review of a89b62d, L1)

If the owner tool ends with "no answer from the program" (a traceback, the backend stopping, the 600 s limit), nothing was saved as far as the tool can tell, but the opening and the owner page stay closed so the page can never save twice. To get back in: check whether the old password still signs in; then set it with `paris-password` over SSH, or remove the mark with `sudo rm /var/lib/paris-trial/fp-used/owner` and open a new page with `sudo paris-first-password-open`. The cashier needs nothing: each new cashier page has its own opening.
