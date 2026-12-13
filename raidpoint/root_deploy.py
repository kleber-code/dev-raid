"""Generic deploy runner of the ROOT node, for apps that only root can deploy (first: Satela). New commit on the branch
with green GitHub checks and no new database migration -> run the app's own deploy script (it locks, checks health and
rolls back by itself). OFF by default: [root_deploy.<name>] enabled = false.

It never passes flags that skip a protection and never deploys a migration: that is Kleber's, by hand."""
import fcntl, fnmatch, json, os, re, shlex, signal, subprocess, sys, tempfile, time, urllib.request
from contextlib import contextmanager

from . import core, crew, luna_deploy
from .luna_deploy import Busy, is_root_node

DEFAULTS = {"enabled": False, "repo": "", "branch": "main", "command": "", "status_command": "", "check_every": 300,
            "project": "", "health_url": "",
            "migration_flag": "",                # only for the message: how Kleber deploys a migration by hand
            "run_as": "",                        # user whose gh login reads GitHub (default: the hub's user)
            "timeout": 1200,
            "migration_globs": ["*/migrations/*.py"],     # a new or changed file here = database migration: wait for Kleber
            "live_pattern": r"\.env: ([0-9a-f]{7,40})",      # finds the live commit in the output of status_command
            # what the script prints: another deploy holds its lock / it started to go back / the old version answers
            "busy_marker": "já há um deploy em andamento", "rollback_marker": "voltando para", "rolled_back_marker": "voltou:"}
PRESETS = {"satela": {"repo": "kleber-code/satela", "project": "satela",
                      "command": "/usr/local/sbin/satela-deploy publicar --ref {sha}",
                      "status_command": "/usr/local/sbin/satela-deploy status", "migration_flag": "--com-migracao",
                      "migration_globs": ["ushka_app/migrations/*", "ushka_app/scripts/*.sql"]}}
FORBIDDEN = ("--com-migracao", "--ignorar-deriva", "--sem-ci")
COMPARE_MAX = 300                                # the GitHub compare API lists at most this many files
ERRORS_BEFORE_TELLING = 3


# ---------------------------------------------------------------- config and state
def jobs():
    user = core.load_config().get("root_deploy") or {}
    names = [*PRESETS, *(n for n, v in user.items() if n not in PRESETS and isinstance(v, dict))]
    return {n: {**DEFAULTS, **PRESETS.get(n, {}), **(user.get(n) or {}), "name": n} for n in names
            if re.fullmatch(r"[A-Za-z0-9_-]+", n)}

def _dir(): return core.DATA / "root_deploy"
def _state_file(name): return _dir() / f"{name}.json"

def state(name):
    try: return json.loads(_state_file(name).read_text())
    except Exception: return {}

def save(name, st):
    _dir().mkdir(parents=True, exist_ok=True); core.write_json_atomic(_state_file(name), st)

def update(name, **values):
    st = state(name); st.update(values); save(name, st)

def set_enabled(name, on):
    """edit only the `enabled` line of [root_deploy.<name>] in config.toml"""
    f = core.HOME / "config.toml"
    lines = f.read_text().splitlines() if f.exists() else []
    head = next((i for i, l in enumerate(lines) if l.split("#")[0].strip() == f"[root_deploy.{name}]"), None)
    if head is None:
        lines += ["", f"[root_deploy.{name}]"]; head = len(lines) - 1
    end = next((i for i in range(head + 1, len(lines)) if lines[i].lstrip().startswith("[")), len(lines))
    at = next((i for i in range(head + 1, end) if re.match(r"\s*enabled\s*=", lines[i])), None)
    new = f"enabled = {'true' if on else 'false'}"
    if at is None: lines.insert(head + 1, new)
    else: lines[at] = new
    f.parent.mkdir(parents=True, exist_ok=True); f.write_text("\n".join(lines) + "\n")

