"""Live view of a project's leader: its Claude Code transcript (the JSONL in ~/.claude/projects/<key>/) read
incrementally and turned into typed events for the web app, the TUI and Neovim:

    {"id", "ts", "kind": user|text|tool|tool_result|diff|question, "text", "tool", "summary", "detail", "ok", "ref"}

`ref` ties a tool_result to its tool (the tool_use id). Thinking, subagents (sidechains), system reminders, hook
output and the CLI's bookkeeping entries are skipped. The first call reads only the tail of the file (transcripts grow
to many MB); later calls pass the returned `offset` and get only what was appended. A partial last line (the CLI is
still writing it) is left for the next call. Stdlib only."""
import base64, binascii, calendar, difflib, json, os, re, time
from pathlib import Path

from . import core

TAIL_BYTES = 512 * 1024          # first call: only this much of the end of the transcript
CHUNK_BYTES = 4 * 1024 * 1024    # later calls: at most this much new data per call (the rest comes on the next one)
STATE_BYTES = 256 * 1024         # how much of the end is read to tell working / waiting / idle
MAX_DETAIL = 12_000              # characters of a tool's detail (diff, output, command)
MAX_DIFF_LINES = 400
RESULT_LINES = 6                 # lines of a tool result shown before "expand"
NOISE = re.compile(r"^\s*(<system-reminder>|<command-name>|<command-message>|<command-args>|<local-command-stdout>|"
                   r"<local-command-stderr>|<user-prompt-submit-hook>|Caveat: The messages below|<bash-stdout>|<bash-stderr>)")
REMINDER = re.compile(r"<system-reminder>.*?</system-reminder>", re.S)
INTERRUPTED = re.compile(r"^\[Request interrupted by user")
ASKING = re.compile(r"(\?\s*$|\bASK:\s*(?!none\b|-|n/a\b)\S|\bNEED-DECISION\b|\bBLOCKED\b|\bNEED:\s*(?!-|none\b|n/a\b)\S)", re.I | re.M)
EDIT_TOOLS = {"Edit", "MultiEdit", "Write", "NotebookEdit"}


def projects_root():
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"

def transcript_dir(project):
    """~/.claude/projects/<key>: key = realpath(project dir) with every non-alphanumeric char replaced by '-'"""
    pr = core.load_projects().get(project) or {}
    if pr.get("host") or not pr.get("dir"): return None
    d = os.path.realpath(os.path.expanduser(pr["dir"]))
    return projects_root() / re.sub(r"[^A-Za-z0-9]", "-", d)

def current_transcript(project):
    """the leader's conversation right now: the newest .jsonl of its folder (None if it never talked)"""
    d = transcript_dir(project)
    if not d or not d.is_dir(): return None
    files = [f for f in d.glob("*.jsonl") if f.is_file()]
    return max(files, key=lambda f: f.stat().st_mtime) if files else None


# ---------------------------------------------------------------- one entry -> events
def _short(s, n=160):
    s = " ".join(str(s or "").split())
    return s if len(s) <= n else s[:n - 1] + "…"

def _clip(s, n=MAX_DETAIL):
    s = str(s or "")
    return s if len(s) <= n else s[:n] + f"\n… ({len(s) - n} more characters)"

def _rel(path, base):
    path = str(path or "")
    if base and path.startswith(base.rstrip("/") + "/"): return path[len(base.rstrip("/")) + 1:]
    return path.replace(str(Path.home()), "~", 1) if path.startswith(str(Path.home())) else path

def unified(old, new, name="file"):
    """a unified diff of two texts (old -> new), at most MAX_DIFF_LINES lines; returns (diff, added, removed)"""
    lines = list(difflib.unified_diff(str(old or "").splitlines(), str(new or "").splitlines(),
                                      f"a/{name}", f"b/{name}", lineterm="", n=2))
    add = sum(1 for l in lines if l.startswith("+") and not l.startswith("+++"))
    rem = sum(1 for l in lines if l.startswith("-") and not l.startswith("---"))
    if len(lines) > MAX_DIFF_LINES: lines = lines[:MAX_DIFF_LINES] + [f"… ({len(lines) - MAX_DIFF_LINES} more lines)"]
    return _clip("\n".join(lines)), add, rem

