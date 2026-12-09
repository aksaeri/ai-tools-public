import json
import logging
from datetime import datetime, timedelta, timezone

import pytest

from muesli_win.app import MuesliApp, saved_text
from muesli_win.config import DEFAULTS
from muesli_win.people import People, Suggestion
from muesli_win.session import Session

log = logging.getLogger("t")
T = datetime(2026, 10, 14, 10, 0, tzinfo=timezone(timedelta(hours=11)))


class FakeRecorder:
    fail = None

    def __init__(self, d, **kw):
        self.dir, self.kw = d, kw
        self.paused, self.switched, self.stopped, self.t = [], [], False, 1000.0

    def start(self):
        if FakeRecorder.fail:
            raise RuntimeError(FakeRecorder.fail)
        (self.dir / "mic").mkdir(parents=True, exist_ok=True)
        return {"mic_device": "OBSBOT", "call_device": "Speakers [Loopback]", "t0": self.t, "bluetooth": False}

    def now(self):
        return self.t

    def set_paused(self, p):
        self.paused.append(p)

    def switch(self, track, name):
        self.switched.append((track, name))

    def stop(self):
        self.stopped = True
        return self.t + 5


class FakeUi:
    def __init__(self):
        self.shown = self.hidden = self.homed = 0
        self.model = None

    def move_home(self):
        self.homed += 1

    def post(self, fn, *a):
        fn(*a)

    def show_widget(self):
        self.shown += 1

    def hide_widget(self):
        self.hidden += 1

    def render(self, model):
        self.model = model

    def quit(self):
        pass


class Notes:
    def __init__(self):
        self.saved_calls, self.ready_calls, self.messages = [], [], []

    def saved(self, title, body, sid=None):
        self.saved_calls.append((title, body))
        self.saved_sids = getattr(self, "saved_sids", []) + [sid]

    def ready(self, sid, title, url):
        self.ready_calls.append((sid, title, url))

    def message(self, title, body):
        self.messages.append((title, body))


class FakeUploader:
    healthy = True

    def __init__(self):
        self.steps = 0

    def pending_seconds(self):
        return 0.0

    def step(self):
        self.steps += 1


class FakeApi:
    def __init__(self):
        self.filed = []

    def people(self):
        return {"people": [{"id": "hugo-lindqvist", "name": "Hugo Lindqvist", "aliases": []}], "recent": []}

    def file_as_is(self, sid):
        self.filed.append(sid)
        return 202


@pytest.fixture
def env(tmp_path):
    now = [0.0]
    recs, saved_cfgs, opened = [], [], []
    FakeRecorder.fail = None

    def factory(d, **kw):
        r = FakeRecorder(d, **kw)
        recs.append(r)
        return r

    ui, notes, up, api = FakeUi(), Notes(), FakeUploader(), FakeApi()
    answers = []
    people = People(tmp_path / "cache.json", tmp_path / "recents.json")
    app = MuesliApp(dict(DEFAULTS), log, sessions_root=tmp_path / "sessions", recorder_factory=factory,
                    uploader=up, people=people, api=api, notifier=notes, ui=ui,
                    save_cfg=lambda c: saved_cfgs.append(dict(c)), open_url=opened.append,
                    clock=lambda: now[0], wall=lambda: T + timedelta(seconds=now[0]),
                    spawn=lambda fn, *a: fn(*a), confirm=lambda text: answers.pop(0))
    return {"answers": answers, "app": app, "now": now, "recs": recs, "ui": ui, "notes": notes, "up": up, "api": api,
            "people": people, "cfgs": saved_cfgs, "opened": opened, "root": tmp_path / "sessions"}


def advance(env, seconds, step=1.0, mic=None, call=None):
    end = env["now"][0] + seconds
    while env["now"][0] < end:
        env["now"][0] = min(end, env["now"][0] + step)
        if mic is not None:
            env["app"].on_level("mic", mic, 0.0)
        if call is not None:
            env["app"].on_level("call", call, 0.0)
        env["app"].tick()
        if env["app"].state == "idle":
            return


def test_record_hotkey_starts_recording_and_writes_manifest(env):
    app = env["app"]
    app.record_hotkey()
    assert app.state == "recording" and env["ui"].shown == 1
    m = json.loads((app.session.dir / "session.json").read_text())
    assert m["mic_device"] == "OBSBOT" and m["t0"] == 1000.0 and m["started_at"] == "2026-10-14T10:00:00+11:00"
    assert env["recs"][0].kw["chunk_seconds"] == 60.0


