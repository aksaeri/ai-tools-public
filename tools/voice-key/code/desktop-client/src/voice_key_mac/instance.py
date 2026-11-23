"""One copy of Voice Key at a time, as on Windows (winglue's named mutex).

A second copy would register Ctrl+Shift+; again and put a second icon in
the menu bar. An exclusive flock on a file in the app's home folder is held
for the life of the process; the kernel drops it when the process ends,
however it ends, so a crash never leaves a stale lock behind.
"""
import fcntl
import os
from pathlib import Path

_FD = None


def acquire_single_instance(home: Path) -> bool:
    """True if this process now holds the lock; False if another copy does."""
    global _FD
    home.mkdir(parents=True, exist_ok=True)
    fd = os.open(home / "voice-key.lock", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return False
    _FD = fd
    return True


def release() -> None:
    """Drop the lock (tests; a real run keeps it until the process exits)."""
    global _FD
    if _FD is not None:
        os.close(_FD)
        _FD = None
