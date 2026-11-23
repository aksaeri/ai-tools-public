import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { sweep, scheduleSweep } from "../retention.js";

// Captures console.log output produced while fn() runs, then restores it.
// Used instead of eyeballing terminal output for the startup-visibility tests.
function captureLog(fn) {
  const lines = [];
  const orig = console.log;
  console.log = (...args) => lines.push(args.join(" "));
  try {
    fn();
  } finally {
    console.log = orig;
  }
  return lines;
}

// Same, for console.error — used by the sweep-failure tests below.
function captureError(fn) {
  const lines = [];
  const orig = console.error;
  console.error = (...args) => lines.push(args.join(" "));
  try {
    fn();
  } finally {
    console.error = orig;
  }
  return lines;
}

function fixture() {
  const d = fs.mkdtempSync(path.join(os.tmpdir(), "rsweep-"));
  const old = Date.now() - 40 * 86400_000;
  fs.writeFileSync(path.join(d, "old.m4a"), "aaaa");
  fs.writeFileSync(path.join(d, "old.json"), "{}");
  fs.utimesSync(path.join(d, "old.m4a"), old / 1000, old / 1000);
  fs.utimesSync(path.join(d, "old.json"), old / 1000, old / 1000);
  fs.writeFileSync(path.join(d, "new.m4a"), "bbbb");
  fs.writeFileSync(path.join(d, "new.json"), "{}");
  return d;
}

test("deletes files older than the window, keeps recent ones", () => {
  const d = fixture();
  const r = sweep(d, 30);
  assert.equal(r.deleted, 2);
  assert.deepEqual(fs.readdirSync(d).sort(), ["new.json", "new.m4a"]);
});

test("days=0 disables the sweep entirely", () => {
  const d = fixture();
  assert.equal(sweep(d, 0).deleted, 0);
  assert.equal(fs.readdirSync(d).length, 4);
});

test("ignores files it does not recognise", () => {
  const d = fixture();
  const keep = path.join(d, "notes.txt");
  fs.writeFileSync(keep, "x");
  const old = Date.now() - 40 * 86400_000;
  fs.utimesSync(keep, old / 1000, old / 1000);
  sweep(d, 30);
  assert.ok(fs.existsSync(keep));
});

// Deterministic cutoff via the injectable `now` param, independent of wall clock.
test("cutoff is exact: mtime just older than the window is deleted, just newer is kept", () => {
  const d = fs.mkdtempSync(path.join(os.tmpdir(), "rsweep-"));
  const fixedNow = 1_000_000_000_000; // arbitrary fixed epoch ms
  const windowMs = 30 * 86400_000;
  const justOld = fixedNow - windowMs - 1000; // 1s past the cutoff
  const justNew = fixedNow - windowMs + 1000; // 1s inside the window
  fs.writeFileSync(path.join(d, "old.m4a"), "a");
  fs.utimesSync(path.join(d, "old.m4a"), justOld / 1000, justOld / 1000);
  fs.writeFileSync(path.join(d, "new.m4a"), "b");
  fs.utimesSync(path.join(d, "new.m4a"), justNew / 1000, justNew / 1000);

  const r = sweep(d, 30, fixedNow);
  assert.equal(r.deleted, 1);
  assert.deepEqual(fs.readdirSync(d), ["new.m4a"]);
});

// Malformed/edge `days` values must never delete more than the safe default —
// mirrors what Number(process.env.VOICE_RETENTION_DAYS) can produce.
test("NaN days (e.g. from an unparsable env var) disables the sweep", () => {
  const d = fixture();
  const r = sweep(d, Number("abc")); // NaN
  assert.equal(r.deleted, 0);
  assert.equal(fs.readdirSync(d).length, 4);
});

test("negative days disables the sweep rather than deleting everything", () => {
  const d = fixture();
  const r = sweep(d, Number("-5"));
  assert.equal(r.deleted, 0);
  assert.equal(fs.readdirSync(d).length, 4);
});

test("empty-string days (Number('') === 0) disables the sweep", () => {
  const d = fixture();
  const r = sweep(d, Number(""));
  assert.equal(r.deleted, 0);
  assert.equal(fs.readdirSync(d).length, 4);
});

