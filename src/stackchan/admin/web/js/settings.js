// Settings: a form over settings.json, drawn from its JSON schema.
import { api, failed } from "./api.js";
import { SAVE_TITLE, app, h, navItem, notice, pageHead, plural, put, showing, subtle, toast } from "./ui.js";

const INTRO = "settings.json. Saved changes apply from StackChan’s next conversation; the server and speech models "
  + "apply when the bridge restarts. Secrets stay in .env.";
const SEARCH_LABELS = { duckduckgo: "DuckDuckGo", tavily: "Tavily" };

let settings = null;        // { data, schema, etag, restart_needed }
let settingsError = null;   // why settings.json didn't load, shown on the Settings tab
let draft = null;           // unsaved settings
let llm = { url: null, models: [], error: null };  // the model ids the server at local.base_url lists
const fields = new Map();   // settings path -> { box, message, node } for showing errors and redrawing a field

const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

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
  if (entry && showing("settings")) entry.box.replaceWith(field(["local", "model"], entry.node, draft.local.model));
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

export function render() {
  if (!showing("settings")) return;
  fields.clear();
  if (!settings) {
    put(app, pageHead("Settings", INTRO),
      notice("error", settingsError, { actions: [subtle("Try again", reload)] }));
    return;
  }
  const sections = Object.entries(settings.schema.properties)
    .filter(([key]) => !key.startsWith("$"))
    .map(([key, raw]) => {
      const node = resolve(raw);
      const card = section([key], node);
      const open = () => { card.open = true; card.scrollIntoView({ block: "start" }); };
      return { card, item: navItem(key, node.title || key, open) };
    });
  const index = h("nav", { class: "card side", "aria-label": "Settings sections" },
    h("h3", {}, "settings.json"), h("ul", {}, sections.map(({ item }) => item)));
  put(app,
    pageHead("Settings", INTRO),
    h("div", { class: "split settings" }, index, h("div", {},
      h("div", { id: "settings-banner" }),
      sections.map(({ card }) => card))),
    h("div", { class: "savebar" }, h("div", { class: "savebar-inner" },
      h("span", { class: "state", id: "save-state" }),
      h("button", { type: "button", class: "btn", id: "settings-revert", onclick: revert }, "Revert"),
      h("button", { type: "button", class: "btn primary", id: "settings-save", onclick: () => save(),
                    title: SAVE_TITLE }, "Save settings"))));
  renderBanner();
  updateSaveBar();
  relist();  // the base URL may name another server since the last list, or its server may have started
}

function children(path, node) {
  const value = draftAt(path);
  return h("div", { class: "fields" }, Object.entries(node.properties).map(([key, child]) => {
    const resolved = resolve(child);
    return resolved.type === "object" && resolved.properties
      ? subsection([...path, key], resolved)
      : field([...path, key], resolved, value[key]);
  }));
}

function section(path, node) {
  const message = h("p", { class: "error", hidden: true });
  const box = h("details", { class: "card section", open: true },
    h("summary", {}, h("span", { class: "chev", "aria-hidden": "true" }),
      h("span", { class: "section-title" }, h("h2", {}, node.title || path.at(-1)),
        node.description ? h("p", {}, node.description) : null)),
    h("div", { class: "section-body" }, message, children(path, node)));
  fields.set(path.join("."), { box, message });
  return box;
}

function subsection(path, node) {
  const id = `s-${path.join("-")}`;
  const message = h("p", { class: "error", hidden: true });
  const box = h("div", { class: "subsection", role: "group", "aria-labelledby": id },
    h("div", { class: "subsection-head" }, h("h3", { id }, node.title || path.at(-1)),
      node.description ? h("p", {}, node.description) : null),
    message,
    children(path, node));
  fields.set(path.join("."), { box, message });
  return box;
}

