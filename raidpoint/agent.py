"""`devraid agent`: the /dev/raid coding agent. Runs in a terminal (or a /dev/raid pane) with any model on OpenRouter.

  devraid agent [prompt]                 interactive; starts with `prompt` if given
  devraid agent -p "task"                one task, non-interactive (prints the answer and exits)
  devraid agent -c | --resume <id>       continue the last session in this folder / a given session
  devraid agent --model <slug> --mode ask|auto|yolo

Tools: read_file, write_file, edit_file, list_dir, glob, grep, bash, web_fetch, todo_write, plus every tool of the
`raidpoint` MCP server (agents, memory, secrets, CI). Permissions: `ask` asks before writing files, running commands that
are not read-only, and fetching URLs; `auto` edits files inside the working folder without asking; `yolo` never asks.
Key: OPENROUTER_API_KEY, or the machine keyring (`devraid openrouter key`). Settings: [agent] in config.toml.
"""
import difflib, fnmatch, html, json, os, re, shlex, shutil, signal, subprocess, sys, threading, time, uuid
import urllib.error, urllib.parse, urllib.request
from pathlib import Path
from . import core, llm

SESS_DIR = core.DATA / "agent-sessions"
HIST_FILE = core.DATA / "agent_history"
MODELS_CACHE = core.CM / "openrouter-models.json"
MAX_OUT = 30_000                  # chars of one tool result sent to the model
MAX_ROUNDS = 200                  # model <-> tools round trips per user message
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", ".mypy_cache", ".pytest_cache", "dist", "build",
             ".next", ".dart_tool", "target", ".gradle", ".idea"}
SAFE_CMD = re.compile(r"^\s*(ls|cat|head|tail|wc|pwd|rg|grep|find|tree|file|stat|which|echo|date|uname|du|df|"
                      r"git (status|log|diff|show|branch|rev-parse|ls-files|remote -v|blame))\b[^;&|`$><(){}\n\\]*$")
UNSAFE_FIND = re.compile(r"\s-(exec|execdir|ok|okdir|delete|fprint|fprintf|fls)\b")
MODES = ("ask", "auto", "yolo")

# ---------------------------------------------------------------- terminal look
TTY = sys.stdout.isatty()
def _c(code): return (lambda s: f"\x1b[{code}m{s}\x1b[0m") if TTY else (lambda s: s)
DIM, BOLD, RED, GREEN, YELLOW, BLUE, MAGENTA, CYAN = (_c(c) for c in ("2", "1", "31", "32", "33", "34", "35", "36"))
ACCENT = _c("38;5;209")           # Satela ember

def out(s="", end="\n"):
    sys.stdout.write(s + end); sys.stdout.flush()


class Spinner:
    """'thinking' indicator until the first token arrives (only on a terminal)"""
    FRAMES = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
    def __init__(self, label="thinking"):
        self.label, self._stop, self._t = label, threading.Event(), None
    def start(self):
        if not TTY or self._t: return self
        self._stop.clear()
        def run():
            i, t0 = 0, time.time()
            while not self._stop.wait(0.09):
                sys.stdout.write(f"\r{DIM(self.FRAMES[i % 10] + ' ' + self.label + f' {time.time() - t0:.0f}s')}\x1b[K"); sys.stdout.flush(); i += 1
        self._t = threading.Thread(target=run, daemon=True); self._t.start(); return self
    def stop(self):
        if self._t:
            self._stop.set(); self._t.join(); self._t = None
            sys.stdout.write("\r\x1b[K"); sys.stdout.flush()


# ---------------------------------------------------------------- tools
def _clip(s, n=MAX_OUT):
    return s if len(s) <= n else s[:n] + f"\n…[truncated: {len(s) - n} more characters]"

def _schema(props, req=()):
    return {"type": "object", "properties": props, "required": list(req)}

