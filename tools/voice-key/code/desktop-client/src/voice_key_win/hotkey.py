import threading

MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000
_MODS = {"alt": MOD_ALT, "ctrl": MOD_CONTROL, "control": MOD_CONTROL,
         "shift": MOD_SHIFT, "win": MOD_WIN}
_OEM = {";": 0xBA, "=": 0xBB, ",": 0xBC, "-": 0xBD, ".": 0xBE, "/": 0xBF,
        "`": 0xC0, "[": 0xDB, "\\": 0xDC, "]": 0xDD, "'": 0xDE}


def parse_hotkey(spec: str) -> tuple[int, int]:
    parts = [p.strip().lower() for p in spec.split("+") if p.strip()]
    if not parts:
        raise ValueError(f"empty hotkey spec: {spec!r}")
    *mod_parts, key = parts
    if key in _MODS:
        raise ValueError(f"hotkey {spec!r} has no key, only modifiers")
    mods = MOD_NOREPEAT
    for m in mod_parts:
        if m not in _MODS:
            raise ValueError(f"unknown modifier {m!r} in {spec!r}")
        mods |= _MODS[m]
    if len(key) == 1 and (key.isascii() and (key.isalpha() or key.isdigit())):
        return mods, ord(key.upper())
    if key in _OEM:
        return mods, _OEM[key]
    if key.startswith("f") and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
        return mods, 0x70 + int(key[1:]) - 1
    raise ValueError(f"unknown key {key!r} in {spec!r}")


class HotkeyListener:
    """RegisterHotKey + message pump. Register and pump MUST share a thread."""

    HOTKEY_ID = 1

    def __init__(self, spec: str, on_hotkey, on_error):
        self.mods, self.vk = parse_hotkey(spec)
        self.spec = spec
        self.on_hotkey = on_hotkey
        self.on_error = on_error
        self.thread: threading.Thread | None = None
        self._tid: int | None = None
        self._ready = threading.Event()

    def start(self) -> None:
        self.thread = threading.Thread(target=self._run, daemon=True, name="hotkey")
        self.thread.start()

    def _run(self) -> None:
        import ctypes
        import ctypes.wintypes as wt

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        self._tid = kernel32.GetCurrentThreadId()
        if not user32.RegisterHotKey(None, self.HOTKEY_ID, self.mods, self.vk):
            self.on_error(f"hotkey {self.spec} is taken by another app")
            self._ready.set()
            return
        msg = wt.MSG()
        WM_HOTKEY, WM_QUIT = 0x0312, 0x0012
        self._ready.set()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY:
                try:
                    self.on_hotkey()
                except Exception:
                    # belt-and-braces: on_hotkey is expected to guard itself,
                    # but a raise here would kill the message pump, so this
                    # is the last line of defense. No logger available in
                    # this thread; on_error is for registration failures,
                    # not callback failures.
                    pass
        user32.UnregisterHotKey(None, self.HOTKEY_ID)

    def stop(self) -> None:
        """Stop the listener; must not be called from the listener thread itself (join would raise RuntimeError)."""
        self._ready.wait(timeout=2.0)
        if self._tid is not None:
            import ctypes

            ctypes.windll.user32.PostThreadMessageW(self._tid, 0x0012, 0, 0)
        if self.thread is not None:
            self.thread.join(timeout=2.0)
