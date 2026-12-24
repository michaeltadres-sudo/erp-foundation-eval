"""TRIAL-HOST: the owner's first password from a phone, on a one-time page (design: paris-erp/trial-first-password-page-design.md, 23 Dec 2026).

  He opens https://<HOST>/first-password . The page shows a 6-digit number. He tells it to Claude; the server thread (signed in on the
  server over SSH) runs   paris-first-password-confirm <number> . Only the browser session that shows that number then gets the form:
  the new password twice (hidden). Saving hands it on standard input to deploy/trial/set_owner_password.sh (the program's own password tool),
  then the page closes for good and this service stops.

  - The number is not a secret and opens nothing by itself: it names one live session, made by one browser, which holds a random cookie.
    Numbers are unique among the live sessions, so a confirmation names exactly one session.
  - Nothing of the password is logged, written to a file, put on a command line or in the environment (stdin only, as set_owner_password.sh).
  - Listens on 127.0.0.1 only; Caddy forwards /first-password* to it only while the open file exists. No JavaScript, no outside resources.
  - Limits: 3 live sessions, 10 new sessions an hour, a session lives 30 minutes, the page closes 24 hours after it was opened.
  - 24 Dec: opened with `sudo paris-cashier-password-open` it sets instead the password of ONE fake cashier, lab.cashier.br1@test.example,
    through set_cashier_password.sh (that user only, refused if it holds any role but PARIS Cashier). Same number, confirmation and limits.
Standard library only. Holds no secret."""
import hashlib
import html
import http.server
import os
import re
import secrets
import shlex
import subprocess
import sys
import threading
import time
import urllib.parse

HOST = "127.0.0.1"
PORT = int(os.environ.get("FP_PORT", "8091"))
REPO = os.environ.get("FP_REPO", os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))
# On the server the service runs as its own user (paris-fp), with no Docker access; the password tool is reached through one sudo rule
# (paris-fp may run set_owner_password.sh as ubuntu, nothing else, the password on standard input). Review of e998d6b M3.
STATE = os.environ.get("FP_STATE", "/var/lib/paris-trial/fp-confirm")          # the confirm channel (group ubuntu, setgid)
OPEN_FLAG = os.environ.get("FP_OPEN_FLAG", "/var/lib/paris-trial/fp/first-password-open")   # holds this opening's secret path part
DONE_MARK = os.environ.get("FP_DONE_MARK", "/var/lib/paris-trial/fp/password-set")
SET_CMD = shlex.split(os.environ.get("FP_SET_CMD", "sudo -n -u ubuntu /usr/bin/bash /home/ubuntu/paris/deploy/trial/set_owner_password.sh"))
# 24 Dec: the same page for ONE fake cashier (lab.cashier.br1@test.example), when the open file's second line is "cashier" (fp_open.sh --cashier).
# Its own tool (set_cashier_password.sh: that user only, and only while it holds no role but PARIS Cashier) and its own done mark.
CASHIER_SET_CMD = shlex.split(os.environ.get("FP_CASHIER_SET_CMD", "sudo -n -u ubuntu /usr/bin/bash /home/ubuntu/paris/deploy/trial/set_cashier_password.sh"))
CASHIER_DONE_MARK = os.environ.get("FP_CASHIER_DONE_MARK", "/var/lib/paris-trial/fp/cashier-password-set")
# review of f2c11d2 (M1, L5): root's turn (fp_open.sh): whose page, the opening id (sha256 of the link's random part), the opening time. The two
# password tools obey it (deploy/trial/fp_guard.sh), not this service's own files; when it is there, this page follows it too, so the page is never
# open when the tool would refuse. The marks below stay this page's own, for what it shows.
TURN = os.environ.get("FP_TURN", "/var/lib/paris-trial/fp-turn/turn")
TARGETS = {
    "owner": {"user": "lab.owner@test.example", "set": SET_CMD, "done": DONE_MARK, "title": "اختيار باسورد النسخة التجريبية",
              "whose": "هيبقى باسورد صاحب البرنامج في النسخة التجريبية.", "after": "ادخل البرنامج دلوقتي بالباسورد الجديد:",
              "closed": "الصفحة دي اتقفلت ومش هتفتح تاني."},
    "cashier": {"user": "lab.cashier.br1@test.example", "set": CASHIER_SET_CMD, "done": CASHIER_DONE_MARK, "title": "اختيار باسورد الكاشير التجريبي",
                "whose": "هيبقى باسورد الكاشير التجريبي للفرع الأول (lab.cashier.br1@test.example)، علشان تجرّب البيع والمرتجع وقفل الوردية.",
                "after": "ادخل بحساب الكاشير بالباسورد الجديد:",
                "closed": "الصفحة دي اتقفلت. لو احتجت تغيّره تاني، Claude يقدر يفتحلك لينك جديد."},          # review of f2c11d2 (L6): it may be opened again
}
CONFIRM = os.path.join(STATE, "confirm")
CONFIRM_RESULT = os.path.join(STATE, "result")
SECURE = os.environ.get("FP_INSECURE_COOKIE") != "1"
MAX_LIVE, MAX_PER_HOUR, SESSION_S, OPEN_S = 3, 10, 30 * 60, 24 * 3600