@contextmanager
def lock(name):
    _dir().mkdir(parents=True, exist_ok=True)
    with open(_dir() / f"{name}.lock", "w") as f:
        try: fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError: raise Busy(f"another {name} deploy is running")
        yield


# ---------------------------------------------------------------- commands
def _run(argv, timeout=120, keep=20000):
    """(exit code, last `keep` characters of stdout+stderr, 0 = all); code None = it took too long and was stopped. Output goes to a file, so a process
    the script leaves behind cannot hold the pipe; its own group, so a timeout stops the whole deploy."""
    with tempfile.TemporaryFile(mode="w+", errors="replace") as out:
        p = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, start_new_session=True)
        code = None
        try: code = p.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            for sig, grace in ((signal.SIGTERM, 60), (signal.SIGKILL, 10)):
                try: os.killpg(p.pid, sig)
                except OSError: break
                try: p.wait(timeout=grace); break
                except subprocess.TimeoutExpired: pass
        out.seek(0)
        return code, out.read()[-keep:]

def _gh(c, hub, path, jq):
    """gh api as the hub's user, with a filter (compare answers carry whole patches)"""
    argv = luna_deploy._as_user(c, hub, ["gh", "api", f"repos/{c['repo']}/{path}", "--jq", jq])
    try: code, out = _run(argv, keep=0)
    except OSError as e: raise luna_deploy.StepError("github", e)
    if code != 0: raise luna_deploy.StepError("github", out.strip())
    try: return json.loads(out)
    except ValueError: raise luna_deploy.StepError("github", "gh did not answer with JSON")

def latest_sha(c, hub):
    sha = str(_gh(c, hub, f"commits/{c['branch']}", "{sha: .sha}").get("sha", ""))
    if not re.fullmatch(r"[0-9a-f]{40}", sha): raise luna_deploy.StepError("github", "no commit sha in the answer")
    return sha

def checks(c, hub, sha):
    """('ok'|'pending'|'failed'|'none', why) from the GitHub check runs"""
    r = _gh(c, hub, f"commits/{sha}/check-runs?per_page=100",
                 "{total_count: .total_count, check_runs: [.check_runs[] | {name, status, conclusion}]}")
    runs = r.get("check_runs") or []
    bad = [x.get("name", "?") for x in runs if x.get("status") == "completed"
           and x.get("conclusion") not in ("success", "neutral", "skipped")]
    if bad: return "failed", "GitHub checks failed: " + ", ".join(bad[:4])
    if any(x.get("status") != "completed" for x in runs) or r.get("total_count", 0) > len(runs):
        return "pending", "GitHub checks are still running"
    if not any(x.get("conclusion") == "success" for x in runs): return "none", "this commit has no GitHub checks"
    return "ok", ""

def diff(c, hub, live, sha):
    """what `live..sha` brings: GitHub's status, migration files, whether the list is cut, commit subjects"""
    d = _gh(c, hub, f"compare/{live}...{sha}",
                 '{status: .status, files: [(.files // [])[] | {filename, status}], '
                 'subjects: [.commits[] | .commit.message | split("\\n")[0]]}')
    files = d.get("files") or []
    migs = [f["filename"] for f in files if f.get("status") not in ("removed", "unchanged")
            and any(fnmatch.fnmatchcase(f.get("filename", ""), g) for g in c["migration_globs"])]
    return d.get("status", ""), migs, len(files) >= COMPARE_MAX, d.get("subjects") or []

def live_sha(c, st):
    """the commit in production: asked to the app (someone may have deployed by hand), else what we deployed last"""
    if not c["status_command"]: return st.get("live", "")
    try: code, out = _run(shlex.split(c["status_command"]), timeout=300)
    except OSError as e: raise luna_deploy.StepError("status", e)
    if c["busy_marker"] and c["busy_marker"] in out: raise Busy("the deploy script is busy with another deploy")
    m = re.search(c["live_pattern"], out)
    if code != 0 or not m: raise luna_deploy.StepError("status", out.strip()[-400:])
    return m.group(1)

