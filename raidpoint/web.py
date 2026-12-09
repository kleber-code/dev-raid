"""/dev/raid web panel (PWA) for the phone and any browser: projects, live agent screens, tasks and the night shift,
team chat, approvals and Satela deploys, with big touch targets.

    raidpoint web [--port 8115] [--no-auth]

Serves on 127.0.0.1 only. In production Caddy maps https://dashboard.satela.com.br/raid/* here, so the browser
sends the Satela session cookie (Google login) and every request is checked against Satela: the cookie must open the
admin-only /console/ page ([web] auth_url). Not logged in -> Satela's login page; logged in but not an admin -> 403.
--no-auth is for trying it on your own machine (loopback only). Writes need the X-Raid header (no cross-site forms).
Stdlib only; the page is the Svelte app in webapp/, compiled into raidpoint/webui (committed, so no Node is needed
here). Live terminals: GET /api/term upgrades to a WebSocket that mirrors one tmux pane (no tmux client is attached)."""
import base64, hashlib, hmac, json, mimetypes, os, re, struct, subprocess, sys, threading, time, urllib.error, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import core

UI = Path(__file__).resolve().parent / "webui"
PREFIX = "/raid"
WORKER = "worker"
AI_CLIS = {"claude", "codex", "opencode", "agy", "gemini", "aider", "cursor-agent", "raidpoint", "ollama"}
KEYS = {"enter": "Enter", "esc": "Escape", "up": "Up", "down": "Down", "left": "Left", "right": "Right", "tab": "Tab",
        "ctrl-c": "C-c", "backspace": "BSpace", "y": "y", "n": "n", **{str(i): str(i) for i in range(10)}}
MAX_TEXT = 4000
MAX_BODY = 64_000
MAX_UPLOAD = 8 * 1024 * 1024                     # bytes of the image itself (the JSON carries it as base64)
CSP = ("default-src 'self'; img-src 'self' data: blob:; style-src 'self'; script-src 'self'; connect-src 'self'; "
       "manifest-src 'self'; worker-src 'self'; frame-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
# the live terminal is its own page in a frame of the app: xterm.js writes inline styles (cell metrics, 24-bit colors),
# so only that page allows them; the app, where every agent message is shown, keeps the strict policy
CSP_TERM = CSP.replace("style-src 'self'", "style-src 'self' 'unsafe-inline'").replace("frame-ancestors 'none'", "frame-ancestors 'self'")
TERM_PAGE = "term.html"


def settings():
    w = core.load_config().get("web") or {}
    return {"auth_url": w.get("auth_url") or "http://127.0.0.1:21660/console/",
            "auth_host": w.get("auth_host") or "dashboard.satela.com.br",
            "login_url": w.get("login_url") or "https://dashboard.satela.com.br/login/?next=/raid/",
            # its own address (an app on the phone): logs in through the Satela host once, then has its own session
            "app_host": (w.get("app_host") or "raid.satela.com.br").lower(),
            "sso_url": w.get("sso_url") or "https://dashboard.satela.com.br/raid/sso",
            "port": int(w.get("port") or 8115)}


# ---------------------------------------------------------------- the app's own session (raid.satela.com.br)
SESSION_COOKIE = "raid_session"
SESSION_DAYS = 7
SSO_SECONDS = 60
KEY = ("raid-point", "WEB_SESSION_KEY")
_USED = {}                         # one-time passes already used: nonce -> expiry
_USED_LOCK = threading.Lock()

def _key():
    k = (core.secret_get(*KEY) or "").strip()
    if not k:
        import secrets as _s
        k = _s.token_urlsafe(32); core.secret_set(KEY[0], KEY[1], k)
    return k.encode()

def rotate_key():
    """log every device out: a new signing key invalidates all sessions and passes"""
    import secrets as _s
    core.secret_set(KEY[0], KEY[1], _s.token_urlsafe(32))

def _sign(kind, seconds):
    import base64, secrets as _s
    payload = base64.urlsafe_b64encode(json.dumps({"k": kind, "exp": int(time.time() + seconds), "n": _s.token_hex(8)}).encode()).decode().rstrip("=")
    mac = hmac.new(_key(), payload.encode(), hashlib.sha256).hexdigest()
    return f"{payload}.{mac}"

def _verify(token, kind):
    """the payload of a valid token of this kind, or None"""
    import base64
    try:
        payload, mac = token.rsplit(".", 1)
        if not hmac.compare_digest(mac, hmac.new(_key(), payload.encode(), hashlib.sha256).hexdigest()): return None
        d = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except Exception:
        return None
    return d if d.get("k") == kind and d.get("exp", 0) > time.time() else None

def _use_once(nonce, exp):
    now = time.time()
    with _USED_LOCK:
        for n in [n for n, e in _USED.items() if e < now]: _USED.pop(n, None)
        if nonce in _USED: return False
        _USED[nonce] = exp; return True

def _cookie(header, name):
    for part in (header or "").split(";"):
        k, _, v = part.strip().partition("=")
        if k == name: return v
    return ""


# ---------------------------------------------------------------- auth: the Satela session must be an admin's
_AUTH = {}                       # sha256(cookie) -> (verdict, expires)
_AUTH_LOCK = threading.Lock()

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k): return None

