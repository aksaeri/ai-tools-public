import { test } from "node:test";
import assert from "node:assert/strict";
import { CLEANUP_PROMPT_TEMPLATE, CLEANED_RE, buildCleanupPrompt, sttBiasPrompt, _spliceFormattingBlock, cleanupTemperature } from "../prompts.js";

test("cleanup template keeps the strict verbatim constraints", () => {
  assert.match(CLEANUP_PROMPT_TEMPLATE, /Swap any word for a synonym/);
  assert.match(CLEANUP_PROMPT_TEMPLATE, /Complete a sentence the speaker did not finish/);
  assert.ok(CLEANUP_PROMPT_TEMPLATE.includes("{{input}}"));
});

test("CLEANED_RE extracts the wrapped result", () => {
  const m = "junk <cleaned>\n  Hello there.\n</cleaned> junk".match(CLEANED_RE);
  assert.equal(m[1].trim(), "Hello there.");
});

test("fmt=false: the template with the transcript and a paragraph rule, nothing left unfilled", () => {
  const p = buildCleanupPrompt("hello world", false);
  assert.ok(p.includes("hello world"));
  assert.doesNotMatch(p, /\{\{/);
  assert.doesNotMatch(p, /This list is exhaustive/);
});

test("paragraph rule follows length: one paragraph under 150 words, topic breaks above", () => {
  const short = buildCleanupPrompt(Array(149).fill("word").join(" "), false);
  const long = buildCleanupPrompt(Array(150).fill("word").join(" "), false);
  assert.match(short, /single paragraph: no line breaks/);
  assert.match(long, /where the topic changes/);
  assert.doesNotMatch(long, /single paragraph/);
});

test("fmt=true adds the command list and keeps the transcript", () => {
  const p = buildCleanupPrompt("hello world", true);
  assert.match(p, /full stop \/ period/);
  assert.match(p, /bullet point/);
  assert.match(p, /This list is exhaustive/);
  assert.ok(p.includes("hello world"));
});

test("fmt=true keeps the strict constraints from the base prompt", () => {
  const p = buildCleanupPrompt("x", true);
  assert.match(p, /Swap any word for a synonym/);
});

test("fmt=true carries the corpus-derived negative examples", () => {
  const p = buildCleanupPrompt("x", true);
  for (const noun of [
    "during that period",
    "a quote for the work",
    "a new line of products",
    "came to a full stop",
  ]) {
    assert.ok(p.includes(noun), `missing negative example: ${noun}`);
  }
});

test("stt bias is null unless fmt is on", () => {
  assert.equal(sttBiasPrompt(false), null);
  assert.match(sttBiasPrompt(true), /Do not convert them into punctuation marks/);
});

test("splice guard throws when anchor is missing", () => {
  const templateWithoutAnchor = "This template is missing the anchor";
  assert.throws(
    () => _spliceFormattingBlock(templateWithoutAnchor),
    {
      message: "formatting splice anchor missing from cleanup template",
    },
  );
});

test("cleanup temperature is 0 for fmt and unchanged at 0.2 otherwise", () => {
  assert.equal(cleanupTemperature(true), 0);
  assert.equal(cleanupTemperature(false), 0.2);
});
