"""On-device transcription for local mode: `muesli transcribe <audio> [--diarize]` in
muesli.app (Parakeet TDT v2 and FluidAudio's offline diarization, on the Neural Engine).

It answers in Soniox's token shape, {"tokens": [{text, start_ms, end_ms, speaker?}]},
with each word's text starting with a space, so the rest of the pipeline is unchanged.
The context (names and terms) is accepted and ignored: the engine takes none."""
import json
import subprocess
from pathlib import Path


def _token_json(stdout: str) -> dict | None:
    """The {"tokens": [...]} line. Core ML can print notices on stdout around it (seen 4 Dec:
    'E5RT encountered an STL exception'), so read line by line rather than the whole output."""
    try:
        whole = json.loads(stdout)
        if isinstance(whole, dict) and isinstance(whole.get("tokens"), list):
            return whole
    except ValueError:
        pass
    for line in stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict) and isinstance(obj.get("tokens"), list):
            return obj
    return None


class LocalTranscriber:
    def __init__(self, cmd: str, timeout_s: float = 3600.0, run=subprocess.run):
        self.cmd, self.timeout_s, self._run = cmd, timeout_s, run

    def transcribe(self, path: Path, *, diarize: bool, context: dict | None = None) -> dict:
        argv = [self.cmd, "transcribe", str(path)] + (["--diarize"] if diarize else [])
        p = self._run(argv, capture_output=True, text=True, timeout=self.timeout_s)
        if p.returncode != 0:
            why = (p.stderr or "").strip().splitlines()[-1:] or [f"exit {p.returncode}"]
            raise RuntimeError(f"on-device transcription failed: {why[0][:300]}")
        out = _token_json(p.stdout)
        if out is None:
            raise RuntimeError(f"on-device transcription gave no token list: {p.stdout[:120]!r}")
        return {"tokens": out["tokens"], "engine": "local"}