LOCK = threading.Lock()
SESSIONS = {}          # cookie -> {"number", "csrf", "made", "confirmed"}
MADE = []              # times of new sessions (the hourly limit)
STOP = threading.Event()
STARTED = threading.Event()


def log(event):
    print(f"[first-password {time.strftime('%H:%M:%S')}] {event}", flush=True)       # events only, never a number, cookie or password


def _open_lines():
    try:
        with open(OPEN_FLAG) as f:
            return f.read().split("\n")
    except OSError:
        return None


def target():
    """Whose password this opening sets: the owner (one line in the open file), or the one fake cashier (second line "cashier").
    Anything else opens nothing. The same rule as fp_guard.sh fp_open_target (review of f2c11d2, L5)."""
    lines = _open_lines()
    if lines is None:
        return None
    rest = [x.strip() for x in lines[1:] if x.strip()]
    if not rest:
        return TARGETS["owner"]
    return TARGETS["cashier"] if rest == ["cashier"] else None


def _token():
    lines = _open_lines()
    tok = lines[0].strip() if lines else ""
    return tok if re.fullmatch(r"[A-Za-z0-9_-]{20,}", tok) else None


def turn_agrees(t):
    """True when root's turn is missing (an opening made before it existed: the tools refuse the page's user then anyway), or names this
    target and this opening and is younger than 24 hours."""
    try:
        with open(TURN) as f:
            who, oid, opened = (f.read().split("\n") + ["", "", ""])[:3]
    except FileNotFoundError:
        return True
    except OSError:
        return False
    tok = _token()
    name = "cashier" if t is TARGETS["cashier"] else "owner"
    try:
        age = time.time() - int(opened.strip())
    except ValueError:
        return False
    return (who.strip() == name and tok is not None and oid.strip() == hashlib.sha256(tok.encode()).hexdigest() and -60 <= age < OPEN_S)


def page_path():
    """The page's path for this opening: /first-password/<random part written by fp_open into the open file> (review M1: the path is
    not guessable from the public repository, so nobody can fill the session slots without the link)."""
    lines = _open_lines()
    if lines is None:
        return None
    tok = _token()
    return f"/first-password/{tok}" if tok else None


def is_open():
    t = target()
    if STARTED.is_set() and t is not TGT:
        return False           # the open file now names someone else: this run serves nobody (fp_open stops the service before it rewrites)
    try:
        return (t is not None and (time.time() - os.path.getmtime(OPEN_FLAG)) < OPEN_S and not os.path.exists(t["done"]) and page_path() is not None
                and turn_agrees(t))
    except OSError:
        return False


def close_for_good(why):
    with LOCK:
        SESSIONS.clear()
    try:
        os.remove(OPEN_FLAG)
    except OSError:
        pass
    log(f"closed: {why}")
    STOP.set()


def _prune(now):
    for k in [k for k, s in SESSIONS.items() if now - s["made"] > SESSION_S]:
        del SESSIONS[k]
    MADE[:] = [t for t in MADE if now - t < 3600]


def new_session():
    now = time.time()
    with LOCK:
        _prune(now)
        if len(SESSIONS) >= MAX_LIVE or len(MADE) >= MAX_PER_HOUR or any(s["confirmed"] for s in SESSIONS.values()):
            return None, None
        used = {s["number"] for s in SESSIONS.values()}
        number = None
        while number is None or number in used:
            number = f"{secrets.randbelow(10**6):06d}"
        key = secrets.token_urlsafe(32)
        sess = {"number": number, "csrf": secrets.token_urlsafe(24), "made": now, "confirmed": False, "busy": False}
        SESSIONS[key] = sess
        MADE.append(now)
    log("session made")
    return key, sess


def session_of(cookie_header):
    key = None
    for part in (cookie_header or "").split(";"):
        name, _, value = part.strip().partition("=")
        if name == "fp_sid":
            key = value
    now = time.time()
    with LOCK:
        _prune(now)
        return (key, SESSIONS.get(key)) if key in SESSIONS else (None, None)


