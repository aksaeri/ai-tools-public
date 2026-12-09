#!/usr/bin/env node
// Caption files from a narration timeline. narrate.js already writes these on
// every run; use this to remake them, or to make them for a timeline from
// somewhere else (any narration.json with lines of { text, start, end, words }).
//
//   node captions.js audio/narration.json [--out-dir out] [--dry-run]
//
// Writes captions.vtt and captions.srt into --out-dir (default: the folder the
// narration.json is in). A line's "caption", if it has one, is shown as written;
// otherwise its text is turned back into reading form ("A I" -> "AI",
// "twenty twenty-seven" -> "2027").

import fs from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";

import { allCues, toVtt, toSrt } from "./lib/captions.js";

const USAGE = "Usage: node captions.js audio/narration.json [--out-dir dir] [--dry-run]";

export function parseArgs(argv) {
  const a = { manifest: null, outDir: null, dryRun: false };
  const args = argv.slice(2);
  for (let i = 0; i < args.length; i++) {
    const k = args[i];
    if (k === "--out-dir") {
      if (i + 1 >= args.length) throw new Error(`--out-dir needs a value.\n${USAGE}`);
      a.outDir = args[++i];
    } else if (k === "--dry-run") a.dryRun = true;
    else if (k.startsWith("--")) throw new Error(`Unknown option "${k}".\n${USAGE}`);
    else if (!a.manifest) a.manifest = k;
    else throw new Error(`Unexpected argument "${k}".\n${USAGE}`);
  }
  if (!a.manifest) throw new Error(`No narration.json given.\n${USAGE}`);
  return a;
}

// Write captions.vtt and captions.srt for a list of timed lines. -> { vtt, srt, cues }
export function writeCaptions(lines, outDir) {
  const cues = allCues(lines);
  fs.mkdirSync(outDir, { recursive: true });
  const vtt = path.join(outDir, "captions.vtt");
  const srt = path.join(outDir, "captions.srt");
  fs.writeFileSync(vtt, toVtt(cues), "utf-8");
  fs.writeFileSync(srt, toSrt(cues), "utf-8");
  return { vtt, srt, cues: cues.length };
}

function main() {
  const a = parseArgs(process.argv);
  if (!fs.existsSync(a.manifest)) throw new Error(`Not found: ${a.manifest}`);
  const data = JSON.parse(fs.readFileSync(a.manifest, "utf-8"));
  if (data.incomplete) throw new Error("This narration.json is from a run that didn't finish. Run narrate.js again first.");
  const lines = data.lines || data;
  if (!Array.isArray(lines) || !lines.length) throw new Error("No lines in that file.");
  if (a.dryRun) {
    process.stdout.write(toVtt(allCues(lines)));
    return;
  }
  const r = writeCaptions(lines, path.resolve(a.outDir || path.dirname(a.manifest)));
  console.log(JSON.stringify({ success: true, vtt: r.vtt, srt: r.srt, cues: r.cues }, null, 2));
}

if (process.argv[1] && import.meta.url === pathToFileURL(path.resolve(process.argv[1])).href) {
  try {
    main();
  } catch (err) {
    console.error(JSON.stringify({ success: false, error: err.message }, null, 2));
    process.exit(1);
  }
}
