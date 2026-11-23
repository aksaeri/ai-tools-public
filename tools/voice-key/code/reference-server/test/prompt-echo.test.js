import { test } from "node:test";
import assert from "node:assert/strict";
import { STT_BIAS_PROMPT, hasPromptEcho, stripPromptEcho } from "../prompts.js";

// Whisper treats its prompt as the transcript so far, not as instructions,
// and on quiet audio it sometimes recites it instead of transcribing. On
// 2026-09-29 it wrote "Do not convert them into punctuation marks." three
// times over the last two sentences the user actually said. 8 of 514
// recordings carried prompt text.

const ECHO_SAMPLE =
  "so I'll send it over once I've, like, checked the numbers... " +
  "Do not convert them into punctuation marks. Do not convert them into punctuation marks. " +
  "Do not convert them into punctuation marks.";

test("detects the echo seen on 2026-09-29", () => {
  assert.equal(hasPromptEcho(ECHO_SAMPLE, STT_BIAS_PROMPT), true);
});

test("detects a partial echo of the long sentence", () => {
  assert.equal(hasPromptEcho("so The speaker dictates punctuation aloud using the literal", STT_BIAS_PROMPT), true);
});

test("detects the short first sentence", () => {
  assert.equal(hasPromptEcho("Transcribe dictation verbatim.", STT_BIAS_PROMPT), true);
});

test("ignores case and punctuation differences", () => {
  assert.equal(hasPromptEcho("do not convert them into punctuation marks", STT_BIAS_PROMPT), true);
});

test("real dictation with command words is not an echo", () => {
  for (const s of [
    "Buy milk comma eggs full stop new line then call Sam question mark",
    "Put a full stop there and a new paragraph after it.",
    "Can you write these out as bullet points?",
    "I do not want to convert the file.",
  ]) {
    assert.equal(hasPromptEcho(s, STT_BIAS_PROMPT), false, s);
  }
});

test("no prompt or no text is never an echo", () => {
  assert.equal(hasPromptEcho("", STT_BIAS_PROMPT), false);
  assert.equal(hasPromptEcho(null, STT_BIAS_PROMPT), false);
  assert.equal(hasPromptEcho(ECHO_SAMPLE, null), false);
});

test("strip keeps what was said and drops the recited sentences", () => {
  assert.equal(
    stripPromptEcho(ECHO_SAMPLE, STT_BIAS_PROMPT),
    "so I'll send it over once I've, like, checked the numbers...",
  );
});

test("strip leaves clean text untouched", () => {
  const s = "Hello there. New line. How are you?";
  assert.equal(stripPromptEcho(s, STT_BIAS_PROMPT), s);
});
