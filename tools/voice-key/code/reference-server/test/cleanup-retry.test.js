import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";

// End to end, with spoken formatting at its default (off): fmt=1 from the
// phone sends Whisper no prompt and gets the plain cleanup; a failed cleanup
// is retried once and then replaced by Whisper's text.

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const SERVER = path.join(__dirname, "..", "server.js");
const PORT = 8089; // 8095-8099 neighbours: 8095 and 8098 were taken on the author's server
const BASE = `http://127.0.0.1:${PORT}`;
const HEARD = Array.from({ length: 50 }, (_, i) => `word${i}`).join(" ");
const TIDY = `W${HEARD.slice(1)}.`;

let proc, dir, fake;
let sttPrompts = [];
let chatBodies = [];
let chatQueue = [];

function startFakeGroq() {
  return new Promise((resolve) => {
    fake = http.createServer((req, res) => {
      const chunks = [];
      req.on("data", (c) => chunks.push(c));
      req.on("end", () => {
        const body = Buffer.concat(chunks).toString("utf8");
        res.setHeader("Content-Type", "application/json");
        if (req.url.endsWith("/audio/transcriptions")) {
          sttPrompts.push(body.includes('name="prompt"'));
          return res.end(JSON.stringify({ text: HEARD }));
        }
        if (req.url.endsWith("/chat/completions")) {
          chatBodies.push(JSON.parse(body));
          const next = chatQueue.shift() || { content: `<cleaned>${HEARD}</cleaned>`, finish: "stop" };
          return res.end(JSON.stringify({ choices: [{ message: { content: next.content }, finish_reason: next.finish }] }));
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
  dir = fs.mkdtempSync(path.join(os.tmpdir(), "voice-notes-retry-"));
  const env = { ...process.env };
  delete env.VOICE_SPOKEN_FORMATTING;
  proc = spawn(process.execPath, [SERVER], {
    env: {
      ...env,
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

async function post(body) {
  const res = await fetch(`${BASE}/transcribe?fmt=1`, {
    method: "POST",
    headers: { "Content-Type": "audio/mp4" },
    body: Buffer.from(body),
  });
  assert.equal(res.status, 200);
  return res.json();
}

test("fmt=1 is ignored by default: no Whisper prompt, plain cleanup, room to reason", async () => {
  sttPrompts = []; chatBodies = []; chatQueue = [];
  const json = await post("plain");
  assert.deepEqual(sttPrompts, [false]);
  assert.equal(json.fmt, false);
  assert.doesNotMatch(chatBodies[0].messages[0].content, /Apply dictated formatting commands/);
  assert.equal(chatBodies[0].max_completion_tokens, 8192);
  const meta = sidecar(json.id);
  assert.equal(meta.fmt, false);
  assert.equal(meta.fmt_requested, true);
});

test("a cleanup that ran out of room is retried once", async () => {
  chatBodies = [];
  chatQueue = [{ content: "<cleaned>word0 word1", finish: "length" }, { content: `<cleaned>${TIDY}</cleaned>`, finish: "stop" }];
  const json = await post("retry");
  assert.equal(chatBodies.length, 2);
  assert.equal(json.cleaned, TIDY);
  assert.match(json.cleanup_warning, /retried after: cleanup ran out of room/);
});

test("two failed cleanups paste Whisper's text, never a fragment", async () => {
  chatBodies = [];
  chatQueue = [{ content: "", finish: "length" }, { content: "<cleaned>word0 word1 word2</cleaned>", finish: "stop" }];
  const json = await post("fail");
  assert.equal(chatBodies.length, 2);
  assert.equal(json.cleaned, HEARD);
  assert.match(json.cleanup_warning, /kept only 3 of 50 words; used raw after a retry/);
});
