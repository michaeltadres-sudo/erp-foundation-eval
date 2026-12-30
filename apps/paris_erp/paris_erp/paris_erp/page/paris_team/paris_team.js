/* TEAM-1 step 2: «فريقك» (/desk/paris-team), the owner's managers on his phone. Arabic, right to left, one column, big buttons.
 * Server: paris_erp.team.overview (GET, owner only; reading changes nothing), paris_erp.team.act (POST, the state he saw is sent, so a
 * second tap or a second phone gets the card as it is now), paris_erp.team.run_now (POST, once in ten minutes). Nothing is kept on the
 * phone: no figure in the browser's storage, and a failed load shows only the time of the last good one. */

// TEAM pure begin
const STATUS_AR = {
	ok: "كله تمام", cards: "عنده حاجة ليك", incomplete: "بياناتي ناقصة", failed: "ما قدرتش أراجع", not_run: "لسه ما راجعش",
	waiting: "مستني ميزة تتبني", learning: "تحت التدريب", not_built: "لسه ما اتبناش",
};
const BUTTONS = [
	{ action: "seen", label: "شفته" },
	{ action: "mine", label: "هتابعه بنفسي" },
	{ action: "snooze", label: "أجّله", days: true },
	{ action: "dismiss", label: "مش مشكلة", reason: true },
	{ action: "wrong", label: "التنبيه ده غلط", reason: true },
	{ action: "close", label: "اقفله", reason: true },
];
function statusText(s) {
	return STATUS_AR[s] || "";
}
function headerText(n, urgent) {
	if (!n) return "مفيش حاجة مستنياك";
	return "محتاجينك في " + n + (urgent ? "، منهم " + urgent + " عاجل" : "");
}
function filterCards(cards, branch, manager) {
	return (cards || []).filter((c) => (!branch || c.branch === branch) && (!manager || c.manager === manager));
}
function _day(t) {
	const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(t || ""));
	return m ? Date.UTC(+m[1], +m[2] - 1, +m[3]) / 86400000 : null;
}
function sinceText(first, now) {
	const a = _day(first), b = _day(now);
	if (a === null || b === null) return "";
	const d = Math.max(0, Math.round(b - a));
	return d === 0 ? "من النهارده" : d === 1 ? "من امبارح" : "من " + d + " يوم";
}
function safeRoute(u) {
	if (typeof u !== "string" || u.charAt(0) !== "/" || u.indexOf("//") !== -1 || u.indexOf("\\") !== -1) return false;
	return u.indexOf("/app/") === 0 || u.indexOf("/desk/") === 0 || u.indexOf("/paris-") === 0;
}
function buttonsFor(card) {
	const can = new Set((card && card.can) || []);
	return BUTTONS.filter((b) => can.has(b.action));
}
// TEAM pure end

