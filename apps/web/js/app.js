import { marked } from "../vendor/marked.esm.js";
import DOMPurify from "../vendor/purify.es.js";
import { request } from "./api.js";
import { Face } from "./faces.js";
import { loadStats, startPages } from "./pages.js";
import { startPeople } from "./people.js";
import { startProfiles } from "./profiles.js";
import { showSection, startSettings } from "./settings.js";
import { SWAGS, swagToday } from "./swag.js";
import { asksSomething, asksToStop, Voice } from "./voice.js";

const $ = (id) => document.getElementById(id);
const TOOL_NAMES = {
  web_search: "searched the web", calculator: "used the calculator", file_read: "read your documents",
  set_reminder: "set a reminder",
  tracker_list: "checked your tracker", tracker_add_task: "added a task", tracker_add_note: "saved a note",
  tracker_add_habit: "added a habit", tracker_complete: "marked it as done",
};

const voice = new Voice();
const face = new Face($("face"), () => voice.level());
const preview = new Face($("face-preview"), () => voice.level()); // on the Settings screen
let swag = "none"; // the setting
let me = { name: "Dhruv", sample: "", reminder: "" }; // the chosen assistant
let chat = { id: null, messages: [] };
let everyone = []; // the profiles
let person = null; // whose chats and settings are shown; null stands for "Shared"
let values = null; // the Settings screen
let busy = false;
let stopped = false; // told to stop while a reply was on its way
let online = null;
let voiceStatus = "loading";
let wakeRetry = null;
let heardTimer = null;

const setting = {
  get: (key, fallback) => localStorage.getItem(`dhruv.${key}`) ?? fallback,
  set: (key, value) => localStorage.setItem(`dhruv.${key}`, value),
};

function element(tag, className = "", text = "") {
  const node = document.createElement(tag);
  if (className) node.className = className;
  node.textContent = text;
  return node;
}

function iconButton(icon, label, onClick) {
  const button = element("button", "icon");
  button.type = "button";
  button.ariaLabel = button.title = label;
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
  use.setAttribute("href", `#i-${icon}`);
  svg.append(use);
  button.append(svg);
  button.addEventListener("click", onClick);
  return button;
}

function toast(text, kind = "", seconds = 8) {
  const node = element("div", `toast ${kind}`);
  node.append(element("span", "", text), iconButton("close", "Dismiss", () => node.remove()));
  // An open dialog covers everything outside it.
  (document.querySelector("dialog[open]") ?? document.body).append($("toasts"));
  $("toasts").append(node);
  if (seconds) setTimeout(() => node.remove(), seconds * 1000);
}

// ---- state -------------------------------------------------------------

function show(state, text) {
  face.state = preview.state = online === false ? "offline" : state;
  if (state !== "idle") lastActive = Date.now();
  if (state !== "idle") $("heard").textContent = "";
  $("state").textContent = online === false ? "The server is offline. Reconnecting" : text;
  const stoppable = voice.talking || voice.speaking;
  $("mic").classList.toggle("active", stoppable);
  $("mic").ariaLabel = $("mic").title = voice.speaking ? "Stop speaking" : voice.talking ? "Finish talking" : "Talk";
  $("mic").querySelector("use").setAttribute("href", stoppable ? "#i-stop" : "#i-mic");
}

// ---- mood --------------------------------------------------------------

const SLEEPY_AFTER = 5 * 60_000;
let lastActive = Date.now();
let moodEnds = 0;

function feel(mood, seconds = 15) {
  face.mood = preview.mood = mood;
  moodEnds = Date.now() + seconds * 1000;
  lastActive = Date.now();
}

function settleMood() {
  if (online === false) face.mood = "sad";
  else if (face.state !== "idle" || Date.now() < moodEnds) return;
  else face.mood = Date.now() - lastActive > SLEEPY_AFTER ? "sleepy" : "neutral";
}

