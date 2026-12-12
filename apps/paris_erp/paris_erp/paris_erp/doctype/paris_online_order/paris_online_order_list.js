// F27 (D-085): the online orders list, with the two reports (Arabic, phone-first).
frappe.listview_settings["PARIS Online Order"] = {
	onload(listview) {
		const esc = frappe.utils.escape_html;
		listview.page.add_inner_button(__("تقرير القنوات والحملات"), () => frappe.call({ method: "paris_erp.online_orders.channel_report",
			callback: (r) => frappe.msgprint({ title: __("الطلبات ونسبة المرتجع"), message: (r.message.rows || []).map((x) =>
				`${esc(x.channel)} / ${esc(x.campaign)}: ${x.orders} طلب، اتسلم ${x.delivered}، مرتجع ${x.returned}، رفض ${x.refused}، نسبة المرتجع ${x.return_rate}%`).join("<br>") || __("مفيش") }) }));
		listview.page.add_inner_button(__("التحصيل المتأخر عند شركات الشحن"), () => frappe.call({ method: "paris_erp.online_orders.unpaid_cod",
			callback: (r) => frappe.msgprint({ title: __("فلوس عند شركات الشحن"), message: (r.message.rows || []).map((x) =>
				`${esc(x.courier_name || x.courier)}: ${x.orders} طلب، ${format_currency(x.amount)}، أقدم طلب من ${x.oldest_days} يوم`).join("<br>") || __("مفيش") }) }));
	},
};
