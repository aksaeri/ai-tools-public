"""The controller. Hotkeys, widget buttons, tray menu, capture and uploader
all reach the state machine through here, on the UI thread (the thread-safe
callbacks marshal through ui.post), so it has a single writer. Windows
pieces are injected; tests use fakes."""
import shutil
import threading
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from . import __version__
from .controls import StopConfirm, parse_hotkey
from .devices import is_handsfree
from .icons import tray_state
from .layout import bottom_line, chips, fmt_elapsed
from .levels import Meter, SilenceMonitor
from .session import Session, recover_crashed
from .ulid import ULID_RE, new_ulid

TRACKS = ("mic", "call")
NO_CALLBACK_S = 1.0   # loopback delivers nothing while nothing plays: treat as silence
DISCARD_OFFER_S = 120.0   # the window offers Discard this long (a click by mistake); the tray offers it always
DISCARD_ASK = "Discard this recording? The audio is deleted and nothing is uploaded."


def saved_text(reason: str, minutes: int, detail: str | None = None,
               autostop_after_s: float = 900.0, dry_run: bool = False, offline: bool = False) -> tuple[str, str]:
    tail = ("Dry run: not uploaded." if dry_run
            else "Will upload when you're back online." if offline else "Transcribing now.")
    if reason == "silence":
        return f"Stopped after {round(autostop_after_s / 60)} min of silence", f"Saved, {minutes} min. {tail}"
    if reason == "error":
        what = (detail or "Unknown error").rstrip(".")[:80]
        return "Recording stopped by a problem", f"{what}. Saved, {minutes} min. {tail}"
    return f"Saved, {minutes} min", tail


def is_review_link(url, endpoint: str) -> bool:
    """True for <endpoint>/review/<session id> with the endpoint's own scheme and host."""
    if not isinstance(url, str) or not url:
        return False
    try:
        u, e = urlsplit(url), urlsplit(endpoint)
    except ValueError:
        return False
    if e.scheme not in ("https", "http") or u.scheme != e.scheme or u.netloc != e.netloc or not u.netloc:
        return False
    if u.query or u.fragment:
        return False
    prefix = e.path.rstrip("/") + "/review/"
    return u.path.startswith(prefix) and bool(ULID_RE.match(u.path[len(prefix):]))


def _is_loopback(url) -> bool:
    try:
        return urlsplit(url).hostname in ("127.0.0.1", "localhost", "::1")
    except (ValueError, TypeError):
        return False


def rebuilt_review_link(url, endpoint: str) -> str | None:
    """The same session's review page on the configured endpoint, when the server's link
    names the endpoint differently (http://name vs https://full.name). None unless the
    link ends in a session id and the endpoint is an http(s) URL."""
    if not isinstance(url, str):
        return None
    try:
        u, e = urlsplit(url), urlsplit(endpoint)
    except ValueError:
        return None
    sid = u.path.rstrip("/").rsplit("/", 1)[-1]
    if e.scheme not in ("https", "http") or not e.netloc or not u.path.rstrip("/").endswith("/review/" + sid) \
            or not ULID_RE.match(sid):
        return None
    return f"{endpoint.rstrip('/')}/review/{sid}"


