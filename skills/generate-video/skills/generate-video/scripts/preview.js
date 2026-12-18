#!/usr/bin/env node
// Watch a composition in the browser without rendering it: play it with sound,
// drag through it, step frame by frame, and save the frame you are looking at
// as a PNG. Useful for review rounds; render the mp4 only for the final.
//
//   node preview.js comp.html [--port 8790] [--host 127.0.0.1]
//        [--captions captions.vtt|off] [--circle 1640,800,240] [--overlay overlay.js] [--root dir]
//
// Prints one JSON line with the address, then serves until stopped (Ctrl-C).
// The page uses the same controlled clock as render.js, so what it shows is
// what the render will show. Edit the composition and press Reload (or R).
//
//   --captions   a WebVTT file drawn over the picture, as a player would show it.
//                Default: captions.vtt from narrate.js, if there is one beside the
//                composition or in its audio folder. Off by default when the
//                composition draws its own captions (#captions).
//   --circle     a placeholder circle at x,y (its centre) with diameter d, in the
//                composition's pixels: where a picture-in-picture speaker will go.
//   --overlay    a script for your own layer over the picture. It sets
//                window.previewOverlay = { draw(layer, t, meta) {} }, called on every
//                frame shown, with layer a <div> the size of the composition.
//   --root       the folder served (default: the composition's folder). Widen it
//                when the composition loads files from folders above its own.
//   --host       127.0.0.1 by default: only this computer. 0.0.0.0 to reach it
//                from other devices on your network.
//
// Keys: Space plays or pauses; Left and Right step a frame (with Shift, a
// second); F saves the frame; R reloads the composition.
// Saved frames go to frames/ beside the composition, named by their time.

import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import { spawn } from "node:child_process";
import { fileURLToPath, pathToFileURL } from "node:url";

import { VIRTUAL_TIME } from "./lib/virtual-time.js";
import { parseVtt } from "./lib/captions.js";
import { readMeta } from "./render.js";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const USAGE =
  "Usage: node preview.js comp.html [--port 8790] [--host 127.0.0.1] [--captions file.vtt|off] [--circle x,y,d] [--overlay file.js] [--root dir]";

export function parseArgs(argv) {
  const a = { comp: null, port: 8790, host: "127.0.0.1", captions: null, circle: null, overlay: null, root: null };
  const args = argv.slice(2);
  for (let i = 0; i < args.length; i++) {
    const k = args[i];
    const next = () => {
      if (i + 1 >= args.length) throw new Error(`${k} needs a value.\n${USAGE}`);
      return args[++i];
    };
    if (k === "--port") a.port = Number(next());
    else if (k === "--host") a.host = next();
    else if (k === "--captions") a.captions = next();
    else if (k === "--overlay") a.overlay = next();
    else if (k === "--root") a.root = next();
    else if (k === "--circle") {
      const v = next().split(",").map(Number);
      if (v.length !== 3 || v.some((x) => !Number.isFinite(x)) || !(v[2] > 0)) throw new Error('--circle needs "x,y,diameter" in pixels, such as 1640,800,240');
      a.circle = { x: v[0], y: v[1], d: v[2] };
    } else if (k.startsWith("--")) throw new Error(`Unknown option "${k}".\n${USAGE}`);
    else if (!a.comp) a.comp = k;
    else throw new Error(`Unexpected argument "${k}".\n${USAGE}`);
  }
  if (!a.comp) throw new Error(`No composition file given.\n${USAGE}`);
  if (!(a.port > 0 && a.port < 65536)) throw new Error("--port needs a number between 1 and 65535.");
  return a;
}

