import pytest
from voice_key_win.hotkey import parse_hotkey

MOD_NOREPEAT = 0x4000

def test_default_hotkey():
    mods, vk = parse_hotkey("ctrl+shift+;")
    assert mods == 0x2 | 0x4 | MOD_NOREPEAT
    assert vk == 0xBA

def test_letter_and_fkey():
    assert parse_hotkey("ctrl+alt+v") == (0x2 | 0x1 | MOD_NOREPEAT, ord("V"))
    assert parse_hotkey("win+f9") == (0x8 | MOD_NOREPEAT, 0x70 + 8)

def test_case_and_spaces():
    assert parse_hotkey(" Ctrl + Shift + ; ") == parse_hotkey("ctrl+shift+;")

def test_rejects_junk():
    with pytest.raises(ValueError):
        parse_hotkey("ctrl+shift")          # no key
    with pytest.raises(ValueError):
        parse_hotkey("ctrl+shift+banana")   # unknown key
    with pytest.raises(ValueError):
        parse_hotkey("")