// --- scheduleSweep startup visibility (fix round 1) ---
// A misconfigured or unexpectedly short window must be impossible to miss in
// the logs. Every scenario here runs scheduleSweep against a throwaway
// mkdtempSync directory only — never against the real recordings/ dir.

test("scheduleSweep at 30 days logs the effective window and nothing else on an empty dir", () => {
  const d = fs.mkdtempSync(path.join(os.tmpdir(), "rsweep-"));
  const lines = captureLog(() => scheduleSweep(d, 30));
  assert.deepEqual(lines, ["retention: deleting recordings older than 30 days"]);
});

test("scheduleSweep logs a removed-count line when the immediate run actually deletes files", () => {
  const d = fixture(); // old.* aged 40 days back, new.* fresh
  const lines = captureLog(() => scheduleSweep(d, 30));
  assert.equal(lines[0], "retention: deleting recordings older than 30 days");
  assert.ok(
    lines.some((l) => /^retention: removed 2 files, freed \d+ KB$/.test(l)),
    `expected a removed-count line, got: ${JSON.stringify(lines)}`,
  );
});

test("scheduleSweep at 0.5 days (12h) logs the window AND a distinct sub-day warning naming hours", () => {
  const d = fs.mkdtempSync(path.join(os.tmpdir(), "rsweep-"));
  const lines = captureLog(() => scheduleSweep(d, 0.5));
  assert.equal(lines[0], "retention: deleting recordings older than 0.5 days");
  assert.equal(
    lines[1],
    "retention: WARNING — window is 0.5 days (12 hours); this will delete recent recordings",
  );
});

test("scheduleSweep at exactly 1 day does not trigger the sub-day warning", () => {
  const d = fs.mkdtempSync(path.join(os.tmpdir(), "rsweep-"));
  const lines = captureLog(() => scheduleSweep(d, 1));
  assert.deepEqual(lines, ["retention: deleting recordings older than 1 days"]);
});

test("scheduleSweep disabled at days=0 states the reason", () => {
  const d = fs.mkdtempSync(path.join(os.tmpdir(), "rsweep-"));
  const lines = captureLog(() => scheduleSweep(d, 0));
  assert.deepEqual(lines, ["retention: disabled (VOICE_RETENTION_DAYS=0)"]);
});

test("scheduleSweep disabled at NaN days (unparsable env var) states the reason", () => {
  const d = fs.mkdtempSync(path.join(os.tmpdir(), "rsweep-"));
  const lines = captureLog(() => scheduleSweep(d, Number("abc")));
  assert.deepEqual(lines, [
    "retention: disabled (VOICE_RETENTION_DAYS is not a valid number)",
  ]);
});

test("scheduleSweep disabled at negative days states the reason and the value", () => {
  const d = fs.mkdtempSync(path.join(os.tmpdir(), "rsweep-"));
  const lines = captureLog(() => scheduleSweep(d, -5));
  assert.deepEqual(lines, [
    "retention: disabled (VOICE_RETENTION_DAYS is negative (-5))",
  ]);
});

// --- sweep-failure isolation (fix round 2, I1) ---
// A retention sweep is housekeeping and must never be able to stop
// transcription. These prove a failing sweep (directory unreadable/missing)
// is caught and logged rather than thrown — both from scheduleSweep's
// immediate startup call and from sweep() itself when called directly the
// way the daily setInterval would.

test("scheduleSweep does not throw when the target directory does not exist", () => {
  const missingDir = path.join(os.tmpdir(), `rsweep-missing-${Math.random().toString(36).slice(2)}`);
  assert.doesNotThrow(() => scheduleSweep(missingDir, 30));
});

test("scheduleSweep logs the sweep failure instead of throwing it", () => {
  const missingDir = path.join(os.tmpdir(), `rsweep-missing-${Math.random().toString(36).slice(2)}`);
  const errLines = captureError(() => captureLog(() => scheduleSweep(missingDir, 30)));
  assert.equal(errLines.length, 1);
  assert.match(errLines[0], /^retention: sweep failed: /);
});

test("sweep() itself still throws on a missing directory (the failure scheduleSweep must catch)", () => {
  const missingDir = path.join(os.tmpdir(), `rsweep-missing-${Math.random().toString(36).slice(2)}`);
  assert.throws(() => sweep(missingDir, 30));
});
