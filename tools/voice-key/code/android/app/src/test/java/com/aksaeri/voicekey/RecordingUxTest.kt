package com.aksaeri.voicekey

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * The recording-bar UX decisions: elapsed-time formatting, the mic level
 * glyphs, the status line they compose into, per-recording clip naming and
 * pruning, and what a tap on the indicator dot should do.
 *
 * All of these exist because of things that actually went wrong: recordings
 * with no visible sign they were running, a fixed clip filename that made
 * every failure unrecoverable, and transcripts deliberately deleted on
 * "field changed" when the user wanted them held.
 */
class RecordingUxTest {

    // ------------------------------------------------------------- formatElapsed

    @Test fun elapsedFormatsAsMinutesAndPaddedSeconds() {
        assertEquals("0:00", formatElapsed(0))
        assertEquals("0:07", formatElapsed(7_000))
        assertEquals("0:59", formatElapsed(59_999))
        assertEquals("1:00", formatElapsed(60_000))
        assertEquals("4:35", formatElapsed(275_000))
        assertEquals("5:00", formatElapsed(300_000))
    }

    // ---------------------------------------------------------------- levelBlock

    @Test fun levelBlockSpansTheGlyphRangeAndIsMonotonic() {
        assertEquals('▁', levelBlock(0))
        assertEquals('▇', levelBlock(32767))
        // Monotonic: more amplitude never draws a shorter bar.
        var prev = levelBlock(0)
        for (amp in intArrayOf(50, 200, 1000, 4000, 12000, 24000, 32767)) {
            val b = levelBlock(amp)
            assertTrue("level fell from $prev to $b at amp $amp", b >= prev)
            prev = b
        }
    }

    @Test fun quietAndLoudAreVisiblyDifferent() {
        // The whole point: a dead mic (0) must not look like speech (~8000+).
        assertTrue(levelBlock(8000) > levelBlock(0))
    }

    @Test fun levelHistoryKeepsOnlyTheNewestBlocks() {
        assertEquals("▃", appendLevelHistory("", '▃'))
        assertEquals("▁▂▃", appendLevelHistory("▁▂", '▃'))
        assertEquals("▂▃▄", appendLevelHistory("▁▂▃", '▄'))
    }

    // ------------------------------------------------------- recordingStatusLine

    @Test fun statusLineShowsTimeAndLevels() {
        assertEquals("0:07 ▂▅", recordingStatusLine(7_000, MAX_RECORDING_MS, "▂▅"))
        assertEquals("0:07", recordingStatusLine(7_000, MAX_RECORDING_MS, ""))
    }

    @Test fun statusLineWarnsInsideThirtySecondsOfTheCap() {
        val warned = recordingStatusLine(275_000, 300_000, "▂")
        assertTrue("expected cap warning in: $warned", warned.contains("max 5:00"))
        val calm = recordingStatusLine(260_000, 300_000, "▂")
        assertTrue("no warning expected in: $calm", !calm.contains("max"))
    }

    @Test fun statusLineNeverOverflowsTheSlot() {
        // Worst case: warning active, full level history.
        val worst = recordingStatusLine(299_000, MAX_RECORDING_MS, "▇▇▇")
        assertTrue("too long for the slot: '$worst' (${worst.length})", worst.length <= STATUS_SLOT_CHARS)
    }

    // ------------------------------------------------------------- clip filenames

    @Test fun clipNamesSortChronologically() {
        val a = clipFileName(1)
        val b = clipFileName(999)
        val c = clipFileName(1_757_000_000_000)
        assertTrue(a < b && b < c)
        assertTrue(c.startsWith("clip-") && c.endsWith(".m4a"))
    }

    @Test fun pruneKeepsTheNewestClipsAndIgnoresOtherFiles() {
        val names = listOf(
            clipFileName(100), clipFileName(200), clipFileName(300), clipFileName(400),
            "words.txt", "somethingelse.tmp",
        )
        val doomed = clipsToPrune(names, keep = 2)
        assertEquals(listOf(clipFileName(100), clipFileName(200)), doomed.sorted())
    }

    @Test fun pruneAlwaysRemovesTheLegacyFixedName() {
        // The old single-slot filename; anything still there is from a
        // pre-1.1 build and can never be re-referenced.
        val doomed = clipsToPrune(listOf("clip.m4a", clipFileName(100)), keep = 2)
        assertEquals(listOf("clip.m4a"), doomed)
    }

