// D-047 WP3b / D-052 RA-13: the owner's step-up in the desk. The control is ALWAYS the server check (paris_erp.stepup, access_control, limits); this file only helps a person to answer it.
//
// 1. The dialog. When a request is refused with [STEP_UP_REQUIRED] (or [STEP_UP_REQUIRED:lower_mode]) the owner is asked for the code of his authenticator app, the code is sent to
//    paris_erp.stepup.verify, and the request that was refused (it had written nothing) is sent ONCE more.
// 2. The device key (D-052). The owner may register this browser as a device: a WebCrypto ECDSA P-256 key pair is made with a NON-EXTRACTABLE private key, kept in IndexedDB; the public key
//    is registered on the server (with a code). From then on every write request to the site carries the header X-Paris-Proof = v2.kid.time.nonce.signature (D-057 NF-2: the
//    signature covers the key id, the time, a SERVER nonce used once, the HTTP method, the path with the query string and the sha256 of the body), made by that key. The cookie alone is no longer enough for the owner's security actions: a copied cookie has no key.
//    A new browser is enrolled by an already registered one: it makes a request (its public key), the owner approves it there with a code.
// 3. The passkey (D-058 OD-A2-2). Instead of the WebCrypto key the owner may register a WebAuthn platform passkey (phone / laptop; synced passkeys allowed), with user verification
//    REQUIRED. A passkey does not sign every request: when a request is refused with [PROOF_NONCE:n] [PROOF_OP:op] (a server nonce bound to THAT operation), the passkey signs a
//    challenge = sha256("paris-proof-wa1|kid|n|op|METHOD|path?query|sha256(body)") and the identical request is sent once more with X-Paris-Proof = wa1.kid.n.authData.clientData.sig.
//    The assertion is good for that one operation and once only (the server consumes the nonce, checks UP and UV, the origin, the relying party and the counter).
(function () {
	if (!window.$ || !window.frappe) {
		return;
	}
	var DB = "paris_owner_device", STORE = "keys", PREFIX = "paris-proof-v2";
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

	// ---- the proof header (D-057 NF-2, proof v2): a SERVER nonce (single use, bound to this session), the time, the method, the path WITH the query string, and the sha256
	// of the exact body that is sent. The nonces come from paris_erp.stepup.nonce (a small pool, refilled when low); a nonce that the server has not issued is refused.
	var pool = [], poolAt = 0, NONCE_URL = "paris_erp.stepup.nonce";
	function targetOf(url) {
		var a = document.createElement("a");
		a.href = url;
		var p = a.pathname;
		p = decodeURIComponent(p.charAt(0) === "/" ? p : "/" + p);
		var q = a.search && a.search.length > 1 ? a.search.slice(1) : "";
		return q ? p + "?" + q : p;
	}
	function nextNonce() {
		if (pool.length && Date.now() - poolAt < 90000) return Promise.resolve(pool.shift());
		return new Promise(function (resolve, reject) {
			var x = new XMLHttpRequest();
			x.open("POST", "/api/method/" + NONCE_URL, true);
			x.setRequestHeader("Content-Type", "application/x-www-form-urlencoded; charset=UTF-8");
			x.setRequestHeader("X-Frappe-CSRF-Token", frappe.csrf_token || "");
			x.setRequestHeader("X-Requested-With", "XMLHttpRequest");
			x.onload = function () {
				try {
					var m = JSON.parse(x.responseText).message;
					pool = (m && m.nonces) || [];
					poolAt = Date.now();
					if (pool.length) return resolve(pool.shift());
				} catch (e) { /* no nonce */ }
				reject(new Error("no nonce"));
			};
			x.onerror = function () { reject(new Error("no nonce")); };
			x.send("count=10");
		});
	}
	function unb64u(s) {
		s = String(s || "").replace(/-/g, "+").replace(/_/g, "/");
		while (s.length % 4) s += "=";
		var bin = atob(s), out = new Uint8Array(bin.length);
		for (var i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
		return out;
	}
	function isPasskey() {
		return !!(keyRecord && keyRecord.type === "webauthn" && keyRecord.kid && keyRecord.user === frappe.session.user);
	}
	function proofChallengeOf(text) {
		var n = /\[PROOF_NONCE:([A-Za-z0-9_-]+)\]/.exec(text || ""), o = /\[PROOF_OP:([0-9a-f]{32})\]/.exec(text || "");
		return n && o ? { nonce: n[1], op: o[1] } : null;
	}
	// the passkey signs ONE operation: the nonce the server bound to it, the method, the path with the query and the exact body
	function passkeyProof(method, url, data, ch) {
		var rec = keyRecord, bytes = bodyBytes(data);
		if (!ch || !bytes || !isPasskey() || !navigator.credentials) return Promise.reject(new Error("no passkey"));
		return crypto.subtle.digest("SHA-256", bytes).then(function (bodySha) {
			var text = ["paris-proof-wa1", rec.kid, ch.nonce, ch.op, method.toUpperCase(), targetOf(url), hex(bodySha)].join("|");
			return crypto.subtle.digest("SHA-256", enc.encode(text));
		}).then(function (challenge) {
			return navigator.credentials.get({ publicKey: { challenge: challenge, rpId: location.hostname, timeout: 60000, userVerification: "required",
				allowCredentials: [{ type: "public-key", id: unb64u(rec.credentialId) }] } });
		}).then(function (cred) {
			var r = cred.response;
			return ["wa1", rec.kid, ch.nonce, b64u(r.authenticatorData), b64u(r.clientDataJSON), b64u(r.signature)].join(".");
		});
	}
	// review C RC-5: before the passkey is asked, the owner sees WHICH operation it will sign (method, path with the query, the body), and confirms it
	function confirmOperation(method, url, data) {
		return new Promise(function (resolve, reject) {
			var body = typeof data === "string" ? data : "";
			try { body = decodeURIComponent(body.replace(/\+/g, " ")); } catch (e) { /* shown as sent */ }
			var html = '<div class="paris-pending-op"><p>' + __("Your passkey will sign this operation, and only this one:") + "</p><pre style=\"white-space: pre-wrap\">" +
				frappe.utils.escape_html(method.toUpperCase() + " " + targetOf(url)) + "\n" + frappe.utils.escape_html(body.slice(0, 600)) + "</pre></div>";
			frappe.confirm(html, function () { resolve(); }, function () { reject(new Error("cancelled")); });
		});
	}
	// one request with the passkey: sent, and when refused with an operation-bound nonce, signed and sent ONCE more
	function passkeySend(method, url, data) {
		function raw(header) {
			return new Promise(function (resolve) {
				var x = new XMLHttpRequest();
				x.open(method, url, true);
				x.setRequestHeader("Content-Type", "application/x-www-form-urlencoded; charset=UTF-8");
				x.setRequestHeader("X-Frappe-CSRF-Token", frappe.csrf_token || "");
				x.setRequestHeader("X-Requested-With", "XMLHttpRequest");
				if (header) x.setRequestHeader("X-Paris-Proof", header);
				x.onload = function () { resolve(x); };
				x.onerror = function () { resolve(x); };
				x.send(data);
			});
		}
		return raw(null).then(function (x) {
			var ch = x.status === 403 && proofChallengeOf(x.responseText);
			if (!ch) return x;
			return passkeyProof(method, url, data, ch).then(raw);
		});
	}
	function bodyBytes(data) {
		if (data === undefined || data === null) return enc.encode("");
		if (typeof data === "string") return enc.encode(data);
		return null; // FormData / Blob: not signed (a security action has no file)
	}
	function proof(method, url, data) {
		var rec = keyRecord, bytes = bodyBytes(data);
		if (!bytes) return Promise.reject(new Error("body not signable"));
		return Promise.all([nextNonce(), crypto.subtle.digest("SHA-256", bytes)]).then(function (r) {
			var nonce = r[0], ts = String(Math.floor(Date.now() / 1000 + offset));
			var message = [PREFIX, rec.kid, ts, nonce, method.toUpperCase(), targetOf(url), hex(r[1])].join("|");
			return crypto.subtle.sign({ name: "ECDSA", hash: "SHA-256" }, rec.privateKey, enc.encode(message)).then(function (sig) {
				return ["v2", rec.kid, ts, nonce, b64u(sig)].join(".");
			});
		});
	}
	function shouldSign(options) {
		return !!(keyRecord && keyRecord.kid && !keyRecord.pending && keyRecord.type !== "webauthn" && keyRecord.user === frappe.session.user && options && options.crossDomain === false &&
			(options.type || "GET").toUpperCase() !== "GET" && !(options.xhrFields && options.xhrFields.responseType) && (options.url || "").indexOf("/api/") !== -1 &&
			(options.url || "").indexOf(NONCE_URL) === -1 && (options.data === undefined || options.data === null || typeof options.data === "string"));
	}
	// jQuery transport: signs asynchronously, then makes the same XMLHttpRequest jQuery would have made
	$.ajaxTransport("+*", function (options) {
		if (!shouldSign(options)) {
			return undefined;
		}
		var xhr = null, aborted = false;
		return {
			send: function (headers, complete) {
				var body = options.hasContent && options.data !== undefined ? options.data : null;
				proof(options.type, options.url, body).then(function (header) {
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
					xhr.send(body);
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
		state: function () { return load().then(function (r) { return r ? { registered: !r.pending, pending: !!r.pending, kid: r.kid, type: r.type || "webcrypto" } : { registered: false, pending: false, kid: null }; }); },
		// D-058 (OD-A2-2): a passkey of this phone / computer (platform authenticator, user verification REQUIRED) as the owner device; a code of the authenticator app as well
		registerPasskey: function (otp, label, enrolmentCode) {
			if (!window.PublicKeyCredential || !navigator.credentials) return Promise.reject(new Error("this browser has no passkeys"));
			var user = frappe.session.user;
			return nextNonce().then(function (nonce) {
				return crypto.subtle.digest("SHA-256", enc.encode("paris-register-wa1|" + nonce)).then(function (challenge) {
					return navigator.credentials.create({ publicKey: {
						rp: { id: location.hostname, name: "PARIS" }, user: { id: enc.encode(user), name: user, displayName: user }, challenge: challenge,
						pubKeyCredParams: [{ type: "public-key", alg: -7 }], timeout: 60000, attestation: "none",
						authenticatorSelection: { authenticatorAttachment: "platform", residentKey: "preferred", userVerification: "required" } } });
				}).then(function (cred) {
					var r = cred.response;
					if (!r.getPublicKey || !r.getAuthenticatorData) throw new Error("this browser cannot export the passkey's public key");
					return frappe.xcall("paris_erp.stepup.register_passkey", { otp: otp, nonce: nonce, public_key: b64(r.getPublicKey()), credential_id: b64u(cred.rawId),
						authenticator_data: b64u(r.getAuthenticatorData()), client_data_json: b64u(r.clientDataJSON), label: label || "",
						enrolment_code: enrolmentCode || "" }).then(function (m) {
						return save({ user: user, kid: m.kid, type: "webauthn", credentialId: b64u(cred.rawId), pending: false }).then(function () { return m; });
					});
				});
			});
		},
		passkeySend: passkeySend,
		// first device, or any device when this browser is already registered / the server is not bound yet: the code is the owner's own
		// review C RC-4: inside a first-device window the one-time enrolment code printed by the server is needed too
		register: function (otp, label, enrolmentCode) {
			return newPair().then(function (p) {
				return frappe.xcall("paris_erp.stepup.register_device", { otp: otp, public_key: p.publicKey, label: label || "", enrolment_code: enrolmentCode || "" }).then(function (r) {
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
					{ fieldname: "enrolment_code", fieldtype: "Data", label: __("First-device enrolment code (printed by the server; only for the first device)") },
					{ fieldname: "public_key", fieldtype: "Small Text", label: __("Public key of a new browser (to approve)") },
				],
				primary_action_label: __("Register this browser"),
				primary_action: function (v) {
					paris.register(v.otp, v.label, v.enrolment_code).then(function () { frappe.show_alert({ message: __("This browser is registered"), indicator: "green" }); d.hide(); },
						function () { d.hide(); });
				},
				secondary_action_label: __("Approve the browser with the key above"),
				secondary_action: function () {
					var v = d.get_values();
					paris.approve(v.public_key, v.label, v.otp).then(function () { frappe.show_alert({ message: __("Device approved"), indicator: "green" }); d.hide(); });
				},
			});
			if (window.PublicKeyCredential) {
				// D-058: a passkey (face, fingerprint or PIN of this device) in place of the browser key
				d.add_custom_action(__("Register a passkey of this device"), function () {
					var v = d.get_values(true);
					paris.registerPasskey(v.otp, v.label, v.enrolment_code).then(function () { frappe.show_alert({ message: __("Passkey registered"), indicator: "green" }); d.hide(); }, function () { d.hide(); });
				});
			}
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
		if (text.indexOf("[DEVICE_PROOF_INVALID]") !== -1 && text.indexOf("not an active device") !== -1 && keyRecord && !keyRecord.pending) {
			// the server no longer knows this browser's key (revoked): stop signing with it, so that ordinary work goes on; the owner registers again if he wants
			paris.forget();
			frappe.msgprint(__("This browser's owner device was revoked. Register it again (user menu, Owner device (PARIS)) before security actions."));
			return;
		}
		var m = text.match(/\[STEP_UP_REQUIRED(?::(\w+))?\]/);
		if (!m || (settings.url || "").indexOf("paris_erp.stepup.") !== -1) {
			return;
		}
		if (text.indexOf("[DEVICE_REQUIRED]") !== -1) {
			// D-058 (OD-A2-3), binding mandatory and no device yet: a code cannot help; the server opens a first-device window
			frappe.msgprint(__("Mandatory device binding is on and this account has no device yet. Ask for a first-device window (server), then register this device (user menu, Owner device (PARIS))."));
			return;
		}
		var ch = proofChallengeOf(text);
		if (isPasskey() && ch && !settings.paris_passkey_signed) {
			// the step-up window may be open already: the passkey signs this operation and it is sent once more (refused again: the code prompt below)
			confirmOperation(settings.type || "GET", settings.url, settings.data).then(function () {
				return passkeyProof(settings.type || "GET", settings.url, settings.data, ch);
			}).then(function (h) {
				$.ajax($.extend({}, settings, { paris_passkey_signed: true, headers: $.extend({}, settings.headers || {}, { "X-Paris-Proof": h }) }));
			}, function () { frappe.msgprint(__("The passkey did not sign (cancelled or not available).")); });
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
				if (isPasskey()) {
					// the code goes with a passkey proof; then the refused request, signed with the nonce the server bound to it
					passkeySend("POST", "/api/method/paris_erp.stepup.verify", $.param({ otp: values.otp, purpose: purpose || "" })).then(function (x) {
						asking = false;
						if (x.status !== 200) { frappe.msgprint(__("The code or the passkey was refused.")); return; }
						return confirmOperation(settings.type || "GET", settings.url, settings.data).then(function () {
							return passkeyProof(settings.type || "GET", settings.url, settings.data, ch);
						}).then(function (h) {
							$.ajax($.extend({}, settings, { paris_stepup_retried: true, paris_passkey_signed: true, headers: $.extend({}, settings.headers || {}, { "X-Paris-Proof": h }) }));
						});
					}).catch(function () { asking = false; });
					return;
				}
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
