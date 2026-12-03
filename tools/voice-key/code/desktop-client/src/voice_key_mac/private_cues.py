"""How on-device (private) mode looks and sounds while recording.

Asked for on 3 Dec 2026: he wants to tell at a glance, and by ear, that a
dictation is staying on the Mac.

Look: the recording window's background turns a muted violet. muesli uses the
same pair for its confidential recordings, so "private" is one colour across
both apps (agreed with muesli, 3 Dec). Text, meter and dot keep their colours.

Sound: every cue keeps its motif and rhythm, moved down a minor third and
softened (a gentle low-pass), so it is plainly the same family, only lower
and warmer. The start cue matters most (it says which mode he's about to
speak in), and the shift alone was too subtle there (his verdict, 4 Dec), so
its private version adds a soft two-note rising mallet chime after the
click. The variants are made from the normal cues on first use and cached,
so a change to a normal cue carries over.

Colour, round 2 (4 Dec): the first violet (#F1ECFA) read as near-white;
this pair is more saturated. muesli is told whenever it changes.
"""
from __future__ import annotations

from pathlib import Path

PRIVATE_BG = {"light": ("#D9CCF5", "#9F86D9"), "dark": ("#3D2E6B", "#7A63C4")}   # background, border
VERSION = 2                   # in the cache folder name: a change here remakes the cached variants
START_CUE = "record-start.wav"
CHIME_HZ = (659.3, 987.8)     # E5 then B5: a rising fifth
CHIME_NOTE_S = 0.16
SHIFT_SEMITONES = -3          # a minor third down
LOWPASS_HZ = 2500             # takes the edge off; the motif stays clear


def palette(base: dict, dark: bool, private: bool) -> dict:
    if not private:
        return base
    bg, border = PRIVATE_BG["dark" if dark else "light"]
    return dict(base, bg=bg, border=border)


def shift_ratio(semitones: float = SHIFT_SEMITONES) -> float:
    return 2 ** (semitones / 12)


def beep_args(freq: float, ms: float) -> tuple[float, float]:
    """A synthesized beep's private variant: same length, a minor third down."""
    return freq * shift_ratio(), ms


def variant_wav(src: Path, dst: Path) -> Path:
    """Write [src]'s private variant to [dst] (once) and return it.

    Pitch goes down by resampling: the cue plays about 19% slower, so its
    rhythm is kept in proportion. Then a one-pole low-pass, and the peak is
    matched to the original's so it is no quieter.
    """
    if dst.exists() and dst.stat().st_mtime >= src.stat().st_mtime:
        return dst
    import numpy as np
    import soundfile as sf

    data, sr = sf.read(str(src), always_2d=True, dtype="float32")
    n = data.shape[0]
    m = int(round(n / shift_ratio()))                 # more samples at the same rate: lower pitch
    x_old = np.arange(n)
    x_new = np.linspace(0, n - 1, m)
    out = np.stack([np.interp(x_new, x_old, data[:, c]) for c in range(data.shape[1])], axis=1)
    a = np.exp(-2 * np.pi * LOWPASS_HZ / sr)
    for c in range(out.shape[1]):                     # y[i] = (1-a) x[i] + a y[i-1]
        y, prev = out[:, c], 0.0
        for i in range(len(y)):
            prev = (1 - a) * y[i] + a * prev
            y[i] = prev
    peak_in, peak_out = float(np.abs(data).max() or 1), float(np.abs(out).max() or 1)
    out *= peak_in / peak_out
    if src.name == START_CUE:
        chime = _chime(sr) * (0.7 * peak_in)
        out = np.concatenate([out, np.repeat(chime[:, None], out.shape[1], axis=1)])
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(".tmp.wav")
    sf.write(str(tmp), out.astype(np.float32), sr, subtype="PCM_16")
    tmp.replace(dst)
    return dst


def _chime(sr: int):
    """Two soft mallet notes, rising a fifth: a fundamental with a quiet
    octave and an inharmonic partial, each dying away quickly."""
    import numpy as np
    n = int(CHIME_NOTE_S * sr)
    t = np.arange(n) / sr
    notes = []
    for f in CHIME_HZ:
        tone = np.sin(2 * np.pi * f * t) + 0.25 * np.sin(2 * np.pi * 2 * f * t) + 0.08 * np.sin(2 * np.pi * 2.76 * f * t)
        env = np.exp(-t / 0.05) * np.minimum(1, t / 0.004)     # 4 ms attack, fast decay
        notes.append(tone * env)
    out = np.concatenate(notes)
    return out / (np.abs(out).max() or 1)
