// PARIS ERP: Cancel on a cash difference Journal Entry must not offer to cancel its POS Closing Entry through
// "Cancel All" (that would reopen the cashier's session). The entry is cancelled by cancelling its closing; paris_erp
// refuses a direct cancel with a message that says so. ERPNext's own setup sets the stock list first.
// Wrapped so that both PARIS form scripts can load in the same page without name clashes.
(() => {
	const PARIS_CANCEL_IGNORE = ["POS Closing Entry"];

	function paris_add_cancel_ignore(frm) {
		frm.ignore_doctypes_on_cancel_all = frm.ignore_doctypes_on_cancel_all || [];
		PARIS_CANCEL_IGNORE.forEach((dt) => {
			if (!frm.ignore_doctypes_on_cancel_all.includes(dt)) frm.ignore_doctypes_on_cancel_all.push(dt);
		});
	}

	frappe.ui.form.on("Journal Entry", {
		setup: paris_add_cancel_ignore,
		refresh: paris_add_cancel_ignore,
	});
})();
