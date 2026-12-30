// Dhruv's faces. Each one is a draw function; Face runs the animation and eases
// between states (idle, listening...) and moods (happy, sad...).
// `level` (0 to 1) is real sound: Dhruv's voice moves the mouth, yours the ring.

import { wear } from "./swag.js";

const TAU = Math.PI * 2;

const STATES = {
  idle: { color: [26, 167, 245], speed: 0.16, energy: 0.05 },
  listening: { color: [53, 214, 160], speed: 0.35, energy: 0.12 },
  thinking: { color: [167, 143, 255], speed: 1.3, energy: 0.16 },
  speaking: { color: [96, 205, 255], speed: 0.45, energy: 0.1 },
  offline: { color: [255, 107, 120], speed: 0.05, energy: 0.02 },
};

// eye: how open. squint: 1 = smiling "^" eyes. brow: height. worry: inner ends up (+) or down (-).
// curve: smile (+) or frown (-). mouth: how open. skew: one brow up, mouth to one side.
const CALM = { eye: 1, squint: 0, brow: 0, worry: 0, curve: 0.45, mouth: 0, wide: 0.8, blush: 0, tear: 0, skew: 0, bounce: 0, tilt: 0 };
const MOODS = {
  neutral: {},
  happy: { curve: 1, wide: 1, blush: 0.5, brow: 0.2 },
  laughing: { squint: 1, curve: 1, mouth: 0.75, wide: 1.1, blush: 0.6, brow: 0.4, bounce: 1 },
  excited: { eye: 1.25, curve: 1, mouth: 0.5, wide: 1.1, brow: 0.7, blush: 0.4, bounce: 0.6 },
  caring: { eye: 0.85, curve: 0.25, wide: 0.55, worry: 0.8, blush: 0.5, tilt: 0.09 },
  sad: { eye: 0.75, curve: -0.8, wide: 0.7, worry: 1, tear: 1, tilt: -0.05 },
  worried: { eye: 1.05, curve: -0.45, wide: 0.6, worry: 0.9, brow: 0.3 },
  surprised: { eye: 1.35, curve: 0.1, mouth: 0.8, wide: 0.4, brow: 1 },
  confused: { eye: 0.95, curve: -0.15, wide: 0.6, skew: 1, tilt: 0.1 },
  sleepy: { eye: 0.12, curve: 0.25, wide: 0.5, brow: -0.2, tilt: 0.06 },
};

export class Face {
  constructor(canvas, readLevel) {
    this.canvas = canvas;
    this.g = canvas.getContext("2d");
    this.readLevel = readLevel;
    this.style = "orb";
    this.state = "idle";
    this.mood = "neutral";
    this.swag = ""; // see swag.js
    this.color = [...STATES.idle.color];
    this.speed = this.energy = this.level = this.angle = this.time = 0;
    this.pose = { ...CALM };
    this.gaze = { x: 0, y: 0, toX: 0, toY: 0, until: 0 };
    this.nextBlink = 2;
    this.reduced = matchMedia("(prefers-reduced-motion: reduce)");
    new ResizeObserver(() => this.resize()).observe(canvas);
    this.last = performance.now();
    requestAnimationFrame((now) => this.frame(now));
  }

  resize() {
    const scale = Math.min(devicePixelRatio, 2);
    this.width = this.canvas.clientWidth;
    this.height = this.canvas.clientHeight;
    this.canvas.width = this.width * scale;
    this.canvas.height = this.height * scale;
    this.g.setTransform(scale, 0, 0, scale, 0, 0);
  }

  get still() { return this.reduced.matches; }
  paint(alpha) { return `rgb(${this.color.map(Math.round).join(" ")} / ${alpha})`; }

  frame(now) {
    const dt = Math.min((now - this.last) / 1000, 0.1);
    this.last = now;
    this.time += dt;
    const target = STATES[this.state];
    const ease = 1 - Math.exp(-dt * 5);
    this.color = this.color.map((c, i) => c + (target.color[i] - c) * ease);
    this.speed += (target.speed - this.speed) * ease;
    this.energy += (target.energy - this.energy) * ease;
    this.level += (this.readLevel() - this.level) * (1 - Math.exp(-dt * 16));
    if (!this.still) this.angle += dt * this.speed;

    const pose = { ...CALM, ...MOODS[this.mood] };
    for (const key in pose) this.pose[key] += (pose[key] - this.pose[key]) * (1 - Math.exp(-dt * 8));
    this.look(dt);

    if (this.width && this.height) {
      const { g } = this;
      g.clearRect(0, 0, this.width, this.height);
      g.save();
      g.translate(this.width / 2, this.height / 2);
      FACES[this.style](this, g, Math.min(this.width, this.height) * 0.44);
      g.restore();
    }
    requestAnimationFrame((next) => this.frame(next));
  }

