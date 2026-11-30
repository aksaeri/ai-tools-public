"""The two notifications per call, posted by muesli.app (UNUserNotificationCenter).
Same content and timing as the Windows toasts: "Saved" leaves after two
minutes, and "Ready to check" for the same call replaces it (same id) with
Review and File as is buttons; clicking its body opens Review."""
from ..toasts import SAVED_TTL


class MacToaster:
    def __init__(self, channel, logger):
        self.ch, self.logger = channel, logger
        self.app = None
        self._urls: dict[str, str] = {}

    def attach(self, app) -> None:
        self.app = app

    def _show(self, title: str, body: str, sid=None, buttons=(), default_arg: str = "", expire_s=None) -> None:
        self.ch.send({"t": "notify", "id": sid, "title": title, "body": body,
                      "buttons": [list(b) for b in buttons], "default": default_arg, "expire_s": expire_s})

    def activated(self, arg: str) -> None:
        """A notification or one of its buttons was clicked (on the UI thread)."""
        kind, _, sid = (arg or "").partition("=")
        if kind == "review" and sid in self._urls:
            self.app.review(self._urls[sid])
        elif kind == "file":
            self.app.file_as_is(sid)

    def saved(self, title: str, body: str, sid: str | None = None) -> None:
        self._show(title, body, sid=sid, expire_s=SAVED_TTL.total_seconds())

    def ready(self, sid: str, title: str, url: str) -> None:
        self._urls[sid] = url
        self._show("Ready to check", title, sid=sid,
                   buttons=[("Review", f"review={sid}"), ("File as is", f"file={sid}")], default_arg=f"review={sid}")

    def message(self, title: str, body: str) -> None:
        self._show(title, body)
