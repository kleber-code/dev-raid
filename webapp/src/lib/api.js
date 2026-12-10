// Talks to raidpoint/web.py. Paths are relative to the page (…/raid/), so it works behind any prefix.
export const base = location.pathname.replace(/[^/]*$/, "");

async function handle(r) {
  const j = await r.json().catch(() => ({ error: `unexpected answer (${r.status})` }));
  if (r.status === 401 && j.login) { location.href = j.login; throw new Error("login"); }
  if (!r.ok) throw Object.assign(new Error(j.error || j.message || `HTTP ${r.status}`), { status: r.status });
  return j;
}

export const get = (path, params = {}) => {
  const qs = new URLSearchParams(params).toString();
  return fetch(base + "api/" + path + (qs ? "?" + qs : ""), { credentials: "same-origin" }).then(handle);
};

export const post = (path, body) => fetch(base + "api/" + path, {
  method: "POST", credentials: "same-origin",
  headers: { "Content-Type": "application/json", "X-Raid": "1" }, body: JSON.stringify(body || {}),
}).then(handle);

export const termPage = (project, pane) =>
  `${base}term.html?project=${encodeURIComponent(project)}&pane=${encodeURIComponent(pane)}`;
