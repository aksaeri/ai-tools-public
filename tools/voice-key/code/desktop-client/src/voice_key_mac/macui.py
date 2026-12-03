"""macOS front end for the Voice Key app core (voice_key_win.app).

Spike, 2026-11-07, for a one-day borrowed Mac: the same experience as the
Windows tray app, built on AppKit through PyObjC. The menu bar icon and the
recording window share the main thread (AppKit allows one run loop), so a
single 100 ms timer polls the app's state and redraws both; worker threads
never touch AppKit. The window logic (meter, time, time left) is the
Windows overlay's model(), reused as is.
"""
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import objc
from AppKit import (
    NSApp,
    NSApplication,
    NSApplicationActivationPolicyAccessory,
    NSBackingStoreBuffered,
    NSColor,
    NSControlStateValueOff,
    NSControlStateValueOn,
    NSFont,
    NSImage,
    NSMenu,
    NSMenuItem,
    NSButton,
    NSWindow,
    NSWindowStyleMaskClosable,
    NSWindowStyleMaskTitled,
    NSPanel,
    NSPasteboard,
    NSPasteboardTypeString,
    NSScreen,
    NSStatusBar,
    NSStatusWindowLevel,
    NSTextAlignmentRight,
    NSTextField,
    NSVariableStatusItemLength,
    NSView,
    NSWindowCollectionBehaviorCanJoinAllSpaces,
    NSWindowCollectionBehaviorFullScreenAuxiliary,
    NSWindowCollectionBehaviorStationary,
    NSWindowStyleMaskBorderless,
    NSWindowStyleMaskNonactivatingPanel,
)
from Foundation import NSData, NSMakeRect, NSObject, NSTimer

from voice_key_win.overlay import BASE_H, BASE_W, MARGIN, SEGMENTS, Meter, model
from voice_key_win.sounds import sound_path

from voice_key_win import recent

from . import icons, private_cues, style

try:   # pyobjc-framework-UserNotifications; absent, notifications use osascript
    import UserNotifications as UN
except Exception:  # pragma: no cover - macOS only
    UN = None


# -- clipboard, notifications, sounds -------------------------------------

def set_clipboard_text(text: str) -> bool:
    try:
        pb = NSPasteboard.generalPasteboard()
        pb.clearContents()
        return bool(pb.setString_forType_(text, NSPasteboardTypeString))
    except Exception:
        return False


