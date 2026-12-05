// The sign-in page, and the token this browser remembers until the user logs out.
import { app, h, put } from "./ui.js";

const TOKEN_KEY = "stackchan-admin-token";
const BANNER_ALT = "StackChan, The Local Agent Saga. A smiling robot towers over a keycap city at sunset.";

export const hashToken = () => new URLSearchParams(location.hash.slice(1)).get("token");

// The token from a #token= link, which this browser then remembers, else the one it remembers already.
export function readToken() {
  const token = hashToken();
  if (token) {
    localStorage.setItem(TOKEN_KEY, token);
    history.replaceState(null, "", location.pathname + location.search);  // keep the token out of history
  }
  return localStorage.getItem(TOKEN_KEY);
}

// Forgets the token and asks for one; signIn(token) runs with the token entered.
export function showGate(message, signIn) {
  localStorage.removeItem(TOKEN_KEY);
  document.body.dataset.view = "gate";
  const input = h("input", { type: "password", id: "token", autocomplete: "off", spellcheck: "false",
                             placeholder: "Paste the token" });
  put(app, h("form", { class: "gate", onsubmit: (event) => {
    event.preventDefault();
    const token = input.value.trim();
    if (!token) { input.focus(); return; }
    localStorage.setItem(TOKEN_KEY, token);
    signIn(token);
  } },
    h("img", { src: "/admin/banner.webp", width: "1800", height: "600", alt: BANNER_ALT }),
    h("div", { class: "gate-body" },
      h("h1", {}, "Tune StackChan"),
      h("p", {}, "Enter the bridge's token to log into the console."),
      h("div", { class: "input-row" }, input, h("button", { class: "btn primary", type: "submit" }, "Open console")),
      message ? h("p", { class: "error", role: "alert" }, message) : null,
      h("p", { class: "gate-foot" }, "It's in .env next to settings.json. This browser remembers it until you "
        + "log out."))));
  input.focus();
}
