"""The real Python child (mac/main.py) against a fake muesli.app: start up,
record a dry run from the shortcut, stop with the double press, quit from
the menu. sounddevice and the tap helper are fakes; everything else is real."""
import json
import os
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path

FAKE_SD = textwrap.dedent('''
    import threading, time
    _devs = [{"name": "MacBook Air Microphone", "max_input_channels": 1, "default_samplerate": 16000.0}]
    class default:
        device = (0, 0)
    def _terminate(): pass
    def _initialize(): pass
    def query_devices(kind=None):
        if kind == "input":
            return dict(_devs[0], index=0)
        return [dict(d, index=i) for i, d in enumerate(_devs)]
    class RawInputStream:
        def __init__(self, callback, blocksize, channels, **kw):
            self.cb, self.n, self.ch, self.active = callback, blocksize, channels, False
        def start(self):
            self.active = True
            def run():
                while self.active:
                    self.cb(b"\\x10\\x27" * self.n * self.ch, self.n, None, None)
                    time.sleep(0.01)
            threading.Thread(target=run, daemon=True).start()
        def stop(self): self.active = False
        def close(self): self.active = False
''')

FAKE_TAP = textwrap.dedent('''\
    #!{python}
    import json, sys, threading, time
    assert sys.argv[1:] == ["tap"], sys.argv
    out = sys.stdout.buffer
    out.write((json.dumps({{"rate": 16000, "channels": 1, "output": "MacBook Air Speakers"}}) + "\\n").encode())
    out.flush()
    def pump():
        while True:
            try:
                out.write(b"\\xd0\\x07" * 160); out.flush()
            except Exception:
                return
            time.sleep(0.01)
    threading.Thread(target=pump, daemon=True).start()
    sys.stdin.read()
''')

LAUNCH = ("import ctypes.util, httpx, numpy, soundfile, PIL.Image, sys; sys.platform = 'darwin'; "
          "from muesli_win.mac.main import main; raise SystemExit(main(dry_run=True))")


class FakeHost:
    def __init__(self, p):
        self.p, self.msgs, self.cv = p, [], threading.Condition()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.p.stdout:
            m = json.loads(line)
            if m["t"] == "hotkeys":
                self.send({"t": "result", "id": m["id"], "failed": []})
            with self.cv:
                self.msgs.append(m)
                self.cv.notify_all()

    def send(self, m):
        self.p.stdin.write((json.dumps(m) + "\n").encode())
        self.p.stdin.flush()

    def wait_for(self, pred, timeout=10):
        deadline = time.time() + timeout
        with self.cv:
            while True:
                for m in self.msgs:
                    if pred(m):
                        return m
                left = deadline - time.time()
                if left <= 0:
                    raise AssertionError(f"timed out; got {[m['t'] for m in self.msgs]}")
                self.cv.wait(left)


def test_dry_run_recording_end_to_end(tmp_path):
    fake = tmp_path / "fakes"
    fake.mkdir()
    (fake / "sounddevice.py").write_text(FAKE_SD)
    tap = tmp_path / "muesli"
    tap.write_text(FAKE_TAP.format(python=sys.executable))
    tap.chmod(0o755)
    home = tmp_path / "home"
    env = dict(os.environ, MUESLI_HOME=str(home), MUESLI_DATA=str(home), MUESLI_EXE=str(tap),
               PYTHONPATH=str(fake), PYTHONUNBUFFERED="1")
    p = subprocess.Popen([sys.executable, "-c", LAUNCH], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=open(tmp_path / "stderr.txt", "wb"), env=env, cwd=Path(__file__).parents[1])
    try:
        host = FakeHost(p)
        host.send({"t": "audio", "default_input": {"uid": "mic", "name": "MacBook Air Microphone"},
                   "default_output": {"uid": "spk", "name": "MacBook Air Speakers"},
                   "devices": [{"name": "MacBook Air Microphone", "bluetooth": False}]})
        host.wait_for(lambda m: m["t"] == "hello" and m["dry_run"] is True)
        host.wait_for(lambda m: m["t"] == "hotkeys" and m["bind"] == {"record": "ctrl+alt+r", "pause": "ctrl+alt+p"})
        host.wait_for(lambda m: m["t"] == "tray" and "icon" in m and m["template"] is True)

        host.send({"t": "hotkey", "name": "record"})
        host.wait_for(lambda m: m["t"] == "show")
        host.wait_for(lambda m: m["t"] == "render" and m["m"]["status"] == "Recording"
                      and m["m"]["meters"]["mic"] > 0 and m["m"]["meters"]["call"] > 0)
        host.send({"t": "name_query", "seq": 1, "text": "Mina Okafor"})
        s = host.wait_for(lambda m: m["t"] == "suggestions" and m["seq"] == 1)
        assert s["items"][0]["new"] is True
        host.send({"t": "name_pick", "seq": 1, "index": 0})
        host.wait_for(lambda m: m["t"] == "render" and m["has_people"] is True)

        host.send({"t": "hotkey", "name": "record"})
        host.wait_for(lambda m: m["t"] == "render" and m["m"]["stop_label"] == "Stop?")
        host.send({"t": "hotkey", "name": "record"})
        saved = host.wait_for(lambda m: m["t"] == "notify" and m["title"].startswith("Saved"))
        assert saved["body"] == "Dry run: not uploaded." and saved["expire_s"] == 120
        host.wait_for(lambda m: m["t"] == "hide")

        host.send({"t": "menu", "id": "quit"})
        host.wait_for(lambda m: m["t"] == "quit")
        assert p.wait(10) == 0
    finally:
        if p.poll() is None:
            p.kill()
    sessions = list((home / "sessions").iterdir())
    assert len(sessions) == 1
    manifest = json.loads((sessions[0] / "session.json").read_text())
    assert manifest["mic_device"] == "MacBook Air Microphone"
    assert manifest["call_device"] == "Mac sound via MacBook Air Speakers"
    assert [x["name"] for x in manifest["people"]] == ["Mina Okafor"]
    assert list((sessions[0] / "mic").glob("*.flac")) and list((sessions[0] / "call").glob("*.flac"))
    log = (home / "muesli.log").read_text()
    assert "muesli-mac 0.1.0 started (dry run)" in log


def test_eof_from_the_app_saves_and_exits(tmp_path):
    fake = tmp_path / "fakes"
    fake.mkdir()
    (fake / "sounddevice.py").write_text(FAKE_SD)
    tap = tmp_path / "muesli"
    tap.write_text(FAKE_TAP.format(python=sys.executable))
    tap.chmod(0o755)
    home = tmp_path / "home"
    env = dict(os.environ, MUESLI_HOME=str(home), MUESLI_DATA=str(home), MUESLI_EXE=str(tap),
               PYTHONPATH=str(fake))
    p = subprocess.Popen([sys.executable, "-c", LAUNCH], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, env=env, cwd=Path(__file__).parents[1])
    host = FakeHost(p)
    host.wait_for(lambda m: m["t"] == "tray")
    host.send({"t": "hotkey", "name": "record"})
    host.wait_for(lambda m: m["t"] == "show")
    time.sleep(0.5)
    p.stdin.close()                          # muesli.app crashed or quit without asking
    assert p.wait(10) == 0
    manifest = json.loads(next((home / "sessions").iterdir()).joinpath("session.json").read_text())
    assert manifest.get("stopped_at")
