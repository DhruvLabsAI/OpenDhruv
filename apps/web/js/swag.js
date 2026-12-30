// The one accessory the smiley wears. Festivals win over seasons (northern hemisphere).

const TAU = Math.PI * 2;

// Holi and Diwali follow the moon, so their dates are listed.
const HOLI = { 2027: [3, 22], 2028: [3, 11], 2029: [3, 1], 2030: [3, 20] };
const DIWALI = { 2027: [10, 29], 2028: [10, 17], 2029: [11, 5], 2030: [10, 26] };

export const SWAGS = [
  ["auto", "Seasonal"], ["none", "Nothing"], ["christmas", "Santa hat"], ["newyear", "Party hat"],
  ["stripes", "Striped party hat"], ["tophat", "Sparkly top hat"], ["goldcrown", "Gold crown"], ["yearband", "New year headband"],
  ["winter", "Woolly hat"], ["valentine", "Hearts"], ["holi", "Holi colours"], ["spring", "Flower crown"],
  ["summer", "Sunglasses"], ["autumn", "Scarf"], ["halloween", "Witch hat"], ["diwali", "Marigold crown"],
];

// What to draw for the chosen setting today.
export const swagToday = (choice) => (choice === "auto" ? swagFor(new Date()) : choice);

export function swagFor(date) {
  const year = date.getFullYear();
  const day = Date.UTC(year, date.getMonth(), date.getDate()) / 86_400_000;
  const near = (when, before, after) => {
    if (!when) return false;
    const offset = day - Date.UTC(year, when[0] - 1, when[1]) / 86_400_000;
    return offset >= -before && offset <= after;
  };
  if (near([12, 31], 0, 0) || near([1, 1], 0, 1)) return "newyear";
  if (near([12, 25], 24, 5)) return "christmas";
  if (near([2, 14], 3, 0)) return "valentine";
  if (near(HOLI[year], 2, 1)) return "holi";
  if (near(DIWALI[year], 3, 2)) return "diwali";
  if (near([10, 31], 6, 0)) return "halloween";
  return ["winter", "winter", "spring", "spring", "spring", "summer", "summer", "summer", "autumn", "autumn", "autumn", "winter"][date.getMonth()];
}

const BRIGHT = ["#ff5c8a", "#ffc53d", "#35d6a0", "#8f7bff", "#4cc3ff"];

function shape(g, fill, draw, stroke = "rgb(255 255 255 / .45)") {
  g.beginPath();
  draw();
  g.fillStyle = fill;
  g.fill();
  if (stroke) { g.strokeStyle = stroke; g.stroke(); }
}
const dot = (g, x, y, size, fill, stroke) => shape(g, fill, () => g.arc(x, y, size, 0, TAU), stroke);

function heart(g, x, y, s, fill) {
  shape(g, fill, () => {
    g.moveTo(x, y + s);
    g.bezierCurveTo(x - s * 1.7, y - s * 0.2, x - s * 0.8, y - s * 1.3, x, y - s * 0.4);
    g.bezierCurveTo(x + s * 0.8, y - s * 1.3, x + s * 1.7, y - s * 0.2, x, y + s);
  });
}

function flower(g, x, y, s, petal, middle) {
  for (let i = 0; i < 5; i++) {
    const turn = (i / 5) * TAU;
    dot(g, x + Math.cos(turn) * s * 0.62, y + Math.sin(turn) * s * 0.62, s * 0.5, petal, null);
  }
  dot(g, x, y, s * 0.38, middle, null);
}

function brim(g, r, y, color) {
  shape(g, color, () => g.roundRect(-r * 0.68, y - r * 0.1, r * 1.36, r * 0.2, r * 0.1));
}

