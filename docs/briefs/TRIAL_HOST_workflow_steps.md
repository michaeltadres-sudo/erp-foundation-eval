# For Michael's other Claude: the trial copy's deploy workflow (TRIAL-HOST, D-135, D-141 priority 1)

The Duet thread may not write workflow files, so these two steps are yours. Everything else is ready on branch `paris-trial-host`
(deploy/trial/README.md: what it does, the review and its fixes). Fake data only; the repository is public, so nothing secret is printed.

1. Merge `paris-trial-host` into `paris-lab` (it changes lab/lab_up.sh, lab/reset.sh and scripts/demo_up.sh only in ways that are off unless
   the trial sets them: `LAB_OWNER_PW`, `TRIAL_BIND_LOCAL`, `lab_state/migrate_after_restore`). Check first that owner-lab passed on
   paris-trial-host (dispatched by the Duet thread on 23 Dec, run 51294059081).
2. Copy `deploy/trial/trial-deploy.yml.draft` from paris-trial-host, unchanged, to **`.github/workflows/trial-deploy.yml` on `main`**
   (GitHub starts `workflow_run` and `workflow_dispatch` only from the default branch; the workflow itself checks out paris-lab).

Then, once Michael has the server and the four secrets (TRIAL_SSH_KEY, TRIAL_HOST, TRIAL_OWNER_PW, optional GEMINI_API_KEY): Actions ->
trial-deploy -> Run workflow. The first build takes about an hour on 2 Arm cores; the last step prints `CHECK trial https_login_answers=PASS`.
The phone link is `https://<the IP with dashes>.sslip.io/login` (for example 158-101-1-2.sslip.io).
