"""The machine-wide queue of `devraid heavy`: builds and full test suites, at most slots() at a time.

Slot 1 is always open, slot 2 while the machine has room (free memory, CPU not under pressure), slots 3 and 4 one by one
while less than MAX_USE % of the CPU and of the memory is in use (Kleber, 16/12). On 10/12 parallel builds took the
production sites down: that is what the limits are for. Luna's deploy (luna_deploy.py) and older installs use slot 1."""
import fcntl, os, re, time
from . import core

LOCK = "/tmp/devraid-heavy.lock"            # slot 1; slot n is /tmp/devraid-heavy.<n>.lock
MIN_FREE_MB, MAX_CPU_PRESSURE = 8000, 50.0  # what slot 2+ needs: memory for a whole job and more, and CPU to spare
MAX_USE = 60                                # slot 3+: percent of CPU and of memory in use, measured over the last seconds
WINDOW_S, RAMP_S = 10.0, 15.0               # that window; and how long the newest job runs before one more is added
POLL_S = 2.0

def slots():
    """[crew] heavy_slots, else 4 on a machine with 8 cores or more, 1 on a smaller one"""
    try: n = int((core.load_config().get("crew") or {}).get("heavy_slots") or 0)
    except (TypeError, ValueError): n = 0
    return max(1, min(n or (4 if (os.cpu_count() or 1) >= 8 else 1), 4))

def has_room(proc="/proc"):
    """(room for one more job?, why not). Unreadable numbers count as no room."""
    try:
        mem = next(int(l.split()[1]) // 1024 for l in open(f"{proc}/meminfo") if l.startswith("MemAvailable:"))
        cpu = float(open(f"{proc}/pressure/cpu").readline().split("avg60=")[1].split()[0])
    except (OSError, StopIteration, IndexError, ValueError): return False, "the load of this machine is unknown"
    if mem < MIN_FREE_MB: return False, f"only {mem} MB of memory free"
    if cpu > MAX_CPU_PRESSURE: return False, "the CPU is too busy for one more"
    return True, ""

_CPU = []                                   # (time, busy ticks, all ticks), the last WINDOW_S of this process

def cpu_use(proc="/proc", now=None):
    """percent of the CPU in use over the last seconds, time stolen by the host included; None until measured for 5 s"""
    now = time.monotonic() if now is None else now
    try: v = [int(x) for x in open(f"{proc}/stat").readline().split()[1:9]]        # user nice system idle iowait irq softirq steal
    except (OSError, ValueError): return None
    _CPU.append((now, sum(v) - v[3] - v[4], sum(v)))
    while len(_CPU) > 2 and now - _CPU[1][0] >= WINDOW_S: _CPU.pop(0)
    (t, busy, total), last = _CPU[0], _CPU[-1]
    return round(100 * (last[1] - busy) / (last[2] - total)) if now - t >= 5 and last[2] > total else None

def mem_use(proc="/proc"):
    try:
        m = {l.split(":")[0]: int(l.split()[1]) for l in open(f"{proc}/meminfo") if l.startswith(("MemTotal:", "MemAvailable:"))}
        return round(100 * (1 - m["MemAvailable"] / m["MemTotal"]))
    except (OSError, KeyError, ValueError, ZeroDivisionError): return None

def has_extra(js):
    """(room for a third or fourth job?, why not)"""
    cpu, mem = cpu_use(), mem_use()
    ok, no = has_room()
    if not ok: return ok, no
    if cpu is None or mem is None: return False, "the use of this machine is being measured"
    if max(cpu, mem) >= MAX_USE: return False, f"{max(cpu, mem)}% of the {'CPU' if cpu >= mem else 'memory'} is in use (more jobs start under {MAX_USE}%)"
    if any(time.time() - j["since"] < RAMP_S for j in js if j["running"]): return False, "a job has just started"
    return True, ""

def _open(path):
    try:
        f = open(path, "a")
        try: os.chmod(path, 0o666)
        except OSError: pass
        return f
    except PermissionError: return open(path, "r")   # fs.protected_regular: another user's file in /tmp; flock needs no write

def _try(path):
    f = _open(path)
    try: fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB); return f
    except BlockingIOError: f.close(); return None

# ---------------------------------------------------------------- who runs, who waits (read from /proc: nothing to clean up)
_PATH = re.compile(r"/workspaces/([\w.-]+?)(?:-wt/([\w.-]+?))?(?:-\d+)?(?:/|\s|$)")
_SECRET = re.compile(r"(\w*(?:KEY|TOKEN|SECRET|PASS|PWD)\w*[=:]\s*|--?(?:password|token|key)[= ])\S+", re.I)

def _label(argv, cwd):
    """(project, agent, short command) of a job; no folders and nothing that looks like a password"""
    text = " ".join(argv); m = _PATH.search(cwd + " ") or _PATH.search(text + " ")
    from .phone_status import TOKEN_RE
    short = " ".join(os.path.basename(x.rstrip("/")) if x.startswith("/") else x for x in argv)
    short = TOKEN_RE.sub("•••", _SECRET.sub(r"\1•••", short))
    return (m.group(1), m.group(2) or "", short[:120]) if m else ("", "", short[:120])

