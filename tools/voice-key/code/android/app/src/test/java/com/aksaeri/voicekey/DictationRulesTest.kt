package com.aksaeri.voicekey

import android.media.AudioDeviceInfo
import android.text.InputType
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * The pure rules in `DictationRules.kt`: where a finished transcript may be
 * typed, and what to do with a saved microphone preference. Carried over from
 * VoiceInputRulesTest when the keyboard was retired (2026-10-09); the
 * keyboard-only rules and their tests went with it.
 */
class DictationRulesTest {

    private val text = InputType.TYPE_CLASS_TEXT

    private fun textField(variation: Int) = InputType.TYPE_CLASS_TEXT or variation

    // ----------------------------------------- where a transcript may be typed
    //
    // Dictation is the one path where seconds pass between the user asking for
    // text and the text arriving, so it is the only one where the field can
    // change underneath it. The epoch is what ties the transcript back to the
    // field that was focused when the mic was tapped.

    @Test fun aTranscriptGoesIntoTheFieldItWasRecordedFor() {
        assertNull(transcriptBlockFor(7, 7, hasField = true, inputType = text))
    }

    @Test fun aTranscriptIsDroppedWhenFocusMovedWhileItWasInFlight() {
        assertEquals(
            TranscriptBlock.FIELD_CHANGED,
            transcriptBlockFor(7, 8, hasField = true, inputType = text),
        )
        // Including into a password field, which is the case that matters: the
        // typed path is gated against this and, before the epoch, this was not.
        assertEquals(
            TranscriptBlock.FIELD_CHANGED,
            transcriptBlockFor(
                7, 8,
                hasField = true,
                inputType = textField(InputType.TYPE_TEXT_VARIATION_PASSWORD),
            ),
        )
    }

    @Test fun aTranscriptIsNotSilentlyDiscardedWhenTheFieldWentAway() {
        assertEquals(
            TranscriptBlock.NO_FIELD,
            transcriptBlockFor(7, 7, hasField = false, inputType = text),
        )
    }

    @Test fun aTranscriptIsNeverTypedIntoAPasswordFieldEvenIfDictatedThere() {
        for (variation in listOf(
            InputType.TYPE_TEXT_VARIATION_PASSWORD,
            InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD,
            InputType.TYPE_TEXT_VARIATION_WEB_PASSWORD,
        )) {
            assertEquals(
                TranscriptBlock.PASSWORD_FIELD,
                transcriptBlockFor(7, 7, hasField = true, inputType = textField(variation)),
            )
        }
        assertEquals(
            TranscriptBlock.PASSWORD_FIELD,
            transcriptBlockFor(
                7, 7,
                hasField = true,
                inputType = InputType.TYPE_CLASS_NUMBER or InputType.TYPE_NUMBER_VARIATION_PASSWORD,
            ),
        )
    }

    @Test fun dictationWorksInAddressSearchAndEmailFields() {
        // Only passwords are gated: dictating into these is the point of the app.
        for (variation in listOf(
            InputType.TYPE_TEXT_VARIATION_URI,
            InputType.TYPE_TEXT_VARIATION_FILTER,
            InputType.TYPE_TEXT_VARIATION_EMAIL_ADDRESS,
        )) {
            assertNull(transcriptBlockFor(7, 7, hasField = true, inputType = textField(variation)))
        }
        // And a phone-number box, which is not text at all.
        assertNull(transcriptBlockFor(7, 7, hasField = true, inputType = InputType.TYPE_CLASS_PHONE))
    }

    @Test fun everyKindOfPasswordFieldIsRecognised() {
        for (variation in listOf(
            InputType.TYPE_TEXT_VARIATION_PASSWORD,
            InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD,
            InputType.TYPE_TEXT_VARIATION_WEB_PASSWORD,
        )) {
            assertTrue(isPasswordField(textField(variation)))
        }
        assertTrue(isPasswordField(InputType.TYPE_CLASS_NUMBER or InputType.TYPE_NUMBER_VARIATION_PASSWORD))
        // And nothing else is mistaken for one — the variations share bits.
        assertFalse(isPasswordField(text))
        assertFalse(isPasswordField(textField(InputType.TYPE_TEXT_VARIATION_WEB_EDIT_TEXT)))
        assertFalse(isPasswordField(InputType.TYPE_CLASS_NUMBER))
        assertFalse(isPasswordField(InputType.TYPE_CLASS_PHONE))
    }

    // ------------------------------------------------------ mic preference
    //
    // What DictationEngine.applyPreferredMic does once the saved id has resolved (or failed
    // to). Motivated by a real regression: Settings started filtering its
    // picker to external devices only, but recording kept honouring any
    // saved id, including one from an older build's unfiltered picker.

    @Test fun anExternalDeviceIsPreferred() {
        assertEquals(MicResolution.USE_PREFERRED, resolveMicPreference(AudioDeviceInfo.TYPE_BLUETOOTH_SCO))
        assertEquals(MicResolution.USE_PREFERRED, resolveMicPreference(AudioDeviceInfo.TYPE_USB_HEADSET))
    }

    @Test fun anAbsentDeviceUsesTheDefaultAndKeepsThePreference() {
        // getDevices() no longer lists that id — e.g. a headset unplugged.
        // It may reconnect, so USE_DEFAULT (not the clearing variant).
        assertEquals(MicResolution.USE_DEFAULT, resolveMicPreference(null))
    }

    @Test fun aStaleBuiltInIdSelfHeals() {
        // The bug this closes: an id saved by the pre-filter picker,
        // resolving to one of several indistinguishable built-in mic array
        // elements the current picker would never offer.
        assertEquals(
            MicResolution.USE_DEFAULT_AND_CLEAR,
            resolveMicPreference(AudioDeviceInfo.TYPE_BUILTIN_MIC),
        )
    }

    @Test fun aStaleInternalPlumbingIdSelfHealsToo() {
        assertEquals(
            MicResolution.USE_DEFAULT_AND_CLEAR,
            resolveMicPreference(AudioDeviceInfo.TYPE_TELEPHONY),
        )
        assertEquals(
            MicResolution.USE_DEFAULT_AND_CLEAR,
            resolveMicPreference(AudioDeviceInfo.TYPE_REMOTE_SUBMIX),
        )
    }
}