    @Test fun pruneNeverDeletesAProtectedClip() {
        val protectMe = clipFileName(100)
        val names = listOf(protectMe, clipFileName(200), clipFileName(300), clipFileName(400))
        val doomed = clipsToPrune(names, keep = 2, protect = setOf(protectMe))
        assertTrue(protectMe !in doomed)
        assertEquals(listOf(clipFileName(200)), doomed)
    }

    // --------------------------------------------------------------- dot tap

    @Test fun heldTranscriptWinsTheDotWhateverTheState() {
        assertEquals(IndicatorTap.INSERT_HELD, indicatorTapAction(RecoveryKind.HELD_TEXT, idle = true))
        assertEquals(IndicatorTap.INSERT_HELD, indicatorTapAction(RecoveryKind.HELD_TEXT, idle = false))
    }

    @Test fun failedClipRetriesOnlyWhenIdle() {
        assertEquals(IndicatorTap.RETRY_CLIP, indicatorTapAction(RecoveryKind.FAILED_CLIP, idle = true))
        // Mid-recording or mid-transcription there is no clean way to run a
        // second job through the one-slot state machine.
        assertEquals(IndicatorTap.CONNECTIVITY, indicatorTapAction(RecoveryKind.FAILED_CLIP, idle = false))
    }

    @Test fun nothingToRecoverFallsBackToConnectivity() {
        assertEquals(IndicatorTap.CONNECTIVITY, indicatorTapAction(null, idle = true))
        assertEquals(IndicatorTap.CONNECTIVITY, indicatorTapAction(null, idle = false))
    }

    // ------------------------------------------------------------ status strings

    @Test fun everyFixedStatusFitsThePortraitSlot() {
        // The slot ellipsises at roughly 21 characters on the narrowest
        // supported portrait width; a status that must carry an instruction
        // ("tap the dot") cannot afford to lose its tail.
        for (s in listOf(
            STATUS_SENDING,
            STATUS_HELD_FIELD_CHANGED,
            STATUS_HELD_NO_FIELD,
            STATUS_RETRY,
            STATUS_RETRY_AGAIN,
            STATUS_INSERT_NO_FIELD,
            STATUS_INSERT_PASSWORD,
            STATUS_CLIP_GONE,
        )) {
            assertTrue("'$s' is ${s.length} chars, over the $STATUS_SLOT_MIN_CHARS budget", s.length <= STATUS_SLOT_MIN_CHARS)
        }
    }

    // ---------------------------------------------------------------- micTapAction
    //
    // v1.8: a tap on the amber disc inserts held text ("I'd basically always
    // want to insert that text", 2026-10-24). A failed clip doesn't change
    // the tap: it still records, and the panel offers the retry.

    @Test fun tapWithHeldTextInsertsIt() =
        assertEquals(MicTap.INSERT_HELD, micTapAction(DictationEngine.State.IDLE, RecoveryKind.HELD_TEXT))

    @Test fun tapWithFailedClipStillRecords() =
        assertEquals(MicTap.START, micTapAction(DictationEngine.State.IDLE, RecoveryKind.FAILED_CLIP))

    @Test fun tapWithNothingRecords() =
        assertEquals(MicTap.START, micTapAction(DictationEngine.State.IDLE, null))

    @Test fun tapWhileRecordingStops() =
        assertEquals(MicTap.STOP, micTapAction(DictationEngine.State.RECORDING, RecoveryKind.HELD_TEXT))

    @Test fun tapWhileTranscribingIsIgnored() =
        assertEquals(MicTap.IGNORE, micTapAction(DictationEngine.State.TRANSCRIBING, null))

    // ----------------------------------------------------------- holdRingFraction
    //
    // v1.8: a ring fills round the disc over the long-press time, so it's
    // clear how long to hold before the panel opens.

    @Test fun ringStartsEmpty() = assertEquals(0f, holdRingFraction(0, 400), 0f)

    @Test fun ringHalfway() = assertEquals(0.5f, holdRingFraction(200, 400), 0.001f)

    @Test fun ringFullAtTimeoutAndClamped() {
        assertEquals(1f, holdRingFraction(400, 400), 0f)
        assertEquals(1f, holdRingFraction(900, 400), 0f)
    }

    @Test fun ringNeverNegative() = assertEquals(0f, holdRingFraction(-5, 400), 0f)
}
