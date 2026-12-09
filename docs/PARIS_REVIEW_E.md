# PARIS independent review E: repair round A2 at 65ad347 (D-065 binding ON, D-066 emergency switches)

## ملخص للمالك (مايكل)

**الحكم: غير جاهز (NOT READY) — بفارق صغير.** لا توجد أي ثغرة حرجة أو عالية. السبب الوحيد: شرط صريح في قرارك D-066 («أربع ساعات كحد أقصى ثم ترجع الحماية وحدها») **ثبت بالاختبار الفعلي أنه لا يتحقق في حالتين**، ومعه ثغرتان متوسطة ومنخفضة في نفس الجزء الجديد. الإصلاحات صغيرة ومحددة، وبعدها يُعاد تشغيل اختباراتي نفسها.

ما تم إثباته أنه **سليم** (أعدت تشغيل كل شيء بنفسي ولم أعتمد على تقرير المطوّر):

- مفتاح المرور (البصمة) مربوط بالعملية نفسها، يُستعمل مرة واحدة، ولا ينتقل لجلسة أو عملية أخرى.
- لا يوجد طريق «بالكود فقط» قبل أول جهاز ولا بعد الاسترداد ولا بعد إلغاء كل الأجهزة.
- الاسترداد مع بيشوي، إلغاء الأجهزة والجلسات، أول جهاز عبر نافذة السيرفر + كود التسجيل، النسخ الاحتياطي والرجوع: كلها نجحت.
- إصلاحات المراجعة D (RD-1 إلى RD-6) نجحت كلها.
- مفاتيح الطوارئ: الطلب من السيرفر فقط، لا أحد يوافق غيرك أو غير بيشوي ببصمته، لا يمكن تزوير الطلب أو الموافقة أو إعادة استعمالها، ومفتاح بيشوي لا يعطيه أي صلاحية من صلاحياتك.
- صلاحيات المستخدمين والكاشير لم تتأثر (55/0 و 26/0).
- أدوات الاختبار لم تُضعِف أي اختبار هجوم.

**المشاكل المثبتة (كل واحدة باختبار فعلي فشل):**

| # | الخطورة | المشكلة بلغة بسيطة |
|---|---|---|
| RE-1 | متوسطة | مدير نظام غير المالك يغيّر «المنطقة الزمنية» للموقع بطلب واحد، فتتأخر ساعة النظام 13 ساعة. النتيجة: تخفيض طوارئ مدته 90 ثانية بقي فعّالاً بعد انتهاء وقته (عملياً 4 ساعات تصبح نحو 17 ساعة). ونفس الحيلة بالعكس تقصّر مهلة الاسترداد: مهلة 11 ساعة اكتملت بعد دقيقة واحدة (أي أن الـ 48 ساعة تصبح 36). |
| RE-2 | متوسطة | أنت نفسك تستطيع من الشاشة (بكودك وبصمتك) تحويل النظام إلى وضع «التسجيل فقط» **بدون حد زمني وبدون رجوع تلقائي وبدون تنبيه لبيشوي**. هذا طريق قديم لم يدخل تحت قواعد D-066. |
| RE-3 | متوسطة | أثناء نافذة طوارئ «تسجيل فقط» موافَق عليها، مدير نظام غير المالك يحذف بيشوي كموافِق (فيُلغى مفتاحه) ويضع شخصاً آخر مكانه ويزوّر خانة «عيّنه المالك». بعد رجوع الحماية يبقى الشخص المزوَّر هو الموافِق المعتمد. لا يستطيع الموافقة فعلياً إلا إذا فتح له أحد نافذة تسجيل من السيرفر. |
| RE-4 | منخفضة | طلب «تعطيل مستخدم» من مدير نظام غير المالك يُرفض، لكنه مع ذلك يُخرج بيشوي أو أي موظف من جلسته (لا يؤثر على حسابك أنت). إزعاج فقط، لا صلاحيات. |

**المطلوب منك (قراران فقط):**