// A first reaction to what you said, until the reply brings its own mood.
const REACTIONS = [
  ["caring", /\b(sad|tired|sick|ill|hurt|lonely|cry(ing)?|stress(ed)?|anxious|upset|depressed|passed away|died|bad day|miss (him|her|them|you))\b/i],
  ["laughing", /\b(ha(ha)+|lol|joke|funny|laugh)\b|\u{1F602}|\u{1F923}/iu],
  ["worried", /\b(broken|problem|wrong|fail(ed|s)?|error|urgent|emergency|angry|hate|terrible|awful)\b/i],
  ["excited", /\b(yay|woo+|awesome|amazing|great news|guess what|i (won|passed|got (it|the job))|birthday|congrat\w*)\b/i],
  ["happy", /\b(thanks?|thank you|love|good (job|morning|evening)|well done|nice|hello|hi)\b/i],
  ["surprised", /\b(wow|omg|whoa|no way|really\?)/i],
];
const reactTo = (text) => REACTIONS.find(([, words]) => words.test(text))?.[0] ?? "neutral";

const ASSISTANTS = {
  dhruv: { name: "Dhruv", language: "Hindi", sample: "नमस्ते, मैं ध्रुव हूँ। मेरी आवाज़ ऐसी है।", reminder: "आपका reminder:", timer: "समय पूरा हुआ:", other: (name) => `${name}, आपका एक reminder है।` },
  jarvis: { name: "Jarvis", language: "English", sample: "Hello, I'm Jarvis. This is how I sound.", reminder: "Here's your reminder:", timer: "Time's up:", other: (name) => `${name}, you have a reminder.` },
};

// Called with all settings at the start and after each change.
function applySettings(saved, changes) {
  values = saved;
  dress();
  if ("face" in changes || "swag" in changes) feel("happy", 3);
  if ("dhruv_voice" in changes || "jarvis_voice" in changes || "tts_speed" in changes) playSample();
  if (["assistant", "tts_quality", "stt_model"].some((name) => name in changes)) {
    voiceStatus = "loading"; // the server loads other models
    voice.stopSpeaking();
  }
  if ("weather_city" in changes || "weather_unit" in changes) loadWeather();
  loadEvents();
  loadStatus();
}

// Everything that differs between people, from the profile or else from the Settings screen.
function dress() {
  const own = (name) => person?.[name] || values[name];
  swag = own("swag");
  face.style = own("face");
  preview.style = values.face;
  face.swag = swagToday(swag);
  preview.swag = swagToday(values.swag);
  $("swag").hidden = own("face") !== "smiley";
  $("swag").querySelector("select").value = swag;
  for (const button of document.querySelectorAll("[data-face]")) {
    const chosen = button.closest("#settings") ? values.face : own("face");
    button.ariaPressed = String(button.dataset.face === chosen);
  }
  me = ASSISTANTS[own("assistant")];
  showOverrides();
  document.title = me.name;
  for (const node of document.querySelectorAll("[data-name]")) node.textContent = me.name;
  tick();
}

// Profiles with their own assistant don't follow the one chosen in Settings. Say so, as that is easy to forget.
function showOverrides() {
  const others = everyone.filter((p) => p.assistant && p.assistant !== values.assistant);
  const note = $("assistant-overrides");
  note.hidden = !others.length;
  if (!others.length) return;
  const list = others.map((p) => `${p.name} (${ASSISTANTS[p.assistant].name})`).join(", ");
  note.textContent = `Not for everyone: ${list} ${others.length === 1 ? "has" : "have"} their own assistant in Profiles, `
    + `which wins over this. "Hey ${ASSISTANTS[values.assistant].name}" still wakes it, but replies come from theirs. `
    + "To follow this setting, choose \u201cNot chosen yet, as in Settings\u201d in their profile.";
}

// ---- people ------------------------------------------------------------

const scoped = (path) => (person ? `${path}${path.includes("?") ? "&" : "?"}person=${person.id}` : path);

function peopleChanged(all) {
  const wanted = everyone.length || person ? person?.id : setting.get("person", "");
  everyone = all;
  $("who").hidden = !all.length;
  $("who-is-it").replaceChildren(new Option("Shared", ""), ...all.map((p) => new Option(p.name, p.id)));
  const now = all.find((p) => p.id === wanted) ?? null;
  if (now?.id !== person?.id) return become(now);
  person = now; // with its latest settings
  $("who-is-it").value = person?.id ?? "";
  if (values) dress();
  loadStatus(); // a new language starts loading its voice at once; say so
  rest();
}

