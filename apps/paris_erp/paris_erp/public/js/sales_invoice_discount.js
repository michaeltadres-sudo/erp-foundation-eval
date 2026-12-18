// PARIS ERP F37b (D-120): a Sales Invoice made outside the cashier screen with a discount above the person's cap is submitted only after an
// approval. This button asks for it (reason from the owner's list); the owner (or a person he allowed) decides from the approvals inbox, then
// the same person submits the SAME invoice. The server checks everything again at submit: this button is only a convenience.
(() => {
	function paris_request_discount(frm) {
		const d = new frappe.ui.Dialog({
			title: __("طلب موافقة خصم"),
			fields: [
				{ fieldname: "reason_code", fieldtype: "Link", options: "PARIS Discount Reason", label: __("سبب الخصم"), reqd: 1,
					get_query: () => ({ filters: { enabled: 1 } }) },
				{ fieldname: "reason", fieldtype: "Small Text", label: __("ملاحظة") },
			],
			primary_action_label: __("أرسل الطلب"),
			primary_action(v) {
				frappe.call({
					method: "paris_erp.discounts.request_invoice_discount_approval",
					args: { invoice: frm.doc.name, reason_code: v.reason_code, reason: v.reason || "" },
					freeze: true,
				}).then((r) => {
					d.hide();
					if (r && r.message) {
						frappe.msgprint(__("تم إرسال الطلب {0}. بعد الموافقة اضغط Submit بدون أي تعديل على الفاتورة.", [r.message.approval]));
					}
				});
			},
		});
		d.show();
	}

	frappe.ui.form.on("Sales Invoice", {
		refresh(frm) {
			if (frm.doc.docstatus === 0 && !frm.is_new() && !frm.doc.is_return) {
				frm.add_custom_button(__("طلب موافقة خصم"), () => paris_request_discount(frm));
			}
		},
	});
})();
