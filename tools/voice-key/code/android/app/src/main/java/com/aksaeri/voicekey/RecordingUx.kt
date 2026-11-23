package com.aksaeri.voicekey

import kotlin.math.sqrt

// ----------------------------------------------------------- recording-bar UX
//
// The pure decisions behind the recording bar: what the status line says while
// the mic is open, how clips are named and pruned, and what a tap on the
// indicator dot means. Top-level and Android-free so the JVM tests can walk
// them directly, same as FloatingRules and DictationRules.

/** The recording safety cap. One definition, shared by timer text and stop. */
internal const val MAX_RECORDING_MS = 5 * 60 * 1000L

/** How often the recording bar redraws its timer and level. */
internal const val RECORDING_TICK_MS = 250L

/** How close to the cap the timer starts saying so. */
internal const val CAP_WARNING_MS = 30_000L

/**
 * The transient slot's capacity. ~28 characters fit a normal portrait width,
 * but the narrowest supported layout ellipsises at ~21 — statuses that end in
 * an instruction must fit the smaller number or lose the instruction.
 */
internal const val STATUS_SLOT_CHARS = 28
internal const val STATUS_SLOT_MIN_CHARS = 21

// Fixed status strings, budget-tested in RecordingUxTest. The dot glyph ●
// refers to the indicator top-left, which is where the named tap lands.
internal const val STATUS_SENDING = "Sending…"
internal const val STATUS_HELD_FIELD_CHANGED = "Field changed — tap ●"
internal const val STATUS_HELD_NO_FIELD = "No field — tap ●"
internal const val STATUS_RETRY = "Send failed — tap ●"
internal const val STATUS_RETRY_AGAIN = "Failed again — tap ●"
internal const val STATUS_INSERT_NO_FIELD = "Focus a field, tap ●"
internal const val STATUS_INSERT_PASSWORD = "Not into a password"
internal const val STATUS_CLIP_GONE = "Clip gone — re-record"
internal const val STATUS_ONE_AT_A_TIME = "Wait for this one first"

/** "m:ss" for an elapsed duration. */
internal fun formatElapsed(ms: Long): String {
    val totalSeconds = ms / 1000
    return "%d:%02d".format(totalSeconds / 60, totalSeconds % 60)
}

private const val LEVEL_GLYPHS = "▁▂▃▄▅▆▇"
private const val MAX_AMPLITUDE = 32767f

/**
 * One glyph of mic level for a MediaRecorder.getMaxAmplitude() reading.
 *
 * Square-root scale rather than linear: speech at conversational distance
 * peaks a few thousand out of 32767, and a linear mapping would leave it
 * indistinguishable from silence — the exact confusion the indicator exists
 * to remove.
 */
internal fun levelBlock(amplitude: Int): Char {
    val norm = sqrt(amplitude.coerceIn(0, MAX_AMPLITUDE.toInt()) / MAX_AMPLITUDE)
    val i = (norm * (LEVEL_GLYPHS.length - 1)).toInt().coerceIn(0, LEVEL_GLYPHS.length - 1)
    return LEVEL_GLYPHS[i]
}

/** Slide [block] into [history], keeping only the newest [max] glyphs. */
internal fun appendLevelHistory(history: String, block: Char, max: Int = 3): String =
    (history + block).takeLast(max)

/** The whole recording-bar line: elapsed time, levels, cap warning. */
internal fun recordingStatusLine(elapsedMs: Long, maxMs: Long, levels: String): String {
    val time = formatElapsed(elapsedMs)
    val base = if (levels.isEmpty()) time else "$time $levels"
    return if (maxMs - elapsedMs <= CAP_WARNING_MS) {
        "$base · max ${formatElapsed(maxMs)}"
    } else {
        base
    }
}

/**
 * Cache filename for a clip recorded at [timestampMs]. Zero-padded so the
 * names sort chronologically as strings, which is what the prune relies on.
 */
internal fun clipFileName(timestampMs: Long): String = "clip-%013d.m4a".format(timestampMs)

private val CLIP_NAME = Regex("""clip-\d{13}\.m4a""")

/** The pre-1.1 fixed filename; never re-referenced, always safe to prune. */
private const val LEGACY_CLIP_NAME = "clip.m4a"

/**
 * Which of [names] to delete, keeping the newest [keep] clips and everything
 * in [protect]. Non-clip files are never touched; the legacy fixed name
 * "clip.m4a" is always pruned.
 *
 * [protect] exists for the failed clip a retry may still need: "keep the
 * newest two" must never delete the one file whose loss this feature was
 * built to prevent.
 */
internal fun clipsToPrune(names: Collection<String>, keep: Int, protect: Set<String> = emptySet()): List<String> {
    val legacy = names.filter { it == LEGACY_CLIP_NAME }
    val clips = names.filter { CLIP_NAME.matches(it) && it !in protect }.sorted()
    return legacy + clips.dropLast(keep)
}

/** What is currently recoverable from the last dictation, if anything. */
internal enum class RecoveryKind { HELD_TEXT, FAILED_CLIP }

/**
 * How full the hold ring is, 0..1, [elapsedMs] into a press that opens the
 * panel at [timeoutMs]. The ring shows how long to hold (2026-10-24).
 */