// Show somebody's own face, chats and reminders. Starts with a new chat, so that nothing gets into the wrong one.
async function become(next, latest = true) {
  person = next;
  $("who-is-it").value = person?.id ?? "";
  voice.setPerson(person?.id ?? null);
  if (values) dress();
  chat = { id: null, messages: [] };
  renderChat();
  loadReminders();
  loadEvents();
  rest();
  if (latest) await openLatest();
}

async function openLatest() {
  const target = chat;
  const [last] = await request(scoped("/conversations?limit=1")).catch(() => []);
  if (last && chat === target && !chat.messages.length && !busy) await openChat(last.id);
}

// How long an unrecognised sentence still counts as the person recognised just before.
const STAY_WITH = 30_000;
let recognisedAt = 0;

// Whoever spoke stays for a while, then the page goes back to the person chosen on this device.
const LEAVE_AFTER = 3 * 60_000;
function goBack() {
  const chosen = setting.get("person", "");
  if ((person?.id ?? "") === chosen || busy || voice.talking || voice.speaking || input.value) return;
  if (!document.querySelector("dialog[open]") && Date.now() - lastActive > LEAVE_AFTER) become(everyone.find((p) => p.id === chosen) ?? null);
}

function savePersonal(changes) {
  if (!person) return false;
  request(`/people/${person.id}`, { method: "PATCH", body: changes })
    .then(() => { feel("happy", 3); return profiles.load(); })
    .catch((error) => toast(error.message));
  return true;
}

async function playSample() {
  if (busy || voice.talking) return;
  try {
    await voice.speak(ASSISTANTS[values.assistant].sample, null);
  } catch (error) {
    toast(error.message);
  }
}

function rest() {
  if (busy || voice.talking || voice.speaking) return;
  // Another language needs its own speech models, which take a few seconds to load.
  if (voiceStatus === "loading") show("idle", `Loading ${me.name}'s ${me.language} voice, a few seconds. You can type meanwhile`);
  else show("idle", $("wake").checked ? `Say \u201cHey ${me.name}\u201d` : "Ready when you are");
}

function refreshControls() {
  $("send").disabled = busy || !$("message").value.trim();
  $("briefing").disabled = busy;
  $("mic").disabled = voiceStatus !== "ready" || (busy && !voice.speaking);
  $("wake").disabled = voiceStatus !== "ready";
  $("export").disabled = !chat.messages.length;
  $("sample").disabled = voiceStatus !== "ready";
  for (const copy of document.querySelectorAll("[data-mirror]")) {
    copy.checked = $(copy.dataset.mirror).checked;
    copy.disabled = $(copy.dataset.mirror).disabled;
  }
}

// ---- conversation ------------------------------------------------------

// Images are dropped so a reply can't call out to another server.
DOMPurify.addHook("afterSanitizeAttributes", (node) => {
  if (node.tagName === "A") {
    node.target = "_blank";
    node.rel = "noopener noreferrer";
  }
});
const toHtml = (markdown) =>
  DOMPurify.sanitize(marked.parse(markdown), {
    RETURN_DOM_FRAGMENT: true, FORBID_TAGS: ["img", "style", "form", "input", "video", "audio"], FORBID_ATTR: ["style"],
  });

function renderMessage({ role, content, tools = [] }) {
  $("messages").querySelector(".empty")?.remove();
  const node = element("article", `message ${role}`);
  if (role === "assistant") {
    const body = element("div", "body");
    body.append(toHtml(content));
    node.append(body);
    const used = [...new Set(tools.map((tool) => TOOL_NAMES[tool]).filter(Boolean))];
    if (used.length) node.append(element("p", "used", `${me.name} ${used.join(" and ")}`));
  } else {
    node.textContent = content;
  }
  $("messages").append(node);
  $("messages").scrollTop = $("messages").scrollHeight;
}

// Keep the newest message in view when the panels around it change size.
new ResizeObserver(() => { $("messages").scrollTop = $("messages").scrollHeight; }).observe($("messages"));

function renderChat() {
  $("messages").replaceChildren();
  if (chat.messages.length) chat.messages.forEach(renderMessage);
  else $("messages").append(element("p", "empty", "Ask a question, set a reminder, or say good morning for your briefing."));
  refreshControls();
}

