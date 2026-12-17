"""Events that need Kleber, for his PHONE (Kleber 10/12: he never sees desktop notifications).

dev raid only collects them; Luna polls the hub tool notify_events every ~20 s, stores and pushes each one (PWA push,
launcher, WhatsApp fallback for urgent unopened ones) and calls notify_ack. Desktop notifications are only a fallback
for events nobody acked.

Sources: a report to Kleber whose first line is `[alias] DEPLOYED|READY TO TEST|DONE|BLOCKED|NEED-DECISION|FAILED: ...`
(core.team_post), every approval request (core.ask_approval), root-node deploy reports, and from the crew loop
(tick): server overload (incident) and PRs that wait for Kleber (pr). Also finished tasks (task_done, task_blocked), the
optional signed webhook and the callbacks of tasks and workers (docs/notify.md)."""
import fcntl, hashlib, hmac, json, re, threading, time, urllib.request
from . import core

KEEP = 500
KINDS = {"DEPLOYED": ("deployed", "normal"), "DONE": ("done", "normal"), "READY TO TEST": ("ready_to_test", "normal"),
         "BLOCKED": ("blocked", "urgent"), "NEED-DECISION": ("decision", "urgent"), "FAILED": ("incident", "urgent")}
_HEAD = re.compile(r"^\s*\[([^\]]{1,40})\]\s*(DEPLOYED|READY TO TEST|DONE|BLOCKED|NEED-DECISION|FAILED)\b\s*:?\s*(.*)$", re.I)
_URL = re.compile(r"https?://\S+")
_HTTPS = re.compile(r"https://[^\s<>()\[\]\"'`]+")
# Kleber 17/12: too much text. These kinds are for Luna's morning/night summary, not a push to his phone; decisions,
# approvals, blocked and incidents still reach him at once. [notify] digest_kinds overrides the list ([] = push all).
DIGEST_KINDS = ("done", "deployed", "ready_to_test", "task_done", "pr")
MAX_WATCHERS = 5
WEBHOOK_TIMEOUT, WEBHOOK_RETRIES, WEBHOOK_PAUSE = 5, 2, 0.5


def _file(): return core.DATA / "notify.jsonl"


def _read():
    try: lines = _file().read_text().splitlines()
    except FileNotFoundError: return []
    out = []
    for l in lines:
        try: out.append(json.loads(l))
        except ValueError: pass
    return out


def digest_kinds():
    try: v = (core.load_config().get("notify") or {}).get("digest_kinds")
    except Exception: v = None
    return set(DIGEST_KINDS if v is None else [str(x) for x in v])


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
                  "kind": kind, "project": project or "", "title": str(title)[:140], "body": str(body)[:2800 if kind == "approval" else 600],
                  "link": str(link)[:500], "acked": False}
            if priority != "urgent" and kind in digest_kinds(): ev["digest"] = True     # summary only, no push
            lines = (lines + [json.dumps(ev, ensure_ascii=False)])[-KEEP:]
            f.seek(0); f.truncate(); f.write("\n".join(lines) + "\n")
        _push(ev)
        return ev
    except Exception:
        return None


def _log(what, e):
    try: core.log_event({"event": "NotifyError", "message": f"{what}: {e}"[:300]})
    except Exception: pass


# ---------------------------------------------------------------- webhook: the same event, pushed at once ([notify] webhook_url)
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k): return None


def sign(body, key): return "sha256=" + hmac.new(key.encode(), body, hashlib.sha256).hexdigest()


def _post(url, ev):
    try:
        from . import hub
        key = hub.token()
        if not key: return _log("webhook", "no hub token, nothing sent")
        body = json.dumps(ev, ensure_ascii=False).encode()
        req = urllib.request.Request(url, data=body, method="POST",
                                     headers={"Content-Type": "application/json", "X-Devraid-Signature": sign(body, key)})
        opener = urllib.request.build_opener(_NoRedirect)
        for attempt in range(1 + WEBHOOK_RETRIES):
            try:
                with opener.open(req, timeout=WEBHOOK_TIMEOUT): return
            except Exception as e:
                if attempt == WEBHOOK_RETRIES: return _log("webhook", e)
                time.sleep(WEBHOOK_PAUSE)
    except Exception as e:
        _log("webhook", e)


def _push(ev):
    """send the event to the configured webhook in the background (not a daemon thread: a CLI call waits for it)"""
    try:
        url = str((core.load_config().get("notify") or {}).get("webhook_url") or "").strip()
        if not url.lower().startswith(("http://", "https://")): return None
        t = threading.Thread(target=_post, args=(url, ev), name="notify-webhook"); t.start()
        return t
    except Exception as e:
        _log("webhook", e)


# ---------------------------------------------------------------- finished tasks: events and on_done callbacks
def first_link(*texts):
    for t in texts:
        m = _HTTPS.search(t or "")
        if m: return m.group(0).rstrip(".,;:!?*_")
    return ""


def targets(value, project):
    """on_done as given (a list or "a, b") -> clean targets, no repeats: '@alias', 'luna', 'human' or an agent name"""
    from . import crew
    if isinstance(value, str): value = value.split(",")
    out, seen = [], set()
    for raw in value or []:
        x = " ".join(str(raw).split())
        if not x: continue
        low = x.lower()
        if low.lstrip("@") in (*crew.MASTERS, "master"): x = "luna"
        elif low.lstrip("@") in (core.HUMAN, "human"): x = core.HUMAN
        elif low == crew.LEADER.lower(): x = f"@{crew.alias_of(project)}"
        elif x.startswith("@"):
            p = crew.project_of(x)
            if not p: raise ValueError(f"no project {x}")
            x = f"@{crew.alias_of(p)}"
        elif len(x) > 60 or "@" in x: raise ValueError(f"bad target {x[:60]!r}: '@alias', 'luna', 'human' or an agent name")
        if x.lower() not in seen: seen.add(x.lower()); out.append(x)
    if len(out) > MAX_WATCHERS: raise ValueError(f"at most {MAX_WATCHERS} targets per task")
    return out


