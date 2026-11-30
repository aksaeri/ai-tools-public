import json
import logging

from muesli_win import config

log = logging.getLogger("t")


def test_load_missing_file_writes_defaults(tmp_path):
    p = tmp_path / "config.json"
    cfg = config.load(p, log)
    assert cfg == config.DEFAULTS
    assert json.loads(p.read_text()) == config.DEFAULTS


def test_invalid_values_fall_back_and_unknown_keys_survive(tmp_path):
    p = tmp_path / "config.json"
    p.write_text(json.dumps({"hotkey_record": 5, "silence_dbfs": "loud", "warn_after_s": 0,
                             "mic_name": "OBSBOT", "widget_pos": [10, 20], "extra": 1}))
    cfg = config.load(p, log)
    assert cfg["hotkey_record"] == config.DEFAULTS["hotkey_record"]
    assert cfg["silence_dbfs"] == config.DEFAULTS["silence_dbfs"]
    assert cfg["warn_after_s"] == config.DEFAULTS["warn_after_s"]
    assert cfg["mic_name"] == "OBSBOT"
    assert cfg["widget_pos"] == [10, 20]
    assert cfg["extra"] == 1


def test_bad_widget_pos_dropped(tmp_path):
    p = tmp_path / "config.json"
    p.write_text(json.dumps({"widget_pos": ["a", 1]}))
    assert config.load(p, log)["widget_pos"] is None


def test_garbage_file_uses_defaults(tmp_path):
    p = tmp_path / "config.json"
    p.write_text("{not json")
    assert config.load(p, log) == config.DEFAULTS


def test_home_and_data_dir_overrides(monkeypatch, tmp_path):
    monkeypatch.setenv("MUESLI_HOME", str(tmp_path / "h"))
    monkeypatch.setenv("MUESLI_DATA", str(tmp_path / "d"))
    assert config.home() == tmp_path / "h"
    assert config.data_dir() == tmp_path / "d"