def tool_event(name, inp, base=""):
    """a tool call -> (kind, summary, detail). Edits become a diff, AskUserQuestion a question."""
    inp = inp if isinstance(inp, dict) else {}
    path = _rel(inp.get("file_path") or inp.get("notebook_path") or inp.get("path") or "", base)
    if name in EDIT_TOOLS:
        if name == "Write":
            d, a, r = unified("", inp.get("content", ""), path)
            return "diff", f"Write {path}  +{a}", d
        if name == "MultiEdit":
            parts, a, r = [], 0, 0
            for e in inp.get("edits") or []:
                d, x, y = unified(e.get("old_string", ""), e.get("new_string", ""), path); parts.append(d); a += x; r += y
            return "diff", f"Edit {path}  +{a} −{r}", _clip("\n".join(parts))
        if name == "NotebookEdit":
            d, a, r = unified("", inp.get("new_source", ""), path)
            return "diff", f"Edit notebook {path}  +{a}", d
        d, a, r = unified(inp.get("old_string", ""), inp.get("new_string", ""), path)
        return "diff", f"Edit {path}  +{a} −{r}", d
    if name == "Read":
        rng = f"  (lines {inp.get('offset', 1)}–{int(inp.get('offset') or 1) + int(inp['limit'])})" if inp.get("limit") else ""
        return "tool", f"Read {path}{rng}", ""
    if name == "Bash":
        cmd = str(inp.get("command", ""))
        return "tool", "$ " + _short(cmd, 140), _clip((f"# {inp['description']}\n" if inp.get("description") else "") + cmd)
    if name in ("Grep", "Glob"):
        where = path or inp.get("glob") or inp.get("type") or ""
        return "tool", f"{name} {_short(inp.get('pattern', ''), 90)}" + (f"  in {where}" if where else ""), ""
    if name in ("Task", "Agent"):
        what = inp.get("description") or _short(inp.get("prompt", ""), 90)
        return "tool", f"Agent {inp.get('subagent_type') or ''}: {what}".replace("Agent : ", "Agent: "), _clip(inp.get("prompt", ""))
    if name == "WebFetch": return "tool", f"Fetch {_short(inp.get('url', ''), 120)}", _clip(inp.get("prompt", ""))
    if name == "WebSearch": return "tool", f"Search the web: {_short(inp.get('query', ''), 110)}", ""
    if name == "TodoWrite":
        todos = inp.get("todos") or []
        mark = {"completed": "[x]", "in_progress": "[~]"}
        done = sum(1 for t in todos if t.get("status") == "completed")
        return "tool", f"Todo list  {done}/{len(todos)} done", "\n".join(f"{mark.get(t.get('status'), '[ ]')} {t.get('content', '')}" for t in todos)
    if name == "AskUserQuestion":
        qs = inp.get("questions") or []
        text = "\n".join(q.get("question", "") for q in qs if isinstance(q, dict)) or _short(json.dumps(inp), 300)
        opts = "\n".join(f"- {o.get('label', '')}: {o.get('description', '')}" for q in qs if isinstance(q, dict)
                         for o in q.get("options") or [] if isinstance(o, dict))
        return "question", text, opts
    if name.startswith("mcp__"):
        short = name.split("__", 2)[-1]
        args = ", ".join(f"{k}={_short(v, 40)}" for k, v in list(inp.items())[:3])
        return "tool", _short(f"{short}({args})", 150), _clip(json.dumps(inp, ensure_ascii=False, indent=1))
    args = _short(json.dumps(inp, ensure_ascii=False), 110) if inp else ""
    return "tool", f"{name} {args}".strip(), _clip(json.dumps(inp, ensure_ascii=False, indent=1)) if inp else ""

def _result_text(content):
    if isinstance(content, str): return content
    out = []
    for c in content or []:
        if not isinstance(c, dict): continue
        if c.get("type") == "text": out.append(c.get("text", ""))
        elif c.get("type") == "image": out.append("[image]")
        elif c.get("type") == "tool_reference": out.append(f"[tool {c.get('tool_name', '')} loaded]")
    return "\n".join(out)

IMAGE_TYPES = ("image/png", "image/jpeg", "image/gif", "image/webp")      # never SVG: it can carry scripts
MAX_IMAGE_LINE = 32 * 1024 * 1024
_IMAGE_ID = re.compile(r"(\d{1,15}):(\d{1,4})")

def _images(content):
    """the image sources a tool result carries (an agent that opened a picture), in their order"""
    return [c["source"] for c in (content if isinstance(content, list) else []) if isinstance(c, dict) and c.get("type") == "image"
            and isinstance(c.get("source"), dict) and c["source"].get("type") == "base64" and c["source"].get("media_type") in IMAGE_TYPES]

