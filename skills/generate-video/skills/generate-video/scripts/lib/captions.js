// Caption cues from a narration timeline: each line split at its word times
// into cues of at most two lines of 42 characters, with spoken forms turned
// back into reading form ("A I" -> "AI", "twenty twenty-seven" -> "2027",
// "four hundred and thirty-five" -> "435"). Writes WebVTT and SubRip.

const MAX_CHARS = 42; // one caption line
const MAX_CUE_CHARS = 84; // two lines
const MIN_GAP = 0.05; // seconds between one cue's end and the next one's start
const ORPHAN = 14; // a cue shorter than this joins the one before it

const hasWord = (t) => /[\p{L}\p{N}]/u.test(t);

// Display tokens with their start times (seconds from the start of the video).
// Tokens keep their punctuation; a token with no letters or digits (a dash)
// rides on the word before it, as the word times do.
export function tokensFor(line, text = line.text) {
  const raw = String(text).replace(/<[^>]+>/g, " ").split(/\s+/).filter(Boolean);
  const toks = [];
  for (const t of raw) {
    if (!hasWord(t) && toks.length) toks[toks.length - 1] += " " + t;
    else if (!hasWord(t)) toks.push(t);
    else if (toks.length && !hasWord(toks[toks.length - 1])) toks[toks.length - 1] += " " + t;
    else toks.push(t);
  }
  const words = line.words || [];
  const start = line.start || 0;
  if (words.length && toks.length === words.length) return toks.map((tok, i) => [tok, start + words[i].t]);
  if (words.length && text === line.text) return words.map((w) => [w.w, start + w.t]);
  if (words.length) {
    // Written captions differ from the spoken words: spread them over the word times in proportion.
    return toks.map((tok, i) => [tok, start + words[Math.min(words.length - 1, Math.floor((i * words.length) / toks.length))].t]);
  }
  const n = toks.length || 1;
  return toks.map((tok, i) => [tok, start + (i * (line.duration || 0)) / n]);
}

// One or two lines, split where the two halves are closest in length.
export function wrap(tokens) {
  const text = tokens.join(" ");
  if (text.length <= MAX_CHARS) return text;
  let best = 1, bestDiff = Infinity;
  for (let i = 1; i < tokens.length; i++) {
    const d = Math.abs(tokens.slice(0, i).join(" ").length - tokens.slice(i).join(" ").length);
    if (d < bestDiff) { best = i; bestDiff = d; }
  }
  return tokens.slice(0, best).join(" ") + "\n" + tokens.slice(best).join(" ");
}

// -> [[start, end, text]] for one narration line.
export function cuesFor(line) {
  const explicit = typeof line.caption === "string" && line.caption.trim();
  const toks = tokensFor(line, explicit ? line.caption : line.text);
  const cues = [];
  let chunk = [], start = null;
  const len = (c) => c.join(" ").length;
  toks.forEach(([tok, t], i) => {
    if (chunk.length && len([...chunk, tok]) > MAX_CUE_CHARS) {
      cues.push([start, t, chunk]);
      chunk = []; start = null;
    }
    if (start === null) start = t;
    chunk.push(tok);
    // Break after a sentence or clause once the cue is reasonably long.
    if (/[.?!;:]$/.test(tok) && len(chunk) > 30 && i + 1 < toks.length) {
      cues.push([start, toks[i + 1][1], chunk]);
      chunk = []; start = null;
    }
  });
  if (chunk.length) cues.push([start, line.end, chunk]);
  // Fold a short orphan (a single trailing word) into the cue before it. The
  // cue may run a few characters over two lines' worth, which reads better
  // than a word flashing up on its own.
  const merged = [];
  for (const c of cues) {
    const prev = merged[merged.length - 1];
    if (prev && len(c[2]) < ORPHAN) {
      prev[1] = c[1];
      prev[2] = [...prev[2], ...c[2]];
    } else merged.push(c);
  }
  return merged.map(([s, e, c]) => {
    const shown = explicit ? c.join(" ") : displayForm(c.join(" "));
    return [s, Math.max(e - MIN_GAP, s + 0.5), wrap(shown.split(/\s+/).filter(Boolean))];
  });
}

const SMALL = {
  zero: 0, one: 1, two: 2, three: 3, four: 4, five: 5, six: 6, seven: 7, eight: 8, nine: 9, ten: 10,
  eleven: 11, twelve: 12, thirteen: 13, fourteen: 14, fifteen: 15, sixteen: 16, seventeen: 17, eighteen: 18,
  nineteen: 19, twenty: 20, thirty: 30, forty: 40, fifty: 50, sixty: 60, seventy: 70, eighty: 80, ninety: 90,
};
const SCALES = { hundred: 100, thousand: 1000 };
const TENS = ["twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"];

// "eighty-one" -> 81; "fifteen" -> 15; anything else -> null. For the part of a year after the century.
function twoDigits(w) {
  const parts = w.toLowerCase().split("-");
  if (parts.length === 1 && SMALL[parts[0]] >= 10) return SMALL[parts[0]];
  if (parts.length === 2 && TENS.includes(parts[0]) && SMALL[parts[1]] >= 1 && SMALL[parts[1]] <= 9) return SMALL[parts[0]] + SMALL[parts[1]];
  return null;
}

