"""Readable transcript text: drop fillers (um, uh, er, ah, hmm) and collapse stutters
("I— I— I think", "we can— we can"). Rules only, so no word anyone said is ever
reworded or invented; restarts that change the words are kept. The verbatim
transcript stays on the server (transcript.json, soniox/)."""
import re

# a turn line as the transcribe skill writes it: **Name** _[m:ss]_: text
_TURN = re.compile(r"^(\*\*[^*\n]+\*\* _\[[\d:]+\]_: )(.*)$", re.M)

# bare fillers; "mm-hmm" and "uh-huh" are answers, and the hyphen keeps them
_FILLER = re.compile(r"(?i)(?<![\w'\-])(?:u+m+|u+h+|e+r+m*|a+h+|h+m+|m{2,})([,.?!]*)(?![\w'\-])")
_STUTTER = re.compile(r"(?i)\b((?:[\w']+ ){0,2}[\w']+)—\s+\1\b")


def smooth(text: str) -> str:
    t = _FILLER.sub(lambda m: m.group(1).replace(",", ""), text)
    while True:
        new = _STUTTER.sub(r"\1", t)
        if new == t:
            break
        t = new
    t = re.sub(r"\s+([,.?!])", r"\1", t)           # "word ," -> "word,"
    t = re.sub(r",([.?!])", r"\1", t)              # "sense,." -> "sense."
    t = re.sub(r"([?!])[,.]+", r"\1", t)           # "right?." -> "right?"
    t = re.sub(r"(?<!\.)\.[,]*\.(?!\.)|\.,", ".", t)   # "Yeah.." / "Yeah.," -> "Yeah."; "..." stays
    t = re.sub(r",\s*,", ",", t)
    t = re.sub(r"^[\s,.?!]+", "", t)
    t = re.sub(r"\s{2,}", " ", t).strip()
    first = re.search(r"[A-Za-z]", text)
    if first and first.group().isupper():          # "Um, and it…" began a sentence; "and it…" didn't
        t = re.sub(r"^([a-z])", lambda m: m.group(1).upper(), t)
    t = re.sub(r"([.?!] )([a-z])", lambda m: m.group(1) + m.group(2).upper(), t)
    return t


def smooth_markdown(md: str) -> str:
    """Smooth the text of each turn in a transcribe-skill transcript; headings,
    frontmatter, names and timestamps are left alone."""
    return _TURN.sub(lambda m: m.group(1) + smooth(m.group(2)), md)