// A dropdown's options: the server's models for the local model, else the schema's enum or examples. The saved value
// stays selectable when the list lacks it, so opening the page never changes a setting.
function choices(key, node, value) {
  let options;
  if (key === "local.model") {
    options = llm.models.map((id) => ({ value: id, label: id }));
  } else if (key === "local.web_search" && node.enum) {
    options = node.enum.map((option) => {
      const disabled = option === "tavily" && !settings.tavily_available;
      const name = SEARCH_LABELS[option] || option;
      return { value: option, label: disabled ? `${name} (requires TAVILY_API_KEY in .env)` : name, disabled };
    });
  } else if (node.enum || node.examples) {
    options = (node.enum || node.examples).map((option) => ({ value: option, label: option }));
  } else {
    return null;
  }
  if (!options.some((option) => option.value === value)) options.unshift({ value, label: `${value} (not listed)` });
  return options;
}

function field(path, node, value) {
  const id = `f-${path.join("-")}`;
  const key = path.join(".");
  const title = node.title || path.at(-1);
  const options = choices(key, node, value);
  const noteText = key === "local.model" ? llm.error
    : key === "local.web_search" && value === "tavily" && !settings.tavily_available
      ? "TAVILY_API_KEY is not set in .env. Using DuckDuckGo until you add it or switch to DuckDuckGo."
    : null;
  const note = noteText ? h("p", { class: "help warn" }, noteText) : null;
  let control;
  if (options) {
    control = h("select", { id, onchange: (event) => {
      setValue(path, event.target.value);
      if (key === "local.web_search" && note) note.hidden = event.target.value !== "tavily";
    } }, options.map((option) => h("option", { value: option.value, selected: option.value === value,
                                               disabled: option.disabled }, option.label)));
  } else if (node.type === "boolean") {
    control = h("div", { role: "radiogroup", "aria-labelledby": id },
      [true, false].map((choice) => h("label", {},
        h("input", { type: "radio", name: key, value: String(choice), checked: value === choice,
                     onchange: () => setValue(path, choice) }), choice ? "Yes" : "No")));
  } else if (node.type === "integer") {
    control = h("input", { id, type: "number", step: "1", inputmode: "numeric", min: node.minimum, max: node.maximum,
                           value: value ?? "",
                           oninput: (event) => setValue(path, event.target.value === "" ? null : Number(event.target.value)) });
  } else {
    control = h("input", { id, type: "text", value: value ?? "", spellcheck: "false", autocomplete: "off",
                           oninput: (event) => setValue(path, event.target.value),
                           onchange: key === "local.base_url" ? relist : null });
  }
  const message = h("p", { class: "error", hidden: true });
  const box = h("div", { class: "field" },
    h("div", { class: "field-text" },
      node.type === "boolean" ? h("span", { id }, title) : h("label", { for: id }, title),
      node.description ? h("p", { class: "help" }, node.description) : null),
    h("div", { class: "field-control" }, control, note, message));
  fields.set(key, { box, message, node });
  return box;
}

// justSaved: say when the saved settings apply, until the next edit redraws the bar.
function updateSaveBar(justSaved = false) {
  const status = document.getElementById("save-state");
  if (!status) return;
  const changed = dirty();
  for (const button of app.querySelectorAll(".item")) {
    const key = button.dataset.key;
    button.classList.toggle("dirty", !same(draft[key], settings.data[key]));
  }
  status.textContent = changed ? "Unsaved changes" : settings.restart_needed ? "Saved · restart the bridge to apply"
    : justSaved ? "Saved · StackChan uses it from the next conversation" : "No unsaved changes";
  status.classList.toggle("dirty", changed);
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

function clearOne({ box, message }) {
  box.classList.remove("invalid");
  message.hidden = true;
  message.textContent = "";
}

function clearError(path) {
  for (let length = path.length; length > 0; length--) {
    const entry = fields.get(path.slice(0, length).join("."));
    if (entry && entry.box.classList.contains("invalid")) clearOne(entry);
  }
}

const clearErrors = () => fields.forEach(clearOne);  // sections are in fields too, so this clears their marks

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