def confirm_watch():
    """paris-first-password-confirm writes one number to lab_state/fp_confirm; the session that shows it, and only that one, is confirmed."""
    while not STOP.is_set():
        if not is_open():
            close_for_good("expired or already set")
            break
        try:
            with open(CONFIRM) as f:
                number = f.read().strip()
            os.remove(CONFIRM)
        except OSError:
            number = None
        if number is not None:
            with LOCK:
                _prune(time.time())
                hits = [s for s in SESSIONS.values() if s["number"] == number] if len(number) == 6 and number.isdigit() else []
                if len(hits) == 1:
                    hits[0]["confirmed"] = True
                    for s in SESSIONS.values():             # only the confirmed session stays; the others end
                        if s is not hits[0]:
                            s["made"] = 0
                    _prune(time.time())
            result = "CONFIRMED" if len(hits) == 1 else "NO_SUCH_NUMBER"
            log(f"confirm: {result.lower()}")
            tmp = CONFIRM_RESULT + ".tmp"
            with open(tmp, "w") as f:
                f.write(result + "\n")
            os.replace(tmp, CONFIRM_RESULT)
        STOP.wait(1)


STYLE = """body{font-family:-apple-system,system-ui,sans-serif;margin:0;padding:24px;background:#f6f7f9;color:#111;font-size:19px;line-height:1.6}
main{max-width:460px;margin:0 auto;background:#fff;border-radius:16px;padding:24px;box-shadow:0 1px 4px rgba(0,0,0,.08)}
h1{font-size:23px;margin:0 0 12px}.num{font-size:44px;letter-spacing:8px;font-weight:700;text-align:center;direction:ltr;margin:18px 0}
label{display:block;margin-top:14px}input{width:100%;box-sizing:border-box;font-size:20px;padding:12px;border:1px solid #bbb;border-radius:10px;direction:ltr}
button{margin-top:20px;width:100%;font-size:20px;padding:14px;border:0;border-radius:10px;background:#0a7a3e;color:#fff}
.muted{color:#555;font-size:16px}.bad{color:#b00020}"""


def page(body, refresh=False):
    meta = '<meta http-equiv="refresh" content="4">' if refresh else ""
    return (f'<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<meta name="robots" content="noindex">{meta}<title>باريس: الباسورد</title><style>{STYLE}</style></head><body><main>{body}</main></body></html>')


