"""Events that need Kleber, for his PHONE (Kleber 10/12: he never sees desktop notifications).

dev raid only collects them; Luna polls the hub tool notify_events every ~20 s, stores and pushes each one (PWA push,
launcher, WhatsApp fallback for urgent unopened ones) and calls notify_ack. Desktop notifications are only a fallback
for events nobody acked.

Sources: a report to Kleber whose first line is `[alias] DEPLOYED|READY TO TEST|BLOCKED|NEED-DECISION|FAILED: ...`
(core.team_post), every approval request (core.ask_approval), root-node deploy reports, and from the crew loop
(tick): server overload (incident) and PRs that wait for Kleber (pr)."""
import fcntl, json, re, time
from . import core

KEEP = 500
KINDS = {"DEPLOYED": ("deployed", "normal"), "READY TO TEST": ("ready_to_test", "normal"),
         "BLOCKED": ("blocked", "urgent"), "NEED-DECISION": ("decision", "urgent"), "FAILED": ("incident", "urgent")}
_HEAD = re.compile(r"^\s*\[([^\]]{1,40})\]\s*(DEPLOYED|READY TO TEST|BLOCKED|NEED-DECISION|FAILED)\s*:?\s*(.*)$", re.I)
_URL = re.compile(r"https?://\S+")


def _file(): return core.DATA / "notify.jsonl"


def _read():
    try: lines = _file().read_text().splitlines()
    except FileNotFoundError: return []
    out = []
    for l in lines:
        try: out.append(json.loads(l))
        except ValueError: pass
    return out


def emit(kind, priority, project, title, body="", link=""):
    """record one event (never raises: a notification must not break the caller)"""
    try:
        _file().parent.mkdir(parents=True, exist_ok=True)
        with open(_file(), "a+") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            f.seek(0); lines = f.read().splitlines()
            last = 0
            for l in reversed(lines):
                try: last = int(json.loads(l)["id"]); break
                except (ValueError, KeyError, TypeError): continue
            ev = {"id": last + 1, "ts": time.time(), "priority": "urgent" if priority == "urgent" else "normal",
                  "kind": kind, "project": project or "", "title": str(title)[:140], "body": str(body)[:600],
                  "link": str(link)[:500], "acked": False}
            lines = (lines + [json.dumps(ev, ensure_ascii=False)])[-KEEP:]
            f.seek(0); f.truncate(); f.write("\n".join(lines) + "\n")
        return ev
    except Exception:
        return None


AUTO_DEPLOYERS = ("luna-deploy", "root-deploy")          # the root node's own deploy reports (plain text)


def from_report(project, text, frm=""):
    """a message to Kleber: an event when its first line is one of the report heads above, or a root-node deploy report"""
    lines = (text or "").strip().splitlines()
    m = _HEAD.match(lines[0]) if lines else None
    if not m and frm in AUTO_DEPLOYERS and lines:
        failed = bool(re.search(r"\b(fail|failed|rolled back|went back|stopped)\b", text, re.I))
        links = _URL.findall(text)
        return emit("incident" if failed else "deployed", "urgent" if failed else "normal", project, lines[0],
                    "\n".join(lines[1:]), links[-1] if links else "")
    if not m: return None
    kind, prio = KINDS[m.group(2).upper()]
    rest = [l for l in lines[1:] if l.strip() and not l.strip().upper().startswith("ASK: NONE")]
    links = _URL.findall(text)
    body = "\n".join(l for l in rest if not _URL.fullmatch(l.strip()))
    return emit(kind, prio, project, f"[{m.group(1)}] {m.group(3)}".strip(), body, links[-1] if links else "")


def events(since_id=0, limit=100):
    evs = [e for e in _read() if int(e.get("id", 0)) > int(since_id or 0)]
    evs = evs[-max(1, min(int(limit), 200)):]
    return {"events": evs, "last_id": int(evs[-1]["id"]) if evs else int(since_id or 0)}


def unacked(min_age=120, max_age=3600, now=None):
    """events Luna did not take within min_age seconds: the desktop fallback shows only these"""
    now = now or time.time()
    return [e for e in _read() if not e.get("acked") and min_age <= now - e.get("ts", 0) <= max_age]


