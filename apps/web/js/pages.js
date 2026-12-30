import { request } from "./api.js";

// The full-screen pages: Settings, Help and Stats. Each has its own address
// (#settings/voice, #help, #stats), so Back works.

const $ = (id) => document.getElementById(id);
const pages = [...document.querySelectorAll("dialog[data-page]")];

function node(tag, className = "", text = "") {
  const made = document.createElement(tag);
  if (className) made.className = className;
  made.textContent = text;
  return made;
}

// `onOpen(name, section)` runs whenever a page is shown.
export function startPages(onOpen) {
  function route() {
    const [name, section] = location.hash.slice(1).split("/");
    for (const page of pages) {
      if (page.dataset.page !== name) page.close();
      else if (!page.open) page.showModal();
    }
    if (pages.some((page) => page.open)) onOpen(name, section);
  }
  for (const page of pages) {
    page.querySelector(".close-page").addEventListener("click", () => page.close());
    page.addEventListener("close", () => {
      if (location.hash.slice(1).split("/")[0] === page.dataset.page) history.replaceState(null, "", location.pathname);
    });
  }

  const menu = $("menu");
  const button = $("open-menu");
  menu.addEventListener("toggle", ({ newState }) => {
    button.ariaExpanded = String(newState === "open");
    if (newState === "open") menu.querySelector("a").focus();
  });
  // It opens above the button, outside the panel, which would cut it off.
  menu.addEventListener("beforetoggle", () => {
    const { left, top, width } = button.getBoundingClientRect();
    Object.assign(menu.style, { left: `${left}px`, bottom: `${innerHeight - top + 6}px`, width: `${width}px` });
  });
  menu.addEventListener("click", ({ target }) => { if (target.closest("a")) menu.hidePopover(); });
  menu.addEventListener("keydown", (event) => {
    const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
    if (!step) return;
    event.preventDefault();
    const links = [...menu.querySelectorAll("a")];
    links.at((links.indexOf(document.activeElement) + step) % links.length).focus();
  });

  addEventListener("hashchange", route);
  if (location.hash) route();
}

// ---- stats -------------------------------------------------------------

const TOOLS = {
  web_search: "web search", calculator: "calculator", file_read: "documents", set_reminder: "set a reminder",
  think: "", instant: "instant, no AI used", tracker_list: "read the tracker", tracker_add_task: "added a task", tracker_add_note: "saved a note",
  tracker_add_habit: "added a habit", tracker_complete: "marked as done",
};
const SETTINGS = {
  assistant: "assistant", dhruv_voice: "Dhruv's voice", jarvis_voice: "Jarvis's voice", tts_speed: "speaking speed",
  instant_commands: "instant commands", voice_id: "Voice ID", voice_guests: "guest mode", tts_quality: "voice quality", stt_model: "speech recognition", swag: "seasonal look", face: "face",
  model_provider: "engine", tracker_url: "activity tracker", dhruv_access_token: "access token", allow_devices: "other devices", plugins: "plugins",
};
const list = (names, labels) =>
  (names ?? "").split(",").map((name) => labels[name] ?? name.replaceAll("_", " ")).filter(Boolean).join(", ");

function describe(entry) {
  const who = entry.assistant ?? "The assistant";
  const facts = [];
  if (entry.kind === "question" || entry.kind === "briefing") {
    facts.push(entry.spoken ? "spoken" : "typed", `${entry.seconds} s`);
    if (!entry.ok) facts.push(entry.detail);
    else if (entry.detail) facts.push(list(entry.detail, TOOLS));
  }
  const title = {
    question: entry.text ?? (entry.detail === "instant" ? "An instant command" : entry.ok ? "A question in a deleted chat" : `${who} couldn't answer`),
    briefing: entry.ok ? "Briefing" : "The briefing failed",
    reminder: `Reminder: ${entry.text ?? "deleted"}`,
    settings: `Changed ${list(entry.detail, SETTINGS)}`,
    google: entry.ok ? `Google ${entry.detail}` : `Google sign-in failed: ${entry.detail}`,
    started: "Server started",
  }[entry.kind] ?? entry.kind;
  if (entry.kind === "question" && entry.assistant) facts.unshift(entry.assistant);
  return { title, facts: facts.filter(Boolean).join(" \u00b7 ") };
}

const KINDS = { question: "asked", briefing: "asked", reminder: "reminder" };

export async function loadStats(openChat, scoped) {
  const { totals, entries } = await request(scoped("/activity"));
  const share = totals.questions ? `${Math.round((100 * totals.spoken) / totals.questions)}%` : "-";
  const figures = {
    "Questions today": totals.today, "Last 7 days": totals.week, "Asked by voice": share,
    "Typical answer time": totals.answer_seconds === null ? "-" : `${totals.answer_seconds} s`, Problems: totals.failed,
  };
  $("totals").replaceChildren(...Object.entries(figures).map(([label, value]) => {
    const tile = node("div");
    tile.append(node("dt", "", label), node("dd", "", String(value)));
    return tile;
  }));
  $("since").textContent = totals.since
    ? `Counted since ${new Date(totals.since).toLocaleDateString([], { dateStyle: "long" })}. Entries are kept for 90 days, only on this computer.`
    : "Nothing yet. Entries are kept for 90 days, only on this computer.";

  const wanted = $("activity-filter").value;
  const shown = entries.filter((e) => wanted === "all" || (wanted === "problems" ? !e.ok : (KINDS[e.kind] ?? "system") === wanted));
  const days = Map.groupBy(shown, (e) => new Date(e.at).toLocaleDateString([], { weekday: "long", month: "long", day: "numeric" }));
  $("activity").replaceChildren(...[...days].map(([day, rows]) => {
    const group = node("section");
    const items = node("ol", "log");
    for (const entry of rows) {
      const { title, facts } = describe(entry);
      const item = node("li", entry.ok ? "" : "failed");
      const text = node("div");
      if (entry.conversation_id) {
        const open = node("button", "log-open", title);
        open.type = "button";
        open.title = "Open this chat";
        open.addEventListener("click", () => openChat(entry.conversation_id));
        text.append(open);
      } else text.append(node("p", "", title));
      if (facts) text.append(node("p", "hint", facts));
      item.append(node("time", "", new Date(entry.at).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })), text);
      items.append(item);
    }
    group.append(node("h4", "", day), items);
    return group;
  }));
  if (!shown.length) $("activity").append(node("p", "hint", "Nothing to show here yet."));
}
