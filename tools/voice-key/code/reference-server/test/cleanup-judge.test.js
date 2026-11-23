import { test } from "node:test";
import assert from "node:assert/strict";
import { judgeCleanup } from "../prompts.js";

const RAW = Array.from({ length: 50 }, (_, i) => `word${i}`).join(" ");

test("a cleanup that ran out of room is unusable, even with text", () => {
  // Groq's 2,048-token default cut answers off mid-sentence; the server pasted them
  const r = judgeCleanup(RAW, "<cleaned>word0 word1", "length");
  assert.equal(r.text, "");
  assert.match(r.warning, /ran out of room/);
});

test("an empty answer is unusable", () => {
  assert.equal(judgeCleanup(RAW, "", "stop").text, "");
});

test("an answer far shorter than what Whisper heard is unusable", () => {
  const r = judgeCleanup(RAW, `<cleaned>${RAW.split(" ").slice(0, 20).join(" ")}</cleaned>`, "stop");
  assert.equal(r.text, "");
  assert.match(r.warning, /kept only 20 of 50 words/);
});

test("filler removal on a long clip is fine", () => {
  const r = judgeCleanup(RAW, `<cleaned>${RAW.split(" ").slice(0, 44).join(" ")}</cleaned>`, "stop");
  assert.equal(r.text.split(" ").length, 44);
  assert.equal(r.warning, null);
});

test("short clips are not held to the ratio", () => {
  // "um, like, yeah okay" can legitimately shrink by half
  const r = judgeCleanup("um like yeah okay", "<cleaned>Yeah, okay.</cleaned>", "stop");
  assert.equal(r.text, "Yeah, okay.");
});
