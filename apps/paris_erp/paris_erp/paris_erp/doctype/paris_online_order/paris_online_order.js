// F27 (D-085) online orders: phone-first buttons (Arabic). Every action is checked again on the server (D-097, branch isolation).
const PARIS_OO = "paris_erp.online_orders.";
const PARIS_OO_NEXT = {
	New: [["Confirmed", "تأكيد الطلب"], ["Cancelled", "إلغاء الطلب"]],
	Confirmed: [["Packed", "اتجهز (اتغلف)"], ["Cancelled", "إلغاء الطلب"]],
	Packed: [["Shipped", "اتشحن"], ["Cancelled", "إلغاء الطلب"]],
	Shipped: [["Delivered", "اتسلم للعميل"], ["Refused", "العميل رفض الاستلام"], ["Returned", "مرتجع من شركة الشحن"]],
};

function paris_oo_move(frm, status) {
	const fields = [];
	if (status === "Shipped") {
		fields.push({ fieldname: "courier", fieldtype: "Link", options: "Supplier", label: "شركة الشحن", reqd: 1 });
		fields.push({ fieldname: "tracking_no", fieldtype: "Data", label: "رقم الشحنة", reqd: 1 });
		fields.push({ fieldname: "notify_customer", fieldtype: "Check", label: "ابعت للعميل رسالة واتساب (تتسجل في الطابور بس)" });
	}
	if (["Cancelled", "Refused", "Returned"].includes(status)) {
		fields.push({ fieldname: "reason", fieldtype: "Small Text", label: "السبب (10 حروف على الأقل)", reqd: 1 });
	}
	const go = (v) => frappe.call({ method: PARIS_OO + "set_status", args: Object.assign({ name: frm.doc.name, status: status }, v || {}),
		freeze: true, callback: () => frm.reload_doc() });
	if (!fields.length) {
		return frappe.confirm(__("متأكد؟"), () => go());
	}
	const d = new frappe.ui.Dialog({ title: __("تغيير الحالة"), fields: fields, primary_action_label: __("تأكيد"),
		primary_action: (v) => { d.hide(); go(v); } });
	d.show();
}

frappe.ui.form.on("PARIS Online Order", {
	refresh(frm) {
		(PARIS_OO_NEXT[frm.doc.status] || []).forEach(([status, label]) => frm.add_custom_button(__(label), () => paris_oo_move(frm, status), __("الحالة")));
		frm.add_custom_button(__("عرض بيانات العميل"), () => frappe.call({ method: PARIS_OO + "customer_contact", args: { name: frm.doc.name },
			callback: (r) => r.message && frappe.msgprint({ title: __("بيانات العميل"), indicator: "blue",
				message: [r.message.customer_name, r.message.phone, r.message.governorate, r.message.address].map((x) => frappe.utils.escape_html(x || "")).join("<br>") }) }));
	},
});

// HELP-1: the shared (؟) helper (public/js/paris_help.js) is put on the line below by the server's include, so it travels with this script
// {% include "paris_erp/public/js/paris_help.js" %}
// HELP-1 (D-133 (2)): the (؟) of this form and the hints of its key fields; the text is help/paris_online_order.json, put into this script by the server's include
frappe.ui.form.on("PARIS Online Order", {
	refresh(frm) {
		if (window.paris_help) window.paris_help.form(frm, JSON.parse(`{% include "paris_erp/help/paris_online_order.json" %}`));
	},
});
