#!/usr/bin/env python3
"""writing-for-humans scanner (formerly voice-check's): locate AI-voice tics in a prose document.

Usage: scan.py <file> [--grade-target N]

Prints a markdown report to stdout:
  - Budgets: global counts vs. thresholds (reading grade, em-dashes,
    AI-vocab, etc.). Reading grade is Flesch-Kincaid over prose blocks
    only; the target defaults to 10 (external readers) and the
    writing-for-humans skill passes 12 for documents written for the user.
  - Located hits: line + snippet + pattern, sorted by line. Judgement
    flags (antithesis, conjunctive commas, trailing participles) are
    candidates for the writer to decide on, not errors.
  - Paragraphs to close-read: scanner can't judge rhythm, inflation, or true
    antithesis; flagged + sampled paragraphs for the human/model.

Designed to be cheap so it can be re-run after every edit — the full doc
is the state. On an incremental pass, scanning the whole document gives
the global budget; without that, each pass silently grants itself a fresh
budget and the voice drifts across rounds.
"""
from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path


# ---------- vocabulary lists (from current SKILL.md §3) ----------

SALES_VERBS = [
    "delve into", "delve", "dive into", "unpack", "shed light on",
    "pave the way", "leverage", "harness", "bolster", "foster",
    "underscores", "underscore", "emphasizes", "emphasize",
    "showcases", "showcase", "highlights", "highlight",
    "align with",
    # excess-vocabulary literature (Kobak 2024, Juzek 2025): distinctive verbs.
    # Substring-matched, so inflections (garnered, unveiling) are covered.
    # Deliberately NOT bare "align" (would flag "alignment"), nor common verbs
    # like facilitate/elevate (too frequent in ordinary prose).
    "garner", "elucidate", "unveil", "encompass", "illuminate",
    "pinpoint", "scrutinize", "revolutionize", "streamline", "surpass",
    "exemplify", "unravel", "comprehend",
]

WEIGHTY_ADJ = [
    "pivotal", "transformative", "robust", "seamless",
    "groundbreaking", "cutting-edge", "intricate", "meticulous",
    "crucial", "compelling",
    # excess-vocabulary literature: distinctive adjectives. Skipped the
    # too-common ones (comprehensive, notable, remarkable, exceptional,
    # thorough, versatile, innovative) — they bury the signal.
    "multifaceted", "nuance", "holistic", "foundational", "profound",
    "unparalleled", "formidable", "noteworthy", "unprecedented",
    "invaluable",
]

HOLLOW_NOUNS = ["tapestry", "testament", "cornerstone",
                "realm", "intricacies", "interplay", "groundwork",
                "interconnectedness"]
# "landscape" only as metaphor — flag any use, judgement on the human side
HOLLOW_NOUNS_HEURISTIC = ["landscape"]

THROAT_CLEARING = [
    "in today's", "it's important to note", "it is important to note",
    "it's worth noting", "it is worth noting", "let me be clear",
    "let's explore", "ultimately,", "fundamentally,",
]

SYCOPHANTIC = [
    "great question", "hope this helps", "let me know if",
    "in conclusion", "to summarize", "feel free to",
    "happy to help",
]

# offer-to-continue closers. Empirically the single strongest current-model
# signal in a 2.1M-token chat corpus: "would you like me to elaborate on any
# of these" (1427×) and its siblings dwarf everything topic-independent.
# These leak from chat into Claude-written reports ("Let me know if you'd
# like me to expand any section"). Distinct from SYCOPHANTIC (which is
# generic politeness), so kept separate and counted on its own.
CONVERSATIONAL_FORMULAS = [
    "would you like me to", "would you like to", "do you want me to",
    "is there anything else", "let me know if you'd like",
    "if you'd like, i can", "if you want, i can", "i'd be happy to",
    "i would be happy to", "let me search for", "i can also help",
    "let me know if you have", "would you like more",
]

COPULA_AVOIDANCE = ["serves as", "boasts"]

# new patterns informed by stylistic-feedback.md
CUTE_FRAMING = [
    "if you read nothing else", "tl;dr", "here's the thing",
    "the bottom line is",
]
TIME_PROMISE_RE = re.compile(r"\bin\s+\d+\s+(seconds?|minutes?|hours?)\b", re.I)
META_COUNT_PAREN_RE = re.compile(
    r"\(\s*(\d+\s+\w+|embedded|updated|new|revised)\s*\)"
)

# em-dash character (U+2014). We treat hyphen-minus and en-dash as non-tells.
EM_DASH = "—"

# antithesis (candidates — judgement on the human side)
ANTITHESIS_RE = [
    (re.compile(r"\bit'?s\s+not\s+(just|only|merely)\s+[^.!?\n]{1,80}[—–-]\s*it'?s\b", re.I),
     "antithesis (it's not just X — it's Y)"),
    (re.compile(r"\bnot\s+\w[\w\s']{1,40},\s+but\s+\w", re.I),
     "antithesis (not X, but Y)"),
    (re.compile(r"\bisn'?t\s+(a|the|an)?\s*\w[\w\s']{0,40}\.\s+It'?s\s+(a|the|an)?\s*\w", re.I),
     "antithesis (isn't X. It's Y.)"),
]
# "Not X. Y." short-parallel — two-sentence shape, both short, both declarative
NOT_X_DOT_Y_RE = re.compile(
    r"\bNot\s+[\w'\s,]{1,40}?\.\s+[A-Z][\w'\s,]{1,40}?\."
)

