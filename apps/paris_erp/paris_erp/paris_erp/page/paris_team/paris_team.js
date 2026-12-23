/* TEAM-1 T2 (D-139) «فريقك»: desk page /desk/paris-team (docs/design/TEAM1_DESIGN.md 2.8). Arabic, right to left, one column for a phone.
 * Server: paris_erp.team.overview / my_cards (GET, the owner) and act / run_now (POST, the owner signed in as himself). Every rule is the server's:
 * this page only shows what it is given. Opening it changes nothing; «شفته» and every other action is a POST from a press. Nothing is kept in
 * the browser: offline it shows the last update time only. */
frappe.pages["paris-team"].on_page_load = function (wrapper) {
	"use strict";
	const esc = (s) => frappe.utils.escape_html(s == null ? "" : String(s));
	const num = (v) => Number(v || 0).toLocaleString("en-US", { maximumFractionDigits: 2 });
	const SEV = { Critical: "عاجل جداً", High: "عاجل", Medium: "متوسط", Low: "بسيط" };
	const SEV_COLOR = { Critical: "#b3261e", High: "#d93025", Medium: "#e8a000", Low: "#57606a" };
	const STATE = { new: "جديد", seen: "شفته", assigned: "متكلف بيه حد", snoozed: "مؤجل", dismissed: "متسكت", closed: "اتقفل" };
	const ACT = { seen: "شفته", snooze: "أجّل", dismiss: "سكّت", wrong: "غلط", close: "اتحل" };
	const page = frappe.ui.make_app_page({ parent: wrapper, title: "فريقك", single_column: true });
	const $body = $('<div dir="rtl" class="paris-team" style="text-align:right;max-width:560px;margin:auto;padding:4px"></div>').appendTo(page.main);
	$("<style>").text(
		".paris-team .pt-card{border:1px solid #d0d7de;border-radius:12px;padding:10px;margin:8px 0;background:#fff}" +
		".paris-team .pt-big{font-size:22px;font-weight:700}" +
		".paris-team .pt-btn{min-height:44px;min-width:84px;margin:4px;font-size:16px;border-radius:10px}" +
		".paris-team .pt-sev{display:inline-block;border-radius:10px;color:#fff;padding:2px 8px;font-size:12px}" +
		".paris-team .pt-muted{color:#57606a;font-size:13px}" +
		".paris-team .pt-fig{display:inline-block;margin:2px 6px 2px 0}" +
		"@media (max-width:380px){.paris-team .pt-big{font-size:19px}.paris-team .pt-btn{min-width:72px;font-size:15px}}"
	).appendTo($body);
	let filter = { manager: null };
	let last_ok = null;
	page.set_primary_action("تحديث", () => load());
	page.set_secondary_action("شغّلهم دلوقتي", () => run_now());

	function btn(label, fn, cls) {
		return $('<button class="btn pt-btn ' + (cls || "btn-default") + '"></button>').text(label).on("click", fn);
	}

	// only a link of this site (a relative path) is opened; anything else is shown as text
	function link(href, label) {
		const h = String(href || "");
		if (!h.startsWith("/") || h.startsWith("//")) return "";
		return '<a href="' + esc(h) + '">' + esc(label) + "</a>";
	}

	function figures(list) {
		return (list || []).map((f) => '<span class="pt-fig">' + esc(f.label) + ": <b>" + esc(typeof f.value === "number" ? num(f.value) : f.value) +
			"</b>" + (f.cost ? ' <span class="pt-muted">(تكلفة)</span>' : "") + "</span>").join("");
	}

	function ask_reason(title, then) {
		const d = new frappe.ui.Dialog({
			title: title,
			fields: [{ fieldname: "reason", fieldtype: "Small Text", label: "السبب (10 حروف على الأقل)", reqd: 1 }],
			primary_action_label: "تمام",
			primary_action(v) { d.hide(); then(v.reason || ""); },
		});
		d.show();
	}

	function ask_days(then) {
		const d = new frappe.ui.Dialog({
			title: "أجّل كام يوم",
			fields: [{ fieldname: "days", fieldtype: "Select", label: "الأيام", options: "1\n3\n7", default: "1", reqd: 1 }],
			primary_action_label: "أجّل",
			primary_action(v) { d.hide(); then(v.days); },
		});
		d.show();
	}

	function do_act(x, action) {
		const send = (extra) => frappe.call({ method: "paris_erp.team.act", type: "POST",
			args: Object.assign({ card: x.name, action: action, expected_state: x.state }, extra || {}) })
			.then((r) => {
				const m = r.message || {};
				if (m.changed === false) frappe.show_alert({ message: "الكارت اتغير قبل ما تدوس، دي حالته دلوقتي", indicator: "orange" });
				load();
			});
		if (action === "snooze") return ask_days((days) => send({ days: days }));
		if (action === "dismiss" || action === "wrong" || action === "close") return ask_reason(esc(ACT[action] + ": " + (x.headline || "")), (reason) => send({ reason: reason }));
		send();
	}

	function run_now() {
		frappe.call({ method: "paris_erp.team.run_now", type: "POST", args: {} }).then((r) => {
			const m = r.message || {};
			frappe.show_alert({ message: m.summary === "busy" ? "الفريق شغال دلوقتي، جرّب كمان شوية" : "الفريق راجع دلوقتي", indicator: "green" });
			load();
		});
	}

	function card(x) {
		const sev = '<span class="pt-sev" style="background:' + (SEV_COLOR[x.severity] || "#57606a") + '">' + esc(SEV[x.severity] || x.severity) + "</span>";
		const $c = $('<div class="pt-card"></div>').html(
			"<div>" + sev + ' <span class="pt-muted">' + esc(x.manager_label) + " — " + esc(x.label) + " — " + esc(STATE[x.state] || x.state) + "</span></div>" +
			'<div style="font-size:17px;margin:6px 0">' + esc(x.headline) + "</div>" +
			(x.branch ? '<div class="pt-muted">الفرع: ' + esc(x.branch) + "</div>" : "") +
			"<div>" + figures(x.figures) + "</div>" +
			(x.back_again_of ? '<div class="pt-muted">رجعت تاني بعد ما اتقفلت</div>' : "") +
			"<div>" + link(x.route, "افتح الشاشة بتاعتها") + "</div>");
		const row = $("<div></div>").appendTo($c);
		(x.actions || []).forEach((a) => row.append(btn(ACT[a] || a, () => do_act(x, a), a === "seen" ? "btn-primary" : "btn-default")));
		return $c;
	}

	function manager_card(m) {
		const $m = $('<div class="pt-card" style="cursor:pointer"></div>').html(
			'<div class="pt-big">' + esc(m.label) + (m.open ? " (" + esc(m.open) + ")" : "") + "</div>" +
			'<div class="pt-muted">' + esc(m.summary) + "</div>");
		$m.on("click", () => { filter.manager = filter.manager === m.manager ? null : m.manager; load(); });
		if (filter.manager === m.manager) $m.css("border-color", "#0b3d91");
		return $m;
	}

	// offline: only the time of the last update stays; the cards and their figures are taken off the screen (P4)
	function offline() {
		$body.children(":not(style)").remove();
		$body.append('<div class="pt-card pt-offline pt-muted">مفيش نت دلوقتي. آخر تحديث: ' + esc(last_ok || "—") + "</div>");
	}

	// a refusal or a server error is said as such, not as «مفيش نت» (design 2.8: the refused state)
	function failed(xhr) {
		if (!navigator.onLine) return offline();
		$body.children(":not(style)").remove();
		const refused = xhr && (xhr.status === 403 || xhr.status === 401);
		$body.append('<div class="pt-card pt-muted">' + (refused ? "الشاشة دي ليك إنت بس، ومش متاحة للحساب ده." : "حصلت مشكلة وأنا بجيب الفريق، جرّب تاني بعد شوية.") + "</div>");
	}

	function load() {
		if (!navigator.onLine) return offline();
		frappe.call({ method: "paris_erp.team.overview", type: "GET" }).then((r) => {
			const m = r.message || {};
			last_ok = frappe.datetime.now_datetime();
			$body.children(":not(style)").remove();
			page.set_title("فريقك" + (m.open ? " (" + esc(m.open) + ")" : ""));
			if (!m.enabled) $body.append('<div class="pt-card pt-muted">الفريق مقفول دلوقتي: الكروت القديمة بتظهر، ومفيش مراجعة جديدة لحد ما تشغّله من الإعدادات.</div>');
			$body.append('<div class="pt-card"><div class="pt-big">' + esc(m.summary) + "</div>" +
				(m.late_today ? '<div class="pt-muted">' + esc(m.late_today) + "</div>" : "") +
				(m.missed_today ? '<div class="pt-muted">مراجعة الصبح فاتت النهارده</div>' : "") +
				'<div class="pt-muted">آخر تحديث: ' + esc(last_ok) + "</div></div>");
			(m.managers || []).forEach((x) => $body.append(manager_card(x)));
			const cards = (m.cards || []).filter((x) => !filter.manager || x.manager === filter.manager);
			$body.append('<h4 style="margin-top:14px">' + (filter.manager ? "كروت المدير ده" : "كل الكروت المفتوحة") + "</h4>");
			if (!cards.length) $body.append('<p class="pt-muted">مفيش كروت مفتوحة هنا.</p>');
			cards.forEach((x) => $body.append(card(x)));
			$body.append(btn("اللي اتحل", () => closed(), "btn-default"));
		}, (xhr) => failed(xhr));
	}

	function closed() {
		frappe.call({ method: "paris_erp.team.my_cards", type: "GET", args: { state: "closed" } }).then((r) => {
			const list = (r.message || {}).cards || [];
			$body.find(".pt-closed").remove();
			const $w = $('<div class="pt-closed"></div>').appendTo($body);
			if (!list.length) $w.append('<p class="pt-muted">مفيش حاجة اتحلت لسه.</p>');
			list.slice(0, 30).forEach((x) => $w.append('<div class="pt-card pt-muted">' + esc(x.headline) + " — " + esc(x.closed_on || "") + " — " + esc(x.close_reason || "") + "</div>"));
		});
	}

	const here = () => (frappe.get_route() || [])[0] === "paris-team";
	window.addEventListener("offline", () => { if (here()) offline(); });
	window.addEventListener("online", () => { if (here()) load(); });
	load();
};
