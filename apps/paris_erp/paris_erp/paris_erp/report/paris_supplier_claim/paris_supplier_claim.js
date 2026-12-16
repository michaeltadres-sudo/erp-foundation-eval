frappe.query_reports["PARIS Supplier Claim"] = {
	filters: [
		{ fieldname: "view", label: __("View"), fieldtype: "Select", default: "Owner", reqd: 1, options: "Owner\nSupplier\nPrice drops" },
		{ fieldname: "supplier", label: __("Supplier"), fieldtype: "Link", options: "Supplier" },
		{ fieldname: "season", label: __("Season"), fieldtype: "Link", options: "PARIS Season" },
	],
};