def image(project, transcript, eid, n=0):
    """(content type, bytes) of the n-th image of a tool_result event (id "<offset>:<item>") in one of the project's own
    transcripts. The picture comes from the transcript, never from a path: the page cannot ask for other files."""
    d = transcript_dir(project); m = _IMAGE_ID.fullmatch(str(eid or "")); name = str(transcript or "")
    if not d or not m or not re.fullmatch(r"[\w-]{1,80}\.jsonl", name): raise LookupError("no such image")
    try:
        with open(d / name, "rb") as f:
            f.seek(int(m.group(1))); e = json.loads(f.readline(MAX_IMAGE_LINE))
        c = e["message"]["content"][int(m.group(2))]
        if c.get("type") != "tool_result" or int(n) < 0: raise LookupError("no such image")
        s = _images(c.get("content"))[int(n)]
        return s["media_type"], base64.b64decode(s["data"], validate=True)
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError, binascii.Error): raise LookupError("no such image")

def _ts(e):
    t = e.get("timestamp")
    if isinstance(t, str):
        try:                                                         # "2026-12-04T19:10:27.757Z" (UTC)
            frac = float("0" + t[19:t.index("Z")]) if "Z" in t and t[19:20] == "." else 0.0
            return calendar.timegm(time.strptime(t[:19], "%Y-%m-%dT%H:%M:%S")) + frac
        except ValueError: pass
    return 0.0

def entry_events(e, pos, base=""):
    """one transcript entry (already parsed) at byte offset `pos` -> list of events"""
    if not isinstance(e, dict) or e.get("isSidechain") or e.get("isMeta"): return []
    typ = e.get("type")
    if typ not in ("user", "assistant"): return []
    content = (e.get("message") or {}).get("content")
    ts, out = _ts(e), []
    def ev(i, kind, **k):
        out.append({"id": f"{pos}:{i}", "ts": ts, "kind": kind, "text": "", "tool": "", "summary": "", "detail": "", "ok": True, **k})
    if typ == "user":
        items = [{"type": "text", "text": content}] if isinstance(content, str) else (content or [])
        for i, c in enumerate(items):
            if not isinstance(c, dict): continue
            if c.get("type") == "text":
                t = c.get("text", "")
                if NOISE.match(t): continue
                t = REMINDER.sub("", t).strip()
                if not t: continue
                if INTERRUPTED.match(t): ev(i, "user", text="[interrupted]", summary="interrupted"); continue
                ev(i, "user", text=_clip(t, 20_000))
            elif c.get("type") == "tool_result":
                full = REMINDER.sub("", _result_text(c.get("content"))).strip(); pics = len(_images(c.get("content")))
                if pics: full = "\n".join(l for l in full.splitlines() if l != "[image]").strip()      # shown as pictures
                lines = full.splitlines()
                short = "\n".join(lines[:RESULT_LINES])[:800]
                ok = not c.get("is_error")
                ev(i, "tool_result", ref=c.get("tool_use_id", ""), ok=ok, text=short,
                   summary=(f"{len(lines)} lines" if len(lines) > RESULT_LINES else ""),
                   detail=_clip(full) if (len(lines) > RESULT_LINES or len(short) < len(full)) else "", **({"images": pics} if pics else {}))
        return out
    for i, c in enumerate(content if isinstance(content, list) else []):
        if not isinstance(c, dict): continue
        if c.get("type") == "text" and c.get("text", "").strip():
            ev(i, "text", text=_clip(c["text"].strip(), 30_000))
        elif c.get("type") == "tool_use":
            kind, summary, detail = tool_event(c.get("name", ""), c.get("input"), base)
            ev(i, kind, tool=c.get("name", ""), summary=summary, detail=detail, ref=c.get("id", ""),
               text=summary if kind == "question" else "")
    return out


# ---------------------------------------------------------------- reading the file
def _lines(f, start, end):
    """complete lines between byte offsets -> [(offset, bytes)], and the offset after the last complete line"""
    f.seek(start); data = f.read(end - start)
    out, i = [], 0
    while True:
        j = data.find(b"\n", i)
        if j < 0: break
        if j > i: out.append((start + i, data[i:j]))
        i = j + 1
    return out, start + i

def _skip_line(f, pos, size):
    """offset just after the line that contains `pos` (for a single line bigger than CHUNK_BYTES)"""
    f.seek(pos)
    while pos < size:
        block = f.read(1 << 20)
        if not block: break
        j = block.find(b"\n")
        if j >= 0: return pos + j + 1
        pos += len(block)
    return pos

