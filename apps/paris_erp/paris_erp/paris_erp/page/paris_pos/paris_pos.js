/* PARIS cashier screen: Frappe desk page /desk/paris-pos (docs/PARIS_POS_UI.md).
 * Plain JavaScript, no build step: Frappe serves this file through `getpage` and keeps it in localStorage.
 * Server contract: docs/PARIS_POS_API.md (paris_erp.api.pos.*). The shift is opened with the contract's open_shift
 * (SHIFT-1, owner decision D-132: the cashier holds no Sales Manager role and no right to make a POS Opening Entry himself)
 * and closed with the contract's close_shift.
 * Offline: the bootstrap is cached in IndexedDB under a key made of site + server build + app versions + profile;
 * other keys are deleted on start. Unsent invoices live in their own store, keyed by client UUID, and are never
 * deleted automatically while not synced. The page itself is kept loadable offline by /paris-pos-sw.js. */
(function () {
	"use strict";

	const SCHEMA = "1";
	const API_POS = "paris_erp.api.pos.";
	const SCAN_MAX_GAP = 60; // ms between keys of a keyboard-wedge scanner
	const SCAN_MIN_LEN = 4;
	const PHONE_RE = /^01[0125][0-9]{8}$/;

	// ------------------------------------------------------------------ Arabic messages for the server's codes
	const AR = {
		PERMISSION: "ليست لديك صلاحية على نقطة البيع هذه.",
		POS_SETTINGS_INVOICE_TYPE: "إعدادات نقطة البيع يجب أن تستخدم فاتورة المبيعات (Sales Invoice). راجع مدير النظام.",
		NO_OPEN_SHIFT: "لا توجد وردية مفتوحة باسمك اليوم. افتح وردية أولاً.",
		SHIFT_OPEN_ELSEWHERE: "توجد وردية مفتوحة لمستخدم آخر أو من يوم سابق على نقطة البيع هذه. يجب إغلاقها أولاً.",
		OWNER_DRAWER_INTRO: "البيع من حسابك بيكون في درج باسمك لوحدك في الفرع، منفصل عن درج الكاشير، وكل حركة بتتسجل باسمك.",
		OWNER_USE_OWN_DRAWER: "ده درج كاشير. البيع من حسابك بيكون من درجك انت في الفرع.",
		OWNER_ONLY: "الدرج ده لحساب المالك بس.",
		SHIFT_OLD_MINE: "ورديتك اللي اتفتحت يوم {day} لسه مفتوحة. اقفلها الأول، وبعدها افتح وردية النهارده.",
		// SHIFT-1 (D-132): the server's own shift opening
		SHIFT_ALREADY_OPEN: "لديك وردية مفتوحة بالفعل (هنا أو على نقطة بيع أخرى). أغلقها أولاً.",
		SHIFT_BUSY: "يتم الآن حفظ فتح وردية أخرى. حدّث الصفحة وحاول مرة أخرى.",
		OPENING_TOO_LARGE: "مبلغ بداية الوردية أكبر من الحد المسموح. راجع الرقم.",
		NOT_A_CASHIER: "هذا الحساب ليس كاشيرًا. فتح الوردية للكاشير فقط.",
		SHIFT_OPEN_PATH: "تُفتح الوردية من شاشة الكاشير فقط.",
		POS_PROFILE_SETUP: "نقطة البيع هذه غير مربوطة بمخزن فرع. راجع مدير النظام.",
		BAD_PAYLOAD: "بيانات ناقصة أو غير صحيحة.",
		UNKNOWN_ITEM: "الصنف غير معروف أو غير قابل للبيع.",
		ITEM_NOT_FOUND: "لم يتم العثور على صنف بهذا الباركود أو الكود.",
		NO_PRICE: "الصنف ليس له سعر في قائمة أسعار الفرع.",
		DISCOUNT_OVER_LIMIT: "الخصم أكبر من الحد المسموح ({max}%).",
		// F37 (D-091): approval above the cap, the price floor, the owner's reasons
		DISCOUNT_BELOW_FLOOR: "الخصم ينزل بسعر القطعة تحت الحد الأدنى الذي حدده المالك: يحتاج موافقة المالك.",
		DISCOUNT_NOT_ALLOWED: "غير مسموح لك بإعطاء خصم (يمكن للمالك السماح).",
		APPROVAL_NEEDED: "الخصم أعلى من حدك: اطلب موافقة المدير (الرقم السري للمدير وسبب من القائمة).",
		PIN_INVALID: "الرقم السري للمدير غير صحيح.",
		PIN_LOCKED: "تم إيقاف الرقم السري لهذا المدير مؤقتًا بعد محاولات خاطئة. انتظر 15 دقيقة أو اطلب موافقة من صندوق الموافقات.",
		APPROVAL_SELF: "لا يوافق أحد على خصمه بنفسه: مدير آخر أو المالك.",
		APPROVER_CAP: "الخصم أعلى من حد المدير أيضًا: يحتاج موافقة المالك.",
		NOT_YOUR_BRANCH: "هذا المدير ليس مدير هذا الفرع.",
		PRICE_ABOVE_LIST: "لا يمكن جعل السعر أعلى من سعر القائمة.",
		CREDIT_NOT_ALLOWED: "البيع الآجل غير مسموح في نقطة البيع هذه.",
		CREDIT_PHONE_REQUIRED: "البيع الآجل يحتاج اسم العميل ورقم موبايل صحيح. اختر العميل أولاً.",
		BAD_PHONE: "رقم الموبايل غير صحيح: 11 رقمًا يبدأ بـ 010 أو 011 أو 012 أو 015.",
		CREDIT_LIMIT: "البيع يتجاوز حد الائتمان المسموح لهذا العميل.",
		CREDIT_LIMIT_EXCEEDED: "تم ترحيل فاتورة آجلة متجاوزة لحد الائتمان، وهي في قائمة المراجعة.",
		PAYMENT_TOO_LOW: "المبلغ المدفوع أقل من الإجمالي.",
		PAYMENT_TOO_HIGH: "المدفوع بالبطاقة أو كارت الهدية أو النقاط أكبر من الإجمالي. الباقي يُرد نقدًا فقط.",
		INSUFFICIENT_STOCK: "الكمية غير متوفرة في مخزن الفرع.",
		LOYALTY_OFFLINE: "استبدال نقاط الولاء يحتاج اتصالاً بالإنترنت.",
		GIFT_CARD_OFFLINE: "استخدام كارت الهدية يحتاج اتصالاً بالإنترنت.",
		LOYALTY_BALANCE: "رصيد نقاط الولاء غير كافٍ أو العميل ليس في برنامج ولاء.",
		GIFT_CARD_UNKNOWN: "كارت الهدية غير موجود أو موقوف.",
		GIFT_CARD_BALANCE: "رصيد كارت الهدية غير كافٍ.",
		GIFT_CARD_EXISTS: "كارت هدية بهذا الكود موجود بالفعل.",
		RETURN_QTY: "الكمية المرتجعة أكبر من المتاح للإرجاع.",
		LOYALTY_POINTS_USED: "لا يمكن إرجاع هذه الفاتورة: نقاط الولاء التي كسبها العميل منها استُخدمت في فاتورة أخرى. راجع المدير.",
		REASON_REQUIRED: "اكتب سبب إدخال أو إخراج النقدية.",
		DISCOUNT_REASON_REQUIRED: "الخصم أعلى من حد الكاشير: اكتب سببًا واضحًا للخصم (10 أحرف على الأقل).",
		REASON_QUALITY: "السبب غير واضح (حروف مكررة أو كلمة واحدة أو نص تجريبي). اكتب ما حدث ولماذا.",
		REASON_REPEATED: "كتبت نفس السبب اليوم لعملية أخرى. اكتب سبب هذه العملية.",
		DUPLICATE_IN_PROGRESS: "الفاتورة قيد الحفظ الآن. أعد المحاولة بعد لحظات.",
		PRICE_UNKNOWN: "لا يوجد سعر معروف لهذا الصنف وقت البيع. الفاتورة للمراجعة.",
		PRICE_MISMATCH: "سعر الصنف تغيّر والمبلغ المدفوع لا يطابق السعر على الخادم. الفاتورة للمراجعة.",
		PROMO_PRICE_CHANGED: "سعر العرض على صنف في الفاتورة اتغيّر. الأسعار اتحدّثت: راجع الإجمالي الجديد وأكّد الدفع تاني.",
		REASON_UNKNOWN: "السبب غير موجود في قائمة أسباب حركة النقدية لهذا الاتجاه.",
		APPROVAL_REQUIRED: "هذه العملية تحتاج موافقة مدير الفرع أولاً.",
		BRANCH_APPROVAL_REQUIRED: "الفاتورة من فرع آخر: المرتجع يحتاج موافقة مدير هذا الفرع أولاً.",
		APPROVAL_USED: "هذه الموافقة استُخدمت بالفعل في مرتجع آخر.",
		APPROVAL_INVALID: "رقم الموافقة لا يخص هذه الفاتورة أو هذا الفرع.",
		NO_APPROVAL_NEEDED: "الفاتورة من نفس الفرع ولا تحتاج موافقة: أرجعها مباشرة.",
		GIFT_CARD_LIMIT: "رصيد كارت الهدية لا يمكن أن يتجاوز الحد الأقصى المسموح.",
		POS_API_ONLY: "البيع مسموح فقط من شاشة الكاشير.",
		SALESPERSON_REQUIRED: "اختر البائع للفاتورة أو لكل صنف قبل الدفع.",
		BAD_SALESPERSON: "البائع المختار ليس من بائعي هذا الفرع أو موقوف. اختر بائعًا آخر.",
		APPROVAL_PENDING: "توجد حركة نقدية تنتظر موافقة المدير. لا يمكن إغلاق الوردية قبل الموافقة عليها أو رفضها.",
		GIFT_CARD_LEDGER_MISMATCH: "رصيد كارت الهدية لا يطابق دفتره. راجع المدير.",
		GIFT_CARD_API_ONLY: "الدفع بكارت الهدية مسموح فقط من شاشة الكاشير.",
		GIFT_CARD_JE: "لا يمكن إلغاء قيد كارت الهدية مباشرة.",
		NOT_OFFLINE: "الفاتورة ليست محفوظة بدون إنترنت.",
		OFFLINE_TIME: "وقت الفاتورة المحفوظة غير منطقي. الفاتورة للمراجعة.",
		OTHER_DAY: "الفاتورة محفوظة من يوم آخر. حُفظت كمسودة للمراجعة.",
		OTHER_USER: "الوردية المفتوحة لكاشير آخر. الفاتورة حُفظت كمسودة للمراجعة.",
		BEFORE_SHIFT: "الفاتورة أقدم من بداية الوردية المفتوحة. حُفظت كمسودة للمراجعة.",
		NETWORK: "لا يوجد اتصال بالخادم.",
		OFFLINE_ONLY_ONLINE: "هذه العملية تحتاج اتصالاً بالإنترنت.",
		SESSION: "انتهت الجلسة. سجّل الدخول مرة أخرى.",
		NO_CACHE: "لا توجد بيانات محفوظة على هذا الجهاز. افتح الشاشة والإنترنت متصل مرة واحدة على الأقل.",
		SELECT_LINE: "اختر سطرًا من الفاتورة أولاً.",
		EMPTY_CART: "الفاتورة فارغة.",
		SYNC_FIRST: "توجد فواتير لم تُرسل بعد. زامن الفواتير قبل إغلاق الوردية.",
		ERROR: "حدث خطأ غير متوقع.",
		// EXCH-1 (D-130 / D-131)
		EXCHANGE_CART_FIRST: "ضع القطع الجديدة في الفاتورة أولاً، ثم اضغط استبدال.",
		EXCHANGE_UNKNOWN_INVOICE: "رقم الفاتورة غير موجود أو ليست فاتورة بيع من الكاشير.",
		EXCHANGE_OTHER_BRANCH: "الفاتورة من فرع آخر: لا استبدال هنا.",
		ITEM_NOT_ON_INVOICE: "القطعة دي مش موجودة على الفاتورة الأصلية.",
		ALREADY_RETURNED: "القطعة دي اترجعت أو اتبدلت قبل كده.",
		EXCHANGE_WINDOW: "مدة الاستبدال انتهت لهذه الفاتورة.",
		EXCHANGE_LOWER_OFFLINE: "بدون إنترنت: القطع الجديدة لازم تكون بنفس السعر أو أغلى.",
		EXCHANGE_OFFLINE_LIMIT: "وصلت لأقصى عدد استبدالات بدون إنترنت في الوردية دي. استنى النت.",
		EXCHANGE_LOWER_NOT_ALLOWED: "الفاتورة الأصلية عليها مبلغ آجل أو اتدفعت بنقاط: الاستبدال بنفس السعر أو أغلى، أو اعمل مرتجع.",
		EXCHANGE_CASH_NOT_CASH_SALE: "الفاتورة الأصلية مش مدفوعة نقدي: الفرق يبقى رصيد في المحل، أو اعمل مرتجع.",
		EXCHANGE_APPROVAL_REQUIRED: "الفرق النقدي أكبر من الحد: اطلب موافقة مدير الفرع.",
		EXCHANGE_UNPAID: "لازم الفرق يتدفع كله دلوقتي (مفيش آجل في الاستبدال).",
		EXCHANGE_SETUP: "نقطة البيع دي مش متجهزة للاستبدال (طريقة دفع كارت الهدية). راجع المدير.",
		EXCHANGE_VALUE: "قيمة المرتجع لا تطابق المدفوع على الفاتورة الأصلية. راجع المدير.",
		STORE_CREDIT_PHONE_REQUIRED: "الرصيد بيتسجل على رقم موبايل العميل: اكتب الموبايل والاسم.",
		STORE_CREDIT_OTHER_CUSTOMER: "الرصيد ده لعميل تاني.",
		NO_CASH_OUT: "لا يُصرف أي مبلغ من الدرج في الاستبدال.",
		NO_CASH_OUT_OFFLINE: "بدون إنترنت لا يوجد رد نقدي ولا رصيد في الاستبدال.",
	};
	const REDEEM_OFFLINE_NOTE =
		"كروت الهدايا ونقاط الولاء تُستخدم فقط والإنترنت متصل، لأن رصيدها قد يكون استُخدم في فرع آخر. يمكن الدفع نقدًا أو بالبطاقة الآن.";

	function arMsg(code, vars) {
		let t = AR[code] || AR.ERROR;
		Object.entries(vars || {}).forEach(([k, v]) => (t = t.replace("{" + k + "}", v)));
		return t;
	}

	class PPError extends Error {
		constructor(code, detail, network) {
			super(detail || code);
			this.code = code;
			this.detail = detail || "";
			this.network = !!network;
		}
	}

	// ------------------------------------------------------------------ small helpers
	const num = (v) => {
		const t = String(v == null ? "" : v)
			.replace(/[٠-٩]/g, (d) => "٠١٢٣٤٥٦٧٨٩".indexOf(d))
			.replace(/[,\s]/g, "");
		const n = parseFloat(t);
		return isNaN(n) ? 0 : n;
	};
	const normPhone = (p) =>
		String(p || "")
			.replace(/[٠-٩]/g, (d) => "٠١٢٣٤٥٦٧٨٩".indexOf(d))
			.replace(/[\s-]/g, "");
	const nowStr = () => {
		const d = new Date();
		const p = (n) => String(n).padStart(2, "0");
		return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
	};
	const todayStr = () => nowStr().slice(0, 10);
	function uuid4() {
		if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
		const b = new Uint8Array(16);
		crypto.getRandomValues(b);
		b[6] = (b[6] & 0x0f) | 0x40;
		b[8] = (b[8] & 0x3f) | 0x80;
		const h = [...b].map((x) => x.toString(16).padStart(2, "0")).join("");
		return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
	}
	function strHash(s) {
		let h = 5381;
		for (let i = 0; i < s.length; i++) h = ((h << 5) + h + s.charCodeAt(i)) >>> 0;
		return h.toString(36);
	}
	// INV pure begin
	// The sales invoice's pure parts (design paris-erp/invoice-design.md, 24 Dec 2026: the «fast» invoice). No screen state, no server call:
	// tests/paris/test_pos_invoice_*.py cut this block out and run it in node. The caps, the rounding and the totals stay the program's own.
	const esc = (s) =>
		String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
	const r2 = (x) => Math.round((Number(x) + Number.EPSILON) * 100) / 100;
	const fmt = (x) => r2(x).toLocaleString("en-US", { minimumFractionDigits: 0, maximumFractionDigits: 2 });
	// ERPNext rounds the payable total to a whole pound for EGP (no smallest fraction set): banker's rounding on .5
	function payable(total) {
		const t = r2(total);
		const f = Math.floor(t);
		const d = r2(t - f);
		if (d === 0.5) return f % 2 === 0 ? f : f + 1;
		return Math.round(t);
	}
	// one piece after its own line discount: a % OR a fixed amount per piece (never both, F37)
	function lineUnit(l) {
		const p = Number(l.price || 0);
		return l.discAmt ? r2(Math.max(0, p - Number(l.discAmt))) : r2(p * (1 - Number(l.disc || 0) / 100));
	}
	function cartTotals(c) {
		let list = 0,
			net = 0,
			qty = 0;
		c.lines.forEach((l) => {
			const rate = lineUnit(l);
			l.amount = r2(rate * l.qty);
			list += l.price * l.qty;
			net += l.amount;
			qty += l.qty;
		});
		net = r2(net);
		const discAmt = c.invAmt ? r2(Math.min(c.invAmt, net)) : r2((net * (c.invDisc || 0)) / 100);
		const grand = r2(net - discAmt);
		const pay = payable(grand);
		// lineDisc: the line discounts; rounding: what the whole-pound total adds (+) or takes (-), printed as «تقريب» on the paper
		return { list: r2(list), net, discAmt, grand, payable: pay, qty, lineDisc: r2(list - net), rounding: r2(pay - grand) };
	}
	// switching the kind replaces the other: a line or an invoice never carries a % and an amount together (the server refuses both)
	function setLineDisc(l, kind, v) {
		v = r2(Math.max(0, Number(v) || 0));
		if (kind === "amt") {
			l.discAmt = v;
			l.disc = 0;
		} else {
			l.disc = v;
			l.discAmt = 0;
		}
		return l;
	}
	function setInvDisc(c, kind, v) {
		v = r2(Math.max(0, Number(v) || 0));
		if (kind === "amt") {
			c.invAmt = v;
			c.invDisc = 0;
		} else {
			c.invDisc = v;
			c.invAmt = 0;
		}
		return c;
	}
	const discKind = (x, pct, amt) => (Number(x[amt] || 0) ? "amt" : Number(x[pct] || 0) ? "pct" : null);
	// F5 gap (design 24 Dec): a new piece joins a line only when the item, its salesperson and its discount are all the same; else a line of its own
	function mergeIndex(lines, code, sp, invSp) {
		const eff = (x) => x || invSp || null;
		return (lines || []).findIndex((l) => l.item_code === code && eff(l.sp) === eff(sp) && !Number(l.disc || 0) && !Number(l.discAmt || 0));
	}
	// «فصل قطعة»: one piece of a line becomes a line of its own (same price, discount and salesperson), so another salesperson can take it
	function splitLine(lines, i, key) {
		const l = lines[i];
		if (!l || !(Number(l.qty) > 1)) return -1;
		l.qty = Number(l.qty) - 1;
		lines.splice(i + 1, 0, Object.assign({}, l, { k: key, qty: 1 }));
		return i + 1;
	}
	// the cash buttons: the exact amount, then the next round-ups of 50 / 100 / 200 / 500 (design 24 Dec)
	function cashChoices(due) {
		const b = Math.max(0, Math.ceil(r2(due) - 1e-9));
		const out = [b];
		[50, 100, 200, 500].forEach((s) => {
			const v = Math.ceil(b / s) * s;
			if (v > b && !out.includes(v)) out.push(v);
		});
		return out;
	}
	// paid, change and what is left (credit) for payments [{type, amount}] and the gift card + points (extra); change is given back in cash only
	function payCalc(total, pays, extra) {
		const paid = r2((pays || []).reduce((a, p) => a + Number(p.amount || 0), 0) + Number(extra || 0));
		const cash = r2((pays || []).filter((p) => p.type === "Cash").reduce((a, p) => a + Number(p.amount || 0), 0));
		const change = paid > total ? r2(paid - total) : 0;
		const unpaid = paid < total ? r2(total - paid) : 0;
		// PAYMENT_TOO_HIGH: more than the total by card, wallet, gift card or points (the excess cannot be given back from the drawer)
		return { paid, cash, change, unpaid, tooHigh: change > cash + 0.005 };
	}
	// Arabic names for the ways to pay (modeLabel and the paper printed the English mode name raw); a TEST way says so
	const MODE_AR = [
		[/insta\s*pay|انستا|إنستا/i, "إنستاباي"],
		[/vodafone|فودافون/i, "فودافون كاش"],
		[/orange|أورنج|اورنج/i, "أورنج كاش"],
		[/etisalat|e&|اتصالات/i, "اتصالات كاش"],
		[/we\s*pay|وي باي/i, "وي باي"],
		[/wallet|محفظ/i, "محفظة"],
		[/gift|هدي/i, "كارت هدية"],
		[/visa|master|meeza|card|بطاق|فيزا|ميزة/i, "فيزا"],
	];
	// labelAr: our own Mode of Payment.paris_label_ar (review of the invoice, item 1), set before opening, wins over the guess
	function modeAr(mode, type, labelAr) {
		const name = String(mode || "");
		let ar = String(labelAr == null ? "" : labelAr).trim() || (type === "Cash" ? "كاش" : null);
		if (!ar) {
			const hit = MODE_AR.find(([re]) => re.test(name));
			ar = hit ? hit[1] : type === "Bank" ? "بطاقة — " + name : name;
		}
		return /^TEST\b/i.test(name) && !ar.includes("تجربة") ? ar + " (تجربة)" : ar;
	}
	// the bootstrap's ways [{mode_of_payment, type, label_ar}] -> {mode: label}: when two ways still end with the same Arabic name (two wallets
	// «محفظة», a TEST card and a real Visa «فيزا»), each says its raw mode name too, «محفظة — <mode>», on the chips, the rows, the copy and
	// the close-shift table; the mode name itself stays the value sent to the server
	function modeLabels(modes) {
		const seen = new Map();
		(modes || []).forEach((m) => {
			if (m && m.mode_of_payment && !seen.has(m.mode_of_payment)) seen.set(m.mode_of_payment, modeAr(m.mode_of_payment, m.type, m.label_ar));
		});
		const n = {};
		seen.forEach((ar) => (n[ar] = (n[ar] || 0) + 1));
		const out = {};
		seen.forEach((ar, mode) => (out[mode] = n[ar] > 1 && ar !== mode ? ar + " — " + mode : ar));
		return out;
	}
	// the manager's PIN is never kept (review of the invoice, item 2): pay has only a «typed» flag; a redraw that empties a typed PIN (or one
	// still in its box) asks for it again, and the note says why (a changed discount keeps its own note)
	function pinLost(pay, hadPin) {
		if (pay.pinTyped || hadPin) {
			pay.pinTyped = false;
			pay.apprAgain = true;
			if (!pay.apprWhy) pay.apprWhy = "redraw";
		}
		return pay;
	}
	// the last customer copy (name, mobile, address) for «إعادة طباعة» in this tab and this shift only (review of the invoice, item 4)
	function rcKeep(store, key, rc) {
		try {
			store.setItem(key, JSON.stringify(rc));
			return true;
		} catch (e) {
			return false;
		}
	}
	function rcRead(store, key) {
		try {
			return JSON.parse((store && store.getItem(key)) || "null");
		} catch (e) {
			return null;
		}
	}
	function rcDrop(stores, key) {
		(stores || []).forEach((st) => {
			try {
				if (st) st.removeItem(key);
			} catch (e) {
				/* nothing kept there */
			}
		});
	}
	// a piece by its Arabic model name, colour and size (the cart and the paper printed the item code)
	function attrOf(attrs, re) {
		const k = Object.keys(attrs || {}).find((x) => re.test(x));
		return k ? attrs[k] : "";
	}
	function itemTitle(it, modelName) {
		it = it || {};
		const model = modelName || it.item_name || it.item_code || "";
		const colour = attrOf(it.attributes, /colou?r|لون/i),
			size = attrOf(it.attributes, /size|مقاس/i);
		const rest = [colour, size ? "مقاس " + size : ""].filter(Boolean).join("، ");
		return rest ? `${model} — ${rest}` : String(model);
	}
	// the legal line at the foot of every customer copy (decided 24 Dec 2026), from the settings only; an empty setting prints nothing
	function legalParts(lg) {
		lg = lg || {};
		const s = (v) => String(v == null ? "" : v).trim();
		return [
			s(lg.tax_number) && "رقم التسجيل الضريبي " + s(lg.tax_number),
			s(lg.commercial_register) && "سجل تجاري " + s(lg.commercial_register),
			s(lg.address),
			s(lg.phone) && "تليفون " + s(lg.phone),
		].filter(Boolean);
	}
	// the discount summary of a copy from its lines [{price, unit, qty}], the total before rounding and the whole-pound total:
	// before - pieces' discount - invoice discount + rounding = total, always
	function rcTotals(lines, grand, rounded) {
		const list = r2((lines || []).reduce((a, l) => a + Number(l.price) * Number(l.qty), 0));
		const after = r2((lines || []).reduce((a, l) => a + Number(l.unit) * Number(l.qty), 0));
		const g = r2(grand),
			t = r2(rounded == null ? g : rounded);
		return { list, lineDisc: r2(list - after), invDisc: r2(after - g), rounding: r2(t - g), total: t };
	}
	// salespeople on a copy: once at the foot when the invoice has one, under each line when it has several
	function spPlacement(names) {
		const u = [...new Set((names || []).filter(Boolean))];
		return { once: u.length === 1 ? u[0] : "", perLine: u.length > 1 };
	}
	// D-145 item 5: the invoice number as a Code 128 barcode (code set B, printable ASCII): bar and space widths of each value 0..106
	const C128 = ("212222 222122 222221 121223 121322 131222 122213 122312 132212 221213 221312 231212 112232 122132 122231 113222 123122 123221 " +
		"223211 221132 221231 213212 223112 312131 311222 321122 321221 312212 322112 322211 212123 212321 232121 111323 131123 131321 112313 " +
		"132113 132311 211313 231113 231311 112133 112331 132131 113123 113321 133121 313121 211331 231131 213113 213311 213131 311123 311321 " +
		"331121 312113 312311 332111 314111 221411 431111 111224 111422 121124 121421 141122 141221 112214 112412 122114 122411 142112 142211 " +
		"241211 221114 413111 241112 134111 111242 121142 121241 114212 124112 124211 411212 421112 421211 212141 214121 412121 111143 111341 " +
		"131141 114113 114311 411113 411311 113141 114131 311141 411131 211412 211214 211232 2331112").split(" ");
	function code128(text) {
		const s = text == null ? "" : String(text);
		if (!s || s.length > 40 || /[^\x20-\x7e]/.test(s)) return null;
		const values = [104];
		for (const ch of s) values.push(ch.charCodeAt(0) - 32);
		const check = values.reduce((a, v, i) => a + v * (i || 1), 0) % 103;
		values.push(check, 106);
		return { values, widths: values.map((v) => C128[v]).join("") };
	}
	// a module of 0.25 mm (2 dots of a 203 dpi printer) when the whole code fits the paper's printable width (mm), else none (stretched)
	function barcodeModule(text, paperMm) {
		const c = code128(text);
		if (!c) return null;
		const modules = c.widths.split("").reduce((a, n) => a + Number(n), 0) + 20;
		return modules * 0.25 <= Number(paperMm) ? 0.25 : null;
	}
	function barcodeSvg(text, height, moduleMm) {
		const c = code128(text);
		if (!c) return "";
		const h = Number(height) > 0 ? Number(height) : 40,
			q = 10;
		let x = q,
			bars = "";
		c.widths.split("").forEach((n, i) => {
			if (i % 2 === 0) bars += `<rect x="${x}" y="0" width="${n}" height="${h}"/>`;
			x += Number(n);
		});
		const fixed = Number(moduleMm) > 0 ? ` style="width:${+((x + q) * Number(moduleMm)).toFixed(3)}mm"` : "";
		return `<svg class="rc-bc" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${x + q} ${h}" preserveAspectRatio="none" shape-rendering="crispEdges"${fixed}>${bars}</svg>`;
	}
	// the printed code leaves out the series' fixed start (ACC-SINV-), so the bars stay wide enough on 58 mm paper; a scan puts it back
	const INV_PREFIX = "ACC-SINV-";
	function barcodeText(invoice) {
		const s = String(invoice || "");
		return s.startsWith(INV_PREFIX) ? s.slice(INV_PREFIX.length) : s;
	}
	function invoiceFromScan(code) {
		const s = String(code == null ? "" : code).trim();
		// only a name of the series (review of 3361099: an unknown piece's barcode stays «not found»)
		const tail = s.startsWith(INV_PREFIX) ? s.slice(INV_PREFIX.length) : s;
		return s.length <= 60 && /^(RET-)?\d{4}-\d{3,}$/.test(tail) ? INV_PREFIX + tail : null;
	}
	// a logo of this site only (a public file), never another site's address or a private file
	function logoUrl(v) {
		const s = String(v || "").trim();
		return /^\/files\/[A-Za-z0-9 ._()\-\u0600-\u06ff]+$/.test(s) && !s.includes("..") ? s : "";
	}
	// D-145 item 4: what a scan does where the cashier is
	function scanRoute(st) {
		if (st.done) return st.item ? "new_then_add" : st.invoice ? "new_then_invoice" : "not_found";
		if (st.ret) return st.item ? "return_box_item" : st.invoice ? "return_box" : "not_found";
		if (st.exch) {
			if (st.exchOff && st.item) return "exchange_piece";
			if (st.item) return "exchange_piece_refused";
			return st.invoice ? "exchange_box" : "not_found";
		}
		if (st.grid) return st.item ? "add" : "not_found";
		if (st.other) return "refuse";
		if (st.item) return "add";
		return st.invoice ? "invoice" : "not_found";
	}
	// the last salesperson stays on the next invoice while the branch still lists him
	function keepSp(last, people, required) {
		if (required === false) return null;        // the owner's own drawer needs no salesperson: none is kept
		return last && (people || []).some((p) => p.sales_person === last) ? last : null;
	}
	// card in one tap: a non-cash way tapped while the payment holds only the screen's own untouched cash line takes its place, for the whole amount
	// what is left to pay after a gift card and points already entered (the screen's own cash line holds this much)
	function dueAfterRedeem(s) {
		const r = (x) => Math.round(Number(x || 0) * 100) / 100;
		return Math.max(0, r(Number(s.total || 0) - (s.gcCode ? Number(s.gcAmt || 0) : 0) - Number(s.loyAmt || 0)));
	}
	function oneTapRows(rows, mode, type, total) {
		const r = rows || [];
		if (r.length !== 1 || !r[0].auto || r[0].type !== "Cash" || type === "Cash" || !(Number(total) > 0)) return null;
		return [{ mode, type, amount: Number(total), auto: false }];
	}
	// the customer's copy (80 mm paper, the view on the screen, return / exchange copies and reprints): rc is built by the screen
	function receiptHtml(rc) {
		const sp = spPlacement((rc.lines || []).map((l) => l.sp));
		const row = (a, b, cls) => `<div class="rc-row${cls ? " " + cls : ""}"><span>${a}</span><span>${b}</span></div>`;
		const cust = rc.customer || {};
		const sums = rc.sums || {};
		const legal = legalParts(rc.legal);
		const rs = rc.receipt || {};
		const logo = logoUrl(rs.logo);
		const policy = String(rs.policy == null ? "" : rs.policy).trim();
		const paper = String(rs.width) === "58" ? 48 : 72;
		const bc = rc.invoice ? barcodeSvg(barcodeText(rc.invoice), 40, barcodeModule(barcodeText(rc.invoice), paper)) : "";
		return `
<div class="rc-head">${logo ? `<img class="rc-logo" src="${esc(logo)}" alt="">` : ""}<b>PARIS</b><div>${esc(rc.shop || "")}</div></div>
<div class="rc-kind">${esc(rc.kindLabel || "")}</div>
<div>${esc(rc.number || "")}</div>
<div>${esc(rc.date || "")}${rc.cashier ? " — " + esc(rc.cashier) : ""}</div>
${cust.name || cust.phone || cust.address ? `<div class="rc-cust">${cust.name ? "العميل: " + esc(cust.name) : ""}${cust.phone ? ` <span class="rc-phone">${esc(cust.phone)}</span>` : ""}${
			cust.address ? `<div class="rc-addr">${esc(cust.address)}</div>` : ""
		}</div>` : ""}
<table class="rc-lines">${(rc.lines || [])
			.map(
				(l) =>
					`<tr><td>${esc(l.title)}${l.note ? `<br><small>${esc(l.note)}</small>` : ""}${sp.perLine && l.sp ? `<br><small class="rc-sp">البيّاع: ${esc(l.sp)}</small>` : ""}${
						l.back ? `<br><small>مرتجع</small>` : ""
					}</td><td>${fmt(l.qty)}×${Number(l.price) !== Number(l.unit) ? `<s>${fmt(l.price)}</s> ` : ""}${fmt(l.unit)}${l.discText ? `<br><small>${esc(l.discText)}</small>` : ""}</td><td>${fmt(
						r2(Number(l.unit) * Number(l.qty))
					)}</td></tr>`
			)
			.join("")}</table>
${sums.list != null && (sums.lineDisc || sums.invDisc || sums.rounding) ? row("قبل الخصم", fmt(sums.list)) : ""}
${sums.lineDisc ? row("خصم القطع", "-" + fmt(sums.lineDisc)) : ""}
${sums.invDisc ? row("خصم الفاتورة" + (rc.invPct ? " " + fmt(rc.invPct) + "%" : ""), "-" + fmt(sums.invDisc)) : ""}
${sums.rounding ? row("تقريب", (sums.rounding > 0 ? "+" : "-") + fmt(Math.abs(sums.rounding))) : ""}
${row(esc(rc.totalLabel || "الإجمالي"), fmt(rc.total), "rc-total")}
${(rc.extra || []).map((x) => row(esc(x[0]), fmt(x[1]))).join("")}
${(rc.payments || []).map((p) => row(esc(p.label), fmt(p.amount))).join("")}
${rc.change ? row("الباقي للعميل", fmt(rc.change)) : ""}
${rc.unpaid ? row("المتبقي آجل على العميل", fmt(rc.unpaid)) : ""}
${sp.once ? `<div class="rc-sp">البيّاع: ${esc(sp.once)}</div>` : ""}
${rc.note ? `<div class="rc-note">${esc(rc.note)}</div>` : ""}
${bc ? `<div class="rc-bcwrap">${bc}<div class="rc-bcnum">${esc(barcodeText(rc.invoice))}</div></div>` : ""}
<div class="rc-foot">شكرًا لزيارتكم</div>
${policy ? `<div class="rc-policy">${esc(policy).replace(/\n/g, "<br>")}</div>` : ""}
${legal.length ? `<div class="rc-legal">${legal.map(esc).join(" — ")}</div>` : ""}`;
	}
	// phone selling step 2: the same copy as rows for a picture drawn on the phone (receiptHtml's content, in its order)
	function receiptRows(rc) {
		const sp = spPlacement((rc.lines || []).map((l) => l.sp));
		const cust = rc.customer || {};
		const sums = rc.sums || {};
		const rs = rc.receipt || {};
		const out = [];
		const center = (text, size, bold) => text && out.push({ kind: "center", text: String(text), size: size || 22, bold: !!bold });
		const pair = (a, b, bold) => out.push({ kind: "pair", a: String(a), b: String(b), bold: !!bold });
		const small = (text) => text && out.push({ kind: "text", text: String(text), size: 18 });
		center("PARIS", 40, true);
		center(rc.shop, 22);
		center(rc.kindLabel, 26, true);
		center(rc.number, 20);
		center([rc.date, rc.cashier].filter(Boolean).join(" — "), 20);
		if (cust.name || cust.phone) small([cust.name ? "العميل: " + cust.name : "", cust.phone || ""].filter(Boolean).join(" "));
		if (cust.address) small(cust.address);
		out.push({ kind: "line" });
		(rc.lines || []).forEach((l) => {
			pair(l.title, `${fmt(l.qty)}×${fmt(l.unit)} = ${fmt(r2(Number(l.unit) * Number(l.qty)))}`);
			if (l.note) small(l.note);
			if (sp.perLine && l.sp) small("البيّاع: " + l.sp);
			if (l.back) small("مرتجع");
			if (Number(l.price) !== Number(l.unit)) small("بدل " + fmt(l.price));       // the paper strikes the old price out
			if (l.discText) small(l.discText);
		});
		out.push({ kind: "line" });
		if (sums.list != null && (sums.lineDisc || sums.invDisc || sums.rounding)) pair("قبل الخصم", fmt(sums.list));
		if (sums.lineDisc) pair("خصم القطع", "-" + fmt(sums.lineDisc));
		if (sums.invDisc) pair("خصم الفاتورة" + (rc.invPct ? " " + fmt(rc.invPct) + "%" : ""), "-" + fmt(sums.invDisc));
		if (sums.rounding) pair("تقريب", (sums.rounding > 0 ? "+" : "-") + fmt(Math.abs(sums.rounding)));
		pair(rc.totalLabel || "الإجمالي", fmt(rc.total), true);
		(rc.extra || []).forEach((x) => pair(x[0], fmt(x[1])));
		(rc.payments || []).forEach((x) => pair(x.label, fmt(x.amount)));
		if (rc.change) pair("الباقي للعميل", fmt(rc.change));
		if (rc.unpaid) pair("المتبقي آجل على العميل", fmt(rc.unpaid));
		if (sp.once) small("البيّاع: " + sp.once);
		if (rc.note) small(rc.note);
		if (rc.invoice) out.push({ kind: "barcode", text: barcodeText(rc.invoice) });
		center("شكرًا لزيارتكم", 22);
		String(rs.policy == null ? "" : rs.policy).trim().split("\n").forEach((t) => small(t.trim()));
		const legal = legalParts(rc.legal);
		if (legal.length) small(legal.join(" — "));
		return out;
	}
	// the picture's width in dots: the paper's (80 mm = 576, 58 mm = 384 at 203 dpi, what small receipt printers print)
	function receiptPictureWidth(rs) {
		return String((rs || {}).width) === "58" ? 384 : 576;
	}
	// D-145 item 8: the sales still on this device. A time the till saved ("YYYY-MM-DD HH:MM:SS", device time); a bad one never counts as
	// overdue. overdue = waiting `hours` or more.
	function unsentState(queue, nowMs, hours) {
		const pend = (queue || []).filter((e) => e && e.status === "pending");
		let oldest = null,
			oldestMs = null,
			overdue = 0;
		pend.forEach((e) => {
			const t = Date.parse(String(e.created_at || "").replace(" ", "T"));
			if (isNaN(t)) return;
			if (nowMs - t >= hours * 3600000) overdue += 1;
			if (oldestMs === null || t < oldestMs) {
				oldestMs = t;
				oldest = e.created_at;
			}
		});
		return { pending: pend.length, overdue, oldest_at: oldest, oldest_hours: oldestMs === null ? 0 : Math.floor((nowMs - oldestMs) / 3600000) };
	}
	// the paper list of the sales not sent yet (oldest first), for the end of a shift without internet (the study's point 3)
	function unsentListHtml(queue) {
		const pend = (queue || []).filter((e) => e && e.status === "pending").sort((a, b) => String(a.created_at).localeCompare(String(b.created_at)));
		const total = pend.reduce((t, e) => t + Number((e.meta || {}).total || 0), 0);
		return `<div class="rc-head"><b>بيع ما اتبعتش لسه</b><div>${esc(pend.length)} بيعة — ${fmt(total)}</div></div>
<table class="rc-items">${pend
			.map((e) => `<tr><td>${esc(e.created_at)}</td><td>${esc((e.meta || {}).customer_name || "عميل نقدي")}</td><td>${fmt((e.meta || {}).total || 0)}</td></tr>`)
			.join("")}</table>
<div class="rc-foot">الورقة دي تتسلم للمدير مع الوردية</div>`;
	}
	// INV pure end

	// ------------------------------------------------------------------ IndexedDB
	const DB = {
		db: null,
		open() {
			return new Promise((resolve, reject) => {
				const req = indexedDB.open("paris_pos", 1);
				req.onupgradeneeded = () => {
					const d = req.result;
					if (!d.objectStoreNames.contains("kv")) d.createObjectStore("kv");
					if (!d.objectStoreNames.contains("queue")) d.createObjectStore("queue", { keyPath: "client_uuid" });
				};
				req.onsuccess = () => {
					DB.db = req.result;
					resolve(DB.db);
				};
				req.onerror = () => reject(req.error);
			});
		},
		run(store, mode, fn) {
			return new Promise((resolve, reject) => {
				const tx = DB.db.transaction(store, mode);
				const st = tx.objectStore(store);
				let out;
				const r = fn(st);
				if (r) r.onsuccess = () => (out = r.result);
				tx.oncomplete = () => resolve(out);
				tx.onerror = () => reject(tx.error);
				tx.onabort = () => reject(tx.error);
			});
		},
		get: (k) => DB.run("kv", "readonly", (s) => s.get(k)),
		set: (k, v) => DB.run("kv", "readwrite", (s) => s.put(v, k)),
		del: (k) => DB.run("kv", "readwrite", (s) => s.delete(k)),
		keys: () => DB.run("kv", "readonly", (s) => s.getAllKeys()),
		qAll: () => DB.run("queue", "readonly", (s) => s.getAll()),
		qGet: (u) => DB.run("queue", "readonly", (s) => s.get(u)),
		qPut: (e) => DB.run("queue", "readwrite", (s) => s.put(e)),
		qDel: (u) => DB.run("queue", "readwrite", (s) => s.delete(u)),
	};

	// ------------------------------------------------------------------ state
	const S = {
		site: "",
		user: "",
		build: "",
		profile: null,
		boot: null,
		cacheKey: "",
		items: new Map(),
		byBarcode: new Map(),
		templates: [],
		customers: new Map(),
		loyalty: {},
		online: navigator.onLine,
		carts: [],
		activeId: null,
		sel: null,
		np: { mode: "qty", buf: "", start: null },
		queue: [],
		syncing: false,
		lastSync: null,
		root: null,
		cartSeq: 0,
		open: null, // the panel open under one line (its key) or "inv" (the invoice discount); only one numpad at a time
		pay: null, // the inline payment (freshPay); never saved on the device (the manager's PIN lives here only until the sale)
		moreOpen: false,
		modelsOpen: true,
	};
	// the «fast» invoice's inline payment: the ways in use (rows), the gift card / points, the WhatsApp tick and the manager's approval
	const freshPay = () => ({ open: false, cart: null, rows: [], gcCode: "", gcAmt: "", pts: "", wa: false, redeem: false, apprUser: "", pinTyped: false, apprReason: "",
		discReason: "", apprAgain: false, apprWhy: "" });
	S.pay = freshPay();
	const newKey = () => "l" + Date.now().toString(36) + Math.floor(Math.random() * 1e9).toString(36);
	const lineByKey = (c, k) => (c && k ? c.lines.find((x) => x.k === k) : null) || null;
	const selLine = () => lineByKey(cart(), S.sel);
	// lines of a cart parked before the «fast» invoice have no key yet
	function ensureKeys(c) {
		(c.lines || []).forEach((l) => {
			if (!l.k) l.k = newKey();
		});
	}
	const templateName = (t) => ((S.templates || []).find((x) => x.template === t) || {}).item_name || "";
	function titleOf(code) {
		const it = S.items.get(code) || { item_code: code };
		return itemTitle(it, templateName(it.template));
	}
	const discText = (l) => (l.discAmt ? `خصم ${fmt(l.discAmt)} للقطعة` : l.disc ? `خصم ${fmt(l.disc)}%` : "");
	// the caller's own cap: cashier or PARIS Branch Manager (owner decision 2)
	const maxDisc = () => {
		const p = (S.boot && S.boot.profile) || {};
		if (S.carts && cart() && cart().mgr) return 100;      // F37: above my cap with a manager's approval (checked by the server)
		return Number((p.max_discount_percent_for_me != null ? p.max_discount_percent_for_me : p.max_discount_percent) || 0);
	};
	// D-029 #1: the cashier cap of this POS Profile; a discount above it (a manager's) needs a written reason
	const cashierCap = () => Number(((S.boot && S.boot.profile) || {}).max_discount_percent || 0);
	const aboveCashierCap = (c, t) => {
		const cap = cashierCap();
		const eff = t && t.list ? ((t.list - t.grand) * 100) / t.list : 0;
		return c.lines.some((l) => (l.disc || 0) > cap + 1e-9) || (c.invDisc || 0) > cap + 1e-9 || eff > cap + 0.01;
	};
	const cart = () => S.carts.find((c) => c.id === S.activeId) || S.carts[0];
	// F5 (D-091): the branch's salespeople (cached with the rest of bootstrap for offline work); a line's salesperson is its own or the invoice's
	const salesPeople = () => (S.boot && S.boot.sales_people) || [];
	const spName = (sp) => {
		const f = salesPeople().find((x) => x.sales_person === sp);
		return f ? f.name : sp || "";
	};
	const lineSp = (c, l) => l.sp || c.sp || null;
	// F37b (RF37 m1): the screen checks the sale against MY caps the way the server does (discount_logic.cap_errors) as soon as a discount is
	// typed and again before the payment, so it never shows totals above the cap that the server then refuses: above them it asks for the
	// manager's approval first. Pure (no screen state): tests/paris/test_pos_discount_ui.py runs it in node.
	// F37b discountCheck begin
	function discountCheck(lines, inv, caps) {
		caps = caps || {};
		inv = inv || {};
		const cents = (v) => Math.round(Number(v || 0) * 100 + 1e-9);
		const lim = (v) => (v === null || v === undefined || v === "" ? null : Number(v));
		const linePct = Number(caps.line_pct || 0);
		const invPct = lim(caps.inv_pct) === null ? linePct : Number(caps.inv_pct);
		const lineAmt = lim(caps.line_amt),
			invAmtCap = lim(caps.inv_amt);
		const byItem = {};
		let gross = 0,
			after = 0;
		(lines || []).forEach((l) => {
			const price = Number(l.price || 0),
				qty = Number(l.qty || 0),
				pct = Number(l.disc || 0),
				amt = Number(l.discAmt || 0);
			const pp = cents(price);
			const unit = amt ? Math.min(pp, cents(amt)) : pct ? pp - cents(price * (1 - pct / 100)) : 0;
			gross += pp * qty;
			after += (pp - unit) * qty;
			const g = (byItem[l.item_code] = byItem[l.item_code] || { gross: 0, exact: 0, amount: 0 });
			g.gross += pp * qty;
			g.exact += (amt ? amt : (price * pct) / 100) * qty * 100;
			g.amount += unit * qty;
		});
		const invDisc = Number(inv.invDisc || 0),
			invAmt = Number(inv.invAmt || 0);
		const asked = Math.min(after, invAmt ? cents(invAmt) : Math.round((after * invDisc) / 100));
		const total = gross - (after - asked);
		const reasons = [];
		Object.keys(byItem).forEach((k) => {
			const g = byItem[k];
			const pct = g.gross > 0 ? (g.exact * 100) / g.gross : 0;
			if (pct > linePct + 1e-9) reasons.push(`${k}: ${pct.toFixed(2)}% > ${linePct}%`);
			if (lineAmt !== null && g.amount / 100 > lineAmt + 0.005) reasons.push(`${k}: ${(g.amount / 100).toFixed(2)} > ${lineAmt}`);
		});
		const ipct = invAmt ? (after > 0 ? (asked * 100) / after : 0) : invDisc;
		if (ipct > invPct + 1e-9) reasons.push(`${ipct.toFixed(2)}% > ${invPct}%`);
		const eff = gross > 0 ? (total * 100) / gross : 0;
		if (!reasons.length && eff > Math.max(linePct, invPct) + 0.01) reasons.push(`${eff.toFixed(2)}% > ${Math.max(linePct, invPct)}%`);
		if (invAmtCap !== null && total / 100 > invAmtCap + 0.005) reasons.push(`${(total / 100).toFixed(2)} > ${invAmtCap}`);
		return { over: reasons.length > 0, eff: Math.round(eff * 1e6) / 1e6, reasons };
	}
	// F37b discountCheck end
	// my caps for discountCheck: the server's (bootstrap discounts.caps_for_me), else my % cap alone
	const myCaps = () => {
		const d = ((S.boot && S.boot.profile) || {}).discounts || {};
		if (d.caps_for_me) return d.caps_for_me;
		const m = maxDisc();
		return { line_pct: m, inv_pct: m, line_amt: null, inv_amt: null };
	};
	const cartCheck = (c) => discountCheck(c.lines, { invDisc: c.invDisc, invAmt: c.invAmt }, myCaps());
	const cashModes = () => ((S.boot && S.boot.payment_modes) || []).filter((m) => m.type === "Cash").map((m) => m.mode_of_payment);
	const GIFT = "Gift Card";

	// ------------------------------------------------------------------ server calls
	function csrf() {
		return (window.frappe && frappe.csrf_token) || "";
	}
	function serverText(j) {
		if (!j) return "";
		let t = "";
		if (j.exception) t = String(j.exception);
		if (j._server_messages) {
			try {
				t += " " + JSON.parse(j._server_messages).map((m) => {
					try {
						return JSON.parse(m).message;
					} catch (e) {
						return m;
					}
				}).join(" ");
			} catch (e) {
				/* ignore */
			}
		}
		if (!t && j.message) t = String(j.message);
		return t.replace(/<[^>]+>/g, " ").trim();
	}
	async function call(method, args, opts) {
		opts = opts || {};
		const body = new URLSearchParams();
		Object.entries(args || {}).forEach(([k, v]) => {
			if (v === undefined || v === null) return;
			body.append(k, typeof v === "object" ? JSON.stringify(v) : String(v));
		});
		let r;
		try {
			r = await fetch("/api/method/" + method, {
				method: opts.get ? "GET" : "POST",
				headers: opts.get
					? { Accept: "application/json" }
					: { "X-Frappe-CSRF-Token": csrf(), Accept: "application/json", "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8" },
				body: opts.get ? undefined : body,
				credentials: "same-origin",
				cache: "no-store",
			});
		} catch (e) {
			setOnline(false);
			throw new PPError("NETWORK", String(e), true);
		}
		let j = null;
		try {
			j = await r.json();
		} catch (e) {
			/* not json */
		}
		if (r.ok) {
			setOnline(true);
			return j ? j.message : null;
		}
		const text = serverText(j);
		const m = /\[([A-Z_]+)\]/.exec(text);
		let code = m ? m[1] : null;
		// ERPNext's own refusals carry no [CODE]; the known ones get a clear Arabic message too
		if (!code && /Loyalty Points earned has been redeemed/i.test(text)) code = "LOYALTY_POINTS_USED";
		if (!code && (r.status === 401 || /SessionExpired|CSRFTokenError/.test(text))) code = "SESSION";
		if (!code && r.status === 403) code = "PERMISSION";
		throw new PPError(code || "ERROR", text || "HTTP " + r.status, false);
	}
	const pos = (m, a) => call(API_POS + m, a);

	// ------------------------------------------------------------------ online / offline
	function setOnline(v) {
		v = !!v && navigator.onLine;
		const changed = v !== S.online;
		S.online = v;
		const el = document.getElementById("pp-net");
		if (el) {
			el.dataset.online = v ? "1" : "0";
			el.textContent = v ? "متصل" : "غير متصل";
			el.className = "pp-net " + (v ? "on" : "off");
		}
		if (changed) {
			const pay = document.getElementById("pp-pay");
			if (pay) renderPayRedeem();
			if (v) onBackOnline();
		}
	}
	async function ping() {
		if (!navigator.onLine) return setOnline(false);
		try {
			const r = await fetch("/api/method/ping", { cache: "no-store", credentials: "same-origin" });
			setOnline(r.ok);
		} catch (e) {
			setOnline(false);
		}
	}
	let reconnecting = false;
	async function onBackOnline() {
		if (reconnecting) return;
		reconnecting = true;
		try {
			await loadBootstrap(true);
			await syncNow();
		} catch (e) {
			/* stays offline */
		} finally {
			reconnecting = false;
		}
	}

	// ------------------------------------------------------------------ messages
	let msgTimer = null;
	function showMsg(code, detail, kind, vars) {
		const el = document.getElementById("pp-msg");
		if (!el) return;
		el.dataset.code = code || "";
		el.className = "pp-msg " + (kind || "err");
		// trial remark (26 Dec): never the server's English text on the screen; it goes to the console for us
		if (detail) console.warn("PARIS", code, String(detail).slice(0, 300));
		el.innerHTML = `<b>${esc(arMsg(code, vars || { max: maxDisc() }))}</b>${signOutFor(code)}`;
		clearTimeout(msgTimer);
		msgTimer = setTimeout(() => el.classList.add("pp-hidden"), 10000);
	}
	function toast(text, kind) {
		const el = document.getElementById("pp-msg");
		if (!el) return;
		el.dataset.code = "INFO";
		el.className = "pp-msg " + (kind || "ok");
		el.innerHTML = `<b>${esc(text)}</b>`;
		clearTimeout(msgTimer);
		msgTimer = setTimeout(() => el.classList.add("pp-hidden"), 4000);
	}
	function boxError(id, err, vars) {
		const el = document.getElementById(id);
		if (!el) return;
		const code = err.code || err;
		el.dataset.code = code;
		if (err.detail) console.warn("PARIS", code, String(err.detail).slice(0, 300));
		el.innerHTML = `<b>${esc(arMsg(code, vars || { max: maxDisc() }))}</b>${signOutFor(code)}`;
		el.classList.remove("pp-hidden");
	}
	// trial remark (26 Dec): a refusal that only another account can get past gives its own way out
	function signOutFor(code) {
		return code === "NOT_A_CASHIER" ? `<div class="pp-actions"><button class="pp-btn pp-primary pp-signout">اخرج وادخل بحساب الكاشير</button></div>` : "";
	}
	async function signOut() {
		try {
			await fetch("/api/method/logout", { method: "POST", credentials: "same-origin", headers: { "X-Frappe-CSRF-Token": csrf(), Accept: "application/json" } });
		} catch (e) {
			/* the login page below signs out what is left */
		}
		location.href = "/login";
	}

	// ------------------------------------------------------------------ modal helper (created on open, removed on close)
	function modal(id, title, html, opts) {
		closeModal(id);
		const m = document.createElement("div");
		m.id = id;
		m.className = "pp-modal open " + ((opts && opts.cls) || "") + (opts && opts.leave ? " pp-keepbar" : "");
		m.innerHTML = `<div class="pp-dialog"><div class="pp-dlg-head"><h3>${esc(title)}</h3>${
			opts && opts.noClose ? "" : `<button class="pp-x" data-close="${id}" title="إغلاق">×</button>`
		}</div><div class="pp-dlg-body">${html}${
			// review of ed29522 (F1): a dialog that cannot be closed keeps a way home, so nobody is kept on this screen (the phone hides «رجوع» under it)
			opts && opts.leave ? `<div class="pp-actions"><a class="pp-btn pp-big pp-leave" href="/desk">الرئيسية</a></div>` : ""
		}</div></div>`;
		S.root.appendChild(m);
		m.addEventListener("click", (e) => {
			if (e.target.dataset && e.target.dataset.close === id) closeModal(id);
			// the camera in the return and exchange windows (they cover the main screen's button); a scan fills their boxes (onScan)
			if (e.target.closest && e.target.closest("[data-cam]")) camScan();
		});
		const leave = m.querySelector(".pp-leave");
		if (leave)
			leave.addEventListener("click", (e) => {
				// the person's own home (paris_nav.js), /desk when that is not loaded (as «خروج» on the screen)
				if (window.parisNav && window.parisNav.home) {
					e.preventDefault();
					window.parisNav.home();
				}
			});
		return m;
	}
	function closeModal(id) {
		const m = document.getElementById(id);
		if (m) m.remove();
	}
	const anyModal = () => !!S.root.querySelector(".pp-modal.open");

	// ------------------------------------------------------------------ carts (tabs), persisted per site + user
	const cartsKey = () => `carts::${S.site}::${S.user}`;
	function newCart() {
		S.cartSeq += 1;
		return { id: "t" + Date.now().toString(36) + Math.floor(Math.random() * 1e4), seq: S.cartSeq, uuid: uuid4(), lines: [], customer: null, invDisc: 0, note: "", created: nowStr() };
	}
	// Carts are written to localStorage at once (survives an immediate reload) and to IndexedDB shortly after
	// (survives a full localStorage); on start the newer copy wins.
	let saveTimer = null;
	function cartsSnapshot() {
		return { carts: S.carts, activeId: S.activeId, seq: S.cartSeq, ts: Date.now() };
	}
	function saveCarts() {
		const snap = cartsSnapshot();
		try {
			localStorage.setItem(cartsKey(), JSON.stringify(snap));
		} catch (e) {
			/* full: IndexedDB below still has it */
		}
		clearTimeout(saveTimer);
		saveTimer = setTimeout(() => DB.set(cartsKey(), snap).catch(() => {}), 120);
	}
	function saveCartsNow() {
		saveCarts();
		clearTimeout(saveTimer);
		return DB.set(cartsKey(), cartsSnapshot());
	}
	async function loadCarts() {
		let a = null,
			b = null;
		try {
			a = JSON.parse(localStorage.getItem(cartsKey()) || "null");
		} catch (e) {
			a = null;
		}
		b = await DB.get(cartsKey()).catch(() => null);
		const best = [a, b].filter((x) => x && x.carts && x.carts.length).sort((x, y) => (y.ts || 0) - (x.ts || 0))[0];
		return best || null;
	}

	// ------------------------------------------------------------------ bootstrap cache
	function computeCacheKey(profile) {
		const versions = (window.frappe && frappe.boot && frappe.boot.versions) || {};
		const apps = Object.keys(versions)
			.sort()
			.map((k) => k + "=" + versions[k])
			.join(",");
		return `boot::${S.site}::${S.build}::${strHash(apps)}::${SCHEMA}::${profile}`;
	}
	async function wipeOldCaches() {
		const keys = (await DB.keys()) || [];
		const old = keys.filter((k) => typeof k === "string" && k.startsWith("boot::") && k !== S.cacheKey);
		await Promise.all(old.map((k) => DB.del(k)));
		if (old.length) console.info("PARIS POS: removed old offline caches", old);
		return old.length;
	}
	function applyBoot(b) {
		S.boot = b;
		S.items = new Map();
		S.byBarcode = new Map();
		(b.items || []).forEach((it) => {
			S.items.set(it.item_code, it);
			(it.barcodes || []).forEach((bc) => S.byBarcode.set(String(bc), it.item_code));
		});
		S.templates = b.templates || [];
		S.customers = new Map((b.customers || []).map((c) => [c.customer, c]));
		// the copy's logo is fetched once now, so the paper has it when it prints (review of 3361099, 7)
		const logo = logoUrl(((b.receipt || {}).logo) || "");
		if (logo && typeof Image !== "undefined") new Image().src = logo;
	}
	let bootSaveTimer = null;
	function saveBoot() {
		clearTimeout(bootSaveTimer);
		bootSaveTimer = setTimeout(() => {
			if (!S.boot) return;
			S.boot.items = [...S.items.values()];
			S.boot.customers = [...S.customers.values()];
			DB.set(S.cacheKey, { saved_at: nowStr(), data: S.boot }).catch(() => {});
		}, 300);
	}
	async function loadBootstrap(refreshOnly) {
		let fresh = null;
		try {
			fresh = await pos("bootstrap", { pos_profile: S.profile });
		} catch (e) {
			if (!e.network) {
				if (e.code === "PERMISSION" || e.code === "BAD_PAYLOAD") {
					localStorage.removeItem(profileKey());
					await DB.del(S.cacheKey).catch(() => {});
				}
				throw e;
			}
		}
		if (fresh) {
			applyBoot(fresh);
			await DB.set(S.cacheKey, { saved_at: nowStr(), data: fresh });
			S.bootFrom = "server";
		} else if (!refreshOnly) {
			const cached = await DB.get(S.cacheKey);
			if (!cached) throw new PPError("NO_CACHE", S.cacheKey, true);
			applyBoot(cached.data);
			S.bootFrom = "cache " + cached.saved_at;
		}
		if (S.root && S.boot) {
			renderHeader();
			renderModels();
			renderCart();
		}
	}

	// ------------------------------------------------------------------ profile choice
	const profileKey = () => `paris_pos.profile::${S.site}::${S.user}`;
	// D-148: the owner sells from his own account, in his own drawer per branch (never a cashier's drawer); offline, the saved choice is kept
	async function ownerDrawer() {
		let mine;
		try {
			mine = await call("paris_erp.owner_till.my_drawers", {}, { get: true });
		} catch (e) {
			return null; // offline or an older server: the usual choice below
		}
		if (!mine || !mine.owner) return null;
		const drawers = (mine.drawers || []).filter((d) => !d.disabled);
		const saved = localStorage.getItem(profileKey());
		if (saved && drawers.some((d) => d.pos_profile === saved)) return saved;
		if (drawers.length === 1 && !(mine.branches_without || []).length) {
			localStorage.setItem(profileKey(), drawers[0].pos_profile);
			return drawers[0].pos_profile;
		}
		return new Promise((resolve) => {
			const m = modal(
				"pp-owner-drawer",
				"البيع من حسابك",
				`<div class="pp-muted">${esc(arMsg("OWNER_DRAWER_INTRO"))}</div>
${drawers.map((d) => `<button class="pp-btn pp-big pp-owner-use" data-profile="${esc(d.pos_profile)}">درجي في ${esc(d.branch)}</button>`).join("")}
${(mine.branches_without || []).map((b) => `<button class="pp-btn pp-big pp-owner-make" data-branch="${esc(b)}">افتح درج باسمي في ${esc(b)}</button>`).join("")}
<div id="pp-owner-error" class="pp-err pp-hidden"></div>`,
				{ noClose: true, leave: true }
			);
			const pick = (name) => {
				localStorage.setItem(profileKey(), name);
				closeModal("pp-owner-drawer");
				resolve(name);
			};
			m.querySelectorAll(".pp-owner-use").forEach((btn) => btn.addEventListener("click", () => pick(btn.dataset.profile)));
			m.querySelectorAll(".pp-owner-make").forEach((btn) =>
				btn.addEventListener("click", async () => {
					btn.disabled = true;
					try {
						const r = await call("paris_erp.owner_till.make_drawer", { branch: btn.dataset.branch });
						pick(r.pos_profile);
					} catch (e) {
						btn.disabled = false;
						boxError("pp-owner-error", e);
					}
				})
			);
		});
	}
	async function chooseProfile() {
		const own = await ownerDrawer();
		if (own) return own;
		const fromUrl = new URLSearchParams(location.search).get("profile");
		if (fromUrl) {
			localStorage.setItem(profileKey(), fromUrl);
			return fromUrl;
		}
		const saved = localStorage.getItem(profileKey());
		if (saved) return saved;
		const list = await call(
			"frappe.client.get_list?doctype=POS%20Profile&fields=" + encodeURIComponent('["name"]') + "&filters=" + encodeURIComponent('{"disabled":0}') + "&limit_page_length=50",
			{},
			{ get: true }
		);
		const names = (list || []).map((p) => p.name);
		if (names.length === 1) {
			localStorage.setItem(profileKey(), names[0]);
			return names[0];
		}
		if (!names.length) throw new PPError("PERMISSION", "no POS Profile for " + S.user);
		return new Promise((resolve) => {
			const m = modal(
				"pp-profile",
				"اختر نقطة البيع",
				names.map((n) => `<button class="pp-btn pp-big pp-profile-choice" data-profile="${esc(n)}">${esc(n)}</button>`).join(""),
				{ noClose: true, leave: true }
			);
			m.querySelectorAll(".pp-profile-choice").forEach((b) =>
				b.addEventListener("click", () => {
					localStorage.setItem(profileKey(), b.dataset.profile);
					closeModal("pp-profile");
					resolve(b.dataset.profile);
				})
			);
		});
	}

	// ------------------------------------------------------------------ layout
	function skeleton(wrapper) {
		const root = document.createElement("div");
		root.id = "pp-root";
		root.dir = "rtl";
		root.lang = "ar";
		root.dataset.ready = "0";
		// the «fast» invoice (design 24 Dec 2026): lines on one side, customer + payment on the other (one column on a phone); the total always in
		// view; «حصّل» in the bar at the foot of the screen (above the PARIS bottom bar, which ends #pp-root); «المزيد» holds what is not in every sale
		root.innerHTML = `
<header class="pp-head">
  <div class="pp-brand">PARIS <span>نقطة البيع</span></div>
  <div class="pp-headinfo"><span id="pp-profile-name"></span><span id="pp-shift-name"></span><span id="pp-user"></span></div>
  <span id="pp-net" class="pp-net" data-online="${navigator.onLine ? 1 : 0}">${navigator.onLine ? "متصل" : "غير متصل"}</span>
  <button class="pp-btn pp-more-btn" id="pp-more-btn" aria-expanded="false" aria-controls="pp-more">المزيد <b id="pp-more-badge" class="pp-badge pp-hidden"></b></button>
  <nav class="pp-headbtns" id="pp-more" aria-label="المزيد">
    <button class="pp-btn" id="pp-return-btn">مرتجع</button>
    <button class="pp-btn" id="pp-exchange-btn">استبدال</button>
    <button class="pp-btn" id="pp-cash-btn">نقدية داخل/خارج</button>
    <button class="pp-btn" id="pp-reprint-btn">إعادة طباعة</button>
    <button class="pp-btn" id="pp-sync-btn">مزامنة <span id="pp-sync" data-pending="0" data-review="0"></span></button>
    <button class="pp-btn" id="pp-close-btn">إغلاق الوردية</button>
  </nav>
  <a class="pp-btn pp-exit" href="/desk" title="خروج من شاشة الكاشير">خروج</a>
</header>
<div id="pp-msg" class="pp-msg pp-hidden" data-code=""></div>
<main class="pp-main">
  <section class="pp-sell">
    <div class="pp-sum"><div class="pp-sum-total"><span>الإجمالي</span><b id="pp-sum-total">0</b></div><div class="pp-sum-sub" id="pp-sum-sub"></div></div>
    <div class="pp-searchbox"><button id="pp-cam-btn" class="pp-cam" type="button" title="امسح بالكاميرا" aria-label="امسح بالكاميرا"><svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true"><path fill="currentColor" d="M9 4 7.2 6H4a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-3.2L15 4H9zm3 4.5a4.5 4.5 0 1 1 0 9 4.5 4.5 0 0 1 0-9zm0 2a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5z"/></svg></button><input id="pp-search" type="search" autocomplete="off" placeholder="امسح الباركود أو ابحث بالاسم أو الكود"><div id="pp-results"></div></div>
    <button class="pp-linkbtn" id="pp-models-btn" aria-expanded="true" aria-controls="pp-models">أو اختار من القايمة</button>
    <div class="pp-models" id="pp-models"></div>
    <div class="pp-tabs" id="pp-tabs"></div>
    <div class="pp-cart" id="pp-cart"></div>
  </section>
  <section class="pp-side">
    <div class="pp-custbar"><button class="pp-btn pp-cust-strip" id="pp-cust-btn">العميل</button><div id="pp-cust-info"></div></div>
    <div class="pp-invbtns"><button class="pp-btn" id="pp-invdisc-btn" aria-expanded="false">خصم الفاتورة</button><button class="pp-btn pp-hidden" id="pp-sp-btn">البيّاع</button><div id="pp-sp-info"></div></div>
    <div id="pp-invdisc" class="pp-invdisc"></div>
    <textarea id="pp-inv-note" rows="1" placeholder="ملاحظة على الفاتورة"></textarea>
    <section id="pp-pay" class="pp-paypanel" aria-label="الدفع"></section>
    <div class="pp-totals" id="pp-totals"></div>
  </section>
</main>
<footer class="pp-paybar">
  <button class="pp-btn pp-hidden" id="pp-pay-cancel">رجوع</button>
  <button class="pp-btn pp-pay" id="pp-pay-btn">حصّل <b class="pp-paybar-total">0</b></button>
  <button class="pp-btn pp-pay pp-hidden" id="pp-pay-card">كارت</button>
  <button class="pp-btn pp-pay pp-hidden" id="pp-pay-confirm">حصّل <b class="pp-paybar-total">0</b></button>
</footer>
<div id="pp-receipt" class="pp-receipt" data-width="80mm"></div>`;
		wrapper.innerHTML = "";
		wrapper.appendChild(root);
		S.root = root;
		// the sign-out button of a NOT_A_CASHIER refusal, wherever the message shows (a dialog box or the message bar)
		root.addEventListener("click", (e) => {
			if (e.target && e.target.classList && e.target.classList.contains("pp-signout")) signOut();
		});
		S.modelsOpen = !(window.matchMedia && window.matchMedia("(max-width: 999px)").matches);
		renderModelsOpen();
		bindStatic();
	}
	function renderModelsOpen() {
		const el = document.getElementById("pp-models"),
			b = document.getElementById("pp-models-btn");
		if (el) el.classList.toggle("pp-hidden", !S.modelsOpen);
		if (b) b.setAttribute("aria-expanded", S.modelsOpen ? "true" : "false");
	}
	function setMore(open) {
		S.moreOpen = !!open;
		const el = document.getElementById("pp-more"),
			b = document.getElementById("pp-more-btn");
		if (el) el.classList.toggle("open", S.moreOpen);
		if (b) b.setAttribute("aria-expanded", S.moreOpen ? "true" : "false");
	}

	function renderHeader() {
		const b = S.boot;
		document.getElementById("pp-profile-name").textContent = b ? `${b.profile.name} — ${b.profile.warehouse}` : S.profile || "";
		const sh = b && b.open_shift;
		const el = document.getElementById("pp-shift-name");
		if (sh && sh.user === S.user) {
			el.dataset.shift = sh.name;
			el.textContent = "وردية " + sh.name;
		} else {
			delete el.dataset.shift;
			el.textContent = "لا توجد وردية مفتوحة";
		}
		document.getElementById("pp-user").textContent = S.user;
	}

	// No picture yet: a coloured tile with the model code (TEST-M02-BLK-S -> M02), same colour for the same model.
	function placeholder(code) {
		const n = String(code || "?").replace(/^TEST-?/i, "").split("-")[0] || "?";
		const hue = parseInt(strHash(n), 36) % 360;
		return `<div class="pp-ph" style="background:hsl(${hue},45%,82%)">${esc(n.slice(0, 4).toUpperCase())}</div>`;
	}
	const picture = (src, name) => (src ? `<img src="${esc(src)}" alt="${esc(name)}" loading="lazy">` : placeholder(name));

	function renderModels() {
		const el = document.getElementById("pp-models");
		const stockBy = {};
		const priceBy = {};
		S.items.forEach((it) => {
			if (!it.template) return;
			stockBy[it.template] = (stockBy[it.template] || 0) + Math.max(0, Number(it.stock || 0));
			const p = priceBy[it.template] || [Infinity, 0];
			priceBy[it.template] = [Math.min(p[0], it.price), Math.max(p[1], it.price)];
		});
		el.innerHTML = S.templates
			.map((t) => {
				const p = priceBy[t.template] || [0, 0];
				const st = stockBy[t.template] || 0;
				return `<button class="pp-model ${st ? "" : "pp-nostock"}" data-template="${esc(t.template)}">
  <div class="pp-pic">${picture(t.image, t.template)}</div>
  <div class="pp-mname">${esc(t.item_name || t.template)}</div>
  <div class="pp-mmeta"><span>${p[0] === p[1] ? fmt(p[0]) : fmt(p[0]) + "–" + fmt(p[1])}</span><span>مخزون ${fmt(st)}</span></div></button>`;
			})
			.join("");
	}

	function attrText(it) {
		return Object.values((it && it.attributes) || {}).join(" / ");
	}

	function renderTabs() {
		const el = document.getElementById("pp-tabs");
		el.innerHTML =
			S.carts
				.map((c) => {
					const n = c.lines.reduce((a, l) => a + l.qty, 0);
					return `<div class="pp-tab ${c.id === S.activeId ? "active" : ""}" data-tab="${c.id}">فاتورة ${c.seq}${n ? ` <small>(${n})</small>` : ""}<span class="pp-tab-x" data-tabx="${c.id}" title="إغلاق">×</span></div>`;
				})
				.join("") + `<button class="pp-tab pp-tab-new" id="pp-tab-new" title="فاتورة جديدة (الحالية تبقى معلقة)">+ جديدة</button>`;
	}

	function renderCust() {
		const c = cart();
		const el = document.getElementById("pp-cust-info");
		const addr = c && (c.address || "").trim() ? ` <span class="pp-addr">${esc(c.address.trim())}</span>` : "";
		if (!c || !c.customer) {
			el.innerHTML = `<span class="pp-muted">عميل نقدي</span>${addr}`;
			return;
		}
		const cu = c.customer;
		const rec = cu.customer ? S.customers.get(cu.customer) : null;
		let html = `<b>${esc(cu.customer_name)}</b> <span class="pp-phone">${esc(cu.mobile || "بدون موبايل")}</span>${addr}`;
		if (cu.isNew) html += ` <span class="pp-muted">(عميل جديد، يُسجل مع الفاتورة)</span>`;
		if (rec) {
			const live = rec._live && S.online;
			const pend = pendingCreditFor(rec.customer);
			html += ` <span class="pp-bal">الرصيد: <b id="pp-cust-balance" data-value="${r2(rec.outstanding || 0)}" data-live="${live ? 1 : 0}">${fmt(rec.outstanding || 0)}</b></span>`;
			html += ` <span class="pp-bal">حد الائتمان: <b id="pp-cust-limit" data-value="${r2(rec.credit_limit || 0)}">${rec.credit_limit ? fmt(rec.credit_limit) : "لا يوجد"}</b></span>`;
			if (pend) html += ` <span class="pp-warn-t">آجل غير مُرسل: ${fmt(pend)}</span>`;
			html += ` <span class="pp-asof ${live ? "" : "stale"}" id="pp-cust-asof" data-asof="${esc(rec.balance_as_of || "")}">${live ? "محدث الآن" : "آخر تحديث: " + esc(rec.balance_as_of || "غير معروف")}</span>`;
			const lp = S.loyalty[rec.customer];
			if (rec.loyalty_program) html += ` <span class="pp-bal">نقاط: ${fmt(lp ? lp.points : rec.loyalty_points || 0)}</span>`;
		}
		el.innerHTML = html;
	}

	function renderSp() {
		const c = cart();
		const btn = document.getElementById("pp-sp-btn");
		const el = document.getElementById("pp-sp-info");
		if (!btn || !el) return;
		const has = salesPeople().length > 0;
		btn.classList.toggle("pp-hidden", !has);
		// «البيّاع» for one, «البيّاعين» when the lines have several (each line can have its own, F5)
		const names = c ? [...new Set(c.lines.map((l) => lineSp(c, l)).filter(Boolean))] : [];
		btn.textContent = names.length > 1 ? "البيّاعين" : "البيّاع";
		el.innerHTML = !has || !c ? "" : c.sp ? `البائع: <b id="pp-sp-name" data-sp="${esc(c.sp)}">${esc(spName(c.sp))}</b>${names.length > 1 ? ` <span class="pp-muted">+ ${names.length - 1}</span>` : ""}` : `<span class="pp-warn-t">اختر البائع</span>`;
	}

	function renderCart() {
		const c = cart();
		renderTabs();
		renderCust();
		renderSp();
		const hasSp = salesPeople().length > 0;
		const el = document.getElementById("pp-cart");
		if (!c) return;
		ensureKeys(c);
		if (S.open && S.open !== "inv" && !lineByKey(c, S.open)) S.open = null;
		const t = cartTotals(c);
		el.innerHTML = c.lines.length
			? c.lines
					.map((l) => {
						const it = S.items.get(l.item_code) || {};
						const sp = lineSp(c, l);
						const unit = lineUnit(l);
						const edit = [hasSp ? (sp ? spName(sp) : "بدون بيّاع") : "", discText(l) || "+ خصم"].filter(Boolean).join("، ");
						// one line: the model's name (colour, size), its price before (struck) and after, a stepper, and ONE button for its salesperson and
						// discount that opens a panel under this line only
						return `<div class="pp-line ${S.sel === l.k ? "sel" : ""}" data-key="${esc(l.k)}" data-item="${esc(l.item_code)}" data-qty="${l.qty}" data-disc="${l.disc || 0}" data-disc-amt="${
							l.discAmt || 0
						}" ${l.note ? `data-note="${esc(l.note)}"` : ""} data-sp="${esc(sp || "")}">
  <div class="pp-lpic">${picture(it.image, it.template || l.item_code)}</div>
  <div class="pp-linfo"><div class="pp-lname">${esc(itemTitle(it.item_code ? it : { item_code: l.item_code }, templateName(it.template)))}</div><div class="pp-lattr"><span class="pp-lcode">${esc(
							l.item_code
						)}</span>${l.note ? ` — <i>${esc(l.note)}</i>` : ""}</div><button class="pp-line-edit ${hasSp && !sp ? "pp-warn-t" : ""}" aria-expanded="${S.open === l.k}">${esc(edit)}</button></div>
  <div class="pp-lprice">${unit !== Number(l.price) ? `<s>${fmt(l.price * l.qty)}</s>` : ""}<b class="pp-amount">${fmt(l.amount)}</b>${l.qty > 1 ? `<small>${fmt(unit)} للقطعة</small>` : ""}</div>
  <div class="pp-step"><button class="pp-step-btn" data-step="-1" aria-label="قلّل">−</button><span class="pp-qty">${fmt(l.qty)}</span><button class="pp-step-btn" data-step="1" aria-label="زوّد">+</button></div>
  <button class="pp-line-note-btn" title="ملاحظة">✎</button></div>${S.open === l.k ? linePanel(c, l, hasSp) : ""}`;
					})
					.join("")
			: `<div class="pp-empty">امسح باركود أو اختر موديلاً</div>`;
		const chk = cartCheck(c);
		document.getElementById("pp-totals").innerHTML = `
<div><span>عدد القطع</span><b>${fmt(t.qty)}</b></div>
<div><span>قبل الخصم</span><b>${fmt(t.list)}</b></div>
${t.lineDisc ? `<div><span>خصم القطع</span><b>-${fmt(t.lineDisc)}</b></div>` : ""}
${c.invDisc ? `<div><span>خصم الفاتورة ${fmt(c.invDisc)}%</span><b>-${fmt(t.discAmt)}</b></div>` : ""}${c.invAmt ? `<div><span>خصم الفاتورة</span><b>-${fmt(t.discAmt)}</b></div>` : ""}
${t.rounding ? `<div><span>تقريب</span><b>${t.rounding > 0 ? "+" : "-"}${fmt(Math.abs(t.rounding))}</b></div>` : ""}
${chk.eff > 0 ? `<div class="pp-eff${chk.over && !c.mgr ? " pp-disc" : ""}"><span>الخصم الفعلي${chk.over && !c.mgr ? " (يحتاج موافقة المدير)" : ""}</span><b>${fmt(r2(chk.eff))}%</b></div>` : ""}
<div class="pp-grand"><span>الإجمالي</span><b id="pp-total" data-value="${t.payable}">${fmt(t.payable)}</b></div>`;
		renderSummary(c, t);
		renderInvDisc(c);
		const note = document.getElementById("pp-inv-note");
		if (document.activeElement !== note) note.value = c.note || "";
		renderNp();
		if (S.pay.open) {
			if (!c.lines.length || S.pay.cart !== c.id) closePay();
			else renderPay();
		}
		renderPayBar(t);
		saveCarts();
	}

	// the total, very large and always in view, with the pieces and the whole discount under it
	function renderSummary(c, t) {
		const tot = document.getElementById("pp-sum-total"),
			sub = document.getElementById("pp-sum-sub");
		if (!tot || !sub) return;
		tot.textContent = fmt(t.payable);
		const off = r2(t.list - t.payable);
		sub.textContent = `${fmt(t.qty)} قطعة${off > 0 ? ` — الخصم ${fmt(off)}` : ""}`;
	}

	const NP_LABELS = { qty: "الكمية", disc: "خصم %", price: "السعر", inv_disc: "خصم الفاتورة %", disc_amt: "خصم مبلغ للقطعة", inv_amt: "خصم الفاتورة مبلغ" };
	const LINE_MODES = ["disc", "disc_amt", "price", "qty"],
		INV_MODES = ["inv_disc", "inv_amt"];
	// the number pad (one at a time on the screen): under the open line, or in the invoice discount's panel
	function numpadHtml(modes, c) {
		return `<div class="pp-np">
<div class="pp-np-modes">${modes.map((m) => `<button class="pp-np-mode" data-mode="${m}">${NP_LABELS[m]}</button>`).join("")}<button class="pp-np-approval ${
			c && c.mgr ? "active" : ""
		}" id="pp-np-approval">بموافقة المدير</button></div>
<div class="pp-np-display" id="pp-np-display"></div>
<div class="pp-np-keys">${["7", "8", "9", "4", "5", "6", "1", "2", "3", ".", "0", "back"].map((k) => `<button class="pp-np-key" data-key="${k}">${k === "back" ? "⌫" : k}</button>`).join("")}
<button class="pp-np-key pp-np-c" data-key="C">C</button>${modes.includes("qty") ? `<button class="pp-np-key pp-np-del" data-key="del">حذف السطر</button>` : ""}</div></div>`;
	}
	// the panel under one line: its price before / after, the discount as % OR a fixed amount per piece (the numpad), its salesperson, «فصل قطعة»
	function linePanel(c, l, hasSp) {
		const cur = lineSp(c, l);
		return `<div class="pp-lpanel" data-key="${esc(l.k)}">
<div class="pp-lp-price">القطعة ${fmt(l.price)} تبقى <b>${fmt(lineUnit(l))}</b> <span class="pp-muted">الخصم نسبة أو مبلغ للقطعة، واحد بس: الجديد يلغي القديم</span></div>
${numpadHtml(LINE_MODES, c)}
${
	hasSp
		? `<div class="pp-lp-sp"><span>مين باع القطعة دي؟</span><div class="pp-chips">${salesPeople()
				.map((p) => `<button class="pp-chip pp-lsp-pick" data-sp="${esc(p.sales_person)}" aria-pressed="${p.sales_person === cur}">${esc(p.name)}</button>`)
				.join("")}${l.sp ? `<button class="pp-chip pp-lsp-same">مثل بيّاع الفاتورة</button>` : ""}</div></div>`
		: ""
}
<div class="pp-lp-actions">${l.qty > 1 ? `<button class="pp-btn pp-split" title="قطعة من السطر ده لبيّاع تاني أو بخصم تاني">فصل قطعة</button>` : ""}<button class="pp-btn pp-nodisc">شيل الخصم</button><button class="pp-btn pp-primary pp-lp-done">تم</button></div>
</div>`;
	}
	// «خصم الفاتورة»: % OR an amount on the whole invoice (the server spreads it over the lines, F37)
	function renderInvDisc(c) {
		const el = document.getElementById("pp-invdisc"),
			b = document.getElementById("pp-invdisc-btn");
		if (!el || !b) return;
		b.textContent = c.invDisc ? `خصم الفاتورة ${fmt(c.invDisc)}%` : c.invAmt ? `خصم الفاتورة ${fmt(c.invAmt)}` : "خصم الفاتورة";
		b.setAttribute("aria-expanded", S.open === "inv" ? "true" : "false");
		el.innerHTML =
			S.open === "inv"
				? `<div class="pp-lpanel pp-invpanel"><div class="pp-lp-price">خصم على الفاتورة كلها: نسبة أو مبلغ، واحد بس</div>${numpadHtml(INV_MODES, c)}
<div class="pp-lp-actions"><button class="pp-btn pp-invnodisc">شيل خصم الفاتورة</button><button class="pp-btn pp-primary pp-inv-done">تم</button></div></div>`
				: "";
	}
	// «حصّل» with the total, at the foot of the screen: opens the payment, then (with the payment open) finishes the sale
	function renderPayBar(t) {
		const c = cart();
		t = t || (c ? cartTotals(c) : { payable: 0 });
		S.root.querySelectorAll(".pp-paybar-total").forEach((b) => (b.textContent = fmt(t.payable)));
		const open = !!S.pay.open;
		document.getElementById("pp-pay-btn").classList.toggle("pp-hidden", open);
		document.getElementById("pp-pay-card").classList.toggle("pp-hidden", open || !cardMode());
		document.getElementById("pp-pay-confirm").classList.toggle("pp-hidden", !open);
		document.getElementById("pp-pay-cancel").classList.toggle("pp-hidden", !open);
	}

	function renderNp() {
		S.root.querySelectorAll(".pp-np-mode").forEach((b) => b.classList.toggle("active", b.dataset.mode === S.np.mode));
		const c = cart();
		const l = selLine();
		const ab = document.getElementById("pp-np-approval");
		if (ab) ab.classList.toggle("active", !!(c && c.mgr));
		const disp = document.getElementById("pp-np-display");
		if (!disp) return;
		let cur = "";
		if (S.np.mode === "inv_disc") cur = fmt(c ? c.invDisc : 0);
		else if (S.np.mode === "inv_amt") cur = fmt(c ? c.invAmt || 0 : 0);
		else if (l && S.np.mode === "disc_amt") cur = fmt(l.discAmt || 0);
		else if (l) cur = S.np.mode === "qty" ? fmt(l.qty) : S.np.mode === "disc" ? fmt(l.disc || 0) : fmt(lineUnit(l));
		disp.innerHTML = `<span>${NP_LABELS[S.np.mode]}${l && !INV_MODES.includes(S.np.mode) ? " — " + esc(titleOf(l.item_code)) : ""}</span><b>${esc(S.np.buf || cur || "—")}</b>`;
	}

	// ------------------------------------------------------------------ items: add, scan, search
	function lineQty(code) {
		// every line of the item (two salespeople can each have a line of the same item)
		return cart().lines.filter((x) => x.item_code === code).reduce((a, l) => a + Number(l.qty || 0), 0);
	}
	async function liveStock(code) {
		try {
			const r = await pos("scan_barcode", { pos_profile: S.profile, barcode: code });
			if (r && r.item) {
				S.items.set(code, Object.assign(S.items.get(code) || {}, r.item));
				return Number(r.item.stock || 0);
			}
		} catch (e) {
			/* use the cached value */
		}
		return null;
	}
	// the stock check of a new piece: the cached stock, then the live one (online); offline the sale is never held back (checked on sync)
	async function stockOk(code, want) {
		const it = S.items.get(code) || {};
		let stock = Number(it.stock || 0);
		if (want > stock) {
			if (S.online) {
				const live = await liveStock(code);
				if (live !== null) stock = live;
				if (want > stock) {
					showMsg("INSUFFICIENT_STOCK", `${code}: ${fmt(stock)}`);
					return false;
				}
			} else {
				toast(`تنبيه: المخزون المسجل لـ ${code} هو ${fmt(stock)}. سيُراجع عند المزامنة.`, "warn");
			}
		}
		return true;
	}
	async function addItem(code, qty) {
		qty = qty || 1;
		const it = S.items.get(code);
		if (!it) return showMsg("ITEM_NOT_FOUND", code);
		if (!(await stockOk(code, lineQty(code) + qty))) return;
		const c = cart();
		// design 24 Dec (F5 gap): the piece joins a line only with the same item, salesperson and discount; else a line of its own
		const i = mergeIndex(c.lines, code, null, c.sp);
		let l = i >= 0 ? c.lines[i] : null;
		if (l) l.qty += qty;
		else {
			l = { k: newKey(), item_code: code, qty, price: Number(it.price), disc: 0, discAmt: 0, note: "" };
			c.lines.push(l);
		}
		S.sel = l.k;
		if (S.open && S.open !== "inv" && S.open !== l.k) S.open = null;
		S.np = { mode: "qty", buf: "", start: l.qty };
		renderCart();
	}
	async function stepLine(k, d) {
		const c = cart();
		const l = lineByKey(c, k);
		if (!l) return;
		S.sel = k;
		if (d < 0) {
			if (l.qty > 1) l.qty -= 1;
			return renderCart();
		}
		if (!(await stockOk(l.item_code, lineQty(l.item_code) + 1))) return;
		l.qty += 1;
		renderCart();
	}
	// a tap on a line (or on its one button) opens its panel under it
	function openLine(k) {
		S.sel = S.open = k;
		if (!LINE_MODES.includes(S.np.mode)) S.np.mode = "disc";
		npStart();
		renderCart();
		const p = S.root.querySelector(`.pp-lpanel[data-key="${CSS.escape(k)}"]`);
		if (p && p.scrollIntoView) p.scrollIntoView({ block: "nearest" });
	}
	function toggleInvDisc() {
		S.open = S.open === "inv" ? null : "inv";
		if (S.open === "inv") {
			const c = cart();
			S.np.mode = c.invAmt ? "inv_amt" : "inv_disc";
			npStart();
		}
		renderCart();
	}
	// design 24 Dec: any change to a discount cancels the manager's approval typed for this sale; he types his PIN again
	function discountChanged(c) {
		const pin = document.getElementById("pp-appr-pin");
		if (S.pay.pinTyped || (pin && pin.value)) {
			S.pay.pinTyped = false;
			S.pay.apprAgain = true;
			S.pay.apprWhy = "disc";
			if (pin) pin.value = "";
		}
		return c;
	}
	// selling from the phone (owner 26 Dec): the camera reads a barcode the way a scanner gun does (Frappe's own scanner, nothing installed);
	// every text the cashier sees is Arabic (trial remark 25 Dec), and a phone without https or a camera gets a clear line
	function camScan() {
		if (!window.isSecureContext || !(navigator.mediaDevices && navigator.mediaDevices.getUserMedia)) {
			return toast("الكاميرا محتاجة الموقع يفتح بأمان (https) وموبايل فيه كاميرا. استخدم البحث أو جهاز الباركود.", "err");
		}
		if (!(frappe.ui && frappe.ui.Scanner)) return toast("الكاميرا مش متاحة في النسخة دي من البرنامج.", "err");
		if (S.cam) {
			S.cam.dialog.show();            // one scanner: showing it again starts the camera again (on_page_show)
			return;
		}
		const AR = { "Keep scanner open after scan": "خلي الكاميرا مفتوحة لقطعة كمان", Zoom: "تكبير", "Toggle Flash": "الفلاش" };
		const arabic = ($area) => {
			if (!$area) return;
			$area.find("span, button, label").each(function () {
				const k = ($(this).text() || "").trim();
				if (AR[k] && !$(this).children().length) $(this).text(AR[k]);
				const ti = $(this).attr("title");
				if (ti && AR[ti]) $(this).attr("title", AR[ti]);
			});
		};
		class PosScanner extends frappe.ui.Scanner {
			// the camera is drawn twice the window's width (the middle shows): the reading box gets twice the pixels for a long 1D code,
			// which Frappe's 250 px square never fits on a phone
			prepare_scan_area() {
				super.prepare_scan_area();
				this.$scan_area.css({ overflow: "hidden", direction: "ltr" });
				this.$camera_area.css({ width: "200%", marginLeft: "-50%" });
			}
			start_scan() {
				if (!window.Html5Qrcode) return this.show_error("NO_LIBRARY");
				const F = window.Html5QrcodeSupportedFormats || {};
				const formats = ["CODE_128", "EAN_13", "EAN_8", "UPC_A", "UPC_E", "CODE_39", "ITF", "QR_CODE"].map((k) => F[k]).filter((v) => v !== undefined);
				if (!this.handler) {
					this.handler = new window.Html5Qrcode(this.scan_area_id, {
						formatsToSupport: formats.length ? formats : undefined,
						experimentalFeatures: { useBarCodeDetectorIfSupported: true },
						verbose: false,
					});
				}
				this.stop_requested = false;
				this.handler
					.start({ facingMode: "environment" }, { fps: 10, qrbox: (w, h) => ({ width: Math.floor(w * 0.9), height: Math.max(80, Math.floor(h * 0.45)) }) },
						(text, result) => this.on_scan_success(text, result), () => {})
					.then(() => {
						this.is_alive = true;
						if (this.stop_requested) return this.stop_scan();
						this.setup_enhancements();
					})
					.catch((err) => {
						this.is_alive = false;
						this.show_error(err);
					});
			}
			show_error(err) {
				const raw = String((err && (err.name || err.message)) || err || "");
				const t = raw === "NO_LIBRARY" ? "الكاميرا محتاجة نت أول مرة عشان تتحمل. استخدم البحث أو جهاز الباركود."
					: /NotAllowedError|Permission/i.test(raw) ? "الموبايل رفض فتح الكاميرا. افتح إذن الكاميرا للموقع من إعدادات المتصفح وجرب تاني."
					: "الكاميرا مافتحتش. جرب تاني أو استخدم البحث.";
				if (this.$scan_area) this.$scan_area.html(`<div class="scanner-error text-muted" dir="rtl">${frappe.utils.escape_html(t)}</div>`);
			}
			setup_enhancements() {
				super.setup_enhancements();
				arabic(this.$scan_area);
			}
			render_torch_button(retries) {
				super.render_torch_button(retries);
				arabic(this.$scan_area);
			}
		}
		S.cam = new PosScanner({
			dialog: true,
			multiple: false,
			allow_keep_open: true,
			on_scan: (r) => {
				const t = r && (r.decodedText || (r.result && r.result.text));
				if (t) onScan(t);
			},
		});
		if (S.cam.dialog) S.cam.dialog.set_title("امسح الباركود");
	}
	async function onScan(code) {
		code = String(code).trim();
		let item = S.byBarcode.get(code) || (S.items.has(code) ? code : null);
		// review of 3361099 (1): an invoice number is never looked up as a piece (the server's ITEM_NOT_FOUND ended the scan before its route)
		const inv = item ? null : invoiceFromScan(code);
		if (!item && !inv && S.online) {
			try {
				const r = await pos("scan_barcode", { pos_profile: S.profile, barcode: code });
				if (r && r.item) {
					S.items.set(r.item.item_code, r.item);
					(r.item.barcodes || []).forEach((bc) => S.byBarcode.set(String(bc), r.item.item_code));
					item = r.item.item_code;
					saveBoot();
				}
			} catch (e) {
				if (e.code !== "ITEM_NOT_FOUND") return showMsg(e.code, e.detail);
			}
		}
		const open = (id) => !!(S.root.querySelector(`#${id}.open`) || (document.getElementById(id) && document.getElementById(id).classList.contains("open")));
		const exOffField = document.getElementById("pp-ex-off");
		const route = scanRoute({ done: open("pp-done"), ret: open("pp-ret"), exch: open("pp-exch"),
			exchOff: !!(exOffField && !exOffField.classList.contains("pp-hidden")), grid: !!document.getElementById("pp-grid"),
			other: anyModal() && !open("pp-done") && !open("pp-ret") && !open("pp-exch") && !document.getElementById("pp-grid"),
			item: !!item, invoice: inv });
		const fill = (id, btn) => {
			const el = document.getElementById(id);
			if (!el) return;
			el.value = id === "pp-ex-code" ? code : inv;
			const b = document.getElementById(btn);
			if (b) b.click();
		};
		switch (route) {
			case "add":
				return addItem(item, 1);
			case "new_then_add":
				newInvoice();
				return addItem(item, 1);
			case "new_then_invoice":
				newInvoice();
				return invoiceScanned(inv);
			case "return_box":
				return fill("pp-ret-inv", "pp-ret-find");
			case "return_box_item":
				return showMsg("ERROR", "ده كود قطعة: امسح رقم الفاتورة المطبوع على نسخة العميل");
			case "exchange_box":
				return fill("pp-ex-inv", "pp-ex-load");
			case "exchange_piece":
				return fill("pp-ex-code", "pp-ex-add");
			case "exchange_piece_refused":
				return showMsg("ERROR", "القطع الجديدة تتمسح قبل ما تفتح الاستبدال: اقفل النافذة وامسحها، أو امسح رقم الفاتورة الأصلية هنا");
			case "invoice":
				return invoiceScanned(inv);
			case "refuse":
				return showMsg("ERROR", "أغلق النافذة المفتوحة ثم امسح مرة أخرى: " + code);
			default:
				return showMsg("ITEM_NOT_FOUND", code);
		}
	}
	// the invoice number scanned on the bare screen (D-145 item 4): a return, or an exchange when the new pieces are already in the cart
	function invoiceScanned(inv) {
		const c = cart();
		const m = modal(
			"pp-scaninv",
			"فاتورة " + inv,
			`<div class="pp-muted">ده رقم فاتورة. عاوز تعمل إيه؟</div>
<div class="pp-actions"><button class="pp-btn" data-close="pp-scaninv">إغلاق</button><button class="pp-btn pp-big" id="pp-scaninv-ret">مرتجع</button><button class="pp-btn pp-big" id="pp-scaninv-ex" ${
				c && c.lines.length ? "" : "disabled title=\"امسح القطع الجديدة الأول\""
			}>استبدال</button></div>`
		);
		m.querySelector("#pp-scaninv-ret").addEventListener("click", () => {
			closeModal("pp-scaninv");
			openReturn();
			const el = document.getElementById("pp-ret-inv");
			if (el) {
				el.value = inv;
				document.getElementById("pp-ret-find").click();
			}
		});
		m.querySelector("#pp-scaninv-ex").addEventListener("click", () => {
			closeModal("pp-scaninv");
			openExchange();
			const el = document.getElementById("pp-ex-inv");
			if (el) {
				el.value = inv;
				document.getElementById("pp-ex-load").click();
			}
		});
	}

	const SCAN = { buf: "", last: 0, maxGap: 0, target: null, startVal: null };
	function isField(el) {
		return el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA") && !el.readOnly;
	}
	function onKeyDown(e) {
		// only while the cashier screen is the visible desk page
		if (!S.root || !document.body.contains(S.root) || S.root.dataset.ready !== "1" || !S.root.getClientRects().length) return;
		const now = performance.now();
		if (e.key === "Enter") {
			const fast = SCAN.buf.length >= SCAN_MIN_LEN && now - SCAN.last < 150 && SCAN.maxGap < SCAN_MAX_GAP;
			if (fast) {
				e.preventDefault();
				e.stopPropagation();
				const code = SCAN.buf;
				if (isField(SCAN.target) && SCAN.startVal !== null) {
					SCAN.target.value = SCAN.startVal;
					SCAN.target.dispatchEvent(new Event("input", { bubbles: true }));
				}
				SCAN.buf = "";
				onScan(code);
				return;
			}
			SCAN.buf = "";
			return;
		}
		if (e.key && e.key.length === 1 && !e.ctrlKey && !e.metaKey && !e.altKey) {
			if (SCAN.buf && now - SCAN.last < SCAN_MAX_GAP * 2) {
				SCAN.maxGap = Math.max(SCAN.maxGap, now - SCAN.last);
				SCAN.buf += e.key;
			} else {
				SCAN.buf = e.key;
				SCAN.maxGap = 0;
				SCAN.target = e.target;
				SCAN.startVal = isField(e.target) ? e.target.value : null;
			}
			SCAN.last = now;
		}
	}

	function searchLocal(q) {
		q = q.trim().toLowerCase();
		if (!q) return [];
		const tnames = {};
		S.templates.forEach((t) => (tnames[t.template] = (t.item_name || "").toLowerCase()));
		const out = [];
		for (const it of S.items.values()) {
			const hay = [it.item_code, it.item_name, it.template, tnames[it.template], ...(it.barcodes || [])].join(" ").toLowerCase();
			if (hay.includes(q)) out.push(it);
			if (out.length >= 40) break;
		}
		return out;
	}
	let searchTimer = null;
	function onSearchInput() {
		clearTimeout(searchTimer);
		searchTimer = setTimeout(async () => {
			const q = document.getElementById("pp-search").value;
			let res = searchLocal(q);
			if (!res.length && q.trim().length >= 3 && S.online) {
				try {
					const r = await pos("search_items", { pos_profile: S.profile, query: q.trim(), limit: 30 });
					res = (r && r.items) || [];
					res.forEach((it) => S.items.set(it.item_code, it));
				} catch (e) {
					/* keep local result */
				}
			}
			renderResults(res, q);
		}, 120);
	}
	function renderResults(res, q) {
		const el = document.getElementById("pp-results");
		if (!q || !q.trim()) {
			el.innerHTML = "";
			el.classList.remove("open");
			return;
		}
		el.classList.add("open");
		el.innerHTML = res.length
			? res
					.map(
						(it) =>
							`<button class="pp-result" data-item="${esc(it.item_code)}" ${Number(it.stock) > 0 ? "" : 'data-nostock="1"'}><span>${esc(titleOf(it.item_code))}</span><span class="pp-lcode">${esc(
								it.item_code
							)}</span><span>${it.regular_price ? `<s>${fmt(it.regular_price)}</s> ` : ""}${fmt(it.price)}${it.promotion ? ' <small class="pp-muted">عرض</small>' : ""}</span><span class="pp-muted">مخزون ${fmt(it.stock)}</span></button>`
					)
					.join("")
			: `<div class="pp-muted pp-noresult">لا توجد نتائج</div>`;
	}

	// ------------------------------------------------------------------ variant grid
	async function openGrid(template) {
		let g = null;
		if (S.online) {
			try {
				g = await pos("variant_grid", { pos_profile: S.profile, template });
				(g.cells || []).forEach((c) => {
					const it = S.items.get(c.item_code);
					if (it) it.stock = c.stock;
				});
				saveBoot();
			} catch (e) {
				if (!e.network) return showMsg(e.code, e.detail);
			}
		}
		if (!g) {
			const t = S.templates.find((x) => x.template === template) || { colors: [], sizes: [] };
			const cells = [];
			S.items.forEach((it) => {
				if (it.template !== template) return;
				const a = it.attributes || {};
				const color = Object.keys(a).find((k) => /colou?r/i.test(k));
				const size = Object.keys(a).find((k) => /size/i.test(k));
				cells.push({ color: color ? a[color] : null, size: size ? a[size] : null, item_code: it.item_code, price: it.price, stock: it.stock, image: it.image });
			});
			g = { template, item_name: t.item_name, image: t.image, colors: t.colors, sizes: t.sizes, cells };
		}
		const cellOf = (c, s) => g.cells.find((x) => x.color === c && x.size === s);
		const rows = (g.colors || [])
			.map(
				(c) =>
					`<tr><th>${esc(c)}</th>${(g.sizes || [])
						.map((s) => {
							const x = cellOf(c, s);
							if (!x) return `<td><button class="pp-cell" disabled>—</button></td>`;
							const st = Number(x.stock || 0);
							return `<td><button class="pp-cell" data-item="${esc(x.item_code)}" data-stock="${st}" ${st > 0 ? "" : "disabled"}><b>${fmt(st)}</b><small>${fmt(x.price)}</small></button></td>`;
						})
						.join("")}</tr>`
			)
			.join("");
		const m = modal(
			"pp-grid",
			g.item_name || template,
			`<div class="pp-gridhead"><div class="pp-pic big">${picture(g.image, template)}</div><div>${esc(template)}<br><span class="pp-muted">${
				S.online ? "مخزون الفرع الآن" : "مخزون آخر تحديث (بدون إنترنت)"
			}</span></div></div>
<table class="pp-gridtable"><thead><tr><th>اللون \\ المقاس</th>${(g.sizes || []).map((s) => `<th>${esc(s)}</th>`).join("")}</tr></thead><tbody>${rows}</tbody></table>
<div class="pp-actions"><button class="pp-btn" id="pp-grid-close" data-close="pp-grid">إغلاق</button></div>`,
			{ cls: "pp-wide" }
		);
		m.querySelectorAll(".pp-cell[data-item]").forEach((b) =>
			b.addEventListener("click", async () => {
				await addItem(b.dataset.item, 1);
				toast("أضيف " + titleOf(b.dataset.item));
			})
		);
	}

	// ------------------------------------------------------------------ numpad
	function npStart() {
		const c = cart();
		const l = selLine();
		if (S.np.mode === "inv_disc") S.np.start = c.invDisc || 0;
		else if (S.np.mode === "inv_amt") S.np.start = c.invAmt || 0;
		else if (l && S.np.mode === "disc_amt") S.np.start = l.discAmt || 0;
		else if (l) S.np.start = S.np.mode === "qty" ? l.qty : l.disc || 0;
		// what a refused entry goes back to: both kinds (a switch replaced the other kind) and the quantity
		S.np.snap = { disc: l ? l.disc || 0 : 0, discAmt: l ? l.discAmt || 0 : 0, qty: l ? l.qty : 0, invDisc: c ? c.invDisc || 0 : 0, invAmt: c ? c.invAmt || 0 : 0 };
		S.np.buf = "";
	}
	function npRevert(l, c) {
		const z = S.np.snap;
		if (z) {
			if (c) {
				c.invDisc = z.invDisc;
				c.invAmt = z.invAmt;
			}
			if (l) {
				l.disc = z.disc;
				l.discAmt = z.discAmt;
				l.qty = z.qty || l.qty;
			}
		} else if (S.np.mode === "inv_disc") c.invDisc = S.np.start || 0;
		else if (S.np.mode === "inv_amt") c.invAmt = S.np.start || 0;
		else if (S.np.mode === "disc_amt") l.discAmt = S.np.start || 0;
		else if (S.np.mode === "qty") l.qty = S.np.start || l.qty;
		else l.disc = S.np.start || 0;
		S.np.buf = "";
	}
	function npKey(key) {
		const c = cart();
		const l = selLine();
		if (key === "del") {
			if (!l) return showMsg("SELECT_LINE");
			c.lines = c.lines.filter((x) => x !== l);
			S.sel = c.lines.length ? c.lines[c.lines.length - 1].k : null;
			S.open = null;
			npStart();
			return renderCart();
		}
		if (S.np.mode !== "inv_disc" && S.np.mode !== "inv_amt" && !l) return showMsg("SELECT_LINE");
		if (key === "C") {
			npStart();
			return renderNp();
		}
		if (key === "back") S.np.buf = S.np.buf.slice(0, -1);
		else if (key === "." && S.np.buf.includes(".")) return;
		else S.np.buf += key;
		const b = S.np.buf;
		if (!b || b === ".") return renderNp();
		const v = num(b);
		const max = maxDisc();
		if (S.np.mode === "qty") {
			const q = Math.floor(v);
			if (q <= 0) return renderNp();
			const it = S.items.get(l.item_code) || {};
			const others = c.lines.filter((x) => x !== l && x.item_code === l.item_code).reduce((a, x) => a + Number(x.qty || 0), 0);
			if (S.online && q + others > Number(it.stock || 0)) {
				npRevert(l, c);
				showMsg("INSUFFICIENT_STOCK", `${l.item_code}: ${fmt(it.stock || 0)}`);
				return renderCart();
			}
			l.qty = q;
		} else if (S.np.mode === "disc") {
			if (v > max + 1e-9) {
				npRevert(l, c);
				showMsg("DISCOUNT_OVER_LIMIT", `${fmt(v)}% > ${fmt(max)}%`);
				return renderCart();
			}
			setLineDisc(l, "pct", v);
			discountChanged(c);
		} else if (S.np.mode === "disc_amt") {
			// F37: a fixed amount off each piece; the client checks it against my % cap, the server against every cap and the floor
			if (v > l.price + 1e-9 || (l.price && (v * 100) / l.price > max + 1e-9)) {
				npRevert(l, c);
				showMsg("DISCOUNT_OVER_LIMIT", `${fmt(v)} > ${fmt(r2((l.price * max) / 100))}`);
				return renderCart();
			}
			setLineDisc(l, "amt", v);
			discountChanged(c);
		} else if (S.np.mode === "price") {
			if (v > l.price + 1e-9) {
				npRevert(l, c);
				showMsg("PRICE_ABOVE_LIST", `${fmt(v)} > ${fmt(l.price)}`);
				return renderCart();
			}
			const d = r2(((l.price - v) / l.price) * 100);
			if (d > max + 1e-9) {
				// typing a price digit by digit passes through low values: refuse only when the entry looks finished
				if (b.length >= String(Math.floor(l.price)).length) {
					npRevert(l, c);
					showMsg("DISCOUNT_OVER_LIMIT", `${fmt(d)}% > ${fmt(max)}%`);
					return renderCart();
				}
				return renderNp();
			}
			setLineDisc(l, "pct", d);
			discountChanged(c);
		} else if (S.np.mode === "inv_disc") {
			if (v > max + 1e-9) {
				npRevert(l, c);
				showMsg("DISCOUNT_OVER_LIMIT", `${fmt(v)}% > ${fmt(max)}%`);
				return renderCart();
			}
			setInvDisc(c, "pct", v);
			discountChanged(c);
		} else if (S.np.mode === "inv_amt") {
			const net = cartTotals(c).net;
			if (v > net + 1e-9 || (net && (v * 100) / net > max + 1e-9)) {
				npRevert(l, c);
				showMsg("DISCOUNT_OVER_LIMIT", `${fmt(v)} > ${fmt(r2((net * max) / 100))}`);
				return renderCart();
			}
			setInvDisc(c, "amt", v);
			discountChanged(c);
		}
		// F37b (RF37 m1): line + invoice discounts together, amounts per item and per invoice, as the server counts them
		const finished = S.np.mode !== "price" || b.length >= String(Math.floor(l ? l.price : 0)).length;
		if (["disc", "disc_amt", "price", "inv_disc", "inv_amt"].includes(S.np.mode) && finished && !c.mgr) {
			const chk = cartCheck(c);
			if (chk.over) {
				npRevert(l, c);
				showMsg("DISCOUNT_OVER_LIMIT", `الخصم الفعلي ${fmt(r2(chk.eff))}%: ${chk.reasons[0]} — اطلب موافقة المدير`);
				return renderCart();
			}
		}
		renderCart();
	}

	// ------------------------------------------------------------------ notes
	function openNote(k) {
		const l = lineByKey(cart(), k);
		if (!l) return;
		const m = modal(
			"pp-note",
			"ملاحظة على " + titleOf(l.item_code),
			`<textarea id="pp-note-text" rows="3">${esc(l.note || "")}</textarea><div class="pp-actions"><button class="pp-btn pp-primary" id="pp-note-save">حفظ</button></div>`
		);
		m.querySelector("#pp-note-text").focus();
		m.querySelector("#pp-note-save").addEventListener("click", () => {
			l.note = m.querySelector("#pp-note-text").value.trim();
			closeModal("pp-note");
			renderCart();
		});
	}

	// ------------------------------------------------------------------ salespeople (F5, D-091)
	// code null: the invoice's salesperson (preselected on every line that has none of its own); a code: that line's salesperson
	// k null: the invoice's salesperson (preselected on every line that has none of its own); a line's key: that line's (also its panel's chips)
	function openSalesperson(k) {
		const c = cart();
		const l = k ? lineByKey(c, k) : null;
		if (k && !l) return;
		const cur = l ? lineSp(c, l) : c.sp;
		const people = salesPeople();
		const m = modal(
			"pp-sp",
			l ? "بيّاع " + titleOf(l.item_code) : "بيّاع الفاتورة",
			`<div class="pp-sp-list">${people
				.map((p) => `<button class="pp-btn pp-sp-pick ${p.sales_person === cur ? "pp-primary" : ""}" data-sp="${esc(p.sales_person)}">${esc(p.name)}</button>`)
				.join("")}</div>${l && l.sp ? `<div class="pp-actions"><button class="pp-btn" id="pp-sp-same">مثل بائع الفاتورة</button></div>` : ""}`
		);
		m.addEventListener("click", (e) => {
			const b = e.target.closest(".pp-sp-pick");
			const same = e.target.closest("#pp-sp-same");
			if (!b && !same) return;
			if (l) l.sp = same || b.dataset.sp === c.sp ? null : b.dataset.sp;
			else c.sp = b.dataset.sp;
			closeModal("pp-sp");
			renderCart();
		});
	}

	// ------------------------------------------------------------------ customers
	function pendingCreditFor(customer) {
		return r2(
			S.queue.filter((e) => e.status === "pending" && e.meta && e.meta.customer === customer).reduce((a, e) => a + Number(e.meta.unpaid || 0), 0)
		);
	}
	async function refreshCustomer(id) {
		const rec = S.customers.get(id);
		if (!rec || !S.online) return renderCust();
		try {
			const b = await pos("customer_balance", { customer: id, pos_profile: S.profile });
			Object.assign(rec, { outstanding: b.outstanding, credit_limit: b.credit_limit, balance_as_of: b.balance_as_of, _live: true });
			saveBoot();
		} catch (e) {
			/* show the cached value */
		}
		if (rec.loyalty_program) {
			try {
				const lp = await pos("loyalty_balance", { customer: id });
				S.loyalty[id] = lp;
				rec.loyalty_points = lp.points;
			} catch (e) {
				/* ignore */
			}
		}
		renderCust();
	}
	function openCustomer() {
		const c = cart();
		const m = modal(
			"pp-cust",
			"العميل",
			`<label class="pp-custaddr">العنوان (اختياري، يتطبع على نسخة العميل) <input id="pp-cust-addr" autocomplete="off" maxlength="300" placeholder="مثال: شارع النخيل، عمارة 12" value="${esc(c.address || "")}"></label>
<input id="pp-cust-search" type="search" autocomplete="off" placeholder="ابحث بالاسم أو الموبايل">
<div id="pp-cust-list" class="pp-list"></div>
<button class="pp-btn" id="pp-cust-walkin">عميل نقدي (بدون اسم)</button>
<fieldset class="pp-newcust"><legend>عميل جديد</legend>
  <input id="pp-cust-new-name" placeholder="الاسم">
  <input id="pp-cust-new-phone" inputmode="tel" placeholder="الموبايل 01xxxxxxxxx">
  <button class="pp-btn pp-primary" id="pp-cust-new-use">استخدام</button>
  <div id="pp-cust-error" class="pp-err pp-hidden"></div>
</fieldset>`
		);
		const list = m.querySelector("#pp-cust-list");
		// the address is the sale's (optional, our own field on the invoice), kept as it is typed
		m.querySelector("#pp-cust-addr").addEventListener("input", (e) => {
			c.address = e.target.value;
			saveCarts();
			renderCust();
		});
		const render = () => {
			const q = m.querySelector("#pp-cust-search").value.trim().toLowerCase();
			const qp = normPhone(q);
			const rows = [];
			for (const cu of S.customers.values()) {
				if (S.boot && cu.customer === S.boot.profile.default_customer) continue;
				const hay = [cu.customer, cu.customer_name, cu.mobile].join(" ").toLowerCase();
				if (!q || hay.includes(q) || (qp && String(cu.mobile || "").includes(qp))) rows.push(cu);
				if (rows.length >= 30) break;
			}
			list.innerHTML = rows
				.map(
					(cu) =>
						`<button class="pp-cust-row" data-customer="${esc(cu.customer)}" data-name="${esc(cu.customer_name)}"><b>${esc(cu.customer_name)}</b><span>${esc(cu.mobile || "")}</span><span class="pp-muted">رصيد ${fmt(
							cu.outstanding || 0
						)} / حد ${cu.credit_limit ? fmt(cu.credit_limit) : "—"}</span></button>`
				)
				.join("");
		};
		render();
		m.querySelector("#pp-cust-search").addEventListener("input", render);
		m.querySelector("#pp-cust-search").focus();
		list.addEventListener("click", (e) => {
			const b = e.target.closest(".pp-cust-row");
			if (!b) return;
			const cu = S.customers.get(b.dataset.customer);
			c.customer = { customer: cu.customer, customer_name: cu.customer_name, mobile: cu.mobile || "" };
			closeModal("pp-cust");
			renderCart();
			refreshCustomer(cu.customer);
		});
		m.querySelector("#pp-cust-walkin").addEventListener("click", () => {
			c.customer = null;
			closeModal("pp-cust");
			renderCart();
		});
		m.querySelector("#pp-cust-new-use").addEventListener("click", () => {
			const name = m.querySelector("#pp-cust-new-name").value.trim();
			const phone = normPhone(m.querySelector("#pp-cust-new-phone").value);
			if (!name) return boxError("pp-cust-error", { code: "BAD_PAYLOAD", detail: "الاسم مطلوب" });
			if (!PHONE_RE.test(phone)) return boxError("pp-cust-error", { code: "BAD_PHONE", detail: phone });
			const known = [...S.customers.values()].find((x) => x.mobile === phone);
			c.customer = known
				? { customer: known.customer, customer_name: known.customer_name, mobile: phone }
				: { customer: null, customer_name: name, mobile: phone, isNew: true };
			closeModal("pp-cust");
			renderCart();
			if (known) refreshCustomer(known.customer);
		});
	}

	// ------------------------------------------------------------------ payment
	let mlFor = null,
		mlMap = {};
	function modeLabel(m) {
		// Arabic names (design 24 Dec): كاش، فيزا، محفظة، إنستاباي ... (the English mode name stays the value sent to the server); the
		// bootstrap's ways with our own labels and the same-name rule (review item 1), the guess for a way the bootstrap does not list
		const boot = (S.boot && S.boot.payment_modes) || [];
		if (mlFor !== boot) {
			mlMap = modeLabels(boot);
			mlFor = boot;
		}
		const mode = m.mode_of_payment || m.mode;
		return mlMap[mode] || modeAr(mode, m.type);
	}
	const payModes = () => ((S.boot && S.boot.payment_modes) || []).filter((x) => x.mode_of_payment !== GIFT);
	const modeType = (mode) => (((S.boot && S.boot.payment_modes) || []).find((x) => x.mode_of_payment === mode) || {}).type || null;
	function payState() {
		const c = cart();
		const t = cartTotals(c);
		const m = document.getElementById("pp-pay");
		const pays = [];
		m.querySelectorAll(".pp-pay-amt").forEach((i) => pays.push({ mode_of_payment: i.dataset.mode, type: i.dataset.type, amount: r2(num(i.value)) }));
		const gcCode = (m.querySelector("#pp-gc-code") || {}).value || "";
		const gcAmt = S.online ? r2(num((m.querySelector("#pp-gc-amt") || {}).value)) : 0;
		const pts = S.online ? Math.floor(num((m.querySelector("#pp-loy-points") || {}).value)) : 0;
		const cu = c.customer && c.customer.customer;
		const cf = cu && S.loyalty[cu] ? Number(S.loyalty[cu].conversion_factor || 0) : 0;
		const loyAmt = r2(pts * cf);
		const total = t.payable;
		const k = payCalc(total, pays, (gcCode.trim() ? gcAmt : 0) + loyAmt);
		return { c, t, total, pays, gcCode: gcCode.trim(), gcAmt, pts, loyAmt, paid: k.paid, cash: k.cash, change: k.change, unpaid: k.unpaid, tooHigh: k.tooHigh };
	}
	function renderPayRedeem() {
		const m = document.getElementById("pp-pay");
		if (!m || !S.pay.open) return;
		const c = cart();
		const cu = c.customer && c.customer.customer ? S.customers.get(c.customer.customer) : null;
		const lp = cu ? S.loyalty[cu.customer] : null;
		const off = !S.online;
		["#pp-gc-code", "#pp-gc-check", "#pp-gc-amt"].forEach((s) => {
			const e = m.querySelector(s);
			if (e) e.disabled = off;
		});
		const lpIn = m.querySelector("#pp-loy-points");
		if (lpIn) lpIn.disabled = off || !lp || !lp.points;
		const av = m.querySelector("#pp-loy-available");
		if (av) {
			if (lp && !off) {
				av.dataset.points = lp.points;
				av.textContent = `المتاح ${fmt(lp.points)} نقطة (النقطة = ${fmt(lp.conversion_factor)})`;
			} else {
				delete av.dataset.points;
				av.textContent = cu && cu.loyalty_program ? (off ? "" : "جاري قراءة الرصيد...") : "اختر عميلاً مشتركًا في برنامج الولاء";
			}
		}
		const note = m.querySelector("#pp-redeem-offline-note");
		if (note) note.classList.toggle("pp-hidden", !off);
		updatePay();
	}
	// a way the screen filled itself (the cash at first) follows what is left: the total minus every amount typed by hand
	function syncAuto() {
		const m = document.getElementById("pp-pay");
		const auto = S.pay.rows.filter((r) => r.auto);
		if (!m || !auto.length) return;
		const typed = r2(S.pay.rows.filter((r) => !r.auto).reduce((a, r) => a + num(r.amount), 0));
		const s0 = payState();
		const extra = r2((s0.gcCode ? s0.gcAmt : 0) + s0.loyAmt);
		auto.forEach((r, i) => {
			r.amount = i === 0 ? r2(Math.max(0, s0.total - typed - extra)) : 0;
			const inp = m.querySelector(`.pp-pay-amt[data-i="${S.pay.rows.indexOf(r)}"]`);
			if (inp && document.activeElement !== inp) inp.value = r.amount;
		});
	}
	function updatePay() {
		const m = document.getElementById("pp-pay");
		if (!m || !S.pay.open) return;
		syncAuto();
		const s = payState();
		const q = m.querySelector(".pp-cashq");
		if (q) q.innerHTML = cashButtons(s);
		const ch = m.querySelector("#pp-pay-change");
		ch.dataset.value = s.change;
		ch.textContent = fmt(s.change);
		const rem = m.querySelector("#pp-pay-remaining");
		rem.dataset.value = s.unpaid;
		rem.textContent = fmt(s.unpaid);
		m.querySelector("#pp-pay-paid").textContent = fmt(s.paid);
		m.querySelector("#pp-pay-kind").textContent = s.unpaid > 0 ? "بيع آجل: المتبقي على العميل" : "";
		const warn = m.querySelector("#pp-credit-warn");
		const cu = s.c.customer && s.c.customer.customer ? S.customers.get(s.c.customer.customer) : null;
		let over = false,
			txt = "";
		if (s.unpaid > 0 && cu) {
			const owed = r2(Number(cu.outstanding || 0) + pendingCreditFor(cu.customer) + s.unpaid);
			const limit = Number(cu.credit_limit || 0);
			if (!limit || owed > limit + 0.005) {
				over = true;
				txt = `تحذير: رصيد العميل بعد هذه الفاتورة ${fmt(owed)} وحد الائتمان ${limit ? fmt(limit) : "غير محدد"}${
					S.online ? "." : ` (حسب آخر تحديث ${cu.balance_as_of || ""}). يمكن إتمام البيع وسيُراجع عند المزامنة.`
				}`;
			}
		} else if (s.unpaid > 0 && s.c.customer && s.c.customer.isNew) {
			// owner decision 1: a new customer has no credit until a manager sets a limit
			over = true;
			txt = S.online
				? "تحذير: العميل الجديد ليس له حد ائتمان حتى يحدده المدير، والخادم سيرفض البيع الآجل."
				: "تحذير: العميل الجديد ليس له حد ائتمان. يمكن إتمام البيع بدون إنترنت وسيُراجع عند المزامنة.";
		}
		warn.dataset.over = over ? "1" : "0";
		warn.textContent = txt;
		warn.classList.toggle("pp-hidden", !txt);
		const wa = m.querySelector("#pp-pay-whatsapp");
		wa.disabled = !(s.c.customer && s.c.customer.mobile);
	}
	function openPay() {
		const c = cart();
		if (!c.lines.length) return showMsg("EMPTY_CART");
		if (S.pay.cart !== c.id) S.pay = freshPay();
		S.pay.cart = c.id;
		if (!S.pay.rows.length) {
			// cash first, the exact amount, filled by the screen (it follows the total until the cashier types)
			const cm = cashModes()[0];
			const x = payModes().find((y) => y.mode_of_payment === cm) || payModes()[0];
			if (x) S.pay.rows.push({ mode: x.mode_of_payment, type: x.type, amount: cartTotals(c).payable, auto: x.type === "Cash" });
		}
		S.pay.open = true;
		const el = document.getElementById("pp-pay");
		el.classList.add("open");
		renderPay();
		renderPayBar();
		if (el.scrollIntoView) el.scrollIntoView({ block: "nearest" });
		const cu = c.customer && c.customer.customer ? S.customers.get(c.customer.customer) : null;
		if (cu && cu.loyalty_program && S.online && !S.loyalty[cu.customer]) refreshCustomer(cu.customer).then(renderPayRedeem);
	}
	// «كارت»: the payment opens with the card for the whole amount (the branch's first bank way), the cashier confirms as usual
	const cardMode = () => {
		const bank = payModes().filter((x) => x.type === "Bank");
		const like = /visa|card|master|meeza|كارت|فيزا|ميزة|بطاقة/i;
		return bank.find((x) => like.test(`${x.mode_of_payment} ${x.label_ar || ""}`)) || bank[0] || null;
	};
	function openPayCard() {
		const x = cardMode();
		if (!x) return openPay();
		openPay();
		if (!S.pay.open) return;
		const swap = oneTapRows(S.pay.rows, x.mode_of_payment, x.type, dueAfterRedeem(payState()));
		if (swap) {
			S.pay.rows = swap;
			renderPay();
			updatePay();
		}
	}
	function closePay() {
		S.pay = freshPay();
		const el = document.getElementById("pp-pay");
		if (el) {
			el.classList.remove("open");
			el.innerHTML = "";
		}
		renderPayBar();
	}
	function cashButtons(s) {
		// exact + the next round-ups, for what is left to pay in cash after every other way
		const other = r2(s.pays.filter((p) => p.type !== "Cash").reduce((a, p) => a + p.amount, 0) + (s.gcCode ? s.gcAmt : 0) + s.loyAmt);
		return cashChoices(Math.max(0, s.total - other))
			.map((v, i) => `<button class="pp-btn pp-cash-q" data-amt="${v}">${i === 0 ? "بالظبط " : ""}${fmt(v)}</button>`)
			.join("");
	}
	// the payment, inline (no pay dialog): way chips, the ways in use with their amounts, the cash buttons, «+ طريقة تانية», the gift card and
	// points, the WhatsApp tick, the manager's approval or the reason above the cashier cap, and paid / change / left, live
	function renderPay() {
		const m = document.getElementById("pp-pay");
		if (!m || !S.pay.open) return;
		const c = cart();
		const t = cartTotals(c);
		const P = S.pay;
		const modes = payModes();
		const used = new Set(P.rows.map((r) => r.mode));
		const hasGift = ((S.boot && S.boot.payment_modes) || []).some((x) => x.mode_of_payment === GIFT);
		const reasons = (((S.boot && S.boot.profile) || {}).discounts || {}).reasons || [];
		// the PIN box is drawn again empty: a PIN typed in it is asked for again, with a note (review item 2)
		const oldPin = m.querySelector("#pp-appr-pin");
		pinLost(P, !!(oldPin && oldPin.value));
		m.innerHTML = `<div class="pp-paytotal">الدفع <b>${fmt(t.payable)}</b></div>
<div class="pp-ways">${modes
			.map(
				(x) =>
					`<button class="pp-way ${used.has(x.mode_of_payment) ? "on" : ""}" data-mode="${esc(x.mode_of_payment)}" aria-pressed="${used.has(x.mode_of_payment)}">${esc(
						modeLabel(x)
					)}</button>`
			)
			.join("")}</div>
<div class="pp-payrows">${P.rows
			.map(
				(r, i) =>
					`<label class="pp-payrow"><span>${esc(modeLabel(r))}</span><input class="pp-pay-amt" data-mode="${esc(r.mode)}" data-type="${esc(r.type || "")}" data-i="${i}" inputmode="decimal" value="${esc(
						r.amount
					)}"><button class="pp-btn pp-fill" data-fill="${esc(r.mode)}">الباقي</button>${P.rows.length > 1 ? `<button class="pp-btn pp-pay-rm" data-i="${i}" title="شيل الطريقة دي">×</button>` : ""}</label>`
			)
			.join("")}</div>
