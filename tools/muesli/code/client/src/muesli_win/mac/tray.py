"""The menu bar item: the Windows tray menu, item for item, sent to muesli.app
as a list. The app sends back the id of the item clicked."""
import base64
import io
import subprocess
import time
from pathlib import Path

from ..icons import make_icon
from ..tray import menu_calls

ICON_PX = 36                       # 18 pt menu bar icon at 2x
TEMPLATE_STATES = ("idle", "pending")   # light grey on Windows' dark taskbar; on a Mac, follow the menu bar
MAC_COLORS = {"rec": "#FF3B30"}         # the system red, as Voice Key's recording icon (shared Mac design)


from ..menu import PRIVATE_LABEL, menu_items as _menu_items  # noqa: F401
from .hotkeys import format_mac


def menu_items(app, calls: dict, mics: list[str] | None = None) -> list[dict]:
    return _menu_items(app, calls, mics, fmt=format_mac)


def icon_png(state: str) -> str:
    buf = io.BytesIO()
    make_icon(state, ICON_PX, MAC_COLORS.get(state)).save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


class MacTray:
    def __init__(self, app, ui, uploader, log_path: Path, open_settings, channel, opener=None, mics=None):
        self.app, self.ui, self.uploader = app, ui, uploader
        self.log_path = Path(log_path)
        self.open_settings = open_settings
        self.ch = channel
        self.opener = opener or (lambda *args: subprocess.Popen(["open", *args]))
        self.mics = mics or (lambda: [])     # input device names, from muesli.app's audio report
        self._last = None
        self._last_at = float("-inf")
        self._sent: dict = {}

    def _calls(self) -> dict:
        if time.monotonic() - self._last_at > 5:
            self._last, self._last_at = menu_calls(self.uploader.sessions()), time.monotonic()
        return self._last

    def start(self) -> None:
        self.update()

    def stop(self) -> None:
        pass

    def update(self) -> None:
        try:
            a = self.app
            state = a.tray_icon_state()
            msg = {"t": "tray", "tooltip": f"muesli: {a.tray_status()}", "menu": menu_items(a, self._calls(), self.mics())}
            if state != self._sent.get("state"):
                msg["icon"], msg["template"] = icon_png(state), state in TEMPLATE_STATES
            if msg["tooltip"] == self._sent.get("tooltip") and msg["menu"] == self._sent.get("menu") and "icon" not in msg:
                return
            self.ch.send(msg)
            self._sent = {"state": state, "tooltip": msg["tooltip"], "menu": msg["menu"]}
        except Exception as err:
            self.app.logger.error("tray update failed: %s", err)

    def refresh_menu(self) -> None:
        self._last_at = float("-inf")
        self.update()

    def notify(self, title: str, body: str) -> None:
        self.ch.send({"t": "notify", "id": None, "title": title, "body": body, "buttons": [], "default": "",
                      "expire_s": None})

    def settings_action(self, what: str) -> None:
        """Buttons in the Settings window."""
        if what == "log":
            self.opener("-t", str(self.log_path))
        elif what == "config":
            self.opener("-t", str(self.log_path.parent / "config.json"))
        elif what == "reset_pos":
            self.app.reset_widget_pos()

    def clicked(self, item: str) -> None:
        """A menu item, on the UI thread."""
        a = self.app
        if item == "record":
            a.start()
        elif item == "local_next":
            a.toggle_local_next()
        elif item.startswith("mic:"):
            a.choose_device("mic", item[4:] or None)
            self.update()
        elif item == "pause":
            a.toggle_pause()
        elif item == "stop":
            a.stop("user")
        elif item == "discard":
            a.discard_from_tray()
        elif item == "show":
            a.show_widget()
        elif item == "review":
            r = self._calls()["review"]
            if r and r.get("review_url"):
                a.review(r["review_url"])
        elif item == "file":
            r = self._calls()["review"]
            if r:
                a.file_as_is(r["id"])
        elif item == "reset_pos":
            a.reset_widget_pos()
        elif item == "settings":
            self.open_settings()
        elif item in ("log", "config"):
            self.settings_action(item)
        elif item == "quit":
            a.quit()