async function ask(text, spoken = false) {
  text = text.trim();
  if (!text || busy) return;
  voice.stopSpeaking();
  busy = true;
  stopped = false;
  const target = chat;
  const add = (message) => {
    target.messages.push(message);
    if (target === chat) renderMessage(message);
  };
  add({ role: "user", content: text });
  refreshControls();
  feel(reactTo(text));
  show("thinking", "Thinking");
  let reply = null;
  try {
    const answer = await request("/chat", {
      method: "POST", body: { text, conversation_id: target.id, person: person?.id ?? null, spoken },
    });
    target.id = answer.conversation_id;
    reply = answer.reply;
    feel(answer.mood);
    add({ role: "assistant", content: reply, tools: answer.tools_used });
    if (answer.volume) changeVolume(answer.volume);
    if (answer.tools_used.some((tool) => tool === "set_reminder" || tool === "timer")) loadReminders();
  } catch (error) {
    feel("worried");
    if (target === chat) renderMessage({ role: "error", content: error.message });
  }
  busy = false;
  refreshControls();
  const finished = reply && !stopped && (await say(reply));
  moodEnds = Math.max(moodEnds, Date.now() + 6000); // hold the expression a moment after speaking
  if (finished && spoken && asksSomething(reply)) await hearAnswer();
  rest();
}

// Asked something in a spoken conversation, so listen without "Hey Jarvis". Goes back to waiting if nobody answers.
async function hearAnswer() {
  await new Promise((done) => setTimeout(done, 300)); // let the speakers fall silent
  if (busy || voice.talking || voice.speaking) return;
  await listen(true);
}

// How loud it speaks on this device, in percent. Kept apart from "Speak replies", which turns speech off.
let unmuted = 100;
function setVolume(percent) {
  if (percent) unmuted = percent;
  setting.set("volume", percent);
  $("volume").value = percent;
  $("volume-text").textContent = percent ? `${percent}%` : "Muted";
  voice.volume = (percent / 100) ** 2; // ears hear loudness that way
}
function changeVolume(how) {
  const now = Number($("volume").value);
  const step = { up: Math.min(100, (now || unmuted) + 20), down: Math.max(10, now - 20), mute: 0, unmute: unmuted }[how];
  setVolume(step ?? Number(how));
}

async function say(text) {
  if (!$("speak").checked || voiceStatus !== "ready") return false;
  try {
    return await voice.speak(text);
  } catch (error) {
    toast(`I couldn't say that aloud. ${error.message}`);
    return false;
  }
}

function newChat() {
  voice.stopSpeaking();
  chat = { id: null, messages: [] };
  renderChat();
  $("message").focus();
}

async function openChat(id) {
  try {
    const { messages } = await request(scoped(`/conversations/${encodeURIComponent(id)}`));
    if (busy) return false;
    voice.stopSpeaking();
    chat = { id, messages: messages.map(({ role, content }) => ({ role, content })) };
    renderChat();
    $("chats").close();
    return true;
  } catch (error) {
    toast(error.message);
    return false;
  }
}

function exportChat() {
  const text = chat.messages.map((m) => `**${m.role === "user" ? "You" : me.name}:** ${m.content}`).join("\n\n");
  const link = element("a");
  link.href = URL.createObjectURL(new Blob([text], { type: "text/markdown" }));
  link.download = `${me.name.toLowerCase()}-chat-${new Date().toLocaleDateString("en-CA")}.md`;
  link.click();
  URL.revokeObjectURL(link.href);
}

// ---- past chats --------------------------------------------------------

const when = (iso) => new Date(iso).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
let searchCount = 0;

async function loadChats() {
  const query = $("chat-search").value.trim();
  const turn = ++searchCount;
  try {
    const chats = await request(scoped("/conversations?limit=300"));
    let items = chats.map((c) => ({ id: c.id, title: c.title || "Untitled", detail: when(c.updated_at), personal: c.project !== "default" }));
    if (query) {
      const hits = await request(scoped(`/search?limit=50&q=${encodeURIComponent(query)}`));
      const excerpt = new Map(hits.map((hit) => [hit.conversation_id, hit.text]));
      items = items
        .filter((c) => excerpt.has(c.id) || c.title.toLowerCase().includes(query.toLowerCase()))
        .map((c) => ({ ...c, detail: excerpt.get(c.id) ?? c.detail }));
    }
    if (turn === searchCount) renderChats(items, query ? "Nothing matches that." : "No chats yet.");
  } catch (error) {
    toast(error.message);
  }
}