  // Glances around when idle, up and aside when thinking, at you when talking.
  look(dt) {
    const { gaze } = this;
    if (this.state === "thinking") {
      gaze.toX = 0.6 * Math.sin(this.time * 0.9);
      gaze.toY = -0.8;
    } else if (this.state !== "idle" || this.still) {
      gaze.toX = gaze.toY = 0;
    } else if (this.time > gaze.until) {
      const away = Math.random() < 0.4;
      gaze.toX = away ? Math.random() * 1.6 - 0.8 : 0;
      gaze.toY = away ? Math.random() * 0.8 - 0.4 : 0;
      gaze.until = this.time + 1 + Math.random() * 3;
    }
    const ease = 1 - Math.exp(-dt * 9);
    gaze.x += (gaze.toX - gaze.x) * ease;
    gaze.y += (gaze.toY - gaze.y) * ease;
    if (this.time > this.nextBlink + 0.16) this.nextBlink = this.time + 1.5 + Math.random() * 4;
  }

  // 1 = open, 0 = shut in the middle of a blink.
  get lids() {
    const t = (this.time - this.nextBlink) / 0.16;
    return this.still || t < 0 || t > 1 ? 1 : Math.abs(t * 2 - 1);
  }

  get talk() { return this.state === "speaking" ? Math.min(1, this.level * 1.6) : 0; }
}

function ring(g, radius, width, color, from = 0, to = TAU, glow = 0) {
  g.save();
  g.lineWidth = width;
  g.lineCap = "round";
  g.strokeStyle = g.shadowColor = color;
  g.shadowBlur = glow;
  g.beginPath();
  g.arc(0, 0, radius, from, to);
  g.stroke();
  g.restore();
}

function halo(face, g, R) {
  const fill = g.createRadialGradient(0, 0, R * 0.1, 0, 0, R * 1.13);
  fill.addColorStop(0, face.paint(0.3 + face.level * 0.3));
  fill.addColorStop(0.55, face.paint(0.08));
  fill.addColorStop(1, face.paint(0));
  g.fillStyle = fill;
  g.fillRect(-face.width / 2, -face.height / 2, face.width, face.height);
}

function rings(face, g, R) {
  halo(face, g, R);
  ring(g, R * 0.97, 1.5, face.paint(0.35));
  for (let i = 0; i < 3; i++) {
    const start = -face.angle * 1.4 + (i * TAU) / 3;
    ring(g, R * 0.905, 3, face.paint(0.7), start, start + 0.55);
  }
}

// ---- orb ---------------------------------------------------------------

// Evenly spread points on a sphere (golden spiral).
const POINTS = Array.from({ length: 560 }, (_, i, y = 1 - (2 * (i + 0.5)) / 560) => {
  const around = i * Math.PI * (3 - Math.sqrt(5));
  const r = Math.sqrt(1 - y * y);
  return [Math.cos(around) * r, y, Math.sin(around) * r, Math.random() * TAU];
});

function orb(face, g, R) {
  rings(face, g, R);
  ring(g, R * 0.84, 2.5, face.paint(0.9), 0, TAU, 22);
  const sphere = R * (0.5 + face.level * 0.16);
  const wobble = face.still ? 0 : face.energy + face.level * 0.3;
  const cos = Math.cos(face.angle), sin = Math.sin(face.angle);
  for (const [x, y, z, phase] of POINTS) {
    const r = sphere * (1 + Math.sin(face.time * 2.6 + phase) * wobble);
    const near = (z * cos - x * sin + 1) / 2;
    const size = 0.7 + near * 1.5;
    g.fillStyle = face.paint(0.12 + near * 0.8);
    g.fillRect((x * cos + z * sin) * r - size / 2, y * r - size / 2, size, size);
  }
  const core = R * (0.17 + face.level * 0.13) * 2;
  const glow = g.createRadialGradient(0, 0, 0, 0, 0, core);
  glow.addColorStop(0, "rgb(255 255 255 / .95)");
  glow.addColorStop(0.35, face.paint(0.85));
  glow.addColorStop(1, face.paint(0));
  g.fillStyle = glow;
  g.beginPath();
  g.arc(0, 0, core, 0, TAU);
  g.fill();
}

// ---- smiley and robot --------------------------------------------------

function move(face, g, r) {
  const { pose } = face;
  if (!face.still) g.translate(0, -Math.abs(Math.sin(face.time * 7)) * pose.bounce * r * 0.07 + Math.sin(face.time * 1.6) * r * 0.012);
  g.rotate(pose.tilt);
}

function mouth(face, g, r, y, ink, inside) {
  const { pose } = face;
  const open = Math.max(pose.mouth, face.talk * 0.8);
  const half = r * 0.44 * pose.wide * (1 - face.talk * 0.2);
  const bend = pose.curve * r * 0.17;
  const side = pose.skew * r * 0.08;
  g.beginPath();
  g.moveTo(-half + side, y - bend + side);
  g.quadraticCurveTo(side, y + bend * 1.5, half + side, y - bend - side);
  if (open > 0.04) {
    g.bezierCurveTo(half * 0.9 + side, y + bend + open * r * 0.55, -half * 0.9 + side, y + bend + open * r * 0.55, -half + side, y - bend + side);
    g.closePath();
    g.fillStyle = inside;
    g.fill();
  }
  g.lineWidth = r * 0.06;
  g.lineCap = g.lineJoin = "round";
  g.strokeStyle = ink;
  g.stroke();
  return { open, y: y + bend, half };
}

