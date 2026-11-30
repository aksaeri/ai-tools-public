"""Levels for the widget meters (calm: show that sound arrives, not how loud)
and the silence rules (warn on one silent side, auto-stop on total silence)."""
import numpy as np

_THRESH = (-55.0, -45.0, -38.0, -31.0, -24.0)


def rms_dbfs(block: np.ndarray) -> float:
    if len(block) == 0:
        return -120.0
    ms = float(np.mean((block.astype(np.float64) / 32768.0) ** 2))
    return -120.0 if ms <= 1e-12 else 10 * np.log10(ms)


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


class SilenceMonitor:
    """Times run on an 'unpaused clock': wall time minus all paused time."""

    def __init__(self, silence_dbfs: float = -50.0, warn_after_s: float = 120.0,
                 autostop_after_s: float = 900.0, start: float = 0.0):
        self.silence_dbfs = silence_dbfs
        self.warn_after_s = warn_after_s
        self.autostop_after_s = autostop_after_s
        self._paused_total = 0.0
        self._paused_at: float | None = None
        self._last_active = {"mic": start, "call": start}

    def _clock(self, now: float) -> float:
        held = (now - self._paused_at) if self._paused_at is not None else 0.0
        return now - self._paused_total - held

    def set_paused(self, paused: bool, now: float) -> None:
        if paused and self._paused_at is None:
            self._paused_at = now
        elif not paused and self._paused_at is not None:
            self._paused_total += now - self._paused_at
            self._paused_at = None

    def feed(self, track: str, db: float, now: float) -> None:
        if self._paused_at is None and db >= self.silence_dbfs:
            self._last_active[track] = self._clock(now)

    def _silent_for(self, track: str, now: float) -> float:
        return self._clock(now) - self._last_active[track]

    def warning(self, now: float) -> str | None:
        if self._paused_at is not None:
            return None
        for silent, other in (("call", "mic"), ("mic", "call")):
            if self._silent_for(silent, now) >= self.warn_after_s and self._silent_for(other, now) < self.warn_after_s:
                return silent
        return None

    def should_autostop(self, now: float) -> bool:
        if self._paused_at is not None:
            return False
        return min(self._silent_for(t, now) for t in ("mic", "call")) >= self.autostop_after_s