<div class="pp-cashq"></div>
<div class="pp-payopts">${used.size < modes.length ? `<button class="pp-linkbtn" id="pp-pay-add">+ طريقة تانية</button>` : ""}<button class="pp-linkbtn" id="pp-redeem-btn" aria-expanded="${
			P.redeem
		}">كارت هدية أو نقاط</button><label class="pp-wa"><input type="checkbox" id="pp-pay-whatsapp" ${P.wa ? "checked" : ""}> إرسال الفاتورة على واتساب</label></div>
<div class="pp-redeem-box ${P.redeem ? "" : "pp-hidden"}" id="pp-redeem-box">${
			hasGift
				? `<div class="pp-payrow pp-redeem"><span>كارت هدية</span><input id="pp-gc-code" placeholder="كود الكارت" value="${esc(P.gcCode)}"><button class="pp-btn" id="pp-gc-check">رصيد</button><span id="pp-gc-balance"></span><input id="pp-gc-amt" inputmode="decimal" placeholder="المبلغ" value="${esc(
						P.gcAmt
				  )}"></div>`
				: ""
		}<div class="pp-payrow pp-redeem"><span>نقاط الولاء</span><input id="pp-loy-points" inputmode="numeric" placeholder="عدد النقاط" value="${esc(P.pts)}"><span id="pp-loy-available" class="pp-muted"></span></div></div>
