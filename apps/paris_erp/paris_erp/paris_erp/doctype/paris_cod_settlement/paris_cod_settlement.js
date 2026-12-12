// F27 (D-085): post only the matched rows (another accountant than the uploader), or discard a wrong sheet.
frappe.ui.form.on("PARIS COD Settlement", {
	refresh(frm) {
		if (frm.doc.status !== "To Review") { return; }
		frm.add_custom_button(__("ترحيل الصفوف المتطابقة"), () => frappe.confirm(__("هيتعمل قيد واحد بالصفوف المتطابقة بس. متأكد؟"), () =>
			frappe.call({ method: "paris_erp.online_orders.post_settlement", args: { name: frm.doc.name }, freeze: true, callback: () => frm.reload_doc() })));
		frm.add_custom_button(__("إلغاء الشيت"), () => frappe.prompt({ fieldname: "reason", fieldtype: "Small Text", label: "السبب", reqd: 1 }, (v) =>
			frappe.call({ method: "paris_erp.online_orders.discard_settlement", args: { name: frm.doc.name, reason: v.reason }, callback: () => frm.reload_doc() })));
	},
});
