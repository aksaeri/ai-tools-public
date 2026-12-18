#!/usr/bin/env node
// Rebuild this video after a change, in one command:
//   node rebuild.mjs            narrate (only new or changed lines cost anything), check the layout,
//                              render, then a poster frame, a contact sheet and the caption file
//   node rebuild.mjs --dry-run  say what narration would make and cost; change nothing
//
// Set the values below once for the video, so every rebuild narrates the same
// way. (A different --style or --model makes narrate.js voice every line again.)

import { spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const NAME = "video"; // out/NAME.mp4, out/NAME.jpg (poster), out/NAME.vtt (captions)
const SCRIPT = "script.txt"; // or script.json
const NARRATE = ["--voice", "pool", "--style", "warm, clear, lively pace"]; // add "--start", "1.0", "--model", "lite", ...
const TAG = null; // a label for the usage log, such as "my-project/intro"
const POSTER_AT = "end-1.5"; // the poster frame: seconds ("6.2"), or a narration time ("n04.end+0.8", "end-1.5")
const SHEET_EVERY = 2; // seconds between frames on the contact sheet

const HERE = path.dirname(fileURLToPath(import.meta.url));
const SCRIPTS = process.env.GENERATE_VIDEO_SCRIPTS || path.join(os.homedir(), ".claude", "skills", "generate-video", "scripts");
const dry = process.argv.includes("--dry-run");

function run(script, args, { show = true } = {}) {
  const r = spawnSync(process.execPath, [path.join(SCRIPTS, script), ...args], { cwd: HERE, encoding: "utf-8", maxBuffer: 64 * 1024 * 1024 });
  if (r.status !== 0) {
    process.stderr.write(r.stderr || r.stdout);
    process.exit(1);
  }
  const text = r.stdout.trim();
  let json = null;
  try { json = JSON.parse(text); } catch { /* --check prints text */ }
  if (show && !json) console.log(text);
  return json;
}

// "6.2", "n04", "n04.end+0.8" or "end-1.5" -> seconds, from audio/narration.json.
function seconds(expr, narration) {
  const m = String(expr).trim().match(/^(?:(n[\w-]+?)(\.end)?|(end)|([0-9.]+))\s*(?:([+-])\s*([0-9.]+))?$/);
  if (!m) throw new Error(`Can't read the poster time "${expr}".`);
  let t;
  if (m[4]) t = Number(m[4]);
  else if (m[3]) t = narration.total;
  else {
    const line = narration.lines.find((l) => `n${l.id}` === m[1]);
    if (!line) throw new Error(`No narration line ${m[1]} for the poster time.`);
    t = m[2] ? line.end : line.start;
  }
  return Math.max(0, t + (m[5] === "-" ? -1 : 1) * Number(m[6] || 0));
}

const narrateArgs = [SCRIPT, "--out-dir", "audio", ...NARRATE, ...(TAG ? ["--tag", TAG] : [])];
if (dry) {
  console.log(JSON.stringify(run("narrate.js", [...narrateArgs, "--dry-run"]), null, 2));
  process.exit(0);
}

const n = run("narrate.js", narrateArgs);
console.log(`narration: ${n.generated} made, ${n.moved} moved, ${n.unchanged} unchanged, ends at ${n.narration_ends_at} s, $${n.cost_usd}`);
if (n.check_these_lines) console.log("check these lines:", JSON.stringify(n.check_these_lines, null, 2));

console.log("\nlayout check:");
run("render.js", ["comp.html", "--check"]);

fs.mkdirSync(path.join(HERE, "out"), { recursive: true });
const v = run("render.js", ["comp.html", "--out", `out/${NAME}.mp4`]);
console.log(`\nrendered out/${NAME}.mp4: ${v.seconds} s, ${v.size_mb} MB`);
if (v.sound) console.log("sound:", JSON.stringify(v.sound));
if (v.page_errors) console.log("page errors:", v.page_errors);

const narration = JSON.parse(fs.readFileSync(path.join(HERE, "audio", "narration.json"), "utf-8"));
const at = Math.min(seconds(POSTER_AT, narration), v.seconds - 0.05);
run("render.js", ["comp.html", "--frame", String(at), "--out", `out/${NAME}-poster.png`], { show: false });
const jpg = spawnSync("ffmpeg", ["-y", "-v", "error", "-i", `out/${NAME}-poster.png`, "-q:v", "2", `out/${NAME}.jpg`], { cwd: HERE });
if (jpg.status === 0) fs.rmSync(path.join(HERE, "out", `${NAME}-poster.png`));
run("render.js", [`out/${NAME}.mp4`, "--sheet", `every=${SHEET_EVERY}`, "--out", "out/final-sheet.jpg"], { show: false });
fs.copyFileSync(path.join(HERE, "audio", "captions.vtt"), path.join(HERE, "out", `${NAME}.vtt`));

console.log(`\ndone: out/${NAME}.mp4, out/${NAME}.${jpg.status === 0 ? "jpg" : "-poster.png"} (poster at ${at.toFixed(2)} s), out/${NAME}.vtt, out/final-sheet.jpg`);
console.log("Look at out/final-sheet.jpg before calling it finished.");
