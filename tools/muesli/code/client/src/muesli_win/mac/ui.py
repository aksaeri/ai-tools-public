"""The UI thread and the recording window, drawn by muesli.app.

MacUi stands where TkUi stands on Windows: the same methods for app.py and
__main__, the same single UI thread (post/every/mainloop), and the same
decisions about what a click or a key means. The window itself is AppKit in
the Swift app, which sends clicks and name-box queries here and draws the
model it is sent."""
import heapq
import itertools
import queue
import time

DEVICE_HEADERS = {"mic": ("Microphone", "System default"), "call": ("Call sound comes from", "All sound on this Mac")}


class MacUi:
    def __init__(self, channel, logger, list_devices, clock=time.monotonic):
        self.ch, self.logger = channel, logger
        self.list_devices = list_devices
        self.clock = clock
        self.app = None
        self._q: queue.Queue = queue.Queue()
        self._timers: list = []
        self._seq = itertools.count()
        self._running = False
        self._last_render = None
        self._visible = False
        self._sugg: tuple[int, list] = (-1, [])
        self._settings = None              # (on_save, resume) while the dialog is open
        self._settings_saved = False

    # -- plumbing (TkUi's interface) -------------------------------------------
    def attach(self, app) -> None:
        self.app = app

    def post(self, fn, *args) -> None:
        self._q.put((fn, args))

    def every(self, ms: int, fn) -> None:
        heapq.heappush(self._timers, (self.clock() + ms / 1000, next(self._seq), ms, fn))

    def run_once(self, timeout: float) -> None:
        """One turn of the loop: due timers, then queued tasks (waiting at most timeout)."""
        now = self.clock()
        while self._timers and self._timers[0][0] <= now:
            _, _, ms, fn = heapq.heappop(self._timers)
            try:
                fn()
            except Exception:
                self.logger.exception("periodic ui task failed")
            heapq.heappush(self._timers, (now + ms / 1000, next(self._seq), ms, fn))
        if self._timers:
            timeout = max(0.0, min(timeout, self._timers[0][0] - self.clock()))
        try:
            fn, args = self._q.get(timeout=timeout)
        except queue.Empty:
            return
        try:
            fn(*args)
        except Exception:
            self.logger.exception("ui task failed")

    def mainloop(self) -> None:
        self._running = True
        while self._running:
            self.run_once(0.05)

    def quit(self) -> None:
        self._running = False

    # -- window ---------------------------------------------------------------
    def show_widget(self) -> None:
        self._visible = True
        self._last_render = None               # the app may have dropped what it drew while hidden
        self.ch.send({"t": "show", "pos": self.app.cfg.get("widget_pos") if self.app else None})

    def hide_widget(self) -> None:
        self._visible = False
        self._sugg = (-1, [])
        self.ch.send({"t": "hide"})

    def move_home(self) -> None:
        self.ch.send({"t": "move_home"})

    def render(self, m: dict) -> None:
        has_people = bool(self.app and self.app.session and self.app.session.manifest["people"])
        msg = {"t": "render", "m": m, "has_people": has_people}
        if msg != self._last_render:           # app.tick renders every 200 ms; send only changes
            self._last_render = msg
            self.ch.send(msg)

    # -- settings ---------------------------------------------------------------
    def open_settings(self, on_save, suspend, resume) -> None:
        suspend()
        self._settings, self._settings_saved = (on_save, resume), False
        self.ch.send({"t": "settings", "record": self.app.cfg["hotkey_record"], "pause": self.app.cfg["hotkey_pause"]})

    # -- events from muesli.app (on this thread, via post) ----------------------
    def handle(self, ev: dict) -> None:
        t, a = ev.get("t"), self.app
        if t == "click":
            what = ev.get("what")
            if what == "close":
                self.hide_widget()
                a.widget_hidden()
            elif what == "pause":
                a.toggle_pause()
            elif what == "primary":
                a.primary_button()
            elif what == "discard":
                a.press_discard()
        elif t == "moved":
            a.save_widget_pos(int(ev["x"]), int(ev["y"]))
        elif t == "device_menu_open":
            self._device_menu(ev["track"])
        elif t == "device_pick":
            a.choose_device(ev["track"], ev.get("name"))
        elif t == "name_query":
            self._suggest(int(ev.get("seq", 0)), ev.get("text") or "")
        elif t == "name_pick":
            seq, items = self._sugg
            i = int(ev.get("index", -1))
            if ev.get("seq") == seq and 0 <= i < len(items):
                a.add_person(items[i])
            self._sugg = (-1, [])
        elif t == "settings_save" and self._settings:
            msg = self._settings[0](ev["record"], ev["pause"])
            self._settings_saved = not msg
            self.ch.send({"t": "settings_result", "error": msg})
        elif t == "settings_closed" and self._settings:
            resume = self._settings[1]
            saved = self._settings_saved or bool(ev.get("saved"))
            self._settings = None
            if not saved:
                resume()
        elif t == "hotkey":
            if ev.get("name") == "record":
                a.record_hotkey()
            elif ev.get("name") == "pause":
                a.pause_hotkey()
        elif t == "quit":
            a.quit()

    def _device_menu(self, track: str) -> None:
        a = self.app
        try:
            names = a.recorder.device_names(track) if a.recorder else self.list_devices(track)
        except Exception as err:
            self.logger.warning("device list unavailable: %s", err)
            names = []
        header, default = DEVICE_HEADERS[track]
        self.ch.send({"t": "device_menu", "track": track, "header": header, "default_label": default,
                      "names": names, "current": a.cfg.get(f"{track}_name")})

    def _suggest(self, seq: int, text: str) -> None:
        a = self.app
        if a.session is None:
            return
        added = [p["name"] for p in a.session.manifest["people"]]
        head, items = a.people.suggestions(text, exclude=added)
        self._sugg = (seq, list(items))
        self.ch.send({"t": "suggestions", "seq": seq, "head": head,
                      "items": [{"name": s.name, "hint": s.hint, "new": bool(s.new)} for s in items]})
