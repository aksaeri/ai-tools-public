import json, logging
from pathlib import Path
from voice_key_win import config

def _logger():
    return logging.getLogger("test")

def test_load_missing_file_creates_defaults(tmp_path):
    p = tmp_path / "config.json"
    cfg = config.load(p, _logger())
    assert cfg["endpoint"] == "http://127.0.0.1:8093"
    assert cfg["hotkey"] == "ctrl+shift+;"
    assert cfg["max_recording_seconds"] == 600
    assert p.exists()
    assert json.loads(p.read_text())["endpoint"] == cfg["endpoint"]

def test_unknown_keys_preserved(tmp_path):
    p = tmp_path / "config.json"
    p.write_text(json.dumps({"endpoint": "http://x/voice", "my_note": "keep me"}))
    cfg = config.load(p, _logger())
    assert cfg["my_note"] == "keep me"
    config.save(p, cfg)
    assert json.loads(p.read_text())["my_note"] == "keep me"

def test_wrong_type_falls_back(tmp_path, caplog):
    p = tmp_path / "config.json"
    p.write_text(json.dumps({"max_recording_seconds": "five minutes"}))
    with caplog.at_level(logging.WARNING):
        cfg = config.load(p, logging.getLogger("test"))
    assert cfg["max_recording_seconds"] == 600
    assert "max_recording_seconds" in caplog.text

def test_corrupt_json_falls_back(tmp_path, caplog):
    p = tmp_path / "config.json"
    p.write_text("{not json")
    with caplog.at_level(logging.WARNING):
        cfg = config.load(p, logging.getLogger("test"))
    assert cfg["endpoint"] == config.DEFAULTS["endpoint"]

def test_home_env_override(tmp_path, monkeypatch):
    monkeypatch.setenv("VOICE_KEY_HOME", str(tmp_path / "vkw"))
    assert config.home() == tmp_path / "vkw"

def test_device_name_string_survives_roundtrip(tmp_path, caplog):
    p = tmp_path / "config.json"
    p.write_text(json.dumps({"device_name": "USB Microphone"}))
    with caplog.at_level(logging.WARNING):
        cfg = config.load(p, logging.getLogger("test"))
    assert cfg["device_name"] == "USB Microphone"
    assert "device_name" not in caplog.text
    config.save(p, cfg)
    assert json.loads(p.read_text())["device_name"] == "USB Microphone"

def test_device_name_invalid_type_falls_back(tmp_path, caplog):
    p = tmp_path / "config.json"
    p.write_text(json.dumps({"device_name": 3}))
    with caplog.at_level(logging.WARNING):
        cfg = config.load(p, logging.getLogger("test"))
    assert cfg["device_name"] is None
    assert "device_name" in caplog.text

def test_health_poll_seconds_zero_falls_back(tmp_path, caplog):
    p = tmp_path / "config.json"
    p.write_text(json.dumps({"health_poll_seconds": 0}))
    with caplog.at_level(logging.WARNING):
        cfg = config.load(p, logging.getLogger("test"))
    assert cfg["health_poll_seconds"] == 30
    assert "health_poll_seconds" in caplog.text

def test_sound_events_bad_value_dropped(tmp_path, caplog):
    p = tmp_path / "config.json"
    p.write_text(json.dumps({"sound_events": {"error": "not a list or dict", "recovered": [["beep", 1, 2]]}}))
    with caplog.at_level(logging.WARNING):
        cfg = config.load(p, logging.getLogger("test"))
    assert "error" not in cfg["sound_events"]
    assert cfg["sound_events"]["recovered"] == [["beep", 1, 2]]
    assert "sound_events.error" in caplog.text

def test_clipboard_gap_default(tmp_path):
    cfg = config.load(tmp_path / "config.json", _logger())
    assert cfg["clipboard_gap_seconds"] == 0.3

def test_clipboard_gap_accepts_int_and_float(tmp_path, caplog):
    # JSON has no int/float distinction a person would notice: "2" and
    # "0.5" must both be taken as seconds, not rejected as the wrong type
    for given in (2, 0.5):
        p = tmp_path / f"config-{given}.json"
        p.write_text(json.dumps({"clipboard_gap_seconds": given}))
        with caplog.at_level(logging.WARNING):
            cfg = config.load(p, logging.getLogger("test"))
        assert cfg["clipboard_gap_seconds"] == given
    assert "clipboard_gap_seconds" not in caplog.text

def test_clipboard_gap_rejects_zero_bool_and_string(tmp_path, caplog):
    for given in (0, -1, True, "1"):
        p = tmp_path / "config.json"
        p.write_text(json.dumps({"clipboard_gap_seconds": given}))
        caplog.clear()
        with caplog.at_level(logging.WARNING):
            cfg = config.load(p, logging.getLogger("test"))
        assert cfg["clipboard_gap_seconds"] == 0.3, given
        assert "clipboard_gap_seconds" in caplog.text


def test_old_default_cap_moves_to_the_new_one(tmp_path, caplog):
    import json as _json
    path = tmp_path / "config.json"
    path.write_text(_json.dumps({"max_recording_seconds": 300, "clipboard_gap_seconds": 1.0}))
    cfg = config.load(path, logging.getLogger("t"))
    assert cfg["max_recording_seconds"] == 600
    assert cfg["clipboard_gap_seconds"] == 0.3


def test_a_chosen_cap_is_kept(tmp_path):
    import json as _json
    path = tmp_path / "config.json"
    path.write_text(_json.dumps({"max_recording_seconds": 240, "clipboard_gap_seconds": 0.5}))
    cfg = config.load(path, logging.getLogger("t"))
    assert cfg["max_recording_seconds"] == 240
    assert cfg["clipboard_gap_seconds"] == 0.5


def test_recording_window_on_by_default(tmp_path):
    cfg = config.load(tmp_path / "config.json", logging.getLogger("t"))
    assert cfg["show_window"] is True
