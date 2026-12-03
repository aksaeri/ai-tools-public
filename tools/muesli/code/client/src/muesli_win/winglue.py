"""Small Windows-only helpers (ctypes, pywin32, winreg)."""
import ctypes
import os
from pathlib import Path

_MUTEX = None


def acquire_single_instance(name: str = "muesli-win-mutex") -> bool:
    global _MUTEX
    import win32api
    import win32event
    import winerror
    _MUTEX = win32event.CreateMutex(None, False, name)
    return win32api.GetLastError() != winerror.ERROR_ALREADY_EXISTS


def set_dpi_awareness() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)      # per-monitor
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def set_app_id(aumid: str) -> None:
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(aumid)
    except Exception:
        pass


def register_aumid(aumid: str, display_name: str, icon_path: Path) -> None:
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"Software\Classes\AppUserModelId\{aumid}") as k:
        winreg.SetValueEx(k, "DisplayName", 0, winreg.REG_SZ, display_name)
        winreg.SetValueEx(k, "IconUri", 0, winreg.REG_SZ, str(icon_path))


def small_icon_px() -> int:
    u = ctypes.windll.user32
    try:
        return int(u.GetSystemMetricsForDpi(49, u.GetDpiForSystem()))     # SM_CXSMICON
    except Exception:
        return int(u.GetSystemMetrics(49)) or 16


def work_area() -> tuple[int, int, int, int]:
    import ctypes.wintypes as wt
    r = wt.RECT()
    ctypes.windll.user32.SystemParametersInfoW(0x30, 0, ctypes.byref(r), 0)    # SPI_GETWORKAREA
    return r.left, r.top, r.right, r.bottom


def taskbar_is_light() -> bool:
    """SystemUsesLightTheme: the taskbar's theme (the apps' theme is separate)."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return bool(winreg.QueryValueEx(k, "SystemUsesLightTheme")[0])
    except Exception:
        return False


def apps_use_light_theme() -> bool:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return bool(winreg.QueryValueEx(k, "AppsUseLightTheme")[0])
    except Exception:
        return True


def enable_dark_menus() -> None:
    """Dark Win32 popup menus (pystray's tray menu) for the whole process, via
    uxtheme's undocumented SetPreferredAppMode (ordinal 135, 1 = AllowDark) and
    FlushMenuThemes (136). Builds without them just keep light menus."""
    try:
        ux = ctypes.WinDLL("uxtheme")
        set_mode, flush = ux[135], ux[136]
        set_mode.argtypes, set_mode.restype = [ctypes.c_int], ctypes.c_int
        flush.argtypes, flush.restype = [], None
        set_mode(1)
        flush()
    except Exception:
        pass


def round_corners(tk_window) -> None:
    """Windows 11 rounded corners for a borderless window (no-op elsewhere)."""
    try:
        hwnd = ctypes.windll.user32.GetParent(tk_window.winfo_id()) or tk_window.winfo_id()
        pref = ctypes.c_int(2)                                     # DWMWCP_ROUND
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(pref), ctypes.sizeof(pref))
    except Exception:
        pass


def dark_title_bar(tk_window) -> None:
    """Dark title bar for a decorated window (DWMWA_USE_IMMERSIVE_DARK_MODE;
    no-op on builds without it)."""
    try:
        hwnd = ctypes.windll.user32.GetParent(tk_window.winfo_id()) or tk_window.winfo_id()
        on = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(on), ctypes.sizeof(on))
    except Exception:
        pass


def message_box(text: str, title: str = "muesli", error: bool = False) -> None:
    # MB_TOPMOST | MB_SETFOREGROUND: with no owner window it otherwise opens behind the focused one
    ctypes.windll.user32.MessageBoxW(None, text, title, (0x10 if error else 0x40) | 0x40000 | 0x10000)


def confirm(text: str, title: str = "muesli") -> bool:
    """Yes/No, No the default, on top of everything (a full-screen call included)."""
    MB_YESNO, MB_ICONWARNING, MB_DEFBUTTON2, IDYES = 0x4, 0x30, 0x100, 6
    return ctypes.windll.user32.MessageBoxW(None, text, title,
                                            MB_YESNO | MB_ICONWARNING | MB_DEFBUTTON2 | 0x40000 | 0x10000) == IDYES


def open_url(url: str) -> None:
    os.startfile(url)
