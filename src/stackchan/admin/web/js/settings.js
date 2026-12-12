// Settings: a form over settings.json, drawn from its JSON schema.
import { api, failed } from "./api.js";
import { renderField, renderSection } from "./settings-fields.js";
import { SAVE_TITLE, app, h, navItem, notice, pageHead, plural, put, showing, subtle, toast } from "./ui.js";

const INTRO = "Configure Stackchan Saga gateway. The server and speech models apply when the bridge restarts.";

let settings = null;        // { data, schema, etag, restart_needed }
let settingsError = null;   // why settings.json didn't load, shown on the Settings tab
let draft = null;           // unsaved settings
let llm = { url: null, models: [], error: null };  // the model ids the server at local.base_url lists
const fields = new Map();   // settings path -> { box, message, node, layout } for showing errors and redrawing a field
let stopSpy = null;         // detaches the sidebar scroll-spy when settings re-renders or closes

const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

function countChanges(a, b) {
  if (same(a, b)) return 0;
  if (!a || !b || typeof a !== "object" || typeof b !== "object" || Array.isArray(a) || Array.isArray(b)) return 1;
  let total = 0;
  for (const key of new Set([...Object.keys(a), ...Object.keys(b)])) total += countChanges(a[key], b[key]);
  return total;
}

export async function load() {
  loadSettings(await api("/admin/api/settings"));
  await listModels();
}

// Ask the server at the draft's base URL for its models, unless it has listed them already. Returns true if it asked.
async function listModels() {
  const url = draft?.local?.base_url;
  if (!url || (url === llm.url && !llm.error)) return false;
  const { data } = await api(`/admin/api/models?${new URLSearchParams({ url })}`);
  if (draft?.local?.base_url !== url) return false;  // the URL changed again while this server answered
  llm = { url, models: data.models || [], error: data.error || null };
  return true;
}

// Offer the models of the server the base URL now names, saved or not.
async function relist() {
  try {
    if (!(await listModels())) return;
  } catch (error) { failed(error); return; }
  const entry = fields.get("local.model");
  if (entry && showing("settings")) {
    entry.box.replaceWith(renderField(["local", "model"], entry.node, draft.local.model, fieldContext(), entry.layout));
  }
}

// A settings.json that doesn't load closes only the Settings tab, so Home can still show what went wrong.
function loadSettings(response) {
  settingsError = response.ok ? null : response.data.error || `settings.json didn't load (HTTP ${response.status}).`;
  settings = response.ok ? { ...response.data, etag: response.etag } : null;
  draft = response.ok ? structuredClone(response.data.data) : null;
}

export const dirty = () => Boolean(settings && !same(draft, settings.data));

export function discard() {
  if (settings) draft = structuredClone(settings.data);
}

function resolve(node) {
  if (!node || !node.$ref) return node;
  const { $ref, ...rest } = node;
  return { ...settings.schema.$defs[$ref.split("/").pop()], ...rest };
}

const draftAt = (path) => path.reduce((object, key) => object[key], draft);

function setValue(path, value) {
  draftAt(path.slice(0, -1))[path.at(-1)] = value;
  clearError(path);
  updateSaveBar();
}

const fieldContext = () => ({
  resolve, draftAt, setValue, llm,
  register: (key, entry) => fields.set(key, entry),
  tavilyAvailable: Boolean(settings?.tavily_available),
  onBaseUrlChange: relist,
});

function bindScrollSpy(sections) {
  stopSpy?.();
  if (!sections.length) return;
  let activeKey = null, lockedUntil = 0, frame = 0;

  const setActive = (key) => {
    if (key === activeKey) return;
    activeKey = key;
    for (const { key: id, button } of sections) {
      const current = id === key;
      button.classList.toggle("active", current);
      if (current) button.setAttribute("aria-current", "location"); else button.removeAttribute("aria-current");
    }
  };
  const sync = () => {
    frame = 0;
    if (!showing("settings")) { stopSpy?.(); return; }
    if (performance.now() < lockedUntil) return;
    if (window.scrollY + window.innerHeight >= document.documentElement.scrollHeight - 24) {
      setActive(sections.at(-1).key);
      return;
    }
    let chosen = sections[0].key;
    for (const { key, card } of sections) if (card.getBoundingClientRect().top <= 132) chosen = key;
    setActive(chosen);
  };
  const onScroll = () => { if (!frame) frame = requestAnimationFrame(sync); };
  const unlock = () => { lockedUntil = 0; };
  window.addEventListener("scroll", onScroll, { passive: true });
  window.addEventListener("wheel", unlock, { passive: true });
  window.addEventListener("touchstart", unlock, { passive: true });
  stopSpy = () => {
    if (frame) cancelAnimationFrame(frame);
    window.removeEventListener("scroll", onScroll);
    window.removeEventListener("wheel", unlock);
    window.removeEventListener("touchstart", unlock);
    stopSpy = null;
  };
  setActive(sections[0].key);
  return (key) => { lockedUntil = performance.now() + 500; setActive(key); };
}

