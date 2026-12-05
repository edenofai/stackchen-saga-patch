// Prompts: edit the files in prompts/, and preview the full system prompt and tools each mode sends.
import { api, failed, get } from "./api.js";
import { SAVE_TITLE, app, h, navItem, notice, pageHead, plural, put, showing, subtle } from "./ui.js";

const PROMPT_KEY = "stackchan-admin-prompt";
const PREVIEW = "@preview";
const MODES = { local: "Local", realtime: "Realtime" };

let prompts = [];   // catalog entries from the bridge
let drafts = {};    // prompt name -> unsaved text
let notices = {};   // prompt name -> what its draft's last save said, shown whenever its editor opens
let selected = localStorage.getItem(PROMPT_KEY) || "personality";
let preview = { backend: "local", search: null };

const findPrompt = (name) => prompts.find((p) => p.name === name);
const draftOf = (prompt) => drafts[prompt.name] ?? prompt.text;
const dropDraft = (name) => { delete drafts[name]; delete notices[name]; };
// The prompt as the bridge has it now, for after someone else changed the file.
const latestPrompt = async (name) => (await get("/admin/api/prompts")).prompts.find((p) => p.name === name);

function promptDirty(name) {
  const prompt = findPrompt(name);
  return Boolean(prompt && draftOf(prompt) !== prompt.text);
}

export async function load() {
  prompts = (await get("/admin/api/prompts")).prompts;
  if (selected !== PREVIEW && !findPrompt(selected)) selected = "personality";
}

export const dirty = () => prompts.some((p) => promptDirty(p.name));

export function save() {
  if (promptDirty(selected)) savePrompt(selected);
}

export function discard() {
  drafts = {};
  notices = {};
}

function badges(usedBy, mini) {
  return usedBy.map((mode) => h("span", { class: `${mini ? "mini" : "badge"} ${mode}`,
                                          title: mini ? `Only in ${MODES[mode]} mode` : null },
                                mini ? mode.toUpperCase() : MODES[mode]));
}

function counts(text) {
  return `${plural((text.match(/\S+/g) || []).length, "word")} · ${plural(text.length, "character")}`;
}

export function render() {
  const item = (name, label, extra) => navItem(name, label, () => select(name), extra);
  const side = h("nav", { class: "card side", "aria-label": "Prompts" },
    h("ul", {}, prompts.map((p) => item(p.name, p.title, p.used_by.length === 1 ? badges(p.used_by, true) : null))),
    h("h3", {}, "Review"),
    h("ul", {}, item(PREVIEW, "Full system prompt")));
  put(app,
    pageHead("Prompts", "Edit StackChan’s personality, battery reminders, spoken replies, and memory summary.", "wide"),
    h("div", { class: "split" }, side, h("section", { class: "card pane", id: "pane", "aria-live": "polite" })));
  renderPane();
}

function refreshSide() {
  if (!showing("prompts")) return;
  for (const button of app.querySelectorAll(".item")) {
    const active = button.dataset.key === selected;
    button.classList.toggle("active", active);
    button.classList.toggle("dirty", promptDirty(button.dataset.key));
    if (active) button.setAttribute("aria-current", "page"); else button.removeAttribute("aria-current");
  }
}

function select(name) {
  selected = name;
  localStorage.setItem(PROMPT_KEY, name);
  renderPane();
}

function renderPane() {
  if (!showing("prompts")) return;
  refreshSide();
  if (selected === PREVIEW) renderPreview();
  else renderEditor(findPrompt(selected));
}

function grow(area) {
  area.style.height = "auto";
  area.style.height = `${Math.max(240, area.scrollHeight + 2)}px`;
}

function renderEditor(prompt) {
  const pane = document.getElementById("pane");
  const area = h("textarea", { spellcheck: "true", "aria-label": `${prompt.title} prompt` });
  area.value = draftOf(prompt);
  const count = h("span", {});
  const status = h("span", { class: "state", id: "prompt-state" });
  const revertButton = h("button", { type: "button", class: "btn",
                                     onclick: () => { dropDraft(prompt.name); renderPane(); } }, "Revert");
  const saveButton = h("button", { type: "button", class: "btn primary", onclick: () => savePrompt(prompt.name),
                                   title: SAVE_TITLE }, "Save");
  const update = () => {
    drafts[prompt.name] = area.value;
    const changed = promptDirty(prompt.name);
    count.textContent = counts(area.value);
    status.textContent = changed ? "Unsaved changes" : "Saved";
    status.classList.toggle("dirty", changed);
    saveButton.disabled = revertButton.disabled = !changed;
    refreshSide();
    grow(area);
  };
  area.addEventListener("input", update);
  put(pane,
    h("div", { class: "pane-head" }, h("h2", {}, prompt.title), h("div", { class: "badges" }, badges(prompt.used_by))),
    h("p", { class: "desc" }, prompt.description),
    prompt.placeholders.length
      ? h("p", { class: "chips" }, "Keep", prompt.placeholders.map((name) => h("code", { class: "chip" }, `{${name}}`)),
          "in the text. Write {{ and }} for a literal brace.")
      : null,
    h("div", { class: "pane-body" },
      h("div", { id: "notice" }, notices[prompt.name]),
      h("div", { class: "editor" }, h("div", { class: "editor-bar" }, h("span", {}, `prompts/${prompt.file}`), count), area),
      h("div", { class: "actions" }, status, revertButton, saveButton)));
  update();
  requestAnimationFrame(() => grow(area));
}

