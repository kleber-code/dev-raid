// What was typed in "Secrets and envs" -> {NAME: value}. With a name: one value (kept as it is, line breaks too).
// Without a name: .env lines (comments, `export ` and quotes understood). Throws a message for the person.
export function parseEntry(name, value) {
  name = name.trim();
  if (name) {
    if (!value.trim()) throw new Error("Write the value too.");
    return { [name]: value.replace(/^\s+|\s+$/g, "") };
  }
  const out = {};
  value.split(/\r?\n/).forEach((l, i) => {
    l = l.trim();
    if (!l || l.startsWith("#")) return;
    const m = /^(?:export\s+)?([A-Za-z_]\w*)\s*=\s*(.*)$/.exec(l);
    if (!m) throw new Error(`Line ${i + 1} is not NAME=value.`);          // never the line itself: it may be a secret
    const q = /^(["'])(.*)\1$/.exec(m[2]), v = q ? q[2] : m[2].replace(/\s+#.*$/, "");
    if (!v) throw new Error(`${m[1]} has no value.`);
    out[m[1]] = v;
  });
  if (!Object.keys(out).length) throw new Error("Write a name and a value.");
  return out;
}
