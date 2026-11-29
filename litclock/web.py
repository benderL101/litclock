"""The settings page, for a phone or computer on the same network.

Protected by the PIN shown in the knob menu (About) and printed by
`python3 -m litclock --pin`. It is plain HTTP, meant for a home network: do not
forward its port to the internet.
"""
from __future__ import annotations

import html
import ipaddress
import logging
import secrets
import socket
import threading
import time
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from . import fonts as fontlib
from .settings import BY_KEY, SETTINGS, check, read_json, write_json

log = logging.getLogger("litclock.web")

MAX_BODY = 16 * 1024
SESSION_SECONDS = 30 * 24 * 3600
MAX_SESSIONS = 20
MAX_FAILURES, FAILURE_WINDOW = 5, 300
PREVIEW_KEYS = ("text_size", "font", "time_style", "align", "footer_text", "dark_mode", "show_time", "show_date")
ACTIONS = ("next_quote", "refresh", "update", "reset", "wifi_setup", "poweroff")


def load_secrets(path: str) -> dict:
    """The settings page PIN and the setup hotspot password, made on first use."""
    data = read_json(path, {})
    if not isinstance(data, dict):
        data = {}
    changed = False
    if not str(data.get("web_pin", "")).isdigit() or len(data["web_pin"]) != 6:
        data["web_pin"] = f"{secrets.randbelow(10 ** 6):06d}"
        changed = True
    if len(str(data.get("hotspot_password", ""))) < 8:
        alphabet = "abcdefghjkmnpqrstuvwxyz23456789"     # nothing easy to misread
        data["hotspot_password"] = "".join(secrets.choice(alphabet) for _ in range(8))
        changed = True
    if changed:
        write_json(path, data, mode=0o600)
    return data


def parse_value(key: str, text: str):
    """A form field as the right type for its setting. Raises ValueError."""
    setting = BY_KEY[key]
    text = text.strip()
    if setting.kind == "bool":
        if text not in ("on", "off"):
            raise ValueError("must be on or off")
        value = text == "on"
    elif setting.kind == "int":
        value = int(text)
    elif setting.kind == "float":
        value = float(text)
    else:
        value = text[:5] if setting.kind == "time" else text     # drop any seconds
    return check(setting, value)


# ---------------------------------------------------------------------- pages
STYLE = """
:root{color-scheme:light dark;--bg:#f4f2ed;--card:#fff;--ink:#1c1b19;--soft:#68655e;--line:#d9d5cc;--accent:#1f5c4d}
@media (prefers-color-scheme:dark){:root{--bg:#171614;--card:#211f1c;--ink:#ece9e2;--soft:#a39e93;--line:#3a3732;--accent:#7cc4ae}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.45 system-ui,sans-serif}
main{max-width:640px;margin:0 auto;padding:16px}
h1{font:600 24px Georgia,serif;margin:4px 0 14px}
section,fieldset{background:var(--card);border:1px solid var(--line);border-radius:10px;margin:0 0 14px;padding:14px}
legend{font-weight:600;padding:0 4px}
label{display:block;margin:10px 0 3px}
small{display:block;color:var(--soft);margin-top:3px}
input,select{width:100%;font:inherit;padding:9px;border:1px solid var(--line);border-radius:7px;background:var(--bg);color:var(--ink)}
input[type=radio],input[type=checkbox]{width:auto;margin-right:8px}
button{font:inherit;font-weight:600;padding:10px 14px;border-radius:7px;border:1px solid var(--accent);background:var(--accent);color:var(--card);cursor:pointer}
button.quiet{background:transparent;color:var(--accent)}
.row{display:flex;flex-wrap:wrap;gap:8px}
img.screen{width:100%;height:auto;border:8px solid var(--ink);border-radius:6px;background:#fff;display:block}
dl{display:grid;grid-template-columns:auto 1fr;gap:4px 14px;margin:0}
dt{color:var(--soft)}dd{margin:0;overflow-wrap:anywhere}
.note{border-left:4px solid var(--accent);padding:8px 12px;background:var(--card);margin:0 0 14px}
.save{position:sticky;bottom:0;padding:10px 0;background:var(--bg)}
.save button{width:100%}
a{color:var(--accent)}
"""

