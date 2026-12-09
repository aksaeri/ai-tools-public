"""Words with times and speakers: the shape every transcriber's output is turned into."""
from dataclasses import dataclass


@dataclass
class Word:
    text: str
    start_ms: int
    end_ms: int
    speaker: str | None


def tokens_to_words(tokens: list[dict]) -> list[Word]:
    """Join sub-word tokens ({text, start_ms, end_ms, speaker?}, Soniox's shape) into words.

    A token starting with whitespace begins a new word; any other token
    (sub-word continuation or punctuation) extends the current one.
    """
    words: list[Word] = []
    for t in tokens:
        text = t.get("text", "")
        if not text:
            continue
        if words and not text[:1].isspace():
            words[-1].text += text
            words[-1].end_ms = t["end_ms"]
        else:
            words.append(Word(text.strip(), t["start_ms"], t["end_ms"], t.get("speaker")))
    return [w for w in words if w.text]
