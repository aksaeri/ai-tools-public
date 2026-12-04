"""Mic + Mac sound capture into the two TrackChunkers.

The Windows Recorder's writer thread, chunking, pause and reopen-with-retries
are reused as they are; only opening the streams and watching the defaults
differ. The mic is PortAudio (sounddevice). The call side is the Core Audio
process tap in `muesli.app/Contents/MacOS/muesli tap`, which prints one JSON
header line and then mono int16 PCM on stdout, and exits when its stdin
closes. muesli.app tells us (AudioState) the default devices and which
devices are Bluetooth; nothing here polls Core Audio."""
import json
import subprocess
import threading
import time

from ..capture import MONITOR_S, TRACKS, Recorder
from ..devices import match_name, should_reopen

TAP_HEADER_TIMEOUT_S = 5.0
# PortAudio can deadlock inside CoreAudio (Voice Key on this MacBook, 4 Dec 2026: Pa_StopStream's
# AudioDeviceStop waiting on the HAL mutex while PortAudio's start/stop callback waited on the
# AudioUnit lock). Every PortAudio call is bounded; a hung one marks the recorder stuck, and the
# Mac main restarts the Python side once the recording is saved (mac/main.py, relaunch).
AUDIO_TIMEOUT_S = 4.0


class AudioStuck(RuntimeError):
    """A PortAudio call hung; this process can't safely use the audio system again."""


def _bounded(fn, timeout: float) -> bool:
    """Run fn on a daemon thread; True if it finished within timeout. A native call that
    never returns then strands only that thread. Exceptions inside fn are the caller's to
    catch (pass a wrapper that records them)."""
    done = threading.Event()

    def run():
        try:
            fn()
        finally:
            done.set()
    threading.Thread(target=run, daemon=True, name="audio-call").start()
    return done.wait(timeout)


class AudioState:
    """The latest {"t": "audio"} from muesli.app. Written on the reader thread."""

    def __init__(self):
        self._lock = threading.Lock()
        self._ev: dict = {}

    def update(self, ev: dict) -> None:
        with self._lock:
            self._ev = dict(ev)

    def default_ids(self) -> tuple[str | None, str | None]:
        """(default output uid, default input uid), like Windows' default_endpoint_ids."""
        with self._lock:
            out, inp = self._ev.get("default_output") or {}, self._ev.get("default_input") or {}
        return out.get("uid"), inp.get("uid")

    def default_output_name(self) -> str | None:
        with self._lock:
            return (self._ev.get("default_output") or {}).get("name")

    def input_names(self) -> list[str]:
        with self._lock:
            return [d["name"] for d in self._ev.get("devices") or [] if d.get("input") and d.get("name")]

    def is_bluetooth(self, name: str | None) -> bool:
        if not name:
            return False
        with self._lock:
            devices = list(self._ev.get("devices") or [])
        return any(d.get("name") == name and d.get("bluetooth") for d in devices)


def _sd():
    import sounddevice
    return sounddevice


def mic_devices(sd) -> list[dict]:
    return [dict(d, index=i) for i, d in enumerate(sd.query_devices()) if d["max_input_channels"] > 0]


def find_mic(sd, wanted: str | None) -> dict:
    mics = mic_devices(sd)
    name = match_name([d["name"] for d in mics], wanted)
    if name:
        return next(d for d in mics if d["name"] == name)
    d = sd.query_devices(kind="input")
    return dict(d, index=d.get("index", sd.default.device[0]))


def fresh_portaudio(sd) -> bool:
    """PortAudio lists devices as they were at its init; start it again (only with no stream open).
    False if it hung (the audio system is stuck)."""
    def run():
        try:
            sd._terminate()
            sd._initialize()
        except Exception:
            pass
    return _bounded(run, AUDIO_TIMEOUT_S)


def list_devices(track: str, sd=None) -> list[str]:
    """For the idle window's You menu. The call side has one choice, all Mac sound."""
    if track != "mic":
        return []
    sd = sd or _sd()
    fresh_portaudio(sd)
    return [d["name"] for d in mic_devices(sd)]


class _PortAudio:
    """Stands where PyAudio stands in the Windows Recorder (terminate on close)."""

    def __init__(self, sd):
        self.sd = sd

    def terminate(self) -> None:
        pass                    # sounddevice keeps one PortAudio; fresh_portaudio restarts it per open


class MicStream:
    """A PortAudio input stream whose start, stop and close are each bounded by AUDIO_TIMEOUT_S."""

    def __init__(self, sd, device: dict, channels: int, rate: int, on_block):
        self.stuck = False
        box = {}

        def open_and_start():
            try:
                s = sd.RawInputStream(device=device["index"], channels=channels, samplerate=rate, dtype="int16",
                                      blocksize=rate // 100,
                                      callback=lambda data, frames, t, status: on_block(bytes(data)))
                s.start()
                box["s"] = s
            except BaseException as err:     # noqa: BLE001 - raised below, on the caller's thread
                box["err"] = err
        if not _bounded(open_and_start, AUDIO_TIMEOUT_S):
            self.stuck = True
            raise AudioStuck("the microphone didn't start: the Mac's audio system is stuck")
        if "err" in box:
            raise box["err"]
        self.s = box["s"]

    def is_active(self) -> bool:
        return not self.stuck and bool(self.s.active)

    def _call(self, name: str) -> None:
        if self.stuck:
            return                            # never touch a stream that already hung
        def run():
            try:
                getattr(self.s, name)()
            except Exception:
                pass
        if not _bounded(run, AUDIO_TIMEOUT_S):
            self.stuck = True

    def stop_stream(self) -> None:
        self._call("stop")

    def close(self) -> None:
        self._call("close")


