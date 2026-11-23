package com.aksaeri.voicekey

import android.text.InputType
import android.view.accessibility.AccessibilityWindowInfo
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * The floating control's pure decisions: when it is on screen, where it may
 * sit, and the small text and meter it draws while recording.
 */
class FloatingRulesTest {

    private val text = InputType.TYPE_CLASS_TEXT
    private val password = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
    private val TYPE_APP = AccessibilityWindowInfo.TYPE_APPLICATION
    private val TYPE_IME = AccessibilityWindowInfo.TYPE_INPUT_METHOD
    private val TYPE_SYSTEM = AccessibilityWindowInfo.TYPE_SYSTEM

    @Test fun visibleWhenAFieldIsActive() =
        assertTrue(controlVisible(true, fieldActive = true, inputType = text, busy = false))

    @Test fun hiddenWithNoFieldAndNothingRunning() =
        assertFalse(controlVisible(true, fieldActive = false, inputType = 0, busy = false))

    @Test fun hiddenOnPasswordFields() =
        assertFalse(controlVisible(true, fieldActive = true, inputType = password, busy = false))

    @Test fun staysUpWhileBusyEvenWithNoField() =
        assertTrue(controlVisible(true, fieldActive = false, inputType = 0, busy = true))

    @Test fun hiddenWhenSwitchedOff() =
        assertFalse(controlVisible(false, fieldActive = true, inputType = text, busy = true))

    // the user, 2026-10-04: shown whenever a keyboard is, and only then.
    // Element X and YouTube keep a field focused with the keyboard down.
    @Test fun hiddenWhenTheFieldIsFocusedButNoKeyboardShows() =
        assertFalse(controlVisible(true, fieldActive = true, inputType = text, busy = false, keyboardShowing = false))

    @Test fun visibleWhenAFieldIsActiveAndAKeyboardShows() =
        assertTrue(controlVisible(true, fieldActive = true, inputType = text, busy = false, keyboardShowing = true))

    @Test fun keyboardStateUnknownFallsBackToTheField() =
        assertTrue(controlVisible(true, fieldActive = true, inputType = text, busy = false, keyboardShowing = null))

    @Test fun staysUpWhileBusyAfterTheKeyboardHides() =
        assertTrue(controlVisible(true, fieldActive = false, inputType = 0, busy = true, keyboardShowing = false))

    @Test fun imeWindowFoundAmongWindowTypes() {
        assertTrue(imeWindowShowing(listOf(TYPE_APP, TYPE_IME, TYPE_SYSTEM)))
        assertFalse(imeWindowShowing(listOf(TYPE_APP, TYPE_SYSTEM)))
    }

    @Test fun snapsToNearerEdge() {
        assertEquals(8, snapX(dropX = 100, w = 120, screenW = 1080, margin = 8))
        assertEquals(1080 - 120 - 8, snapX(dropX = 700, w = 120, screenW = 1080, margin = 8))
    }

    @Test fun clampsIntoScreen() {
        assertEquals(8, clampY(-50, h = 300, screenH = 2400, margin = 8))
        assertEquals(2400 - 300 - 8, clampY(5000, h = 300, screenH = 2400, margin = 8))
        assertEquals(900, clampY(900, h = 300, screenH = 2400, margin = 8))
    }

    @Test fun glueAddsSpaceAfterWordButNotAfterSpaceOrAtStart() {
        assertEquals(" ", glueBefore("hello"))
        assertEquals("", glueBefore("hello "))
        assertEquals("", glueBefore("line\n"))
        assertEquals("", glueBefore(""))
        assertEquals("", glueBefore(null))
    }

