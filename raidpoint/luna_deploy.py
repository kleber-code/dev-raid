"""Auto-deploy of Luna (repo suna-v2) by the ROOT node: new commit on main with green GitHub checks -> `git archive` ->
docker build -> tests in the new image -> swap the container (same settings, read from `docker inspect`) -> health, and
back to the old container by itself if it is not healthy. OFF by default: [luna_deploy] enabled = false.

Only touches the container and image named in the config (suna-hermes); never the old backend."""
import fcntl, json, os, pwd, re, shutil, subprocess, sys, tarfile, tempfile, time, urllib.request
from contextlib import contextmanager
from pathlib import Path

from . import core, crew, phone_status

DEFAULTS = {"enabled": False, "repo": "", "branch": "main", "check_every": 300, "keep_images": 3,
            "allow_no_checks": True,            # a repo WITHOUT CI may deploy: the full test suite runs in the new image first
            "run_as": "",                       # user that owns the clone and the gh login (default: the hub's user)
            "container": "suna-hermes", "image": "suna-hermes", "project": "dev-raid",
            "health_url": "http://127.0.0.1:4820/health",
            # the Dockerfile deletes hermes_core/tests and has no pytest: the tests are mounted and pytest installed
            # in a throwaway container of the new image
            "test_cmd": "pip install --user -q pytest pytest-asyncio && python -m pytest -q -p no:cacheprovider"}
HEALTH_TRIES, HEALTH_WAIT_S = 30, 2
HEAVY_LOCK = "/tmp/devraid-heavy.lock"      # same file as `devraid heavy`
LOG_LINES, LOG_KEEP = 20000, 10             # container logs saved before a swap


@contextmanager
def _heavy_lock():
    """the same machine-wide queue as `devraid heavy`: a Luna build never runs next to an agent's gradle/next build"""
    lp = HEAVY_LOCK
    try:
        f = open(lp, "a")
        try: os.chmod(lp, 0o666)
        except OSError: pass
    except PermissionError:                     # fs.protected_regular: root may not open dev's /tmp file for writing
        f = open(lp, "r")                       # a read-only fd is enough for flock
    try:
        fcntl.flock(f, fcntl.LOCK_EX); yield
    finally:
        fcntl.flock(f, fcntl.LOCK_UN); f.close()


class Busy(Exception):
    pass


class StepError(Exception):
    def __init__(self, step, detail=""):
        super().__init__(f"{step}: {detail}"); self.step, self.detail = step, str(detail)[-600:]


# ---------------------------------------------------------------- config and state
def conf():
    return {**DEFAULTS, **(core.load_config().get("luna_deploy") or {})}

def is_root_node():
    return "root" in crew.node_cfg()["targets"]

def _dir(): return core.DATA / "luna_deploy"
def _state_file(): return _dir() / "state.json"

def state():
    try: return json.loads(_state_file().read_text())
    except Exception: return {}

def save(st):
    _dir().mkdir(parents=True, exist_ok=True); core.write_json_atomic(_state_file(), st)

def set_config(**values):
    """set keys of [luna_deploy] editing only those lines (core.save_config would turn the node's lists into strings)"""
    f = core.HOME / "config.toml"
    lines = f.read_text().splitlines() if f.exists() else []
    head = next((i for i, l in enumerate(lines) if l.strip() == "[luna_deploy]"), None)
    if head is None:
        lines += ["", "[luna_deploy]"]; head = len(lines) - 1
    for k, v in values.items():
        new = f"{k} = {core._toml_val(v)}"
        end = next((i for i in range(head + 1, len(lines)) if lines[i].lstrip().startswith("[")), len(lines))
        at = next((i for i in range(head + 1, end) if re.match(rf"\s*{k}\s*=", lines[i])), None)
        if at is None: lines.insert(head + 1, new)
        else: lines[at] = new
    f.parent.mkdir(parents=True, exist_ok=True); f.write_text("\n".join(lines) + "\n")