# sentence-initial connectives ("Moreover, ...", "Furthermore, ..."). These
# are fine mid-sentence but read as LLM tics when they open a sentence with a
# trailing comma. Requiring the comma keeps false positives low.
SENTENCE_INITIAL_CONNECTIVES_RE = re.compile(
    r"(?:^|(?<=[.!?])\s+)"
    r"(Additionally|Moreover|Furthermore|Notably|Consequently|Conversely|"
    r"Importantly|Crucially|Significantly|Subsequently),"
)

# trailing present-participle clause (`..., enabling fast review.`). The most
# over-represented structural signal in the 2025-26 literature — current
# models emit sentence-final participial adjuncts 2-5× human rate. The tell is
# *position*: a participle right after a comma in the back half of a sentence,
# wrapping up the main clause. Mid-sentence participles ("Running the tests, we
# found a bug") are fine; the noun stoplist removes -ing words that aren't
# verbs (morning, findings, …).
TRAILING_PARTICIPLE_RE = re.compile(r",\s+([a-z]{2,}ing)\b[^.!?\n]*[.!?]?\s*$", re.I)
PARTICIPLE_NOUN_STOP = {
    "morning", "evening", "building", "meeting", "ceiling", "wedding",
    "thing", "something", "anything", "everything", "nothing", "clothing",
    "being", "spring", "string", "opening", "ending", "beginning",
    "feeling", "warning", "saving", "savings", "earning", "earnings",
    "finding", "findings", "offering", "offerings", "painting", "ceiling",
}

# conjunctive comma (`It advises, and does not regulate.`): a clause, a comma,
# then a coordinating conjunction and a short tag clause that adds a pivot or
# an afterthought. Reported 2026-11-16 from explainer scripts and a brief that
# passed the scanner cleanly. A judgement flag, like antithesis. The rules that
# keep precision up are in find_conjunctive_commas().
CONJ_COMMA_RE = re.compile(r",\s+(and|but|so|or|yet)\s+(?=\S)")
CONJ_TAG_MAX_WORDS = 8      # tag clause this short (or shorter) is the tic
CONJ_FIRST_MAX_WORDS = 4    # ...or the clause before the comma is this short
# a clause boundary stronger than a comma: ; em-dash, spaced en-dash, an
# opening bracket, or a colon that ends a label ("Coverage: ..." / "**Term:**")
_STRONG_BREAK_RE = re.compile(r";|—|\s–\s|\(|:(?=[\s*_]|$)")
_BALANCED_PARENS_RE = re.compile(r"\([^()]*\)")
_NUMBER_COMMA_RE = re.compile(r"(?<=\d),(?=\d)")
_LEADING_MARKER_RE = re.compile(r"^\s*(#+|[-*+]|\d+\.)\s+")
# words that open an introductory phrase ("In June, ..."), whose comma is not
# a list comma
CONJ_INTRO_WORDS = {
    "in", "on", "at", "by", "after", "before", "since", "when", "while", "if",
    "although", "though", "despite", "during", "under", "for", "from", "with",
    "without", "as", "because", "until", "once", "according", "however",
    "instead", "today", "now", "then", "still", "so", "yet", "but", "and",
    "meanwhile", "otherwise", "overall", "first", "second", "finally",
}
CONJ_INTRO_MAX_WORDS = 5
_PRONOUN_SUBJECTS = {"it", "they", "he", "she", "we", "i", "you", "there",
                     "this", "that", "these", "those"}


def _words(s: str) -> list[str]:
    return [w.lower() for w in re.findall(r"[A-Za-z][A-Za-z'’-]*", s)]


def _after_intro_phrase(head: str, tail: str) -> str | None:
    """If `head` (the text before the flagged comma) is an introductory phrase
    plus a clause ("In June, the institute gives advice"), return the clause.
    Return None if the earlier comma looks like a list comma instead. Kept
    narrow on purpose: one earlier comma, a short opener that starts with a
    preposition or connective, a middle of three or more words, and no noun
    phrase repeated in parallel ("In the first year, the second year, and
    the third year")."""
    if head.count(",") != 1:
        return None
    opener, middle = head.split(",")
    opener_words = _words(opener)
    if not opener_words or opener_words[0] not in CONJ_INTRO_WORDS:
        return None
    if _token_count(opener) > CONJ_INTRO_MAX_WORDS or _token_count(middle) < 3:
        return None
    middle_words, tail_words = _words(middle), _words(tail)
    if (middle_words and tail_words and middle_words[0] == tail_words[0]
            and middle_words[0] not in _PRONOUN_SUBJECTS):
        return None
    return middle

# inline list-headers (`**Bold term:** explanation` opening a paragraph)
INLINE_HEADER_RE = re.compile(r"^\s*\*\*[A-Z][^*]{1,40}:\*\*\s+")

# bold span counter (one match per bold span)
BOLD_RE = re.compile(r"\*\*[^*\n]+\*\*")

# em-dash budget: 1 per 400 words of prose (current SKILL.md threshold)
EMDASH_PER_WORDS = 400