frappe.pages["paris-team"].on_page_load = function (wrapper) {
	"use strict";
	const esc = (s) => frappe.utils.escape_html(s == null ? "" : String(s));
	const num = (v) => esc(format_number(v || 0, null, 0));
	const page = frappe.ui.make_app_page({ parent: wrapper, title: "فريقك", single_column: true });
	const $body = $('<div dir="rtl" class="pt-root" style="text-align:right;max-width:640px;margin:auto"></div>').appendTo(page.main);
	$(`<style>
.pt-root{overflow-wrap:anywhere}
.pt-root .btn{white-space:normal;max-width:100%}
.pt-root .pt-mgr>span{min-width:0}
.pt-root .pt-card{border:1px solid var(--border-color);border-radius:10px;padding:12px;margin-bottom:12px;background:var(--card-bg)}
.pt-root .pt-head{font-size:20px;font-weight:600;margin:6px 0 12px}
.pt-root .pt-urgent{color:var(--red-600)}
.pt-root .pt-muted{color:var(--text-muted);font-size:13px}
.pt-root .pt-btns{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px}
.pt-root .pt-btns .btn{min-height:44px;padding:8px 14px;font-size:15px}
.pt-root .pt-mgr{display:flex;justify-content:space-between;gap:8px;padding:6px 0;border-bottom:1px solid var(--border-color)}
.pt-root .pt-mgr:last-child{border-bottom:0}
.pt-root .pt-title{font-size:16px;font-weight:600;overflow-wrap:anywhere}
.pt-root select{min-height:44px;width:100%;margin-bottom:8px}
</style>`).appendTo($body);
	const $main = $("<div></div>").appendTo($body);
	const busy = new Set();
	const MIN_REASON = 5;
	let running = false;
	// Frappe answers a timeout or a deadlock with its own message and never ends the call: give up after 60 s so the card is free again
	const withTimeout = (p) => Promise.race([p, new Promise((_, no) => setTimeout(() => no(new Error("timeout")), 60000))]);
	let data = null, lastGood = "", branch = "", manager = "";

	page.set_primary_action("راجع دلوقتي", () => runNow());
	page.set_secondary_action("تحديث", () => load());

	function mgrName(id) {
		const m = ((data && data.managers) || []).find((x) => x.id === id);
		return m ? m.name_ar : "";
	}

	function cardHtml(c) {
		const size = [];
		if (c.amount != null) size.push(num(c.amount) + " جنيه");
		if (c.quantity != null) size.push("العدد " + num(c.quantity));
		const steps = (c.steps || []).map((s) => `<li>${esc(s)}</li>`).join("");
		const ev = (c.evidence || []).filter((e) => safeRoute(e.url)).map((e) => `<a class="btn btn-default btn-sm" data-go="${esc(e.url)}">${esc(e.label)}</a>`).join("");
		const go = safeRoute(c.route) ? `<a class="btn btn-default" data-go="${esc(c.route)}">افتح الشاشة</a>` : "";
		const btns = buttonsFor(c).map((b) => `<button class="btn ${b.action === "seen" ? "btn-primary" : "btn-default"}" data-card="${esc(c.name)}" data-act="${b.action}">${esc(b.label)}</button>`).join("");
		const urgent = c.severity === "High" || c.severity === "Critical";
		return `<div class="pt-card" data-name="${esc(c.name)}">
<div class="pt-muted">${c.learning ? esc("تحت التدريب") + " · " : ""}${esc(mgrName(c.manager))}${c.branch ? " · " + esc(c.branch) : ""} · ${esc(sinceText(c.first_seen, data.as_of))}${c.occurrences > 1 ? " · اتكرر " + num(c.occurrences) + " مرة" : ""}</div>
<div class="pt-title ${urgent ? "pt-urgent" : ""}">${esc(c.headline)}</div>
${size.length ? `<div>${size.join(" · ")}</div>` : ""}
${steps ? `<ul style="margin:6px 0 0;padding-inline-start:18px">${steps}</ul>` : ""}
<div class="pt-btns">${go}${ev}</div>
<div class="pt-btns">${btns}</div></div>`;
	}

	function render() {
		const d = data;
		const cards = filterCards(d.cards, branch, manager);
		const branches = [...new Set((d.cards || []).map((c) => c.branch).filter(Boolean))].sort();
		const mgrs = d.managers.map((m) => `<div class="pt-mgr"><span>${esc(m.name_ar)}${m.open ? " (" + num(m.open) + ")" : ""}</span>
<span class="${m.status === "failed" || m.status === "incomplete" ? "pt-urgent" : "pt-muted"}">${esc(statusText(m.status))}</span></div>`).join("");
		const closed = (d.closed || []).map((c) => `<div class="pt-mgr"><span>${esc(c.headline)}</span><span class="pt-muted">${esc(String(c.closed_on || "").slice(0, 16))}</span></div>`).join("");
		$main.html(`<div class="pt-head ${d.urgent ? "pt-urgent" : ""}">${esc(headerText(d.needs_you, d.urgent))}</div>
${d.enabled ? "" : `<div class="pt-card pt-muted">${esc("الفريق مقفول: مفيش رسايل بتتبعت. الكروت بتظهر هنا لما تضغط «راجع دلوقتي».")}</div>`}
${d.snoozed ? `<div class="pt-muted" style="margin-bottom:8px">${esc("مأجّل: " + d.snoozed)}</div>` : ""}
<div class="pt-card"><div class="pt-title">مديرينك</div>${mgrs}</div>
<select class="form-control" data-f="branch"><option value="">كل الفروع</option>${branches.map((b) => `<option value="${esc(b)}"${b === branch ? " selected" : ""}>${esc(b)}</option>`).join("")}</select>
<select class="form-control" data-f="manager"><option value="">كل المديرين</option>${d.managers.filter((m) => m.open).map((m) => `<option value="${esc(m.id)}"${m.id === manager ? " selected" : ""}>${esc(m.name_ar)}</option>`).join("")}</select>
${cards.map(cardHtml).join("") || `<div class="pt-card pt-muted">${esc("مفيش كروت هنا")}</div>`}
${closed ? `<div class="pt-card"><div class="pt-title">اللي اتحل</div>${closed}</div>` : ""}
<div class="pt-card"><button class="btn btn-default" data-morning="1">${esc("شوف رسالة الصبح")}</button><div data-morning-box></div></div>
<div class="pt-muted">آخر تحديث ${esc(lastGood)}</div>`);
	}

	$main.on("click", "[data-morning]", function () {
		showMorning(this);
	});
	$main.on("change", "select[data-f]", function () {
		if (this.dataset.f === "branch") branch = this.value;
		else manager = this.value;
		render();
	});
	$main.on("click", "[data-go]", function () {
		const u = this.dataset.go;
		if (!safeRoute(u)) return;
		if (/^\/(app|desk)\//.test(u)) frappe.set_route(u.replace(/^\/(app|desk)\//, "").split("/").map(decodeURIComponent));
		else window.location.href = u;
	});
	$main.on("click", "button[data-act]", function () {
		const c = ((data && data.cards) || []).find((x) => x.name === this.dataset.card);
		const b = BUTTONS.find((x) => x.action === this.dataset.act);
		if (!c || !b) return;
		if (b.reason) {
			frappe.prompt([{ fieldname: "reason", fieldtype: "Small Text", label: "ليه؟ (كلمتين)", reqd: 1 }], (v) => {
				if (String(v.reason || "").trim().length < MIN_REASON) {
					frappe.msgprint("اكتب السبب في كلمتين على الأقل");
					return;
				}
				answer(c, b.action, { reason: v.reason });
			}, b.label, "تمام");
		} else if (b.days) {
			frappe.prompt([{ fieldname: "days", fieldtype: "Select", label: "أجّله قد إيه؟", options: "1\n3\n7", default: "1", reqd: 1 }],
				(v) => answer(c, b.action, { days: v.days }), b.label, "تمام");
		} else {
			answer(c, b.action, {});
		}
	});

	async function answer(card, action, extra) {
		if (busy.has(card.name)) return;
		busy.add(card.name);
		$main.find(`[data-name="${CSS.escape(card.name)}"] button`).prop("disabled", true);
		try {
			const r = await withTimeout(frappe.xcall("paris_erp.team.act", Object.assign({ card: card.name, action: action, expected_state: card.state }, extra), "POST"));
			if (r.changed === false) frappe.show_alert({ message: "الكارت ده اتغيّر من مكان تاني، ودي حالته دلوقتي", indicator: "orange" });
			await load();
		} catch (e) {
			$main.find(`[data-name="${CSS.escape(card.name)}"] button`).prop("disabled", false);
		} finally {
			busy.delete(card.name);
		}
	}

	async function showMorning(btn) {
		const $box = $main.find("[data-morning-box]");
		if (busy.has("morning")) return;
		busy.add("morning");
		btn.disabled = true;
		try {
			const m = await withTimeout(frappe.xcall("paris_erp.team.morning_preview", {}, "GET", { silent: true }));
			$box.html(`<div class="pt-muted" style="margin:8px 0">${esc("دي معاينة بس: الرسالة مش بتتبعت لحد ما يتربط رقم للإرسال.")}</div>
<div style="white-space:pre-wrap;border:1px solid var(--border-color);border-radius:8px;padding:10px">${esc(m.text)}</div>`);
		} catch (e) {
			$box.html(`<div class="pt-muted">${esc("مش قادر يجهّز المعاينة دلوقتي. جرّب تاني.")}</div>`);
		} finally {
			busy.delete("morning");
			btn.disabled = false;
		}
	}

	async function runNow() {
		if (running) return;
		running = true;
		try {
			await withTimeout(frappe.xcall("paris_erp.team.run_now", {}, "POST"));
			await load();
		} catch (e) {
			/* the server's own message is shown (TOO_SOON: ten minutes) */
		} finally {
			running = false;
		}
	}

	async function load() {
		if (!data) $main.html(`<div class="pt-muted">${esc("جاري التحميل...")}</div>`);
		try {
			data = await withTimeout(frappe.xcall("paris_erp.team.overview", {}, "GET", { silent: true }));
			lastGood = String(data.as_of || "").slice(11, 16);
			render();
		} catch (e) {
			data = null;
			$main.html(`<div class="pt-card">${esc("مش قادر يحمّل دلوقتي. جرّب «تحديث».")}${lastGood ? `<div class="pt-muted">${esc("آخر تحديث " + lastGood)}</div>` : ""}</div>`);
		}
	}
	load();
};
