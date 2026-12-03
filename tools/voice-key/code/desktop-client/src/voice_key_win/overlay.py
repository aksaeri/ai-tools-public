"""The recording window: a small strip at the bottom centre of the screen
while a dictation is recording or sending, so he can see the mic is
hearing him and how long he has been talking.

Modelled on muesli's recording window (Windows 11 look, fixed size, calm
level meter), but it never takes keyboard focus: he dictates into another
app and pastes there, so the window is shown and hidden through Win32 with
"no activate" flags rather than through Tk.

model() holds every decision and is tested off Windows; TkOverlay only
draws what it returns.
"""
import math

import numpy as np

# Calm meter, copied from muesli's levels.py: it shows that sound arrives,
# not how loud it is. Five segments, thresholds in dBFS, slow decay.
_THRESH = (-55.0, -45.0, -38.0, -31.0, -24.0)
SEGMENTS = len(_THRESH)

# The last stretch before the safety stop shows the time left instead of
# the time so far (the Android mic uses the same 30 s).
WARN_S = 30

BASE_W, BASE_H = 168, 40   # logical px at 100% scaling
MARGIN = 16                # above the taskbar


def rms_dbfs(block) -> float:
    block = np.asarray(block)
    if block.size == 0:
        return -120.0
    ms = float(np.mean((block.astype(np.float64) / 32768.0) ** 2))
    return -120.0 if ms <= 1e-12 else 10 * math.log10(ms)


def segments_for_dbfs(db: float) -> int:
    return sum(1 for th in _THRESH if db >= th)


class Meter:
    def __init__(self, decay_s: float = 0.3):
        self.decay_s = decay_s
        self.value = 0
        self._since = 0.0

    def update(self, db: float, now: float) -> int:
        target = segments_for_dbfs(db)
        if target >= self.value:
            self.value, self._since = target, now
        else:
            steps = int((now - self._since) / self.decay_s)
            if steps:
                self.value = max(target, self.value - steps)
                self._since = now
        return self.value


def fmt_time(seconds: float) -> str:
    m, s = divmod(max(0, int(seconds)), 60)
    return f"{m}:{s:02d}"


def model(state: str, elapsed: float, max_s: float, segments: int) -> dict:
    """What the window shows. visible False hides it."""
    if state == "recording":
        left = max_s - elapsed
        if left <= WARN_S:
            # rounded up, so it reads 0:01 rather than 0:00 in the last second
            return {"visible": True, "dot": "rec", "meter": segments,
                    "text": f"{fmt_time(math.ceil(left))} left", "tone": "warn"}
        return {"visible": True, "dot": "rec", "meter": segments,
                "text": fmt_time(elapsed), "tone": "normal"}
    if state == "transcribing":
        return {"visible": True, "dot": "busy", "meter": None,
                "text": "Sending…", "tone": "muted"}
    return {"visible": False}


def origin(work, size, margin: int = MARGIN) -> tuple[int, int]:
    """Bottom centre of the work area (clear of muesli's bottom-right window)."""
    left, top, right, bottom = work
    w, h = size
    return left + (right - left - w) // 2, bottom - h - margin


LIGHT = dict(bg="#f9f9f9", fg="#1a1a1a", muted="#5f5f5f", track="#e1e1e1", border="#e5e5e5",
             rec="#c42b1c", busy="#8a5300", warn="#8a5300", level="#0f7b0f")
DARK = dict(bg="#2c2c2c", fg="#ffffff", muted="#c5c5c5", track="#474747", border="#3d3d3d",
            rec="#ff99a4", busy="#fce100", warn="#fce100", level="#6ccb5f")