def check_session(cookie, cfg, cached=True):
    """'ok' | 'login' (no valid session) | 'forbidden' (logged in, not an admin) | 'error'.
    cached=False (every action that changes something) asks Satela again, so a logout counts at once."""
    if not cookie: return "login"
    key = hashlib.sha256(cookie.encode()).hexdigest()
    with _AUTH_LOCK:
        hit = _AUTH.get(key)
        if cached and hit and hit[1] > time.time(): return hit[0]
    req = urllib.request.Request(cfg["auth_url"], headers={"Cookie": cookie, "Host": cfg["auth_host"],
                                                           "User-Agent": "devraid-web", "X-Forwarded-Proto": "https"})
    loc = ""
    try:
        code = urllib.request.build_opener(_NoRedirect).open(req, timeout=8).status
    except urllib.error.HTTPError as e:
        code, loc = e.code, e.headers.get("Location", "")
    except Exception:
        return "error"
    if code == 200: verdict = "ok"                         # only the console itself opening means admin
    elif code == 401 or 300 <= code < 400: verdict = "login"   # (a redirect is never trusted as a pass)
    else: verdict = "forbidden"                            # the console answers 404 to non-admins
    with _AUTH_LOCK:
        _AUTH[key] = (verdict, time.time() + (60 if verdict == "ok" else 10))
        if len(_AUTH) > 500: _AUTH.clear()
    return verdict


# ---------------------------------------------------------------- data
def _projects():
    db = core.load_projects()
    return [n for n in core.ordered_projects() if isinstance(db.get(n), dict) and not db[n].get("host") and not n.startswith("_")]

def _proj(name):
    if name not in _projects(): raise ValueError("unknown project")
    return name

def _panes(p):
    if core.sess(p) not in core.alive(): return []
    live = core.live_agents(p); presets = {a["name"].lower() for a in core.agents_cfg() if a.get("cmd")}
    out = []
    for x in core.list_panes(p):
        agent = x["cmd"] not in core.SHELLS and (x["id"] in live or x["title"].lower() in presets or x["cmd"] in AI_CLIS
                                                 or x["title"].startswith(core.WORKER_PREFIX) or x["title"] == WORKER)
        out.append({"id": x["id"], "title": x["title"], "cmd": x["cmd"], "agent": agent, "busy": x["idle_s"] < 4})
    return out

def _pane(p, pid, agent_only=True):
    pn = next((x for x in _panes(p) if x["id"] == pid), None)
    if not pn: raise ValueError("that agent is not open anymore")
    if agent_only and not pn["agent"]: raise ValueError("that pane is a terminal, not an agent (text would run as a command)")
    return pn

_DEPLOYS = {}                    # app -> (time, releases | error string)

def _deploys(p, app):
    from . import satela
    t, v = _DEPLOYS.get(app, (0, None))
    if time.time() - t > 30:
        try: v = satela.releases(app, p)
        except Exception as e: v = str(e)
        _DEPLOYS[app] = (time.time(), v)
    return v

def _with_live(rows):
    """the overview's rows + what each leader is doing from its transcript (working | question | waiting | idle | none)"""
    from . import live
    for r in rows:
        try: r["live"] = live.state(r["project"])
        except Exception: r["live"] = "none"
    return rows

