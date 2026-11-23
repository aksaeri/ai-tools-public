package com.aksaeri.voicekey

import com.aksaeri.voicekey.DictationHistory.Entry
import com.aksaeri.voicekey.DictationHistory.Status
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import java.io.File
import java.nio.file.Files

/**
 * The recent-dictations list: what Settings shows so that several failed
 * sends in a row are all recoverable, not only the last one (the user,
 * 2026-09-28, after testing the floating mic with Tailscale off).
 */
class DictationHistoryTest {

    private fun e(ts: Long, status: Status, text: String = "", source: String = "floating") =
        Entry(ts, clipFileName(ts), status, text, source)

    @Test fun upsertAppendsNewestLast() {
        val out = DictationHistory.upsert(listOf(e(1, Status.SENT, "a")), e(2, Status.FAILED))
        assertEquals(listOf(1L, 2L), out.map { it.ts })
    }

    @Test fun upsertReplacesTheSameClipInPlace() {
        // A retry of a failed clip turns that entry into a sent one, not a second row.
        val failed = e(5, Status.FAILED)
        val out = DictationHistory.upsert(listOf(e(1, Status.SENT, "a"), failed), failed.copy(status = Status.SENT, text = "b"))
        assertEquals(2, out.size)
        assertEquals(Status.SENT, out.last().status)
        assertEquals("b", out.last().text)
    }

    @Test fun upsertKeepsOnlyTheNewest() {
        var list = emptyList<Entry>()
        for (i in 1L..13L) list = DictationHistory.upsert(list, e(i, Status.SENT, "t$i"), max = 10)
        assertEquals(10, list.size)
        assertEquals(4L, list.first().ts)
        assertEquals(13L, list.last().ts)
    }

    @Test fun protectsTheNewestFailedClipsOnly() {
        val list = (1L..7L).map { e(it, Status.FAILED) } + e(8, Status.SENT, "ok")
        val protected = DictationHistory.protectedClips(list, max = 5)
        assertEquals((3L..7L).map { clipFileName(it) }.toSet(), protected)
    }

    @Test fun lineRoundTripsTextWithTabsAndNewlines() {
        val entry = e(42, Status.HELD, "one\ttwo\nthree \\ four", source = "keyboard")
        assertEquals(entry, DictationHistory.decode(DictationHistory.encode(entry)))
    }

    @Test fun malformedLineIsSkippedNotFatal() {
        assertNull(DictationHistory.decode("not a line"))
        assertNull(DictationHistory.decode("12\tclip\tNOT_A_STATUS\tfloating\ttext"))
    }

    @Test fun recordPersistsAndReadsBackNewestLast() {
        val dir: File = Files.createTempDirectory("dh").toFile()
        DictationHistory.record(dir, e(1, Status.FAILED))
        DictationHistory.record(dir, e(2, Status.SENT, "hello"))
        DictationHistory.record(dir, e(1, Status.SENT, "retried"))
        val all = DictationHistory.readAll(dir)
        assertEquals(listOf(1L, 2L), all.map { it.ts })
        assertEquals("retried", all.first().text)
        dir.deleteRecursively()
    }

    @Test fun clipTimestampReadsTheStampBackOut() {
        assertEquals(1790000000123L, clipTimestamp(clipFileName(1790000000123L)))
        assertNull(clipTimestamp("clip.m4a"))
        assertNull(clipTimestamp("notes.txt"))
    }
}
