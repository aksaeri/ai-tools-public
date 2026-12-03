"""Settings… on Windows: a small Tk window, laid out like the Mac app's and
muesli's (shared design, 4 Dec 2026): the shortcut, the toggles, then Open
log and Open config file.

It runs on the Tk thread that owns the recording window. The tray asks for it
from its own thread through TkOverlay.request_settings(), and the overlay's
tick opens it.
"""
from __future__ import annotations

import os

TOGGLES = [("sounds", "Sounds"), ("notifications", "Notifications"), ("show_window", "Recording window")]


class SettingsWindow:
    def __init__(self, root, cfg, save, log_path, config_path, shortcut: str, family: str, pal: dict):
        import tkinter as tk

        self.cfg, self.save = cfg, save
        self.log_path, self.config_path = log_path, config_path
        win = tk.Toplevel(root, bg=pal["bg"], padx=18, pady=14)
        win.title("Voice Key Settings")
        win.resizable(False, False)
        win.protocol("WM_DELETE_WINDOW", self.close)
        font = (family, 10)
        tk.Label(win, text=f"Dictation shortcut: {shortcut}  (press to start, again to stop)",
                 bg=pal["bg"], fg=pal["fg"], font=font).pack(anchor="w", pady=(0, 10))
        self.vars = {}
        for key, title in TOGGLES:
            v = tk.BooleanVar(value=bool(cfg.get(key, True)))
            tk.Checkbutton(win, text=title, variable=v, command=lambda k=key, v=v: self.toggled(k, v.get()),
                           bg=pal["bg"], fg=pal["fg"], selectcolor=pal["bg"], activebackground=pal["bg"],
                           activeforeground=pal["fg"], font=font).pack(anchor="w")
            self.vars[key] = v
        row = tk.Frame(win, bg=pal["bg"])
        row.pack(anchor="w", pady=(12, 0))
        tk.Button(row, text="Open log", command=lambda: _open(self.log_path), font=font).pack(side="left")
        tk.Button(row, text="Open config file", command=lambda: _open(self.config_path),
                  font=font).pack(side="left", padx=(8, 0))
        self.win = win
        self.show()

    def show(self):
        for key, v in self.vars.items():
            v.set(bool(self.cfg.get(key, True)))
        self.win.deiconify()
        self.win.lift()
        self.win.focus_force()       # Settings is the one window of ours that should take focus

    def toggled(self, key, on):
        self.cfg[key] = bool(on)
        self.save()

    def close(self):
        self.win.withdraw()


def _open(path):
    try:
        os.startfile(path)
    except Exception:
        pass
