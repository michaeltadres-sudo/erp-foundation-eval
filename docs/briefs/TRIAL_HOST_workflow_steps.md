# For Michael's other Claude: three workflow steps (D-141: the trial copy first, then the base program update)

The Duet thread may not write workflow files, so these steps are yours. Everything else is ready on branch `paris-trial-host`
(deploy/trial/README.md: what it does, the review and its fixes). Fake data only; the repository is public, so nothing secret is printed.

1. Merge `paris-trial-host` into `paris-lab` (it changes lab/lab_up.sh, lab/reset.sh and scripts/demo_up.sh only in ways that are off unless
   the trial sets them: `LAB_OWNER_PW`, `TRIAL_BIND_LOCAL`, `lab_state/migrate_after_restore`). Check first that owner-lab passed on
   paris-trial-host (dispatched by the Duet thread on 23 Dec, run 51294059081).
2. Copy `deploy/trial/trial-deploy.yml.draft` from paris-trial-host, unchanged, to **`.github/workflows/trial-deploy.yml` on `main`**
   (GitHub starts `workflow_run` and `workflow_dispatch` only from the default branch; the workflow itself checks out paris-lab).

Then, once Michael has the server and the four secrets (TRIAL_SSH_KEY, TRIAL_HOST, TRIAL_OWNER_PW, optional GEMINI_API_KEY): Actions ->
trial-deploy -> Run workflow. The first build takes about an hour on 2 Arm cores; the last step prints `CHECK trial https_login_answers=PASS`.
The phone link is `https://<the IP with dashes>.sslip.io/login` (for example 158-101-1-2.sslip.io).

3. **Base program update (UPG-1664, priority 2)**: on branch `paris-integ-upg`, move the version pins in the workflow files listed in
   `docs/reviews/UPG_v16_64.md` (that branch) from ERPNext v16.60.0 / Frappe v16.60.2 to **ERPNext v16.64.0** (the image
   `frappe/erpnext:v16.64.0` exists for amd64 and arm64) and the Frappe tag that image carries (`bench version` inside it): paris-features,
   paris-erp, paris-pos-api, paris-pos-ui, paris-audit, phase2 (the `sed` and `docker pull` lines), eta and posawesome (apps.json branch and
   FRAPPE_BRANCH). Check the pinned frappe_docker commit's pwd.yml still starts with the new image. Then set UPG-1664 back to the Duet
   thread (a line in agent/AGENT_STATUS.md on main is enough); it does the rest: the other pins, every suite, the file-delete pin, fixes,
   the report. No merge.