def state():
    on = core.alive(); out = []
    for n in _projects():
        out.append({"name": n, "on": core.sess(n) in on,
                    "tasks_open": len([t for t in core.task_list(n) if t["status"] in ("todo", "doing")]),
                    "app": (core.load_projects().get(n) or {}).get("satela_app")})
    return {"host": os.uname().nodename, "projects": out, "requests": core.pending_requests(),
            "presets": [{"name": a["name"], "terminal": not a.get("cmd")} for a in core.agents_cfg()],
            "plan": {k: v.get("used_percentage") for k, v in (core.plan_status() or {}).items() if isinstance(v, dict)}}

def project(p):
    panes = _panes(p); app = (core.load_projects().get(p) or {}).get("satela_app")
    g = core.git_detail_cached(core.pdir(p), ttl=30) if os.path.isdir(core.pdir(p) or "") else None
    dep = _deploys(p, app) if app else None
    return {"name": p, "on": core.sess(p) in core.alive(), "panes": panes, "tasks": core.task_list(p),
            "team": core.team_read(p, limit=150), "night": any(x["title"] == WORKER for x in panes),
            "branch": (g or {}).get("branch"), "dirty": (g or {}).get("dirty"), "app": app,
            "deploys": dep if isinstance(dep, list) else None, "deploys_error": dep if isinstance(dep, str) else None}

def screen(p, pid, lines=120):
    _pane(p, pid, agent_only=False)
    txt = core.run_tmux(p, "capture-pane", "-p", "-J", "-t", pid, "-S", f"-{max(20, min(int(lines), 2000))}").stdout
    vals = [core.secret_get(p, s) or "" for s in core.secret_names(p)]
    return {"text": core.redact(txt.rstrip("\n"), vals)}


# ---------------------------------------------------------------- actions (POST)
def _night_cmd(p, agent):
    return core._q([sys.executable, str(core.APP_ROOT / "bin" / "raidpoint"), "work", p, "--agent", agent, "--parallel", "2"])

