package com.aksaeri.voicekey

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.nio.file.Files

/**
 * The on-device status log. Exists because logcat needs adb: until this,
 * every failure's full detail was written somewhere unreachable from the
 * phone, and diagnosis meant carrying a 21-character truncated string to a
 * Claude session by hand.
 */
class StatusLogTest {

    private fun tempDir() = Files.createTempDirectory("status-log-test").toFile()

    // ------------------------------------------------------------- line format

    @Test fun roundTripsAwkwardContent() {
        val detail = "HTTP 500: {\"error\":\"stt failed\"}\n\tat one.two.Three\nback\\slash — ● ✓"
        val line = encodeStatusLine(1_757_000_000_000, "Send failed — tap ●", detail)
        assertTrue("encoded line must be single-line", '\n' !in line && '\r' !in line)
        val e = decodeStatusLine(line)!!
        assertEquals(1_757_000_000_000, e.ts)
        assertEquals("Send failed — tap ●", e.shown)
        assertEquals(detail, e.detail)
    }

    @Test fun garbageDecodesToNullRatherThanThrowing() {
        assertNull(decodeStatusLine(""))
        assertNull(decodeStatusLine("not a log line"))
        assertNull(decodeStatusLine("onlyts\tshown"))
        assertNull(decodeStatusLine("NaN\tshown\tdetail"))
    }

    // ------------------------------------------------------------ append + trim

    @Test fun appendAccumulatesInOrder() {
        val dir = tempDir()
        StatusLog.append(dir, 1_000, "first", "first detail")
        StatusLog.append(dir, 2_000, "second", "second detail")
        val all = StatusLog.readAll(dir)
        assertEquals(listOf("first", "second"), all.map { it.shown })
    }

    @Test fun logTrimsToTheCapKeepingTheNewest() {
        val dir = tempDir()
        for (i in 1..(StatusLog.MAX_LINES * 2)) {
            StatusLog.append(dir, i.toLong(), "s$i", "d$i")
        }
        val all = StatusLog.readAll(dir)
        assertTrue("still ${all.size} entries", all.size <= StatusLog.MAX_LINES)
        assertEquals("s${StatusLog.MAX_LINES * 2}", all.last().shown)
        // Everything kept is from the newest end.
        assertTrue(all.first().ts > StatusLog.MAX_LINES.toLong() / 2)
    }

    @Test fun readAllOnAMissingFileIsEmpty() {
        assertEquals(emptyList<StatusLog.Entry>(), StatusLog.readAll(tempDir()))
    }

    @Test fun aCorruptLineIsSkippedNotFatal() {
        val dir = tempDir()
        StatusLog.append(dir, 1_000, "good", "detail")
        java.io.File(dir, StatusLog.FILE_NAME).appendText("corrupt garbage line\n")
        StatusLog.append(dir, 2_000, "also good", "detail")
        assertEquals(listOf("good", "also good"), StatusLog.readAll(dir).map { it.shown })
    }

    // ---------------------------------------------------------------- rendering

    @Test fun renderIsNewestFirstAndCarriesTheDetail() {
        val entries = listOf(
            StatusLog.Entry(1_000, "older", "older detail"),
            StatusLog.Entry(2_000, "newer", "newer detail with\ntwo lines"),
        )
        val out = StatusLog.render(entries)
        val older = out.indexOf("older")
        val newer = out.indexOf("newer")
        assertTrue("newest entry must render first", newer in 0 until older)
        assertTrue(out.contains("two lines"))
    }

    @Test fun renderOfNothingSaysSo() {
        assertTrue(StatusLog.render(emptyList()).isNotBlank())
    }
}
