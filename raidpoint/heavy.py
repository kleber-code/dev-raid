"""The machine-wide queue of `devraid heavy`: builds and full test suites, at most slots() at a time.

Slot 1 is always open. The others open only while the machine has room (free memory, CPU not under pressure): on 10/12
parallel builds took the production sites down. Luna's deploy (luna_deploy.py) and older installs use slot 1."""
import fcntl, os, time
from . import core

LOCK = "/tmp/devraid-heavy.lock"            # slot 1; slot n is /tmp/devraid-heavy.<n>.lock
MIN_FREE_MB, MAX_CPU_PRESSURE = 8000, 50.0  # what slot 2+ needs: memory for a whole job and more, and CPU to spare
POLL_S = 2.0

def slots():
    """[crew] heavy_slots, else 2 on a machine with 8 cores or more, 1 on a smaller one"""
    try: n = int((core.load_config().get("crew") or {}).get("heavy_slots") or 0)
    except (TypeError, ValueError): n = 0
    return max(1, min(n or (2 if (os.cpu_count() or 1) >= 8 else 1), 4))

def has_room(proc="/proc"):
    """(room for one more job?, why not). Unreadable numbers count as no room."""
    try:
        mem = next(int(l.split()[1]) // 1024 for l in open(f"{proc}/meminfo") if l.startswith("MemAvailable:"))
        cpu = float(open(f"{proc}/pressure/cpu").readline().split("avg60=")[1].split()[0])
    except (OSError, StopIteration, IndexError, ValueError): return False, "the load of this machine is unknown"
    if mem < MIN_FREE_MB: return False, f"only {mem} MB of memory free"
    if cpu > MAX_CPU_PRESSURE: return False, "the CPU is too busy for one more"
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

def acquire(say=print, lock=None):
    """wait for a slot; returns the open lock file (the slot is free again when it closes or the process ends)"""
    lock = lock or LOCK; told = ""
    while True:
        f = _try(lock)
        if f: return f
        why = "every heavy slot of this machine is busy"
        if slots() > 1:
            ok, no = has_room()
            for n in range(2, slots() + 1) if ok else ():
                f = _try(lock.removesuffix(".lock") + f".{n}.lock")
                if f: return f
            if not ok: why = f"a heavy job is running and {no}"
        if not told: told = why; say(f"devraid heavy: {why}, waiting...")
        time.sleep(POLL_S)