SCRIPT = """
const form = document.getElementById('settings');
const screen = document.getElementById('preview');
const keys = %s;
let timer;
function refreshPreview() {
  const q = new URLSearchParams();
  for (const k of keys) { const f = form.elements[k]; if (f) q.set(k, f.value); }
  screen.src = '/preview.png?' + q.toString();
}
if (form && screen) {
  form.addEventListener('change', () => { clearTimeout(timer); timer = setTimeout(refreshPreview, 150); });
}
""" % (list(PREVIEW_KEYS),)


def esc(value) -> str:
    return html.escape(str(value), quote=True)


def page(title: str, body: str) -> bytes:
    return (f"<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
            f"<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
            f"<title>{esc(title)}</title><link rel=\"stylesheet\" href=\"/style.css\"></head>"
            f"<body><main>{body}</main><script src=\"/app.js\"></script></body></html>").encode("utf-8")


def login_page(message="") -> bytes:
    note = f"<p class=\"note\">{esc(message)}</p>" if message else ""
    return page("Literature clock", f"""<h1>Literature clock</h1>{note}
<section><form method="post" action="/login">
<label for="pin">PIN</label>
<input id="pin" name="pin" inputmode="numeric" autocomplete="off" required autofocus>
<small>On the clock: press the knob, then "About and settings page".</small>
<p><button>Sign in</button></p></form></section>""")


def control(setting, value) -> str:
    name = esc(setting.key)

    def select(options, current):
        rows = "".join(f"<option value=\"{esc(v)}\"{' selected' if v == current else ''}>{esc(label)}</option>"
                       for v, label in options)
        return f"<select id=\"{name}\" name=\"{name}\">{rows}</select>"

    if setting.kind == "bool":
        field = select((("on", "On"), ("off", "Off")), "on" if value else "off")
    elif setting.kind == "choice":
        field = select(setting.choices, value)
    elif setting.kind == "font":
        names = list(fontlib.available())
        if value not in names:
            names.append(value)
        field = select([(n, n) for n in names], value)
    elif setting.kind == "int":
        field = (f"<input id=\"{name}\" name=\"{name}\" type=\"number\" min=\"{setting.minimum:g}\" "
                 f"max=\"{setting.maximum:g}\" value=\"{esc(value)}\" required>")
    elif setting.kind == "time":
        shown = value.rjust(5, "0") if value else ""
        field = f"<input id=\"{name}\" name=\"{name}\" type=\"time\" value=\"{esc(shown)}\">"
    else:
        field = f"<input id=\"{name}\" name=\"{name}\" value=\"{esc(value)}\" autocapitalize=\"off\">"
    hint = f"<small>{esc(setting.help)}</small>" if setting.help else ""
    return f"<label for=\"{name}\">{esc(setting.label)}</label>{field}{hint}"


def action_button(name, label, token, extra="", quiet=True):
    css = " class=\"quiet\"" if quiet else ""
    return (f"<form method=\"post\" action=\"/action\"><input type=\"hidden\" name=\"token\" value=\"{token}\">"
            f"<input type=\"hidden\" name=\"do\" value=\"{name}\">{extra}<button{css}>{esc(label)}</button></form>")


def main_page(service, token, message="") -> bytes:
    values = service.config.values
    note = f"<p class=\"note\">{esc(message)}</p>" if message else ""
    rows = "".join(f"<dt>{esc(k)}</dt><dd>{esc(v)}</dd>" for k, v in service.status_rows())
    groups = {}
    for setting in SETTINGS:
        if setting.group:
            groups.setdefault(setting.group, []).append(setting)
    fields = "".join(
        f"<fieldset><legend>{esc(group)}</legend>{''.join(control(s, values[s.key]) for s in items)}</fieldset>"
        for group, items in groups.items())
    confirm = "<label><input type=\"checkbox\" name=\"sure\" value=\"yes\" required>Yes, shut the clock down</label>"
    return page("Literature clock", f"""<h1>Literature clock</h1>{note}
<img id="preview" class="screen" src="/preview.png" width="960" height="680" alt="What the clock shows now">
<p><small>Changes appear in this preview straight away, and on the clock when you save.</small></p>
<div class="row">{action_button("next_quote", "Another quote", token)}
{action_button("refresh", "Full refresh", token)}
<a href="/wifi">Wi-Fi settings</a></div>
<form id="settings" method="post" action="/settings">
<input type="hidden" name="token" value="{token}">{fields}
<div class="save"><button>Save settings</button></div></form>
<section><dl>{rows}</dl></section>
<section><div class="row">{action_button("update", "Check for an update now", token)}
{action_button("reset", "Use the settings from GitHub", token)}</div>
<small>"Use the settings from GitHub" forgets every change made on this clock and follows config.toml.</small></section>
<section>{action_button("poweroff", "Shut down", token, extra=confirm)}</section>
<form method="post" action="/logout"><input type="hidden" name="token" value="{token}"><button class="quiet">Sign out</button></form>""")