def act(path, b):
    p = _proj(str(b.get("project", ""))) if path not in ("/api/approve", "/api/chat", "/api/upload", "/api/transcribe") else None
    if path == "/api/send":
        text = str(b.get("text", "")).strip()[:MAX_TEXT]
        if not text: raise ValueError("empty message")
        pn = _pane(p, str(b.get("pane", ""))); core.type_into(p, pn["id"], " ".join(text.split()))
        return {"ok": True}
    if path == "/api/key":
        k = KEYS.get(str(b.get("key", "")))
        if not k: raise ValueError("unknown key")
        pn = _pane(p, str(b.get("pane", ""))); core.run_tmux(p, "send-keys", "-t", pn["id"], k); return {"ok": True}
    if path == "/api/start":
        return {"ok": True, "status": dict(core.up([p])).get(p)}
    if path == "/api/spawn":
        from . import tools
        presets = {a["name"]: a for a in core.agents_cfg()}
        ag = presets.get(str(b.get("agent", "")))
        if not ag: raise ValueError("unknown agent")
        if core.sess(p) not in core.alive(): core.up([p])
        if not ag.get("cmd"): raise ValueError("terminals can't be opened from the web panel")
        r = tools.t_spawn_agent({"project": p, "agent": ag["name"], "worktree": bool(b.get("worktree")),
                                 "prompt": str(b.get("prompt", ""))[:MAX_TEXT]})
        if r.get("error"): raise ValueError(r["error"])
        return {"ok": True, "pane": r.get("pane")}
    if path == "/api/close":
        pn = _pane(p, str(b.get("pane", "")), agent_only=False); core.run_tmux(p, "kill-pane", "-t", pn["id"]); return {"ok": True}
    if path == "/api/task":
        t = core.task_add(p, str(b.get("title", "")), core.HUMAN, str(b.get("detail", ""))[:MAX_TEXT]); return {"ok": True, "task": t}
    if path == "/api/task/delete":
        return {"ok": core.task_rm(p, str(b.get("id", "")))}
    if path == "/api/night":
        pn = next((x for x in _panes(p) if x["title"] == WORKER), None)
        if b.get("on"):
            if pn: return {"ok": True}
            agent = str(b.get("agent") or "Claude")
            if agent not in {a["name"] for a in core.agents_cfg() if a.get("cmd")}: raise ValueError("unknown agent")
            if core.sess(p) not in core.alive(): core.up([p])
            pid, _, err = core.spawn_pane(p, WORKER, _night_cmd(p, agent))
            if err: raise ValueError(err)
        elif pn: core.run_tmux(p, "kill-pane", "-t", pn["id"])
        return {"ok": True}
    if path == "/api/team":
        to = str(b.get("to") or "all").strip() or "all"; text = str(b.get("text", "")).strip()[:MAX_TEXT]
        core.team_post(p, core.HUMAN, to, text)
        if to != "all":
            pn = next((x for x in _panes(p) if x["title"] == to and x["agent"]), None)
            if pn: core.type_into(p, pn["id"], " ".join(f"[team message from human] {text}".split()))
        return {"ok": True}
    if path == "/api/redeploy":
        from . import satela
        app = (core.load_projects().get(p) or {}).get("satela_app")
        if not app: raise ValueError("this project is not linked to a Satela app")
        satela.call("POST", f"/apps/{app}/redeploy", {}, project=p); _DEPLOYS.pop(app, None); return {"ok": True}
    if path == "/api/rollback":
        from . import satela
        app = (core.load_projects().get(p) or {}).get("satela_app"); rid = str(b.get("release", ""))
        if not app or not satela.ID_RE.match(rid): raise ValueError("bad release")
        satela.call("POST", f"/apps/{app}/rollback", {"release": rid}, project=p); _DEPLOYS.pop(app, None); return {"ok": True}
    if path == "/api/chat":                                                     # one line typed in a channel (crew.chat)
        from . import crew
        ch = str(b.get("channel", ""))
        if ch not in (crew.GENERAL, crew.DEPLOY, crew.TASKS) and ch not in {crew.super_channel(t) for t in crew.SUPER}: ch = _proj(ch)
        return {"ok": True, "result": crew.chat(ch, str(b.get("text", ""))[:MAX_TEXT], core.HUMAN)}
    if path == "/api/upload":
        return {"ok": True, **save_upload(_proj(str(b.get("project", ""))), str(b.get("name", "")), str(b.get("data", "")))}
    if path == "/api/transcribe":                                               # the microphone: speech -> text on the server
        from . import llm
        audio = str(b.get("audio", ""))
        if not audio or len(audio) > 14_000_000: raise ValueError("send 1 s to ~5 min of audio")
        try: base64.b64decode(audio[:64] + "=" * (-len(audio[:64]) % 4), validate=False)
        except Exception: raise ValueError("bad audio")
        wc = core.load_config().get("web") or {}
        model = wc.get("stt_model") or llm.STT_MODEL
        fast = wc.get("stt_fast_model") or llm.STT_FAST_MODEL                     # live pieces: speed matters
        names = sorted({(v.get("alias") or k) for k, v in core.load_projects().items()
                        if isinstance(v, dict) and not k.startswith("_")})        # cheap: no tmux calls per piece
        lang = str(b.get("lang") or "pt-BR")
        if b.get("fast"):
            try: return {"ok": True, "text": llm.transcribe(audio, lang, fast, words=names)}
            except Exception: pass                                                # the fast model failed: the strong one
        return {"ok": True, "text": llm.transcribe(audio, lang, model, words=names)}
    if path == "/api/interrupt":                                                # Esc in the leader's pane: it stops and waits
        from . import live
        return live.interrupt(p)
    if path == "/api/approve":
        r = core.answer_request(str(b.get("id", "")), bool(b.get("ok")))
        if not r: raise ValueError("that request is gone (answered or expired)")
        return {"ok": True}
    raise LookupError("not found")


# ---------------------------------------------------------------- images pasted in the web app
IMAGE_TYPES = ((b"\x89PNG\r\n\x1a\n", "png"), (b"\xff\xd8\xff", "jpg"), (b"GIF87a", "gif"), (b"GIF89a", "gif"))
UPLOADS = Path(".raid") / "uploads"

def image_kind(raw):
    """'png' | 'jpg' | 'gif' | 'webp' from the file's first bytes (never from its name), or None"""
    for magic, kind in IMAGE_TYPES:
        if raw.startswith(magic): return kind
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP": return "webp"
    return None