function scarf(g, r, color, stripe) {
  g.save();
  g.lineCap = "round";
  g.lineWidth = r * 0.2;
  g.strokeStyle = color;
  g.beginPath();
  g.arc(0, -r * 0.05, r * 1.02, TAU * 0.11, TAU * 0.39);
  g.stroke();
  g.beginPath();
  g.moveTo(r * 0.48, r * 0.86);
  g.lineTo(r * 0.6, r * 1.22);
  g.stroke();
  g.lineWidth = r * 0.035;
  g.strokeStyle = stripe;
  for (const y of [1.02, 1.12, 1.22]) {
    g.beginPath();
    g.moveTo(r * (y * 0.33 + 0.1), r * (y + 0.03));
    g.lineTo(r * (y * 0.33 + 0.28), r * (y - 0.03));
    g.stroke();
  }
  g.restore();
}

function crown(g, r, colors, middle) {
  for (let i = 0; i < 9; i++) {
    const turn = -TAU / 4 + (i - 4) * 0.21;
    flower(g, Math.cos(turn) * r * 0.97, Math.sin(turn) * r * 0.97, r * (i % 2 ? 0.12 : 0.15), colors[i % colors.length], middle);
  }
}

// Small four-pointed stars that twinkle in turn.
function sparkle(face, g, x, y, s, i) {
  const size = s * (face.still ? 0.8 : 0.55 + 0.45 * Math.sin(face.time * 3 + i * 1.9));
  shape(g, "#fff6d6", () => {
    g.moveTo(x, y - size);
    g.quadraticCurveTo(x, y, x + size, y);
    g.quadraticCurveTo(x, y, x, y + size);
    g.quadraticCurveTo(x, y, x - size, y);
    g.quadraticCurveTo(x, y, x, y - size);
  }, null);
}

function gold(g, top, bottom) {
  const fill = g.createLinearGradient(0, top, 0, bottom);
  fill.addColorStop(0, "#ffe9a3");
  fill.addColorStop(0.5, "#ffc53d");
  fill.addColorStop(1, "#e0922a");
  return fill;
}

