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

// HELP-1: the shared (؟) helper (public/js/paris_help.js) is put on the line below by the server's include, so it travels with this script
// {% include "paris_erp/public/js/paris_help.js" %}
// HELP-1 (D-133 (2)): the (؟) of this form and the hints of its key fields; the text is help/paris_cod_settlement.json, put into this script by the server's include
frappe.ui.form.on("PARIS COD Settlement", {
	refresh(frm) {
		if (window.paris_help) window.paris_help.form(frm, JSON.parse(`{% include "paris_erp/help/paris_cod_settlement.json" %}`));
	},
});