async function savePrompt(name, { overwrite = false } = {}) {
  const prompt = findPrompt(name);
  const text = draftOf(prompt);
  const say = (box) => {  // now if this prompt's editor is open, else when it opens again
    notices[name] = box;
    const slot = document.getElementById("notice");
    if (slot && selected === name) put(slot, box);
  };
  try {
    const etag = overwrite ? (await latestPrompt(name)).etag : prompt.etag;
    const result = await api(`/admin/api/prompts/${name}`, { method: "PUT", body: { text }, etag });
    if (result.ok) {
      prompt.text = text.replace(/\r\n/g, "\n").trim();
      prompt.etag = result.data.etag;
      dropDraft(name);
      if (selected === name && showing("prompts")) {
        renderPane();  // the bar keeps this until the next edit
        document.getElementById("prompt-state").textContent = name === "system/low-battery"
          ? "Saved · StackChan uses it for the next reminder" : "Saved · StackChan uses it from the next conversation";
      } else refreshSide();
    } else if (result.status === 400) {
      say(notice("error", "Not saved:", { items: (result.data.errors || []).map((e) => e.message) }));
    } else if (result.status === 412) {
      say(notice("warn", "This prompt changed on disk after you opened it.", { actions: [
        subtle("Load the version on disk", () => reloadPrompt(name)),
        subtle("Overwrite it with mine", () => savePrompt(name, { overwrite: true })),
      ] }));
    } else {
      say(notice("error", result.data.error || `Not saved (HTTP ${result.status}).`));
    }
  } catch (error) { failed(error); }
}

async function reloadPrompt(name) {
  try {
    Object.assign(findPrompt(name), await latestPrompt(name));
    dropDraft(name);
    renderPane();
  } catch (error) { failed(error); }
}

async function renderPreview() {
  const pane = document.getElementById("pane");
  const { backend, search } = preview;
  const query = new URLSearchParams({ backend });
  if (search !== null) query.set("search", search ? "1" : "0");
  let data;
  try {
    data = await get(`/admin/api/preview?${query}`);
  } catch (error) { failed(error); return; }
  if (selected !== PREVIEW) return;  // the user moved on while it loaded

  const choose = (value) => { preview = { backend: value, search: null }; renderPreview(); };
  const unsaved = prompts.filter((p) => promptDirty(p.name)).length;
  put(pane,
    h("div", { class: "pane-head" }, h("h2", {}, "System Prompt and Tools")),
    h("p", { class: "desc" }, "Preview the saved prompts and built-in tool instructions for each mode. In a live "
      + "conversation, head and camera tools depend on the robot’s capabilities."),
    h("div", { class: "controls" },
      h("div", { class: "segmented", role: "group", "aria-label": "Mode" },
        Object.entries(MODES).map(([value, label]) => h("button", { type: "button", "aria-pressed": String(value === backend),
                                                                    onclick: () => choose(value) }, label))),
      h("label", { class: "check" },
        h("input", { type: "checkbox", checked: data.search, onchange: (event) => {
          preview.search = event.target.checked; renderPreview(); } }),
        "With web search"),
      data.search_available ? null
        : h("span", { class: "muted small" }, "Web search is off on this bridge. Set TAVILY_API_KEY to turn it on.")),
    h("div", { class: "pane-body" },
      unsaved ? notice("warn", `${plural(unsaved, "unsaved prompt")} not shown. Save to include `
        + `${unsaved === 1 ? "it" : "them"}.`, { alert: false }) : null,
      h("h3", {}, "System prompt", h("span", { class: "muted small" }, counts(data.system))),
      h("pre", { class: "preview" }, data.system),
      h("h3", {}, "Tools", h("span", { class: "muted small" }, plural(data.tools.length, "tool"))),
      h("div", { class: "tools" }, data.tools.map((tool) => h("div", { class: "tool" },
        h("code", { class: "tool-name" }, tool.name),
        h("p", {}, tool.description),
        Object.keys(tool.parameters.properties).length
          ? h("ul", { class: "args" }, Object.entries(tool.parameters.properties).map(([name, spec]) =>
              h("li", {}, h("code", {}, name), ` · ${spec.type}`,
                spec.enum ? `: ${spec.enum.join(", ")}` : "",
                spec.minimum !== undefined ? ` from ${spec.minimum} to ${spec.maximum}` : "",
                spec.description ? ` · ${spec.description}` : "")))
          : null)))));
}
