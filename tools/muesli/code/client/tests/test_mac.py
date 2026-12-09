"""The Mac shell against a fake muesli.app: everything but the Swift side."""
import io
import json
import logging
import os
import sys
import threading
import time

import numpy as np
import pytest

from muesli_win import config
from muesli_win.app import MuesliApp
from muesli_win.mac import main as mac_main
from muesli_win.mac.capture import AudioState, MacRecorder, TapStream, find_mic, list_devices
from muesli_win.mac.channel import Channel, HostGone
from muesli_win.mac.hotkeys import MacHotkeys, format_mac, taken_message
from muesli_win.mac.toasts import MacToaster
from muesli_win.mac.tray import MacTray, menu_items
from muesli_win.mac.ui import MacUi
from muesli_win.people import People, Suggestion

from test_app import FakeApi, FakeRecorder, FakeUploader, Notes as FakeNotifier

log = logging.getLogger("t")


class FakeChannel:
    def __init__(self, results=None):
        self.sent, self.requests = [], []
        self.results = results or {}

    def send(self, msg):
        self.sent.append(msg)

    def request(self, msg, timeout=5.0):
        self.requests.append(msg)
        r = self.results.get(msg["t"])
        if isinstance(r, Exception):
            raise r
        return r or {}

    def of(self, t):
        return [m for m in self.sent if m["t"] == t]


# -- channel -------------------------------------------------------------------

class Pipe:
    """A blocking line source the test feeds."""

    def __init__(self):
        self.lines, self.cv, self.closed = [], threading.Condition(), False

    def feed(self, obj):
        with self.cv:
            self.lines.append((json.dumps(obj) + "\n").encode())
            self.cv.notify_all()

    def close(self):
        with self.cv:
            self.closed = True
            self.cv.notify_all()

    def __iter__(self):
        while True:
            with self.cv:
                while not self.lines and not self.closed:
                    self.cv.wait()
                if not self.lines:
                    return
                line = self.lines.pop(0)
            yield line


def test_channel_events_results_and_eof():
    rd, out, events, eof = Pipe(), io.BytesIO(), [], threading.Event()
    ch = Channel(rd, out, on_event=events.append, on_eof=eof.set, logger=log)
    ch.start()
    ch.send({"t": "show", "pos": None})
    assert json.loads(out.getvalue().splitlines()[0]) == {"t": "show", "pos": None}

    def answer():
        for _ in range(100):
            lines = out.getvalue().splitlines()
            if len(lines) > 1:
                rid = json.loads(lines[1])["id"]
                rd.feed({"t": "result", "id": rid, "yes": True})
                return
            time.sleep(0.01)
    threading.Thread(target=answer).start()
    assert ch.request({"t": "confirm", "text": "?"})["yes"] is True
    rd.feed({"t": "click", "what": "pause"})
    rd.close()
    assert eof.wait(2)
    assert events == [{"t": "click", "what": "pause"}]
    with pytest.raises(HostGone):
        ch.request({"t": "confirm", "text": "?"})


def test_channel_request_waiting_when_the_app_quits_raises():
    rd, out = Pipe(), io.BytesIO()
    ch = Channel(rd, out, on_event=lambda e: None, on_eof=lambda: None)
    ch.start()
    threading.Timer(0.1, rd.close).start()
    with pytest.raises(HostGone):
        ch.request({"t": "hotkeys", "bind": {}}, timeout=2)


# -- the app wired to the Mac UI ------------------------------------------------

@pytest.fixture
def mac(tmp_path):
    cfg = dict(config.DEFAULTS)
    ch = FakeChannel()
    ui = MacUi(ch, log, list_devices=lambda track: ["Built-in Mic", "AirPods"] if track == "mic" else [])
    people = People(tmp_path / "cache.json", tmp_path / "recents.json")
    people.update_from_server({"people": [{"id": "p1", "name": "Hugo Lindqvist", "aliases": []},
                                          {"id": "p2", "name": "Rafael Diaz", "aliases": []}]})
    t = [1000.0]
    notifier = FakeNotifier()
    app = MuesliApp(cfg, log, sessions_root=tmp_path / "sessions",
                    recorder_factory=lambda d, **kw: FakeRecorder(d, **kw), uploader=FakeUploader(), people=people,
                    api=FakeApi(), notifier=notifier, ui=ui, clock=lambda: t[0], spawn=lambda fn, *a: None)
    ui.attach(app)
    return {"app": app, "ui": ui, "ch": ch, "t": t, "notifier": notifier}


