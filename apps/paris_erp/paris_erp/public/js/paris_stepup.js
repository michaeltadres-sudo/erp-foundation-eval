// D-047 WP3b (OD-7): the dialog that answers the server's "[STEP_UP_REQUIRED]". It is a convenience: the control is the server check (paris_erp.stepup, access_control, limits).
// When a request is refused with [STEP_UP_REQUIRED] (or [STEP_UP_REQUIRED:lower_mode]) the owner is asked for the code of his authenticator app, the code is sent to
// paris_erp.stepup.verify, and the request that was refused (it had written nothing) is sent ONCE more. Nothing is stored in the browser.
(function () {
	if (!window.$ || !window.frappe) {
		return;
	}
	var asking = false;
	$(document).ajaxComplete(function (event, xhr, settings) {
		if (!xhr || xhr.status !== 403 || !settings || settings.paris_stepup_retried || asking) {
			return;
		}
		var text = xhr.responseText || "";
		var m = text.match(/\[STEP_UP_REQUIRED(?::(\w+))?\]/);
		if (!m || (settings.url || "").indexOf("paris_erp.stepup.verify") !== -1) {
			return;
		}
		var purpose = m[1] || null;
		asking = true;
		frappe.prompt(
			[{ fieldname: "otp", fieldtype: "Data", label: __("Code of your authenticator app"), reqd: 1 }],
			function (values) {
				frappe.call({
					method: "paris_erp.stepup.verify",
					type: "POST",
					args: { otp: values.otp, purpose: purpose },
					callback: function () {
						asking = false;
						$.ajax($.extend({}, settings, { paris_stepup_retried: true }));
					},
					error: function () {
						asking = false;
					},
				});
			},
			purpose === "lower_mode" ? __("Confirm: lower the access guard mode") : __("Confirm: security action of the owner"),
			__("Verify")
		);
		setTimeout(function () {
			asking = false;
		}, 120000);
	});
})();
