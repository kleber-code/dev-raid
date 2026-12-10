"""A throwaway raid home for each test module. Import it BEFORE raidpoint:

    sys.path.insert(0, str(Path(__file__).resolve().parent)); from isolate import setUpModule

core reads RAIDPOINT_HOME once, at import, so in one process only the first module would choose the home.
setUpModule moves every path already derived from it (in any raidpoint module) into a fresh home. Secrets always use
the file backend, and tmux a private socket: tests never touch the keyring or the real sessions."""
import atexit, os, shutil, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOMES = []


def _new_home():
    d = Path(tempfile.mkdtemp(prefix="devraid-test-")); atexit.register(shutil.rmtree, d, True); HOMES.append(d)
    os.environ.update(RAIDPOINT_HOME=str(d), RAIDPOINT_SECRETS="file", RAIDPOINT_SOCKET=f"devraid-test-{os.getpid()}")
    return d


def setUpModule():
    home = _new_home()
    core = sys.modules.get("raidpoint.core")
    if not core: return
    for name, mod in list(sys.modules.items()):
        if name != "raidpoint" and not name.startswith("raidpoint."): continue
        for attr, value in list(vars(mod).items()):
            if not isinstance(value, Path): continue
            old = next((h for h in HOMES[:-1] if value == h or h in value.parents), None)
            if old: setattr(mod, attr, home / value.relative_to(old))
    for d in (core.DATA, core.MEMDIR, core.REQDIR, core.TEAMDIR, core.TASKDIR, core.CM, core.WS):
        d.mkdir(parents=True, exist_ok=True)
    for f in ("tmux.conf", "agents.json"):
        shutil.copy(ROOT / "config" / f, home / f)
    core.SOCKET = os.environ["RAIDPOINT_SOCKET"]
    core.TMUX = ["tmux", "-L", core.SOCKET, "-f", str(core.CFG / "tmux.conf")]


_new_home()                                    # for the import itself: never the real ~/.raid_point
