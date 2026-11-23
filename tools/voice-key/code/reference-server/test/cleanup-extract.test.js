import { test } from "node:test";
import assert from "node:assert/strict";
import { extractCleaned } from "../prompts.js";

test("empty wrapper yields empty string, not the literal tags, with a warning distinct from the malformed-response cases", () => {
  const r = extractCleaned("<cleaned>\n\n</cleaned>");
  assert.equal(r.text, "");
  assert.ok(r.warning, "expected a warning — a matched-but-empty wrapper must still be observable");
  assert.doesNotMatch(r.warning, /no <cleaned> wrapper/);
  assert.doesNotMatch(r.warning, /empty cleanup response/);
});

test("populated wrapper yields its contents", () => {
  const r = extractCleaned("junk <cleaned>\n Hello there. \n</cleaned> junk");
  assert.equal(r.text, "Hello there.");
  assert.equal(r.warning, null);
});

test("no wrapper falls back to the whole response, with a warning", () => {
  const r = extractCleaned("Hello there.");
  assert.equal(r.text, "Hello there.");
  assert.match(r.warning, /no <cleaned> wrapper/);
});

test("empty response yields empty string and a warning", () => {
  const r = extractCleaned("   ");
  assert.equal(r.text, "");
  assert.match(r.warning, /empty cleanup response/);
});

test("unclosed wrapper strips the stray opening tag instead of leaking it", () => {
  const r = extractCleaned("<cleaned>Hello there.");
  assert.equal(r.text, "Hello there.");
  assert.doesNotMatch(r.text, /<\/?cleaned>/i);
  assert.match(r.warning, /no <cleaned> wrapper/);
});

test("bare opening tag with nothing else strips to empty and is treated as an empty response", () => {
  const r = extractCleaned("<cleaned>");
  assert.equal(r.text, "");
  assert.doesNotMatch(r.text, /<\/?cleaned>/i);
  assert.ok(r.warning, "expected a warning for an effectively empty response");
});
