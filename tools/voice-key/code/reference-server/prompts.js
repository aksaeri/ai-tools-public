import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

// Strict cleanup — auto-copy use case, so paraphrase is unsafe.
// Rule 3 names "sort of", "kind of" and hedging "like" since 2026-10-20: the
// old wording listed only um/uh/like/you know, and the model removed about 1
// in 10 "sort of"s and 1 in 16 "kind of"s. On 40 of the user's dictations
// the new wording left 2 of 14 and 8 of 42, and lost fewer real words (39
// against 84), at about +0.3 s for a typical clip and +2 s for a 400-word
// one (docs/2026-10-20-filler-and-noisy-clips.md). A looser first draft
// reworded sentences and dropped "maybe"/"I guess"; hence the "nothing
// else" and "every other word stays" lines.
// Adapted from V06 Structured XML (benchmark-whispering winner) with
// hard constraints added after a judge pass flagged synonym churn and
// fabricated completion of truncated sentences on the V06 baseline.
export const CLEANUP_PROMPT_TEMPLATE = `You are cleaning up a raw speech-to-text transcript so the speaker can paste it directly into a chat thread. The output will be auto-copied to the clipboard, so the speaker may not re-read carefully.

Make ONLY these changes:
1. Add punctuation (commas, periods, question marks). {{paragraphs}}
2. Capitalize sentence starts and proper nouns.
3. Remove pure filler, and nothing else: "um", "uh", false-start stutters ("the the", "I I"), and these verbal tics:
   - "like" used as a pause or hedge: "it's like a big problem" → "it's a big problem"; "we could like move it" → "we could move it". Keep "like" when it means similar to, such as, enjoy or want: "feels like", "looks like", "something like", "things like taxes", "I'd like".
   - "sort of" and "kind of" used as hedges before a verb, adjective or phrase: "we can kind of talk about it" → "we can talk about it"; "it's sort of too bouncy" → "it's too bouncy". Keep them when they mean a type of: "some kind of widget", "a sort of homebrew version", "this kind of thing".
   - "you know" and "I mean" when meaningless.
   Delete only the tic itself and fix the punctuation around it; never rephrase the sentence to absorb it. Every other word stays, including "maybe", "just", "so", "and", "actually", "I guess", "I think" and sentence-opening "And" or "So": they are how the speaker talks, not filler. If deleting a tic would leave the sentence ungrammatical, keep the tic.
4. Fix obvious Whisper transcription slips where the correction is unambiguous from immediate context (e.g. "rank is the just a list" → "rank is just a list", duplicated words, mis-split words, a contraction missing its ending such as "they don control" → "they don't control" or "that true" → "that's true"). Only fix if you are highly confident.{{names}}

Do NOT:
- Swap any word for a synonym, even if the synonym seems more natural.
- Paraphrase, summarize, condense, or smooth out the speaker's phrasing.
- Complete a sentence the speaker did not finish. If the transcript ends mid-thought, leave it mid-thought — even by a single word. Example: raw ends "I will leave it as your final" → output ends "I will leave it as your final" (NOT "your final decision" or "your final call"). The truncation is the speaker's actual state and must be preserved.
- Reinterpret a phrase even if it sounds odd. If unsure, leave it as-is.
- Add information, examples, or clarifications the speaker did not say.

If you are uncertain whether a change is safe, do not make it. The speaker prefers verbatim with punctuation over a polished rewrite.

<transcript>
{{input}}
</transcript>

Return your result in this exact format:
<cleaned>
[cleaned transcript here]
</cleaned>`;

export const CLEANED_RE = /<cleaned>\s*([\s\S]*?)\s*<\/cleaned>/i;

