// Plan use for the sidebar: "62%" and when the window resets ("in 2 h 10 min · 13:30", "in 2 d · Sat 08:00").
export function resetText(ts, now = Date.now() / 1000) {
  if (!ts) return "";
  const s = Math.max(0, ts - now), m = Math.round(s / 60), d = new Date(ts * 1000);
  const hm = d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
  if (m < 60) return `resets in ${m} min · ${hm}`;
  if (m < 48 * 60) return `resets in ${Math.floor(m / 60)} h ${m % 60} min · ${hm}`;
  return `resets in ${Math.round(m / 1440)} d · ${d.toLocaleDateString(undefined, { weekday: "short" })} ${hm}`;
}
export const level = p => (p >= 90 ? "bad" : p >= 70 ? "warn" : "ok");
export function windows(u) {
  const out = [];
  const c = u?.claude, x = u?.codex;
  if (c?.five_hour) out.push({ key: "c5", name: "Claude · 5 h", pct: Math.round(c.five_hour.used_percentage), reset: c.five_hour.resets_at });
  if (c?.seven_day) out.push({ key: "c7", name: "Claude · week", pct: Math.round(c.seven_day.used_percentage), reset: c.seven_day.resets_at });
  if (x?.primary) out.push({ key: "x5", name: "Codex · 5 h", pct: Math.round(x.primary.used_percent ?? 0), reset: x.primary.resets_at });
  if (x?.secondary) out.push({ key: "x7", name: "Codex · week", pct: Math.round(x.secondary.used_percent ?? 0), reset: x.secondary.resets_at });
  return out;
}
export const tokens = n => (n >= 1e6 ? `${(n / 1e6).toFixed(1)}M` : n >= 1e3 ? `${Math.round(n / 1e3)}k` : String(n || 0));
