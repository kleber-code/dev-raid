// What agents write (a little markdown) -> blocks that Rich.svelte draws as text nodes, never as HTML:
// {code} ``` fences, {table: {head, rows, align}}, {h} # titles, {text} everything else (its line breaks are kept).
const RULE = /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/;                  // |---|:--:|
const cells = l => l.trim().replace(/^\|/, "").replace(/(?<!\\)\|$/, "").split(/(?<!\\)\|/).map(c => c.trim().replace(/\\\|/g, "|"));
const NUMBER = /^[-+~≈<>]?\s*[\d.,]+\s*(%|x|s|ms|min|h|MB|GB)?$/i;

export function blocks(text) {
  const out = [], lines = String(text ?? "").split("\n"); let buf = [];
  const flush = () => { const t = buf.join("\n").replace(/^\n+|\n+$/g, ""); if (t.trim()) out.push({ text: t }); buf = []; };
  for (let i = 0; i < lines.length; i++) {
    const l = lines[i];
    if (/^\s*```/.test(l)) {
      let j = i + 1; while (j < lines.length && !/^\s*```\s*$/.test(lines[j])) j++;
      flush(); out.push({ code: lines.slice(i + 1, j).join("\n") }); i = j; continue;      // an open fence runs to the end
    }
    const next = lines[i + 1] ?? "";
    if (l.includes("|") && next.includes("|") && RULE.test(next) && cells(l).length === cells(next).length) {
      const head = cells(l), rows = []; let j = i + 2;
      for (; j < lines.length && lines[j].includes("|") && lines[j].trim(); j++) {
        const r = cells(lines[j]).slice(0, head.length); while (r.length < head.length) r.push("");
        rows.push(r);
      }
      const align = cells(next).map((c, k) => /^:-+:$/.test(c) ? "center" : /-:$/.test(c) || (rows.length && rows.every(r => NUMBER.test(r[k]))) ? "right" : "left");
      flush(); out.push({ table: { head, rows, align } }); i = j - 1; continue;
    }
    const h = /^#{1,6}\s+(.+?)\s*#*$/.exec(l);
    if (h) { flush(); out.push({ h: h[1].replace(/\*\*/g, "") }); continue; }
    buf.push(l);
  }
  flush();
  return out;
}

// `code` and **bold** inside a line; the rest as text
export const spans = t => String(t).split(/(`[^`\n]+`|\*\*[^*\n]+\*\*)/).filter(Boolean).map(s =>
  s.startsWith("`") && s.endsWith("`") && s.length > 2 ? { code: s.slice(1, -1) }
    : s.startsWith("**") && s.endsWith("**") && s.length > 4 ? { b: s.slice(2, -2) } : { t: s });

// a long text cut for the folded card: at the end of a line, so a table row is never cut in the middle
export function clipText(text, max) {
  if (text.length <= max) return text;
  const nl = text.lastIndexOf("\n", max);
  return nl > max / 3 ? text.slice(0, nl) + "\n…" : text.slice(0, max) + "…";
}