<div id="pp-redeem-offline-note" class="pp-note-off pp-hidden">${esc(REDEEM_OFFLINE_NOTE)}</div>
${
	c.mgr
		? `<div class="pp-payrow pp-approval"><span>موافقة المدير</span><input id="pp-appr-user" placeholder="بريد المدير" autocomplete="off" value="${esc(
				P.apprUser
		  )}"><input id="pp-appr-pin" type="password" inputmode="numeric" autocomplete="off" placeholder="الرقم السري"><select id="pp-appr-reason"><option value="">سبب الخصم…</option>${reasons
				.map((r) => `<option value="${esc(r)}" ${r === P.apprReason ? "selected" : ""}>${esc(r)}</option>`)
				.join("")}</select></div>${P.apprAgain ? `<div class="pp-warnbox" id="pp-appr-again">${
					P.apprWhy === "disc" ? "الخصم اتغيّر: المدير يكتب الرقم السري تاني." : "الشاشة اتحدّثت: اكتب الرقم السري تاني."
				}</div>` : ""}`
		: ""
}
${
	aboveCashierCap(c, t) && !c.mgr
		? `<label class="pp-payrow pp-discreason"><span>سبب الخصم (أعلى من حد الكاشير ${fmt(cashierCap())}%)</span><textarea id="pp-disc-reason" rows="2" maxlength="500" placeholder="مثال: آخر قطعة وبها عيب بسيط">${esc(
				P.discReason
		  )}</textarea></label>`
		: ""
}
<div class="pp-paysum">
  <div><span>المدفوع</span><b id="pp-pay-paid">0</b></div>
  <div><span>الباقي للعميل (فكة)</span><b id="pp-pay-change" class="pp-change">0</b></div>
  <div><span>المتبقي (آجل)</span><b id="pp-pay-remaining">0</b></div>
  <div id="pp-pay-kind" class="pp-muted"></div>
  <div id="pp-credit-warn" class="pp-warnbox pp-hidden" data-over="0"></div>
