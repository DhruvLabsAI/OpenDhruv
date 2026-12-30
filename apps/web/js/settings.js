import { request } from "./api.js";

// The Settings screen. Inputs carry data-setting="<name>" and save when changed,
// wherever they are on the page; secrets are forms with data-secret="<name>".

const $ = (id) => document.getElementById(id);
const dialog = $("settings");
const sections = [...dialog.querySelectorAll("[data-section]")];
let view = null;
let options = {};

const inputs = (name) => document.querySelectorAll(`[data-setting="${name}"]`);
const read = (input) =>
  input.type === "checkbox" ? input.checked : input.type === "range" ? Number(input.value) : input.value.trim();

function option(value, label) {
  const node = document.createElement("option");
  node.value = value;
  node.textContent = label;
  return node;
}

// The voice lists belong to the chosen assistant.
function renderVoices() {
  const voices = view.voices[view.values.assistant];
  for (const select of document.querySelectorAll(".voices")) {
    select.dataset.setting = `${view.values.assistant}_voice`;
    select.replaceChildren(...[...new Set(voices.map((v) => v.group))].map((name) => {
      const group = document.createElement("optgroup");
      group.label = name;
      group.append(...voices.filter((v) => v.group === name).map((v) => option(v.id, v.label)));
      return group;
    }));
  }
}

function render() {
  renderVoices();
  for (const [name, value] of Object.entries(view.values)) {
    for (const input of inputs(name)) {
      if (input.type === "checkbox") input.checked = value;
      else {
        // Keep a value that isn't in the list, such as an older model.
        if (input.tagName === "SELECT" && value && ![...input.options].some((o) => o.value === value)) input.append(option(value, value));
        input.value = value;
      }
    }
  }
  $("speed-text").textContent = `${view.values.tts_speed.toFixed(1)}\u00d7`;
  for (const form of dialog.querySelectorAll("[data-secret]")) {
    const hint = view.secrets[form.dataset.secret];
    form.querySelector(".hint").textContent = hint ? `Saved, ends in ${hint}` : "Not set";
    form.querySelector(".remove").hidden = !hint;
  }
  const { connected, error, can_connect: canConnect } = view.google;
  $("google-status").textContent = connected ? "Connected, read-only" : "Not connected";
  $("google-error").textContent = error ?? "";
  $("google-disconnect").hidden = !connected;
  $("google-connect").hidden = connected || !canConnect;
  $("google-elsewhere").hidden = connected || canConnect;
  $("settings-file").textContent = view.file;
  renderPlugins();
}

// Each plugin with what it may do, and a switch.
function renderPlugins() {
  const list = $("plugins");
  if (!view.plugins.length) {
    list.replaceChildren(Object.assign(document.createElement("li"), { textContent: "No plugins found." }));
    return;
  }
  list.replaceChildren(...view.plugins.map((p) => {
    const item = document.createElement("li");
    const about = document.createElement("div");
    const may = [
      p.network?.length ? `contacts ${p.network.join(", ")}` : "contacts nothing",
      p.writes ? "can add or change data" : "changes nothing",
      p.per_person ? "knows who is asking" : null,
    ].filter(Boolean).join(" · ");
    const done = p.loaded ? ` · ${p.commands} commands, ${p.tools.length} tools, ${p.jobs} jobs` : "";
    about.append(Object.assign(document.createElement("strong"), { textContent: p.name }));
    for (const text of [p.description, `${may}${done}`]) about.append(Object.assign(document.createElement("small"), { textContent: text ?? "" }));
    if (p.error) about.append(Object.assign(document.createElement("small"), { className: "error", textContent: p.error }));
    const label = document.createElement("label");
    label.className = "switch";
    const box = Object.assign(document.createElement("input"), { type: "checkbox", checked: p.on });
    box.setAttribute("role", "switch");
    box.setAttribute("aria-label", `Use ${p.name}`);
    box.dataset.plugin = p.name;
    label.append(box);
    item.append(about, label);
    return item;
  }));
}

async function change(changes) {
  try {
    view = await request("/settings", { method: "PUT", body: changes });
    options.onChange(view.values, changes);
    if ("tracker_url" in changes) checkTracker();
    return true;
  } catch (error) {
    options.onError(error.message);
    return false;
  } finally {
    render(); // also puts back a value that was refused
    options.onRender();
  }
}

// On the home page, the face and hat belong to whoever is chosen there.
const save = (node, changes) => (!dialog.contains(node) && options.onPersonal(changes)) || change(changes);

async function loadModels() {
  const models = await request("/settings/models").catch(() => []);
  if (!models.length) return;
  const [select] = inputs("anthropic_model");
  select.replaceChildren(...models.map((m) => option(m.id, m.label)));
  render();
}

async function checkTracker() {
  $("tracker-status").textContent = view.values.tracker_url ? "Checking" : "Not connected";
  const status = await request("/tracker").catch(() => null);
  if (status) $("tracker-status").textContent = status.connected ? "Connected" : status.error;
}

export function showSection(name) {
  const current = sections.some((s) => s.dataset.section === name) ? name : sections[0].dataset.section;
  for (const section of sections) section.hidden = section.dataset.section !== current;
  for (const link of dialog.querySelectorAll("nav a")) {
    if (link.hash === `#settings/${current}`) link.ariaCurrent = "page";
    else link.removeAttribute("aria-current");
  }
  if (current === "model") loadModels();
  if (current === "connections") checkTracker();
}

export async function startSettings(callbacks) {
  options = callbacks;
  view = await request("/settings");
  render();
  options.onChange(view.values, {});

  $("plugins").addEventListener("change", ({ target }) => {
    if (!target.dataset.plugin) return;
    const on = view.plugins.filter((p) => (p.name === target.dataset.plugin ? target.checked : p.on)).map((p) => p.name);
    change({ plugins: on });
  });
  document.addEventListener("change", ({ target }) => {
    if (target.dataset.setting && target.reportValidity()) save(target, { [target.dataset.setting]: read(target) });
  });
  for (const button of document.querySelectorAll("[data-face]")) {
    button.addEventListener("click", () => save(button, { face: button.dataset.face }));
  }
  for (const form of dialog.querySelectorAll("[data-secret]")) {
    const [input] = form.getElementsByTagName("input");
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (await change({ [form.dataset.secret]: input.value.trim() })) input.value = "";
    });
    form.querySelector(".remove").addEventListener("click", () => change({ [form.dataset.secret]: "" }));
  }
  $("google-file").addEventListener("change", async ({ target }) => {
    try {
      const { url } = await request("/google/connect", { method: "POST", body: JSON.parse(await target.files[0].text()) });
      location.href = url;
    } catch (error) {
      options.onError(error instanceof SyntaxError ? "That is not a JSON file." : error.message);
    }
    target.value = "";
  });
  $("google-disconnect").addEventListener("click", async () => {
    view = await request("/google", { method: "DELETE" }).catch((error) => { options.onError(error.message); return view; });
    render();
    options.onChange(view.values, {});
  });
}