def _health(url, tries=10, wait=3):
    for i in range(tries):
        try:
            with urllib.request.urlopen(url, timeout=10) as r:
                if 200 <= r.status < 400: return True
        except Exception: pass
        if i + 1 < tries: time.sleep(wait)
    return False


# ---------------------------------------------------------------- messages
def post(c, hub, text, wake=False):
    """kept in the job's outbox until the hub takes it (the root node has its own, unread, channel files)"""
    name = c["name"]; st = state(name)
    st["outbox"] = (st.get("outbox", []) + [{"text": text, "wake": wake}])[-20:]; save(name, st)
    flush(c, hub)

def flush(c, hub):
    name = c["name"]; st = state(name); box = st.get("outbox") or []
    while box:
        m = box[0]
        try:
            if hub: crew.hub_rpc(hub, "/raid/node/deploy-report",
                                 {"projeto": c["project"], "text": m["text"], "wake": m["wake"]})
            else: announce(core, c["project"], m["text"], m["wake"])
        except Exception as e:
            core.log_event({"event": "RootDeployError", "error": f"message not sent: {e}"[:200]}); break
        box.pop(0)
    st["outbox"] = box; save(name, st)

def announce(c, project, text, wake=False):
    """runs on the hub (route /raid/node/deploy-report): Kleber, the project's channel and, if asked, its leader"""
    text = text.replace("@", "")                      # a commit title must never wake an agent
    c.team_post(crew.GENERAL, "root-deploy", c.HUMAN, text, kind="crew")
    p = crew.project_of(project)
    if not p: return
    if wake and crew.enabled(p):
        try:                                          # wake() also writes the message on the project's channel
            crew.wake(p, "root-deploy", f"{text} (automatic deploy by the root node: test it and post your DEPLOYED "
                      "message with the links, or deal with the failure)")
            return
        except Exception as e:
            c.log_event({"event": "RootDeployError", "error": f"could not wake the leader: {e}"[:200]})
    c.team_post(p, "root-deploy", "all", text, kind="crew")

def _once(c, hub, key, text):
    st = state(c["name"]); said = st.get("said", [])
    if key not in said:
        st["said"] = (said + [key])[-20:]; save(c["name"], st); post(c, hub, text)


# ---------------------------------------------------------------- one check
def _short(sha): return (sha or "?")[:7]
def _title(c): return c["name"].capitalize()

def check(name, hub="", retry=False):
    """one check of one job, and the deploy if everything allows it. Returns a short result line."""
    c = jobs().get(name)
    if not c: raise ValueError(f"no root deploy job '{name}' (known: {', '.join(jobs())})")
    if not is_root_node(): return "only the root node runs it"
    hub = hub or crew.node_cfg()["hub"] or state(name).get("hub", "")
    with lock(name):
        flush(c, hub)
        try:
            result = _check(c, hub, retry); update(name, errors=0)
        except Busy as e:
            result = str(e)
        except luna_deploy.StepError as e:
            result = f"error at {e.step}: {e.detail}"
            n = state(name).get("errors", 0) + 1; update(name, errors=n)
            if n >= ERRORS_BEFORE_TELLING:
                _once(c, hub, f"error:{e.step}", f"{_title(c)} auto-deploy cannot check ({e.step}). "
                      "See: devraid root-deploy status (as root).")
        update(name, last_check=time.time(), last_result=result[:700], hub=hub)
        core.log_event({"event": "RootDeploy", "job": name, "result": result[:300]})
    return result

def _command(c, sha):
    argv = [a.replace("{sha}", sha) for a in shlex.split(c["command"])]
    bad = [a for a in argv if a.split("=")[0] in FORBIDDEN]
    return argv, bad

