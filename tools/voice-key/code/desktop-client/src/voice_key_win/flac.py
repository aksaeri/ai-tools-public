import io


def encode_flac(pcm, samplerate: int = 16000) -> bytes:
    import soundfile as sf  # deferred: keeps import cheap for non-audio tests

    buf = io.BytesIO()
    sf.write(buf, pcm, samplerate, format="FLAC", subtype="PCM_16")
    return buf.getvalue()
