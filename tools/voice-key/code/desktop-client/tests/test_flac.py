import io
import numpy as np
import soundfile as sf
from voice_key_win.flac import encode_flac

def test_encode_flac_lossless_roundtrip():
    rng = np.random.default_rng(42)
    pcm = (rng.standard_normal(16000 * 3) * 3000).astype(np.int16)
    data = encode_flac(pcm)
    assert data[:4] == b"fLaC"
    back, sr = sf.read(io.BytesIO(data), dtype="int16")
    assert sr == 16000 and np.array_equal(pcm, back)

def test_encode_flac_empty_returns_empty_bytes():
    # soundfile writes nothing (not even a header) for zero samples; callers
    # guard before encoding (see app._stop_and_transcribe), this documents it
    assert encode_flac(np.zeros(0, dtype=np.int16)) == b""
