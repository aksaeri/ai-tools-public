"""The recording window (tkinter): fixed size in every state, Windows 11
look, borderless, always on top. It draws app.model() and forwards clicks;
all decisions live in app.py and layout.py."""
import queue
import tkinter as tk
from tkinter import font as tkfont

from . import winglue
from .controls import KeyOnce, format_hotkey, move_selection, spec_from_tk
from .icons import make_icon
from .layout import BASE_W, drag_origin, popup_origin, scaled_size, widget_origin

LIGHT = dict(bg="#f9f9f9", fg="#1a1a1a", muted="#5f5f5f", acc="#005fb8", meter="#0f7b0f", track="#e1e1e1", amb="#8a5300",
             btn="#fbfbfb", border="#e5e5e5", stop="#c42b1c", stopfg="#ffffff", paus="#2f6fde", sel="#e8e8e8")
DARK = dict(bg="#2c2c2c", fg="#ffffff", muted="#c5c5c5", acc="#60cdff", meter="#6ccb5f", track="#474747", amb="#fce100",
            btn="#373737", border="#3d3d3d", stop="#ff99a4", stopfg="#1a1a1a", paus="#7fb0ff", sel="#3d3d3d")
G_PAUSE, G_PLAY, G_STOP, G_CLOSE = "", "", "", ""
POP_W, ROW_H = 230, 28
NAV_KEYS = ("Up", "Down", "Return", "Escape")