// Value of a run of number words: ["three","hundred","and","eighty-one"] -> 381.
function numValue(words) {
  let total = 0, current = 0;
  for (const w of words) {
    if (w === "and") continue;
    if (w === "a") { current = 1; continue; }
    const parts = w.split("-");
    if (parts.every((x) => x in SMALL)) current += parts.reduce((s, x) => s + SMALL[x], 0);
    else if (w === "hundred") current = (current || 1) * 100;
    else if (w === "thousand") { total += (current || 1) * 1000; current = 0; }
  }
  return total + current;
}

// Runs of spoken number words become digits ("four hundred and thirty-five" -> "435",
// "three point five" -> "3.5"). "million" and "billion" stay words; a lone "one" or "a" is left alone.
export function spokenNumbersToDigits(text) {
  const tokens = text.split(/(\s+)/);
  const out = [];
  const core = (tok) => {
    const m = /^([A-Za-z-]+)([^A-Za-z-]*)$/.exec(tok ?? "");
    return m ? [m[1].toLowerCase(), m[2]] : [null, ""];
  };
  const isNum = (w) => w !== null && (w.split("-").every((x) => x in SMALL) || w in SCALES);
  const isSpace = (t) => t !== undefined && t.length > 0 && /^\s+$/.test(t);
  let i = 0;
  while (i < tokens.length) {
    const [w] = core(tokens[i]);
    const startsWithA = w === "a" && i + 2 < tokens.length && core(tokens[i + 2])[0] in SCALES;
    if (!(isNum(w) || startsWithA)) { out.push(tokens[i]); i++; continue; }
    const run = [];
    let j = i, lastTrail = "";
    while (j < tokens.length) {
      const [wj, tj] = core(tokens[j]);
      const ok = isNum(wj) || (wj === "and" && run.length && j + 2 < tokens.length && isNum(core(tokens[j + 2])[0])) || (wj === "a" && !run.length);
      if (!ok) break;
      run.push(wj); lastTrail = tj; j++;
      if (tj) break; // punctuation ends the run
      if (j < tokens.length && isSpace(tokens[j])) j++;
    }
    const meaningful = run.filter((x) => x !== "and");
    if (!meaningful.length || (meaningful.length === 1 && (meaningful[0] === "one" || meaningful[0] === "a"))) {
      out.push(tokens[i]); i++; continue;
    }
    const value = numValue(run);
    const rest = j < tokens.length ? tokens.slice(j, j + 4).join("") : "";
    const dm = lastTrail ? null : /^(\s*)point\s+([a-z]+)/.exec(rest);
    if (dm && SMALL[dm[2]] !== undefined && SMALL[dm[2]] < 10) {
      const [fw, ft] = core(j + 2 < tokens.length ? tokens[j + 2] : "");
      out.push(`${value}.${SMALL[fw]}${ft}`);
      i = j + 3;
      continue;
    }
    out.push((value >= 10000 ? value.toLocaleString("en-US") : String(value)) + lastTrail);
    if (j < tokens.length && !lastTrail && j > i && isSpace(tokens[j - 1])) out.push(tokens[j - 1]);
    i = j;
  }
  return out.join("");
}

// Narration spellings back into reading form.
export function displayForm(text) {
  // Letter-spaced acronyms: "A I", "A C T U", "Open A I".
  let t = text.replace(/\b((?:[A-Z] ){1,5}[A-Z])\b/g, (m) => m.replace(/ /g, ""));
  t = t.replace(/\bOpen AI\b/g, "OpenAI");
  // Years: "twenty twenty-seven" -> 2027, "nineteen eighty-four" -> 1984.
  t = t.replace(/\b(twenty|nineteen) ([a-z]+(?:-[a-z]+)?)\b/gi, (m, c, rest) => {
    const n = twoDigits(rest);
    return n === null ? m : `${c.toLowerCase() === "twenty" ? 20 : 19}${String(n).padStart(2, "0")}`;
  });
  return spokenNumbersToDigits(t);
}

function stamp(sec, sep) {
  const ms = Math.max(0, Math.round(sec * 1000));
  const p = (n, w = 2) => String(n).padStart(w, "0");
  return `${p(Math.floor(ms / 3600000))}:${p(Math.floor(ms / 60000) % 60)}:${p(Math.floor(ms / 1000) % 60)}${sep}${p(ms % 1000, 3)}`;
}

// All cues of a timeline, in order: [[start, end, text]].
export function allCues(lines) {
  return lines.flatMap((l) => cuesFor(l));
}

export function toVtt(cues) {
  const out = ["WEBVTT", ""];
  cues.forEach(([s, e, text], i) => out.push(String(i + 1), `${stamp(s, ".")} --> ${stamp(e, ".")}`, text, ""));
  return out.join("\n");
}

export function toSrt(cues) {
  const out = [];
  cues.forEach(([s, e, text], i) => out.push(String(i + 1), `${stamp(s, ",")} --> ${stamp(e, ",")}`, text, ""));
  return out.join("\n");
}

// Read WebVTT back into [[start, end, text]] (for the preview's caption layer).
export function parseVtt(raw) {
  const sec = (s) => {
    const p = s.trim().replace(",", ".").split(":").map(Number);
    return p.reduce((t, x) => t * 60 + x, 0);
  };
  const cues = [];
  for (const block of raw.replace(/\r/g, "").split(/\n\n+/)) {
    const rows = block.split("\n");
    const k = rows.findIndex((r) => r.includes("-->"));
    if (k < 0) continue;
    const [a, b] = rows[k].split("-->");
    cues.push([sec(a), sec(b.trim().split(/\s+/)[0]), rows.slice(k + 1).join("\n").replace(/\n+$/, "")]);
  }
  return cues;
}