@contextmanager
def lock():
    _dir().mkdir(parents=True, exist_ok=True)
    with open(_dir() / "lock", "w") as f:
        try: fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError: raise Busy("another Luna deploy is running")
        yield


# ---------------------------------------------------------------- commands
def _run(argv, timeout=120, **kw):
    kw.setdefault("stdout", subprocess.PIPE); kw.setdefault("stderr", subprocess.PIPE)
    return subprocess.run(argv, text=True, errors="replace", timeout=timeout, **kw)

def _ok(step, argv, **kw):
    try: r = _run(argv, **kw)
    except (OSError, subprocess.TimeoutExpired) as e: raise StepError(step, e)
    if r.returncode != 0: raise StepError(step, ((r.stdout or "") + (r.stderr or "")).strip())
    return r.stdout or ""

def _as_user(c, hub, argv):
    """git and gh run as the owner of the clone (its GitHub login); docker stays with root"""
    user = c["run_as"] or (hub.split(":", 1)[1] if hub.startswith("local:") else "")
    if not user: return argv
    ru = shutil.which("runuser") or "/usr/sbin/runuser"
    return [ru, "-u", user, "--", *argv]

def _git(c, hub, *args, step="git", **kw):
    return _ok(step, _as_user(c, hub, ["git", "--no-replace-objects", "-C", c["repo"], *args]), **kw)

def latest_sha(c, hub):
    _git(c, hub, "fetch", "--quiet", "origin", c["branch"], step="fetch")
    return _git(c, hub, "rev-parse", f"refs/remotes/origin/{c['branch']}", step="fetch").strip()

def checks(c, hub, sha):
    """('ok'|'pending'|'failed'|'none', why) from both GitHub check runs and commit statuses"""
    def api(path):
        out = _ok("checks", _as_user(c, hub, ["gh", "api", "repos/{owner}/{repo}/commits/" + sha + path]), cwd=c["repo"])
        try: return json.loads(out)
        except ValueError: raise StepError("checks", "gh did not answer with JSON")
    cr, stt = api("/check-runs?per_page=100"), api("/status")
    runs = cr.get("check_runs") or []; n_status = stt.get("total_count", 0)
    bad = [r.get("name", "?") for r in runs if r.get("status") == "completed"
           and r.get("conclusion") not in ("success", "neutral", "skipped")]
    if n_status and stt.get("state") in ("failure", "error"): bad.append("commit status")
    if bad: return "failed", "GitHub checks failed: " + ", ".join(bad[:4])
    if any(r.get("status") != "completed" for r in runs) or (n_status and stt.get("state") != "success") \
            or cr.get("total_count", 0) > len(runs):
        return "pending", "GitHub checks are still running"
    if not n_status and not any(r.get("conclusion") == "success" for r in runs):
        return "none", "this commit has no GitHub checks"
    return "ok", ""


# ---------------------------------------------------------------- docker
def _inspect(name, kind="container"):
    r = _run(["docker", kind, "inspect", name])
    if r.returncode != 0: return None
    return json.loads(r.stdout)[0]

