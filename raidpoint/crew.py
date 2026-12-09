"""The crew: /dev/raid as an IRC of AI agents.

Channels are projects (#<project>) plus #general. Each project has a LEADER that is permanent: the supervisor keeps it
running and, when its terminal dies, starts it again resuming its conversation. A leader works itself or spawns WORKERS
(one per task, each in its own git worktree) that end with their task. Above them is the MASTER (Suna, the human's
assistant) in #general.

Which model an agent uses comes from its tier's CHAIN, tried in order; a provider that ran out of quota is LOCKED until it
resets (the "rail of locks") and the next link is used:

    leader:  claude:opus   -> agy:gemini-pro-orchestrator-argon -> agy:gemini-4-hydrogen-high -> openrouter:deepseek/deepseek-v4-pro
    worker:  claude:sonnet -> agy:gemini-pro-orchestrator-argon -> agy:gemini-4-hydrogen-high -> openrouter:z-ai/glm-5.3
    thinker: claude:opus   -> agy:claude-opus-5-5-high          -> openrouter:deepseek/deepseek-v4-pro   (the `think` tool)

Override them in config.toml [crew] (leader / worker / thinker = ["provider:model", ...]); [crew] yolo = true starts the
agents without permission prompts. Locks live in data/locks.json; the roster in data/crew.json. Stdlib only."""
import json, os, re, shlex, shutil, subprocess, time
from . import core

DEFAULT_CHAINS = {
    "leader": ["claude:opus", "agy:gemini-pro-orchestrator-argon", "agy:gemini-4-hydrogen-high", "openrouter:deepseek/deepseek-v4-pro"],
    "worker": ["claude:sonnet", "agy:gemini-pro-orchestrator-argon", "agy:gemini-4-hydrogen-high", "openrouter:z-ai/glm-5.3"],
    "thinker": ["claude:opus", "agy:claude-opus-5-5-high", "openrouter:deepseek/deepseek-v4-pro"],
}
LOCKS = core.DATA / "locks.json"
ROSTER = core.DATA / "crew.json"
LEADER = "Lead"                                   # pane title of a project's leader (its nick in the channel is @alias)
CREWDIR = core.DATA / "crew"                      # <project>/inbox.json (durable inbox) and state.json (idle tracking)
STALL_S = 450                                     # a worker whose screen is frozen this long is interrupted (Hermes: 15 x 30 s)
STALL_GRACE_S = 120                               # ...and finished as `stalled` if it is still frozen after this
SLEEP_AFTER_S = 20 * 60                           # a leader idle this long, with no workers and an empty inbox, sleeps
MENTION_RE = re.compile(r"(?<![\w@])@([a-z0-9][a-z0-9_-]{0,31})", re.I)
WORKER_PREFIX = "w-"                              # workers are named w-<name>
CLAUDE_MAX_PCT = 97                               # Claude counts as out of quota at this % of the 5h or 7d window
DEFAULT_LOCK_S = 3600
# what agents print when a provider runs out (checked on the last lines of their screen)
LIMIT_RE = re.compile(r"(usage limit|rate[- ]limit(ed)?|quota (exceeded|exhausted|reached)|limit reached|hit your limit|"
                      r"out of (credits|usage|quota)|insufficient (credits|quota)|resource[_ ]exhausted|too many requests|\b429\b)", re.I)


# ---------------------------------------------------------------- config
def cfg():
    return core.load_config().get("crew") or {}

def chain(tier):
    c = cfg().get(tier)
    return [str(x) for x in c] if isinstance(c, list) and c else list(DEFAULT_CHAINS.get(tier, []))

def yolo():
    return bool(cfg().get("yolo", False))

def provider(link):
    return link.split(":", 1)[0]


# ---------------------------------------------------------------- the rail of locks
def locks():
    try: d = json.loads(LOCKS.read_text())
    except Exception: d = {}
    now = time.time()
    return {p: v for p, v in (d if isinstance(d, dict) else {}).items() if isinstance(v, dict) and v.get("until", 0) > now}

