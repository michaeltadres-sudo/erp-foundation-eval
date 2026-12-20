"""HELP-1 (D-133 (2), Michael 20 Dec 2026): the short Arabic help of every PARIS screen. Pure (no Frappe import); tested by
tests/paris/test_help1_static.py and, on a real site, tests/paris/help1_runtime_attacks.py. Docs: docs/features/HELP1.md.

- The text of each screen is ONE file, help/<key>.json (title, 2-4 lines, one warning, field hints), so it is easy to change: edit the file,
  nothing else. It is static text: no figure, no name, no document, no link is ever put into it.
- Desk pages, forms and reports take it through Frappe's own server-side include (`{% include "paris_erp/help/<key>.json" %}` inside a
  JavaScript template literal, read by JSON.parse); the shared helper public/js/paris_help.js, included at the top of the same script, draws
  the (؟) button and the right-to-left panel with text only. So the cashier screen carries its help, the exchange help and the helper inside
  its own page script: they work from the screen's offline copy with no server call.
- The public pages (owner home, Ask PARIS, stocktake, advances, cash flow, obligations) are rendered on the server: their HTML holds the
  placeholder {{PARIS_HELP}}, which inject() replaces with html_block(key), HTML-escaped, a <details> element (no script), styled under the
  page's own CSP nonce ({{NONCE}} is replaced by the page afterwards)."""
import html
import json
import os
import re

DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "help")
PLACEHOLDER = "{{PARIS_HELP}}"
KEYS = frozenset({"screen", "kind", "target", "title", "lines", "warning", "fields"})
KINDS = frozenset({"page", "dialog", "www", "form", "report"})
ALLOWED_LATIN = frozenset({"PARIS"})
DIGITS_ALLOWED = 2
_KEY = re.compile(r"^[a-z0-9_]{2,60}$")
_ARABIC = re.compile(r"[\u0600-\u06FF]")
_LINK = re.compile(r"https?:|www\.|://|\.com\b|\.html\b|/desk|/app\b", re.I)
_DIGIT = re.compile(r"[0-9\u0660-\u0669\u06F0-\u06F9]")
_BAD = ("<", ">", "\\", "`", "$", "{", "}", "&", "%", "@", "/")

CSS = (".paris-help{position:fixed;left:12px;bottom:12px;z-index:60;font-family:inherit}"
       ".paris-help>summary{list-style:none;cursor:pointer;width:44px;height:44px;border-radius:50%;background:#0b3d91;color:#fff;font-size:24px;"
       "font-weight:700;display:flex;align-items:center;justify-content:center;box-shadow:0 2px 6px rgba(0,0,0,.25)}"
       ".paris-help>summary::-webkit-details-marker{display:none}"
       ".paris-help-box{position:fixed;left:10px;right:10px;bottom:64px;max-width:520px;margin:0 auto;max-height:70vh;overflow:auto;background:#fff;"
       "color:#111;border-radius:14px;padding:14px 16px;box-shadow:0 4px 18px rgba(0,0,0,.25);text-align:right;font-size:16px;line-height:1.7}"
       ".paris-help-box ul{margin:8px 0;padding:0 20px 0 0}"
       ".paris-help-warn{background:#fff4e0;border-radius:8px;padding:8px;margin:8px 0;color:#7a4b00}"
       ".paris-help-box dt{font-weight:700;margin-top:6px}.paris-help-box dd{margin:0 0 4px 0;color:#444}")


def path(key):
    if not isinstance(key, str) or not _KEY.match(key):
        raise ValueError("bad help key")
    return os.path.join(DIR, key + ".json")


def load(key):
    with open(path(key), encoding="utf-8") as fh:
        return json.load(fh)


def _texts(doc):
    out = [("title", doc.get("title")), ("warning", doc.get("warning"))]
    out += [(f"line{i}", x) for i, x in enumerate(doc.get("lines") or [])]
    for i, f in enumerate(doc.get("fields") or []):
        f = f if isinstance(f, dict) else {}
        out += [(f"field{i}.label", f.get("label")), (f"field{i}.hint", f.get("hint"))]
    return out


def problems(doc, key=None):
    """What is wrong with one help file (an empty list when it is right): its shape, and text that is plain Arabic with no link, no HTML or
    template mark, no placeholder, no English word (but PARIS) and almost no digit (the help never shows a figure)."""
    out = []
    if not isinstance(doc, dict):
        return ["not an object"]
    if set(doc) != KEYS:
        out.append("keys")
    if key is not None and doc.get("screen") != key:
        out.append("screen")
    if doc.get("kind") not in KINDS:
        out.append("kind")
    lines = doc.get("lines")
    if not isinstance(lines, list) or not 2 <= len(lines) <= 4:
        out.append("lines: 2 to 4")
    fields = doc.get("fields")
    if not isinstance(fields, list) or not 1 <= len(fields) <= 6:
        out.append("fields: 1 to 6")
    digits = 0
    for where, s in _texts(doc):
        if not isinstance(s, str) or not s.strip():
            out.append(f"{where}: empty")
            continue
        if not _ARABIC.search(s):
            out.append(f"{where}: not Arabic")
        if "\n" in s or "\r" in s:
            out.append(f"{where}: more than one line")
        if _LINK.search(s) or any(b in s for b in _BAD):
            out.append(f"{where}: link, path, HTML or template mark")
        if set(re.findall(r"[A-Za-z]+", s)) - ALLOWED_LATIN:
            out.append(f"{where}: English word")
        digits += len(_DIGIT.findall(s))
    if digits > DIGITS_ALLOWED:
        out.append("digits")
    return out


def html_block(key):
    """The help of a public page as HTML: a <details> element (opens with no script), every text escaped, right to left."""
    h = load(key)
    e = html.escape
    parts = ['<details class="paris-help" dir="rtl" lang="ar">',
             '<summary aria-label="شرح الشاشة" title="شرح الشاشة">؟</summary>',
             '<div class="paris-help-box" role="note">',
             f'<b class="paris-help-title">{e(h["title"])}</b>',
             "<ul>" + "".join(f"<li>{e(x)}</li>" for x in h["lines"]) + "</ul>",
             f'<p class="paris-help-warn">تنبيه: {e(h["warning"])}</p>']
    if h.get("fields"):
        parts.append("<dl>" + "".join(f"<dt>{e(f['label'])}</dt><dd>{e(f['hint'])}</dd>" for f in h["fields"]) + "</dl>")
    parts.append("</div></details>")
    parts.append('<style nonce="{{NONCE}}">' + CSS + "</style>")
    return "".join(parts)


def inject(body, key):
    """Put the help of `key` in place of {{PARIS_HELP}} (once). A page without the placeholder is returned unchanged."""
    if PLACEHOLDER not in body:
        return body
    return body.replace(PLACEHOLDER, html_block(key), 1)