def _send(project, who, target, text):
    """one callback, by the same ways as team_post"""
    from . import crew, tools
    nick = f"@{crew.alias_of(project)}" if who == crew.LEADER else who
    if target == "luna":
        if who in crew.MASTERS: return                                  # she finished it herself
        crew.to_master(project, text, frm=nick, force=True)             # she asked: called even without a question
    elif target == core.HUMAN:
        core.team_post(project, who, core.HUMAN, text, kind="task")
    elif target.startswith("@"):
        p = crew.project_of(target)
        if not p: raise ValueError(f"no project {target}")
        if p == project and who == crew.LEADER: return                  # a leader never wakes itself
        crew.wake(p, nick, text)
    else:
        m = core.team_post(project, who, target, text, kind="task")
        pid = core.resolve_pane(project, target)
        pane = next((x for x in core.list_panes(project) if x["id"] == pid), None) if pid else None
        if pane and tools._deliverable(project, pane):
            core.type_into(project, pid, " ".join(f"[team message from {m['from']}] {m['text']}".split()))


def task_closed(project, task, who, event=True):
    """a task became done or blocked: the event for the phone (event=) and one message per on_done target.
    Never raises: finishing a task must not fail because of a notification."""
    tid, status, result = task.get("id"), task.get("status"), task.get("result") or ""
    link = first_link(result)
    if event and task.get("by") in (core.HUMAN, "luna"):                # less noise: only what Kleber or Luna asked for
        try:
            from . import crew
            emit(f"task_{status}", "urgent" if status == "blocked" else "normal", project,
                 f"[{crew.alias_of(project)}] {task.get('title', '')}", result.strip(), link)
        except Exception as e:
            _log(f"task {tid} event", e)
    text = (f"Task {tid} {status} in #{project}: {task.get('title', '')}" + (f"\n{result}" if result else "")
            + (f"\n{link}" if link and not result.rstrip().endswith(link) else ""))
    _tell(project, who, task.get("on_done"), text, f"task {tid}")


def worker_closed(project, result, notify_to):
    """a worker with spawn_worker(notify_to=) ended: one message per target. result: its crew result. Never raises."""
    try:
        rp = result.get("report") or {}
        text = (rp.get("result") or result.get("summary") or "").strip()
        link = first_link(text, *[str(x) for x in rp.get("evidence") or []])
        msg = (f"Worker report ({rp.get('status') or result.get('status')}) in #{project}: {result.get('task', '')}"
               + (f"\n{text}" if text else "") + (f"\n{link}" if link and not text.endswith(link) else ""))
        from . import crew
        _tell(project, crew.LEADER, notify_to, msg, f"worker {result.get('worker')}")
    except Exception as e:
        _log("worker callbacks", e)


def _tell(project, who, notify_to, text, what):
    for target in notify_to or []:
        try: _send(project, who, target, text)
        except Exception as e: _log(f"{what} -> {target}", e)


AUTO_DEPLOYERS = ("luna-deploy", "root-deploy")          # the root node's own deploy reports (plain text)


def from_report(project, text, frm=""):
    """a message to Kleber: an event when its first line is one of the report heads above, or a root-node deploy report"""
    lines = (text or "").strip().splitlines()
    m = _HEAD.match(lines[0]) if lines else None
    if not m and frm in AUTO_DEPLOYERS and lines:
        if re.match(r"\S+ deploying [0-9a-f]{12}\b", lines[0]): return None     # a start: nothing is deployed yet
        failed = bool(re.search(r"\b(fail|failed|rolled back|went back|stopped)\b", text, re.I))
        links = _URL.findall(text)
        return emit("incident" if failed else "deployed", "urgent" if failed else "normal", project, lines[0],
                    "\n".join(lines[1:]), links[-1] if links else "")
    if not m: return None
    kind, prio = KINDS[m.group(2).upper()]
    rest = [l for l in lines[1:] if l.strip() and not l.strip().upper().startswith("ASK: NONE")]
    links = _URL.findall(text)
    body = "\n".join(l for l in rest if not _URL.fullmatch(l.strip()))
    link = first_link(text) if kind == "done" else (links[-1] if links else "")
    return emit(kind, prio, project, f"[{m.group(1)}] {m.group(3)}".strip(), body, link)


def events(since_id=0, limit=100):
    evs = [e for e in _read() if int(e.get("id", 0)) > int(since_id or 0)]
    evs = evs[-max(1, min(int(limit), 200)):]
    return {"events": evs, "last_id": int(evs[-1]["id"]) if evs else int(since_id or 0)}


def unacked(min_age=120, max_age=3600, now=None):
    """events Luna did not take within min_age seconds: the desktop fallback shows only these"""
    now = now or time.time()
    return [e for e in _read() if not e.get("acked") and not e.get("digest") and min_age <= now - e.get("ts", 0) <= max_age]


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
                          "decision, incident, task_done, task_blocked, done. since_id= the last id you have. "
                          "Returns {events:[{id, ts, priority: urgent|normal, kind, project, title, body, link, acked, digest?}], last_id}. "
                          "digest: true = for the morning/night summary only, do not push it to Kleber's phone",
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
                    f"{why}. Heavy jobs should wait (devraid heavy queues them).")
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
