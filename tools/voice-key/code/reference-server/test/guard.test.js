import { test } from "node:test";
import assert from "node:assert/strict";
import { hostAllowed, contentTypeAllowed, sameOrigin, cleanDeviceInfo, createGate } from "../lib/guard.js";

// DNS rebinding: a hostile page points its own domain at this machine. Only
// names an attacker can't point here are accepted.
test("hosts: localhost, IP literals, single-label names and ts.net names pass; other domains don't", () => {
  for (const h of ["127.0.0.1:8108", "localhost", "localhost:8093", "[::1]:8108", "100.64.1.2",
                   "myserver", "myserver:80", "box.tail1234.ts.net", "BOX.TAIL1234.TS.NET:443"]) {
    assert.equal(hostAllowed(h), true, h);
  }
  for (const h of ["evil.example", "evil.example:8108", "127.0.0.1.evil.example", "ts.net.evil.example",
                   "", undefined, null]) {
    assert.equal(hostAllowed(h), false, String(h));
  }
});

test("hosts: an extra allowed name from the settings passes", () => {
  assert.equal(hostAllowed("voice.home.example", ["voice.home.example"]), true);
  assert.equal(hostAllowed("voice.home.example:8443", ["VOICE.home.example"]), true);
  assert.equal(hostAllowed("other.home.example", ["voice.home.example"]), false);
});

// A web page can send these three types (or none) without asking first; real
// clients always send an audio or video type.
test("content types: the form types and a missing one are refused; audio and video pass", () => {
  for (const t of ["audio/mp4", "audio/flac", "audio/webm;codecs=opus", "audio/ogg", "video/mp4",
                   "application/octet-stream"]) {
    assert.equal(contentTypeAllowed(t), true, t);
  }
  for (const t of ["text/plain", "text/plain;charset=UTF-8", "application/x-www-form-urlencoded",
                   "multipart/form-data; boundary=x", " TEXT/PLAIN ", "", undefined]) {
    assert.equal(contentTypeAllowed(t), false, String(t));
  }
});

test("origin: none (native clients) or the server's own host passes; another site doesn't", () => {
  assert.equal(sameOrigin(undefined, "box.tail1234.ts.net"), true);
  assert.equal(sameOrigin("https://box.tail1234.ts.net", "box.tail1234.ts.net"), true);
  assert.equal(sameOrigin("http://127.0.0.1:8093", "127.0.0.1:8093"), true);
  assert.equal(sameOrigin("https://evil.example", "box.tail1234.ts.net"), false);
  assert.equal(sameOrigin("null", "127.0.0.1:8093"), false);
  assert.equal(sameOrigin("not a url", "127.0.0.1:8093"), false);
});

test("device info: only a short, single-line label is kept", () => {
  assert.deepEqual(cleanDeviceInfo(encodeURIComponent(JSON.stringify({ label: "phone mic" }))), { label: "phone mic" });
  assert.deepEqual(cleanDeviceInfo(encodeURIComponent(JSON.stringify({ label: "a\nFAKE LOG LINE\r\u0007x", extra: { big: 1 } }))),
                   { label: "a FAKE LOG LINE x" });
  assert.equal(cleanDeviceInfo(encodeURIComponent(JSON.stringify({ label: "x".repeat(500) }))).label.length, 100);
  assert.deepEqual(cleanDeviceInfo(encodeURIComponent(JSON.stringify({ other: 1 }))), {});
  assert.deepEqual(cleanDeviceInfo("%E0%A4%A"), { label: "(unparseable header)" });
  assert.equal(cleanDeviceInfo(undefined), null);
});

test("gate: up to N run at once, the rest wait their turn, and past the queue it says busy", async () => {
  const gate = createGate({ concurrent: 2, queue: 2 });
  let running = 0, peak = 0;
  const job = async () => { running++; peak = Math.max(peak, running); await new Promise((r) => setTimeout(r, 30)); running--; };
  const results = await Promise.all(Array.from({ length: 5 }, () => gate.run(job).then(() => "ok", (e) => e.code)));
  assert.equal(peak, 2);
  assert.deepEqual(results.sort(), ["busy", "ok", "ok", "ok", "ok"]);
  // and it recovers once the queue drains
  assert.equal(await gate.run(async () => "again"), "again");
});

test("gate: a job that throws frees its slot", async () => {
  const gate = createGate({ concurrent: 1, queue: 0 });
  await assert.rejects(gate.run(async () => { throw new Error("boom"); }), /boom/);
  assert.equal(await gate.run(async () => 7), 7);
});