1. RE-2: هل تريد إلغاء تخفيض الوضع من الشاشة نهائياً (يبقى طريق الطوارئ فقط)، أم إبقاءه مع حد 4 ساعات وتنبيه لبيشوي؟ **رأيي:** إلغاؤه. الميزة: قاعدة واحدة واضحة ولا استثناء. العيب: لو احتجت التخفيض يلزم شخص على السيرفر يطلبه.
2. RE-3: هل يُعامَل تعيين الموافِق مثل تعيين المالك (محمي دائماً حتى في وضع التسجيل)؟ **رأيي:** نعم. الميزة: يُغلق الباب تماماً. العيب: لا شيء عملي.

RE-1 و RE-4 إصلاحات تقنية لا تحتاج قرارك (حساب المهل بوقت UTC ثابت، ورفض الطلب قبل أن يُنهي Frappe الجلسات).

**قفل L01 في اختبار wp3:** ليس عيباً في البرنامج. عند كتابة اسم مالك خاطئ من السيرفر يُقفل الجميع (وهذا المطلوب)، ولا يستطيع أحد الموافقة على طوارئ حتى يصحّح السيرفر الاسم. **توصيتي:** اعتماد التعديل المقترح (السيرفر يصحّح الاسم أولاً ثم التخفيض بالموافقة الحقيقية) — أثبتُّ أنه يعمل. الثمن المقبول: لو كان اسم المالك خاطئاً فلا طوارئ حتى يُصحَّح من السيرفر.

**لم يُختبر:** هاتف حقيقي وبصمة حقيقية، 48 ساعة حقيقية، 4 ساعات حقيقية (اختُبرت بـ 60–120 ثانية)، إشعار واتساب فعلي، وفحوص L01/N01/N02/Z01 الأصلية في wp3.

---

Reviewer: independent (did not write the code under review). Branch: `paris-reviewE` from `paris-audit` @ `65ad3478d29ef6b0d1509c9a4edd8afced57188e`.
Added on this branch only: `tests/paris/reviewE_attacks.py`, `.github/workflows/paris-reviewE.yml`, this report. **No app code and no developer test was changed**
(first step of every review E run: `app_code_identical_to_65ad347=PASS`, `developer_tests_identical_to_65ad347=PASS`). Nothing was pushed to paris-audit, main, paris-trial or
paris-study; no run was cancelled or re-run.

Read: `docs/PARIS_MASTER_PLAN.md` on main (D-052..D-072), `docs/PARIS_REPAIR_ROUND_A2.md` sections 13-15, `docs/PARIS_REVIEW_D.md`, the app code of D-065 / D-066
(`emergency.py`, `stepup.py`, `recovery.py`, `integrity.py`, `scheduler_guard.py`, `automation_guard.py`, `access_control.py`, `access_registry.py`, `limits.py`, `owner.py`,
the two emergency doctypes, patch `d065_binding_on`), the harness (`stepup_auto.py`, `stepup_auto_selftest.py`, `emergency_harness.py`, `soft_passkey.py`), Frappe v16.60.2 sources where named.
Threat model (D-059): Administrator is trusted; attacks that need Administrator or a shell alone are residual and not counted. Everything counted is reachable by a
non-owner System Manager (sm2) through the web, alone or (where stated) together with one other party.

## 1. Evidence

Logs read per job with `gh api repos/michaeltadres-sudo/erp-foundation-eval/actions/jobs/<id>/logs`; echoed source ignored; every `CHECK ...=FAIL` and `RESULT` line read.
Line numbers are raw lines of the named job log.