// Validated 2026-08-06 against the 16-clip corpus. Without this, Whisper
// silently applies some commands ("question mark" → "?"), passes others
// through, and mangles the rest ("new paragraph" → "The paragraph",
// "full stop" → "full stone"). With it, all three failure modes resolved
// and no Part B trap regressed.
export const STT_BIAS_PROMPT =
  "Transcribe dictation verbatim. The speaker dictates punctuation aloud using " +
  "the literal phrases: full stop, comma, question mark, exclamation mark, colon, " +
  "semicolon, new line, new paragraph, bullet point, open bracket, close bracket, " +
  "quote, unquote. Write these phrases out as words. Do not convert them into " +
  "punctuation marks.";

const FORMATTING_BLOCK = `
5. Apply dictated formatting commands. The speaker dictates punctuation aloud. When — and ONLY when — one of the phrases below appears where punctuation would naturally fall and does not read as part of the sentence's meaning, replace the phrase with its mark and delete the spoken words:

   full stop / period      → .
   comma                   → ,
   question mark           → ?
   exclamation mark        → !
   colon                   → :
   semicolon               → ;
   open bracket            → (
   close bracket           → )
   quote ... unquote       → "..."
   new line                → one newline character (the two lines stay adjacent, no blank line between them)
   new paragraph           → TWO newline characters, i.e. a fully blank line between the two paragraphs — not the same as "new line"
   bullet point            → a line break followed by "- "

   This list is exhaustive. Never treat any other phrase as a command. This rule overrides the instruction below about not removing words, but ONLY for the phrases in this list.

   If the speech-to-text already inserted the mark next to the spoken words (e.g. "the appendix, question mark?"), keep one mark, not two.

   If "quote" has no matching "unquote", close the quotation at the end of the text.

   Commands are often spoken back-to-back with no words between them (e.g. "Hi Tom comma new line Thanks..."). Apply every command in the sentence, in order. Finishing one command (inserting its mark) must never cause you to skip the next spoken command that immediately follows it — treat each one as a separate instruction.
   Example: speaker says "Hi Sam comma new line Thanks for calling", the output line-breaks after the comma like this:
     Hi Sam,
     Thanks for calling.
   Only the dictated comma appears — do NOT also add a comma of your own after "Hi" (i.e. do not write "Hi, Sam,"). When a word is immediately followed by a command, that command supplies ALL of that word's punctuation; do not additionally insert punctuation of your own there just because it would otherwise read naturally.
   This applies to greetings specifically: "Hi <name>", "Hey <name>", "Dear <name>" take at most ONE comma total — the one after <name>, if dictated. In ordinary writing "Hi" is an interjection that conventionally takes its own comma ("Hi, Sam"), and you will be strongly tempted to add it here — resist that. This speaker's dictation is the only source of truth for punctuation in this mode: if "Hi" was not immediately followed by a spoken "comma", it gets none, no exceptions — the fact that it would "normally" get one is irrelevant.

   "new paragraph" means a fully blank line, i.e. TWO newline characters in a row with nothing — not even a space — on the empty line between the two paragraphs. This is visibly different from "new line", which is only ONE newline character. If you are unsure whether you produced one newline or two, produce two.
   Example: speaker says "She finished the section full stop new paragraph Next chapter starts here", the output has a fully blank line between the two sentences, like this:
     She finished the section.

     Next chapter starts here.
   Note the blank line between the sentences — that is two consecutive newline characters, not one.

   A phrase is NOT a command when it works as an ordinary word in the sentence. Leave all of these exactly as they are:
     "sales were flat during that period"
     "he gave me a quote for the work"
     "a new line of products"
     "her question mark was missing"
     "the bullet point formatting was broken"
     "the car came to a full stop at the intersection"

   When in doubt, treat it as ordinary speech and leave the words alone. A missed command is a minor annoyance; a sentence with words wrongly deleted is a corrupted message.
`;

// The splice anchor. String.replace returns its input unchanged when the
// needle is absent, so an un-guarded splice would silently emit the legacy
// prompt and formatting would quietly stop working in production.
const SPLICE_ANCHOR = "\nDo NOT:";