def drain(ui):
    while not ui._q.empty():
        ui.run_once(0)


def test_start_shows_the_window_and_renders_changes_only(mac):
    app, ui, ch = mac["app"], mac["ui"], mac["ch"]
    app.start()
    assert ch.of("show") == [{"t": "show", "pos": None}]
    n = len(ch.of("render"))
    assert n >= 1 and ch.of("render")[-1]["m"]["status"] == "Recording"
    app._render()
    assert len(ch.of("render")) == n                  # nothing changed, nothing sent
    mac["t"][0] += 2
    app.tick()
    assert ch.of("render")[-1]["m"]["elapsed"] == "0:02"


def test_window_clicks_reach_the_controller(mac):
    app, ui = mac["app"], mac["ui"]
    app.start()
    ui.handle({"t": "click", "what": "pause"})
    assert app.state == "paused"
    ui.handle({"t": "click", "what": "pause"})
    ui.handle({"t": "click", "what": "primary"})
    assert app.model()["stop_label"] == "Stop?"
    ui.handle({"t": "click", "what": "primary"})
    assert app.state == "idle"


def test_close_hides_and_the_menu_offers_show_window(mac):
    app, ui, ch = mac["app"], mac["ui"], mac["ch"]
    app.start()
    ui.handle({"t": "click", "what": "close"})
    assert ch.sent[-1]["t"] == "hide" or ch.of("hide")
    assert not app.widget_visible
    ids = [i.get("id") for i in menu_items(app, {"review": None, "failed": False})]
    assert "show" in ids and "pause" in ids


def test_name_box_query_and_pick_adds_the_person(mac):
    app, ui, ch = mac["app"], mac["ui"], mac["ch"]
    app.start()
    ui.handle({"t": "name_query", "seq": 3, "text": "hug"})
    s = ch.of("suggestions")[-1]
    assert s["seq"] == 3 and s["items"][0]["name"] == "Hugo Lindqvist"
    ui.handle({"t": "name_pick", "seq": 2, "index": 0})                      # stale list: ignored
    assert app.session.manifest["people"] == []
    ui.handle({"t": "name_query", "seq": 4, "text": "hug"})
    ui.handle({"t": "name_pick", "seq": 4, "index": 0})
    assert [p["name"] for p in app.session.manifest["people"]] == ["Hugo Lindqvist"]
    assert ch.of("render")[-1]["has_people"] is True
    assert ch.of("render")[-1]["m"]["chips"] == "Hugo L."


def test_device_menu_lists_and_pick_is_remembered(mac):
    app, ui, ch = mac["app"], mac["ui"], mac["ch"]
    ui.handle({"t": "device_menu_open", "track": "mic"})
    m = ch.of("device_menu")[-1]
    assert m["names"] == ["Built-in Mic", "AirPods"] and m["default_label"] == "System default" and m["current"] is None
    ui.handle({"t": "device_pick", "track": "mic", "name": "AirPods"})
    assert app.cfg["mic_name"] == "AirPods"
    ui.handle({"t": "device_menu_open", "track": "call"})
    assert ch.of("device_menu")[-1]["names"] == [] and ch.of("device_menu")[-1]["default_label"] == "All sound on this Mac"


def test_moved_saves_the_position(mac):
    saved = []
    mac["app"].save_cfg = saved.append
    mac["ui"].handle({"t": "moved", "x": 900.0, "y": 40})
    assert mac["app"].cfg["widget_pos"] == [900, 40] and saved


