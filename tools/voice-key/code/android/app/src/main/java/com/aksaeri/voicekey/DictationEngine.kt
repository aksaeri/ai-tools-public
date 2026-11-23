package com.aksaeri.voicekey

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.media.AudioManager
import android.media.MediaRecorder
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.os.VibrationEffect
import android.os.Vibrator
import android.util.Log
import java.io.File

/** Where a finished transcript is written: the focused field, however reached. */
interface TextSink {
    /** Up to [n] characters immediately before the cursor, or null if unknown. */
    fun textBeforeCursor(n: Int): CharSequence?
    fun commit(text: String)
}

/**
 * What [DictationEngine] needs from whoever hosts it: since the keyboard was
 * retired (2026-10-09), only the floating service, which renders these on its
 * control.
 */
interface DictationHost {
    /**
     * Which field is focused, counted: bumped on every new field and every
     * finish, so a transcript can be tied back to the field it was dictated
     * for. See [deliverTranscript].
     */
    fun fieldEpoch(): Int
    /** The focused field, or null when nothing is focused. */
    fun sink(): TextSink?
    /** EditorInfo.inputType of the focused field; 0 when none. */
    fun inputType(): Int
    fun onStateChanged(state: DictationEngine.State)
    fun onRecoveryChanged(armed: Boolean)
    /**
     * Called every [RECORDING_TICK_MS] while recording. [levels] is a text
     * glyph strip (a leftover of the retired keyboard); [level] is the same
     * reading renormalised to 0..1 by [LevelNormaliser], for hosts that draw
     * a real meter.
     */
    fun onRecordingTick(elapsedMs: Long, levels: String, level: Float)
    fun showTransient(text: String, sticky: Boolean)
    fun onIndicator(indicator: Connectivity.Indicator)
    /** A transcript was just committed through [sink]. */
    fun onCommitted()
}

/**
 * Everything that is dictation rather than UI: the recorder, the round
 * trip, the one-slot recovery, clip retention, the field and password gates,
 * and the status fan-out.
 *
 * Extracted from VoiceInputService on 2026-09-28, behaviour unchanged, so the
 * keyboard and the floating control shared one copy of the fixes each of these
 * paths carries. The keyboard was retired on 2026-10-09; the floating control
 * is now the only host. Some kdoc below still dates from the keyboard.
 */
