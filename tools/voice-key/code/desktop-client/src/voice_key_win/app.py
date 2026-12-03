import threading
import time

from .client import TranscribeError
from .flac import encode_flac


# Seconds before the safety stop at which a short beep warns that the
# recording is about to end.
CAP_WARNINGS_S = (15, 10, 5)


class VoiceKeyApp:
    def __init__(self, cfg, logger, *, recorder, player, clipboard_fn,
                 transcribe_fn, healthz_fn, queue, notify_fn=None,
                 update_fn=None, clipboard_gap_s=0.3, run_async=True, recent=None):
        self.cfg = cfg
        self.logger = logger
        self.recorder = recorder
        self.player = player
        self.clipboard_fn = clipboard_fn
        self.transcribe_fn = transcribe_fn
        self.healthz_fn = healthz_fn
        self.queue = queue
        self.notify_fn = notify_fn or (lambda title, body: None)
        self.update_fn = update_fn or (lambda: None)
        self.clipboard_gap_s = clipboard_gap_s
        self.run_async = run_async
        self.recent = recent          # recent.RecentStore: the menu's Recent list, or None
        self.state = "idle"
        self.healthy = True
        self.hotkey_error = None
        self.device_label = "default"
        self._lock = threading.Lock()
        self._drain_lock = threading.Lock()
        self._clipboard_lock = threading.Lock()
        self._cap_warned = set()

    # -- helpers -------------------------------------------------------
    @property
    def queued(self) -> int:
        return self.queue.count()

    def _spawn(self, fn, *args):
        if self.run_async:
            threading.Thread(target=fn, args=args, daemon=True).start()
        else:
            fn(*args)

    def _set_state(self, state: str):
        self.state = state
        self.update_fn()

    def _label(self) -> str:
        # the device actually used, not the configured one — after a
        # LookupError fallback these can differ (M1)
        return f"voice-key-win: {self.device_label}"

    def _toast(self, body: str) -> str:
        # Preview, not delivery - the clipboard carries the whole text.
        # 200 chars is ~35 words, inside the user's asked-for 30-50, and
        # under the 255-WCHAR szInfo ceiling. Trim lands on a word boundary
        # with an ellipsis, never mid-word; the hard cut survives only for
        # whitespace-free bodies (URLs, dumps).
        limit = 200
        if len(body) <= limit:
            return body
        cut = body.rfind(" ", 0, limit)
        if cut < limit // 2:
            cut = limit - 1
        return body[:cut].rstrip() + "…"

    def _clipboard_write(self, text: str) -> bool:
        ok = self.clipboard_fn(text)
        if not ok:
            self.player.play("error")
            self.logger.error("clipboard write failed")
            self.notify_fn("Voice Key", self._toast("Clipboard busy — dictation NOT on clipboard"))
        return ok

    # -- events --------------------------------------------------------
    def on_hotkey(self):
        try:
            with self._lock:
                if self.state == "transcribing":
                    return
                if self.state == "idle":
                    self._start_recording()
                else:
                    self._stop_and_transcribe()
        except Exception:
            # last line of defense: an exception escaping on_hotkey kills
            # the Windows message pump that calls it
            self.logger.exception("on_hotkey failed")

    def on_hotkey_error(self, msg: str):
        self.hotkey_error = msg
        self.logger.error(msg)
        self.update_fn()

    def _start_recording(self):
        opened_at = time.monotonic()
        try:
            self.device_label = self.recorder.start(self.cfg.get("device_name"))
        except LookupError:
            # spec: fall back to default, error sound, toast — never record
            # silently from the wrong mic
            self.player.play("error")
            self.notify_fn("Voice Key", self._toast("Saved microphone missing; using default"))
            try:
                self.device_label = self.recorder.start(None)
            except Exception as err:
                self._recording_failed(err)
                return
        except Exception as err:
            # any other capture failure (device died mid-open): an exception
            # escaping on_hotkey would kill the listener's message pump, so
            # every start path must swallow and report instead of raising
            self._recording_failed(err)
            return
        self._cap_warned = set()
        self._set_state("recording")
        # how long the mic took to open: a slow first open after an install
        # (macOS re-checking the permission) shows here, not as a lost press
        self.logger.info("recording started mic=%r (mic opened in %.1f s)", self.device_label,
                         time.monotonic() - opened_at)
        self.player.play("record_start")
        self._spawn(self._preflight_health)

    def _recording_failed(self, err):
        self.player.play("error")
        self.notify_fn("Voice Key", self._toast(f"Could not start recording: {err}"))
        self.logger.error("recording failed to start: %s", err)
        self._set_state("idle")

    def _preflight_health(self):
        ok = self.healthz_fn(self.cfg["endpoint"], timeout=1.0)
        if not ok:
            # route through on_health so the healthy->unhealthy transition is
            # logged: setting self.healthy directly here left outages with a
            # lone "health: ok" recovery line and no counterpart (observed
            # during an on-device network test)
            self.on_health(False)
            self.player.play("error")

    def _stop_and_transcribe(self, autostop=False):
        # capture before stop(): Recorder.seconds() reads elapsed time off
        # the live stream and returns 0.0 once it's closed
        duration = self.recorder.seconds()
        self.logger.info("stopping recording (%.1fs)", duration)
        t = time.monotonic()
        try:
            pcm = self.recorder.stop()
        except Exception as err:
            self._stop_failed(err)
            return
        if getattr(self.recorder, "stuck", False):
            # the device hung on stop: the audio is safe (taken before the stop),
            # but this process can't record again until it restarts
            self.logger.error("AUDIO STUCK: the audio device hung on stop (%.1fs); the recording is kept "
                              "and will be transcribed", time.monotonic() - t)
            self.on_audio_stuck()
        else:
            self.logger.info("recording stopped in %.2fs", time.monotonic() - t)
        self.player.play("autostop" if autostop else "record_stop")
        if len(pcm) == 0:
            # zero-length capture (instant double-tap, dead device): nothing
            # to transcribe, so never touch the network or the queue
            self.player.play("error")
            self.notify_fn("Voice Key", self._toast("Nothing recorded"))
            self._set_state("idle")
            return
        self._set_state("transcribing")
        try:
            flac_bytes = encode_flac(pcm)
        except Exception as err:
            self._stop_failed(err)
            return
        self._spawn(self._transcribe, flac_bytes, duration)

    def on_audio_stuck(self):
        """The audio system hung. Default: say so; the Mac app restarts itself."""
        self.notify_fn("Voice Key", self._toast("The audio system got stuck. Your dictation is safe; "
                                                "quit and reopen Voice Key before the next one."))

    def _stop_failed(self, err):
        # mirror of _recording_failed: a raised exception here (mid-recording
        # device unplug etc.) would unwind into the hotkey pump or the
        # autostop ticker and kill it
        self.player.play("error")
        self.notify_fn("Voice Key", self._toast("Could not save recording"))
        self.logger.error("stop/encode failed: %s", err)
        self._set_state("idle")

    def _transcribe(self, flac_bytes: bytes, duration: float):
        try:
            result = self.transcribe_fn(
                self.cfg["endpoint"], flac_bytes, self._label(),
                timeout=self.cfg["request_timeout_seconds"],
            )
        except TranscribeError as err:
            self.on_failure(flac_bytes, err, duration)
            return
        except Exception as err:
            # anything that isn't already a TranscribeError (IncompleteRead,
            # JSONDecodeError, ...) must still land in the queue, not vanish
            self.on_failure(flac_bytes, TranscribeError(None, str(err)), duration)
            return
        finally:
            self._set_state("idle")
        self.on_result(result, duration)

    def on_result(self, result, duration: float = 0.0):
        if not result.raw and not result.cleaned:
            # nothing was said (or nothing survived STT): never touch the
            # clipboard with an empty dictation
            self.player.play("error")
            self.notify_fn("Voice Key", self._toast("No speech detected"))
            self.logger.info("ok %.1fs %.0fKB: empty transcript", duration, result.bytes / 1024)
            return
        # No app-side preview cut: _toast's 200-char cap (pystray szInfo is
        # 256 WCHARs) is the single limit. Anything shorter that the user
        # sees cut off is the OS toast's visual truncation, not ours.
        toast = result.cleaned or result.raw
        # held across the whole raw->gap->cleaned sequence so a live
        # dictation and a drain can't interleave their clipboard writes.
        # The gap is what gets raw into Win+V history: the history service
        # reads the clipboard asynchronously after each change, so a value
        # replaced too soon is never recorded (backlog §7).
        with self._clipboard_lock:
            if result.raw and result.raw != result.cleaned:
                if self._clipboard_write(result.raw):
                    time.sleep(self.clipboard_gap_s)
            # one chime per dictation, once the text to paste is in place
            # (two chimes, raw then cleaned, was one too many: 2026-10-16)
            if self._clipboard_write(result.cleaned):
                self.player.play("cleaned_ready")
        if result.cleanup_warning:
            toast += f"  [cleanup: {result.cleanup_warning}]"
        self.notify_fn("Voice Key", self._toast(toast))
        self.logger.info(
            "ok %.1fs %.0fKB stt %.2fs cleanup %.2fs -> %dch (raw %dch) mic=%r",
            duration, result.bytes / 1024, result.stt_s, result.cleanup_s,
            len(result.cleaned), len(result.raw), self.device_label,
        )
        if self.recent is not None:
            try:
                self.recent.add(result.cleaned or result.raw)
            except Exception as err:
                self.logger.error("keeping the recent dictation failed: %s", err)
        self.update_fn()

    def on_failure(self, flac_bytes: bytes, err: TranscribeError, duration: float = 0.0):
        entry = self.queue.add(flac_bytes, self._label(), err.message)
        if not err.retryable:
            self.queue.mark_failure(entry, err.message, retryable=False)
            self.notify_fn("Voice Key", self._toast(f"Dictation rejected: {err.message[:80]}"))
        else:
            self.notify_fn("Voice Key", self._toast("Server unreachable; dictation queued"))
        self.player.play("error")
        self.logger.info("QUEUED %.1fs %.0fKB: %s", duration, len(flac_bytes) / 1024, err.message)
        self.update_fn()

    def on_health(self, ok: bool):
        was = self.healthy
        self.healthy = ok
        if ok != was:
            self.logger.info("health: %s", "ok" if ok else "unreachable")
        if ok and not was:
            self.request_drain()
        self.update_fn()

    def request_drain(self, include_exhausted=False, from_menu=False):
        self._spawn(self._drain, include_exhausted, from_menu)

    def _drain(self, include_exhausted=False, from_menu=False):
        # non-blocking: a drain already in flight (poller, health edge, or
        # the menu button) must not overlap another and double-send entries
        if not self._drain_lock.acquire(blocking=False):
            return
        total = recovered = no_speech = rejected = 0
        stopped = clip_failed = False
        try:
            entries = self.queue.all_retryable() if include_exhausted else self.queue.pending()
            total = len(entries)
            for i, entry in enumerate(entries, 1):
                try:
                    result = self.transcribe_fn(
                        self.cfg["endpoint"], entry.audio_path.read_bytes(),
                        entry.meta.get("device_label", "voice-key-win"),
                        timeout=self.cfg["request_timeout_seconds"],
                    )
                except TranscribeError as err:
                    self.queue.mark_failure(entry, err.message, err.retryable)
                    if err.retryable:
                        stopped = True
                        break  # server still down; stop hammering
                    rejected += 1
                    continue
                except Exception as err:
                    # mirror _transcribe's generic guard: a malformed
                    # response or similar must not kill the drain thread
                    self.queue.mark_failure(entry, str(err), True)
                    stopped = True
                    break
                if not result.raw and not result.cleaned:
                    # The audio is fixed, so a clip that comes back empty once
                    # comes back empty every time (no speech, or only Whisper's
                    # near-silence "." that the server drops). Retrying it
                    # forever just re-uploads it: two clips reached 15
                    # attempts on the Windows test PC, 2026-11. failed/ keeps the audio.
                    self.queue.mark_failure(entry, "empty transcript", retryable=False)
                    no_speech += 1
                    self.logger.info("drain: no speech in queued clip %s; moved to failed/", entry.id)
                    continue
                with self._clipboard_lock:
                    if result.raw and result.raw != result.cleaned:
                        if self._clipboard_write(result.raw):
                            time.sleep(self.clipboard_gap_s)
                    cleaned_ok = self._clipboard_write(result.cleaned)
                if not cleaned_ok:
                    # audio is never deleted automatically: the text never
                    # reached the user, so this isn't a transcription
                    # failure either — leave the entry queued and stop
                    clip_failed = True  # _clipboard_write has already said so
                    break
                self.player.play("recovered")
                self.notify_fn("Voice Key", self._toast(f"Recovered queued clip ({i} of {total})"))
                self.queue.resolve(entry)
                recovered += 1
        finally:
            self._drain_lock.release()
        if total:
            self.logger.info("drain: %d queued, %d recovered, %d no speech, %d rejected%s",
                             total, recovered, no_speech, rejected,
                             ", stopped: server unreachable" if stopped else "")
        if from_menu and not recovered and not clip_failed:
            self._drain_summary(total, no_speech, rejected, stopped)
        self.update_fn()

    def _drain_summary(self, total, no_speech, rejected, stopped):
        # A menu click that recovers nothing must say why, or the button looks
        # dead. Automatic drains (health edge, poller) stay quiet.
        def clips(n):
            return f"{n} queued clip" + ("" if n == 1 else "s")
        if not total:
            self.notify_fn("Voice Key", "Nothing queued")
            return
        self.player.play("error")
        if stopped:
            left = self.queue.count()
            self.notify_fn("Voice Key", f"Server unreachable; {left} clip{'' if left == 1 else 's'} still queued")
            return
        parts = []
        if no_speech:
            parts.append(f"No speech in {clips(no_speech)}")
        if rejected:
            parts.append(f"{clips(rejected)} rejected by the server")
        self.notify_fn("Voice Key", "; ".join(parts) + "; moved to failed")

    def autostop_check(self):
        if self.state != "recording":
            return
        left = self.cfg["max_recording_seconds"] - self.recorder.seconds()
        crossed = {t for t in CAP_WARNINGS_S if left <= t} - self._cap_warned
        if crossed and left > 0:
            # one beep per tick even if a slow tick crossed two marks
            self._cap_warned |= crossed
            self.player.play("cap_warning")
        if left <= 0:
            with self._lock:
                if self.state == "recording":
                    self.logger.info("autostop at %.0fs", self.recorder.seconds())
                    self._stop_and_transcribe(autostop=True)