class TapStream:
    """The `muesli tap` helper as a stream: header first, then 10 ms blocks to on_block."""

    def __init__(self, cmd: list[str], on_block, logger=None, popen=subprocess.Popen):
        self.logger = logger
        self.p = popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0)
        self.header = self._read_header()
        if "error" in self.header:
            self.close()
            raise RuntimeError(self.header["error"])
        self.rate = int(self.header["rate"])
        self.channels = int(self.header.get("channels", 1))
        self._block = (self.rate // 100) * 2 * self.channels
        self._alive = True
        self.on_block = on_block
        threading.Thread(target=self._read_loop, daemon=True, name="tap-reader").start()

    def _read_header(self) -> dict:
        box: dict = {}

        def read():
            try:
                box["line"] = self.p.stdout.readline()
            except Exception as err:
                box["err"] = err
        t = threading.Thread(target=read, daemon=True)
        t.start()
        t.join(TAP_HEADER_TIMEOUT_S)
        line = box.get("line")
        if not line:
            self.close()
            raise RuntimeError("the system-audio tap didn't start" + (f" ({box['err']})" if "err" in box else ""))
        try:
            h = json.loads(line)
        except ValueError:
            self.close()
            raise RuntimeError(f"the system-audio tap said {line[:120]!r}")
        if not isinstance(h, dict) or ("rate" not in h and "error" not in h):
            self.close()
            raise RuntimeError(f"the system-audio tap sent an odd header: {h!r}")
        return h

    def _read_loop(self) -> None:
        buf = b""
        try:
            while True:
                data = self.p.stdout.read(self._block - len(buf))
                if not data:
                    break
                buf += data
                if len(buf) >= self._block:
                    self.on_block(buf)
                    buf = b""
        except (OSError, ValueError):
            pass
        finally:
            self._alive = False

    def is_active(self) -> bool:
        return self._alive and self.p.poll() is None

    def stop_stream(self) -> None:
        pass

    def close(self) -> None:
        self._alive = False
        try:
            if self.p.stdin:
                self.p.stdin.close()          # the helper exits on EOF
        except OSError:
            pass
        try:
            self.p.wait(timeout=2)
        except Exception:
            self.p.kill()
            try:
                self.p.wait(timeout=2)
            except Exception:
                pass


class MacRecorder(Recorder):
    def __init__(self, session_dir, *, audio: AudioState, tap_cmd: list[str], sd=None, tap_popen=subprocess.Popen,
                 **kw):
        super().__init__(session_dir, **kw)
        self.audio = audio
        self.tap_cmd = list(tap_cmd)
        self._sd = sd
        self._tap_popen = tap_popen
        self._audio_stuck = False

    @property
    def sd(self):
        if self._sd is None:
            self._sd = _sd()
        return self._sd

    def start(self) -> dict:
        info = super().start()
        info["bluetooth"] = self.audio.is_bluetooth(self._dev["mic"]["name"])
        return info

    def device_names(self, track: str) -> list[str]:
        if track != "mic":
            return []
        with self._lock:
            return [d["name"] for d in mic_devices(self.sd)]   # as PortAudio saw them at the last open

    def _close_all(self) -> None:
        streams = list(self._streams.values())
        super()._close_all()
        if any(getattr(x, "stuck", False) for x in streams):
            self._audio_stuck = True        # remembered after the streams are dropped

    @property
    def stuck(self) -> bool:
        """A PortAudio call hung: the recording is saved, but this process must restart."""
        return self._audio_stuck or any(getattr(s, "stuck", False) for s in list(self._streams.values()))

    def _open_streams(self, strict: bool) -> dict:
        sd = self.sd
        if not fresh_portaudio(sd):
            self._audio_stuck = True
            raise AudioStuck("the Mac's audio system is stuck")
        self._p = _PortAudio(sd)
        self._dev = {}
        gen = self._gen
        self._fmt[gen] = {}
        failed = {}
        for track in TRACKS:
            try:
                def on_block(data, track=track, gen=gen):
                    self._q.put((track, data, time.perf_counter(), gen))
                if track == "mic":
                    d = find_mic(sd, self.mic_name)
                    rate, ch = int(d["default_samplerate"]), max(1, min(2, int(d["max_input_channels"])))
                    stream = MicStream(sd, d, ch, rate, on_block)
                    name = d["name"]
                else:
                    stream = TapStream(self.tap_cmd, on_block, self.logger, popen=self._tap_popen)
                    rate, ch = stream.rate, stream.channels
                    out = stream.header.get("output") or self.audio.default_output_name() or "default output"
                    name = f"Mac sound via {out}"
                self._fmt[gen][track] = (rate, ch)
                self._streams[track] = stream
                self._dev[track] = {"name": name}
            except Exception as err:
                if isinstance(err, AudioStuck):
                    self._audio_stuck = True
                if strict:
                    raise
                failed[track] = err
        self._ids = self.audio.default_ids()
        self._log("capture open: mic=%r call=%r", *(self._dev.get(t, {}).get("name") for t in TRACKS))
        return failed

    def _monitor_loop(self) -> None:
        while not self._stop.wait(MONITOR_S):
            try:
                output, inp = self.audio.default_ids()
                if self._ids == (None, None):        # muesli.app hadn't reported the defaults at the open
                    self._ids = (output, inp)
                    continue
                # the tap takes all Mac sound, but its aggregate device is clocked by the default output
                if should_reopen(True, self._ids[0], output) or should_reopen(self.mic_name is None, self._ids[1], inp):
                    self._reopen("Mac default device changed")
                    continue
                with self._lock:
                    dead = [t for t, s in self._streams.items() if not s.is_active()]
                if dead:
                    self._reopen(f"stream stopped: {dead}")
            except Exception as err:
                if self.logger:
                    self.logger.error("device monitor: %s", err)
