// The desktop app sends FLAC, so the sweep must delete .flac recordings too
// (security review, 2026-11-23: they were kept forever while their records went).
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { sweep } from "../retention.js";

test("old .flac recordings are swept with their records; new ones stay", () => {
  const d = fs.mkdtempSync(path.join(os.tmpdir(), "rsweep-flac-"));
  const old = (Date.now() - 40 * 86400_000) / 1000;
  for (const f of ["old.flac", "old.json"]) {
    fs.writeFileSync(path.join(d, f), "x");
    fs.utimesSync(path.join(d, f), old, old);
  }
  fs.writeFileSync(path.join(d, "new.flac"), "y");
  assert.equal(sweep(d, 30).deleted, 2);
  assert.deepEqual(fs.readdirSync(d).sort(), ["new.flac"]);
  fs.rmSync(d, { recursive: true, force: true });
});
