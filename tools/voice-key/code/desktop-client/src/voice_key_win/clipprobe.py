"""Measure the gap Windows clipboard history needs between two writes.

Voice Key puts the raw transcript on the clipboard, waits, then puts the
cleaned one there, so that Win+V history keeps both. The history service
reads the clipboard asynchronously after each change and skips a value
that was replaced before it got there; Windows documents no minimum gap.
This probe finds the gap on this machine.

Run on Windows from the project folder, with Voice Key idle:

    .venv\\Scripts\\python -m voice_key_win.clipprobe

then press Win+V. Every "probe N ms: first" entry in the list means a
gap of N ms was long enough. Set clipboard_gap_seconds in config.json to
comfortably above the shortest gap that worked.
"""
import sys
import time

GAPS_MS = (150, 300, 500, 1000, 2000)
SETTLE_S = 3.0  # long enough that each pair's second write is always recorded


def history_enabled():
    """True/False from the per-user Win+V switch, None if unreadable."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Clipboard") as key:
            value, _ = winreg.QueryValueEx(key, "EnableClipboardHistory")
        return bool(value)
    except Exception:
        return None


def run(clipboard_fn, sleep_fn=time.sleep, gaps_ms=GAPS_MS,
        settle_s=SETTLE_S, say=print) -> bool:
    for gap in gaps_ms:
        say(f"gap {gap} ms ...")
        for i, label in enumerate(("first", "second")):
            if i:
                sleep_fn(gap / 1000)
            if not clipboard_fn(f"probe {gap} ms: {label}"):
                say("clipboard busy; close other clipboard tools and run again")
                return False
        sleep_fn(settle_s)
    say("Done. Press Win+V: each 'probe N ms: first' you can see means "
        "N ms was long enough.")
    return True


def main() -> int:
    if sys.platform != "win32":
        print("clipprobe measures Windows clipboard history; run it on Windows.")
        return 1
    from .winglue import set_clipboard_text

    enabled = history_enabled()
    if enabled is False:
        print("Clipboard history is OFF (Settings > System > Clipboard). "
              "Turn it on and run again.")
        return 1
    if enabled is None:
        print("Could not read the clipboard history setting; carrying on.")
    return 0 if run(set_clipboard_text) else 1


if __name__ == "__main__":
    raise SystemExit(main())