def run_spec(info, image_info):
    """(arguments for `docker run`, extra env for the docker client, extra networks) that recreate the container with
    the settings of `docker inspect`. Env values never go on the command line (secrets would show in `ps`)."""
    hc, cf = info.get("HostConfig") or {}, info.get("Config") or {}
    img = (image_info or {}).get("Config") or {}
    odd = [k for k in ("Privileged", "Devices", "VolumesFrom", "Links", "Sysctls", "Ulimits", "PidMode") if hc.get(k)]
    if odd: raise StepError("settings", f"the container uses {', '.join(odd)}: deploy by hand")
    a = []; env = {}
    mode = hc.get("NetworkMode") or "default"
    if mode != "default": a += ["--network", mode]
    rp = hc.get("RestartPolicy") or {}
    if rp.get("Name") and rp["Name"] != "no":
        a += ["--restart", rp["Name"] + (f":{rp['MaximumRetryCount']}" if rp.get("MaximumRetryCount") else "")]
    if mode != "host":
        for port, binds in sorted((hc.get("PortBindings") or {}).items()):
            for b in binds or []:
                ip = b.get("HostIp") or ""; ip = f"[{ip}]" if ":" in ip else ip
                a += ["-p", (f"{ip}:" if ip else "") + f"{b.get('HostPort', '')}:{port}"]
    for m in info.get("Mounts") or []:
        if m.get("Type") not in ("bind", "volume"): raise StepError("settings", f"mount type {m.get('Type')}: deploy by hand")
        src = m.get("Name") if m["Type"] == "volume" else m.get("Source")
        opts = [o for o in (m.get("Mode") or "").split(",") if o in ("z", "Z")] + ([] if m.get("RW", True) else ["ro"])
        a += ["-v", f"{src}:{m['Destination']}" + (":" + ",".join(opts) if opts else "")]
    for path, opt in (hc.get("Tmpfs") or {}).items(): a += ["--tmpfs", f"{path}:{opt}" if opt else path]
    base_env = set(img.get("Env") or [])
    for e in cf.get("Env") or []:
        if e in base_env: continue                       # the new image brings its own defaults
        k, _, v = e.partition("=")
        if k in ("PATH", "HOME") or k.startswith("DOCKER_"): a += ["-e", e]
        else: a += ["-e", k]; env[k] = v
    if cf.get("User") and cf["User"] != img.get("User"): a += ["--user", cf["User"]]
    if cf.get("WorkingDir") and cf["WorkingDir"] != img.get("WorkingDir"): a += ["--workdir", cf["WorkingDir"]]
    for flag, key in (("--add-host", "ExtraHosts"), ("--cap-add", "CapAdd"), ("--cap-drop", "CapDrop"),
                      ("--security-opt", "SecurityOpt"), ("--group-add", "GroupAdd"), ("--dns", "Dns")):
        for v in hc.get(key) or []: a += [flag, v]
    for flag, key in (("--memory", "Memory"), ("--memory-swap", "MemorySwap"), ("--pids-limit", "PidsLimit")):
        if (hc.get(key) or 0) > 0: a += [flag, str(hc[key])]
    if hc.get("NanoCpus"): a += ["--cpus", str(hc["NanoCpus"] / 1e9)]
    if hc.get("ReadonlyRootfs"): a.append("--read-only")
    if hc.get("Init"): a.append("--init")
    log = hc.get("LogConfig") or {}
    if log.get("Type"):
        a += ["--log-driver", log["Type"]]
        for k, v in (log.get("Config") or {}).items(): a += ["--log-opt", f"{k}={v}"]
    for k, v in (cf.get("Labels") or {}).items():
        if (img.get("Labels") or {}).get(k) != v: a += ["--label", f"{k}={v}"]
    if cf.get("Entrypoint") and cf["Entrypoint"] != img.get("Entrypoint"): raise StepError("settings", "custom entrypoint: deploy by hand")
    cmd = cf.get("Cmd") or []
    primary = "bridge" if mode in ("default", "bridge") else mode
    nets = [n for n in ((info.get("NetworkSettings") or {}).get("Networks") or {}) if n != primary]
    return a, env, nets, (cmd if cmd != (img.get("Cmd") or []) else [])

def _health(url):
    try:
        with urllib.request.urlopen(url, timeout=5) as r: return json.load(r).get("ok") is True
    except Exception: return False

def healthy(c):
    """/health says ok (retried ~60 s), the container is running and its logs have no Traceback"""
    for _ in range(HEALTH_TRIES):
        if _health(c["health_url"]): break
        time.sleep(HEALTH_WAIT_S)
    else: return False, "no healthy answer from " + c["health_url"]
    time.sleep(HEALTH_WAIT_S)
    info = _inspect(c["container"])
    if not info or not (info.get("State") or {}).get("Running") or info.get("RestartCount", 0): return False, "the container is not running"
    r = _run(["docker", "logs", c["container"]])
    if "Traceback" in (r.stdout or "") + (r.stderr or ""): return False, "Traceback in the logs"
    return True, ""

def _prev(c): return c["container"] + "-previous"