def save_upload(p, name, data):
    """an image (base64 or a data: URL) -> <project>/.raid/uploads/<timestamp>-<name>.<ext>, never outside the
    project folder. Returns {path (relative to the project), abs, bytes, type}."""
    if data.startswith("data:") and "," in data[:200]: data = data.split(",", 1)[1]
    if len(data) > MAX_UPLOAD * 4 // 3 + 8: raise ValueError("image too big (max 8 MB)")
    try: raw = base64.b64decode(data, validate=True)
    except ValueError: raise ValueError("the image is not valid base64")
    if not raw: raise ValueError("empty image")
    if len(raw) > MAX_UPLOAD: raise ValueError("image too big (max 8 MB)")
    kind = image_kind(raw)
    if not kind: raise ValueError("only png, jpg, webp or gif images")
    d = core.pdir(p)
    if not d or not os.path.isdir(d): raise ValueError("this project has no folder here")
    root = Path(d).resolve()
    stem = re.sub(r"[^A-Za-z0-9_-]+", "-", Path(name.replace("\\", "/")).stem).strip("-")[:48] or "image"
    folder = root / UPLOADS
    folder.mkdir(parents=True, exist_ok=True)
    if not folder.resolve().is_relative_to(root): raise ValueError("the uploads folder points outside the project")
    folder = folder.resolve()
    ign = folder / ".gitignore"                                          # never committed into the project by accident
    if not ign.exists(): ign.write_text("*\n")
    stamp = time.strftime("%Y%m%d-%H%M%S")
    for i in range(100):
        f = folder / f"{stamp}{'-' + str(i) if i else ''}-{stem}.{kind}"
        try: fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o644)
        except FileExistsError: continue
        with os.fdopen(fd, "wb") as fh: fh.write(raw)
        return {"path": str(f.relative_to(root)), "abs": str(f), "bytes": len(raw), "type": kind}
    raise ValueError("could not name the file")


# ---------------------------------------------------------------- static files (the Vite build in webui/)
PUBLIC = {"manifest.webmanifest", "icon.svg", "sw.js"}            # the install files; the app itself needs the login
HASHED = re.compile(r"-[A-Za-z0-9_-]{8}\.(js|css|woff2)$")             # Vite's content-hashed names: cached for good

def _static_file(path):
    rel = "index.html" if path in ("", "/") else path.lstrip("/")
    try: f = (UI / rel).resolve()
    except (OSError, ValueError): return None
    if not f.is_relative_to(UI.resolve()): return None                  # ../ tricks
    return f if f.is_file() else None


# ---------------------------------------------------------------- live terminal over a WebSocket
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
TERM_TICK = 0.1                                                        # seconds between screen checks
TERM_RECHECK_S = 60                                                     # the login is asked again this often

def ws_accept(key):
    return base64.b64encode(hashlib.sha1((key + WS_GUID).encode()).digest()).decode()

