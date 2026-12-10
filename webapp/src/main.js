import { mount } from "svelte";
import "./design/tokens.css";
import "./design/agent-colors.css";
import "./design/fonts.css";
import "./app.css";
import App from "./App.svelte";

mount(App, { target: document.getElementById("app") });

if ("serviceWorker" in navigator && location.protocol !== "file:") {
  navigator.serviceWorker.register("sw.js", { scope: "./" }).catch(() => {});
}
