// F27 (D-085): the online orders list, with the two reports (Arabic, phone-first).
frappe.listview_settings["PARIS Online Order"] = {
	onload(listview) {
		const esc = frappe.utils.escape_html;
		listview.page.add_inner_button(__("طلب أونلاين جديد"), () => {
			const d = new frappe.ui.Dialog({ title: __("طلب أونلاين جديد"), primary_action_label: __("تسجيل وحجز"), fields: [
				{ fieldname: "channel", fieldtype: "Select", label: __("القناة"), options: "Instagram\nFacebook\nTikTok\nWhatsApp\nWebsite\nOther", reqd: 1 },
				{ fieldname: "campaign", fieldtype: "Data", label: __("الحملة") },
				{ fieldname: "customer_name", fieldtype: "Data", label: __("اسم العميل"), reqd: 1 },
				{ fieldname: "phone", fieldtype: "Data", label: __("الموبايل (11 رقم)"), reqd: 1 },
				{ fieldname: "governorate", fieldtype: "Select", label: __("المحافظة"), options: "القاهرة\nالجيزة\nالإسكندرية\nالقليوبية\nالشرقية\nالدقهلية\nالغربية\nالمنوفية\nالبحيرة\nكفر الشيخ\nدمياط\nبورسعيد\nالإسماعيلية\nالسويس\nالفيوم\nبني سويف\nالمنيا\nأسيوط\nسوهاج\nقنا\nالأقصر\nأسوان\nالبحر الأحمر\nالوادي الجديد\nمطروح\nشمال سيناء\nجنوب سيناء", reqd: 1 },
				{ fieldname: "address", fieldtype: "Small Text", label: __("العنوان"), reqd: 1 },
				{ fieldname: "branch", fieldtype: "Link", label: __("الفرع اللي هيتحجز منه"), options: "Warehouse", reqd: 1 },
				{ fieldname: "items", fieldtype: "Table", label: __("القطع"), in_place_edit: true, data: [], fields: [
					{ fieldname: "item_code", fieldtype: "Link", options: "Item", label: __("الصنف"), in_list_view: 1, reqd: 1 },
					{ fieldname: "qty", fieldtype: "Int", label: __("العدد"), in_list_view: 1, reqd: 1, default: 1 }] },
				{ fieldname: "notes", fieldtype: "Small Text", label: __("ملاحظات") }],
				primary_action(v) {
					frappe.call({ method: "paris_erp.online_orders.register", args: { channel: v.channel, campaign: v.campaign, customer_name: v.customer_name,
						phone: v.phone, governorate: v.governorate, address: v.address, branch: v.branch, notes: v.notes,
						items: JSON.stringify((v.items || []).map((x) => ({ item_code: x.item_code, qty: x.qty }))) },
						callback: (r) => { d.hide(); r.message && frappe.set_route("Form", "PARIS Online Order", r.message.name); } });
				} });
			d.show();
		});
		listview.page.add_inner_button(__("تقرير القنوات والحملات"), () => frappe.call({ method: "paris_erp.online_orders.channel_report",
			callback: (r) => frappe.msgprint({ title: __("الطلبات ونسبة المرتجع"), message: (r.message.rows || []).map((x) =>
				`${esc(x.channel)} / ${esc(x.campaign)}: ${x.orders} طلب، اتسلم ${x.delivered}، مرتجع ${x.returned}، رفض ${x.refused}، نسبة المرتجع ${x.return_rate}%`).join("<br>") || __("مفيش") }) }));
		listview.page.add_inner_button(__("التحصيل المتأخر عند شركات الشحن"), () => frappe.call({ method: "paris_erp.online_orders.unpaid_cod",
			callback: (r) => frappe.msgprint({ title: __("فلوس عند شركات الشحن"), message: (r.message.rows || []).map((x) =>
				`${esc(x.courier_name || x.courier)}: ${x.orders} طلب، ${format_currency(x.amount)}، أقدم طلب من ${x.oldest_days} يوم`).join("<br>") || __("مفيش") }) }));
	},
};
