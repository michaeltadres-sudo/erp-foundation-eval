# MON-1 — مراقبة البرنامج وروتين التحديثات (D-133 (3))

## الجزء الأول: لمايكل (بالعربي البسيط)

### إيه اللي بيتراقب؟
البرنامج بيكشف على نفسه **كل 5 دقايق** لوحده:
- **سرعة البرنامج**: الصفحة بتفتح في قد إيه.
- **المهام المجدولة**: الحاجات اللي بتشتغل لوحدها (النسخ الاحتياطي، الملخص الصباحي، التنبيهات). لو وقفت نعرف.
- **عمال الخلفية والطابور**: لو فيه شغل مستني ومحدش بيعمله.
- **المساحة الفاضية على الهارد والذاكرة**.
- **السيرفر الاحتياطي، عمر آخر نسخة احتياطية، وآخر شحنة من سجل التعديلات**: بتظهر عندك في الصفحة، لكن تنبيهها بييجي من نظام النسخ الاحتياطي نفسه (مش هيوصلك نفس التنبيه مرتين).
- **مهام فشلت وأخطاء البرنامج** في آخر ساعة.

وفيه **مراقب من بره البرنامج** (برنامج صغير على السيرفر نفسه أو على السيرفر الاحتياطي): ده اللي يقدر يقول "الموقع واقف خالص"، لأن البرنامج لو واقف مش هيقدر يبلّغ عن نفسه. والاتنين بيراقبوا بعض: لو المراقب الخارجي وقف، البرنامج يبلّغك، ولو البرنامج وقف، المراقب الخارجي يبلّغك.

### التنبيهات اللي هتوصلك وإمتى
- **تنبيه واحد بس لكل مشكلة**: لما المشكلة تتأكد في فحصين ورا بعض (يعني حوالي 10 دقايق، عشان لحظة بطء واحدة ماتزعجكش).
- **رسالة واحدة لما المشكلة تتحل**: "رجع طبيعي".
- لو الفحص نفسه ماشتغلش فترة (السيرفر أو المهام كانت واقفة)، أول ما يرجع يقولك "الفحص ماشتغلش حوالي كذا".
- التنبيه بيوصلك **إشعار في البرنامج** + **رسالة واتساب في الطابور** (لسه مابتتبعتش لحد قرار خدمة الواتساب، زي كل رسايل البرنامج) + إيميل **لو إنت فعّلته** (مقفول دلوقتي).
- **سطر في الملخص الصباحي**: "حالة البرنامج: سليم" أو مثلاً "أمس 2 تنبيه | أطول توقف 15 دقيقة | دلوقتي سليم".
- **صفحة حالة البرنامج** على الموبايل: `/paris-health` (ليك إنت بس). فيها كل فحص دلوقتي، التنبيهات المفتوحة، آخر التنبيهات، المراقب الخارجي، تقارير التحديثات، والحدود اللي تقدر تغيّرها.

### روتين التحديثات الشهري — وإيه اللي محتاج موافقتك
1. **مرة كل شهر** (يوم 1 الساعة 4 الفجر، تقدر تغيّره) البرنامج يشوف هل فيه إصدار جديد من ERPNext / Frappe / HRMS نسخة 16.
2. **كل يوم** يبص بسرعة: لو فيه **إصلاح أمني** جديد يبلّغك على طول (مرة واحدة).
3. يكتبلك **تقرير بالعربي**: عندنا إيه، وفيه إيه جديد، وهل فيه إصلاح أمني.
4. التحديث **يتجرب الأول على المعمل** (نسخة التجربة) بكل الاختبارات.
5. لو نجح، التقرير يقولك "نجح في المعمل - مستني موافقتك" ويظهرلك زرار **"موافق يتطبق بالليل"** أو **"لأ"**.
6. **ولا حاجة بتتطبق على البرنامج الحقيقي لوحدها أبداً.** حتى موافقتك بتتسجل بس؛ التطبيق نفسه بيعمله شخص بالليل بعد قفل المحلات، بعد نسخة احتياطية جديدة اتجرب استرجاعها (قرار D-071).
- **ملاحظة "الجديد"** كل شهر: مميزات جديدة في ERPNext، وآخر إصدارات إضافات مجانية بنتابعها (زي print_designer و insights و helpdesk). دي اقتراحات بس، أي إضافة بتتجرب على المعمل الأول.

### المطلوب منك (أسئلة)
- **حدود التنبيه**: موافق على الأرقام دي؟ بطء: ملاحظة من 1.5 ثانية، مشكلة من 4 ثواني. المساحة الفاضية: ملاحظة تحت 20%، مشكلة تحت 10%. الذاكرة: 15% و7%. المهام المجدولة: مشكلة لو مفيش مهمة اشتغلت من 30 دقيقة. الأخطاء: 20 و100 في الساعة. (كلها تقدر تغيّرها من الصفحة.)
- **مين كمان يوصله التنبيه** غيرك؟ (مثلاً بيشوي) — دلوقتي إنت بس.
- **ميعاد فحص التحديثات الشهري**: يوم 1 الساعة 4 الفجر مناسب؟

---

## Part two: technical

