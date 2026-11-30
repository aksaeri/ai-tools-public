"""JSON lines to and from muesli.app over this process's stdin/stdout.

send() is safe from any thread. request() sends a message with an id and
waits for the app's {"t": "result", "id": ...}; results are matched on the
reader thread, so a caller blocked on the UI thread still gets its answer.
Every other message goes to on_event (on the reader thread: hand it to the
UI queue). EOF means the app has gone: on_eof runs once."""
import itertools
import json
import threading


class HostGone(Exception):
    pass


class Channel:
    def __init__(self, rfile, wfile, on_event, on_eof, logger=None):
        self.rfile, self.wfile = rfile, wfile
        self.on_event, self.on_eof = on_event, on_eof
        self.logger = logger
        self._wlock = threading.Lock()
        self._ids = itertools.count(1)
        self._waiting: dict[int, list] = {}      # id -> [Event, result]
        self._wait_lock = threading.Lock()
        self._closed = False
        self.thread = None

    def start(self) -> None:
        self.thread = threading.Thread(target=self._read_loop, daemon=True, name="host-reader")
        self.thread.start()

    def send(self, msg: dict) -> None:
        line = (json.dumps(msg, separators=(",", ":")) + "\n").encode("utf-8")
        with self._wlock:
            if self._closed:
                return
            try:
                self.wfile.write(line)
                self.wfile.flush()
            except (BrokenPipeError, OSError, ValueError) as err:
                if self.logger:
                    self.logger.error("host channel write failed: %s", err)

    def request(self, msg: dict, timeout: float = 5.0) -> dict:
        rid = next(self._ids)
        slot = [threading.Event(), None]
        with self._wait_lock:
            if self._closed:
                raise HostGone("muesli.app has quit")
            self._waiting[rid] = slot
        self.send(dict(msg, id=rid))
        try:
            if not slot[0].wait(timeout):
                raise TimeoutError(f"no answer from muesli.app to {msg.get('t')!r}")
        finally:
            with self._wait_lock:
                self._waiting.pop(rid, None)
        if slot[1] is None:
            raise HostGone("muesli.app has quit")
        return slot[1]

    def _read_loop(self) -> None:
        try:
            for raw in self.rfile:
                try:
                    msg = json.loads(raw)
                except ValueError:
                    if self.logger:
                        self.logger.warning("host sent a line that isn't JSON: %r", raw[:200])
                    continue
                if not isinstance(msg, dict):
                    continue
                if msg.get("t") == "result":
                    with self._wait_lock:
                        slot = self._waiting.get(msg.get("id"))
                    if slot is not None:
                        slot[1] = msg
                        slot[0].set()
                    continue
                try:
                    self.on_event(msg)
                except Exception:
                    if self.logger:
                        self.logger.exception("host event %r failed", msg.get("t"))
        except (OSError, ValueError) as err:
            if self.logger:
                self.logger.error("host channel read failed: %s", err)
        finally:
            with self._wait_lock:
                self._closed = True
                for slot in self._waiting.values():
                    slot[0].set()               # result stays None: HostGone
            self.on_eof()