</div>
<div id="pp-pay-error" class="pp-err pp-hidden"></div>`;
		renderPayRedeem();
	}
	// a chip or «+ طريقة تانية»: a new way fills itself with what is left (design 24 Dec); the box of a way already in use gets the focus
	function addWay(mode) {
		const P = S.pay;
		const m = document.getElementById("pp-pay");
		if (!mode) mode = (payModes().find((x) => !P.rows.some((r) => r.mode === x.mode_of_payment)) || {}).mode_of_payment;
		if (!mode) return;
		const i = P.rows.findIndex((r) => r.mode === mode);
		if (i < 0) {
			const x = payModes().find((y) => y.mode_of_payment === mode);
			if (!x) return;
			const swap = oneTapRows(P.rows, mode, x.type, dueAfterRedeem(payState()));
			if (swap) {
				P.rows = swap;
				renderPay();
				updatePay();
				return;
			}
			P.rows.forEach((r) => (r.amount = r.auto ? 0 : r.amount));
			const s0 = payState();
			const typed = r2(P.rows.filter((r) => !r.auto).reduce((a, r) => a + num(r.amount), 0));
			const row = { mode, type: x.type, amount: r2(Math.max(0, s0.total - typed - (s0.gcCode ? s0.gcAmt : 0) - s0.loyAmt)), auto: true };
			row.auto = false; // typed by the screen once: what is left now (s0.unpaid with the auto ways at 0); then the cashier's
			P.rows.push(row);
			renderPay();
		}
		const inp = m && m.querySelector(`.pp-pay-amt[data-mode="${CSS.escape(mode)}"]`);
		if (inp) inp.focus();
	}

	function buildPayload(s, offline) {
		const c = s.c;
		const pays = s.pays.filter((p) => p.amount > 0).map((p) => ({ mode_of_payment: p.mode_of_payment, amount: p.amount }));
		if (!pays.length) {
			const cm = cashModes()[0] || "Cash";
			pays.push({ mode_of_payment: cm, amount: 0 });
		}
		const p = {
			client_uuid: c.uuid,
			pos_profile: S.profile,
			offline: offline ? 1 : 0,
			items: c.lines.map((l) => {
				const x = { item_code: l.item_code, qty: l.qty, discount_percentage: l.discAmt ? 0 : l.disc || 0, note: l.note || "", price: l.price, sales_person: lineSp(c, l) };
				if (l.discAmt) x.discount_amount = l.discAmt;
				return x;
			}),
			sales_person: c.sp || null,
			discount_percentage: c.invAmt ? 0 : c.invDisc || 0,
			discount_amount: c.invAmt || 0,
			note: (c.note || "").trim(),
			payments: pays,
			redeem_loyalty_points: offline ? 0 : s.pts || 0,
			gift_card: !offline && s.gcCode && s.gcAmt > 0 ? { card_code: s.gcCode, amount: s.gcAmt } : null,
			send_whatsapp: document.getElementById("pp-pay-whatsapp").checked ? 1 : 0,
		};
		const dr = document.getElementById("pp-disc-reason");
		if (dr && dr.value.trim()) p.discount_reason = dr.value.trim();
		if (c.mgr && !offline) {
			// F37: the manager types his own PIN at the till; it is sent once with this sale and never kept on the device
			const au = document.getElementById("pp-appr-user"),
				ap = document.getElementById("pp-appr-pin"),
				ar = document.getElementById("pp-appr-reason");
			if (au && ap && au.value.trim() && ap.value) p.approval_pin = { user: au.value.trim(), pin: ap.value };
			if (ar && ar.value) p.discount_reason_code = ar.value;
		}
		if (c.customer) {
			if (c.customer.customer) p.customer = c.customer.customer;
			p.customer_name = c.customer.customer_name;
			if (c.customer.mobile) p.customer_phone = c.customer.mobile;
		}
		// the customer's address for the copy (optional; kept on the sale only)
		if ((c.address || "").trim()) p.customer_address = c.address.trim().slice(0, 300);
		if (offline) p.offline_created_at = nowStr();
		return p;
	}

	function localChecks(s, offline) {
		const c = s.c;
		const max = maxDisc();
		const t = s.t;
		const bad = c.lines.find((l) => (l.disc || 0) > max + 1e-9) || (c.invDisc || 0) > max + 1e-9;
		const eff = t.list ? ((t.list - t.grand) * 100) / t.list : 0;
		if (bad || eff > max + 0.01) return { code: "DISCOUNT_OVER_LIMIT", detail: `${fmt(eff)}% > ${fmt(max)}%` };
		if (!c.mgr) {
			// F37b (RF37 m1): the amount caps and the split lines too, BEFORE the payment: ask for the manager's approval first
			const chk = discountCheck(c.lines, { invDisc: c.invDisc, invAmt: c.invAmt }, myCaps());
			if (chk.over) return { code: "APPROVAL_NEEDED", detail: `الخصم الفعلي ${fmt(r2(chk.eff))}%: ${chk.reasons.join("; ")}` };
		}
		if (c.mgr) {
			// F37: approvals are online only (an offline sale above the cap goes to review on sync)
			if (offline) return { code: "APPROVAL_NEEDED", detail: "offline" };
			const au = document.getElementById("pp-appr-user"),
				ap = document.getElementById("pp-appr-pin"),
				ar = document.getElementById("pp-appr-reason");
			if (!au || !au.value.trim() || !ap || !ap.value || !ar || !ar.value) return { code: "APPROVAL_NEEDED" };
		} else if (aboveCashierCap(c, t)) {
			// the server judges the reason (D-029 #1); here only that one was written
			const dr = document.getElementById("pp-disc-reason");
			if (!dr || dr.value.trim().length < 10) return { code: "DISCOUNT_REASON_REQUIRED", detail: `${fmt(eff)}% > ${fmt(cashierCap())}%` };
		}
		if (s.pays.some((p) => p.amount < 0)) return { code: "BAD_PAYLOAD", detail: "negative amount" };
		if (s.tooHigh) return { code: "PAYMENT_TOO_HIGH", detail: `${fmt(s.change)} > ${fmt(s.cash)}` };
		if (s.gcCode && !(s.gcAmt > 0) && !offline) return { code: "BAD_PAYLOAD", detail: "مبلغ كارت الهدية" };
		if (c.customer && c.customer.mobile && !PHONE_RE.test(c.customer.mobile)) return { code: "BAD_PHONE", detail: c.customer.mobile };
		// F5: online every line needs a salesperson when the branch has any (offline the sale is never held back for it: the server logs it)
		if (!offline && salesPeople().length && c.lines.some((l) => !lineSp(c, l))) return { code: "SALESPERSON_REQUIRED" };
		if (offline) {
			// the server cannot answer now: apply its credit rules here (owner decision 28 Nov: offline credit allowed)
			if (s.unpaid > 0) {
				if (!S.boot.profile.allow_credit) return { code: "CREDIT_NOT_ALLOWED" };
				if (!c.customer || !c.customer.customer_name || !c.customer.mobile) return { code: "CREDIT_PHONE_REQUIRED" };
			}
		}
		return null;
	}

	let paying = false;
	async function doPay(m) {
		if (paying) return;
		const s = payState();
		const errBox = m.querySelector("#pp-pay-error");
		errBox.classList.add("pp-hidden");
		const offlineNow = !S.online;
		const pre = localChecks(s, offlineNow);
		if (pre) return boxError("pp-pay-error", pre);
		if (offlineNow && (s.pts || (s.gcCode && s.gcAmt))) return boxError("pp-pay-error", { code: s.pts ? "LOYALTY_OFFLINE" : "GIFT_CARD_OFFLINE" });
		paying = true;
		document.getElementById("pp-pay-confirm").disabled = true;
		try {
			if (!offlineNow) {
				try {
					const r = await pos("submit_invoice", { payload: JSON.stringify(buildPayload(s, false)) });
					return afterSale(s, r, null);
				} catch (e) {
					if (!e.network && e.code === "PROMO_PRICE_CHANGED") {
						// D-146: an offer started or ended since this screen read its prices: read them again and reprice the cart
						await repriceCarts().catch(() => {});
						return boxError("pp-pay-error", e);
					}
					if (!e.network) return boxError("pp-pay-error", e);
					if (s.pts || (s.gcCode && s.gcAmt)) return boxError("pp-pay-error", { code: s.pts ? "LOYALTY_OFFLINE" : "GIFT_CARD_OFFLINE", detail: e.detail });
					const again = localChecks(s, true);
					if (again) return boxError("pp-pay-error", again);
				}
			}
			const payload = buildPayload(s, true);
			const entry = {
				client_uuid: payload.client_uuid,
				status: "pending",
				created_at: nowStr(),
				attempts: 0,
				payload,
				meta: {
					total: s.total,
					unpaid: s.unpaid,
					change: s.change,
					customer: payload.customer || null,
					customer_name: payload.customer_name || "",
					customer_phone: payload.customer_phone || "",
				},
			};
			await DB.qPut(entry);
			S.queue = await DB.qAll();
			afterSale(s, null, entry);
		} finally {
			paying = false;
			const b = document.getElementById("pp-pay-confirm");
			if (b) b.disabled = false;
		}
	}

	// D-146: the server's prices are the offer prices on their days; after an offer changed, every open cart takes the prices read again
	async function repriceCarts() {
		await loadBootstrap(true);
		(S.carts || []).forEach((c) =>
			c.lines.forEach((l) => {
				const it = S.items.get(l.item_code);
				if (it) l.price = Number(it.price);
			})
		);
		if (S.root && S.boot) renderCart();
	}

	async function afterSale(s, res, entry) {
		const c = s.c;
		// local stock and customer cache follow the sale
		c.lines.forEach((l) => {
			const it = S.items.get(l.item_code);
			if (it) it.stock = Number(it.stock || 0) - l.qty;
		});
		if (res && res.customer && S.boot && res.customer !== S.boot.profile.default_customer) {
			const rec = S.customers.get(res.customer) || { customer: res.customer, loyalty_points: 0, outstanding: 0, credit_limit: 0 };
			rec.customer_name = res.customer_name || rec.customer_name;
			if (res.customer_phone) rec.mobile = res.customer_phone;
			rec.outstanding = r2(Number(rec.outstanding || 0) + Number(res.outstanding_amount || 0));
			rec.balance_as_of = nowStr();
			S.customers.set(res.customer, rec);
		}
		saveBoot();
		const receipt = rcFromSale(c, s, res, entry);
		S.lastSp = c.sp || null;
		// the sold tab is closed; the other (parked) tabs stay as they are
		S.carts = S.carts.filter((x) => x.id !== c.id);
		// review of 3361099 (5): an EMPTY tab with the last salesperson, never a parked customer's tab (a scan after closing the window lands there)
		newInvoice();
		S.sel = null;
		S.open = null;
		await saveCartsNow().catch(() => {});
		closePay();
		renderCart();
		renderSyncBadge();
		showDone(receipt);
	}
	function rcPayments(list) {
		return (list || [])
			.filter((p) => Number(p.amount))
			.map((p) => ({ mode_of_payment: p.mode_of_payment, label: modeLabel({ mode_of_payment: p.mode_of_payment, type: p.type || modeType(p.mode_of_payment) }), amount: p.amount }));
	}
	// the customer's copy of a sale. Online it is printed from the SAVED invoice the server answered with (its prices, each line's own discount, the
	// invoice discount's share, the rounding, every way paid); offline from the cart, with the same arithmetic (cartTotals) the server checks on sync.
	function rcFromSale(c, s, res, entry) {
		const t = s.t;
		let lines, sums, total, payments;
		if (res && res.items && res.items.length) {
			const same = res.items.length === c.lines.length;
			lines = res.items.map((i, n) => {
				const l = same ? c.lines[n] : null;
				return { title: titleOf(i.item_code), qty: i.qty, price: i.price_list_rate, unit: r2(i.price_list_rate - i.line_discount), sp: i.sales_person ? spName(i.sales_person) : "",
					discText: l ? discText(l) : "", note: l ? l.note || "" : "" };
			});
			total = Number(res.grand_total);
			sums = rcTotals(lines, res.net_grand_total != null ? res.net_grand_total : total, total);
			payments = rcPayments(res.payments);
		} else {
			lines = c.lines.map((l) => ({ title: titleOf(l.item_code), qty: l.qty, price: l.price, unit: lineUnit(l), sp: lineSp(c, l) ? spName(lineSp(c, l)) : "", discText: discText(l), note: l.note || "" }));
			total = res ? Number(res.grand_total || s.total) : s.total;
			sums = rcTotals(lines, t.grand, t.payable);
			payments = rcPayments(s.pays.concat(s.gcCode && s.gcAmt ? [{ mode_of_payment: GIFT, type: "General", amount: s.gcAmt }] : []));
		}
		if (s.loyAmt) payments.push({ mode_of_payment: "", label: "نقاط ولاء", amount: s.loyAmt });
		const cu = c.customer || {};
		return {
			kind: "sale",
			invoice: res ? res.invoice : null,
			uuid: c.uuid,
			status: res ? "created" : "queued",
			dup: !!(res && res.status === "duplicate"),
			date: nowStr(),
			number: res ? "فاتورة رقم " + res.invoice : "فاتورة غير مُرحّلة — رقم مؤقت " + c.uuid.slice(0, 8),
			shop: ((S.boot && S.boot.profile) || {}).name || "",
			cashier: S.user,
			customer: { name: (res && res.customer_name) || cu.customer_name || "", phone: (res && res.customer_phone) || cu.mobile || "", address: (res && res.customer_address) || (c.address || "").trim() },
			customer_name: (res && res.customer_name) || cu.customer_name || "",
			customer_phone: (res && res.customer_phone) || cu.mobile || "",
			lines,
			sums,
			invPct: c.invDisc || 0,
			total,
			payments,
			change: res ? Number(res.change_amount || 0) : s.change,
			unpaid: res ? Number(res.outstanding_amount || 0) : s.unpaid,
			note: c.note || "",
			whatsapp: res && res.whatsapp_message,
			legal: (S.boot && S.boot.legal) || {},
		};
	}

	const lastReceiptKey = () => `lastrc::${S.site}::${S.user}`;
	// the copy holds the customer's name, mobile and address: this tab only (sessionStorage), dropped when the shift closes (review item 4)
	const tabStore = () => {
		try {
			return window.sessionStorage || null;
		} catch (e) {
			return null;
		}
	};
	function keepReceipt(rc) {
		S.lastReceipt = rc;
		// full or blocked: the reprint button prints the copy kept in memory
		if (tabStore()) rcKeep(tabStore(), lastReceiptKey(), rc);
	}
	function forgetReceipt() {
		S.lastReceipt = null;
		rcDrop([tabStore(), window.localStorage], lastReceiptKey());
	}
	// a copy an older screen kept in localStorage (forever) is removed once
	function forgetLegacyReceipt() {
		rcDrop([window.localStorage], lastReceiptKey());
	}
	// the next invoice after a sale (the «فاتورة جديدة» button, or a scan while the sale's window is open): an empty tab, with the last
	// salesperson kept while the branch still lists him (D-145 item 4)
	function newInvoice() {
		if (document.getElementById("pp-done")) closeModal("pp-done");
		let c = S.carts.find((x) => !x.lines.length);
		if (!c) {
			c = newCart();
			S.carts.push(c);
		}
		S.activeId = c.id;
		if (!c.sp) c.sp = keepSp(S.lastSp, salesPeople(), !!(((S.boot && S.boot.profile) || {}).salesperson_required));
		saveCarts();
		renderCart();
		return c;
	}
	function showDone(rc) {
		keepReceipt(rc);
		const m = modal(
			"pp-done",
			rc.status === "created" ? "تم البيع" : "تم الحفظ بدون إنترنت",
			`<div class="pp-donebig">${
				rc.status === "created"
					? `فاتورة <b>${esc(rc.invoice)}</b>${rc.dup ? " (مسجلة من قبل)" : ""}`
					: `محفوظة على هذا الجهاز وستُرسل تلقائيًا عند عودة الإنترنت<br><small>رقم مؤقت ${esc(rc.uuid.slice(0, 8))}</small>`
			}</div>
