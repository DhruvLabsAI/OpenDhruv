import { request } from "./api.js";

// Settings, "Profiles": who lives here, and what each person wants to be different.
// An empty choice follows the rest of the Settings screen.

const $ = (id) => document.getElementById(id);

export function startProfiles({ onChange, onError }) {
  const form = $("profile-form"), field = (name) => form.elements.namedItem(name);
  let everyone = [], voices = null, editing = null;

  async function load() {
    const all = await request("/people").catch(() => null);
    if (!all) return;
    everyone = all;
    const rows = all.map((person) => {
      const row = document.createElement("li"), text = document.createElement("div");
      const label = document.createElement("strong"), about = document.createElement("small"), edit = document.createElement("button");
      label.textContent = person.name;
      const language = { "": "language not chosen yet", dhruv: "Dhruv, Hindi", jarvis: "Jarvis, English" }[person.assistant];
      about.textContent = `${language}, ${person.voice_known ? "voice known" : "voice not learnt yet"}`;
      edit.type = "button";
      edit.className = "button quiet";
      edit.textContent = "Edit";
      edit.ariaLabel = `Edit ${person.name}'s profile`;
      edit.addEventListener("click", () => open(person));
      text.append(label, about);
      row.append(text, edit);
      return row;
    });
    if (!rows.length) {
      const none = document.createElement("li");
      none.className = "hint";
      none.textContent = "Nobody yet. Until you add someone, everything stays as it is.";
      rows.push(none);
    }
    $("profiles").replaceChildren(...rows);
    onChange(all);
  }

  // The voices that this person's assistant can use.
  function showVoices(chosen = "") {
    const assistant = field("assistant").value;
    field("voice").closest("label").hidden = !assistant;
    const groups = Map.groupBy(assistant ? voices[assistant] : [], (voice) => voice.group);
    field("voice").replaceChildren(new Option("As in Settings", ""), ...[...groups].map(([name, list]) => {
      const group = document.createElement("optgroup");
      group.label = name;
      group.append(...list.map((voice) => new Option(voice.label, voice.id)));
      return group;
    }));
    field("voice").value = chosen;
  }

  async function open(person) {
    voices ??= (await request("/settings").catch(() => ({ voices: { dhruv: [], jarvis: [] } }))).voices;
    editing = person;
    $("profile-title").textContent = person ? `${person.name}'s profile` : "New profile";
    for (const name of ["name", "assistant", "face", "swag", "personality", "briefing", "tracker_name"]) field(name).value = person?.[name] ?? "";
    field("google").checked = person?.google ?? false;
    showVoices(person?.assistant ? person[`${person.assistant}_voice`] : "");
    $("profile-remove").hidden = !person;
    $("profile-remove").textContent = "Remove";
    form.hidden = false;
    $("profile-add").hidden = true;
    field("name").focus();
  }

  function close() {
    editing = null;
    form.hidden = true;
    $("profile-add").hidden = false;
  }

  field("swag").append(...[...document.querySelector("select.swags").options].map((o) => new Option(o.text, o.value)));
  field("assistant").addEventListener("change", () => showVoices());
  $("profile-add").addEventListener("click", () => open(null));
  $("profile-cancel").addEventListener("click", close);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const body = { google: field("google").checked };
    for (const name of ["name", "assistant", "face", "swag", "personality", "briefing", "tracker_name"]) body[name] = field(name).value.trim();
    if (body.assistant) body[`${body.assistant}_voice`] = field("voice").value;
    try {
      await request(editing ? `/people/${editing.id}` : "/people", { method: editing ? "PATCH" : "POST", body });
      close();
      load();
    } catch (error) {
      onError(error.message);
    }
  });
  $("profile-remove").addEventListener("click", async ({ target }) => {
    if (target.textContent === "Remove") { // ask once, in place
      const { chats } = everyone.find((p) => p.id === editing.id) ?? editing;
      target.textContent = `Remove, with ${chats} own ${chats === 1 ? "chat" : "chats"} and all own reminders?`;
      setTimeout(() => { target.textContent = "Remove"; }, 6000);
      return;
    }
    try {
      await request(`/people/${editing.id}`, { method: "DELETE" });
      close();
      load();
    } catch (error) {
      onError(error.message);
    }
  });
  return { load };
}
