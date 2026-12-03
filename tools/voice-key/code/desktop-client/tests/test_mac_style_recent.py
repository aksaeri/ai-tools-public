import json

from voice_key_mac import style
from voice_key_win import recent


def test_mac_window_uses_system_red_and_green_and_the_private_violet():
    light = style.mac_palette(False, False)
    assert (light["rec"], light["level"]) == ("#FF3B30", "#34C759") and light["bg"] == "#f9f9f9"
    dark_private = style.mac_palette(True, True)
    assert (dark_private["rec"], dark_private["level"], dark_private["bg"]) == ("#FF453A", "#30D158", "#3D2E6B")


def test_status_line_is_sentence_case_without_the_app_name():
    assert style.status_line(False, None, True, 0, None) == "Ready"
    assert style.status_line(False, None, False, 2, None) == "Server unreachable · 2 queued"
    assert style.status_line(True, "ready", False, 0, None) == "Private: ready"
    assert style.status_line(True, "loading", True, 0, "taken") == "Shortcut problem: taken"


def test_recent_keeps_the_newest_five_privately(tmp_path):
    store = recent.RecentStore(tmp_path / "recent.json")
    for i in range(7):
        store.add(f"dictation {i}", at=1000 + i)
    items = store.items()
    assert [r["text"] for r in items] == [f"dictation {i}" for i in (6, 5, 4, 3, 2)]
    assert (tmp_path / "recent.json").stat().st_mode & 0o777 == 0o600
    store.add("   ")
    assert len(store.items()) == 5, "nothing empty is kept"


def test_recent_survives_a_damaged_file(tmp_path):
    p = tmp_path / "recent.json"
    p.write_text("{not json")
    store = recent.RecentStore(p)
    assert store.items() == []
    store.add("fine")
    assert json.loads(p.read_text())[0]["text"] == "fine"


def test_recent_label_is_short_with_the_time():
    item = {"at": 0, "text": "This is a long dictation " * 5}
    lab = recent.label(item)
    assert " · This is a long dictation" in lab and lab.endswith("…") and len(lab) <= 52
