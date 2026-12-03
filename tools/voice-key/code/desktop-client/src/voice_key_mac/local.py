"""On-device dictation for the Mac: nothing leaves the laptop.

Chosen by a benchmark on a MacBook Air (M5, 16 GB, 30 Nov
2026, ~/projects/stt-bench/docs/2026-11-30-recommendation.md):

  transcription  NVIDIA Parakeet TDT 0.6B v2 through parakeet-mlx, about
                 0.3 s per note, as accurate as Groq's Whisper on his voice
  cleanup        Qwen3.5 2B (4-bit, mlx-lm), about 1.4 s per note, with the
                 speech service's own cleanup prompt (cleanup_prompt.json,
                 exported from the service by tools/export_cleanup_prompt.mjs)

The models load when the mode is switched on (about 2.5 GB downloaded once,
then about 3 GB of memory while on) and unload when it is switched off.
MLX is used from one worker thread only: requests queue up for it.

The cleanup is guarded the way the service guards its own: an answer that
drops much of what was said, or rewrites too much of it, is not used, and
the raw transcript is pasted instead, with a warning in the toast.
"""
from __future__ import annotations

import difflib
import json
import os
import queue
import re
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from voice_key_win.client import TranscribeError, TranscribeResult

ASR_MODEL = "mlx-community/parakeet-tdt-0.6b-v2"
CLEANUP_MODEL = "mlx-community/Qwen3.5-2B-MLX-4bit"
CLEANUP_TEMPLATE_KW = {"enable_thinking": False}
MAX_CLEANUP_TOKENS = 1600
MIN_KEPT_RATIO = 0.6          # as the service: an answer under 60% of the words is truncated
MAX_CHANGED_SHARE = 0.25      # as the service: a cleanup may tidy, not rewrite...
GUARD_MIN_WORDS = 40          # ...checked from 40 words up

# Apps that LaunchServices starts (Login Items, Finder, Spotlight) get only
# /usr/bin:/bin:/usr/sbin:/sbin, without Homebrew, and parakeet-mlx decodes
# audio with ffmpeg found on PATH (a MacBook Air, 4 Dec: "FFmpeg is not installed or not
# in your PATH" after a login launch; it worked when started from a shell).
TOOL_DIRS = ("/opt/homebrew/bin", "/usr/local/bin")


def ensure_tool_path(env=os.environ, exists=os.path.isdir) -> list[str]:
    """Add Homebrew's bin folders to PATH when they exist and are missing;
    returns the folders added."""
    parts = [p for p in env.get("PATH", "").split(os.pathsep) if p]
    added = [d for d in TOOL_DIRS if d not in parts and exists(d)]
    if added:
        env["PATH"] = os.pathsep.join(added + parts)
    return added


def ffmpeg_missing() -> str | None:
    import shutil
    if shutil.which("ffmpeg"):
        return None
    return ("ffmpeg not found on PATH (" + os.environ.get("PATH", "") + "); on-device mode needs it: "
            "brew install ffmpeg")


_PROMPT = json.loads((Path(__file__).with_name("cleanup_prompt.json")).read_text())


def build_prompt(transcript: str) -> str:
    """The service's buildCleanupPrompt(transcript, fmt=false), from its export."""
    long = len(transcript.split()) >= _PROMPT["long_words"]
    return (_PROMPT["long"] if long else _PROMPT["short"]).replace(_PROMPT["slot"], transcript)


_CLEANED = re.compile(r"<cleaned>\s*([\s\S]*?)\s*(?:</cleaned>|$)", re.I)
_THINK = re.compile(r"<think>[\s\S]*?</think>", re.I)


def extract(reply: str) -> str:
    """The cleaned text from a reply: inside <cleaned> tags (closed or not), or
    the bare reply when the model left the tags off (Qwen3.5 does at times)."""
    reply = _THINK.sub("", reply or "").strip()
    m = _CLEANED.search(reply)
    return (m.group(1) if m else reply).strip()


def changed_share(raw: str, cleaned: str) -> float:
    a = re.findall(r"[a-z0-9']+", raw.lower())
    b = re.findall(r"[a-z0-9']+", cleaned.lower())
    if not a:
        return 0.0
    same = sum(blk.size for blk in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks())
    return 1 - same / len(a)


def judge(raw: str, cleaned: str) -> tuple[str, str | None]:
    """(text to paste, warning or None)."""
    n_raw = len(raw.split())
    if not cleaned:
        return raw, "cleanup gave no answer"
    if n_raw and len(cleaned.split()) < MIN_KEPT_RATIO * n_raw:
        return raw, "cleanup dropped words"
    if n_raw >= GUARD_MIN_WORDS and changed_share(raw, cleaned) > MAX_CHANGED_SHARE:
        return raw, "cleanup rewrote too much"
    return cleaned, None


@dataclass
class _Job:
    kind: str
    payload: object = None
    done: threading.Event = None
    result: object = None
    error: BaseException | None = None