### Files
| Part | File |
|---|---|
| Pure rules (thresholds, levels, one alert per problem + recovery, gap, morning line, status file parsing) | `apps/paris_erp/paris_erp/health_logic.py` — tests `tests/paris/test_mon1_health_logic.py` |
| In-app health job, owner page data, settings, delivery | `apps/paris_erp/paris_erp/health.py` |
| Update routine (fetch, report, lanes) | `apps/paris_erp/paris_erp/update_check.py`, pure part `update_check_logic.py` — tests `tests/paris/test_mon1_update_logic.py` |
| Outside watchdog (standard library only) | `scripts/paris_health_watchdog.py` — tests `tests/paris/test_mon1_watchdog.py` |
| Owner page | `/paris-health` (`health.HealthPage`, `public/html/health.html`) |
| Doctypes (no role permissions, owner-only hooks, server-written) | PARIS Health Settings (Single), PARIS Health Event, PARIS Update Report |
| Runtime attacks | `tests/paris/mon1_runtime_attacks.py` (suite `paris_mon1`), lab results `docs/lab/mon1_checks.txt` |

### Checks (health_logic.CHECKS)
`site_up`, `response_ms`, `app_health_age_min` (outside watchdog only); `scheduler_age_min` (max `last_execution` of the enabled Scheduled Job Types: Scheduled Job Log rows exist only for job types that keep a log), `workers` (RQ workers), `queue_wait_s` (oldest queued job), `disk_free_pct`, `ram_free_pct` (`MemAvailable`), `replica_lag_s` (B4), `backup_age_h` (B1), `binlog_age_min` (B3), `failed_jobs_1h` (failed Scheduled Job Log rows + RQ failed registry ended in the last hour), `errors_1h` (Error Log rows), `watchdog_age_min` (the outside watchdog's status file). `max` checks: bad when value >= bad; `min` checks: bad when value <= bad. A reader that raises is `unknown`: shown, never raises nor clears an alert. A check that does not apply (feature off) is `off` and drops any open alert silently.

### Alert rule
`health_logic.step`: raise after `confirm_runs` (default 2) bad runs in a row, recovery note after `confirm_runs` runs that are not bad; nothing in between. Checks owned by B1 / B3 / B4 are never alerted here (their features alert). `gap_event`: when the previous run is `gap_minutes` (default 20) or more ago, one "gap" event (after the fact). Delivery (`health._deliver` / `notify`): PARIS Health Event row, Notification Log for the owner, an owner-only PARIS WhatsApp Message with status **Pending** (written with the morning summary's owner-only writer flag; never sent), the B6 alert e-mail only if the owner switched it on (off by default), a PARIS Audit Log row (`health_alert` / `health_recovered` / `health_gap`, sensitivity owner).

### Outside watchdog
`python3 -I scripts/paris_health_watchdog.py /etc/paris/health_watchdog.ini`, cron every 2 minutes, as an unprivileged user. Config (mode 0600, owned by the user that runs it):
```
[watchdog]
name = paris-main
site_url = https://<site>
site_host = <site>
disk_paths = /, /home/frappe/frappe-bench/sites
heartbeat_file = /home/frappe/frappe-bench/sites/<site>/private/paris_health.hb   ; server host only
status_file = /home/frappe/frappe-bench/sites/<site>/private/paris_health_watchdog.json  ; read by the in-app job
dry_run = 1            ; 0 only at go-live, with [smtp] set up
confirm_runs = 2
; response_warn_ms / response_bad_ms / disk_warn_pct / disk_bad_pct / ram_warn_pct / ram_bad_pct / heartbeat_warn_min / heartbeat_bad_min
[smtp]                 ; optional, the same STARTTLS-verified sender as the B6 monitor (alert_logic.send_mail)
host = ...
to = ...
sender = ...
user = ...
password = ...
```
Every event goes to the outbox (JSON lines, 0600); mail only when `dry_run = 0` and `[smtp]` is ready; a failed mail is retried next run. No secret is written to the state, outbox or status files. On the standby, leave `heartbeat_file` empty (it cannot read the server's file) and keep the B6 monitor (`scripts/paris_alert_monitor.py`) for the database / witness / alert heartbeat. Set `watchdog_expected` in the settings once the watchdog is installed: the in-app job then alerts when its status file is missing or older than 20 minutes.

### Update routine
Hourly scheduler (`update_check.scheduled`, minute 40) → `update_check_logic.due`: monthly from the owner's day and hour (caught up later in the month), else once a day the security look. Fetch: `https://api.github.com/repos/frappe/{frappe,erpnext,hrms}/tags` (versions, authoritative) and `/releases` (notes: security flag = "Security" / CVE / GHSA; `feat:` lines) — public, read-only, no token, 15 s limit, 2 MB cap. Report statuses (D-071): `Waiting for the lab test` → `record_lab_result(name, "pass"|"fail")` (bench console only; the lab is not this server) → `Passed in the lab - waiting for Michael` → `decide` (owner, POST, his page) → `Approved by Michael - to be applied by a person in the night window` / `Rejected by Michael`. There is no apply function and no state after the owner's answer; a static test forbids subprocess / bench / git calls in the routine. A security release found by the monthly report is not reported again by the daily look. A failing monthly fetch is a `Check failed` report (the owner sees it); a failing daily look writes nothing.

The lab test itself (proposed, not built here: it needs a workflow change, which Duet may not make): a throwaway compose project (never the shared lab) built with the new tags, then the full regression (paris-features, paris-erp, paris-pos-api, paris-audit); the result recorded with `record_lab_result`.

### Who
Owner only (`owner.is_owner`; Administrator before an owner is designated, D-033). Doctypes have no role permissions; `has_permission` / `query_conditions` hooks; `before_request` / `after_auth` refuse any request naming the three doctypes by anyone else (Administrator once an owner is designated, D-036); DocShare refused; controllers refuse a write without the server flag and every delete. Settings saved only through `save_settings` (POST, owner, owner session when the access guard enforces, PARIS Audit Log `limit_change` with before / after); `probe_url` is `http(s)://host[:port]` only.
