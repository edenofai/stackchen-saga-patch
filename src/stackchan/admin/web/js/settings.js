// Settings: a form over settings.json, drawn from its JSON schema.
import { api, failed } from "./api.js";
import { SAVE_TITLE, app, h, navItem, notice, pageHead, plural, put, showing, subtle, toast } from "./ui.js";

const INTRO = "settings.json, read when the bridge starts, so restart it to apply changes. Secrets stay in .env.";

let settings = null;        // { data, schema, etag, restart_needed }
let settingsError = null;   // why settings.json didn't load, shown on the Settings tab
let draft = null;           // unsaved settings
let lmstudio = { models: [], error: null };  // chat models LM Studio offers for local.model
const fields = new Map();   // settings path -> { box, message } for showing errors

const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

export async function load() {
  const [response, models] = await Promise.all([api("/admin/api/settings"), api("/admin/api/models")]);
  loadSettings(response);
  lmstudio = { models: models.data.models || [], error: models.data.error || null };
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

// A dropdown's options: LM Studio's models for the local model, else the schema's enum or examples. The saved value
// stays selectable when the list lacks it, so opening the page never changes a setting.
function choices(key, node, value) {
  let options;
  if (key === "local.model") {
    options = lmstudio.models.map((model) => ({ value: model.id, label: [model.id,
      model.loaded && "loaded", model.vision && "vision", model.tools ? "tool use" : "no tool use"].filter(Boolean).join(" · ") }));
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
  let control;
  if (options) {
    control = h("select", { id, onchange: (event) => setValue(path, event.target.value) },
      options.map((option) => h("option", { value: option.value, selected: option.value === value }, option.label)));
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
                           oninput: (event) => setValue(path, event.target.value) });
  }
  const note = key === "local.model" && lmstudio.error;
  const message = h("p", { class: "error", hidden: true });
  const box = h("div", { class: "field" },
    h("div", { class: "field-text" },
      node.type === "boolean" ? h("span", { id }, title) : h("label", { for: id }, title),
      node.description ? h("p", { class: "help" }, node.description) : null),
    h("div", { class: "field-control" }, control, note ? h("p", { class: "help warn" }, note) : null, message));
  fields.set(key, { box, message });
  return box;
}

function updateSaveBar() {
  const status = document.getElementById("save-state");
  if (!status) return;
  const changed = dirty();
  for (const button of app.querySelectorAll(".item")) {
    const key = button.dataset.key;
    button.classList.toggle("dirty", !same(draft[key], settings.data[key]));
  }
  status.textContent = changed ? "Unsaved changes" : settings.restart_needed ? "Saved · restart the bridge to apply"
    : "No unsaved changes";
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
      updateSaveBar();  // the bar says "Saved · restart the bridge to apply"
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
