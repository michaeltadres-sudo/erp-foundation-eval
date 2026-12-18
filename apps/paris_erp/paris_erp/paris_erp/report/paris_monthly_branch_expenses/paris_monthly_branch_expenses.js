// F12 (D-083): monthly branch expenses against the previous month
frappe.query_reports["PARIS Monthly Branch Expenses"] = {
	filters: [
		{ fieldname: "month", label: __("Month (YYYY-MM) / الشهر"), fieldtype: "Data", default: frappe.datetime.get_today().slice(0, 7) },
		{ fieldname: "branch", label: __("Branch / الفرع"), fieldtype: "Link", options: "Warehouse" },
	],
};
