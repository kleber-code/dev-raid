// Is the open page older than the one on the server? A page (or installed app) can stay open for days and keeps the code
// it started with: after a deploy Kleber looked for new features in an old page (16/12).
export const buildOf = url => /(index-[\w-]{8}\.js)/.exec(url || "")?.[1] || "";

// "" nothing to do | "ask" show the button | "reload" now: nobody is looking and nothing would be lost
export function freshStep({ mine, server, hidden, busy, tried }) {
  if (!mine || !server || mine === server) return "";
  return hidden && !busy && tried !== server ? "reload" : "ask";      // one automatic try per version, never a loop
}
