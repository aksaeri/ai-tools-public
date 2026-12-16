# Voice: the scanner and the close read

Read this when the scanner flags paragraphs to close-read, or when a draft sounds like an AI wrote it. It used to be the voice-check skill (merged into writing-for-humans on 2026-12-16).

The point is not to make writing "human". It is to remove the familiar mannerisms that make a reader stop trusting the prose, and to decline them rather than paper over them. They matter most on serious topics (risk, grief, illness, care), where a corporate, decisive voice is a kind of dishonesty about the subject.

## Running the scanner

```
python3 "${CLAUDE_SKILL_DIR}/scripts/scan.py" <file> --grade-target 10
```

It prints a markdown report in milliseconds: budgets for the whole document (reading grade first, then em-dashes, vocabulary, throat-clearing and the rest), located hits with line numbers, and paragraphs to close-read. Fix anything over budget first. Then go through the located hits: most are cut-in-place calls, so keep the word only if it is genuinely the right one. Then close-read the listed paragraphs against the checklist below, for the things the scanner can't see: rhythm, content inflation, true antithesis, hedging as a pose. Re-run after every round of edits.

Judgement flags (antithesis, conjunctive commas, trailing participles, punch-then-explain) are candidates, not errors. A technical term of art ("transformative AI" in a paper about it) stays.

