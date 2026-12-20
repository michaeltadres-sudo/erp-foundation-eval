// F12 (D-083): monthly branch expenses against the previous month
frappe.query_reports["PARIS Monthly Branch Expenses"] = {
	filters: [
		{ fieldname: "month", label: __("Month (YYYY-MM) / الشهر"), fieldtype: "Data", default: frappe.datetime.get_today().slice(0, 7) },
		{ fieldname: "branch", label: __("Branch / الفرع"), fieldtype: "Link", options: "Warehouse" },
	],
	// HELP-1 (D-133 (2)): the (؟) of this report; its text is help/paris_monthly_branch_expenses.json, put into this script by the server's include
	onload(report) {
		if (window.paris_help) window.paris_help.report(report, JSON.parse(`{% include "paris_erp/help/paris_monthly_branch_expenses.json" %}`));
	},
};