TOOL_SPECS = {
    "read_file": ("Read a text file. Returns numbered lines (`  12\\tcode`). Use offset/limit for big files. "
                  "Always read a file before editing it.",
                  _schema({"path": {"type": "string"}, "offset": {"type": "integer", "description": "first line (1-based)"},
                           "limit": {"type": "integer", "description": "number of lines (default 2000)"}}, ["path"])),
    "write_file": ("Create or overwrite a whole file. For changes to an existing file prefer edit_file. "
                   "An existing file must have been read first.",
                   _schema({"path": {"type": "string"}, "content": {"type": "string"}}, ["path", "content"])),
    "edit_file": ("Replace an exact piece of a file. old_string must match the file exactly (indentation included, no line "
                  "numbers) and appear exactly once unless replace_all=true. Read the file first.",
                  _schema({"path": {"type": "string"}, "old_string": {"type": "string"}, "new_string": {"type": "string"},
                           "replace_all": {"type": "boolean"}}, ["path", "old_string", "new_string"])),
    "list_dir": ("List a directory (folders end with /).", _schema({"path": {"type": "string"}})),
    "glob": ("Find files by name pattern, e.g. '**/*.py' or 'src/**/test_*.ts'. Newest first. Skips .git, node_modules...",
             _schema({"pattern": {"type": "string"}, "path": {"type": "string", "description": "folder to search (default: cwd)"}},
                     ["pattern"])),
    "grep": ("Search file contents with a regular expression (ripgrep when installed). output: 'files' (default), "
             "'content' (matching lines with line numbers) or 'count'.",
             _schema({"pattern": {"type": "string"}, "path": {"type": "string"}, "glob": {"type": "string", "description": "e.g. '*.py'"},
                      "ignore_case": {"type": "boolean"}, "output": {"type": "string", "enum": ["files", "content", "count"]},
                      "context": {"type": "integer", "description": "lines of context (content mode)"}}, ["pattern"])),
    "bash": ("Run a shell command in the working folder (bash). Use it for git, builds, tests, package managers. "
             "Prefer grep/glob/read_file to search and read. Default timeout 120 s (max 600 s). Each call is a fresh shell: "
             "use `cd dir && cmd` when you need another folder.",
             _schema({"command": {"type": "string"}, "timeout": {"type": "integer", "description": "seconds"}}, ["command"])),
    "web_fetch": ("Fetch a URL (http/https) and return its text (HTML is converted to plain text).",
                  _schema({"url": {"type": "string"}}, ["url"])),
    "todo_write": ("Keep a short task list for multi-step work; send the WHOLE list each time. status: pending | in_progress | "
                   "completed. Keep exactly one item in_progress while working.",
                   _schema({"todos": {"type": "array", "items": _schema({"content": {"type": "string"},
                            "status": {"type": "string", "enum": ["pending", "in_progress", "completed"]}}, ["content", "status"])}},
                           ["todos"])),
}


