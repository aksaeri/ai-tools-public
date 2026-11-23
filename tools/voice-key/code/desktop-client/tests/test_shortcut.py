from voice_key_win.shortcut import main, spec


def test_spec_runs_run_vbs_through_wscript_with_the_app_icon():
    s = spec("C:\\proj\\voice-key-win", "C:\\Users\\you\\AppData\\Roaming\\voice-key-win\\voice-key.ico")
    assert s["target"].endswith("wscript.exe")
    assert "run.vbs" in s["arguments"] and s["arguments"].startswith('"')
    assert s["working_dir"].endswith("voice-key-win")
    assert s["icon"].endswith("voice-key.ico,0")


def test_main_refuses_off_windows(capsys, monkeypatch):
    # forced, not the host's: on the Windows test PC the real platform is win32 and the
    # dry run (correctly) succeeds
    monkeypatch.setattr("sys.platform", "linux")
    assert main(["--dry-run"]) == 1
    assert "Windows" in capsys.readouterr().out
