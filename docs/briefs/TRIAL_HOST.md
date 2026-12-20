# TRIAL-HOST — permanent phone trial copy on Oracle Always Free (D-135)

Owner: Michael (phone only, plain Egyptian Arabic, no English jargon in messages to him). Fake data only. Not production.

## Part A — with Michael (he types, you guide one step at a time, wait for his screenshot each step)
1. Sign up at https://signup.cloud.oracle.com with his own email (check the spelling: gmail, not gamil) and his card for verification only.
2. HOME REGION is permanent and cannot be changed later. Many people get "out of capacity" for free Arm servers in busy regions (Frankfurt, Ashburn). Suggest a less busy one close to Egypt (e.g. Milan, Marseille, Madrid, Jeddah, or Dubai/Abu Dhabi) and tell him that choice is permanent.
3. Stay on the free account. Do NOT upgrade to pay-as-you-go without his separate approval.
4. Create one instance: shape VM.Standard.A1.Flex, 2 OCPU, 12 GB RAM (the current free limit; above it Oracle disables and later deletes all Arm instances), Ubuntu 24.04 aarch64, boot volume 100 GB. Download the SSH private key. If "out of host capacity": try again later / another availability domain; after several failures, stop and tell him (fallback = AWS Free plan, D-135).
5. He must NOT paste the private key in any chat. He adds it as a GitHub secret himself (repo settings > Secrets > Actions: TRIAL_SSH_KEY, TRIAL_HOST = the public IP). Give him the exact link https://github.com/michaeltadres-sudo/erp-foundation-eval/settings/secrets/actions

## Part B — you, through GitHub Actions only (no secrets printed in logs)
- Hardening: SSH key login only, no password login, firewall (Oracle security list + ufw) open only 22, 80, 443; unattended security updates.
- Install the same stack as the Owner Lab (lab/ scripts on paris-lab; Docker, ERPNext 16 + paris_erp, Arm images). Seed the SAME fake lab data. Never real data.
- HTTPS with a free name (e.g. <ip>.sslip.io or a free DuckDNS name) and Caddy/Let's Encrypt.
- Gemini: only the free key from the GEMINI_API_KEY secret into site_config, never printed (D-126 rules unchanged).
- Auto-update: a workflow that, after owner-lab passes on paris-lab, redeploys this server and re-seeds; keep the last good version to roll back.
- Nightly fake-data backup is enough; no real backups needed.
- Phone install: give him the https link and the steps "Share > Add to Home Screen" (iPhone Safari) so it opens like an app. Test the login screens on a phone-sized view.

## Rules
D-072 tests and independent review; no new costs; no production; secrets never in chat/repo/logs; stop and report if anything needs a decision.