class Tools:
    """the coding tools; `approve(kind, title, detail) -> (ok, note)` decides what needs the human"""
    def __init__(self, cwd, approve, project=None, secrets=()):
        self.cwd, self.approve, self.project = os.path.realpath(cwd), approve, project
        self.read_at = {}                     # path -> mtime when last read (edits need a fresh read)
        self.todos = []
        self.secrets = sorted({x for s in secrets if s for x in (s, s.strip()) if len(x) >= 8}, key=len, reverse=True)

    # ---- helpers
    def path(self, p):
        p = os.path.expanduser(str(p or "."))
        return os.path.realpath(p if os.path.isabs(p) else os.path.join(self.cwd, p))

    def inside(self, p):
        return p == self.cwd or p.startswith(self.cwd + os.sep)

    def mask(self, s):
        for v in self.secrets: s = s.replace(v, "•••")
        return s

    def specs(self, extra=True):
        out = [{"type": "function", "function": {"name": n, "description": d, "parameters": sc}} for n, (d, sc) in TOOL_SPECS.items()]
        if extra:
            from . import tools
            out += [{"type": "function", "function": {"name": n, "description": "[/dev/raid] " + d, "parameters": sc}}
                    for n, (d, sc, _) in tools.TOOLS.items()]
        return out

    def run(self, name, raw_args):
        try: a = json.loads(raw_args or "{}")
        except ValueError: return f"error: arguments are not valid JSON: {raw_args[:200]}"
        if not isinstance(a, dict): return "error: arguments must be a JSON object"
        try:
            fn = getattr(self, "t_" + name, None)
            res = fn(a) if fn else self.raid(name, a)
        except KeyError as e:
            res = f"error: missing argument {e}"
        except Exception as e:
            res = f"error: {type(e).__name__}: {e}"
        return _clip(self.mask(str(res)))

    def raid(self, name, a):
        from . import tools
        if name not in tools.TOOLS: return f"error: unknown tool {name!r}"
        tools.DEFAULT_PROJECT.set(self.project)
        r = tools.mcp_dispatch({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": a}})
        res = (r or {}).get("result") or {}
        return "".join(c.get("text", "") for c in res.get("content", []) if isinstance(c, dict)) or json.dumps(r)

    def _fresh(self, p):
        """an existing file may only be changed after being read, and not changed on disk since"""
        if not os.path.exists(p): return None
        if p not in self.read_at: return f"error: read {p} with read_file before changing it"
        if os.path.getmtime(p) != self.read_at[p]: return f"error: {p} changed on disk since you read it; read it again"
        return None

    # ---- file tools
    def t_read_file(self, a):
        p = self.path(a["path"])
        if os.path.isdir(p): return f"error: {p} is a directory (use list_dir)"
        with open(p, "rb") as f: raw = f.read(20_000_000)
        if b"\x00" in raw[:8000]: return f"error: {p} looks binary ({len(raw)} bytes)"
        lines = raw.decode("utf-8", "replace").split("\n")
        start = max(1, int(a.get("offset") or 1)); end = min(len(lines), start - 1 + max(1, int(a.get("limit") or 2000)))
        self.read_at[p] = os.path.getmtime(p)
        body = "\n".join(f"{i:6}\t{l[:2000]}" for i, l in enumerate(lines[start - 1:end], start))
        more = f"\n…[{len(lines) - end} more lines; use offset={end + 1}]" if end < len(lines) else ""
        return (body or "(empty file)") + more

    def t_write_file(self, a):
        p, content = self.path(a["path"]), a["content"]
        err = self._fresh(p)
        if err: return err
        old = Path(p).read_text(encoding="utf-8", errors="replace") if os.path.exists(p) else None
        detail = _diff(old or "", content, p) if old is not None else "\n".join(content.split("\n")[:20]) + \
                 (f"\n… (+{content.count(chr(10)) - 19} lines)" if content.count("\n") > 20 else "")
        ok, note = self.approve("edit", f"{'Overwrite' if old is not None else 'Create'} {self.rel(p)} ({len(content)} bytes)", detail, p)
        if not ok: return "denied by the user" + (f": {note}" if note else "")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f: f.write(content)
        self.read_at[p] = os.path.getmtime(p)
        return f"ok: wrote {p} ({content.count(chr(10)) + 1} lines)"

    def t_edit_file(self, a):
        p, old, new = self.path(a["path"]), a["old_string"], a["new_string"]
        if not os.path.exists(p): return f"error: {p} does not exist (use write_file to create it)"
        err = self._fresh(p)
        if err: return err
        if old == new: return "error: old_string and new_string are the same"
        text = Path(p).read_text(encoding="utf-8", errors="replace")
        n = text.count(old) if old else 0
        if n == 0: return "error: old_string not found; copy it exactly from read_file output (without the line-number prefix)"
        if n > 1 and not a.get("replace_all"):
            return f"error: old_string appears {n} times; add surrounding context to make it unique, or set replace_all=true"
        res = text.replace(old, new) if a.get("replace_all") else text.replace(old, new, 1)
        ok, note = self.approve("edit", f"Edit {self.rel(p)}", _diff(text, res, p), p)
        if not ok: return "denied by the user" + (f": {note}" if note else "")
        with open(p, "w", encoding="utf-8") as f: f.write(res)
        self.read_at[p] = os.path.getmtime(p)
        return f"ok: {n if a.get('replace_all') else 1} replacement(s) in {p}"

    def t_list_dir(self, a):
        p = self.path(a.get("path"))
        items = sorted(os.scandir(p), key=lambda e: (not e.is_dir(), e.name.lower()))
        return "\n".join(e.name + ("/" if e.is_dir() else "") for e in items[:1000]) or "(empty)"

    def t_glob(self, a):
        base = Path(self.path(a.get("path"))); pat = a["pattern"]
        hits = []
        for f in base.glob(pat):
            if any(part in SKIP_DIRS for part in f.relative_to(base).parts[:-1]) or not f.is_file(): continue
            hits.append(f)
            if len(hits) >= 5000: break
        hits.sort(key=lambda f: f.stat().st_mtime, reverse=True)
        rel = [str(f.relative_to(base)) for f in hits[:300]]
        return ("\n".join(rel) + (f"\n…({len(hits) - 300} more)" if len(hits) > 300 else "")) if rel else "no files found"

    def t_grep(self, a):
        base, pat, mode = self.path(a.get("path")), a["pattern"], a.get("output") or "files"
        rg = shutil.which("rg")
        if rg:
            cmd = [rg, "--no-heading", "--color=never", "-n" if mode == "content" else ("-l" if mode == "files" else "-c")]
            if a.get("ignore_case"): cmd.append("-i")
            if a.get("glob"): cmd += ["-g", a["glob"]]
            if mode == "content" and a.get("context"): cmd += ["-C", str(int(a["context"]))]
            cmd += ["-e", pat, "--", base]
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=60, errors="replace")
            if r.returncode == 2: return "error: " + r.stderr.strip()[:500]
            txt = r.stdout.replace(base + os.sep, "")
            return txt.strip() or "no matches"
        rx = re.compile(pat, re.I if a.get("ignore_case") else 0)      # fallback without ripgrep
        res = []
        for root, dirs, files in os.walk(base):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
            for fn in files:
                if a.get("glob") and not fnmatch.fnmatch(fn, a["glob"]): continue
                fp = os.path.join(root, fn)
                try: lines = Path(fp).read_text(encoding="utf-8").split("\n")
                except (UnicodeDecodeError, OSError): continue
                m = [(i, l) for i, l in enumerate(lines, 1) if rx.search(l)]
                if not m: continue
                r = os.path.relpath(fp, base)
                if mode == "files": res.append(r)
                elif mode == "count": res.append(f"{r}:{len(m)}")
                else: res += [f"{r}:{i}:{l[:500]}" for i, l in m]
                if len(res) > 2000: break
        return "\n".join(res) or "no matches"

    def t_bash(self, a):
        cmd = a["command"]
        timeout = max(1, min(int(a.get("timeout") or 120), 600))
        safe = bool(SAFE_CMD.match(cmd)) and not UNSAFE_FIND.search(cmd)
        if not safe:
            ok, note = self.approve("bash", "Run command", cmd, None)
            if not ok: return "denied by the user" + (f": {note}" if note else "")
        env = {k: v for k, v in os.environ.items() if k != llm.KEY_NAME}
        env.update(GIT_PAGER="cat", PAGER="cat", DEVRAID_AGENT="1")
        p = subprocess.Popen(["bash", "-c", cmd], cwd=self.cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, start_new_session=True)
        try:
            o, _ = p.communicate(timeout=timeout); tail = f"[exit {p.returncode}]"
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL); o, _ = p.communicate(); tail = f"[killed after {timeout} s]"
        except KeyboardInterrupt:
            os.killpg(p.pid, signal.SIGKILL); p.communicate(); raise
        txt = o.decode("utf-8", "replace")
        if len(txt) > MAX_OUT:                       # keep the head and the tail: errors are usually at the end
            txt = txt[:MAX_OUT // 3] + f"\n…[{len(txt) - MAX_OUT} characters cut]…\n" + txt[-2 * MAX_OUT // 3:]
        return f"{txt.rstrip()}\n{tail}".strip()

    def t_web_fetch(self, a):
        url = a["url"].strip()
        if urllib.parse.urlsplit(url).scheme not in ("http", "https"): return "error: only http(s) URLs"
        ok, note = self.approve("web", "Fetch URL", url, None)
        if not ok: return "denied by the user" + (f": {note}" if note else "")
        req = urllib.request.Request(url, headers={"User-Agent": f"devraid-agent/{core.VERSION}", "Accept": "text/html,text/plain,*/*"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                raw, ctype = r.read(5_000_000), r.headers.get_content_type()
                cs = r.headers.get_content_charset() or "utf-8"
        except urllib.error.HTTPError as e:
            return f"error: HTTP {e.code}"
        except (urllib.error.URLError, OSError) as e:
            return f"error: {getattr(e, 'reason', e)}"
        txt = raw.decode(cs, "replace")
        return _clip(html_to_text(txt) if "html" in ctype else txt, 40_000)

    def t_todo_write(self, a):
        todos = [t for t in a.get("todos") or [] if isinstance(t, dict) and t.get("content")]
        self.todos = [{"content": str(t["content"])[:200], "status": t.get("status") if t.get("status") in
                       ("pending", "in_progress", "completed") else "pending"} for t in todos][:50]
        return "ok: task list updated\n" + render_todos(self.todos, color=False)

    def rel(self, p):
        return os.path.relpath(p, self.cwd) if self.inside(p) else p


def render_todos(todos, color=True):
    mark = {"completed": "☒", "in_progress": "◐", "pending": "☐"}
    lines = []
    for t in todos:
        s = f"  {mark[t['status']]} {t['content']}"
        if color: s = DIM(s) if t["status"] == "completed" else (BOLD(s) if t["status"] == "in_progress" else s)
        lines.append(s)
    return "\n".join(lines)

def _diff(old, new, path):
    d = difflib.unified_diff(old.splitlines(), new.splitlines(), lineterm="", n=2)
    lines = [l for l in d if not l.startswith(("---", "+++"))]
    if len(lines) > 80: lines = lines[:80] + [f"… ({len(lines) - 80} more diff lines)"]
    return "\n".join(lines) or "(no changes)"

def color_diff(text):
    if not TTY: return text
    return "\n".join(GREEN(l) if l.startswith("+") else RED(l) if l.startswith("-") else CYAN(l) if l.startswith("@@") else DIM(l)
                     for l in text.split("\n"))

def html_to_text(s):
    s = re.sub(r"(?is)<(script|style|noscript|svg|head)\b.*?</\1>", " ", s)
    s = re.sub(r"(?i)<br\s*/?>|</(p|div|li|h[1-6]|tr|pre|section|article)>", "\n", s)
    s = re.sub(r"(?i)<li\b[^>]*>", "- ", s)
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s)
    s = re.sub(r"[ \t\r\f\v]+", " ", s)
    return re.sub(r"\n\s*\n+", "\n\n", s).strip()


# ---------------------------------------------------------------- context
def _git(cwd, *a):
    try:
        r = subprocess.run(["git", *a], cwd=cwd, capture_output=True, text=True, timeout=5)
        return r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""

def instruction_files(cwd):
    """AGENTS.md / CLAUDE.md from the user's global ones, then from the repo root down to cwd (closest last)"""
    found, seen = [], set()
    for g in (core.HOME / "AGENTS.md", Path.home() / ".claude" / "CLAUDE.md", Path.home() / ".config" / "AGENTS.md"):
        if g.is_file(): found.append(g)
    top = _git(cwd, "rev-parse", "--show-toplevel") or cwd
    chain, d = [], Path(cwd)
    while True:
        chain.append(d)
        if str(d) == top or d.parent == d: break
        d = d.parent
    for d in reversed(chain):
        for n in ("AGENTS.md", "CLAUDE.md", ".devraid/agent.md"):
            f = d / n
            if f.is_file(): found.append(f)
    out = []
    for f in found:
        rp = os.path.realpath(f)
        if rp in seen: continue
        seen.add(rp)
        try: out.append((str(f), f.read_text(errors="replace")[:40_000]))
        except OSError: pass
    return out

def system_prompt(cwd, project, model, mode):
    branch = _git(cwd, "rev-parse", "--abbrev-ref", "HEAD")
    status = _git(cwd, "status", "--short")
    env = [f"- Working folder: {cwd}", f"- Platform: {sys.platform}, shell bash", f"- Date: {time.strftime('%Y-%m-%d')}",
           f"- Model: {model} (via OpenRouter)", f"- Permission mode: {mode}"]
    if branch:
        n = len(status.splitlines()) if status else 0
        env.append(f"- Git branch: {branch} · {n} changed file(s)")
        log = _git(cwd, "log", "--oneline", "-5")
        if log: env.append("- Recent commits:\n" + "\n".join("  " + l for l in log.splitlines()))
    parts = [
        "You are the /dev/raid agent, an expert software engineer working in the user's terminal through tools. "
        "You read, write and run code in the working folder to get the user's task done.",
        "",
        "# How you work",
        "- Understand before changing: find the relevant code with grep/glob, read it with read_file, follow existing "
        "conventions, libraries and style. Never guess at file contents.",
        "- Make changes with edit_file (exact old_string from read_file, without the line-number prefix). Use write_file only "
        "for new files or full rewrites. Keep changes minimal and focused on the task.",
        "- Verify: run the tests, linters or the program after changing code, and fix what you broke. If you could not verify, say so.",
        "- For multi-step work keep a task list with todo_write and update it as you go.",
        "- Independent tool calls can go in the same turn (they run in order).",
        "- When a command or edit is denied, do not retry it as is: adjust or ask.",
        "- Never print, log or commit secrets. You only see secret NAMES; use run_with_secrets for commands that need values.",
        "- Do not create documentation files unless asked. Do not add comments that merely restate the code.",
        "",
        "# How you talk",
        "- Answer in the user's language. Be concise and direct: lead with the result, no filler, no flattery.",
        "- Reference code as path:line. Report outcomes faithfully: if tests fail, say so.",
        "- Ask only when you are blocked on a decision that is really the user's to make.",
        "",
        "# Environment", *env,
    ]
    if status:
        parts += ["", "# git status --short (at start)", status[:3000]]
    if project:
        try: parts += ["", core.briefing(project, secrets=True)]
        except Exception: pass
    for path, text in instruction_files(cwd):
        parts += ["", f"# Instructions from {path} (follow them; they override the defaults above)", text]
    return "\n".join(parts)


# ---------------------------------------------------------------- sessions
def _sess_path(sid): return SESS_DIR / f"{core.safe_name(sid)}.json"

def save_session(s):
    SESS_DIR.mkdir(parents=True, exist_ok=True)
    s["updated"] = time.time()
    tmp = _sess_path(s["id"]).with_suffix(".tmp")
    tmp.write_text(json.dumps(s, ensure_ascii=False)); os.chmod(tmp, 0o600); os.replace(tmp, _sess_path(s["id"]))

def list_sessions(cwd=None, limit=20):
    out = []
    for f in SESS_DIR.glob("*.json") if SESS_DIR.exists() else []:
        try: s = json.loads(f.read_text())
        except (OSError, ValueError): continue
        if cwd and s.get("cwd") != cwd: continue
        out.append({k: s.get(k) for k in ("id", "cwd", "title", "model", "updated", "turns")})
    return sorted(out, key=lambda s: s.get("updated") or 0, reverse=True)[:limit]

def load_session(sid):
    f = _sess_path(sid)
    if not f.exists():
        m = [x for x in (SESS_DIR.glob(f"{core.safe_name(sid)}*.json") if SESS_DIR.exists() else [])]
        if len(m) != 1: return None
        f = m[0]
    try: return json.loads(f.read_text())
    except (OSError, ValueError): return None


def context_length(client, model):
    """context window of a model (cached list from OpenRouter, refreshed daily); 128k when unknown"""
    try:
        if MODELS_CACHE.exists() and time.time() - MODELS_CACHE.stat().st_mtime < 86400:
            ms = json.loads(MODELS_CACHE.read_text())
        else:
            ms = client.models(); MODELS_CACHE.write_text(json.dumps(ms))
        for m in ms:
            if m["id"] == model.lstrip("~") and m.get("context_length"): return int(m["context_length"])
    except Exception:
        pass
    return 128_000


# ---------------------------------------------------------------- the agent
class Agent:
    def __init__(self, cwd=None, model=None, mode=None, project=None, session=None, interactive=True, client=None):
        cfg = core.load_config().get("agent", {}) or {}
        self.cwd = os.path.realpath(cwd or os.getcwd())
        self.project = project if project is not None else core.project_for_cwd(self.cwd)
        self.interactive = interactive
        self.mode = mode or cfg.get("mode") or "ask"
        if self.mode not in MODES: raise llm.LLMError(f"mode must be one of {', '.join(MODES)}")
        self.client = client or llm.OpenRouter.from_cfg({**cfg, "model": model or cfg.get("model") or llm.DEFAULT_MODEL})
        self.allowed = set()                       # kinds approved "always" in this session
        key = ""
        try: key = self.client.token()
        except llm.LLMError: pass
        secrets = [key]
        if self.project:
            try: secrets += [core.secret_get(self.project, n) or "" for n in core.secret_names(self.project)]
            except Exception: pass
        self.tools = Tools(self.cwd, self.approve, self.project, secrets)
        self.cost, self.tokens_in, self.tokens_out, self.last_prompt_tokens = 0.0, 0, 0, 0
        if session:
            self.s = session
            self.client.model = session.get("model") or self.client.model
            self.tools.todos = session.get("todos") or []
        else:
            self.s = {"id": time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6], "cwd": self.cwd, "project": self.project,
                      "model": self.client.model, "created": time.time(), "title": "", "turns": 0, "messages": []}
        self.refresh_system()
        self._ctx, self._cur_prompt = None, ""
        self.event("SessionStart")

    @property
    def model(self): return self.client.model

    @property
    def messages(self): return self.s["messages"]

    def refresh_system(self):
        sp = {"role": "system", "content": system_prompt(self.cwd, self.project, self.model, self.mode)}
        if self.messages and self.messages[0].get("role") == "system": self.messages[0] = sp
        else: self.messages.insert(0, sp)

    def event(self, name, **kw):
        try:
            core.log_event({"harness": "devraid", "session_id": "devraid-" + self.s["id"], "project": self.project,
                            "cwd": self.cwd, "event": name, **kw})
        except Exception:
            pass

    # ---- permissions
    def approve(self, kind, title, detail, path):
        if self.mode == "yolo" or kind in self.allowed: return True, ""
        if self.mode == "auto" and kind == "edit" and path and self.tools.inside(path): return True, ""
        if not self.interactive or not sys.stdin.isatty():
            return False, "running non-interactively: rerun with --mode auto (edits) or --mode yolo (everything)"
        self.event("Notification", message=title)
        out()
        out(YELLOW("╭─ ") + BOLD(title))
        body = color_diff(detail) if kind == "edit" else (CYAN(detail) if kind == "bash" else detail)
        for l in body.split("\n")[:60]: out(YELLOW("│ ") + l)
        what = {"edit": "file edits", "bash": "commands", "web": "web fetches"}.get(kind, kind)
        try:
            ans = input(YELLOW("╰─ ") + f"allow? {BOLD('y')}es / {BOLD('a')}lways ({what}, this session) / {BOLD('n')}o [+ reason] › ").strip()
        except EOFError:
            ans = "n"
        self.event("UserPromptSubmit", prompt=self._cur_prompt)          # back to "working" in the sidebar
        low = ans.lower()
        if low in ("y", "yes", "s", "sim", ""): return True, ""
        if low in ("a", "always", "sempre"): self.allowed.add(kind); return True, ""
        note = ans[1:].strip(" :-,") if low[:1] == "n" else ans
        return False, note

    # ---- one user message
    def turn(self, text, show=True):
        self.maybe_compact()
        self.messages.append({"role": "user", "content": text})
        if not self.s["title"]: self.s["title"] = re.sub(r"\s+", " ", text)[:80]
        self.s["turns"] = self.s.get("turns", 0) + 1
        self._cur_prompt = text[:200]
        self.event("UserPromptSubmit", prompt=self._cur_prompt)
        final = ""
        try:
            for _ in range(MAX_ROUNDS):
                rep = self._model_call(show)
                self.messages.append(rep.message())
                final = rep.content or final
                if not rep.tool_calls:
                    if rep.finish == "length" and show: out(YELLOW("\n(the answer hit the output limit)"))
                    break
                for c in rep.tool_calls:
                    name, args = c["function"]["name"], c["function"]["arguments"]
                    if show: out(tool_line(name, args))
                    res = self.tools.run(name, args)
                    if show: out(result_preview(name, res))
                    self.messages.append({"role": "tool", "tool_call_id": c["id"], "content": res})
                    if name == "todo_write" and show: out(render_todos(self.tools.todos))
            else:
                if show: out(YELLOW(f"(stopped after {MAX_ROUNDS} tool rounds)"))
        except KeyboardInterrupt:
            self._repair("interrupted by the user")
            if show: out(YELLOW("\n⏹ interrupted"))
        except llm.LLMError as e:
            self._repair(f"error: {e}")
            if show: out(RED(f"\n✖ {e}"))
            else: raise
        finally:
            self.s["model"], self.s["todos"] = self.model, self.tools.todos
            try: save_session(self.s)
            except OSError: pass
            self.event("Stop")
        return final

    def _model_call(self, show):
        spin = Spinner().start() if show else None
        state = {"started": False, "thinking": False}
        def first():
            if spin and not state["started"]: spin.stop()
            state["started"] = True
        def on_reasoning(d):
            if not show: return
            first()
            if not state["thinking"]: out(DIM("✻ "), end=""); state["thinking"] = True
            out(DIM(d), end="")
        def on_text(d):
            if not show: return
            first()
            if state["thinking"]: out("\n"); state["thinking"] = False
            if not state.get("texting"): out(ACCENT("⏺ "), end=""); state["texting"] = True
            out(d, end="")
        try:
            rep = self.client.chat(self.messages, self.tools.specs(), on_text=on_text, on_reasoning=on_reasoning)
        finally:
            if spin: spin.stop()
        if show and (state.get("texting") or state["thinking"]): out()
        u = rep.usage or {}
        self.tokens_in += int(u.get("prompt_tokens") or 0); self.tokens_out += int(u.get("completion_tokens") or 0)
        self.last_prompt_tokens = int(u.get("prompt_tokens") or 0) + int(u.get("completion_tokens") or 0)
        try: self.cost += float(u.get("cost") or 0)
        except (TypeError, ValueError): pass
        return rep

    def _repair(self, why):
        """after an interruption/error: every tool call must have a result, so the next request is valid"""
        msgs = self.messages
        for i in range(len(msgs) - 1, -1, -1):
            m = msgs[i]
            if m.get("role") == "assistant" and m.get("tool_calls"):
                have = {x.get("tool_call_id") for x in msgs[i + 1:] if x.get("role") == "tool"}
                for c in m["tool_calls"]:
                    if c["id"] not in have: msgs.append({"role": "tool", "tool_call_id": c["id"], "content": why})
                break
            if m.get("role") == "user": break
        if msgs and msgs[-1].get("role") == "user":
            msgs.append({"role": "assistant", "content": f"({why})"})

    # ---- context management
    def maybe_compact(self, force=False):
        if self._ctx is None: self._ctx = context_length(self.client, self.model)
        if not force and self.last_prompt_tokens < 0.8 * self._ctx: return False
        if len(self.messages) < 4: return False
        out(DIM("✻ compacting the conversation…"))
        convo = []
        for m in self.messages[1:]:
            c = m.get("content") or ""
            if m.get("tool_calls"): c += " " + " ".join(f"[{t['function']['name']} {t['function']['arguments'][:300]}]" for t in m["tool_calls"])
            convo.append(f"## {m['role']}\n{c[:4000]}")
        prompt = ("Summarize this coding session so another engineer can continue it seamlessly. Include: the user's goals and "
                  "every explicit request or correction, decisions taken and why, files read/changed (paths) and what changed, "
                  "commands run and their outcome (tests passing/failing), the current state, and the exact next steps. "
                  "Be specific and complete; skip pleasantries.\n\n" + "\n\n".join(convo)[-400_000:])
        rep = self.client.chat([{"role": "system", "content": "You write precise engineering handoff summaries."},
                                {"role": "user", "content": prompt}], cache=False)
        self.s["messages"] = [self.messages[0], {"role": "user", "content": "Summary of our conversation so far (it was compacted):\n\n" + rep.content},
                              {"role": "assistant", "content": "Got it. I have the context and will continue from here."}]
        self.last_prompt_tokens = 0
        save_session(self.s)
        return True


def tool_line(name, raw):
    try: a = json.loads(raw or "{}")
    except ValueError: a = {}
    key = {"read_file": "path", "write_file": "path", "edit_file": "path", "list_dir": "path", "glob": "pattern",
           "grep": "pattern", "bash": "command", "web_fetch": "url"}.get(name)
    arg = str(a.get(key, "")) if key else (", ".join(f"{k}={str(v)[:40]}" for k, v in a.items() if k != "todos") if isinstance(a, dict) else "")
    arg = arg.replace("\n", " ⏎ ")
    return GREEN("● ") + BOLD(name) + (" " + DIM(arg[:160]) if arg else "")

def result_preview(name, res):
    if name == "todo_write": return ""
    lines = res.split("\n")
    head = lines[:4] if name not in ("read_file",) else []
    s = "\n".join(DIM("  ⎿ " + l[:200]) for l in head)
    more = len(lines) - len(head)
    if name == "read_file": s = DIM(f"  ⎿ {len(lines)} lines")
    elif more > 0: s += "\n" + DIM(f"    … +{more} lines")
    return RED(s) if res.startswith(("error", "denied")) else s


# ---------------------------------------------------------------- the terminal loop
HELP = """commands:
  /model [slug]      show or switch the model (e.g. /model deepseek/deepseek-v4.1-flash)
  /models [filter]   models on OpenRouter that support tools (price per million tokens in/out)
  /mode [ask|auto|yolo]   permissions: ask before edits/commands · edit freely in this folder · never ask
  /todos             the current task list
  /cost              tokens and spend in this session
  /compact           summarize the conversation to free context
  /clear             start a new conversation
  /sessions          recent sessions in this folder (resume with /resume <id>)
  /resume <id>       switch to a saved session
  /diff              git diff --stat of the working folder
  /exit              quit (Ctrl+D)
input: Enter sends · end a line with \\ to continue it · paste multi-line text freely · Ctrl+C interrupts the agent"""

def banner(ag):
    out(ACCENT("▌/dev/raid agent") + DIM(f"  {ag.model} · mode {ag.mode} · {ag.cwd.replace(str(Path.home()), '~')}"
                                         + (f" · project {ag.project}" if ag.project else "")))
    out(DIM("  /help for commands · Ctrl+C interrupts · Ctrl+D quits"))

def read_input():
    lines = []
    while True:
        try: l = input(ACCENT("› ") if not lines else DIM("… "))
        except KeyboardInterrupt:
            out(); return ""
        if l.endswith("\\"): lines.append(l[:-1]); continue
        lines.append(l); break
    return "\n".join(lines).strip()

def command(ag, line):
    """slash commands; returns False to quit"""
    cmd, _, arg = line[1:].partition(" "); arg = arg.strip()
    if cmd in ("exit", "quit", "q"): return False
    if cmd == "help": out(HELP)
    elif cmd == "model":
        if arg:
            try: ag.client.model = llm.check_slug(arg); ag._ctx = None; ag.refresh_system(); out(f"model: {BOLD(ag.model)}")
            except llm.LLMError as e: out(RED(str(e)))
        else: out(f"model: {BOLD(ag.model)}")
    elif cmd == "models":
        try:
            ms = [m for m in ag.client.models() if m["tools"] and arg.lower() in m["id"].lower()]
            for m in sorted(ms, key=lambda m: m["id"])[:80]:
                info = f"{m['context_length'] // 1000}k ctx · ${m['prompt_price']:.2f}/${m['completion_price']:.2f}"
                out(f"  {m['id']:<48} {DIM(info)}")
            out(DIM(f"  {len(ms)} model(s) with tool support" + (f" matching {arg!r}" if arg else "")))
        except llm.LLMError as e: out(RED(str(e)))
    elif cmd == "mode":
        if arg in MODES: ag.mode = arg; ag.refresh_system()
        elif arg: out(RED(f"mode must be one of {', '.join(MODES)}"))
        out(f"mode: {BOLD(ag.mode)}")
    elif cmd == "todos": out(render_todos(ag.tools.todos) or DIM("(no tasks)"))
    elif cmd == "cost":
        out(f"tokens: {ag.tokens_in:,} in · {ag.tokens_out:,} out · spend ${ag.cost:.4f} · last context {ag.last_prompt_tokens:,}")
    elif cmd == "compact":
        try: ag.maybe_compact(force=True) or out(DIM("nothing to compact"))
        except llm.LLMError as e: out(RED(str(e)))
    elif cmd == "clear":
        ag.s = {**ag.s, "id": time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6], "created": time.time(), "title": "",
                "turns": 0, "messages": []}
        ag.tools.todos, ag.last_prompt_tokens = [], 0
        ag.refresh_system(); out(DIM("new conversation"))
    elif cmd == "sessions":
        for s in list_sessions(ag.cwd):
            out(f"  {s['id']}  {DIM(time.strftime('%m-%d %H:%M', time.localtime(s.get('updated') or 0)))}  {s.get('title') or ''}")
    elif cmd == "resume":
        s = load_session(arg) if arg else None
        if not s: out(RED("session not found (see /sessions)"))
        else:
            ag.s = s; ag.client.model = s.get("model") or ag.model; ag.tools.todos = s.get("todos") or []
            ag.refresh_system(); out(DIM(f"resumed {s['id']}: {s.get('title')}"))
    elif cmd == "diff":
        out(_git(ag.cwd, "diff", "--stat") or DIM("(no changes)"))
    else:
        out(RED(f"unknown command /{cmd} (see /help)"))
    return True

