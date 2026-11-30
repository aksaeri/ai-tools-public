"""RegisterHotKey + message pump for several named hotkeys (pattern copied
from voice-key-win). Register and pump MUST share a thread."""
import threading

from .controls import format_hotkey, parse_hotkey

WM_HOTKEY, WM_QUIT = 0x0312, 0x0012


class HotkeyListener:
    def __init__(self, bindings: dict[str, str], on_hotkey, on_error):
        self.specs = dict(bindings)
        self.parsed = {name: parse_hotkey(spec) for name, spec in bindings.items()}
        self.on_hotkey, self.on_error = on_hotkey, on_error
        self.thread: threading.Thread | None = None
        self._tid: int | None = None
        self._ready = threading.Event()
        self.failed: list[str] = []

    def start(self) -> None:
        self.thread = threading.Thread(target=self._run, daemon=True, name="hotkeys")
        self.thread.start()

    def wait_ready(self, timeout: float = 2.0) -> list[str]:
        self._ready.wait(timeout)
        return list(self.failed)

    def _run(self) -> None:
        import ctypes
        import ctypes.wintypes as wt
        user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
        self._tid = kernel32.GetCurrentThreadId()
        ids = {}
        for i, (name, (mods, vk)) in enumerate(self.parsed.items(), start=1):
            if user32.RegisterHotKey(None, i, mods, vk):
                ids[i] = name
            else:
                self.failed.append(name)
                self.on_error(name, f"Shortcut {format_hotkey(self.specs[name])} is used by another app. "
                                    "Change it in Settings.")
        self._ready.set()
        msg = wt.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY and msg.wParam in ids:
                try:
                    self.on_hotkey(ids[msg.wParam])
                except Exception:
                    pass        # a raise here would kill the pump; on_hotkey only posts to the UI queue
        for i in ids:
            user32.UnregisterHotKey(None, i)

    def stop(self) -> None:
        """Must not be called from the listener thread itself."""
        self._ready.wait(timeout=2.0)
        if self._tid is not None:
            import ctypes
            ctypes.windll.user32.PostThreadMessageW(self._tid, WM_QUIT, 0, 0)
        if self.thread is not None:
            self.thread.join(timeout=2.0)