const OUTFITS = {
  stripes(face, g, r) {
    g.save();
    g.translate(0, -r * 0.86);
    g.scale(0.92, 0.92);
    g.rotate(-0.14);
    const cone = () => { g.moveTo(-r * 0.32, 0); g.lineTo(0, -r * 0.62); g.lineTo(r * 0.32, 0); g.quadraticCurveTo(0, r * 0.12, -r * 0.32, 0); };
    shape(g, "#ff5c8a", cone);
    g.save();
    g.beginPath();
    cone();
    g.clip();
    g.lineWidth = r * 0.075;
    for (let i = 0; i < 5; i++) {
      g.strokeStyle = i % 2 ? "#4cc3ff" : "#ffe9a3";
      g.beginPath();
      g.moveTo(-r * 0.4, r * (0.02 - i * 0.15));
      g.lineTo(r * 0.4, r * (-0.14 - i * 0.15));
      g.stroke();
    }
    g.restore();
    for (let i = 0; i < 7; i++) { // a tassel
      const turn = -TAU / 4 + (i - 3) * 0.36;
      g.strokeStyle = BRIGHT[i % BRIGHT.length];
      g.lineWidth = r * 0.028;
      g.beginPath();
      g.moveTo(0, -r * 0.6);
      g.lineTo(Math.cos(turn) * r * 0.15, -r * 0.6 + Math.sin(turn) * r * 0.15);
      g.stroke();
    }
    g.restore();
  },
  tophat(face, g, r) {
    g.save();
    g.translate(0, -r * 0.8);
    g.rotate(0.07);
    shape(g, "rgb(44 40 96 / .92)", () => { g.moveTo(-r * 0.36, 0); g.lineTo(-r * 0.42, -r * 0.54); g.quadraticCurveTo(0, -r * 0.62, r * 0.42, -r * 0.54); g.lineTo(r * 0.36, 0); });
    shape(g, gold(g, -r * 0.18, 0), () => { g.moveTo(-r * 0.36, 0); g.lineTo(-r * 0.378, -r * 0.16); g.lineTo(r * 0.378, -r * 0.16); g.lineTo(r * 0.36, 0); }, null);
    shape(g, "rgb(56 51 120 / .97)", () => g.ellipse(0, r * 0.01, r * 0.62, r * 0.085, 0, 0, TAU));
    [[-0.24, -0.4], [0.05, -0.3], [0.26, -0.46], [-0.05, -0.49]].forEach(([x, y], i) => sparkle(face, g, x * r, y * r, r * 0.075, i));
    g.restore();
  },
  goldcrown(face, g, r) {
    g.save();
    g.translate(0, -r * 0.8);
    shape(g, gold(g, -r * 0.5, 0), () => {
      g.moveTo(-r * 0.46, 0);
      g.lineTo(-r * 0.54, -r * 0.4);
      g.lineTo(-r * 0.26, -r * 0.2);
      g.lineTo(0, -r * 0.52);
      g.lineTo(r * 0.26, -r * 0.2);
      g.lineTo(r * 0.54, -r * 0.4);
      g.lineTo(r * 0.46, 0);
      g.quadraticCurveTo(0, r * 0.12, -r * 0.46, 0);
    });
    [[-0.54, -0.42], [0, -0.55], [0.54, -0.42]].forEach(([x, y], i) => { dot(g, x * r, y * r, r * 0.055, "#ffe9a3"); sparkle(face, g, x * r, y * r, r * 0.12, i); });
    [["#4cc3ff", -0.28, -0.06], ["#ff5c8a", 0, -0.04], ["#35d6a0", 0.28, -0.06]].forEach(([color, x, y]) => dot(g, x * r, y * r, r * 0.055, color));
    g.restore();
  },
  yearband(face, g, r) {
    const now = new Date();
    const year = String(now.getFullYear() + (now.getMonth() > 5 ? 1 : 0)); // the coming one, from July
    g.save();
    g.lineCap = "round";
    g.strokeStyle = "#8f7bff";
    g.lineWidth = r * 0.07;
    g.beginPath();
    g.arc(0, 0, r * 1.0, TAU * 0.62, TAU * 0.88);
    g.stroke();
    g.font = `800 ${r * 0.36}px Saira, sans-serif`;
    g.textAlign = "center";
    g.textBaseline = "middle";
    [...year].forEach((digit, i) => {
      const spot = i - 1.5;
      const bob = face.still ? 0 : Math.sin(face.time * 3.2 + i * 0.9) * r * 0.025;
      const x = spot * r * 0.27, foot = -Math.sqrt(1 - (spot * 0.27) ** 2) * r, y = -r * 1.27 + Math.abs(spot) * r * 0.05 + bob;
      g.lineWidth = r * 0.022;
      g.strokeStyle = "rgb(255 255 255 / .6)";
      g.beginPath();
      g.moveTo(x, foot);
      g.lineTo(x, y + r * 0.13);
      g.stroke();
      g.fillStyle = gold(g, y - r * 0.15, y + r * 0.15);
      g.fillText(digit, x, y);
    });
    g.restore();
  },
  newyear(face, g, r) {
    g.save();
    g.translate(0, -r * 0.88);
    g.rotate(0.12);
    shape(g, "rgb(143 123 255 / .8)", () => { g.moveTo(-r * 0.32, 0); g.lineTo(0, -r * 0.6); g.lineTo(r * 0.32, 0); g.quadraticCurveTo(0, r * 0.12, -r * 0.32, 0); });
    [[-0.12, -0.1], [0.1, -0.16], [-0.02, -0.32], [0.17, -0.03]].forEach(([x, y], i) => dot(g, x * r, y * r, r * 0.04, BRIGHT[i], null));
    dot(g, 0, -r * 0.6, r * 0.09, "#ffc53d");
    g.restore();
  },
  christmas(face, g, r) {
    shape(g, "rgb(226 48 66 / .85)", () => {
      g.moveTo(-r * 0.6, -r * 0.74);
      g.quadraticCurveTo(-r * 0.25, -r * 1.5, r * 0.35, -r * 1.3);
      g.quadraticCurveTo(r * 0.75, -r * 1.2, r * 0.86, -r * 0.8);
      g.quadraticCurveTo(r * 0.6, -r * 1.02, r * 0.45, -r * 0.98);
      g.lineTo(r * 0.6, -r * 0.74);
    });
    brim(g, r, -r * 0.74, "rgb(240 250 255 / .92)");
    dot(g, r * 0.87, -r * 0.74, r * 0.12, "rgb(240 250 255 / .95)");
  },
  winter(face, g, r) {
    shape(g, "rgb(90 120 255 / .75)", () => { g.moveTo(-r * 0.62, -r * 0.72); g.bezierCurveTo(-r * 0.62, -r * 1.4, r * 0.62, -r * 1.4, r * 0.62, -r * 0.72); });
    brim(g, r, -r * 0.72, "rgb(190 215 255 / .9)");
    dot(g, 0, -r * 1.25, r * 0.13, "rgb(240 250 255 / .95)");
  },
  valentine(face, g, r) {
    for (const side of [-1, 1]) {
      const sway = face.still ? 0 : Math.sin(face.time * 3 + side) * r * 0.03;
      g.lineWidth = r * 0.03;
      g.strokeStyle = "rgb(255 255 255 / .6)";
      g.beginPath();
      g.moveTo(side * r * 0.3, -r * 0.94);
      g.quadraticCurveTo(side * r * 0.3, -r * 1.15, side * r * 0.42 + sway, -r * 1.2);
      g.stroke();
      heart(g, side * r * 0.42 + sway, -r * 1.24, r * 0.13, "rgb(255 92 138 / .9)");
    }
  },
  holi(face, g, r) {
    [[-0.55, 0.15, 0.4], [0.5, -0.4, 0.38], [0.45, 0.45, 0.42], [-0.35, -0.62, 0.35], [0, 0.75, 0.3]].forEach(([x, y, size], i) => {
      const powder = g.createRadialGradient(x * r, y * r, 0, x * r, y * r, size * r);
      powder.addColorStop(0, `${BRIGHT[i]}b0`);
      powder.addColorStop(1, `${BRIGHT[i]}00`);
      dot(g, x * r, y * r, size * r, powder, null);
    });
  },
  spring(face, g, r) {
    crown(g, r, ["#ff9ec2", "#fff3f8", "#c7a6ff"], "#ffc53d");
  },
  summer(face, g, r) {
    // Tinted, so the eyes still show what Dhruv feels.
    g.translate(0, r * 0.1);
    g.lineWidth = r * 0.045;
    for (const side of [-1, 1]) {
      shape(g, "rgb(255 170 60 / .28)", () => g.roundRect(side * r * 0.35 - r * 0.27, -r * 0.39, r * 0.54, r * 0.43, [r * 0.08, r * 0.08, r * 0.2, r * 0.2]), "#ffc53d");
    }
    g.beginPath();
    g.moveTo(-r * 0.08, -r * 0.28);
    g.lineTo(r * 0.08, -r * 0.28);
    g.moveTo(-r * 0.62, -r * 0.3);
    g.lineTo(-r * 0.95, -r * 0.36);
    g.moveTo(r * 0.62, -r * 0.3);
    g.lineTo(r * 0.95, -r * 0.36);
    g.stroke();
  },
  autumn(face, g, r) {
    scarf(g, r, "rgb(232 100 60 / .85)", "#ffd9a8");
  },
  halloween(face, g, r) {
    shape(g, "rgb(98 62 168 / .9)", () => {
      g.moveTo(-r * 0.42, -r * 0.8);
      g.lineTo(-r * 0.08, -r * 1.25);
      g.quadraticCurveTo(r * 0.12, -r * 1.42, r * 0.34, -r * 1.3);
      g.quadraticCurveTo(r * 0.18, -r * 1.25, r * 0.42, -r * 0.8);
    });
    shape(g, "rgb(255 154 61 / .95)", () => g.rect(-r * 0.41, -r * 0.92, r * 0.8, r * 0.12), null);
    shape(g, "rgb(98 62 168 / .95)", () => g.ellipse(0, -r * 0.77, r * 0.86, r * 0.11, 0, 0, TAU));
  },
  diwali(face, g, r) {
    crown(g, r, ["#ff9a3d", "#ffc53d"], "#e8643c");
  },
};

export function wear(name, face, g, r) {
  g.save();
  g.lineWidth = r * 0.015;
  g.lineJoin = "round";
  OUTFITS[name]?.(face, g, r);
  g.restore();
}
