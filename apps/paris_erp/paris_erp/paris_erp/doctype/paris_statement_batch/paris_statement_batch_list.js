// F11 (D-083): make a Draft batch now for a chosen period (accountants: STM-GENERATE; the server checks).
frappe.listview_settings["PARIS Statement Batch"] = {
	onload(list) {
		list.page.add_inner_button(__("إصدار كشوف الحساب"), () => {
			frappe.prompt([
				{ fieldname: "period_from", fieldtype: "Date", label: __("من"), reqd: 1, default: frappe.datetime.add_months(frappe.datetime.month_start(), -1) },
				{ fieldname: "period_to", fieldtype: "Date", label: __("إلى"), reqd: 1, default: frappe.datetime.add_days(frappe.datetime.month_start(), -1) },
			], (v) => frappe.call({ method: "paris_erp.statements.generate_batch", type: "POST", args: v, freeze: true })
				.then((r) => r.message && r.message.batch ? frappe.set_route("Form", "PARIS Statement Batch", r.message.batch) : frappe.msgprint(JSON.stringify(r.message))),
			__("إصدار كشوف الحساب"), __("إصدار"));
		});
	},
};