// A clear bubble: only its edge and reflections are drawn, so whatever is behind shows through.
// Drifting specks behind the bubble make that visible. The rings show the state.
const SPECKS = Array.from({ length: 46 }, () => ({
  turn: Math.random() * TAU, far: 0.12 + Math.random() * 0.82, size: 0.5 + Math.random() * 1.3, pace: 0.4 + Math.random(), phase: Math.random() * TAU,
}));

function smiley(face, g, R) {
  const { pose, gaze } = face;
  const ink = "#e6f8ff";
  const r = R * 0.7;

  ring(g, R * 0.97, 1.5, face.paint(0.3));
  for (let i = 0; i < 3; i++) {
    const start = -face.angle * 1.4 + (i * TAU) / 3;
    ring(g, R * 0.905, 3, face.paint(0.7), start, start + 0.55);
  }
  for (const { turn, far, size, pace, phase } of SPECKS) {
    const at = turn + face.angle * 0.35 * pace;
    const glint = face.still ? 0.5 : 0.5 + 0.5 * Math.sin(face.time * pace * 1.6 + phase);
    g.fillStyle = face.paint(0.12 + glint * 0.5 + face.level * 0.3);
    g.beginPath();
    g.arc(Math.cos(at) * far * R * 0.95, Math.sin(at) * far * R * 0.95, size * (1 + face.level), 0, TAU);
    g.fill();
  }
  move(face, g, r);

  // The edge, tinted like a soap bubble and fading inwards within a few pixels.
  const tint = g.createConicGradient(-TAU * 0.3 + (face.still ? 0 : face.time * 0.12), 0, 0);
  [[0, "#7fe3ff"], [0.25, "#1aa7f5"], [0.5, "#8f8bff"], [0.72, "#3cc8ff"], [1, "#7fe3ff"]].forEach(([at, color]) => tint.addColorStop(at, color));
  const edge = r * (1 + face.level * 0.02);
  g.save();
  g.strokeStyle = tint;
  g.lineWidth = r * 0.02;
  g.shadowColor = "#1aa7f5";
  g.shadowBlur = r * 0.12;
  g.beginPath();
  g.arc(0, 0, edge, 0, TAU);
  g.stroke();
  g.restore();
  const film = g.createRadialGradient(0, 0, edge * 0.8, 0, 0, edge);
  film.addColorStop(0, "rgb(120 200 255 / 0)");
  film.addColorStop(1, "rgb(120 200 255 / .2)");
  g.fillStyle = film;
  g.beginPath();
  g.arc(0, 0, edge, 0, TAU);
  g.fill();
  ring(g, r * 0.88, r * 0.035, "rgb(225 246 255 / .6)", TAU * 0.575, TAU * 0.665);
  ring(g, r * 0.88, r * 0.035, "rgb(225 246 255 / .6)", TAU * 0.545, TAU * 0.547);
  ring(g, r * 0.9, r * 0.02, "rgb(190 200 255 / .35)", TAU * 0.08, TAU * 0.16);

  // The features move together with the gaze, as if the head turned.
  g.save();
  g.translate(gaze.x * r * 0.13, gaze.y * r * 0.1);
  g.shadowColor = "#1aa7f5";
  g.shadowBlur = r * 0.12;
  g.lineCap = g.lineJoin = "round";
  const raised = Math.min(1, Math.abs(pose.brow) * 0.9 + Math.abs(pose.worry) + pose.skew); // brows only when they say something
  for (const side of [-1, 1]) {
    const x = side * r * 0.29;
    const eyeY = -r * 0.08;
    if (pose.blush > 0.02) {
      const blush = g.createRadialGradient(side * r * 0.54, r * 0.19, 0, side * r * 0.54, r * 0.19, r * 0.17);
      blush.addColorStop(0, `rgb(255 125 185 / ${pose.blush * 0.6})`);
      blush.addColorStop(1, "rgb(255 125 185 / 0)");
      g.fillStyle = blush;
      g.fillRect(side * r * 0.54 - r * 0.17, r * 0.02, r * 0.34, r * 0.34);
    }

    g.strokeStyle = g.fillStyle = ink;
    if (pose.squint > 0.5) {
      g.lineWidth = r * 0.075;
      g.beginPath();
      g.arc(x, eyeY + r * 0.09, r * 0.125, Math.PI * 1.08, Math.PI * 1.92);
      g.stroke();
    } else {
      const wide = r * 0.2;
      const high = Math.max(r * 0.045, r * 0.33 * pose.eye * face.lids);
      const glow = g.createLinearGradient(0, eyeY - high / 2, 0, eyeY + high / 2);
      glow.addColorStop(0, "#ffffff");
      glow.addColorStop(1, "#7fd4ff");
      g.fillStyle = glow;
      g.beginPath();
      g.roundRect(x - wide / 2, eyeY - high / 2, wide, high, Math.min(wide, high) / 2);
      g.fill();
      if (high > r * 0.16) { // a glint, which makes the eyes look alive
        g.save();
        g.shadowBlur = 0;
        g.fillStyle = "#0b5f96";
        g.beginPath();
        g.ellipse(x + r * 0.012, eyeY + high * 0.04, wide * 0.3, high * 0.31, 0, 0, TAU);
        g.fill();
        g.fillStyle = "#ffffff";
        g.beginPath();
        g.arc(x + r * 0.035, eyeY - high * 0.12, r * 0.026, 0, TAU);
        g.fill();
        g.restore();
      }
    }

    if (raised > 0.05) {
      const browY = eyeY - r * (0.27 + pose.brow * 0.07 + (side > 0 ? pose.skew * 0.11 : 0));
      const inner = pose.worry * r * 0.055;
      g.globalAlpha = raised;
      g.lineWidth = r * 0.04;
      g.beginPath();
      g.moveTo(x - side * r * 0.1, browY - inner);
      g.quadraticCurveTo(x, browY - r * 0.035, x + side * r * 0.11, browY + inner);
      g.stroke();
      g.globalAlpha = 1;
    }
  }
  mouth(face, g, r * 0.7, r * 0.3, ink, "rgb(26 167 245 / .3)");

  if (pose.tear > 0.05) {
    const fall = face.still ? 0.4 : (face.time * 0.45) % 1;
    g.fillStyle = `rgb(120 210 255 / ${pose.tear * (1 - fall * 0.8)})`;
    g.beginPath();
    const tx = -r * 0.31, ty = r * (0.18 + fall * 0.4);
    g.moveTo(tx, ty - r * 0.1);
    g.quadraticCurveTo(tx + r * 0.08, ty + r * 0.04, tx, ty + r * 0.05);
    g.quadraticCurveTo(tx - r * 0.08, ty + r * 0.04, tx, ty - r * 0.1);
    g.fill();
  }
  g.restore();
  wear(face.swag, face, g, r);
  sleep(face, g, r);
}

