import { drawChaseEarth, type EarthSurface } from "./landing-chase-earth";

export const chaseWidth = 760;
export const chaseHeight = 490;

type Point = readonly [x: number, y: number];
type Paint = string | CanvasGradient;
type Armor = { dark: string; metal: string; rim: string; light: string };
type Leg = { hip: Point; knee: Point; ankle: Point };

const scout: Armor = { dark: "#17132b", metal: "#77758f", rim: "#aaa3ba", light: "#efa0ff" };
const runner: Armor = { dark: "#0b0b17", metal: "#333343", rim: "#5f5676", light: "#b982fc" };
const horizon = 387;

function polygon(ctx: CanvasRenderingContext2D, points: readonly Point[], fill: Paint, stroke?: string) {
  ctx.beginPath();
  for (const [i, [x, y]] of points.entries()) {
    if (i === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  }
  ctx.closePath();
  ctx.fillStyle = fill;
  ctx.fill();
  if (stroke) {
    ctx.strokeStyle = stroke;
    ctx.lineWidth = 1;
    ctx.stroke();
  }
}

function gradient(ctx: CanvasRenderingContext2D, from: Point, to: Point, start: string, end: string) {
  const paint = ctx.createLinearGradient(...from, ...to);
  paint.addColorStop(0, start);
  paint.addColorStop(1, end);
  return paint;
}

function seeded(seed: number) {
  let value = seed;
  return () => {
    value = (Math.imul(1664525, value) + 1013904223) >>> 0;
    return value / 4294967296;
  };
}

const random = seeded(121);
const stars = Array.from({ length: 104 }, () => ({
  x: random() * chaseWidth, y: random() * 387, strength: .16 + random() * .54, size: .35 + random() * 1.05,
}));

function drawTrack(ctx: CanvasRenderingContext2D, time: number) {
  const surface = gradient(ctx, [0, horizon - 5], [0, chaseHeight], "#150c2b00", "#140923");
  polygon(ctx, [[0, 417], [760, 340], [760, 490], [0, 490]], surface);

  for (const [i, [start, end]] of ([[431, 345], [455, 398], [476, 465]] as const).entries()) {
    ctx.beginPath();
    ctx.moveTo(-20, start);
    ctx.bezierCurveTo(237, start - 16, 500, end + 16, 780, end);
    ctx.strokeStyle = ["#7666c3aa", "#fbb0fc", "#9a4ef7"][i] ?? "#bd7bff";
    ctx.lineWidth = i === 1 ? 2.8 : 1.1;
    ctx.shadowColor = "#e252ff";
    ctx.shadowBlur = i === 1 ? 17 : 6;
    ctx.stroke();
  }
  ctx.shadowBlur = 0;

  for (let i = 0; i < 12; i++) {
    const x = ((i * 163 - time * (i % 3 + 2) * 100) % 930 + 930) % 930 - 90;
    const y = 403 + (i % 5) * 16;
    const stretch = 37 + i % 4 * 21;
    ctx.fillStyle = gradient(ctx, [x, 0], [x + stretch, 0], "#f176f900", "#e898f884");
    ctx.fillRect(x, y, stretch, i % 3 === 0 ? 2 : 1);
  }
}

function turn([x, y]: Point, length: number, angle: number): Point {
  return [x + length * Math.sin(angle), y + length * Math.cos(angle)];
}

function plate(ctx: CanvasRenderingContext2D, a: Point, b: Point, width: number, armor: Armor) {
  const distance = Math.hypot(b[0] - a[0], b[1] - a[1]);
  const offsetX = (b[1] - a[1]) / distance * width;
  const offsetY = (a[0] - b[0]) / distance * width;
  polygon(ctx, [
    [a[0] - offsetX * .62, a[1] - offsetY * .62],
    [a[0] + offsetX, a[1] + offsetY],
    [b[0] + offsetX * .76, b[1] + offsetY * .76],
    [b[0] - offsetX * .54, b[1] - offsetY * .54],
  ], gradient(ctx, a, b, armor.metal, armor.dark), armor.rim);
}

function seam(ctx: CanvasRenderingContext2D, points: readonly [Point, Point, ...Point[]], color: string, thickness = 1) {
  ctx.beginPath();
  ctx.moveTo(...points[0]);
  for (const point of points.slice(1)) ctx.lineTo(...point);
  ctx.strokeStyle = color;
  ctx.lineWidth = thickness;
  ctx.stroke();
}

function fitting(ctx: CanvasRenderingContext2D, [x, y]: Point, radius: number, armor: Armor) {
  const metal = ctx.createRadialGradient(x - 2, y - 3, 0, x, y, radius);
  metal.addColorStop(0, armor.metal);
  metal.addColorStop(.8, armor.dark);
  metal.addColorStop(1, armor.rim);
  ctx.fillStyle = metal;
  ctx.beginPath();
  ctx.arc(x, y, radius, 0, Math.PI * 2);
  ctx.fill();
}

function drawScoutBody(ctx: CanvasRenderingContext2D, armor: Armor) {
  polygon(ctx, [[-25, 47], [0, 40], [27, 52], [26, 73], [12, 89], [5, 109],
    [-17, 115], [-37, 105], [-27, 84], [-38, 63]],
  gradient(ctx, [-32, 45], [20, 105], armor.metal, armor.dark), armor.rim);
  polygon(ctx, [[-19, 59], [-5, 50], [17, 53], [21, 67], [7, 79], [-13, 84], [-24, 75]],
    gradient(ctx, [-13, 50], [14, 79], "#847991", "#261d36"), "#9685b4");
  polygon(ctx, [[-25, 83], [-12, 87], [11, 80], [5, 91], [-17, 98], [-29, 94]], "#2c233d", "#5a4b72");
  polygon(ctx, [[-27, 95], [-12, 99], [7, 94], [1, 104], [-15, 111], [-34, 104]], "#3f3552", "#847399");
  polygon(ctx, [[-37, 55], [-24, 51], [-20, 63], [-28, 72], [-41, 72], [-47, 64]],
    gradient(ctx, [-43, 51], [-23, 74], "#a69ab0", "#42364f"), "#ad9dbb");
  fitting(ctx, [-31, 64], 6.8, armor);
  seam(ctx, [[-39, 56], [-33, 54], [-27, 56]], "#dfc3e276", 1.5);

  ctx.save();
  ctx.shadowColor = armor.light;
  ctx.shadowBlur = 9;
  ctx.strokeStyle = armor.light;
  ctx.lineWidth = 1.25;
  ctx.beginPath();
  ctx.ellipse(5, 66, 7, 8.6, .36, 0, Math.PI * 2);
  ctx.stroke();
  seam(ctx, [[1, 70], [6, 61], [8, 69], [3, 67]], armor.light, 1.35);
  ctx.restore();
}

function drawScoutHelmet(ctx: CanvasRenderingContext2D, armor: Armor) {
  polygon(ctx, [[3, 40], [6, 23], [16, 11], [29, 5], [45, 8], [55, 15], [62, 24],
    [55, 35], [42, 39], [32, 48], [17, 49], [6, 45]],
  gradient(ctx, [16, 5], [48, 49], "#9996b0", "#191625"), "#b6a9bd");
  polygon(ctx, [[19, 12], [31, 8], [45, 11], [54, 17], [41, 16], [29, 18], [16, 25]], "#6e657e");
  polygon(ctx, [[19, 26], [29, 18], [43, 16], [54, 19], [59, 24], [51, 32], [35, 34], [24, 33]],
    gradient(ctx, [24, 16], [50, 34], "#171020", "#5c236d"), "#ab7fb5");
  polygon(ctx, [[15, 33], [25, 34], [34, 40], [30, 47], [18, 47], [12, 43]], "#302a40", "#91849e");
  fitting(ctx, [17, 32], 7, armor);
  ctx.save();
  ctx.shadowColor = armor.light;
  ctx.shadowBlur = 11;
  seam(ctx, [[29, 24], [43, 21], [54, 24]], armor.light, 2.8);
  seam(ctx, [[43, 22], [53, 24]], "#ffe4fd", 1.3);
  ctx.restore();
}

function drawRunnerJacket(ctx: CanvasRenderingContext2D) {
  const cloth = gradient(ctx, [-42, 42], [20, 115], "#4b4559", "#0d0c17");
  ctx.beginPath();
  ctx.moveTo(20, 45);
  ctx.bezierCurveTo(4, 37, -19, 39, -30, 51);
  ctx.bezierCurveTo(-42, 63, -39, 76, -47, 100);
  ctx.quadraticCurveTo(-23, 117, -2, 111);
  ctx.bezierCurveTo(3, 96, 10, 80, 26, 67);
  ctx.quadraticCurveTo(31, 53, 20, 45);
  ctx.fillStyle = cloth;
  ctx.fill();
  ctx.strokeStyle = "#655674";
  ctx.lineWidth = 1.1;
  ctx.stroke();
  polygon(ctx, [[-30, 52], [-18, 46], [-17, 60], [-27, 81], [-37, 88], [-42, 78], [-37, 62]],
    gradient(ctx, [-39, 49], [-22, 84], "#524963", "#181523"), "#665773");
  seam(ctx, [[-38, 75], [-27, 72], [-24, 60]], "#362b43", 2);
  seam(ctx, [[-17, 52], [-13, 65], [-25, 88], [-30, 103]], "#84709180", 2.4);
  seam(ctx, [[7, 51], [13, 62], [4, 81], [-2, 103]], "#7c698c65", 1.2);
  seam(ctx, [[-38, 101], [-23, 105], [-9, 105]], "#91769b57", 1.4);
}

function drawHood(ctx: CanvasRenderingContext2D) {
  ctx.beginPath();
  ctx.moveTo(7, 45);
  ctx.bezierCurveTo(3, 35, 13, 18, 23, 12);
  ctx.bezierCurveTo(35, 3, 52, 8, 58, 22);
  ctx.quadraticCurveTo(62, 28, 57, 34);
  ctx.lineTo(45, 44);
  ctx.quadraticCurveTo(27, 52, 7, 45);
  ctx.fillStyle = gradient(ctx, [21, 9], [44, 49], "#4d4761", "#0d0b17");
  ctx.fill();
  ctx.strokeStyle = "#746687";
  ctx.lineWidth = 1.25;
  ctx.stroke();
  polygon(ctx, [[35, 18], [46, 17], [57, 24], [55, 31], [47, 37], [41, 45], [32, 39], [30, 30]],
    gradient(ctx, [50, 18], [36, 43], "#151321", "#070710"));
  seam(ctx, [[18, 32], [25, 21], [36, 15], [47, 15], [54, 22]], "#8c7d9c88", 1.5);
  seam(ctx, [[9, 43], [21, 40], [29, 42], [38, 47]], "#645477", 1.6);
}

function runnerPose(x: number, floor: number, size: number, phase: number, stride = 1) {
  const leg = (angle: number, hip: Point): Leg => {
    const thigh = Math.sin(angle) * .92 * stride + .16;
    const knee = turn(hip, 52, thigh);
    const ankle = turn(knee, 49, thigh - .20 - Math.max(0, -Math.cos(angle)) * 1.02);
    return { hip, knee, ankle };
  };
  const near = leg(phase, [-9, 105]);
  const far = leg(phase + Math.PI, [-21, 105]);
  const sole = Math.max(near.ankle[1], far.ankle[1]) + 8;
  const lift = Math.abs(Math.sin(phase * 2)) * 4;
  return { x, y: floor - (sole + lift) * size, size, phase, near, far };
}

function drawRunner(ctx: CanvasRenderingContext2D, pose: ReturnType<typeof runnerPose>, armored: boolean) {
  const armor = armored ? scout : runner;
  const { x, y, size, phase, near, far } = pose;
  const shoulder: Point = [12, 55];
  ctx.save();
  ctx.translate(x, y);
  ctx.scale(size, size);

  const leg = ({ hip, knee, ankle }: Leg) => {
    plate(ctx, hip, knee, 15, armor);
    plate(ctx, knee, ankle, 10.5, armor);
    if (armored) {
      fitting(ctx, knee, 9.4, armor);
      seam(ctx, [[knee[0] + 4, knee[1] + 8], [ankle[0] + 4, ankle[1] - 9]], "#ca9bef94", 2);
      seam(ctx, [[hip[0] - 4, hip[1] + 8], [knee[0] - 4, knee[1] - 10]], "#a693b7ac", 1.8);
    } else {
      seam(ctx, [[hip[0] + 8, hip[1] + 6], [knee[0] + 7, knee[1] - 3], [ankle[0] + 5, ankle[1] - 5]], "#665772a0");
      seam(ctx, [[knee[0] - 6, knee[1] + 1], [knee[0] + 2, knee[1] + 5], [knee[0] + 8, knee[1] + 3]], "#281f38", 2);
    }
    polygon(ctx, [[ankle[0] - 6, ankle[1] - 7], [ankle[0] + 6, ankle[1] - 3],
      [ankle[0] + 19, ankle[1] + 1], [ankle[0] + 17, ankle[1] + 7], [ankle[0] - 7, ankle[1] + 8]],
    armor.dark, armor.rim);
    seam(ctx, [[ankle[0] - 5, ankle[1] + 6], [ankle[0] + 7, ankle[1] + 5], [ankle[0] + 17, ankle[1] + 5]],
      armored ? "#cf9fe0" : "#62556e", 1.7);
  };

  const arm = (angle: number, far: boolean) => {
    const start: Point = [shoulder[0] + (far ? 9 : -6), shoulder[1] + 1];
    const swing = Math.sin(angle) * .92 + .10;
    const elbow = turn(start, 35, swing);
    const fist = turn(elbow, 31, swing + 1.32);
    plate(ctx, start, elbow, 10, armor);
    plate(ctx, elbow, fist, 7.5, armor);
    if (armored) {
      fitting(ctx, elbow, 6.7, armor);
      seam(ctx, [[elbow[0] + 3, elbow[1] - 4], [fist[0] - 4, fist[1] - 4]], "#b682d0", 1.5);
    } else {
      seam(ctx, [[start[0] - 5, start[1] + 5], [elbow[0] - 5, elbow[1] - 1], [fist[0] - 5, fist[1] + 2]], "#7662858c");
    }
    polygon(ctx, [[fist[0] - 6, fist[1] - 5], [fist[0] + 6, fist[1] - 6],
      [fist[0] + 7, fist[1] + 5], [fist[0] - 5, fist[1] + 6]], armor.dark, armor.rim);
  };

  ctx.globalAlpha = .57;
  leg(far);
  arm(phase, true);
  ctx.globalAlpha = 1;
  leg(near);

  if (armored) drawScoutBody(ctx, armor);
  else drawRunnerJacket(ctx);
  arm(phase + Math.PI, false);
  if (armored) drawScoutHelmet(ctx, armor);
  else drawHood(ctx);
  ctx.restore();
}

function drawScan(ctx: CanvasRenderingContext2D, time: number, origin: Point, target: Point) {
  const pulse = .72 + .28 * Math.sin(time * 4);
  ctx.globalAlpha = pulse;
  polygon(ctx, [origin, [target[0] + 42, target[1] - 54], [target[0] + 42, target[1] + 64]],
    gradient(ctx, origin, [target[0] + 42, target[1]], "#f67cff9c", "#b552f419"));
  const left = target[0] - 48;
  const top = target[1] - 65;
  ctx.strokeStyle = "#f447d9";
  ctx.lineWidth = 2;
  ctx.shadowColor = "#ed4cf9";
  ctx.shadowBlur = 9;
  for (const [dx, dy] of [[0, 0], [96, 0], [0, 125], [96, 125]] as const) {
    ctx.beginPath();
    ctx.moveTo(left + dx + (dx === 0 ? 12 : -12), top + dy);
    ctx.lineTo(left + dx, top + dy);
    ctx.lineTo(left + dx, top + dy + (dy === 0 ? 12 : -12));
    ctx.stroke();
  }
  ctx.shadowBlur = 0;
  ctx.fillStyle = gradient(ctx, [left, 0], [left + 96, 0], "#e474ff00", "#e474ff94");
  ctx.fillRect(left, top + 9 + (time * 62) % 104, 96, 1.5);
  ctx.globalAlpha = 1;
}

export function drawLandingChase(ctx: CanvasRenderingContext2D, time: number, pan: number, earth?: EarthSurface) {
  ctx.fillStyle = gradient(ctx, [0, 0], [chaseWidth, chaseHeight], "#090a18", "#1f1034");
  ctx.fillRect(0, 0, chaseWidth, chaseHeight);
  for (const star of stars) {
    ctx.globalAlpha = star.strength;
    ctx.fillStyle = "#dbcdff";
    ctx.fillRect(star.x, star.y, star.size, star.size);
  }
  ctx.globalAlpha = 1;
  drawChaseEarth(ctx, time, pan, earth);
  drawTrack(ctx, time);

  const lead = runnerPose(548 + Math.sin(time * 1.23) * 19 + pan * 19, 428, 1.16, time * 11.4 + 2.2, 1.18);
  const trail = runnerPose(192 + Math.sin(time * 1.15 + .7) * 14 + pan * 29, 419, 1.23, time * 10.75 + 1.4);
  drawScan(ctx, time, [trail.x + 50 * trail.size, trail.y + 23 * trail.size], [lead.x + 11, lead.y + 82]);
  drawRunner(ctx, trail, true);
  drawRunner(ctx, lead, false);
}
