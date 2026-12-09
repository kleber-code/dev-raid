// Builds into raidpoint/webui (committed), so the server needs no Node: `cd webapp && npm ci && npm run build`.
// Two pages: the app (index.html, strict CSP) and the live terminal (term.html, xterm.js, shown in a frame of the app).
// Files are flat (no assets/ folder) so `make install` can copy webui/* as it always did.
import { defineConfig } from "vite";
import { svelte } from "@sveltejs/vite-plugin-svelte";

export default defineConfig({
  plugins: [svelte()],
  base: "./",
  build: {
    outDir: "../raidpoint/webui",
    emptyOutDir: true,
    assetsDir: "",
    target: "es2022",
    modulePreload: { polyfill: false },
    chunkSizeWarningLimit: 600,
    rollupOptions: { input: { index: "index.html", term: "term.html" } },
  },
  server: { proxy: { "/raid/api": { target: "http://127.0.0.1:8199", ws: true } } },
});