function renderChats(items, emptyText) {
  const rows = items.map(({ id, title, detail, personal }) => {
    const row = element("li");
    const open = element("button", "open");
    const small = element("small");
    small.append(element("span", "", detail));
    open.append(element("span", "", title), small);
    open.addEventListener("click", () => openChat(id));
    const remove = iconButton("trash", `Delete ${title}`, () => {
      const confirm = element("button", "icon confirm", "Delete?");
      confirm.addEventListener("click", () => deleteChat(id));
      confirm.addEventListener("blur", () => confirm.replaceWith(remove));
      remove.replaceWith(confirm);
      confirm.focus();
    });
    row.append(open);
    if (person && !personal) small.prepend(element("span", "", "Shared with everyone"));
    if (personal) row.append(iconButton("people", `Share ${title} with everyone`, async () => {
      await request(scoped(`/conversations/${encodeURIComponent(id)}/share`), { method: "POST" }).catch((error) => toast(error.message));
      loadChats();
    }));
    row.append(remove);
    return row;
  });
  $("chat-list").replaceChildren(...(rows.length ? rows : [element("li", "muted", emptyText)]));
}

async function deleteChat(id) {
  try {
    await request(scoped(`/conversations/${encodeURIComponent(id)}`), { method: "DELETE" });
    if (chat.id === id) newChat();
  } catch (error) {
    toast(error.message);
  }
  loadChats();
}

// ---- agenda ------------------------------------------------------------

function agendaRow(title, detail, late = false) {
  const row = element("li", late ? "late" : "");
  const text = element("div");
  text.append(element("strong", "", title), element("small", "", detail));
  row.append(text);
  return row;
}

async function loadEvents() {
  let rows;
  try {
    const events = (await request(scoped("/events"))).filter((event) => event.day === "today");
    rows = events.map((e) => agendaRow(e.title, [e.time, e.place].filter(Boolean).join(", ")));
    if (!rows.length) rows = [element("li", "note", "Nothing else on your calendar today.")];
  } catch (error) {
    rows = [element("li", "note", error.message)];
  }
  $("events").replaceChildren(...rows);
}

const TIMER = "Timer: "; // as in dhruv/instant.py
const isTimer = (r) => r.text.startsWith(TIMER);
let nextReminder = null;
function timeLeft(iso) {
  const left = Math.max(0, Math.ceil((new Date(iso) - Date.now()) / 1000));
  const two = (n) => String(n).padStart(2, "0");
  return `${left >= 3600 ? `${Math.floor(left / 3600)}:${two(Math.floor(left / 60) % 60)}` : Math.floor(left / 60)}:${two(left % 60)} left`;
}