# reading grade (Flesch-Kincaid grade level) over prose blocks only.
# Document-wide target defaults to grade 10 (override with --grade-target);
# individual paragraphs above PARA_GRADE_FLAG are listed as located hits so
# the writer can see where the density sits. Paragraphs shorter than
# PARA_GRADE_MIN_WORDS are too small to grade meaningfully and are skipped.
DEFAULT_GRADE_TARGET = 10
PARA_GRADE_FLAG = 14
PARA_GRADE_MIN_WORDS = 30


# ---------- data ----------

@dataclass
class Hit:
    line: int
    pattern: str
    snippet: str

@dataclass
class Block:
    kind: str           # 'heading' | 'list_item' | 'quote' | 'paragraph' | 'code' | 'table'
    line_start: int     # 1-indexed
    text: str
    raw_lines: list[str] = field(default_factory=list)


# ---------- markdown parsing ----------

def parse_blocks(text: str) -> list[Block]:
    """Split markdown into blocks. Code fences are isolated and skipped for
    most checks. Headings, list items, and quotes are tagged so we can
    apply different rules (e.g. em-dashes in headings)."""
    lines = text.split("\n")
    blocks: list[Block] = []
    para_buf: list[str] = []
    para_start = 0
    in_code = False
    code_start = 0
    code_buf: list[str] = []

    def flush_para():
        nonlocal para_buf, para_start
        if para_buf:
            blocks.append(Block("paragraph", para_start, "\n".join(para_buf), list(para_buf)))
            para_buf = []

    # YAML frontmatter (--- ... --- at the very top) is metadata, not prose.
    # Keep it as a 'code' block so no detector or grade counts it.
    first = 0
    if lines and lines[0].strip() == "---":
        for j in range(1, len(lines)):
            if lines[j].strip() == "---":
                blocks.append(Block("code", 1, "\n".join(lines[: j + 1]), lines[: j + 1]))
                first = j + 1
                break

    for i, line in enumerate(lines):
        if i < first:
            continue
        n = i + 1
        stripped = line.lstrip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            if in_code:
                blocks.append(Block("code", code_start, "\n".join(code_buf), list(code_buf)))
                code_buf = []
                in_code = False
            else:
                flush_para()
                in_code = True
                code_start = n + 1
            continue
        if in_code:
            code_buf.append(line)
            continue
        if line.strip() == "":
            flush_para()
            continue
        if stripped.startswith("#"):
            flush_para()
            blocks.append(Block("heading", n, line, [line]))
            continue
        if re.match(r"^\s*([-*+]|\d+\.)\s+", line):
            flush_para()
            blocks.append(Block("list_item", n, line, [line]))
            continue
        if stripped.startswith(">"):
            flush_para()
            blocks.append(Block("quote", n, line, [line]))
            continue
        if stripped.startswith("|"):
            flush_para()
            blocks.append(Block("table", n, line, [line]))
            continue
        if not para_buf:
            para_start = n
        para_buf.append(line)
    flush_para()
    return blocks


# ---------- HTML parsing ----------

HTML_BLOCK_ELEMENTS = {
    "h1", "h2", "h3", "h4", "h5", "h6",
    "p", "li", "blockquote",
    "pre",
    "figcaption", "caption",
    "dd", "dt",
    "td", "th",
}
HTML_SKIP_ELEMENTS = {"script", "style", "svg", "noscript", "template", "iframe", "head"}
HTML_BOLD_ELEMENTS = {"strong", "b"}


def _html_block_kind(tag: str) -> str:
    if tag.startswith("h") and len(tag) == 2 and tag[1].isdigit():
        return "heading"
    if tag == "li":
        return "list_item"
    if tag == "pre":
        return "code"
    if tag == "blockquote":
        return "quote"
    if tag in ("td", "th"):
        return "table"
    return "paragraph"


class _HtmlBlockExtractor(HTMLParser):
    """Walk HTML and emit Block objects with original-file line numbers.
    Bold spans (<strong>/<b>) are rewritten as **text** so the markdown-shaped
    detectors (inline-header, bold-density) continue to work."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[Block] = []
        self._open: list[dict] = []
        self._skip_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in HTML_SKIP_ELEMENTS:
            self._skip_depth += 1
            return
        if self._skip_depth:
            return
        if tag in HTML_BLOCK_ELEMENTS:
            line, _ = self.getpos()
            self._open.append({
                "tag": tag,
                "kind": _html_block_kind(tag),
                "line": line,
                "parts": [],
                "bold_open": False,
            })
            return
        if tag in HTML_BOLD_ELEMENTS and self._open:
            self._open[-1]["parts"].append("**")
            self._open[-1]["bold_open"] = True

    def handle_endtag(self, tag):
        if tag in HTML_SKIP_ELEMENTS:
            self._skip_depth = max(0, self._skip_depth - 1)
            return
        if self._skip_depth:
            return
        if tag in HTML_BOLD_ELEMENTS:
            if self._open and self._open[-1]["bold_open"]:
                self._open[-1]["parts"].append("**")
                self._open[-1]["bold_open"] = False
            return
        if tag in HTML_BLOCK_ELEMENTS:
            for i in range(len(self._open) - 1, -1, -1):
                if self._open[i]["tag"] == tag:
                    blk = self._open.pop(i)
                    text = re.sub(r"\s+", " ", "".join(blk["parts"])).strip()
                    if text:
                        self.blocks.append(Block(
                            kind=blk["kind"],
                            line_start=blk["line"],
                            text=text,
                            raw_lines=[text],
                        ))
                    break

    def handle_data(self, data):
        if self._skip_depth or not self._open:
            return
        self._open[-1]["parts"].append(data)


def parse_html_blocks(text: str) -> list[Block]:
    p = _HtmlBlockExtractor()
    p.feed(text)
    return p.blocks


# ---------- word count ----------

def prose_word_count(blocks: list[Block]) -> int:
    """Word count excluding code blocks (which shouldn't get a voice check)."""
    n = 0
    for b in blocks:
        if b.kind == "code":
            continue
        n += len(re.findall(r"\b\w[\w'-]*\b", b.text))
    return n


# ---------- sentence-level utilities ----------

SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z*\"'(\[])")

