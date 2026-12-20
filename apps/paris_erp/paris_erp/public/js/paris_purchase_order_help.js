/* HELP-1 (D-133 (2)): the (؟) of a purchase order the program suggested (F22: a DRAFT marked paris_auto_po, approved by the owner).
 * Only on those orders: an ordinary purchase order stays as ERPNext has it. The text is help/purchase_suggestions.json, put into this script by the
 * server's include; the panel is drawn by paris_help.js (a desk asset). */
frappe.ui.form.on("Purchase Order", {
	refresh(frm) {
		if (window.paris_help && frm.doc.paris_auto_po) window.paris_help.form(frm, JSON.parse(`{% include "paris_erp/help/purchase_suggestions.json" %}`));
	},
});