export function render() {
  if (!showing("settings")) return;
  stopSpy?.();
  fields.clear();
  if (!settings) {
    put(app, pageHead("Settings", INTRO),
      notice("error", settingsError, { actions: [subtle("Try again", reload)] }));
    return;
  }
  const ctx = fieldContext();
  let jumpTo = () => {};
  const sections = Object.entries(settings.schema.properties)
    .filter(([key]) => !key.startsWith("$"))
    .map(([key, raw]) => {
      const node = resolve(raw);
      const card = renderSection([key], node, ctx);
      const item = navItem(key, node.title || key, () => {
        card.open = true;
        jumpTo(key);
        card.scrollIntoView({ block: "start" });
      });
      return { key, card, item, button: item.querySelector("button") };
    });
  const index = h("nav", { class: "card side settings-side", "aria-label": "Settings sections" },
    h("h3", {}, "Sections"),
    h("ul", {}, sections.map(({ item }) => item)),
    h("p", { class: "side-foot" }, h("code", {}, "settings.json")));
  put(app,
    pageHead("Settings", INTRO),
    h("div", { class: "split settings" }, index, h("div", { class: "settings-main" },
      h("div", { id: "settings-banner" }),
      sections.map(({ card }) => card))),
    h("div", { class: "savebar" },
      h("div", { class: "savebar-shell" },
        h("div", { class: "savebar-dock", id: "savebar-dock" },
          h("span", { class: "state", id: "save-state" }),
          h("div", { class: "savebar-actions" },
            h("button", { type: "button", class: "btn", id: "settings-revert", onclick: revert }, "Revert"),
            h("button", { type: "button", class: "btn primary", id: "settings-save", onclick: () => save(),
                          title: SAVE_TITLE }, "Save settings"))))));
  jumpTo = bindScrollSpy(sections) || jumpTo;
  renderBanner();
  updateSaveBar();
  relist();  // the base URL may name another server since the last list, or its server may have started
}

// justSaved: say when the saved settings apply, until the next edit redraws the bar.
function updateSaveBar(justSaved = false) {
  const status = document.getElementById("save-state");
  if (!status) return;
  const changes = countChanges(draft, settings.data);
  const changed = changes > 0;
  for (const button of app.querySelectorAll(".settings-side .item")) {
    const key = button.dataset.key;
    button.classList.toggle("dirty", !same(draft[key], settings.data[key]));
  }
  status.textContent = changed ? plural(changes, "unsaved change")
    : settings.restart_needed ? "Saved · restart the bridge to apply"
    : justSaved ? "Saved · StackChan uses it from the next conversation" : "No unsaved changes";
  status.className = `state${changed ? " dirty" : settings.restart_needed ? " warn" : justSaved ? " ok" : ""}`;
  document.getElementById("savebar-dock")?.classList.toggle("dirty", changed);
  document.getElementById("settings-save").disabled = !changed;
  document.getElementById("settings-revert").disabled = !changed;
}

function renderBanner(extra) {
  const banner = document.getElementById("settings-banner");
  if (!banner) return;
  put(banner,
    extra || null,
    settings.restart_needed
      ? notice("warn", "settings.json differs from what the running bridge loaded. Restart the bridge to apply it.",
               { alert: false })
      : null);
}

function syncSectionErrors() {
  for (const button of app.querySelectorAll(".settings-side .item")) {
    const entry = fields.get(button.dataset.key);
    button.classList.toggle("invalid", Boolean(entry?.box.classList.contains("invalid")));
  }
}

function clearOne({ box, message }) {
  box.classList.remove("invalid");
  message.hidden = true;
  message.textContent = "";
}

function clearError(path) {
  const leaf = fields.get(path.join("."));
  if (leaf && leaf.box.classList.contains("invalid")) clearOne(leaf);
  for (let length = path.length - 1; length > 0; length--) {
    const entry = fields.get(path.slice(0, length).join("."));
    if (entry && entry.box.classList.contains("invalid") && !entry.box.querySelector(".field.invalid")) clearOne(entry);
  }
  syncSectionErrors();
}

function clearErrors() {
  fields.forEach(clearOne);  // sections are in fields too, so this clears their marks
  syncSectionErrors();
}

function showErrors(errors) {
  clearErrors();
  const unplaced = [];
  let first = null;
  for (const error of errors) {
    const parts = error.path ? error.path.split(".") : [];
    let entry = null;
    for (let length = parts.length; length > 0 && !entry; length--) entry = fields.get(parts.slice(0, length).join("."));
    if (!entry) { unplaced.push(error.message); continue; }
    entry.box.classList.add("invalid");
    entry.message.hidden = false;
    entry.message.textContent = entry.message.textContent ? `${entry.message.textContent} ${error.message}` : error.message;
    const card = entry.box.closest("details");
    if (card) { card.open = true; card.classList.add("invalid"); }
    first = first || entry.box;
  }
  syncSectionErrors();
  renderBanner(notice("error", `Not saved: ${plural(errors.length, "problem")} to fix.`, { items: unplaced }));
  if (first) first.scrollIntoView({ block: "center" });
}

function revert() {
  discard();
  render();
}

export async function save({ overwrite = false } = {}) {
  if (!settings) return;
  if (!dirty() && !overwrite) return;
  try {
    const etag = overwrite ? (await api("/admin/api/settings")).etag : settings.etag;
    const sent = structuredClone(draft);
    const result = await api("/admin/api/settings", { method: "PUT", body: { data: sent }, etag });
    if (result.ok) {
      const edited = draft;
      loadSettings(await api("/admin/api/settings"));
      if (!same(edited, sent)) draft = edited;  // keep edits made while saving
      clearErrors();
      renderBanner();
      updateSaveBar(true);
    } else if (result.status === 400) {
      showErrors(result.data.errors || [{ path: "", message: result.data.error }]);
    } else if (result.status === 412) {
      renderBanner(notice("warn", "settings.json changed on disk after you opened it.", { actions: [
        subtle("Load the file", reload),
        subtle("Overwrite it with mine", () => save({ overwrite: true })),
      ] }));
      document.getElementById("settings-banner")?.scrollIntoView({ block: "center" });
    } else {
      toast(result.data.error || `Not saved (HTTP ${result.status}).`);
    }
  } catch (error) { failed(error); }
}

async function reload() {
  try {
    loadSettings(await api("/admin/api/settings"));
    render();
  } catch (error) { failed(error); }
}