def wifi_page(service, token, message="") -> bytes:
    networks = service.wifi_networks()
    note = f"<p class=\"note\">{esc(message)}</p>" if message else ""
    listed = "".join(
        f"<label><input type=\"radio\" name=\"ssid\" value=\"{esc(n['name'])}\">{esc(n['name'])} "
        f"({n['signal']}%{'' if n['secure'] else ', no password'}{', in use' if n['in_use'] else ''})</label>"
        for n in networks) or "<p>No networks listed. Type the name below.</p>"
    return page("Wi-Fi", f"""<h1>Wi-Fi</h1>{note}<p><a href="/">Back to settings</a></p>
<section><form method="post" action="/wifi">
<input type="hidden" name="token" value="{token}">{listed}
<label for="other">Or type a network name</label>
<input id="other" name="other" maxlength="32" autocapitalize="off" autocomplete="off">
<label><input type="checkbox" name="hidden" value="yes">This network is hidden</label>
<label for="password">Password</label>
<input id="password" name="password" type="password" maxlength="64" autocomplete="off">
<p><button>Connect</button></p>
<small>The clock may drop off this network while it changes over. Its screen shows what happens: if it cannot
connect during setup, the setup hotspot comes back.</small></form></section>""")


# --------------------------------------------------------------------- server
class WebApp:
    """Sessions and checks. `service` supplies the settings and the actions."""

    def __init__(self, service, pin: str, monotonic=time.monotonic):
        self.service, self.pin, self.monotonic = service, pin, monotonic
        self.sessions = {}                      # cookie -> {"token", "expires"}
        self.failures = []
        self.lock = threading.Lock()

    def sign_in(self, pin: str):
        """(cookie, None) or (None, message)."""
        with self.lock:
            now = self.monotonic()
            self.failures = [t for t in self.failures if now - t < FAILURE_WINDOW]
            if len(self.failures) >= MAX_FAILURES:
                return None, "Too many wrong PINs. Wait five minutes and try again."
            if not secrets.compare_digest(pin.strip().encode(), self.pin.encode()):
                self.failures.append(now)
                return None, "That PIN is not right."
            while len(self.sessions) >= MAX_SESSIONS:
                self.sessions.pop(next(iter(self.sessions)))
            cookie = secrets.token_urlsafe(32)
            self.sessions[cookie] = {"token": secrets.token_urlsafe(24), "expires": now + SESSION_SECONDS}
            return cookie, None

    def session(self, cookie):
        found = self.sessions.get(cookie or "")
        if found and found["expires"] > self.monotonic():
            return found
        return None


def host_allowed(header: str) -> bool:
    """Only an address or this machine's own name, which stops another web site
    from reaching the clock by pointing its own domain at it."""
    host = (header or "").strip().lower()
    if host.startswith("["):
        host = host[1:host.find("]")]
    elif host.count(":") == 1:
        host = host.split(":")[0]
    if not host:
        return False
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        name = socket.gethostname().lower()
        return host in ("localhost", name, name + ".local")


