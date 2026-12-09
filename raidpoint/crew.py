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
LEADER = "Lead"                                   # pane title of a project's leader (its nick in the channel)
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
            f"is the channel #{project}, the human (Kleber) and the master (Suna, in #general) talk to you here. You are "
            "permanent: if your terminal restarts you resume this conversation. Your job: keep the project moving. Read the "
            "task board (task_list) and the channel (team_read); do small things yourself; for bigger or parallel work call "
            "spawn_worker(task=...) — each worker gets its own git worktree and branch and reports back. Follow them with "
            "list_agents / read_output, review their branches, merge what is good, and report to the channel with team_post "
            "(to='human' when you finish something, are blocked or need a decision). Use `think` for a second opinion on hard "
            "problems. Record lessons with memory_add.")
    return base + (f"\n\nHANDOVER: {handover}" if handover else "\n\nStart by reading the task board and the channel, then wait for instructions or continue the open work.")

def worker_prompt(project, task, by):
    return (f"You are a WORKER of the project '{project}' in /dev/raid, started by {by}. Do exactly this task, in this folder "
            f"(your own git worktree): commit and push your branch, then post a 2-4 line summary with team_post(to='{by}') "
            "and stop. If you are blocked, say why with team_post and stop.\n\nTASK: " + task)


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

def ensure_leader(project, handover=""):
    """make sure the project's leader runs; returns what was done (or '')"""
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
    pid, _ = _spawn(project, LEADER, link, leader_prompt(project, handover), worktree=False, resume=resume)
    _set(project, LEADER, {"role": "leader", "link": link, "since": time.time()})
    core.team_post(project, "crew", "all", f"{LEADER} is {'back' if resume else 'up'} on {link}" + (" (handover)" if handover else ""), kind="crew")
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
    _set(project, nm, {"role": "worker", "link": link, "since": time.time(), "task": task[:300], "by": by})
    core.team_post(project, "crew", "all", f"{by} started worker {nm} on {link}: {task[:120]}", kind="crew")
    return {"name": nm, "pane": pid, "dir": d, "model": link}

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


# ---------------------------------------------------------------- supervisor
def _limit_on_screen(project, pid):
    tail = "\n".join(core.pane_text(project, pid, 40).splitlines()[-15:])
    m = LIMIT_RE.search(tail)
    return m.group(0) if m else ""

def supervise(project):
    """one pass for a crew project: leader alive (resumed), quota limits -> lock + handover to the next link,
    finished workers forgotten. Returns what it did."""
    did = []
    if not enabled(project): return did
    try:
        r = ensure_leader(project)
        if r: did.append(r)
    except Exception as e:
        did.append(f"leader: {e}")
    for m in members(project):
        if m["state"] == "gone":
            if m.get("role") == "worker":
                d = roster(); d.get(project, {}).pop(m["name"], None); _save(d); did.append(f"{m['name']} finished")
            continue
        hit = _limit_on_screen(project, m["pane"])
        if not hit: continue
        prov = provider(m.get("link", ""))
        lock(prov, DEFAULT_LOCK_S, f"{m['name']} saw: {hit}")
        did.append(f"{prov} locked ({m['name']}: {hit})")
        if m.get("role") == "leader":
            try: did.append(ensure_leader(project, handover=f"The previous leader ran out of quota on {m.get('link')}. "
                                                             "Read the channel (team_read), the task board and the memory, and continue its work."))
            except Exception as e: did.append(f"handover failed: {e}")
    return did

def status():
    out = {"yolo": yolo(), "locks": locks(), "tiers": {}}
    for tier in DEFAULT_CHAINS:
        out["tiers"][tier] = [{"link": l, "ok": available(l)[0], "why": available(l)[1]} for l in chain(tier)]
        out["tiers"][tier + "_now"] = pick(tier)
    out["projects"] = {p: members(p) for p in core.load_projects() if enabled(p)}
    return out