class LocalEngine:
    """Parakeet + Qwen3.5 2B on one MLX worker thread.

    [asr_load] and [llm_load] are injectable for tests; by default they load
    the MLX models. transcribe() has the same shape as client.transcribe, so
    the app core can't tell the two apart.
    """

    def __init__(self, logger, asr_load=None, llm_load=None):
        self.logger = logger
        self._asr_load = asr_load or _load_parakeet
        self._llm_load = llm_load or _load_cleanup
        self._jobs: queue.Queue = queue.Queue()
        self._thread = None
        self._lock = threading.Lock()
        self.state = "off"            # off | loading | ready | failed
        self.error = None
        self._asr = self._llm = None

    # -- lifecycle (any thread) --
    def _ensure_worker(self):
        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._run, daemon=True, name="on-device")
                self._thread.start()

    def start(self, on_ready=None):
        self._ensure_worker()
        self.state = "loading"
        self._jobs.put(_Job("load", on_ready))

    def stop(self):
        self._jobs.put(_Job("unload"))

    # -- the app core's transcribe_fn --
    def transcribe(self, endpoint, flac_bytes, device_label, timeout=None) -> TranscribeResult:
        if self.state == "failed":
            raise TranscribeError(None, f"on-device models failed to load: {self.error}")
        self._ensure_worker()
        job = _Job("transcribe", flac_bytes, threading.Event())
        self._jobs.put(job)
        if not job.done.wait(timeout=max(600.0, float(timeout or 0))):
            raise TranscribeError(None, "on-device transcription timed out")
        if job.error:
            raise TranscribeError(None, f"on-device: {job.error}")
        return job.result

    # -- the worker --
    def _run(self):
        while True:
            job = self._jobs.get()
            try:
                if job.kind == "load":
                    self._load()
                    if job.payload:
                        job.payload(self.state, self.error)
                elif job.kind == "unload":
                    self._asr = self._llm = None
                    self.state = "off"
                    _free_memory()
                    self.logger.info("on-device models unloaded")
                elif job.kind == "transcribe":
                    if self._asr is None:
                        self._load()
                        if self.state != "ready":
                            raise RuntimeError(self.error or "models not loaded")
                    job.result = self._transcribe(job.payload)
            except BaseException as err:   # noqa: BLE001 - reported to the caller, worker lives on
                job.error = err
                if job.kind == "load":
                    self.logger.exception("on-device load failed")
            finally:
                if job.done:
                    job.done.set()

    def _load(self):
        if self._asr is not None and self._llm is not None:
            self.state = "ready"
            return
        self.state, self.error = "loading", None
        t = time.monotonic()
        try:
            if self._asr_load is _load_parakeet:     # the real model decodes audio with ffmpeg
                why = ffmpeg_missing()
                if why:
                    raise RuntimeError(why)
            self._asr = self._asr_load()
            self._llm = self._llm_load()
            self.state = "ready"
            self.logger.info("on-device models ready in %.1fs", time.monotonic() - t)
        except Exception as err:
            self._asr = self._llm = None
            self.state, self.error = "failed", str(err)[:300]
            self.logger.error("on-device models failed to load: %s", err)

    def _transcribe(self, flac_bytes: bytes) -> TranscribeResult:
        fd, path = tempfile.mkstemp(suffix=".flac", prefix="vk-local-")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(flac_bytes)
            t = time.monotonic()
            raw = self._asr(path).strip()
            stt_s = time.monotonic() - t
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass
        cleaned, warning, cleanup_s = raw, None, 0.0
        if raw:
            t = time.monotonic()
            try:
                answer = extract(self._llm(build_prompt(raw)))
                cleaned, warning = judge(raw, answer)
            except Exception as err:
                cleaned, warning = raw, f"cleanup failed: {err}"[:120]
            cleanup_s = time.monotonic() - t
        return TranscribeResult(id=f"local-{time.strftime('%Y%m%dT%H%M%S')}", raw=raw, cleaned=cleaned,
                                stt_s=stt_s, cleanup_s=cleanup_s, cleanup_warning=warning,
                                bytes=len(flac_bytes))


# -- the real models (macOS only) ------------------------------------------

def _load_parakeet():
    from parakeet_mlx import from_pretrained
    model = from_pretrained(ASR_MODEL)
    silence = Path(tempfile.gettempdir()) / "vk-local-silence.wav"
    _write_silence(silence)
    model.transcribe(str(silence))          # first call compiles: not on a dictation
    return lambda path: model.transcribe(path).text


def _load_cleanup():
    from mlx_lm import generate, load
    model, tok = load(CLEANUP_MODEL)

    def run(prompt: str) -> str:
        chat = tok.apply_chat_template([{"role": "user", "content": prompt}], add_generation_prompt=True,
                                       tokenize=False, **CLEANUP_TEMPLATE_KW)
        return generate(model, tok, prompt=chat, max_tokens=MAX_CLEANUP_TOKENS)   # greedy
    run("Say OK.")                           # first call compiles
    return run


def _free_memory():
    try:
        import gc

        import mlx.core as mx
        gc.collect()
        mx.clear_cache()
    except Exception:
        pass


def _write_silence(path: Path, seconds: float = 1.0):
    import wave
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\0\0" * int(16000 * seconds))
