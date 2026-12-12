// F12 (D-083): the expense actions (the server decides who may: paris_erp.expenses)
frappe.ui.form.on("PARIS Branch Expense", {
	refresh(frm) {
		if (frm.is_new()) return;
		const call = (method, args) =>
			frappe.call({ method: `paris_erp.expenses.${method}`, args: Object.assign({ name: frm.doc.name }, args || {}) }).then(() => frm.reload_doc());
		const withReason = (method, title) =>
			frappe.prompt({ fieldname: "reason", fieldtype: "Small Text", label: __("Reason / السبب"), reqd: 1 }, (v) => call(method, { reason: v.reason }), title);
		if (frm.doc.status === "Pending Approval") {
			frm.add_custom_button(__("Approve / اعتماد"), () => call("approve"));
			frm.add_custom_button(__("Reject / رفض"), () => withReason("reject", __("Reject / رفض")));
			frm.add_custom_button(__("Withdraw / سحب"), () => withReason("withdraw", __("Withdraw / سحب")));
		}
		if (frm.doc.status === "Posted") {
			frm.add_custom_button(__("Cancel expense / إلغاء المصروف"), () => withReason("cancel", __("Cancel expense / إلغاء المصروف")));
		}
	},
});