def test_settings_save_error_then_success_and_cancel_resumes(mac):
    ui, ch = mac["ui"], mac["ch"]
    calls = []
    ui.open_settings(lambda r, p: "taken" if r == "ctrl+alt+x" else None,
                     suspend=lambda: calls.append("suspend"), resume=lambda: calls.append("resume"))
    assert ch.of("settings")[-1]["record"] == "ctrl+alt+r" and calls == ["suspend"]
    ui.handle({"t": "settings_save", "record": "ctrl+alt+x", "pause": "ctrl+alt+p"})
    assert ch.of("settings_result")[-1]["error"] == "taken"
    ui.handle({"t": "settings_save", "record": "ctrl+alt+y", "pause": "ctrl+alt+p"})
    assert ch.of("settings_result")[-1]["error"] is None
    ui.handle({"t": "settings_closed", "saved": True})
    assert calls == ["suspend"]
    ui.open_settings(lambda r, p: None, suspend=lambda: calls.append("suspend"), resume=lambda: calls.append("resume"))
    ui.handle({"t": "settings_closed", "saved": False})
    assert calls == ["suspend", "suspend", "resume"]


def test_hotkey_events(mac):
    app, ui = mac["app"], mac["ui"]
    ui.handle({"t": "hotkey", "name": "record"})
    assert app.state == "recording"
    ui.handle({"t": "hotkey", "name": "pause"})
    assert app.state == "paused"


def test_loop_runs_timers_and_posted_tasks():
    t = [0.0]
    ui = MacUi(FakeChannel(), log, list_devices=lambda tr: [], clock=lambda: t[0])
    hits = []
    ui.every(200, lambda: hits.append("tick"))
    ui.post(hits.append, "task")
    ui.run_once(0)
    assert hits == ["task"]
    t[0] = 0.25
    ui.run_once(0)
    assert hits == ["task", "tick"]


# -- menu bar ---------------------------------------------------------------------

def test_menu_items_follow_the_shared_mac_order(mac):
    app = mac["app"]
    idle = [i.get("id") for i in menu_items(app, {"review": None, "failed": False})]
    assert idle == ["status", None, "record", "show", "mic", None, "settings", None, "quit"]
    labels = {i.get("id"): i.get("label") for i in menu_items(app, {"review": None, "failed": False})}
    assert labels["record"] == "Record ⌃⌥R" and labels["quit"] == "Quit muesli" and labels["settings"] == "Settings…"
    review = {"id": "S1", "title": "Hugo L.", "review_url": "http://x/r"}
    items = menu_items(app, {"review": review, "failed": True})
    labels = [i.get("label") for i in items]
    assert "Review: Hugo L." in labels and "File as is" in labels and "Last call: transcription failed" in labels
    app.start()
    rec = [i.get("label") for i in menu_items(app, {"review": None, "failed": False})]
    assert rec[:5] == ["Recording", None, "Pause ⌃⌥P", "Stop and save", "Discard recording…"]


def test_microphone_submenu(mac):
    app = mac["app"]
    mic = next(i for i in menu_items(app, {"review": None, "failed": False}, ["MacBook Air Microphone", "AirPods"])
               if i.get("id") == "mic")
    assert [(x["label"], x["checked"]) for x in mic["submenu"]] == [
        ("System default", True), ("MacBook Air Microphone", False), ("AirPods", False)]
    app.cfg["mic_name"] = "AirPods"
    mic = next(i for i in menu_items(app, {"review": None, "failed": False}, ["AirPods"]) if i.get("id") == "mic")
    assert [x["checked"] for x in mic["submenu"]] == [False, True]


def test_tray_sends_the_icon_only_when_the_state_changes(mac, tmp_path):
    app, ch = mac["app"], mac["ch"]
    opened = []
    up = FakeUploader()
    up.sessions = lambda: []
    tray = MacTray(app, mac["ui"], up, tmp_path / "muesli.log", lambda: None, ch,
                   opener=lambda *a: opened.append(a))
    tray.update()
    first = ch.of("tray")[-1]
    assert first["template"] is True and first["icon"] and first["tooltip"] == "muesli: Ready to record"
    n = len(ch.of("tray"))
    tray.update()
    assert len(ch.of("tray")) == n
    app.tray_update = tray.update
    app.start()
    last = ch.of("tray")[-1]
    assert last["template"] is False and "icon" in last
    tray.clicked("mic:AirPods")
    assert app.cfg["mic_name"] == "AirPods"
    tray.clicked("mic:")
    assert app.cfg["mic_name"] is None
    tray.settings_action("log")
    tray.settings_action("config")
    assert opened == [("-t", str(tmp_path / "muesli.log")), ("-t", str(tmp_path / "config.json"))]
    tray.clicked("stop")
    assert app.state == "idle"