// Runs inside the composition, after the controlled clock and before the page's own scripts.
const BRIDGE = `(() => {
  const vt = window.__vt;
  let frame = -1; // the last frame stepped to
  const sync = (v, t) => {
    const start = parseFloat(v.dataset.start || "0"), rate = parseFloat(v.dataset.rate || "1");
    const end = v.dataset.end !== undefined ? parseFloat(v.dataset.end) : Infinity;
    const dur = Number.isFinite(v.duration) ? v.duration : 0;
    let local = (Math.min(t, end) - start) * rate;
    if (v.loop && dur) local = ((local % dur) + dur) % dur;
    return Math.max(0, dur ? Math.min(local, dur - 0.001) : local);
  };
  window.__preview = {
    ready: () => vt.ready(),
    get frame() { return frame; },
    duration: () => window.VIDEO_DURATION || null,
    ownCaptions: () => !!document.getElementById("captions"),
    errors: () => vt.errors.slice(),
    // Exact: every frame stepped, videos seeked, then painted. Only moves forward.
    async seek(f, fps) {
      if (f < frame) return false;
      if (f > frame) { await vt.runTo(f, fps, frame + 1); frame = f; }
      return true;
    },
    // Real time: step to the frame without waiting on video seeks; videos play along, muted.
    async advance(f, fps, playing) {
      for (let k = frame + 1; k <= f; k++) await vt.step((k * 1000) / fps, false);
      frame = Math.max(frame, f);
      const t = (frame) / fps;
      for (const v of document.querySelectorAll("video")) {
        v.muted = true;
        const want = sync(v, t);
        const started = t >= parseFloat(v.dataset.start || "0") && !(t >= parseFloat(v.dataset.end ?? "Infinity"));
        if (Math.abs(v.currentTime - want) > 0.25) v.currentTime = want;
        if (playing && started && v.paused) v.play().catch(() => {});
        if ((!playing || !started) && !v.paused) v.pause();
      }
    },
    // Sound the page declares, for the preview to play itself.
    sound() {
      const out = [];
      for (const a of document.querySelectorAll("audio")) {
        const src = a.currentSrc || a.src;
        if (src) out.push({ src, start: parseFloat(a.dataset.start || "0"), end: parseFloat(a.dataset.end ?? "Infinity"), volume: parseFloat(a.dataset.volume || "1"), role: a.dataset.role || "effect", loop: a.loop || a.hasAttribute("data-loop") });
      }
      for (const v of document.querySelectorAll("video")) {
        const src = v.currentSrc || v.src;
        if (src && !v.hasAttribute("muted")) out.push({ src, start: parseFloat(v.dataset.start || "0"), end: parseFloat(v.dataset.end ?? "Infinity"), volume: parseFloat(v.dataset.volume || "1"), role: "clip", rate: parseFloat(v.dataset.rate || "1"), loop: v.loop });
      }
      return out;
    },
  };
})();`;

export function injectClock(html) {
  const tag = `<script>${VIRTUAL_TIME}\n${BRIDGE}</script>`;
  const m = html.match(/<head\b[^>]*>/i) || html.match(/<html\b[^>]*>/i);
  if (!m) return tag + html;
  const at = m.index + m[0].length;
  return html.slice(0, at) + tag + html.slice(at);
}

// The caption file to draw: asked for, or narrate.js's beside the composition.
export function findCaptions(compPath, asked) {
  if (asked === "off") return null;
  if (asked) return path.resolve(asked);
  const dir = path.dirname(compPath);
  const html = fs.readFileSync(compPath, "utf-8");
  const audioDir = (html.match(/<html\b[^>]*data-audio-dir\s*=\s*["']([^"']+)["']/i) || [])[1] || "audio";
  for (const f of [path.join(dir, audioDir, "captions.vtt"), path.join(dir, "captions.vtt")]) if (fs.existsSync(f)) return f;
  return null;
}

const TYPES = {
  ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".mjs": "text/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8", ".json": "application/json", ".svg": "image/svg+xml", ".png": "image/png",
  ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif", ".avif": "image/avif",
  ".mp4": "video/mp4", ".webm": "video/webm", ".mov": "video/quicktime", ".wav": "audio/wav", ".mp3": "audio/mpeg",
  ".m4a": "audio/mp4", ".ogg": "audio/ogg", ".woff": "font/woff", ".woff2": "font/woff2", ".ttf": "font/ttf", ".otf": "font/otf",
  ".vtt": "text/vtt; charset=utf-8", ".txt": "text/plain; charset=utf-8",
};