class TkOverlay:
    """Owns Tk on the main thread. Polls the app ten times a second; never
    called from other threads."""

    TICK_MS = 100

    def __init__(self, app, logger):
        import tkinter as tk
        from tkinter import font as tkfont

        from . import winglue

        self.app = app
        self.logger = logger
        self.winglue = winglue
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.report_callback_exception = lambda *exc: logger.error("tk callback failed", exc_info=exc)
        self.scale = self.root.winfo_fpixels("1i") / 96.0
        self.pal = LIGHT if winglue.apps_use_light_theme() else DARK
        fams = set(tkfont.families())
        self.family = "Segoe UI Variable Text" if "Segoe UI Variable Text" in fams else "Segoe UI"
        self.meter = Meter()
        self.hwnd = None
        self.shown = False
        self._last = None
        self._quitting = False
        self._settings_wanted = False
        self.settings = None
        self.settings_ctx = None       # (cfg, save, log_path, config_path, shortcut), set by __main__
        self._build(tk)

    def px(self, v: float) -> int:
        return max(1, round(v * self.scale))

    def _build(self, tk) -> None:
        p, px = self.pal, self.px
        self.size = (px(BASE_W), px(BASE_H))
        w, h = self.size
        win = tk.Toplevel(self.root, bg=p["bg"], highlightthickness=1, highlightbackground=p["border"])
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.attributes("-alpha", 0.0)            # mapped once, invisibly, to get a real window
        win.geometry(f"{w}x{h}+0+0")
        self.win = win
        self.canvas = tk.Canvas(win, width=w, height=h, bg=p["bg"], highlightthickness=0)
        self.canvas.place(x=0, y=0)
        c = self.canvas
        cy = h // 2
        d = px(10)
        self.dot = c.create_oval(px(14), cy - d // 2, px(14) + d, cy - d // 2 + d, fill=p["rec"], outline="")
        seg_w, gap, seg_h = px(5), px(2), px(12)
        x0 = px(34)
        self.segs = [c.create_rectangle(x0 + i * (seg_w + gap), cy - seg_h // 2,
                                        x0 + i * (seg_w + gap) + seg_w, cy - seg_h // 2 + seg_h,
                                        fill=p["track"], outline="") for i in range(SEGMENTS)]
        self.text = c.create_text(w - px(14), cy, text="", anchor="e", fill=p["fg"],
                                  font=(self.family, -px(14), "normal"))
        win.update_idletasks()
        win.deiconify()
        win.update()
        self.hwnd = self.winglue.overlay_hwnd(win)
        self.winglue.make_no_activate(self.hwnd)
        self.winglue.round_corners(self.hwnd)
        self.winglue.hide_window(self.hwnd)
        win.attributes("-alpha", 1.0)

    def _draw(self, m: dict) -> None:
        p, c = self.pal, self.canvas
        c.itemconfigure(self.dot, fill=p[m["dot"]])
        lit = m["meter"]
        for i, seg in enumerate(self.segs):
            if lit is None:
                c.itemconfigure(seg, state="hidden")
            else:
                c.itemconfigure(seg, state="normal", fill=p["level"] if i < lit else p["track"])
        tone = {"normal": p["fg"], "warn": p["warn"], "muted": p["muted"]}[m["tone"]]
        c.itemconfigure(self.text, text=m["text"], fill=tone)

    def request_settings(self) -> None:
        """Called from the tray's thread: the next tick opens Settings."""
        self._settings_wanted = True

    def _open_settings(self) -> None:
        from .settings_win import SettingsWindow

        if self.settings is not None:
            self.settings.show()
            return
        cfg, save, log_path, config_path, shortcut = self.settings_ctx
        self.settings = SettingsWindow(self.root, cfg, save, log_path, config_path, shortcut,
                                       self.family, self.pal)

    def tick(self) -> None:
        import time

        if self._quitting:
            self.root.quit()
            return
        if self._settings_wanted and self.settings_ctx:
            self._settings_wanted = False
            try:
                self._open_settings()
            except Exception:
                self.logger.exception("settings window failed")
        try:
            a = self.app
            want = a.cfg.get("show_window", True)
            rec = a.recorder
            segs = self.meter.update(getattr(rec, "level_dbfs", -120.0), time.monotonic()) \
                if a.state == "recording" else 0
            m = model(a.state, rec.seconds(), a.cfg["max_recording_seconds"], segs) if want \
                else {"visible": False}
            if m != self._last:
                self._last = m
                if m["visible"]:
                    self._draw(m)
                    if not self.shown:
                        x, y = origin(self.winglue.work_area(), self.size)
                        self.winglue.show_no_activate(self.hwnd, x, y)
                        self.shown = True
                elif self.shown:
                    self.winglue.hide_window(self.hwnd)
                    self.shown = False
        except Exception:
            self.logger.exception("recording window update failed")
        self.root.after(self.TICK_MS, self.tick)

    def run(self) -> None:
        self.root.after(self.TICK_MS, self.tick)
        self.root.mainloop()

    def quit(self) -> None:
        # called from the tray's thread, so it only sets a flag; the next
        # tick, on the Tk thread, ends the loop
        self._quitting = True
