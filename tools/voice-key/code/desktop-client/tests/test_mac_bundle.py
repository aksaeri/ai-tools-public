import os
import plistlib
import shutil
import signal
import stat
import subprocess
import time
from pathlib import Path

import pytest

from voice_key_mac import bundle


def _build(tmp_path, **kw):
    repo = tmp_path / "my projects" / "voice-key-mac"   # a space, as in "Application Support"
    repo.mkdir(parents=True, exist_ok=True)
    python = repo / ".venv" / "bin" / "python"
    return bundle.build(tmp_path / "Applications", repo, python, "0.2.0", say=lambda *_: None, **kw), repo, python


def test_info_plist_asks_for_the_microphone_and_keeps_out_of_the_dock(tmp_path):
    app, _, _ = _build(tmp_path)
    assert app.name == "Voice Key.app"
    info = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
    assert info["CFBundleIdentifier"] == "com.aksaeri.voicekey"
    assert info["CFBundleExecutable"] == "voice-key"
    assert info["CFBundlePackageType"] == "APPL"
    assert info["LSUIElement"] is True, "menu bar only: no Dock icon, as Windows has no taskbar button"
    assert "microphone" in info["NSMicrophoneUsageDescription"].lower()
    assert info["CFBundleShortVersionString"] == "0.2.0"
    assert info["LSMinimumSystemVersion"] == "13.0"


needs_cc = pytest.mark.skipif(shutil.which("cc") is None, reason="needs a C compiler")