function sleep(face, g, r) {
  if (face.mood !== "sleepy") return;
  g.fillStyle = face.paint(1);
  for (let i = 0; i < 3; i++) {
    const t = face.still ? i / 3 : (face.time * 0.3 + i / 3) % 1;
    g.globalAlpha = Math.sin(t * Math.PI);
    g.font = `700 ${r * (0.12 + t * 0.14)}px Saira, sans-serif`;
    g.fillText("z", r * (0.72 + t * 0.35), -r * (0.62 + t * 0.55));
  }
  g.globalAlpha = 1;
}

function robot(face, g, R) {
  const { pose, gaze } = face;
  const r = R * 0.78;
  const light = face.paint(1);
  halo(face, g, R);
  move(face, g, r);

  g.lineCap = "round";
  g.lineWidth = r * 0.05;
  g.strokeStyle = "#3b5a6d";
  g.beginPath();
  g.moveTo(0, -r * 0.72);
  g.lineTo(0, -r * 0.95);
  g.stroke();
  g.save();
  g.fillStyle = g.shadowColor = light;
  g.shadowBlur = 24;
  g.beginPath();
  g.arc(0, -r * 1.0, r * (0.075 + face.level * 0.05), 0, TAU);
  g.fill();
  g.restore();

  const box = (x, y, w, h, radius, fill, stroke) => {
    g.beginPath();
    g.roundRect(x, y, w, h, radius);
    g.fillStyle = fill;
    g.fill();
    if (stroke) { g.strokeStyle = stroke; g.lineWidth = 2; g.stroke(); }
  };
  for (const side of [-1, 1]) box(side * r * 1.0 - r * 0.09, -r * 0.2, r * 0.18, r * 0.42, r * 0.07, "#24404f");
  const shell = g.createLinearGradient(0, -r * 0.75, 0, r * 0.75);
  shell.addColorStop(0, "#d9e8f0");
  shell.addColorStop(1, "#7d9bac");
  box(-r * 0.95, -r * 0.75, r * 1.9, r * 1.5, r * 0.42, shell);
  box(-r * 0.78, -r * 0.58, r * 1.56, r * 1.16, r * 0.3, "#061019", face.paint(0.5));

  g.save();
  g.shadowColor = light;
  g.shadowBlur = 18;
  for (const side of [-1, 1]) {
    const x = side * r * 0.36 + gaze.x * r * 0.09;
    const y = -r * 0.14 + gaze.y * r * 0.08;
    g.strokeStyle = g.fillStyle = light;
    if (pose.squint > 0.5) {
      g.lineWidth = r * 0.09;
      g.beginPath();
      g.arc(x, y + r * 0.1, r * 0.17, Math.PI * 1.1, Math.PI * 1.9);
      g.stroke();
      continue;
    }
    const w = r * 0.3;
    const h = Math.max(r * 0.045, r * 0.4 * pose.eye * face.lids * (side > 0 ? 1 : 1 - pose.skew * 0.45));
    const slant = pose.worry * h * 0.35; // cut the top corners to look worried or stern
    const outer = Math.max(0, slant), inner = Math.max(0, -slant);
    g.lineJoin = "round";
    g.lineWidth = r * 0.05;
    g.beginPath();
    g.moveTo(x - (side * w) / 2, y - h / 2 + inner);
    g.lineTo(x + (side * w) / 2, y - h / 2 + outer);
    g.lineTo(x + (side * w) / 2, y + h / 2);
    g.lineTo(x - (side * w) / 2, y + h / 2);
    g.closePath();
    g.fill();
    g.stroke();
  }
  mouth(face, g, r * 0.62, r * 0.29, light, face.paint(0.35));
  g.restore();
  if (pose.tear > 0.05) {
    const fall = face.still ? 0.4 : (face.time * 0.6) % 1;
    g.fillStyle = `rgb(90 190 255 / ${pose.tear * (1 - fall)})`;
    g.fillRect(-r * 0.4, r * (0.12 + fall * 0.35), r * 0.07, r * 0.12);
  }
  sleep(face, g, r);
}