class DictationEngine(
    private val context: Context,
    private val host: DictationHost,
    private val audioSource: Int,
    private val tag: String,
    /** Sent to the server with each clip, so its log shows which surface recorded it. */
    private val deviceLabel: String,
    /** How [DictationHistory] names this host: "floating" (older rows may say "keyboard"). */
    private val source: String,
) {
    enum class State { IDLE, RECORDING, TRANSCRIBING }

    var state = State.IDLE
        private set

    private var recorder: MediaRecorder? = null
    private var audioFile: File? = null
    private val main = Handler(Looper.getMainLooper())

    /** [DictationHost.fieldEpoch] as it was when the current recording started. */
    private var recordingEpoch = -1

    // Safety: never record for more than MAX_RECORDING_MS.
    private val maxRecordingStop = Runnable { if (state == State.RECORDING) stopAndTranscribe() }

    // ---------------------------------------------------------- recovery state
    //
    // What survives of the last dictation when it could not be committed. One
    // slot, not a queue: the ring on the indicator dot means "the last
    // dictation left something to recover", and each new outcome replaces it.

    private sealed class Recovery {
        class HeldText(val text: String, val clip: String) : Recovery()
        class FailedClip(val file: File) : Recovery()
    }

    private var recovery: Recovery? = null

    /** True when the last dictation left something to recover. */
    val hasRecovery: Boolean get() = recovery != null

    private fun setRecovery(r: Recovery?) {
        recovery = r
        host.onRecoveryChanged(r != null)
    }

    private fun recoveryKind(): RecoveryKind? = when (recovery) {
        is Recovery.HeldText -> RecoveryKind.HELD_TEXT
        is Recovery.FailedClip -> RecoveryKind.FAILED_CLIP
        null -> null
    }

    /** What the last dictation left to recover, for a host's own recovery UI. */
    internal val recoveryKindNow: RecoveryKind? get() = recoveryKind()

    /** Insert the held transcript into the field focused now, if one is held. */
    fun insertHeldNow() {
        (recovery as? Recovery.HeldText)?.let { insertHeld(it) }
    }

    /** The clip whose transcript the recovery slot holds, if any. */
    fun heldClip(): String? = (recovery as? Recovery.HeldText)?.clip

    /**
     * Insert a past dictation's [text] (from the panel) into the field focused
     * now, with the same gates as held text. The held slot itself goes through
     * [insertHeld], so inserting it also clears the slot.
     */
    fun insertEntry(clip: String, text: String) {
        val held = recovery as? Recovery.HeldText
        if (held != null && held.clip == clip) insertHeld(held) else insertNow(clip, text, clearsSlot = false)
    }

    /**
     * Re-send any kept clip by name (from the panel). The transcript is
     * delivered like a fresh dictation for the field focused now: inserted,
     * or held if focus has gone.
     */
    fun retryClip(clipName: String) {
        if (state != State.IDLE) {
            showStatus(STATUS_ONE_AT_A_TIME, "retry of $clipName refused: a dictation is in flight", warn = false)
            return
        }
        val f = File(context.cacheDir, clipName)
        if (!f.exists()) {
            showStatus(STATUS_CLIP_GONE, "clip $clipName is no longer on disk; nothing left to retry")
            return
        }
        sendForTranscription(f, host.fieldEpoch(), isRetry = true)
    }

    /** Start a recording now, whatever is held (the panel's New recording). */
    fun startRecordingNow() {
        if (state == State.IDLE) startRecording()
    }

    /** Re-send the failed clip, if one is kept and nothing else is running. */
    fun retryFailedNow() {
        if (state != State.IDLE) return
        (recovery as? Recovery.FailedClip)?.let { retryFailedClip(it) }
    }

    // ------------------------------------------------------- recording ticker
    //
    // While the mic is open the status slot is a live line — elapsed time plus
    // a few glyphs of mic level — so a recording that is running looks like
    // one, and a dead mic shows a flat line instead of costing two minutes of
    // speech to discover. getMaxAmplitude returns the peak since the previous
    // call, which at a fixed tick is exactly the envelope wanted here.

    private var recordStartMs = 0L
    private var levelHistory = ""
    private val normaliser = LevelNormaliser()

    private val recordingTick = object : Runnable {
        override fun run() {
            if (state != State.RECORDING) return
            val amp = try { recorder?.maxAmplitude ?: 0 } catch (_: Exception) { 0 }
            levelHistory = appendLevelHistory(levelHistory, levelBlock(amp))
            host.onRecordingTick(SystemClock.elapsedRealtime() - recordStartMs, levelHistory, normaliser.next(amp))
            main.postDelayed(this, RECORDING_TICK_MS)
        }
    }

    private fun stopRecordingTick() {
        main.removeCallbacks(recordingTick)
        levelHistory = ""
    }

    // -------------------------------------------------------------- the mic

    fun onMicTap() {
        when (micTapAction(state, recoveryKind())) {
            MicTap.START -> startRecording()
            MicTap.STOP -> stopAndTranscribe()
            MicTap.INSERT_HELD -> (recovery as? Recovery.HeldText)?.let { insertHeld(it) }
            MicTap.IGNORE -> { /* one dictation in flight at a time */ }
        }
    }

    /**
     * The dot is the recovery handle first and the connectivity light second:
     * when the ring is showing, a tap inserts the held transcript or retries
     * the failed clip. With nothing to recover, a tap is the one moment the
     * user is actually looking at the dot, so it's the one moment worth
     * spending the transient slot on the failure detail — silent the rest of
     * the time by design.
     */
    fun onIndicatorTap() {
        when (indicatorTapAction(recoveryKind(), idle = state == State.IDLE)) {
            IndicatorTap.INSERT_HELD ->
                (recovery as? Recovery.HeldText)?.let { insertHeld(it) }
            IndicatorTap.RETRY_CLIP ->
                (recovery as? Recovery.FailedClip)?.let { retryFailedClip(it) }
            IndicatorTap.CONNECTIVITY ->
                refreshIndicator(showFailureDetail = true)
        }
    }

    /**
     * Re-check (or re-use a cached, still-fresh check of) server reachability
     * and reflect it on the dot. [Connectivity] owns the 30s cache and the
     * background thread; a failure there degrades to UNREACHABLE rather than
     * throwing, so this never needs its own try/catch.
     */
    fun refreshIndicator(showFailureDetail: Boolean = false) {
        Connectivity.check(context) { indicator, detail ->
            host.onIndicator(indicator)
            if (indicator == Connectivity.Indicator.UNREACHABLE) {
                if (showFailureDetail) {
                    showStatus(detail ?: "Unreachable", "server unreachable: ${detail ?: "no detail"}")
                } else {
                    // Silent on the panel by design; never silent in logcat.
                    Log.w(tag, "server unreachable: ${detail ?: "no detail"}")
                }
            }
        }
    }

    fun hasMicPermission(): Boolean =
        context.checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED

    private fun startRecording() {
        if (!hasMicPermission()) {
            // A service can't show the permission dialog itself; bounce through
            // a transparent activity.
            val i = Intent(context, PermissionActivity::class.java)
            i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            context.startActivity(i)
            showStatus(
                context.getString(R.string.status_no_permission),
                "mic tapped without RECORD_AUDIO; bounced to PermissionActivity",
                warn = false,
            )
            return
        }
        try {
            // Per-recording filenames, so a failed attempt's audio survives
            // the next mic tap — a fixed "clip.m4a" is the single reason the
            // 2026-08-29 Groq outage was unrecoverable on the phone. Prune
            // keeps the newest couple plus whatever a pending retry needs.
            // Plus every failed clip Settings still lists for a retry: the dot
            // holds only the newest, and with Tailscale off several can fail
            // in a row (2026-09-28).
            val protect = ((recovery as? Recovery.FailedClip)?.file?.name?.let { setOf(it) } ?: emptySet()) +
                DictationHistory.protectedClips(DictationHistory.readAll(context.filesDir))
            context.cacheDir.list()?.let { names ->
                for (n in clipsToPrune(names.toList(), keep = 2, protect = protect)) {
                    File(context.cacheDir, n).delete()
                }
            }
            val f = File(context.cacheDir, clipFileName(System.currentTimeMillis()))
            @Suppress("DEPRECATION")
            val r = MediaRecorder()
            r.setAudioSource(audioSource)
            r.setOutputFormat(MediaRecorder.OutputFormat.MPEG_4)
            r.setAudioEncoder(MediaRecorder.AudioEncoder.AAC)
            r.setAudioChannels(1)
            r.setAudioSamplingRate(16000)
            r.setAudioEncodingBitRate(48000)
            r.setOutputFile(f.absolutePath)
            r.prepare()
            applyPreferredMic(r)
            r.start()
            recorder = r
            audioFile = f
            // The field this dictation is for. See [deliverTranscript].
            recordingEpoch = host.fieldEpoch()
            recordStartMs = SystemClock.elapsedRealtime()
            levelHistory = ""
            normaliser.reset()
            changeState(State.RECORDING)
            buzz()
            main.postDelayed(maxRecordingStop, MAX_RECORDING_MS)
            main.postDelayed(recordingTick, RECORDING_TICK_MS)
        } catch (e: Exception) {
            changeState(State.IDLE)
            showStatus("Mic error: ${e.message}", "MediaRecorder failed to start", cause = e)
        }
    }

    /**
     * Points [r] at the saved microphone preference, if any.
     *
     * What happens once a saved id resolves — present-and-external,
     * currently absent, or present-but-not-external (a stale id, most likely
     * saved by an older, unfiltered build of the picker) — is
     * [resolveMicPreference]'s decision; this function is just the
     * Context-touching shell around it. In every branch [r] ends up
     * recording on *some* input; a mic preference never fails the recording.
     *
     * Wrapped in its own try/catch, separate from the outer recording setup:
     * an OEM audio HAL that throws out of `getDevices()`/`setPreferredDevice()`
     * must degrade to the default mic, not abort the recording entirely — a
     * mic preference is never worth losing dictation over.
     */
    private fun applyPreferredMic(r: MediaRecorder) {
        // Hoisted so the log line below can name what we were trying to apply;
        // -1 means the preference itself is what could not be read.
        var micId = -1
        try {
            val prefs = context.getSharedPreferences(TranscribeClient.PREFS, Context.MODE_PRIVATE)
            micId = prefs.getInt(TranscribeClient.KEY_MIC_ID, -1)
            if (micId >= 0) {
                val am = context.getSystemService(Context.AUDIO_SERVICE) as AudioManager
                val device = am.getDevices(AudioManager.GET_DEVICES_INPUTS).firstOrNull { it.id == micId }
                when (resolveMicPreference(device?.type)) {
                    // resolveMicPreference only returns USE_PREFERRED when
                    // resolvedDeviceType (== device?.type) was non-null.
                    MicResolution.USE_PREFERRED -> r.setPreferredDevice(device!!)
                    MicResolution.USE_DEFAULT -> {}
                    MicResolution.USE_DEFAULT_AND_CLEAR -> {
                        Log.w(tag, "clearing stale non-external mic preference (id=$micId, type=${device?.type})")
                        prefs.edit().putInt(TranscribeClient.KEY_MIC_ID, -1).apply()
                    }
                }
            }
        } catch (e: Exception) {
            // Fall through to the default input — see kdoc above. Silent to the
            // user by design; not silent in logcat, or a phone recording on the
            // wrong mic has nothing to show for it.
            Log.w(tag, "could not apply mic preference (id=$micId); using the default input", e)
        }
    }

    /** Stop recording and throw the clip away. */
    fun cancel() {
        main.removeCallbacks(maxRecordingStop)
        stopRecordingTick()
        try { recorder?.stop() } catch (_: Exception) {}
        recorder?.release()
        recorder = null
        changeState(State.IDLE)
        // The ticker's sticky line has no expiry of its own.
        host.showTransient("", false)
    }

    private fun stopAndTranscribe() {
        main.removeCallbacks(maxRecordingStop)
        stopRecordingTick()
        try {
            recorder?.stop()
        } catch (e: Exception) {
            recorder?.release()
            recorder = null
            changeState(State.IDLE)
            showStatus(
                "Recording too short",
                "MediaRecorder.stop() threw — usually a clip with no encoded frames",
                cause = e,
            )
            return
        }
        recorder?.release()
        recorder = null
        buzz()

        val f = audioFile
        if (f == null || !f.exists() || f.length() < 1000) {
            changeState(State.IDLE)
            showStatus(
                "Nothing recorded",
                "clip unusable: path=${f?.absolutePath} exists=${f?.exists()} bytes=${f?.length()}",
            )
            return
        }

        // Read now, not in the callback: by then a new recording may have
        // started and replaced it.
        sendForTranscription(f, recordingEpoch, isRetry = false)
    }

    /**
     * The round trip, shared by a fresh dictation and a dot-tap retry of a
     * failed one. On failure the clip becomes the armed recovery — it is on
     * disk under its own name and [clipsToPrune] protects it — so the user
     * taps the dot instead of saying it all again.
     */
    private fun sendForTranscription(f: File, epoch: Int, isRetry: Boolean) {
        changeState(State.TRANSCRIBING)
        // Sticky: the round trip can outlive the transient slot's 4s expiry,
        // and a blank slot mid-upload reads as "nothing is happening". Not
        // logged to file — fifty "Sending…" lines would push out the errors
        // the log exists to keep.
        showStatus(
            STATUS_SENDING,
            "sending ${f.name} (${f.length()} bytes)${if (isRetry) " — retry" else ""}",
            warn = false,
            sticky = true,
            logToFile = false,
        )

        TranscribeClient.transcribe(context, f, deviceLabel) { result ->
            main.post {
                changeState(State.IDLE)
                when (result) {
                    is TranscribeClient.Result.Ok -> {
                        // An outcome was reached; whatever the last dictation
                        // left to recover is superseded. deliverTranscript may
                        // arm a new recovery of its own.
                        setRecovery(null)
                        // And the server answered, so the dot can say so
                        // even if the last probe caught an outage.
                        Connectivity.markReachable()
                        host.onIndicator(Connectivity.Indicator.OK)
                        val text = result.text
                        if (text.isBlank()) {
                            // Recorded so a failed clip that comes back empty
                            // on retry stops being offered for another retry.
                            remember(f.name, DictationHistory.Status.SENT, "")
                            showStatus(
                                "Heard nothing — try again",
                                "server returned an empty transcript for ${f.name}",
                                warn = false,
                            )
                        } else {
                            deliverTranscript(text, epoch, f.name)
                        }
                    }
                    is TranscribeClient.Result.Err -> {
                        setRecovery(Recovery.FailedClip(f))
                        remember(f.name, DictationHistory.Status.FAILED, "")
                        showStatus(
                            if (isRetry) STATUS_RETRY_AGAIN else STATUS_RETRY,
                            "transcription failed: ${result.message} — " +
                                "clip kept as ${f.name}; long-press the mic to retry",
                        )
                        // A failed transcription is exactly when the user
                        // needs to know whether the server is the reason.
                        // Silent unless it changes the dot's colour — the
                        // status above already has the slot.
                        refreshIndicator()
                    }
                }
            }
        }
    }

    /** Commit the held transcript into whatever field is focused *now*. */
    private fun insertHeld(held: Recovery.HeldText) = insertNow(held.clip, held.text, clearsSlot = true)

    /** Commit [text] into the field focused now; [clearsSlot] when it is the held slot's. */
    private fun insertNow(clip: String, text: String, clearsSlot: Boolean) {
        val sink = host.sink()
        // Same gates as a fresh transcript, minus the epoch comparison — the
        // tap is the user saying "this field, now", which is the consent the
        // epoch check exists to approximate.
        val block = transcriptBlockFor(
            recordedEpoch = host.fieldEpoch(),
            currentEpoch = host.fieldEpoch(),
            hasField = sink != null,
            inputType = host.inputType(),
        )
        when (block) {
            TranscriptBlock.NO_FIELD -> showStatus(
                STATUS_INSERT_NO_FIELD,
                "held transcript kept — no field focused to insert into",
                warn = false,
            )
            TranscriptBlock.PASSWORD_FIELD -> showStatus(
                STATUS_INSERT_PASSWORD,
                "held transcript kept — the focused field is a password",
                warn = false,
            )
            // Unreachable: the epochs above are equal by construction.
            TranscriptBlock.FIELD_CHANGED -> {}
            null -> {
                commitTranscript(sink ?: return, text)
                remember(clip, DictationHistory.Status.SENT, text)
                if (clearsSlot) setRecovery(null)
                showStatus(
                    "✓ ${text.length} chars",
                    "${if (clearsSlot) "held" else "earlier"} transcript inserted (${text.length} chars)",
                    warn = false,
                )
            }
        }
    }

    /** Re-send the failed clip; the transcript targets the field focused now. */
    private fun retryFailedClip(failed: Recovery.FailedClip) {
        if (!failed.file.exists()) {
            setRecovery(null)
            showStatus(
                STATUS_CLIP_GONE,
                "failed clip ${failed.file.name} is no longer on disk; " +
                    "nothing left to retry",
            )
            return
        }
        sendForTranscription(failed.file, host.fieldEpoch(), isRetry = true)
    }

    /**
     * Put [text] into the field it was dictated for, or into nothing at all and
     * say which.
     *
     * The round trip takes seconds, and the phone is fully usable while it
     * runs: the user can tap into another field, or dismiss the keyboard
     * entirely. Nothing about the transcript says where it belongs, so
     * [recordedEpoch] does — it is the field epoch as it stood when the mic was
     * tapped. If the field has moved on, the transcript is dropped, out loud.
     * Committing it instead would type dictated words into whatever is focused
     * *now*.
     */
    private fun deliverTranscript(text: String, recordedEpoch: Int, clip: String) {
        val sink = host.sink()
        val currentEpoch = host.fieldEpoch()
        val block = transcriptBlockFor(
            recordedEpoch = recordedEpoch,
            currentEpoch = currentEpoch,
            hasField = sink != null,
            inputType = host.inputType(),
        )
        val n = text.length
        when (block) {
            // Not committing is still right — typing dictated words into
            // whatever is focused *now* would be worse. But the text is in
            // hand, and deleting it cost real content twice (2026-08-22
            // recovered from the server by hand; 2026-09-04 not recovered).
            // So it is held instead: the user focuses the field they meant,
            // picks Insert from the mic's long-press menu, and the transcript
            // lands. No network involved.
            TranscriptBlock.FIELD_CHANGED -> {
                setRecovery(Recovery.HeldText(text, clip))
                remember(clip, DictationHistory.Status.HELD, text)
                showStatus(
                    STATUS_HELD_FIELD_CHANGED,
                    "focus moved during transcription (epoch $recordedEpoch → $currentEpoch); " +
                        "$n chars held — focus the right field and long-press the mic to insert",
                )
            }
            TranscriptBlock.NO_FIELD -> {
                setRecovery(Recovery.HeldText(text, clip))
                remember(clip, DictationHistory.Status.HELD, text)
                showStatus(
                    STATUS_HELD_NO_FIELD,
                    "no input connection when the transcript arrived; " +
                        "$n chars held — focus a field and long-press the mic to insert",
                )
            }
            // A transcript dictated at a password prompt is the one thing NOT
            // worth holding: it was never going to be a password, and keeping
            // text around that was aimed at one invites pasting it somewhere
            // it shows.
            TranscriptBlock.PASSWORD_FIELD -> showStatus(
                "Password field — dropped",
                "focused field is a password; $n chars dropped",
            )
            null -> {
                // Non-null: a null sink is NO_FIELD above.
                commitTranscript(sink ?: return, text)
                remember(clip, DictationHistory.Status.SENT, text)
                showStatus("✓ $n chars", "committed $n chars", warn = false)
            }
        }
    }

    private fun commitTranscript(sink: TextSink, text: String) {
        // If the cursor follows non-space text, prepend a space so dictation
        // can continue a sentence naturally.
        sink.commit(glueBefore(sink.textBeforeCursor(1)) + text)
        host.onCommitted()
    }

    /**
     * Note an outcome in [DictationHistory] for Settings. A password-field
     * transcript is never passed here: it is dropped, not kept anywhere.
     */
    private fun remember(clip: String, status: DictationHistory.Status, text: String) {
        val ts = clipTimestamp(clip) ?: System.currentTimeMillis()
        DictationHistory.record(context.filesDir, DictationHistory.Entry(ts, clip, status, text, source))
    }

    /** Single writer for [state], so a host can never show a stale mic. */
    private fun changeState(s: State) {
        state = s
        host.onStateChanged(s)
    }

    /**
     * Put [shown] in the host's transient slot, and the whole story in
     * logcat *and* the on-device [StatusLog].
     *
     * The slot holds roughly 21-28 characters in portrait before it ellipsises,
     * and it is the only channel the UI has — the connectivity dot carries no
     * label by design. Every diagnostic this app can produce is longer than
     * that, so the text the user sees is a hint and [detail] is what actually
     * happened: untruncated, with whatever context the call site has.
     *
     * Logcat needs adb, which needs a computer, so [detail] also goes to the
     * status log that Settings can show and copy — that file is how a failure
     * gets diagnosed from the phone alone. Both live here rather than at each
     * call site so that a status added later cannot forget to write them.
     *
     * [sticky] keeps the text up past the slot's 4s expiry, for phases with no
     * natural end ("Sending…"); the next status replaces it. [logToFile]=false
     * exempts high-frequency progress lines from the 50-entry file so they
     * cannot push out the errors it exists to keep.
     */
    fun showStatus(
        shown: String,
        detail: String = shown,
        warn: Boolean = true,
        cause: Throwable? = null,
        sticky: Boolean = false,
        logToFile: Boolean = true,
    ) {
        if (warn) Log.w(tag, detail, cause) else Log.i(tag, detail, cause)
        if (logToFile) {
            val full = if (cause != null) detail + "\n" + Log.getStackTraceString(cause) else detail
            StatusLog.append(context.filesDir, System.currentTimeMillis(), shown, full)
        }
        host.showTransient(shown, sticky)
    }

    private fun buzz() {
        try {
            @Suppress("DEPRECATION")
            val v = context.getSystemService(Context.VIBRATOR_SERVICE) as Vibrator
            v.vibrate(VibrationEffect.createOneShot(30, VibrationEffect.DEFAULT_AMPLITUDE))
        } catch (_: Exception) {}
    }

    /** The host is going away: stop timers and free the recorder. */
    fun release() {
        main.removeCallbacks(maxRecordingStop)
        stopRecordingTick()
        recorder?.release()
        recorder = null
    }
}
