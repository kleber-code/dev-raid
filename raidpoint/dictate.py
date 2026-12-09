"""Dictation on this computer for anything, including a TUI over SSH: the audio never leaves the PC as audio, only the
text does (typed into the focused window, so ssh just carries keystrokes). `raidpoint dictate` toggles: the first
call starts recording (PipeWire), the second transcribes (same model and glossary as the web mic) and types the text
with wtype, or copies it (wl-copy) and says so when wtype is missing. Bind it to a key in the compositor."""
import base64, os, shutil, signal, subprocess, time
from pathlib import Path

from . import core

STATE = Path(os.environ.get("XDG_RUNTIME_DIR") or "/tmp") / "raid-dictate"
MAX_S = 300


def _notify(text, urgent=False):
    if shutil.which("notify-send"):
        subprocess.run(["notify-send", "-a", "raid", "-t", "4000", *(["-u", "critical"] if urgent else []),
                        "-h", "string:x-canonical-private-synchronous:raid-dictate", "Ditado", text],
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)


def _alive(pid):
    try: os.kill(pid, 0); return True
    except OSError: return False


def _words():
    return sorted({(v.get("alias") or k) for k, v in core.load_projects().items() if isinstance(v, dict) and not k.startswith("_")})


def output(text):
    """type it where the cursor is (wtype) or put it in the clipboard; returns how"""
    if shutil.which("wtype"):
        if subprocess.run(["wtype", "--", text], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30).returncode == 0: return "typed"
    if shutil.which("wl-copy"):
        subprocess.run(["wl-copy", "--", text], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=10); return "copied"          # wl-copy stays behind holding it
    return "printed"


def toggle(lang="pt-BR"):
    STATE.mkdir(parents=True, exist_ok=True)
    pidf, wav = STATE / "rec.pid", STATE / "rec.wav"
    try: pid = int(pidf.read_text())
    except Exception: pid = 0
    if pid and _alive(pid):                                   # second press: stop, transcribe, type
        os.kill(pid, signal.SIGINT)
        for _ in range(50):
            if not _alive(pid): break
            time.sleep(0.05)
        pidf.unlink(missing_ok=True)
        if not wav.exists() or wav.stat().st_size < 16000:   # under ~0.5 s
            _notify("curto demais, nada gravado"); return ""
        _notify("transcrevendo…")
        from . import llm
        try: text = llm.transcribe(base64.b64encode(wav.read_bytes()).decode(), lang, words=_words()).strip()
        except Exception as e:
            _notify(f"falhou: {str(e)[:120]} (o áudio ficou em {wav})", urgent=True); return ""
        if not text: _notify("não ouvi nada"); return ""
        how = output(text)
        _notify({"typed": "✓ " + text[:80], "copied": "copiado — cole com Ctrl+Shift+V: " + text[:60]}.get(how, text[:80]))
        wav.unlink(missing_ok=True)
        return text
    if not shutil.which("pw-record"):
        _notify("precisa do pw-record (PipeWire)", urgent=True); return ""
    p = subprocess.Popen(["pw-record", "--rate", "16000", "--channels", "1", "--format", "s16", str(wav)],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    pidf.write_text(str(p.pid))
    subprocess.Popen(["sh", "-c", f"sleep {MAX_S}; kill -INT {p.pid} 2>/dev/null"], start_new_session=True,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)    # a forgotten recording stops by itself
    _notify("🎙 gravando… aperte de novo para parar")
    return ""
