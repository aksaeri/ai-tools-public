"""Offline acoustic echo cancellation with the WebRTC audio processing module."""
import numpy as np


def _i16(x: np.ndarray) -> np.ndarray:
    return (np.clip(x, -1.0, 1.0) * 32767).astype("<i2")


def cancel_echo(mic: np.ndarray, ref: np.ndarray, sr: int = 16000, ref_lead_ms: int = 50) -> np.ndarray:
    """Remove ref's echo from mic. AEC3 finds the echo delay itself but needs the
    reference to arrive before its echo, so ref is advanced by ref_lead_ms to
    absorb timeline errors that would put the echo slightly ahead of it."""
    from aec_audio_processing import AudioProcessor

    ap = AudioProcessor(enable_aec=True, enable_ns=False, enable_agc=False, enable_vad=False)
    ap.set_stream_format(sr, 1, sr, 1)
    ap.set_reverse_stream_format(sr, 1)
    fs = ap.get_frame_size()

    n = len(mic)
    padded = (n + fs - 1) // fs * fs
    m = np.zeros(padded, dtype=np.float32); m[:n] = mic
    lead = int(ref_lead_ms * sr / 1000)
    adv = ref[lead:]
    r = np.zeros(padded, dtype=np.float32); r[: min(len(adv), padded)] = adv[:padded]
    M, R = _i16(m), _i16(r)

    out = np.empty(padded, dtype="<i2")
    for i in range(0, padded, fs):
        ap.process_reverse_stream(R[i:i + fs].tobytes())
        out[i:i + fs] = np.frombuffer(ap.process_stream(M[i:i + fs].tobytes()), dtype="<i2")
    return (out[:n].astype(np.float32) / 32767.0)
