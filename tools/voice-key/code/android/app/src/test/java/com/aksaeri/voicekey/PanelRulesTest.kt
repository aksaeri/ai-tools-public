package com.aksaeri.voicekey

import com.aksaeri.voicekey.DictationHistory.Entry
import com.aksaeri.voicekey.DictationHistory.Status
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * The long-press panel (v1.8): the last three dictations, so one recorded
 * before going off to copy something can be pulled back into the field.
 */
class PanelRulesTest {

    private val now = 10_000_000L
    private fun e(clip: String, status: Status, ageMs: Long, text: String = "text of $clip") =
        Entry(now - ageMs, clip, status, text, "float")

    @Test fun heldSlotIsFirstAndTinted() {
        val history = listOf(
            e("a", Status.SENT, 300_000),
            e("b", Status.HELD, 120_000),
            e("c", Status.SENT, 60_000),
        )
        val rows = panelRows(history, heldClip = "b", clipExists = { true }, now = now)
        assertEquals(listOf(RowKind.HELD_NOW, RowKind.SENT, RowKind.SENT), rows.map { it.kind })
        assertEquals(listOf("b", "c", "a"), rows.map { it.clip })
        assertEquals("Held · 2 min ago", rows[0].label)
        assertEquals(RowAction.INSERT, rows[0].action)
    }

    @Test fun olderHeldShowsAsHeldEarlier() {
        val rows = panelRows(listOf(e("x", Status.HELD, 600_000)), heldClip = null, clipExists = { true }, now = now)
        assertEquals(RowKind.HELD_EARLIER, rows[0].kind)
        assertTrue(rows[0].label.startsWith("Held earlier · "))
        assertEquals(RowAction.INSERT, rows[0].action)
    }

    @Test fun failedWithClipIsRetry() {
        val rows = panelRows(listOf(e("f", Status.FAILED, 840_000, "")), heldClip = null, clipExists = { it == "f" }, now = now)
        assertEquals(RowKind.FAILED, rows[0].kind)
        assertTrue(rows[0].label.startsWith("Couldn't send · "))
        assertEquals(RowAction.RETRY, rows[0].action)
        assertEquals("Recording saved, not transcribed yet", rows[0].snippet)
    }

    @Test fun failedWithClipGoneHasNoAction() {
        val rows = panelRows(listOf(e("f", Status.FAILED, 840_000, "")), heldClip = null, clipExists = { false }, now = now)
        assertEquals(RowKind.FAILED_GONE, rows[0].kind)
        assertEquals(RowAction.NONE, rows[0].action)
        assertEquals("Audio no longer kept", rows[0].snippet)
    }

    @Test fun atMostThreeNewestFirst() {
        val history = (1..10).map { e("s$it", Status.SENT, (11 - it) * 60_000L) }
        val rows = panelRows(history, heldClip = null, clipExists = { true }, now = now)
        assertEquals(listOf("s10", "s9", "s8"), rows.map { it.clip })
    }

    @Test fun agoTextUnits() {
        assertEquals("just now", agoText(30_000))
        assertEquals("2 min ago", agoText(120_000))
        assertEquals("3 h ago", agoText(3 * 3_600_000L))
        assertEquals("2 days ago", agoText(2 * 86_400_000L))
    }

    @Test fun firstLineTrims() {
        assertEquals("a b", firstLine("a\nb", 60))
        val long = "Here's the link to the scenario paper and the comments I made on section three"
        val cut = firstLine(long, 60)
        assertTrue(cut.endsWith("…"))
        assertTrue(cut.length <= 61)
        assertEquals("Here's the link to the scenario paper and the comments I…", cut)
    }

    @Test fun panelUsesKeyboardTop() =
        assertEquals(listOf(0, 1500, 1080, 900), panelBounds(1500, 1080, 2400, 900).toList())

    @Test fun panelFallsBackWithoutKeyboard() =
        assertEquals(listOf(0, 1500, 1080, 900), panelBounds(null, 1080, 2400, 900).toList())

    @Test fun heardNothingCanNotBeInserted() {
        // "Heard nothing" is recorded as SENT with empty text; inserting it
        // typed a stray space (final review, 2026-10-24).
        val rows = panelRows(listOf(e("n", Status.SENT, 60_000, "")), heldClip = null, clipExists = { true }, now = now)
        assertEquals("Heard nothing", rows[0].snippet)
        assertEquals(RowAction.NONE, rows[0].action)
    }
}