def lock(prov, seconds=DEFAULT_LOCK_S, reason=""):
    d = locks(); d[prov] = {"until": time.time() + max(60, int(seconds)), "reason": reason[:200]}
    core.write_json_atomic(LOCKS, d)
    core.log_event({"event": "CrewLock", "provider": prov, "reason": reason[:200]})

def unlock(prov):
    d = locks(); d.pop(prov, None); core.write_json_atomic(LOCKS, d)

def _claude_state():
    """(available, reason): Claude's plan windows from the statusline (fresh data only)"""
    ps = core.plan_status() or {}
    if ps.get("age_s", 1e9) > 1800: return True, ""
    for k, lbl in (("five_hour", "5h"), ("seven_day", "7d")):
        w = ps.get(k) or {}
        if (w.get("used_percentage") or 0) >= CLAUDE_MAX_PCT:
            return False, f"Claude {lbl} window at {w['used_percentage']:.0f}%"
    return True, ""

def available(link):
    """(ok, reason) for one link of a chain"""
    prov, _, model = link.partition(":")
    lk = locks().get(prov)
    if lk: return False, f"locked: {lk.get('reason') or 'out of quota'} (until {time.strftime('%H:%M', time.localtime(lk['until']))})"
    if prov == "claude":
        if not shutil.which("claude"): return False, "claude is not installed"
        return _claude_state()
    if prov == "agy":
        return (True, "") if shutil.which("agy") else (False, "agy is not installed")
    if prov == "cmd":                                  # any CLI as a link: "cmd:aider --model x"
        try: exe = shlex.split(model)[0]
        except (ValueError, IndexError): return False, "empty command"
        return (True, "") if shutil.which(exe) else (False, f"{exe} is not installed")
    if prov == "openrouter":
        try:
            from . import llm
            ok = bool(os.environ.get(llm.KEY_NAME, "").strip()) or llm.has_global_key()
        except Exception: ok = False
        return (True, "") if ok else (False, "no OpenRouter key (raidpoint openrouter key)")
    return False, f"unknown provider {prov!r}"

def pick(tier):
    """the first available link of the tier's chain, or None"""
    for link in chain(tier):
        if available(link)[0]: return link
    return None


# ---------------------------------------------------------------- how each link starts
def command(link, resume=False):
    prov, _, model = link.partition(":")
    q = shlex.quote(model)
    if prov == "claude":
        return f"claude --model {q}" + (" --dangerously-skip-permissions" if yolo() else "") + (" --continue" if resume else "")
    if prov == "agy":
        return f"agy --model {q}" + (" --dangerously-skip-permissions" if yolo() else "") + (" --continue" if resume else "")
    if prov == "openrouter":
        return f"raidpoint agent --model {q}" + (" --mode yolo" if yolo() else "") + (" -c" if resume else "")
    if prov == "cmd": return model
    raise ValueError(f"unknown provider {prov!r}")

def oneshot_argv(link, prompt):
    """a single question to a link, answered on stdout (the `think` tool)"""
    prov, _, model = link.partition(":")
    if prov == "claude": return ["claude", "-p", "--model", model, prompt]
    if prov == "agy": return ["agy", "-p", "--model", model, prompt]
    if prov == "openrouter": return ["raidpoint", "ask", "--model", model, "--no-tools", prompt]
    if prov == "cmd": return shlex.split(model) + [prompt]
    raise ValueError(f"unknown provider {prov!r}")


# ---------------------------------------------------------------- roster
def roster():
    try: d = json.loads(ROSTER.read_text())
    except Exception: d = {}
    return d if isinstance(d, dict) else {}

def _save(d): core.write_json_atomic(ROSTER, d)

def _set(project, name, info):
    d = roster(); d.setdefault(project, {})[name] = info; _save(d)

def members(project):
    """the crew of a project as the channel sees it: name, role, model, state, pane"""
    panes = {x["title"]: x for x in core.list_panes(project)} if core.sess(project) in core.alive() else {}
    out = []
    for name, info in roster().get(project, {}).items():
        pn = panes.get(name)
        out.append({**info, "name": name, "pane": pn["id"] if pn else None,
                    "state": ("gone" if not pn else ("working" if pn["idle_s"] < 4 else "idle"))})
    return sorted(out, key=lambda m: (m.get("role") != "leader", m["name"]))

