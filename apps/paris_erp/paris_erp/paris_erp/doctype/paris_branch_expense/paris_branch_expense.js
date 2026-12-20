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

// HELP-1: the shared (؟) helper (public/js/paris_help.js) is put on the line below by the server's include, so it travels with this script
// {% include "paris_erp/public/js/paris_help.js" %}
// HELP-1 (D-133 (2)): the (؟) of this form and the hints of its key fields; the text is help/paris_branch_expense.json, put into this script by the server's include
frappe.ui.form.on("PARIS Branch Expense", {
	refresh(frm) {
		if (window.paris_help) window.paris_help.form(frm, JSON.parse(`{% include "paris_erp/help/paris_branch_expense.json" %}`));
	},
});
