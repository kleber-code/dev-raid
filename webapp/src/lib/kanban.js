// Pure helpers of the Kanban board (#kanban). The server (raidpoint/kanban.py) sends the columns; tests/kanban.test.mjs.
export const STATUSES = [["todo", "To do"], ["doing", "Doing"], ["blocked", "Blocked"], ["done", "Done"]];
export const keyOf = c => `${c.project}/${c.id}`;

// "today" began at the viewer's midnight (unix seconds)
export function todayStart(now = Date.now()) {
  const d = new Date(now);
  d.setHours(0, 0, 0, 0);
  return Math.floor(d.getTime() / 1000);
}

export function age(ts, now = Date.now()) {
  if (!ts) return "";
  const s = Math.max(0, now / 1000 - ts);
  if (s < 60) return "now";
  if (s < 3600) return `${Math.floor(s / 60)}m`;
  if (s < 86400) return `${Math.floor(s / 3600)}h`;
  return `${Math.floor(s / 86400)}d`;
}

export const filterColumns = (columns, project) =>
  (columns || []).map(col => ({ ...col, cards: project ? col.cards.filter(c => c.project === project) : col.cards }));

export const findCard = (columns, key) => {
  for (const col of columns || []) for (const c of col.cards) if (keyOf(c) === key) return c;
  return null;
};

// the board as it will be after a move, shown at once while the server answers
export function moveLocal(columns, key, status, now = Date.now()) {
  const card = findCard(columns, key);
  if (!card || card.status === status || !(columns || []).some(c => c.id === status)) return columns;
  const moved = { ...card, status, updated: now / 1000, owner: status === "todo" ? "" : card.owner };
  return columns.map(col => {
    const rest = col.cards.filter(c => keyOf(c) !== key);
    return { ...col, cards: col.id === status ? [moved, ...rest] : rest };
  });
}

export const safeUrl = u => (typeof u === "string" && /^https:\/\/\S+$/.test(u) ? u : null);
