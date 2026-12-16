"""ETA from real times: how long the finished workers of a project took (results.json). Not a model's guess."""
import re, time
from . import core

LAST, MIN_JOBS, MIN_S = 40, 5, 60          # the last N finished jobs; fewer than MIN_JOBS: every project's; shorter ones are noise
_CACHE = {}
NOTE = re.compile(r"^\s*(?:\[[^\]\n]*\]\s*)?ETA\b")      # a message that only says when: the answer still comes later

def _times(project):
    from . import crew
    v = [r.get("duration_s") for r in crew.results(project) if r.get("status") == "completed" and not r.get("privileged")]
    return [x for x in v if isinstance(x, (int, float)) and x >= MIN_S][-LAST:]

def usual(project, now=None):
    """(half finish within, 8 of 10 finish within) in seconds, or None while there is no history"""
    now = now or time.time(); hit = _CACHE.get(project)
    if hit and 0 <= now - hit[0] < 60: return hit[1]
    v = _times(project)
    if len(v) < MIN_JOBS: v = [x for p in core.load_projects() for x in _times(p)]
    v.sort(); out = (int(v[len(v) // 2]), int(v[min(len(v) - 1, len(v) * 8 // 10)])) if len(v) >= MIN_JOBS else None
    _CACHE[project] = (now, out)
    return out

def words(u): return f"half finish within {max(1, round(u[0] / 60))} min, 8 of 10 within {max(1, round(u[1] / 60))} min" if u else ""

def rule(project):
    """what a leader is told about ETAs"""
    u = usual(project)
    return ("ETA: when Kleber asks for something that takes more than 5 minutes, FIRST tell him when: team_post(to='human') with "
            "`[alias] ETA: around HH:MM, <what will be ready>`, then start. Count the workers, the wait for heavy jobs, tests and the deploy. "
            "A big goal: the time of the next step, not of everything. Waiting for him: \"N min after your OK\". If it will be late, post "
            "the new time and why, before the old one passes. An ETA is an estimate: never skip tests to meet it."
            + (f" Real times of the workers here: {words(u)}." if u else ""))