def test_hotkey_once_does_not_stop_when_widget_hidden(env):
    app = env["app"]
    app.record_hotkey()
    app.widget_hidden()
    advance(env, 10, mic=-30, call=-30)
    app.record_hotkey()
    assert app.state == "recording" and app.model()["stop_label"] == "Stop?"
    advance(env, 3.5, mic=-30, call=-30)
    assert app.model()["stop_label"] == ""
    app.record_hotkey()
    assert app.state == "recording"
    advance(env, 1, mic=-30, call=-30)
    app.record_hotkey()
    assert app.state == "idle" and env["recs"][0].stopped


def test_stop_button_twice_stops_and_says_saved(env):
    app = env["app"]
    app.start()
    sess_dir = app.session.dir
    advance(env, 25 * 60, step=5, mic=-30, call=-30)
    app.press_stop()
    app.press_stop()
    assert app.state == "idle" and env["ui"].hidden == 1
    assert env["notes"].saved_calls == [("Saved, 25 min", "Transcribing now.")]
    s = Session.load(sess_dir)
    assert s.manifest["stop_reason"] == "user" and s.local.get("stopped") is True
    assert env["up"].steps == 1


def test_pause_excludes_time_and_zeroes_meters(env):
    app = env["app"]
    app.start()
    advance(env, 60, mic=-20, call=-20)
    assert app.model()["meters"]["mic"] == 5
    app.pause_hotkey()
    assert app.state == "paused" and env["recs"][0].paused == [True]
    advance(env, 600, step=10, mic=-20, call=-20)
    mdl = app.model()
    assert mdl["status"] == "Paused" and mdl["meters"] == {"mic": 0, "call": 0} and mdl["elapsed"] == "1:00"
    app.toggle_pause()
    assert app.session.manifest["pauses"] == [{"start_t": 1000.0, "end_t": 1000.0}]
    assert app.state == "recording" and env["recs"][0].paused == [True, False]


def test_autostop_after_15_minutes_of_silence(env):
    app = env["app"]
    app.start()
    advance(env, 1000, step=5)                 # no level callbacks at all: both sides silent
    assert app.state == "idle"
    title, body = env["notes"].saved_calls[0]
    assert title == "Stopped after 15 min of silence" and body == "Saved, 15 min. Transcribing now."


def test_call_silent_warning_line_and_tray_colour(env):
    app = env["app"]
    app.start()
    advance(env, 125, mic=-30)
    assert app.model()["line"] == ("No sound from the call for 2 min", "warn")
    assert app.model()["warn_side"] == "call" and app.tray_icon_state() == "warn"
    advance(env, 1, mic=-30, call=-30)
    assert app.model()["line"] == ("", "") and app.tray_icon_state() == "rec"


def test_add_person_goes_to_manifest_and_recents(env):
    app = env["app"]
    app.start()
    app.add_person(Suggestion("Hugo Lindqvist", "hugo-lindqvist"))
    assert app.session.manifest["people"] == [{"id": "hugo-lindqvist", "name": "Hugo Lindqvist", "added_t": 1000.0}]
    assert env["people"].recents()[0]["name"] == "Hugo Lindqvist"
    assert app.model()["chips"] == "Hugo L."


def test_capture_error_stops_with_error_reason(env):
    app = env["app"]
    app.start()
    sess_dir = app.session.dir
    advance(env, 120, mic=-30, call=-30)
    env["recs"][0].kw["on_error"]("Microphone disconnected")
    assert app.state == "idle"
    assert Session.load(sess_dir).manifest["stop_reason"] == "error"
    assert env["notes"].saved_calls == [("Recording stopped by a problem",
                                         "Microphone disconnected. Saved, 2 min. Transcribing now.")]


def test_start_failure_leaves_idle_and_says_why(env):
    FakeRecorder.fail = "No microphone found"
    app = env["app"]
    app.start()
    assert app.state == "idle" and app.session is None
    assert env["notes"].messages == [("Couldn't start recording", "No microphone found")]
    assert not env["root"].exists() or not any(env["root"].iterdir())


def test_ready_toast_and_file_as_is_and_review(env):
    app = env["app"]
    app.on_ready("S1", None, "https://h/muesli/review/S1")
    assert env["notes"].ready_calls == [("S1", "Your call", "https://h/muesli/review/S1")]
    app.file_as_is("S1")
    assert env["api"].filed == ["S1"]
    sid = "01M82TRXNRGB2FXEWRZZBA8WMJ"
    good = app.cfg["endpoint"].rstrip("/") + "/review/" + sid
    app.review(good)
    assert env["opened"] == [good]


