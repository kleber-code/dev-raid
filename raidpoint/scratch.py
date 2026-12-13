"""Hourly cleanup of Claude's scratch folders. /tmp is often RAM shared with production: old ones filled it (13/12).
A folder /tmp/claude-<uid>/s/<id> goes only when nothing in it changed for 24 h AND no process has it open. Run by
`devraid crew watch`; also warns on #general when /tmp is over 80% full."""
import json, os, shutil, stat, time
from pathlib import Path

from . import core, crew

TMP = Path("/tmp")
EVERY_S = 3600
STALE_S = 24 * 3600
WARN_PCT = 80
WARN_EVERY_S = 6 * 3600


def base_dir(): return TMP / f"claude-{os.getuid()}" / "s"

def open_paths(proc="/proc"):
    """every path a process holds: working directory, program, open files and mapped files"""
    out = set()
    for p in Path(proc).iterdir():
        if not p.name.isdigit(): continue
        links = [p / "cwd", p / "exe"]
        try: links += list((p / "fd").iterdir())
        except OSError: pass                                 # another user's process, or it just ended
        for l in links:
            try: out.add(os.readlink(l).removesuffix(" (deleted)"))
            except OSError: pass
        try:
            for line in (p / "maps").read_text(errors="replace").splitlines():
                f = line.split(None, 5)
                if len(f) == 6 and f[5].startswith("/"): out.add(f[5].removesuffix(" (deleted)"))
        except OSError: pass
    return out

def _scan(d):
    """(newest change, bytes used) of a tree, links not followed. Raises OSError when it cannot see all of it."""
    def fail(e): raise e
    newest, size = d.lstat().st_mtime, 0
    for root, dirs, files in os.walk(d, onerror=fail):
        for name in dirs + files:
            st = os.lstat(os.path.join(root, name))
            newest = max(newest, st.st_mtime)
            if not stat.S_ISDIR(st.st_mode): size += st.st_blocks * 512
    return newest, size

def clean(base, proc="/proc", now=None, max_age=STALE_S):
    """remove the stale scratch folders under base; returns [(name, bytes freed)]"""
    now = now or time.time(); base = Path(os.path.realpath(base)); gone = []
    try: folders = sorted(base.iterdir())
    except OSError: return gone
    held = None
    for d in folders:
        try:
            st = d.lstat()
            if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid(): continue
            newest, size = _scan(d)
            if now - newest <= max_age: continue
            if held is None: held = open_paths(proc)
            if any(p == str(d) or p.startswith(f"{d}/") for p in held): continue
            shutil.rmtree(d)
        except OSError as e:
            core.log_event({"event": "ScratchError", "error": f"{d.name}: {e}"[:200]}); continue
        gone.append((d.name, size))
    return gone

def usage_pct(path):
    u = shutil.disk_usage(path)
    return 100 * u.used / (u.used + u.free) if u.used + u.free else 0

def tick(now=None, base=None, proc="/proc"):
    """once an hour: clean, then warn if /tmp is still nearly full. Returns lines for the watch log."""
    if base is None and os.environ.get("RAIDPOINT_TESTING"): return []     # a test must never clean the real /tmp
    now = now or time.time(); f = core.DATA / "scratch.json"
    try: st = json.loads(f.read_text())
    except Exception: st = {}
    if now - st.get("last", 0) < EVERY_S: return []
    st["last"] = now; core.write_json_atomic(f, st)
    out = []
    gone = clean(base or base_dir(), proc, now)
    if gone:
        freed = sum(s for _, s in gone)
        core.log_event({"event": "ScratchClean", "removed": [n for n, _ in gone], "freed": freed})
        out.append(f"removed {len(gone)} old scratch folder(s), freed {freed / 1e6:.0f} MB: {', '.join(n for n, _ in gone)}")
    pct = usage_pct(TMP)
    if pct <= WARN_PCT: st.pop("warned", None)
    elif now - st.get("warned", 0) >= WARN_EVERY_S:
        st["warned"] = now
        msg = f"Warning: /tmp is {pct:.0f}% full (it shares memory with the sites). Old files need to be removed."
        core.team_post(crew.GENERAL, "crew", "all", msg, kind="crew")
        out.append(msg)
    core.write_json_atomic(f, st)
    return out
