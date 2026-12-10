"""One colour per agent, the same everywhere (web, Neovim, desktop, Luna's Team tab, launcher).

Agreed with @suna-dev (Luna owns the colour values: suna-v2 hermes_core/webapp/src/design/tokens.css and its
agent-colors.json export; dev raid copies them). This module only says WHICH slot an agent gets:
  key  = name, trimmed, lower-case, without a leading '@'
  fixed: human/kleber/you -> "human", luna/suna -> "luna", crew/system -> "system"
  leaders: fixed slots (LEADERS) so the 5 leaders never share a colour (with the hash scm and suna-dev collide)
  else : "agent-<FNV-1a 32-bit of the UTF-8 key mod 12>"   (CSS: --agent-N text, --agent-N-bg bubble)
tests/test_palette.py pins examples every port must match."""

SLOTS = 12
FIXED = {"human": "human", "kleber": "human", "you": "human", "luna": "luna", "suna": "luna",
         "crew": "system", "system": "system"}
LEADERS = {"raid": 0, "satela": 2, "scm": 4, "suna-dev": 6, "launcher": 8}     # new leaders: next free even slot


def key(name):
    return str(name or "").strip().lstrip("@").lower()


def fnv1a(s):
    h = 0x811C9DC5
    for b in s.encode("utf-8"): h = ((h ^ b) * 0x01000193) & 0xFFFFFFFF
    return h


def slot(name):
    k = key(name)
    if k in FIXED: return FIXED[k]
    if k in LEADERS: return f"agent-{LEADERS[k]}"
    return f"agent-{fnv1a(k) % SLOTS}"