def enabled(project):
    return bool((core.load_projects().get(project) or {}).get("crew"))

def enable(project, on=True):
    def f(db):
        if on: db[project]["crew"] = True
        else: db[project].pop("crew", None)
    core.update_projects(f)


# ---------------------------------------------------------------- prompts
def leader_prompt(project, handover=""):
    base = (f"You are the LEADER of the project '{project}' in /dev/raid, a team of AI agents that works like IRC: this project "
            f"is the channel #{project} and your nick is @{alias_of(project)}; the human (Kleber) and the master (Suna, in "
            "#general) wake you with an @mention. You are permanent but you sleep when idle: your terminal closes and the "
            "next @mention resumes this same conversation, with the new messages. Your job: keep the project moving. Read the "
            "task board (task_list) and the channel (team_read); do small things yourself; for bigger or parallel work call "
            "spawn_worker(task=...) — each worker gets its own git worktree and branch and reports back. Follow them with "
            "list_agents / read_output, review their branches, merge what is good, and report to the channel with team_post "
            "(to='human' when you finish something, are blocked or need a decision). Use `think` for a second opinion on hard "
            "problems. Record lessons with memory_add.")
    return base + (f"\n\nHANDOVER: {handover}" if handover else "\n\nStart by reading the task board and the channel, then wait for instructions or continue the open work.")

def worker_prompt(project, task, by):
    return (f"You are a WORKER of the project '{project}' in /dev/raid, started by {by}. Do exactly this task, in this folder "
            "(your own git worktree): commit and push your branch, then post a 2-4 line summary with "
            f"team_post(to='{LEADER}', text='DONE: ...') — that message is your result and your terminal closes after it. "
            f"If you cannot finish, post team_post(to='{LEADER}', text='FAILED: <why>'). You cannot start workers, write "
            "memory or message anyone else.\n\nTASK: " + task)


# ---------------------------------------------------------------- actions
def _spawn(project, name, link, prompt, worktree, resume=False):
    from . import tools
    ag = {"name": name, "cmd": command(link, resume)}
    cmd, keys = core.agent_launch_cmd(ag, prompt, project)
    if link.startswith("agy:") and prompt and not resume:              # agy takes the first prompt with -i
        cmd = command(link, resume) + " -i " + shlex.quote(prompt)
    pid, d, err = core.spawn_pane(project, name, cmd, worktree)
    if not pid: raise RuntimeError(err or "could not open the pane")
    if keys:
        time.sleep(4); core.type_into(project, pid, prompt)
    core.register_agent(project, pid, name, "", "crew")
    return pid, d

def ensure_leader(project, handover="", messages=None):
    """start the project's leader (if it is not running), resuming its conversation when the model is the same;
    `messages` (inbox items) are handed to it and marked delivered. Returns what was done (or '')."""
    if core.sess(project) not in core.alive():
        core.up([project])
    panes = {x["title"]: x for x in core.list_panes(project)}
    if LEADER in panes and not handover: return ""
    if LEADER in panes:                                                 # handover: close the old one first
        core.run_tmux(project, "kill-pane", "-t", panes[LEADER]["id"])
    link = pick("leader")
    if not link: return "no model available for the leader (every link is locked)"
    info = roster().get(project, {}).get(LEADER, {})
    resume = bool(info) and info.get("link") == link and not handover   # same model: resume its conversation
    prompt = leader_prompt(project, handover) if not resume else (
        f"(You are the leader of '{project}', woken up again.)" + (f" HANDOVER: {handover}" if handover else ""))
    if messages: prompt += "\n\nMessages for you:\n" + _brief(messages)
    pid, _ = _spawn(project, LEADER, link, prompt, worktree=False, resume=resume)
    if messages: _mark(project, {i["id"] for i in messages}, "delivered")
    _set(project, LEADER, {"role": "leader", "link": link, "since": time.time()})
    core.team_post(project, "crew", "all", f"@{alias_of(project)} is {'awake' if resume else 'up'} on {link}" + (" (handover)" if handover else ""), kind="crew")
    return f"leader on {link}" + (" (resumed)" if resume else "")

