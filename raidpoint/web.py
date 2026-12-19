"""/dev/raid web panel (PWA) for the phone and any browser: projects, live agent screens, tasks and the night shift,
team chat, approvals and Satela deploys, with big touch targets.

    devraid web [--port 8115] [--no-auth]

Serves on 127.0.0.1 only. In production Caddy maps https://dashboard.satela.com.br/raid/* here, so the browser
sends the Satela session cookie (Google login) and every request is checked against Satela: the cookie must open the
admin-only /console/ page ([web] auth_url). Not logged in -> Satela's login page; logged in but not an admin -> 403.
--no-auth is for trying it on your own machine (loopback only). Writes need the X-Raid header (no cross-site forms).
A paired phone (the Android launcher) uses /api/phone/* with its own token instead (phone.py, docs/phone-api.md).
Stdlib only; the page is the Svelte app in webapp/, compiled into raidpoint/webui (committed, so no Node is needed
here). Live terminals: GET /api/term upgrades to a WebSocket that streams the bytes of a real tmux client of the
pane's window (a private grouped session attached with ignore-size: the PC's view and the agent's size never change)."""
import base64, hashlib, hmac, json, mimetypes, os, re, struct, subprocess, sys, threading, time, urllib.error, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import core, files

UI = Path(__file__).resolve().parent / "webui"
PREFIX = "/raid"
WORKER = "worker"
AI_CLIS = {"claude", "codex", "opencode", "agy", "gemini", "aider", "cursor-agent", "raidpoint", "devraid", "ollama"}
KEYS = {"enter": "Enter", "esc": "Escape", "up": "Up", "down": "Down", "left": "Left", "right": "Right", "tab": "Tab",
        "ctrl-c": "C-c", "backspace": "BSpace", "y": "y", "n": "n", **{str(i): str(i) for i in range(10)}}
