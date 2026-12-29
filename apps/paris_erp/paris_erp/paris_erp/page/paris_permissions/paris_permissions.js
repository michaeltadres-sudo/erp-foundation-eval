/* D-145 item 7: THE OWNER'S PERMISSIONS SCREEN ON THE PHONE («صلاحيات الناس», /desk/paris-permissions). Arabic, right to left, one column.
 * The server (paris_erp.permissions_screen) is the owner's only and saves every change through the PARIS Permission Rule document; this page
 * is only an editor: each feature still checks the rule itself. */
frappe.pages["paris-permissions"].on_page_load = function (wrapper) {
	"use strict";
	const esc = (s) => frappe.utils.escape_html(s == null ? "" : String(s));
	const page = frappe.ui.make_app_page({ parent: wrapper, title: "صلاحيات الناس", single_column: true });
	const $body = $('<div dir="rtl" style="text-align:right;max-width:760px;margin:auto"></div>').appendTo(page.main);
	const SAY = { Grant: "مسموح", Ask: "يستأذنك", Block: "ممنوع" };
	const COLOR = { Grant: "green", Ask: "orange", Block: "red" };
	const DUR = [
		["week", "أسبوع"],
		["month", "شهر"],
		["three_months", "3 شهور"],
		["none", "من غير نهاية"],
		["date", "لحد يوم معيّن"],
	];
	let who = null;
	const pill = (d) => `<span class="indicator-pill ${COLOR[d] || "gray"}">${esc(SAY[d] || d)}</span>`;
	// people and person are GET-only on the server; set_rule and stop_all are POST
	const API = {
		people: ["paris_erp.permissions_screen.people", "GET"],
		person: ["paris_erp.permissions_screen.person", "GET"],
		set_rule: ["paris_erp.permissions_screen.set_rule", "POST"],
		stop_all: ["paris_erp.permissions_screen.stop_all", "POST"],
	};
	const get = (m, args) => frappe.xcall(API[m][0], args || {}, API[m][1]);

	async function listPeople() {
		who = null;
		page.set_title("صلاحيات الناس");
		const r = await get("people").catch(() => null);
		if (!r) {
			$body.get(0).innerHTML = `<div class="text-muted" style="padding:20px">${esc("الشاشة دي للمالك بس.")}</div>`;
			return;
		}
		$body.get(0).innerHTML = r.people.length
			? r.people
					.map(
						(p) => `<div class="frappe-card" style="padding:12px;margin:8px 0;cursor:pointer" data-user="${esc(p.user)}">
<b>${esc(p.full_name)}</b> <span class="text-muted">${esc(p.job)}</span>
<div class="text-muted small">${esc((p.branches || []).join("، ") || "من غير فرع")}${
							p.rules ? " — " + esc(p.rules) + " " + esc("اختيار ليك") : ""
						}${p.nearest_end ? " — " + esc("أقرب نهاية") + " " + esc(p.nearest_end) : ""}</div></div>`
					)
					.join("")
			: `<div class="text-muted" style="padding:20px">${esc("مفيش موظفين لسه.")}</div>`;
	}

	async function openPerson(user) {
		const r = await get("person", { user });
		who = r;
		page.set_title(r.full_name);
		$body.get(0).innerHTML = `<div style="margin:8px 0"><button class="btn btn-default btn-sm" data-back="1">${esc("رجوع للناس")}</button>
<span class="text-muted" style="margin-inline-start:8px">${esc(r.job)} — ${esc((r.branches || []).join("، ") || "من غير فرع")}</span></div>
<div class="text-muted small" style="margin-bottom:8px">${esc("قدام كل حاجة: اللي ماشي دلوقتي، وتحتها اللي وظيفته بتديهوله. اضغط على أي سطر عشان تغيّره.")}</div>
${r.groups
	.map(
		(g) => `<details class="frappe-card" style="padding:10px;margin:8px 0"><summary><b>${esc(g.label)}</b></summary>${g.actions
			.map(
				(a) => `<div style="padding:8px 0;border-top:1px solid var(--border-color);cursor:pointer" data-action="${esc(a.action)}">
<div>${esc(a.label)} ${pill(a.now)}</div>
<div class="text-muted small">${esc("وظيفته بتديله:")} ${esc(SAY[a.default])}${a.rules
					.map((x) => " — " + esc("اختيارك:") + " " + esc(SAY[x.decision]) + (x.branch ? " " + esc("في") + " " + esc(x.branch) : "") + (x.valid_until ? " " + esc("لحد") + " " + esc(x.valid_until) : ""))
					.join("")}</div></div>`
			)
			.join("")}</details>`
	)
	.join("")}
<div style="margin:16px 0"><button class="btn btn-danger btn-sm" data-stop="1">${esc("إيقاف كل صلاحياته")}</button></div>`;
	}

	function change(a) {
		const branches = (who.branches || []).map((b) => ({ label: b, value: b }));
		const d = new frappe.ui.Dialog({
			title: a.label,
			fields: [
				{ fieldtype: "HTML", options: `<div dir="rtl">${esc("دلوقتي:")} ${pill(a.now)} — ${esc("وظيفته بتديله:")} ${esc(SAY[a.default])}</div>` },
				{
					fieldname: "decision",
					fieldtype: "Select",
					label: "يبقى",
					reqd: 1,
					options: [
						{ label: "مسموح", value: "Grant" },
						{ label: "يستأذنك الأول", value: "Ask" },
						{ label: "ممنوع", value: "Block" },
						{ label: "زي ما وظيفته بتديله", value: "Default" },
					],
				},
				{ fieldname: "branch", fieldtype: "Select", label: "في", options: [{ label: "كل الفروع", value: "" }].concat(branches) },
				{ fieldname: "duration", fieldtype: "Select", label: "لمدة", options: DUR.map(([v, l]) => ({ label: l, value: v })), default: "none" },
				{ fieldname: "date", fieldtype: "Date", label: "لحد يوم", depends_on: "eval:doc.duration=='date'", mandatory_depends_on: "eval:doc.duration=='date'" },
				{ fieldname: "reason", fieldtype: "Small Text", label: "السبب", reqd: 1 },
			],
			primary_action_label: "كمّل",
			primary_action(v) {
				const duration = v.duration === "date" ? v.date : v.duration;
				if (!duration) return frappe.msgprint(esc("اختار المدة، ولو «لحد يوم معيّن» اختار اليوم."));
				const after = v.decision === "Default" ? SAY[a.default] + " (" + "زي وظيفته" + ")" : SAY[v.decision];
				frappe.confirm(
					`<div dir="rtl">${esc(who.full_name)} — ${esc(a.label)}<br>${esc("قبل:")} ${esc(SAY[a.now])}<br>${esc("بعد:")} ${esc(after)}${
						v.branch ? " " + esc("في") + " " + esc(v.branch) : ""
					}<br>${esc("السبب:")} ${esc(v.reason)}</div>`,
					async () => {
						await get("set_rule", { user: who.user, action: a.action, decision: v.decision, reason: v.reason, branch: v.branch || null, duration });
						d.hide();
						frappe.show_alert({ message: esc("اتسجل"), indicator: "green" });
						openPerson(who.user);
					}
				);
			},
		});
		d.show();
	}

	$body.on("click", "[data-user]", (e) => openPerson(e.currentTarget.dataset.user));
	$body.on("click", "[data-back]", () => listPeople());
	$body.on("click", "[data-action]", (e) => {
		const id = e.currentTarget.dataset.action;
		for (const g of who.groups) for (const a of g.actions) if (a.action === id) return change(a);
	});
	$body.on("click", "[data-stop]", () => {
		frappe.prompt(
			[{ fieldname: "reason", fieldtype: "Small Text", label: "السبب", reqd: 1 }],
			(v) =>
				frappe.confirm(`<div dir="rtl">${esc("إيقاف كل صلاحياته")}: ${esc(who.full_name)}. ${esc("قبل: زي ما هي. بعد: كله ممنوع لحد ما تغيّره.")}</div>`, async () => {
					await get("stop_all", { user: who.user, reason: v.reason });
					openPerson(who.user);
				}),
			"إيقاف كل صلاحياته",
			"كمّل"
		);
	});
	page.add_inner_button("الناس", () => listPeople());
	listPeople();
};
