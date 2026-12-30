import { request } from "./api.js";

// Settings, "Voices": the people it knows, and learning a new one from three sentences.

const $ = (id) => document.getElementById(id);
const SENTENCES = {
  Dhruv: [
    "हे ध्रुव, आज मौसम कैसा रहेगा और मुझे छाता चाहिए क्या?",
    "मुझे कल सुबह आठ बजे घर वालों को फ़ोन करने की याद दिलाना।",
    "शाम को खाना बनाने से पहले बाज़ार से दूध और सब्ज़ी लानी है।",
  ],
  Jarvis: [
    "Hey Jarvis, what's the weather like today, and do I need an umbrella?",
    "Please remind me to call the family tomorrow morning at about eight.",
    "On my way home this evening I want to pick up some milk and fresh vegetables.",
  ],
};

export function startPeople({ voice, name, ready, rest, onError }) {
  const form = $("learn-form"), steps = $("learn-steps");
  let learning = null; // { who, part }

  async function load() {
    const people = await request("/voice/people").catch(() => []);
    const rows = people.map((person) => {
      const row = document.createElement("li"), label = document.createElement("strong"), remove = document.createElement("button");
      label.textContent = person.name;
      remove.type = "button";
      remove.className = "button quiet";
      remove.textContent = "Forget";
      remove.ariaLabel = `Forget ${person.name}'s voice`;
      remove.addEventListener("click", async () => {
        if (remove.textContent === "Forget") { // ask once, in place
          remove.textContent = "Forget this voice?";
          setTimeout(() => { remove.textContent = "Forget"; }, 4000);
          return;
        }
        await request(`/voice/people/${person.id}`, { method: "DELETE" }).catch((error) => onError(error.message));
        if (people.length === 1) location.reload(); // Voice ID was turned off with the last one
        load();
      });
      row.append(label, remove);
      return row;
    });
    if (!rows.length) {
      const none = document.createElement("li");
      none.className = "hint";
      none.textContent = "Nobody yet. Add a voice first, then turn Voice ID on.";
      rows.push(none);
    }
    $("people").replaceChildren(...rows);
    for (const id of ["voice-id", "voice-guests"]) $(id).disabled = !people.length;
  }

  function show(note = "") {
    form.hidden = learning !== null;
    steps.hidden = learning === null;
    $("learn-note").textContent = note;
    if (!learning) return;
    const sentences = SENTENCES[name()];
    $("learn-count").textContent = `${learning.who}, sentence ${learning.part + 1} of ${sentences.length}`;
    $("learn-sentence").textContent = sentences[learning.part];
  }

  async function record() {
    if (!ready() || voice.talking) return;
    $("learn-record").disabled = true;
    show("Listening. Read the sentence aloud.");
    try {
      await voice.learn(learning.who);
    } catch (error) {
      stop(error.message);
    }
  }

  function stop(note = "") {
    learning = null;
    $("learn-record").disabled = false;
    show(note);
    rest();
  }

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    if (!ready()) return onError("My voice isn't ready yet. Try again in a moment.");
    learning = { who: $("learn-name").value.trim(), part: 0 };
    show("Press Record, then read the sentence in your usual voice, from where you normally talk to me.");
    $("learn-record").focus();
  });
  $("learn-record").addEventListener("click", record);
  $("learn-cancel").addEventListener("click", () => { voice.cancel(); stop(); });
  voice.addEventListener("transcribing", () => learning && show(learning.part ? "One moment" : "One moment. The first time, I download the voice model."));
  voice.addEventListener("learnt_part", ({ detail }) => {
    if (!learning) return;
    learning.part = Number(detail);
    $("learn-record").disabled = false;
    show("Good. Now the next one.");
    $("learn-record").focus();
    rest();
  });
  voice.addEventListener("learnt", ({ detail }) => {
    $("learn-name").value = "";
    stop(`I know ${detail}'s voice now.`);
    load();
  });
  voice.addEventListener("not_learnt", ({ detail }) => stop(detail));
  voice.addEventListener("lost", () => learning && stop("The connection was lost. Please start again."));
  addEventListener("hashchange", () => { if (learning && !location.hash.startsWith("#settings/people")) { voice.cancel(); stop(); } });
  return { load };
}