def restore(c, restart):
    """put the old container back (safe to call at any point of a swap); returns (healthy, why)"""
    name, prev = c["container"], _prev(c)
    if _inspect(prev):
        if _inspect(name): _ok("rollback", ["docker", "rm", "-f", name])
        _ok("rollback", ["docker", "rename", prev, name])
    _run(["docker", "update", "--restart", restart or "no", name])
    _ok("rollback", ["docker", "start", name])
    return healthy(c)

def swap(c, tag, spec, restart):
    args, env, nets, cmd = spec
    name, prev = c["container"], _prev(c)
    _ok("swap", ["docker", "update", "--restart", "no", name])       # the kept copy must never come back by itself
    _ok("swap", ["docker", "stop", "-t", "30", name], timeout=90)
    _ok("swap", ["docker", "rename", name, prev])
    _ok("start", ["docker", "run", "-d", "--name", name, *args, tag, *cmd], env={**os.environ, **env})
    for n in nets: _ok("start", ["docker", "network", "connect", n, name])
    ok, why = healthy(c)
    if not ok: raise StepError("health check", why)

def prune(c, keep_tags):
    """keep the newest `keep_images` images (the live and previous ones always), remove the other <image>:* tags"""
    out = _run(["docker", "images", c["image"], "--format", "{{.Tag}}\t{{.CreatedAt}}"])
    if out.returncode != 0: return []
    rows = sorted((l.split("\t", 1) for l in out.stdout.splitlines() if "\t" in l), key=lambda x: x[1], reverse=True)
    tags = [t for t, _ in rows if t != "<none>"]
    keep = [t for t in tags if t in keep_tags]
    for t in tags:
        if len(keep) >= int(c["keep_images"]): break
        if t not in keep: keep.append(t)
    gone = [t for t in tags if t not in keep]
    for t in gone: _run(["docker", "rmi", f"{c['image']}:{t}"])
    return gone


# ---------------------------------------------------------------- logs of the container that is about to be replaced
_SAVE_SH = ('umask 077; mkdir -p "$1" && cat > "$1/$2" && cd "$1" && ls -1t -- *.log | tail -n +' + str(LOG_KEEP + 1) +
            ' | while IFS= read -r f; do rm -f -- "$f"; done')

def _secrets_of(info):
    """the values to hide from the logs: every setting with a secret-like name, and any other long one"""
    out = []
    for e in (info.get("Config") or {}).get("Env") or []:
        k, _, v = e.partition("=")
        if len(v) >= (4 if re.search(r"KEY|TOKEN|SECRET|PASS|PWD|DSN|URL|AUTH|CRED", k, re.I) else 16):
            out += [v, *(l for l in v.splitlines() if len(l) >= 8)]
    return out

def _log_dir(c, hub):
    """in the home of the user who owns the clone (the project's agents read it there), else in this node's own data"""
    user = c["run_as"] or (hub.split(":", 1)[1] if hub.startswith("local:") else "")
    try: data = Path(pwd.getpwnam(user).pw_dir) / ".raid_point" / "data" if user else None
    except KeyError: data = None
    return (data or core.DATA) / "crew" / "suna-v2" / "container-logs", data is not None

def save_logs(c, hub, sha):
    """masked, mode 600, the newest LOG_KEEP kept. Never blocks the deploy."""
    try:
        name = c["container"]; info = _inspect(name)
        if not info: return
        r = _run(["docker", "logs", "--timestamps", "--tail", str(LOG_LINES), name], timeout=60, stderr=subprocess.STDOUT)
        if r.returncode != 0: raise StepError("logs", r.stdout)
        text = phone_status.TOKEN_RE.sub("«secret»", core.redact(r.stdout or "", _secrets_of(info)))
        folder, as_user = _log_dir(c, hub)
        argv = ["sh", "-c", _SAVE_SH, "sh", str(folder), f"{name}-{(sha or 'unknown')[:12]}-{time.strftime('%Y%m%d-%H%M%S')}.log"]
        # written as that user: root never writes into a folder someone else controls
        _ok("logs", _as_user(c, hub, argv) if as_user else argv, input=text, timeout=30)
    except Exception as e:
        core.log_event({"event": "LunaDeployError", "error": f"container logs not saved: {type(e).__name__}"})


