"""muesli-server: serve | reprocess | import-spike | status | file | context | smooth"""
import argparse
import json
import signal
import logging
import os
import shutil
import sys
import threading
import time
from dataclasses import asdict
from datetime import date, datetime
from pathlib import Path

from .api import create_app
from .config import Settings
from .jobs import JobQueue
from .pipeline import STEPS, Pipeline, StepError
from .recents import recent_people
from .smooth import smooth_markdown
from .registry import Registry
from .store import SessionStore
from .worker import Worker

CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


def new_ulid(now_ms: int | None = None) -> str:
    ms = int(time.time() * 1000) if now_ms is None else now_ms
    n = (ms << 80) | int.from_bytes(os.urandom(10), "big")
    return "".join(CROCKFORD[(n >> (5 * i)) & 31] for i in reversed(range(26)))


def build(settings):
    local = settings.transcriber == "local"
    store = SessionStore(settings.sessions_dir)
    queue = JobQueue(settings.data_dir / "jobs.db")
    registry = Registry(settings.registry_path)      # a missing file is an empty registry
    vault = None
    if not local:                                    # only Soniox's context reads the vault's notes
        from .vault import Vault
        vault = Vault(settings.vault_dir / "Meetings", registry)
    pipeline = Pipeline(settings, store, registry, vault=vault)
    people = lambda: {"people": [asdict(p) for p in registry.people() if p.id != settings.me_id],
                      "recent": recent_people(store, exclude_ids=(settings.me_id,))}
    preview = None
    if settings.context_page and not local:
        from .preview import context_preview
        preview = lambda names: context_preview(names, registry=registry, vault=pipeline.vault, me_id=settings.me_id,
                                                me_name=settings.me_name, today=date.today())
    app = create_app(settings, store, queue, people_provider=people, default_name=pipeline.default_name,
                     context_preview=preview)
    # the Mac's own server tells nobody anything: no phone notices about confidential calls
    notifier = (lambda *a, **k: False) if local else None
    worker = Worker(store, queue, pipeline, notifier=notifier)
    return app, worker, store, queue, pipeline


def watch_parent(pid: int, on_gone, interval: float = 2.0, stop=None, getppid=os.getppid) -> threading.Thread:
    """Call on_gone() once the process pid has exited (the Mac's muesli client, which
    started this server): the local server never outlives the app. Also once this process's
    own parent changes (it was reparented when the client died), so a new process that
    reuses the client's pid can't keep the server alive."""
    first_ppid = getppid()

    def loop():
        while not (stop and stop.is_set()):
            if getppid() != first_ppid:
                on_gone()
                return
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                on_gone()
                return
            except PermissionError:
                pass
            time.sleep(interval)
    t = threading.Thread(target=loop, daemon=True, name="parent-watch")
    t.start()
    return t


