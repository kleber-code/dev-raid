// "5 min so far, usually 7 to 10 min": a worker's time next to what finished workers of its project really took.
// usual = [half finish within, 8 of 10 finish within] in seconds (raidpoint/eta.py), or null without history.
const min = s => Math.max(1, Math.round(s / 60));
export function etaOf(since, usual, now = Date.now() / 1000) {
  if (!since) return { text: "", late: false };
  const s = Math.max(0, now - since), m = Math.floor(s / 60);
  const past = m < 1 ? "just started" : m < 60 ? `${m} min so far` : `${Math.floor(m / 60)} h ${m % 60} min so far`;
  if (!usual) return { text: past, late: false };
  const [a, b] = usual.map(min);
  return { text: `${past}, usually ${a === b ? a : `${a} to ${b}`} min`, late: s > usual[1] };
}

// "40 s", "5 min", "1 h 5 min" since a moment (seconds)
export function span(since, now = Date.now() / 1000) {
  const s = Math.max(0, Math.floor(now - since)), m = Math.floor(s / 60);
  return s < 60 ? `${s} s` : m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${m % 60} min`;
}

export const heavyLine = h => !h ? "builds and full tests" : !h.running.length && !h.waiting.length ? "nothing running"
  : `${h.running.length} running` + (h.waiting.length ? ` · ${h.waiting.length} waiting` : "");
