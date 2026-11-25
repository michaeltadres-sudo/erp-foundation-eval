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
