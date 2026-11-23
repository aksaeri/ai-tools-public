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
import sys
import threading
import time
from pathlib import Path


def main() -> int:
    if sys.platform != "darwin":
        print("voice_key_mac runs on macOS.")
        return 1
    os.environ.setdefault(
        "VOICE_KEY_HOME", str(Path.home() / "Library" / "Application Support" / "voice-key-mac"))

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

    class MacApp(VoiceKeyApp):
        def _label(self) -> str:
            return f"voice-key-mac: {self.device_label}"

    cfg_path = home / "config.json"
    cfg = config.load(cfg_path, logger)
    app = MacApp(
        cfg, logger,
        recorder=Recorder(),
        player=SoundPlayer(cfg["sound_events"], lambda: cfg["sounds"],
                           backend=macui.sound_backend, serialize=True),
        clipboard_fn=macui.set_clipboard_text,
        transcribe_fn=transcribe,
        healthz_fn=healthz,
        queue=RetryQueue(home / "queue", cfg["queue_max_attempts"]),
        clipboard_gap_s=cfg["clipboard_gap_seconds"],
    )
    ui = macui.MacUI(app, cfg_path, home / "voice-key.log", lambda: config.save(cfg_path, cfg))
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

    threading.Thread(target=poll, daemon=True, name="health").start()
    threading.Thread(target=tick, daemon=True, name="autostop").start()

    logger.info("voice-key-mac started; hotkey=ctrl+shift+; endpoint=%s", cfg["endpoint"])
    if sys.stdout.isatty():
        print("Voice Key is in the menu bar. Press Ctrl+Shift+; to dictate. Quit from its menu.")
    from PyObjCTools import AppHelper

    AppHelper.runEventLoop(installInterrupt=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
