"""/dev/raid web panel (PWA) for the phone and any browser: projects, live agent screens, tasks and the night shift,
team chat, approvals and Satela deploys, with big touch targets.

    raidpoint web [--port 8115] [--no-auth]

Serves on 127.0.0.1 only. In production Caddy maps https://dashboard.satela.com.br/raid/* here, so the browser
sends the Satela session cookie (Google login) and every request is checked against Satela: the cookie must open the
admin-only /console/ page ([web] auth_url). Not logged in -> Satela's login page; logged in but not an admin -> 403.
--no-auth is for trying it on your own machine (loopback only). Writes need the X-Raid header (no cross-site forms).
Stdlib only; the page is plain HTML/JS/CSS in raidpoint/webui."""
import hashlib, json, mimetypes, os, re, subprocess, sys, threading, time, urllib.error, urllib.request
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
CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; connect-src 'self'; "
       "manifest-src 'self'; worker-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")


def settings():
    w = core.load_config().get("web") or {}
    return {"auth_url": w.get("auth_url") or "http://127.0.0.1:21660/console/",
            "auth_host": w.get("auth_host") or "dashboard.satela.com.br",
            "login_url": w.get("login_url") or "https://dashboard.satela.com.br/login/?next=/raid/",
            "port": int(w.get("port") or 8115)}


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
    p = _proj(str(b.get("project", ""))) if path not in ("/api/approve", "/api/chat") else None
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
        if ch not in (crew.GENERAL, crew.DEPLOY, crew.TASKS): ch = _proj(ch)
        return {"ok": True, "result": crew.chat(ch, str(b.get("text", ""))[:MAX_TEXT], core.HUMAN)}
    if path == "/api/approve":
        r = core.answer_request(str(b.get("id", "")), bool(b.get("ok")))
        if not r: raise ValueError("that request is gone (answered or expired)")
        return {"ok": True}
    raise LookupError("not found")


# ---------------------------------------------------------------- HTTP
class Handler(BaseHTTPRequestHandler):
    server_version = "devraid-web"
    cfg = None; no_auth = False

    def log_message(self, fmt, *a):
        if os.environ.get("DEVRAID_WEB_LOG"): sys.stderr.write("web: " + (fmt % a) + "\n")

    def _send(self, code, body=b"", ctype="application/json", extra=None):
        if isinstance(body, (dict, list)): body = json.dumps(body, ensure_ascii=False, default=str).encode()
        elif isinstance(body, str): body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Security-Policy", CSP); self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin"); self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items(): self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD": self.wfile.write(body)

    def _path(self):
        u = urlsplit(self.path); path = u.path
        if path == PREFIX: path = "/"
        elif path.startswith(PREFIX + "/"): path = path[len(PREFIX):]
        return path, {k: v[0] for k, v in parse_qs(u.query).items()}

    def _auth(self, api, cached=True):
        if self.no_auth: return True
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

    def do_GET(self):
        path, q = self._path()
        static = {"/": "index.html", "/app.js": "app.js", "/app.css": "app.css", "/sw.js": "sw.js",
                  "/manifest.webmanifest": "manifest.webmanifest", "/icon.svg": "icon.svg"}
        if path in ("/manifest.webmanifest", "/icon.svg", "/sw.js") or path in static and self._auth(False):
            f = UI / static[path]
            ctype = {"webmanifest": "application/manifest+json", "js": "text/javascript; charset=utf-8"}.get(
                f.suffix.lstrip("."), (mimetypes.guess_type(f.name)[0] or "application/octet-stream") + ("; charset=utf-8" if f.suffix in (".html", ".css") else ""))
            extra = {"Service-Worker-Allowed": PREFIX + "/"} if f.name == "sw.js" else None
            return self._send(200, f.read_bytes(), ctype, extra)
        if path in static: return                                      # _auth already answered
        if not path.startswith("/api/"): return self._send(404, {"error": "not found"})
        if not self._auth(True): return
        try:
            if path == "/api/state": return self._send(200, state())
            if path in ("/api/overview", "/api/feed", "/api/activity"):              # the crew view model (same as the TUI)
                from . import crew
                if path == "/api/overview": return self._send(200, {"projects": crew.overview(), "channels": [crew.GENERAL, crew.DEPLOY],
                                                                    "requests": core.pending_requests(), "privileges": crew.privileges("pending")})
                if path == "/api/feed":
                    ch = q.get("channel", "")
                    if ch not in (crew.GENERAL, crew.DEPLOY): ch = _proj(ch)
                    return self._send(200, {"channel": ch, "cards": crew.feed(ch, float(q.get("since") or 0))})
                return self._send(200, crew.activity(_proj(q.get("project", ""))))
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

    def do_POST(self):
        path, _ = self._path()
        if not self._auth(True, cached=False): return
        if self.headers.get("X-Raid") != "1" or "application/json" not in (self.headers.get("Content-Type") or ""):
            return self._send(403, {"error": "missing X-Raid header"})          # a cross-site form can't send these
        try:
            n = min(int(self.headers.get("Content-Length") or 0), 64_000)
            b = json.loads(self.rfile.read(n) or b"{}")
            if not isinstance(b, dict): raise ValueError("bad body")
            return self._send(200, act(path, b))
        except LookupError: return self._send(404, {"error": "not found"})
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
    if argv[:2] == ["service", "install"]: return install_service()
    port = None; no_auth = "--no-auth" in argv
    if "--port" in argv: port = int(argv[argv.index("--port") + 1])
    srv = make_server(port, no_auth)
    print(f"/dev/raid web panel on http://127.0.0.1:{srv.server_port}{PREFIX}/" + ("  (NO AUTH: this machine only)" if no_auth else
          "  (Satela login; publish it with Caddy: dashboard.satela.com.br/raid/* -> this port)"), flush=True)
    try: srv.serve_forever()
    except KeyboardInterrupt: pass
