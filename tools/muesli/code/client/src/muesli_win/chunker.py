"""Write one track as contiguous ~60 s chunks: NNNN.flac (mono PCM_16, native
rate) plus NNNN.jsonl (one line per audio callback). The open chunk is raw
audio, NNNN.pcm.part (int16 little-endian), plus its log NNNN.jsonl.part and
NNNN.rate.part (the sample rate), flushed on every callback so a killed
process loses nothing it had written. Closing a chunk encodes the FLAC and
renames the .jsonl before the .flac, so the uploader never sees half a chunk.
recover_parts turns whatever a crash left open into ordinary closed chunks."""
import json
import os
from pathlib import Path

import numpy as np
import soundfile as sf


def _part_names(dir: Path, n: str) -> dict:
    return {k: dir / f"{n}.{k}.part" for k in ("pcm", "jsonl", "rate")}


def _finalize(dir: Path, n: str) -> bool:
    """Close the open chunk n: keep frames = min(audio on disk, frames logged),
    trimmed to whole callbacks. False (and nothing left) if no frame survives."""
    parts = _part_names(dir, n)
    flac, jsonl = dir / f"{n}.flac", dir / f"{n}.jsonl"
    try:
        rate = int(parts["rate"].read_text(encoding="utf-8"))
        pcm = np.fromfile(parts["pcm"], dtype="<i2")
    except (OSError, ValueError):
        rate, pcm = None, None
    if flac.exists():                       # the close finished; only the cleanup didn't
        ok = True
    elif rate is None or rate <= 0:
        ok = False
    else:
        log_path = parts["jsonl"] if parts["jsonl"].exists() else jsonl
        try:
            raw = log_path.read_text(encoding="utf-8").splitlines()
        except OSError:
            raw = []
        kept, frames = [], 0
        for line in raw:
            try:
                n_frames = int(json.loads(line)["frames"])
            except (ValueError, KeyError, TypeError):
                break                       # a log line cut short by the kill
            if frames + n_frames > len(pcm):
                break                       # its audio never reached the disk
            kept.append(line)
            frames += n_frames
        ok = frames > 0
        if ok:
            tmp = dir / f"{n}.jsonl.part.tmp"
            tmp.write_text("".join(l + "\n" for l in kept), encoding="utf-8")
            os.replace(tmp, parts["jsonl"])
            sf.write(str(flac) + ".part", pcm[:frames], rate, subtype="PCM_16", format="FLAC")
            os.replace(parts["jsonl"], jsonl)
            os.replace(str(flac) + ".part", flac)
    if not ok:
        jsonl.unlink(missing_ok=True)
        parts["jsonl"].unlink(missing_ok=True)
    for p in (parts["pcm"], parts["rate"]):
        p.unlink(missing_ok=True)
    return ok


def recover_parts(dir: Path, logger=None) -> list[str]:
    """Finish every chunk left open in a track folder (no chunker may be
    writing it) and remove .part files that can't be recovered. Returns the
    chunk numbers it turned into closed chunks."""
    dir = Path(dir)
    if not dir.exists():
        return []
    out = []
    open_chunks = {p.name[:4] for pattern in ("????.pcm.part", "????.rate.part") for p in dir.glob(pattern)}
    for n in sorted(open_chunks):
        if _finalize(dir, n):
            out.append(n)
        elif logger:
            logger.warning("%s: open chunk %s held no usable audio; removed", dir, n)
    for part in list(dir.glob("*.part")) + list(dir.glob("*.part.tmp")):
        if logger:
            logger.warning("%s: dropping unrecoverable %s", dir, part.name)
        part.unlink(missing_ok=True)
    return out


class TrackChunker:
    def __init__(self, dir: Path, chunk_seconds: float = 60.0):
        self.dir = Path(dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.chunk_seconds = chunk_seconds
        self.count = 0
        self._pcm = None
        self._log = None
        self._rate = None
        self._frames = 0

    def _open(self, rate: int):
        parts = _part_names(self.dir, f"{self.count:04d}")
        parts["rate"].write_text(str(rate), encoding="utf-8")
        self._pcm = open(parts["pcm"], "wb")
        self._log = open(parts["jsonl"], "w", encoding="utf-8")
        self._rate, self._frames = rate, 0

    def cut(self) -> None:
        if self._pcm is None:
            return
        self._pcm.close()
        self._log.close()
        self._pcm = self._log = None
        n = f"{self.count:04d}"
        self.count += 1                     # a failed encode leaves its parts for recover_parts, never overwritten
        _finalize(self.dir, n)

    def write(self, block: np.ndarray, t: float, rate: int) -> None:
        if len(block) == 0:
            return
        if self._pcm is not None and rate != self._rate:
            self.cut()
        if self._pcm is None:
            self._open(rate)
        self._pcm.write(block.astype("<i2", copy=False).tobytes())
        self._pcm.flush()
        self._log.write(json.dumps({"t": t, "frames": int(len(block))}) + "\n")
        self._log.flush()
        self._frames += len(block)
        if self._frames >= self.chunk_seconds * self._rate:
            self.cut()

    def close(self) -> None:
        self.cut()
