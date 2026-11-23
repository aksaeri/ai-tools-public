import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { buildCleanupPrompt, loadTerms } from "../prompts.js";

const TERMS = ["ACME (the Acme Research Group)", "Soniox", "Jordan Example"];

test("terms file: one per line, blank lines and # comments skipped", () => {
  const f = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "terms-")), "terms.txt");
  fs.writeFileSync(f, "# people and orgs\nSoniox\n\n  Jordan Example  \nUni # the university\n");
  assert.deepEqual(loadTerms(f), ["Soniox", "Jordan Example", "Uni"]);
});

test("a missing terms file gives an empty list, never an error", () => {
  assert.deepEqual(loadTerms("/nonexistent/terms.txt"), []);
});

test("terms file edits are picked up without a restart", () => {
  const f = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "terms-")), "terms.txt");
  fs.writeFileSync(f, "Soniox\n");
  assert.deepEqual(loadTerms(f), ["Soniox"]);
  fs.writeFileSync(f, "Soniox\nGroq\n");
  const later = new Date(Date.now() + 5000);
  fs.utimesSync(f, later, later);
  assert.deepEqual(loadTerms(f), ["Soniox", "Groq"]);
});

test("names rule lists the terms, says never to insert one, and maps AR to AI", () => {
  const p = buildCleanupPrompt("hello world", false, TERMS);
  assert.match(p, /5\. Names and terms/);
  assert.ok(p.includes("ACME (the Acme Research Group), Soniox, Jordan Example"));
  assert.match(p, /Never insert a name or term that the speaker did not say/);
  assert.match(p, /"AR" is almost always a mishearing of "AI"/);
  assert.doesNotMatch(p, /\{\{/);
});

test("no terms, no names rule", () => {
  const p = buildCleanupPrompt("hello world", false, []);
  assert.doesNotMatch(p, /Names and terms/);
  assert.doesNotMatch(p, /\{\{/);
});

test("with fmt on, names stay rule 5 and formatting becomes rule 6", () => {
  const p = buildCleanupPrompt("hello world", true, TERMS);
  assert.match(p, /5\. Names and terms/);
  assert.match(p, /6\. Apply dictated formatting commands/);
  assert.ok(p.indexOf("5. Names and terms") < p.indexOf("6. Apply dictated"));
});

test("with fmt on and no terms, formatting is rule 5", () => {
  const p = buildCleanupPrompt("hello world", true, []);
  assert.match(p, /5\. Apply dictated formatting commands/);
});
