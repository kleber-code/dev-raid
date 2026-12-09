// shared UI state (Svelte 5 runes in a module)
export const ui = $state({
  toast: null,          // {text, err}
  ctrl: false,          // phone keys bar: next key is Ctrl+key
  sendTo: null,         // function(data) of the focused terminal
});
let t;
export function toast(text, err = false) {
  ui.toast = { text, err }; clearTimeout(t); t = setTimeout(() => (ui.toast = null), err ? 5000 : 2500);
}
export async function run(fn, ok) {
  try { const r = await fn(); if (ok) toast(ok); return r; }
  catch (e) { if (e.message !== "login") toast(e.message, true); }
}
