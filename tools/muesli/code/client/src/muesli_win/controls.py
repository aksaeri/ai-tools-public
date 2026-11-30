"""Stop-needs-confirming state machine, name-box key handling, and hotkey specs (parsing copied from
voice-key-win's hotkey.py; tk capture added for the Settings dialog)."""

MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000
_MODS = {"alt": MOD_ALT, "ctrl": MOD_CONTROL, "control": MOD_CONTROL, "shift": MOD_SHIFT, "win": MOD_WIN}
_OEM = {";": 0xBA, "=": 0xBB, ",": 0xBC, "-": 0xBD, ".": 0xBE, "/": 0xBF,
        "`": 0xC0, "[": 0xDB, "\\": 0xDC, "]": 0xDD, "'": 0xDE}
_TK_OEM = {"semicolon": ";", "equal": "=", "comma": ",", "minus": "-", "period": ".", "slash": "/",
           "grave": "`", "bracketleft": "[", "backslash": "\\", "bracketright": "]", "apostrophe": "'"}
_TK_SHIFT, _TK_CONTROL, _TK_ALT, _TK_WIN = 0x1, 0x4, 0x20000, 0x40  # Windows tk state bits


class StopConfirm:
    def __init__(self, window_s: float = 3.0):
        self.window_s = window_s
        self._armed_at: float | None = None

    def armed(self, now: float) -> bool:
        return self._armed_at is not None and now - self._armed_at < self.window_s

    def press(self, now: float) -> str:
        if self.armed(now):
            self._armed_at = None
            return "stop"
        self._armed_at = now
        return "arm"

    def reset(self) -> None:
        self._armed_at = None


def move_selection(sel: int, delta: int, n: int) -> int:
    """Up/Down in the name box's suggestion list: one row per press, wrapping."""
    return (sel + delta) % n if n else 0


class KeyOnce:
    """On the Windows laptop each arrow press moved the list two rows: the press reached
    the handler twice, a few ms apart, sometimes in the next ~16 ms Windows
    clock tick. So while a key is held, a press counts only as auto-repeat:
    past the repeat delay and a repeat interval after the last one counted."""
    REPEAT_DELAY_MS, GAP_MS = 200, 25         # Windows: repeat delay >= 250 ms, interval >= 33 ms

    def __init__(self):
        self._last = None                     # (keysym, time) of the last press counted
        self._held_since = None               # time that key went down, until its release

    def fresh(self, keysym: str, time: int) -> bool:
        if self._last and self._last[0] == keysym:
            dt = time - self._last[1]
            if 0 <= dt < self.GAP_MS:
                return False
            held = self._held_since is not None and dt >= 0
            if held and time - self._held_since < self.REPEAT_DELAY_MS:
                return False
            if not held:
                self._held_since = time
        else:
            self._held_since = time
        self._last = (keysym, time)
        return True

    def released(self, keysym: str) -> None:
        if self._last and self._last[0] == keysym:
            self._held_since = None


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
    if len(key) == 1 and key.isascii() and (key.isalpha() or key.isdigit()):
        return mods, ord(key.upper())
    if key in _OEM:
        return mods, _OEM[key]
    if key.startswith("f") and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
        return mods, 0x70 + int(key[1:]) - 1
    raise ValueError(f"unknown key {key!r} in {spec!r}")


def format_hotkey(spec: str) -> str:
    return "+".join(p.capitalize() if len(p) > 1 else p.upper() for p in spec.split("+"))


def spec_from_tk(state: int, keysym: str) -> str | None:
    k = keysym.lower()
    if k.startswith(("control", "alt", "shift", "win", "super", "meta")):
        return None
    if k in _TK_OEM:
        k = _TK_OEM[keysym]
    elif not ((len(k) == 1 and k.isascii() and k.isalnum()) or (k.startswith("f") and k[1:].isdigit())):
        return None
    mods = []
    if state & _TK_CONTROL:
        mods.append("ctrl")
    if state & _TK_ALT:
        mods.append("alt")
    if state & _TK_SHIFT:
        mods.append("shift")
    if state & _TK_WIN:
        mods.append("win")
    if not any(m in mods for m in ("ctrl", "alt", "win")):
        return None
    return "+".join(mods + [k])