@pytest.mark.parametrize("url", [
    "https://your-server.example/muesli/review/../../x",                # not a session id
    "file:///etc/passwd", "\\\\host\\share\\x.exe", "-aTerminal", "search-ms:query=x", "", None,
    "file:///review/01M82TRXNRGB2FXEWRZZBA8WMJ.exe", "https://h/muesli/run/01M82TRXNRGB2FXEWRZZBA8WMJ",
])
def test_review_never_opens_anything_but_a_review_page(env, url):
    """A review link comes from the server; a hostile one could name a program."""
    env["app"].review(url)
    assert env["opened"] == []


@pytest.mark.parametrize("url", [
    "https://elsewhere.example/muesli/review/01M82TRXNRGB2FXEWRZZBA8WMJ",       # another host
    "http://the server/muesli/review/01M82TRXNRGB2FXEWRZZBA8WMJ",                # the short name over http
    "https://your-server.example/muesli/review/01M82TRXNRGB2FXEWRZZBA8WMJ?x=1",
])
def test_other_spellings_open_the_same_session_on_the_configured_server(env, url):
    env["app"].review(url)
    assert env["opened"] == [env["app"].cfg["endpoint"].rstrip("/") + "/review/01M82TRXNRGB2FXEWRZZBA8WMJ"]


def test_startup_recovers_crashed_and_refreshes_people(env):
    s = Session.start(env["root"], mic_device="m", call_device="c", t0=0.0, started_at=T, client_version="0.1.0")
    env["app"].startup()
    assert Session.load(s.dir).manifest["stop_reason"] == "crash"
    assert env["people"].suggestions("hug")[1][0].name == "Hugo Lindqvist"


def test_choose_device_remembers_choice(env):
    app = env["app"]
    app.start()
    app.choose_device("call", "Headphones (WH-1000XM4)")
    assert env["recs"][0].switched == [("call", "Headphones (WH-1000XM4)")]
    assert env["cfgs"][-1]["call_name"] == "Headphones (WH-1000XM4)"
    env["recs"][0].kw["on_device_change"]("call", 1010.0, "Headphones (WH-1000XM4) [Loopback]")
    assert app.session.manifest["device_changes"][-1]["device"] == "Headphones (WH-1000XM4) [Loopback]"


def test_handsfree_mic_shows_bluetooth_line(env):
    app = env["app"]
    app.start()
    env["recs"][0].kw["on_device_change"]("mic", 1010.0, "Headset (WH-1000XM4 Hands-Free AG Audio)")
    advance(env, 1, mic=-30, call=-30)
    assert app.model()["line"][1] == "discard"        # the first two minutes offer Discard instead
    advance(env, 120, mic=-30, call=-30)
    assert app.model()["line"] == ("Bluetooth mic: may sound worse", "info")


def test_quit_while_recording_saves(env):
    app = env["app"]
    app.start()
    advance(env, 90, step=10, mic=-30, call=-30)
    app.quit()
    assert app.state == "idle" and env["notes"].saved_calls[0][0] == "Saved, 2 min"


@pytest.mark.parametrize("args,want", [
    (("user", 25), ("Saved, 25 min", "Transcribing now.")),
    (("silence", 41), ("Stopped after 15 min of silence", "Saved, 41 min. Transcribing now.")),
    (("user", 3, None, 900.0, True), ("Saved, 3 min", "Dry run: not uploaded.")),
])
def test_saved_text(args, want):
    assert saved_text(*args) == want


def test_menu_status_has_no_running_timer(env):
    app = env["app"]
    app.start()
    advance(env, 65, mic=-30, call=-30)
    assert app.tray_status() == "Recording 1:05" and app.menu_status() == "Recording"
    app.toggle_pause()
    assert app.menu_status() == "Paused"


def test_ready_and_failed_refresh_the_tray_menu(env):
    app = env["app"]
    calls = []
    app.tray_menu = lambda: calls.append(1)
    app.on_ready("S1", "Weekly sync", "http://x/review")
    app.on_failed("S2", "boom")
    assert len(calls) == 2


class FakeHotkeys:
    """rebind like __main__'s: stop the running listener, start one, report shortcuts other apps hold."""
    def __init__(self, app, taken):
        self.app, self.taken, self.calls = app, set(taken), []

    def rebind(self, cfg):
        self.calls.append((cfg["hotkey_record"], cfg["hotkey_pause"]))
        failed = [n for n in ("record", "pause") if cfg[f"hotkey_{n}"] in self.taken]
        for n in failed:
            self.app.on_hotkey_error(n, f"Shortcut {cfg['hotkey_' + n]} is used by another app.")
        return "; ".join(f"{cfg['hotkey_' + n]} is used by another app" for n in failed) or None