// A file, with byte ranges (so the browser can seek in video and sound).
function sendFile(req, res, file, body = null) {
  const type = TYPES[path.extname(file).toLowerCase()] || "application/octet-stream";
  const headers = { "Content-Type": type, "Cache-Control": "no-store", "Accept-Ranges": "bytes" };
  if (body !== null) {
    res.writeHead(200, { ...headers, "Content-Length": Buffer.byteLength(body) });
    return res.end(body);
  }
  const size = fs.statSync(file).size;
  const range = /^bytes=(\d*)-(\d*)$/.exec(req.headers.range || "");
  if (range && size > 0) {
    let start = range[1] === "" ? Math.max(0, size - Number(range[2])) : Number(range[1]);
    let end = range[1] !== "" && range[2] !== "" ? Math.min(Number(range[2]), size - 1) : size - 1;
    if (start > end || start >= size) { res.writeHead(416, { "Content-Range": `bytes */${size}` }); return res.end(); }
    res.writeHead(206, { ...headers, "Content-Range": `bytes ${start}-${end}/${size}`, "Content-Length": end - start + 1 });
    return fs.createReadStream(file, { start, end }).pipe(res);
  }
  res.writeHead(200, { ...headers, "Content-Length": size });
  fs.createReadStream(file).pipe(res);
}

function json(res, status, obj) {
  const body = JSON.stringify(obj);
  res.writeHead(status, { "Content-Type": "application/json", "Cache-Control": "no-store" });
  res.end(body);
}

export function makeServer(a) {
  const comp = path.resolve(a.comp);
  const root = path.resolve(a.root || path.dirname(comp));
  const rel = path.relative(root, comp);
  if (rel.startsWith("..") || path.isAbsolute(rel)) throw new Error("The composition must be inside --root.");
  const compUrl = "comp/" + rel.split(path.sep).map(encodeURIComponent).join("/");
  const framesDir = path.join(path.dirname(comp), "frames");
  const overlay = a.overlay ? path.resolve(a.overlay) : null;
  let busy = false;

  return http.createServer(async (req, res) => {
    try {
      const url = new URL(req.url, "http://x");
      const p = decodeURIComponent(url.pathname).replace(/^\/+/, "");
      if (p === "" || p === "index.html") return sendFile(req, res, "index.html", PAGE);
      if (p === "meta.json") {
        const html = fs.readFileSync(comp, "utf-8");
        const capFile = findCaptions(comp, a.captions);
        const framesRel = path.relative(root, framesDir);
        return json(res, 200, {
          ...readMeta(html), comp: compUrl, name: path.basename(comp),
          captions: capFile && fs.existsSync(capFile) ? parseVtt(fs.readFileSync(capFile, "utf-8")) : null,
          captionsFile: capFile, circle: a.circle, overlay: overlay ? "overlay.js" : null,
          frames: framesRel.startsWith("..") ? null : "comp/" + framesRel.split(path.sep).join("/"),
        });
      }
      if (p === "overlay.js" && overlay) return sendFile(req, res, overlay);
      if (p === "frame" && req.method === "POST") {
        const t = Number(url.searchParams.get("t"));
        if (!(t >= 0)) return json(res, 400, { error: "t needs a time in seconds" });
        if (busy) return json(res, 429, { error: "Still saving the last frame." });
        busy = true;
        try {
          fs.mkdirSync(framesDir, { recursive: true });
          const out = path.join(framesDir, `frame-${t.toFixed(2).padStart(7, "0")}s.png`);
          const r = await new Promise((resolve) => {
            const child = spawn(process.execPath, [path.join(HERE, "render.js"), comp, "--frame", String(t), "--out", out], { stdio: ["ignore", "pipe", "pipe"] });
            let err = "";
            child.stderr.on("data", (d) => { err += d; });
            child.on("close", (code) => resolve({ code, err }));
          });
          if (r.code !== 0 || !fs.existsSync(out)) return json(res, 500, { error: (r.err || "render.js failed").trim().slice(-400) });
          const framesRel = path.relative(root, out);
          return json(res, 200, { t, path: out, url: framesRel.startsWith("..") ? null : "comp/" + framesRel.split(path.sep).map(encodeURIComponent).join("/") });
        } finally {
          busy = false;
        }
      }
      if (p.startsWith("comp/")) {
        const file = path.resolve(root, p.slice(5));
        const r = path.relative(root, file);
        if (r.startsWith("..") || path.isAbsolute(r)) return json(res, 403, { error: "Outside the served folder. Use --root to widen it." });
        if (!fs.existsSync(file) || !fs.statSync(file).isFile()) return json(res, 404, { error: `Not found: ${r}` });
        if (file === comp) return sendFile(req, res, file, injectClock(fs.readFileSync(file, "utf-8")));
        return sendFile(req, res, file);
      }
      json(res, 404, { error: "Not found" });
    } catch (err) {
      if (!res.headersSent) json(res, 500, { error: err.message });
    }
  });
}

