#!/usr/bin/env bash
# Complete the ERPNext setup wizard for the throwaway test company. No real company data.
set -euo pipefail
# B3 (D-104/D-106): the test stack's MariaDB runs with the binary log on (row format), as production will; never fatal for the setup itself
# (the B3 runtime test checks it is on).
bash "$(dirname "$0")/paris_binlog.sh" enable-compose 14 || echo "WARN paris_binlog: binary log not enabled"
# B4 (D-105/D-106): in the paris-features workflow only, start the CI agent of the standby test (scripts/paris_replica.sh ci-agent): the B4 runtime test runs inside
# the backend container without Docker access and asks this agent to build the second database server, the witness, and to kill / cut / promote / rebuild.
# Never fatal; nothing starts in any other workflow.
if [ "${GITHUB_WORKFLOW:-}" = paris-features ] && [ -f "$(dirname "$0")/../tests/paris/b4_runtime_attacks.py" ]; then
  nohup setsid bash "$(dirname "$0")/paris_replica.sh" ci-agent > /tmp/paris_ci_agent.log 2>&1 < /dev/null &
  echo "INFO B4: standby test agent started"
fi
PW=$(openssl rand -hex 16)
ARGS="{'args': {'currency': 'EGP', 'full_name': 'Test Admin', 'company_name': 'TEST PARIS GROUP', 'timezone': 'Africa/Cairo', 'company_abbr': 'TPG', 'country': 'Egypt', 'fy_start_date': '2026-01-01', 'fy_end_date': '2026-12-31', 'language': 'English', 'company_tagline': 'Testing', 'email': 'test.admin@example.com', 'password': '$PW', 'chart_of_accounts': 'Standard'}}"
docker compose -f frappe_docker/pwd.yml exec -T backend bench --site frontend execute \
  frappe.desk.page.setup_wizard.setup_wizard.setup_complete --kwargs "$ARGS" 2>&1 | sed "s/$PW/***/g" | tail -15
docker compose -f frappe_docker/pwd.yml exec -T backend bench --site frontend execute frappe.client.get_list \
  --kwargs "{'doctype': 'Company', 'fields': ['name', 'abbr', 'default_currency', 'country']}"
