"""Estimate the echo path delay and clock drift between call (ref) and mic (sig)."""
from dataclasses import dataclass, field

import numpy as np


@dataclass
class Alignment:
    lag_samples: int
    drift_ppm: float
    windows_used: int
    windows: list = field(default_factory=list)  # (t_s, lag, peak_ratio) per accepted window


def gcc_phat_lag(ref: np.ndarray, sig: np.ndarray, max_lag: int) -> tuple[int, float]:
    n = len(ref) + len(sig)
    nfft = 1 << (n - 1).bit_length()
    R = np.fft.rfft(sig, nfft) * np.conj(np.fft.rfft(ref, nfft))
    R /= np.abs(R) + 1e-12
    cc = np.fft.irfft(R, nfft)
    cc = np.concatenate((cc[-max_lag:], cc[: max_lag + 1]))
    a = np.abs(cc)
    i = int(np.argmax(a))
    ratio = float(a[i] / (np.median(a) + 1e-12))
    return i - max_lag, ratio


def fit_alignment(ref, sig, sr=16000, win_s=20.0, hop_s=60.0, max_lag_s=1.0,
                  min_peak_ratio=8.0) -> Alignment | None:
    """Measure the lag in windows across the recording and fit a line.

    Returns None when fewer than two windows show a clear echo peak, e.g. on
    headphones, where the mic never hears the call.
    """
    win, hop, max_lag = int(win_s * sr), int(hop_s * sr), int(max_lag_s * sr)
    n = min(len(ref), len(sig))
    pts = []
    for start in range(0, max(n - win, 0) + 1, hop):
        r = ref[start:start + win]
        if np.sqrt(np.mean(r ** 2)) < 1e-3:  # nothing playing in this window
            continue
        lag, ratio = gcc_phat_lag(r, sig[start:start + win], max_lag)
        if ratio >= min_peak_ratio:
            pts.append((start / sr, lag, round(ratio, 1)))
    if len(pts) < 2:
        return None
    t = np.array([p[0] for p in pts])
    lags = np.array([p[1] for p in pts], dtype=float)
    # Theil-Sen: median of pairwise slopes, so one bad window can't tilt the fit
    slopes = [(lags[j] - lags[i]) / (t[j] - t[i]) for i in range(len(t)) for j in range(i + 1, len(t))]
    slope = float(np.median(slopes))
    intercept = float(np.median(lags - slope * t))
    return Alignment(lag_samples=int(round(intercept)),
                     drift_ppm=float(slope / sr * 1e6),
                     windows_used=len(pts), windows=pts)


def apply_alignment(sig: np.ndarray, al: Alignment, sr: int = 16000) -> np.ndarray:
    if abs(al.drift_ppm) < 1:
        return sig.astype(np.float32)
    from scipy.signal import resample
    new_len = int(round(len(sig) * (1 - al.drift_ppm * 1e-6)))
    return resample(sig, new_len).astype(np.float32)