def _interrupted(c, hub):
    """a run that died while the script was working: say what is live now, never retry that commit by itself"""
    name = c["name"]; st = state(name); sha = st.get("running")
    if not sha: return
    live = live_sha(c, st)
    st = state(name); st.pop("running")
    if c["status_command"] and live and sha.startswith(live):
        st["live"] = sha; save(name, st); post(c, hub, f"{_title(c)} updated to {_short(sha)}.", wake=True)
    else:
        st["last_failed"] = sha; save(name, st)
        post(c, hub, f"URGENT: {_title(c)} update to {_short(sha)} was interrupted in the middle. Please check it now.",
             wake=True)

def _check(c, hub, retry):
    name = c["name"]
    if not c["repo"] or "{sha}" not in c["command"]: return "not configured (need repo and a command with {sha})"
    _interrupted(c, hub)
    if retry:
        st = state(name); st.pop("last_failed", None); st.pop("said", None); save(name, st)
    sha = latest_sha(c, hub); st = state(name)
    if sha == st.get("live"): return f"up to date ({_short(sha)})"
    if sha == st.get("last_failed"): return f"{_short(sha)} failed before: waiting for a new commit"
    argv, bad = _command(c, sha)
    if bad:
        why = f"the command has {', '.join(bad)}, which is never used automatically"
        _once(c, hub, "forbidden-flag", f"{_title(c)} auto-deploy stopped: {why}."); return why
    verdict, why = checks(c, hub, sha)
    if verdict != "ok":
        if verdict != "pending":
            _once(c, hub, f"{sha}:{verdict}", f"{_title(c)} was not updated to {_short(sha)}: {why}.")
        return f"{_short(sha)} not deployed: {why}"

    live = live_sha(c, st)
    if not live:
        why = "I do not know which version is live, so I cannot look for migrations"
        _once(c, hub, f"{sha}:no-live", f"{_title(c)} was not updated to {_short(sha)}: {why}."); return why
    if sha.startswith(live):
        update(name, live=sha); return f"up to date ({_short(sha)})"
    status, migs, cut, subjects = diff(c, hub, live, sha)
    if status != "ahead":
        why = f"the live version {_short(live)} is not behind {c['branch']} ({status or 'unknown'})"
        _once(c, hub, f"{sha}:{status}", f"{_title(c)} was not updated to {_short(sha)}: {why}. Please check it.")
        return f"{_short(sha)} not deployed: {why}"
    if migs:
        run = " ".join([os.path.basename(argv[0]), *argv[1:], c["migration_flag"]]).replace(sha, _short(sha)).strip()
        _once(c, hub, f"{sha}:migration", f"{_title(c)} {_short(sha)} has a database migration: waiting for Kleber "
              f"(run: {run})")
        return f"{_short(sha)} not deployed: database migration ({migs[0]})"
    if cut:
        why = "too many changed files to be sure there is no database migration"
        _once(c, hub, f"{sha}:cut", f"{_title(c)} was not updated to {_short(sha)}: {why}. Please deploy it by hand.")
        return f"{_short(sha)} not deployed: {why}"
    return _deploy(c, hub, sha, live, argv, subjects)

