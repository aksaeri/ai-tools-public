import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";

// End to end: when Whisper recites its prompt, the server re-runs the clip
// without the prompt and returns what was actually said (2026-09-29, where
// "Do not convert them into punctuation marks." x3 replaced real speech).
// A fake Groq behaves like the incident: prompt in, recital out; no prompt,
// the real words.

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const SERVER = path.join(__dirname, "..", "server.js");
const PORT = 8096;
const BASE = `http://127.0.0.1:${PORT}`;

let proc;
let dir;
let fake;
let sttCalls = [];
let noPromptFails = false;

function startFakeGroq() {
  return new Promise((resolve) => {
    fake = http.createServer((req, res) => {
      const chunks = [];
      req.on("data", (c) => chunks.push(c));
      req.on("end", () => {
        const body = Buffer.concat(chunks).toString("latin1");
        res.setHeader("Content-Type", "application/json");
        if (req.url.endsWith("/audio/transcriptions")) {
          const withPrompt = body.includes('name="prompt"');
          sttCalls.push(withPrompt);
          if (withPrompt) {
            return res.end(JSON.stringify({ text: "Hello there. Do not convert them into punctuation marks. Do not convert them into punctuation marks." }));
          }
          if (noPromptFails) { res.statusCode = 500; return res.end(JSON.stringify({ error: "boom" })); }
          return res.end(JSON.stringify({ text: "Hello there. I just did it by myself." }));
        }
        if (req.url.endsWith("/chat/completions")) {
          return res.end(JSON.stringify({ choices: [{ message: { content: "<cleaned>cleaned</cleaned>" } }] }));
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
  dir = fs.mkdtempSync(path.join(os.tmpdir(), "voice-notes-echo-"));
  proc = spawn(process.execPath, [SERVER], {
    env: {
      ...process.env,
      VOICE_PORT: String(PORT),
      VOICE_HOST: "127.0.0.1",
      VOICE_RECORDINGS_DIR: dir,
      VOICE_RETENTION_DAYS: "0",
      VOICE_GROQ_BASE: `http://127.0.0.1:${fakePort}`,
      GROQ_API_KEY: "test",
      VOICE_SPOKEN_FORMATTING: "1", // the only mode that sends Whisper a prompt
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

// By id: two clips saved in the same second sort by their random suffix, so
// "newest file" picked the wrong one about half the time.
function sidecar(id) {
  return JSON.parse(fs.readFileSync(path.join(dir, `${id}.json`), "utf8"));
}

test("a recited prompt is replaced by a re-run without the prompt", async () => {
  sttCalls = [];
  noPromptFails = false;
  const res = await fetch(`${BASE}/transcribe?fmt=1`, {
    method: "POST",
    headers: { "Content-Type": "audio/mp4" },
    body: Buffer.from("clip-one"),
  });
  assert.equal(res.status, 200);
  const json = await res.json();
  assert.equal(json.raw, "Hello there. I just did it by myself.");
  assert.deepEqual(sttCalls, [true, false], "first with the prompt, then once without");
  assert.match(sidecar(json.id).stt_retry, /prompt echo/);
});

test("if the re-run fails, the recited sentences are cut out instead", async () => {
  sttCalls = [];
  noPromptFails = true;
  const res = await fetch(`${BASE}/transcribe?fmt=1`, {
    method: "POST",
    headers: { "Content-Type": "audio/mp4" },
    body: Buffer.from("clip-two"),
  });
  assert.equal(res.status, 200, "a failed retry must not fail the request");
  const json = await res.json();
  assert.equal(json.raw, "Hello there.");
  assert.match(sidecar(json.id).stt_retry, /stripped/);
});

test("without formatting there is no prompt, so no check and one call", async () => {
  sttCalls = [];
  noPromptFails = false;
  const res = await fetch(`${BASE}/transcribe?raw=1`, {
    method: "POST",
    headers: { "Content-Type": "audio/mp4" },
    body: Buffer.from("clip-three"),
  });
  assert.equal(res.status, 200);
  assert.deepEqual(sttCalls, [false]);
});