# ---------------------------------------------------------------- messages
def post(hub, text):
    """to the project's channel and to Kleber, on the HUB (the root node has its own, unread, channel files).
    Kept in an outbox until the hub takes it."""
    st = state(); st.setdefault("outbox", []).append(text); st["outbox"] = st["outbox"][-20:]; save(st)
    flush(hub)

def flush(hub):
    st = state(); box = st.get("outbox") or []
    while box:
        try:
            if hub: crew.hub_rpc(hub, "/raid/node/post", {"projeto": conf()["project"], "text": box[0]})
            else: announce(core, conf()["project"], box[0])
        except Exception as e:
            core.log_event({"event": "LunaDeployError", "error": f"message not sent: {e}"[:200]}); break
        box.pop(0)
    st["outbox"] = box; save(st)

def announce(c, project, text):
    """runs on the hub (route /raid/node/post)"""
    text = text.replace("@", "")                      # a commit title must never wake an agent
    if project in c.load_projects(): c.team_post(project, "luna-deploy", "all", text, kind="crew")
    c.team_post(crew.GENERAL, "luna-deploy", c.HUMAN, text, kind="crew")


# ---------------------------------------------------------------- one check
def _short(sha): return (sha or "?")[:7]

def live_sha(c, info, st):
    image = (info.get("Config") or {}).get("Image", "")
    tag = image.rpartition(":")[2]
    if re.fullmatch(r"[0-9a-f]{7,40}", tag): return tag
    return st.get("live", "") if st.get("live_image") == image else ""

def _titles(c, hub, old, new):
    try: out = _git(c, hub, "log", "--first-parent", "--format=%s", "-n", "4", f"{old}..{new}")
    except StepError: return ""
    t = [l[:80] for l in out.splitlines() if l.strip()]
    return " (" + "; ".join(t[:3]) + (" …" if len(t) > 3 else "") + ")" if old and t else ""

def _subject(c, hub, sha):
    try: return _git(c, hub, "log", "-1", "--format=%s", sha).strip()[:80]
    except StepError: return ""

def _build_and_test(c, hub, sha, tag):
    with tempfile.TemporaryDirectory(prefix="luna-deploy-") as tmp:
        tar = Path(tmp) / "src.tar"; src = Path(tmp) / "src"
        with open(tar, "wb") as f:
            _git(c, hub, "archive", "--format=tar", sha, step="archive", stdout=f)
        try:
            with tarfile.open(tar) as t: t.extractall(src, filter="data")
        except (OSError, tarfile.TarError) as e: raise StepError("archive", e)
        _ok("build", ["docker", "build", "-f", str(src / "hermes_core" / "Dockerfile"), "-t", tag, str(src)], timeout=1800)
        os.chmod(tmp, 0o755)                                          # the image's user (not root) reads the tests
        tests = src / "hermes_core" / "tests"
        if not tests.is_dir(): raise StepError("tests", "hermes_core/tests is not in this commit")
        # no env files and no /data of production: the tests must not see real keys or the real database
        _ok("tests", ["docker", "run", "--rm", "-e", "HERMES_DB=/tmp/test.db", "-v", f"{tests}:/app/hermes_core/tests:ro",
                      "-w", "/app/hermes_core", tag, "sh", "-c", c["test_cmd"]], timeout=900)

def recover(c, hub):
    """a run that died in the middle of a swap: keep the new container if it is healthy, else put the old one back"""
    st = state(); sw = st.get("swapping")
    if not sw: return
    if _inspect(c["container"]) and healthy(c)[0] and (_inspect(c["container"])["Config"]["Image"] == sw["tag"]):
        _run(["docker", "rm", "-f", _prev(c)])
        st.update(live=sw["sha"], live_image=sw["tag"], previous=sw["old"]); msg = f"Luna updated to {_short(sw['sha'])}."
    else:
        ok, why = restore(c, sw.get("restart"))
        st["failed"] = sw["sha"]
        msg = (f"Luna update to {_short(sw['sha'])} was interrupted; went back to {_short(sw['old'])}." if ok else
               f"URGENT: Luna update was interrupted and the old version is not healthy ({why}). Please check it now.")
    st.pop("swapping"); save(st); post(hub, msg)

