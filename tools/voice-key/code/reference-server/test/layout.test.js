import { test } from "node:test";
import assert from "node:assert/strict";
import { normaliseLayout, LONG_WORDS } from "../prompts.js";

const para = (tag) => Array.from({ length: 45 }, (_, i) => `${tag}${i}`).join(" ") + ".";

// The three layouts the model returned for similar dictations on 2026-10-23.

test("a short dictation is always one paragraph", () => {
  assert.equal(normaliseLayout("We could meet on Tuesday.\n\nThursday works better for me.", 40),
    "We could meet on Tuesday. Thursday works better for me.");
});

test("Markdown's two-space hard breaks never survive", () => {
  const out = normaliseLayout(`${para("a")}  \nI'm happy with it.  \n\n${para("b")}  \nMore.`, LONG_WORDS);
  assert.equal(out, `${para("a")} I'm happy with it.\n\n${para("b")} More.`);
});

test("a long dictation keeps blank-line paragraphs, at most one blank line", () => {
  assert.equal(normaliseLayout(`${para("a")}\n\n\n\n${para("b")}`, 300), `${para("a")}\n\n${para("b")}`);
});

test("a lone line break inside a long dictation becomes a space", () => {
  assert.equal(normaliseLayout("One sentence.\nAnother sentence.", 300), "One sentence. Another sentence.");
});

test("a paragraph per sentence is merged into paragraphs of 40+ words", () => {
  const sentence = (i) => `Sentence ${i} has exactly eight words in it.`;  // 8 words
  const text = Array.from({ length: 12 }, (_, i) => sentence(i)).join("\n\n");
  const out = normaliseLayout(text, 200);
  const paras = out.split("\n\n");
  assert.equal(paras.length, 2);   // 96 words: 5 sentences (40), 5 more (40), the last 2 join the second
  for (const p of paras) assert.ok(p.split(" ").length >= 40);
});

test("a short last paragraph joins the one before", () => {
  const long = Array(50).fill("word").join(" ");
  assert.equal(normaliseLayout(`${long}\n\nThe end.`, 200), `${long} The end.`);
});
