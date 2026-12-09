"""/dev/raid in the terminal: the app experience over SSH (a server, the phone, any terminal), with keys and the mouse.

    devraid            on a server install (no window)
    devraid tui        anywhere

Built on Textual (the one dependency of /dev/raid, only for this screen). It lives in a private venv,
~/.raid_point/tui-venv, created on first use, so the rest of /dev/raid stays stdlib-only. See launch()."""
import os, subprocess, sys, time

from . import core

VENV = core.HOME / "tui-venv"
WORKER = "worker"                       # title of the pane running `raidpoint work` (the night shift)


# ---------------------------------------------------------------- launcher (stdlib only)
def _venv_python():
    return VENV / "bin" / "python"

def launch():
    """run the TUI with Textual: from this interpreter if it has it, else from the private venv (created on first use)"""
    if not sys.stdin.isatty():
        sys.exit("devraid tui needs a terminal (over ssh: ssh -t <host> devraid)")
    try:
        import textual  # noqa: F401
    except ModuleNotFoundError:
        py = _venv_python()
        if not py.exists() or subprocess.run([str(py), "-c", "import textual"], capture_output=True).returncode != 0:
            print("/dev/raid: first run of the terminal app — installing Textual in ~/.raid_point/tui-venv (once)…", flush=True)
            if not py.exists() and subprocess.run([sys.executable, "-m", "venv", str(VENV)]).returncode != 0:
                sys.exit("could not create the venv (on Debian/Ubuntu: apt install python3-venv)")
            if subprocess.run([str(py), "-m", "pip", "install", "-q", "--disable-pip-version-check", "textual>=8"]).returncode != 0:
                sys.exit("could not install Textual (no internet?). Try again later.")
        if os.path.realpath(sys.prefix) != os.path.realpath(str(VENV)):    # (the venv's python is a symlink: compare prefixes)
            os.execv(str(py), [str(py), str(core.APP_ROOT / "bin" / "raidpoint"), "tui"])
    from . import tui_irc
    tui_irc.run()