def spawn_worker(project, task, name="", by="human"):
    task = (task or "").strip()
    if not task: raise ValueError("empty task")
    link = pick("worker")
    if not link: raise RuntimeError("no model available for workers (every link is locked)")
    taken = {x["title"] for x in core.list_panes(project)} if core.sess(project) in core.alive() else set()
    base = WORKER_PREFIX + (core.safe_name(name)[:20] if name else time.strftime("%H%M%S"))
    nm, i = base, 2
    while nm in taken: nm, i = f"{base}-{i}", i + 1
    if core.sess(project) not in core.alive(): core.up([project])
    pid, d = _spawn(project, nm, link, worker_prompt(project, task, by), worktree=True)
    _set(project, nm, {"role": "worker", "link": link, "since": time.time(), "task": task[:300], "by": by, "dir": d})
    core.team_post(project, "crew", "all", f"{by} started worker {nm} on {link}: {task[:120]}", kind="crew")
    return {"name": nm, "pane": pid, "dir": d, "model": link}

# ---------------------------------------------------------------- worker results (Hermes child_run result shape)
def results(project):
    try: return json.loads((CREWDIR / core.safe_name(project) / "results.json").read_text())
    except Exception: return []

def _git_state(d):
    if not d or not os.path.isdir(d): return {}
    br = subprocess.run(["git", "-C", d, "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True, text=True).stdout.strip()
    dirty = bool(subprocess.run(["git", "-C", d, "status", "--porcelain"], capture_output=True, text=True).stdout.strip())
    return {"branch": br, "uncommitted": dirty}

def finish_worker(project, name, status, summary="", exit_reason=None, kill=True):
    """record a worker's typed result FIRST, then wake its leader with it, then let the worker go (its pane closes).
    status: completed | failed | interrupted | stalled"""
    info = roster().get(project, {}).get(name)
    if not info: return None
    pn = next((x for x in core.list_panes(project) if x["title"] == name), None) if core.sess(project) in core.alive() else None
    tail = ""
    if pn and status != "completed":
        tail = "\n".join(core.pane_text(project, pn["id"], 40).rstrip().splitlines()[-12:])
    r = {"worker": name, "task": info.get("task", ""), "status": status, "exit_reason": exit_reason or status,
         "summary": (summary or "").strip()[:4000], "model": info.get("link"), "by": info.get("by", LEADER),
         "duration_s": int(time.time() - info.get("since", time.time())), "ts": time.time(), "delivered": False,
         **_git_state(info.get("dir")), **({"screen_tail": tail} if tail else {})}
    d = CREWDIR / core.safe_name(project); d.mkdir(parents=True, exist_ok=True)
    rs = results(project); rs.append(r); core.write_json_atomic(d / "results.json", rs[-300:])        # written first
    rost = roster(); rost.get(project, {}).pop(name, None); _save(rost)
    if pn and kill: core.run_tmux(project, "kill-pane", "-t", pn["id"])
    _deliver_results(project)
    return r

def _result_text(r):
    parts = [f"[worker {r['worker']} {r['status']}]", f"task: {r['task']}"]
    if r.get("branch"): parts.append(f"branch: {r['branch']}" + (" (uncommitted changes!)" if r.get("uncommitted") else ""))
    if r.get("summary"): parts.append(f"summary: {r['summary']}")
    if r.get("screen_tail"): parts.append("its last screen:\n" + r["screen_tail"])
    parts.append(f"({r.get('model')}, {r['duration_s']}s)")
    return "\n".join(parts)

def _deliver_results(project):
    """hand undelivered results to the leader's inbox (durable); replayed on every supervisor pass until done"""
    rs = results(project); changed = False
    for r in rs:
        if r.get("delivered"): continue
        wake(project, r["worker"], _result_text(r)) if r.get("by", LEADER) in (LEADER, "crew") or str(r.get("by")).startswith("@") \
            else core.team_post(project, r["worker"], r.get("by") or core.HUMAN, _result_text(r), kind="result")
        r["delivered"] = True; changed = True
    if changed: core.write_json_atomic(CREWDIR / core.safe_name(project) / "results.json", rs)

def steer(project, name, text):
    pn = next((x for x in core.list_panes(project) if x["title"] == name), None)
    if not pn or name not in roster().get(project, {}): raise ValueError(f"no running worker named {name}")
    core.type_into(project, pn["id"], " ".join(f"[correction from your leader] {text}".split()))
    return {"steered": name}

def stop(project, name, why="stopped by its leader"):
    pn = next((x for x in core.list_panes(project) if x["title"] == name), None)
    if pn: core.run_tmux(project, "send-keys", "-t", pn["id"], "Escape"); time.sleep(0.5)
    r = finish_worker(project, name, "interrupted", why)
    if not r: raise ValueError(f"no running worker named {name}")
    return {"stopped": name, "status": r["status"]}

def _watch_worker(project, m):
    """the shared watchdog for one worker: frozen screen -> interrupt -> grace -> stalled (Hermes child_run heartbeat)"""
    import hashlib
    h = hashlib.sha1(core.pane_text(project, m["pane"], 60).encode()).hexdigest()
    rost = roster(); info = rost.get(project, {}).get(m["name"])
    if info is None: return ""
    now = time.time()
    if info.get("hash") != h:
        info.update(hash=h, changed=now); info.pop("stalling", None); _save(rost); return ""
    frozen = now - info.get("changed", now)
    if info.get("stalling") and now - info["stalling"] >= STALL_GRACE_S:
        finish_worker(project, m["name"], "stalled", "", exit_reason="stalled"); return f"{m['name']} stalled"
    if not info.get("stalling") and frozen >= STALL_S:
        core.run_tmux(project, "send-keys", "-t", m["pane"], "Escape")
        time.sleep(0.3)                                    # the interrupt itself redraws/echoes: that is the new baseline,
        info["hash"] = hashlib.sha1(core.pane_text(project, m["pane"], 60).encode()).hexdigest()   # only a later change counts
        info["stalling"] = now; _save(rost); return f"{m['name']} frozen {int(frozen)}s: interrupted"
    return ""

def think(question, context=""):
    """a deeper answer from the thinker chain (Claude Opus first); locks a provider that answers with a limit"""
    q = (context.strip() + "\n\n" if context.strip() else "") + question.strip()
    tried = []
    for link in chain("thinker"):
        ok, why = available(link)
        if not ok: tried.append(f"{link}: {why}"); continue
        try:
            r = subprocess.run(oneshot_argv(link, q), capture_output=True, text=True, timeout=600, cwd=os.path.expanduser("~"))
        except Exception as e:
            tried.append(f"{link}: {e}"); continue
        out, err = (r.stdout or "").strip(), r.stderr or ""
        if r.returncode == 0 and out and not LIMIT_RE.search(out[:300]):
            return {"model": link, "answer": out}
        if LIMIT_RE.search(err[-2000:] + out[-500:]): lock(provider(link), DEFAULT_LOCK_S, "limit while thinking")
        tried.append(f"{link}: failed ({(err or out)[-160:].strip()})"); continue
    return {"error": "no model could answer", "tried": tried}


# ---------------------------------------------------------------- aliases: short names (@scm = neodelta-next)
def alias_of(project):
    return ((core.load_projects().get(project) or {}).get("alias") or project).lower()

def project_of(name):
    """an alias or a project name -> the project (None if unknown)"""
    n = (name or "").strip().lstrip("@#").lower()
    db = core.load_projects()
    for proj, p in db.items():
        if isinstance(p, dict) and (p.get("alias") or "").lower() == n: return proj
    return next((proj for proj in db if proj.lower() == n), None)

def set_alias(alias, project):
    alias = (alias or "").strip().lstrip("@#").lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,31}", alias): raise ValueError("an alias is 1-32 of a-z 0-9 _ -")
    if project not in core.load_projects(): raise ValueError("unknown project")
    other = project_of(alias)
    if other and other != project: raise ValueError(f"@{alias} already is {other}")
    core.update_projects(lambda db: db[project].__setitem__("alias", alias))

def mentions(text):
    """the projects whose leaders a text mentions (@alias or @project), in order, without repeats"""
    out = []
    for m in MENTION_RE.finditer(text or ""):
        p = project_of(m.group(1))
        if p and p not in out: out.append(p)
    return out


# ---------------------------------------------------------------- the durable inbox of a leader (Hermes session_admissions)
class _Inbox:
    def __init__(self, project):
        self.dir = CREWDIR / core.safe_name(project); self.f = self.dir / "inbox.json"
    def __enter__(self):
        self.dir.mkdir(parents=True, exist_ok=True)
        self.lk = open(self.dir / "inbox.lock", "w"); import fcntl; fcntl.flock(self.lk, fcntl.LOCK_EX)
        try: self.items = json.loads(self.f.read_text())
        except Exception: self.items = []
        return self.items
    def __exit__(self, *exc):
        if not exc[0]: core.write_json_atomic(self.f, self.items[-200:])
        self.lk.close()

def inbox(project, status=None):
    try: items = json.loads((CREWDIR / core.safe_name(project) / "inbox.json").read_text())
    except Exception: return []
    return [i for i in items if not status or i.get("status") == status]

def inbox_add(project, frm, text):
    item = {"id": core.uuid.uuid4().hex[:8], "ts": time.time(), "from": frm, "text": text.strip()[:core.TEAM_MAX], "status": "queued"}
    with _Inbox(project) as items: items.append(item)
    return item

def _mark(project, ids, status):
    with _Inbox(project) as items:
        for i in items:
            if i["id"] in ids: i["status"] = status; i["at"] = time.time()

def _brief(items):
    return "\n".join(f"- from {i['from']} ({time.strftime('%d/%m %H:%M', time.localtime(i['ts']))}): {i['text']}" for i in items)


# ---------------------------------------------------------------- waking and sleeping
def _state(project):
    try: return json.loads((CREWDIR / core.safe_name(project) / "state.json").read_text())
    except Exception: return {}

def _save_state(project, st):
    d = CREWDIR / core.safe_name(project); d.mkdir(parents=True, exist_ok=True)
    core.write_json_atomic(d / "state.json", st)

def _leader_pane(project):
    if core.sess(project) not in core.alive(): return None
    return next((x for x in core.list_panes(project) if x["title"] == LEADER), None)

def _idle_for(project, pid):
    """seconds the leader's screen has not changed (tracked across calls in state.json)"""
    import hashlib
    h = hashlib.sha1(core.pane_text(project, pid, 60).encode()).hexdigest()
    st = _state(project); now = time.time()
    if st.get("hash") != h or st.get("pane") != pid:
        st.update(hash=h, pane=pid, since=now); _save_state(project, st); return 0.0
    return now - st.get("since", now)

def wake(project, frm, text):
    """@leader: queue the message in its durable inbox and deliver it (starting the leader if it sleeps)"""
    item = inbox_add(project, frm, text)
    core.team_post(project, frm, "@" + alias_of(project), text, kind="mention")
    return {"queued": item["id"], "delivery": deliver(project)}

def deliver(project, settle=3.0):
    """hand the queued inbox to the leader: asleep -> start it (resuming its conversation) with the messages;
    awake and idle -> type them in; busy -> leave them queued for the next supervisor pass"""
    q = inbox(project, "queued")
    if not q: return "nothing queued"
    pn = _leader_pane(project)
    if pn is None:
        r = ensure_leader(project, messages=q)
        return r or "leader could not start"
    done, _ = core.wait_settled(project, pn["id"], quiet=settle, timeout=settle + 1, min_wait=0.5)
    if not done: return "leader busy: queued"
    core.type_into(project, pn["id"], " ".join(("Messages for you:\n" + _brief(q)).split()))
    _mark(project, {i["id"] for i in q}, "delivered")
    return f"delivered {len(q)}"

def sleep_if_idle(project, idle_s=None):
    """close a leader that has nothing to do (its session stays; the next @ resumes it)"""
    pn = _leader_pane(project)
    if pn is None: return ""
    limit = SLEEP_AFTER_S if idle_s is None else idle_s
    if inbox(project, "queued"): return ""
    if any(m.get("role") == "worker" and m["state"] != "gone" for m in members(project)): return ""
    if _idle_for(project, pn["id"]) < limit: return ""
    core.run_tmux(project, "kill-pane", "-t", pn["id"])
    core.team_post(project, "crew", "all", f"@{alias_of(project)} is sleeping (idle). Mention it to wake it up.", kind="crew")
    return "leader asleep"


# ---------------------------------------------------------------- supervisor
def _limit_on_screen(project, pid):
    tail = "\n".join(core.pane_text(project, pid, 40).splitlines()[-15:])
    m = LIMIT_RE.search(tail)
    return m.group(0) if m else ""

def supervise(project):
    """one pass for a crew project: queued messages delivered (waking the leader), quota limits -> lock + handover,
    finished workers forgotten, an idle leader put to sleep. Returns what it did."""
    did = []
    if not enabled(project): return did
    try: _deliver_results(project)
    except Exception as e: did.append(f"results: {e}")
    try:
        if inbox(project, "queued"):
            r = deliver(project)
            if r and r != "leader busy: queued": did.append(r)
    except Exception as e:
        did.append(f"deliver: {e}")
    for m in members(project):
        if m["state"] == "gone":
            if m.get("role") == "worker":                             # it died without reporting: failed, with its git state
                finish_worker(project, m["name"], "failed", "the worker exited without reporting", exit_reason="exited")
                did.append(f"{m['name']} finished")
            continue
        if m.get("role") == "worker":
            w = _watch_worker(project, m)
            if w: did.append(w)
            if w.endswith("stalled"): continue
        hit = _limit_on_screen(project, m["pane"])
        if not hit: continue
        prov = provider(m.get("link", ""))
        lock(prov, DEFAULT_LOCK_S, f"{m['name']} saw: {hit}")
        did.append(f"{prov} locked ({m['name']}: {hit})")
        if m.get("role") == "leader":
            try: did.append(ensure_leader(project, handover=f"The previous leader ran out of quota on {m.get('link')}. "
                                                             "Read the channel (team_read), the task board and the memory, and continue its work."))
            except Exception as e: did.append(f"handover failed: {e}")
    try:
        r = sleep_if_idle(project)
        if r: did.append(r)
    except Exception as e:
        did.append(f"sleep: {e}")
    return did

def status():
    out = {"yolo": yolo(), "locks": locks(), "tiers": {}}
    for tier in DEFAULT_CHAINS:
        out["tiers"][tier] = [{"link": l, "ok": available(l)[0], "why": available(l)[1]} for l in chain(tier)]
        out["tiers"][tier + "_now"] = pick(tier)
    out["projects"] = {p: {"alias": alias_of(p), "members": members(p), "queued": len(inbox(p, "queued"))}
                       for p in core.load_projects() if enabled(p)}
    return out


# ---------------------------------------------------------------- run the supervisor at boot
def install_service():
    """`raidpoint crew watch` as a systemd --user service (needs linger, like `raidpoint service install`)"""
    import sys
    unit = core.Path.home() / ".config" / "systemd" / "user" / "devraid-crew.service"
    unit.parent.mkdir(parents=True, exist_ok=True)
    unit.write_text(f"""[Unit]
Description=/dev/raid crew supervisor (wakes leaders on @, delivers their inbox, puts idle ones to sleep, rail of locks)
After=network-online.target

[Service]
ExecStart={sys.executable} {core.APP_ROOT / "bin" / "raidpoint"} crew watch
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
""")
    for a in (["daemon-reload"], ["enable", "--now", "devraid-crew.service"], ["restart", "devraid-crew.service"]):
        subprocess.run(["systemctl", "--user", *a], check=False)
    return f"ok: {unit.name} running"

