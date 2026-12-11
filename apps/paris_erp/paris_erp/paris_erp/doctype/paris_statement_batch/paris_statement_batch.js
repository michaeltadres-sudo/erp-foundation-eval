// F11 (D-083): the owner's review of a statement batch from his phone. The server decides (STM-APPROVE, the owner's own session, every figure and
// PDF checked again); this button only asks.
frappe.ui.form.on("PARIS Statement Batch", {
	refresh(frm) {
		frm.add_custom_button(__("كشوف العملاء"), () => frappe.set_route("List", "PARIS Customer Statement", { batch: frm.doc.name }));
		if (frm.doc.status !== "Draft") return;
		frm.add_custom_button(__("اعتماد الدفعة"), () => {
			frappe.prompt([{ fieldname: "note", fieldtype: "Small Text", label: __("ملاحظة (اختياري)") }], (v) => {
				frappe.call({ method: "paris_erp.statements.approve_batch", type: "POST", args: { batch: frm.doc.name, note: v.note },
					freeze: true, freeze_message: __("جاري التحقق من الكشوف...") })
					.then((r) => { frappe.msgprint(__("تم الاعتماد: {0} رسالة واتساب في الانتظار (لم يُرسل شيء).", [r.message.messages_queued])); frm.reload_doc(); });
			}, __("اعتماد كشوف الحساب"), __("اعتماد"));
		}).addClass("btn-primary");
	},
});