async function loadReminders() {
  let reminders;
  try {
    reminders = await request(scoped("/reminders"));
  } catch {
    return; // the connection indicator already shows this
  }
  const now = Date.now();
  // Look again the moment the next one is due, as this otherwise runs every 15 seconds.
  const next = Math.min(...reminders.filter((r) => !r.announced).map((r) => new Date(r.due_at) - now).filter((ms) => ms > 0));
  clearTimeout(nextReminder);
  if (next < 15_000) nextReminder = setTimeout(loadReminders, next + 50);
  const rows = reminders.filter((r) => !(isTimer(r) && r.announced) && !r.waiting_for).map((r) => {
    const row = agendaRow(r.text, isTimer(r) ? timeLeft(r.due_at) : when(r.due_at), new Date(r.due_at) <= now);
    if (isTimer(r)) row.querySelector("small").dataset.ends = r.due_at;
    if (r.personal) row.append(iconButton("people", `Share ${r.text} with everyone`, async () => {
      await request(`/reminders/${r.id}/share`, { method: "POST" }).catch((error) => toast(error.message));
      loadReminders();
    }));
    row.append(iconButton("close", `Remove ${r.text}`, async () => {
      await request(`/reminders/${r.id}`, { method: "DELETE" }).catch((error) => toast(error.message));
      loadReminders();
    }));
    return row;
  });
  $("reminders").replaceChildren(...(rows.length ? rows : [element("li", "note", "No reminders. Try \u201cremind me to call Ann at 5\u201d.")]));

  for (const r of reminders.filter((r) => !r.announced && new Date(r.due_at) <= now)) {
    if (busy || voice.talking || voice.speaking) return; // wait for a quiet moment
    if (await request(`/reminders/${r.id}/claim`, { method: "POST" }).catch(() => false)) {
      if (r.waiting_for) { // somebody else's: only say that there is one
        toast(`${r.waiting_for} has a reminder. Choose ${r.waiting_for} under \u201cWho's here\u201d to read it.`, "reminder", 0);
        await say(me.other(r.waiting_for));
        rest();
        continue;
      }
      toast(isTimer(r) ? `Time's up: ${r.text.slice(TIMER.length)}` : `Reminder: ${r.text}`, "reminder", 0);
      await say(isTimer(r) ? `${me.timer} ${r.text.slice(TIMER.length)}` : `${me.reminder} ${r.text}`);
      if (isTimer(r)) loadReminders();
      rest();
    }
  }
}

// ---- header and status -------------------------------------------------

function tick() {
  for (const node of document.querySelectorAll("[data-ends]")) node.textContent = timeLeft(node.dataset.ends);
  const now = new Date();
  $("clock").textContent = now.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  $("date").textContent = now.toLocaleDateString([], { weekday: "long", day: "numeric", month: "long" });
  const hour = now.getHours();
  const greeting =
    hour < 5 || hour >= 22 ? "Good night" : hour < 12 ? "Good morning" : hour < 17 ? "Good afternoon" : "Good evening";
  $("greeting").textContent = person ? `${greeting}, ${person.name}` : greeting;
}

function setMeter(id, percent, text) {
  $(id).value = percent;
  $(id).textContent = text;
  $(`${id}-text`).textContent = text;
}

async function loadStatus() {
  const wasOnline = online;
  let status;
  try {
    status = await request("/status");
    online = true;
  } catch {
    online = false;
  }
  $("connection").textContent = online ? "Online" : "Offline";
  $("connection").className = `connection ${online ? "online" : "offline"}`;
  if (online) {
    const gb = (bytes) => bytes / 1024 ** 3;
    const share = (used, total) => `${gb(used).toFixed(0)} of ${gb(total).toFixed(0)} GB`;
    setMeter("cpu", status.cpu_percent, `${Math.round(status.cpu_percent)}%`);
    setMeter("memory", (100 * status.memory_used) / status.memory_total, share(status.memory_used, status.memory_total));
    setMeter("disk", (100 * status.disk_used) / status.disk_total, share(status.disk_used, status.disk_total));
    $("temperature-row").hidden = status.temperature === null;
    $("temperature").textContent = `${Math.round(status.temperature)} \u00b0C`;
    $("battery-row").hidden = status.battery_percent === null;
    $("battery").textContent = `${Math.round(status.battery_percent)}%`;
    const hours = Math.floor(status.uptime_seconds / 3600);
    $("uptime").textContent = hours < 48 ? `${hours} h` : `${Math.floor(hours / 24)} days`;
    $("engine").textContent = { openjarvis: "OpenJarvis" }[status.provider] ?? status.provider ?? "Not set up";
    $("model").textContent = status.model ?? "-";
    $("voice-status").textContent = { loading: "Loading", ready: "Ready", unavailable: "Unavailable" }[status.voice];
    $("voice-status").title = status.voice_error ?? "";
    if (status.voice !== voiceStatus) {
      if (status.voice === "ready" && voiceStatus === "loading" && wasOnline) toast(`${me.name} is ready to listen and speak in ${me.language}.`);
      voiceStatus = status.voice;
      if (voiceStatus === "unavailable") toast(`Voice is unavailable. ${status.voice_error}`);
      if (voiceStatus === "ready" && setting.get("wake") === "true") enableWake(true);
    }
    if (wasOnline === null && status.provider_error) toast(status.provider_error, "", 0);
    if (wasOnline === false) { loadEvents(); loadReminders(); loadWeather(); }
  }
  refreshControls();
  if (online !== wasOnline || face.state === "idle") rest();
}

