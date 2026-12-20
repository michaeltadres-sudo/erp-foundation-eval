// HELP-1: the shared (؟) helper (public/js/paris_help.js) is put on the line below by the server's include, so it travels with this script
// {% include "paris_erp/public/js/paris_help.js" %}
// F32 (D-086): staff attendance from the phone. Arabic, right to left, phone first. The server decides everything (time, branch check,
// scope); this page only asks the phone for ONE location reading when the employee taps, and only when his branch's check needs it.
frappe.pages["paris-attendance"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("الحضور والانصراف"), single_column: true });
	// HELP-1 (D-133 (2)): the (؟) of this page; its text is help/paris_attendance.json, put into this script by the server's include
	if (window.paris_help) window.paris_help.page(page, JSON.parse(`{% include "paris_erp/help/paris_attendance.json" %}`));
	const $b = $(`<div dir="rtl" class="paris-att" style="max-width:560px;margin:0 auto;font-size:16px"></div>`).appendTo(page.main);
	const esc = (v) => frappe.utils.escape_html(v == null ? "" : String(v));
	const hm = (v) => (v ? esc(String(v).slice(11, 16)) : "-");
	const err = (r) => { /* frappe shows the server message; nothing else */ };

	function reading() {
		return new Promise((resolve) => {
			if (!navigator.geolocation) return resolve({});
			navigator.geolocation.getCurrentPosition(
				(p) => resolve({ latitude: p.coords.latitude, longitude: p.coords.longitude, accuracy: p.coords.accuracy }),
				() => resolve({}),
				{ enableHighAccuracy: true, timeout: 15000, maximumAge: 0 }
			);
		});
	}

	async function punch(kind, needs) {
		const args = needs ? await reading() : {};
		frappe.call({ method: "paris_erp.attendance.check_" + kind, args, freeze: true, freeze_message: __("جاري التحقق...") })
			.then((r) => { frappe.show_alert({ message: kind === "in" ? __("تم تسجيل الحضور") : __("تم تسجيل الانصراف"), indicator: "green" }); load(); }, err);
	}

	function sheet(s) {
		if (!s.can_report) return;
		const $s = $(`<div class="mt-4"><h5>${__("كشف الشهر")}</h5>
			<input type="month" class="form-control att-month" value="${esc(s.month || frappe.datetime.get_today().slice(0, 7))}"><div class="att-rows mt-2"></div></div>`).appendTo($b);
		const show = () => frappe.call({ method: "paris_erp.attendance.month_sheet", args: { month: $s.find(".att-month").val() } }).then((r) => {
			const m = r.message, L = m.labels;
			$s.find(".att-rows").html((m.rows || []).map((x) => `<div class="frappe-card p-2 mb-2">
				<b>${esc(x.employee_name)}</b> <small class="text-muted">${esc(x.branch)}</small><br>
				${esc(L.present_days)}: ${esc(x.present_days)} / ${esc(x.scheduled_days)} · ${esc(L.absent_days)}: ${esc(x.absent_days)} ·
				${esc(L.late_minutes)}: ${esc(x.late_minutes)} · ${esc(L.overtime_minutes)}: ${esc(x.overtime_minutes)} · ${esc(L.rate)}: ${esc(x.rate == null ? "-" : x.rate)}
				${x.closed ? `<span class="indicator-pill green">${esc(L.closed)}</span>` : ""}</div>`).join("") || __("لا يوجد"));
		}, err);
		$s.find(".att-month").on("change", show);
		show();
	}

	function shiftForm(s) {
		if (!s.can_shift || !s.branch) return;
		$(`<button class="btn btn-default btn-sm mt-3">${__("مواعيد الوردية")}</button>`).appendTo($b).on("click", () => {
			const d = new frappe.ui.Dialog({ title: __("مواعيد الوردية"), fields: [
				{ fieldname: "shift_start", fieldtype: "Time", label: __("بداية الوردية"), reqd: 1, default: s.shift && s.shift.shift_start },
				{ fieldname: "shift_end", fieldtype: "Time", label: __("نهاية الوردية"), reqd: 1, default: s.shift && s.shift.shift_end },
				{ fieldname: "grace_minutes", fieldtype: "Int", label: __("دقائق السماح"), default: (s.shift && s.shift.grace_minutes) || 10 },
				{ fieldname: "weekly_off", fieldtype: "Data", label: __("الإجازة الأسبوعية (Friday, ...)") },
				{ fieldname: "reason", fieldtype: "Small Text", label: __("السبب"), reqd: 1 },
			], primary_action_label: __("حفظ"), primary_action: (v) => frappe.call({ method: "paris_erp.attendance.set_branch_shift",
				args: Object.assign({ branch: s.branch }, v) }).then(() => { d.hide(); load(); }, err) });
			d.show();
		});
	}

	function locationForm(s) {
		if (!s.is_owner) return;
		$(`<button class="btn btn-default btn-sm mt-3 mr-2">${__("التحقق من مكان الفرع")}</button>`).appendTo($b).on("click", () => {
			const d = new frappe.ui.Dialog({ title: __("التحقق من مكان الفرع"), fields: [
				{ fieldname: "branch", fieldtype: "Link", options: "Warehouse", label: __("الفرع"), reqd: 1 },
				{ fieldname: "method", fieldtype: "Select", label: __("طريقة التحقق"), reqd: 1, options: "GPS Radius\nIP Range\nIP Range and GPS" },
				{ fieldname: "ip_ranges", fieldtype: "Small Text", label: __("عنوان إنترنت الفرع (Wi-Fi)") },
				{ fieldname: "latitude", fieldtype: "Float", precision: 7, label: __("خط العرض") },
				{ fieldname: "longitude", fieldtype: "Float", precision: 7, label: __("خط الطول") },
				{ fieldname: "here", fieldtype: "Button", label: __("استخدم موقعي الحالي") },
				{ fieldname: "radius_m", fieldtype: "Int", label: __("نصف القطر بالمتر"), default: 100 },
				{ fieldname: "reason", fieldtype: "Small Text", label: __("السبب"), reqd: 1 },
			], primary_action_label: __("حفظ"), primary_action: (v) => { delete v.here; frappe.call({ method: "paris_erp.attendance.set_branch_location",
				args: v }).then(() => { d.hide(); frappe.show_alert({ message: __("تم الحفظ"), indicator: "green" }); }, err); } });
			d.fields_dict.here.$input.on("click", async () => { const p = await reading(); d.set_value("latitude", p.latitude); d.set_value("longitude", p.longitude); });
			d.show();
		});
	}

	function load() {
		$b.empty();
		frappe.call({ method: "paris_erp.attendance.my_status" }).then((r) => {
			const s = r.message || {};
			if (s.employee) {
				const t = s.today || {};
				$b.append(`<div class="frappe-card p-3 mb-3"><h4>${esc(s.employee_name)}</h4><div class="text-muted">${esc(s.branch)}</div>
					<div class="mt-2">${__("حضور")}: <b>${hm(t.check_in)}</b> · ${__("انصراف")}: <b>${hm(t.check_out)}</b>
					${t.late_minutes ? ` · ${__("تأخير")} ${esc(t.late_minutes)} ${__("دقيقة")}` : ""}</div></div>`);
				if (!s.method) $b.append(`<div class="alert alert-warning">${__("لم يحدد المالك طريقة التحقق لفرعك بعد")}</div>`);
				const big = "btn btn-lg btn-block mb-2";
				if (!t.check_in) $(`<button class="${big} btn-primary">${__("تسجيل حضور")}</button>`).appendTo($b).on("click", () => punch("in", s.needs_location));
				if (s.open) $(`<button class="${big} btn-warning">${__("تسجيل انصراف")}</button>`).appendTo($b).on("click", () => punch("out", s.needs_location));
				if (s.needs_location) $b.append(`<small class="text-muted">${__("يُقرأ موقعك مرة واحدة عند الضغط فقط، ولا يُحفظ إلا المسافة.")}</small>`);
				const mr = s.month_row;
				if (mr) $b.append(`<div class="frappe-card p-3 mt-3"><b>${__("شهري")}</b> (${esc(s.month)})<br>${esc(s.labels.present_days)}: ${esc(mr.present_days)} ·
					${esc(s.labels.absent_days)}: ${esc(mr.absent_days)} · ${esc(s.labels.late_minutes)}: ${esc(mr.late_minutes)} · ${esc(s.labels.overtime_minutes)}: ${esc(mr.overtime_minutes)}</div>`);
			} else if (!s.can_report && !s.is_owner) {
				$b.append(`<div class="alert alert-info">${__("حسابك غير مربوط بموظف في فرع: اطلب من مدير الفرع")}</div>`);
			}
			locationForm(s);
			shiftForm(s);
			sheet(s);
		}, err);
	}
	load();
};
