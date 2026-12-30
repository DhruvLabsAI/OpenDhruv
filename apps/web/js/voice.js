import { request } from "./api.js";

// Whole sentences, joined up to about 160 characters. Code blocks and tables stay in one piece.
export function splitForSpeech(text) {
  const pieces = [];
  for (const block of text.trim().split(/(```[\s\S]*?(?:```|$))|\n{2,}/).filter((part) => part?.trim())) {
    if (block.startsWith("```") || block.includes("|")) {
      pieces.push(block);
      continue;
    }
    let piece = "";
    for (const sentence of block.split(/(?<=[.!?:\u0964])\s+(?=[A-Z"'*\u0900-\u097f])|\n/)) {
      if (piece && piece.length + sentence.length > 160) {
        pieces.push(piece);
        piece = "";
      }
      piece += (piece && "\n") + sentence;
    }
    if (piece) pieces.push(piece);
  }
  return pieces;
}

// Whether a reply ends by asking something, perhaps followed by the choices.
export function asksSomething(text) {
  const plain = text.replace(/```[\s\S]*?(```|$)|https?:\/\/\S+|"[^"\n]*"|\u201c[^\u201d\n]*\u201d/g, "");
  return plain.trim().slice(-200).includes("?");
}

const STOP = new RegExp([
  "^(?:(?:ok|okay|no|yes|yeah|well|so|alright|all right|please|thanks|thank you|hey|jarvis|dhruv|now|just|i think) )*",
  "(?:(?:you|we) (?:can|could|should) |can (?:you|we) |lets |let us )?(?:please |just |now )*",
  "(?:stop(?: stop)*(?: it| this| here| there| listening| talking| speaking| the conversation)?",
  "|(?:thats|that is|that will be) (?:all|enough|it)|we are done|were done|never ?mind|good ?bye|bye(?: bye)?|ruko|bas karo)",
  "(?: (?:now|please|thanks|thank you|for now|for today|ok|okay|jarvis|dhruv))*$",
  "|^(?:(?:ठीक है|ओके|अच्छा|अब|नहीं|हाँ|ध्रुव|हम|प्लीज|please) )*",
  "(?:बस|बस करो|बस कीजिए|रुको|रुकिए|रुक जाओ|रुक जाइए|रुक सकते हैं|बंद करो|बंद कीजिए|चुप|चुप हो जाओ|स्टॉप|stop)",
  "(?: (?:अब|अभी|करो|नाउ|now|ध्रुव|धन्यवाद|प्लीज))*$",
].join(""));

// Whether the whole phrase asks to end the conversation: "stop", "we can stop now", "बस करो". Not "stop the 5 pm reminder".
export function asksToStop(text) {
  const words = text.normalize("NFC").toLowerCase().replace(/['\u2019]/g, "").replace(/[^\p{L}\p{M}\p{N}]+/gu, " ").trim();
  return STOP.test(words);
}

// Microphone and speech. The microphone is only open while the wake word is on
// or you are talking, so the browser's recording indicator tells the truth.
export class Voice extends EventTarget {
  #socket = null;
  #stream = null;
  #context = null;
  #meter = null;
  #opening = null;
  #wake = false;
  #talking = false;
  #person = null; // the id of a profile
  #learning = false; // keeps the connection between two sentences
  #player = null;
  #speech = null;
  #volume = 1;

  get talking() { return this.#talking; }
  get speaking() { return this.#speech !== null; }

  async setWake(enabled) {
    this.#wake = enabled;
    if (enabled) {
      try {
        await this.#open();
      } catch (error) {
        this.#wake = false;
        throw error;
      }
    }
    this.#send({ type: "wake", enabled: this.#wake });
    this.#closeIfUnused();
  }

  // `check`: only for voices it knows, if Voice ID is on. Not needed when somebody pressed the button.
  async talk(check = false) {
    this.stopSpeaking();
    this.#talking = true;
    try {
      await this.#open();
    } catch (error) {
      this.#talking = false;
      throw error;
    }
    this.#send({ type: "talk", check });
  }

  // Record one sentence to learn a voice. Ends with "learnt-part", "learnt" or "not-learnt".
  async learn(name) {
    this.stopSpeaking();
    this.#talking = this.#learning = true;
    try {
      await this.#open();
    } catch (error) {
      this.#talking = this.#learning = false;
      throw error;
    }
    this.#send({ type: "learn", name });
  }

  finish() { this.#send({ type: "finish" }); }
  cancel() { this.#learning = false; this.#send({ type: "cancel" }); }

  // How loud it is right now, 0 to 1: the assistant when speaking, otherwise you.
  level() {
    const meter = this.speaking ? this.#player?.meter : this.#talking ? this.#meter : null;
    if (!meter) return 0;
    const samples = new Float32Array(meter.fftSize);
    meter.getFloatTimeDomainData(samples);
    const rms = Math.sqrt(samples.reduce((sum, s) => sum + s * s, 0) / samples.length);
    return Math.min(1, rms * 5);
  }

  // How loud the assistant speaks, 0 to 1.
  set volume(value) {
    this.#volume = value;
    if (this.#player) this.#player.gain.gain.value = value;
  }

  // Says the text one piece at a time, fetching the next while one plays, so
  // long replies start quickly. True if it got to the end without being stopped.
  // Who is chosen on the page: tells the server which language to expect while Voice ID is off.
  setPerson(id) {
    this.#person = id;
    this.#send({ type: "person", id });
  }

  async speak(text, person = this.#person) {
    this.stopSpeaking();
    const speech = { abort: new AbortController() };
    this.#speech = speech;
    const { signal } = speech.abort;
    const { context, meter } = (this.#player ??= this.#createPlayer());
    const load = async (piece) => {
      const response = await request("/voice/speak", { method: "POST", body: { text: piece, person }, raw: true, signal });
      const problem = response.headers.get("x-voice-problem");
      if (problem) this.#emit("problem", problem);
      return context.decodeAudioData(await response.arrayBuffer());
    };
    try {
      await context.resume();
      const pieces = splitForSpeech(text);
      let next = load(pieces[0]);
      for (let i = 0; i < pieces.length && !signal.aborted; i++) {
        const buffer = await next;
        if (signal.aborted) break;
        if (i + 1 < pieces.length) {
          next = load(pieces[i + 1]);
          next.catch(() => {}); // reported when awaited
        }
        await new Promise((done) => {
          speech.source = new AudioBufferSourceNode(context, { buffer });
          speech.source.onended = done;
          speech.source.connect(meter);
          speech.source.start();
          if (i === 0) this.#emit("speaking");
        });
      }
      return !signal.aborted;
    } catch (error) {
      if (error.name !== "AbortError") throw error;
      return false;
    } finally {
      if (this.#speech === speech) {
        this.#speech = null;
        this.#emit("spoken");
      }
    }
  }

  stopSpeaking() {
    this.#speech?.abort.abort();
    this.#speech?.source?.stop();
  }

  #createPlayer() {
    const context = new AudioContext();
    const meter = new AnalyserNode(context, { fftSize: 1024 });
    // After the meter, so the face still moves when it speaks quietly.
    const gain = new GainNode(context, { gain: this.#volume });
    meter.connect(gain).connect(context.destination);
    return { context, meter, gain };
  }

  #emit(type, detail) { this.dispatchEvent(new CustomEvent(type, { detail })); }

  #send(message) {
    if (this.#socket?.readyState === WebSocket.OPEN) this.#socket.send(JSON.stringify(message));
  }

  #open() {
    if (this.#socket?.readyState === WebSocket.OPEN) return Promise.resolve();
    this.#opening ??= this.#connect().catch((error) => { this.#close(); throw error; }).finally(() => { this.#opening = null; });
    return this.#opening;
  }

  async #connect() {
    if (!navigator.mediaDevices) {
      throw new Error("Browsers only allow the microphone over HTTPS or on the computer that runs the server.");
    }
    try {
      this.#stream = await navigator.mediaDevices.getUserMedia({
        audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      });
    } catch (error) {
      throw new Error(error.name === "NotFoundError"
        ? "No microphone found."
        : "The microphone is blocked. Allow it in the browser's site settings.");
    }
    // Only listens, so it needs no speaker. With one, a stalled output device also stops the microphone.
    this.#context = new AudioContext({ sampleRate: 16000, sinkId: { type: "none" } });
    await this.#context.audioWorklet.addModule("/static/js/pcm-worklet.js");
    const source = this.#context.createMediaStreamSource(this.#stream);
    const sender = new AudioWorkletNode(this.#context, "pcm-sender", { numberOfOutputs: 0 });
    this.#meter = new AnalyserNode(this.#context, { fftSize: 1024 });
    source.connect(sender);
    source.connect(this.#meter);
    await this.#context.resume();

    const socket = new WebSocket(`${location.origin.replace("http", "ws")}/api/voice/listen`);
    this.#socket = socket;
    await new Promise((ready, failed) => {
      socket.onmessage = ({ data }) => {
        const message = JSON.parse(data);
        if (message.type === "ready") {
          socket.send(JSON.stringify({ type: "person", id: this.#person }));
          ready();
        }
        else if (message.type === "error") failed(new Error(message.text));
        else this.#receive(message);
      };
      socket.onclose = () => {
        failed(new Error("The voice connection closed."));
        if (this.#socket === socket) this.#lost();
      };
    });
    // A muted or wrong microphone sends exact zeros, or nearly; a quiet room doesn't.
    let silentBlocks = 0;
    const device = this.#stream.getAudioTracks()[0].label;
    sender.port.onmessage = ({ data }) => {
      silentBlocks = new Int16Array(data).some((sample) => Math.abs(sample) > 2) ? 0 : silentBlocks + 1;
      if (silentBlocks === 125) this.#emit("silent", device); // 10 seconds
      // Skip audio rather than build up a delay on a slow connection.
      if (socket.readyState === WebSocket.OPEN && socket.bufferedAmount < 128_000) socket.send(data);
    };
  }

  #receive({ type, text, speaker, person }) {
    if (type === "wake") {
      this.stopSpeaking();
      this.#talking = true;
    } else if (["transcript", "idle", "learnt_part", "learnt", "not_learnt"].includes(type)) {
      this.#talking = false;
      if (type !== "learnt_part") this.#learning = false;
    }
    if (type === "transcript") this.#emit(type, { text, person });
    else this.#emit(type, type === "wake" ? speaker : text);
    this.#closeIfUnused();
  }

  #lost() {
    const wasWake = this.#wake;
    this.#talking = this.#learning = false;
    this.#close();
    this.#emit("lost", wasWake);
  }

  #closeIfUnused() {
    if (!this.#wake && !this.#talking && !this.#learning) this.#close();
  }

  #close() {
    const socket = this.#socket;
    this.#socket = null;
    socket?.close();
    this.#stream?.getTracks().forEach((track) => track.stop());
    this.#context?.close();
    this.#stream = this.#context = this.#meter = null;
  }
}