// ---- pulse -------------------------------------------------------------

const BARS = 96;

function pulse(face, g, R) {
  halo(face, g, R);
  g.lineCap = "round";
  g.lineWidth = Math.max(2, R * 0.017);
  for (let i = 0; i < BARS; i++) {
    const turn = (i / BARS) * TAU;
    const wave = Math.sin(turn * 5 + face.time * 3) + Math.sin(turn * 8 - face.time * 4.3) + Math.sin(turn * 3 + face.angle * 4);
    const size = R * (0.04 + (face.still ? 0 : (wave + 3) / 6) * (face.energy * 0.9 + face.level * 0.5));
    const x = Math.cos(turn), y = Math.sin(turn);
    g.strokeStyle = face.paint(0.55 + (wave + 3) / 14);
    g.beginPath();
    g.moveTo(x * (R * 0.62 - size), y * (R * 0.62 - size));
    g.lineTo(x * (R * 0.62 + size), y * (R * 0.62 + size));
    g.stroke();
  }
  ring(g, R * (0.3 + face.level * 0.1), 3, face.paint(0.9), 0, TAU, 26);
}

// ---- cat, owl, astronaut and eyes --------------------------------------

// Eyes of light, with every mood: shut to "^", narrowed, or cut at the top to look worried.
function lightEyes(face, g, { gap, y, wide, high, round = 0.5, color }) {
  const { pose, gaze } = face;
  g.save();
  g.lineCap = g.lineJoin = "round";
  g.shadowColor = g.strokeStyle = g.fillStyle = color;
  g.shadowBlur = wide * 0.5;
  for (const side of [-1, 1]) {
    const x = side * gap + gaze.x * wide * 0.35, at = y + gaze.y * high * 0.2;
    if (pose.squint > 0.5) {
      g.lineWidth = wide * 0.26;
      g.beginPath();
      g.arc(x, at + wide * 0.3, wide * 0.55, Math.PI * 1.1, Math.PI * 1.9);
      g.stroke();
      continue;
    }
    const h = Math.max(wide * 0.16, high * pose.eye * face.lids * (side > 0 ? 1 : 1 - pose.skew * 0.45));
    const cut = pose.worry * h * 0.4, r = Math.min(wide, h) * round;
    g.beginPath();
    g.roundRect(x - wide / 2, at - h / 2, wide, h, r);
    if (cut > 1) { // the outer corner comes down
      g.save();
      g.beginPath();
      g.moveTo(x - (side * wide) / 2, at - h / 2);
      g.lineTo(x + (side * wide) / 2, at - h / 2 + cut);
      g.lineTo(x + (side * wide) / 2, at + h / 2);
      g.lineTo(x - (side * wide) / 2, at + h / 2);
      g.closePath();
      g.clip();
      g.beginPath();
      g.roundRect(x - wide / 2, at - h / 2, wide, h, r);
      g.fill();
      g.restore();
    } else g.fill();
  }
  g.restore();
}

function blushAndTear(face, g, r, x, y) {
  const { pose } = face;
  for (const side of [-1, 1]) {
    if (pose.blush < 0.02) break;
    const blush = g.createRadialGradient(side * x, y, 0, side * x, y, r * 0.18);
    blush.addColorStop(0, `rgb(255 125 185 / ${pose.blush * 0.6})`);
    blush.addColorStop(1, "rgb(255 125 185 / 0)");
    g.fillStyle = blush;
    g.fillRect(side * x - r * 0.18, y - r * 0.18, r * 0.36, r * 0.36);
  }
  if (pose.tear < 0.05) return;
  const fall = face.still ? 0.4 : (face.time * 0.45) % 1;
  g.fillStyle = `rgb(120 210 255 / ${pose.tear * (1 - fall * 0.8)})`;
  g.beginPath();
  g.ellipse(-x * 0.75, y + fall * r * 0.35, r * 0.035, r * 0.055, 0, 0, TAU);
  g.fill();
}

// Where the light comes from behind a face, and the slow rings around it.
function backdrop(face, g, R) {
  halo(face, g, R);
  for (let i = 0; i < 3; i++) {
    const start = -face.angle * 1.4 + (i * TAU) / 3;
    ring(g, R * 0.97, 2.5, face.paint(0.55), start, start + 0.55);
  }
}