// The preview page. All addresses are relative, so it also works behind a path prefix.
const PAGE = `<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Preview</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
  :root { color-scheme: dark; --bar: 64px; }
  * { box-sizing: border-box; }
  body { margin: 0; height: 100vh; display: grid; grid-template-rows: 1fr auto; background: #111; color: #eee; font: 14px/1.4 system-ui, sans-serif; }
  #view { position: relative; overflow: hidden; }
  #stage { position: absolute; left: 50%; top: 50%; transform-origin: 0 0; background: #000; }
  #stage iframe { border: 0; display: block; background: #fff; }
  #layer { position: absolute; inset: 0; pointer-events: none; }
  #cap { position: absolute; left: 50%; bottom: 7%; transform: translateX(-50%); max-width: 80%; padding: 0.25em 0.6em; border-radius: 8px;
         background: rgba(17,17,17,0.85); color: #fff; font: 600 54px/1.25 system-ui, sans-serif; text-align: center; white-space: pre-line; display: none; }
  #circle { position: absolute; border-radius: 50%; border: 3px dashed #fff; background: rgba(120,120,120,0.45); display: none;
            align-items: center; justify-content: center; font: 600 28px system-ui; color: #fff; text-shadow: 0 1px 3px #000; }
  #busy { position: absolute; right: 12px; top: 12px; padding: 4px 10px; border-radius: 6px; background: rgba(0,0,0,0.7); display: none; }
  footer { display: grid; gap: 8px; padding: 10px 14px; background: #1c1c1c; border-top: 1px solid #333; }
  .row { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; }
  input[type=range] { width: 100%; }
  button { font: inherit; padding: 6px 12px; border-radius: 6px; border: 1px solid #555; background: #2a2a2a; color: #eee; cursor: pointer; }
  button:hover { background: #333; }
  #time { font-variant-numeric: tabular-nums; min-width: 15ch; }
  #msg { color: #aaa; overflow-wrap: anywhere; }
  #msg a { color: #9cf; }
  label { display: inline-flex; gap: 4px; align-items: center; }
  .err { color: #f88; }
</style></head>
<body>
<div id="view"><div id="stage"><iframe id="frame" title="composition"></iframe><div id="layer"><div id="circle">speaker</div><div id="cap"></div></div></div><div id="busy">loading…</div></div>
<footer>
  <input id="scrub" type="range" min="0" step="0.001" value="0" aria-label="time">
  <div class="row">
    <button id="play">Play</button>
    <span id="time">0.00 s</span>
    <button id="save">Save frame</button>
    <button id="reload">Reload</button>
    <label><input type="checkbox" id="showCap"> captions</label>
    <label><input type="checkbox" id="showCircle"> speaker circle</label>
    <label><input type="checkbox" id="mute"> mute</label>
    <span id="msg"></span>
  </div>
</footer>
<script>
const $ = (id) => document.getElementById(id);
const iframe = $("frame");
let meta = null, fps = 30, dur = 0;
let t = 0;            // the time shown
let want = 0;         // the time asked for (while a seek or reload is under way)
let playing = false, wall0 = 0, t0 = 0;
let loading = null;   // a promise while the composition (re)loads
let working = false;  // a seek or step is running
let sounds = [];      // [{ el, start, volume, role, rate, loop }]
let overlayDraw = null;

const bridge = () => iframe.contentWindow && iframe.contentWindow.__preview;
const fmt = (s) => s.toFixed(2) + " s";
const say = (html, cls = "") => { $("msg").innerHTML = html; $("msg").className = cls; };

function fit() {
  if (!meta) return;
  const v = $("view").getBoundingClientRect();
  const k = Math.min(v.width / meta.width, v.height / meta.height);
  $("stage").style.transform = "scale(" + k + ") translate(-50%, -50%)";
}
addEventListener("resize", fit);

async function loadMeta() {
  meta = await (await fetch("meta.json", { cache: "no-store" })).json();
  if (meta.error) throw new Error(meta.error);
  fps = meta.fps;
  document.title = "Preview: " + meta.name;
  Object.assign($("stage").style, { width: meta.width + "px", height: meta.height + "px" });
  iframe.width = meta.width; iframe.height = meta.height;
  const c = meta.circle;
  if (c) Object.assign($("circle").style, { left: (c.x - c.d / 2) + "px", top: (c.y - c.d / 2) + "px", width: c.d + "px", height: c.d + "px" });
  $("showCircle").disabled = !c;
  $("showCap").disabled = !meta.captions;
  if (meta.overlay && !overlayDraw) {
    await new Promise((r) => { const s = document.createElement("script"); s.src = meta.overlay; s.onload = s.onerror = r; document.head.append(s); });
    overlayDraw = window.previewOverlay && window.previewOverlay.draw;
  }
  fit();
}

// (Re)load the composition and step it to the time asked for.
function loadComp() {
  stopSound();
  $("busy").style.display = "block";
  loading = (async () => {
    await new Promise((r) => { iframe.onload = r; iframe.src = meta.comp + "?v=" + Date.now(); });
    const b = bridge();
    if (!b) throw new Error("The composition did not load.");
    await b.ready();
    dur = meta.duration || b.duration() || 10;
    $("scrub").max = dur;
    sounds = b.sound().map((s) => { const el = new Audio(s.src); el.preload = "auto"; return { ...s, el }; });
    if (!loadComp.first) { loadComp.first = true; $("showCap").checked = !!meta.captions && !b.ownCaptions(); $("showCircle").checked = !!meta.circle; }
  })();
  return loading.then(() => { loading = null; $("busy").style.display = "none"; return go(want); },
    (err) => { loading = null; $("busy").style.display = "none"; say(err.message, "err"); });
}

// Show the frame at time s exactly (seeks back by reloading).
async function go(s) {
  want = Math.max(0, Math.min(dur, s));
  if (loading || working) return;
  working = true;
  try {
    while (true) {
      const target = want, f = Math.round(target * fps);
      const ok = await bridge().seek(f, fps);
      if (!ok) { working = false; return loadComp(); }
      t = f / fps;
      draw();
      if (want === target) break;
    }
  } finally { working = false; }
  report();
}

function draw() {
  $("scrub").value = t;
  $("time").textContent = fmt(t) + " / " + fmt(dur);
  const cue = meta.captions && $("showCap").checked ? meta.captions.find((c) => t >= c[0] && t < c[1]) : null;
  $("cap").style.display = cue ? "block" : "none";
  if (cue) $("cap").textContent = cue[2];
  $("circle").style.display = meta.circle && $("showCircle").checked ? "flex" : "none";
  if (overlayDraw) try { overlayDraw($("layer"), t, meta); } catch (e) { say("overlay: " + e.message, "err"); }
}

function report() {
  const e = bridge() && bridge().errors();
  if (e && e.length) say("Page errors: " + e.slice(-2).join(" | ").slice(0, 400), "err");
}

// Sound plays here, in step with the clock, rather than inside the composition.
function syncSound(force) {
  for (const s of sounds) {
    const d = s.el.duration;
    let at = (t - s.start) * (s.rate || 1);
    if (s.loop && d) at = ((at % d) + d) % d;
    const on = playing && !$("mute").checked && at >= 0 && (!d || at < d) && !(t >= s.end);
    s.el.volume = Math.max(0, Math.min(1, (s.volume || 1) * (s.role === "music" ? 0.3 : 1)));
    if (!on) { if (!s.el.paused) s.el.pause(); continue; }
    if (s.el.paused || force || Math.abs(s.el.currentTime - at) > 0.2) s.el.currentTime = at;
    if (s.el.paused) s.el.play().catch(() => {});
  }
}
function stopSound() { for (const s of sounds) s.el.pause(); }

async function tick() {
  if (!playing) return;
  const now = t0 + (performance.now() - wall0) / 1000;
  if (now >= dur) { pause(); await go(dur); return; }
  if (!working && !loading) {
    working = true;
    try { await bridge().advance(Math.floor(now * fps), fps, true); } finally { working = false; }
    t = now; want = now;
    draw(); syncSound(false);
  }
  requestAnimationFrame(tick);
}

function play() {
  if (loading) return;
  if (t >= dur - 0.01) { want = 0; playing = true; wall0 = performance.now(); t0 = 0; $("play").textContent = "Pause"; return loadComp().then(() => { wall0 = performance.now(); t0 = 0; syncSound(true); tick(); }); }
  playing = true; t0 = t; wall0 = performance.now();
  $("play").textContent = "Pause";
  syncSound(true);
  requestAnimationFrame(tick);
}
function pause() {
  playing = false;
  $("play").textContent = "Play";
  stopSound();
  if (bridge()) bridge().advance(Math.round(t * fps), fps, false).then(() => go(t));
}

async function saveFrame() {
  const at = Math.round(t * fps) / fps;
  say("Saving the frame at " + fmt(at) + "…");
  const r = await fetch("frame?t=" + at.toFixed(3), { method: "POST" });
  const j = await r.json();
  if (!r.ok) return say(j.error, "err");
  say((j.url ? '<a href="' + j.url + '" target="_blank">frame at ' + fmt(j.t) + "</a> " : "") + j.path);
}

$("play").onclick = () => (playing ? pause() : play());
$("scrub").oninput = (e) => { if (playing) pause(); go(Number(e.target.value)); };
$("save").onclick = saveFrame;
$("reload").onclick = async () => { if (playing) pause(); want = t; await loadMeta(); loadComp(); };
$("showCap").onchange = $("showCircle").onchange = () => draw();
$("mute").onchange = () => syncSound(true);
addEventListener("keydown", (e) => {
  if (e.target.tagName === "INPUT" && e.target.type !== "range" && e.target.type !== "checkbox") return;
  const step = e.shiftKey ? 1 : 1 / fps;
  if (e.key === " ") { e.preventDefault(); playing ? pause() : play(); }
  else if (e.key === "ArrowRight") { e.preventDefault(); if (playing) pause(); go(t + step); }
  else if (e.key === "ArrowLeft") { e.preventDefault(); if (playing) pause(); go(t - step); }
  else if (e.key === "f" || e.key === "F") saveFrame();
  else if (e.key === "r" || e.key === "R") $("reload").click();
});

loadMeta().then(loadComp).catch((err) => say(err.message, "err"));
</script>
</body></html>`;