def split_sentences(text: str) -> list[str]:
    """Cheap-but-reasonable sentence split. Markdown emphasis (* / **)
    around a leading word is tolerated. Not perfect for "Mr. Smith" style
    abbreviations, but accurate enough for voice-tic detection."""
    # strip leading bullet markers so they don't appear as first sentence
    text = re.sub(r"^\s*([-*+]|\d+\.)\s+", "", text, flags=re.M)
    parts = [p.strip() for p in SENTENCE_SPLIT_RE.split(text) if p.strip()]
    return parts


def word_count(s: str) -> int:
    return len(re.findall(r"\b\w[\w'-]*\b", s))


# ---------- readability (Flesch-Kincaid grade) ----------

_VOWEL_GROUP_RE = re.compile(r"[aeiouy]+")
_ALPHA_WORD_RE = re.compile(r"[A-Za-z][A-Za-z'-]*")


def count_syllables(word: str) -> int:
    """Heuristic English syllable count: vowel groups, minus the usual
    silent endings (-e, -es, -ed). Good enough for a document-level grade;
    individual words can be off by one."""
    w = re.sub(r"[^a-z]", "", word.lower())
    if not w:
        return 0
    n = len(_VOWEL_GROUP_RE.findall(w))
    if n > 1:
        if w.endswith("le") and len(w) > 2 and w[-3] not in "aeiouy":
            pass  # ta-ble, sim-ple: the -le is voiced
        elif w.endswith("e"):
            n -= 1  # gone, came, home
        elif w.endswith("ed") and w[-3] not in "dt":
            n -= 1  # walked, mentioned (but want-ed, need-ed)
        elif w.endswith("es") and w[-3] not in "sxz" and not w.endswith(("ches", "shes")):
            n -= 1  # makes, comes (but box-es, watch-es)
    return max(1, n)


def _fk_counts(text: str) -> tuple[int, int, int]:
    """(words, sentences, syllables) for a chunk of prose."""
    words = _ALPHA_WORD_RE.findall(text)
    if not words:
        return 0, 0, 0
    sentences = max(1, len(split_sentences(text)))
    syllables = sum(count_syllables(w) for w in words)
    return len(words), sentences, syllables


def _fk_from_counts(words: int, sentences: int, syllables: int) -> float | None:
    if words == 0 or sentences == 0:
        return None
    grade = 0.39 * (words / sentences) + 11.8 * (syllables / words) - 15.59
    return round(grade, 1)


def fk_grade(text: str) -> float | None:
    """Flesch-Kincaid grade level of a text, or None if it has no words."""
    return _fk_from_counts(*_fk_counts(text))


def _is_prose_block(b: Block) -> bool:
    if b.kind in ("paragraph", "quote"):
        return True
    if b.kind == "list_item":
        return len(b.text) > short_label_threshold_chars()
    return False


def document_grade(blocks: list[Block]) -> float | None:
    """Grade over prose blocks only: paragraphs, quotes, and list items long
    enough to be sentences. Headings, code, tables and short labels are
    excluded because they would drag the number around without saying
    anything about how the prose reads."""
    W = S = Sy = 0
    for b in blocks:
        if not _is_prose_block(b):
            continue
        w, s, sy = _fk_counts(b.text)
        W += w
        S += s
        Sy += sy
    return _fk_from_counts(W, S, Sy)


def find_dense_paragraphs(blocks: list[Block], hits: list[Hit]) -> int:
    """Flag paragraphs whose own grade is above PARA_GRADE_FLAG."""
    count = 0
    for b in blocks:
        if b.kind not in ("paragraph", "quote"):
            continue
        w, s, sy = _fk_counts(b.text)
        if w < PARA_GRADE_MIN_WORDS:
            continue
        g = _fk_from_counts(w, s, sy)
        if g is not None and g > PARA_GRADE_FLAG:
            count += 1
            hits.append(Hit(b.line_start, "reading grade (paragraph)",
                            f"grade {g:.0f} over {w} words; split sentences or swap long words"))
    return count


# ---------- detectors ----------

