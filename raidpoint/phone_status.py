"""What a paired phone sees of the crew, read-only (GET /api/phone/status and /api/phone/screen, docs/phone-api.md), and
"Send now" for one queued message. Only crew panes (the leader and its workers) can be read, never another terminal, and
every text that leaves is masked."""
import re, threading, time

from . import core, crew

SCREEN_LINES = 120
SCREEN_CACHE_S = 2.0              # one tmux capture per pane in this time, however many phones ask
SCREEN_EVERY_S = 1.0              # per device
TASK_TITLE = 160
# tokens that may be on a screen without being a saved secret
TOKEN_RE = re.compile(r"\b(sk-[\w-]{16,}|gh[pousr]_\w{20,}|github_pat_\w{20,}|AKIA[0-9A-Z]{16}|AIza[\w-]{30,}|xox[abprs]-[\w-]{10,}"
                      r"|cw_live_\w{8,}|eyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]{8,})|(?<=Bearer )[\w.~+/=-]{16,}")

_LOCK = threading.Lock()
_SCREENS = {}                     # (project, pane) -> (time, answer)
_ASKED = {}                       # device id -> time of its last screen


def _values(project):
    return [core.secret_get(p, n) or "" for p in (project, "_global") for n in core.secret_names(p)]

def _mask(text, values):
    return TOKEN_RE.sub("«secret»", core.redact(str(text or ""), values))

def _title(text, values):
    line = next((l.strip() for l in _mask(text, values).split("\n") if l.strip()), "")
    return (line if len(line) <= TASK_TITLE else line[:TASK_TITLE - 1] + "…") or None


def _leader_state(project, pane):
    from . import live
    if pane is None: return "sleeping"
    s = live.state(project)
    if s in ("question", "waiting"): return "waiting"
    return "working" if s == "working" or pane["idle_s"] < 4 else "idle"

def _project(project):
    values = _values(project)
    panes = {x["title"]: x for x in core.list_panes(project)} if core.sess(project) in core.alive() else {}
    team = crew.roster().get(project, {})
    tasks = core.task_list(project)
    lead = panes.get(crew.LEADER)
    current = next((t for t in tasks if t["status"] == "doing" and t.get("owner") == crew.LEADER), None)
    queued = [{"id": i["id"], "from": "you" if i["from"] == core.HUMAN else i["from"], "text": _mask(i["text"], values), "ts": i["ts"]}
              for i in crew.inbox(project, "queued")]
    agents = [{"name": "@" + crew.alias_of(project), "state": _leader_state(project, lead),
               "model": (team.get(crew.LEADER) or {}).get("link", ""),
               "task": _title(current["title"], values) if current else None, "queued": queued}]
    agents += [{"name": n, "state": "working" if panes[n]["idle_s"] < 4 else "idle", "model": m.get("link", ""),
                "task": _title(m.get("task"), values), "queued": []}
               for n, m in sorted(team.items()) if m.get("role") == "worker" and n in panes]
    return {"project": project, "alias": crew.alias_of(project), "agents": agents,
            "tasks": {s: sum(1 for t in tasks if t["status"] == s) for s in ("todo", "doing")}}

def status():
    rows = [_project(p) for p in core.ordered_projects()
            if not p.startswith("_") and crew.enabled(p) and not (core.load_projects().get(p) or {}).get("host")]
    return {"projects": rows}


def allow_screen(device_id):
    now = time.monotonic()
    with _LOCK:
        if now - _ASKED.get(device_id, -SCREEN_EVERY_S) < SCREEN_EVERY_S: return False
        _ASKED[device_id] = now
    return True

def screen(project, pane=""):
    """pane: an agent's name from status() (the leader is also "" or "leader"), or its tmux id -> {pane, text, ts}"""
    from . import web
    team = crew.roster().get(project, {})
    mine = {n for n, m in team.items() if m.get("role") == "worker"} | {crew.LEADER}
    panes = core.list_panes(project) if core.sess(project) in core.alive() else []
    want = crew.LEADER if pane in ("", "leader", "@" + crew.alias_of(project)) else pane
    pn = next((x for x in panes if x["title"] in mine and want in (x["title"], x["id"])), None)
    if pn is None:
        if want == crew.LEADER: return {"pane": None, "text": "", "ts": time.time()}       # asleep
        raise ValueError("no such agent")
    key, now = (project, pn["id"]), time.time()
    hit = _SCREENS.get(key)
    if hit and 0 <= now - hit[0] < SCREEN_CACHE_S: return hit[1]
    text = _mask(web.screen(project, pn["id"], SCREEN_LINES)["text"], _values(project))
    text = "\n".join(text.split("\n")[-SCREEN_LINES:])
    out = {"pane": "@" + crew.alias_of(project) if pn["title"] == crew.LEADER else pn["title"], "text": text, "ts": now}
    _SCREENS[key] = (now, out)
    return out


def project_id(name):
    """the phone may send what status() shows (the alias) or the project id"""
    return crew.project_of(name) or str(name or "")

def force(project, item_id):
    """Send now, for one queued message"""
    if not item_id: raise ValueError("which message? send its id")
    return crew.force_send(project, item_id)
