"""macOS front end for the Voice Key app core (voice_key_win.app).

Spike, 2026-11-07, for a one-day borrowed Mac: the same experience as the
Windows tray app, built on AppKit through PyObjC. The menu bar icon and the
recording window share the main thread (AppKit allows one run loop), so a
single 100 ms timer polls the app's state and redraws both; worker threads
never touch AppKit. The window logic (meter, time, time left) is the
Windows overlay's model(), reused as is.
"""
import io
import subprocess
import tempfile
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

from voice_key_win.overlay import BASE_H, BASE_W, DARK, LIGHT, MARGIN, SEGMENTS, Meter, model
from voice_key_win.sounds import sound_path
from voice_key_win.tray import make_icon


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
    # osascript rather than UNUserNotificationCenter: the latter needs a
    # signed app bundle, and this runs from a terminal
    script = f"display notification {_applescript_str(body)} with title {_applescript_str(title)}"
    subprocess.Popen(["osascript", "-e", script],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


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


def sound_backend(kind: str, *args) -> None:
    """Same contract as the Windows backend: blocking, one cue at a time
    (the SoundPlayer's worker thread supplies the asynchrony)."""
    if kind == "beep":
        path = _beep_file(float(args[0]), float(args[1]))
    elif kind == "file":
        path = sound_path(args[0])
    else:
        return
    subprocess.run(["afplay", str(path)], check=False,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# -- helpers ---------------------------------------------------------------

def _color(hexstr: str):
    h = hexstr.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    return NSColor.colorWithSRGBRed_green_blue_alpha_(r, g, b, 1.0)


def _icon_image(state: str, queued: bool):
    buf = io.BytesIO()
    make_icon(state, queued, size=36).save(buf, format="PNG")
    data = NSData.dataWithBytes_length_(buf.getvalue(), len(buf.getvalue()))
    img = NSImage.alloc().initWithData_(data)
    img.setSize_((18, 18))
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
        self.pal = DARK if _dark_mode() else LIGHT
        w, h = BASE_W, BASE_H
        self.size = (w, h)
        style = NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel
        panel = NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(0, 0, w, h), style, NSBackingStoreBuffered, False)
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
        root = _layer_view(NSMakeRect(0, 0, w, h), _color(p["bg"]), 10.0)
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
    def __init__(self, app, config_path: Path, log_path: Path, save_cfg):
        self.app = app
        self.config_path = config_path
        self.log_path = log_path
        self.save_cfg = save_cfg
        self._actions = {}
        self._last_icon = None
        self._last_menu = None
        self._queued_flag = app.queued > 0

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
                notify(title, body)
        except Exception as err:
            self.app.logger.error("notify failed: %s", err)

    # main thread only
    def _status(self):
        if self.app.hotkey_error:
            return f"HOTKEY ERROR: {self.app.hotkey_error}"
        h = "ok" if self.app.healthy else "unreachable"
        return f"server: {h} · {self.app.queued} queued"

    def _icon_state(self):
        if self.app.state != "idle":
            return self.app.state
        return "unhealthy" if (not self.app.healthy or self.app.hotkey_error) else "idle"

    def tick(self):
        try:
            a = self.app
            icon = (self._icon_state(), self._queued_flag)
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
                menu = (a.healthy, queued, a.cfg.get("device_name"), a.hotkey_error,
                        len(a.queue.all_retryable()), a.cfg.get("sounds"), a.cfg.get("notifications"),
                        a.cfg.get("show_window"), int(time.monotonic() // 60))
            if menu is not None and menu != self._last_menu and a.state == "idle":
                # rebuilt only while idle: enumerating devices mid-recording
                # can race PortAudio's re-init (seen on Windows)
                self._last_menu = menu
                self.item.setMenu_(self._menu())
            if self.overlay:
                self.overlay.update(a)
        except Exception:
            self.app.logger.exception("menu bar update failed")

    def _add(self, menu, title, fn=None, checked=None):
        mi = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, "act:" if fn else None, "")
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
        from voice_key_win.recorder import list_input_devices

        self._actions = {}
        cfg = self.app.cfg
        menu = NSMenu.alloc().init()
        menu.setAutoenablesItems_(False)
        self._add(menu, self._status())
        menu.addItem_(NSMenuItem.separatorItem())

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

        retryable = len(self.app.queue.all_retryable())
        if retryable:
            label = f"Retry {retryable} queued " + ("clip" if retryable == 1 else "clips")
            self._add(menu, label, lambda: self.app.request_drain(include_exhausted=True))
        self._add(menu, "Open log", lambda: self._open(self.log_path))
        self._add(menu, "Open config", lambda: self._open(self.config_path, text=True))
        menu.addItem_(NSMenuItem.separatorItem())
        self._add(menu, "Sounds", lambda: self._toggle("sounds"), cfg["sounds"])
        self._add(menu, "Notifications", lambda: self._toggle("notifications"), cfg["notifications"])
        self._add(menu, "Recording window", lambda: self._toggle("show_window"),
                  cfg.get("show_window", True))
        menu.addItem_(NSMenuItem.separatorItem())
        self._add(menu, "Quit", lambda: NSApp.terminate_(None))
        return menu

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