def repl(ag, first=None):
    try:
        import readline
        try: readline.read_history_file(HIST_FILE)
        except OSError: pass
        readline.set_history_length(2000)
        import atexit; atexit.register(lambda: _save_hist(readline))
    except ImportError:
        pass
    banner(ag)
    if ag.messages[1:]:
        out(DIM(f"  resumed session {ag.s['id']}: {ag.s.get('title')}"))
    if first:
        out(ACCENT("› ") + first); ag.turn(first); footer(ag)
    while True:
        try: line = read_input()
        except EOFError:
            out(); break
        if not line: continue
        if line.startswith("/") and not line.startswith("//"):
            if not command(ag, line): break
            continue
        ag.turn(line); footer(ag)
    ag.event("SessionEnd")
    out(DIM(f"session {ag.s['id']} saved · resume with: devraid agent --resume {ag.s['id']}"))

def _save_hist(readline):
    try: HIST_FILE.parent.mkdir(parents=True, exist_ok=True); readline.write_history_file(HIST_FILE)
    except OSError: pass

def footer(ag):
    bits = [f"{ag.last_prompt_tokens / 1000:.1f}k ctx"]
    if ag.cost: bits.append(f"${ag.cost:.4f}")
    out(DIM("  " + " · ".join(bits)))


def main(argv):
    model = mode = resume = None
    cont = printing = False
    words = []
    it = iter(argv)
    for x in it:
        if x in ("-m", "--model"): model = next(it, None)
        elif x == "--mode": mode = next(it, None)
        elif x in ("-c", "--continue"): cont = True
        elif x in ("-r", "--resume"): resume = next(it, None)
        elif x in ("-p", "--print"): printing = True
        elif x == "--yolo": mode = "yolo"
        elif x in ("-h", "--help"): print(__doc__); return 0
        else: words.append(x)
    prompt = " ".join(words).strip()
    if printing and not prompt and not sys.stdin.isatty(): prompt = sys.stdin.read().strip()
    session = None
    if resume:
        session = load_session(resume)
        if not session: print(f"error: session {resume!r} not found", file=sys.stderr); return 1
    elif cont:
        ls = list_sessions(os.path.realpath(os.getcwd()), 1)
        session = load_session(ls[0]["id"]) if ls else None
    try:
        ag = Agent(model=model, mode=mode, session=session, interactive=not printing)
    except llm.LLMError as e:
        print(f"error: {e}", file=sys.stderr); return 1
    if printing:
        if not prompt: print("error: -p needs a prompt (argument or stdin)", file=sys.stderr); return 1
        try:
            final = ag.turn(prompt, show=False)
        except llm.LLMError as e:
            print(f"error: {e}", file=sys.stderr); return 1
        print(final)
        ag.event("SessionEnd")
        return 0
    try:
        repl(ag, prompt or None)
    except KeyboardInterrupt:
        out()
    return 0
