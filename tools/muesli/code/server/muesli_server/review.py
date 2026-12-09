"""The per-speaker checking page: plain HTML, a little CSS, no JavaScript framework."""
import io
from datetime import datetime
from html import escape
from pathlib import Path

import soundfile as sf

SR = 16000

CSS = """
.danger{margin-left:auto;color:var(--accent)}
:root{--bg:#fafafa;--fg:#1b1b1f;--muted:#5f6368;--line:#dadce0;--accent:#c5221f}
@media (prefers-color-scheme:dark){:root{--bg:#1b1b1f;--fg:#e8eaed;--muted:#9aa0a6;--line:#3c4043;--accent:#f28b82}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);
font:16px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:44rem;margin:0 auto;padding:16px}
h1{font-size:1.1rem;font-weight:600;margin:0 0 12px}
input[type=text]{width:100%;font:inherit;padding:8px 10px;border:1px solid var(--line);border-radius:6px;
background:transparent;color:inherit}
.title{font-size:1.15rem;font-weight:600}
section{border-top:1px solid var(--line);padding:16px 0}
.meta{color:var(--muted);font-size:.875rem}
.sample{margin:6px 0;color:var(--fg)}
audio{width:100%;height:36px;margin:8px 0}
details{margin-top:8px}summary{cursor:pointer;color:var(--muted);font-size:.875rem}
.turn{display:grid;grid-template-columns:1fr;gap:4px;margin:10px 0}
.note{color:var(--accent);margin:8px 0}
.actions{display:flex;flex-wrap:wrap;gap:12px;align-items:center;border-top:1px solid var(--line);padding-top:16px}
button{font:inherit;padding:10px 22px;border-radius:6px;border:1px solid var(--line);background:transparent;color:inherit}
button.primary{background:var(--fg);color:var(--bg);border-color:var(--fg)}
"""


def speakers(transcript: dict) -> list[dict]:
    labels = transcript.get("labels") or {}
    total = sum(v["words"] for v in labels.values()) or 1
    order = sorted(labels, key=lambda lb: (lb != "me", -labels[lb]["words"]))
    out = []
    for lb in order:
        turns = sorted((t for t in transcript["turns"] if t["label"] == lb),
                       key=lambda t: len(t["text"]), reverse=True)
        out.append({"label": lb, "words": labels[lb]["words"], "share": labels[lb]["words"] / total,
                    "samples": [t["text"][:200] for t in turns[:3]],
                    "clip_start_ms": turns[0]["start_ms"] if turns else 0})
    return out


def apply_form(review: dict, form: dict, labels: list[str]) -> dict:
    names = dict(review.get("names") or {})
    for lb in labels:
        v = (form.get(f"name_{lb}") or "").strip()
        if v:
            names[lb] = v
    turn_names = {k[5:]: v.strip() for k, v in form.items()
                  if k.startswith("turn_") and k[5:].isdigit() and (v or "").strip()}
    title = (form.get("title") or "").strip() or review.get("title")
    return {"title": title, "names": names, "turn_names": turn_names}


def clip_wav(session_dir: Path, label: str, start_ms: int, seconds: float = 10.0, in_person: bool = False) -> bytes:
    """`seconds` of one speaker, read from just that window of the derived track: the mic for
    "me" and for everyone in an in-person recording (one microphone), the call track otherwise."""
    src = Path(session_dir) / "derived" / ("mic_clean.flac" if label == "me" or in_person else "call.flac")
    a = max(0, int(start_ms * SR / 1000))
    x, _ = sf.read(src, start=a, frames=int(seconds * SR), dtype="float32")
    if x.ndim > 1:
        x = x.mean(axis=1)
    buf = io.BytesIO()
    sf.write(buf, x, SR, subtype="PCM_16", format="WAV")
    return buf.getvalue()


def _local_time(iso: str | None, started_at: str | None) -> str:
    if not iso:
        return ""
    t = datetime.fromisoformat(iso)
    try:
        t = t.astimezone(datetime.fromisoformat(started_at).tzinfo)
    except (TypeError, ValueError):
        t = t.astimezone()
    return t.strftime("%H:%M")


def _ts(ms: int) -> str:
    s = ms // 1000
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m}:{sec:02d}"


def render_page(*, sid, settings, state, transcript, review, people, started_at=None, default_name=None) -> str:
    default_name = default_name or (lambda lb: "Me" if lb == "me" else f"Speaker {lb}")
    names = review.get("names") or {}
    overrides = review.get("turn_names") or {}
    base = f"{settings.public_path}/review/{sid}"
    title = escape(review.get("title") or state.get("title") or "")
    head = (f"<!doctype html><html lang=en><head><meta charset=utf-8>"
            f'<meta name="viewport" content="width=device-width, initial-scale=1">'
            f"<title>{title or 'muesli'}</title><style>{CSS}</style></head><body><main>")
    if state.get("status") == "discarded":
        return (head + "<h1>Discarded</h1><p class=meta>This call was thrown away. Nothing was filed.</p>"
                "</main></body></html>")
    if state.get("status") in ("filing", "filed"):
        filed = Path(state.get("filed_path") or "").name or "filing now"
        return (head + f"<h1>{title}</h1><p class=meta>Filed as {escape(filed)}</p>"
                f"</main></body></html>")
    opts = "".join(f'<option value="{escape(p)}">' for p in people)
    blocks = []
    for sp in speakers(transcript):
        lb = sp["label"]
        name = names.get(lb) or ""
        turns = "".join(
            f'<div class=turn><span class=meta>{_ts(t["start_ms"])} · {escape(t["text"][:120])}</span>'
            f'<input type=text name="turn_{i}" list=people placeholder="{escape(name or default_name(lb))}"'
            f' value="{escape(overrides.get(str(i), ""))}"></div>'
            for i, t in enumerate(transcript["turns"]) if t["label"] == lb)
        samples = "".join(f"<p class=sample>“{escape(s)}”</p>" for s in sp["samples"])
        blocks.append(
            f"<section><input type=text name=\"name_{escape(lb)}\" list=people value=\"{escape(name)}\" "
            f"placeholder=\"{escape(default_name(lb))}\" aria-label=\"Name for {escape(default_name(lb))}\">"
            f"<audio controls preload=none src=\"{base}/clip/{escape(lb)}\"></audio>"
            f"<div class=meta>{round(sp['share'] * 100)}% of words</div>{samples}"
            f"<details><summary>These are two people</summary>{turns}</details></section>")
    note = ("<p class=note>In person: one microphone for everyone. Play each voice and name it.</p>"
            if transcript.get("in_person") else
            "<p class=note>Only your side was recorded. The call audio was silent.</p>"
            if transcript.get("mic_only") else "")
    when = _local_time(state.get("auto_file_at"), started_at)
    return (head + f"<form method=post action=\"{base}\">"
            f"<input class=title type=text name=title value=\"{title}\" aria-label=Title>{note}"
            f"<datalist id=people>{opts}</datalist>{''.join(blocks)}"
            f"<div class=actions><button class=primary name=action value=file>File</button>"
            f"<button name=action value=save>Save</button>"
            f"<button class=danger name=action value=discard formnovalidate onclick=\"return confirm("
            f"'Discard this call? Its audio and transcript are deleted, and nothing is filed.')\">Discard</button>"
            f"<span class=meta>Files itself at {when} if you leave it.</span></div></form>"
            f"</main></body></html>")