def import_spike(store, registry, rec_dir: Path, people: list[str]) -> str:
    rec_dir = Path(rec_dir)
    meta = json.loads((rec_dir / "meta.json").read_text())
    sid = new_ulid()
    started = datetime.fromisoformat(meta["started_utc"]).astimezone().replace(microsecond=0)   # this machine's zone
    resolved = []
    for name in people:
        hit = registry.find(name)
        resolved.append({"id": hit.id, "name": hit.name, "added_t": None} if hit
                        else {"id": None, "name": name.strip(), "added_t": None})
    store.write_manifest(sid, {"id": sid, "client_version": "spike-import", "started_at": started.isoformat(),
                               "mic_device": meta.get("mic_device"), "call_device": meta.get("call_device"),
                               "device_changes": [], "pauses": [], "people": resolved,
                               "stopped_at": meta.get("stopped_utc"), "stop_reason": "user",
                               "imported_from": str(rec_dir.resolve()), "test_only": True})
    d = store.path(sid)
    for track in ("mic", "call"):
        (d / track).mkdir(parents=True, exist_ok=True)
        shutil.copyfile(rec_dir / f"{track}.flac", d / track / "0000.flac")
        shutil.copyfile(rec_dir / f"{track}.log.jsonl", d / track / "0000.jsonl")
    store.update_state(sid, status="queued", chunk_counts={"mic": 1, "call": 1})
    return sid


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="muesli-server")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("serve")
    r = sub.add_parser("reprocess")
    r.add_argument("sid")
    r.add_argument("--from", dest="start", default="assemble", choices=STEPS[:-1])
    r.add_argument("--dry-run", action="store_true")
    i = sub.add_parser("import-spike")
    i.add_argument("rec_dir", type=Path)
    i.add_argument("--person", action="append", default=[])
    i.add_argument("--run", action="store_true")
    s = sub.add_parser("status")
    s.add_argument("sid")
    f = sub.add_parser("file")
    f.add_argument("sid")
    f.add_argument("--dry-run", action="store_true")
    c = sub.add_parser("context", help="Soniox terms for a recording, comma-separated, for transcribe --context-bias")
    c.add_argument("--person", action="append", default=[])
    c.add_argument("--date", type=date.fromisoformat, default=None, help="recording date; default today")
    m = sub.add_parser("smooth", help="drop fillers and stutters from a transcribe-skill transcript")
    m.add_argument("path", type=Path)
    m.add_argument("--in-place", action="store_true")
    a = ap.parse_args(argv)

    if a.cmd == "smooth":
        out = smooth_markdown(a.path.read_text())
        if a.in_place:
            a.path.write_text(out)
        else:
            sys.stdout.write(out)
        return 0

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    settings = Settings.from_env()
    app, worker, store, queue, pipeline = build(settings)

    if a.cmd == "serve":
        import uvicorn
        stop = threading.Event()
        threading.Thread(target=worker.run_forever, args=(stop,), daemon=True, name="worker").start()
        if os.environ.get("MUESLI_PARENT_PID"):
            watch_parent(int(os.environ["MUESLI_PARENT_PID"]), lambda: os.kill(os.getpid(), signal.SIGTERM))
        try:
            uvicorn.run(app, host="127.0.0.1", port=settings.port, log_level="info")
        finally:
            stop.set()
        return 0

    if a.cmd == "import-spike":
        sid = import_spike(store, pipeline.registry, a.rec_dir, a.person)
        if a.run:
            pipeline.run(sid)
        else:
            queue.enqueue(sid, "assemble")
        print(sid)
        print(f"{settings.public_base}/review/{sid}")
        return 0

    if a.cmd == "context":
        from .preview import context_preview
        d = context_preview(a.person, registry=pipeline.registry, vault=pipeline.vault, me_id=settings.me_id,
                            me_name=settings.me_name, today=a.date or date.today())
        print(", ".join(t.replace(",", " ") for t in d["terms"]))
        return 0

    if not store.exists(a.sid):
        print(f"unknown session {a.sid}", file=sys.stderr)
        return 1

    if a.cmd == "status":
        print(json.dumps(store.state(a.sid), indent=2))
        return 0

    if a.cmd == "reprocess":
        prev = store.state(a.sid)
        if prev.get("status") == "filed" and not a.dry_run:
            print(f"already filed at {prev.get('filed_path')}; edit it in Obsidian, or use --dry-run",
                  file=sys.stderr)
            return 2
        try:
            pipeline.run(a.sid, start=a.start)
        except StepError as e:
            store.update_state(a.sid, status="failed", error=str(e))
            print(f"failed: {e}", file=sys.stderr)
            return 1
        if a.dry_run:
            print(pipeline.file(a.sid, dry_run=True))
            store.update_state(a.sid, status=prev.get("status"), auto_file_at=prev.get("auto_file_at"))
        else:
            print(store.state(a.sid)["review_url"])
        return 0

    if a.cmd == "file":
        print(pipeline.file(a.sid, dry_run=a.dry_run))
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
