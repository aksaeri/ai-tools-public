package com.aksaeri.voicekey

import android.text.InputType

// ------------------------------------------------------------ dictation rules
//
// The pure decisions behind DictationEngine worth reading, and testing, in
// isolation: where a finished transcript may be typed, and what to do with a
// saved microphone preference. Top-level and Android-free (bar the platform
// constants) so the JVM unit tests reach them directly. Moved here from
// VoiceInputService.kt when the keyboard was retired, 2026-10-09.

/** Why a finished transcript must not be committed. */
internal enum class TranscriptBlock { FIELD_CHANGED, NO_FIELD, PASSWORD_FIELD }

/**
 * Whether the transcript that came back may be committed, and if not, why not.
 * Null means commit it.
 *
 * [recordedEpoch] is the field counter as it stood when recording started and
 * [currentEpoch] as it stands now; they differ exactly when focus moved during
 * the round trip.
 *
 * The password check is a second, independent gate rather than a consequence of
 * the first: it holds even when the user tapped the mic in the password field
 * themselves, because a spoken transcript is never a password and behind the
 * mask there is nothing to see. It is deliberately *only* passwords: a URL
 * bar, a search box and an email field all take dictation, and dictating into
 * a search box is one of the main reasons this app exists.
 */
internal fun transcriptBlockFor(
    recordedEpoch: Int,
    currentEpoch: Int,
    hasField: Boolean,
    inputType: Int,
): TranscriptBlock? {
    if (recordedEpoch != currentEpoch) return TranscriptBlock.FIELD_CHANGED
    if (!hasField) return TranscriptBlock.NO_FIELD
    if (isPasswordField(inputType)) return TranscriptBlock.PASSWORD_FIELD
    return null
}

/**
 * True for every kind of password box: the three text variations and the
 * numeric PIN. Shared by the transcript gate and the floating control's
 * visibility, so that "never a password" cannot be true of one path and false
 * of another.
 */
internal fun isPasswordField(inputType: Int): Boolean =
    when (inputType and InputType.TYPE_MASK_CLASS) {
        InputType.TYPE_CLASS_TEXT -> when (inputType and InputType.TYPE_MASK_VARIATION) {
            InputType.TYPE_TEXT_VARIATION_PASSWORD,
            InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD,
            InputType.TYPE_TEXT_VARIATION_WEB_PASSWORD,
            -> true
            else -> false
        }
        InputType.TYPE_CLASS_NUMBER ->
            (inputType and InputType.TYPE_MASK_VARIATION) ==
                InputType.TYPE_NUMBER_VARIATION_PASSWORD
        else -> false
    }

/** What [DictationEngine.applyPreferredMic] should do about the saved mic
 *  preference, given how it resolved. See [resolveMicPreference]. */
internal enum class MicResolution {
    /** The resolved device is genuinely external — Settings would offer it
     *  today. Apply it. */
    USE_PREFERRED,

    /** The saved device is not currently attached (e.g. a headset unplugged
     *  since it was chosen). It may reconnect, so the preference is left
     *  alone; this recording just uses the default input. */
    USE_DEFAULT,

    /** The saved id resolves to a device that is not [isExternalMicType] — a
     *  built-in mic array element, or internal routing plumbing — which the
     *  current, filtered picker would never offer. Most likely saved by an
     *  older build of the picker. Use the default input *and* clear the
     *  preference: leaving it would let it keep resolving to the same stale
     *  device forever, and would make Settings' "using the phone's own
     *  microphone" text a lie. */
    USE_DEFAULT_AND_CLEAR,
}

/**
 * The pure decision behind [DictationEngine.applyPreferredMic]: given the
 * `AudioDeviceInfo.type` the saved mic id resolved to — `null` if
 * `getDevices()` no longer lists that id at all — what to do about it.
 *
 * Kept separate from the `AudioManager`/`MediaRecorder` calls around it so
 * the three-way branch (present-and-external / absent / present-but-internal)
 * is directly testable without a `Context`.
 */
internal fun resolveMicPreference(resolvedDeviceType: Int?): MicResolution = when {
    resolvedDeviceType == null -> MicResolution.USE_DEFAULT
    isExternalMicType(resolvedDeviceType) -> MicResolution.USE_PREFERRED
    else -> MicResolution.USE_DEFAULT_AND_CLEAR
}
