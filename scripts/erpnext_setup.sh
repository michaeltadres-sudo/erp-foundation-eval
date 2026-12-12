#!/usr/bin/env bash
# Complete the ERPNext setup wizard for the throwaway test company. No real company data.
set -euo pipefail
# B3 (D-104/D-106): the test stack's MariaDB runs with the binary log on (row format), as production will; never fatal for the setup itself
# (the B3 runtime test checks it is on).
bash "$(dirname "$0")/paris_binlog.sh" enable-compose 14 || echo "WARN paris_binlog: binary log not enabled"
PW=$(openssl rand -hex 16)
ARGS="{'args': {'currency': 'EGP', 'full_name': 'Test Admin', 'company_name': 'TEST PARIS GROUP', 'timezone': 'Africa/Cairo', 'company_abbr': 'TPG', 'country': 'Egypt', 'fy_start_date': '2026-01-01', 'fy_end_date': '2026-12-31', 'language': 'English', 'company_tagline': 'Testing', 'email': 'test.admin@example.com', 'password': '$PW', 'chart_of_accounts': 'Standard'}}"
docker compose -f frappe_docker/pwd.yml exec -T backend bench --site frontend execute \
  frappe.desk.page.setup_wizard.setup_wizard.setup_complete --kwargs "$ARGS" 2>&1 | sed "s/$PW/***/g" | tail -15
docker compose -f frappe_docker/pwd.yml exec -T backend bench --site frontend execute frappe.client.get_list \
  --kwargs "{'doctype': 'Company', 'fields': ['name', 'abbr', 'default_currency', 'country']}"
