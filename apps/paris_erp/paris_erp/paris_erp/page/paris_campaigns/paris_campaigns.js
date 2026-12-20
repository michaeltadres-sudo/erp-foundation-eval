// HELP-1: the shared (؟) helper (public/js/paris_help.js) is put on the line below by the server's include, so it travels with this script
// {% include "paris_erp/public/js/paris_help.js" %}
/* F28 (D-085) SEASONAL CUSTOMER CAMPAIGNS: desk page /desk/paris-campaigns (docs/features/F28.md). Arabic, right to left, made for a phone.
 * Server: paris_erp.campaigns.screen / save_campaign / preview / approve / reopen / queue_messages / close / campaign_report / recipients.
 * Every rule is the server's (who may prepare, approve, see which branch, the opt-out, the limits): this page only shows what it is given.
 * Nothing is sent from here: "queue" writes PARIS WhatsApp Message rows with status Pending. A [STEP_UP_REQUIRED] answer is handled by
 * public/js/paris_stepup.js (the code dialog, then the request is sent again once). */
frappe.pages["paris-campaigns"].on_page_load = function (wrapper) {
	"use strict";
	const esc = (s) => frappe.utils.escape_html(s == null ? "" : String(s));
	const page = frappe.ui.make_app_page({ parent: wrapper, title: "حملات المناسبات", single_column: true });
	// HELP-1 (D-133 (2)): the (؟) of this page; its text is help/paris_campaigns.json, put into this script by the server's include
	if (window.paris_help) window.paris_help.page(page, JSON.parse(`{% include "paris_erp/help/paris_campaigns.json" %}`));
	const $body = $('<div dir="rtl" style="text-align:right;max-width:760px;margin:auto"></div>').appendTo(page.main);
	const STATUS = { Draft: ["مسودة", "gray"], Approved: ["معتمدة", "blue"], Queued: ["الرسائل في الانتظار", "green"], Closed: ["مقفولة", "darkgrey"] };
	let S = null;
	page.set_primary_action("تحديث", () => load());

	const call = (method, args) => frappe.call({ method: "paris_erp.campaigns." + method, args: args || {} }).then((r) => r.message);

	function load() {
		call("screen").then((r) => { S = r; render(); });
	}

	function render() {
		$body.empty();
		if (S.prepare) $('<button class="btn btn-primary btn-sm" style="margin-bottom:12px">حملة جديدة</button>').on("click", () => edit(null)).appendTo($body);
		$body.append('<p class="text-muted small">الرسائل تُجهَّز فقط (في الانتظار) ولا تُرسل من هنا. العميل اللي طلب ما يوصلوش عروض لا تصله رسالة أبدًا.</p>');
		if (!S.campaigns.length) { $body.append("<p>لا توجد حملات.</p>"); return; }
		S.campaigns.forEach((c) => {
			const st = STATUS[c.status] || [c.status, "gray"];
			const occ = (S.occasions.find((o) => o.value === c.occasion) || {}).ar || c.occasion;
			const $c = $(`<div class="frappe-card" style="padding:12px;margin-bottom:12px">
				<div><b>${esc(c.title)}</b> <span class="indicator-pill ${st[1]}">${esc(st[0])}</span></div>
				<div class="small">${esc(occ)} — ${esc(c.starts_on)} إلى ${esc(c.ends_on)}${c.discount_code ? " — الكود " + esc(c.discount_code) : ""}${c.queued_count ? " — " + esc(c.queued_count) + " رسالة" : ""}</div>
			</div>`).appendTo($body);
			const $a = $('<div style="margin-top:8px"></div>').appendTo($c);
			const btn = (label, cls, fn) => $(`<button class="btn btn-xs ${cls}" style="margin:2px">${esc(label)}</button>`).on("click", fn).appendTo($a);
			if (c.status === "Draft" && S.prepare) { btn("تعديل", "btn-default", () => edit(c.name)); btn("معاينة", "btn-default", () => preview(c.name)); }
			if (c.status === "Approved" && S.owner) { btn("تجهيز الرسائل", "btn-primary", () => queue(c.name)); btn("رجوع لمسودة", "btn-default", () => reopen(c.name)); }
			if ((c.status === "Queued" || c.status === "Closed")) { btn("التقرير", "btn-default", () => report(c.name)); btn("العملاء", "btn-default", () => customers(c.name)); }
			if ((c.status === "Queued" || c.status === "Approved") && S.owner) btn("قفل الحملة", "btn-danger", () => closeIt(c.name));
		});
	}

	function edit(name) {
		const get = name ? frappe.db.get_doc("PARIS Campaign", name) : Promise.resolve({ occasion: "Eid al-Fitr" });
		get.then((doc) => {
			const d = new frappe.ui.Dialog({
				title: name ? "تعديل الحملة" : "حملة جديدة",
				fields: [
					{ fieldname: "title", fieldtype: "Data", label: "اسم الحملة", reqd: 1, default: doc.title },
					{ fieldname: "occasion", fieldtype: "Select", label: "المناسبة", reqd: 1, options: S.occasions.map((o) => ({ value: o.value, label: o.ar })), default: doc.occasion,
						change: () => { if (!d.get_value("template")) d.set_value("template", S.templates[d.get_value("occasion")] || ""); } },
					{ fieldname: "starts_on", fieldtype: "Date", label: "من", reqd: 1, default: doc.starts_on },
					{ fieldname: "ends_on", fieldtype: "Date", label: "إلى", reqd: 1, default: doc.ends_on },
					{ fieldname: "template", fieldtype: "Small Text", label: "نص الرسالة", default: doc.template || S.templates[doc.occasion] || "",
						description: "المسموح فقط: " + S.placeholders.map((p) => "{" + p + "}").join(" ") },
					{ fieldname: "sb1", fieldtype: "Section Break", label: "مين يوصله", collapsible: 1 },
					{ fieldname: "seg_branch", fieldtype: "Link", options: "Warehouse", label: "الفرع (آخر شراء)", default: doc.seg_branch },
					{ fieldname: "seg_item_group", fieldtype: "Link", options: "Item Group", label: "اشترى من القسم", default: doc.seg_item_group },
					{ fieldname: "seg_size", fieldtype: "Data", label: "المقاس", default: doc.seg_size },
					{ fieldname: "seg_min_spend", fieldtype: "Currency", label: "أقل مشتريات", default: doc.seg_min_spend },
					{ fieldname: "seg_spend_days", fieldtype: "Int", label: "خلال آخر (يوم)", default: doc.seg_spend_days },
					{ fieldname: "seg_lapsed_weeks", fieldtype: "Int", label: "ما اشتراش من (أسبوع) — وحشتنا: 4", default: doc.seg_lapsed_weeks },
					{ fieldname: "seg_birthday_days", fieldtype: "Int", label: "عيد ميلاده خلال (يوم)", default: doc.seg_birthday_days },
					{ fieldname: "sb2", fieldtype: "Section Break", label: "كود الخصم (اختياري)", collapsible: 1 },
					{ fieldname: "discount_code", fieldtype: "Data", label: "الكود (حروف وأرقام إنجليزي)", default: doc.discount_code },
					{ fieldname: "discount_percent", fieldtype: "Percent", label: "نسبة الخصم", default: doc.discount_percent },
					{ fieldname: "max_uses_per_customer", fieldtype: "Int", label: "مرات لكل عميل", default: doc.max_uses_per_customer || 1 },
					{ fieldname: "max_uses_total", fieldtype: "Int", label: "إجمالي المرات (0 = بلا حد)", default: doc.max_uses_total },
					{ fieldname: "valid_from", fieldtype: "Date", label: "الكود صالح من", default: doc.valid_from },
					{ fieldname: "valid_until", fieldtype: "Date", label: "لحد", default: doc.valid_until },
				],
				primary_action_label: "حفظ المسودة",
				primary_action: (v) => {
					if (name) v.name = name;
					call("save_campaign", { values: JSON.stringify(v) }).then(() => { d.hide(); frappe.show_alert({ message: "تم الحفظ", indicator: "green" }); load(); });
				},
			});
			d.show();
		});
	}

	function preview(name) {
		call("preview", { name }).then((p) => {
			const branches = p.by_branch.map((b) => `<div>— ${esc(b.branch || "بدون فرع")}: ${esc(b.count)}</div>`).join("");
			const left = Object.keys(p.left_out).map((k) => `<div>— ${esc(k)}: ${esc(p.left_out[k])}</div>`).join("");
			const probs = p.problems.length ? `<div class="text-danger">${p.problems.map(esc).join("<br>")}</div>` : "";
			const d = new frappe.ui.Dialog({ title: "معاينة الحملة" });
			$(d.body).attr("dir", "rtl").html(`<p>هتوصل لـ <b>${esc(p.count)}</b> عميل</p>${branches}
				<p class="small" style="margin-top:8px">مستبعدين:</p><div class="small">${left || "—"}</div>
				<p style="margin-top:8px">مثال الرسالة:</p><div class="frappe-card" style="padding:8px;white-space:pre-wrap">${esc(p.sample)}</div>${probs}`);
			if (S.owner && !p.problems.length) {
				d.set_primary_action("اعتماد (بكود التحقق)", () => call("approve", { name, fingerprint: p.fingerprint })
					.then(() => { d.hide(); frappe.show_alert({ message: "اتعتمدت", indicator: "green" }); load(); }));
			}
			d.show();
		});
	}

	function queue(name) {
		frappe.confirm("تجهيز رسائل الحملة؟ الرسائل هتتسجل في الانتظار ومش هتتبعت من هنا.", () =>
			call("queue_messages", { name }).then((r) => { frappe.msgprint(`اتجهزت ${esc(r.queued)} رسالة، ومستبعد ${esc(r.left_out)}.`); load(); }));
	}

	function reopen(name) {
		frappe.prompt({ fieldname: "reason", fieldtype: "Small Text", label: "السبب (10 أحرف على الأقل)", reqd: 1 }, (v) =>
			call("reopen", { name, reason: v.reason }).then(() => load()), "رجوع لمسودة");
	}

	function closeIt(name) {
		frappe.confirm("قفل الحملة؟ الكود هيبطل يشتغل في الكاشير.", () => call("close", { name }).then(() => load()));
	}

	function report(name) {
		call("campaign_report", { name }).then((r) => {
			const t = r.total;
			const rows = r.branches.map((b) => `<tr><td>${esc(b.branch_name || b.branch || "بدون فرع")}</td><td>${esc(b.reached)}</td><td>${esc(b.bought)}</td><td>${esc(b.used_code)}</td>${"sales" in b ? "<td>" + esc(format_currency(b.sales)) + "</td>" : ""}</tr>`).join("");
			const d = new frappe.ui.Dialog({ title: "تقرير الحملة: وصلتهم مقابل اشتروا" });
			$(d.body).attr("dir", "rtl").html(`<p>${esc(r.from)} — ${esc(r.to)}</p>
				<p>وصلتهم: <b>${esc(t.reached)}</b> — اشتروا: <b>${esc(t.bought)}</b> (${esc(t.conversion)}%) — استخدموا الكود: <b>${esc(t.used_code)}</b>${"sales" in t ? " — المبيعات: <b>" + esc(format_currency(t.sales)) + "</b>" : ""}</p>
				<table class="table table-bordered small"><tr><th>الفرع</th><th>وصلتهم</th><th>اشتروا</th><th>الكود</th>${"sales" in t ? "<th>المبيعات</th>" : ""}</tr>${rows}</table>`);
			d.show();
		});
	}

	function customers(name) {
		call("recipients", { name }).then((rows) => {
			const d = new frappe.ui.Dialog({ title: "عملاء الحملة" });
			$(d.body).attr("dir", "rtl").html(rows.length ? rows.map((r) => `<div class="small" style="border-top:1px solid var(--border-color);padding:4px 0">${esc(r.customer_name)} — ${esc(r.phone)} — ${r.status === "Opted Out" ? "طلب ما يوصلوش عروض" : "في الانتظار"}</div>`).join("") : "<p>لا يوجد عملاء ظاهرين لك.</p>");
			d.show();
		});
	}

	load();
};
