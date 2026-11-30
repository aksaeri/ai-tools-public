"""Mic + speaker loopback capture into the two TrackChunkers (Windows only).

Callbacks only enqueue; one writer thread downmixes, drops frames while
paused, writes chunks and reports levels. A monitor thread follows the
Windows default devices (when the user hasn't picked one) and reopens
everything on a change, because PortAudio only sees new devices after a
fresh init, and a fresh init must never happen with a stream open."""
import queue
import threading
import time
from pathlib import Path

from .chunker import TrackChunker
from .devices import (REOPEN_GIVE_UP_S, REOPEN_RETRY_S, default_endpoint_ids, downmix_int16, find_loopback,
                      find_mic, is_handsfree, mic_names, output_names, reopen_action, reported_changes,
                      should_reopen)
from .levels import rms_dbfs

TRACKS = ("mic", "call")
MONITOR_S = 2.0


def list_devices(track: str) -> list[str]:
    """Device names with nothing recording (the idle window's You/Call menus):
    a PortAudio instance only enumerates; no stream is opened."""
    import pyaudiowpatch as pyaudio
    p = pyaudio.PyAudio()
    try:
        return mic_names(p) if track == "mic" else output_names(p)
    finally:
        p.terminate()


class Recorder:
    def __init__(self, session_dir: Path, *, mic_name, call_name, chunk_seconds, on_level,
                 on_device_change, on_error, logger=None):
        self.dir = Path(session_dir)
        self.mic_name, self.call_name = mic_name, call_name
        self.on_level, self.on_device_change, self.on_error = on_level, on_device_change, on_error
        self.logger = logger
        self._chunkers = {t: TrackChunker(self.dir / t, chunk_seconds) for t in TRACKS}
        self._q: queue.Queue = queue.Queue()
        self._lock = threading.RLock()
        self._reopening = threading.Lock()   # one reopen (with its retries) at a time
        self._p = None
        self._streams: dict = {}
        self._dev: dict = {}
        self._fmt: dict = {}          # generation -> {track: (rate, channels)}
        self._gen = 0
        self._ids = (None, None)
        self._paused = False
        self._stop = threading.Event()
        self._writer_done = threading.Event()
        self._last_t = None

    def _log(self, msg, *a):
        if self.logger:
            self.logger.info(msg, *a)

    # -- protocol -----------------------------------------------------------
    def now(self) -> float:
        return time.perf_counter()

    def start(self) -> dict:
        t0 = time.perf_counter()
        with self._lock:
            self._open_all()
        threading.Thread(target=self._write_loop, daemon=True, name="capture-writer").start()
        threading.Thread(target=self._monitor_loop, daemon=True, name="capture-monitor").start()
        return {"mic_device": self._dev["mic"]["name"], "call_device": self._dev["call"]["name"],
                "t0": t0, "bluetooth": is_handsfree(self._dev["mic"]["name"])}

    def set_paused(self, paused: bool) -> None:
        self._paused = paused

    def switch(self, track: str, name: str | None) -> None:
        if track == "mic":
            self.mic_name = name
        else:
            self.call_name = name
        threading.Thread(target=self._reopen, args=(f"user picked {track} device {name!r}", track),
                         daemon=True, name="capture-switch").start()   # retries must not block the UI

    def stop(self) -> float:
        self._stop.set()
        with self._lock:
            self._close_all()
        self._q.put(None)
        self._writer_done.wait(5)
        first = None
        for c in self._chunkers.values():   # close every track, then report the first failure
            try:
                c.close()
            except Exception as err:
                first = first or err
        if first is not None:
            raise first
        return self._last_t if self._last_t is not None else time.perf_counter()

    def device_names(self, track: str) -> list[str]:
        with self._lock:
            if self._p is None:
                return []
            return mic_names(self._p) if track == "mic" else output_names(self._p)

    # -- streams --------------------------------------------------------------
    def _open_all(self) -> None:
        try:
            self._open_streams(strict=True)
        except Exception:
            self._close_all()           # never leave the mic open after a half-done start
            raise

    def _open_streams(self, strict: bool) -> dict:
        """Fresh PortAudio, then each track. strict raises on the first failure;
        otherwise a track that fails is left closed and returned as {track: error}."""
        import pyaudiowpatch as pyaudio
        self._p = pyaudio.PyAudio()
        self._dev = {}
        gen = self._gen
        self._fmt[gen] = {}
        failed = {}
        for track, find, wanted in (("mic", find_mic, self.mic_name), ("call", find_loopback, self.call_name)):
            try:
                d = find(self._p, wanted)
                rate, ch = int(d["defaultSampleRate"]), int(d["maxInputChannels"])
                self._fmt[gen][track] = (rate, ch)

                def cb(in_data, frame_count, time_info, status, track=track, gen=gen):
                    self._q.put((track, in_data, time.perf_counter(), gen))
                    return (None, pyaudio.paContinue)

                self._streams[track] = self._p.open(format=pyaudio.paInt16, channels=ch, rate=rate, input=True,
                                                    input_device_index=d["index"], frames_per_buffer=rate // 100,
                                                    stream_callback=cb)
                self._dev[track] = d
            except Exception as err:
                if strict:
                    raise
                failed[track] = err
        self._ids = default_endpoint_ids()
        self._log("capture open: mic=%r call=%r", *(self._dev.get(t, {}).get("name") for t in TRACKS))
        return failed

    def _close_all(self) -> None:
        for s in self._streams.values():
            try:
                s.stop_stream()
                s.close()
            except Exception:
                pass
        self._streams = {}
        if self._p is not None:
            try:
                self._p.terminate()
            except Exception:
                pass
            self._p = None

    def _reopen(self, why: str, picked: str | None = None) -> None:
        """Reopen both tracks, retrying for a while (reopen_action decides) since
        a device is often still settling. Each attempt re-reads the choices."""
        with self._reopening:
            with self._lock:
                old = {t: d["name"] for t, d in self._dev.items()}
            started = time.monotonic()
            while True:
                with self._lock:
                    if self._stop.is_set():
                        return
                    self._close_all()
                    self._q.put(("cut",))        # writer cuts both chunks after the old stream's blocks
                    self._gen += 1
                    try:
                        failed = self._open_streams(strict=False)
                    except Exception as err:      # PortAudio itself didn't start
                        failed = {t: err for t in TRACKS}
                action = reopen_action(failed, time.monotonic() - started, REOPEN_GIVE_UP_S)
                if action != "retry":
                    break
                self._log("reopen failed (%s); retrying", "; ".join(f"{t}: {e}" for t, e in failed.items()))
                if self._stop.wait(REOPEN_RETRY_S):
                    return
            if self._stop.is_set():
                return
            if action == "give_up":
                self.on_error(f"Couldn't reopen the audio devices ({failed['mic']})")
                return
            if action == "mic_only" and self.logger:
                self.logger.warning("call side still unavailable (%s); recording the mic only", failed["call"])
            self._log("capture reopened: %s", why)
            now = {t: d["name"] for t, d in self._dev.items()}
            for t in reported_changes(old, now, picked):
                self.on_device_change(t, time.perf_counter(), now[t])

    # -- threads ----------------------------------------------------------------
    def _write_loop(self) -> None:
        try:
            while True:
                item = self._q.get()
                if item is None:
                    return
                if item[0] == "cut":
                    for c in self._chunkers.values():
                        c.cut()
                    continue
                track, data, t, gen = item
                rate, ch = self._fmt[gen][track]
                block = downmix_int16(data, ch)
                self._last_t = t
                if self._paused:
                    continue
                self._chunkers[track].write(block, t, rate)
                self.on_level(track, rms_dbfs(block), t)
        except Exception as err:
            self.on_error(f"Recording failed ({err})")
        finally:
            self._writer_done.set()

    def _monitor_loop(self) -> None:
        try:
            import comtypes
            comtypes.CoInitialize()
        except Exception:
            pass
        while not self._stop.wait(MONITOR_S):
            try:
                render, capture = default_endpoint_ids()
                if (should_reopen(self.call_name is None, self._ids[0], render)
                        or should_reopen(self.mic_name is None, self._ids[1], capture)):
                    self._reopen("Windows default device changed")
                    continue
                with self._lock:
                    dead = [t for t, s in self._streams.items() if not s.is_active()]
                if dead:
                    self._reopen(f"stream stopped: {dead}")
            except Exception as err:
                if self.logger:
                    self.logger.error("device monitor: %s", err)
