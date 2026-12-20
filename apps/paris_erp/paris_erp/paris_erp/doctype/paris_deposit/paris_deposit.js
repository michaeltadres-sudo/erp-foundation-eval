// F21 (D-084) customer deposits: phone-first buttons (Arabic). Every action is checked again on the server (D-097, branch isolation, the owner's refund rule).
const PARIS_DEP = "paris_erp.deposits.";

function paris_dep_till(frm, label, then) {
	const d = new frappe.ui.Dialog({ title: __(label), fields: [
		{ fieldname: "pos_profile", fieldtype: "Link", options: "POS Profile", label: __("الكاشير (لازم وردية مفتوحة باسمك)"), reqd: 1,
			default: frm.doc.pos_profile, get_query: () => ({ filters: { warehouse: frm.doc.branch } }) },
	], primary_action_label: __("تأكيد"), primary_action: (v) => { d.hide(); then(v); } });
	d.show();
}

frappe.ui.form.on("PARIS Deposit", {
	refresh(frm) {
		if (frm.doc.status === "Open") {
			frm.add_custom_button(__("استلام العميل"), () => paris_dep_till(frm, "استلام العميل: فاتورة بالباقي " + format_currency(frm.doc.balance_due),
				(v) => frappe.call({ method: PARIS_DEP + "pickup", args: { name: frm.doc.name, pos_profile: v.pos_profile }, freeze: true,
					callback: (r) => { frm.reload_doc(); if (r.message) frappe.show_alert({ message: __("اتعملت الفاتورة ") + r.message.sales_invoice, indicator: "green" }); } })));
			frm.add_custom_button(__("إلغاء الحجز"), () => {
				const d = new frappe.ui.Dialog({ title: __("إلغاء الحجز وإرجاع العربون"), fields: [
					{ fieldname: "reason", fieldtype: "Small Text", label: __("السبب (10 حروف على الأقل)"), reqd: 1 },
					{ fieldname: "pos_profile", fieldtype: "Link", options: "POS Profile", label: __("الكاشير اللي هيرجع الفلوس (وردية مفتوحة)"),
						default: frm.doc.pos_profile, get_query: () => ({ filters: { warehouse: frm.doc.branch } }) },
					{ fieldname: "refund_amount", fieldtype: "Currency", label: __("مبلغ مختلف عن القاعدة (للمالك أو بإذنه بس)") },
				], primary_action_label: __("إلغاء الحجز"), primary_action: (v) => {
					d.hide();
					frappe.call({ method: PARIS_DEP + "cancel", args: { name: frm.doc.name, reason: v.reason, pos_profile: v.pos_profile, refund_amount: v.refund_amount || null },
						freeze: true, callback: (r) => { frm.reload_doc(); if (r.message) frappe.msgprint(__("المرتجع للعميل: ") + format_currency(r.message.refund_amount)
							+ "<br>" + __("المحتفظ به: ") + format_currency(r.message.kept_amount)); } });
				} });
				d.show();
			});
		}
		frm.add_custom_button(__("عرض موبايل العميل"), () => frappe.call({ method: PARIS_DEP + "contact", args: { name: frm.doc.name },
			callback: (r) => r.message && frappe.msgprint({ title: __("موبايل العميل"), indicator: "blue",
				message: [r.message.customer_name, r.message.phone].map((x) => frappe.utils.escape_html(x || "")).join("<br>") }) }));
	},
});

// HELP-1: the shared (؟) helper (public/js/paris_help.js) is put on the line below by the server's include, so it travels with this script
// {% include "paris_erp/public/js/paris_help.js" %}
// HELP-1 (D-133 (2)): the (؟) of this form and the hints of its key fields; the text is help/paris_deposit.json, put into this script by the server's include
frappe.ui.form.on("PARIS Deposit", {
	refresh(frm) {
		if (window.paris_help) window.paris_help.form(frm, JSON.parse(`{% include "paris_erp/help/paris_deposit.json" %}`));
	},
});
