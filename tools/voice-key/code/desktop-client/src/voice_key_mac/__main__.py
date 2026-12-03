"""Voice Key for macOS. Installed by mac/install.sh as ~/Applications/Voice Key.app;
`uv run python -m voice_key_mac` from the repo root also works (the microphone
permission then goes to Terminal).

Same core as Windows (voice_key_win.app: recording, the server round trip,
the retry queue, the safety stop); only the front end is Mac-specific.
Logs to ~/Library/Application Support/voice-key-mac/voice-key.log and to
the terminal.
"""
import logging
import os
import shlex
import sys
import threading
import time
from pathlib import Path

WARM_EVERY_S = 240   # how often to re-open the mic (unstarted) while idle


def main() -> int:
    if sys.platform != "darwin":
        print("voice_key_mac runs on macOS.")
        return 1
    os.environ.setdefault(
        "VOICE_KEY_HOME", str(Path.home() / "Library" / "Application Support" / "voice-key-mac"))
    from .local import ensure_tool_path
    path_added = ensure_tool_path()      # Login Items launches lack Homebrew (ffmpeg)

    from voice_key_win import config, log
    from voice_key_win.app import VoiceKeyApp
    from voice_key_win.client import healthz, transcribe
    from voice_key_win.queuestore import RetryQueue
    from voice_key_win.recorder import Recorder
    from voice_key_win.sounds import SoundPlayer

    from . import macui
    from .instance import acquire_single_instance

    home = config.home()
    if not acquire_single_instance(home):
        # As on Windows: one copy only. A second would register the hotkey
        # again and add a second menu bar icon.
        macui.notify("Voice Key", "Voice Key is already running (check the menu bar).")
        print("Voice Key is already running (check the menu bar).", file=sys.stderr)
        return 1
    logger = log.setup(home)
    console = logging.StreamHandler(sys.stderr)
    console.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%H:%M:%S"))
    logger.addHandler(console)

    from .local import LocalEngine

    cfg_path = home / "config.json"
    cfg = config.load(cfg_path, logger)
    cfg.setdefault("local_mode", False)       # On-device (private): see local.py
    local = LocalEngine(logger)
    from voice_key_win.recent import RecentStore
    recent_store = RecentStore(home / "recent.json")

    class MacApp(VoiceKeyApp):
        def _label(self) -> str:
            return f"voice-key-mac: {self.device_label}" + (" (on-device)" if cfg.get("local_mode") else "")

        def on_audio_stuck(self):
            pass        # relaunch_when_idle() tells him and restarts once the text is pasted

        def on_failure(self, flac_bytes, err, duration=0.0):
            if not cfg.get("local_mode"):
                return super().on_failure(flac_bytes, err, duration)
            # On-device mode must never send audio to the server, and the retry
            # queue drains to the server, so a failed private dictation is kept
            # here instead, for retrying on-device or deleting by hand.
            kept = home / "on-device-failed" / f"{time.strftime('%Y-%m-%dT%H-%M-%S')}.flac"
            kept.parent.mkdir(parents=True, exist_ok=True)
            kept.write_bytes(flac_bytes)
            self.player.play("error")
            self.notify_fn("Voice Key", self._toast(f"Private dictation failed; the recording is kept on this Mac ({err.message[:60]})"))
            self.logger.error("on-device FAILED %.1fs: %s; kept %s", duration, err.message, kept)
            self.update_fn()

    def relaunch_when_idle():
        # A hung CoreAudio call keeps its lock until the process ends, so after
        # one the only cure is a fresh process. Wait for the dictation already
        # captured to be transcribed and pasted, then start a new copy and exit.
        announced = False
        while True:
            time.sleep(1)
            if not app.recorder.stuck:
                continue
            if not announced:
                logger.error("audio system stuck; Voice Key will restart once idle")
                macui.notify("Voice Key", "The Mac's audio system got stuck. Your dictation is safe; "
                             "Voice Key restarts itself in a moment.")
                announced = True
            if app.state != "idle":
                continue
            from Foundation import NSBundle
            bundle = str(NSBundle.mainBundle().bundlePath())
            if not bundle.endswith(".app"):
                logger.error("not running as Voice Key.app, so not restarting; quit and reopen it")
                return
            logger.info("restarting Voice Key to recover the audio system")
            import subprocess
            subprocess.Popen(["/bin/sh", "-c", f"sleep 2; /usr/bin/open {shlex.quote(bundle)}"],
                             start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            os._exit(0)

    def transcribe_either(*args, **kwargs):
        # chosen per dictation, so the menu switch applies to the very next one
        return (local.transcribe if cfg.get("local_mode") else transcribe)(*args, **kwargs)

    app = MacApp(
        cfg, logger,
        recorder=Recorder(),
        player=SoundPlayer(cfg["sound_events"], lambda: cfg["sounds"],
                           backend=lambda kind, *a: macui.sound_backend(
                               kind, *a, private=bool(cfg.get("local_mode"))),
                           serialize=True),
        clipboard_fn=macui.set_clipboard_text,
        transcribe_fn=transcribe_either,
        healthz_fn=healthz,
        queue=RetryQueue(home / "queue", cfg["queue_max_attempts"]),
        clipboard_gap_s=cfg["clipboard_gap_seconds"],
        recent=recent_store,
    )
    ui = macui.MacUI(app, cfg_path, home / "voice-key.log", lambda: config.save(cfg_path, cfg), local=local,
                     recent_store=recent_store)
    app.notify_fn = ui.notify
    app.update_fn = ui.update

    # Ctrl+Shift+; as on Windows. A Carbon hot key: no Accessibility or
    # Input Monitoring permission needed. It fires on the main thread, so
    # the work moves to a thread and the menu bar stays responsive.
    from quickmachotkey import mask, quickHotKey
    from quickmachotkey.constants import controlKey, kVK_ANSI_Semicolon, shiftKey

    try:
        @quickHotKey(virtualKey=kVK_ANSI_Semicolon, modifierMask=mask(controlKey, shiftKey))
        def on_hotkey() -> None:
            # logged before anything else runs: if dictation ever stops, this
            # tells "macOS stopped sending the key" from "the app failed after it"
            logger.info("hotkey pressed (state %s)", app.state)
            threading.Thread(target=app.on_hotkey, daemon=True, name="hotkey").start()
    except Exception as err:
        # Shown in the menu's status line and as the unhealthy icon, as on
        # Windows when another program holds the key.
        app.hotkey_error = f"Ctrl+Shift+; could not be registered: {err}"
        logger.error(app.hotkey_error)

    def poll():
        drain_at = 0.0
        while True:
            try:
                app.on_health(healthz(cfg["endpoint"]))
                now = time.monotonic()
                if app.queued and app.healthy and now >= drain_at:
                    app.request_drain()
                    drain_at = now + 300
            except Exception as err:
                logger.error("health poll failed: %s", err)
            time.sleep(cfg["health_poll_seconds"])

    def tick():
        while True:
            try:
                app.autostop_check()
            except Exception as err:
                logger.error("autostop tick failed: %s", err)
            time.sleep(1)

    def warm():
        # Keep macOS's audio system ready so a dictation never waits ~2 s for
        # the mic to open (the cold open comes back after idle time). Opens
        # the mic without starting it: nothing is recorded.
        time.sleep(2)
        first = True
        while True:
            try:
                if app.state == "idle":
                    took = app.recorder.warm_up()
                    if took is not None and (first or took > 0.5):
                        logger.info("audio warm-up took %.1f s%s", took,
                                    "" if first else " (the audio system had gone cold)")
                        first = False
            except Exception as err:
                logger.error("audio warm-up failed: %s", err)
            time.sleep(WARM_EVERY_S)

    threading.Thread(target=relaunch_when_idle, daemon=True, name="audio-watch").start()
    threading.Thread(target=poll, daemon=True, name="health").start()
    threading.Thread(target=warm, daemon=True, name="audio-warm").start()
    threading.Thread(target=tick, daemon=True, name="autostop").start()

    if path_added:
        logger.info("added to PATH for this launch: %s", ":".join(path_added))
    if cfg.get("local_mode"):
        ui.start_local(announce=False)
    logger.info("voice-key-mac started; hotkey=ctrl+shift+; %s",
                "on-device mode" if cfg.get("local_mode") else f"endpoint={cfg['endpoint']}")
    if sys.stdout.isatty():
        print("Voice Key is in the menu bar. Press Ctrl+Shift+; to dictate. Quit from its menu.")
    from PyObjCTools import AppHelper

    AppHelper.runEventLoop(installInterrupt=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
