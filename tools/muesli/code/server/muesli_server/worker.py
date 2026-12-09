"""The single background loop: run due jobs, auto-file, report failures."""
import logging
import threading
from datetime import datetime, timezone

from .pipeline import StepError

log = logging.getLogger("muesli.worker")
ACTIVE = ("queued", "processing", "filing")


def _default_notifier():
    """The home server's phone notices (notify.py); none where that module isn't installed."""
    try:
        from .notify import relay
    except ImportError:
        return lambda *a, **k: False
    return relay


class Worker:
    def __init__(self, store, queue, pipeline, notifier=None, now=None):
        self.store, self.queue, self.pipeline = store, queue, pipeline
        self.notifier = notifier or _default_notifier()
        self.now = now or (lambda: datetime.now(timezone.utc))

    def _fail(self, sid, msg):
        st = self.store.update_state(sid, status="failed", error=msg)
        label = st.get("title") or self.store.manifest(sid).get("started_at") or sid
        self.notifier("muesli: a call didn't transcribe",
                      f"{label}: {msg}. The audio is kept; I can reprocess it.", st.get("review_url"))

    def check_auto_file(self):
        now = self.now()
        for sid in self.store.ids():
            st = self.store.state(sid)
            due = st.get("auto_file_at")
            if st.get("status") == "review_open" and due and datetime.fromisoformat(due) <= now:
                if self.store.transition(sid, ("review_open",), "filing"):
                    self.queue.enqueue(sid, "file")

    def recover(self):
        queued = {j.sid for j in self.queue.pending()}
        for sid in self.store.ids():
            status = self.store.state(sid).get("status")
            if status in ACTIVE and sid not in queued:
                self.queue.enqueue(sid, "file" if status == "filing" else "assemble")

    def tick(self) -> bool:
        self.check_auto_file()
        job = self.queue.next_due()
        if job is None:
            return False
        sid = job.sid
        try:
            if job.step == "file":
                self.pipeline.file(sid)
            else:
                self.pipeline.run(sid, start=self.pipeline.resume_step(sid, job.step))
            self.queue.done(sid)
        except StepError as e:
            self.queue.done(sid)
            self._fail(sid, str(e))
        except Exception as e:  # transient: retry with backoff
            log.exception("session %s step %s failed", sid, job.step)
            if self.queue.retry(sid) is None:
                self._fail(sid, f"gave up after a day of retries: {e}")
            else:
                self.store.update_state(sid, error=str(e)[:500])
        return True

    def run_forever(self, stop: threading.Event, interval_s: float = 2.0):
        self.recover()
        while not stop.is_set():
            try:
                busy = self.tick()
            except Exception:
                log.exception("worker tick crashed")
                busy = False
            if not busy:
                stop.wait(interval_s)
