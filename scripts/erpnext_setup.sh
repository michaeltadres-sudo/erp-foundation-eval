#!/usr/bin/env bash
# Complete the ERPNext setup wizard for the throwaway test company. No real company data.
set -euo pipefail
PW=$(openssl rand -hex 16)
ARGS="{'args': {'currency': 'EGP', 'full_name': 'Test Admin', 'company_name': 'TEST PARIS GROUP', 'timezone': 'Africa/Cairo', 'company_abbr': 'TPG', 'country': 'Egypt', 'fy_start_date': '2026-01-01', 'fy_end_date': '2026-12-31', 'language': 'English', 'company_tagline': 'Testing', 'email': 'test.admin@example.com', 'password': '$PW', 'chart_of_accounts': 'Standard'}}"
docker compose -f frappe_docker/pwd.yml exec -T backend bench --site frontend execute \
  frappe.desk.page.setup_wizard.setup_wizard.setup_complete --kwargs "$ARGS" 2>&1 | sed "s/$PW/***/g" | tail -15
docker compose -f frappe_docker/pwd.yml exec -T backend bench --site frontend execute frappe.client.get_list \
  --kwargs "{'doctype': 'Company', 'fields': ['name', 'abbr', 'default_currency', 'country']}"