def state_of(path, now=None):
    """what the leader is doing, from the end of its transcript: working | question (an AskUserQuestion waits for you) |
    waiting (its turn ended asking you something) | idle"""
    now = time.time() if now is None else now
    try:
        st = path.stat()
        with open(path, "rb") as f:
            lines, _ = _lines(f, max(0, st.st_size - STATE_BYTES), st.st_size)
    except OSError:
        return "idle"
    age = now - st.st_mtime
    pending, last, last_text = {}, None, ""
    for _, raw in lines:
        try: e = json.loads(raw)
        except ValueError: continue
        if not isinstance(e, dict) or e.get("isSidechain"): continue
        t = e.get("type")
        if t == "system" and e.get("subtype") in ("turn_duration", "stop_hook_summary"): last = ("end", None); continue
        for x in entry_events(e, 0):
            if x["kind"] in ("tool", "diff", "question"): pending[x["ref"]] = x["kind"]
            elif x["kind"] == "tool_result": pending.pop(x["ref"], None)
            elif x["kind"] == "text": last_text = x["text"]
            elif x["kind"] == "user": last_text = ""; pending.clear()
            last = (x["kind"], (e.get("message") or {}).get("stop_reason"))
    if "question" in pending.values(): return "question"
    if last is None: return "idle"
    kind, stop = last
    if kind == "end" or stop in ("end_turn", "stop_sequence"):
        return "waiting" if last_text and ASKING.search(last_text[-600:]) else "idle"
    if age > 1800: return "idle"                                     # a stale file: the CLI is gone
    if kind in ("tool", "diff") and pending: return "working"        # a tool is running (can be long: a build, a test)
    if kind in ("user", "tool_result") and age < 600: return "working"   # the model is thinking about it
    if kind == "text" and age < 30: return "working"                 # still writing (the stop_reason comes last)
    return "waiting" if last_text and ASKING.search(last_text[-600:]) else "idle"

_STATE = {}                                                          # path -> ((size, mtime), state)

def state(project):
    """the leader's live state for the lists (cached until the transcript changes): none | working | question | waiting | idle"""
    path = current_transcript(project)
    if not path: return "none"
    try: st = path.stat()
    except OSError: return "none"
    key, hit = (st.st_size, st.st_mtime), _STATE.get(str(path))
    if hit and hit[0] == key and time.time() - st.st_mtime > 30: return hit[1]
    s = state_of(path); _STATE[str(path)] = (key, s)
    return s

def events(project, after_offset=0, limit=300, transcript=None):
    """new events of the leader's conversation since `after_offset` (0: the last part of it).
    -> {"events", "offset", "transcript", "working", "state", "reset"}. `reset` is true when the client must drop what it
    has (a new conversation started, the file was rewritten, or this is the first read)."""
    path = current_transcript(project)
    base = os.path.realpath(os.path.expanduser((core.load_projects().get(project) or {}).get("dir") or ""))
    if not path: return {"events": [], "offset": 0, "transcript": None, "working": False, "state": "none", "reset": True}
    try: after_offset = max(0, int(after_offset or 0))
    except (TypeError, ValueError): after_offset = 0
    reset = after_offset == 0 or (transcript and transcript != path.name)
    out = []
    with open(path, "rb") as f:
        size = os.fstat(f.fileno()).st_size
        if reset or after_offset > size:
            reset = True
            start = max(0, size - TAIL_BYTES)
            if start: start = _skip_line(f, start - 1, size)           # from the first whole line of the tail
        else:
            start = after_offset
        end = min(size, start + CHUNK_BYTES)
        lines, offset = _lines(f, start, end)
        if not lines and end - start >= CHUNK_BYTES:                     # one line bigger than a chunk: skip it
            offset = _skip_line(f, start, size)
        for pos, raw in lines:
            try: e = json.loads(raw)
            except ValueError: continue
            out.extend(entry_events(e, pos, base))
    st = state(project)
    return {"events": out[-max(1, int(limit)):], "offset": offset, "transcript": path.name, "working": st == "working",
            "state": st, "reset": bool(reset)}

def leader_pane(project):
    from . import crew
    if core.sess(project) not in core.alive(): return None
    return next((x for x in core.list_panes(project) if x["title"] == crew.LEADER), None)

def interrupt(project):
    """Escape in the leader's pane: Claude Code stops what it is doing and waits"""
    pn = leader_pane(project)
    if pn is None: raise ValueError("the leader is asleep: nothing to interrupt")
    core.run_tmux(project, "send-keys", "-t", pn["id"], "Escape")
    return {"ok": True, "pane": pn["id"]}
