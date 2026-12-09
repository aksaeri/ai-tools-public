"""Rebuild a captured track onto a shared clock from its per-callback log."""
import json
from math import gcd
from pathlib import Path

import numpy as np


def load_log(path: Path) -> list[tuple[float, int]]:
    out = []
    for line in Path(path).read_text().splitlines():
        if line.strip():
            d = json.loads(line)
            out.append((float(d["t"]), int(d["frames"])))
    return out


def first_block_start(log: list[tuple[float, int]], rate: int) -> float:
    t, n = log[0]
    return t - n / rate


def build_track(audio: np.ndarray, rate: int, log: list[tuple[float, int]],
                t0: float, gap_threshold_s: float = 0.3) -> np.ndarray:
    """Place a track on the shared clock, filling real gaps with zeros.

    The first block's offset from t0 is always honoured. After that, a gap is
    detected only from the time between consecutive callbacks, so device clock
    drift and late-then-burst callbacks never splice zeros into continuous
    audio; drift is left to the alignment fit. WASAPI loopback sends no
    callbacks while nothing plays, which shows up as a long interval.
    """
    src = audio.astype(np.float32) / 32768.0 if audio.dtype == np.int16 else audio.astype(np.float32)
    pieces: list[np.ndarray] = []
    read = 0
    prev_t = None
    for t, n in log:
        if prev_t is None:
            lead = int(round((t - n / rate - t0) * rate))
            if lead > 0:
                pieces.append(np.zeros(lead, dtype=np.float32))
        else:
            excess = (t - prev_t) - n / rate
            if excess > gap_threshold_s:
                pieces.append(np.zeros(int(round(excess * rate)), dtype=np.float32))
        pieces.append(src[read:read + n])
        read += n
        prev_t = t
    return np.concatenate(pieces) if pieces else np.zeros(0, dtype=np.float32)


def to_16k(x: np.ndarray, rate: int) -> np.ndarray:
    if rate == 16000:
        return x.astype(np.float32)
    from scipy.signal import resample_poly
    g = gcd(16000, rate)
    return resample_poly(x, 16000 // g, rate // g).astype(np.float32)
