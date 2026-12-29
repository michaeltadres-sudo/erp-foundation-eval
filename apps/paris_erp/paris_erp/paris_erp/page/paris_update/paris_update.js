/* D-149: the owner's «ركّب التحديث» page on the trial copy (/desk/paris-update). Server: paris_erp.trial_update.status / request_update; every check is the
 * server's (owner only, password again, only the version ready, one at a time). The program is down for a few minutes while the server installs: the page
 * keeps «بيتركّب دلوقتي» on screen by itself, asks again quietly, never presses again, and says «كلّم كلود» after about 20 minutes with no answer. */
frappe.pages["paris-update"].on_page_load = function (wrapper) {
	"use strict";
	const esc = (s) => frappe.utils.escape_html(s == null ? "" : String(s));
	const page = frappe.ui.make_app_page({ parent: wrapper, title: "ركّب التحديث", single_column: true });
	const $body = $('<div dir="rtl" style="text-align:right;max-width:640px;margin:auto;font-size:16px"></div>').appendTo(page.main);
	const AR = {
		OK: "اتركّب التحديث والبرنامج شغال.",
		NOT_HEAD: "في نسخة أحدث جهزت بعد ما فتحت الصفحة. افتحها تاني واضغط على النسخة الجديدة.",
		NOT_NEWER: "النسخة دي مش أحدث من اللي متركّبة.",
		CHECKS_NOT_GREEN: "النسخة دي لسه فحوصاتها ما خلصتش أو فيها غلط، فما اتركّبتش.",
		GITHUB_NO_ANSWER: "ماقدرناش نتأكد من النسخة دلوقتي. جرّب كمان شوية.",
		REBUILD_REFUSED: "التحديث ده محتاج تجهيز للسيرفر من الأول، فما اتركّبش من هنا. كلّم كلود.",
		EXPIRED: "الطلب عدّى عليه وقت طويل، فما اتركّبش. اضغط تاني.",
		BACKUP_FAILED: "النسخة الاحتياطية ما اتعملتش، فما اتركّبش حاجة. البرنامج زي ما هو.",
		INSTALL_FAILED_RETURNED: "التركيب فشل، والبرنامج رجع للنسخة اللي قبلها وشغال.",
		INSTALL_FAILED_STUCK: "التركيب فشل والرجوع ما نفعش. كلّم كلود.",
		HALF_UPDATED: "تحديث قديم ما كملش. كلّم كلود.",
		BUSY: "في تحديث شغال دلوقتي.",
		WRONG_PASSWORD: "كلمة السر مش صح.",
		NOT_READY: "النسخة دي مش هي الجاهزة دلوقتي. افتح الصفحة تاني.",
		NOT_AVAILABLE: "التحديث من البرنامج مش متاح على النسخة دي.",
		OWNER_ONLY: "الصفحة دي لحساب المالك بس.",
	};
	const STATE = { requested: "طلبك وصل، والتركيب هيبدأ خلال دقيقة.", running: "بيتركّب دلوقتي. البرنامج هيقف كام دقيقة وبعدين يرجع لوحده." };
	const codeOf = (e) => {
		const t = String((e && (e._server_messages || e.message || e.exc)) || "");
		const m = /\[([A-Z_]+)\]/.exec(t);
		return m ? m[1] : null;
	};
	let busySince = null;
	let timer = null;

	function short(c) {
		return c ? esc(String(c).slice(0, 7)) : "—";
	}
	function render(r) {
		$body.empty();
		$body.append(`<p>النسخة المتركّبة دلوقتي: <b>${short(r.installed)}</b></p>`);
		const last = r.last;
		const open = last && (last.state === "requested" || last.state === "running");
		if (open) {
			busySince = busySince || Date.now();
			$body.append(`<div class="frappe-card" style="padding:12px"><b>${esc(STATE[last.state])}</b></div>`);
			return schedule(10000);
		}
		busySince = null;
		if (last && last.code) $body.append(`<div class="frappe-card" style="padding:12px;margin-bottom:12px">آخر مرة: ${esc(AR[last.code] || "خلص.")}</div>`);
		if (r.candidate_state === "ready" && r.candidate) {
			$body.append(`<h4>في نسخة جديدة جاهزة: ${short(r.candidate)}</h4>`);
			if (r.notes) $body.append($('<pre style="white-space:pre-wrap;direction:rtl;text-align:right"></pre>').text(r.notes));
			const $b = $('<button class="btn btn-primary btn-lg">ركّب التحديث</button>').appendTo($body);
			$b.on("click", () => ask(r.candidate));
		} else if (r.candidate_state === "waiting") {
			$body.append("<p>في نسخة جديدة لسه فحوصاتها شغالة. ارجع بعد شوية.</p>");
		} else {
			$body.append("<p>مفيش تحديث جديد دلوقتي.</p>");
		}
	}
	function ask(commit) {
		const d = new frappe.ui.Dialog({
			title: "ركّب التحديث",
			fields: [
				{ fieldtype: "HTML", options: '<p dir="rtl">البرنامج هيقف كام دقيقة. قبل التركيب بيتعمل نسخة احتياطية، ولو التركيب فشل بيرجع للنسخة اللي قبلها لوحده.</p>' },
				{ fieldname: "password", fieldtype: "Password", label: "كلمة السر بتاعتك", reqd: 1 },
			],
			primary_action_label: "ركّب",
			primary_action: (v) => {
				d.get_primary_btn().prop("disabled", true);
				frappe
					.call({ method: "paris_erp.trial_update.request_update", args: { commit, password: v.password }, freeze: true })
					.then(() => {
						d.hide();
						load();
					})
					.catch((e) => {
						d.get_primary_btn().prop("disabled", false);
						frappe.msgprint(AR[codeOf(e)] || "ماقدرناش نبعت الطلب.");
					});
			},
		});
		d.show();
	}
	function schedule(ms) {
		clearTimeout(timer);
		timer = setTimeout(load, ms);
	}
	function load() {
		frappe
			.call({ method: "paris_erp.trial_update.status", type: "GET", quiet: true })
			.then((r) => render(r.message || {}))
			.catch((e) => {
				const c = codeOf(e);
				if (c && AR[c] && !busySince) {
					$body.html(`<p>${esc(AR[c])}</p>`);
					return;
				}
				// the program is down while the server installs: keep the message, ask again quietly
				busySince = busySince || Date.now();
				const long = Date.now() - busySince > 20 * 60 * 1000;
				$body.html(`<div class="frappe-card" style="padding:12px"><b>${long ? "التحديث طوّل أكتر من العادي. كلّم كلود." : esc(STATE.running)}</b></div>`);
				schedule(15000);
			});
	}
	page.set_primary_action("تحديث", () => load());
	load();
};