def ack(eid):
    """Luna has the event: the desktop fallback stays quiet for it"""
    try:
        with open(_file(), "r+") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            lines, hit = f.read().splitlines(), False
            for i, l in enumerate(lines):
                try: e = json.loads(l)
                except ValueError: continue
                if str(e.get("id")) == str(eid):
                    e["acked"] = True; lines[i] = json.dumps(e, ensure_ascii=False); hit = True
            f.seek(0); f.truncate(); f.write("\n".join(lines) + "\n")
        return hit
    except FileNotFoundError:
        return False


# hub tools (Luna only)
def _luna_only():
    if core.whoami(None) != "luna": raise ValueError("notify_events and notify_ack are for Luna only")


def t_notify_events(a):
    _luna_only()
    return events(a.get("since_id", 0), a.get("limit", 100))


def t_notify_ack(a):
    _luna_only()
    return {"ok": ack(a.get("id"))} if a.get("id") is not None else {"error": "id is required"}


def catalog():
    from .tools import _s
    return {
        "notify_events": ("Events that need Kleber, for his phone (Luna only): deployed, approval, ready_to_test, blocked, "
                          "decision, incident. since_id= the last id you have. Returns {events:[{id, ts, priority: urgent|normal, "
                          "kind, project, title, body, link, acked}], last_id}",
                          _s({"since_id": {"type": "integer"}, "limit": {"type": "integer"}}), t_notify_events),
        "notify_ack": ("Luna has stored/pushed this event (Luna only): the desktop fallback stays quiet for it",
                       _s({"id": {"type": "integer"}}, ["id"]), t_notify_ack),
    }


# ---------------------------------------------------------------- sources the crew loop checks (devraid crew watch)
LOAD_EVERY, PR_EVERY, INCIDENT_COOLDOWN = 60, 600, 1800
_tick = {"load": 0.0, "pr": 0.0, "hot": 0}


def _state_file(): return core.DATA / "notify-state.json"


def _state():
    try: return json.loads(_state_file().read_text())
    except (FileNotFoundError, ValueError): return {}


def _save(st): core.write_json_atomic(_state_file(), st)


def _overloaded():
    """(True, why) when the server is in trouble: load above 2x the CPUs or under 400 MB of free memory"""
    import os
    try:
        load = os.getloadavg()[0]; cpus = os.cpu_count() or 1
        free = next((int(l.split()[1]) // 1024 for l in open("/proc/meminfo") if l.startswith("MemAvailable:")), None)
    except OSError: return False, ""
    why = []
    if load > 2 * cpus: why.append(f"load {load:.1f} on {cpus} CPUs")
    if free is not None and free < 400: why.append(f"only {free} MB of memory free")
    return bool(why), ", ".join(why)


def check_load(now=None):
    """an urgent incident when the server stays overloaded for 2 checks in a row (once per 30 min)"""
    now = now or time.time()
    hot, why = _overloaded()
    _tick["hot"] = _tick["hot"] + 1 if hot else 0
    st = _state()
    if _tick["hot"] >= 2 and now - st.get("last_incident", 0) > INCIDENT_COOLDOWN:
        st["last_incident"] = now; _save(st)
        return emit("incident", "urgent", "", "The server is overloaded",
                    f"{why}. Heavy jobs should wait (devraid heavy runs one at a time).")
    return None


def check_prs():
    """a PR that waits for Kleber (Luna may not approve it): one event per PR"""
    from . import prs
    st = _state(); seen = set(st.get("prs_seen", [])); out = []
    for x in prs.inbox():
        key = f"{x.get('project')}#{x.get('number')}"
        if x.get("draft") or x.get("luna_can_approve") or key in seen: continue
        seen.add(key)
        out.append(emit("pr", "normal", x.get("project", ""), f"PR waits for you: {x.get('title', '')}",
                        x.get("summary") or x.get("risk_why") or "", x.get("url", "")))
    st["prs_seen"] = sorted(seen)[-500:]; _save(st)
    return [e for e in out if e]


def tick():
    """called by the crew loop: lines for its log"""
    now, lines = time.time(), []
    if now - _tick["load"] >= LOAD_EVERY:
        _tick["load"] = now
        if check_load(now): lines.append("incident: server overloaded")
    if now - _tick["pr"] >= PR_EVERY:
        _tick["pr"] = now
        n = len(check_prs())
        if n: lines.append(f"{n} PR(s) waiting for Kleber")
    return lines
