// @root / @home: what their channel and header show. Pure (node --test).

// a progress card (crew.feed `parts`) -> the same rows a leader's conversation has: its words as replies, the tools it
// ran as one compact group (also across batches), "still working" as a system line
export function expand(cards) {
  const out = [];
  for (const c of cards) {
    if (c.type !== "progress" || !c.parts) { out.push(c); continue; }
    c.parts.forEach((p, i) => {
      const id = `${c.id}:${i}`, last = out[out.length - 1];
      if (p.tools) {
        if (last?.type === "tools" && last.from === c.from) out[out.length - 1] = { ...last, tools: [...last.tools, ...p.tools] };
        else out.push({ ...c, id, type: "tools", tools: p.tools });
      } else if (p.note) out.push({ ...c, id, type: "system", text: p.note, display: { kind: "text" } });
      else out.push({ ...c, id, type: "reply", text: p.text, display: p.display });
    });
  }
  return out;
}

const ICON = { Read: "file", Write: "edit", Edit: "edit", MultiEdit: "edit", NotebookEdit: "edit", Grep: "search", Glob: "search",
  Task: "agents", Agent: "agents", WebFetch: "globe", WebSearch: "globe", TodoWrite: "list" };
export function toolIcon(summary) {
  const s = String(summary);
  if (s.startsWith("$ ")) return "term";
  if (s.startsWith("mcp__")) return "plug";
  return ICON[s.split(/[\s{(:]/, 1)[0]] || "tool";
}

export const timeLeft = (until, now) => {
  const m = Math.max(0, Math.ceil((until - now) / 60));
  return m >= 60 ? `${Math.floor(m / 60)} h ${m % 60 ? `${m % 60} min ` : ""}left` : `${m} min left`;
};

// the status chip of a super agent (crew.supers); now in seconds
export function chipOf(x, now = Date.now() / 1000) {
  if (x.session === "blocked") return { text: "blocked", cls: "warn" };
  if (x.session === "pending") return { text: "waiting for you", cls: "warn" };
  if (!x.online) return { text: "offline", cls: "bad" };
  if (x.session === "running") return { text: "running" + (x.until ? ` · ${timeLeft(x.until, now)}` : ""), cls: "ok" };
  if (x.session === "allowed") return { text: "starting", cls: "info" };
  return { text: "idle", cls: "muted" };
}