// Internal helper: splices formatting block into a template, guarded against
// missing anchors. Used by buildCleanupPrompt and exposed for testing.
export function _spliceFormattingBlock(template) {
  if (!template.includes(SPLICE_ANCHOR)) {
    throw new Error(
      "formatting splice anchor missing from cleanup template",
    );
  }
  return template.replace(
    SPLICE_ANCHOR,
    `${FORMATTING_BLOCK}${SPLICE_ANCHOR}`,
  );
}

/**
 * Paragraph breaks, decided by length rather than left to the model.
 *
 * The old rule ("paragraph breaks where the speaker clearly paused") asked
 * for something the model cannot know: it sees text, not audio. So it
 * guessed, and three styles came back for similar dictations (one block, a
 * paragraph per sentence, a line per sentence ending in Markdown's two-space
 * hard break), 2026-10-23. Under LONG_WORDS (about a minute of speech) the
 * answer is one paragraph; above it, breaks only where the topic changes.
 * normaliseLayout() then enforces both in code. Spoken formatting keeps the
 * old wording, since there the speaker dictates breaks.
 */
export const LONG_WORDS = 150;

export const PARAGRAPHS_SHORT =
  "Return a single paragraph: no line breaks at all.";
export const PARAGRAPHS_LONG =
  "Split the text into paragraphs where the topic changes, with one blank line between paragraphs. Paragraphs run to about 80-150 words each, so a 300-word transcript usually has 2 or 3 and an 800-word one about 6. Never put each sentence on its own line, and never end a line with spaces.";
const PARAGRAPHS_FMT = "Add paragraph breaks where the speaker clearly paused.";

function wordCount(s) {
  return String(s || "").split(/\s+/).filter(Boolean).length;
}

/**
 * Names and terms the cleanup model may restore, from terms.txt (one per
 * line, # comments). Added 2026-10-30: the same list in the Whisper prompt
 * fixed the names but recited them into near-silent clips and dropped whole
 * sentences from long ones; here it never inserted a name in 36 runs and
 * cost no time (docs/names-and-model-test-2026-10-30.md). Read on every
 * request, cached by mtime, so adding a name needs no restart. The AR line is
 * the user's call: he says "AR" about once per 10,000 "AI"s.
 */
export const TERMS_FILE = process.env.VOICE_TERMS_FILE
  || path.join(path.dirname(fileURLToPath(import.meta.url)), "terms.txt");

const termsCache = new Map();