Not for: code and comments, terse chat, tool narration, lists where the list is the content, and documents whose subject is voice tics (the scanner can't tell an example of a tic from a use of one).

## Scan the whole document, every time

When you've added a new chunk to a document you're already editing
(`+100 words` to a 2000-word draft), always run the scanner on the WHOLE
document, not just the new chunk.

The thresholds in this skill (one em-dash per 400 words, throat-clearing
target zero, etc.) are document-wide. If each round of editing scans only
the new section, each round silently grants itself a fresh budget. The
whole-document voice degrades while every individual pass reports fine.
The scanner against the full file is what stops the drift.

## The checklist

The scanner handles the mechanical detection in §1, §3, §5, §9 below,
and lists candidates for §12. The other categories require judgement; close-read the paragraphs the
scanner flagged against this list.

### 1. Antithesis / false-contrast constructions

The strongest single Claude tic. Watch for:

- "Not X. Y." (two adjacent sentences with the same shape)
- "It's not just X — it's Y"
- "Not X, but Y"
- "No X, no Y, just Z"
- "Not a nitpick. A structural argument."

These mimic the shape of insight without the content of one. They
announce a correction even when no misconception was on the table. Cut
almost all of them. If the contrast is real, write it as a normal
sentence that earns the contrast rather than performing it.

*Bad:* "This isn't a framework problem. It's a structural one."
*Better:* "The problem is structural rather than editorial, and that changes what the next revision has to do."

### 2. Punch-line short sentences in parallel construction

- "Something has to give."
- "Keeps you honest."
- "Silent is not."
- "The list grows."

Three-to-five-word declaratives placed to land, often at the end of a
paragraph or stacked for rhythm. The length is the whole move. They
perform decisiveness without carrying content a longer sentence couldn't
have carried more honestly. Cut most; for the few you keep, make sure
the sentence is actually saying something irreducible.

#### 2a. Punch-then-explain (the bolded shape)

A specific failure mode the flat punch-sentence test misses:

> **Short bold statement.** Longer explanatory sentence that elaborates.

The bolded punch and the explanation read fine in isolation; the
adjacency is the tell. The bold pretends the short sentence is a
heading, but the explanation that immediately follows is doing the
heading's job. Pick one or the other: either give the section a real
heading and let the explanation stand as a paragraph, or skip the bold
and write a single ordinary sentence.

The scanner flags any paragraph where sentence one is six words or
fewer (often bolded) and sentence two is fifteen words or more.

### 3. AI-marker vocabulary

Words that appear with abnormal frequency in LLM output and almost never
in strong human prose. Strike on sight unless the word is genuinely the
right one. The scanner reports each occurrence so you can judge.

- *Sales-flavour verbs:* delve, dive into, unpack, shed light on, pave
  the way, leverage, harness, bolster, foster, underscore, emphasize,
  showcase, highlight, align with, navigate (figurative)
- *Weighty-sounding adjectives:* pivotal, transformative, robust,
  seamless, groundbreaking, cutting-edge, intricate, meticulous, crucial,
  compelling, nuanced (as empty modifier)
- *Hollow nouns:* tapestry, landscape (as metaphor), testament,
  cornerstone
- *Copula avoidance:* "serves as" → "is"; "features" → "has"; "boasts" → "has"
- *Throat-clearing:* "In today's…", "It's important to note that…",
  "It's worth noting…", "Let me be clear…", "Let's explore…",
  "Ultimately", "Fundamentally"
- *Gerund-inflation:* "highlighting importance," "underscoring
  significance," "reflecting a broader trend"

The test: would a careful human writer, sober and unpaid, reach for this
word? If no, replace it with the ordinary word it's decorating.

When the flagged word is a technical term of art for the subject (e.g.
"transformative AI" in a paper about transformative AI), the right call
is to keep it and move on. The scanner cannot make that judgement; you
can in two seconds.

### 4. Rule of three / tricolon

Parallel three-part lists where the three items are not really distinct:

- "adjective, adjective, adjective" as a default
- "They were tired, they were hungry, they were done."
- "It's messy. It's unfinished. It's honest."

Humans use tricolons sparingly, for emphasis. LLMs use them as a default
rhythm. If a draft has more than one tricolon per several paragraphs,
cut at least half; make some into doubles or singles.

### 5. Em-dash overuse

The single most recognisable punctuation tell. Two separate budgets:

- **In prose:** at most one em-dash per 400 words. The scanner reports
  the count against this budget; if you're over, cut some.
- **In headings, TOC entries, or short list-item labels:** target zero.
  A TOC with an em-dash per entry blows the spirit of the rule while
  staying under any per-word count. Replace with colons, parens, or just
  rewrite the label.

Substitute commas, parentheses, or a full stop followed by a normal
sentence. Do not use em-dashes for parallel punch clauses ("X — and Y").

### 6. Typographic scaffolding doing the work of prose

- "§ 1 / § 2" section numbers
- Coloured tags like "**structural / ethical / political**"
- Bold-for-emphasis on many words per paragraph (scanner flags > 3 bold
  spans per paragraph)
- Inline list-headers: "**Bold term:** explanation" as the dominant
  paragraph shape (scanner flags paragraphs that open this way)
- "What this is / What this is not" sectioning
- Endless callout boxes
- Parenthetical meta-counts on labels: "(embedded)", "(17 entries)",
  "(updated)" — characteristic LLM helpfulness noise

If you've scaffolded the piece so heavily that the typography is
carrying the argument, the prose has failed. Keep structure only where
the content is genuinely list-shaped; otherwise write paragraphs that
explain themselves.

### 7. Uniform sentence rhythm

LLM prose tends to be metronomic: every sentence roughly the same
length, the same grammatical shape, no sudden short breaks, no long
trailing qualifications. Vary the rhythm on purpose. Good prose has
occasional sentence fragments, a few long clause-laden sentences, a
sudden one-word paragraph if it is earned, and a few places where the
grammar goes somewhere unexpected because the thought did.

### 8. Hedging as pose

"I'm genuinely uncertain about X" is often a performance of humility
rather than humility itself. So is "honestly, I think" as a sentence
opener.

The honest form is usually shorter: "I don't know whether…" or just the
uncertain claim itself, without the throat-clearing about the fact that
you're uncertain.

### 9. Sycophantic and performative openers/closers

- "Great question!"
- "That's a really thoughtful critique."
- "Hope this helps!"
- "Let me know if…"
- "In conclusion…"
- Generic wrap-up paragraphs ("Ultimately, [restating the thesis]…")

Delete. If the thing you were going to put in the closer was
load-bearing, move it to the body; if it wasn't, it wasn't needed.

### 10. Content inflation

- Significance claims without evidence ("this is a pivotal moment")
- Vague attribution ("experts argue," "observers note")
- Generic examples that could apply to anything
- Conclusions that pose as sharp but are tautologies

### 11. Cute framing devices

- "If you read nothing else..."
- "In 90 seconds." / "In 5 minutes."
- "TL;DR"
- "Here's the thing"
- "The bottom line is"

These promise compression or insight that the framing itself doesn't
deliver. They turn readers off in proportion to the reader's
sophistication. The scanner catches the named phrases; the close-read
pass watches for the spirit.

### 12. Conjunctive comma

A clause, a comma, then a coordinating conjunction (and, but, so, or,
yet) and a short tag clause that adds a pivot or an afterthought:

- "The AI Safety Institute, and what safety groups still want" (a title)
- "It says frontier model testing has commenced, but it hasn't named
  models or results"
- "It advises, and does not regulate"
- "announced for frontier AI only, and not yet law"

The comma stages a small pause before the tag so that it lands as a
turn. One is harmless. A page of them reads as a voice, and the author
flagged it on 2026-11-16 in explainer scripts and a brief that had
passed the scanner cleanly. Three fixes, in rough order of preference:

- **Split into two sentences.** "It advises. It doesn't regulate."
- **Drop the comma and fold the clause in.** "It gives advice but has no
  power to regulate." Titles take no comma: "The AI Safety Institute and
  what safety groups still want".
- **Restructure.** "Frontier model testing has started. No models or
  results have been named."

The scanner counts these as **Conjunctive commas** (judgement) and lists
each one with its line. It flags a comma before the conjunction when the
tag clause is eight words or fewer, or the clause before the comma is
four words or fewer. It leaves alone:

- lists of three or more ("red, green, and blue"), which it recognises
  by an earlier comma in the same clause
- two long clauses joined by a comma and a conjunction
- text inside quotation marks or a blockquote, which you can't reword
- code and tables

It is tuned to be right when it flags, so it misses some. A sentence
with a parenthetical or another earlier comma is passed over ("The ACTU,
which welcomed it, says the job is not done, and wants more"), and so is
a tag of nine words or more. Each flag is a candidate: a gloss such as
"above 100 MW, or 150 MW across a portfolio" is flagged and is fine to
keep. Look for the unflagged ones in the close-read pass.

## Example: bad → less bad → better

**Draft (Claude voice):**

> The framework isn't a map. It's a scaffold. And that changes everything.
> What the explorations surfaced, repeatedly, from unrelated angles, is a
> structural problem rather than an editorial one. The current shape is
> one revision away from being a wellness product for AI anxiety. The fix
> is available. But it requires a specific kind of honesty: the honesty to
> name the offload risk in paragraph one.

Tics present: antithesis ("isn't X. It's Y."), punch sentence ("And that
changes everything"), em-dash flourish, "wellness product for AI anxiety"
(formulaic), "a specific kind of honesty" (hollow abstraction),
"paragraph one" (typographic).

**Revised:**

> Several of the explorations, arriving from unrelated starting points,
> concluded that the framework has a structural problem rather than an
> editorial one, and specifically that without a serious revision it
> reads as private self-care for people who should be doing something
> political. The fix they describe is available but not trivial: it
> would involve opening the document by admitting, plainly, that
> individual capacity-building is not enough, and saying why.

Less performative: fewer antithesis constructions, a real sentence that
carries the thought, concrete language ("private self-care for people
who should be doing something political" instead of "wellness product
for AI anxiety"), no punch-line closers.

## Drafting tips (to reduce tics at the source)

- **Start the first sentence in the middle of the thought**, not with a
  framing device.
- **Write longer sentences than you first reach for.** The instinct to
  chop into three-word punch clauses is the tic. Resist it. A comma is
  usually right where you want an em-dash or a full stop.
- **Contractions.** "It is" → "it's"; "do not" → "don't". Flat academic
  formality is a Claude default; contractions lift it.
- **First person, where honest.** "I don't know" is plainer and truer
  than "one might argue that uncertainty persists here."
- **Avoid announcing structure.** "Here's the thing:" / "Let me
  explain:" / "Three reasons:" → delete. The reader will find the
  structure.
- **Prefer the ordinary word.** Not "navigate this landscape" but
  "figure out what to do." Not "pivotal" but "important" or, better,
  something specific.

## References (research basis)

- Wikipedia, *Signs of AI writing*: canonical list of parallelism,
  antithesis, vocabulary, and punctuation tells.
- `blader/humanizer`: Claude Code skill documenting 29 patterns of
  AI-generated writing (significance inflation, copula avoidance,
  negative parallelisms, rule of three, passive voice).
- Will Francis, *How to Stop Claude Writing Like an AI*: vocabulary
  bans and structural rules.
- Ruben's *Delve* essay: on the AI-marker vocabulary shift over time.
- The author's own feedback (2026-04-18 and 2026-05-28) on a website
  and a policy briefing, kept as a stylistic
  feedback log; the tics named there directly informed §2a, §5, §6,
  and §11.
