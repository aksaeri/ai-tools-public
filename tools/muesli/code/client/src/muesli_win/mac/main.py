"""Start muesli on a Mac: run by muesli.app as its child, never by hand.
The same wiring as muesli_win/__main__.py, with the Mac shell pieces."""
import fcntl
import os
import signal
import subprocess
import sys
import threading
from pathlib import Path


def open_channel_files():
    """The channel is this process's real stdin/stdout. Anything that prints
    afterwards goes to stderr (muesli.app writes it to the log), never into the channel."""
    out = os.fdopen(os.dup(1), "wb", buffering=0)
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    return os.fdopen(os.dup(0), "rb"), out


def route(ev: dict, *, ui, audio, tray, toaster) -> None:
    """Called on the reader thread: audio news is stored at once (the capture
    monitor reads it); everything else runs on the UI thread."""
    t = ev.get("t")
    if t == "audio":
        audio.update(ev)
    elif t == "ready":
        pass
    elif t == "menu":
        ui.post(tray.clicked, ev.get("id"))
    elif t == "settings_action":
        ui.post(tray.settings_action, ev.get("what") or "")
    elif t == "notification":
        ui.post(toaster.activated, ev.get("arg") or "")
    else:
        ui.post(ui.handle, ev)


def relaunch(*, channel_fd: int, procs: list, dry_run: bool, execv=os.execv) -> None:
    """Start this Python side afresh in the same process (same pid, so muesli.app keeps its
    pipes): the cure for a PortAudio call stuck inside CoreAudio, which nothing else frees.
    Recordings are on disk and upload from the new process; the local server is stopped first,
    because the new one starts its own with a new token."""
    for p in procs:
        try:
            p.terminate()
        except Exception:
            pass
    os.dup2(channel_fd, 1)                # fd 1 was pointed at stderr; the new process talks on it
    argv = [sys.executable, "-I", "-u", "-m", "muesli_win"] + (["--dry-run"] if dry_run else [])
    execv(sys.executable, argv)


def local_mode_available() -> bool:
    """On-device transcription needs the server package (installed on macOS only)."""
    try:
        import muesli_server  # noqa: F401
        return True
    except ImportError:
        return False


