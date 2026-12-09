// builds into raidpoint/webui (committed), so the server needs no Node: `cd webapp && npm i && npm run build`
import { defineConfig } from "vite";
import { svelte } from "@sveltejs/vite-plugin-svelte";
export default defineConfig({
  plugins: [svelte()],
  base: "./",
  build: { outDir: "../raidpoint/webui", emptyOutDir: true, assetsDir: "assets", chunkSizeWarningLimit: 900 },
  server: { proxy: { "/raid/api": { target: "http://127.0.0.1:8198", ws: true } } },
});