class MuesliApp:
    def __init__(self, cfg, logger, *, sessions_root: Path, recorder_factory, uploader, people, api,
                 notifier, ui, tray_update=None, tray_menu=None, save_cfg=None, open_url=None, rebind_hotkeys=None,
                 clock=time.monotonic, wall=None, dry_run: bool = False, spawn=None, confirm=None,
                 handsfree=is_handsfree):
        self.cfg, self.logger = cfg, logger
        self.root = Path(sessions_root)
        self.recorder_factory = recorder_factory
        self.uploader, self.people, self.api = uploader, people, api
        self.notifier, self.ui = notifier, ui
        self.tray_update = tray_update or (lambda: None)
        self.tray_menu = tray_menu or (lambda: None)     # re-read the last session and rebuild the menu now
        self.save_cfg = save_cfg or (lambda c: None)
        self.open_url = open_url or (lambda u: None)
        self.rebind_hotkeys = rebind_hotkeys or (lambda c: None)
        self.clock = clock
        self.wall = wall or (lambda: datetime.now().astimezone())
        self.dry_run = dry_run
        self.spawn = spawn or (lambda fn, *a: threading.Thread(target=fn, args=a, daemon=True).start())
        self.confirm = confirm or (lambda text: False)
        self.handsfree = handsfree      # the Mac knows Bluetooth by transport type, not by name
        self.state = "idle"
        self.local_available = False   # the Mac sets this: it can transcribe on the machine itself
        self.local_next = False        # "Private next recording (on this Mac)": one recording, then off
        self.local_api = None          # the Mac's own server, for calls kept on the Mac
        self.local_only = bool(cfg.get("local_only"))   # no home server: every call is kept on the Mac
        self.session: Session | None = None
        self.recorder = None
        self.widget_visible = False
        self.hotkey_error: str | None = None
        self.bluetooth = False
        self.stop_confirm = StopConfirm(cfg["stop_confirm_s"])
        self.discard_confirm = StopConfirm(cfg["stop_confirm_s"])
        self.silence: SilenceMonitor | None = None
        self.meters = {t: Meter() for t in TRACKS}
        self._shown = {t: 0 for t in TRACKS}
        self._lvl_lock = threading.Lock()
        self._peak = {t: -120.0 for t in TRACKS}
        self._last_cb = {t: float("-inf") for t in TRACKS}
        self._elapsed_base = 0.0
        self._run_started: float | None = None
        self._pending = 0.0

    # -- lifecycle -----------------------------------------------------------
    def startup(self) -> None:
        for sid in recover_crashed(self.root, self.wall(), self.logger):
            self.logger.info("recovered session %s left open by a crash", sid)
        self.spawn(self._refresh_people)
        self.spawn(self.uploader.step)

    def _refresh_people(self) -> None:
        api = self.local_api if self.local_only else self.api     # local only: never the endpoint
        if api is None:
            return
        try:
            self.people.update_from_server(api.people())
        except Exception as err:
            self.logger.info("people list not refreshed (%s); using the cached one", err)

    def quit(self) -> None:
        if self.state != "idle":
            self.stop("user")
        self.ui.quit()

    # -- commands ------------------------------------------------------------
    def record_hotkey(self) -> None:
        if self.state == "idle":
            self.start()
        else:
            self.press_stop()

    def pause_hotkey(self) -> None:
        if self.state != "idle":
            self.toggle_pause()

    def press_stop(self) -> None:
        if self.state == "idle":
            return
        if self.stop_confirm.press(self.clock()) == "stop":
            self.stop("user")
        else:
            self._render()

    def primary_button(self) -> None:
        """The window's red button: Record when idle, Stop (twice) when recording."""
        if self.state == "idle":
            self.start()
        else:
            self.press_stop()

    def start(self) -> None:
        if self.state != "idle":
            return
        sid = new_ulid()
        d = self.root / sid
        rec = self.recorder_factory(
            d, mic_name=self.cfg["mic_name"], call_name=self.cfg["call_name"],
            chunk_seconds=self.cfg["chunk_seconds"], on_level=self.on_level,
            on_device_change=lambda track, t, name: self.ui.post(self._device_changed, track, t, name),
            on_error=lambda msg: self.ui.post(self._capture_error, msg))
        try:
            info = rec.start()
        except Exception as err:
            self.logger.error("recording failed to start: %s", err)
            shutil.rmtree(d, ignore_errors=True)
            self.notifier.message("Couldn't start recording", str(err))
            return
        self.session = Session.start(self.root, mic_device=info["mic_device"], call_device=info["call_device"],
                                     t0=info["t0"], started_at=self.wall(), client_version=__version__,
                                     session_id=sid, dry_run=self.dry_run, local=self.local_next or self.local_only)
        kept_here, self.local_next = self.local_next or self.local_only, False
        self.recorder = rec
        self.bluetooth = bool(info.get("bluetooth"))
        now = self.clock()
        self.silence = SilenceMonitor(self.cfg["silence_dbfs"], self.cfg["warn_after_s"],
                                      self.cfg["autostop_after_s"], start=now)
        self.meters = {t: Meter() for t in TRACKS}
        self._shown = {t: 0 for t in TRACKS}
        with self._lvl_lock:
            self._peak = {t: -120.0 for t in TRACKS}
            self._last_cb = {t: float("-inf") for t in TRACKS}
        self._elapsed_base, self._run_started = 0.0, now
        self.stop_confirm.reset()
        self.discard_confirm.reset()
        self.state = "recording"
        self.widget_visible = True
        self.logger.info("recording %s: mic=%r call=%r", sid, info["mic_device"], info["call_device"])
        self.ui.show_widget()
        self._render()
        if not kept_here:                  # a confidential call tells the remote server nothing, not even "now"
            self.spawn(self._refresh_people)

    def local_ready(self) -> None:
        """The Mac's own server answered: offer Private, and in local-only mode take the
        name suggestions from it."""
        self.local_available = True
        if self.local_only:
            self.spawn(self._refresh_people)
        self.tray_update()

    def toggle_local_next(self) -> None:
        if self.local_available and self.state == "idle" and not self.local_only:
            self.local_next = not self.local_next
            self.tray_update()

    def toggle_pause(self) -> None:
        now = self.clock()
        if self.state == "recording":
            t = self.recorder.now()
            self.recorder.set_paused(True)
            self.session.pause(t)
            self.silence.set_paused(True, now)
            self._elapsed_base += now - self._run_started
            self._run_started = None
            self.state = "paused"
        elif self.state == "paused":
            t = self.recorder.now()
            self.recorder.set_paused(False)
            self.session.resume(t)
            self.silence.set_paused(False, now)
            self._run_started = now
            self.state = "recording"
        self._render()

    def elapsed(self) -> float:
        run = (self.clock() - self._run_started) if self._run_started is not None else 0.0
        return self._elapsed_base + run

    def stop(self, reason: str = "user", detail: str | None = None) -> None:
        if self.state == "idle":
            return
        minutes = max(1, round(self.elapsed() / 60))
        last_t = None
        try:
            last_t = self.recorder.stop()
        except Exception as err:
            self.logger.error("recorder stop failed: %s", err)
        self.session.stop(reason, self.wall(), last_t)
        self.logger.info("stopped %s (%s) after %s min", self.session.id, reason, minutes)
        self._run_started = None
        self.stop_confirm.reset()
        self.widget_visible = False
        self.ui.hide_widget()
        sid = self.session.id
        self.state, self.recorder, self.session = "idle", None, None
        self.notifier.saved(*saved_text(reason, minutes, detail, self.cfg["autostop_after_s"], self.dry_run,
                                        offline=not self.uploader.healthy), sid=sid)
        self.tray_update()
        self.spawn(self.uploader.step)

    def _discard_offered(self) -> bool:
        return self.state != "idle" and self.elapsed() < DISCARD_OFFER_S

    def press_discard(self) -> None:
        if not self._discard_offered():
            return
        if self.discard_confirm.press(self.clock()) == "stop":
            self.discard()
        else:
            self._render()

    def discard_from_tray(self) -> None:
        if self.state != "idle" and self.confirm(DISCARD_ASK) and self.state != "idle":
            self.discard()

    def discard(self) -> None:
        """Throw the recording away: no upload, no review, no notification. The
        uploader deletes whatever chunks already reached the server, then the folder."""
        if self.state == "idle":
            return
        try:
            self.recorder.stop()
        except Exception as err:
            self.logger.error("recorder stop failed: %s", err)
        s = self.session
        s.local.update(discarded=True)     # never stopped=True, so the uploader can't finish it
        for track in TRACKS:
            shutil.rmtree(s.dir / track, ignore_errors=True)
        if self.dry_run:
            shutil.rmtree(s.dir, ignore_errors=True)
        self.logger.info("discarded %s after %.0f s", s.id, self.elapsed())
        self.state, self.recorder, self.session = "idle", None, None
        self._run_started = None
        self.stop_confirm.reset()
        self.discard_confirm.reset()
        self.widget_visible = False
        self.ui.hide_widget()
        self.tray_update()
        self.spawn(self.uploader.step)

    def tick(self) -> None:
        if self.state == "idle":
            return
        now = self.clock()
        if self.state == "recording":
            for t in TRACKS:
                with self._lvl_lock:
                    db = self._peak[t]
                    self._peak[t] = -120.0
                    if now - self._last_cb[t] > NO_CALLBACK_S:
                        db = -120.0
                self.silence.feed(t, db, now)
                self._shown[t] = self.meters[t].update(db, now)
            if self.silence.should_autostop(now):
                self.stop("silence")
                return
        else:
            self._shown = {t: 0 for t in TRACKS}
        self._render()

    def add_person(self, s) -> None:
        if self.session is None:
            return
        self.session.add_person(s.id, s.name, self.recorder.now())
        self.people.add_recent(s.id, s.name, self.wall())
        self._render()

    def choose_device(self, track: str, name: str | None) -> None:
        self.cfg[f"{track}_name"] = name
        self.save_cfg(self.cfg)
        if self.recorder is not None:
            self.recorder.switch(track, name)

    def widget_hidden(self) -> None:
        self.widget_visible = False
        self.tray_update()

    def show_widget(self) -> None:
        """Also when idle: the window then shows Ready and a Record button, and
        nothing records until that is pressed."""
        self.widget_visible = True
        self.ui.show_widget()
        self._render()

    def save_widget_pos(self, x: int, y: int) -> None:
        self.cfg["widget_pos"] = [int(x), int(y)]
        self.save_cfg(self.cfg)

    def reset_widget_pos(self) -> None:
        self.cfg["widget_pos"] = None
        self.save_cfg(self.cfg)
        self.ui.move_home()

    def set_hotkeys(self, record: str, pause: str) -> str | None:
        try:
            parse_hotkey(record)
            parse_hotkey(pause)
        except ValueError as err:
            return str(err)
        if record.lower() == pause.lower():
            return "The two shortcuts must be different."
        old = (self.cfg["hotkey_record"], self.cfg["hotkey_pause"])
        self.cfg["hotkey_record"], self.cfg["hotkey_pause"] = record.lower(), pause.lower()
        err = self.rebind_hotkeys(self.cfg)
        if err:
            self.cfg["hotkey_record"], self.cfg["hotkey_pause"] = old
            if not self.rebind_hotkeys(self.cfg):
                self.hotkey_error = None        # the old keys work again; the dialog shows err
                self.tray_update()
            return err
        self.hotkey_error = None
        self.save_cfg(self.cfg)
        self.tray_update()
        return None

    def resume_hotkeys(self) -> None:
        """Settings closed without saving: rebind the saved keys (rebind stops
        whatever listener is running first, so there's never a second one)."""
        if not self.rebind_hotkeys(self.cfg):
            self.hotkey_error = None
        self.tray_update()

    def on_hotkey_error(self, name: str, msg: str) -> None:
        self.hotkey_error = msg
        self.logger.warning("hotkey %s: %s", name, msg)
        self.tray_update()

    def _is_local_session(self, sid: str) -> bool:
        try:
            return bool(Session.load(self.root / sid).manifest.get("local"))
        except (OSError, ValueError):
            return False

    def file_as_is(self, sid: str) -> None:
        api = self.api
        if self._is_local_session(sid):
            api = self.local_api
            if api is None:
                self.logger.warning("file as is %s: kept on this Mac but there's no local server", sid)
                return
        elif api is None:
            self.logger.warning("file as is %s: no home server (local only)", sid)
            return

        def go():
            try:
                code = api.file_as_is(sid)
                self.logger.info("file as is %s -> HTTP %s", sid, code)
            except Exception as err:
                self.logger.error("file as is %s failed: %s", sid, err)
            self.uploader.step()
        self.spawn(go)

    def review(self, url: str | None) -> None:
        """Open a review link, but only one to the configured server's own review page:
        the link comes from the server, and the opener would run anything it was given."""
        local = self.cfg.get("local_endpoint")
        remote = None if self.local_only else self.cfg["endpoint"]    # local only: no review page but the Mac's
        if (remote and is_review_link(url, remote)) or (local and is_review_link(url, local)):
            link = url
        elif local and _is_loopback(url):
            link = rebuilt_review_link(url, local)       # a private session's link never goes to the remote server
        else:
            link = rebuilt_review_link(url, remote) if remote else None
        if link is None:
            self.logger.warning("review link not opened: %r isn't a review page on the endpoint", url)
            return
        if link != url:
            self.logger.info("review link %r rebuilt on the endpoint as %r", url, link)
        self.open_url(link)

    # -- callbacks from other threads ----------------------------------------
    def on_level(self, track: str, dbfs: float, t: float) -> None:
        with self._lvl_lock:
            if dbfs > self._peak[track]:
                self._peak[track] = dbfs
            self._last_cb[track] = self.clock()

    def on_ready(self, sid: str, title: str | None, url: str) -> None:
        self.ui.post(self._ready, sid, title, url)

    def _ready(self, sid, title, url) -> None:
        self.notifier.ready(sid, title or "Your call", url)
        self.tray_menu()

    def on_failed(self, sid: str, error: str | None) -> None:
        self.logger.error("session %s failed on the server: %s", sid, error)
        self.ui.post(self.tray_menu)

    def on_upload_change(self) -> None:
        self._pending = self.uploader.pending_seconds()
        self.ui.post(self.tray_update)

    def _device_changed(self, track: str, t: float, name: str) -> None:
        if self.session is None:
            return
        self.session.device_change(track, t, name)
        if track == "mic":
            self.bluetooth = self.handsfree(name)
        self.logger.info("%s device now %r", track, name)

    def _capture_error(self, msg: str) -> None:
        self.logger.error("capture error: %s", msg)
        if self.state != "idle":
            self.stop("error", msg)

    # -- view ----------------------------------------------------------------
    def _warning(self) -> str | None:
        if self.state != "recording" or self.silence is None:
            return None
        return self.silence.warning(self.clock())

    def model(self) -> dict:
        warning = self._warning()
        offline = (not self.uploader.healthy) and not self.dry_run
        people = [p["name"] for p in self.session.manifest["people"]] if self.session else []
        idle = self.state == "idle"
        line = bottom_line(warning, self.cfg["warn_after_s"], offline, self.bluetooth and not idle)
        if not warning and self._discard_offered():
            line = (("Click again to discard", "discard_armed") if self.discard_confirm.armed(self.clock())
                    else ("Discard recording", "discard"))
        return {"status": "Ready" if idle else "Paused" if self.state == "paused" else "Recording",
                "elapsed": "" if idle else fmt_elapsed(self.elapsed()),
                "meters": {t: 0 for t in TRACKS} if idle else dict(self._shown),
                "stop_label": "Stop?" if self.stop_confirm.armed(self.clock()) else "",
                "line": line,
                "warn_side": warning,
                "chips": chips(people),
                "paused": self.state == "paused",
                "private": bool(self.session and self.session.manifest.get("local")),
                "idle": idle}

    def tray_icon_state(self) -> str:
        return tray_state(self.state, self._warning() is not None, self._pending > 0)

    def tray_status(self, timer: bool = True) -> str:
        """The tooltip; with timer=False, the menu's header line, which only
        changes when the state does."""
        if self.hotkey_error:
            return self.hotkey_error
        if self.state == "recording":
            w = self._warning()
            if w:
                return bottom_line(w, self.cfg["warn_after_s"], False, False)[0]
            return f"Recording {fmt_elapsed(self.elapsed())}" if timer else "Recording"
        if self.state == "paused":
            return f"Paused at {fmt_elapsed(self.elapsed())}" if timer else "Paused"
        if self._pending > 0:
            return f"{max(1, round(self._pending / 60))} min of audio waiting to upload"
        return "Ready to record"

    def menu_status(self) -> str:
        return self.tray_status(timer=False)

    def _render(self) -> None:
        if self.state != "idle" or self.widget_visible:
            self.ui.render(self.model())
        self.tray_update()
