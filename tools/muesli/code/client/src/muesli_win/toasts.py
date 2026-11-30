"""The two notifications per call, as WinRT toasts. The ready toast carries
Review and File as is buttons; clicking its body also opens Review.

"Saved" is a passing note: it leaves Action Center after two minutes, and the
ready toast for the same call takes its slot (same tag and group), so the
one that needs a decision is the one left waiting."""
from datetime import datetime, timedelta, timezone

AUMID = "Muesli.Recorder"
SAVED_TTL = timedelta(minutes=2)


def toast_spec(kind: str, sid: str | None, now: datetime) -> dict:
    spec = {"tag": sid, "group": "call"} if sid else {}
    if kind == "saved":
        spec["expiration_time"] = now + SAVED_TTL
    elif kind == "ready":
        spec["long"] = True          # on screen ~25 s instead of ~5 s
    return spec


def activation_arg(arguments: str | None, default_arg: str) -> str:
    """Button clicks carry 'kind=sid'. A body click carries the toast's tag
    (windows-toasts sets launch=tag), so anything without '=' is the body."""
    a = arguments or ""
    return a if "=" in a else default_arg


class Toaster:
    def __init__(self, ui, logger, fallback_notify=None):
        self.ui, self.logger = ui, logger
        self.fallback = fallback_notify or (lambda title, body: None)
        self.app = None
        self._urls: dict[str, str] = {}
        try:
            from windows_toasts import InteractableWindowsToaster
            self._toaster = InteractableWindowsToaster("muesli", notifierAUMID=AUMID)
        except Exception as err:
            logger.warning("toasts unavailable (%s); using tray balloons", err)
            self._toaster = None

    def attach(self, app) -> None:
        self.app = app

    def _show(self, lines: list[str], buttons=(), default_arg: str = "", spec=None) -> None:
        if self._toaster is None:
            self.fallback(lines[0], " ".join(lines[1:]))
            return
        try:
            from windows_toasts import Toast, ToastButton
            toast = Toast(lines)
            try:
                from windows_toasts import ToastAudio
                toast.audio = ToastAudio(silent=True)
            except Exception:
                pass
            for key, val in (spec or {}).items():
                if key == "long":
                    from windows_toasts import ToastDuration
                    toast.duration = ToastDuration.Long
                else:
                    setattr(toast, key, val)
            for label, arg in buttons:
                toast.AddAction(ToastButton(label, arg))
            if buttons or default_arg:
                toast.on_activated = lambda args: self.ui.post(self._activated, activation_arg(args.arguments, default_arg))
            self._toaster.show_toast(toast)
        except Exception as err:
            self.logger.error("toast failed (%s); using a tray balloon", err)
            self.fallback(lines[0], " ".join(lines[1:]))

    def _activated(self, arg: str) -> None:
        kind, _, sid = arg.partition("=")
        if kind == "review" and sid in self._urls:
            self.app.review(self._urls[sid])
        elif kind == "file":
            self.app.file_as_is(sid)

    def saved(self, title: str, body: str, sid: str | None = None) -> None:
        self._show([title, body], spec=toast_spec("saved", sid, datetime.now(timezone.utc)))

    def ready(self, sid: str, title: str, url: str) -> None:
        self._urls[sid] = url
        self._show(["Ready to check", title], buttons=[("Review", f"review={sid}"), ("File as is", f"file={sid}")],
                   default_arg=f"review={sid}", spec=toast_spec("ready", sid, datetime.now(timezone.utc)))

    def message(self, title: str, body: str) -> None:
        self._show([title, body])
