
## paris-lab integration (Claude, 16 Dec 2026) — branch paris-integ (NOT paris-lab yet)
All 38 feature branches merged onto paris-audit in paris-integ (paris-lab = the Owner Lab branch; it gets the merge only after the full
regression is green). Tools used: semantic merge of hooks.py (every branch's hook entries checked present: 0 missing), structured JSON merge.
Found and fixed at the merge: 7 features each replaced the File / Version / WhatsApp permission hooks (the last one dropped the others' guards,
proven by F11's test: another branch's statement PDF listed); F26 / F30 install defaults dropped; two helpers of one name in limits.py;
F11 statements.q_file NULL bug (hid unattached files). Unit tests 2496/2496; ruff clean.
Runtime round 2 (run 49777367214): 32 suites PASS, 20 FAIL, all test-fixture or cross-feature cases, none a proven leak:
- season now mandatory (F1) in fixtures of f13, f24, f26, f33;
- D-118 forbids the cross-branch Grant fixtures of f19, f22, f23, f28, f31, f4, f4g (convert to D-118 attack + chain-wide Grant attack, as done in f10);
- to look at: f17 amend vs D-075 receipt fields (RECEIPT_FORGED on amend), f20 d036 admin row, f23 / f29 checks that assume a feature is absent,
  f34 GL count moved while marking, t29 buyer cannot make the TEST item, h2 files check counts f12g's forged pointer rows (no bytes).

## 18 Dec 2026 19:45 Cairo — paris-integ merged into paris-lab (Owner Lab, fake data)
- paris-lab = d5176d5 (merge of paris-integ 98e0feb). Owner Lab run 50352008921 started.
- Evidence (D-093): paris-features 50239247460 all green; full regressions 50239259256 (1233 PASS) and 50291331730 (1233 PASS): every check passed in at
  least one of them. Remaining: 5 BASE-REG leftovers (T01, T02, X01 open WP6 findings + reviewer expectations) and a TOTP-step timing flake in the A2
  enrolment harness (A2_N01/N02: the third code fell outside the server window, STEP_UP_BAD_CODE; passed in 50239259256). A2_C06 (owner code found in the
  exceptions digest by the loose "%otp%<code>%" pattern) did not recur in 50291331730; the scan now prints the text around any code hit.
- **Duet: start PAI-1 now** (server + /ask page per docs/JULES_TASK_01.md), base paris-integ. Then PAI-2 (D-126), AI-1..AI-4 (D-127). Also UPG-1664, GEM-1, FDEL-HARD.

## 19 Dec 2026 10:00 Cairo — plan until 22 Dec (Michael's Claude subscription may end then; he may renew on a lower plan)
Lead Claude's order (D-128 focus): 1) Ask PARIS into the Owner Lab (check scheduled ~11:07 Cairo); 2) review OPS-1 cashier + offline; 3) review OPS-2
PARIS stocktake plan; 4) close the 3 open WP6 findings T01, T02, X01 before any real operation; 5) review UPG-1664.
After 22 Dec on a lower plan: Duet keeps building from agent/queue.json; the lead Claude does short reviews only; no hourly polling; GitHub CI is
unaffected. Everything needed to continue is here, in agent/queue.json, docs/PARIS_MASTER_PLAN.md (decisions up to D-128) and docs/reviews/RINT_17DEC.md.

## 23 Dec 2026 — the three workflow steps of docs/briefs/TRIAL_HOST_workflow_steps.md are done (Michael's other Claude)
- TRIAL-HOST: paris-trial-host merged into paris-lab (fbbeba9); owner-lab passed on the merge (run 51297150421). trial-deploy.yml is on main, unchanged.
  It has NOT been run: no deploy before Michael confirms that the server exists. It also starts by itself after owner-lab passes on paris-lab, so once
  the TRIAL_* secrets are set, do not push to paris-lab before his confirmation.
- **Duet: UPG-1664 is yours again.** The workflow pins on paris-integ-upg are ERPNext v16.64.0 / Frappe **v16.68.0** (the Frappe inside the image).
  Run 51297199821: the pinned frappe_docker commit starts with the new image (create-site exit 0, login 200; image exists for amd64 and arm64).
  Not tested: the eta and posawesome image builds, and every PARIS suite on the new version. No merge.
