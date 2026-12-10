// A message split into what Feed.svelte draws: links, the team-room mentions (@all / @team / @crew, which wake
// everyone: same rule as crew.chat) and plain text.
const SPLIT_RE = /(https?:\/\/[^\s<>"')\]]+|(?<![\w@])@(?:all|team|crew)\b)/gi;
export const parts = text => String(text).split(SPLIT_RE)
  .map((t, i) => (i % 2 === 0 ? { t } : t[0] === "@" ? { all: true, t } : { url: t, t })).filter(p => p.t);