def jobs(proc="/proc", lock=None):
    """every `devraid heavy` of this machine, oldest first: {pid, start, running, since, project, agent, what}"""
    lock = lock or LOCK; inodes = set(); found, parent, start = {}, {}, {}
    for n in range(1, 5):
        try: inodes.add(str(os.stat(lock if n == 1 else lock.removesuffix(".lock") + f".{n}.lock").st_ino))
        except OSError: pass
    try:
        boot = next(int(l.split()[1]) for l in open(f"{proc}/stat") if l.startswith("btime"))
        locks = [l.split() for l in open(f"{proc}/locks")]
    except (OSError, StopIteration, ValueError): return []
    holds = {f[4] for f in locks if len(f) > 5 and f[1] == "FLOCK" and f[5].rsplit(":", 1)[-1] in inodes}     # a waiter's line has "->"
    tick = os.sysconf("SC_CLK_TCK")
    for pid in filter(str.isdigit, os.listdir(proc)):
        try:
            f = open(f"{proc}/{pid}/stat").read().rsplit(")", 1)[1].split()
            argv = open(f"{proc}/{pid}/cmdline", errors="replace").read().split("\0")[:-1]
        except (OSError, IndexError): continue
        if f[0] in "TtZ": continue                                             # stopped or dead: it must not hold the queue up
        start[pid] = boot + int(f[19]) / tick; parent.setdefault(f[1], []).append(pid)
        i = next((i for i, x in enumerate(argv[:4]) if os.path.basename(x) in ("raidpoint", "devraid") and argv[i + 1:i + 2] == ["heavy"]), None)
        if i is not None and "python" in os.path.basename(argv[0]): found[pid] = argv[i + 2:]
        elif pid in holds: found[pid] = ["deploy"]                          # Luna's deploy holds slot 1 by itself
    out = []
    for pid, argv in found.items():
        try: cwd = os.readlink(f"{proc}/{pid}/cwd")
        except OSError: cwd = ""
        p, agent, what = _label(argv[1:] if argv[:1] == ["--"] else argv, cwd)
        run = pid in holds; kids = [start[k] for k in parent.get(pid, [])]
        out.append({"pid": int(pid), "start": start[pid], "running": run, "since": min(kids) if run and kids else start[pid],
                    "project": p, "agent": agent, "what": what})
    return sorted(out, key=lambda j: (j["start"], j["pid"]))

def queue(js):
    """the waiting jobs in their order: the projects take turns, and inside a project the oldest goes first"""
    seen = {}
    for j in js:
        if j["running"]: seen[j["project"]] = seen.get(j["project"], 0) + 1
    order = []
    for j in js:
        if j["running"]: continue
        order.append((seen.get(j["project"], 0), j["start"], j["pid"], j)); seen[j["project"]] = seen.get(j["project"], 0) + 1
    return [o[3] for o in sorted(order, key=lambda o: o[:3])]

def my_turn(js, pid):
    """is `pid` among the first waiting jobs, one per free slot? Not listed (no /proc): yes, the locks still decide"""
    q = [j["pid"] for j in queue(js)]; n = sum(j["running"] for j in js)
    return pid not in q or q.index(pid) < max(1, min(2, slots()) - n)         # after the second, one at a time

_STATUS = {"at": 0.0, "v": None}

def status():
    """for the web app: what runs, what waits and why; read at most every 2 s"""
    now = time.time()
    if not _STATUS["v"] or not 0 <= now - _STATUS["at"] < 2:
        js = jobs(); wait = queue(js); n = sum(j["running"] for j in js); cpu, mem = cpu_use(), mem_use()
        ok, why = (True, "") if not wait or not 0 < n < slots() else has_room() if n == 1 else has_extra(js)
        _STATUS.update(at=now, v={"slots": slots(), "cpu": cpu, "mem": mem, "max_use": MAX_USE, "running": [j for j in js if j["running"]], "waiting": wait, "note": "" if ok else why})
    return _STATUS["v"]

def acquire(say=print, lock=None):
    """wait for a slot; returns the open lock file (the slot is free again when it closes or the process ends)"""
    lock = lock or LOCK; told = ""
    while True:
        why = "every heavy slot of this machine is busy, or others are first"
        js = jobs(lock=lock)
        if my_turn(js, os.getpid()):
            f = _try(lock)
            if f: return f
            for n in range(2, slots() + 1):
                ok, no = has_room() if n == 2 else has_extra(js)
                if not ok: why = no; break
                f = _try(lock.removesuffix(".lock") + f".{n}.lock")
                if f: return f
        if not told: told = why; say(f"devraid heavy: {why}, waiting...")
        time.sleep(POLL_S)