async function loadWeather() {
  const weather = await request("/weather").catch(() => null);
  $("weather").hidden = !weather;
  if (weather) $("weather").textContent = [`${weather.temperature} \u00b0${weather.unit}`, weather.condition, `in ${weather.city}`].filter(Boolean).join(" ");
}

// ---- voice -------------------------------------------------------------

async function enableWake(enabled) {
  clearTimeout(wakeRetry);
  $("wake").checked = enabled;
  try {
    await voice.setWake(enabled);
  } catch (error) {
    $("wake").checked = false;
    toast(error.message);
  }
  refreshControls();
  rest();
}

// "Stop": say and hear nothing more until the name is said again.
function endConversation() {
  stopped = true;
  voice.stopSpeaking();
  if (busy) show("thinking", "I'll only write the answer");
  rest();
}

async function toggleTalk() {
  if (voice.speaking) return voice.stopSpeaking();
  if (voice.talking) return voice.finish();
  await listen();
}

async function listen(check = false) {
  show("listening", "Opening the microphone");
  try {
    await voice.talk(check);
  } catch (error) {
    toast(error.message);
  }
  rest();
}

voice.addEventListener("wake", ({ detail: name }) => { feel("happy"); show("listening", name ? `Yes, ${name}?` : "Yes?"); });
voice.addEventListener("stranger", () => { if (!busy && !voice.speaking) hint("That voice isn't one I know"); });
voice.addEventListener("learnt", () => profiles.load()); // a new voice comes with a profile
voice.addEventListener("listening", () => show("listening", "Listening"));
voice.addEventListener("transcribing", () => show("thinking", "One moment"));
voice.addEventListener("transcript", async ({ detail: { text, person: id } }) => {
  if (asksToStop(text)) return endConversation();
  if (busy) return rest();
  if (id && !everyone.some((p) => p.id === id)) await profiles.load(); // added since, perhaps on another device
  // With Voice ID, the voice decides whose question it is. An unknown one only gets what is shared,
  // except right after a known voice: short sentences are often not recognised, and the conversation
  // shouldn't jump to Shared and back. A different known voice still switches at once.
  let speaker = id === null ? person : everyone.find((p) => p.id === id) ?? null;
  if (id === "" && person && Date.now() - recognisedAt < STAY_WITH) speaker = person;
  else if (id) recognisedAt = Date.now();
  if (speaker?.id !== person?.id) become(speaker, false);
  ask(text, true);
});
voice.addEventListener("heard", ({ detail }) => {
  if ((busy || voice.speaking) && asksToStop(detail)) endConversation();
  if (busy || voice.speaking) return;
  hint(`Heard \u201c${detail.length > 60 ? `${detail.slice(0, 60)}\u2026` : detail}\u201d`);
});
voice.addEventListener("silent", ({ detail }) => toast(`No sound is coming from \u201c${detail}\u201d. Choose another microphone with the icon left of the address.`, "", 20));
voice.addEventListener("idle", rest);
voice.addEventListener("problem", ({ detail }) => toast(detail));
voice.addEventListener("speaking", () => { refreshControls(); show("speaking", "Speaking"); });
voice.addEventListener("spoken", () => { refreshControls(); rest(); });
voice.addEventListener("lost", ({ detail: wasWake }) => {
  rest();
  if (wasWake) wakeRetry = setTimeout(() => enableWake(true), 5000);
});

function hint(text) {
  $("heard").textContent = text;
  clearTimeout(heardTimer);
  heardTimer = setTimeout(() => { $("heard").textContent = ""; }, 6000);
}

// ---- wiring ------------------------------------------------------------

const input = $("message");
const fit = () => {
  input.style.height = "auto";
  input.style.height = `${input.scrollHeight}px`;
  refreshControls();
};
input.addEventListener("input", fit);
input.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    $("composer").requestSubmit();
  }
});
$("composer").addEventListener("submit", (event) => {
  event.preventDefault();
  if (busy || !input.value.trim()) return;
  const text = input.value;
  input.value = "";
  fit();
  ask(text);
});
document.addEventListener("keydown", (event) => {
  lastActive = Date.now();
  if (event.key !== "Escape" || document.querySelector("dialog[open]")) return;
  if (voice.talking) voice.cancel();
  voice.stopSpeaking();
});

