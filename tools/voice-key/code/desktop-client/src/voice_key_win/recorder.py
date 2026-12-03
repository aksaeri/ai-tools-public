import sys
import threading
import time

SAMPLERATE = 16000


def _wasapi_api_index():
    """Index of the WASAPI host API, or None (non-Windows, old PortAudio)."""
    import sounddevice as sd

    for i, api in enumerate(sd.query_hostapis()):
        if "WASAPI" in api["name"]:
            return i
    return None


def _query_devices() -> list[dict]:
    # Pin to WASAPI where it exists: MME truncates names to 31 chars and
    # WDM-KS adds Stereo Mix / loopback noise (measured on the Windows test PC).
    import sounddevice as sd

    api = _wasapi_api_index()
    out = []
    for i, d in enumerate(sd.query_devices()):
        if api is not None and d["hostapi"] != api:
            continue
        d = dict(d)
        d["index"] = i
        out.append(d)
    return out


def list_input_devices() -> list[str]:
    seen, names = set(), []
    for d in _query_devices():
        if d["max_input_channels"] > 0 and d["name"] not in seen:
            seen.add(d["name"])
            names.append(d["name"])
    return names


# Device indices are unstable even at rest: the Windows test PC observed the same WASAPI
# device at index 14, then 11, within minutes with no hardware touched. Never
# persist or cache an index — enumerate fresh and re-match by name on every
# start(), which is what Recorder.start() below does.
def _base(name: str) -> str:
    """Stable part of a device name: Windows renumbers the parenthetical on
    USB replug ("(8- ...)" -> "(9- ...)") and host APIs spell it differently."""
    return name.split(" (")[0].strip()


def match_device(devices: list[dict], wanted: str | None):
    if wanted is None:
        return None
    inputs = [d for d in devices if d["max_input_channels"] > 0]
    for d in inputs:
        if d["name"] == wanted:
            return d["index"]
    for d in inputs:
        if _base(d["name"]) == _base(wanted):
            return d["index"]
    raise LookupError(f"input device {wanted!r} not found")


def default_input_index(hostapis, api_index):
    """Default input of the given host API, or None (PortAudio's own default)."""
    if api_index is None:
        return None
    dev = hostapis[api_index].get("default_input_device", -1)
    return dev if isinstance(dev, int) and dev >= 0 else None


def _refresh_portaudio(sd) -> None:
    """Rebuild PortAudio's device snapshot.

    PortAudio enumerates devices once, at Pa_Initialize (sounddevice runs it
    at import), and query_devices()/query_hostapis() forever return that
    frozen snapshot — so "re-enumerate on every start()" was only re-reading
    stale data. A webcam mic re-enumerating on sleep/wake or replug leaves
    the snapshot pointing at dead endpoints; opening one fails with -9999
    WDM-KS ERROR_NOT_FOUND (observed on the Windows test PC: an aged process failed
    three times while a fresh interpreter opened the same device).

    Re-init must NEVER run while a stream is open — it would kill the live
    capture — so it is called only from Recorder.start(), which the app
    state machine guarantees runs with no active stream. list_input_devices()
    deliberately does NOT refresh (the tray can rebuild its menu during a
    recording); the picker therefore shows topology changes only after the
    next dictation or restart, which is the accepted trade.

    Each step swallows failure independently: a stale list beats no
    recording, and initialize must be attempted even if terminate failed.
    """
    try:
        sd._terminate()
    except Exception:
        pass
    try:
        sd._initialize()
    except Exception:
        pass


# How long a stop, a start or a warm-up may take before the audio system is
# treated as stuck. On a MacBook Air (4 Dec 2026) Pa_StopStream deadlocked
# inside CoreAudio (AudioDeviceStop waiting on the HAL mutex while PortAudio's
# startStopCallback, on the IO thread, waited on the AudioUnit's lock): stop()
# never returned, every later hotkey press queued behind it, and the
# recording was saved only by attaching a debugger.
AUDIO_TIMEOUT_S = 4.0


class AudioStuck(RuntimeError):
    """The audio system hung; this process can't safely use it again."""


def _bounded(fn, timeout: float) -> bool:
    """Run fn on a daemon thread; True if it finished within [timeout].
    A native call that never returns then strands only that thread."""
    done = threading.Event()

    def run():
        try:
            fn()
        except Exception:
            pass
        finally:
            done.set()
    threading.Thread(target=run, daemon=True, name="audio-call").start()
    return done.wait(timeout)


