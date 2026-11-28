// PARIS ERP: the closing's Cancel button must cancel the closing itself, whose before_cancel hook cancels the
// cash difference Journal Entry. Without this, Frappe's "Cancel All" would cancel the linked Journal Entry first,
// which paris_erp refuses (only its closing may cancel it). ERPNext's own setup sets the stock list first.
// Wrapped so that both PARIS form scripts can load in the same page without name clashes.
(() => {
	const PARIS_CANCEL_IGNORE = ["Journal Entry"];

	function paris_add_cancel_ignore(frm) {
		frm.ignore_doctypes_on_cancel_all = frm.ignore_doctypes_on_cancel_all || [];
		PARIS_CANCEL_IGNORE.forEach((dt) => {
			if (!frm.ignore_doctypes_on_cancel_all.includes(dt)) frm.ignore_doctypes_on_cancel_all.push(dt);
		});
	}

	frappe.ui.form.on("POS Closing Entry", {
		setup: paris_add_cancel_ignore,
		refresh: paris_add_cancel_ignore,
	});
})();