${
	rc.status === "created"
		? ""
		: `<div class="pp-unsent-note" id="pp-done-offline-print">اطبع الإيصال وادّيه للعميل: البيعة دي لسه على الجهاز ده بس، والورقة هي نسختها لو الجهاز حصله حاجة.</div>`
}
<div class="pp-donegrid"><div>الإجمالي<b>${fmt(rc.total)}</b></div><div>الباقي للعميل<b id="pp-done-change">${fmt(rc.change)}</b></div><div>آجل<b>${fmt(rc.unpaid)}</b></div></div>
<div class="pp-actions">
  <button class="pp-btn pp-big" id="pp-done-print">طباعة</button>
  <button class="pp-btn pp-big" id="pp-done-share">إرسال صورة</button>
  <button class="pp-btn pp-big" id="pp-done-view" aria-expanded="false">عرض نسخة العميل</button>
  <button class="pp-btn pp-big" id="pp-done-whatsapp" ${rc.invoice && rc.customer_phone ? "" : "disabled"} title="${
				rc.invoice ? (rc.customer_phone ? "" : "لا يوجد موبايل") : "تُرسل بعد المزامنة إذا اخترت واتساب عند الدفع"
			}">واتساب</button>
  <button class="pp-btn pp-primary pp-big" id="pp-done-new">فاتورة جديدة</button>
