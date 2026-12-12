// F27 (D-085): upload a courier's settlement sheet (.xlsx). Nothing is posted by the upload; an accountant reviews, then another one posts.
frappe.listview_settings["PARIS COD Settlement"] = {
	onload(listview) {
		listview.page.add_inner_button(__("رفع شيت تسوية شركة الشحن"), () => {
			const d = new frappe.ui.Dialog({ title: __("شيت التسوية (Excel)"), fields: [
				{ fieldname: "courier", fieldtype: "Link", options: "Supplier", label: "شركة الشحن", reqd: 1 },
				{ fieldname: "file", fieldtype: "HTML", options: '<input type="file" accept=".xlsx" class="paris-cod-file">' }],
				primary_action_label: __("رفع"), primary_action(v) {
					const f = d.$wrapper.find(".paris-cod-file")[0].files[0];
					if (!f) { return frappe.msgprint(__("اختار الملف")); }
					const rd = new FileReader();
					rd.onload = () => frappe.call({ method: "paris_erp.online_orders.upload_settlement", freeze: true,
						args: { courier: v.courier, filename: f.name, content: String(rd.result).split(",")[1] },
						callback: (r) => { d.hide(); frappe.set_route("Form", "PARIS COD Settlement", r.message.name); } });
					rd.readAsDataURL(f);
				} });
			d.show();
		});
	},
};
