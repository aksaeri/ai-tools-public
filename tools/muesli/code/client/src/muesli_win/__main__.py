import argparse
import os
import sys
import threading


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="muesli_win")
    ap.add_argument("--dry-run", action="store_true", help="record and write chunks, never contact the server")
    a = ap.parse_args(argv)
    if sys.platform == "darwin":
        from .mac.main import main as mac_main
        return mac_main(dry_run=a.dry_run)
    if sys.platform != "win32":
        print("muesli runs on Windows and macOS; on Linux run the tests instead.")
        return 1
    from . import __version__, config, log, winglue
    from .api import Api, device_info
    from .app import MuesliApp
    from .capture import Recorder
    from .controls import format_hotkey
    from .hotkeys import HotkeyListener
    from .icons import make_icon, write_ico
    from .people import People
    from .toasts import AUMID, Toaster
    from .tray import Tray
    from .uploader import Uploader
    from .widget import TkUi

    winglue.set_dpi_awareness()          # before any window exists
    if not winglue.acquire_single_instance():
        winglue.message_box("muesli is already running (look in the tray).")
        return 0
    if not winglue.apps_use_light_theme():
        winglue.enable_dark_menus()      # before the tray icon (and its menu) exists
    home = config.home()
    logger = log.setup(home)
    try:
        cfg_path = home / "config.json"
        cfg = config.load(cfg_path, logger)
        refusal = config.local_only_refusal(cfg)
        if refusal:
            logger.error(refusal)
            winglue.message_box(refusal, error=True)
            return 1
        icon_png = home / "muesli.png"
        make_icon("rec", 64).save(icon_png)
        write_ico(home / "muesli.ico")   # the desktop shortcut's IconLocation points here
        winglue.set_app_id(AUMID)
        try:
            winglue.register_aumid(AUMID, "muesli", icon_png)
        except Exception as err:
            logger.warning("AUMID registration failed: %s", err)

        sessions = config.data_dir() / "sessions"
        api = Api(cfg["endpoint"], device_info(__version__), timeout=cfg["request_timeout_s"])
        people = People(home / "people-cache.json", home / "recents.json")
        ui = TkUi(logger)
        uploader = Uploader(sessions, api, logger, dry_run=a.dry_run, poll_s=cfg["status_poll_s"])
        toaster = Toaster(ui, logger)
        hk = {"listener": None}

        def make_listener(c):
            lst = HotkeyListener({"record": c["hotkey_record"], "pause": c["hotkey_pause"]},
                                 on_hotkey=lambda name: ui.post(app.record_hotkey if name == "record" else app.pause_hotkey),
                                 on_error=lambda name, msg: ui.post(hotkey_error, lst, name, msg))
            lst.start()
            return lst

        def hotkey_error(lst, name, msg):
            if hk["listener"] is lst:         # a listener rebind already replaced has nothing to report
                app.on_hotkey_error(name, msg)

        def rebind(c):
            if hk["listener"] is not None:
                hk["listener"].stop()
            hk["listener"] = make_listener(c)
            failed = hk["listener"].wait_ready()
            if failed:
                return "; ".join(f"{format_hotkey(c['hotkey_' + n])} is used by another app" for n in failed)
            return None

        app = MuesliApp(cfg, logger, sessions_root=sessions,
                        recorder_factory=lambda d, **kw: Recorder(d, logger=logger, **kw),
                        uploader=uploader, people=people, api=api, notifier=toaster, ui=ui,
                        save_cfg=lambda c: config.save(cfg_path, c), open_url=winglue.open_url,
                        rebind_hotkeys=rebind, dry_run=a.dry_run, confirm=winglue.confirm)
        ui.attach(app)
        toaster.attach(app)

        def open_settings():
            ui.open_settings(app.set_hotkeys,
                             suspend=lambda: hk["listener"] and hk["listener"].stop(),
                             resume=app.resume_hotkeys,
                             actions=(("Reset window position", app.reset_widget_pos),
                                      ("Open log", lambda: os.startfile(str(home / "muesli.log"))),
                                      ("Open config file", lambda: os.startfile(str(cfg_path)))))

        tray = Tray(app, ui, uploader, home / "muesli.log", open_settings)
        toaster.fallback = tray.notify
        app.tray_update = tray.update
        app.tray_menu = tray.refresh_menu
        uploader.on_ready, uploader.on_failed, uploader.on_change = app.on_ready, app.on_failed, app.on_upload_change

        tray.start()
        hk["listener"] = make_listener(cfg)
        stop = threading.Event()
        threading.Thread(target=uploader.run, args=(stop,), daemon=True, name="upload").start()
        ui.every(200, app.tick)
        app.startup()
        logger.info("muesli-win %s started%s; endpoint=%s", __version__, " (dry run)" if a.dry_run else "",
                    cfg["endpoint"])
        ui.mainloop()                     # returns after app.quit()
        stop.set()
        if hk["listener"] is not None:
            hk["listener"].stop()
        tray.stop()
    except Exception as err:
        logger.exception("muesli-win failed")
        winglue.message_box(f"muesli failed to start: {err}", error=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
