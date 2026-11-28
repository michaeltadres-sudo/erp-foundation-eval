app_name = "paris_erp"
app_title = "PARIS ERP"
app_publisher = "PARIS (TEST)"
app_description = "PARIS ERP: custom app for the PARIS clothing stores on ERPNext 16"
app_email = "test.admin@example.com"
app_license = "Proprietary, internal use only (see docs/PARIS_APP_PLAN.md, licence note)"

required_apps = ["erpnext"]

after_install = "paris_erp.install.after_install"

# Exported/imported with `bench export-fixtures` / install / migrate.
# Every field carries module "PARIS ERP", so `uninstall-app` removes it again.
fixtures = [{"dt": "Custom Field", "filters": [["module", "=", "PARIS ERP"]]}]
