import sys
import threading
import time


def main() -> int:
    if sys.platform != "win32":
        print("voice-key-win runs on Windows; on Linux run the tests instead.")
        return 1
    from . import config, log
    from .app import VoiceKeyApp
    from .client import healthz, transcribe
    from .hotkey import HotkeyListener
    from .queuestore import RetryQueue
    from .recorder import Recorder
    from .sounds import SoundPlayer
    from .tray import Tray
    from .winglue import acquire_single_instance, set_clipboard_text, set_dpi_awareness

    if not acquire_single_instance():
        import ctypes
        ctypes.windll.user32.MessageBoxW(
            None, "Voice Key is already running (check the tray).",
            "Voice Key", 0x40)
        return 0

    set_dpi_awareness()  # before any window exists
    home = config.home()
    logger = log.setup(home)
    try:
        from .tray import write_app_icon
        write_app_icon(home / "voice-key.ico")  # the desktop shortcut's icon
    except Exception as err:
        logger.error("could not write voice-key.ico: %s", err)
    from .recent import RecentStore

    try:
        cfg_path = home / "config.json"
        cfg = config.load(cfg_path, logger)

        app = VoiceKeyApp(
            cfg, logger,
            recorder=Recorder(),
            player=SoundPlayer(cfg["sound_events"], lambda: cfg["sounds"]),
            clipboard_fn=set_clipboard_text,
            transcribe_fn=transcribe,
            healthz_fn=healthz,
            queue=RetryQueue(home / "queue", cfg["queue_max_attempts"]),
            clipboard_gap_s=cfg["clipboard_gap_seconds"],
            recent=RecentStore(home / "recent.json"),
        )
        overlay = None
        try:
            from .overlay import TkOverlay
            overlay = TkOverlay(app, logger)
        except Exception as err:
            # no recording window is a lesser app, not a broken one
            logger.exception("recording window unavailable: %s", err)
        tray = Tray(app, cfg_path, home / "voice-key.log",
                    on_quit=overlay.quit if overlay else None,
                    on_settings=overlay.request_settings if overlay else None)
        if overlay:
            from .tray import pretty_hotkey
            overlay.settings_ctx = (cfg, tray._save, home / "voice-key.log", cfg_path,
                                    pretty_hotkey(cfg["hotkey"]))
        app.notify_fn = tray.notify
        app.update_fn = tray.update

        listener = HotkeyListener(
            cfg["hotkey"], app.on_hotkey,
            on_error=app.on_hotkey_error,
        )
        listener.start()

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

        logger.info("voice-key-win started; hotkey=%s endpoint=%s",
                    cfg["hotkey"], cfg["endpoint"])
        if overlay:
            tray.start()
            overlay.run()  # Tk keeps the main thread; blocks until Quit
        else:
            tray.run()     # blocks until Quit
        listener.stop()
    except Exception as err:
        logger.exception("voice-key-win failed to start")
        import ctypes
        ctypes.windll.user32.MessageBoxW(
            None, f"Voice Key failed to start: {err}",
            "Voice Key", 0x10)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
