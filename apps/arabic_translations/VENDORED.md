# Vendored copy (TRIAL-HOST, 24 Dec 2026)

- What: the Arabic translation add-on tried in the lab on 19 Dec (docs/AR_trial.md): upstream github.com/ibrahim317/erpnext-arabic-full-translation,
  MIT licence (license.txt), through the owner's private copy michaeltadres-sudo/paris-addon-arabic-translations at commit
  a28c4f6fe4057f59e02c631a0f699985f39860fc. Copied unchanged, without `arabic_translations/locale/source` (not used in overlay mode),
  the upstream CI files and the maintainer scripts.
- Why here: the trial copy installs this repository's apps named in trial/EXTRA_APPS; a pinned copy means the server fetches nothing else.
- Mode: overlay only (the default; `arabic_translations_mode` is never set to overwrite), so no Frappe or ERPNext file is changed.
- Owner's approval: 24 Dec 2026, «آه، ضيفها» (put the clearer translation on the trial copy).
