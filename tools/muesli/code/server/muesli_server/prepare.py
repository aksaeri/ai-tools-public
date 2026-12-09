"""Align the mic to the call, remove the call's echo from the mic, write a playback mix."""
import json
from dataclasses import asdict
from pathlib import Path

import numpy as np

from . import align, echo
from .assemble import read_mono, write_flac

SR = 16000
SILENT_DBFS = -119.0
MIN_ECHO_LAG = 800   # 50 ms: the canceller needs the echo to arrive after its reference


def active_dbfs(x: np.ndarray, sr: int = SR, floor_dbfs: float = -50.0) -> float:
    """RMS level over 20 ms frames louder than floor_dbfs (speech, not silence)."""
    hop = sr // 50
    n = len(x) // hop
    if n == 0:
        return -120.0
    ms = np.mean(x[: n * hop].reshape(n, hop).astype(np.float64) ** 2, axis=1)
    act = ms[10 * np.log10(ms + 1e-12) > floor_dbfs]
    return float(10 * np.log10(np.mean(act))) if len(act) else -120.0


def level_match(x: np.ndarray, target_dbfs: float = -26.0) -> np.ndarray:
    lvl = active_dbfs(x)
    if lvl <= SILENT_DBFS:
        return x
    return (x * 10 ** ((target_dbfs - lvl) / 20)).astype(np.float32)


def echo_reference(call: np.ndarray, al) -> np.ndarray:
    """The call as the canceller's reference. Normally the call itself: the mic hears it
    ~150 ms later (lag about +2400). When the call track sits late on the shared timeline
    (lag below MIN_ECHO_LAG, e.g. -2566 after a headphones -> speakers switch on 16 Oct),
    the echo comes before its reference and can't be cancelled, so move the reference
    earlier for the canceller only; call.flac and the transcript timing don't change."""
    if al is None or al.lag_samples >= MIN_ECHO_LAG:
        return call
    s = MIN_ECHO_LAG - al.lag_samples
    return np.concatenate([call[s:], np.zeros(min(s, len(call)), dtype=call.dtype)])


def prepare_in_person(session_dir: Path) -> dict:
    """One phone on a table, everyone on the mic track (Android, Dec 2026): no call to
    cancel, so just bring far-field speech up to the level Soniox gets from a headset."""
    d = Path(session_dir) / "derived"
    mic = read_mono(d / "mic_timeline.flac")
    levelled = level_match(mic)
    peak = float(np.max(np.abs(levelled))) if len(levelled) else 0.0
    if peak > 0.99:
        levelled = levelled / peak * 0.99
    write_flac(d / "mic.flac", mic)
    write_flac(d / "mic_clean.flac", levelled)
    write_flac(d / "mixed.flac", levelled)
    levels = {"mic": active_dbfs(mic), "mic_clean": active_dbfs(levelled)}
    info = {"align": None, "duration_s": len(mic) / SR, "levels_dbfs": levels, "in_person": True,
            "call_silent": True, "mic_silent": levels["mic"] <= SILENT_DBFS}
    (Path(session_dir) / "align.json").write_text(json.dumps(info, indent=2))
    return info


def prepare(session_dir: Path) -> dict:
    d = Path(session_dir) / "derived"
    mic, call = read_mono(d / "mic_timeline.flac"), read_mono(d / "call.flac")
    n = max(len(mic), len(call))
    mic, call = np.pad(mic, (0, n - len(mic))), np.pad(call, (0, n - len(call)))
    al = align.fit_alignment(call, mic)
    if al is not None:
        mic = align.apply_alignment(mic, al)[:n]
        mic = np.pad(mic, (0, n - len(mic)))
    mic_clean = echo.cancel_echo(mic, echo_reference(call, al))
    mixed = level_match(mic_clean) + level_match(call)
    peak = float(np.max(np.abs(mixed))) if len(mixed) else 0.0
    if peak > 0.99:
        mixed = mixed / peak * 0.99
    write_flac(d / "mic.flac", mic)
    write_flac(d / "mic_clean.flac", mic_clean)
    write_flac(d / "mixed.flac", mixed)
    levels = {"mic": active_dbfs(mic), "mic_clean": active_dbfs(mic_clean), "call": active_dbfs(call)}
    info = {"align": asdict(al) if al else None, "duration_s": n / SR, "levels_dbfs": levels,
            "call_silent": levels["call"] <= SILENT_DBFS, "mic_silent": levels["mic_clean"] <= SILENT_DBFS}
    (Path(session_dir) / "align.json").write_text(json.dumps(info, indent=2))
    return info
