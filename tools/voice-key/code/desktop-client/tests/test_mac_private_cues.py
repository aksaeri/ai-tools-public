from pathlib import Path

import numpy as np
import soundfile as sf

from voice_key_mac import private_cues
from voice_key_win.overlay import DARK, LIGHT

SOUNDS = Path(__file__).resolve().parents[1] / "sounds"


def test_private_window_is_violet_in_both_modes_and_nothing_else_changes():
    for base, dark in ((LIGHT, False), (DARK, True)):
        p = private_cues.palette(base, dark, True)
        assert p["bg"] != base["bg"] and p["border"] != base["border"]
        assert {k: v for k, v in p.items() if k not in ("bg", "border")} == \
            {k: v for k, v in base.items() if k not in ("bg", "border")}
        assert private_cues.palette(base, dark, False) is base
    assert private_cues.PRIVATE_BG == {"light": ("#D9CCF5", "#9F86D9"), "dark": ("#3D2E6B", "#7A63C4")}, \
        "the pair shared with muesli: change both apps together"


def _pitch(x, sr):
    spec = np.abs(np.fft.rfft(x * np.hanning(len(x))))
    return np.fft.rfftfreq(len(x), 1 / sr)[spec.argmax()]


def test_variant_is_the_same_cue_a_minor_third_lower_and_as_loud(tmp_path):
    sr = 44100
    t = np.arange(int(0.3 * sr)) / sr
    src = tmp_path / "cue.wav"
    sf.write(src, (0.4 * np.sin(2 * np.pi * 880 * t)).astype(np.float32), sr)
    out = private_cues.variant_wav(src, tmp_path / "private" / "cue.wav")
    y, sr2 = sf.read(out)
    assert sr2 == sr
    assert abs(len(y) / len(t) - 1 / private_cues.shift_ratio()) < 0.01, "same rhythm, about 19% slower"
    assert abs(_pitch(y, sr) - 880 * private_cues.shift_ratio()) < 15, "a minor third down"
    assert abs(np.abs(y).max() - 0.4) < 0.02, "no quieter"


def test_every_shipped_cue_has_a_variant(tmp_path):
    for wav in SOUNDS.glob("*.wav"):
        out = private_cues.variant_wav(wav, tmp_path / wav.name)
        assert out.exists() and sf.info(out).duration > sf.info(wav).duration


def test_beeps_keep_their_length_and_drop_a_minor_third():
    f, ms = private_cues.beep_args(300, 250)
    assert ms == 250 and abs(f - 300 * 2 ** (-3 / 12)) < 1e-9


def test_the_private_start_cue_adds_a_rising_chime(tmp_path):
    src = SOUNDS / "record-start.wav"
    out = private_cues.variant_wav(src, tmp_path / "record-start.wav")
    y, sr = sf.read(out, always_2d=True)
    tail = y[-int(2 * private_cues.CHIME_NOTE_S * sr):, 0]
    half = len(tail) // 2
    assert abs(_pitch(tail[:half], sr) - 659.3) < 20 and abs(_pitch(tail[half:], sr) - 987.8) < 20
    other = private_cues.variant_wav(SOUNDS / "record-stop.wav", tmp_path / "record-stop.wav")
    assert sf.info(other).duration < sf.info(SOUNDS / "record-stop.wav").duration * 1.25, "only the start cue gets it"
