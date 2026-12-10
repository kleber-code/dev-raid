"""regenerate the variables of webapp/src/design/agent-colors.css and nvim SLOT_COLORS from agent-colors.json"""
import json, re, pathlib
R = pathlib.Path(__file__).resolve().parents[2]
S = json.loads((R / "webapp/src/design/agent-colors.json").read_text())["slots"]
var = lambda k: "agent-" + k if k in ("luna", "system", "human") else k
block = lambda t, ind: "\n".join(f"{ind}--{var(k)}: {v[t]['fg']}; --{var(k)}-bg: {v[t]['bg']};" for k, v in S.items())
p = R / "webapp/src/design/agent-colors.css"; s = p.read_text()
head = s[:s.index(":root {")]; tail = s[s.index("/* a card carries its slot"):]
p.write_text(head + ":root {\n" + block("light", "  ") + "\n}\n:root[data-theme=\"dark\"] {\n" + block("dark", "  ")
             + "\n}\n@media (prefers-color-scheme: dark) {\n  :root:not([data-theme=\"light\"]) {\n" + block("dark", "    ")
             + "\n  }\n}\n\n" + tail)
n = R / "nvim/init.lua"; t = n.read_text()
items = ", ".join(f'["{k}"] = "{v["dark"]["fg"]}"' for k, v in S.items())
n.write_text(re.sub(r"local SLOT_COLORS = \{.*?\}\n", "local SLOT_COLORS = { " + items + " }\n", t, count=1, flags=re.S))