def find_phrases(blocks: list[Block], phrases: list[str], label: str,
                 hits: list[Hit], skip_kinds=("code",)) -> None:
    """Find any of `phrases` as case-insensitive substrings. Reports the
    first matching line within each block."""
    lowered = [(p.lower(), p) for p in phrases]
    for b in blocks:
        if b.kind in skip_kinds:
            continue
        for offset, raw in enumerate(b.raw_lines):
            low = raw.lower()
            for needle, original in lowered:
                pos = low.find(needle)
                if pos >= 0:
                    snippet = excerpt(raw, pos, len(needle))
                    hits.append(Hit(b.line_start + offset, label, snippet))


def find_regex(blocks: list[Block], pattern: re.Pattern, label: str,
               hits: list[Hit], skip_kinds=("code",)) -> None:
    for b in blocks:
        if b.kind in skip_kinds:
            continue
        for offset, raw in enumerate(b.raw_lines):
            for m in pattern.finditer(raw):
                snippet = excerpt(raw, m.start(), m.end() - m.start())
                hits.append(Hit(b.line_start + offset, label, snippet))


def excerpt(line: str, pos: int, length: int, ctx: int = 30) -> str:
    start = max(0, pos - ctx)
    end = min(len(line), pos + length + ctx)
    s = line[start:end].strip()
    if start > 0:
        s = "…" + s
    if end < len(line):
        s = s + "…"
    return re.sub(r"\s+", " ", s)


def short_label_threshold_chars() -> int:
    return 80


def find_emdash_in_labels(blocks: list[Block], hits: list[Hit]) -> int:
    """Em-dashes inside short labels (headings, short list items). These
    don't fit the per-1000-words budget — a TOC with an em-dash per entry
    blows the spirit of the rule while staying under the count."""
    count = 0
    for b in blocks:
        if b.kind not in ("heading", "list_item"):
            continue
        text = b.text
        if len(text) > short_label_threshold_chars():
            continue
        if EM_DASH in text:
            count += 1
            pos = text.find(EM_DASH)
            hits.append(Hit(b.line_start, "em-dash in heading/label",
                            excerpt(text, pos, 1)))
    return count


def find_punch_then_explain(blocks: list[Block], hits: list[Hit]) -> int:
    """Paragraphs whose first sentence is ≤6 words (and often bolded) and
    second sentence is ≥15 words. Catches the `**Short bold statement.**
    Explanatory statement…` shape that flat punch-sentence detection slid
    past in an executive-summary case."""
    count = 0
    for b in blocks:
        if b.kind != "paragraph":
            continue
        sents = split_sentences(b.text)
        if len(sents) < 2:
            continue
        s1, s2 = sents[0], sents[1]
        # strip markdown emphasis when counting words but keep for snippet
        s1_clean = re.sub(r"[*_]+", "", s1)
        if 1 <= word_count(s1_clean) <= 6 and word_count(s2) >= 15:
            bolded_marker = " (bolded)" if s1.startswith("**") or "**" in s1[:30] else ""
            snippet = (s1 + " " + (s2[:50] + "…" if len(s2) > 50 else s2)).strip()
            hits.append(Hit(b.line_start, f"punch-then-explain{bolded_marker}",
                            re.sub(r"\s+", " ", snippet)))
            count += 1
    return count


def find_trailing_participle(blocks: list[Block], hits: list[Hit]) -> int:
    """Sentence-final participial adjuncts (`..., enabling X.`). Flagged as a
    judgement call, not a hard budget: the signal is over-use, and the
    occasional trailing participle is fine. We require the participle to sit in
    the back half of the sentence (the wrap-up position) and to follow a real
    main clause, which keeps mid-sentence and sentence-initial participles out."""
    count = 0
    for b in blocks:
        if b.kind in ("code", "heading"):
            continue
        for sent in split_sentences(b.text):
            m = TRAILING_PARTICIPLE_RE.search(sent)
            if not m:
                continue
            if m.group(1).lower() in PARTICIPLE_NOUN_STOP:
                continue
            if m.start() < 0.4 * len(sent):
                continue
            if word_count(sent[:m.start()]) < 3:
                continue
            snippet = excerpt(sent, m.start(), min(len(sent) - m.start(), 60))
            hits.append(Hit(b.line_start, "trailing participle clause", snippet))
            count += 1
    return count


def _token_count(s: str) -> int:
    """Whitespace-separated tokens that contain a letter or digit, so that
    `$7.9` and `2029–30` are one word each and stray markdown marks are none."""
    return sum(1 for t in s.split() if re.search(r"\w", t))


def _inside_quotation(text: str, pos: int) -> bool:
    """True if `pos` sits inside an open double quotation in `text`."""
    before = text[:pos]
    if before.count('"') % 2 == 1:
        return True
    return before.rfind("“") > before.rfind("”")


