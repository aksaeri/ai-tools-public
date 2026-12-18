#!/usr/bin/env node
// Make a short from a generated clip: the clip runs to a chosen moment and
// freezes there, a title card slams in over the frozen picture with a tagline
// ribbon and a sting, a white flash covers the cut, and the video ends on its
// own first frame, so it loops cleanly in a feed. 2.9 seconds of end card.
//
//   node short.js clip.mp4 --freeze 11.5 --title "CYBER PARTY" --tagline "KEEP A LITTLE MYSTERY." --out-dir spot01
//        [--title-y 0] [--ribbon-y 1096] [--glints '[[587,78,7]]'] [--dry-run]
//
// Writes spot01/short.html (the composition: edit its settings and colours
// freely), opening.jpg (the clip's first frame), sting.wav and a copy of the
// clip. Then: node render.js spot01/short.html --out spot01/short.mp4
//
// --freeze: seconds into the clip, after the last word and the joke have
//           landed. Find it with: render.js clip.mp4 --strip 9:12 --out strip.jpg
// --title:  one or two lines, split at the first space ("CYBER PARTY"), or at
//           "|" ("BIG|NEWS DAY"). Keep each line short: every line is stretched
//           to the same box.
// --tagline: optional ribbon text, 42 characters at most; under about 26 reads
//           best on a phone.
// Positions are in a 720 x 1280 design frame, scaled to the clip's real size.
// --title-y moves the title down (or up, negative); --ribbon-y sets the ribbon's
// centre (default 1096, near the bottom).

import fs from "node:fs";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { fileURLToPath, pathToFileURL } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const TEMPLATE = path.join(HERE, "..", "assets", "short", "short.html");
const END_FRAMES = 69; // the end card's length at 24 frames a second
const USAGE =
  'Usage: node short.js clip.mp4 --freeze 11.5 --title "CYBER PARTY" [--tagline "TEXT"] --out-dir dir ' +
  "[--title-y 0] [--ribbon-y 1096] [--glints '[[x,y,frame],...]'] [--dry-run]";

export function parseArgs(argv) {
  const a = { clip: null, freeze: null, title: null, tagline: "", outDir: null, titleY: 0, ribbonY: 1096, glints: null, dryRun: false };
  const args = argv.slice(2);
  for (let i = 0; i < args.length; i++) {
    const k = args[i];
    const next = () => {
      if (i + 1 >= args.length) throw new Error(`${k} needs a value.\n${USAGE}`);
      return args[++i];
    };
    const num = (v) => {
      const n = Number(v);
      if (!Number.isFinite(n)) throw new Error(`${k} needs a number.\n${USAGE}`);
      return n;
    };
    if (k === "--freeze") a.freeze = num(next());
    else if (k === "--title") a.title = next();
    else if (k === "--tagline") a.tagline = next();
    else if (k === "--out-dir") a.outDir = next();
    else if (k === "--title-y") a.titleY = num(next());
    else if (k === "--ribbon-y") a.ribbonY = num(next());
    else if (k === "--glints") {
      a.glints = JSON.parse(next());
      if (!Array.isArray(a.glints) || a.glints.some((g) => !Array.isArray(g) || g.length !== 3)) throw new Error("--glints needs a JSON list of [x, y, frame].");
    } else if (k === "--dry-run") a.dryRun = true;
    else if (k.startsWith("--")) throw new Error(`Unknown option "${k}".\n${USAGE}`);
    else if (!a.clip) a.clip = k;
    else throw new Error(`Unexpected argument "${k}".\n${USAGE}`);
  }
  if (!a.clip) throw new Error(`No clip given.\n${USAGE}`);
  if (!(a.freeze > 0)) throw new Error(`--freeze needs the time, in seconds, to hold.\n${USAGE}`);
  if (!a.title || !a.title.trim()) throw new Error(`--title is needed.\n${USAGE}`);
  if (a.tagline.length > 42) throw new Error("--tagline: 42 characters at most, so it fits the ribbon.");
  if (!a.outDir) throw new Error(`--out-dir is needed.\n${USAGE}`);
  return a;
}

// "CYBER PARTY" -> ["CYBER", "PARTY"]; "BIG|NEWS DAY" -> ["BIG", "NEWS DAY"]; one word stays one line.
export function titleLines(title) {
  const t = title.trim();
  if (t.includes("|")) return t.split("|").map((s) => s.trim()).filter(Boolean).slice(0, 2);
  const i = t.indexOf(" ");
  return i < 0 ? [t] : [t.slice(0, i), t.slice(i + 1).trim()];
}

// Where each line lands, in the 720 x 1280 frame: two lines as in the original
// design (centres 143 and 290, the second four frames later); one line at 200.
export function wordSpots(lines, titleY = 0) {
  if (lines.length === 1) return [[lines[0], 357, 200 + titleY, 0]];
  return [[lines[0], 353, 143 + titleY, 0], [lines[1], 365, 290 + titleY, 4]];
}

