"""Device names and choices. The top half is pure and tested on Linux;
everything that touches PortAudio or COM imports inside its function."""
import numpy as np


def is_handsfree(name: str | None) -> bool:
    """Bluetooth headsets drop to the hands-free profile (16 kHz, gated) when
    their mic is opened; Windows names those endpoints '... Hands-Free ...'."""
    n = (name or "").lower()
    return "hands-free" in n or "hands free" in n


def base_name(name: str) -> str:
    return name.split(" (")[0].strip()


def match_name(names: list[str], wanted: str | None) -> str | None:
    if wanted is None:
        return None
    for n in names:
        if n == wanted:
            return n
    for n in names:
        if base_name(n) == base_name(wanted):
            return n
    return None


def loopback_for(output_name: str, loopback_names: list[str]) -> str | None:
    for lb in loopback_names:
        if output_name in lb:
            return lb
    return None


def should_reopen(follow_default: bool, opened_id: str | None, current_id: str | None) -> bool:
    return follow_default and current_id is not None and current_id != opened_id


REOPEN_RETRY_S, REOPEN_GIVE_UP_S = 2.0, 30.0


def reopen_action(failed, elapsed_s: float, give_up_s: float = REOPEN_GIVE_UP_S) -> str:
    """After one attempt at reopening both tracks: 'done'; 'retry' (again in
    REOPEN_RETRY_S); 'give_up' when the mic stayed down for give_up_s (stop the
    recording); 'mic_only' when only the call side did (keep the mic recording;
    the widget's silent-call warning shows the gap)."""
    if not failed:
        return "done"
    if elapsed_s < give_up_s:
        return "retry"
    return "give_up" if "mic" in failed else "mic_only"


def reported_changes(old: dict, new: dict, picked: str | None = None) -> list[str]:
    """Tracks a reopen should log in device_changes: those now on a different
    device, plus the one the user picked (even if it's the device already open)."""
    return [t for t, name in new.items() if name != old.get(t) or t == picked]


def downmix_int16(buf: bytes, channels: int) -> np.ndarray:
    x = np.frombuffer(buf, dtype="<i2")
    if channels <= 1:
        return x.astype(np.int16)
    return x.reshape(-1, channels).mean(axis=1).astype(np.int16)


# ---- Windows only below: PortAudio (PyAudioWPatch) and Core Audio (pycaw) ----

def wasapi_devices(p) -> list[dict]:
    import pyaudiowpatch as pyaudio
    api = p.get_host_api_info_by_type(pyaudio.paWASAPI)["index"]
    out = []
    for i in range(p.get_device_count()):
        d = p.get_device_info_by_index(i)
        if d["hostApi"] == api:
            out.append(d)
    return out


def mic_names(p) -> list[str]:
    return [d["name"] for d in wasapi_devices(p) if d["maxInputChannels"] > 0 and not d.get("isLoopbackDevice")]


def output_names(p) -> list[str]:
    return [d["name"] for d in wasapi_devices(p) if d["maxOutputChannels"] > 0]


def find_mic(p, wanted: str | None) -> dict:
    import pyaudiowpatch as pyaudio
    mics = [d for d in wasapi_devices(p) if d["maxInputChannels"] > 0 and not d.get("isLoopbackDevice")]
    name = match_name([d["name"] for d in mics], wanted)
    if name:
        return next(d for d in mics if d["name"] == name)
    return p.get_device_info_by_index(p.get_host_api_info_by_type(pyaudio.paWASAPI)["defaultInputDevice"])


def find_loopback(p, output_name: str | None) -> dict:
    import pyaudiowpatch as pyaudio
    devs = wasapi_devices(p)
    lbs = [d for d in devs if d.get("isLoopbackDevice")]
    outs = [d["name"] for d in devs if d["maxOutputChannels"] > 0]
    chosen = match_name(outs, output_name)
    if chosen is None:
        spk = p.get_device_info_by_index(p.get_host_api_info_by_type(pyaudio.paWASAPI)["defaultOutputDevice"])
        if spk.get("isLoopbackDevice"):
            return spk
        chosen = spk["name"]
    lb = loopback_for(chosen, [d["name"] for d in lbs])
    if lb is None:
        raise RuntimeError(f"no loopback device for {chosen!r}")
    return next(d for d in lbs if d["name"] == lb)


def default_endpoint_ids() -> tuple[str | None, str | None]:
    """IDs of the Windows default output and mic (console role). Cheap enough
    to poll every 2 s without touching PortAudio."""
    try:
        from pycaw.pycaw import AudioUtilities
        enum = AudioUtilities.GetDeviceEnumerator()
        render = enum.GetDefaultAudioEndpoint(0, 0).GetId()     # eRender, eConsole
        capture = enum.GetDefaultAudioEndpoint(1, 0).GetId()    # eCapture, eConsole
        return render, capture
    except Exception:
        return None, None