# -- notifications and shortcuts ----------------------------------------------------

def test_toasts_saved_expires_and_ready_has_buttons():
    ch = FakeChannel()
    t = MacToaster(ch, log)
    opened, filed = [], []

    class A:
        review = opened.append
        file_as_is = filed.append
    t.attach(A)
    t.saved("Saved, 3 min", "Transcribing now.", sid="S1")
    assert ch.sent[-1]["expire_s"] == 120 and ch.sent[-1]["id"] == "S1"
    t.ready("S1", "Hugo L.", "http://x/r")
    r = ch.sent[-1]
    assert r["id"] == "S1" and r["buttons"] == [["Review", "review=S1"], ["File as is", "file=S1"]]
    assert r["default"] == "review=S1"
    t.activated("review=S1")
    t.activated("file=S1")
    assert opened == ["http://x/r"] and filed == ["S1"]


def test_format_mac():
    assert format_mac("ctrl+alt+r") == "⌃⌥R"
    assert format_mac("win+shift+ctrl+f5") == "⌃⇧⌘F5"
    assert taken_message({"record": "ctrl+alt+r"}, ["record"]) == "⌃⌥R is used by another app"


def test_hotkeys_bind_reports_failures():
    ch = FakeChannel({"hotkeys": {"failed": ["pause"]}})
    hk = MacHotkeys(ch, log)
    errs = []
    hk.on_error = lambda n, m: errs.append((n, m))
    cfg = dict(config.DEFAULTS)
    hk.start(cfg)
    assert ch.requests[-1]["bind"] == {"record": "ctrl+alt+r", "pause": "ctrl+alt+p"}
    assert errs == [("pause", "Shortcut ⌃⌥P is used by another app. Change it in Settings.")]
    assert hk.rebind(cfg) == "⌃⌥P is used by another app"
    hk.suspend()
    assert ch.sent[-1] == {"t": "unbind_hotkeys"}


def test_hotkeys_without_an_answer_count_as_failed():
    hk = MacHotkeys(FakeChannel({"hotkeys": TimeoutError("no answer")}), log)
    assert hk.bind(dict(config.DEFAULTS)) == ["record", "pause"]


# -- routing and paths -----------------------------------------------------------------

def test_route_stores_audio_at_once_and_posts_the_rest():
    posted = []

    class Ui:
        def post(self, fn, *a):
            posted.append((fn, a))
        handle = object()
    audio = AudioState()

    class Tray:
        clicked = object()
        settings_action = object()

    class Toaster:
        activated = object()
    ui = Ui()
    mac_main.route({"t": "audio", "default_output": {"uid": "o", "name": "Speakers"}}, ui=ui, audio=audio,
                   tray=Tray, toaster=Toaster)
    assert audio.default_ids() == ("o", None) and posted == []
    mac_main.route({"t": "menu", "id": "quit"}, ui=ui, audio=audio, tray=Tray, toaster=Toaster)
    mac_main.route({"t": "notification", "arg": "file=S"}, ui=ui, audio=audio, tray=Tray, toaster=Toaster)
    mac_main.route({"t": "click", "what": "pause"}, ui=ui, audio=audio, tray=Tray, toaster=Toaster)
    mac_main.route({"t": "settings_action", "what": "log"}, ui=ui, audio=audio, tray=Tray, toaster=Toaster)
    assert posted == [(Tray.clicked, ("quit",)), (Toaster.activated, ("file=S",)),
                      (Ui.handle, ({"t": "click", "what": "pause"},)), (Tray.settings_action, ("log",))]