def find_conjunctive_commas(blocks: list[Block], hits: list[Hit]) -> int:
    """`<clause>, and|but|so|or|yet <short tag clause>`. A judgement call: the
    fix is to split into two sentences, drop the comma and fold the clause in,
    or restructure.

    A comma before a conjunction is flagged only when all of these hold:
      - the tag clause after the conjunction is at most CONJ_TAG_MAX_WORDS
        words, or the clause before the comma is at most CONJ_FIRST_MAX_WORDS
        (two long clauses joined by a comma are ordinary prose);
      - there is no earlier comma in the same clause, which is how a list of
        three or more looks ("red, green, and blue"). Commas inside numbers
        and inside closed brackets don't count as earlier commas, and nor
        does the comma after a short opening phrase ("In June, ..."; see
        _after_intro_phrase);
      - the comma is not inside a quotation, which the writer can't reword.
    Code, tables and blockquotes are skipped; headings and list items are included, since
    titles carry the tic too. The list rule costs some recall: a sentence
    with a parenthetical or any other earlier comma is passed over, so the
    close-read pass still has to look for those."""
    count = 0
    for b in blocks:
        if b.kind in ("code", "table", "quote"):
            continue
        text = b.text
        # sentence start offsets within the block
        starts = [0] + [m.end() for m in SENTENCE_SPLIT_RE.finditer(text)]
        for m in CONJ_COMMA_RE.finditer(text):
            comma = m.start()
            if _inside_quotation(text, comma):
                continue
            sent_start = max(s for s in starts if s <= comma)
            later = [s for s in starts if s > comma]
            sent_end = later[0] if later else len(text)

            # clause before the comma: back to the sentence start or the last
            # stronger break, ignoring closed brackets and number commas
            head = _BALANCED_PARENS_RE.sub(" ", text[sent_start:comma])
            head = _NUMBER_COMMA_RE.sub("", head)
            head = _LEADING_MARKER_RE.sub("", head)
            breaks = list(_STRONG_BREAK_RE.finditer(head))
            if breaks:
                head = head[breaks[-1].end():]

            # tag clause: on to the sentence end or the next stronger break
            tail = text[m.end():sent_end]
            brk = _STRONG_BREAK_RE.search(tail)
            if brk:
                tail = tail[:brk.start()]

            if "," in head:
                clause = _after_intro_phrase(head, tail)
                if clause is None:
                    continue  # a list of three or more
                head = clause
            first_words = _token_count(head)
            if first_words == 0:
                continue
            tag_words = _token_count(tail)
            if tag_words == 0:
                continue
            if tag_words > CONJ_TAG_MAX_WORDS and first_words > CONJ_FIRST_MAX_WORDS:
                continue

            line = b.line_start + text.count("\n", 0, comma)
            hits.append(Hit(line, f"conjunctive comma (, {m.group(1)} + short clause)",
                            excerpt(text, comma, m.end() - comma, ctx=45)))
            count += 1
    return count


def find_inline_list_headers(blocks: list[Block], hits: list[Hit]) -> int:
    """Paragraphs that open with `**Bold term:** ...` — bold-as-paragraph-scaffold."""
    count = 0
    for b in blocks:
        if b.kind != "paragraph":
            continue
        first_line = b.raw_lines[0] if b.raw_lines else ""
        if INLINE_HEADER_RE.match(first_line):
            hits.append(Hit(b.line_start, "inline list-header (**Term:** ...)",
                            excerpt(first_line, 0, min(len(first_line), 60))))
            count += 1
    return count


TABLE_ROW_RE = re.compile(r"^\s*\|.*\|\s*$")

def count_bold_density(blocks: list[Block], hits: list[Hit]) -> int:
    """Flag paragraphs with >3 bolded spans. Markdown table rows don't count —
    bold cells are a normal table convention, not voice scaffolding."""
    count = 0
    for b in blocks:
        if b.kind != "paragraph":
            continue
        non_table_lines = [ln for ln in b.raw_lines if not TABLE_ROW_RE.match(ln)]
        if not non_table_lines:
            continue
        n = len(BOLD_RE.findall("\n".join(non_table_lines)))
        if n > 3:
            hits.append(Hit(b.line_start, f"high bold density ({n} spans)",
                            excerpt("\n".join(non_table_lines), 0,
                                    min(len("\n".join(non_table_lines)), 80))))
            count += 1
    return count


# ---------- report ----------