class Handler(http.server.BaseHTTPRequestHandler):
    server_version = "paris"
    sys_version = ""

    def log_message(self, *args):          # no access log: the URL, cookie or body never reach a log
        pass

    def send(self, code, body, cookie=None):
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
        if cookie:
            self.send_header("Set-Cookie", f"fp_sid={cookie}; Path=/first-password; Max-Age={SESSION_S}; HttpOnly; SameSite=Lax" + ("; Secure" if SECURE else ""))
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def closed(self):
        self.send(404, page("<h1>الصفحة دي اتقفلت</h1><p>الباسورد اتغيّر خلاص، أو وقت الصفحة خلص.</p>"))

    def do_GET(self):
        path = urllib.parse.urlsplit(self.path).path.rstrip("/")
        if not is_open() or path != page_path():
            return self.closed()
        key, s = session_of(self.headers.get("Cookie"))
        if s is None:
            key, s = new_session()
            if key is None:
                return self.send(429, page("<h1>استنى شوية</h1><p>في محاولات كتير دلوقتي. قول لـ Claude يفتحلك لينك جديد.</p>"))
            return self.send(200, self.waiting(s), cookie=key)
        if not s["confirmed"]:
            return self.send(200, self.waiting(s))
        if s.get("done"):
            return self.send(200, page("<h1>تمام، الباسورد اتغيّر</h1>"
                                       '<p><a href="/login" style="font-size:20px">افتح صفحة الدخول</a></p>'))
        return self.send(200, self.form(s))

    @staticmethod
    def waiting(s):
        return page(f"<h1>{html.escape(TGT['title'])}</h1><p>قول الرقم ده لـ Claude:</p>"
                    f'<div class="num">{s["number"][:3]} {s["number"][3:]}</div>'
                    "<p>سيب الصفحة دي مفتوحة. أول ما Claude يأكد الرقم، هتظهرلك خانة الباسورد هنا لوحدها.</p>"
                    '<p class="muted">الرقم لوحده مش بيفتح حاجة لحد غيرك. ماتقولش الباسورد نفسه لحد.</p>', refresh=True)

    @staticmethod
    def form(s, error=""):   # posts to the same (secret) path
        err = f'<p class="bad">{html.escape(error)}</p>' if error else ""
        return page(f"<h1>اختار باسورد جديد</h1><p>12 حرف أو أكتر. {html.escape(TGT['whose'])}</p>" + err +
                    '<form method="post" autocomplete="on">'
                    f'<input type="text" name="username" value="{html.escape(TGT["user"])}" autocomplete="username" readonly '
                    'style="position:absolute;left:-9999px" tabindex="-1" aria-hidden="true">'
                    f'<input type="hidden" name="csrf" value="{html.escape(s["csrf"])}">'
                    '<label>الباسورد<input type="password" name="p1" minlength="12" maxlength="128" required autocomplete="new-password"></label>'
                    '<label>الباسورد تاني<input type="password" name="p2" minlength="12" maxlength="128" required autocomplete="new-password"></label>'
                    "<button type=\"submit\">احفظ</button></form>"
                    '<p class="muted">ماتكتبش الباسورد في أي شات، ولا لـ Claude.</p>')

    def do_POST(self):
        path = urllib.parse.urlsplit(self.path).path.rstrip("/")
        if not is_open() or path != page_path():
            return self.closed()
        key, s = session_of(self.headers.get("Cookie"))
        if s is None or not s["confirmed"]:
            return self.send(403, page("<h1>الرقم لسه ما اتأكدش</h1><p>افتح الصفحة تاني وقول الرقم لـ Claude.</p>"))
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        if n <= 0 or n > 4096 or "application/x-www-form-urlencoded" not in (self.headers.get("Content-Type") or ""):
            return self.send(400, self.form(s, "حصلت مشكلة في الإرسال، جرّب تاني."))
        fields = urllib.parse.parse_qs(self.rfile.read(n).decode("utf-8", "replace"), keep_blank_values=True)
        get = lambda k: (fields.get(k) or [""])[0]
        if not secrets.compare_digest(get("csrf"), s["csrf"]):
            return self.send(403, self.form(s, "حصلت مشكلة في الإرسال، جرّب تاني."))
        p1, p2 = get("p1"), get("p2")
        fields.clear()
        if p1 != p2:
            return self.send(200, self.form(s, "الاتنين مش زي بعض. اكتبهم تاني."))
        if not 12 <= len(p1) <= 128:
            return self.send(200, self.form(s, "لازم 12 حرف أو أكتر."))
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in p1):     # a new line, a NUL (the tool's read would drop it) or any control character
            return self.send(200, self.form(s, "الباسورد فيه حرف مش مسموح."))
        with LOCK:
            if s["busy"] or s.get("done"):
                return self.send(409, page("<h1>لحظة</h1><p>الباسورد بيتحفظ دلوقتي. لو اتحفظ، ادخل من هنا:</p>"
                                           '<p><a href="/login" style="font-size:20px">صفحة الدخول</a></p>', refresh=True))
            s["busy"] = True
        ok = False
        try:
            p = subprocess.run(TGT["set"], input=p1 + "\n", capture_output=True, text=True, encoding="utf-8", timeout=600)
            out = (p.stdout or "").strip().splitlines()[-1:] or [""]
            ok = p.returncode == 0 and out[0].startswith("DONE")
        except Exception:  # noqa: BLE001  (never a traceback: it could hold the password)
            ok = False
        finally:
            p1 = p2 = None
            s["busy"] = False
        if ok:
            with LOCK:
                s["done"] = True                 # no second save, even if the mark below cannot be written
        if not ok:
            log("set: failed")
            return self.send(200, self.form(s, "الباسورد ما اتغيرش، حصلت مشكلة في البرنامج. جرّب تاني بعد دقيقة."))
        try:
            open(TGT["done"], "a").close()
        except OSError:
            pass
        log("set: done")
        self.send(200, page(f"<h1>تمام، الباسورد اتغيّر</h1><p>{html.escape(TGT['after'])}</p>"
                            '<p><a href="/login" style="font-size:20px">افتح صفحة الدخول</a></p>'
                            f'<p class="muted">{html.escape(TGT["closed"])}</p>'))
        threading.Thread(target=close_for_good, args=("password set",), daemon=True).start()     # closes even if the mark could not be written


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):     # never a traceback (it could hold a request's fields)
        log("request error")


TGT = TARGETS["owner"]          # fixed for the life of this service (main), from the open file read at start


def main():
    global TGT
    if not is_open():
        log("not open: nothing to do")
        return 0
    TGT = target()
    STARTED.set()
    log("target: " + ("cashier" if TGT is TARGETS["cashier"] else "owner"))
    os.umask(0o027)
    os.makedirs(STATE, exist_ok=True)
    for f in (CONFIRM, CONFIRM_RESULT):
        try:
            os.remove(f)
        except OSError:
            pass
    srv = Server((HOST, PORT), Handler)
    threading.Thread(target=confirm_watch, daemon=True).start()
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    log("listening on 127.0.0.1")
    STOP.wait()
    time.sleep(1)
    srv.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