| Id | Run | Job | Head | What |
|---|---|---|---|---|
| FULL | 48206457421 | 147971473438 (integration), 147971473157 (static, success) | 65ad347 (paris-reviewE = paris-audit head) | my own dispatch of the whole paris-audit workflow (regression yes, A2 drill yes) |
| E1 | 48288986745 | 148251142668 | b1e32c8 | review E run 1 (RE01..RE05 measured; RE07 measured; rest hit a harness fault, section 9) |
| E2 | 48291587331 | 148260157311 | c3ef6b4 | review E run 2 (all sections; one boolean printed raw, section 9) |
| E3 | 48293802677 | 148267814880 | 350ff56 | review E run 3: **main evidence for the findings** |
| E4 | 48293901545 | 148275771121 | caaeeb6 (final head of the test file) | same file minus one unused import (lint); confirmation run: `RESULT paris_reviewE pass=10 fail=6` (line 399), the same checks at the same lines as E3 |
| POS | 48296143324 / 48296147429 / 48296151677 | 148275945464 / 148275959871 / 148275972868 | caaeeb6 | my dispatch of paris-erp, paris-pos-api, paris-pos-ui: all jobs success (first dispatch at c3ef6b4, runs 48291650969 / 48291655115 / 48291659487: integration and e2e jobs success, static jobs failed on my unused import only) |
| DEV | 48154514289 | 147790174922 | 65ad347 (paris-audit) | the developer's run (compared, not relied on) |

FULL reproduces the developer's numbers exactly: A2 123/0/1 (line 2815), paris_audit 153/0/9 (779), repairA 75/0/1 (2453), reviewA 26/0/1 (2560), poc_expect 225/0 (3476),
poc_a2new_expect 112/0 (3722), wp3 37/1 (2230), reviewB 4/4/1 and 4/3/2 (2889, 3005), reviewC 8/2 (2939), reviewD 30/3 and 1/2 (3850, 3869), drill 76/0, 11/0, 1/0, 50/0
(4112, 4129, 4139, 4242). 18 FAIL lines, all listed in section 5; none is new.

## 2. Verdict: **NOT READY** (narrow)

No Critical and no High finding. The round is still not READY because a condition Michael set for the emergency switches fails under test:

- D-066 (3) "maximum 4 hours, then protection restores itself automatically" is **not kept** in two proven ways: a non-owner System Manager stretches an approved
  lowering past its time by changing the site time zone (RE-1, E3 lines 371-375), and the owner's older desk path lowers the mode with no limit, no restore and no
  alert to the approver (RE-2, E3 lines 376-377).
- D-058 "48 h delay" is shortened by 12 h by the same time zone change (RE-1, E3 lines 394-396).
- D-066 (6) / OD-A2-6 "two independent approvers": inside an approved audit window a non-owner replaces the emergency approver and forges "designated by the owner";
  the forgery outlives the window (RE-3, E3 lines 392-393).

By the severity rule alone (no unresolved Critical / High) the round would pass; I do not call it READY because scope item 4 names the four-hour limit as a thing to
re-test and it fails. The three fixes are small and local (section 6); after them `reviewE_attacks.py` should run 16/0 unchanged.

Everything else in the re-test list holds under attack (section 3).

## 3. Per-test table

Environment for every row: GitHub Actions runner, frappe_docker pinned cf568a8, ERPNext 16.60.0 / Frappe 16.60.2, MariaDB, site `frontend`, synthetic TEST data.

### 3.1 Scope 1: D-062 / D-063 list