internal fun holdRingFraction(elapsedMs: Long, timeoutMs: Long): Float =
    if (timeoutMs <= 0) 1f else (elapsedMs.toFloat() / timeoutMs).coerceIn(0f, 1f)

/** What a tap on the floating disc should do. */
internal enum class MicTap { START, STOP, INSERT_HELD, IGNORE }

/**
 * The disc-tap decision. Held text wins over a new recording: an amber disc
 * holding words means one tap puts them in the field (2026-10-24:
 * "I'd basically always want to insert that text"). A failed clip doesn't
 * change the tap; the long-press panel offers its retry. A blocked insert
 * (no field, password field) keeps the text held, so the next tap tries again.
 */
internal fun micTapAction(state: DictationEngine.State, recovery: RecoveryKind?): MicTap = when (state) {
    DictationEngine.State.RECORDING -> MicTap.STOP
    DictationEngine.State.TRANSCRIBING -> MicTap.IGNORE
    DictationEngine.State.IDLE -> if (recovery == RecoveryKind.HELD_TEXT) MicTap.INSERT_HELD else MicTap.START
}

/** What a tap on the indicator dot should do. */
internal enum class IndicatorTap { INSERT_HELD, RETRY_CLIP, CONNECTIVITY }

/**
 * The dot-tap decision. Held text inserts in any state — committing text
 * disturbs nothing. A retry runs a transcription job, and the one-slot state
 * machine has no clean way to run two, so it waits for idle.
 */
internal fun indicatorTapAction(recovery: RecoveryKind?, idle: Boolean): IndicatorTap = when {
    recovery == RecoveryKind.HELD_TEXT -> IndicatorTap.INSERT_HELD
    recovery == RecoveryKind.FAILED_CLIP && idle -> IndicatorTap.RETRY_CLIP
    else -> IndicatorTap.CONNECTIVITY
}

/**
 * A space to put before a transcript when the cursor follows non-space text,
 * so dictation continues a sentence. Shared by every place a transcript lands.
 */
internal fun glueBefore(before: CharSequence?): String =
    if (!before.isNullOrEmpty() && !before.last().isWhitespace()) " " else ""

/**
 * The floating control's timer (design spec, 2026-09-28): elapsed "m:ss" up
 * to the last [CAP_WARNING_MS], then the time left, rounded up, behind a true
 * minus sign (U+2212) so it reads as a countdown rather than a hyphen.
 */
internal fun floatingTimerLabel(elapsedMs: Long, maxMs: Long): String {
    val left = maxMs - elapsedMs
    if (left > CAP_WARNING_MS) return formatElapsed(elapsedMs)
    val secs = (left.coerceAtLeast(0) + 999) / 1000
    return "\u2212" + "%d:%02d".format(secs / 60, secs % 60)
}

/**
 * Turns MediaRecorder amplitude readings into a 0..1 meter level that moves
 * for quiet sources and stays still for silence.
 *
 * Exists because the floating mic records with VOICE_RECOGNITION, which has
 * no automatic gain: on the user's phone its speech sat around -35 dBFS per
 * 250 ms tick, and the old fixed square-root scale put that in the bottom
 * step, so the meter looked flat while he spoke (2026-09-28). This scales to
 * a window that follows recent peaks instead.
 *
 * The ceiling floor is load-bearing. A first proposal of -42 dBFS let the
 * ceiling decay onto room noise after ~6 s of quiet, and the meter then read
 * full in silence, the opposite of the bug and just as misleading. -27 was
 * chosen by replaying his real clips: speech ~0.4, loud ~0.75, pauses ~0.1,
 * room noise ~0.1, dead mic exactly 0.
 */
internal class LevelNormaliser {
    private var ceiling = CEILING_START

    fun reset() { ceiling = CEILING_START }

    /** One reading per recording tick; [amplitude] as getMaxAmplitude returns it. */
    fun next(amplitude: Int): Float {
        val db = if (amplitude > 0) 20.0 * kotlin.math.log10(amplitude / 32767.0) else -90.0
        ceiling = maxOf(db, ceiling - DECAY_PER_TICK, CEILING_FLOOR)
        val x = ((db - (ceiling - WINDOW_DB)) / WINDOW_DB).coerceIn(0.0, 1.0)
        return Math.pow(x, 1.5).toFloat()
    }

    private companion object {
        const val CEILING_START = -27.0
        const val CEILING_FLOOR = -27.0
        const val DECAY_PER_TICK = 0.5 // dB per 250 ms, so 2 dB/s
        const val WINDOW_DB = 18.0
    }
}

/**
 * One animation frame of level smoothing: rise fast (70 ms) so speech shows
 * at once, fall slower (250 ms) so the glow does not flicker between ticks.
 */
internal fun smoothLevel(current: Float, target: Float, dtMs: Float): Float {
    val tau = if (target > current) 70f else 250f
    return current + (target - current) * (1f - kotlin.math.exp(-dtMs / tau))
}

/** Easing for the pill's grow and collapse: fast start, soft landing. */
internal fun easeOutCubic(t: Float): Float {
    val u = 1f - t.coerceIn(0f, 1f)
    return 1f - u * u * u
}

/** When the clip named [name] was recorded, from its [clipFileName] stamp; null for any other name. */
internal fun clipTimestamp(name: String): Long? =
    if (CLIP_NAME.matches(name)) name.substring(5, 18).toLongOrNull() else null