function listen(server, host, port, tries = 10) {
  return new Promise((resolve, reject) => {
    const attempt = (p, left) => {
      server.once("error", (err) => {
        if (err.code === "EADDRINUSE" && left > 0) attempt(p + 1, left - 1);
        else reject(err);
      });
      server.listen(p, host, () => resolve(p));
    };
    attempt(port, tries);
  });
}

async function main() {
  const a = parseArgs(process.argv);
  if (!fs.existsSync(a.comp)) throw new Error(`Composition not found: ${a.comp}`);
  if (a.overlay && !fs.existsSync(a.overlay)) throw new Error(`Overlay script not found: ${a.overlay}`);
  if (a.captions && a.captions !== "off" && !fs.existsSync(a.captions)) throw new Error(`Caption file not found: ${a.captions}`);
  const server = makeServer(a);
  const port = await listen(server, a.host, a.port);
  const shown = a.host === "0.0.0.0" || a.host === "::" ? "localhost" : a.host;
  console.log(JSON.stringify({
    success: true, url: `http://${shown}:${port}/`, serving: path.resolve(a.root || path.dirname(a.comp)),
    captions: findCaptions(path.resolve(a.comp), a.captions), note: "Serving until stopped (Ctrl-C).",
  }));
}

if (process.argv[1] && import.meta.url === pathToFileURL(path.resolve(process.argv[1])).href) {
  main().catch((err) => {
    console.error(JSON.stringify({ success: false, error: err.message }, null, 2));
    process.exit(1);
  });
}