| Test | Result | Run / job | Evidence line |
|---|---|---|---|
| Passkey bound to method, path, query, body; single use; UP+UV; no transfer (A2_P01, A2_P04, A2_K08) | PASS | FULL / 147971473438 | 2693, 2697, 2763 |
| Operation shown before the prompt (A2_P06); desk registers and signs (A2_P05) | PASS | FULL | 2702, 2703 |
| No page code uses a key silently (A2_K02, A2_K04); WebCrypto retired (A2_K01, K03, K07, K10) | PASS | FULL | 2750, 2751, 2747, 2748, 2761, 2754 |
| Approval signature for an emergency request: other request body, other session (sm2, owner), second use, nonce without operation, unregistered key (RE03) | PASS | E3 / 148267814880 | 359 (tags 352-357: `DEVICE_PROOF_INVALID`) |
| Revoking a device ends its sessions, nonces, proofs, key (A2_K09, RD_V1, RD_V2) | PASS | FULL | 2764, 3768, 3769 |
| NEW-A2-2 creator / identity / permissions, audit and enforce independently (A2_Y01..Y05 both modes) | PASS | FULL | 2774-2793 |
| NEW-A2-2 PoC and NEW-A2-1 PoC expectations (poc_a2new_expect 112/0) | PASS | FULL | 3722 |
| NEW-A2-1 figures grant, audit records / enforce refuses, copied cookie (A2_W01..W03, RD_W1, RD_W2) | PASS | FULL | 2767-2770, 3802, 3804 |
| Recovery: 192-bit code, slow hash, single use, 48 h unless CI, wrong-code lock, owner-only cancel, everything revoked, sealed rows (A2_R00..R11) | PASS | FULL | 2671-2692 |
| Recovery takeover attempts during the delay, after completion, lost phone re-enrol, revoke-all then re-enrol (RD_R1, R3, R4, both runs of the file) | PASS | FULL | 3773-3787 |
| RD-4 alert at recovery start (A2_RD4, RD_R2) | PASS | FULL | 2803, 3774, 3782 |
| RD-5 racing completions: one wins (A2_RD5, RD_R5 twice) | PASS | FULL | 2805, 3791, 3865 |
| **Recovery delay is real time (RE11)** | **FAIL (RE-1)** | E3 | 394-396 |
| First device: window + enrolment code, one registration, expiry, address only an extra layer (A2_F01..F08, A2_N01..N03, RD_F1..F5) | PASS | FULL | 2705-2719, 2738-2742, 3761-3765 |
| Backup / restore compared, rollback to d4189bf (suite 76/0), restore of the pre-A2 backup (11/0), forward (1/0, 50/0) | PASS | FULL | 367-374, 3989, 4112, 4129, 4139, 4242 |
| Permissions: paris_audit 153/0/9, reviews 2-10 and 12 all pass, repairA 75/0/1, reviewA 26/0/1, poc_expect 225/0 | PASS | FULL | 779, 851-1227, 2453, 2560, 3476 |
| Cashier: paris-pos-api 55/0, paris-pos-ui 26/0, paris-erp integration success | PASS | POS | job 148275959871 line 358 `RESULT paris_pos pass=55 fail=0`; job 148275972868 line 492 `RESULT paris_pos_ui pass=26 fail=0`; job 148275945464 conclusion success |

### 3.2 Scope 2: RD-1..RD-6

| Test | Result | Run | Evidence line |
|---|---|---|---|
| RD-1 scheduler / queue owner-only, job type runs only a declared scheduler event, self-check restores (A2_RD1, RD1b, RD1c, RD1d; byte-identical RD_S1) | PASS | FULL | 2795-2800, 3846 |
| RD-2 Property Setter / Custom Field that carries a PARIS protection (A2_RD2; byte-identical RD_C1) | PASS | FULL | 2802, 3828 |
| RD-4, RD-5 | PASS | FULL | above |
| RD-6 alert on an emergency lowering (RD_E5), binding key written by hand detected (RD_E6, A2_D065_03) | PASS | FULL | 3817, 3818, 2596 |
| No web, request, job or RQ path reaches a bench command (RD_E1, E2, E3, E7); sealed rows with the OS user (RD_E4) | PASS | FULL | 3812-3819 |

### 3.3 Scope 3: D-065

| Test | Result | Run | Evidence line |
|---|---|---|---|
| Binding ON by code with no config key and no emergency; no code-only path (A2_D065_01) | PASS | FULL | 2591 |
| First device only through the window; after revoke-all no code-only path (A2_D065_02) | PASS | FULL | 2595 |
| A hand-written binding key has no effect, is detected and alerted (A2_D065_03) | PASS | FULL | 2596 |
| After recovery / revoke-all the lost phone cannot re-enrol (RD_R3, RD_R4, binding ON) | PASS | FULL | 3785, 3787 |
| Fresh site of review E: `binding_required` true before anything is configured | PASS | E3 | 325 |

### 3.4 Scope 4: D-066

