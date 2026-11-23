import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";

// End to end: an accidental tap that Whisper turns into "Thank you." reaches
// the client as empty text, so the client says nothing was heard instead of
// pasting it. A fake Groq returns whatever the test sets in sttText.

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const SERVER = path.join(__dirname, "..", "server.js");
const PORT = 8097;
const BASE = `http://127.0.0.1:${PORT}`;

let proc;
let dir;
let fake;
let sttText = "";
let cleanupContent = "";
let chatCalls = 0;

function startFakeGroq() {
  return new Promise((resolve) => {
    fake = http.createServer((req, res) => {
      req.on("data", () => {});
      req.on("end", () => {
        res.setHeader("Content-Type", "application/json");
        if (req.url.endsWith("/audio/transcriptions")) return res.end(JSON.stringify({ text: sttText }));
        if (req.url.endsWith("/chat/completions")) {
          chatCalls++;
          return res.end(JSON.stringify({ choices: [{ message: { content: cleanupContent } }] }));
        }
        res.statusCode = 404;
        res.end("{}");
      });
    });
    fake.listen(0, "127.0.0.1", () => resolve(fake.address().port));
  });
}

async function waitForHealth(timeoutMs = 10000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const r = await fetch(`${BASE}/healthz`);
      if (r.ok) return;
    } catch { /* not up yet */ }
    await new Promise((r) => setTimeout(r, 100));
  }
  throw new Error("server did not become healthy");
}

before(async () => {
  const fakePort = await startFakeGroq();
  dir = fs.mkdtempSync(path.join(os.tmpdir(), "voice-notes-halluc-"));
  proc = spawn(process.execPath, [SERVER], {
    env: {
      ...process.env,
      VOICE_PORT: String(PORT),
      VOICE_HOST: "127.0.0.1",
      VOICE_RECORDINGS_DIR: dir,
      VOICE_RETENTION_DAYS: "0",
      VOICE_GROQ_BASE: `http://127.0.0.1:${fakePort}`,
      GROQ_API_KEY: "test",
    },
    stdio: ["ignore", "pipe", "pipe"],
  });
  await waitForHealth();
});

after(() => {
  proc?.kill();
  fake?.close();
  if (dir) fs.rmSync(dir, { recursive: true, force: true });
});

function sidecar(id) {
  return JSON.parse(fs.readFileSync(path.join(dir, `${id}.json`), "utf8"));
}

async function post(query, body) {
  const res = await fetch(`${BASE}/transcribe${query}`, {
    method: "POST",
    headers: { "Content-Type": "audio/mp4" },
    body: Buffer.from(body),
  });
  assert.equal(res.status, 200);
  return res.json();
}

test("a stock near-silence phrase comes back empty, with no cleanup call", async () => {
  sttText = "Thank you.";
  chatCalls = 0;
  const json = await post("?fmt=1", "tap-one");
  assert.equal(json.raw, "");
  assert.equal(json.cleaned, "");
  assert.equal(chatCalls, 0);
  assert.equal(sidecar(json.id).stt_dropped, "Thank you.", "the sidecar keeps what Whisper said");
});

test("the raw path drops it too", async () => {
  sttText = ".";
  const json = await post("?raw=1", "tap-two");
  assert.equal(json.raw, "");
  assert.equal(json.cleaned, "");
});

test("real dictation passes, with Unicode hyphens made plain", async () => {
  sttText = "Thank you, Sam, for the pre-training notes.";
  cleanupContent = "<cleaned>Thank you, Sam, for the pre‑training notes.</cleaned>";
  const json = await post("?fmt=1", "real-one");
  assert.equal(json.raw, "Thank you, Sam, for the pre-training notes.");
  assert.equal(json.cleaned, "Thank you, Sam, for the pre-training notes.");
  assert.equal(sidecar(json.id).stt_dropped, null);
});