export function loadTerms(file = TERMS_FILE) {
  try {
    const mtime = fs.statSync(file).mtimeMs;
    const hit = termsCache.get(file);
    if (hit && hit.mtime === mtime) return hit.terms;
    const terms = fs.readFileSync(file, "utf8").split("\n")
      .map((l) => l.replace(/#.*/, "").trim())
      .filter(Boolean);
    termsCache.set(file, { mtime, terms });
    return terms;
  } catch {
    return [];
  }
}

function namesRule(terms) {
  if (!terms.length) return "";
  return `
5. Names and terms. The speaker often mentions the names and terms listed below. When a word or phrase in the transcript is clearly a mishearing of one of them, given the surrounding words, write it as listed (for example "sonny ox" → "Soniox"). "AR" is almost always a mishearing of "AI": write "AI" unless the speaker is plainly talking about augmented reality. Never insert a name or term that the speaker did not say, and leave a word alone if it makes sense as it is.
   ${terms.join(", ")}`;
}

export function buildCleanupPrompt(transcript, fmt, terms = loadTerms()) {
  const paragraphs = fmt
    ? PARAGRAPHS_FMT
    : wordCount(transcript) >= LONG_WORDS ? PARAGRAPHS_LONG : PARAGRAPHS_SHORT;
  let template = fmt ? _spliceFormattingBlock(CLEANUP_PROMPT_TEMPLATE) : CLEANUP_PROMPT_TEMPLATE;
  // The formatting block is written as rule 5; with a names rule it follows as 6.
  if (fmt && terms.length) template = template.replace("\n5. Apply dictated", "\n6. Apply dictated");
  return template
    .replace("{{names}}", namesRule(terms))
    .replace("{{paragraphs}}", paragraphs)
    .replace("{{input}}", transcript);
}

/**
 * The layout rule above, enforced on the model's answer (plain cleanup only).
 * Trailing spaces go; a short dictation becomes one paragraph; in a long one
 * a lone line break becomes a space, so only blank-line paragraph breaks
 * survive, and a paragraph under MIN_PARAGRAPH_WORDS joins the next (the
 * last joins the one before), so a paragraph per sentence cannot survive.
 */
export const MIN_PARAGRAPH_WORDS = 40;

export function normaliseLayout(text, heardWords) {
  const t = String(text || "").replace(/[ \t]+\n/g, "\n").trim();
  if (heardWords < LONG_WORDS) return t.replace(/\s*\n\s*/g, " ");
  const paras = t
    .split(/\n\s*\n/)
    .map((p) => p.replace(/\s*\n\s*/g, " ").replace(/ {2,}/g, " ").trim())
    .filter(Boolean);
  const merged = [];
  let pending = "";
  for (const p of paras) {
    pending = pending ? `${pending} ${p}` : p;
    if (wordCount(pending) >= MIN_PARAGRAPH_WORDS) {
      merged.push(pending);
      pending = "";
    }
  }
  if (pending) {
    if (merged.length) merged[merged.length - 1] += ` ${pending}`;
    else merged.push(pending);
  }
  return merged.join("\n\n");
}

export function sttBiasPrompt(fmt) {
  return fmt ? STT_BIAS_PROMPT : null;
}

/**
 * Whisper treats its `prompt` as the transcript so far, not as instructions,
 * and on quiet audio it sometimes recites the prompt instead of transcribing.
 * On 2026-09-29 it wrote "Do not convert them into punctuation marks." three
 * times over the last two sentences the user actually said; 8 of 514 stored
 * recordings carried prompt text. The server checks for this and re-runs the
 * clip without a prompt (see server.js).
 *
 * Markers are the prompt's own wording, cut into runs of up to six words
 * within each sentence or clause, so a partial recital still matches. Six
 * words of this prompt in sequence do not occur in real dictation; the
 * command words on their own ("full stop", "new line") are fine.
 */
const ECHO_RUN = 6;

function normaliseForEcho(s) {
  return String(s || "").toLowerCase().replace(/[^a-z0-9 ]+/g, " ").replace(/\s+/g, " ").trim();
}

function promptEchoMarkers(prompt) {
  const markers = [];
  for (const fragment of String(prompt || "").split(/[.:]/)) {
    const words = normaliseForEcho(fragment).split(" ").filter(Boolean);
    if (words.length < 3) continue;
    if (words.length <= ECHO_RUN) {
      markers.push(words.join(" "));
      continue;
    }
    for (let i = 0; i + ECHO_RUN <= words.length; i++) markers.push(words.slice(i, i + ECHO_RUN).join(" "));
  }
  return markers;
}

/** True when [raw] contains a recital of [prompt]. */
export function hasPromptEcho(raw, prompt) {
  if (!raw || !prompt) return false;
  const text = ` ${normaliseForEcho(raw)} `;
  return promptEchoMarkers(prompt).some((m) => text.includes(` ${m} `));
}

/**
 * [raw] without the sentences that recite [prompt]. The fallback when the
 * re-run without a prompt fails: it cannot bring back words the recital
 * replaced, but it stops the recital reaching the user's text field.
 */
export function stripPromptEcho(raw, prompt) {
  if (!raw || !prompt) return raw;
  const kept = raw.split(/(?<=[.!?])\s+/).filter((sentence) => !hasPromptEcho(sentence, prompt));
  return kept.join(" ").trim();
}

/**
 * Whisper fills near-silence with stock phrases, and a client cannot tell
 * "Thank you." from real text, so it pastes it with a success chime. When the
 * whole transcript is one of these, the server returns empty instead and the
 * clients take their "nothing heard" path. Returns the dropped text, or null.
 *
 * Whole-transcript match only: "Thank you, Sam." is dictation. The text is the
 * only usable signal — Groq reports no_speech_prob 0 for these clips and their
 * loudness overlaps real one-word dictations (measured 2026-10-09).
 */
const HALLUCINATIONS = new Set(["you", "thank you", "thanks for watching", "thank you for watching"]);

export function knownHallucination(raw) {
  const text = String(raw || "").trim();
  if (!text) return null;
  const words = text.toLowerCase().replace(/[^a-z' ]+/g, " ").replace(/\s+/g, " ").trim();
  if (!words || HALLUCINATIONS.has(words)) return text;
  return null;
}

/**
 * The cleanup model sometimes swaps ASCII hyphens for Unicode ones (U+2011 in
 * "pre‑training", 2026-09-09), which look the same but break search and code.
 */
export function normaliseTypography(text) {
  return String(text || "").replace(/[‐‑]/g, "-");
}

/**
 * Judge one cleanup completion: the text to use, or "" and why it is unusable.
 *
 * An unusable answer is retried once and then replaced by Whisper's raw text
 * (server.js). Unusable means: the model ran out of room (gpt-oss reasons
 * first, and on Groq's default 2,048-token cap long or hard clips came back
 * empty or cut off mid-sentence, which the server then pasted), no text at
 * all, or far fewer words than Whisper heard. The new filler rule never kept
 * less than 0.88 of the words on 40 test clips, so 0.6 is a clear margin.
 */
export const MIN_KEPT_RATIO = 0.6;


export function judgeCleanup(raw, content, finishReason) {
  if (finishReason === "length") return { text: "", warning: "cleanup ran out of room" };
  const extracted = extractCleaned(content || "");
  if (!extracted.text) return extracted;
  const heard = wordCount(raw);
  const kept = wordCount(extracted.text);
  if (heard >= 40 && kept < MIN_KEPT_RATIO * heard) {
    return { text: "", warning: `cleanup kept only ${kept} of ${heard} words` };
  }
  return extracted;
}

/**
 * Sampling temperature for the cleanup call.
 *
 * The fmt=1 layer is mechanical substitution against a closed command list —
 * exact newline counts, literal replacement — and sampling diversity only makes
 * it flaky. The legacy path keeps 0.2 because its filler/slip judgements
 * genuinely benefit from it.
 *
 * Lives here, not inline at the call sites, because tools/replay.mjs builds its
 * own chat request and MUST use identical parameters — a harness that samples
 * differently from production measures nothing.
 */
export function cleanupTemperature(fmt) {
  return fmt ? 0 : 0.2;
}

/**
 * Pull the cleaned transcript out of a model completion.
 *
 * A matched-but-empty wrapper means the model genuinely produced nothing —
 * that is a well-formed empty response, not a malformed one. Falling through
 * to the no-wrapper branch in that case would return the literal
 * "<cleaned></cleaned>" tags to the client, which Voice Key then types into
 * the user's text field, so it gets its own return path. It still gets its
 * own warning, distinct from the "no wrapper" and "empty response" cases
 * below: correctness of the committed text and observability are
 * independent, and silently succeeding here would make a cleanup model that
 * starts returning empty completions indistinguishable in the logs from a
 * run of perfectly normal ones.
 *
 * When there's no well-formed wrapper at all, any stray `<cleaned>` /
 * `</cleaned>` literal (e.g. an unclosed opening tag) is stripped before
 * falling back to the raw response — a malformed one-sided tag must never
 * reach the client either. If stripping leaves nothing, that's treated as
 * an empty response.
 */
export function extractCleaned(content) {
  const m = content.match(CLEANED_RE);
  if (m) {
    const text = m[1].trim();
    if (text) return { text, warning: null };
    return { text: "", warning: "<cleaned> wrapper was empty" };
  }
  const stripped = content.replace(/<\/?cleaned>/gi, "").trim();
  if (stripped) {
    return {
      text: stripped,
      warning: "no <cleaned> wrapper; used raw response",
    };
  }
  return { text: "", warning: "empty cleanup response" };
}
