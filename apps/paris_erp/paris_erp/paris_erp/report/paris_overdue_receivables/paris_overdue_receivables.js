// HELP-1: the shared (؟) helper (public/js/paris_help.js) is put on the line below by the server's include, so it travels with this script
// {% include "paris_erp/public/js/paris_help.js" %}
frappe.query_reports["PARIS Overdue Receivables"] = {
	filters: [
		{ fieldname: "customer", label: __("Customer"), fieldtype: "Link", options: "Customer" },
		{ fieldname: "branch", label: __("Branch"), fieldtype: "Link", options: "Warehouse" },
	],
	// HELP-1 (D-133 (2)): the (؟) of this report; its text is help/paris_overdue_receivables.json, put into this script by the server's include
	onload(report) {
		if (window.paris_help) window.paris_help.report(report, JSON.parse(`{% include "paris_erp/help/paris_overdue_receivables.json" %}`));
	},
};