    @Test fun timerCountsUpThenCountsDownWithATrueMinusSign() {
        assertEquals("0:07", floatingTimerLabel(7_000, MAX_RECORDING_MS))
        assertEquals("4:29", floatingTimerLabel(269_900, MAX_RECORDING_MS))
        // From 4:30 it shows time left, rounded up, with U+2212 (design spec).
        assertEquals("\u22120:30", floatingTimerLabel(270_000, MAX_RECORDING_MS))
        assertEquals("\u22120:25", floatingTimerLabel(MAX_RECORDING_MS - 24_500, MAX_RECORDING_MS))
        assertEquals("\u22120:00", floatingTimerLabel(MAX_RECORDING_MS + 5_000, MAX_RECORDING_MS))
    }

    // ------------------------------------------------------- level scaling
    //
    // Numbers from the user's v1.2 test clips (2026-09-28). The floating mic
    // records with VOICE_RECOGNITION, no automatic gain: per 250 ms tick its
    // speech sat around -35 dBFS, and the old fixed scale put that in the
    // bottom step, so the meter looked flat while he spoke.

    private fun amp(db: Double) = (32767 * Math.pow(10.0, db / 20)).toInt()

    @Test fun deadMicReadsZero() {
        val n = LevelNormaliser()
        repeat(20) { assertEquals(0f, n.next(0), 0.0001f) }
    }

    @Test fun quietFloatingSpeechNowFillsAboutHalfTheMeter() {
        val n = LevelNormaliser()
        n.next(amp(-29.0)) // a loud syllable sets the ceiling
        val mid = n.next(amp(-35.0))
        assertTrue("median speech should read clearly, was $mid", mid in 0.35f..0.6f)
    }

    @Test fun pausesSinkNearZero() {
        val n = LevelNormaliser()
        n.next(amp(-29.0))
        assertTrue(n.next(amp(-41.0)) < 0.15f)
    }

    @Test fun roomNoiseAfterSpeechNeverFillsTheMeter() {
        // The -42 dB floor first proposed failed exactly here: after ~6 s of
        // quiet the ceiling sank to the noise and the meter read full.
        val n = LevelNormaliser()
        n.next(amp(-29.0))
        var last = 0f
        repeat(40) { last = n.next(amp(-41.0)) }
        assertTrue("room noise read $last", last < 0.15f)
    }

    @Test fun loudKeyboardLevelsStillReadHigh() {
        val n = LevelNormaliser()
        n.next(amp(-15.0))
        assertTrue(n.next(amp(-20.0)) in 0.5f..0.85f)
    }

    @Test fun resetStartsEachRecordingAfresh() {
        val n = LevelNormaliser()
        n.next(amp(-5.0)) // very loud ceiling
        n.reset()
        assertTrue(n.next(amp(-35.0)) > 0.3f)
    }

    @Test fun smoothingRisesFasterThanItFalls() {
        val up = smoothLevel(0f, 1f, 70f)
        val down = 1f - smoothLevel(1f, 0f, 70f)
        assertTrue("rise $up should beat fall $down", up > down)
        assertEquals(0.5f, smoothLevel(0.5f, 0.5f, 16f), 0.0001f)
    }

    @Test fun easeOutCubicEndsAreExact() {
        assertEquals(0f, easeOutCubic(0f), 0.0001f)
        assertEquals(1f, easeOutCubic(1f), 0.0001f)
        assertEquals(1f, easeOutCubic(3f), 0.0001f)
        assertTrue(easeOutCubic(0.5f) > 0.5f)
    }

    // --------------------------------------------- statuses on the floating disc

    @Test fun floatingStatusesSayTapForHeldTextAndLongPressForRetry() {
        // v1.8: a tap on the amber disc inserts held text; a failed send is
        // retried from the long-press panel.
        assertEquals("Field changed — tap", floatingStatusText(STATUS_HELD_FIELD_CHANGED))
        assertEquals("No field — tap", floatingStatusText(STATUS_HELD_NO_FIELD))
        assertEquals("Focus a field, tap", floatingStatusText(STATUS_INSERT_NO_FIELD))
        assertEquals("Send failed — long-press", floatingStatusText(STATUS_RETRY))
        assertEquals("Sending…", floatingStatusText(STATUS_SENDING))
    }
}
