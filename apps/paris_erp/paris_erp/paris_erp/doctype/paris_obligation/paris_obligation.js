// F34 (D-086) fixed obligations: the phone-friendly buttons of the desk form. Nothing here pays or posts: "اتدفع" links an EXISTING submitted
// Payment Entry / Journal Entry; the server (paris_erp.obligations) checks who may do it and everything about the document.
frappe.ui.form.on("PARIS Obligation", {
	refresh(frm) {
		if (frm.is_new()) {
			return;
		}
		const call = (method, args) => frappe.call({method: "paris_erp.obligations." + method, args: Object.assign({name: frm.doc.name}, args)})
			.then((r) => { if (r && r.message && r.message.amount_mismatch) { frappe.msgprint(__("المبلغ المدفوع مختلف عن المتوقع (الفرق: {0})", [r.message.difference])); } frm.reload_doc(); });
		if (frm.doc.status === "Open") {
			frm.add_custom_button(__("اتدفع (ربط مستند دفع)"), () => {
				const d = new frappe.ui.Dialog({
					title: __("اتدفع: اختار مستند الدفع الموجود"),
					fields: [
						{fieldname: "payment_doctype", fieldtype: "Select", label: __("نوع المستند"), options: "Payment Entry\nJournal Entry", default: "Payment Entry", reqd: 1},
						{fieldname: "payment_document", fieldtype: "Dynamic Link", label: __("رقم المستند"), options: "payment_doctype", reqd: 1},
						{fieldname: "note", fieldtype: "Small Text", label: __("ملاحظة")},
					],
					primary_action_label: __("تأكيد"),
					primary_action(v) { d.hide(); call("mark_done", v); },
				});
				d.show();
			});
			frm.add_custom_button(__("اتجدد / خلص من غير دفع"), () => {
				const d = new frappe.ui.Dialog({
					title: __("اتجدد أو خلص"),
					fields: [
						{fieldname: "new_due_date", fieldtype: "Date", label: __("الميعاد الجديد (لو اتجدد)")},
						{fieldname: "note", fieldtype: "Small Text", label: __("ملاحظة"), reqd: 1},
					],
					primary_action_label: __("تأكيد"),
					primary_action(v) { d.hide(); call("mark_done", v); },
				});
				d.show();
			});
			frm.add_custom_button(__("إلغاء الالتزام"), () => {
				frappe.prompt({fieldname: "reason", fieldtype: "Small Text", label: __("السبب"), reqd: 1}, (v) => call("cancel", v), __("إلغاء الالتزام"));
			});
		}
		if (frm.doc.status === "Done" && frm.doc.payment_document) {
			frm.add_custom_button(__("فك ربط الدفع"), () => {
				frappe.prompt({fieldname: "reason", fieldtype: "Small Text", label: __("السبب"), reqd: 1}, (v) => call("unlink_payment", v), __("فك ربط الدفع"));
			});
		}
	},
});

// HELP-1: the shared (؟) helper (public/js/paris_help.js) is put on the line below by the server's include, so it travels with this script
// {% include "paris_erp/public/js/paris_help.js" %}
// HELP-1 (D-133 (2)): the (؟) of this form and the hints of its key fields; the text is help/paris_obligation.json, put into this script by the server's include
frappe.ui.form.on("PARIS Obligation", {
	refresh(frm) {
		if (window.paris_help) window.paris_help.form(frm, JSON.parse(`{% include "paris_erp/help/paris_obligation.json" %}`));
	},
});