| Test | Result | Run | Evidence line |
|---|---|---|---|
| Without approval a bench switch has no effect, all three switches (A2_EM01) | PASS | FULL | 2600 |
| sm2, Administrator, copy of the owner cookie, owner unsigned, approver unsigned cannot approve (A2_EM02) | PASS | FULL | 2601 |
| Approved request acts for its time; alerts to owner and approver on request and execution; rows; chain (A2_EM03) | PASS | FULL | 2604 |
| Automatic restore when nobody interferes (A2_EM04); unapproved request expires, late approval refused (A2_EM05) | PASS | FULL | 2606, 2602 |
| Raising is immediate and ends a lowering (A2_EM09); bootstrap closed once an owner was ever designated (A2_EM06) | PASS | FULL | 2609, 2612 |
| Only the owner designates the approver, enforce (A2_EM07); mode written in the database detected (A2_EM08) | PASS | FULL | 2613, 2615 |
| RE01 request row: sm2 PUT / POST forged Active row / set_value / client.insert / DELETE / bulk_update, Administrator PUT, approver signed PUT (longer than 4 h), owner signed PUT / POST: all refused, row unchanged | PASS | E3 | 348 |
| RE02 nine bench-side functions x `/api/method`, `/api/v2/method` x approver signed, owner signed, sm2: nothing answered, no request made | PASS | E3 | 349 |
| RE03 approval signature: one request, one session, one use (control: the approver's own proof 200, the identical signed request again 403) | PASS | E3 | 358-359 |
| RE04 the approver's passkey gives no owner power (role grant, designating an approver, owner step-up / nonce, second passkey without a window, owner designation, desk mode) | PASS | E3 | 360-367 |
| RE05 sm2 cannot become, replace or impersonate the approver in enforce (14 routes: designate, rewrite designated_by, rename, merge, delete, planted passkey rows, re-pointed key, password, disable, nonce, register, pending) | PASS | E3 | 368 |
| **RE06 / RE06b a non-owner cannot stretch an approved lowering by changing the site time zone** | **FAIL (RE-1)** | E3 (also E2) | 371-375 |
| **RE07 a lowering outside D-066: the owner's desk path** | **FAIL (RE-2)** | E3 (also E1, E2) | 376-377 |
| **RE09 inside an approved audit window the emergency control itself stays the owner's** | **FAIL (RE-3)** | E3 (also E2) | 392-393 |
| **RE10 a refused request of a non-owner signs nobody out** | **FAIL (RE-4)** | E3 (also E2) | 388-389 |

### 3.5 Scope 5 and 6: harness, L01

| Test | Result | Run | Evidence line |
|---|---|---|---|
| SA01 stepup_auto answers only the suite's own owner Session object (a copy of the cookie that even claims the owner's name gets `DEVICE_REQUIRED`; sm2 `ACCESS_OWNER_ONLY`; victim roles unchanged) | PASS | FULL | 794 |
| Byte identity of reviewB, reviewC, poc_ra14_ra15, poc_a2new, reviewD_attacks, reviewD_inner | PASS | FULL | 2833, 2908, 3024, 3498, 3748, 3749 |
| RE08 the wp3 L01 case at application level: typo owner id locks owner, Administrator, sm2; request Waiting, not bootstrap; approver, real owner, sm2, Administrator cannot approve; no approver recognised | PASS | E3 | 378-386 |
| RE08b the proposed port: bench repairs the id, the SAME request is approved by the approver's passkey, mode audit, a change goes through, bench raises, enforce | PASS | E3 | 387 |
| wp3 `wp3_error` (L01 as written) | FAIL (harness, section 7) | FULL | 2228 |

## 4. Findings (each proven by a failing test)

### RE-1 (Medium) - the clock of every PARIS deadline follows a setting a non-owner may change

`emergency.active`, `emergency.tick`, `recovery.complete` compare stored site-time values with `frappe.utils.now_datetime()`, which follows `System Settings.time_zone`
(Frappe `utils/data.py` lines 372-391). `time_zone` is not in `SYSTEM_SETTINGS_SECURITY_FIELDS`, and `AC-SYSTEM-SETTINGS` is enforced only for `enable_scheduler`.