def check(hub="", retry=False):
    """one check, and the deploy if everything allows it. Returns a short result line."""
    c = conf(); hub = hub or crew.node_cfg()["hub"] or state().get("hub", "")
    with lock():
        flush(hub)
        try: result = _check(c, hub, retry)
        except StepError as e:
            result = f"error at {e.step}: {e.detail}"
            _once(hub, f"error:{e.step}", f"Luna auto-deploy cannot check ({e.step}). See: devraid luna-deploy status (as root).")
        st = state(); st.update(last_check=time.time(), last_result=result[:700], hub=hub); save(st)
        core.log_event({"event": "LunaDeploy", "result": result[:300]})
    return result

def _once(hub, key, text):
    st = state()
    if st.get("said") != key:
        st["said"] = key; save(st); post(hub, text)

def _check(c, hub, retry):
    if not c["repo"]: return "no repo configured ([luna_deploy] repo = path of the suna-v2 clone)"
    recover(c, hub)
    sha = latest_sha(c, hub); st = state()
    if retry: st.pop("failed", None); st.pop("said", None); save(st)
    info = _inspect(c["container"])
    if not info:
        why = f"I cannot find the container {c['container']}"
        _once(hub, "no-container", f"Luna auto-deploy stopped: {why}."); return why
    live = live_sha(c, info, st)
    if live and sha.startswith(live): return f"up to date ({_short(sha)})"
    if sha == st.get("failed"): return f"{_short(sha)} failed before: waiting for a new commit"
    verdict, why = checks(c, hub, sha)
    if verdict == "none" and c.get("allow_no_checks", True): verdict = "ok"      # no CI at all: the image tests decide
    if verdict != "ok":
        if verdict != "pending":
            _once(hub, f"{sha}:{verdict}", f"Luna was not updated to {_short(sha)}: {why}. Luna stays on {_short(live)}.")
        return f"{_short(sha)} not deployed: {why}"

    tag = f"{c['image']}:{sha[:12]}"; old_image = info["Config"]["Image"]
    restart = (info.get("HostConfig") or {}).get("RestartPolicy") or {}
    restart = restart.get("Name") or "no"
    if restart == "on-failure" and info["HostConfig"]["RestartPolicy"].get("MaximumRetryCount"):
        restart += f":{info['HostConfig']['RestartPolicy']['MaximumRetryCount']}"
    swapping = False
    try:
        run_spec(info, _inspect(old_image, "image"))                       # unsupported settings: stop before the build
        subject = _subject(c, hub, sha)
        post(hub, f"Luna deploying {sha[:12]}" + (f" ({subject})" if subject else ""))
        with _heavy_lock(): _build_and_test(c, hub, sha, tag)      # one heavy job at a time on the machine (see devraid heavy)
        info = _inspect(c["container"])                                   # read the settings now, right before the swap
        if not info: raise StepError("settings", "the container is gone")
        spec = run_spec(info, _inspect(info["Config"]["Image"], "image"))
        # a leftover copy must be gone before the swap starts: restore() trusts whatever has that name
        if _inspect(_prev(c)): _ok("swap", ["docker", "rm", "-f", _prev(c)])
        save_logs(c, hub, live)
        st = state(); st["swapping"] = {"sha": sha, "tag": tag, "old": live or old_image, "restart": restart}; save(st)
        swapping = True
        swap(c, tag, spec, restart)
    except Exception as e:
        e = e if isinstance(e, StepError) else StepError("swap" if swapping else "build", e)
        st = state(); st["failed"] = sha; save(st)
        core.log_event({"event": "LunaDeployFailed", "step": e.step, "detail": e.detail})
        head = f"Luna update to {_short(sha)} failed at {e.step}"
        if not swapping:
            post(hub, f"{head}; Luna stays on {_short(live)}."); return f"failed at {e.step}: {e.detail}"
        if _inspect(_prev(c)): save_logs(c, hub, sha)               # the failed version's own logs, before it is removed
        try: ok, why = restore(c, restart)
        except StepError as r: ok, why = False, r.detail
        if ok:
            st = state(); st.pop("swapping", None); save(st)                 # not healthy: recover() tries again
            post(hub, f"{head}; went back to {_short(live)}.")
        else:
            post(hub, f"URGENT: {head} and going back to {_short(live)} also failed ({why[:200]}). Luna may be down.")
        return f"failed at {e.step}: {e.detail}" + ("" if ok else " (rollback failed)")

    _run(["docker", "rm", "-f", _prev(c)])
    st = state(); st.pop("swapping", None); st.pop("failed", None); st.pop("said", None)
    st.update(live=sha, live_image=tag, previous=live, previous_image=old_image, deployed_at=time.time()); save(st)
    prune(c, [tag.rpartition(":")[2], old_image.rpartition(":")[2]])
    post(hub, f"Luna updated to {_short(sha)}{_titles(c, hub, live, sha)}.")
    return f"deployed {_short(sha)}"