def _fake_python(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/bash\n" + body)
    path.chmod(0o755)
    return path


@needs_cc
def test_the_compiled_launcher_runs_python_as_a_child_in_the_repo(tmp_path):
    # A child, not exec: macOS checks the microphone permission against the
    # responsible process, and only a launcher that stays the app's own
    # compiled executable keeps that permission on "Voice Key".
    repo = tmp_path / "my \"odd\" projects" / "voice-key-mac"   # spaces and quotes
    repo.mkdir(parents=True)
    py = _fake_python(repo / ".venv" / "bin" / "python",
                      'echo "cwd=$PWD args=$* parent=$PPID"; exit 7\n')
    app = bundle.build(tmp_path / "Applications", repo, py, "0.2.0", say=lambda *_: None)
    exe = app / "Contents" / "MacOS" / "voice-key"
    assert exe.read_bytes()[:2] != b"#!", "the launcher must be compiled, not a script"
    r = subprocess.run([str(exe), "--flag"], capture_output=True, text=True)
    assert r.returncode == 7, "the child's exit status comes back out"
    out = r.stdout.strip()
    assert out.startswith(f"cwd={repo} args=-m voice_key_mac --flag parent=")


@needs_cc
def test_the_launcher_passes_a_quit_signal_on_to_python(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    marker = tmp_path / "got-term"
    py = _fake_python(repo / "py", f'trap "touch {marker}; exit 0" TERM\nwhile true; do sleep 0.05; done\n')
    app = bundle.build(tmp_path / "A", repo, py, "0.2.0", say=lambda *_: None)
    proc = subprocess.Popen([str(app / "Contents" / "MacOS" / "voice-key")])
    time.sleep(0.4)
    proc.send_signal(signal.SIGTERM)
    assert proc.wait(timeout=5) == 0
    assert marker.exists(), "Python must get the TERM a logout sends the app"


def test_without_a_compiler_it_falls_back_to_a_script_and_says_why(tmp_path):
    said = []
    repo = tmp_path / "repo"
    repo.mkdir()
    py = _fake_python(repo / "py", 'echo "cwd=$PWD args=$*"\n')
    app = bundle.build(tmp_path / "A", repo, py, "0.2.0", cc=None, say=said.append)
    exe = app / "Contents" / "MacOS" / "voice-key"
    assert exe.read_text().startswith("#!/bin/bash\n") and exe.stat().st_mode & stat.S_IXUSR
    assert any("Command Line Tools" in s for s in said)
    out = subprocess.run([str(exe)], capture_output=True, text=True, check=True).stdout.strip()
    assert out == f"cwd={repo} args=-m voice_key_mac"


def test_c_strings_are_escaped():
    assert bundle.c_string('a "b" \\c') == '"a \\"b\\" \\\\c"'


def test_an_icon_is_written_for_the_installer_to_convert(tmp_path):
    app, _, _ = _build(tmp_path)
    png = app / "Contents" / "Resources" / "voice-key.png"
    assert png.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    info = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
    assert info["CFBundleIconFile"] == "voice-key"


def test_rebuilding_replaces_our_own_app(tmp_path):
    app, _, _ = _build(tmp_path)
    (app / "Contents" / "stale").write_text("old")
    app2, _, _ = _build(tmp_path)
    assert app2 == app and not (app / "Contents" / "stale").exists()


def test_it_refuses_to_replace_an_app_that_is_not_ours(tmp_path):
    other = tmp_path / "Applications" / "Voice Key.app" / "Contents"
    other.mkdir(parents=True)
    (other / "Info.plist").write_bytes(plistlib.dumps({"CFBundleIdentifier": "com.example.other"}))
    with pytest.raises(bundle.BundleError, match="not Voice Key"):
        _build(tmp_path)
    assert plistlib.loads((other / "Info.plist").read_bytes())["CFBundleIdentifier"] == "com.example.other"


def test_dry_run_says_what_it_would_do_and_writes_nothing(tmp_path):
    said = []
    repo = tmp_path / "repo"
    repo.mkdir()
    app = bundle.build(tmp_path / "Applications", repo, repo / ".venv/bin/python", "0.2.0",
                       dry_run=True, say=said.append)
    assert not (tmp_path / "Applications").exists()
    assert app == tmp_path / "Applications" / "Voice Key.app"
    assert any("Info.plist" in s for s in said) and any("voice-key" in s for s in said)


def test_cli_dry_run(tmp_path, capsys):
    rc = bundle.main(["--dest", str(tmp_path / "A"), "--dry-run"])
    assert rc == 0
    assert "Voice Key.app" in capsys.readouterr().out
    assert not (tmp_path / "A").exists()


def test_another_app_can_pass_its_own_name_id_module_and_plist_keys(tmp_path):
    # muesli reuses this file for its call recorder, which also needs the
    # system-audio permission string.
    repo = tmp_path / "muesli"
    repo.mkdir()
    app = bundle.build(tmp_path / "A", repo, repo / ".venv/bin/python", "1.0", name="Muesli",
                       bundle_id="com.aksaeri.muesli", executable="muesli", module="muesli_client",
                       extra_plist={"NSAudioCaptureUsageDescription": "the other side of a call"},
                       icon_png=None, say=lambda *_: None)
    info = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
    assert app.name == "Muesli.app" and info["CFBundleExecutable"] == "muesli"
    assert info["NSAudioCaptureUsageDescription"] == "the other side of a call"
    assert "CFBundleIconFile" not in info and not (app / "Contents" / "Resources").exists()
    assert b"muesli_client" in (app / "Contents" / "MacOS" / "muesli").read_bytes()


needs_libpython = pytest.mark.skipif(bundle.find_libpython() is None, reason="needs a shared libpython")


@needs_cc
@needs_libpython
def test_the_embedding_launcher_runs_the_venv_python_inside_the_app(tmp_path):
    # Python runs in the launcher's own process, so macOS credits the menu
    # bar item, notifications and the microphone to Voice Key, not Python.
    import sys
    repo = tmp_path / "my projects" / "voice-key-mac"
    repo.mkdir(parents=True)
    (repo / "probe.py").write_text(
        "import os, sys, PIL\n"
        "print(os.getpid(), os.getcwd(), sys.executable, sys.prefix != sys.base_prefix, sys.argv[1:], sep='|')\n"
        "raise SystemExit(5)\n")
    venv_python = Path(sys.prefix) / "bin" / "python"      # this test run's venv
    app = bundle.build(tmp_path / "A", repo, venv_python, "0.2.0", module="probe",
                       libpython=bundle.find_libpython(), say=lambda *_: None)
    exe = app / "Contents" / "MacOS" / "voice-key"
    proc = subprocess.Popen([str(exe), "--flag"], stdout=subprocess.PIPE, text=True)
    out, _ = proc.communicate(timeout=30)
    assert proc.returncode == 5, "Python's exit status is the app's"
    pid, cwd, executable, in_venv, args = out.strip().split("|")
    assert int(pid) == proc.pid, "Python must run in the app's own process, not a child"
    assert cwd == str(repo)
    assert executable == str(venv_python)
    assert in_venv == "True", "the venv's packages (PIL here) must be importable"
    assert args == "['--flag']"


def test_the_dry_run_says_whether_python_runs_inside_the_app(tmp_path):
    said = []
    bundle.build(tmp_path / "A", tmp_path, tmp_path / "py", "0.2.0", libpython=Path("/x/libpython3.12.dylib"),
                 dry_run=True, say=said.append)
    assert any("inside the app (/x/libpython3.12.dylib)" in s for s in said)


def test_the_default_icon_comes_as_icns_with_every_size(tmp_path):
    from PIL import Image
    app, _, _ = _build(tmp_path)
    icns = app / "Contents" / "Resources" / "voice-key.icns"
    sizes = {s[0] * s[2] for s in Image.open(icns).info["sizes"]}
    assert {32, 64, 256, 512, 1024} <= sizes   # sizes in px; macOS scales for the rest