def _applescript_str(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def notify(title: str, body: str) -> None:
    """Fallback notification through osascript. macOS shows it as Script
    Editor's; Notifier below uses Voice Key's own when it can."""
    script = f"display notification {_applescript_str(body)} with title {_applescript_str(title)}"
    subprocess.Popen(["osascript", "-e", script],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


if UN is not None:
    class _NotifyDelegate(NSObject):
        # A menu bar app counts as frontmost, and macOS hides a frontmost
        # app's notifications unless its delegate asks for them.
        def userNotificationCenter_willPresentNotification_withCompletionHandler_(self, c, n, handler):
            handler(UN.UNNotificationPresentationOptionBanner | UN.UNNotificationPresentationOptionList)

        def userNotificationCenter_didReceiveNotificationResponse_withCompletionHandler_(self, c, r, handler):
            handler()


class Notifier:
    """Notifications under Voice Key's name and icon (UNUserNotificationCenter).

    That needs the process to be the app bundle, which the embedding
    launcher gives (bundle.py). Run from a terminal, refused permission, or
    on any error, it falls back to osascript, so a notification is never lost.
    """

    def __init__(self, logger):
        self.logger = logger
        self.center = None
        self._delegate = None
        try:
            from Foundation import NSBundle
            if UN is None or not str(NSBundle.mainBundle().bundlePath()).endswith(".app"):
                return
            center = UN.UNUserNotificationCenter.currentNotificationCenter()
            self._delegate = _NotifyDelegate.alloc().init()
            center.setDelegate_(self._delegate)

            def answered(granted, error):
                self.center = center if granted else None
                logger.info("notifications: %s", "Voice Key's own" if granted
                            else f"osascript (not allowed: {error})")

            center.requestAuthorizationWithOptions_completionHandler_(
                UN.UNAuthorizationOptionAlert | UN.UNAuthorizationOptionSound, answered)
        except Exception as err:
            logger.info("notifications: osascript (%s)", err)

    def send(self, title: str, body: str) -> None:
        center = self.center
        if center is None:
            notify(title, body)
            return
        try:
            import uuid
            content = UN.UNMutableNotificationContent.alloc().init()
            content.setTitle_(title)
            content.setBody_(body)
            req = UN.UNNotificationRequest.requestWithIdentifier_content_trigger_(
                str(uuid.uuid4()), content, None)

            def added(error):
                if error is not None:
                    self.logger.error("notification failed (%s); using osascript", error)
                    notify(title, body)

            center.addNotificationRequest_withCompletionHandler_(req, added)
        except Exception as err:
            self.logger.error("notification failed (%s); using osascript", err)
            notify(title, body)


_BEEPS = Path(tempfile.gettempdir()) / "voice-key-mac-beeps"


def _beep_file(freq: float, ms: float) -> Path:
    path = _BEEPS / f"{int(freq)}-{int(ms)}.wav"
    if not path.exists():
        import numpy as np
        import soundfile as sf

        _BEEPS.mkdir(parents=True, exist_ok=True)
        sr = 44100
        t = np.arange(int(sr * ms / 1000)) / sr
        tone = 0.3 * np.sin(2 * np.pi * freq * t)
        fade = min(len(t) // 4, int(sr * 0.005))  # 5 ms ramps: no clicks
        if fade:
            ramp = np.linspace(0, 1, fade)
            tone[:fade] *= ramp
            tone[-fade:] *= ramp[::-1]
        sf.write(path, tone.astype(np.float32), sr)
    return path


def sound_backend(kind: str, *args, private: bool = False) -> None:
    """Same contract as the Windows backend: blocking, one cue at a time
    (the SoundPlayer's worker thread supplies the asynchrony). [private]
    plays on-device mode's variant of the cue (private_cues.py)."""
    if kind == "beep":
        freq, ms = float(args[0]), float(args[1])
        if private:
            freq, ms = private_cues.beep_args(freq, ms)
        path = _beep_file(freq, ms)
    elif kind == "file":
        path = sound_path(args[0])
        if private:
            try:
                path = private_cues.variant_wav(
                    Path(path), _BEEPS / f"private-v{private_cues.VERSION}" / Path(path).name)
            except Exception:
                pass          # the normal cue is better than silence
    else:
        return
    subprocess.run(["afplay", str(path)], check=False,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# -- helpers ---------------------------------------------------------------

def _color(hexstr: str):
    h = hexstr.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    return NSColor.colorWithSRGBRed_green_blue_alpha_(r, g, b, 1.0)


def _icon_image(state: str, queued: bool, frame: int = 0, level: float = 0.0):
    png, template = icons.menu_icon(state, queued, frame, level)
    data = NSData.dataWithBytes_length_(png, len(png))
    img = NSImage.alloc().initWithData_(data)
    img.setSize_((icons.W_PT, icons.H_PT))   # 2x pixels in an 18 pt slot: sharp on Retina
    img.setTemplate_(template)               # drawn in the menu bar's own colour
    return img


def _dark_mode() -> bool:
    try:
        name = NSApp.effectiveAppearance().bestMatchFromAppearancesWithNames_(
            ["NSAppearanceNameAqua", "NSAppearanceNameDarkAqua"])
        return name == "NSAppearanceNameDarkAqua"
    except Exception:
        return False


def _layer_view(rect, color, radius=0.0):
    v = NSView.alloc().initWithFrame_(rect)
    v.setWantsLayer_(True)
    v.layer().setBackgroundColor_(color.CGColor())
    v.layer().setCornerRadius_(radius)
    return v


# -- the recording window --------------------------------------------------

class Overlay:
    """A strip at the bottom centre of the screen that never takes focus:
    a non-activating panel, floating above other windows, click-through."""

    def __init__(self):
        self.dark = _dark_mode()
        self.private = False
        self.pal = style.mac_palette(self.dark, False)
        w, h = BASE_W, BASE_H
        self.size = (w, h)
        mask = NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel
        panel = NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(0, 0, w, h), mask, NSBackingStoreBuffered, False)
        panel.setLevel_(NSStatusWindowLevel)
        panel.setCollectionBehavior_(
            NSWindowCollectionBehaviorCanJoinAllSpaces
            | NSWindowCollectionBehaviorStationary
            | NSWindowCollectionBehaviorFullScreenAuxiliary)
        panel.setIgnoresMouseEvents_(True)
        panel.setOpaque_(False)
        panel.setBackgroundColor_(NSColor.clearColor())
        panel.setHasShadow_(True)
        panel.setHidesOnDeactivate_(False)
        panel.setFloatingPanel_(True)
        panel.setBecomesKeyOnlyIfNeeded_(True)

        p = self.pal
        root = _layer_view(NSMakeRect(0, 0, w, h), _color(p["bg"]), style.CORNER_PT)
        root.layer().setBorderWidth_(1.0)
        root.layer().setBorderColor_(_color(p["border"]).CGColor())
        panel.setContentView_(root)

        cy = h / 2
        self.dot = _layer_view(NSMakeRect(14, cy - 5, 10, 10), _color(p["rec"]), 5.0)
        root.addSubview_(self.dot)
        seg_w, gap, seg_h, x0 = 5, 2, 12, 34
        self.segs = []
        for i in range(SEGMENTS):
            s = _layer_view(NSMakeRect(x0 + i * (seg_w + gap), cy - seg_h / 2, seg_w, seg_h),
                            _color(p["track"]), 1.0)
            root.addSubview_(s)
            self.segs.append(s)
        label = NSTextField.labelWithString_("")
        label.setFont_(NSFont.monospacedDigitSystemFontOfSize_weight_(14, 0.0))
        label.setAlignment_(NSTextAlignmentRight)
        label.setFrame_(NSMakeRect(w - 14 - 90, cy - 9, 90, 18))
        root.addSubview_(label)
        self.label = label
        self.root = root
        self.panel = panel
        self.meter = Meter()
        self.shown = False
        self._last = None

    def _place(self):
        frame = NSScreen.mainScreen().visibleFrame()
        w, h = self.size
        x = frame.origin.x + (frame.size.width - w) / 2
        y = frame.origin.y + MARGIN  # macOS counts y up from the bottom
        self.panel.setFrameOrigin_((x, y))

    def update(self, app):
        rec = app.recorder
        segs = self.meter.update(getattr(rec, "level_dbfs", -120.0), time.monotonic()) \
            if app.state == "recording" else 0
        want = app.cfg.get("show_window", True)
        m = model(app.state, rec.seconds(), app.cfg["max_recording_seconds"], segs) if want \
            else {"visible": False}
        private = bool(app.cfg.get("local_mode"))
        if private != self.private:
            # on-device mode: the window turns violet (private_cues.py), nothing else changes
            self.private = private
            self.pal = style.mac_palette(self.dark, private)
            self.root.layer().setBackgroundColor_(_color(self.pal["bg"]).CGColor())
            self.root.layer().setBorderColor_(_color(self.pal["border"]).CGColor())
            self._last = None
        if m == self._last:
            return
        self._last = m
        if not m["visible"]:
            if self.shown:
                self.panel.orderOut_(None)
                self.shown = False
            return
        p = self.pal
        self.dot.layer().setBackgroundColor_(_color(p[m["dot"]]).CGColor())
        lit = m["meter"]
        for i, s in enumerate(self.segs):
            s.setHidden_(lit is None)
            if lit is not None:
                s.layer().setBackgroundColor_(_color(p["level"] if i < lit else p["track"]).CGColor())
        tone = {"normal": p["fg"], "warn": p["warn"], "muted": p["muted"]}[m["tone"]]
        self.label.setStringValue_(m["text"])
        self.label.setTextColor_(_color(tone))
        if not self.shown:
            self._place()
            self.panel.orderFrontRegardless()
            self.shown = True


# -- settings window ---------------------------------------------------------

_SETTINGS_TOGGLES = [("sounds", "Sounds"), ("notifications", "Notifications"),
                     ("show_window", "Recording window")]


class _SettingsTarget(NSObject):
    def initWithWindow_(self, win):
        self = objc.super(_SettingsTarget, self).init()
        if self is None:
            return None
        self.win = win
        return self

    def toggle_(self, sender):
        self.win.toggled(sender.tag(), sender.state() == NSControlStateValueOn)

    def open_(self, sender):
        self.win.opened(sender.tag())


class SettingsWindow:
    """Settings… (⌘,): the shortcut, the toggles, and the log and config
    file. The layout is shared with muesli's Settings window (style.py)."""

    W, H = 380, 230

    def __init__(self, ui):
        self.ui = ui
        self.target = _SettingsTarget.alloc().initWithWindow_(self)
        win = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(0, 0, self.W, self.H), NSWindowStyleMaskTitled | NSWindowStyleMaskClosable,
            NSBackingStoreBuffered, False)
        win.setTitle_("Voice Key Settings")
        win.setReleasedWhenClosed_(False)
        view = win.contentView()
        y = self.H - 40
        view.addSubview_(self._label(f"Dictation shortcut: {style.SHORTCUT}  (press to start, again to stop)", y))
        y -= 40
        self.boxes = {}
        for i, (key, title) in enumerate(_SETTINGS_TOGGLES):
            box = NSButton.checkboxWithTitle_target_action_(title, self.target, "toggle:")
            box.setTag_(i)
            box.setFrame_(NSMakeRect(20, y, 300, 22))
            view.addSubview_(box)
            self.boxes[key] = box
            y -= 28
        y -= 10
        for i, (title, x) in enumerate((("Open log", 20), ("Open config file", 130))):
            b = NSButton.buttonWithTitle_target_action_(title, self.target, "open:")
            b.setTag_(i)
            b.setFrame_(NSMakeRect(x, y, 104 if i == 0 else 140, 28))
            view.addSubview_(b)
        self.window = win

    def _label(self, text, y):
        lab = NSTextField.labelWithString_(text)
        lab.setFrame_(NSMakeRect(20, y, self.W - 40, 20))
        return lab

    def show(self):
        cfg = self.ui.app.cfg
        for key, box in self.boxes.items():
            box.setState_(NSControlStateValueOn if cfg.get(key, True) else NSControlStateValueOff)
        self.window.center()
        # A menu bar (accessory) app has to bring itself forward. macOS 14+
        # ignores activateIgnoringOtherApps_ (seen on a MacBook Air: frontmost stayed false),
        # so use activate() where it exists, and order the window to the
        # front regardless in case activation is refused.
        try:
            NSApp.activate()
        except Exception:
            NSApp.activateIgnoringOtherApps_(True)
        self.window.makeKeyAndOrderFront_(None)
        self.window.orderFrontRegardless()

    def toggled(self, i, on):
        key = _SETTINGS_TOGGLES[i][0]
        self.ui.app.cfg[key] = on
        self.ui.save_cfg()
        self.ui._last_menu = None

    def opened(self, i):
        if i == 0:
            self.ui._open(self.ui.log_path)
        else:
            self.ui._open(self.ui.config_path, text=True)


# -- menu bar --------------------------------------------------------------

class _Target(NSObject):
    """Receives menu clicks and timer ticks on the main thread."""

    def initWithUI_(self, ui):
        self = objc.super(_Target, self).init()
        if self is None:
            return None
        self.ui = ui
        return self

    def act_(self, sender):
        self.ui.menu_action(sender.tag())

    def tick_(self, timer):
        self.ui.tick()


class MacUI:
    def __init__(self, app, config_path: Path, log_path: Path, save_cfg, local=None, recent_store=None):
        self.app = app
        self.local = local
        self.recent = recent_store
        self.settings = None
        self.config_path = config_path
        self.log_path = log_path
        self.save_cfg = save_cfg
        self._actions = {}
        self._last_icon = None
        self._last_menu = None
        self._queued_flag = app.queued > 0
        self.notifier = Notifier(app.logger)
        self._icon_meter = Meter()

        NSApplication.sharedApplication()
        NSApp.setActivationPolicy_(NSApplicationActivationPolicyAccessory)  # no Dock icon
        self.target = _Target.alloc().initWithUI_(self)
        self.item = NSStatusBar.systemStatusBar().statusItemWithLength_(NSVariableStatusItemLength)
        self.overlay = None
        try:
            self.overlay = Overlay()
        except Exception:
            app.logger.exception("recording window unavailable")
        self.tick()
        NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
            0.1, self.target, "tick:", None, True)

    # app.update_fn and app.notify_fn: called from any thread
    def update(self):
        pass  # the 100 ms tick redraws; worker threads never touch AppKit

    def notify(self, title, body):
        try:
            if self.app.cfg.get("notifications", True):
                self.notifier.send(title, body)
        except Exception as err:
            self.app.logger.error("notify failed: %s", err)

    # main thread only
    def _on_device(self) -> bool:
        return bool(self.local and self.app.cfg.get("local_mode"))

    def _status(self):
        return style.status_line(self._on_device(), getattr(self.local, "state", None),
                                 self.app.healthy, self.app.queued, self.app.hotkey_error)

    def _icon_state(self):
        if self.app.state != "idle":
            return self.app.state
        if self._on_device():     # the server doesn't matter in this mode; the models do
            return "unhealthy" if (self.local.state == "failed" or self.app.hotkey_error) else "idle"
        return "unhealthy" if (not self.app.healthy or self.app.hotkey_error) else "idle"

    # On-device mode (local.py): models load in the background on switching on
    def start_local(self, announce=True):
        if announce:
            self.notify("Voice Key", "Loading private-mode models. The first time, this downloads about 2.5 GB.")

        def ready(state, error):
            if state == "ready":
                self.notify("Voice Key", "Private mode is ready. Nothing leaves this Mac.")
            else:
                self.notify("Voice Key", f"Private-mode models failed to load: {(error or '')[:80]}")
        self.local.start(on_ready=ready)

    def _toggle_local(self):
        on = not self.app.cfg.get("local_mode", False)
        self.app.cfg["local_mode"] = on
        self.save_cfg()
        self.app.logger.info("on-device mode %s", "ON" if on else "off")
        if on:
            self.start_local()
        else:
            self.local.stop()
            self.notify("Voice Key", "Private mode off: dictations go to the server again.")

    def tick(self):
        try:
            a = self.app
            state = self._icon_state()
            now = time.monotonic()
            frame, level = 0, 0.0
            if state == "transcribing":
                frame = int(now * 3) % 3
            elif state == "recording":
                # the wave follows the mic, with the recording window's meter
                # ballistics; level in tenths, so each value is drawn once
                segs = self._icon_meter.update(getattr(a.recorder, "level_dbfs", -120.0), now)
                frame, level = int(now * 5) % 4, round(segs / SEGMENTS, 1)
            icon = (state, self._queued_flag, frame, level)
            if icon != self._last_icon:
                self._last_icon = icon
                self.item.button().setImage_(_icon_image(*icon))
                self.item.button().setToolTip_(self._status())
            self._ticks = getattr(self, "_ticks", 0) + 1
            # the queue lives on disk: look at it once a second, not ten times
            menu = None
            if self._last_menu is None or self._ticks % 10 == 0:
                queued = a.queued
                self._queued_flag = queued > 0
                menu = (a.healthy, queued, a.cfg.get("device_name"), a.hotkey_error, a.state,
                        tuple(r["at"] for r in (self.recent.items() if self.recent else [])),
                        a.cfg.get("local_mode"), getattr(self.local, "state", None),
                        len(a.queue.all_retryable()), a.cfg.get("sounds"), a.cfg.get("notifications"),
                        a.cfg.get("show_window"), int(time.monotonic() // 60))
            if menu is not None and menu != self._last_menu and a.state == "idle":
                # rebuilt only while idle: enumerating devices mid-recording
                # can race PortAudio's re-init (seen on Windows)
                self._last_menu = menu
                self.item.setMenu_(self._menu())
            item = getattr(self, "_dictate_item", None)
            if item is not None:       # the menu is rebuilt only while idle, so retitle in place
                want = self._dictate_title()
                if item.title() != want:
                    item.setTitle_(want)
                    item.setEnabled_(a.state != "transcribing")
            if self.overlay:
                self.overlay.update(a)
        except Exception:
            self.app.logger.exception("menu bar update failed")

    def _add(self, menu, title, fn=None, checked=None, key=""):
        mi = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, "act:" if fn else None, key)
        if fn:
            tag = len(self._actions) + 1
            self._actions[tag] = fn
            mi.setTag_(tag)
            mi.setTarget_(self.target)
        else:
            mi.setEnabled_(False)
        if checked is not None:
            mi.setState_(NSControlStateValueOn if checked else NSControlStateValueOff)
        menu.addItem_(mi)
        return mi

    def _menu(self):
        # Order and names shared with muesli (style.py): status, main actions,
        # Private, Microphone ▸, Settings…, Quit.
        from voice_key_win.recorder import list_input_devices

        self._actions = {}
        cfg = self.app.cfg
        menu = NSMenu.alloc().init()
        menu.setAutoenablesItems_(False)
        self._add(menu, self._status())
        menu.addItem_(NSMenuItem.separatorItem())

        dictate = self._add(menu, self._dictate_title(), self._dictate_from_menu)
        self._dictate_item = dictate
        dictate.setEnabled_(self.app.state != "transcribing")
        items = self.recent.items() if self.recent else []
        sub = NSMenu.alloc().init()
        sub.setAutoenablesItems_(False)
        for it in items:
            self._add(sub, recent.label(it), lambda t=it["text"]: self._copy_recent(t))
        rec_item = self._add(menu, "Recent", lambda: None)
        rec_item.setSubmenu_(sub)
        rec_item.setEnabled_(bool(items))
        retryable = len(self.app.queue.all_retryable())
        if retryable:
            label = f"Retry {retryable} queued " + ("clip" if retryable == 1 else "clips")
            self._add(menu, label, lambda: self.app.request_drain(include_exhausted=True))
        menu.addItem_(NSMenuItem.separatorItem())

        if self.local is not None:
            self._add(menu, "Private (on this Mac)", self._toggle_local, cfg.get("local_mode", False))
        mics = NSMenu.alloc().init()
        mics.setAutoenablesItems_(False)
        self._add(mics, "System default", lambda: self._pick_mic(None), cfg["device_name"] is None)
        try:
            names = list_input_devices()
        except Exception as err:
            self.app.logger.error("listing microphones failed: %s", err)
            names = []
        for name in names:
            self._add(mics, name, lambda n=name: self._pick_mic(n), cfg["device_name"] == name)
        mic_item = self._add(menu, "Microphone", lambda: None)
        mic_item.setSubmenu_(mics)
        menu.addItem_(NSMenuItem.separatorItem())

        self._add(menu, "Settings…", self._show_settings, key=",")
        menu.addItem_(NSMenuItem.separatorItem())
        self._add(menu, "Quit Voice Key", lambda: NSApp.terminate_(None), key="q")
        return menu

    def _dictate_title(self):
        return ("Stop dictation" if self.app.state == "recording" else "Start dictation") + f"    {style.SHORTCUT}"

    def _dictate_from_menu(self):
        threading.Thread(target=self.app.on_hotkey, daemon=True, name="menu-dictate").start()

    def _copy_recent(self, text):
        if set_clipboard_text(text):
            self.notify("Voice Key", "Copied: " + " ".join(text.split())[:80])

    def _show_settings(self):
        if self.settings is None:
            self.settings = SettingsWindow(self)
        self.settings.show()

    def menu_action(self, tag):
        fn = self._actions.get(tag)
        if fn:
            try:
                fn()
            except Exception:
                self.app.logger.exception("menu action failed")
        self._last_menu = None  # redraw checkmarks

    def _pick_mic(self, name):
        self.app.cfg["device_name"] = name
        self.save_cfg()

    def _toggle(self, key):
        self.app.cfg[key] = not self.app.cfg.get(key, True)
        self.save_cfg()

    def _open(self, path, text=False):
        subprocess.Popen(["open", "-t", str(path)] if text else ["open", str(path)])