def _ws_recv(rfile):
    """one client frame -> (opcode, payload), or None when the socket closes or breaks the rules
    (client frames must be masked; at most 1 MB)"""
    h = rfile.read(2)
    if len(h) < 2 or not h[1] & 0x80: return None
    op, ln = h[0] & 0x0F, h[1] & 0x7F
    if ln == 126: ln = struct.unpack(">H", rfile.read(2))[0]
    elif ln == 127: ln = struct.unpack(">Q", rfile.read(8))[0]
    if ln > 1 << 20: return None
    mask = rfile.read(4); data = rfile.read(ln)
    if len(mask) < 4 or len(data) < ln: return None
    if not ln: return op, b""
    k = int.from_bytes((mask * (ln // 4 + 1))[:ln], "big")
    return op, (int.from_bytes(data, "big") ^ k).to_bytes(ln, "big")

def _ws_frame(payload, op=1):
    n = len(payload)
    head = bytes([0x80 | op]) + (bytes([n]) if n < 126 else (bytes([126]) + struct.pack(">H", n) if n < 65536 else bytes([127]) + struct.pack(">Q", n)))
    return head + payload

def pane_screen(p, pid):
    """(header, screen text with colors) of a pane's visible screen as tmux sees it, secrets masked; (None, None) if gone"""
    info = core.run_tmux(p, "display-message", "-p", "-t", pid,
                         "#{pane_width} #{pane_height} #{cursor_x} #{cursor_y} #{cursor_flag} #{pane_dead}").stdout.split()
    if len(info) < 6: return None, None
    scr = core.run_tmux(p, "capture-pane", "-p", "-e", "-N", "-t", pid).stdout
    scr = core.redact(scr, [core.secret_get(p, s) or "" for s in core.secret_names(p)])
    w, h, cx, cy, cf, dead = (int(x) if x.isdigit() else 0 for x in info)
    return {"w": w, "h": h, "cx": cx, "cy": cy, "cursor": cf == 1, "dead": dead == 1}, scr


# ---------------------------------------------------------------- HTTP
class Handler(BaseHTTPRequestHandler):
    server_version = "devraid-web"
    cfg = None; no_auth = False

    def log_message(self, fmt, *a):
        if os.environ.get("DEVRAID_WEB_LOG"): sys.stderr.write("web: " + (fmt % a) + "\n")

    def _send(self, code, body=b"", ctype="application/json", extra=None, csp=None):
        if isinstance(body, (dict, list)): body = json.dumps(body, ensure_ascii=False, default=str).encode()
        elif isinstance(body, str): body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Security-Policy", csp or CSP); self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        if "Cache-Control" not in (extra or {}): self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items(): self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD": self.wfile.write(body)

    def _path(self):
        u = urlsplit(self.path); path = u.path
        if path == PREFIX: path = "/"
        elif path.startswith(PREFIX + "/"): path = path[len(PREFIX):]
        return path, {k: v[0] for k, v in parse_qs(u.query).items()}

    def _host(self):
        return (self.headers.get("Host") or "").split(":")[0].lower()

    def _on_app_host(self):
        return self._host() == self.cfg["app_host"]

    def _auth(self, api, cached=True):
        if self.no_auth: return True
        if self._on_app_host():                                   # raid.satela.com.br: its own signed session
            if _verify(_cookie(self.headers.get("Cookie", ""), SESSION_COOKIE), "sess"): return True
            start = f"https://{self.cfg['app_host']}/auth/start"
            if api: self._send(401, {"error": "login", "login": start})
            else: self._send(302, b"", "text/plain", {"Location": start})
            return False
        v = check_session(self.headers.get("Cookie", ""), self.cfg, cached)
        if v == "ok": return True
        if v == "login":
            if api: self._send(401, {"error": "login", "login": self.cfg["login_url"]})
            else: self._send(302, b"", "text/plain", {"Location": self.cfg["login_url"]})
        else:
            self._send(503 if v == "error" else 403, {"error": "the Satela login could not be checked" if v == "error"
                                                       else "this Satela account is not allowed here"})
        return False

    def do_HEAD(self): self.do_GET()

    def _sso(self, path, q):
        """the login bridge: raid.satela.com.br -> Satela (Google) admin check on the dashboard host -> a one-time pass
        -> the app's own session. Returns True when it answered."""
        app = self.cfg["app_host"]
        if path == "/auth/start" and self._on_app_host():
            self._send(302, b"", "text/plain", {"Location": self.cfg["sso_url"]}); return True
        if path == "/sso" and not self._on_app_host():                # on the Satela host: is this an admin?
            v = check_session(self.headers.get("Cookie", ""), self.cfg, cached=False)
            if v == "login":
                self._send(302, b"", "text/plain", {"Location": "https://" + self.cfg["auth_host"] + "/login/?next=/raid/sso"}); return True
            if v != "ok":
                self._send(403, {"error": "this Satela account is not allowed here"}); return True
            self._send(302, b"", "text/plain", {"Location": f"https://{app}/auth/callback?t={_sign('sso', SSO_SECONDS)}"}); return True
        if path == "/auth/callback" and self._on_app_host():
            d = _verify(q.get("t", ""), "sso")
            if not d or not _use_once(d["n"], d["exp"]):
                self._send(403, {"error": "this login link is invalid, expired or already used: open the app again"}); return True
            cookie = (f"{SESSION_COOKIE}={_sign('sess', SESSION_DAYS * 86400)}; Path=/; Max-Age={SESSION_DAYS * 86400}; "
                      "HttpOnly; Secure; SameSite=Lax")
            self._send(302, b"", "text/plain", {"Location": "/", "Set-Cookie": cookie}); return True
        if path == "/auth/logout" and self._on_app_host():
            self._send(200, "logged out of /dev/raid. Close this tab or open the app again to log in.", "text/plain; charset=utf-8",
                       {"Set-Cookie": f"{SESSION_COOKIE}=; Path=/; Max-Age=0; HttpOnly; Secure; SameSite=Lax"}); return True
        return False

    def do_GET(self):
        path, q = self._path()
        if self._sso(path, q): return
        if not path.startswith("/api/"):
            name = "index.html" if path in ("", "/") else path.lstrip("/")
            if name not in PUBLIC and not self._auth(False): return            # the install files are public, the app is not
            f = _static_file(path)
            if f is None: return self._send(404, {"error": "not found"})
            ctype = {".webmanifest": "application/manifest+json", ".js": "text/javascript; charset=utf-8",
                     ".css": "text/css; charset=utf-8", ".html": "text/html; charset=utf-8", ".svg": "image/svg+xml",
                     ".woff2": "font/woff2"}.get(f.suffix, mimetypes.guess_type(f.name)[0] or "application/octet-stream")
            extra = {"Service-Worker-Allowed": ("/" if self._on_app_host() else PREFIX + "/")} if f.name == "sw.js" else {}
            if HASHED.search(f.name): extra["Cache-Control"] = "private, max-age=31536000, immutable"
            return self._send(200, f.read_bytes(), ctype, extra, CSP_TERM if f.name == TERM_PAGE else None)
        if path == "/api/term": return self._terminal(q)
        if not self._auth(True): return
        try:
            if path == "/api/state": return self._send(200, state())
            if path in ("/api/overview", "/api/feed", "/api/activity"):              # the crew view model (same as the TUI)
                from . import crew
                if path == "/api/overview": return self._send(200, {"projects": _with_live(crew.overview()), "channels": [crew.GENERAL, crew.DEPLOY], "supers": crew.supers(),
                                                                    "requests": core.pending_requests(), "privileges": crew.privileges("pending")})
                if path == "/api/feed":
                    ch = q.get("channel", "")
                    if ch not in (crew.GENERAL, crew.DEPLOY) and ch not in {crew.super_channel(t) for t in crew.SUPER}: ch = _proj(ch)
                    return self._send(200, {"channel": ch, "cards": crew.feed(ch, float(q.get("since") or 0))})
                return self._send(200, crew.activity(_proj(q.get("project", ""))))
            if path == "/api/live":                                                  # the leader working, live (its transcript)
                from . import live
                return self._send(200, live.events(_proj(q.get("project", "")), q.get("offset") or 0, transcript=q.get("transcript") or None))
            if path == "/api/project": return self._send(200, project(_proj(q.get("project", ""))))
            if path == "/api/screen": return self._send(200, screen(_proj(q.get("project", "")), q.get("pane", ""), q.get("lines", 120)))
            if path == "/api/deploy-log":
                from . import satela
                p = _proj(q.get("project", "")); app = (core.load_projects().get(p) or {}).get("satela_app")
                if not app or not satela.ID_RE.match(q.get("release", "")): raise ValueError("bad release")
                info, text = satela.deploy_log(app, q["release"], p, tail=100_000)
                return self._send(200, {"info": info, "text": text})
            return self._send(404, {"error": "not found"})
        except ValueError as e: return self._send(400, {"error": str(e)})
        except Exception as e: return self._send(500, {"error": str(e)[:300]})

    def _terminal(self, q):
        """WebSocket: push the pane's screen (colors + cursor) when it changes; type every byte the browser sends.
        It mirrors tmux and never attaches a client, so the layout seen on the PC never changes. The login is checked
        fresh on connect and again every minute; a page from another site can't open it (Origin must be this host)."""
        if not self._auth(True, cached=False): return
        origin = self.headers.get("Origin", ""); host = self.headers.get("Host", "")
        if (origin or not self.no_auth) and urlsplit(origin).netloc != host:
            return self._send(403, {"error": "cross-site WebSocket refused"})
        try:
            p = _proj(q.get("project", "")); pid = _pane(p, q.get("pane", ""), agent_only=False)["id"]
        except ValueError as e: return self._send(400, {"error": str(e)})
        key = self.headers.get("Sec-WebSocket-Key", "")
        if self.headers.get("Upgrade", "").lower() != "websocket" or not key:
            return self._send(400, {"error": "WebSocket upgrade expected"})
        self.send_response(101); self.send_header("Upgrade", "websocket"); self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", ws_accept(key)); self.end_headers(); self.wfile.flush()
        self.close_connection = True
        lock = threading.Lock(); alive = [True]; wake = threading.Event()
        def send(obj, op=1):
            data = obj if isinstance(obj, bytes) else json.dumps(obj, ensure_ascii=False).encode()
            with lock: self.wfile.write(_ws_frame(data, op)); self.wfile.flush()
        def reader():
            try:
                while alive[0]:
                    fr = _ws_recv(self.rfile)
                    if fr is None or fr[0] == 8: break
                    op, data = fr
                    if op == 9: send(data, 10); continue                         # ping -> pong
                    if op not in (1, 2): continue
                    try: msg = json.loads(data)
                    except ValueError: continue
                    if isinstance(msg, dict) and msg.get("t") == "in" and isinstance(msg.get("d"), str) and msg["d"]:
                        raw = msg["d"].encode("utf-8")[:4096]
                        core.run_tmux(p, "send-keys", "-t", pid, "-H", *[f"{c:02x}" for c in raw])
                        wake.set()
            except (OSError, ValueError): pass
            alive[0] = False; wake.set()
        threading.Thread(target=reader, daemon=True).start()
        last = None; idle = 0; checked = time.time()
        try:
            while alive[0]:
                if not self.no_auth and time.time() - checked > TERM_RECHECK_S:
                    checked = time.time()
                    if check_session(self.headers.get("Cookie", ""), self.cfg) != "ok": send({"t": "login"}); break
                head, scr = pane_screen(p, pid)
                if head is None: send({"t": "gone"}); break
                cur = (scr, head["cx"], head["cy"], head["w"], head["h"], head["cursor"])
                if cur != last:
                    send({"t": "screen", **head, "data": scr}); last = cur; idle = 0
                else:
                    idle += 1
                    if idle % 150 == 0: send({"t": "ping"})                    # keeps proxies from closing a quiet socket
                wake.wait(TERM_TICK); wake.clear()
            send(b"", 8)
        except OSError: pass
        alive[0] = False

    def do_POST(self):
        path, q = self._path()
        if not self._auth(True, cached=False): return
        if self.headers.get("X-Raid") != "1" or "application/json" not in (self.headers.get("Content-Type") or ""):
            return self._send(403, {"error": "missing X-Raid header"})          # a cross-site form can't send these
        try:
            n = max(0, int(self.headers.get("Content-Length") or 0))
            cap = MAX_UPLOAD * 4 // 3 + 4096 if path in ("/api/upload", "/api/transcribe") else MAX_BODY
            if n > cap: return self._send(413, {"error": "too big" + (" (max 8 MB)" if path == "/api/upload" else "")})
            b = json.loads(self.rfile.read(n) or b"{}")
            if not isinstance(b, dict): raise ValueError("bad body")
            if "project" not in b and q.get("project"): b["project"] = q["project"]    # ?project= works too
            return self._send(200, act(path, b))
        except LookupError: return self._send(404, {"error": "not found"})
        except PermissionError as e: return self._send(403, {"error": str(e)})
        except ValueError as e: return self._send(400, {"error": str(e)})
        except Exception as e: return self._send(500, {"error": str(e)[:300]})


def make_server(port=None, no_auth=False, host="127.0.0.1"):
    cfg = settings()
    H = type("H", (Handler,), {"cfg": cfg, "no_auth": no_auth})
    return ThreadingHTTPServer((host, port if port is not None else cfg["port"]), H)

UNIT = Path.home() / ".config" / "systemd" / "user" / "devraid-web.service"

def install_service():
    """run the panel at boot as this user (systemd --user; needs linger, like `raidpoint service install`)"""
    exe = core.APP_ROOT / "bin" / "raidpoint"
    UNIT.parent.mkdir(parents=True, exist_ok=True)
    UNIT.write_text(f"""[Unit]
Description=/dev/raid web panel (PWA, Satela login)
After=network-online.target

[Service]
ExecStart={sys.executable} {exe} web
Restart=on-failure
RestartSec=3

[Install]
WantedBy=default.target
""")
    for a in (["daemon-reload"], ["enable", "--now", "devraid-web.service"], ["restart", "devraid-web.service"]):
        subprocess.run(["systemctl", "--user", *a], check=False)
    print(f"ok: {UNIT.name} running on 127.0.0.1:{settings()['port']}")

def main(argv):
    if argv[:1] == ["logout-all"]:
        rotate_key(); print("every /dev/raid web session and login link is invalid now (new signing key)"); return
    if argv[:2] == ["service", "install"]: return install_service()
    port = None; no_auth = "--no-auth" in argv
    if "--port" in argv: port = int(argv[argv.index("--port") + 1])
    srv = make_server(port, no_auth)
    print(f"/dev/raid web panel on http://127.0.0.1:{srv.server_port}{PREFIX}/" + ("  (NO AUTH: this machine only)" if no_auth else
          "  (Satela login; publish it with Caddy: dashboard.satela.com.br/raid/* -> this port)"), flush=True)
    try: srv.serve_forever()
    except KeyboardInterrupt: pass
