"""Join uploaded chunks into one 16 kHz track per side on the shared perf_counter clock."""
from pathlib import Path

import numpy as np
import soundfile as sf

from . import timeline
from .errors import StepError

SR = 16000


class AssembleError(StepError):
    """Uploaded audio that can't be put together; retrying won't help."""


def write_flac(path: Path, x: np.ndarray, sr: int = SR):
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(path, (np.clip(x, -1, 1) * 32767).astype("int16"), sr, subtype="PCM_16", format="FLAC")


def read_mono(path: Path) -> np.ndarray:
    x, _ = sf.read(path, dtype="float32")
    return x if x.ndim == 1 else x.mean(axis=1)


def chunk_to_16k(flac: Path, log_path: Path):
    log = timeline.load_log(log_path)
    if sum(n for _, n in log) == 0:  # an empty chunk; its FLAC may not even open
        return np.zeros(0, dtype=np.float32), [], SR
    try:
        audio, rate = sf.read(flac, dtype="int16")
    except sf.LibsndfileError as e:
        raise AssembleError(f"{flac.parent.name}/{flac.name}: can't read audio ({e})")
    if audio.ndim > 1:
        audio = audio.mean(axis=1).astype(np.int16)
    logged = sum(n for _, n in log)
    if logged != len(audio):
        raise AssembleError(f"{flac.parent.name}/{flac.name}: log has {logged} frames, audio has {len(audio)}")
    if len(audio) == 0:
        return np.zeros(0, dtype=np.float32), [], rate
    x = timeline.to_16k(audio.astype(np.float32) / 32768.0, rate)
    ends = np.round(np.cumsum([n for _, n in log]) * len(x) / len(audio)).astype(int)
    ends[-1] = len(x)
    starts = np.concatenate(([0], ends[:-1]))
    return x, [(t, int(e - s)) for (t, _), s, e in zip(log, starts, ends)], rate


def pause_intervals(manifest: dict, last_t: float) -> list[tuple[float, float]]:
    out = []
    for p in manifest.get("pauses") or []:
        end = p.get("end_t")
        out.append((float(p["start_t"]), float(end) if end is not None else float(last_t)))
    return sorted(out)


def remove_pauses(log, pauses):
    out = []
    for t, n in log:
        shift = sum(e - s for s, e in pauses if e <= t)
        out.append((t - shift, n))
    return out


def _track(store, sid, track):
    pieces, log, rates = [], [], []
    for flac, jl in store.chunks(sid, track):
        if not jl.exists():
            raise AssembleError(f"{track}/{flac.name}: timing log missing")
        x, lg, rate = chunk_to_16k(flac, jl)
        pieces.append(x)
        log.extend(lg)
        rates.append(rate)
    audio = np.concatenate(pieces) if pieces else np.zeros(0, dtype=np.float32)
    return audio, log, rates


def assemble(store, sid) -> dict:
    manifest = store.manifest(sid)
    tracks = {name: _track(store, sid, name) for name in ("mic", "call")}
    logs = [lg for _, lg, _ in tracks.values() if lg]
    if not logs:
        raise AssembleError("no audio was uploaded for this session")
    last_t = max(lg[-1][0] for lg in logs)
    pauses = pause_intervals(manifest, last_t)
    built = {}
    for name, (audio, log, _) in tracks.items():
        built[name] = (audio, remove_pauses(log, pauses)) if log else (audio, [])
    t0 = min(timeline.first_block_start(lg, SR) for _, lg in built.values() if lg)
    out = {name: timeline.build_track(audio, SR, lg, t0) if lg else np.zeros(0, dtype=np.float32)
           for name, (audio, lg) in built.items()}
    n = max(len(v) for v in out.values())
    d = store.path(sid) / "derived"
    write_flac(d / "mic_timeline.flac", np.pad(out["mic"], (0, n - len(out["mic"]))))
    write_flac(d / "call.flac", np.pad(out["call"], (0, n - len(out["call"]))))
    return {"duration_s": n / SR, "rates": {k: v[2] for k, v in tracks.items()},
            "paused_s": float(sum(e - s for s, e in pauses))}