class TkUi:
    def __init__(self, logger):
        self.logger = logger
        self.root = tk.Tk()
        self.root.withdraw()
        # pythonw has no stderr: send Tk event-handler tracebacks to the log instead
        self.root.report_callback_exception = lambda *exc: self.logger.error("tk callback failed", exc_info=exc)
        self.app = None
        self._q: queue.Queue = queue.Queue()
        self.scale = self.root.winfo_fpixels("1i") / 96.0
        self.pal = LIGHT if winglue.apps_use_light_theme() else DARK
        fams = set(tkfont.families())
        self.icon_family = "Segoe Fluent Icons" if "Segoe Fluent Icons" in fams else "Segoe MDL2 Assets"
        self.text_family = "Segoe UI Variable Text" if "Segoe UI Variable Text" in fams else "Segoe UI"
        try:                              # the muesli icon, not Tk's feather, on every decorated window
            from PIL import ImageTk
            self._icons = [ImageTk.PhotoImage(make_icon("rec", self.px(n)), master=self.root) for n in (32, 16)]
            self.root.iconphoto(True, *self._icons)
        except Exception as err:
            self.logger.warning("window icon not set: %s", err)
        self.win = None
        self.pop = None
        self._sugg = []
        self._sel = 0
        self._keys = KeyOnce()
        self._drag = None
        self._handles = set()
        self._line_kind = ""
        self._idle = None
        self._placeholder = True
        self.root.after(30, self._pump)

    # -- plumbing -----------------------------------------------------------
    def attach(self, app) -> None:
        self.app = app

    def px(self, v: float) -> int:
        return max(1, round(v * self.scale))

    def font(self, size: float, weight: str = "normal", icon: bool = False):
        return (self.icon_family if icon else self.text_family, -self.px(size), weight)

    def post(self, fn, *args) -> None:
        self._q.put((fn, args))

    def _pump(self) -> None:
        try:
            while True:
                fn, args = self._q.get_nowait()
                try:
                    fn(*args)
                except Exception:
                    self.logger.exception("ui task failed")
        except queue.Empty:
            pass
        self.root.after(30, self._pump)

    def every(self, ms: int, fn) -> None:
        def loop():
            try:
                fn()
            except Exception:
                self.logger.exception("periodic ui task failed")
            self.root.after(ms, loop)
        self.root.after(ms, loop)

    def mainloop(self) -> None:
        self.every(2000, self._keep_on_top)
        self.root.mainloop()

    def quit(self) -> None:
        self.root.quit()

    # -- window -------------------------------------------------------------
    def show_widget(self) -> None:
        if self.win is None:
            self._build()
        self.win.deiconify()
        self._keep_on_top()

    def hide_widget(self) -> None:
        self._close_pop()
        if self.win is not None:
            self.win.withdraw()

    def _keep_on_top(self) -> None:
        if self.win is not None and self.win.state() != "withdrawn":
            self.win.attributes("-topmost", True)
            self.win.lift()

    def _build(self) -> None:
        p, px = self.pal, self.px
        w, h = scaled_size(self.scale)
        self.win = tk.Toplevel(self.root, bg=p["bg"], highlightthickness=1, highlightbackground=p["border"])
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        x, y = widget_origin(winglue.work_area(), (w, h), self.app.cfg.get("widget_pos"))
        self.win.geometry(f"{w}x{h}+{x}+{y}")
        self.win.update_idletasks()
        winglue.round_corners(self.win)

        def lbl(text="", size=12, weight="normal", fg=None, icon=False, **kw):
            return tk.Label(self.win, text=text, bg=p["bg"], fg=fg or p["fg"], font=self.font(size, weight, icon), **kw)

        # top row
        self.dot = tk.Canvas(self.win, width=px(8), height=px(8), bg=p["bg"], highlightthickness=0)
        self.dot_id = self.dot.create_oval(0, 0, px(8) - 1, px(8) - 1, fill=p["stop"], outline="")
        self.dot.place(x=px(10), y=px(14))
        self.status = lbl("Recording", 12, "bold")
        self.status.place(x=px(24), y=px(9), height=px(18))
        self.timer = lbl("0:00", 12)
        self.timer.place(x=px(BASE_W - 30), y=px(9), height=px(18), anchor="ne")
        close = lbl(G_CLOSE, 10, icon=True, fg=p["muted"], cursor="hand2")
        close.place(x=px(BASE_W - 26), y=px(9), width=px(16), height=px(18))
        close.bind("<Button-1>", lambda e: (self.hide_widget(), self.app.widget_hidden()))

        # sources row
        self.dev_btn, self.meter = {}, {}
        for track, label, x0 in (("mic", "You", 10), ("call", "Call", 122)):
            b = lbl(f"{label} ▾", 12, cursor="hand2")
            b.place(x=px(x0), y=px(33), width=px(48), height=px(20))
            b.bind("<Button-1>", lambda e, t=track: self._device_menu(t))
            self.dev_btn[track] = b
            c = tk.Canvas(self.win, width=px(33), height=px(10), bg=p["bg"], highlightthickness=0)
            c.place(x=px(x0 + 50), y=px(38))
            self.meter[track] = [c.create_rectangle(px(i * 7), 0, px(i * 7 + 5), px(10), fill=p["track"], outline="")
                                 for i in range(5)]
            self.meter[track + "_c"] = c

        # controls row
        self.chips = lbl("", 12, fg=p["fg"])
        self.chips.place(x=px(10), y=px(59), height=px(32))
        self.name_var = tk.StringVar()
        self.entry = tk.Entry(self.win, textvariable=self.name_var, bg=p["btn"], fg=p["muted"], relief="flat",
                              insertbackground=p["fg"], font=self.font(12), highlightthickness=1,
                              highlightbackground=p["border"], highlightcolor=p["acc"])
        self._place_entry(0)
        self._set_placeholder()
        self.entry.bind("<FocusIn>", self._entry_focus)
        self.entry.bind("<FocusOut>", lambda e: self.root.after(150, self._close_pop))
        self.entry.bind("<Button-1>", lambda e: (self.win.focus_force(), self.entry.focus_set()))
        self.entry.bind("<KeyRelease>", self._entry_key)
        self.entry.bind("<KeyPress>", self._entry_press)    # the one handler for Up/Down/Return/Escape
        self.pause_btn = tk.Label(self.win, text=G_PAUSE, bg=p["btn"], fg=p["fg"], font=self.font(12, icon=True),
                                  highlightthickness=1, highlightbackground=p["border"], cursor="hand2")
        self.pause_btn.place(x=px(BASE_W - 92), y=px(59), width=px(36), height=px(32))
        self.pause_btn.bind("<Button-1>", lambda e: self.app.toggle_pause())
        self.stop_btn = tk.Label(self.win, text=G_STOP, bg=p["stop"], fg=p["stopfg"], font=self.font(12, icon=True),
                                 cursor="hand2")
        self.stop_btn.place(x=px(BASE_W - 60), y=px(59), width=px(50), height=px(32))
        self.stop_btn.bind("<Button-1>", lambda e: self.app.primary_button())

        # reserved bottom line (the Discard link for the first two minutes)
        self.line = lbl("", 11, fg=p["muted"], anchor="w")
        self.line.place(x=px(10), y=px(97), width=px(220), height=px(14))
        self.line.bind("<Button-1>", lambda e: self._line_kind.startswith("discard") and self.app.press_discard())

        # the whole window drags like a title bar, except its controls. Bound once on the
        # Toplevel, whose bindtag every child carries, and filtered by the widget pressed.
        self._handles = {self.win, self.status, self.timer, self.dot, self.chips, self.line,
                         self.meter["mic_c"], self.meter["call_c"]}
        self.win.bind("<ButtonPress-1>", self._drag_start)
        self.win.bind("<B1-Motion>", self._drag_move)
        self.win.bind("<ButtonRelease-1>", self._drag_end)

    def _place_controls(self, idle: bool) -> None:
        """Idle: one wide Record button where Pause and Stop sit, no name box."""
        px = self.px
        if idle:
            self.pause_btn.place_forget()
            self.entry.place_forget()
            self.stop_btn.place(x=px(BASE_W - 92), y=px(59), width=px(82), height=px(32))
            self.stop_btn.config(text="Record", font=self.font(12, "bold"))
        else:
            self.pause_btn.place(x=px(BASE_W - 92), y=px(59), width=px(36), height=px(32))
            self.stop_btn.place(x=px(BASE_W - 60), y=px(59), width=px(50), height=px(32))
            self._place_entry(self.chips.winfo_reqwidth() if self.chips.cget("text") else 0)

    def _place_entry(self, chip_px: int) -> None:
        x = self.px(10) + chip_px + (self.px(4) if chip_px else 0)
        self.entry.place(x=x, y=self.px(61), width=self.px(10 + 132) - x, height=self.px(28))

    # -- drawing ----------------------------------------------------------------
    def render(self, m: dict) -> None:
        if self.win is None:
            return
        p = self.pal
        idle = bool(m.get("idle"))
        if idle != self._idle:
            self._idle = idle
            self._place_controls(idle)
        self.status.config(text=m["status"])
        self.dot.itemconfig(self.dot_id, fill=p["paus"] if m["paused"] else p["stop"])
        self.timer.config(text=m["elapsed"])
        for track in ("mic", "call"):
            c = self.meter[track + "_c"]
            for i, rid in enumerate(self.meter[track]):
                c.itemconfig(rid, fill=p["meter"] if i < m["meters"][track] else p["track"])
            warn = m["warn_side"] == track
            self.dev_btn[track].config(fg=p["amb"] if warn else p["fg"], font=self.font(12, "bold" if warn else "normal"))
        self.pause_btn.config(text=G_PLAY if m["paused"] else G_PAUSE)
        if idle:
            pass
        elif m["stop_label"]:
            self.stop_btn.config(text=m["stop_label"], font=self.font(12, "bold"))
        else:
            self.stop_btn.config(text=G_STOP, font=self.font(12, icon=True))
        if self.chips.cget("text") != m["chips"] and not idle:
            self.chips.config(text=m["chips"])
            self.win.update_idletasks()
            self._place_entry(self.chips.winfo_reqwidth() if m["chips"] else 0)
            if self._placeholder:
                self._set_placeholder()
        text, kind = m["line"]
        self._line_kind = kind
        link = kind.startswith("discard")
        self.line.config(text=text, fg=p["amb"] if kind == "warn" else p["acc"] if link else p["muted"],
                         font=self.font(11, "bold" if kind in ("warn", "discard_armed") else "normal",),
                         cursor="hand2" if link else "")

    # -- dragging -----------------------------------------------------------------
    # The pointer is read when each event is handled (GetCursorPos), not taken from the
    # event: Tk on Windows can give x_root relative to where the window was when the
    # event was queued, so the window lagged or overshot and crept up and right.
    def _drag_start(self, e):
        if e.widget not in self._handles or (e.widget is self.line and self._line_kind.startswith("discard")):
            return
        self._drag = ((self.win.winfo_x(), self.win.winfo_y()), self.root.winfo_pointerxy(), False)

    def _drag_move(self, e):
        if self._drag:
            win0, ptr0, _ = self._drag
            x, y = drag_origin(win0, ptr0, self.root.winfo_pointerxy())
            self._drag = (win0, ptr0, True)
            self.win.geometry(f"+{x}+{y}")

    def _drag_end(self, e):
        if self._drag:
            moved, self._drag = self._drag[2], None
            if moved:
                x, y = widget_origin(winglue.work_area(), (self.win.winfo_width(), self.win.winfo_height()),
                                     [self.win.winfo_x(), self.win.winfo_y()])
                self.win.geometry(f"+{x}+{y}")
                self.app.save_widget_pos(x, y)

    def move_home(self) -> None:
        """Back to bottom-right (Reset window position in the tray menu)."""
        if self.win is not None:
            x, y = widget_origin(winglue.work_area(), (self.win.winfo_width(), self.win.winfo_height()))
            self.win.geometry(f"+{x}+{y}")

    # -- device menus ----------------------------------------------------------------
    def _device_menu(self, track: str) -> None:
        if self.app.recorder:
            names = self.app.recorder.device_names(track)
        else:
            try:
                from .capture import list_devices
                names = list_devices(track)
            except Exception as err:
                self.logger.warning("device list unavailable: %s", err)
                names = []
        current = self.app.cfg.get(f"{track}_name")
        p = self.pal
        menu = tk.Menu(self.win, tearoff=0, font=self.font(12), bg=p["bg"], fg=p["fg"], activebackground=p["sel"],
                       activeforeground=p["fg"], disabledforeground=p["muted"], relief="flat", borderwidth=1)
        labels = ["Microphone" if track == "mic" else "Call sound comes from"]
        menu.add_command(label=labels[0], state="disabled")
        for label, value in [("System default", None)] + [(n, n) for n in names]:
            mark = "\u2713  " if value == current else "      "
            labels.append(mark + label)
            menu.add_command(label=labels[-1], command=lambda v=value: self.app.choose_device(track, v))
        # Left of the window like the name list, so the topmost window never covers it. Tk's
        # requested size for a native Windows menu can be short, so also estimate it from the labels.
        menu.update_idletasks()
        f = tkfont.Font(root=self.root, font=self.font(12))
        mw = max(menu.winfo_reqwidth(), max(f.measure(l) for l in labels) + self.px(48))
        mh = max(menu.winfo_reqheight(), len(labels) * self.px(22) + self.px(8))
        x, y = popup_origin((self.win.winfo_x(), self.win.winfo_y(), self.win.winfo_width(), self.win.winfo_height()),
                            (mw, mh), winglue.work_area())
        menu.tk_popup(x, y)

    # -- name box -----------------------------------------------------------------------
    def _set_placeholder(self) -> None:
        added = self.app.session.manifest["people"] if self.app and self.app.session else []
        self._placeholder = True
        self.name_var.set("" if added else "Add person")
        self.entry.config(fg=self.pal["muted"])

    def _entry_focus(self, e) -> None:
        if self._placeholder:
            self._placeholder = False
            self.name_var.set("")
            self.entry.config(fg=self.pal["fg"])
        self._suggest()

    def _entry_press(self, e):
        if e.keysym not in NAV_KEYS:
            return None                       # typing: Tk's Entry bindings insert the character
        if self._keys.fresh(e.keysym, e.time):
            if e.keysym in ("Down", "Up"):
                self._move_sel(1 if e.keysym == "Down" else -1)
            elif e.keysym == "Return":
                self._pick(self._sel)
            else:
                self._close_pop()
                self.win.focus_set()
        else:
            self.logger.info("name box: ignored a repeat delivery of %s at %s", e.keysym, e.time)
        return "break"

    def _entry_key(self, e) -> None:
        if e.keysym in NAV_KEYS:
            self._keys.released(e.keysym)
        else:
            self._sel = 0
            self._suggest()

    def _suggest(self) -> None:
        q = "" if self._placeholder else self.name_var.get()
        added = [p["name"] for p in self.app.session.manifest["people"]] if self.app.session else []
        head, self._sugg = self.app.people.suggestions(q, exclude=added)
        if not self._sugg:
            self._close_pop()
            return
        self._sel = min(self._sel, len(self._sugg) - 1)
        self._draw_pop(head)

    def _draw_pop(self, head: str) -> None:
        p, px = self.pal, self.px
        rows = len(self._sugg) + (1 if head else 0)
        pw, ph = px(POP_W), px(ROW_H) * rows + px(8)
        if self.pop is None:
            self.pop = tk.Toplevel(self.root, bg=p["bg"], highlightthickness=1, highlightbackground=p["border"])
            self.pop.overrideredirect(True)
            self.pop.attributes("-topmost", True)
        for c in self.pop.winfo_children():
            c.destroy()
        wx, wy = self.win.winfo_x(), self.win.winfo_y()
        ww, wh = self.win.winfo_width(), self.win.winfo_height()
        x, y = popup_origin((wx, wy, ww, wh), (pw, ph), winglue.work_area())
        self.pop.geometry(f"{pw}x{ph}+{x}+{y}")
        row_y = px(4)
        if head:
            tk.Label(self.pop, text=head, bg=p["bg"], fg=p["muted"], font=self.font(11), anchor="w").place(
                x=px(10), y=row_y, width=pw - px(20), height=px(ROW_H))
            row_y += px(ROW_H)
        for i, s in enumerate(self._sugg):
            bg = p["sel"] if i == self._sel else p["bg"]
            text = f'New: "{s.name}"' if s.new else s.name
            r = tk.Label(self.pop, text=text, bg=bg, fg=p["fg"], font=self.font(12), anchor="w", cursor="hand2")
            r.place(x=px(4), y=row_y, width=pw - px(8), height=px(ROW_H))
            r.bind("<Button-1>", lambda e, i=i: self._pick(i))
            if s.hint:
                h = tk.Label(self.pop, text=s.hint, bg=bg, fg=p["muted"], font=self.font(11), anchor="e")
                h.place(x=pw - px(110), y=row_y, width=px(100), height=px(ROW_H))
                h.bind("<Button-1>", lambda e, i=i: self._pick(i))
            row_y += px(ROW_H)

    def _move_sel(self, d: int) -> None:
        if self._sugg:
            self._sel = move_selection(self._sel, d, len(self._sugg))
            self._suggest()

    def _pick(self, i: int) -> None:
        if 0 <= i < len(self._sugg):
            self.app.add_person(self._sugg[i])
        self._sugg, self._sel = [], 0
        self._close_pop()
        self.win.focus_set()
        self._set_placeholder()

    def _close_pop(self) -> None:
        if self.pop is not None:
            self.pop.destroy()
            self.pop = None

    # -- settings ------------------------------------------------------------------------
    def open_settings(self, on_save, suspend, resume, actions=()) -> None:
        """actions: (label, fn) buttons below the shortcuts: Reset window position, Open log,
        Open config file (shared design with Voice Key)."""
        p = self.pal
        suspend()
        dlg = tk.Toplevel(self.root, bg=p["bg"], padx=self.px(16), pady=self.px(12))
        dlg.title("muesli Settings")
        dlg.attributes("-topmost", True)
        dlg.resizable(False, False)
        specs = {"record": self.app.cfg["hotkey_record"], "pause": self.app.cfg["hotkey_pause"]}
        err = tk.StringVar()
        saved = {"done": False}

        def field(row, key, label):
            tk.Label(dlg, text=label, bg=p["bg"], fg=p["fg"], font=self.font(12)).grid(row=row, column=0, sticky="w", pady=4)
            var = tk.StringVar(value=format_hotkey(specs[key]))
            e = tk.Entry(dlg, textvariable=var, width=18, font=self.font(12), justify="center")
            e.grid(row=row, column=1, padx=(12, 0), pady=4)

            def key_press(ev):
                spec = spec_from_tk(ev.state, ev.keysym)
                if spec:
                    specs[key] = spec
                    var.set(format_hotkey(spec))
                    err.set("")
                return "break"
            e.bind("<KeyPress>", key_press)

        tk.Label(dlg, text="Click a box, then press the new shortcut.", bg=p["bg"], fg=p["muted"],
                 font=self.font(11)).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 8))
        field(1, "record", "Record / stop")
        field(2, "pause", "Pause / resume")
        tk.Label(dlg, textvariable=err, bg=p["bg"], fg=p["amb"], font=self.font(11), wraplength=self.px(300),
                 justify="left").grid(row=3, column=0, columnspan=2, sticky="w")

        def save():
            msg = on_save(specs["record"], specs["pause"])
            if msg:
                err.set(msg)
                return
            saved["done"] = True
            dlg.destroy()

        def close():
            dlg.destroy()

        def on_destroy(e):
            if e.widget is dlg and not saved["done"]:
                resume()
        dlg.bind("<Destroy>", on_destroy)
        tools = tk.Frame(dlg, bg=p["bg"])
        tools.grid(row=4, column=0, columnspan=2, sticky="w", pady=(12, 0))
        for label, fn in actions:
            tk.Button(tools, text=label, command=fn).pack(side="left", padx=(0, 8))
        bar = tk.Frame(dlg, bg=p["bg"])
        bar.grid(row=5, column=0, columnspan=2, sticky="e", pady=(12, 0))
        tk.Button(bar, text="Cancel", command=close, width=9).pack(side="right")
        tk.Button(bar, text="Save", command=save, width=9).pack(side="right", padx=(0, 8))
        dlg.update_idletasks()
        # wide enough that the title bar shows the whole title beside the icon and caption buttons
        need = tkfont.Font(root=self.root, family="Segoe UI", size=9).measure(dlg.title()) + self.px(200)
        dlg.grid_columnconfigure(0, weight=1)          # any extra width goes between labels and boxes
        dlg.minsize(max(dlg.winfo_reqwidth(), need), dlg.winfo_reqheight())
        if p is DARK:
            winglue.dark_title_bar(dlg)