function probe(file) {
  const r = spawnSync("ffprobe", ["-v", "error", "-show_streams", "-show_format", "-of", "json", file], { encoding: "utf-8" });
  if (r.status !== 0) throw new Error(`Can't read ${file}: ${(r.stderr || "").trim().slice(0, 200)}`);
  const j = JSON.parse(r.stdout);
  const v = j.streams.find((s) => s.codec_type === "video");
  if (!v) throw new Error(`${file} has no picture.`);
  const [n, d] = String(v.r_frame_rate || "24/1").split("/").map(Number);
  return { width: v.width, height: v.height, fps: d ? n / d : 24, duration: Number(j.format.duration), audio: j.streams.some((s) => s.codec_type === "audio") };
}

export function fill(template, values) {
  return template.replace(/\{\{(\w+)\}\}/g, (m, k) => {
    if (!(k in values)) throw new Error(`Template value ${k} is missing.`);
    return String(values[k]);
  });
}

function main() {
  const a = parseArgs(process.argv);
  if (!fs.existsSync(a.clip)) throw new Error(`Clip not found: ${a.clip}`);
  const info = probe(a.clip);
  if (a.freeze > info.duration - 0.04) throw new Error(`--freeze ${a.freeze} is past the end of the clip (${info.duration.toFixed(2)} s).`);
  const fps = Math.round(info.fps) || 24;
  const freeze = Math.round(a.freeze * fps) / fps; // on a frame
  const lines = titleLines(a.title);
  const glints = a.glints ?? [[587, 78, 7], [100, 352, 17], [566, 216, 52]];
  const duration = Math.round((freeze + END_FRAMES / 24) * 1000) / 1000;
  const outDir = path.resolve(a.outDir);
  const clipName = "clip" + (path.extname(a.clip) || ".mp4");
  const plan = {
    clip: path.resolve(a.clip), width: info.width, height: info.height, fps, freeze, duration,
    title: lines, tagline: a.tagline || null, out_dir: outDir,
    ...(info.width / info.height > 0.6 ? { note: "This clip isn't vertical. The end card is laid out for 9:16; check the frames." } : {}),
    ...(a.tagline.length > 26 ? { tagline_note: `The tagline is ${a.tagline.length} characters; past about 26 its letters are squeezed and hard to read on a phone.` } : {}),
  };
  if (a.dryRun) {
    console.log(JSON.stringify({ dry_run: true, ...plan }, null, 2));
    return;
  }
  fs.mkdirSync(outDir, { recursive: true });
  fs.copyFileSync(a.clip, path.join(outDir, clipName));
  const ff = (args, what) => {
    const r = spawnSync("ffmpeg", ["-v", "error", "-y", ...args], { encoding: "utf-8" });
    if (r.status !== 0) throw new Error(`ffmpeg failed (${what}): ${(r.stderr || "").slice(-300)}`);
  };
  ff(["-i", a.clip, "-frames:v", "1", "-q:v", "2", path.join(outDir, "opening.jpg")], "opening frame");
  const sting = spawnSync(process.execPath, [path.join(HERE, "sfx.js"), "make", "sting", "--out", path.join(outDir, "sting.wav")], { encoding: "utf-8" });
  if (sting.status !== 0) throw new Error(`Couldn't make the sting: ${sting.stderr.slice(-300)}`);
  const html = fill(fs.readFileSync(TEMPLATE, "utf-8"), {
    W: info.width, H: info.height, FPS: fps, DURATION: duration, K: (info.width / 720).toFixed(6),
    TITLE_TEXT: lines.join(" "), CLIP: clipName, FREEZE: freeze, MUTED: info.audio ? "" : " muted",
    WORDS: JSON.stringify(wordSpots(lines, a.titleY)), TAGLINE: JSON.stringify(a.tagline), RIBBON_Y: a.ribbonY,
    GLINTS: JSON.stringify(glints),
  });
  fs.writeFileSync(path.join(outDir, "short.html"), html, "utf-8");
  const render = `node ${path.join(HERE, "render.js")} ${path.join(outDir, "short.html")}`;
  console.log(JSON.stringify({
    success: true, ...plan, composition: path.join(outDir, "short.html"),
    next: [`${render} --frame ${(freeze + 17 / 24).toFixed(3)} --out ${path.join(outDir, "title.png")}   (the title frame: check faces and props are clear)`,
      `${render} --out ${path.join(outDir, "short.mp4")}`],
  }, null, 2));
}

if (process.argv[1] && import.meta.url === pathToFileURL(path.resolve(process.argv[1])).href) {
  try {
    main();
  } catch (err) {
    console.error(JSON.stringify({ success: false, error: err.message }, null, 2));
    process.exit(1);
  }
}