def _deploy(c, hub, sha, live, argv, subjects):
    name = c["name"]
    subject = subjects[-1].strip()[:80] if subjects else ""
    _once(c, hub, f"{sha}:start", f"{_title(c)} deploying {sha[:12]}" + (f" ({subject})" if subject else ""))
    update(name, running=sha)
    try: code, out = _run(argv, timeout=int(c["timeout"]))
    except OSError as e: code, out = 127, str(e)
    tail = " / ".join(l.strip()[:160] for l in out.strip().splitlines()[-3:] if l.strip())[:500]
    st = state(name); st.pop("running", None); st["output"] = out[-3000:]; save(name, st)
    if code != 0 and c["busy_marker"] and c["busy_marker"] in out:
        return f"{_short(sha)} not deployed: the deploy script is busy with another deploy"
    if code == 0:
        update(name, live=sha, previous=live, deployed_at=time.time(), last_failed="")
        if c["health_url"] and not _health(c["health_url"]):
            post(c, hub, f"URGENT: {_title(c)} was updated to {_short(sha)} but {c['health_url']} does not answer. "
                 "Please check it now.", wake=True)
            return f"failed: {_short(sha)} is live but the health check does not answer"
        titles = "; ".join(t[:80] for t in subjects[::-1][:3] if t.strip())
        post(c, hub, f"{_title(c)} updated to {_short(sha)}" + (f": {titles}" if titles else ""), wake=True)
        return f"deployed {_short(sha)}"
    update(name, last_failed=sha)
    started = c["rollback_marker"] and c["rollback_marker"] in out
    back = c["rolled_back_marker"] and c["rolled_back_marker"] in out
    head = f"{_title(c)} update to {_short(sha)} failed: {tail or 'no output'}"
    if code is None:
        text = (f"URGENT: {_title(c)} update to {_short(sha)} took too long and was stopped. It may be half done: "
                "please check it now.")
    elif started and back: text = f"{head}; the script went back to the old version"
    elif started: text = f"URGENT: {head}; going back to the old version did not finish. Please check it now."
    else: text = f"{head}; the script stopped without going back (it may not have changed anything)"
    post(c, hub, text, wake=True)
    return f"failed {_short(sha)}: {'timeout' if code is None else tail}"


# ---------------------------------------------------------------- the root node loop and the CLI
_children = {}                                    # job -> (process, started)

def node_hook(hub, wait=False):
    """called on every pass of the node loop; each check runs in its own process (a deploy takes minutes)"""
    if not is_root_node(): return
    for name, c in jobs().items():
        p, last = _children.get(name, (None, 0))
        if p and p.poll() is None: continue
        if c["enabled"] is not True or time.time() - last < max(60, int(c["check_every"])): continue
        p = subprocess.Popen([sys.executable, str(core.APP_ROOT / "bin" / "raidpoint"), "root-deploy", "tick", name,
                              "--hub", hub])
        _children[name] = (p, time.time())
        if wait: p.wait()

def status():
    when = lambda t: time.strftime("%d/%m %H:%M", time.localtime(t)) if t else "never"
    out = [] if is_root_node() else ["(this is not the root node: nothing runs here)"]
    for name, c in jobs().items():
        st = state(name)
        out += [f"{name}: {'ON' if c['enabled'] is True else 'off'}  {c['repo']}@{c['branch']}  every {c['check_every']} s",
                f"  live: {_short(st.get('live'))}  last failed: {_short(st.get('last_failed'))}  "
                f"deployed: {when(st.get('deployed_at'))}",
                f"  last check: {when(st.get('last_check'))}  {st.get('last_result', '')}"]
    return "\n".join(out)

USAGE = "devraid root-deploy status | now <name> | enable <name> | disable <name>"

def cli(a):
    sub = a[0] if a else "status"
    if sub == "status": print(status()); return 0
    name = a[1] if len(a) > 1 else ""
    if sub not in ("enable", "disable", "now", "tick") or name not in jobs():
        print(USAGE + f"   (jobs: {', '.join(jobs())})"); return 1
    if sub == "disable": set_enabled(name, False); print(f"{name} auto-deploy is off"); return 0
    if not is_root_node(): print("only the root node runs it ([node] targets must have \"root\")"); return 1
    if sub == "enable":
        c = jobs()[name]
        if not c["repo"] or "{sha}" not in c["command"]:
            print(f"first set repo and command (with {{sha}}) in [root_deploy.{name}]"); return 1
        set_enabled(name, True); print(f"{name} auto-deploy is ON"); return 0
    if sub == "tick" and jobs()[name]["enabled"] is not True: return 0
    hub = a[a.index("--hub") + 1] if "--hub" in a[2:-1] else ""
    try: result = check(name, hub, retry=sub == "now")
    except Busy as e: print(e); return 1
    print(f"root-deploy {name}:", result, flush=True)
    return 1 if result.startswith(("failed", "error")) else 0
