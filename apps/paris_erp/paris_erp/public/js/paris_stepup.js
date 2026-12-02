// D-047 WP3b / D-052 RA-13: the owner's step-up in the desk. The control is ALWAYS the server check (paris_erp.stepup, access_control, limits); this file only helps a person to answer it.
//
// 1. The dialog. When a request is refused with [STEP_UP_REQUIRED] (or [STEP_UP_REQUIRED:lower_mode]) the owner is asked for the code of his authenticator app, the code is sent to
//    paris_erp.stepup.verify, and the request that was refused (it had written nothing) is sent ONCE more.
// 2. The device key (D-052). The owner may register this browser as a device: a WebCrypto ECDSA P-256 key pair is made with a NON-EXTRACTABLE private key, kept in IndexedDB; the public key
//    is registered on the server (with a code). From then on every write request to the site carries the header X-Paris-Proof = kid.time.nonce.signature (the signature covers the key id,
//    the time, a nonce, the HTTP method and the path), made by that key. The cookie alone is no longer enough for the owner's security actions: a copied cookie has no key.
//    A new browser is enrolled by an already registered one: it makes a request (its public key), the owner approves it there with a code.
(function () {
	if (!window.$ || !window.frappe) {
		return;
	}
	var DB = "paris_owner_device", STORE = "keys", PREFIX = "paris-proof-v1";
	var enc = new TextEncoder();
	var offset = 0; // seconds: server time minus browser time, from the Date header of any response
	var keyRecord = null; // {user, kid, privateKey, publicKey, pending}

	function b64(bytes) {
		var s = "";
		bytes = new Uint8Array(bytes);
		for (var i = 0; i < bytes.length; i++) s += String.fromCharCode(bytes[i]);
		return btoa(s);
	}
	function b64u(bytes) {
		return b64(bytes).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
	}
	function hex(bytes) {
		return Array.prototype.map.call(new Uint8Array(bytes), function (x) { return ("0" + x.toString(16)).slice(-2); }).join("");
	}

	// ---- IndexedDB (the private key is a non-extractable CryptoKey: it can be stored and used, never read)
	function openDb() {
		return new Promise(function (resolve, reject) {
			var rq = indexedDB.open(DB, 1);
			rq.onupgradeneeded = function () { rq.result.createObjectStore(STORE, { keyPath: "user" }); };
			rq.onsuccess = function () { resolve(rq.result); };
			rq.onerror = function () { reject(rq.error); };
		});
	}
	function idb(mode, fn) {
		return openDb().then(function (db) {
			return new Promise(function (resolve, reject) {
				var tx = db.transaction(STORE, mode), out = fn(tx.objectStore(STORE));
				tx.oncomplete = function () { resolve(out && out.result); };
				tx.onerror = function () { reject(tx.error); };
			});
		});
	}
	function load() {
		var user = frappe.session && frappe.session.user;
		if (!user || user === "Guest" || !window.indexedDB || !window.crypto || !crypto.subtle) {
			keyRecord = null;
			return Promise.resolve(null);
		}
		return idb("readonly", function (s) { return s.get(user); }).then(function (rec) { keyRecord = rec || null; return keyRecord; }, function () { keyRecord = null; return null; });
	}
	function save(rec) {
		keyRecord = rec;
		return idb("readwrite", function (s) { return s.put(rec); });
	}

	// ---- the proof header
	function pathOf(url) {
		var a = document.createElement("a");
		a.href = url;
		var p = a.pathname;
		return decodeURIComponent(p.charAt(0) === "/" ? p : "/" + p);
	}
	function proof(method, url) {
		var rec = keyRecord, ts = String(Math.floor(Date.now() / 1000 + offset)), nonce = b64u(crypto.getRandomValues(new Uint8Array(16)));
		var message = [PREFIX, rec.kid, ts, nonce, method.toUpperCase(), pathOf(url)].join("|");
		return crypto.subtle.sign({ name: "ECDSA", hash: "SHA-256" }, rec.privateKey, enc.encode(message)).then(function (sig) {
			return [rec.kid, ts, nonce, b64u(sig)].join(".");
		});
	}
	function shouldSign(options) {
		return !!(keyRecord && keyRecord.kid && !keyRecord.pending && keyRecord.user === frappe.session.user && options && options.crossDomain === false &&
			(options.type || "GET").toUpperCase() !== "GET" && !(options.xhrFields && options.xhrFields.responseType) && (options.url || "").indexOf("/api/") !== -1);
	}
	// jQuery transport: signs asynchronously, then makes the same XMLHttpRequest jQuery would have made
	$.ajaxTransport("+*", function (options) {
		if (!shouldSign(options)) {
			return undefined;
		}
		var xhr = null, aborted = false;
		return {
			send: function (headers, complete) {
				proof(options.type, options.url).then(function (header) {
					if (aborted) return;
					xhr = new XMLHttpRequest();
					xhr.open(options.type, options.url, true);
					var h = $.extend({}, headers);
					if (!h["X-Requested-With"]) h["X-Requested-With"] = "XMLHttpRequest";
					Object.keys(h).forEach(function (k) { xhr.setRequestHeader(k, h[k]); });
					xhr.setRequestHeader("X-Paris-Proof", header);
					if (options.xhrFields) Object.keys(options.xhrFields).forEach(function (k) { xhr[k] = options.xhrFields[k]; });
					if (options.mimeType && xhr.overrideMimeType) xhr.overrideMimeType(options.mimeType);
					if (options.timeout) xhr.timeout = options.timeout;
					xhr.onload = function () { complete(xhr.status, xhr.statusText, { text: xhr.responseText }, xhr.getAllResponseHeaders()); };
					xhr.onerror = function () { complete(0, "error"); };
					xhr.ontimeout = function () { complete(0, "timeout"); };
					xhr.send(options.hasContent && options.data !== undefined ? options.data : null);
				}, function () { complete(0, "error"); });
			},
			abort: function () { aborted = true; if (xhr) xhr.abort(); },
		};
	});
	$(document).ajaxComplete(function (event, xhr) {
		try {
			var d = xhr && xhr.getResponseHeader && xhr.getResponseHeader("Date");
			if (d) offset = Math.round(Date.parse(d) / 1000 - Date.now() / 1000);
		} catch (e) { /* the offset stays */ }
	});

	// ---- the device API (also what the tests drive)
	function newPair() {
		return crypto.subtle.generateKey({ name: "ECDSA", namedCurve: "P-256" }, false, ["sign", "verify"]).then(function (pair) {
			return crypto.subtle.exportKey("spki", pair.publicKey).then(function (spki) {
				return crypto.subtle.digest("SHA-256", spki).then(function (d) {
					return { privateKey: pair.privateKey, publicKey: b64(spki), kid: hex(d).slice(0, 32) };
				});
			});
		});
	}
	var paris = (frappe.paris_device = {
		state: function () { return load().then(function (r) { return r ? { registered: !r.pending, pending: !!r.pending, kid: r.kid } : { registered: false, pending: false, kid: null }; }); },
		// first device, or any device when this browser is already registered / the server is not bound yet: the code is the owner's own
		register: function (otp, label) {
			return newPair().then(function (p) {
				return frappe.xcall("paris_erp.stepup.register_device", { otp: otp, public_key: p.publicKey, label: label || "" }).then(function (r) {
					return save({ user: frappe.session.user, kid: p.kid, privateKey: p.privateKey, publicKey: p.publicKey, pending: false }).then(function () { return r; });
				});
			});
		},
		// a new browser while the account already has a device: makes a key and returns its public key for the owner to approve on a registered device
		request: function () {
			return newPair().then(function (p) {
				return save({ user: frappe.session.user, kid: p.kid, privateKey: p.privateKey, publicKey: p.publicKey, pending: true }).then(function () { return p.publicKey; });
			});
		},
		// on a registered device: approve the public key of a new browser (a code of the owner, a request signed by this device)
		approve: function (publicKey, label, otp) {
			return frappe.xcall("paris_erp.stepup.register_device", { otp: otp, public_key: publicKey, label: label || "" });
		},
		// on the new browser, after the approval: the pending key becomes the device key
		activate: function () {
			return load().then(function (r) {
				if (!r || !r.pending) return false;
				r.pending = false;
				return save(r).then(function () { return true; });
			});
		},
		revoke: function (kid, otp) { return frappe.xcall("paris_erp.stepup.revoke_device", { kid: kid, otp: otp }); },
		list: function () { return frappe.xcall("paris_erp.stepup.list_devices"); },
		forget: function () { // this browser only: removes the local key (the server keeps the device until it is revoked)
			var user = frappe.session.user;
			keyRecord = null;
			return idb("readwrite", function (s) { return s.delete(user); });
		},
		dialog: function () {
			var d = new frappe.ui.Dialog({
				title: __("Owner device (PARIS)"),
				fields: [
					{ fieldname: "info", fieldtype: "HTML" },
					{ fieldname: "otp", fieldtype: "Data", label: __("Code of your authenticator app") },
					{ fieldname: "label", fieldtype: "Data", label: __("Name of this device") },
					{ fieldname: "public_key", fieldtype: "Small Text", label: __("Public key of a new browser (to approve)") },
				],
				primary_action_label: __("Register this browser"),
				primary_action: function (v) {
					paris.register(v.otp, v.label).then(function () { frappe.show_alert({ message: __("This browser is registered"), indicator: "green" }); d.hide(); },
						function () { d.hide(); });
				},
				secondary_action_label: __("Approve the browser with the key above"),
				secondary_action: function () {
					var v = d.get_values();
					paris.approve(v.public_key, v.label, v.otp).then(function () { frappe.show_alert({ message: __("Device approved"), indicator: "green" }); d.hide(); });
				},
			});
			paris.state().then(function (s) {
				d.get_field("info").$wrapper.html("<p>" + (s.registered ? __("This browser is a registered device.") : s.pending ? __("This browser waits for approval.") : __("This browser is not registered.")) + "</p>");
			});
			d.show();
			return d;
		},
	});
	load();

	// the user menu entry (best effort: the API above is what matters)
	$(document).on("startup", function () {
		load();
		try {
			var menu = $(".dropdown-navbar-user .dropdown-menu").first();
			if (menu.length && !menu.find(".paris-owner-device").length) {
				$('<a class="dropdown-item paris-owner-device" href="#">' + __("Owner device (PARIS)") + "</a>").on("click", function (e) { e.preventDefault(); paris.dialog(); }).appendTo(menu);
			}
		} catch (e) { /* no menu: the API remains */ }
	});

	// ---- the dialog that answers [STEP_UP_REQUIRED]
	var asking = false;
	$(document).ajaxComplete(function (event, xhr, settings) {
		if (!xhr || xhr.status !== 403 || !settings || settings.paris_stepup_retried || asking) {
			return;
		}
		var text = xhr.responseText || "";
		var m = text.match(/\[STEP_UP_REQUIRED(?::(\w+))?\]/);
		if (!m || (settings.url || "").indexOf("paris_erp.stepup.") !== -1) {
			return;
		}
		if (text.indexOf("[DEVICE_PROOF_REQUIRED]") !== -1 && !(keyRecord && keyRecord.kid && !keyRecord.pending)) {
			frappe.msgprint(__("This account has a registered device and this browser is not it. Use the registered device, or ask for the server path (docs/PARIS_WP3_ROLLBACK.md)."));
			return;
		}
		var purpose = m[1] || null;
		asking = true;
		// Frappe shows the refusal text as a message of its own: the code prompt replaces it (otherwise two dialogs sit on top of each other)
		[0, 300, 800].forEach(function (ms) { setTimeout(function () { try { if (frappe.hide_msgprint) frappe.hide_msgprint(); } catch (e) { /* nothing to hide */ } }, ms); });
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
