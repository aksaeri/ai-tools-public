"""Global shortcuts, registered by muesli.app (Carbon RegisterEventHotKey: no
Accessibility permission). Specs are the Windows strings ("ctrl+alt+r");
"alt" is Option and "win" is Command."""
from ..controls import parse_hotkey

_MAC_MODS = (("ctrl", "⌃"), ("control", "⌃"), ("alt", "⌥"), ("shift", "⇧"), ("win", "⌘"))


def format_mac(spec: str) -> str:
    """'ctrl+alt+r' -> '⌃⌥R', in the Mac's modifier order (⌃⌥⇧⌘)."""
    parts = [p.strip().lower() for p in spec.split("+") if p.strip()]
    *mods, key = parts or [""]
    sym = {m: s for m, s in _MAC_MODS}
    order = "⌃⌥⇧⌘"
    marks = sorted({sym[m] for m in mods if m in sym}, key=order.index)
    return "".join(marks) + (key.upper() if len(key) == 1 else key.capitalize())


def taken_message(specs: dict, failed: list[str]) -> str | None:
    if not failed:
        return None
    return "; ".join(f"{format_mac(specs[n])} is used by another app" for n in failed)


class MacHotkeys:
    def __init__(self, channel, logger):
        self.ch, self.logger = channel, logger
        self.on_error = lambda name, msg: None

    def bind(self, cfg: dict) -> list[str]:
        """Register both shortcuts (replacing any registered before). Returns the names that failed."""
        specs = {"record": cfg["hotkey_record"], "pause": cfg["hotkey_pause"]}
        for spec in specs.values():
            parse_hotkey(spec)                     # muesli.app gets only specs Windows would accept
        try:
            r = self.ch.request({"t": "hotkeys", "bind": specs})
        except Exception as err:
            self.logger.error("hotkeys not registered: %s", err)
            return list(specs)
        return [n for n in r.get("failed") or [] if n in specs]

    def rebind(self, cfg: dict) -> str | None:
        """app.py's rebind_hotkeys: None, or what to show in the Settings dialog."""
        failed = self.bind(cfg)
        return taken_message({"record": cfg["hotkey_record"], "pause": cfg["hotkey_pause"]}, failed)

    def start(self, cfg: dict) -> None:
        for name in self.bind(cfg):
            spec = cfg[f"hotkey_{name}"]
            self.on_error(name, f"Shortcut {format_mac(spec)} is used by another app. Change it in Settings.")

    def suspend(self) -> None:
        self.ch.send({"t": "unbind_hotkeys"})
