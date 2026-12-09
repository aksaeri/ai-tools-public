"""Meeting titles without a model: tidying a model's answer, and the fallbacks.
The model call itself (OpenRouter) is in titlemodel.py."""
import re
from datetime import datetime


def clean_title(raw: str) -> str | None:
    t = (raw or "").strip().splitlines()[0] if (raw or "").strip() else ""
    t = re.sub(r"^(title\s*:\s*)", "", t, flags=re.I).strip().strip('"\'“”‘’*#').strip()
    # belt and braces for the prompt: drop "Speaker N" with the "and"/comma joining it
    t = re.sub(r"(?:,\s*|\s+and\s+)Speaker \d+\b|\bSpeaker \d+(?:\s+and\s+|,\s*)", "", t)
    t = re.sub(r"\bSpeaker \d+\b\s*", "", t).strip()
    if not t:
        return None
    return " ".join(t.split()[:10])


def confidential_title(started_at: datetime) -> str:
    """Local mode's title until one is typed on the review page: no title model is called."""
    return f"Confidential call, {started_at.day} {started_at:%b %H:%M}"


def fallback_title(started_at: datetime) -> str:
    return f"Call {started_at:%Y-%m-%d %H:%M}"


def sample_transcript(lines: list[str], limit_chars: int = 40000) -> str:
    """The whole transcript if it fits, else every n-th line, so the sample runs from start to end."""
    step = 1
    while True:
        picked = lines[::step]
        if sum(len(x) + 1 for x in picked) <= limit_chars or len(picked) <= 1:
            return "\n".join(picked)
        step += 1
