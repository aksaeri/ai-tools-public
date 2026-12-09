"""The processing steps for one session, each idempotent, with progress in state.json."""
import hashlib
import json
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .assemble import assemble
from .errors import StepError
from .merge import dedup_mic, turns_by_speaker
from .note import NoteTurn, file_note, private_folder, render_note
from .smooth import smooth
from .prepare import prepare, prepare_in_person
from .title import confidential_title, fallback_title, sample_transcript
from .words import tokens_to_words

# The cloud parts (Soniox, the title model, the vault's context) are imported only when used,
# so local mode runs, and the published code works, without their modules.

STEPS = ["assemble", "prepare", "transcribe", "merge", "enrich", "review", "file"]
LAST_AUTO = STEPS.index("review")


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


MAIN_VOICE_SHARE = 0.8


def prefill_names(labels: dict, people: list[str], me_name: str) -> dict:
    """With one person named in the window, give that name to the call's main voice.
    Soniox sometimes splits a few words off into a second "speaker" (one call in
    October: 3 words against 296), which mustn't stop the pre-fill; two voices that
    both talk for real are left for the user to name."""
    names = {"me": me_name}
    remote = {lb: v["words"] for lb, v in labels.items() if lb != "me"}
    if len(people) == 1 and remote:
        top = max(remote, key=remote.get)
        if remote[top] >= MAIN_VOICE_SHARE * sum(remote.values()):
            names[top] = people[0]
    return names


