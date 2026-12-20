// HELP-1: the shared (؟) helper (public/js/paris_help.js) is put on the line below by the server's include, so it travels with this script
// {% include "paris_erp/public/js/paris_help.js" %}
frappe.query_reports["PARIS Supplier Claim"] = {
	filters: [
		{ fieldname: "view", label: __("View"), fieldtype: "Select", default: "Owner", reqd: 1, options: "Owner\nSupplier\nPrice drops" },
		{ fieldname: "supplier", label: __("Supplier"), fieldtype: "Link", options: "Supplier" },
		{ fieldname: "season", label: __("Season"), fieldtype: "Link", options: "PARIS Season" },
	],
	// HELP-1 (D-133 (2)): the (؟) of this report; its text is help/paris_supplier_claim.json, put into this script by the server's include
	onload(report) {
		if (window.paris_help) window.paris_help.report(report, JSON.parse(`{% include "paris_erp/help/paris_supplier_claim.json" %}`));
	},
};
