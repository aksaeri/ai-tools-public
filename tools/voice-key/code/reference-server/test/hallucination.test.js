import { test } from "node:test";
import assert from "node:assert/strict";
import { knownHallucination, normaliseTypography } from "../prompts.js";

// Whisper fills near-silence with stock phrases. Every whole-transcript ".",
// "you" and "Thank you." in recordings/ up to 2026-10-09 (15 clips, 656 in
// all) was an accidental tap or a silent clip; none was real dictation. Groq
// reports no_speech_prob 0.00 for all of them, and loudness does not separate
// them from real one-word dictations, so the text is the only signal.

test("punctuation-only transcripts are dropped", () => {
  for (const s of [".", "..", " . ", "?", "…"]) assert.ok(knownHallucination(s), JSON.stringify(s));
});

test("the stock near-silence phrases are dropped", () => {
  for (const s of ["you", "You", "you.", "Thank you.", "thank you", "Thank you!", "Thanks for watching!", "Thank you for watching."]) {
    assert.ok(knownHallucination(s), s);
  }
});

test("real dictation that contains the phrases is kept", () => {
  for (const s of ["Thank you, Sam.", "Thank you so much for this.", "you know what I mean", "Okay.", "Let's go.", "Borderline.", "Do."]) {
    assert.equal(knownHallucination(s), null, s);
  }
});

test("empty input is not a hallucination", () => {
  assert.equal(knownHallucination(""), null);
});

test("non-breaking and Unicode hyphens become ASCII hyphens", () => {
  // gpt-oss-20b wrote "pre‑training" on 2026-09-09 (h63vaj).
  assert.equal(normaliseTypography("pre‑training and re‐run"), "pre-training and re-run");
});

test("dashes and quotes are left alone", () => {
  const s = "one – two — “three”";
  assert.equal(normaliseTypography(s), s);
});
