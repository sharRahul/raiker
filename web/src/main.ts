import { mount } from "svelte";
import App from "./App.svelte";
import { applyTheme, loadThemeChoice, startIconTheme } from "./lib/theme";
import { applyAccent, loadAccent } from "./lib/accent";
import { startDesktopShell } from "./lib/desktopShell";
import { watchKeyboard } from "./lib/keyboardRoom";
import "./app.css";

// Apply the stored theme before mounting so there is no flash of the wrong theme.
applyTheme(loadThemeChoice());
startIconTheme();
applyAccent(loadAccent());
// In Raiker's desktop window, mark the document before the first frame so the
// window chrome is right from the start; in a browser this does nothing.
startDesktopShell();
// On a phone or tablet, keep the top bar in place while its keyboard is up.
watchKeyboard();

const target = document.getElementById("app");
if (!target) {
  throw new Error("Root element #app not found");
}

const app = mount(App, { target });

export default app;
