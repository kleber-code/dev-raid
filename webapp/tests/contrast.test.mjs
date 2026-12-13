// WCAG AA for the text/background pairs of the app, in both themes, read from design/tokens.css itself.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const css = readFileSync(new URL("../src/design/tokens.css", import.meta.url), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
const vars = block => Object.fromEntries([...block.matchAll(/--([\w-]+):\s*(#[0-9a-fA-F]{6})\b/g)].map(m => [m[1], m[2]]));
const block = sel => { const i = css.indexOf(sel); assert.ok(i >= 0, sel); return css.slice(i, css.indexOf("}", i)); };
const light = vars(block(":root {")), dark = { ...light, ...vars(block(':root[data-theme="dark"] {')) };
const system = { ...light, ...vars(block(':root:not([data-theme="light"]) {')) };

const lum = hex => [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16) / 255)
  .map(c => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4))
  .reduce((n, c, i) => n + c * [0.2126, 0.7152, 0.0722][i], 0);
const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };

const SURFACES = ["color-bg", "color-surface", "color-surface-2", "color-sidebar", "color-bubble-mine", "color-accent-soft"];
const TEXT = [
  ...SURFACES.flatMap(s => [["color-text", s], ["color-text-muted", s]]),
  ...["color-bg", "color-surface", "color-sidebar", "color-accent-soft"].map(s => ["color-accent", s]),
  ...["color-bg", "color-surface", "color-bubble"].flatMap(s => ["color-danger", "color-success", "color-warning"].map(c => [c, s])),
  ["color-on-primary", "color-primary"], ["color-on-primary", "color-primary-hover"], ["color-on-danger", "color-danger"],
  ["color-safe", "color-safe-bg"], ["color-euclid", "color-euclid-bg"], ["color-keter", "color-keter-bg"],
  ...[...Array(12).keys()].map(n => `agent-${n}`).concat("human", "luna", "system")
    .flatMap(a => [[a, `${a}-bg`], [a, "color-bg"], [a, "color-surface"]]),
];

for (const [name, t] of [["light", light], ["dark", dark], ["dark (system)", system]]) {
  test(`${name}: text is AA (4.5:1)`, () => {
    const bad = TEXT.map(([fg, bg]) => {
      assert.ok(t[fg] && t[bg], `${fg} / ${bg} missing`);
      return ratio(t[fg], t[bg]) < 4.5 ? `${fg} on ${bg}: ${ratio(t[fg], t[bg]).toFixed(2)}` : null;
    }).filter(Boolean);
    assert.deepEqual(bad, []);
  });
  test(`${name}: icons and control edges are 3:1`, () => {
    assert.ok(ratio(t["color-on-primary"], t["color-send"]) >= 3);
    for (const bg of ["color-bg", "color-surface"]) assert.ok(ratio(t["color-border-control"], t[bg]) >= 3, bg);
  });
}

test("both dark blocks are the same", () => assert.deepEqual(dark, system));
