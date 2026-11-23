import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";

// Regression test for the 2026-08-29 loss.
//
// A Groq outage returned HTTP 500 to /transcribe and the recording was gone:
// the handler wrote the audio to disk only after transcription AND cleanup had
// succeeded, so the clip was discarded in exactly the case where it was the
// only surviving copy. The audio is the one input that cannot be regenerated —
// it must reach disk before anything that can fail.
//
// The server is driven end to end here rather than unit-tested, because the
// bug was purely an ordering property of the handler: every individual function
// involved was already correct.

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const SERVER = path.join(__dirname, "..", "server.js");
const PORT = 8099;
const BASE = `http://127.0.0.1:${PORT}`;

let proc;
let dir;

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
  dir = fs.mkdtempSync(path.join(os.tmpdir(), "voice-notes-test-"));
  proc = spawn(process.execPath, [SERVER], {
    env: {
      ...process.env,
      VOICE_PORT: String(PORT),
      VOICE_HOST: "127.0.0.1",
      VOICE_RECORDINGS_DIR: dir,
      VOICE_RETENTION_DAYS: "0", // no sweeping during the test
      // Guarantees the STT call fails without depending on a real outage.
      GROQ_API_KEY: "deliberately-invalid-for-tests",
    },
    stdio: ["ignore", "pipe", "pipe"],
  });
  await waitForHealth();
});

after(() => {
  proc?.kill();
  if (dir) fs.rmSync(dir, { recursive: true, force: true });
});

test("audio is kept when transcription fails", async () => {
  // Minimal but non-empty body; the request never gets past Groq auth, so the
  // bytes only need to survive to disk.
  const body = Buffer.from("not-real-audio-but-must-be-persisted");

  const res = await fetch(`${BASE}/transcribe`, {
    method: "POST",
    headers: { "Content-Type": "audio/mp4" },
    body,
  });

  assert.ok(!res.ok, `expected the upstream failure to surface, got ${res.status}`);

  const audio = fs.readdirSync(dir).filter((f) => f.endsWith(".m4a"));
  assert.equal(audio.length, 1, `expected the clip on disk, found: ${fs.readdirSync(dir)}`);
  assert.deepEqual(fs.readFileSync(path.join(dir, audio[0])), body);
});

test("a failed request leaves a sidecar saying why", async () => {
  const before = new Set(fs.readdirSync(dir));
  const res = await fetch(`${BASE}/transcribe`, {
    method: "POST",
    headers: { "Content-Type": "audio/mp4" },
    body: Buffer.from("second-clip"),
  });
  assert.ok(!res.ok);

  const added = fs.readdirSync(dir).filter((f) => !before.has(f));
  const meta = added.find((f) => f.endsWith(".json"));
  assert.ok(meta, `expected a sidecar for the failed request, added: ${added}`);

  const doc = JSON.parse(fs.readFileSync(path.join(dir, meta), "utf8"));
  assert.ok(doc.error, "sidecar should record the failure");
  assert.equal(doc.bytes, "second-clip".length);
});

test("an empty body is rejected without writing anything", async () => {
  const before = new Set(fs.readdirSync(dir));
  const res = await fetch(`${BASE}/transcribe`, {
    method: "POST",
    headers: { "Content-Type": "audio/mp4" },
    body: Buffer.alloc(0),
  });
  assert.equal(res.status, 400);
  assert.deepEqual(fs.readdirSync(dir).filter((f) => !before.has(f)), []);
});