def main(dry_run: bool = False) -> int:
    if not os.environ.get("MUESLI_EXE"):
        print("On a Mac, start muesli by opening muesli.app (client/mac/build.sh builds it).", file=sys.stderr)
        return 1
    from .. import __version__, config, log
    from ..api import Api, device_info
    from ..app import MuesliApp
    from ..people import People
    from ..uploader import Uploader
    from .capture import AudioState, MacRecorder, list_devices
    from .channel import Channel
    from .hotkeys import MacHotkeys
    from .toasts import MacToaster
    from .tray import MacTray
    from .ui import MacUi

    rfile, wfile = open_channel_files()
    procs: list = []
    # muesli.app's last resort is SIGTERM: turn it into an exit, so the finally below still runs
    signal.signal(signal.SIGTERM, lambda *a: sys.exit(0))
    home = config.home()
    logger = log.setup(home)
    box: dict = {}
    ch = Channel(rfile, wfile, on_event=lambda ev: box["route"](ev),
                 on_eof=lambda: box["eof"](), logger=logger)
    box["route"] = lambda ev: None
    box["eof"] = lambda: None
    try:
        lock = open(home / "muesli.lock", "w")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            ch.send({"t": "alert", "text": "muesli is already running (look in the menu bar)."})
            return 0

        cfg_path = home / "config.json"
        cfg = config.load(cfg_path, logger)
        sessions = config.data_dir() / "sessions"
        local_only = cfg["local_only"]           # no home server: the endpoint is never contacted
        api = None if local_only else Api(cfg["endpoint"], device_info(__version__), timeout=cfg["request_timeout_s"])
        local_api, local_proc = None, None
        vault = Path(cfg.get("vault_dir") or Path.home() / "Obsidian" / "Vault").expanduser()

        notices: list = []      # sent once muesli.app has said hello

        def tell(title: str, body: str) -> None:
            ch.send({"t": "notify", "id": None, "title": title, "body": body, "buttons": [], "default": "",
                     "expire_s": 600})

        if local_only and local_mode_available() and not (vault / "Meetings").is_dir():
            from .localserver import make_notes_folder
            make_notes_folder(vault)                 # local only: notes have nowhere else to go
            logger.info("local only: made the notes folder %s", vault / "Meetings")
        if local_only and not local_mode_available():
            logger.error("local only, but the local server isn't installed; recordings wait on disk")
            notices.append(("muesli can't transcribe", "local_only is set, but the local server isn't installed. "
                            "Run client/mac/build.sh again. Recordings are kept until it works."))
        elif local_mode_available() and not (vault / "Meetings").is_dir():
            logger.warning("local mode off: no Meetings folder in the vault %s (set vault_dir in config.json)", vault)
        elif local_mode_available():
            from . import localserver
            import secrets
            token = secrets.token_hex(32)          # per launch: only this client can use its API
            local_proc = localserver.start(home=home, vault_dir=vault, exe=os.environ["MUESLI_EXE"],
                                           port=localserver.port_of(cfg["local_endpoint"]), token=token,
                                           me_name=cfg["my_name"])
            procs.append(local_proc)
            local_api = localserver.GuardedApi(
                Api(cfg["local_endpoint"], device_info(__version__), timeout=cfg["request_timeout_s"], token=token),
                local_proc)
            logger.info("local server starting for recordings kept on this Mac (vault %s)", vault)
        people = People(home / "people-cache.json", home / "recents.json")
        audio = AudioState()
        tap_cmd = [os.environ["MUESLI_EXE"], "tap"]
        ui = MacUi(ch, logger, list_devices)
        uploader = Uploader(sessions, api, logger, dry_run=dry_run, poll_s=cfg["status_poll_s"], local_api=local_api)
        toaster = MacToaster(ch, logger)
        hotkeys = MacHotkeys(ch, logger)

        def confirm(text: str) -> bool:
            try:
                return bool(ch.request({"t": "confirm", "text": text}, timeout=600).get("yes"))
            except Exception as err:
                logger.error("confirm dialog failed: %s", err)
                return False

        recorders: list = []

        def make_recorder(d, **kw):
            r = MacRecorder(d, audio=audio, tap_cmd=tap_cmd, logger=logger, **kw)
            recorders.append(r)
            return r

        app = MuesliApp(cfg, logger, sessions_root=sessions,
                        recorder_factory=make_recorder,
                        uploader=uploader, people=people, api=api, notifier=toaster, ui=ui,
                        save_cfg=lambda c: config.save(cfg_path, c),
                        open_url=lambda u: subprocess.Popen(["open", u]),
                        rebind_hotkeys=hotkeys.rebind, dry_run=dry_run, confirm=confirm,
                        handsfree=audio.is_bluetooth)
        app.local_api = local_api
        if local_api is not None:
            def check_local():          # offer the menu item only once our own server answers
                ok = localserver.wait_healthy(local_api, local_proc, token=token)
                logger.info("local server %s", "ready" if ok else "didn't start; local mode off (see local-server.log)")
                if ok:
                    ui.post(app.local_ready)
                elif local_only:
                    tell("muesli can't transcribe", "Its local server didn't start (see local-server.log). "
                         "Recordings are kept until it does.")
            threading.Thread(target=check_local, daemon=True, name="local-check").start()
        ui.attach(app)
        toaster.attach(app)
        hotkeys.on_error = app.on_hotkey_error

        def open_settings():
            ui.open_settings(app.set_hotkeys, suspend=hotkeys.suspend, resume=app.resume_hotkeys)

        tray = MacTray(app, ui, uploader, home / "muesli.log", open_settings, ch, mics=audio.input_names)
        app.tray_update = tray.update
        app.tray_menu = tray.refresh_menu
        uploader.on_ready, uploader.on_failed, uploader.on_change = app.on_ready, app.on_failed, app.on_upload_change

        box["route"] = lambda ev: route(ev, ui=ui, audio=audio, tray=tray, toaster=toaster)
        box["eof"] = lambda: ui.post(app.quit)          # muesli.app went away: save any recording, then exit
        ch.start()
        ch.send({"t": "hello", "version": __version__, "dry_run": dry_run})
        for title, body in notices:
            tell(title, body)
        hotkeys.start(cfg)
        tray.start()
        stop = threading.Event()
        threading.Thread(target=uploader.run, args=(stop,), daemon=True, name="upload").start()
        ui.every(200, app.tick)

        def restart_if_audio_stuck():
            # bounded PortAudio calls let the recording finish and save; then start afresh
            if app.state == "idle" and any(r.stuck for r in recorders):
                logger.error("the Mac's audio system got stuck (PortAudio); restarting muesli's Python side")
                ch.send({"t": "notify", "id": None, "title": "muesli restarted its audio",
                         "body": "macOS's audio stopped responding. Your recording was saved.",
                         "buttons": [], "default": "", "expire_s": 60})
                relaunch(channel_fd=wfile.fileno(), procs=procs, dry_run=dry_run)
        ui.every(1000, restart_if_audio_stuck)
        app.startup()
        logger.info("muesli-mac %s started%s; endpoint=%s", __version__, " (dry run)" if dry_run else "",
                    "none (local only)" if local_only else cfg["endpoint"])
        ui.mainloop()                     # returns after app.quit()
        stop.set()
        ch.send({"t": "quit"})
    except Exception as err:
        logger.exception("muesli-mac failed")
        ch.send({"t": "alert", "text": f"muesli failed to start: {err}"})
        return 1
    finally:
        for p in procs:                   # the local server never outlives the app
            try:
                p.terminate()
            except Exception:
                pass
    return 0