function glassy(face, g, r) {
  const fill = g.createLinearGradient(0, -r, 0, r);
  fill.addColorStop(0, face.paint(0.26));
  fill.addColorStop(1, face.paint(0.06));
  g.fillStyle = fill;
  g.strokeStyle = g.shadowColor = face.paint(0.95);
  g.lineWidth = r * 0.028;
  g.lineJoin = g.lineCap = "round";
}

function cat(face, g, R) {
  const { pose, gaze } = face;
  const r = R * 0.74, ink = "#e6f8ff";
  backdrop(face, g, R);
  g.translate(0, r * 0.1);
  move(face, g, r);

  // Ears go up when surprised and down when sad; one twitches with each blink.
  const lift = pose.brow * 0.09 - Math.max(0, -pose.curve) * 0.1;
  g.save();
  g.shadowBlur = r * 0.1;
  for (const side of [-1, 1]) {
    const twitch = side > 0 ? (1 - face.lids) * 0.06 : 0;
    const tip = [side * r * (0.75 + twitch - lift * 0.4), -r * (1.08 + lift)];
    glassy(face, g, r);
    g.beginPath();
    g.moveTo(side * r * 0.86, -r * 0.3);
    g.quadraticCurveTo(side * r * 0.92, -r * 0.8, ...tip);
    g.quadraticCurveTo(side * r * 0.5, -r * 0.93, side * r * 0.26, -r * 0.7);
    g.fill();
    g.stroke();
    g.fillStyle = "rgb(255 125 185 / .3)";
    g.beginPath();
    g.moveTo(side * r * 0.76, -r * 0.55);
    g.lineTo(tip[0] - side * r * 0.03, tip[1] + r * 0.16);
    g.lineTo(side * r * 0.43, -r * 0.74);
    g.fill();
  }
  glassy(face, g, r);
  g.beginPath();
  g.moveTo(-r * 0.26, -r * 0.7);
  g.quadraticCurveTo(0, -r * 0.76, r * 0.26, -r * 0.7);
  g.bezierCurveTo(r * 1.1, -r * 0.62, r * 1.12, r * 0.72, 0, r * 0.76);
  g.bezierCurveTo(-r * 1.12, r * 0.72, -r * 1.1, -r * 0.62, -r * 0.26, -r * 0.7);
  g.fill();
  g.stroke();
  g.restore();
  blushAndTear(face, g, r, r * 0.52, r * 0.24);

  for (const side of [-1, 1]) {
    const x = side * r * 0.36, y = -r * 0.08;
    g.save();
    g.lineCap = "round";
    if (pose.squint > 0.5) {
      g.strokeStyle = ink;
      g.lineWidth = r * 0.07;
      g.beginPath();
      g.arc(x, y + r * 0.1, r * 0.16, Math.PI * 1.1, Math.PI * 1.9);
      g.stroke();
    } else {
      const high = Math.max(r * 0.025, r * 0.2 * pose.eye * face.lids);
      const eye = g.createLinearGradient(0, y - high, 0, y + high);
      eye.addColorStop(0, "#fff3a8");
      eye.addColorStop(1, "#62e6a5");
      g.fillStyle = eye;
      g.shadowColor = "#a8f5b0";
      g.shadowBlur = r * 0.1;
      g.beginPath();
      g.ellipse(x, y, r * 0.2, high, side * (0.12 - pose.worry * 0.35), 0, TAU);
      g.fill();
      g.clip();
      g.shadowBlur = 0;
      g.fillStyle = "#08202b"; // wide open in surprise, a slit when calm
      g.beginPath();
      g.ellipse(x + gaze.x * r * 0.08, y + gaze.y * r * 0.05, r * (0.045 + Math.max(0, pose.eye - 0.95) * 0.2 + pose.blush * 0.05), r * 0.17, 0, 0, TAU);
      g.fill();
      g.fillStyle = "#ffffff";
      g.beginPath();
      g.arc(x + r * 0.06, y - high * 0.45, r * 0.028, 0, TAU);
      g.fill();
    }
    g.restore();
    g.strokeStyle = "rgb(230 248 255 / .55)";
    g.lineWidth = r * 0.014;
    for (const i of [-1, 0, 1]) { // whiskers tremble while it talks
      const sway = face.still ? 0 : Math.sin(face.time * 2 + i) * r * 0.012 + face.talk * Math.sin(face.time * 30 + i) * r * 0.015;
      g.beginPath();
      g.moveTo(side * r * 0.5, r * (0.32 + i * 0.05));
      g.quadraticCurveTo(side * r * 0.85, r * (0.28 + i * 0.1), side * r * 1.14, r * (0.26 + i * 0.17) + sway - pose.curve * r * 0.05);
      g.stroke();
    }
  }
  g.fillStyle = "#ff9cc4";
  g.beginPath();
  g.moveTo(-r * 0.075, r * 0.2);
  g.quadraticCurveTo(0, r * 0.17, r * 0.075, r * 0.2);
  g.quadraticCurveTo(r * 0.04, r * 0.28, 0, r * 0.29);
  g.quadraticCurveTo(-r * 0.04, r * 0.28, -r * 0.075, r * 0.2);
  g.fill();
  const open = Math.max(pose.mouth, face.talk * 0.8), bend = pose.curve * r * 0.09;
  if (open > 0.04) {
    g.fillStyle = "rgb(255 125 160 / .75)";
    g.beginPath();
    g.ellipse(0, r * (0.4 + open * 0.07), r * 0.12, r * (0.03 + open * 0.13), 0, 0, TAU);
    g.fill();
  }
  g.strokeStyle = ink;
  g.lineWidth = r * 0.04;
  g.beginPath();
  g.moveTo(0, r * 0.29);
  g.lineTo(0, r * 0.38);
  for (const side of [-1, 1]) {
    g.moveTo(0, r * 0.38);
    g.quadraticCurveTo(side * r * 0.12, r * 0.38 + bend * 1.6, side * r * 0.25 * (0.6 + pose.wide * 0.4), r * 0.38 - bend * 0.5);
  }
  g.stroke();
  sleep(face, g, r);
}

