/* PIECE-2: THE DAY'S PIECES OF THE FACTORY'S WORKERS («قطع العمال اليومية», /desk/paris-production). Arabic, right to left, made for a phone.
 * Server: paris_erp.payroll.production_form (what this person may do: record, decide or both), record_production, decide_production.
 * No money on this screen: no rate, no pay. The pay sheet adds the approved days. Every text below goes through esc(); the server's own
 * reason for a refusal is shown by Frappe itself (every call shows its errors). */
frappe.pages["paris-production"].on_page_load = function (wrapper) {
	"use strict";
	const esc = (s) => frappe.utils.escape_html(s == null ? "" : String(s));
	const page = frappe.ui.make_app_page({ parent: wrapper, title: "قطع العمال اليومية", single_column: true });
	const $body = $('<div dir="rtl" style="text-align:right;max-width:700px;margin:auto"></div>').appendTo(page.main);
	const $wait = $('<div dir="rtl" style="text-align:right;max-width:700px;margin:auto"></div>').appendTo(page.main);
	let form = null;
	let saving = false;
	let deciding = false;
	let model = null;

	function options(list, empty) {
		return `<option value="">${esc(empty)}</option>` + list.map((x) => `<option value="${esc(x.value)}">${esc(x.label)}</option>`).join("");
	}

	function drawForm() {
		model = null;
		if (!form.can_record) {
			$body.empty();
			return;
		}
		if (!form.workers.length) {
			$body.html(`<div class="text-muted">${esc("مفيش عمال بالقطعة الشهر ده. المالك بيحدد مين بالقطعة من شاشة المرتبات.")}</div>`);
			return;
		}
		$body.html(`<div class="frappe-card" style="padding:12px;margin-bottom:12px">
<h5>${esc("سجّل قطع عامل")}</h5>
<label>${esc("العامل")}</label><select class="form-control" data-f="employee">${options(form.workers.map((w) => ({ value: w.employee, label: w.employee_name })), "اختار العامل")}</select>
<label>${esc("المرحلة")}</label><select class="form-control" data-f="operation">${options(form.stages.map((s) => ({ value: s, label: s })), "اختار المرحلة")}</select>
<div data-model></div>
<label>${esc("اليوم")}</label><input class="form-control" type="date" data-f="work_date" value="${esc(form.today)}" max="${esc(form.today)}" min="${esc(form.oldest_day)}">
<label>${esc("قطع سليمة")}</label><input class="form-control" type="number" inputmode="numeric" min="0" step="1" data-f="good_qty" value="0">
<label>${esc("قطع بايظة")}</label><input class="form-control" type="number" inputmode="numeric" min="0" step="1" data-f="defective_qty" value="0">
<label>${esc("ملاحظة")}</label><input class="form-control" data-f="note">
<button class="btn btn-primary" style="margin-top:10px;width:100%" data-save="1">${esc("سجّل")}</button>
<div class="text-muted small" style="margin-top:6px">${esc("اللي بتسجله بيستنى موافقة حد تاني قبل ما يدخل كشف الشهر.")}</div></div>`);
		// the model is picked from the list of models (a typo cannot be sent); empty when the stage has one rate for every model
		model = frappe.ui.form.make_control({ parent: $body.find("[data-model]"), df: { fieldtype: "Link", options: "Item", fieldname: "item",
			label: "الموديل (لو له سعر لوحده)" }, render_input: true });
	}

	function drawWaiting() {
		if (!form.can_decide) {
			$wait.empty();
			return;
		}
		const rows = form.waiting;
		if (!rows.length) {
			$wait.html(`<div class="text-muted">${esc("مفيش أيام مستنية موافقتك.")}</div>`);
			return;
		}
		$wait.html(`<h5>${esc("مستني موافقتك")}</h5>` + rows.map((r, i) => `<div class="frappe-card" style="padding:10px;margin-bottom:8px">
<b>${esc(r.employee_name || r.employee)}</b> <span class="text-muted small">${esc(r.work_date)}</span>
<div>${esc(r.operation)}${r.item ? " - " + esc(r.item) : ""}: ${esc(r.good_qty)} ${esc("سليمة")}، ${esc(r.defective_qty)} ${esc("بايظة")}</div>
${r.note ? `<div class="small">${esc(r.note)}</div>` : ""}<div class="text-muted small">${esc("سجّلها")} ${esc(r.recorded_by)}</div>
<button class="btn btn-xs btn-primary" data-ok="1" data-i="${i}">${esc("موافق")}</button>
<button class="btn btn-xs btn-default" data-ok="0" data-i="${i}">${esc("رفض")}</button></div>`).join("")
			+ (form.more_waiting ? `<div class="text-muted small">${esc("فيه أيام تانية مستنية: خلّص دول وهتظهر.")}</div>` : ""));
	}

	$body.on("click", "[data-save]", async function () {
		if (saving) return;
		const v = {};
		$body.find("[data-f]").each(function () {
			v[this.dataset.f] = (this.value || "").trim();
		});
		if (!v.employee || !v.operation) {
			frappe.show_alert({ message: "اختار العامل والمرحلة", indicator: "orange" });
			return;
		}
		saving = true;
		this.disabled = true;
		try {
			await frappe.xcall("paris_erp.payroll.record_production", { employee: v.employee, operation: v.operation, work_date: v.work_date,
				good_qty: v.good_qty, defective_qty: v.defective_qty, item: (model && model.get_value()) || null, note: v.note || null });
			frappe.show_alert({ message: "اتسجل، ومستني الموافقة", indicator: "green" });
			load();
		} catch (e) {
			// Frappe already shows the server's own reason
		} finally {
			saving = false;
			this.disabled = false;
		}
	});

	$wait.on("click", "[data-ok]", function () {
		if (deciding) return;
		const r = form.waiting[cint(this.dataset.i)];
		const ok = this.dataset.ok === "1";
		const send = async (note) => {
			deciding = true;
			$wait.find("button").prop("disabled", true);
			try {
				await frappe.xcall("paris_erp.payroll.decide_production", { name: r.name, approve: ok ? 1 : 0, note: note || "" });
				frappe.show_alert({ message: ok ? "اتوافق عليها" : "اترفضت", indicator: ok ? "green" : "orange" });
			} catch (e) {
				// Frappe already shows the server's own reason
			} finally {
				deciding = false;
				load();
			}
		};
		if (ok) {
			frappe.confirm(esc("توافق على " + r.good_qty + " قطعة سليمة لـ " + (r.employee_name || r.employee) + "؟"), () => send(""));
		} else {
			frappe.prompt({ fieldname: "note", fieldtype: "Small Text", label: "سبب الرفض", reqd: 1 }, (x) => send(x.note), "رفض");
		}
	});

	async function load() {
		try {
			form = await frappe.xcall("paris_erp.payroll.production_form", {}, "GET");
		} catch (e) {
			$wait.empty();
			$body.html(`<div class="text-muted" style="padding:20px">${esc("الشاشة مافتحتش (السبب ظاهر فوق). هي لمشرفين المصنع ومديره، والمالك يقدر يدي الصلاحية من شاشة الصلاحيات.")}</div>`);
			return;
		}
		drawForm();
		drawWaiting();
	}
	load();
};