class Pipeline:
    def __init__(self, settings, store, registry, soniox=None, titler=None, now=None, vault=None):
        self.s, self.store, self.registry = settings, store, registry
        self.vault = vault
        self._soniox = soniox
        self.titler = titler
        self.now = now or (lambda: datetime.now(timezone.utc))

    @property
    def soniox(self):
        if self._soniox is None:
            if self.local:
                from .localstt import LocalTranscriber
                self._soniox = LocalTranscriber(self.s.local_engine)
            else:
                from .soniox import SonioxClient
                self._soniox = SonioxClient(self.s.soniox_api_key)
        return self._soniox

    @property
    def local(self) -> bool:
        """The Mac's own server (local mode): on-device transcription, no title model, quiet notes."""
        return getattr(self.s, "transcriber", "soniox") == "local"

    # ----- driving -----
    def run(self, sid, start="assemble", dry_run=False):
        if start == "file":
            self.file(sid, dry_run=dry_run)
            return
        first = STEPS.index(start)
        steps = {k: v for k, v in (self.store.state(sid).get("steps") or {}).items()
                 if k in STEPS and STEPS.index(k) < first}
        self.store.update_state(sid, status="processing", steps=steps, error=None)
        for step in STEPS[first:LAST_AUTO + 1]:
            getattr(self, f"_{step}")(sid)
            steps[step] = self.now().isoformat()
            self.store.update_state(sid, steps=steps)

    def resume_step(self, sid, start):
        done = self.store.state(sid).get("steps") or {}
        for step in STEPS[STEPS.index(start):LAST_AUTO + 1]:
            if step not in done:
                return step
        return start

    # ----- helpers -----
    def _dir(self, sid) -> Path:
        return self.store.path(sid)

    def _started_at(self, sid) -> datetime:
        raw = self.store.manifest(sid).get("started_at")
        try:
            return datetime.fromisoformat(raw)
        except (TypeError, ValueError):
            return self.now().astimezone()

    def _read(self, sid, name):
        return json.loads((self._dir(sid) / name).read_text())

    def _write(self, sid, name, data):
        (self._dir(sid) / name).write_text(json.dumps(data, indent=2))

    # ----- steps -----
    def _assemble(self, sid):
        info = assemble(self.store, sid)
        self.store.update_state(sid, duration_s=round(info["duration_s"], 1), paused_s=info["paused_s"])

    def in_person(self, sid) -> bool:
        """One microphone with everyone on it (the Android app): diarize it, assume nobody is "me"."""
        return self.store.manifest(sid).get("mode") == "in_person"

    def _prepare(self, sid):
        if self.in_person(sid):
            info = prepare_in_person(self._dir(sid))
            if info["mic_silent"]:
                raise StepError("Nothing was recorded on either side")
            self.store.update_state(sid, in_person=True, mic_only=False, duration_s=round(info["duration_s"], 1))
            return
        info = prepare(self._dir(sid))
        if info["mic_silent"] and info["call_silent"]:
            raise StepError("Nothing was recorded on either side")
        self.store.update_state(sid, mic_only=info["call_silent"], duration_s=round(info["duration_s"], 1))

    def _job(self, sid, name, audio, diarize, context):
        cache = self._dir(sid) / "soniox" / f"{name}.json"
        sha = _sha256(self._dir(sid) / "derived" / audio)
        if cache.exists():
            cached = json.loads(cache.read_text())
            if cached.get("audio_sha256") == sha and cached.get("context") == context:
                return cached
        out = self.soniox.transcribe(self._dir(sid) / "derived" / audio, diarize=diarize, context=context)
        out.update(audio_sha256=sha, context=context)
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(out))
        return out

    def _context(self, sid) -> dict | None:
        """Names and terms that help Soniox spell what it hears. None in local mode: the
        on-device engine takes no context, so the vault isn't read at all."""
        if self.local:
            return None
        from .context import build_context
        from .vault import context_terms
        people = [p for p in self.store.manifest(sid).get("people") or [] if p.get("name")]
        names = [p["name"] for p in people]
        if self.vault is None:
            terms = self.registry.terms()
        else:
            ids = []
            for p in people:
                hit = p.get("id") or getattr(self.registry.find(p["name"]), "id", None)
                if hit and hit not in ids:
                    ids.append(hit)
            terms = context_terms(self.vault, self.registry, ids, me_id=self.s.me_id, today=self.now().date())
        return build_context(names, terms, self.s.me_name)

    def _transcribe(self, sid):
        ctx = self._context(sid)
        if self.in_person(sid):
            self._job(sid, "mic", "mic_clean.flac", True, ctx)
            self._write(sid, "soniox/call.json", {"tokens": [], "skipped": "in person: one microphone"})
            return
        self._job(sid, "mic", "mic_clean.flac", False, ctx)
        if self.store.state(sid).get("mic_only"):
            self._write(sid, "soniox/call.json", {"tokens": [], "skipped": "call track silent"})
        else:
            self._job(sid, "call", "call.flac", True, ctx)

    def _merge(self, sid):
        if self.in_person(sid):
            words = tokens_to_words(self._read(sid, "soniox/mic.json")["tokens"])
            for w in words:
                w.speaker = str(w.speaker) if w.speaker else "1"
            turns = turns_by_speaker(words)
            if not turns:
                raise StepError("No speech was found in the recording")
            labels: dict[str, dict] = {}
            for w in words:
                labels.setdefault(w.speaker, {"words": 0})["words"] += 1
            self._write(sid, "transcript.json", {
                "turns": [{"label": t.speaker, "start_ms": t.start_ms, "end_ms": t.end_ms, "text": t.text}
                          for t in turns],
                "labels": labels, "mic_only": False, "in_person": True})
            return
        mic = tokens_to_words(self._read(sid, "soniox/mic.json")["tokens"])
        call = tokens_to_words(self._read(sid, "soniox/call.json")["tokens"])
        for w in call:
            w.speaker = str(w.speaker) if w.speaker else "1"
        me = dedup_mic(mic, call)
        for w in me:
            w.speaker = "me"
        turns = turns_by_speaker(me + call)
        if not turns:
            raise StepError("No speech was found in the recording")
        labels: dict[str, dict] = {}
        for w in me + call:
            labels.setdefault(w.speaker, {"words": 0})["words"] += 1
        self._write(sid, "transcript.json", {
            "turns": [{"label": t.speaker, "start_ms": t.start_ms, "end_ms": t.end_ms, "text": t.text} for t in turns],
            "labels": labels, "mic_only": bool(self.store.state(sid).get("mic_only"))})

    def default_name(self, label):
        return self.s.me_name if label == "me" else f"Speaker {label}"

    def _enrich(self, sid):
        tr = self._read(sid, "transcript.json")
        people = [p for p in self.store.manifest(sid).get("people") or [] if p.get("name")]
        # in person, nobody's voice is known in advance: every speaker is named on the review page
        names = {} if tr.get("in_person") else prefill_names(tr["labels"], [p["name"] for p in people], self.s.me_name)
        text = sample_transcript([f"{names.get(t['label'], self.default_name(t['label']))}: {t['text']}"
                                  for t in tr["turns"]])
        if self.local:
            title = confidential_title(self._started_at(sid))
        else:
            titler = self.titler
            if titler is None:
                from .titlemodel import make_title as titler
            title = titler(text, [p["name"] for p in people], self.s.openrouter_api_key, self.s.title_model) \
                or fallback_title(self._started_at(sid))
        self._write(sid, "review.json", {"title": title, "names": names, "turn_names": {}})
        self.store.update_state(sid, title=title)

    def _review(self, sid):
        due = self.now() + timedelta(minutes=self.s.auto_file_minutes)
        self.store.update_state(sid, status="review_open", review_url=f"{self.s.public_base}/review/{sid}",
                                auto_file_at=due.isoformat())

    # ----- filing -----
    def note_text(self, sid) -> tuple[str, str]:
        tr, rv = self._read(sid, "transcript.json"), self._read(sid, "review.json")
        names, overrides = rv.get("names") or {}, rv.get("turn_names") or {}
        turns = [NoteTurn((overrides.get(str(i)) or names.get(t["label"]) or self.default_name(t["label"])).strip(),
                          t["start_ms"], smooth(t["text"])) for i, t in enumerate(tr["turns"])]
        turns = [t for t in turns if t.text]        # a turn that was only "Um," is gone
        title = (rv.get("title") or "").strip() or (confidential_title if self.local else fallback_title)(self._started_at(sid))
        text = render_note(title=title, started_at=self._started_at(sid),
                           duration_s=self.store.state(sid).get("duration_s") or 0,
                           turns=turns, audio_url=None if self.local else f"{self.s.public_base}/sessions/{sid}/audio",
                           source="muesli_local" if self.local else "muesli")
        return title, text

    def _test_sessions(self) -> set[str]:
        """Ids listed in <data_dir>/test-sessions.txt: test recordings marked before they reach the server."""
        p = self.s.data_dir / "test-sessions.txt"
        if not p.exists():
            return set()
        return {ln.strip() for ln in p.read_text().splitlines() if ln.strip() and not ln.startswith("#")}

    def file(self, sid, dry_run=False) -> Path:
        st = self.store.state(sid)
        if not dry_run and st.get("filed_path"):
            if st.get("status") != "filed":
                self.store.update_state(sid, status="filed", auto_file_at=None)
            return Path(st["filed_path"])
        title, text = self.note_text(sid)
        # a test_only session, or any session while <data_dir>/test-mode exists (client testing)
        test_only = (bool(self.store.manifest(sid).get("test_only")) or (self.s.data_dir / "test-mode").exists()
                     or sid in self._test_sessions())
        vault = self.s.data_dir / "dry-run-vault" if (dry_run or test_only) else self.s.vault_dir
        if self.local:
            private_folder(Path(vault) / "Meetings")
        path = file_note(vault, self._started_at(sid), title, text)
        if dry_run:
            self.store.update_state(sid, dry_run_path=str(path))
        else:
            self.store.update_state(sid, status="filed", filed_path=str(path), auto_file_at=None)
        return path