class Recorder:
    def __init__(self):
        self._stream = None
        self._blocks: list = []
        self._t0 = 0.0
        self.level_dbfs = -120.0  # latest block's loudness, for the window's meter
        # PortAudio isn't thread-safe: start(), stop() and warm_up() take turns
        self._lock = threading.Lock()
        self.stuck = False        # set when a PortAudio call hung (see AUDIO_TIMEOUT_S)

    def warm_up(self, sd=None) -> float | None:
        """Open the default input *without starting it*, close it, and return
        the seconds that took; None if skipped (a recording is open, or
        start() holds the lock).

        On macOS the first open after the audio system has been idle costs
        ~2 s (a MacBook Air M5, 30 Nov: open-only 1.88 s, then open+start 0.03 s; the
        warmth is system-wide). Doing that here, in the background, keeps it
        off the first dictation. No audio is captured: the stream never starts.
        """
        if sd is None:
            import sounddevice as sd
        if self.stuck or not self._lock.acquire(blocking=False):
            return None
        try:
            if self._stream is not None:
                return None
            t = time.monotonic()

            def open_close():
                sd.InputStream(samplerate=SAMPLERATE, channels=1, dtype="int16").close()
            if not _bounded(open_close, AUDIO_TIMEOUT_S):
                self.stuck = True
                return None
            return time.monotonic() - t
        finally:
            self._lock.release()

    def start(self, device_name: str | None) -> str:
        if self.stuck:
            raise AudioStuck("the audio system is stuck; quit and reopen Voice Key")
        with self._lock:
            box = {}

            def run():
                try:
                    box["label"] = self._start(device_name)
                except BaseException as err:     # noqa: BLE001 - handed back below
                    box["err"] = err
            if not _bounded(run, AUDIO_TIMEOUT_S):
                self.stuck = True
                raise AudioStuck("the microphone didn't start; quit and reopen Voice Key")
            if "err" in box:
                raise box["err"]
            return box["label"]

    def _start(self, device_name: str | None) -> str:
        import sounddevice as sd

        if sys.platform == "win32":
            # Windows only (stale WDM-KS endpoints, below). On macOS a full
            # Pa_Terminate/Pa_Initialize per recording isn't needed, and is
            # more churn inside CoreAudio than a dictation should cause.
            _refresh_portaudio(sd)
        devices = _query_devices()
        index = match_device(devices, device_name)  # LookupError → caller handles
        label = device_name if index is not None else "default"
        self._blocks = []
        self.level_dbfs = -120.0
        from .overlay import rms_dbfs

        def cb(indata, frames, t, status):
            self._blocks.append(indata.copy())
            try:
                self.level_dbfs = rms_dbfs(indata)
            except Exception:
                pass  # the meter is a nicety; capture must never fail for it

        api = _wasapi_api_index()
        if index is None:
            # device=None would bypass the WASAPI pinning and hand PortAudio's MME
            # default to a WASAPI-configured stream (-9984 on device). Resolve the
            # default through the same host API everything else uses.
            index = default_input_index(sd.query_hostapis(), api)
        # WASAPI endpoints run 48 kHz natively; auto_convert lets the shared-
        # mode stream hand us 16 kHz. Verified on-device in Task 11.
        extra = sd.WasapiSettings(auto_convert=True) if (api is not None and index is not None) else None
        self._stream = sd.InputStream(
            samplerate=SAMPLERATE, channels=1, dtype="int16",
            device=index, callback=cb, extra_settings=extra,
        )
        self._stream.start()
        self._t0 = time.monotonic()
        return label

    def seconds(self) -> float:
        return time.monotonic() - self._t0 if self._stream else 0.0

    def stop(self):
        import numpy as np

        with self._lock:
            # The audio is taken first, so a stop that hangs can't hold it hostage.
            stream, self._stream = self._stream, None
            blocks, self._blocks = self._blocks, []

            def finish():
                stream.stop()
                stream.close()
            if stream is not None and not _bounded(finish, AUDIO_TIMEOUT_S):
                self.stuck = True       # the stranded stop thread keeps CoreAudio's lock
        if not blocks:
            return np.zeros(0, dtype=np.int16)
        return np.concatenate(blocks).reshape(-1)
