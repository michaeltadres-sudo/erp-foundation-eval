// F13 D-099: the old / new supplier price of a flagged purchase document is not stored on the document; the button asks the server, which
// shows it only to the people the owner allows (SUP-PRICE-NOTE). A refusal or an "ask the owner" answer is shown by the server's message.
(function () {
	const show = function (frm) {
		if (!frm.doc.paris_price_alert || frm.is_new()) return;
		frm.add_custom_button(__("سعر المورد"), function () {
			frappe.call({
				method: "paris_erp.supplier_watch.price_note",
				type: "GET",
				args: { doctype: frm.doctype, name: frm.doc.name },
				callback: function (r) {
					if (r.message && r.message.note) {
						frappe.msgprint({ title: __("سعر المورد: القديم والجديد"), message: frappe.utils.escape_html(r.message.note).replace(/\n/g, "<br>") });
					}
				},
			});
		});
	};
	frappe.ui.form.on("Purchase Invoice", { refresh: show });
	frappe.ui.form.on("Purchase Receipt", { refresh: show });
})();