function owl(face, g, R) {
  const { pose, gaze } = face;
  const r = R * 0.76;
  backdrop(face, g, R);
  g.translate(0, r * 0.06);
  move(face, g, r);
  g.save();
  g.shadowBlur = r * 0.1;
  glassy(face, g, r);
  const tuft = r * (1.02 + pose.brow * 0.08 - Math.max(0, -pose.curve) * 0.08);
  g.beginPath();
  g.moveTo(0, -r * 0.66);
  g.quadraticCurveTo(r * 0.45, -r * 0.72, r * 0.78, -tuft);
  g.bezierCurveTo(r * 0.98, -r * 0.5, r * 1.05, r * 0.86, 0, r * 0.9);
  g.bezierCurveTo(-r * 1.05, r * 0.86, -r * 0.98, -r * 0.5, -r * 0.78, -tuft);
  g.quadraticCurveTo(-r * 0.45, -r * 0.72, 0, -r * 0.66);
  g.fill();
  g.stroke();
  g.restore();

  g.strokeStyle = face.paint(0.5); // chest feathers
  g.lineWidth = r * 0.022;
  for (const [row, count] of [[0.52, 4], [0.65, 3], [0.77, 2]]) {
    for (let i = 0; i < count; i++) {
      g.beginPath();
      g.arc((i - (count - 1) / 2) * r * 0.2, r * row, r * 0.08, 0.25, Math.PI - 0.25);
      g.stroke();
    }
  }
  blushAndTear(face, g, r, r * 0.62, r * 0.3);
  for (const side of [-1, 1]) {
    const x = side * r * 0.36, y = -r * 0.12;
    g.strokeStyle = face.paint(0.45);
    g.lineWidth = r * 0.012;
    for (let i = 0; i < 20; i++) {
      const turn = (i / 20) * TAU;
      g.beginPath();
      g.moveTo(x + Math.cos(turn) * r * 0.345, y + Math.sin(turn) * r * 0.345);
      g.lineTo(x + Math.cos(turn) * r * 0.39, y + Math.sin(turn) * r * 0.39);
      g.stroke();
    }
    g.save();
    g.beginPath();
    g.arc(x, y, r * 0.32, 0, TAU);
    g.fillStyle = "#07151e";
    g.fill();
    g.strokeStyle = g.shadowColor = face.paint(0.9);
    g.shadowBlur = r * 0.08;
    g.lineWidth = r * 0.025;
    g.stroke();
    g.clip();
    g.shadowBlur = 0;
    const px = x + gaze.x * r * 0.09, py = y + gaze.y * r * 0.09;
    const iris = g.createRadialGradient(px, py, r * 0.06, px, py, r * 0.24);
    iris.addColorStop(0, "#ffe9a3");
    iris.addColorStop(1, "#ff9f2e");
    g.fillStyle = iris;
    g.beginPath();
    g.arc(px, py, r * 0.24, 0, TAU);
    g.fill();
    g.fillStyle = "#0a1118";
    g.beginPath();
    g.arc(px, py, r * (0.1 + Math.max(0, pose.eye - 1) * 0.12 + pose.blush * 0.03), 0, TAU);
    g.fill();
    g.fillStyle = "#ffffff";
    g.beginPath();
    g.arc(px + r * 0.06, py - r * 0.07, r * 0.035, 0, TAU);
    g.fill();
    // Lids of feathers: from above when tired or sad, from below when laughing.
    const shut = Math.min(1, Math.max(0, 1 - pose.eye * face.lids * (side > 0 ? 1 : 1 - pose.skew * 0.4)) + pose.worry * 0.12);
    g.fillStyle = "#1c5272";
    g.save();
    g.translate(x, y);
    g.rotate(side * pose.worry * 0.3);
    g.fillRect(-r * 0.5, -r * 0.5, r, r * (0.18 + shut * 0.62));
    g.restore();
    if (pose.squint > 0.05) {
      g.beginPath();
      g.arc(x, y + r * (0.72 - pose.squint * 0.3), r * 0.42, 0, TAU);
      g.fill();
    }
    g.restore();
  }
  const open = Math.max(pose.mouth, face.talk) * r * 0.13; // the beak
  const beak = g.createLinearGradient(0, 0, 0, r * 0.36);
  beak.addColorStop(0, "#ffd36b");
  beak.addColorStop(1, "#ff9f2e");
  g.fillStyle = "#c46a1c";
  g.beginPath();
  g.moveTo(-r * 0.075, r * 0.16);
  g.quadraticCurveTo(0, r * 0.32 + open * 1.5, r * 0.075, r * 0.16);
  g.fill();
  g.fillStyle = beak;
  g.beginPath();
  g.moveTo(-r * 0.11, r * 0.08);
  g.quadraticCurveTo(0, -r * 0.02, r * 0.11, r * 0.08);
  g.quadraticCurveTo(r * 0.07, r * 0.2, 0, r * 0.28 - open * 0.3);
  g.quadraticCurveTo(-r * 0.07, r * 0.2, -r * 0.11, r * 0.08);
  g.fill();
  sleep(face, g, r);
}