def make_handler(app: WebApp):
    service = app.service

    class Handler(BaseHTTPRequestHandler):
        server_version = "litclock"
        sys_version = ""
        timeout = 20

        def log_message(self, fmt, *args):
            log.debug("%s %s", self.address_string(), fmt % args)

        def send(self, code, body=b"", kind="text/html; charset=utf-8", headers=()):
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "same-origin")
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
            for name, value in headers:
                self.send_header(name, value)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def redirect(self, where, headers=()):
            self.send(303, headers=(("Location", where),) + tuple(headers))

        def current_session(self):
            try:
                jar = SimpleCookie(self.headers.get("Cookie", ""))
            except Exception:
                return None
            return app.session(jar["litclock"].value) if "litclock" in jar else None

        def do_GET(self):
            if not host_allowed(self.headers.get("Host")):
                return self.send(403, b"Use the clock's address.", "text/plain")
            url = urlsplit(self.path)
            query = {k: v[-1] for k, v in parse_qs(url.query).items()}
            if url.path == "/style.css":
                return self.send(200, STYLE.encode(), "text/css; charset=utf-8")
            if url.path == "/app.js":
                return self.send(200, SCRIPT.encode(), "text/javascript; charset=utf-8")
            session = self.current_session()
            if url.path == "/":
                if not session:
                    return self.send(200, login_page())
                service.touch()
                return self.send(200, main_page(service, session["token"], service.take_notice(query.get("note"))))
            if not session:
                return self.redirect("/")
            service.touch()
            if url.path == "/wifi":
                return self.send(200, wifi_page(service, session["token"], service.take_notice(query.get("note"))))
            if url.path == "/preview.png":
                overrides = {}
                for key in PREVIEW_KEYS:
                    if key in query:
                        try:
                            overrides[key] = parse_value(key, query[key])
                        except ValueError:
                            pass
                return self.send(200, service.preview_png(overrides), "image/png")
            return self.send(404, b"Not found", "text/plain")

        do_HEAD = do_GET

        def read_form(self):
            try:
                length = int(self.headers.get("Content-Length", ""))
            except ValueError:
                return None
            if not 0 <= length <= MAX_BODY:
                return None
            data = self.rfile.read(length).decode("utf-8", errors="replace")
            return {k: v[-1] for k, v in parse_qs(data, keep_blank_values=True, max_num_fields=100).items()}

        def do_POST(self):
            host = self.headers.get("Host")
            origin = self.headers.get("Origin")
            if not host_allowed(host) or (origin and origin.lower() != f"http://{host}".lower()):
                return self.send(403, b"Refused.", "text/plain")
            try:
                form = self.read_form()
            except ValueError:
                form = None
            if form is None:
                return self.send(400, b"Bad request.", "text/plain")
            path = urlsplit(self.path).path
            if path == "/login":
                cookie, problem = app.sign_in(form.get("pin", ""))
                if problem:
                    return self.send(403, login_page(problem))
                flags = f"HttpOnly; SameSite=Strict; Path=/; Max-Age={SESSION_SECONDS}"
                return self.redirect("/", (("Set-Cookie", f"litclock={cookie}; {flags}"),))
            session = self.current_session()
            if not session:
                return self.redirect("/")
            if not secrets.compare_digest(form.get("token", "").encode(), session["token"].encode()):
                return self.send(403, b"This page is out of date. Go back and reload it.", "text/plain")
            service.touch()

            if path == "/logout":
                app.sessions = {k: v for k, v in app.sessions.items() if v is not session}
                return self.redirect("/")
            if path == "/settings":
                changes, errors = {}, []
                for key, text in form.items():
                    if key in BY_KEY and BY_KEY[key].group:
                        try:
                            changes[key] = parse_value(key, text)
                        except ValueError as exc:
                            errors.append(f"{BY_KEY[key].label} {exc}")
                if errors:
                    return self.send(400, main_page(service, session["token"], "Not saved. " + "; ".join(errors)))
                try:
                    service.save(changes)
                except (ValueError, OSError) as exc:
                    return self.send(400, main_page(service, session["token"], f"Not saved. {exc}"))
                return self.redirect("/?note=saved")
            if path == "/action":
                do = form.get("do", "")
                if do not in ACTIONS or (do == "poweroff" and form.get("sure") != "yes"):
                    return self.send(400, b"Bad request.", "text/plain")
                service.web_action(do)
                return self.redirect(f"/?note={do}")
            if path == "/wifi":
                ssid = form.get("other", "").strip() or form.get("ssid", "")
                password = form.get("password", "")
                if not 0 < len(ssid.encode()) <= 32 or (password and not 8 <= len(password) <= 64):
                    return self.send(400, wifi_page(service, session["token"],
                                                    "Choose a network. A password is at least 8 characters."))
                service.wifi_connect(ssid, password, form.get("hidden") == "yes")
                return self.redirect("/wifi?note=connecting")
            return self.send(404, b"Not found", "text/plain")

    return Handler


class Server(ThreadingHTTPServer):
    daemon_threads = True


def serve(service, pin: str, port: int, address: str = "0.0.0.0"):
    server = Server((address, port), make_handler(WebApp(service, pin)))
    threading.Thread(target=server.serve_forever, name="web", daemon=True).start()
    return server
