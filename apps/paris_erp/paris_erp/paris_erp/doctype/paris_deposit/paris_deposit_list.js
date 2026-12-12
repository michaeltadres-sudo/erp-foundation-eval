// F21 (D-084): the list of deposits, a new deposit at the counter (عربون جديد) and the open reservations with their age (الحجوزات المفتوحة).
frappe.listview_settings["PARIS Deposit"] = {
	hide_name_column: false,
	get_indicator(doc) {
		const colour = { Open: "orange", "Picked Up": "green", Cancelled: "grey" }[doc.status] || "grey";
		const label = { Open: "محجوز", "Picked Up": "اتسلم", Cancelled: "ملغي" }[doc.status] || doc.status;
		return [__(label), colour, "status,=," + doc.status];
	},
	onload(listview) {
		listview.page.add_inner_button(__("عربون جديد"), () => {
			const d = new frappe.ui.Dialog({ title: __("عربون جديد (حجز قطع)"), fields: [
				{ fieldname: "pos_profile", fieldtype: "Link", options: "POS Profile", label: __("الكاشير (وردية مفتوحة باسمك)"), reqd: 1 },
				{ fieldname: "customer_name", fieldtype: "Data", label: __("اسم العميل"), reqd: 1 },
				{ fieldname: "phone", fieldtype: "Data", label: __("موبايل العميل (01xxxxxxxxx)"), reqd: 1 },
				{ fieldname: "items", fieldtype: "Table", label: __("القطع"), in_place_edit: true, reqd: 1, data: [], fields: [
					{ fieldname: "item_code", fieldtype: "Link", options: "Item", label: __("الصنف (المقاس واللون)"), in_list_view: 1, reqd: 1 },
					{ fieldname: "qty", fieldtype: "Int", label: __("العدد"), in_list_view: 1, default: 1, reqd: 1 } ] },
				{ fieldname: "deposit_amount", fieldtype: "Currency", label: __("العربون"), reqd: 1 },
				{ fieldname: "pickup_date", fieldtype: "Date", label: __("ميعاد الاستلام"), reqd: 1 },
				{ fieldname: "notes", fieldtype: "Small Text", label: __("ملاحظات") },
			], primary_action_label: __("سجّل العربون"), primary_action: (v) => {
				d.hide();
				const items = (v.items || []).filter((x) => x.item_code).map((x) => ({ item_code: x.item_code, qty: x.qty || 1 }));
				frappe.call({ method: "paris_erp.deposits.take", freeze: true, args: { pos_profile: v.pos_profile, customer_name: v.customer_name, phone: v.phone,
					items: JSON.stringify(items), deposit_amount: v.deposit_amount, pickup_date: v.pickup_date, notes: v.notes || null,
					client_uuid: frappe.utils.get_random(20) },
					callback: (r) => { if (r.message) frappe.set_route("Form", "PARIS Deposit", r.message.name); } });
			} });
			d.show();
		});
		listview.page.add_inner_button(__("الحجوزات المفتوحة"), () => frappe.call({ method: "paris_erp.deposits.open_list", callback: (r) => {
			const rows = (r.message && r.message.rows) || [];
			const esc = frappe.utils.escape_html;
			const html = rows.length ? "<table class='table table-bordered' dir='rtl'><tr><th>" + [__("الرقم"), __("العميل"), __("الفرع"), __("العربون"), __("عمره (يوم)"), __("متأخر (يوم)")].join("</th><th>")
				+ "</th></tr>" + rows.map((x) => "<tr><td>" + [esc(x.name), esc(x.customer_name), esc(x.branch), format_currency(x.deposit_amount), x.age_days,
					x.overdue_days ? "<b style='color:#c00'>" + x.overdue_days + "</b>" : "0"].join("</td><td>") + "</td></tr>").join("") + "</table>"
				: __("مفيش حجوزات مفتوحة");
			frappe.msgprint({ title: __("الحجوزات المفتوحة"), message: html, wide: true });
		} }));
	},
};