def test_mac_paths_and_device_info(monkeypatch, tmp_path):
    from muesli_win.api import device_info          # import before faking the platform (httpx reads it at import)
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.delenv("MUESLI_HOME", raising=False)
    monkeypatch.delenv("MUESLI_DATA", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    assert config.home() == tmp_path / "Library" / "Application Support" / "muesli"
    assert config.data_dir() == config.home()
    assert device_info("0.1.0").startswith("muesli-mac/0.1.0 ")


def test_mac_main_refuses_without_muesli_app(monkeypatch):
    monkeypatch.delenv("MUESLI_EXE", raising=False)
    assert mac_main.main() == 1


# -- capture -------------------------------------------------------------------------------

def test_audio_state_bluetooth_by_transport():
    a = AudioState()
    a.update({"t": "audio", "devices": [{"name": "AirPods Pro", "bluetooth": True}, {"name": "MacBook Air Microphone"}]})
    assert a.is_bluetooth("AirPods Pro") and not a.is_bluetooth("MacBook Air Microphone") and not a.is_bluetooth(None)


class FakeSdStream:
    def __init__(self, callback, blocksize, **kw):
        self.cb, self.blocksize, self.kw = callback, blocksize, kw
        self.active = False

    def start(self):
        self.active = True

    def stop(self):
        self.active = False

    def close(self):
        self.active = False

    def push(self, n):
        self.cb(np.full(n * self.kw["channels"], 1000, dtype="<i2").tobytes(), n, None, None)


class FakeSd:
    def __init__(self, devices, default_in=0):
        self.devices, self.default_in = devices, default_in
        self.streams, self.inits = [], 0

        class Default:
            device = (default_in, 1)
        self.default = Default

    def _terminate(self):
        pass

    def _initialize(self):
        self.inits += 1

    def query_devices(self, kind=None):
        if kind == "input":
            return dict(self.devices[self.default_in], index=self.default_in)
        return [dict(d, index=i) for i, d in enumerate(self.devices)]

    def RawInputStream(self, **kw):
        s = FakeSdStream(**kw)
        self.streams.append(s)
        return s


DEVS = [{"name": "MacBook Air Microphone", "max_input_channels": 1, "default_samplerate": 48000.0},
        {"name": "MacBook Air Speakers", "max_input_channels": 0, "default_samplerate": 48000.0},
        {"name": "AirPods Pro", "max_input_channels": 1, "default_samplerate": 24000.0}]

TAP_SCRIPT = r"""
import json, sys, time
sys.stdout.buffer.write((json.dumps({"rate": 16000, "channels": 1, "output": "MacBook Air Speakers"}) + "\n").encode())
sys.stdout.buffer.flush()
block = (2000).to_bytes(2, "little", signed=True) * 160
for _ in range(%d):
    sys.stdout.buffer.write(block)
    sys.stdout.buffer.flush()
    time.sleep(0.002)
sys.stdin.read()
"""


def tap_cmd(tmp_path, blocks=50, script=None):
    p = tmp_path / "tap.py"
    p.write_text(script or TAP_SCRIPT % blocks)
    return [sys.executable, str(p)]


def test_find_mic_by_name_or_default():
    sd = FakeSd(DEVS)
    assert find_mic(sd, "AirPods Pro")["index"] == 2
    assert find_mic(sd, None)["name"] == "MacBook Air Microphone"
    assert list_devices("mic", sd) == ["MacBook Air Microphone", "AirPods Pro"] and list_devices("call", sd) == []


def test_tap_stream_header_and_blocks(tmp_path):
    got = []
    s = TapStream(tap_cmd(tmp_path, blocks=10), got.append)
    assert s.rate == 16000 and s.header["output"] == "MacBook Air Speakers"
    deadline = time.time() + 3
    while len(got) < 10 and time.time() < deadline:
        time.sleep(0.01)
    assert len(got) == 10 and all(len(b) == 320 for b in got)
    assert s.is_active()
    s.close()
    assert not s.is_active()


def test_tap_stream_error_header_raises(tmp_path):
    script = 'import json,sys; print(json.dumps({"error": "no tap: permission"}), flush=True)'
    with pytest.raises(RuntimeError, match="no tap"):
        TapStream(tap_cmd(tmp_path, script=script), lambda b: None)


def test_tap_stream_that_dies_silently_raises(tmp_path):
    with pytest.raises(RuntimeError, match="didn't start"):
        TapStream(tap_cmd(tmp_path, script="import sys; sys.exit(3)"), lambda b: None)


def make_recorder(tmp_path, sd, cmd, audio=None, changes=None, errors=None):
    audio = audio or AudioState()
    return MacRecorder(tmp_path / "S", audio=audio, tap_cmd=cmd, sd=sd, mic_name=None, call_name=None,
                       chunk_seconds=60, on_level=lambda *a: None,
                       on_device_change=lambda *a: (changes if changes is not None else []).append(a),
                       on_error=(errors if errors is not None else []).append, logger=log)


def test_recorder_writes_both_tracks(tmp_path):
    sd = FakeSd(DEVS)
    audio = AudioState()
    audio.update({"devices": [{"name": "MacBook Air Microphone", "bluetooth": False}],
                  "default_output": {"uid": "spk", "name": "MacBook Air Speakers"},
                  "default_input": {"uid": "mic", "name": "MacBook Air Microphone"}})
    r = make_recorder(tmp_path, sd, tap_cmd(tmp_path, blocks=100), audio=audio)
    info = r.start()
    assert info["mic_device"] == "MacBook Air Microphone"
    assert info["call_device"] == "Mac sound via MacBook Air Speakers" and info["bluetooth"] is False
    for _ in range(100):
        sd.streams[-1].push(480)
    time.sleep(0.5)
    r.stop()
    import soundfile as sf
    mic, rate = sf.read(tmp_path / "S" / "mic" / "0000.flac", dtype="int16")
    assert rate == 48000 and len(mic) == 48000 and mic[0] == 1000
    call, crate = sf.read(tmp_path / "S" / "call" / "0000.flac", dtype="int16")
    assert crate == 16000 and len(call) == 16000 and call[0] == 2000


def test_recorder_bluetooth_mic(tmp_path):
    sd = FakeSd(DEVS, default_in=2)
    audio = AudioState()
    audio.update({"devices": [{"name": "AirPods Pro", "bluetooth": True}]})
    r = make_recorder(tmp_path, sd, tap_cmd(tmp_path), audio=audio)
    assert r.start()["bluetooth"] is True
    r.stop()


def test_recorder_reopens_when_the_default_output_changes(tmp_path, monkeypatch):
    import muesli_win.mac.capture as cap
    monkeypatch.setattr(cap, "MONITOR_S", 0.05)
    sd = FakeSd(DEVS)
    audio = AudioState()
    audio.update({"default_output": {"uid": "spk", "name": "MacBook Air Speakers"},
                  "default_input": {"uid": "mic", "name": "MacBook Air Microphone"}})
    changes = []
    r = make_recorder(tmp_path, sd, tap_cmd(tmp_path, blocks=5), audio=audio, changes=changes)
    r.start()
    opened = len(sd.streams)
    audio.update({"default_output": {"uid": "hp", "name": "Headphones"},
                  "default_input": {"uid": "mic", "name": "MacBook Air Microphone"}})
    deadline = time.time() + 3
    while len(sd.streams) == opened and time.time() < deadline:
        time.sleep(0.02)
    r.stop()
    assert len(sd.streams) > opened
    assert r._ids == ("hp", "mic")


def test_recorder_start_fails_cleanly_when_the_tap_fails(tmp_path):
    sd = FakeSd(DEVS)
    script = 'import json; print(json.dumps({"error": "tap refused"}), flush=True)'
    r = make_recorder(tmp_path, sd, tap_cmd(tmp_path, script=script))
    with pytest.raises(RuntimeError, match="tap refused"):
        r.start()
    assert all(not s.active for s in sd.streams)        # the mic isn't left open


def test_mac_recording_icon_is_the_system_red():
    import base64, io
    from PIL import Image
    from muesli_win.mac.tray import icon_png
    img = Image.open(io.BytesIO(base64.b64decode(icon_png("rec")))).convert("RGBA")
    px = max(img.getdata(), key=lambda p: p[3])
    assert px[:3] == (0xFF, 0x3B, 0x30)