for (const copy of document.querySelectorAll("[data-mirror]")) {
  copy.addEventListener("change", () => $(copy.dataset.mirror).click());
}
$("sample").addEventListener("click", playSample);
$("mic").addEventListener("click", toggleTalk);
$("briefing").addEventListener("click", () => ask("Brief me"));
$("new-chat").addEventListener("click", newChat);
$("export").addEventListener("click", exportChat);
$("open-chats").addEventListener("click", () => { $("chats").showModal(); loadChats(); });
$("close-chats").addEventListener("click", () => $("chats").close());
$("chats").addEventListener("click", (event) => event.target === $("chats") && $("chats").close());
let searchTimer;
$("chat-search").addEventListener("input", () => { clearTimeout(searchTimer); searchTimer = setTimeout(loadChats, 200); });
$("wake").addEventListener("change", () => { setting.set("wake", $("wake").checked); enableWake($("wake").checked); });
$("speak").checked = setting.get("speak", "true") === "true";
setVolume(Number(setting.get("volume", "100")));
$("volume").addEventListener("input", () => setVolume(Number($("volume").value)));
$("volume").addEventListener("change", playSample);
$("speak").addEventListener("change", () => {
  setting.set("speak", $("speak").checked);
  if (!$("speak").checked) voice.stopSpeaking();
});

const showReminderForm = (visible) => {
  $("reminder-form").hidden = !visible;
  $("add-reminder").ariaExpanded = visible;
  if (visible) $("reminder-text").focus();
};
$("add-reminder").addEventListener("click", () => showReminderForm($("reminder-form").hidden));
$("reminder-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  try {
    await request("/reminders", {
      method: "POST",
      body: { person: person?.id ?? null, text: $("reminder-text").value, due_at: new Date($("reminder-due").value).toISOString() },
    });
    event.target.reset();
    showReminderForm(false);
    loadReminders();
  } catch (error) {
    toast(error.message);
  }
});

function every(seconds, task) {
  task();
  setInterval(task, seconds * 1000);
}
for (const select of document.querySelectorAll(".swags")) select.append(...SWAGS.map(([id, label]) => new Option(label, id)));
const people = startPeople({ voice, name: () => me.name, ready: () => voiceStatus === "ready" && !busy, rest, onError: toast });
const profiles = startProfiles({ onChange: peopleChanged, onError: toast });
$("who-is-it").addEventListener("change", ({ target }) => {
  if (busy) { target.value = person?.id ?? ""; return; }
  setting.set("person", target.value);
  voice.stopSpeaking();
  become(everyone.find((p) => p.id === target.value) ?? null);
});
startSettings({ onChange: applySettings, onError: toast, onPersonal: savePersonal, onRender: () => dress() })
  .catch((error) => toast(error.message))
  .then(() => startPages((page, section) => {
    refreshControls();
    if (page === "settings") showSection(section);
    if (page === "stats") showStats();
    if (page === "settings") {
      people.load();
      profiles.load();
    }
  }));

function showStats() {
  const open = async (id) => { if (await openChat(id)) location.hash = ""; };
  return loadStats(open, scoped).catch((error) => toast(error.message));
}
$("activity-filter").addEventListener("change", showStats);
$("clear-activity").addEventListener("click", async ({ target }) => {
  if (target.textContent === "Clear") { // ask once, in place
    target.textContent = "Clear the whole log?";
    setTimeout(() => { target.textContent = "Clear"; }, 4000);
    return;
  }
  target.textContent = "Clear";
  await request("/activity", { method: "DELETE" }).catch((error) => toast(error.message));
  showStats();
});
renderChat();
every(1, tick);
every(1, settleMood);
every(60, () => { face.swag = preview.swag = swagToday(swag); });
every(4, loadStatus);
every(15, loadReminders);
every(300, loadEvents);
every(10, goBack);
every(900, loadWeather);
profiles.load().then(() => person || openLatest());
