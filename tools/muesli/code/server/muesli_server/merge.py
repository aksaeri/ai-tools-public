"""Build speaker turns from word lists; remove echoed words from the mic track."""
import re
from bisect import bisect_left
from dataclasses import dataclass, replace

import numpy as np

from .words import Word

_NON_WORD = re.compile(r"[^\w']+")


def norm(text: str) -> str:
    return _NON_WORD.sub("", text.lower())


def with_speaker(words: list[Word], speaker: str) -> list[Word]:
    return [replace(w, speaker=speaker) for w in words]


def dedup_mic(me: list[Word], call: list[Word], window_ms: int = 300) -> list[Word]:
    call_sorted = sorted(call, key=lambda w: w.start_ms)
    starts = [w.start_ms for w in call_sorted]
    keep = []
    for m in me:
        i = bisect_left(starts, m.start_ms - window_ms)
        dup = False
        while i < len(starts) and starts[i] <= m.start_ms + window_ms:
            if norm(call_sorted[i].text) == norm(m.text):
                dup = True
                break
            i += 1
        if not dup:
            keep.append(m)
    return keep


@dataclass
class Turn:
    speaker: str
    start_ms: int
    end_ms: int
    text: str


def to_turns(words: list[Word], gap_ms: int = 1500) -> list[Turn]:
    turns: list[Turn] = []
    for w in sorted(words, key=lambda w: w.start_ms):
        spk = w.speaker or "Unknown"
        if turns and turns[-1].speaker == spk and w.start_ms - turns[-1].end_ms <= gap_ms:
            turns[-1].text += " " + w.text
            turns[-1].end_ms = w.end_ms
        else:
            turns.append(Turn(spk, w.start_ms, w.end_ms, w.text))
    return turns


def merge_two_track(me: list[Word], call: list[Word]) -> list[Turn]:
    me_l = with_speaker(dedup_mic(me, call), "Me")
    call_l = [replace(w, speaker=f"Speaker {w.speaker}" if w.speaker else "Them") for w in call]
    return to_turns(me_l + call_l)


def mic_activity(mic_clean: np.ndarray, sr: int = 16000, frame_ms: int = 20,
                 thresh_dbfs: float = -45.0) -> np.ndarray:
    hop = sr * frame_ms // 1000
    n = len(mic_clean) // hop
    frames = mic_clean[: n * hop].reshape(n, hop).astype(np.float64)
    rms_db = 10 * np.log10(np.mean(frames ** 2, axis=1) + 1e-12)
    return rms_db > thresh_dbfs


def me_scores(words: list[Word], mic_active: np.ndarray, frame_ms: int = 20) -> dict[str, float]:
    """Seconds of active (echo-cancelled) mic during each speaker label's words."""
    score: dict[str, float] = {}
    for w in words:
        if w.speaker is None:
            continue
        a, b = w.start_ms // frame_ms, max(w.end_ms // frame_ms, w.start_ms // frame_ms + 1)
        score[w.speaker] = score.get(w.speaker, 0.0) + float(mic_active[a:b].sum()) * frame_ms / 1000
    return score


def pick_me_speaker(words: list[Word], mic_active: np.ndarray, frame_ms: int = 20) -> str | None:
    """The label with the most active-mic time. Total time, not a per-word mean,
    so a stray label with a few loud words can't outrank the person recording."""
    score = me_scores(words, mic_active, frame_ms)
    return max(score, key=score.get) if score else None


def _ts(ms: int) -> str:
    s = ms // 1000
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m}:{sec:02d}"


def render_md(turns: list[Turn]) -> str:
    return "\n".join(f"**{t.speaker}** _[{_ts(t.start_ms)}]_: {t.text}\n" for t in turns)


def turns_by_speaker(words: list[Word], gap_ms: int = 1500) -> list[Turn]:
    """Group each speaker's words separately, then order turns by start, so one
    person's turn isn't chopped into single words when someone talks over them."""
    open_turn: dict[str, Turn] = {}
    turns: list[Turn] = []
    for w in sorted(words, key=lambda w: w.start_ms):
        spk = w.speaker or "Unknown"
        cur = open_turn.get(spk)
        if cur is not None and w.start_ms - cur.end_ms <= gap_ms:
            cur.text += " " + w.text
            cur.end_ms = w.end_ms
        else:
            cur = Turn(spk, w.start_ms, w.end_ms, w.text)
            open_turn[spk] = cur
            turns.append(cur)
    return sorted(turns, key=lambda t: t.start_ms)
