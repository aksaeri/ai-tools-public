import time

_MUTEX = None  # module-level so the handle lives as long as the process


def set_clipboard_text(text: str, retries: int = 10, interval: float = 0.02) -> bool:
    import win32clipboard
    import win32con

    for attempt in range(retries):
        try:
            win32clipboard.OpenClipboard()
            try:
                win32clipboard.EmptyClipboard()
                win32clipboard.SetClipboardData(win32con.CF_UNICODETEXT, text)
            finally:
                win32clipboard.CloseClipboard()
            return True
        except Exception:
            time.sleep(interval)
    return False


def acquire_single_instance() -> bool:
    global _MUTEX
    import win32api
    import win32event
    import winerror

    _MUTEX = win32event.CreateMutex(None, False, "voice-key-win-mutex")
    return win32api.GetLastError() != winerror.ERROR_ALREADY_EXISTS


# -- recording window (overlay.py) ---------------------------------------
# Win32 directly, because Tk's own show/raise calls can activate the window
# and take keyboard focus from the app he is dictating into.

def set_dpi_awareness() -> None:
    """Per-monitor DPI awareness, before any window exists, so the recording
    window is drawn at the real resolution rather than scaled up blurry."""
    import ctypes
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def system_uses_light_theme() -> bool:
    """The taskbar's theme (SystemUsesLightTheme), which the tray icon follows;
    apps can use a different one (AppsUseLightTheme)."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return bool(winreg.QueryValueEx(k, "SystemUsesLightTheme")[0])
    except Exception:
        return False          # Windows 11's default taskbar is dark


def apps_use_light_theme() -> bool:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return bool(winreg.QueryValueEx(k, "AppsUseLightTheme")[0])
    except Exception:
        return True


def work_area() -> tuple:
    import ctypes
    import ctypes.wintypes as wt
    r = wt.RECT()
    ctypes.windll.user32.SystemParametersInfoW(0x30, 0, ctypes.byref(r), 0)  # SPI_GETWORKAREA
    return r.left, r.top, r.right, r.bottom


def overlay_hwnd(tk_window) -> int:
    """The top-level window Tk wraps around a toplevel's client area."""
    import ctypes
    return ctypes.windll.user32.GetParent(tk_window.winfo_id()) or tk_window.winfo_id()


def make_no_activate(hwnd) -> None:
    """Never take focus, and stay out of Alt+Tab and the taskbar."""
    import ctypes
    GWL_EXSTYLE, WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW = -20, 0x08000000, 0x00000080
    u = ctypes.windll.user32
    get = getattr(u, "GetWindowLongPtrW", u.GetWindowLongW)
    put = getattr(u, "SetWindowLongPtrW", u.SetWindowLongW)
    get.argtypes, get.restype = [ctypes.c_void_p, ctypes.c_int], ctypes.c_ssize_t
    put.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t]
    put(hwnd, GWL_EXSTYLE, get(hwnd, GWL_EXSTYLE) | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)


def round_corners(hwnd) -> None:
    """Windows 11 rounded corners for a borderless window (no-op elsewhere)."""
    import ctypes
    try:
        pref = ctypes.c_int(2)  # DWMWCP_ROUND
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(pref), ctypes.sizeof(pref))
    except Exception:
        pass


def show_no_activate(hwnd, x: int, y: int) -> None:
    """Move to (x, y), on top of everything, and show, without activating."""
    import ctypes
    HWND_TOPMOST = ctypes.c_void_p(-1)
    SWP_NOSIZE, SWP_NOACTIVATE, SWP_SHOWWINDOW = 0x1, 0x10, 0x40
    swp = ctypes.windll.user32.SetWindowPos
    swp.argtypes = [ctypes.c_void_p, ctypes.c_void_p] + [ctypes.c_int] * 4 + [ctypes.c_uint]
    swp(hwnd, HWND_TOPMOST, int(x), int(y), 0, 0, SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW)


def hide_window(hwnd) -> None:
    import ctypes
    ctypes.windll.user32.ShowWindow(hwnd, 0)  # SW_HIDE