# ---------------------------------------------------------------- the root node loop and the CLI
_child = {"proc": None, "last": 0}

def node_hook(hub, wait=False):
    """called on every pass of the node loop. The check runs in its own process: a build takes minutes and must not
    stop the node, and the node's self-update (execv) must not cut a swap in half."""
    p = _child["proc"]
    if p and p.poll() is None: return
    c = conf()
    if not (c["enabled"] and is_root_node()) or time.time() - _child["last"] < max(60, int(c["check_every"])): return
    _child["last"] = time.time()
    _child["proc"] = p = subprocess.Popen([sys.executable, str(core.APP_ROOT / "bin" / "raidpoint"), "luna-deploy", "tick", "--hub", hub])
    if wait: p.wait()

def status():
    c, st = conf(), state()
    when = lambda t: time.strftime("%d/%m %H:%M", time.localtime(t)) if t else "never"
    return "\n".join([
        f"auto-deploy: {'ON' if c['enabled'] else 'off'}" + ("" if is_root_node() else " (this is not the root node: it never runs here)"),
        f"repo: {c['repo'] or '(not set)'}  branch: {c['branch']}  every {c['check_every']} s",
        f"live: {_short(st.get('live'))}  previous: {_short(st.get('previous'))}  deployed: {when(st.get('deployed_at'))}",
        f"last check: {when(st.get('last_check'))}  {st.get('last_result', '')}"])

def cli(a):
    sub = a[0] if a else "status"
    opt = lambda flag: a[a.index(flag) + 1] if flag in a and a.index(flag) + 1 < len(a) else ""
    if sub == "status": print(status()); return 0
    if sub == "enable":
        extra = {k: v for k, v in (("repo", opt("--repo")), ("run_as", opt("--user"))) if v}
        if not (extra.get("repo") or conf()["repo"]): print("which clone? devraid luna-deploy enable --repo <path of suna-v2>"); return 1
        if not is_root_node(): print("only the root node runs it ([node] targets must have \"root\")"); return 1
        set_config(enabled=True, **extra); print("Luna auto-deploy is ON"); return 0
    if sub == "disable": set_config(enabled=False); print("Luna auto-deploy is off"); return 0
    if sub in ("now", "tick"):
        if not is_root_node(): print("only the root node runs it"); return 1
        if sub == "tick" and not conf()["enabled"]: return 0
        try: result = check(opt("--hub"), retry="--retry" in a)
        except Busy as e: print(e); return 1
        print("luna-deploy:", result, flush=True)
        return 1 if result.startswith(("failed", "error")) else 0
    print("devraid luna-deploy status | now [--retry] | enable [--repo <path>] [--user <name>] | disable"); return 1
