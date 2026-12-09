"""One pending job per session in SQLite, so work survives restarts."""
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path

BACKOFF_S = [60, 300, 900, 3600] + [3600] * 23


@dataclass
class Job:
    sid: str
    step: str
    attempts: int
    run_at: float


class JobQueue:
    def __init__(self, db_path: Path, clock=time.time):
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(db_path), check_same_thread=False)
        self.db.execute("CREATE TABLE IF NOT EXISTS jobs (sid TEXT PRIMARY KEY, step TEXT NOT NULL, "
                        "attempts INTEGER NOT NULL DEFAULT 0, run_at REAL NOT NULL)")
        self.db.commit()
        self.clock = clock
        self.lock = threading.Lock()

    def enqueue(self, sid, step="assemble", run_at=None):
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO jobs (sid, step, attempts, run_at) VALUES (?, ?, 0, ?)",
                            (sid, step, self.clock() if run_at is None else run_at))
            self.db.commit()

    def next_due(self):
        with self.lock:
            row = self.db.execute("SELECT sid, step, attempts, run_at FROM jobs WHERE run_at <= ? "
                                  "ORDER BY run_at LIMIT 1", (self.clock(),)).fetchone()
        return Job(*row) if row else None

    def done(self, sid):
        with self.lock:
            self.db.execute("DELETE FROM jobs WHERE sid = ?", (sid,))
            self.db.commit()

    def retry(self, sid):
        with self.lock:
            row = self.db.execute("SELECT attempts FROM jobs WHERE sid = ?", (sid,)).fetchone()
            if row is None:
                return None
            attempts = row[0]
            if attempts >= len(BACKOFF_S):
                self.db.execute("DELETE FROM jobs WHERE sid = ?", (sid,))
                self.db.commit()
                return None
            run_at = self.clock() + BACKOFF_S[attempts]
            self.db.execute("UPDATE jobs SET attempts = ?, run_at = ? WHERE sid = ?", (attempts + 1, run_at, sid))
            self.db.commit()
            return run_at

    def pending(self):
        with self.lock:
            rows = self.db.execute("SELECT sid, step, attempts, run_at FROM jobs ORDER BY run_at").fetchall()
        return [Job(*r) for r in rows]