def render_report(file_path: Path, blocks: list[Block], hits: list[Hit],
                  global_counts: dict[str, int], emdash_count: int,
                  emdash_in_labels: int, word_count_total: int,
                  grade: float | None = None,
                  grade_target: int = DEFAULT_GRADE_TARGET) -> str:
    out: list[str] = []
    out.append(f"# voice-check: {file_path.name}")
    out.append("")

    # --- budgets ---
    out.append(f"## Budgets (whole document, {word_count_total} words)")
    out.append("")
    grade_str = f"{grade:.1f}" if grade is not None else "n/a"
    flag = " **OVER**" if grade is not None and grade > grade_target else ""
    out.append(f"- Reading grade (Flesch-Kincaid, prose only): **{grade_str} / {grade_target}**{flag}")
    out.append(f"- Paragraphs over grade {PARA_GRADE_FLAG}: **{global_counts.get('dense_paras', 0)}** (located below)")
    emdash_budget = max(1, word_count_total // EMDASH_PER_WORDS)
    flag = " **OVER**" if emdash_count > emdash_budget else ""
    out.append(f"- Em-dashes in prose: **{emdash_count} / {emdash_budget}**{flag}")
    out.append(f"- Em-dashes in headings/short labels: **{emdash_in_labels}** (target: 0)")
    rate = (global_counts["ai_vocab"] / max(1, word_count_total)) * 1000
    out.append(f"- AI-vocab hits: **{global_counts['ai_vocab']}** ({rate:.1f} per 1000 words)")
    out.append(f"- Throat-clearing phrases: **{global_counts['throat']}** (target: 0)")
    out.append(f"- Sycophantic openers/closers: **{global_counts['sycophantic']}** (target: 0)")
    out.append(f"- Conversational formulas (offer-to-continue): **{global_counts['conversational']}** (target: 0)")
    out.append(f"- Cute framing devices: **{global_counts['cute']}** (target: 0)")
    out.append(f"- Sentence-initial connectives: **{global_counts['connective']}** (target: 0)")
    out.append(f"- Meta-count parentheticals: **{global_counts['meta_count']}** (target: 0)")
    out.append(f"- Antithesis candidates: **{global_counts['antithesis']}** (judgement)")
    out.append(f"- Conjunctive commas: **{global_counts.get('conjunctive_comma', 0)}** "
               "(judgement; split the sentence, drop the comma, or restructure)")
    out.append(f"- Trailing participle clauses: **{global_counts['trailing_participle']}** (judgement)")
    out.append(f"- Punch-then-explain paragraphs: **{global_counts['punch_explain']}** (judgement)")
    out.append(f"- Inline list-headers: **{global_counts['inline_header']}** (judgement)")
    out.append(f"- Paragraphs with >3 bold spans: **{global_counts['bold_density']}** (judgement)")
    out.append("")

    # --- located hits ---
    out.append("## Located hits")
    out.append("")
    if not hits:
        out.append("_(none)_")
    else:
        hits_sorted = sorted(hits, key=lambda h: (h.line, h.pattern))
        for h in hits_sorted:
            out.append(f"- L{h.line:<4}  `{h.pattern}`  — {h.snippet}")
    out.append("")

    # --- paragraphs to close-read ---
    out.append("## Paragraphs to close-read")
    out.append("")
    out.append("The scanner does not judge rhythm, content inflation, or true antithesis. "
               "Read these paragraphs against §2, §6, §8, §10 of voice.md:")
    out.append("")
    flagged_para_lines = {h.line for h in hits}
    paragraphs = [b for b in blocks if b.kind == "paragraph"]
    flagged_paras = [b for b in paragraphs
                     if any(b.line_start <= ln <= b.line_start + len(b.raw_lines)
                            for ln in flagged_para_lines)]
    # Add a couple of sampled paragraphs to catch tics in unflagged text
    sample_paras: list[Block] = []
    if paragraphs:
        n_sample = min(3, len(paragraphs))
        step = max(1, len(paragraphs) // (n_sample + 1))
        for i in range(1, n_sample + 1):
            idx = min(len(paragraphs) - 1, i * step)
            p = paragraphs[idx]
            if p not in flagged_paras:
                sample_paras.append(p)

    if not flagged_paras and not sample_paras:
        out.append("_(no paragraphs)_")
    else:
        for p in flagged_paras:
            out.append(f"- L{p.line_start}–L{p.line_start + len(p.raw_lines) - 1} (flagged)")
        for p in sample_paras:
            out.append(f"- L{p.line_start}–L{p.line_start + len(p.raw_lines) - 1} (sampled)")
    out.append("")
    return "\n".join(out)


# ---------- main ----------

def analyse(text: str, html: bool = False) -> dict:
    """Run every detector over the text and return the raw results."""
    blocks = parse_html_blocks(text) if html else parse_blocks(text)

    hits: list[Hit] = []

    # phrase/regex sweeps
    find_phrases(blocks, SALES_VERBS, "AI vocab (sales verb)", hits)
    find_phrases(blocks, WEIGHTY_ADJ, "AI vocab (weighty adj)", hits)
    find_phrases(blocks, HOLLOW_NOUNS, "AI vocab (hollow noun)", hits)
    find_phrases(blocks, HOLLOW_NOUNS_HEURISTIC, "AI vocab (landscape — check metaphor)", hits)
    find_phrases(blocks, COPULA_AVOIDANCE, "AI vocab (copula avoidance)", hits)
    find_phrases(blocks, THROAT_CLEARING, "throat-clearing", hits)
    find_phrases(blocks, SYCOPHANTIC, "sycophantic", hits)
    find_phrases(blocks, CONVERSATIONAL_FORMULAS, "conversational formula", hits)
    find_phrases(blocks, CUTE_FRAMING, "cute framing", hits)

    find_regex(blocks, TIME_PROMISE_RE, "cute framing (time promise)", hits)
    find_regex(blocks, META_COUNT_PAREN_RE, "meta-count parenthetical", hits)
    find_regex(blocks, SENTENCE_INITIAL_CONNECTIVES_RE, "sentence-initial connective", hits)

    for pat, label in ANTITHESIS_RE:
        find_regex(blocks, pat, label, hits)
    find_regex(blocks, NOT_X_DOT_Y_RE, "antithesis (Not X. Y.)", hits)

    # structural detectors
    emdash_in_labels = find_emdash_in_labels(blocks, hits)
    punch_explain = find_punch_then_explain(blocks, hits)
    trailing_participle = find_trailing_participle(blocks, hits)
    conjunctive_comma = find_conjunctive_commas(blocks, hits)
    inline_headers = find_inline_list_headers(blocks, hits)
    bold_density = count_bold_density(blocks, hits)
    dense_paras = find_dense_paragraphs(blocks, hits)

    # em-dash global count (prose only, exclude code blocks)
    prose_text = "\n".join(b.text for b in blocks if b.kind != "code")
    emdash_total = prose_text.count(EM_DASH)
    emdash_in_prose = emdash_total - emdash_in_labels

    # locate all prose em-dashes (so writer can pick one)
    for b in blocks:
        if b.kind == "code" or b.kind == "heading":
            continue
        if b.kind == "list_item" and len(b.text) <= short_label_threshold_chars():
            continue  # already counted as label-emdash
        for offset, raw in enumerate(b.raw_lines):
            pos = 0
            while True:
                pos = raw.find(EM_DASH, pos)
                if pos < 0:
                    break
                hits.append(Hit(b.line_start + offset, "em-dash (prose)",
                                excerpt(raw, pos, 1)))
                pos += 1

    # tally global counts by category
    def count_by(prefix: str) -> int:
        return sum(1 for h in hits if h.pattern.startswith(prefix))

    global_counts = {
        "ai_vocab": count_by("AI vocab"),
        "throat": count_by("throat-clearing"),
        "sycophantic": count_by("sycophantic"),
        "conversational": count_by("conversational formula"),
        "cute": count_by("cute framing"),
        "connective": count_by("sentence-initial connective"),
        "meta_count": count_by("meta-count"),
        "antithesis": count_by("antithesis"),
        "punch_explain": punch_explain,
        "trailing_participle": trailing_participle,
        "conjunctive_comma": conjunctive_comma,
        "inline_header": inline_headers,
        "bold_density": bold_density,
        "dense_paras": dense_paras,
    }

    return {"blocks": blocks, "hits": hits, "counts": global_counts,
            "emdash_prose": emdash_in_prose, "emdash_labels": emdash_in_labels,
            "words": prose_word_count(blocks), "grade": document_grade(blocks)}


def _render(path_like: Path, a: dict, grade_target: int) -> str:
    return render_report(path_like, a["blocks"], a["hits"], a["counts"],
                         a["emdash_prose"], a["emdash_labels"], a["words"],
                         grade=a["grade"], grade_target=grade_target)


def _is_html_name(name: str) -> bool:
    return str(name).lower().endswith((".html", ".htm"))


def scan(file_path: Path, grade_target: int = DEFAULT_GRADE_TARGET) -> str:
    """The markdown report for a file, as the command line prints it."""
    file_path = Path(file_path)
    text = file_path.read_text(encoding="utf-8")
    return _render(file_path, analyse(text, _is_html_name(file_path.name)), grade_target)


def scan_text(text: str, name: str = "text.md", grade_target: int = DEFAULT_GRADE_TARGET,
              html: bool | None = None) -> str:
    """The same report for text that isn't in a file (an email body, text sent to a Doc)."""
    if html is None:
        html = _is_html_name(name)
    return _render(Path(name), analyse(text, html), grade_target)


# Budgets with a hard target. Judgement flags (antithesis, conjunctive commas, ...)
# are counted separately: they are candidates, not errors.
_TARGET_ZERO = [("ai_vocab", "ai_vocab"), ("throat", "throat-clearing"),
                ("sycophantic", "sycophantic"), ("conversational", "offer-to-continue"),
                ("cute", "cute framing"), ("connective", "sentence-initial connectives"),
                ("meta_count", "meta-count parentheticals")]
_JUDGEMENT = ("antithesis", "conjunctive_comma", "trailing_participle", "punch_explain",
              "inline_header", "bold_density", "dense_paras")


def summary(text: str, html: bool = False, grade_target: int = DEFAULT_GRADE_TARGET) -> dict:
    """A short verdict for hooks: prose words, reading grade, and which budgets are over."""
    a = analyse(text, html)
    c, words = a["counts"], a["words"]
    over = []
    if a["grade"] is not None and a["grade"] > grade_target:
        over.append("grade")
    if a["emdash_prose"] > max(1, words // EMDASH_PER_WORDS) or a["emdash_labels"]:
        over.append("em-dashes")
    over += [label for key, label in _TARGET_ZERO if c.get(key)]
    return {"words": words, "grade": a["grade"], "grade_target": grade_target, "over": over,
            "judgement": sum(c.get(k, 0) for k in _JUDGEMENT),
            "counts": {label: c.get(key, 0) for key, label in _TARGET_ZERO}}


USAGE = "usage: scan.py <file> [--grade-target N]   (default target: grade 10)"


def main() -> int:
    args = sys.argv[1:]
    grade_target = DEFAULT_GRADE_TARGET
    if "--grade-target" in args:
        i = args.index("--grade-target")
        try:
            grade_target = int(args[i + 1])
        except (IndexError, ValueError):
            print(USAGE, file=sys.stderr)
            return 2
        del args[i:i + 2]
    if len(args) != 1:
        print(USAGE, file=sys.stderr)
        return 2
    path = Path(args[0]).expanduser()
    if not path.exists():
        print(f"not found: {path}", file=sys.stderr)
        return 1
    print(scan(path, grade_target=grade_target))
    return 0


if __name__ == "__main__":
    sys.exit(main())
