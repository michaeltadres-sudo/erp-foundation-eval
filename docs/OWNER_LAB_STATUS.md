# OWNER LAB phase 1 - status notes (D-074)

Branch `paris-lab`, created from `paris-audit` @ 48345e6. Newest note last. Each note: what is done, what is next.

- 10 Dec 2026: branch created. Plan: trial/TARGET `lab` (ERPNext 16.60.0 + paris_erp as on paris-audit), server-side fake-data seed `lab/lab_seed.py`
  (company TEST PARIS GROUP, 3 branches, activities PARIS and DONNA, ~300 variants, purchase receipts from TEST suppliers, ~30 days of POS history,
  returns, transfers), one user per role, clean snapshot + `lab/reset.sh`, CI workflow `owner-lab`, Arabic guide `docs/OWNER_LAB.md`.
  Next: write the seed.
- 10 Dec: first full draft pushed: lab/lab_seed.py, lab/lab_up.sh, lab/snapshot.sh, lab/reset.sh, lab/owner_device.sh, lab/lab_check.py,
  workflow owner-lab, demo_up.sh target `lab`, trial/TARGET = lab, devcontainer forwards 8080 only. paris-audit regression dispatched on paris-lab
  (run 48439600987; app code identical to paris-audit 48345e6). Next: read the owner-lab CI run, fix, then the Arabic guide docs/OWNER_LAB.md.
