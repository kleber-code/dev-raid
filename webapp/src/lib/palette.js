// The slot rule of raidpoint/palette.py (see docs/agent-colors.md), for views that do not come from the feed (Live):
// feed cards already carry `color`. tests/palette.test.mjs pins the same answers as tests/test_palette.py.
const FIXED = { human: "human", kleber: "human", you: "human", luna: "luna", suna: "luna", crew: "system", system: "system" };
const LEADERS = { raid: 0, satela: 2, scm: 4, "suna-dev": 6, launcher: 8 };

export function fnv1a(s) {
  let h = 0x811c9dc5;
  for (const b of new TextEncoder().encode(s)) h = Math.imul(h ^ b, 0x01000193) >>> 0;
  return h;
}

export function slot(name) {
  const k = String(name || "").trim().replace(/^@+/, "").toLowerCase();
  if (Object.hasOwn(FIXED, k)) return FIXED[k];
  return `agent-${Object.hasOwn(LEADERS, k) ? LEADERS[k] : fnv1a(k) % 12}`;
}