Reproduction A (E3 lines 369-375), mode enforce, everything raised:
1. bench `set_binding_required 0, duration_seconds 90`; the approver approves with his passkey: status Active, binding false, `active_until 13:49:55`.
2. sm2: `PUT /api/resource/System Settings/System Settings {"time_zone": "Pacific/Pago_Pago"}` -> **200**; site now goes from `13:48:28` to `00:48:29`.
3. 104 s after the approval, after a request and a forced `emergency.scheduled`: status still **Active**, `binding_required` **false**. Expected: Restored / true.
   The lowering would last until the shifted clock reaches 13:49: about 13 hours more. With the real four hours: about 17 hours.

Reproduction B (E3 lines 394-396): CI delay 39600 s (11 h). Completion one minute after the start: refused, Waiting. sm2 sets `Pacific/Kiritimati` (200; site now jumps
12 h ahead). The bench completes with the second person's code: **Completed**, the owner's device and 6 sessions revoked. With the real delay: 48 h becomes 36 h.

Limits: A needs an approved lowering to exist; B still needs the bench and the second person's code. No power is gained that the lowering or the recovery does not
give; what is lost is the time limit, which is the control. The same clock is under branch-authority expiry, grant validity and request expiry (not tested).
Fix direction: keep and compare every deadline in UTC / epoch seconds (the first-device window already uses `time.time()`), and add `time_zone` to the enforced
System Settings fields.

### RE-2 (Medium, owner decision) - a lowering that D-066 does not govern

