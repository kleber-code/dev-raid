"""The crew's Kanban: every crew project's task board (core.task_list) as ONE board, for the web (#kanban) and Neovim
(`devraid view kanban`). Only the agents' work: Luna's Kanban (Kleber's personal tasks) is never read here.

board()  -> columns (To do, Doing, Blocked, Done in the last 7 days) of cards + today's flow per project
detail() -> one card + its text, its result, the workers that had it and the channel lines that name it
move()   -> change a card's status; Kleber only"""
import re, time

from . import core, crew, palette, profiles

COLUMNS = (("todo", "To do"), ("doing", "Doing"), ("blocked", "Blocked"), ("done", "Done"))
DONE_DAYS = 7
LINES_MAX = 50
_URL = re.compile(r"https://[^\s<>\"'`\])}|]+")
_PR = re.compile(r"https://github\.com/[\w.-]+/[\w.-]+/pull/\d+")


def projects():
    """the crew's boards: every local project with a crew or with tasks"""
    db = core.load_projects()
    return [p for p in core.ordered_projects()
            if isinstance(db.get(p), dict) and not p.startswith("_") and not db[p].get("host")
            and (db[p].get("crew") or core.task_list(p))]


def links(text):
    """the pull requests and sites named in a task result -> [{kind: pr|site, url, label}]"""
    out, seen = [], set()
    for url in _URL.findall(text or ""):
        url = url.rstrip(".,;:!?*_")
        pr = _PR.match(url)
        if pr: url, kind, label = pr.group(0), "pr", "PR #" + pr.group(0).rsplit("/", 1)[1]
        else:
            host = url[len("https://"):].split("/")[0].split("?")[0].lower()
            if host == "github.com" or "." not in host: continue          # a branch or a commit is not a deploy
            kind, label = "site", host
        if url not in seen:
            seen.add(url); out.append({"kind": kind, "url": url, "label": label})
    return out


def card(project, t, saved=None):
    """saved: the profiles file already read (profiles._load), for a whole board"""
    owner = crew._nick(project, t.get("owner") or "") if t.get("owner") else ""
    alias = crew.alias_of(project)
    who = profiles.get(owner, saved) if owner else {}
    return {"id": t.get("id", ""), "project": project, "alias": alias, "color": palette.slot(alias),
            "title": t.get("title", ""), "status": t.get("status", "todo"), "owner": owner,
            "icon": who.get("icon", ""), "initial": who.get("initial", ""),
            "featured": who.get("featured", False), "image_url": who.get("image_url", ""), "owner_color": palette.slot(owner) if owner else "system",
            "created": t.get("created") or 0, "updated": t.get("updated") or 0, "links": links(t.get("result", ""))}


def today_start(now=None):
    lt = time.localtime(now or time.time())
    return time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1))


def board(project=None, since=None, now=None):
    """since: when "today" began for the person looking (unix time; default: the server's midnight).
    A task "moved today" when it was added or changed status since then."""
    now = now or time.time()
    since = float(since or today_start(now))
    cols = {k: [] for k, _ in COLUMNS}
    saved = profiles._load()
    flow, tags = [], []
    for p in projects():
        alias = crew.alias_of(p); tasks = core.task_list(p)
        tags.append({"project": p, "alias": alias, "color": palette.slot(alias)})
        moved = [t for t in tasks if (t.get("updated") or 0) >= since]
        if moved:
            flow.append({**tags[-1], "moved": len(moved), "done": sum(t.get("status") == "done" for t in moved)})
        if project and p != project: continue
        for t in tasks:
            st = t.get("status")
            if st not in cols or (st == "done" and now - (t.get("updated") or 0) > DONE_DAYS * 86400): continue
            cols[st].append(card(p, t, saved))
    for k, cards in cols.items():                       # the queue in its order; the rest: latest change first
        cards.sort(key=lambda c: c["created"] if k == "todo" else -c["updated"])
    return {"ts": now, "projects": tags, "flow": sorted(flow, key=lambda f: -f["moved"]),
            "columns": [{"id": k, "name": n, "cards": cols[k]} for k, n in COLUMNS]}


def _find(project, tid):
    if project not in projects(): raise ValueError("unknown project")
    t = next((x for x in core.task_list(project) if x.get("id") == tid), None)
    if not t: raise ValueError("no such task (it may have been deleted)")
    return t


def lines(project, tid):
    """the messages of the project's channel and of #main that name this task"""
    rx = re.compile(rf"(?<![0-9A-Za-z]){re.escape(tid)}(?![0-9A-Za-z])")
    out = []
    for ch in (project, crew.GENERAL):
        for m in core.team_read(ch, limit=500):
            if ch == crew.GENERAL and m.get("via") == project: continue       # a mirrored copy: already in the project's
            text = m.get("text") or ""
            if not rx.search(text): continue
            src = m.get("via") or ch
            frm = crew._nick(src, m.get("from", ""))
            out.append({"id": m.get("id"), "ts": m.get("ts", 0), "from": frm, "to": crew._nick(src, m.get("to", "all")),
                        "channel": crew.channel_name(ch), "color": palette.slot(frm), "text": text[:2000]})
    return sorted(out, key=lambda x: x["ts"])[-LINES_MAX:]


def workers(project, tid):
    """results of the crew workers whose task text names this card"""
    rx = re.compile(rf"(?<![0-9A-Za-z]){re.escape(tid)}(?![0-9A-Za-z])")
    return [{"worker": r.get("worker", ""), "status": r.get("status", ""), "summary": (r.get("summary") or "")[:2000],
             "branch": r.get("branch") or "", "model": r.get("model") or ""}
            for r in crew.results(project) if rx.search(str(r.get("task") or ""))][-5:]


def detail(project, tid):
    t = _find(project, tid)
    return {**card(project, t), "detail": t.get("detail", ""), "result": t.get("result", ""), "by": t.get("by", ""),
            "workers": workers(project, tid), "lines": lines(project, tid)}


def move(project, tid, status, who):
    """Kleber moves a card. Agents are refused: they close their tasks with task_finish / task_report."""
    if who != core.HUMAN or not crew.is_human(): raise PermissionError("only Kleber can move a card")
    if status not in core.TASK_STATES: raise ValueError(f"status must be one of {core.TASK_STATES}")
    _find(project, tid)
    old, t = core.task_move(project, tid, status)
    if old != status:                                  # the agents see it in their channel; nothing is woken or sent
        core.team_post(project, "crew", "all", f"Kanban: Kleber moved task {tid} from {old} to {status}: {t['title']}",
                       kind="crew")
    return card(project, t)
