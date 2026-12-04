"""PortAudio can deadlock inside CoreAudio on stop (seen with Voice Key on an M5 MacBook, 4 Dec 2026).
A hung call must never freeze muesli or cost the recording: it's bounded, the recorder is marked
stuck, and once the recording is saved the Python side restarts itself."""
import os
import sys
import threading
import time

import pytest

from muesli_win.mac import capture
from muesli_win.mac.capture import MicStream, _bounded


def test_bounded_returns_false_for_a_call_that_hangs():
    t0 = time.monotonic()
    assert _bounded(lambda: threading.Event().wait(10), 0.1) is False
    assert time.monotonic() - t0 < 1
    assert _bounded(lambda: None, 1.0) is True


class HangingStream:
    def __init__(self, **kw):
        self.active = True

    def start(self):
        pass

    def stop(self):
        threading.Event().wait(10)          # Pa_StopStream stuck in CoreAudio

    def close(self):
        pass


class Sd:
    def RawInputStream(self, **kw):
        return HangingStream(**kw)


def test_a_hung_stop_marks_the_stream_stuck_and_returns(monkeypatch):
    monkeypatch.setattr(capture, "AUDIO_TIMEOUT_S", 0.1)
    s = MicStream(Sd(), {"index": 0}, 1, 16000, lambda b: None)
    t0 = time.monotonic()
    s.stop_stream()
    s.close()
    assert s.stuck and time.monotonic() - t0 < 2


def test_relaunch_restores_the_channel_and_execs_the_same_command(monkeypatch):
    from muesli_win.mac import main as mac_main
    done = []

    class Proc:
        def terminate(self):
            done.append("terminated")
    dup2s, execs = [], []
    monkeypatch.setattr(mac_main.os, "dup2", lambda a, b: dup2s.append((a, b)))
    mac_main.relaunch(channel_fd=7, procs=[Proc()], dry_run=True,
                      execv=lambda exe, argv: execs.append((exe, argv)))
    assert done == ["terminated"]
    assert dup2s == [(7, 1)]                 # stdout is the channel again for the new process
    assert execs == [(sys.executable, [sys.executable, "-I", "-u", "-m", "muesli_win", "--dry-run"])]