`limits.validate_settings` (WP3b) still lets the designated owner write `PARIS Settings.access_guard_mode = audit` from the desk with a `lower_mode` ticket.
Reproduction (E3 lines 376-377): owner `stepup.verify purpose=lower_mode` signed by his passkey -> 200; signed `PUT PARIS Settings {"access_guard_mode": "audit", reason}`
-> **200**; mode audit; **no** emergency request row; nothing carries a deadline; a forced restore tick leaves the mode audit; the approver gets no alert.
It needs the owner's full authentication, so no attacker gains by it alone; but D-066 (1), (3), (4) do not hold on this path, and `expect_current()` records the
lowered value as expected, so the drift check stays silent. Fix direction (Michael decides): remove the desk path, or route it into an emergency request that is
active at once (approved by the owner's passkey), four hours, same alerts.

### RE-3 (Medium) - the approver can be replaced inside an approved audit window, and the forgery stays

Reproduction (E3 lines 390-393): bench `set_mode audit, duration 120`; the approver approves; mode audit. sm2:
`POST PARIS Emergency Approver {"user": <accomplice>}` -> ok; `PUT .../<accomplice> {"designated_by": "<owner>"}` -> ok (the field is read-only in the form only);
`DELETE .../<real approver>` -> ok (his passkey is revoked by `approver_changed`). After the automatic restore (Restored, enforce):
`emergency.approver_user()` = **the accomplice**, approver rows `[(accomplice, owner)]`, the real approver's passkeys **0**.
In the same window the hard controls held: extending the request, planting a passkey row and taking the owner designation were refused.
Effect: the second approver is removed and replaced without the owner. The accomplice still needs a bench approver window and its enrolment code to get a passkey,
so sm2 alone gains a denial of the approver; together with the shell operator (who is also the requester) it is a lasting single-party approval path. The owner
gets the "approver designated / removed" desk alerts. In enforce mode all of it is refused (RE05, A2_EM07).
Fix direction: protect PARIS Emergency Approver in every mode like the owner designation (controller-level, not guard-mode), set `designated_by` on the server at
every save, and have `integrity.check` report an approver row whose designation has no matching owner-signed audit row.

### RE-4 (Low) - a refused "disable" still signs the user out

Reproduction (E3 lines 388-389): sm2 `PUT /api/resource/User/<user> {"enabled": 0}` -> 403 `ACCESS_OWNER_ONLY`, the user stays enabled, **but the user's session is gone**
(approver and ordinary user; with and without a new password). The owner's account is not affected (refused earlier by the owner guard); password and user_type
changes sign nobody out. Cause: Frappe `User.validate` -> `check_enable_disable` -> `login_manager.logout(user)` -> `clear_sessions`, which commits, before the
guard's refusal rolls the rest back. Effect: a non-owner System Manager can keep the approver, a manager or a cashier signed out (nuisance; no power, no data).
This is what ended the approver's session in my run 1. Fix direction: refuse the User change at `before_validate` for a non-owner.

### Not counted

- Info (carried from RD-8): any script in the owner's origin can ask the browser for an assertion; only the OS prompt stops it. Unchanged.
- Info: the written switches (mode, step-up) are restored by a request or the scheduler, not by themselves; a site with no request and a stopped scheduler keeps
  them lowered (binding_off is computed and ends by itself). Stopping the scheduler is owner-only or shell. Code read; not tested.

## 5. The remaining FAIL lines of the full run: each checked

| Check (FULL line) | What the line shows | Judgement |
|---|---|---|
| review11 T01, T02 (1591, 1599); review13 X01 (1920) | WP6 server templates / expression layers | Earlier WP6 items, out of scope by owner decision; files untouched |
| wp3 `wp3_error` (2228) | `owner login 401` | Harness: with the typo id the harness signs in as the typo account. Section 7 |
| reviewB RB13a, first run (2845) | under the approved `binding_off`: a same-client copy inside the five minutes grants a role | The code-only residual, now reachable only inside an approved emergency. Same check with binding ON: **PASS** (second run, line 2962). Documented; not a regression |
| reviewB RB_REC, RB6b (2875, 2879, 2991, 2995) | expected tag `ACCESS_OWNER_ONLY`, actual `HTTP 403`; every sub-check still "refused" | Tag difference only (the refusal comes from the capture-tool / code-bearing rule). Not a regression |
| reviewB RBZ (2887, 3003); reviewC RCZ (2937); reviewD RDZ (3848, 3867) | file's own end-of-suite `set_mode audit` is an unapproved request: mode enforce, binding True | The documented in-file-lowering gap. The site is left MORE protected than the file expects |
| reviewD RD00 (3758, 3860) | expects "binding flag False" at setup; actual True | D-065 default. Documented |
| reviewC RC_B01 (2933) | 15 of 17 sub-values equal; differences: B5 devices 0 (expected 1), B6 control None | Verified by diffing expected and actual: only the two sub-checks that register a WebCrypto key (retired by D-062). Every attack sub-check (B1..B4) matches. Covered with passkeys by A2_F07, RD_F3 |
| reviewD RD_Y1 (3809) | every detail value equals the expected one in both halves; `ok` False | Verified in the file (lines 722-728): `ok` requires sm2's flow to be refused at save only when the label is "enforce"; the file's own `set_mode audit` is unapproved, so the "audit" half ran in enforce and sm2's flow was refused there too. No run as the owner, no grant. The true audit half is A2_Y03..Y05 audit (2783-2787) and poc_a2new 112/0 |

No hidden regression found behind any byte-identical FAIL. No corrected copy was needed: the logged values themselves show the secure outcome in every case.

## 6. Test-policy edits (A2 doc sections 13, 15) and harness integrity

Diff of `tests/` and the workflow from the review D base 8ebd35c to 65ad347 read in full.

| Edit | Judgement |
|---|---|
| `stepup_auto.py` answers `DEVICE_*` with the TEST owner's software passkey | Justified (D-065). The passkey branch requires the very Session object that signed in (`ALLOWED[id(session)] is session`), the designated owner, no positional args, no file upload. SA01 proves a cookie copy that even sets `_paris_user` gets nothing. Since binding is ON, every answer goes through this branch |
| `emergency_harness.py` | Uses the real path only: bench request, then `emergency.approve` signed by the approver's or the owner's passkey; passkeys enrolled through the bench window + enrolment code. No database shortcut for the approval. A2_EM01 proves no effect without it |
| set_mode helpers of repairA, wp3, wp3b, step 0 | Lowering goes through the harness; raising unchanged. No expectation changed |
| pre-D-065 code-only sections under an approved `binding_off` | Justified: those cases exist only under an emergency now; the default is proven by A2_D065_01..03 |
| A2_F00 | Expectation moved from "off by default" to "off only under the approved request" (2704). Stricter |
| TOTP step register shared with the harness (repairA, wp3b, A2) | Harness timing only |
| Workflow: `emergency_harness lower ...` before byte-identical files; everything raised before review D | Justified; review D runs in the shipped state |
| reviewD files added byte-identical | Verified by hash in CI |

No attack test was weakened. One harness habit to note: the workflow and the harness clear or set `owner_account` with `frappe.db.set_single_value` from the bench
(test site only); it does not touch any expectation.

## 7. The wp3 L01 lock-out

What happens (FULL line 2228; reproduced at application level in RE08, E3 lines 378-386): the bench writes `nobody.typo@test.paris` as owner id. The application then
recognises no owner and no approver (the approver counts only if designated by the current owner). Owner, Administrator and sm2 are refused; a bench `set_mode audit`
is a Waiting request, not a bootstrap; nobody can approve it. L01 as written then calls `set_mode("audit")`, and the harness tries to sign in as the typo account:
`owner login 401`. L01, N01, N02, Z01 did not run.

- **Does it hide an app defect? No.** Every value RE08 measured is the fail-closed outcome D-066 asks for (no single-person bypass, no bootstrap after a designation).
- **Port or record as expected? Port.** RE08b proves the port on the unchanged app: the bench repairs the id first, the same request is approved through the real path,
  a change goes through in audit, the bench raises, mode enforce. The port keeps what L01 asserts (a typo locks the enforced changes; the bench repairs it) and
  changes only the order of two bench steps. Recording L01 as an expected FAIL would also leave N01, N02, Z01 unrun for good. This is a test-policy edit under D-072:
  record old -> new -> reason, and keep the "locked" assertions exactly as they are.
- **Availability trade-off.** While the owner id names nobody, no emergency lowering can be approved; only the bench (repair the id) helps. Reaching that state
  needs the bench or Administrator (the field is owner-only through the web: RE04, RD_E7), so it is a D-059 residual. Acceptable; it should be written into
  `docs/PARIS_WP3_ROLLBACK.md` as the first step of any emergency ("check the owner id").

## 8. NOT TESTED

| Item | Reason |
|---|---|
| wp3 L01, N01, N02, Z01 as written | harness lock-out (section 7); the application behaviour is covered by RE08 / RE08b |
| Real phone, real fingerprint prompt, production HTTPS / RP id | CI uses a software authenticator and Chromium's virtual authenticator |
| A real 48 h delay and a real four-hour lowering | measured with 60-120 s (emergency) and CI delays (recovery) |
| Off-box alert (WhatsApp) | no provider (D-002); queued rows only |
| RE-1 on branch-authority expiry, grant validity, request expiry | same clock by code reading; not run |
| RE-3 with the shell operator actually enrolling the accomplice's passkey | needs the bench (D-059 residual); the application state that allows it is proven |
| Review 9 / 10 / 11 / 12, reviewA, A2 Data Import routes; wp3b desk dialog; RA13_browser; RB13b; RB54 | the suites' own NOT TESTED lines (FULL 1527, 2278, 2301, 2402, 2489, 2669, 2850, 2965) |
| PARIS IT persona with a real role (NEW-A2-3) | outside this round |
| Administrator-only and shell-only attacks | D-059 residual, by decision |

## 9. Run notes (honesty)

- E1: after section forge the approver's session was gone, so RE06, RE08b, RE09 answered "not whitelisted" (not measured); RE08 compared with the text `None`
  while the bench prints nothing for None. Both were faults of my file. E2 signs sessions in again before each section and adds section kick, which found the cause (RE-4).
- E2: `binding_required` was printed raw as `rc=0` (the bench prints nothing for False). E3 reads it as false; no expectation changed between E2 and E3.
- E3 added RE11. E4 differs from E3 by one removed unused import (it failed the lint-only static jobs of the three cashier workflows on this branch; their
  integration / e2e jobs passed).
- RE06 and RE11 change the TEST site's time zone and put it back (logged, lines 373 and the `finally` of the section); RE11 completes a TEST recovery.
- Checks compare refused / not refused; the tag of each answer is printed beside it.