</div>`,
			{ noClose: true }
		);
		m.dataset.status = rc.status;
		m.dataset.change = rc.change;
		m.dataset.uuid = rc.uuid;
		if (rc.invoice) m.dataset.invoice = rc.invoice;
		if (rc.dup) m.dataset.dup = "1";
		fillReceipt(rc);
		const body = m.querySelector(".pp-dlg-body");
		const view = document.createElement("div");
		view.className = "pp-rcprev pp-hidden";
		view.id = "pp-done-copy";
		view.innerHTML = receiptHtml(Object.assign({ legal: (S.boot && S.boot.legal) || {}, receipt: (S.boot && S.boot.receipt) || {} }, rc));
		body.appendChild(view);
		m.querySelector("#pp-done-view").addEventListener("click", (e) => {
			const open = view.classList.toggle("pp-hidden") === false;
			e.currentTarget.setAttribute("aria-expanded", open ? "true" : "false");
		});
		m.querySelector("#pp-done-print").addEventListener("click", () => printReceipt(rc));
		m.querySelector("#pp-done-share").addEventListener("click", () => shareReceipt(rc));
		m.querySelector("#pp-done-new").addEventListener("click", () => {
			newInvoice();
			document.getElementById("pp-search").blur();
		});
		const wa = m.querySelector("#pp-done-whatsapp");
		wa.addEventListener("click", async () => {
			try {
				const r = await pos("queue_whatsapp_invoice", { invoice: rc.invoice });
				wa.dataset.status = r.status;
				wa.textContent = r.created ? "تم تجهيز رسالة واتساب" : "رسالة واتساب مجهزة من قبل";
				toast("رسالة الواتساب في قائمة الانتظار (لا توجد خدمة إرسال متصلة بعد).");
			} catch (e) {
				showMsg(e.code, e.detail);
			}
		});
	}

	// ------------------------------------------------------------------ 80 mm receipt
	// what the paper copy takes from the settings (cached with the bootstrap, so offline too): the picture takes the same
	function paperRc(rc) {
		return Object.assign({ legal: (S.boot && S.boot.legal) || {}, shop: ((S.boot && S.boot.profile) || {}).name || "", receipt: (S.boot && S.boot.receipt) || {} }, rc);
	}
	function fillReceipt(rc) {
		const el = document.getElementById("pp-receipt");
		el.dataset.invoice = rc.invoice || "";
		el.dataset.uuid = rc.uuid || "";
		// the legal line from the settings (cached with the bootstrap, so offline too); an empty setting prints nothing
		const receipt = (S.boot && S.boot.receipt) || {};
		el.classList.toggle("rc-58", String(receipt.width) === "58");
		el.innerHTML = receiptHtml(paperRc(rc));
	}
	// the paper's width (the owner's setting, 80 or 58 mm): @page cannot follow a class, so its rule is written before printing
	function setPageSize() {
		let pg = document.getElementById("pp-page-size");
		if (!pg) {
			pg = document.createElement("style");
			pg.id = "pp-page-size";
			document.head.appendChild(pg);
		}
		pg.textContent = String(((S.boot && S.boot.receipt) || {}).width) === "58" ? "@media print { @page { size: 58mm auto; margin: 2mm; } }" : "";
	}
	function printReceipt(rc) {
		fillReceipt(rc);
		// the paper's width (the owner's setting, 80 or 58 mm): @page cannot follow a class, so its rule is written before printing
		setPageSize();
		// review of 3361099 (7): the logo is drawn before the paper prints (at most a second; offline a logo not kept by the browser is left out)
		const img = document.querySelector("#pp-receipt .rc-logo");
		const ready = img && !img.complete && img.decode ? Promise.race([img.decode().catch(() => {}), new Promise((r) => setTimeout(r, 1000))]) : Promise.resolve();
		return ready.then(() => {
			document.body.classList.add("pp-printing");
			try {
				window.print();
			} finally {
				setTimeout(() => document.body.classList.remove("pp-printing"), 500);
			}
		});
	}

	// the copy as a picture, drawn on the phone (no library, works offline): black on white, right to left
	function drawReceipt(rc) {
		const W = receiptPictureWidth(rc.receipt);
		const rows = receiptRows(rc);
		const pad = 16;
		const font = (size, bold) => `${bold ? "bold " : ""}${size}px Tahoma, Arial, sans-serif`;
		const cv = document.createElement("canvas");
		const ctx = cv.getContext("2d");
		const wrap = (text, size, bold, width) => {
			ctx.font = font(size, bold);
			const words = String(text).split(" ");
			const lines = [];
			let cur = "";
			const splitWord = (w) => {
				// a word wider than the line (a long code) is cut into pieces that fit
				const parts = [];
				let p = "";
				for (const ch of w) {
					if (ctx.measureText(p + ch).width > width && p) {
						parts.push(p);
						p = ch;
					} else p += ch;
				}
				if (p) parts.push(p);
				return parts;
			};
			[].concat(...words.map((w) => (ctx.measureText(w).width > width ? splitWord(w) : [w]))).forEach((w) => {
				const t = cur ? cur + " " + w : w;
				if (ctx.measureText(t).width > width && cur) {
					lines.push(cur);
					cur = w;
				} else cur = t;
			});
			if (cur) lines.push(cur);
			return lines;
		};
		// measure, then draw
		const plan = [];
		let h = pad;
		rows.forEach((r) => {
			if (r.kind === "line") {
				plan.push({ r, y: h });
				h += 14;
			} else if (r.kind === "barcode") {
				plan.push({ r, y: h });
				h += 110;
			} else if (r.kind === "pair") {
				const size = r.bold ? 26 : 22;
				ctx.font = font(size, r.bold);
				const bw = ctx.measureText(r.b).width;
				// the amount on the left of the name, or under it when both do not fit side by side (a narrow paper, a long amount)
				const under = bw > (W - 2 * pad) * 0.5;
				const right = wrap(r.a, size, r.bold, under ? W - 2 * pad : W - 2 * pad - bw - 16);
				plan.push({ r, y: h, right, size, under });
				h += (right.length + (under ? 1 : 0)) * (size + 8);
			} else {
				const lines = wrap(r.text, r.size, r.bold, W - 2 * pad);
				plan.push({ r, y: h, lines });
				h += lines.length * (r.size + 8);
			}
		});
		cv.width = W;
		cv.height = h + pad;
		ctx.fillStyle = "#fff";
		ctx.fillRect(0, 0, cv.width, cv.height);
		ctx.fillStyle = "#000";
		ctx.textBaseline = "top";
		ctx.direction = "rtl";
		plan.forEach((p) => {
			const r = p.r;
			if (r.kind === "line") {
				ctx.fillRect(pad, p.y + 6, W - 2 * pad, 2);
			} else if (r.kind === "barcode") {
				const c = code128(r.text);
				if (!c) return;
				const mods = c.widths.split("").reduce((a, n) => a + Number(n), 0);
				// bars of 2 dots or more with their quiet zones (10 modules a side), else the number alone (a 1-dot bar does not scan)
				const m = Math.floor((W - 2 * pad) / (mods + 20));
				if (m >= 2) {
					let x = Math.floor((W - mods * m) / 2);
					if (x < 10 * m) x = 10 * m;
					c.widths.split("").forEach((n, i) => {
						if (i % 2 === 0) ctx.fillRect(x, p.y + 4, Number(n) * m, 72);
						x += Number(n) * m;
					});
				}
				ctx.font = font(m >= 2 ? 18 : 26, m < 2);
				ctx.textAlign = "center";
				ctx.fillText(r.text, W / 2, p.y + 82);
			} else if (r.kind === "pair") {
				ctx.font = font(p.size, r.bold);
				ctx.textAlign = "right";
				p.right.forEach((t, i) => ctx.fillText(t, W - pad, p.y + i * (p.size + 8)));
				ctx.textAlign = "left";
				ctx.direction = "ltr";
				ctx.fillText(r.b, pad, p.under ? p.y + p.right.length * (p.size + 8) : p.y);
				ctx.direction = "rtl";
			} else {
				ctx.font = font(r.size, r.bold);
				ctx.textAlign = r.kind === "center" ? "center" : "right";
				p.lines.forEach((t, i) => ctx.fillText(t, r.kind === "center" ? W / 2 : W - pad, p.y + i * (r.size + 8)));
			}
		});
		return cv;
	}
	// the cashier sends the picture with the phone's own share sheet (WhatsApp to the customer, or the printer's app); nothing is sent by us
	async function shareReceipt(rc) {
		rc = paperRc(rc);
		const key = [rc.number, rc.invoice, rc.total, (rc.lines || []).length].join("|");
		const share = (file) => navigator.share({ files: [file], title: "فاتورة PARIS" });
		// iOS Safari wants share() straight in the tap: a second tap shares the picture already made, with nothing awaited before it
		if (S.sharePic && S.sharePic.key === key) {
			const file = S.sharePic.file;
			S.sharePic = null;
			try {
				await share(file);
			} catch (e) {
				if (!e || e.name !== "AbortError") toast("الإرسال ماتمش. اطبع الورقة بدلها.", "err");
			}
			return;
		}
		const cv = drawReceipt(rc);
		const blob = await new Promise((resolve) => cv.toBlob(resolve, "image/png"));
		cv.width = 0;
		cv.height = 0;                 // frees the canvas (iPhone memory)
		if (!blob) return toast("الصورة ماتعملتش. اطبع الورقة بدلها.", "err");
		const name = "paris-" + String(rc.number || rc.invoice || "receipt").replace(/[^A-Za-z0-9-]/g, "") + ".png";
		const file = new File([blob], name, { type: "image/png" });
		if (navigator.canShare && navigator.canShare({ files: [file] })) {
			try {
				await share(file);
			} catch (e) {
				if (e && e.name === "NotAllowedError") {
					S.sharePic = { key, file };
					toast("الصورة جاهزة: اضغط «إرسال صورة» تاني", "ok");
				} else if (!e || e.name !== "AbortError") toast("الإرسال ماتمش. جرب تاني.", "err");
			}
			return;
		}
		// a phone or computer that cannot share files: the picture is saved
		const a = document.createElement("a");
		a.href = URL.createObjectURL(blob);
		a.download = name;
		document.body.appendChild(a);
		a.click();
		setTimeout(() => {
			URL.revokeObjectURL(a.href);
			a.remove();
		}, 60000);
		toast("الصورة اتحفظت على الجهاز", "ok");
	}

	// ------------------------------------------------------------------ returns
	function needOnline() {
		if (S.online) return true;
		showMsg("OFFLINE_ONLY_ONLINE");
		return false;
	}
	function openReturn() {
		if (!needOnline()) return;
		const st = { uuid: null, inv: null };
		const m = modal(
			"pp-ret",
			"مرتجع",
			`<div class="pp-retfind"><input id="pp-ret-inv" placeholder="رقم الفاتورة"><button class="pp-btn pp-camsm" data-cam="1" type="button" title="امسح بالكاميرا" aria-label="امسح بالكاميرا"><svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true"><path fill="currentColor" d="M9 4 7.2 6H4a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-3.2L15 4H9zm3 4.5a4.5 4.5 0 1 1 0 9 4.5 4.5 0 0 1 0-9zm0 2a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5z"/></svg></button><input id="pp-ret-date" type="date"><input id="pp-ret-phone" placeholder="موبايل (اختياري)" inputmode="tel"><button class="pp-btn pp-primary" id="pp-ret-find">بحث</button></div>
<div class="pp-retfind"><input id="pp-ret-approval" placeholder="رقم موافقة المدير (فاتورة من فرع آخر)"><button class="pp-btn" id="pp-ret-load">تحميل بالموافقة</button></div>
<div id="pp-ret-list" class="pp-list"></div><div id="pp-ret-lines"></div>
<div id="pp-ret-error" class="pp-err pp-hidden"></div><div id="pp-ret-result"></div>
<div class="pp-actions"><button class="pp-btn" id="pp-ret-close" data-close="pp-ret">إغلاق</button></div>`,
			{ cls: "pp-wide" }
		);
		const err = m.querySelector("#pp-ret-error");
		m.querySelector("#pp-ret-find").addEventListener("click", async () => {
			err.classList.add("pp-hidden");
			m.querySelector("#pp-ret-lines").innerHTML = "";
			m.querySelector("#pp-ret-list").innerHTML = `<div class="pp-muted">جاري البحث...</div>`;
			const args = { pos_profile: S.profile };
			const inv = m.querySelector("#pp-ret-inv").value.trim();
			const date = m.querySelector("#pp-ret-date").value;
			const phone = normPhone(m.querySelector("#pp-ret-phone").value);
			if (inv) args.invoice = inv;
			if (date) args.date = date;
			if (phone) args.phone = phone;
			if (!inv && !date) args.date = todayStr();
			try {
				const r = await pos("find_invoice_for_return", args);
				showList(r.invoices || [], inv);
			} catch (e) {
				boxError("pp-ret-error", e);
			}
		});
		// D-025 #2: a sale of another branch is not found here; the cashier asks this branch's manager to approve the
		// return, then loads that one sale with the approval number.
		function showList(list, inv) {
			st.list = list;
			m.querySelector("#pp-ret-list").innerHTML = st.list.length
				? st.list
						.map(
							(x) =>
								`<button class="pp-ret-invoice" data-invoice="${esc(x.invoice)}"><b>${esc(x.invoice)}</b><span>${esc(x.posting_date)}</span><span>${esc(x.customer_name || "")} ${esc(
									x.customer_phone || ""
								)}</span><span>${fmt(x.grand_total)}</span>${x.approval ? `<span class="pp-muted">موافقة ${esc(x.approval)}</span>` : ""}</button>`
						)
						.join("")
				: `<div class="pp-muted">لا توجد فواتير في هذا الفرع</div>${
						inv
							? `<div class="pp-retreq"><input id="pp-ret-req-reason" placeholder="سبب المرتجع (فاتورة من فرع آخر)"><button class="pp-btn" id="pp-ret-request" data-invoice="${esc(
									inv
							  )}">طلب موافقة مدير الفرع</button></div>`
							: ""
				  }`;
		}
		async function requestApproval(invoice, refundMode, reason) {
			err.classList.add("pp-hidden");
			const args = { pos_profile: S.profile, original_invoice: invoice, reason: String(reason || "").trim() };
			if (refundMode) args.refund_mode = refundMode;
			try {
				const r = await pos("request_return_approval", args);
				const out = m.querySelector("#pp-ret-result");
				out.dataset.approval = r.approval;
				out.innerHTML = `<div class="pp-warnbox">طلب الموافقة ${esc(r.approval)} أُرسل لمدير الفرع. بعد الموافقة اكتب رقمها واضغط تحميل.</div>`;
				m.querySelector("#pp-ret-approval").value = r.approval;
			} catch (e) {
				boxError("pp-ret-error", e);
			}
		}
		m.addEventListener("click", (e) => {
			const b = e.target.closest("#pp-ret-request");
			if (b) requestApproval(b.dataset.invoice, null, (m.querySelector("#pp-ret-req-reason") || {}).value);
		});
		m.querySelector("#pp-ret-load").addEventListener("click", async () => {
			err.classList.add("pp-hidden");
			m.querySelector("#pp-ret-lines").innerHTML = "";
			const approval = m.querySelector("#pp-ret-approval").value.trim();
			if (!approval) return boxError("pp-ret-error", { code: "BAD_PAYLOAD", detail: "اكتب رقم الموافقة" });
			try {
				const r = await pos("find_invoice_for_return", { pos_profile: S.profile, approval });
				showList(r.invoices || [], null);
			} catch (e) {
				boxError("pp-ret-error", e);
			}
		});
		m.querySelector("#pp-ret-list").addEventListener("click", (e) => {
			const b = e.target.closest(".pp-ret-invoice");
			if (!b) return;
			const x = st.list.find((i) => i.invoice === b.dataset.invoice);
			st.inv = x;
			st.approval = x.approval || null;
			st.uuid = uuid4();
			m.querySelectorAll(".pp-ret-invoice").forEach((y) => y.classList.toggle("sel", y === b));
			const modes = cashModes();
			m.querySelector("#pp-ret-lines").innerHTML = `<table class="pp-rettable"><tr><th></th><th>الصنف</th><th>المباع</th><th>مرتجع سابقًا</th><th>يمكن إرجاعه</th><th>السعر</th><th>الكمية المرتجعة</th></tr>
${x.lines
	.map(
		(l) =>
			`<tr><td class="pp-lpic">${picture(l.image, l.item_code)}</td><td>${esc(l.item_code)}</td><td>${fmt(l.qty)}</td><td>${fmt(l.returned_qty)}</td><td>${fmt(l.returnable_qty)}</td><td>${fmt(
				l.rate
			)}</td><td><input class="pp-ret-qty" data-row="${esc(l.row)}" inputmode="numeric" value="0" ${l.returnable_qty > 0 ? "" : "disabled"}></td></tr>`
	)
	.join("")}</table>
<div class="pp-retopts"><label>رد المبلغ <select id="pp-ret-mode"><option value="">نفس طريقة الدفع الأصلية</option>${modes
				.map((x) => `<option value="${esc(x)}">${esc(modeLabel({ mode_of_payment: x, type: modeType(x) }))}</option>`)
				.join("")}</select></label><input id="pp-ret-note" placeholder="سبب الإرجاع / ملاحظة"><button class="pp-btn" id="pp-ret-mode-request">طلب موافقة لطريقة رد أخرى</button><button class="pp-btn pp-primary" id="pp-ret-submit">تأكيد المرتجع</button></div>