def test_failed_hotkey_save_restores_old_keys_without_a_false_error(env):
    app = env["app"]
    hk = FakeHotkeys(app, taken={"ctrl+shift+;"})
    app.rebind_hotkeys = hk.rebind
    err = app.set_hotkeys("ctrl+shift+;", "ctrl+alt+p")
    assert err and "used by another app" in err
    assert app.cfg["hotkey_record"] == "ctrl+alt+r" and hk.calls[-1][0] == "ctrl+alt+r"
    assert app.hotkey_error is None and app.tray_status() == "Ready to record"


def test_settings_cancel_rebinds_the_saved_keys_and_clears_a_stale_error(env):
    app = env["app"]
    hk = FakeHotkeys(app, taken=set())
    app.rebind_hotkeys = hk.rebind
    app.hotkey_error = "Shortcut Ctrl+Alt+R is used by another app."
    app.resume_hotkeys()
    assert hk.calls == [("ctrl+alt+r", "ctrl+alt+p")]
    assert app.hotkey_error is None


def test_dry_run_recording_is_marked_dry_run(env):
    app = env["app"]
    app.dry_run = True
    app.record_hotkey()
    assert app.session.local.get("dry_run") is True


def test_manual_device_pick_lands_in_device_changes(env):
    app = env["app"]
    app.start()
    env["recs"][0].t = 1042.5
    app.choose_device("call", "Speakers (Realtek(R) Audio)")
    env["recs"][0].kw["on_device_change"]("call", 1042.6, "Speakers (Realtek(R) Audio) [Loopback]")
    m = Session.load(app.session.dir).manifest
    assert m["device_changes"] == [{"track": "call", "t": 1042.6, "device": "Speakers (Realtek(R) Audio) [Loopback]"}]


def test_saved_text_offline_says_it_will_upload_later():
    assert saved_text("user", 2, offline=True) == ("Saved, 2 min", "Will upload when you're back online.")


def test_discard_is_offered_for_the_first_two_minutes_only(env):
    app = env["app"]
    app.start()
    assert app.model()["line"] == ("Discard recording", "discard")
    advance(env, 121, mic=-30, call=-30)
    assert app.model()["line"] == ("", "")
    app.press_discard()
    assert app.state == "recording" and app.model()["line"] == ("", "")


def test_discard_takes_a_second_click_and_leaves_nothing_to_upload(env):
    app = env["app"]
    app.start()
    d = app.session.dir
    advance(env, 30, mic=-30, call=-30)
    app.press_discard()
    assert app.state == "recording" and app.model()["line"] == ("Click again to discard", "discard_armed")
    advance(env, 3.5, mic=-30, call=-30)
    assert app.model()["line"] == ("Discard recording", "discard")
    app.press_discard()
    app.press_discard()
    assert app.state == "idle" and env["recs"][0].stopped and env["ui"].hidden == 1
    assert env["notes"].saved_calls == []
    s = Session.load(d)
    assert s.local.get("discarded") is True and s.local.get("stopped") is False
    assert not (d / "mic").exists() and not (d / "call").exists()
    assert env["up"].steps == 1


def test_discard_from_the_tray_asks_first_at_any_time(env):
    app = env["app"]
    app.start()
    advance(env, 600, step=5, mic=-30, call=-30)
    env["answers"].extend([False, True])
    app.discard_from_tray()
    assert app.state == "recording"
    app.discard_from_tray()
    assert app.state == "idle" and env["notes"].saved_calls == []


def test_discarded_dry_run_is_deleted_outright(env):
    app = env["app"]
    app.dry_run = True
    app.start()
    d = app.session.dir
    app.press_discard()
    app.press_discard()
    assert not d.exists()


def test_show_window_when_idle_shows_it_without_recording(env):
    app = env["app"]
    app.show_widget()
    assert app.state == "idle" and app.widget_visible and env["ui"].shown == 1
    m = env["ui"].model
    assert m["idle"] and m["status"] == "Ready" and m["elapsed"] == ""
    assert not list(env["root"].glob("*/session.json")) if env["root"].exists() else True
    app.primary_button()
    assert app.state == "recording"
    app.primary_button()
    assert app.state == "recording" and app.model()["stop_label"] == "Stop?"


def test_reset_window_position_forgets_the_saved_spot(env):
    app = env["app"]
    app.save_widget_pos(2846, 668)
    app.reset_widget_pos()
    assert app.cfg["widget_pos"] is None and env["cfgs"][-1]["widget_pos"] is None
    assert env["ui"].homed == 1


def test_saved_toast_knows_its_call(env):
    app = env["app"]
    app.start()
    sid = app.session.id
    app.stop("user")
    assert env["notes"].saved_sids == [sid]