MAX_TEXT = 4000                 # text typed straight into a pane
MAX_MSG = core.TEAM_MAX         # a message to the channel, a chat or a task (a long one reaches a leader as a file)
MAX_BODY = 64_000
MAX_UPLOAD = files.MAX_UPLOAD                    # bytes of one file sent raw (base64 inside JSON: files.MAX_JSON_UPLOAD)
FILE_CSP = "default-src 'none'; sandbox"         # an uploaded file opened by itself can run nothing
CSP = ("default-src 'self'; img-src 'self' data: blob: https:; style-src 'self'; script-src 'self'; connect-src 'self'; "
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

def _with_faces(rows):
    """the overview's rows + how to draw each leader (its profile)"""
    from . import profiles
    saved = profiles._load()
    for r in rows: r["face"] = profiles.get("@" + r["alias"], saved)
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
    from . import review                                                        # diff comments, variants, notifications
    if path.startswith("/api/phone/"):                                          # the owner's side of paired phones
        from . import phone
        if path == "/api/phone/pair": return phone.create_code(b.get("name"), b.get("ttl_min", phone.TTL_MIN))
        if path == "/api/phone/devices/revoke":
            if not phone.revoke(b.get("id")): raise LookupError("not found")
            return {"ok": True}
        raise LookupError("not found")
    if path in review.WEB_POST: return review.web_post(path, b, _proj)
    if path == "/api/pr-action":                                                # the logged-in person: Kleber
        from . import prs
        return prs.act(str(b.get("project", "")), b.get("number"), b.get("action"), core.HUMAN, b.get("comment", ""))
    if path == "/api/approvals/decide":                                         # Approve / Decline: @root/@home or a PC worker
        from . import crew
        if not crew.is_human(): raise PermissionError("only Kleber can approve or decline")
        if not isinstance(b.get("approve"), bool): raise ValueError("approve must be true or false")
        return {"ok": True, "status": crew.decide(str(b.get("id", "")), b["approve"])["status"]}
    if path == "/api/models":                                                   # Kleber: which model everybody uses
        from . import crew, models
        if not crew.is_human(): raise PermissionError("only Kleber can change the models")
        if b.get("mode"): models.set_mode(b["mode"])
        else: models.set_tier(str(b.get("tier", "")), b.get("link"), str(b.get("project") or "") or None)
        return {"ok": True, **models.view()}
    if path == "/api/kanban/move":                                              # Kleber only (kanban.move refuses agents)
        from . import kanban
        return {"ok": True, "task": kanban.move(str(b.get("project", "")), str(b.get("id", "")), str(b.get("status", "")), core.HUMAN)}
    p = _proj(str(b.get("project", ""))) if path not in ("/api/approve", "/api/chat", "/api/upload", "/api/transcribe", "/api/polish") else None
    if path == "/api/envs":                                                     # Kleber adds or removes a secret / app env var
        from . import crew, webenv
        if not crew.is_human(): raise PermissionError("only Kleber can change secrets")
        return webenv.change(p, b)
    if path == "/api/inbox/force":                                              # Send now on a queued message
        from . import crew
        return {"ok": True, **crew.force_send(p, str(b.get("id") or "") or None, stop=b.get("stop") is True)}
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
        t = core.task_add(p, str(b.get("title", "")), core.HUMAN, str(b.get("detail", ""))); return {"ok": True, "task": t}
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
        to = str(b.get("to") or "all").strip() or "all"; text = core.clip(str(b.get("text", "")), MAX_MSG)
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
        return {"ok": True, "result": crew.chat(ch, core.clip(str(b.get("text", "")), MAX_MSG), core.HUMAN, force=b.get("force") is True, reply_to=b.get("reply_to"))}
    if path == "/api/upload":
        ch = files.scope_of(str(b.get("project") or b.get("channel") or ""))
        if not ch.startswith("_"): _proj(ch)
        name = str(b.get("name", ""))
        return {"ok": True, **save_body(ch, name, b)}
    if path == "/api/transcribe":                                               # the microphone: speech -> text on the server
        from . import llm
        audio = str(b.get("audio", ""))
        if not audio or len(audio) > 14_000_000: raise ValueError("send 1 s to ~5 min of audio")
        try: base64.b64decode(audio[:64] + "=" * (-len(audio[:64]) % 4), validate=False)
        except Exception: raise ValueError("bad audio")
        wc = core.load_config().get("web") or {}
        return {"ok": True, "text": llm.transcribe(audio, str(b.get("lang") or "pt-BR"), wc.get("stt_model") or llm.STT_MODEL)}
    if path == "/api/polish":                                                   # the finished dictation -> one clear message
        from . import llm
        names = sorted({(v.get("alias") or k) for k, v in core.load_projects().items()
                        if isinstance(v, dict) and not k.startswith("_")})
        return {"ok": True, "text": llm.polish(core.clip(str(b.get("text", "")), MAX_MSG), str(b.get("lang") or "pt-BR"), names)}
    if path == "/api/interrupt":                                                # Esc in the leader's pane: it stops and waits
        from . import live
        return live.interrupt(p)
    if path == "/api/approve":
        r = core.answer_request(str(b.get("id", "")), bool(b.get("ok")))
        if not r: raise ValueError("that request is gone (answered or expired)")
        return {"ok": True}
    raise LookupError("not found")


# ---------------------------------------------------------------- files in the chat (files.py)
def save_upload(p, name, data):
    """a file (base64 or a data: URL) -> the uploads folder of a project or channel (files.save)"""
    return files.save_base64(p, name, data)


def save_body(p, name, b):
    """what _upload_body gave -> saved: the raw body as it arrives, or the base64 of a JSON one"""
    body = b.get("stream")
    if isinstance(body, UploadBody): return files.save_stream(p, name, body, body.size)
    return save_upload(p, name, str(b.get("data", "")))


class UploadBody:
    """the body of a raw upload, read while it is saved (never whole in memory)"""
    def __init__(self, rfile, size):
        self.rfile, self.size, self.left = rfile, size, size

    def read(self, n):
        try: data = self.rfile.read(min(n, self.left))
        except OSError:                                                       # silent too long, or the connection broke
            self.left = 0; raise ValueError("the upload was cut off")
        self.left -= len(data)
        return data

    def drain(self):
        """throw away what was not saved: a client still sending would otherwise never see the error"""
        try:
            while self.left and self.read(files.CHUNK): pass
        except ValueError: pass


# ---------------------------------------------------------------- static files (the Vite build in webui/)
PUBLIC = {"manifest.webmanifest", "icon.svg", "sw.js"}            # the install files; the app itself needs the login
def web_build():
    """the script name of the page being served: an open page that runs another one is old and says so"""
    try: m = re.search(r"index-[\w-]{8}\.js", (UI / "index.html").read_text())
    except OSError: return ""
    return m.group(0) if m else ""

HASHED = re.compile(r"-[A-Za-z0-9_-]{8}\.(js|css|woff2)$")             # Vite's content-hashed names: cached for good

def _static_file(path):
    rel = "index.html" if path in ("", "/") else path.lstrip("/")
    try: f = (UI / rel).resolve()
    except (OSError, ValueError): return None
    if not f.is_relative_to(UI.resolve()): return None                  # ../ tricks
    return f if f.is_file() else None


# ---------------------------------------------------------------- live terminal over a WebSocket
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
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

# ---------------------------------------------------------------- byte-stream terminal (a real tmux client on a pty)
# The micro-batching (8 ms, early flush at 16 KB), the DEC 2026 synchronized-output wrapping and the seq/ACK input
# protocol follow Codeman (MIT, https://github.com/Ark0N/Codeman, src/web/routes/ws-routes.ts); reimplemented here.
TERM_BATCH_S = 0.008                    # output is grouped this long (tmux/Ink redraws arrive in bursts)
TERM_FLUSH_BYTES = 16384                # ... or sent at once when this big
TERM_SIZE_S = 1.0                       # how often the window size and the pane are checked
TERM_HOLD_S = 0.03                      # a possible start of a secret waits at most this long for the rest
TERM_MAX_IN = 16384                     # bytes of one input message
SYNC_ON, SYNC_OFF = b"\x1b[?2026h", b"\x1b[?2026l"
# the pty must be the controlling terminal of the tmux client (or a resize never reaches it as SIGWINCH);
# a tiny exec wrapper does it without preexec_fn, which is unsafe in this threaded server
_CTTY = "import os,sys,fcntl,termios;fcntl.ioctl(0,termios.TIOCSCTTY,0);os.execvp(sys.argv[1],sys.argv[1:])"
_INSEQ = {}                             # browser tab id -> last input seq applied (a re-sent input is never typed twice)
_INSEQ_LOCK = threading.Lock()

def input_once(cid, seq):
    """True the first time (cid, seq) is seen; seqs of a tab only grow. Keeps the last 1000 tabs."""
    with _INSEQ_LOCK:
        if seq <= _INSEQ.get(cid, 0): return False
        _INSEQ.pop(cid, None); _INSEQ[cid] = seq
        while len(_INSEQ) > 1000: _INSEQ.pop(next(iter(_INSEQ)))
        return True

class Redactor:
    """masks the project's secrets in a byte stream with '*' of the same length (the layout stays right). A chunk that
    ends with the start of a secret keeps that tail until the next chunk shows whether it is one (or TERM_HOLD_S)."""
    def __init__(self, values):
        self.vals = sorted({x.encode() for v in values if v for x in (v, v.strip()) if len(x) >= 4}, key=len, reverse=True)
        self.held = b""

    def feed(self, data):
        if not self.vals: return data
        buf = self.held + data
        for v in self.vals: buf = buf.replace(v, b"*" * len(v))
        keep = 0
        for v in self.vals:
            for n in range(min(len(v) - 1, len(buf)), keep, -1):
                if buf.endswith(v[:n]): keep = n; break
        self.held = buf[len(buf) - keep:] if keep else b""
        return buf[:len(buf) - keep] if keep else buf

    def flush(self):
        out, self.held = self.held, b""
        return out

class TermStream:
    """one browser tab's live view of a pane: a private tmux session grouped with the project's (so the tab picks its
    own window without moving the PC's view), attached with ignore-size from a pty whose size follows the window.
    On a server the pane is alone in its window (moved out of a shared one if needed) and the window takes the size the
    browser asks for; on a PC the agent is never resized. Bytes out, bytes in, no process per key."""
    _viewers = {}; _vlock = threading.Lock()                             # (project, window) -> open browser tabs
    def __init__(self, project, pid):
        self.p, self.pid = project, pid
        self.conf = core.load_projects().get(project, {})
        self.view = f"{core.WEB_VIEW_PREFIX}{os.getpid()}-{threading.get_ident()}-{int(time.time() * 1000) % 10**8}"
        self.master = None; self.proc = None; self.size = (0, 0); self.armed = False; self.wid = None
        self.own = core.own_windows(project)
        self.redact = Redactor([core.secret_get(project, s) or "" for s in core.secret_names(project)])

    def window(self):
        """(window id, width, height) of the pane's window, or None when the pane is gone"""
        r = core.run_tmux(self.p, "display-message", "-p", "-t", self.pid, "#{pane_id} #{window_id} #{window_width} #{window_height}")
        f = r.stdout.split()
        if r.returncode != 0 or len(f) < 4 or f[0] != self.pid or not (f[2].isdigit() and f[3].isdigit()): return None
        return f[1], int(f[2]), int(f[3])

    def isolate(self):
        """only this agent on the screen, and the keys go to it (a shared window shows every pane and types into the
        active one, whichever was clicked)"""
        n = core.run_tmux(self.p, "display-message", "-p", "-t", self.pid, "#{window_panes}").stdout.strip()
        if n in ("", "1"): return
        if self.own:
            core.run_tmux(self.p, "break-pane", "-d", "-s", self.pid, "-t", core.tgt(self.p)); core.size_window(self.p, self.pid)
        else: core.run_tmux(self.p, "select-pane", "-t", self.pid)

    def ask_size(self, cols, rows):
        """the browser's own size in characters; False when this machine's windows are not the browser's to resize"""
        if not self.own or not all(isinstance(x, int) and not isinstance(x, bool) for x in (cols, rows)): return False
        cols, rows = max(40, min(cols, 240)), max(10, min(rows, 100))
        if (cols, rows) != self.size: core.size_window(self.p, self.pid, cols, rows, pin=True)
        return True

    def _client_argv(self):
        a = ["-u", "attach-session", "-f", "ignore-size", "-t", f"={self.view}"]
        if self.conf.get("host"):                                        # a remote project: the same, over ssh -t
            return ["ssh", "-t", "-q", "-o", "ControlMaster=auto", "-o", f"ControlPath={core.CM}/cm-%C", "-o", "ControlPersist=120",
                    "-o", "BatchMode=yes", self.conf["host"], core._q(core._remote_tmux(self.conf) + a)]
        return core.TMUX + a

    def open(self):
        import fcntl, termios
        self.isolate()
        win = self.window()
        if not win: raise ValueError("that agent is not open anymore")
        wid, w, h = win
        r = core.run_tmux(self.p, "new-session", "-d", "-s", self.view, "-t", core.sess_t(self.p))
        if r.returncode != 0: raise RuntimeError(r.stderr.strip() or "tmux refused the viewer session")
        for opt in (("status", "off"), ("mouse", "off")): core.run_tmux(self.p, "set-option", "-t", self.view, *opt)
        core.run_tmux(self.p, "select-window", "-t", f"={self.view}:{wid}")
        with self._vlock: self.wid = wid; self._viewers[self.p, wid] = self._viewers.get((self.p, wid), 0) + 1
        self.master, slave = os.openpty()
        self.size = (w, h); fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", h, w, 0, 0))
        env = {**os.environ, "TERM": "xterm-256color"}; env.pop("TMUX", None); env.pop("TMUX_PANE", None)
        try:
            self.proc = subprocess.Popen([sys.executable, "-c", _CTTY, *self._client_argv()], stdin=slave, stdout=slave,
                                         stderr=slave, start_new_session=True, close_fds=True, env=env)
        finally:
            os.close(slave)
        return w, h

    def resize(self, w, h):
        import fcntl, termios
        if (w, h) == self.size or w < 2 or h < 2: return False
        self.size = (w, h)
        try: fcntl.ioctl(self.master, termios.TIOCSWINSZ, struct.pack("HHHH", h, w, 0, 0))
        except OSError: return False
        return True

    def write(self, data):
        while data:
            n = os.write(self.master, data); data = data[n:]

    def pump(self, out, alive):
        """read the pty until the client exits; out(bytes) gets each batch wrapped in DEC 2026 markers"""
        import select
        buf = bytearray(); first = 0.0
        def flush():
            nonlocal buf
            if buf: out(SYNC_ON + bytes(buf) + SYNC_OFF); buf = bytearray()
        while alive():
            now = time.monotonic()
            if buf: wait = max(0.0, first + TERM_BATCH_S - now)
            elif self.redact.held: wait = TERM_HOLD_S
            else: wait = 0.5
            try: ready = select.select([self.master], [], [], wait)[0]
            except (OSError, ValueError): break
            if ready:
                try: data = os.read(self.master, 65536)
                except OSError: data = b""
                if not data: break                                       # EIO: the tmux client is gone
                if not self.armed:                                       # attached: the viewer dies with its client
                    self.armed = True; core.run_tmux(self.p, "set-option", "-t", self.view, "destroy-unattached", "on")
                data = self.redact.feed(data)
                if data:
                    if not buf: first = time.monotonic()
                    buf += data
            elif not buf and self.redact.held:
                buf += self.redact.flush(); first = 0.0
            if buf and (len(buf) >= TERM_FLUSH_BYTES or time.monotonic() - first >= TERM_BATCH_S): flush()
        buf += self.redact.flush(); flush()

    def close(self, pump=None):
        if self.proc and self.proc.poll() is None:
            try: os.killpg(self.proc.pid, 15)
            except OSError: pass
            try: self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                try: os.killpg(self.proc.pid, 9)
                except OSError: pass
                self.proc.wait()
        if pump: pump.join(timeout=3)                                    # it sees EIO and stops before the fd closes
        if self.master is not None:
            try: os.close(self.master)
            except OSError: pass
            self.master = None
        if self.wid:
            with self._vlock:
                left = self._viewers.get((self.p, self.wid), 1) - 1
                if left > 0: self._viewers[self.p, self.wid] = left
                else: self._viewers.pop((self.p, self.wid), None)
            if left <= 0 and self.own: core.size_window(self.p, self.wid)   # a phone's narrow size does not stay behind
            self.wid = None
        core.run_tmux(self.p, "kill-session", "-t", f"={self.view}")


# ---------------------------------------------------------------- HTTP
IDLE_S = 60                                            # a connection silent this long is dropped (slow or gone clients)
LOCAL_HOSTS = ("127.0.0.1", "localhost")
PHONE_KINDS = ("secret", "connector")                  # agents' requests Kleber's own paired phone may answer

def phone_requests():
    """agents' approval requests (a secret for a command, a WhatsApp/calendar send) in the shape of crew.super_pending(),
    so the phone shows them as approval cards too: before, they only showed in the web app and timed out unseen"""
    out = []
    for r in core.pending_requests():
        if r.get("kind") not in PHONE_KINDS: continue
        d = str(r.get("detail", ""))
        why = next((l[len("Purpose: "):] for l in d.splitlines() if l.startswith("Purpose: ")), "")
        out.append({"id": r["id"], "target": "secrets" if r["kind"] == "secret" else (r.get("tool") or "send"),
                    "task": d, "by": str(r.get("who") or "an agent"), "why": why, "minutes": 0, "kind": r["kind"],
                    "ts": r.get("ts", 0), "project": r.get("project", ""),
                    "expires_in": max(0, int(r.get("ts", 0) + float(r.get("timeout") or 120) - time.time()))})
    return out

PHONE_GET = ("/api/phone/projects", "/api/phone/team", "/api/phone/approvals")   # a paired phone's own token (Bearer), never the cookie
PHONE_POST = ("/api/phone/pair/claim", "/api/phone/team", "/api/phone/approvals/decide",   # (claim has no auth at all:
              "/api/phone/upload")                                                         # the code is the proof)

PHONE_GET += ("/api/phone/status", "/api/phone/screen")                          # phone_status.py
PHONE_POST += ("/api/phone/inbox/force",)

class Handler(BaseHTTPRequestHandler):
    server_version = "devraid-web"
    cfg = None; no_auth = False
    timeout = IDLE_S                              # without it anyone could hold threads open by sending nothing

    def log_message(self, fmt, *a):
        if os.environ.get("DEVRAID_WEB_LOG"): sys.stderr.write("web: " + (fmt % a) + "\n")

    def _send(self, code, body=b"", ctype="application/json", extra=None, csp=None):
        if getattr(self, "_gone", False): return                 # the client already hung up: nothing to answer
        try: self._send_raw(code, body, ctype, extra, csp)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):   # phone/browser gave up waiting (e.g. a slow crew.chat): not an error
            self._gone = True; self.close_connection = True

    def _send_raw(self, code, body, ctype, extra, csp):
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
        if self.no_auth:
            if self._host() in LOCAL_HOSTS: return True          # a web page whose name resolves here (DNS rebinding) is not
            self._send(403, {"error": "without login only 127.0.0.1 or localhost"}); return False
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

    def _phone_auth(self):
        """Authorization: Bearer <device token> -> that paired device. Only the PHONE_* routes call this."""
        from . import phone
        scheme, _, token = (self.headers.get("Authorization") or "").partition(" ")
        dev = phone.check_token(token.strip()) if scheme.lower() == "bearer" else None
        if dev: return dev
        self._send(401, {"error": "unpaired"})
        return None

    def _client_address(self):
        """who is asking, for the rate limit: behind Caddy (loopback) the last X-Forwarded-For hop, the one Caddy wrote
        (the earlier ones are whatever the client sent)"""
        ip = self.client_address[0]
        if ip == "127.0.0.1": ip = ",".join(self.headers.get_all("X-Forwarded-For") or []).split(",")[-1].strip() or ip
        return ip

    def _upload_body(self, q):
        """the body of an upload -> {project, name, stream | data}, or None when it was refused (and answered). Either the
        file's own bytes (Content-Type: application/octet-stream, ?project=&name=; a stream, see UploadBody) or JSON
        {project, name, data: base64}. Call it only after the login check, and drain the stream before answering."""
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if ctype not in ("application/json", "application/octet-stream"):       # a cross-site form can't send either
            self._send(415, {"error": "send application/octet-stream or application/json"}); return None
        raw = ctype == "application/octet-stream"
        n = max(0, int(self.headers.get("Content-Length") or 0))
        if n > (MAX_UPLOAD if raw else files.MAX_JSON_UPLOAD * 4 // 3 + 4096):
            self._send(413, {"error": f"too big (max {500 if raw else 25} MB)"}); return None
        self.connection.settimeout(120)                                         # a phone that vanished frees its thread
        q = {k: v for k, v in q.items() if k != "stream"}                       # only a body is ever the file's bytes
        if raw: return {**q, "stream": UploadBody(self.rfile, n)}
        body = self.rfile.read(n)
        if len(body) != n: raise ValueError("the upload was cut off")
        b = json.loads(body or b"{}")
        if not isinstance(b, dict): raise ValueError("bad body")
        b.pop("stream", None)
        return {**q, **b}

    def _drain(self, b):
        body = b.get("stream")
        if isinstance(body, UploadBody): body.drain()

    def _file(self, q):
        """GET /api/file?id=<scope>/<name>: one uploaded file. The web session, or a paired phone's token."""
        phone_side = (self.headers.get("Authorization") or "").lower().startswith("bearer ")
        if not (self._phone_auth() if phone_side else self._auth(True)): return
        try: fd, size, scope, name = files.open_upload(q.get("id", ""))
        except LookupError: return self._send(404, {"error": "not found"})
        with os.fdopen(fd, "rb") as fh:
            from . import crew
            if phone_side and scope.startswith("_") and scope not in (crew.GENERAL, crew.DEPLOY):   # not a phone's channel
                return self._send(404, {"error": "not found"})
            ctype, image = files.content_type(os.pread(fh.fileno(), 16, 0), name)
            safe = re.sub(r"[^A-Za-z0-9._-]+", "_", files.display_name(name))
            try:
                span = files.byte_range(self.headers.get("Range"), size)          # players seek with it
                if span is False:
                    return self._send(416, {"error": "range not satisfiable"}, extra={"Content-Range": f"bytes */{size}"})
                first, last = span or (0, size - 1)
                left = max(0, last - first + 1)
                self.send_response(206 if span else 200)
                for k, v in (("Content-Type", ctype), ("Content-Length", str(left)), ("Accept-Ranges", "bytes"),
                             *((("Content-Range", f"bytes {first}-{last}/{size}"),) if span else ()),
                             ("Content-Disposition", f'{"inline" if image else "attachment"}; filename="{safe}"'),
                             ("Content-Security-Policy", FILE_CSP), ("X-Content-Type-Options", "nosniff"),
                             ("Cross-Origin-Resource-Policy", "same-origin"), ("Referrer-Policy", "same-origin"),
                             ("Cache-Control", "private, max-age=86400")):
                    self.send_header(k, v)
                self.end_headers()
                if self.command == "HEAD": return
                fh.seek(first)
                while left > 0:
                    chunk = fh.read(min(left, 1 << 16))
                    if not chunk: break
                    self.wfile.write(chunk); left -= len(chunk)
            except (BrokenPipeError, ConnectionResetError, TimeoutError):
                self._gone = True; self.close_connection = True

    def _phone_get(self, path, q):
        from . import phone
        try:
            dev = self._phone_auth()
            if not dev: return
            if path == "/api/phone/status":
                from . import phone_status
                return self._send(200, phone_status.status())
            if path == "/api/phone/screen":
                from . import phone_status
                if not phone_status.allow_screen(dev["id"]): return self._send(429, {"error": "too many requests"})
                return self._send(200, phone_status.screen(_proj(phone_status.project_id(q.get("project", ""))), q.get("pane", "")))
            if path == "/api/phone/projects": return self._send(200, {"channels": phone.channels()})
            if path == "/api/phone/approvals":
                from . import crew
                pend = [{**r, "task": crew.pc_card(r["why"], r["task"]), "why": "", "full_task": r["task"]} if r["kind"] == "pc" else r
                        for r in crew.super_pending()]                 # pc card: why first, task shortened
                return self._send(200, {"approvals": pend + phone_requests(), "trust": crew.trusted()})
            ch = phone.channel(q.get("project", ""), _proj)
            return self._send(200, {"messages": phone.messages(ch, q.get("since") or 0, q.get("limit") or 100)})
        except ValueError as e: return self._send(400, {"error": str(e)})
        except Exception as e: return self._send(500, {"error": type(e).__name__})

    def _phone_post(self, path, q):
        from . import crew, phone
        claim = path == "/api/phone/pair/claim"; dev = None
        try:
            if claim:
                if not phone.allow_claim(self._client_address()): return self._send(429, {"error": "too many attempts"})
            else:
                dev = self._phone_auth()
                if not dev: return
            if path == "/api/phone/upload":
                b = self._upload_body(q)
                if b is None: return
                try: r = save_body(phone.channel(str(b.get("project") or ""), _proj), str(b.get("name", "")), b)
                finally: self._drain(b)
                return self._send(200, {"ok": True, **{k: r[k] for k in ("line", "kind", "name", "bytes", "url")}})
            if "application/json" not in (self.headers.get("Content-Type") or ""):     # a cross-site form can't send it
                return self._send(415, {"error": "send application/json"})
            n = max(0, int(self.headers.get("Content-Length") or 0))
            if n > (4096 if claim else MAX_BODY): return self._send(413, {"error": "too big"})
            b = json.loads(self.rfile.read(n) or b"{}")
            if not isinstance(b, dict): raise ValueError("bad body")
            if claim:
                r = phone.claim(b.get("code"), b.get("device"))
                return self._send(200, r) if r else self._send(400, {"error": "invalid or expired code"})
            if path == "/api/phone/approvals/decide":          # Kleber's own paired device: @root/@home, PC worker
                if not isinstance(b.get("approve"), bool): raise ValueError("approve must be true or false")
                rid = str(b.get("id", ""))
                if any(r["id"] == rid for r in phone_requests()):     # an agent's secret / connector request
                    r = core.answer_request(rid, b["approve"], kinds=PHONE_KINDS, by=f"phone: {dev['device']} #{dev['id']}")
                    if not r: raise ValueError("that request is gone (answered or expired)")
                    return self._send(200, {"ok": True, "status": r["status"]})
                r = crew.decide(rid, b["approve"], f" (phone: {dev['device']} #{dev['id']})")
                return self._send(200, {"ok": True, "status": r["status"]})
            if path == "/api/phone/inbox/force":
                from . import phone_status
                return self._send(200, {"ok": True, **phone_status.force(_proj(phone_status.project_id(str(b.get("project", "")))), str(b.get("id") or ""))})
            ch = phone.channel(str(b.get("project", "")), _proj)
            text = core.clip(str(b.get("text") or ""), MAX_MSG)
            if not text: raise ValueError("empty message")
            if not phone.plain_message(text): raise PermissionError("from the phone only /help, /night, /wake, /sleep and /task; other commands and @root/@home only from the web app")
            return self._send(200, {"ok": True, "result": crew.chat(ch, text, core.HUMAN, force=b.get("force") is True, reply_to=b.get("reply_to"))})   # like /api/chat
        except LookupError: return self._send(404, {"error": "not found"})
        except PermissionError as e: return self._send(403, {"error": str(e)})
        except ValueError as e: return self._send(400, {"error": str(e)})
        except Exception as e: return self._send(500, {"error": type(e).__name__})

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
        if path == "/api/file": return self._file(q)
        if path in PHONE_GET: return self._phone_get(path, q)
        if not self._auth(True): return
        try:
            if path == "/api/state": return self._send(200, state())
            if path == "/api/phone/devices":
                from . import phone
                return self._send(200, {"devices": phone.devices()})
            if path in ("/api/kanban", "/api/kanban/task"):                          # the crew's task board
                from . import kanban
                if path == "/api/kanban": return self._send(200, kanban.board(q.get("project") or None, q.get("since") or None))
                return self._send(200, kanban.detail(q.get("project", ""), q.get("id", "")))
            if path == "/api/prs":
                from . import prs
                return self._send(200, prs.fetch())
            if path == "/api/usage":
                return self._send(200, core.usage_view())
            if path == "/api/models":
                from . import models
                return self._send(200, models.view())
            if path == "/api/profiles":
                from . import profiles
                return self._send(200, {"profiles": profiles.all_profiles()})
            if path in ("/api/overview", "/api/feed", "/api/activity"):              # the crew view model (same as the TUI)
                from . import crew
                if path == "/api/overview":
                    from . import heavy, profiles
                    return self._send(200, {"build": web_build(), "heavy": heavy.status(), "projects": _with_faces(_with_live(crew.overview())), "luna": profiles.get(crew.MASTER), "channels": [crew.GENERAL, crew.DEPLOY], "supers": crew.supers(),
                                                                    "requests": core.pending_requests(), "super_requests": [r for r in crew.super_pending() if r["kind"] != "pc"],   # pc: "privileges"
                                                                    "privileges": [{**r, "trust_hours": crew.trust_next(r["project"])}
                                                                                   for r in crew.privileges("pending") if r.get("kind") not in crew.SUPER_KINDS],
                                                                    "trust": crew.trusted()})
                if path == "/api/feed":
                    ch = q.get("channel", "")
                    if ch not in (crew.GENERAL, crew.DEPLOY) and ch not in {crew.super_channel(t) for t in crew.SUPER}: ch = _proj(ch)
                    return self._send(200, {"channel": ch, "cards": crew.feed(ch, float(q.get("since") or 0))})
                return self._send(200, crew.activity(_proj(q.get("project", ""))))
            if path == "/api/live":                                                  # the leader working, live (its transcript)
                from . import live
                return self._send(200, live.events(_proj(q.get("project", "")), q.get("offset") or 0, transcript=q.get("transcript") or None))
            if path == "/api/live/image":                                            # a picture the leader opened
                from . import live
                try: ctype, data = live.image(_proj(q.get("project", "")), q.get("transcript"), q.get("id"), q.get("n") or 0)
                except LookupError: return self._send(404, {"error": "not found"})
                return self._send(200, data, ctype, {"Cache-Control": "private, max-age=86400"}, FILE_CSP)
            if path == "/api/envs":
                from . import webenv
                return self._send(200, webenv.listing(_proj(q.get("project", ""))))
            if path == "/api/project": return self._send(200, project(_proj(q.get("project", ""))))
            if path == "/api/screen": return self._send(200, screen(_proj(q.get("project", "")), q.get("pane", ""), q.get("lines", 120)))
            if path == "/api/deploy-log":
                from . import satela
                p = _proj(q.get("project", "")); app = (core.load_projects().get(p) or {}).get("satela_app")
                if not app or not satela.ID_RE.match(q.get("release", "")): raise ValueError("bad release")
                info, text = satela.deploy_log(app, q["release"], p, tail=100_000)
                return self._send(200, {"info": info, "text": text})
            from . import review                                                    # diff, compare, notifications
            if path in review.WEB_GET: return self._send(200, review.web_get(path, q, _proj))
            return self._send(404, {"error": "not found"})
        except ValueError as e: return self._send(400, {"error": str(e)})
        except Exception as e: return self._send(500, {"error": str(e)[:300]})

    def _terminal(self, q):
        """WebSocket: a live tmux client of the pane's window on a pty (TermStream). Server -> browser: binary frames
        of raw terminal bytes (batched, DEC 2026 wrapped) and JSON {t: hello|size|ia|pong|gone|login}. Browser ->
        server: {t:"in", d, seq, cid} typed straight into the pty and ACKed ({t:"ia", seq}; a re-sent seq is never
        typed twice), {t:"ping"}, {t:"resize", w, h} (the size that fits the browser, see ask_size).
        The login is checked fresh on connect and again every minute; a page from another site can't open it (Origin
        must be this host)."""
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
        ts = TermStream(p, pid)
        try: w, h = ts.open()
        except ValueError as e: ts.close(); return self._send(400, {"error": str(e)})
        except (OSError, RuntimeError) as e: ts.close(); return self._send(500, {"error": str(e)[:300]})
        lock = threading.Lock(); alive = [True]; wake = threading.Event(); pump = None
        def send(obj, op=1):
            data = obj if isinstance(obj, bytes) else json.dumps(obj, ensure_ascii=False).encode()
            with lock: self.wfile.write(_ws_frame(data, op)); self.wfile.flush()
        def stop(): alive[0] = False; wake.set()
        def on_msg(msg):
            t = msg.get("t")
            if t == "ping": send({"t": "pong"}); return
            if t == "resize": ts.ask_size(msg.get("w"), msg.get("h")); wake.set(); return   # then re-sync to the window at once
            if t != "in" or not isinstance(msg.get("d"), str): return
            seq, cid = msg.get("seq"), msg.get("cid")
            tracked = (isinstance(seq, int) and not isinstance(seq, bool) and seq > 0
                       and isinstance(cid, str) and re.fullmatch(r"[\w-]{4,64}", cid) is not None)
            if (not tracked or input_once(cid, seq)) and msg["d"]: ts.write(msg["d"].encode("utf-8")[:TERM_MAX_IN])
            if tracked: send({"t": "ia", "seq": seq})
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
                    if isinstance(msg, dict): on_msg(msg)
            except (OSError, ValueError): pass
            stop()
        def pumper():
            try: ts.pump(lambda b: send(b, 2), lambda: alive[0])
            except OSError: pass
            stop()
        try:
            self.send_response(101); self.send_header("Upgrade", "websocket"); self.send_header("Connection", "Upgrade")
            self.send_header("Sec-WebSocket-Accept", ws_accept(key)); self.end_headers(); self.wfile.flush()
            self.close_connection = True
            self.connection.settimeout(None)                          # a quiet terminal stays open (the page pings)
            send({"t": "hello", "w": w, "h": h})
            threading.Thread(target=reader, daemon=True).start()
            pump = threading.Thread(target=pumper, daemon=True); pump.start()
            checked = time.time()
            while alive[0]:
                wake.wait(TERM_SIZE_S); wake.clear()
                if not alive[0]: continue                                     # -> the else below
                if not self.no_auth and time.time() - checked > TERM_RECHECK_S:
                    checked = time.time()
                    if check_session(self.headers.get("Cookie", ""), self.cfg) != "ok": send({"t": "login"}); break
                win = ts.window()
                if win is None: send({"t": "gone"}); break
                if ts.resize(win[1], win[2]): send({"t": "size", "w": win[1], "h": win[2]})
            else:
                if not pump.is_alive() and ts.window() is None: send({"t": "gone"})   # the session itself was closed
            send(b"", 8)
        except OSError: pass
        finally:
            stop(); ts.close(pump)

    def _whatsapp_webhook(self):
        """inbound WhatsApp: no login (the hub signs the body), this machine only: Caddy also comes from loopback, so
        anything it forwarded (X-Forwarded-*, a public Host) is refused"""
        if (self.client_address[0] not in ("127.0.0.1", "::1") or self._host() not in ("127.0.0.1", "localhost")
                or any(k.lower() in ("forwarded", "x-forwarded-for", "x-forwarded-host", "x-real-ip") for k in self.headers)):
            return self._send(404, {"error": "not found"})
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if not 0 < n <= 256_000: return self._send(413 if n > 0 else 400, {"error": "bad length"})
            from . import connector_tools
            return self._send(*connector_tools.whatsapp_inbound(
                self.headers.get("x-ukari-momento"), self.headers.get("x-ukari-assinatura"), self.rfile.read(n)))
        except ValueError as e: return self._send(400, {"error": str(e)})
        except Exception as e: return self._send(500, {"error": type(e).__name__})

    def do_POST(self):
        path, q = self._path()
        if self.path == "/webhook/whatsapp": return self._whatsapp_webhook()
        if path in PHONE_POST: return self._phone_post(path, q)
        if not self._auth(True, cached=False): return
        ctype = self.headers.get("Content-Type") or ""
        raw_upload = path == "/api/upload" and "application/octet-stream" in ctype
        if self.headers.get("X-Raid") != "1" or not (raw_upload or "application/json" in ctype):
            return self._send(403, {"error": "missing X-Raid header"})          # a cross-site form can't send these
        try:
            if path == "/api/upload":
                b = self._upload_body(q)
                if b is None: return None
                try: r = act(path, b)
                finally: self._drain(b)
                return self._send(200, r)
            n = max(0, int(self.headers.get("Content-Length") or 0))
            cap = 14_100_000 if path == "/api/transcribe" else MAX_BODY
            if n > cap: return self._send(413, {"error": "too big"})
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
    """run the panel at boot as this user (systemd --user; needs linger, like `devraid service install`)"""
    exe = core.APP_ROOT / "bin" / "raidpoint"
    UNIT.parent.mkdir(parents=True, exist_ok=True)
    UNIT.write_text(f"""[Unit]
Description=/dev/raid web panel (PWA, Satela login)
After=network-online.target

[Service]
ExecStart={sys.executable} {exe} web
Restart=on-failure
RestartSec=3
KillMode=process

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
    from . import review
    review.start_push_thread()                                                  # Web Push when something waits for you
    print(f"/dev/raid web panel on http://127.0.0.1:{srv.server_port}{PREFIX}/" + ("  (NO AUTH: this machine only)" if no_auth else
          "  (Satela login; publish it with Caddy: dashboard.satela.com.br/raid/* -> this port)"), flush=True)
    try: srv.serve_forever()
    except KeyboardInterrupt: pass