<div class="pp-muted">الرد يكون بنفس طريقة الدفع الأصلية. طريقة أخرى (مثل نقدي لفاتورة بطاقة) تحتاج موافقة مدير الفرع.</div>`;
			m.querySelector("#pp-ret-mode-request").addEventListener("click", () => {
				const mode = m.querySelector("#pp-ret-mode").value;
				if (!mode) return boxError("pp-ret-error", { code: "BAD_PAYLOAD", detail: "اختر طريقة الرد المطلوبة" });
				requestApproval(st.inv.invoice, mode, m.querySelector("#pp-ret-note").value);
			});
			m.querySelector("#pp-ret-submit").addEventListener("click", async () => {
				err.classList.add("pp-hidden");
				const lines = [...m.querySelectorAll(".pp-ret-qty")].map((i) => ({ row: i.dataset.row, qty: num(i.value) })).filter((l) => l.qty > 0);
				if (!lines.length) return boxError("pp-ret-error", { code: "BAD_PAYLOAD", detail: "اختر كمية لسطر واحد على الأقل" });
				try {
					const r = await pos("submit_return", {
						payload: JSON.stringify({
							client_uuid: st.uuid,
							pos_profile: S.profile,
							original_invoice: st.inv.invoice,
							lines,
							refund_mode: m.querySelector("#pp-ret-mode").value || undefined,
							approval: st.approval || m.querySelector("#pp-ret-approval").value.trim() || undefined,
							note: m.querySelector("#pp-ret-note").value.trim(),
						}),
					});
					const out = m.querySelector("#pp-ret-result");
					out.dataset.return = r.return_invoice;
					const refunds = (r.refunds && r.refunds.length ? r.refunds : r.refund ? [r.refund] : [])
						.map((x) => `${fmt(Math.abs(x.amount))} (${esc(x.mode)})`)
						.join(" + ");
					out.innerHTML = `<div class="pp-okbox">تم المرتجع <b>${esc(r.return_invoice)}</b> — رد ${refunds || "0"}${
						r.loyalty_points_back ? ` — نقاط ولاء رجعت: ${fmt(r.loyalty_points_back)}` : ""
					}</div><button class="pp-btn" id="pp-ret-print">طباعة نسخة العميل</button><button class="pp-btn" id="pp-ret-share">إرسال صورة</button>`;
					// the customer's copy of the return (the same paper, with the legal line)
					const rrc = {
						kind: "return",
						kindLabel: "مرتجع",
						invoice: r.return_invoice,
						uuid: st.uuid,
						number: `مرتجع رقم ${r.return_invoice} من فاتورة ${st.inv.invoice}`,
						date: nowStr(),
						cashier: S.user,
						customer: { name: st.inv.customer_name || "", phone: st.inv.customer_phone || "", address: st.inv.customer_address || "" },
						lines: st.inv.lines
							.map((l) => ({ l, b: lines.find((x) => x.row === l.row) }))
							.filter((x) => x.b)
							.map((x) => ({ title: titleOf(x.l.item_code), qty: x.b.qty, price: x.l.rate, unit: x.l.rate, back: true })),
						totalLabel: "المردود للعميل",
						total: r2((r.refunds && r.refunds.length ? r.refunds : r.refund ? [r.refund] : []).reduce((a, x) => a + Math.abs(Number(x.amount || 0)), 0)),
						payments: (r.refunds && r.refunds.length ? r.refunds : r.refund ? [r.refund] : []).map((x) => ({
							label: "رد " + modeLabel({ mode_of_payment: x.mode, type: modeType(x.mode) }),
							amount: Math.abs(Number(x.amount || 0)),
						})),
					};
					keepReceipt(rrc);
					out.querySelector("#pp-ret-print").addEventListener("click", () => printReceipt(rrc));
					out.querySelector("#pp-ret-share").addEventListener("click", () => shareReceipt(rrc));
					st.inv.lines.forEach((l) => {
						const back = lines.find((x) => x.row === l.row);
						const it = back && S.items.get(l.item_code);
						if (it) it.stock = Number(it.stock || 0) + back.qty;
					});
					saveBoot();
					st.uuid = uuid4();
				} catch (e) {
					boxError("pp-ret-error", e);
				}
			});
		});
	}

	// ------------------------------------------------------------------ exchange (EXCH-1, D-130 / D-131)
	// The new pieces are the current cart (scanned as usual, the same discounts and caps). The old pieces come from ONE original invoice.
	// Online the server checks at once; offline the exchange is queued (equal-or-higher only, no money out) and checked at sync.
	function exchInfo() {
		return (S.boot && S.boot.profile && S.boot.profile.exchange) || { window_days: 14, offline_limit: 5 };
	}
	function offlineExchangesThisShift() {
		const sh = S.boot && S.boot.open_shift;
		const since = sh ? String(sh.period_start_date).slice(0, 19) : todayStr();
		return S.queue.filter((e) => e.kind === "exchange" && String(e.created_at) >= since && e.status !== "refused").length;
	}
	function exchangePayload(st, offline) {
		const c = cart();
		const p = {
			kind: "exchange",
			client_uuid: st.uuid,
			pos_profile: S.profile,
			original_invoice: st.invoice,
			return_lines: st.back.filter((b) => b.qty > 0).map((b) => (b.row ? { row: b.row, qty: b.qty } : { item_code: b.item_code, qty: b.qty })),
			items: c.lines.map((l) => {
				const x = { item_code: l.item_code, qty: l.qty, discount_percentage: l.discAmt ? 0 : l.disc || 0, note: l.note || "", sales_person: lineSp(c, l) };
				if (l.discAmt) x.discount_amount = l.discAmt;
				return x;
			}),
			sales_person: c.sp || null,
			discount_percentage: c.invAmt ? 0 : c.invDisc || 0,
			discount_amount: c.invAmt || 0,
			payments: st.payIn > 0 ? [{ mode_of_payment: st.payMode, amount: st.payIn }] : [],
			note: (st.note || "").trim(),
		};
		if (c.customer) {
			if (c.customer.customer) p.customer = c.customer.customer;
			p.customer_name = c.customer.customer_name;
			if (c.customer.mobile) p.customer_phone = c.customer.mobile;
		}
		if (st.phone) p.customer_phone = st.phone;
		if (st.name) p.customer_name = st.name;
		if (!offline) {
			// D-131 (online only): a cheaper new piece leaves store credit (default) or cash under the return rules
			if (st.settle) p.settle = st.settle;
			if (st.approval) p.approval = st.approval;
		} else {
			p.offline = 1;
			p.offline_created_at = nowStr();
		}
		return p;
	}
	function openExchange() {
		const c = cart();
		if (!c.lines.length) return showMsg("EXCHANGE_CART_FIRST");
		if (S.online && !shiftOk()) {
			showMsg("NO_OPEN_SHIFT");
			return openShiftDialog();
		}
		const st = { uuid: uuid4(), invoice: "", back: [], lines: null, settle: "store_credit", payIn: 0, payMode: cashModes()[0] || "Cash", approval: "" };
		const modes = ((S.boot && S.boot.payment_modes) || []).map((x) => x.mode_of_payment).filter((x) => x !== "Gift Card");
		const m = modal(
			"pp-exch",
			"استبدال",
			`<div class="pp-muted">القطع الجديدة هي الفاتورة الحالية (${fmt(cartTotals(c).payable)}). اكتب أو امسح رقم الفاتورة الأصلية ثم اختر القطع اللي راجعة.</div>
<div class="pp-retfind"><input id="pp-ex-inv" placeholder="رقم الفاتورة الأصلية"><button class="pp-btn pp-camsm" data-cam="1" type="button" title="امسح بالكاميرا" aria-label="امسح بالكاميرا"><svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true"><path fill="currentColor" d="M9 4 7.2 6H4a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-3.2L15 4H9zm3 4.5a4.5 4.5 0 1 1 0 9 4.5 4.5 0 0 1 0-9zm0 2a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5z"/></svg></button><button class="pp-btn pp-primary" id="pp-ex-load">تحميل</button></div>
<div id="pp-ex-lines"></div>
<div id="pp-ex-off" class="pp-hidden"><div class="pp-warnbox">بدون إنترنت: امسح كود كل قطعة راجعة. القطع الجديدة لازم تكون بنفس السعر أو أغلى، والفرق يتدفع. لا يُصرف أي مبلغ من الدرج.</div>
<div class="pp-retfind"><input id="pp-ex-code" placeholder="كود القطعة الراجعة"><button class="pp-btn pp-camsm" data-cam="1" type="button" title="امسح بالكاميرا" aria-label="امسح بالكاميرا"><svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true"><path fill="currentColor" d="M9 4 7.2 6H4a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-3.2L15 4H9zm3 4.5a4.5 4.5 0 1 1 0 9 4.5 4.5 0 0 1 0-9zm0 2a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5z"/></svg></button><input id="pp-ex-qty" inputmode="numeric" value="1"><button class="pp-btn" id="pp-ex-add">إضافة</button></div><div id="pp-ex-offlist"></div></div>
<div id="pp-ex-sum"></div>
<div id="pp-ex-error" class="pp-err pp-hidden"></div><div id="pp-ex-result"></div>
<div class="pp-actions"><button class="pp-btn" data-close="pp-exch">إغلاق</button><button class="pp-btn pp-primary" id="pp-ex-confirm" disabled>تأكيد الاستبدال</button></div>`,
			{ cls: "pp-wide" }
		);
		const err = m.querySelector("#pp-ex-error");
		const newTotal = () => cartTotals(cart()).payable;
		const backValue = () => r2(st.back.reduce((a, b) => a + b.qty * b.piece, 0));
		function renderSum() {
			const n = newTotal(),
				r = backValue(),
				d = r2(n - r);
			st.payIn = d > 0 ? d : 0;
			let html = `<div class="pp-exsum"><span>قيمة القطع الراجعة: <b>${fmt(r)}</b></span> <span>القطع الجديدة: <b>${fmt(n)}</b></span> `;
			if (!st.back.some((b) => b.qty > 0)) html += `</div>`;
			else if (d >= 0)
				html += `<span>الفرق المطلوب: <b id="pp-ex-diff">${fmt(d)}</b></span></div>${
					d > 0 ? `<label>الدفع <select id="pp-ex-mode">${modes
							.map((x) => `<option value="${esc(x)}" ${x === st.payMode ? "selected" : ""}>${esc(modeLabel({ mode_of_payment: x, type: modeType(x) }))}</option>`)
							.join("")}</select></label>` : ""
				}`;
			else if (!S.online) html += `</div><div class="pp-err">${esc(arMsg("EXCHANGE_LOWER_OFFLINE"))}</div>`;
			else
				html += `<span>الباقي للعميل: <b id="pp-ex-diff">${fmt(-d)}</b></span></div>
<div class="pp-exsettle"><label><input type="radio" name="pp-ex-settle" value="store_credit" ${st.settle === "store_credit" ? "checked" : ""}> رصيد في المحل على رقم موبايل العميل</label>
<label><input type="radio" name="pp-ex-settle" value="cash" ${st.settle === "cash" ? "checked" : ""}> نقدي (بنفس قواعد المرتجع)</label></div>
<div class="pp-retfind"><input id="pp-ex-phone" inputmode="tel" placeholder="موبايل العميل (للرصيد)" value="${esc(st.phone || (cart().customer && cart().customer.mobile) || "")}"><input id="pp-ex-name" placeholder="اسم العميل" value="${esc(st.name || (cart().customer && cart().customer.customer_name) || "")}"></div>
<div class="pp-retfind"><input id="pp-ex-approval" placeholder="رقم موافقة المدير (نقدي فوق الحد)" value="${esc(st.approval)}"><input id="pp-ex-reason" placeholder="سبب طلب الموافقة"><button class="pp-btn" id="pp-ex-askappr">طلب موافقة المدير</button></div>`;
			m.querySelector("#pp-ex-sum").innerHTML = html;
			m.querySelector("#pp-ex-confirm").disabled = !st.back.some((b) => b.qty > 0) || (d < 0 && !S.online);
		}
		function readSum() {
			const md = m.querySelector("#pp-ex-mode");
			if (md) st.payMode = md.value;
			const sel = m.querySelector('input[name="pp-ex-settle"]:checked');
			if (sel) st.settle = sel.value;
			const ph = m.querySelector("#pp-ex-phone");
			if (ph) st.phone = normPhone(ph.value);
			const nm = m.querySelector("#pp-ex-name");
			if (nm) st.name = nm.value.trim();
			const ap = m.querySelector("#pp-ex-approval");
			if (ap) st.approval = ap.value.trim();
		}
		m.addEventListener("change", (e) => {
			if (e.target.name === "pp-ex-settle" || e.target.id === "pp-ex-mode") {
				readSum();
				renderSum();
			}
		});
		m.addEventListener("input", (e) => {
			const q = e.target.closest(".pp-ex-qty");
			if (!q) return;
			const b = st.back[Number(q.dataset.i)];
			b.qty = Math.max(0, Math.min(num(q.value), b.max));
			renderSum();
		});
		m.addEventListener("click", async (e) => {
			if (!e.target.closest("#pp-ex-askappr")) return;
			readSum();
			err.classList.add("pp-hidden");
			try {
				const r = await pos("request_exchange_cash_approval", {
					pos_profile: S.profile,
					original_invoice: st.invoice,
					lines: JSON.stringify(st.back.filter((b) => b.qty > 0).map((b) => ({ row: b.row, qty: b.qty }))),
					cash_amount: r2(backValue() - newTotal()),
					reason: (m.querySelector("#pp-ex-reason") || {}).value || "",
				});
				st.approval = r.approval;
				m.querySelector("#pp-ex-approval").value = r.approval;
				m.querySelector("#pp-ex-result").innerHTML = `<div class="pp-warnbox">طلب الموافقة ${esc(r.approval)} اتبعت لمدير الفرع. بعد الموافقة اضغط تأكيد.</div>`;
			} catch (x) {
				boxError("pp-ex-error", x);
			}
		});
		m.querySelector("#pp-ex-load").addEventListener("click", async () => {
			err.classList.add("pp-hidden");
			st.invoice = m.querySelector("#pp-ex-inv").value.trim();
			st.back = [];
			if (!st.invoice) return boxError("pp-ex-error", { code: "BAD_PAYLOAD", detail: "اكتب رقم الفاتورة" });
			if (!S.online) {
				m.querySelector("#pp-ex-off").classList.remove("pp-hidden");
				m.querySelector("#pp-ex-lines").innerHTML = "";
				return renderSum();
			}
			try {
				const r = await pos("exchange_lookup", { pos_profile: S.profile, invoice: st.invoice });
				if (!r.within_window) return boxError("pp-ex-error", { code: "EXCHANGE_WINDOW" });
				st.back = r.lines.map((l) => ({ row: l.row, item_code: l.item_code, piece: l.piece, max: l.returnable_qty, qty: 0 }));
				m.querySelector("#pp-ex-lines").innerHTML = `<table class="pp-rettable"><tr><th>الصنف</th><th>المباع</th><th>يمكن استبداله</th><th>المدفوع للقطعة</th><th>الكمية الراجعة</th></tr>${r.lines
					.map(
						(l, i) =>
							`<tr><td>${esc(l.item_code)}</td><td>${fmt(l.qty)}</td><td>${fmt(l.returnable_qty)}</td><td>${fmt(l.piece)}</td><td><input class="pp-ex-qty" data-i="${i}" inputmode="numeric" value="0" ${
								l.returnable_qty > 0 ? "" : "disabled"
							}></td></tr>`
					)
					.join("")}</table>`;
				renderSum();
			} catch (x) {
				if (x.network) {
					setOnline(false);
					m.querySelector("#pp-ex-off").classList.remove("pp-hidden");
					return renderSum();
				}
				boxError("pp-ex-error", x);
			}
		});
		m.querySelector("#pp-ex-add").addEventListener("click", () => {
			// offline the paid price is not known here: the cached list price is the safe estimate (a paid price is never above it)
			const code = m.querySelector("#pp-ex-code").value.trim();
			const it = S.items.get(code) || [...S.items.values()].find((x) => (x.barcodes || []).includes(code));
			if (!it) return boxError("pp-ex-error", { code: "ITEM_NOT_FOUND" });
			const q = Math.max(1, num(m.querySelector("#pp-ex-qty").value));
			st.back.push({ row: null, item_code: it.item_code, piece: Number(it.price || 0), max: q, qty: q });
			m.querySelector("#pp-ex-offlist").innerHTML = st.back.map((b) => `<div>${esc(b.item_code)} × ${fmt(b.qty)}</div>`).join("");
			m.querySelector("#pp-ex-code").value = "";
			renderSum();
		});
		m.querySelector("#pp-ex-confirm").addEventListener("click", async () => {
			readSum();
			err.classList.add("pp-hidden");
			const btn = m.querySelector("#pp-ex-confirm");
			btn.disabled = true;
			try {
				if (S.online) {
					try {
						const r = await pos("submit_exchange", { payload: JSON.stringify(exchangePayload(st, false)) });
						return afterExchange(m, st, r, null);
					} catch (x) {
						if (!x.network) return boxError("pp-ex-error", x);
						setOnline(false);
					}
				}
				if (r2(newTotal() - backValue()) < 0) return boxError("pp-ex-error", { code: "EXCHANGE_LOWER_OFFLINE" });
				if (offlineExchangesThisShift() >= Number(exchInfo().offline_limit || 5)) return boxError("pp-ex-error", { code: "EXCHANGE_OFFLINE_LIMIT" });
				const payload = exchangePayload(st, true);
				const entry = {
					client_uuid: payload.client_uuid,
					kind: "exchange",
					status: "pending",
					created_at: nowStr(),
					attempts: 0,
					payload,
					meta: { total: newTotal(), unpaid: 0, change: 0, customer: payload.customer || null, customer_name: "استبدال " + st.invoice, customer_phone: payload.customer_phone || "" },
				};
				await DB.qPut(entry);
				S.queue = await DB.qAll();
				afterExchange(m, st, null, entry);
			} finally {
				btn.disabled = false;
			}
		});
		renderSum();
	}
	async function afterExchange(m, st, res, entry) {
		const c = cart();
		// the customer's copy of the exchange: the new pieces, the pieces back, the difference (before the cart is closed)
		const t0 = cartTotals(c);
		const xrc = {
			kind: "exchange",
			kindLabel: "استبدال",
			invoice: res ? res.sale_invoice : null,
			uuid: st.uuid,
			number: res ? `استبدال: فاتورة ${res.sale_invoice} ومرتجع ${res.return_invoice} من فاتورة ${st.invoice}` : `استبدال محفوظ بدون إنترنت من فاتورة ${st.invoice}`,
			date: nowStr(),
			cashier: S.user,
			customer: { name: (c.customer && c.customer.customer_name) || st.name || "", phone: (c.customer && c.customer.mobile) || st.phone || "" },
			lines: c.lines
				.map((l) => ({ title: titleOf(l.item_code), qty: l.qty, price: l.price, unit: lineUnit(l), sp: lineSp(c, l) ? spName(lineSp(c, l)) : "", discText: discText(l) }))
				.concat(st.back.filter((b) => b.qty > 0).map((b) => ({ title: titleOf(b.item_code), qty: b.qty, price: b.piece, unit: b.piece, back: true }))),
			sums: { list: t0.list, lineDisc: t0.lineDisc, invDisc: t0.discAmt, rounding: t0.rounding },
			totalLabel: "القطع الجديدة",
			total: t0.payable,
			extra: [["قيمة القطع الراجعة", r2(st.back.reduce((a, b) => a + b.qty * b.piece, 0))]],
			payments: res
				? [
						...(res.paid_in > 0 ? [{ label: "الفرق المدفوع " + modeLabel({ mode_of_payment: st.payMode, type: modeType(st.payMode) }), amount: res.paid_in }] : []),
						...(res.cash_back > 0 ? [{ label: "رُد نقدي", amount: res.cash_back }] : []),
						...(res.store_credit_card ? [{ label: "رصيد العميل في المحل", amount: res.store_credit_balance }] : []),
				  ]
				: st.payIn > 0
				? [{ label: "الفرق " + modeLabel({ mode_of_payment: st.payMode, type: modeType(st.payMode) }), amount: st.payIn }]
				: [],
		};
		c.lines.forEach((l) => {
			const it = S.items.get(l.item_code);
			if (it) it.stock = Number(it.stock || 0) - l.qty;
		});
		st.back.forEach((b) => {
			const it = S.items.get(b.item_code);
			if (it && b.qty > 0) it.stock = Number(it.stock || 0) + b.qty;
		});
		saveBoot();
		S.carts = S.carts.filter((x) => x.id !== c.id);
		// review of 3361099 (5): an EMPTY tab with the last salesperson, never a parked customer's tab (a scan after closing the window lands there)
		newInvoice();
		S.sel = null;
		await saveCartsNow().catch(() => {});
		renderCart();
		renderSyncBadge();
		const out = m.querySelector("#pp-ex-result");
		m.querySelector("#pp-ex-confirm").classList.add("pp-hidden");
		if (!res) {
			out.innerHTML = `<div class="pp-warnbox">تم حفظ الاستبدال بدون إنترنت. سيتم التحقق منه عند المزامنة؛ لو فيه مشكلة يظهر لمدير الفرع للمراجعة.</div>`;
			return;
		}
		out.dataset.sale = res.sale_invoice;
		out.dataset.return = res.return_invoice;
		keepReceipt(xrc);
		out.innerHTML = `<div class="pp-okbox">تم الاستبدال: مرتجع <b>${esc(res.return_invoice)}</b> + فاتورة <b>${esc(res.sale_invoice)}</b>${
			res.paid_in > 0 ? ` — الفرق المدفوع ${fmt(res.paid_in)}` : ""
		}${res.cash_back > 0 ? ` — رُد نقدي ${fmt(res.cash_back)}` : ""}${
			res.store_credit_card ? ` — رصيد العميل في المحل: <b>${fmt(res.store_credit_balance)}</b> (كود ${esc(res.store_credit_card)})` : ""
		}</div><button class="pp-btn" id="pp-ex-print">طباعة نسخة العميل</button><button class="pp-btn" id="pp-ex-share">إرسال صورة</button>`;
		out.querySelector("#pp-ex-print").addEventListener("click", () => printReceipt(xrc));
		out.querySelector("#pp-ex-share").addEventListener("click", () => shareReceipt(xrc));
	}

	// ------------------------------------------------------------------ cash in / out (reasons are a fixed list, owner decision 3)
	async function loadReasons() {
		const filters = encodeURIComponent(JSON.stringify({ enabled: 1, company: S.boot.profile.company }));
		const fields = encodeURIComponent(JSON.stringify(["name", "reason_name", "direction"]));
		return (
			(await call(`frappe.client.get_list?doctype=PARIS%20Cash%20Move%20Reason&fields=${fields}&filters=${filters}&limit_page_length=100`, {}, { get: true })) || []
		);
	}
	async function openCash() {
		if (!needOnline()) return;
		let reasons = [];
		try {
			reasons = await loadReasons();
		} catch (e) {
			return showMsg(e.code, e.detail);
		}
		let cu = uuid4();
		const cap = Number(S.boot.profile.cash_move_cap || 0);
		const m = modal(
			"pp-cashm",
			"إدخال / إخراج نقدية",
			`<div class="pp-dir"><label><input type="radio" name="pp-dir" value="in"> إدخال للدرج</label><label><input type="radio" name="pp-dir" value="out" checked> إخراج من الدرج</label></div>
<input id="pp-cash-amt" inputmode="decimal" placeholder="المبلغ">
<label>السبب (إلزامي) <select id="pp-cash-reason"></select></label>
<textarea id="pp-cash-note" rows="2" placeholder="ملاحظة (اختياري)"></textarea>
${cap ? `<div class="pp-muted">أكبر من ${fmt(cap)} يحتاج موافقة المدير قبل أن يُسجل.</div>` : ""}
${S.boot.profile.cash_out_shift_limit ? `<div class="pp-muted">وإجمالي الإخراج في الوردية فوق ${fmt(S.boot.profile.cash_out_shift_limit)} يحتاج موافقة المدير.</div>` : ""}
<div id="pp-cash-error" class="pp-err pp-hidden"></div><div id="pp-cash-result"></div>
<div class="pp-actions"><button class="pp-btn" id="pp-cash-close" data-close="pp-cashm">إغلاق</button><button class="pp-btn pp-primary" id="pp-cash-submit">تسجيل</button></div>`
		);
		const fill = () => {
			const dir = (m.querySelector("input[name=pp-dir]:checked") || {}).value;
			const sel = m.querySelector("#pp-cash-reason");
			const ok = reasons.filter((r) => !r.direction || r.direction === "Both" || r.direction.toLowerCase() === dir);
			sel.innerHTML = `<option value="">— اختر السبب —</option>` + ok.map((r) => `<option value="${esc(r.name)}">${esc(r.reason_name || r.name)}</option>`).join("");
		};
		fill();
		m.querySelectorAll("input[name=pp-dir]").forEach((r) => r.addEventListener("change", fill));
		m.querySelector("#pp-cash-submit").addEventListener("click", async () => {
			m.querySelector("#pp-cash-error").classList.add("pp-hidden");
			const dir = (m.querySelector("input[name=pp-dir]:checked") || {}).value;
			const amount = num(m.querySelector("#pp-cash-amt").value);
			if (!(amount > 0)) return boxError("pp-cash-error", { code: "BAD_PAYLOAD", detail: "المبلغ يجب أن يكون أكبر من صفر" });
			try {
				const r = await pos("cash_move", {
					pos_profile: S.profile,
					direction: dir,
					amount,
					reason: m.querySelector("#pp-cash-reason").value,
					note: m.querySelector("#pp-cash-note").value.trim(),
					client_uuid: cu,
				});
				m.dataset.done = r.cash_move;
				m.dataset.status = r.status;
				m.querySelector("#pp-cash-result").innerHTML =
					r.status === "pending_approval"
						? r.why === "shift_limit"
							? `<div class="pp-warnbox">إجمالي المسحوب من الدرج في هذه الوردية سيتجاوز الحد (${fmt(r.shift_limit)}): الحركة ${esc(
									r.cash_move
							  )} تنتظر موافقة المدير ولم تُسجل بعد.</div>`
							: `<div class="pp-warnbox">${fmt(amount)} أكبر من الحد (${fmt(r.cap || cap)}): الحركة ${esc(r.cash_move)} تنتظر موافقة المدير ولم تُسجل بعد.</div>`
						: `<div class="pp-okbox">تم تسجيل ${dir === "in" ? "إدخال" : "إخراج"} ${fmt(amount)} — ${esc(r.cash_move)}</div>`;
				cu = uuid4();
			} catch (e) {
				boxError("pp-cash-error", e);
			}
		});
	}

	// ------------------------------------------------------------------ shift
	function openShiftDialog() {
		if (document.getElementById("pp-shift-open")) return;
		const sh = S.boot && S.boot.open_shift;
		const other = sh && !shiftOk();
		// D-145 (1): the cashier's OWN shift from an earlier day is closed here, from the screen (the server logs it as closed late)
		const oldDay = sh ? String(sh.period_start_date).slice(0, 10) : "";
		const today = S.boot && S.boot.server_time ? String(S.boot.server_time).slice(0, 10) : todayStr();      // review: the server's day, not the phone's
		const mineOld = !!(other && sh.user === S.user && oldDay < today);
		const m = modal(
			"pp-shift-open",
			"فتح وردية",
			`${mineOld ? `<div class="pp-warnbox" id="pp-old-shift">${esc(arMsg("SHIFT_OLD_MINE", { day: oldDay }))}</div>
<div class="pp-actions"><button class="pp-btn pp-primary pp-big" id="pp-close-old-btn">اقفل وردية يوم ${esc(oldDay)}</button></div>` : ""}
${other && !mineOld ? `<div class="pp-warnbox">${esc(arMsg("SHIFT_OPEN_ELSEWHERE"))} (${esc(sh.name)} — ${esc(sh.user)} — ${esc(String(sh.period_start_date).slice(0, 16))})</div>` : ""}
<label>النقدية في الدرج عند البداية <input id="pp-open-cash" inputmode="decimal" value="0"></label>
<div id="pp-open-error" class="pp-err pp-hidden"></div>
<div class="pp-actions"><button class="pp-btn pp-primary pp-big" id="pp-open-btn" ${other ? "disabled" : ""}>فتح الوردية</button></div>`,
			{ noClose: true, leave: true }
		);
		const closeOld = m.querySelector("#pp-close-old-btn");
		if (closeOld)
			closeOld.addEventListener("click", () => {
				closeModal("pp-shift-open");
				openClose();
			});
		m.querySelector("#pp-open-btn").addEventListener("click", async () => {
			if (!S.online) return boxError("pp-open-error", { code: "OFFLINE_ONLY_ONLINE" });
			const cash = num(m.querySelector("#pp-open-cash").value);
			if (cash < 0) return boxError("pp-open-error", { code: "BAD_PAYLOAD", detail: "المبلغ لا يكون سالبًا" });
			const cm = cashModes()[0];
			try {
				const opening = {};
				(S.boot.payment_modes || []).forEach((x) => (opening[x.mode_of_payment] = x.mode_of_payment === cm ? cash : 0));
				const r = await pos("open_shift", { pos_profile: S.profile, opening_cash: JSON.stringify(opening) });
				S.boot.open_shift = { name: r.name, period_start_date: r.period_start_date, user: r.user || S.user };
				saveBoot();
				closeModal("pp-shift-open");
				renderHeader();
				toast("تم فتح الوردية " + r.name);
			} catch (e) {
				boxError("pp-open-error", e);
			}
		});
	}
	function shiftOk() {
		const sh = S.boot && S.boot.open_shift;
		return !!(sh && sh.user === S.user && String(sh.period_start_date).slice(0, 10) === todayStr());
	}
	async function openClose() {
		if (!needOnline()) return;
		const pend = S.queue.filter((e) => e.status === "pending").length;
		let sum;
		try {
			sum = await pos("close_shift", { pos_profile: S.profile, preview: 1 });
		} catch (e) {
			return showMsg(e.code, e.detail);
		}
		const types = {};
		(S.boot.payment_modes || []).forEach((x) => (types[x.mode_of_payment] = x.type));
		const idOf = (x) => x.replace(/[^A-Za-z0-9_-]/g, "_");
		const waiting = sum.pending_approval || [];
		// D-025 #6 blind count: a cashier's preview carries no expected amount (sum.blind = 1); he types what he counted,
		// and only the answer of the closing shows the expected amount and the difference. A manager sees both before.
		const blind = !!sum.blind;
		const exp = {};
		(sum.modes || []).forEach((x) => (exp[x.mode_of_payment] = x.expected_amount));
		const head = blind
			? `<tr><th>طريقة الدفع</th><th>بداية الوردية</th><th>المعدود</th></tr>`
			: `<tr><th>طريقة الدفع</th><th>بداية الوردية</th><th>المبيعات</th><th>حركات الدرج</th><th>المتوقع</th><th>المعدود</th></tr>`;
		const m = modal(
			"pp-close",
			"إغلاق الوردية " + sum.shift,
			`${pend ? `<div class="pp-warnbox">${esc(arMsg("SYNC_FIRST"))} (${pend})</div>` : ""}
