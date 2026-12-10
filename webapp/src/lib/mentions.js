// A message split into what Feed.svelte draws: links, mentions (@all / @team / @crew wake everyone: same rule as
// crew.chat; any other @name is one agent) and plain text.
const SPLIT_RE = /(https?:\/\/[^\s<>"')\]]+|(?<![\w@.])@[A-Za-z0-9][\w-]{0,31}\b)/g;
const ALL_RE = /^@(all|team|crew)$/i;
export const parts = text => String(text).split(SPLIT_RE)
  .map((t, i) => (i % 2 === 0 ? { t } : t[0] === "@" ? (ALL_RE.test(t) ? { all: true, t } : { mention: true, t }) : { url: t, t }))
  .filter(p => p.t);

// who a card went to, as chips: an @all line -> "Everyone"; a line only for Luna (or for Kleber) -> nothing.
// Agents post "to all" all the time, so only YOUR "all" lines get the Everyone chip.
const QUIET = new Set(["luna", "suna", "master", "human", "you", "kleber"]);
export const recipients = (to, mine) => {
  const t = String(to || "").trim();
  if (!t) return [];
  if (t === "all") return mine ? ["Everyone"] : [];
  return t.split(/\s+/).filter(x => !QUIET.has(x.replace(/^@/, "").toLowerCase()));
};