function astronaut(face, g, R) {
  const r = R * 0.8;
  backdrop(face, g, R);
  move(face, g, r);
  const box = (x, y, w, h, radius, fill) => { g.fillStyle = fill; g.beginPath(); g.roundRect(x, y, w, h, radius); g.fill(); };
  const shell = g.createLinearGradient(-r * 0.6, -r, r * 0.6, r);
  shell.addColorStop(0, "#f7fbff");
  shell.addColorStop(0.6, "#c3d5e2");
  shell.addColorStop(1, "#7f9bb0");
  box(-r * 0.62, r * 0.68, r * 1.24, r * 0.26, r * 0.12, "#5d7a8e"); // the collar
  for (const side of [-1, 1]) {
    box(side * r * 0.96 - r * 0.1, -r * 0.24, r * 0.2, r * 0.48, r * 0.08, "#8ba6b8");
    box(side * r * 1.03 - r * 0.035, -r * 0.1, r * 0.07, r * 0.2, r * 0.03, face.paint(1));
  }
  g.fillStyle = shell;
  g.beginPath();
  g.arc(0, 0, r * 0.93, 0, TAU);
  g.fill();
  g.save();
  g.beginPath();
  g.roundRect(-r * 0.75, -r * 0.55, r * 1.5, r * 1.14, r * 0.5);
  const visor = g.createLinearGradient(0, -r * 0.6, 0, r * 0.6);
  visor.addColorStop(0, "#0c2740");
  visor.addColorStop(1, "#030a12");
  g.fillStyle = visor;
  g.fill();
  g.strokeStyle = g.shadowColor = face.paint(0.9);
  g.shadowBlur = r * 0.08;
  g.lineWidth = r * 0.035;
  g.stroke();
  g.clip();
  g.shadowBlur = 0;
  for (const { turn, far, size, pace, phase } of SPECKS) { // stars, mirrored in the glass
    const glint = face.still ? 0.5 : 0.5 + 0.5 * Math.sin(face.time * pace * 1.6 + phase);
    g.fillStyle = `rgb(220 240 255 / ${0.1 + glint * 0.35})`;
    g.fillRect(Math.cos(turn) * far * r * 0.8, Math.sin(turn) * far * r * 0.6, size, size);
  }
  blushAndTear(face, g, r, r * 0.5, r * 0.16);
  const light = "#d8f4ff";
  g.translate(face.gaze.x * r * 0.05, face.gaze.y * r * 0.04);
  lightEyes(face, g, { gap: r * 0.28, y: -r * 0.08, wide: r * 0.16, high: r * 0.3, color: light });
  mouth(face, g, r * 0.56, r * 0.27, light, face.paint(0.4));
  g.restore();
  g.lineCap = "round";
  g.strokeStyle = "rgb(255 255 255 / .5)"; // reflections
  g.lineWidth = r * 0.05;
  g.beginPath();
  g.moveTo(-r * 0.6, -r * 0.16);
  g.quadraticCurveTo(-r * 0.58, -r * 0.38, -r * 0.36, -r * 0.42);
  g.stroke();
  sleep(face, g, r);
}

function eyes(face, g, R) {
  const color = face.paint(1);
  halo(face, g, R);
  move(face, g, R);
  blushAndTear(face, g, R, R * 0.68, R * 0.3);
  g.translate(face.gaze.x * R * 0.08, face.gaze.y * R * 0.06);
  lightEyes(face, g, { gap: R * 0.4, y: -R * 0.12, wide: R * 0.4, high: R * 0.62, round: 0.36, color });
  // Only a voice, or a strong feeling, gives it a mouth.
  g.globalAlpha = Math.min(1, face.talk * 3 + face.pose.mouth * 2 + Math.max(0, Math.abs(face.pose.curve - 0.45) - 0.1) * 2);
  mouth(face, g, R * 0.42, R * 0.48, color, face.paint(0.35));
  g.globalAlpha = 1;
  sleep(face, g, R * 0.8);
}

export const FACES = { orb, smiley, robot, pulse, cat, owl, astronaut, eyes };