${waiting.length ? `<div class="pp-warnbox">${esc(arMsg("APPROVAL_PENDING"))} (${waiting.map(esc).join("، ")})</div>` : ""}
${blind ? `<div class="pp-muted" id="pp-close-blind">عُدّ النقدية في الدرج واكتب المبلغ. المتوقع والفرق يظهران بعد الإغلاق.</div>` : ""}
<table class="pp-closetable">${head}
${(sum.modes || [])
	.map((x) => {
		const cash = types[x.mode_of_payment] === "Cash";
		const count = cash
			? `<input class="pp-close-count" data-mode="${esc(x.mode_of_payment)}" inputmode="decimal" placeholder="المبلغ المعدود">`
			: blind
			? `<span class="pp-muted">يُحسب من الفواتير</span>`
			: `<span class="pp-muted">${fmt(x.expected_amount)}</span>`;
		const ml = esc(modeLabel({ mode_of_payment: x.mode_of_payment, type: types[x.mode_of_payment] }));
		if (blind) return `<tr><td>${ml}</td><td>${fmt(x.opening_amount)}</td><td>${count}</td></tr>`;
		return `<tr><td>${ml}</td><td>${fmt(x.opening_amount)}</td><td>${fmt(x.invoice_payments)}</td><td>${fmt(x.drawer_moves)}</td><td><b id="pp-close-expected-${idOf(
			x.mode_of_payment
		)}" data-value="${r2(x.expected_amount)}">${fmt(x.expected_amount)}</b></td><td>${count}</td></tr>`;
	})
	.join("")}</table>
<div id="pp-close-diff" class="pp-muted"></div>
<div id="pp-close-error" class="pp-err pp-hidden"></div><div id="pp-close-result"></div>
<div class="pp-actions"><button class="pp-btn" id="pp-close-cancel" data-close="pp-close">رجوع</button><button class="pp-btn pp-primary pp-big" id="pp-close-submit" ${
				pend || waiting.length ? "disabled" : ""
			}>إغلاق الوردية</button></div>`,
			{ cls: "pp-wide" }
		);
		if (!blind) {
			m.addEventListener("input", () => {
				const parts = [...m.querySelectorAll(".pp-close-count")].map((i) => {
					const d = r2(num(i.value) - exp[i.dataset.mode]);
					return `${i.dataset.mode}: ${d > 0 ? "زيادة " + fmt(d) : d < 0 ? "عجز " + fmt(-d) : "مطابق"}`;
				});
				m.querySelector("#pp-close-diff").textContent = parts.join(" — ");
			});
		}
		m.querySelector("#pp-close-submit").addEventListener("click", async () => {
			const counted = {};
			let missing = false;
			m.querySelectorAll(".pp-close-count").forEach((i) => {
				if (i.value.trim() === "") missing = true;
				counted[i.dataset.mode] = r2(num(i.value));
			});
			if (missing) return boxError("pp-close-error", { code: "BAD_PAYLOAD", detail: "اكتب المبلغ المعدود" });
			m.querySelector("#pp-close-submit").disabled = true;
			try {
				const r = await pos("close_shift", { pos_profile: S.profile, counted: JSON.stringify(counted) });
				const out = m.querySelector("#pp-close-result");
				out.dataset.closing = r.closing;
				const expd = r.expected || {};
				out.innerHTML = `<div class="pp-okbox">تم إغلاق الوردية — ${esc(r.closing)}<br>${Object.entries(r.differences || {})
					.map(
						([k, v]) =>
							`${esc(k)}: المتوقع <b id="pp-close-expected-${idOf(k)}" data-value="${r2(expd[k])}">${fmt(expd[k])}</b> — المعدود ${fmt(
								(r.counted || {})[k]
							)} — فرق <b id="pp-close-diff-${idOf(k)}" data-value="${r2(v)}">${fmt(v)}</b>`
					)
					.join("<br>")}${r.journal_entry ? `<br>قيد الفرق: ${esc(r.journal_entry)}` : ""}</div>
<button class="pp-btn pp-primary" id="pp-close-done">تم</button>`;
				S.boot.open_shift = null;
				forgetReceipt();
				saveBoot();
				renderHeader();
				out.querySelector("#pp-close-done").addEventListener("click", () => {
					closeModal("pp-close");
					openShiftDialog();
				});
			} catch (e) {
				m.querySelector("#pp-close-submit").disabled = false;
				boxError("pp-close-error", e);
			}
		});
	}

	// ------------------------------------------------------------------ offline queue sync
	// D-145 item 8: a sale on this device unsent for two hours or more shows a red line (it needs no internet); online, the till tells the
	// server (paris_erp.unsent_alert.report), which alerts the owner and the branch's managers once
	const UNSENT_HOURS = 2;
	function renderUnsentOld() {
		const st = unsentState(S.queue, Date.now(), UNSENT_HOURS);
		let el = document.getElementById("pp-unsent-old");
		if (!st.overdue) {
			if (el) el.remove();
			return st;
		}
		if (!el) {
			el = document.createElement("div");
			el.id = "pp-unsent-old";
			el.className = "pp-unsent-old";
			el.setAttribute("role", "alert");
			S.root.insertBefore(el, S.root.firstChild);
		}
		el.dataset.overdue = String(st.overdue);
		el.textContent = `فيه ${st.pending} بيعة على الجهاز ده ما اتبعتتش، أقدمهم من ${st.oldest_hours} ساعة. شغّل النت وادوس «مزامنة»، ولو مانفعش بلّغ المدير واطبع قايمتهم.`;
		return st;
	}
	async function reportUnsent() {
		const st = unsentState(S.queue, Date.now(), UNSENT_HOURS);
		if (!S.online || !st.pending || !st.overdue || !S.profile) return;
		try {
			await call("paris_erp.unsent_alert.report", { pos_profile: S.profile, pending: st.pending, oldest_at: st.oldest_at });
		} catch (e) {
			/* the red line on the screen stays the alert */
		}
	}
	function printUnsent() {
		const r = document.getElementById("pp-receipt");
		if (!r) return;
		r.classList.toggle("rc-58", String(((S.boot && S.boot.receipt) || {}).width) === "58");
		r.innerHTML = unsentListHtml(S.queue);
		setPageSize();
		document.body.classList.add("pp-printing");
		try {
			window.print();
		} finally {
			setTimeout(() => document.body.classList.remove("pp-printing"), 500);
		}
	}
	function renderSyncBadge() {
		const el = document.getElementById("pp-sync");
		if (!el) return;
		const pending = S.queue.filter((e) => e.status === "pending").length;
		const review = S.queue.filter((e) => e.status === "review" || e.status === "refused" || (e.status === "synced" && e.code)).length;
		el.dataset.pending = pending;
		el.dataset.review = review;
		el.innerHTML = `${pending ? `<b class="pp-badge">${pending} معلقة</b>` : ""}${review ? `<b class="pp-badge warn">${review} للمراجعة</b>` : ""}`;
		// beside «المزيد» on a phone too: the count of sales not sent yet (and to review) stays in view
		const mb = document.getElementById("pp-more-badge");
		if (mb) {
			mb.textContent = pending + review ? String(pending + review) : "";
			mb.classList.toggle("pp-hidden", !(pending + review));
			mb.classList.toggle("warn", !!review);
		}
		const panel = document.getElementById("pp-sync-panel");
		if (panel) renderSyncPanel(panel);
		renderUnsentOld();
	}
	const STATUS_AR = { pending: "لم تُرسل", synced: "تم الترحيل", review: "مسودة للمراجعة", refused: "مرفوضة — للمراجعة" };
	function renderSyncPanel(m) {
		const list = S.queue
			.filter((e) => e.status !== "synced" || e.code || Date.now() - Date.parse(String(e.last_try || e.created_at).replace(" ", "T")) < 86400000)
			.sort((a, b) => String(b.created_at).localeCompare(String(a.created_at)));
		m.querySelector(".pp-dlg-body .pp-qlist").innerHTML = list.length
			? list
					.map(
						(e) => `<div class="pp-q ${esc(e.status)}" data-uuid="${esc(e.client_uuid)}" data-status="${esc(e.status)}" data-code="${esc(e.code || "")}">
<b>${esc(STATUS_AR[e.status] || e.status)}</b> <span>${esc(e.created_at)}</span> <span>${esc(e.meta.customer_name || "عميل نقدي")}</span> <span>${fmt(e.meta.total)}</span>
${e.invoice ? `<span>فاتورة ${esc(e.invoice)}</span>` : ""}${e.code ? `<div class="pp-qcode">${esc(arMsg(e.code))} <small>${esc(e.code)}${e.issue ? " — " + esc(e.issue) : ""}</small></div>` : ""}
${e.status === "refused" ? `<button class="pp-btn pp-q-retry" data-retry="${esc(e.client_uuid)}">إعادة المحاولة</button>` : ""}</div>`
					)
					.join("")
			: `<div class="pp-muted">لا توجد فواتير بدون إنترنت</div>`;
		m.querySelector(".pp-synclast").textContent = S.lastSync ? "آخر مزامنة: " + S.lastSync : "";
	}
	function openSyncPanel() {
		let m = document.getElementById("pp-sync-panel");
		if (!m) {
			m = modal(
				"pp-sync-panel",
				"الفواتير المحفوظة بدون إنترنت",
				`<div class="pp-synclast pp-muted"></div><div class="pp-qlist"></div><div class="pp-actions"><button class="pp-btn" id="pp-sync-print">اطبع اللي ما اتبعتش</button><button class="pp-btn" id="pp-sync-close" data-close="pp-sync-panel">إغلاق</button></div>`,
				{ cls: "pp-wide" }
			);
			m.addEventListener("click", async (e) => {
				if (e.target.id === "pp-sync-print") return printUnsent();
				const u = e.target.dataset && e.target.dataset.retry;
				if (!u) return;
				await markPendingForRetry(u);
				syncNow();
			});
		}
		renderSyncPanel(m);
	}
	async function markPendingForRetry(u) {
		const e = await DB.qGet(u);
		if (!e) return false;
		e.status = "pending";
		await DB.qPut(e);
		S.queue = await DB.qAll();
		renderSyncBadge();
		return true;
	}
	async function syncNow() {
		if (S.syncing || !S.online) return;
		S.syncing = true;
		try {
			const pending = (await DB.qAll()).filter((e) => e.status === "pending");
			for (let i = 0; i < pending.length; i += 50) {
				const chunk = pending.slice(i, i + 50);
				chunk.forEach((e) => (e.attempts = (e.attempts || 0) + 1));
				let res;
				try {
					res = await pos("sync_offline", { batch: JSON.stringify(chunk.map((e) => e.payload)) });
				} catch (err) {
					if (err.network) break;
					chunk.forEach((e) => {
						e.last_error = err.code + ": " + err.detail;
						e.last_try = nowStr();
					});
					await Promise.all(chunk.map((e) => DB.qPut(e)));
					showMsg(err.code, err.detail);
					break;
				}
				for (const r of (res && res.results) || []) {
					const e = chunk.find((x) => x.client_uuid === r.client_uuid);
					if (!e) continue;
					// "retry": the same uuid was being saved by another request; it stays pending and is sent again
					e.status = r.status === "created" || r.status === "duplicate" ? "synced" : r.status === "retry" ? "pending" : r.status;
					e.code = r.code || null;
					e.invoice = r.invoice || null;
					e.issue = r.issue || null;
					e.result = r.status;
					e.last_try = nowStr();
					await DB.qPut(e);
				}
			}
			S.lastSync = nowStr();
		} finally {
			S.syncing = false;
			S.queue = await DB.qAll();
			renderSyncBadge();
			renderCust();
		}
	}
	async function pruneQueue() {
		// synced invoices without any review code are kept for 3 days, then removed; anything else stays
		const all = await DB.qAll();
		const old = all.filter((e) => e.status === "synced" && !e.code && Date.now() - Date.parse(String(e.last_try || e.created_at).replace(" ", "T")) > 3 * 86400000);
		await Promise.all(old.map((e) => DB.qDel(e.client_uuid)));
	}

	// ------------------------------------------------------------------ service worker (page loads without internet)
	function registerSW() {
		S.sw = { state: "none" };
		if (!("serviceWorker" in navigator) || !window.isSecureContext) {
			S.sw.state = "unsupported";
			console.warn("PARIS POS: no service worker here (needs https or localhost); the page itself will not reload offline");
			return;
		}
		const v = encodeURIComponent(S.build + "." + SCHEMA);
		S.sw.state = "registering";
		navigator.serviceWorker
			.register("/paris-pos-sw.js?v=" + v, { scope: "/desk/paris-pos" })
			.then((reg) => {
				S.sw.state = "registered";
				S.sw.scope = reg.scope;
				const send = (w) => {
					// the camera scanner's library too, so the camera still reads barcodes when the page reloads offline
					const urls = [location.pathname, ...performance.getEntriesByType("resource").map((e) => e.name), "/api/method/frappe.desk.form.load.getdoctype?doctype=Page&with_parent=1",
						"/assets/frappe/node_modules/html5-qrcode/html5-qrcode.min.js"];
					document.querySelectorAll("script[src],link[rel=stylesheet][href],img[src]").forEach((e) => urls.push(e.src || e.href));
					w.postMessage({ type: "paris-pos-precache", urls: [...new Set(urls)] });
				};
				const w = reg.active || reg.waiting || reg.installing;
				if (reg.active) send(reg.active);
				else if (w)
					w.addEventListener("statechange", () => {
						if (w.state === "activated") send(w);
					});
			})
			.catch((e) => {
				S.sw.state = "failed";
				S.sw.error = String(e);
				console.warn("PARIS POS: service worker not registered", String(e));
			});
		navigator.serviceWorker.addEventListener("message", (e) => {
			if (e.data && e.data.type === "paris-pos-precached") {
				S.sw.cache = e.data.cache;
				S.sw.precached = e.data.count;
			}
		});
	}

	// ------------------------------------------------------------------ events
	function bindStatic() {
		const R = S.root;
		R.addEventListener("click", (e) => {
			const t = e.target;
			const tab = t.closest(".pp-tab[data-tab]");
			const x = t.dataset && t.dataset.tabx;
			if (x) {
				e.stopPropagation();
				const c = S.carts.find((y) => y.id === x);
				if (c && c.lines.length && !window.confirm("إغلاق الفاتورة " + c.seq + " وحذف أصنافها؟")) return;
				S.carts = S.carts.filter((y) => y.id !== x);
				if (!S.carts.length) S.carts.push(newCart());
				if (S.activeId === x) S.activeId = S.carts[S.carts.length - 1].id;
				S.sel = null;
				S.open = null;
				return renderCart();
			}
			if (tab) {
				S.activeId = tab.dataset.tab;
				S.sel = null;
				S.open = null;
				return renderCart();
			}
			if (t.id === "pp-tab-new") {
				const n = newCart();
				S.carts.push(n);
				S.activeId = n.id;
				S.sel = null;
				S.open = null;
				return renderCart();
			}
			if (t.closest("#pp-more-btn")) return setMore(!S.moreOpen);
			if (S.moreOpen && t.closest("#pp-more .pp-btn")) setMore(false); // the button's own action still runs (its listener below)
			if (t.closest("#pp-models-btn")) {
				S.modelsOpen = !S.modelsOpen;
				return renderModelsOpen();
			}
			const noteBtn = t.closest(".pp-line-note-btn");
			if (noteBtn) return openNote(noteBtn.closest(".pp-line").dataset.key);
			const step = t.closest(".pp-step-btn");
			if (step) return stepLine(step.closest(".pp-line").dataset.key, Number(step.dataset.step));
			const line = t.closest(".pp-line");
			if (line) return openLine(line.dataset.key);
			if (t.closest("#pp-np-approval")) {
				const cc = cart();
				cc.mgr = !cc.mgr; // F37: discounts above my cap, sent with a manager's PIN and a reason from the owner's list
				discountChanged(cc);
				if (cc.mgr) showMsg("APPROVAL_NEEDED");
				return renderCart();
			}
			const mode = t.closest(".pp-np-mode");
			if (mode) {
				S.np.mode = mode.dataset.mode;
				npStart();
				return renderNp();
			}
			const key = t.closest(".pp-np-key");
			if (key) return npKey(key.dataset.key);
			const panel = t.closest(".pp-lpanel[data-key]");
			if (panel) {
				const c = cart();
				const l = lineByKey(c, panel.dataset.key);
				if (!l) return;
				const pick = t.closest(".pp-lsp-pick");
				if (pick) {
					l.sp = pick.dataset.sp === c.sp ? null : pick.dataset.sp;
					return renderCart();
				}
				if (t.closest(".pp-lsp-same")) {
					l.sp = null;
					return renderCart();
				}
				if (t.closest(".pp-split")) {
					const j = splitLine(c.lines, c.lines.indexOf(l), newKey());
					if (j >= 0) S.sel = S.open = c.lines[j].k;
					npStart();
					return renderCart();
				}
				if (t.closest(".pp-nodisc")) {
					setLineDisc(l, "pct", 0);
					discountChanged(c);
					npStart();
					return renderCart();
				}
				if (t.closest(".pp-lp-done")) {
					S.open = null;
					return renderCart();
				}
				return;
			}
			if (t.closest("#pp-invdisc-btn")) return toggleInvDisc();
			if (t.closest(".pp-invnodisc")) {
				const c = cart();
				setInvDisc(c, "pct", 0);
				discountChanged(c);
				npStart();
				return renderCart();
			}
			if (t.closest(".pp-inv-done")) {
				S.open = null;
				return renderCart();
			}
			const model = t.closest(".pp-model");
			if (model) return openGrid(model.dataset.template);
			const res = t.closest(".pp-result");
			if (res) {
				addItem(res.dataset.item, 1);
				return;
			}
		});
		R.querySelector("#pp-search").addEventListener("input", onSearchInput);
		R.querySelector("#pp-cam-btn").addEventListener("click", camScan);
		R.querySelector("#pp-search").addEventListener("keydown", (e) => {
			if (e.key === "Escape") {
				e.target.value = "";
				renderResults([], "");
			}
			if (e.key === "Enter" && !e.defaultPrevented) {
				const res = searchLocal(e.target.value);
				if (res.length === 1) addItem(res[0].item_code, 1);
			}
		});
		R.querySelector("#pp-inv-note").addEventListener("input", (e) => {
			cart().note = e.target.value;
			saveCarts();
		});
		R.querySelector("#pp-cust-btn").addEventListener("click", openCustomer);
		R.querySelector("#pp-sp-btn").addEventListener("click", () => openSalesperson(null));
		R.querySelector("#pp-pay-btn").addEventListener("click", () => {
			if (S.online && !shiftOk()) {
				showMsg("NO_OPEN_SHIFT");
				return openShiftDialog();
			}
			openPay();
		});
		R.querySelector("#pp-pay-card").addEventListener("click", () => {
			if (S.online && !shiftOk()) {
				showMsg("NO_OPEN_SHIFT");
				return openShiftDialog();
			}
			openPayCard();
		});
		R.querySelector("#pp-pay-confirm").addEventListener("click", () => {
			if (S.pay.open) doPay(document.getElementById("pp-pay"));
		});
		R.querySelector("#pp-pay-cancel").addEventListener("click", closePay);
		bindPay(R.querySelector("#pp-pay"));
		R.querySelector("#pp-return-btn").addEventListener("click", openReturn);
		// MENU (24 Dec, design: «خروج» went to /desk): it goes to the person's own home (paris_nav.js), /desk when that is not loaded
		R.querySelector(".pp-exit").addEventListener("click", (e) => {
			if (window.parisNav && window.parisNav.home) {
				e.preventDefault();
				window.parisNav.home();
			}
		});
		R.querySelector("#pp-exchange-btn").addEventListener("click", openExchange);
		R.querySelector("#pp-cash-btn").addEventListener("click", openCash);
		R.querySelector("#pp-close-btn").addEventListener("click", openClose);
		R.querySelector("#pp-reprint-btn").addEventListener("click", reprintLast);
		R.querySelector("#pp-sync-btn").addEventListener("click", () => {
			openSyncPanel();
			syncNow();
		});
	}
	// the inline payment's own events (bound once: #pp-pay stays in the page, its inside is drawn again)
	function bindPay(m) {
		const P = () => S.pay;
		m.addEventListener("input", (e) => {
			const t = e.target;
			if (t.classList.contains("pp-pay-amt")) {
				const r = P().rows[Number(t.dataset.i)];
				if (r) {
					r.amount = t.value;
					r.auto = false;
				}
			} else if (t.id === "pp-gc-code") P().gcCode = t.value;
			else if (t.id === "pp-gc-amt") P().gcAmt = t.value;
			else if (t.id === "pp-loy-points") P().pts = t.value;
			else if (t.id === "pp-appr-user") P().apprUser = t.value;
			else if (t.id === "pp-appr-pin") {
				// only that a PIN was typed; its value stays in its box and goes to the server once, with this sale (buildPayload)
				P().pinTyped = !!t.value;
				if (t.value) {
					P().apprAgain = false;
					P().apprWhy = "";
				}
			} else if (t.id === "pp-disc-reason") P().discReason = t.value;
			updatePay();
		});
		m.addEventListener("change", (e) => {
			const t = e.target;
			if (t.id === "pp-pay-whatsapp") P().wa = t.checked;
			else if (t.id === "pp-appr-reason") P().apprReason = t.value;
		});
		m.addEventListener("click", async (e) => {
			const t = e.target;
			const w = t.closest(".pp-way");
			if (w) return addWay(w.dataset.mode);
			if (t.closest("#pp-pay-add")) return addWay(null);
			const fill = t.closest(".pp-fill");
			if (fill) {
				e.preventDefault();
				const inp = m.querySelector(`.pp-pay-amt[data-mode="${CSS.escape(fill.dataset.fill)}"]`);
				if (!inp) return;
				inp.value = 0;
				const s = payState();
				inp.value = r2(Math.max(0, s.total - s.paid));
				const r = P().rows[Number(inp.dataset.i)];
				if (r) {
					r.amount = inp.value;
					r.auto = false;
				}
				return updatePay();
			}
			const rm = t.closest(".pp-pay-rm");
			if (rm) {
				e.preventDefault();
				P().rows.splice(Number(rm.dataset.i), 1);
				return renderPay();
			}
			const q = t.closest(".pp-cash-q");
			if (q) {
				const cm = cashModes()[0];
				let i = P().rows.findIndex((r) => r.type === "Cash");
				if (i < 0 && cm) {
					P().rows.push({ mode: cm, type: "Cash", amount: 0, auto: false });
					i = P().rows.length - 1;
					renderPay();
				}
				const inp = m.querySelector(`.pp-pay-amt[data-i="${i}"]`);
				if (inp) {
					inp.value = q.dataset.amt;
					P().rows[i].amount = q.dataset.amt;
					P().rows[i].auto = false;
				}
				return updatePay();
			}
			if (t.closest("#pp-redeem-btn")) {
				P().redeem = !P().redeem;
				m.querySelector("#pp-redeem-box").classList.toggle("pp-hidden", !P().redeem);
				t.closest("#pp-redeem-btn").setAttribute("aria-expanded", P().redeem ? "true" : "false");
				return;
			}
			if (t.closest("#pp-gc-check")) {
				const code = m.querySelector("#pp-gc-code").value.trim();
				const out = m.querySelector("#pp-gc-balance");
				try {
					const r = await pos("gift_card_balance", { pos_profile: S.profile, card_code: code });
					out.dataset.balance = r.balance;
					out.textContent = `الرصيد ${fmt(r.balance)}${r.status !== "Active" ? " (" + r.status + ")" : ""}`;
				} catch (x) {
					delete out.dataset.balance;
					boxError("pp-pay-error", x);
				}
			}
		});
	}
	function reprintLast() {
		const rc = S.lastReceipt || rcRead(tabStore(), lastReceiptKey());
		if (!rc) return toast("لا توجد فاتورة سابقة على هذا الجهاز.", "warn");
		printReceipt(Object.assign({}, rc, { kindLabel: [rc.kindLabel, "نسخة مكررة"].filter(Boolean).join(" — ") }));
	}

	// ------------------------------------------------------------------ start
	async function start(wrapper) {
		S.site = (frappe.boot && (frappe.boot.sitename || (frappe.boot.sysdefaults && frappe.boot.sysdefaults.sitename))) || location.host;
		S.user = (frappe.session && frappe.session.user) || (frappe.boot && frappe.boot.user && frappe.boot.user.name) || "";
		S.build = String(window._version_number || (frappe.boot && frappe.boot.build_version) || "0");
		skeleton(wrapper);
		forgetLegacyReceipt();
		window.parisPOS = {
			state: S,
			item: (c) => S.items.get(c) || null,
			queueAll: () => DB.qAll(),
			activeCart: () => cart(),
			// the browser check (U18h) draws a copy and reads the picture's size and colours, the way the share sheet gets it
			receiptPicture: (rc) => {
				const cv = drawReceipt(rc);
				const d = cv.getContext("2d").getImageData(0, 0, cv.width, cv.height).data;
				let dark = 0;
				for (let i = 0; i < d.length; i += 4) if (d[i] < 100) dark += 1;
				return { width: cv.width, height: cv.height, dark };
			},
			pay: () => S.pay,
			markPendingForRetry,
			syncNow,
			cacheKey: () => S.cacheKey,
			sw: () => S.sw,
		};
		document.addEventListener("keydown", onKeyDown, true);
		window.addEventListener("online", () => ping());
		window.addEventListener("offline", () => setOnline(false));
		try {
			await DB.open();
			const saved = await loadCarts();
			if (saved && saved.carts && saved.carts.length) {
				S.carts = saved.carts;
				S.carts.forEach(ensureKeys);
				S.activeId = saved.activeId;
				S.cartSeq = saved.seq || saved.carts.length;
			} else {
				S.carts = [newCart()];
				S.activeId = S.carts[0].id;
			}
			await pruneQueue();
			S.queue = await DB.qAll();
			S.profile = await chooseProfile().catch((e) => {
				const p = localStorage.getItem(profileKey());
				if (p) return p;
				throw e;
			});
			S.cacheKey = computeCacheKey(S.profile);
			await wipeOldCaches();
			await loadBootstrap(false);
			renderSyncBadge();
			if (S.online && !shiftOk()) openShiftDialog();
			S.root.dataset.ready = "1";
			if (!S.sw) registerSW();
			setInterval(ping, 20000);
			setInterval(() => S.queue.some((e) => e.status === "pending") && syncNow(), 20000);
			setInterval(() => {
				renderUnsentOld();
				reportUnsent();
			}, 600000);          // D-145 item 8: every 10 minutes (the server alerts once per till and oldest sale)
			if (S.online) syncNow();
		} catch (e) {
			console.error(e);
			showMsg(e.code || "ERROR", e.detail || String(e));
			S.root.dataset.ready = "1";
		}
	}

	frappe.pages["paris-pos"].on_page_load = function (wrapper) {
		start(wrapper);
	};
})();
